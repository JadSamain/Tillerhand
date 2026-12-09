"""Everything specific to the Claude Agent SDK: options, start mode, and SDK message -> browser event."""

import base64
import codecs
import html
import json
import os
import re
import selectors
import subprocess
import sys
import time
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import (AssistantMessage, CanUseToolShadowedWarning, ClaudeAgentOptions, ResultMessage, StreamEvent,
                              SystemMessage, TextBlock, ToolResultBlock, ToolUseBlock, UserMessage)

# Calls the user's settings or mode already allow never reach can_use_tool: that is wanted, not a problem.
warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)

# Never bypassPermissions, dontAsk or auto: Tillerhand must not weaken Claude Code's safety.
ALLOWED_MODES = frozenset({"default", "acceptEdits", "plan"})
# The CLI's model aliases and the SDK's EffortLevel: nothing else reaches the command line.
MODELS = ("opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Settings an administrator manages; they beat every other settings file.
MANAGED_SETTINGS = Path(
    "/Library/Application Support/ClaudeCode/managed-settings.json" if sys.platform == "darwin"
    else "/etc/claude-code/managed-settings.json"
)


def user_config_dir() -> Path:
    return Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home() / ".claude"


def global_config_path() -> Path:
    """Claude Code's global state file, where the trust dialog's answers are kept."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]) / ".claude.json"
    return Path.home() / ".claude.json"


def is_trusted(cwd: Path, global_config: Path) -> bool:
    """True if the user accepted Claude Code's trust dialog for cwd or one of its parents. Read only."""
    try:
        projects = json.loads(global_config.read_text())["projects"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not isinstance(projects, dict):
        return False
    for folder in (cwd, *cwd.parents):
        entry = projects.get(str(folder))
        if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True:
            return True
    return False


def resolve_start_mode(requested: str | None, cwd: Path, config_dir: Path) -> tuple[str, str | None]:
    """Return (mode, ignored_setting). A setting outside ALLOWED_MODES is ignored and reported."""
    if requested is not None:
        if requested not in ALLOWED_MODES:
            raise ValueError(f"permission mode not allowed: {requested}")
        return requested, None
    # Claude Code's priority order: managed, project local, project shared, user.
    for path in (MANAGED_SETTINGS, cwd / ".claude" / "settings.local.json", cwd / ".claude" / "settings.json",
                 config_dir / "settings.json"):
        try:
            mode = json.loads(path.read_text())["permissions"]["defaultMode"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        return (mode, None) if isinstance(mode, str) and mode in ALLOWED_MODES else ("default", str(mode))
    return "default", None


# The input field that best says what a tool call does.
SUMMARY_FIELDS = {
    "Bash": "command", "Read": "file_path", "Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path", "Grep": "pattern", "Glob": "pattern", "WebFetch": "url", "WebSearch": "query",
    "Task": "description", "Agent": "description",
}
MAX_OUTPUT = 2000
MAX_DISPLAY = 50_000
# Tools that change a file: their events carry the path and the edit, for the files-changed view.
EDIT_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")


def summarize_tool(name: str, input: dict) -> str:
    value = input.get(SUMMARY_FIELDS.get(name, ""))
    if not isinstance(value, str):
        value = next((v for v in input.values() if isinstance(v, str)), "")
    return value.replace("\n", " ")[:200]


def tool_output(content) -> str:
    """A tool result's text, capped so a tool that prints megabytes cannot flood the browser."""
    if isinstance(content, list):
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str):
        return ""
    return content if len(content) <= MAX_OUTPUT else content[:MAX_OUTPUT] + "\n… (truncated)"


def display_input(value, path: str = "", cut: list | None = None) -> tuple[Any, list[str]]:
    """A copy for the browser, and the dotted paths of the strings cut: a 5 MB Write must not be sent whole."""
    cut = [] if cut is None else cut
    if isinstance(value, str):
        if len(value) <= MAX_DISPLAY:
            return value, cut
        cut.append(path)
        return value[:MAX_DISPLAY] + "\n… (truncated)", cut
    if isinstance(value, dict):
        return {k: display_input(v, f"{path}.{k}" if path else str(k), cut)[0] for k, v in value.items()}, cut
    if isinstance(value, list):
        return [display_input(v, f"{path}.{i}" if path else str(i), cut)[0] for i, v in enumerate(value)], cut
    return value, cut


def build_options(*, cwd: str, claude_path: str, permission_mode: str, resume: str | None,
                  on_stderr: Callable[[str], None] | None = None, can_use_tool=None, model: str | None = None,
                  effort: str | None = None) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        cwd=cwd,
        cli_path=claude_path,  # the machine's own claude, never the CLI bundled in the SDK
        permission_mode=permission_mode,
        resume=resume,
        model=model,  # None: the user's own default
        effort=effort,
        # Explicit: some SDK versions load no settings by default, silently dropping the user's permission rules.
        setting_sources=["user", "project", "local"],
        include_partial_messages=True,
        stderr=on_stderr,
        can_use_tool=can_use_tool,  # asked only when Claude Code would prompt; no allowed_tools on purpose
    )


# Attachment limits, mirrored in web/src/attachments.js. The total keeps a message under uvicorn's 16 MiB frame limit:
# 8 MB of images is about 10.7 MB of base64, plus 10 texts of 200 000 characters.
MAX_ATTACHMENTS = 10
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
MAX_IMAGE_BASE64 = 5 * 1024 * 1024  # the API's limit, on the base64 data: 3 932 160 bytes
MAX_TOTAL_BYTES = 8_000_000
MAX_TEXT_CHARS = 200_000


def image_type(data: bytes) -> str | None:
    """The type the bytes show, among those the API takes: a file's extension can lie, and the API refuses a mismatch."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def build_user_message(text: str, attachments: list) -> dict:
    """One SDK user message: the text with the text files inlined after it, then the images.
    Raises ValueError, with a message for the user, on any invalid attachment."""
    if not isinstance(attachments, list) or len(attachments) > MAX_ATTACHMENTS:
        raise ValueError(f"attachments must be a list of at most {MAX_ATTACHMENTS} files")
    texts, images, total = [text], [], 0
    for a in attachments:
        name = a.get("name") if isinstance(a, dict) else None
        if not isinstance(name, str) or not 1 <= len(name) <= 255:
            raise ValueError("each attachment needs a name of 1 to 255 characters")
        if a.get("type") == "text":
            if not isinstance(a.get("text"), str) or len(a["text"]) > MAX_TEXT_CHARS:
                raise ValueError(f"{name}: a text file must be at most {MAX_TEXT_CHARS} characters")
            texts.append(f'<attached_file name="{html.escape(name)}">\n{a["text"]}\n</attached_file>')
        elif a.get("type") == "image":
            if a.get("media_type") not in IMAGE_TYPES:
                raise ValueError(f"{name}: images must be PNG, JPEG, GIF or WebP")
            data = a.get("data")
            if isinstance(data, str) and len(data) > MAX_IMAGE_BASE64:
                raise ValueError(f"{name}: an image must be at most 3.9 MB (5 MB once encoded)")
            try:
                decoded = base64.b64decode(data, validate=True)
            except (TypeError, ValueError):
                raise ValueError(f"{name}: the image data is not valid base64") from None
            media_type = image_type(decoded)  # what the bytes are, not what the extension said
            if media_type is None:
                raise ValueError(f"{name}: not a PNG, JPEG, GIF or WebP image")
            total += len(decoded)
            if total > MAX_TOTAL_BYTES:
                raise ValueError(f"images must be at most {MAX_TOTAL_BYTES // 1_000_000} MB in total")
            images.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}})
        else:
            raise ValueError(f"{name}: unknown attachment type")
    joined = "\n\n".join(t for t in texts if t)
    # The API refuses an empty text block: a message of images only has none.
    content = ([{"type": "text", "text": joined}] if joined.strip() else []) + images
    return {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}


def edit_fields(name: str, input: dict) -> dict:
    """For a tool that changes a file: its path and a display copy of the edit, for the files-changed view."""
    path = input.get(SUMMARY_FIELDS[name]) if name in EDIT_TOOLS else None
    return {"file_path": path, "edit": display_input(input)[0]} if isinstance(path, str) else {}


def tool_event(block: ToolUseBlock) -> dict:
    return {"type": "tool", "id": block.id, "name": block.name, "summary": summarize_tool(block.name, block.input),
            **edit_fields(block.name, block.input)}


def command_names(server_info) -> list[str]:
    """The / commands Claude Code reports when it connects: the init message only comes with the first reply."""
    commands = server_info.get("commands") if isinstance(server_info, dict) else None
    if not isinstance(commands, list):
        return []
    names = [c["name"] for c in commands if isinstance(c, dict) and isinstance(c.get("name"), str)]
    return [n for n in names if not n.startswith("__")]  # internal commands


def to_events(message) -> list[dict]:
    if isinstance(message, StreamEvent):
        event = message.event
        delta = event.get("delta") or {}
        if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
            return [{"type": "text", "text": delta["text"]}]
    elif isinstance(message, SystemMessage):
        if message.subtype == "init":
            # Commands that only work in the terminal UI, and internal ones ("__name"), are not offered.
            terminal = message.data.get("terminal_slash_commands") or []
            commands = [c for c in message.data.get("slash_commands") or [] if c not in terminal and not str(c).startswith("__")]
            events = [{"type": "ready", "session_id": message.data.get("session_id"), "slash_commands": commands,
                       "terminal_commands": [c for c in terminal if isinstance(c, str)]}]
            mode = message.data.get("permissionMode")
            if isinstance(mode, str) and mode in ALLOWED_MODES:
                events.append({"type": "mode_changed", "permission_mode": mode})
            return events
    elif isinstance(message, AssistantMessage) and message.parent_tool_use_id is None:
        # Text blocks are skipped: the text already came as stream deltas, except in the messages Claude Code writes
        # itself (a local command's output, an API error), which are never streamed. Subagents' tool calls are not shown.
        synthetic = message.model == "<synthetic>"
        return [tool_event(b) if isinstance(b, ToolUseBlock) else {"type": "text", "text": b.text}
                for b in message.content if isinstance(b, ToolUseBlock) or (synthetic and isinstance(b, TextBlock))]
    elif isinstance(message, UserMessage) and message.parent_tool_use_id is None and isinstance(message.content, list):
        return [{"type": "tool_result", "id": b.tool_use_id, "is_error": bool(b.is_error), "output": tool_output(b.content)}
                for b in message.content if isinstance(b, ToolResultBlock)]
    elif isinstance(message, ResultMessage):
        denials = [d for d in message.permission_denials or [] if isinstance(d, dict)]
        denied = list(dict.fromkeys(d.get("tool_name") for d in denials))
        return [{
            "type": "result",
            "session_id": message.session_id,
            "is_error": message.is_error,
            "error": (message.result or message.subtype) if message.is_error else None,
            "denied": denied,
            # tool_use_id -> tool name, so the browser can skip the denials the user made on a card.
            "denied_ids": {d["tool_use_id"]: d.get("tool_name") for d in denials if isinstance(d.get("tool_use_id"), str)},
            "usage": message.usage,
            "cost_usd": message.total_cost_usd,
        }]
    return []


# User messages Claude Code writes itself: slash-command plumbing and the summary that replaces compacted history.
HIDDEN_USER_TEXT = ("<command-", "<local-command-", "This session is being continued from a previous conversation")
# The marker Claude Code saves as a user message when a turn is stopped.
INTERRUPTED = "[Request interrupted by user"
# Exactly what build_user_message writes for a text file, so a message that only mentions the tag stays as typed.
ATTACHED_FILE = re.compile(r'\n*<attached_file name="([^"]*)">\n.*?\n</attached_file>', re.S)


def user_parts(texts: list[str], blocks: list[dict]) -> list[dict]:
    """A user message as typed: its text, then its attachments by name (text files, then images)."""
    text = "\n".join(texts)
    names = [html.unescape(name) for name in ATTACHED_FILE.findall(text)]
    text = ATTACHED_FILE.sub("", text).strip()
    names += ["image" for b in blocks if b.get("type") == "image"]
    return ([{"kind": "text", "text": text}] if text else []) + [{"kind": "file", "name": n} for n in names]


def history_parts(messages) -> list[dict]:
    """A saved session as [{"role": "You" | "Claude", "parts": [...]}]. Transcripts are Claude Code's internal
    format: anything unexpected is skipped, never raised."""
    entries, tools = [], {}

    def claude_parts() -> list:
        if not entries or entries[-1]["role"] != "Claude":
            entries.append({"role": "Claude", "parts": []})
        return entries[-1]["parts"]

    for m in messages:
        content = m.message.get("content") if isinstance(m.message, dict) else None
        if m.parent_tool_use_id is not None or not isinstance(content, (str, list)):
            continue
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [b for b in content if isinstance(b, dict)]
        texts = [b["text"] for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
        if m.type == "user":
            texts = [t for t in texts if not t.startswith(HIDDEN_USER_TEXT)]
            for b in blocks:
                part = tools.get(b.get("tool_use_id")) if b.get("type") == "tool_result" else None
                if part:
                    part.update(status="error" if b.get("is_error") else "done", output=tool_output(b.get("content")))
            if texts and texts[0].startswith(INTERRUPTED):
                claude_parts()
                entries[-1]["stopped"] = True
            elif parts := user_parts(texts, blocks):
                entries.append({"role": "You", "parts": parts})
        elif m.type == "assistant":
            for b in blocks:
                if b.get("type") == "text" and isinstance(b.get("text"), str):
                    claude_parts().append({"kind": "text", "text": b["text"]})
                elif b.get("type") == "tool_use" and isinstance(b.get("id"), str) and isinstance(b.get("name"), str):
                    tool_input = b.get("input") if isinstance(b.get("input"), dict) else {}
                    tools[b["id"]] = {"kind": "tool", "id": b["id"], "name": b["name"],
                                      "summary": summarize_tool(b["name"], tool_input), "status": "done", "output": "",
                                      **edit_fields(b["name"], tool_input)}
                    claude_parts().append(tools[b["id"]])
    return entries


MAX_DIFF = 500_000
GIT_DIFF = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")


GIT_TIMEOUT = 10


def git_command(cwd: Path, *args: str) -> list[str]:
    # A list, never a shell. No fsmonitor, external diff or textconv. The repository's config can still run programs
    # (clean filters, for one): callers only use folders open in a conversation, which the user trusted.
    return ["git", "-c", "core.fsmonitor=false", "-C", str(cwd), *args]


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(git_command(cwd, *args), capture_output=True, text=True, errors="replace", timeout=GIT_TIMEOUT)


def run_git_capped(cwd: Path, *args: str, limit: int) -> tuple[str, bool]:
    """git's output up to limit characters, and whether there was more: git is killed at the cap, so a huge diff or
    file list is never read whole. Raises subprocess.TimeoutExpired past GIT_TIMEOUT seconds."""
    command = git_command(cwd, *args)
    deadline = time.monotonic() + GIT_TIMEOUT
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    text = ""
    # select() on a pipe, not a blocking read: a git that stops writing cannot hold the request past the deadline.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc, \
            selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        try:
            while len(text) <= limit:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise subprocess.TimeoutExpired(command, GIT_TIMEOUT)
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    text += decoder.decode(b"", final=True)
                    break
                text += decoder.decode(chunk)
        finally:
            proc.kill()
    return text[:limit], len(text) > limit


def is_git_repo(cwd: Path) -> bool:
    try:
        result = run_git(cwd, "rev-parse", "--is-inside-work-tree")
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def git_diff(cwd: Path, path: Path) -> tuple[str, bool]:
    """The file's changes against HEAD (or the index before the first commit), all of it when untracked, up to
    MAX_DIFF characters; and whether it was cut."""
    if run_git(cwd, "ls-files", "--error-unmatch", "--", str(path)).returncode != 0:
        if not path.exists():
            raise FileNotFoundError(path)
        # Exit code 1 only means the files differ.
        return run_git_capped(cwd, *GIT_DIFF, "--no-index", "--", "/dev/null", str(path), limit=MAX_DIFF)
    head = ("HEAD",) if run_git(cwd, "rev-parse", "--verify", "--quiet", "HEAD").returncode == 0 else ()
    return run_git_capped(cwd, *GIT_DIFF, *head, "--", str(path), limit=MAX_DIFF)


MAX_FILES = 5000
MAX_DEPTH = 8


def list_files(root: Path, limit: int = MAX_FILES) -> tuple[list[str], bool]:
    """The folder's files for @ mentions, relative and sorted, and whether there were more than limit. In a git
    repository, what git tracks or would track (.gitignore respected); elsewhere a walk that skips hidden files,
    hidden folders and node_modules."""
    if is_git_repo(root):
        # Tracked files first, then untracked: a huge untracked tree (node_modules not ignored) must not push the
        # project's own files out of the list.
        names, cut = [], False
        for which in (("--cached",), ("--others", "--exclude-standard")):
            # Paths are rarely over 256 characters: the cap keeps git from listing a huge tree whole.
            text, capped = run_git_capped(root, "ls-files", "-z", *which, limit=limit * 256)
            listed = text.split("\0")
            listed = listed[:-1] if capped else listed  # a cut last name is dropped
            fresh, room = sorted({n for n in listed if n} - set(names)), limit - len(names)
            names += fresh[:room]
            cut = cut or capped or len(fresh) > room
        return sorted(names), cut
    deadline = time.monotonic() + GIT_TIMEOUT
    found = []
    for folder, dirs, files in os.walk(root):  # symlinks to folders are not followed
        depth = len(Path(folder).relative_to(root).parts)
        dirs[:] = [] if depth >= MAX_DEPTH else [d for d in dirs if not d.startswith(".") and d != "node_modules"]
        found += [(Path(folder) / f).relative_to(root).as_posix() for f in files if not f.startswith(".")]
        if len(found) > limit or time.monotonic() > deadline:  # a sparse tree of many folders is not walked forever
            return sorted(found[:limit]), True
    return sorted(found), False
