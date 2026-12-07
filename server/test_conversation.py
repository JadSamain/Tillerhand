import json

import pytest
from claude_agent_sdk import ResultMessage, SystemMessage
from claude_agent_sdk.types import StreamEvent

import conversation
from conversation import build_options, global_config_path, is_trusted, resolve_start_mode, to_events


@pytest.fixture(autouse=True)
def managed(tmp_path, monkeypatch):
    path = tmp_path / "managed-settings.json"
    monkeypatch.setattr(conversation, "MANAGED_SETTINGS", path)
    return path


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


def test_non_string_setting_is_ignored(tmp_path):
    write_settings(tmp_path / "cfg" / "settings.json", ["plan"])
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("default", "['plan']")


def test_managed_setting_wins_over_all(tmp_path, managed):
    write_settings(tmp_path / "cfg" / "settings.json", "acceptEdits")
    write_settings(tmp_path / ".claude" / "settings.local.json", "acceptEdits")
    write_settings(managed, "plan")
    assert resolve_start_mode(None, tmp_path, tmp_path / "cfg") == ("plan", None)


def test_global_config_path_follows_config_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert global_config_path() == tmp_path / ".claude.json"
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert global_config_path() == tmp_path / "home" / ".claude.json"


def trust_config(tmp_path, projects):
    path = tmp_path / ".claude.json"
    path.write_text(json.dumps({"projects": projects}))
    return path


def test_trusted_folder_and_its_subfolders(tmp_path):
    config = trust_config(tmp_path, {str(tmp_path / "dev"): {"hasTrustDialogAccepted": True}})
    assert is_trusted(tmp_path / "dev", config)
    assert is_trusted(tmp_path / "dev" / "repo" / "sub", config)
    assert not is_trusted(tmp_path / "other", config)


def test_untrusted_when_config_is_missing_malformed_or_wrong(tmp_path):
    folder = tmp_path / "dev"
    assert not is_trusted(folder, tmp_path / "missing.json")
    (tmp_path / "bad.json").write_text("{not json")
    assert not is_trusted(folder, tmp_path / "bad.json")
    (tmp_path / "list.json").write_text("[]")
    assert not is_trusted(folder, tmp_path / "list.json")
    assert not is_trusted(folder, trust_config(tmp_path, []))
    assert not is_trusted(folder, trust_config(tmp_path, {str(folder): {"hasTrustDialogAccepted": "true"}}))
    assert not is_trusted(folder, trust_config(tmp_path, {str(folder): True}))
    assert not is_trusted(folder, trust_config(tmp_path, {str(folder): {"hasTrustDialogAccepted": False}}))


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
