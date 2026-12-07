import json

import pytest
from claude_agent_sdk import ResultMessage, SystemMessage
from claude_agent_sdk.types import StreamEvent

from conversation import build_options, resolve_start_mode, to_events


def write_settings(path, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"permissions": {"defaultMode": mode}}))


def test_requested_mode_is_used(tmp_path):
    assert resolve_start_mode("plan", tmp_path, tmp_path / "cfg") == ("plan", None)


def test_forbidden_requested_mode_raises(tmp_path):
    for bad in ["bypassPermissions", "dontAsk", "auto", "nonsense"]:
        with pytest.raises(ValueError):
            resolve_start_mode(bad, tmp_path, tmp_path / "cfg")


def test_no_setting_starts_in_default(tmp_path):
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("default", None)


def test_user_accept_edits_setting_is_used(tmp_path):
    write_settings(tmp_path / "cfg" / "settings.json", "acceptEdits")
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("acceptEdits", None)


def test_user_bypass_setting_is_ignored(tmp_path):
    write_settings(tmp_path / "cfg" / "settings.json", "bypassPermissions")
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("default", "bypassPermissions")


def test_project_local_setting_wins_over_user(tmp_path):
    write_settings(tmp_path / "cfg" / "settings.json", "acceptEdits")
    write_settings(tmp_path / ".claude" / "settings.local.json", "plan")
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("plan", None)


def test_broken_settings_file_is_skipped(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{not json")
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("default", None)


def test_options_use_host_claude_and_all_settings():
    o = build_options(cwd="/tmp", claude_path="/usr/bin/claude", permission_mode="default", resume=None)
    assert str(o.cli_path) == "/usr/bin/claude"
    assert o.setting_sources == ["user", "project", "local"]
    assert o.include_partial_messages is True and o.permission_mode == "default"


def test_text_delta_becomes_text_event():
    e = StreamEvent(uuid="u", session_id="s", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": "hi"}})
    assert to_events(e) == [{"type": "text", "text": "hi"}]


def test_init_becomes_ready_event():
    m = SystemMessage(subtype="init", data={"session_id": "s1", "slash_commands": ["review"]})
    assert to_events(m) == [{"type": "ready", "session_id": "s1", "slash_commands": ["review"]}]


def test_result_event_lists_denied_tools_once():
    m = ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                      session_id="s1", total_cost_usd=0.01, usage={"output_tokens": 3},
                      permission_denials=[{"tool_name": "Bash"}, {"tool_name": "Edit"}, {"tool_name": "Bash"}])
    assert to_events(m) == [{"type": "result", "session_id": "s1", "is_error": False, "error": None,
                             "denied": ["Bash", "Edit"], "usage": {"output_tokens": 3}, "cost_usd": 0.01}]


def test_error_result_carries_message():
    m = ResultMessage(subtype="error_during_execution", duration_ms=1, duration_api_ms=1, is_error=True,
                      num_turns=1, session_id="s1", result=None)
    assert to_events(m)[0]["error"] == "error_during_execution"


def test_other_messages_are_dropped():
    assert to_events(SystemMessage(subtype="status", data={})) == []
