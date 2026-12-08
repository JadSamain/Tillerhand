"""Everything specific to the Claude Agent SDK: options, start mode, and SDK message -> browser event."""

import json
import os
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

from claude_agent_sdk import (AssistantMessage, CanUseToolShadowedWarning, ClaudeAgentOptions, ResultMessage, StreamEvent,
                              SystemMessage, ToolResultBlock, ToolUseBlock, UserMessage)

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


def to_events(message) -> list[dict]:
    if isinstance(message, StreamEvent):
        event = message.event
        delta = event.get("delta") or {}
        if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
            return [{"type": "text", "text": delta["text"]}]
    elif isinstance(message, SystemMessage):
        if message.subtype == "init":
            events = [{"type": "ready", "session_id": message.data.get("session_id"),
                       "slash_commands": message.data.get("slash_commands", [])}]
            mode = message.data.get("permissionMode")
            if isinstance(mode, str) and mode in ALLOWED_MODES:
                events.append({"type": "mode_changed", "permission_mode": mode})
            return events
    elif isinstance(message, AssistantMessage) and message.parent_tool_use_id is None:
        # Text blocks are skipped: the text already came as stream deltas. Subagents' tool calls are not shown.
        return [{"type": "tool", "id": b.id, "name": b.name, "summary": summarize_tool(b.name, b.input)}
                for b in message.content if isinstance(b, ToolUseBlock)]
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
            elif texts:
                entries.append({"role": "You", "parts": [{"kind": "text", "text": "\n".join(texts)}]})
        elif m.type == "assistant":
            for b in blocks:
                if b.get("type") == "text" and isinstance(b.get("text"), str):
                    claude_parts().append({"kind": "text", "text": b["text"]})
                elif b.get("type") == "tool_use" and isinstance(b.get("id"), str) and isinstance(b.get("name"), str):
                    tool_input = b.get("input") if isinstance(b.get("input"), dict) else {}
                    tools[b["id"]] = {"kind": "tool", "id": b["id"], "name": b["name"],
                                      "summary": summarize_tool(b["name"], tool_input), "status": "done", "output": ""}
                    claude_parts().append(tools[b["id"]])
    return entries
