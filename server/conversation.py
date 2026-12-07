"""Everything specific to the Claude Agent SDK: options, start mode, and SDK message -> browser event."""

import json
import os
import sys
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, StreamEvent, SystemMessage

# Never bypassPermissions, dontAsk or auto: Tillerhand must not weaken Claude Code's safety.
ALLOWED_MODES = frozenset({"default", "acceptEdits", "plan"})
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


def build_options(*, cwd: str, claude_path: str, permission_mode: str, resume: str | None) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        cwd=cwd,
        cli_path=claude_path,  # the machine's own claude, never the CLI bundled in the SDK
        permission_mode=permission_mode,
        resume=resume,
        # Explicit: some SDK versions load no settings by default, silently dropping the user's permission rules.
        setting_sources=["user", "project", "local"],
        include_partial_messages=True,
    )


def to_events(message) -> list[dict]:
    if isinstance(message, StreamEvent):
        event = message.event
        delta = event.get("delta") or {}
        if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
            return [{"type": "text", "text": delta["text"]}]
    elif isinstance(message, SystemMessage):
        if message.subtype == "init":
            return [{"type": "ready", "session_id": message.data.get("session_id"),
                     "slash_commands": message.data.get("slash_commands", [])}]
    elif isinstance(message, ResultMessage):
        denied = list(dict.fromkeys(d.get("tool_name") for d in message.permission_denials or []))
        return [{
            "type": "result",
            "session_id": message.session_id,
            "is_error": message.is_error,
            "error": (message.result or message.subtype) if message.is_error else None,
            "denied": denied,
            "usage": message.usage,
            "cost_usd": message.total_cost_usd,
        }]
    return []
