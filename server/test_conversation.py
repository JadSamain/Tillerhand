import base64
import json
import subprocess

import pytest
from claude_agent_sdk import AssistantMessage, SessionMessage, ResultMessage, SystemMessage, TextBlock, ToolResultBlock, ToolUseBlock, UserMessage
from claude_agent_sdk.types import StreamEvent

import conversation
from conversation import (MAX_DIFF, build_options, build_user_message, git_diff, global_config_path, history_parts, is_trusted,
                          list_files, resolve_start_mode, summarize_tool, to_events, tool_output)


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
    assert to_events(m) == [{"type": "ready", "session_id": "s1", "slash_commands": ["review"], "terminal_commands": []}]


def test_ready_leaves_out_terminal_commands():
    m = SystemMessage(subtype="init", data={"session_id": "s1", "slash_commands": ["review", "clear", "my-skill", "__internal"],
                                            "terminal_slash_commands": ["clear"]})
    assert to_events(m)[0]["slash_commands"] == ["review", "my-skill"]


def test_ready_lists_terminal_commands():
    m = SystemMessage(subtype="init", data={"session_id": "s1", "slash_commands": ["exit"], "terminal_slash_commands": ["exit"]})
    assert to_events(m)[0]["terminal_commands"] == ["exit"]


def test_init_reports_an_allowed_permission_mode():
    m = SystemMessage(subtype="init", data={"session_id": "s1", "permissionMode": "plan"})
    assert to_events(m)[1] == {"type": "mode_changed", "permission_mode": "plan"}
    for other in ["bypassPermissions", ["plan"]]:
        m = SystemMessage(subtype="init", data={"session_id": "s1", "permissionMode": other})
        assert [e["type"] for e in to_events(m)] == ["ready"]


def test_result_event_lists_denied_tools_once():
    m = ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                      session_id="s1", total_cost_usd=0.01, usage={"output_tokens": 3},
                      permission_denials=[{"tool_name": "Bash", "tool_use_id": "t1"}, {"tool_name": "Edit"},
                                          {"tool_name": "Bash", "tool_use_id": "t2"}, "junk"])
    assert to_events(m) == [{"type": "result", "session_id": "s1", "is_error": False, "error": None,
                             "denied": ["Bash", "Edit"], "denied_ids": {"t1": "Bash", "t2": "Bash"},
                             "usage": {"output_tokens": 3}, "cost_usd": 0.01}]


def test_error_result_carries_message():
    m = ResultMessage(subtype="error_during_execution", duration_ms=1, duration_api_ms=1, is_error=True,
                      num_turns=1, session_id="s1", result=None)
    assert to_events(m)[0]["error"] == "error_during_execution"


def test_other_messages_are_dropped():
    assert to_events(SystemMessage(subtype="status", data={})) == []


def test_summaries():
    assert summarize_tool("Bash", {"command": "npm test"}) == "npm test"
    assert summarize_tool("Edit", {"file_path": "/a/b.py", "old_string": "x", "new_string": "y"}) == "/a/b.py"
    assert summarize_tool("Grep", {"pattern": "TODO"}) == "TODO"
    assert summarize_tool("Mystery", {"n": 1, "x": "y"}) == "y"
    assert summarize_tool("Mystery", {}) == ""
    assert len(summarize_tool("Bash", {"command": "x" * 500})) == 200
    assert summarize_tool("Bash", {"command": "a\nb"}) == "a b"


def test_tool_output_truncates():
    out = tool_output("x" * 5000)
    assert out.startswith("x" * 2000) and out.endswith("… (truncated)") and "x" * 2001 not in out
    assert tool_output([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "a\nb"
    assert tool_output(None) == ""


TOOL_USE = AssistantMessage(content=[TextBlock("hi"), ToolUseBlock(id="t1", name="Bash", input={"command": "ls"})], model="m")
TOOL_RESULT = UserMessage(content=[ToolResultBlock(tool_use_id="t1", content="out", is_error=False)])


def test_tool_use_becomes_tool_event():
    assert to_events(TOOL_USE) == [{"type": "tool", "id": "t1", "name": "Bash", "summary": "ls"}]


def test_synthetic_text_is_shown():
    # A local command's output (/context) comes whole in a <synthetic> message, never as stream deltas.
    m = AssistantMessage(content=[TextBlock("## Context Usage")], model="<synthetic>")
    assert to_events(m) == [{"type": "text", "text": "## Context Usage"}]


def test_tool_result_becomes_event():
    assert to_events(TOOL_RESULT) == [{"type": "tool_result", "id": "t1", "is_error": False, "output": "out"}]
    m = UserMessage(content=[ToolResultBlock(tool_use_id="t1", content="out", is_error=None)])
    assert to_events(m)[0]["is_error"] is False


def test_subagent_messages_are_dropped():
    assert to_events(AssistantMessage(content=TOOL_USE.content, model="m", parent_tool_use_id="p")) == []
    assert to_events(UserMessage(content=TOOL_RESULT.content, parent_tool_use_id="p")) == []


def test_options_pass_stderr_callback():
    def f(line):
        pass
    o = build_options(cwd="/tmp", claude_path="/usr/bin/claude", permission_mode="default", resume=None, on_stderr=f)
    assert o.stderr is f


def test_build_options_passes_can_use_tool():
    async def f(name, input, context): ...
    o = build_options(cwd="/tmp", claude_path="/usr/bin/claude", permission_mode="default", resume=None, can_use_tool=f)
    assert o.can_use_tool is f and o.allowed_tools == []


def session_message(type, content, **kw):
    return SessionMessage(type=type, uuid="u", session_id="s", message={"role": type, "content": content}, **kw)


def test_history_parts():
    messages = [
        session_message("user", "hi"),
        session_message("assistant", [{"type": "text", "text": "Let me look"},
                                      {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]),
        session_message("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "a.py"}]),
        SessionMessage(type="assistant", uuid="u", session_id="s", message=None),
        session_message("assistant", [{"type": "tool_use", "id": "t9", "name": "Read", "input": {}}], parent_tool_use_id="t1"),
        session_message("assistant", [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Done"}]),
    ]
    assert history_parts(messages) == [
        {"role": "You", "parts": [{"kind": "text", "text": "hi"}]},
        {"role": "Claude", "parts": [
            {"kind": "text", "text": "Let me look"},
            {"kind": "tool", "id": "t1", "name": "Bash", "summary": "ls", "status": "done", "output": "a.py"},
            {"kind": "text", "text": "Done"}]},
    ]


def test_history_marks_failed_tools_and_skips_garbage():
    messages = [
        session_message("assistant", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "x"}}]),
        session_message("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "boom", "is_error": True},
                                 {"type": "tool_result", "tool_use_id": "unknown", "content": "?"}]),
        session_message("user", 42), session_message("user", [None, "x", {"type": "text"}]),
        session_message("assistant", [{"type": "tool_use", "id": 3, "name": None, "input": "?"}]),
    ]
    assert history_parts(messages) == [{"role": "Claude", "parts": [
        {"kind": "tool", "id": "t1", "name": "Bash", "summary": "x", "status": "error", "output": "boom"}]}]


def test_history_shows_interrupted_turns_as_stopped():
    messages = [
        session_message("user", "count"),
        session_message("assistant", [{"type": "text", "text": "1"}]),
        session_message("user", [{"type": "text", "text": "[Request interrupted by user]"}]),
        session_message("user", "again"),
        session_message("user", "[Request interrupted by user for tool use]"),
    ]
    assert history_parts(messages) == [
        {"role": "You", "parts": [{"kind": "text", "text": "count"}]},
        {"role": "Claude", "parts": [{"kind": "text", "text": "1"}], "stopped": True},
        {"role": "You", "parts": [{"kind": "text", "text": "again"}]},
        {"role": "Claude", "parts": [], "stopped": True},
    ]


def test_history_skips_command_plumbing_and_compact_summaries():
    messages = [
        session_message("user", "<command-name>/model</command-name>"),
        session_message("user", [{"type": "text", "text": "<local-command-stdout>Set model</local-command-stdout>"}]),
        session_message("user", "This session is being continued from a previous conversation that ran out of context."),
        session_message("user", "hi"),
    ]
    assert history_parts(messages) == [{"role": "You", "parts": [{"kind": "text", "text": "hi"}]}]


def test_build_options_passes_model_and_effort():
    o = build_options(cwd="/tmp", claude_path="/usr/bin/claude", permission_mode="default", resume=None, model="sonnet", effort="high")
    assert o.model == "sonnet" and o.effort == "high"
    o = build_options(cwd="/tmp", claude_path="/usr/bin/claude", permission_mode="default", resume=None)
    assert o.model is None and o.effort is None


def test_edit_tool_event_has_path_and_edit():
    edit = {"file_path": "/a/b.py", "old_string": "x", "new_string": "y"}
    m = AssistantMessage(content=[ToolUseBlock(id="t1", name="Edit", input=edit),
                                  ToolUseBlock(id="t2", name="Bash", input={"command": "ls"})], model="m")
    tool, bash = to_events(m)
    assert tool["file_path"] == "/a/b.py" and tool["edit"] == edit
    assert "file_path" not in bash and "edit" not in bash


def test_notebook_edit_uses_notebook_path_and_odd_paths_are_skipped():
    m = AssistantMessage(content=[ToolUseBlock(id="t1", name="NotebookEdit", input={"notebook_path": "/n.ipynb", "new_source": "x"}),
                                  ToolUseBlock(id="t2", name="Write", input={"file_path": 3, "content": "x"})], model="m")
    notebook, write = to_events(m)
    assert notebook["file_path"] == "/n.ipynb" and "file_path" not in write


def test_history_keeps_edits_for_the_files_view():
    edit = {"file_path": "/a/b.py", "old_string": "x", "new_string": "y"}
    messages = [session_message("assistant", [{"type": "tool_use", "id": "t1", "name": "Edit", "input": edit}])]
    part = history_parts(messages)[0]["parts"][0]
    assert part["file_path"] == "/a/b.py" and part["edit"] == edit


PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20).decode()


def test_build_user_message_with_text_file_and_image():
    message = build_user_message("look", [{"type": "text", "name": "notes.md", "text": "hi"},
                                          {"type": "image", "name": "a.png", "media_type": "image/png", "data": PNG}])
    assert message == {"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": [
        {"type": "text", "text": "look\n\n<attached_file name=\"notes.md\">\nhi\n</attached_file>"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}]}}


def test_build_user_message_escapes_names_and_skips_empty_text():
    message = build_user_message("", [{"type": "text", "name": 'a"<b>&.txt', "text": "x"},
                                      {"type": "image", "name": "a.png", "media_type": "image/png", "data": PNG}])
    content = message["message"]["content"]
    assert content[0]["text"] == '<attached_file name="a&quot;&lt;b&gt;&amp;.txt">\nx\n</attached_file>'
    only_image = build_user_message("", [{"type": "image", "name": "a.png", "media_type": "image/png", "data": PNG}])
    assert [b["type"] for b in only_image["message"]["content"]] == ["image"]


def image(size=10, media_type="image/png", name="a.png"):
    data = b"\x89PNG\r\n\x1a\n" + b"x" * (size - 8)
    return {"type": "image", "name": name, "media_type": media_type, "data": base64.b64encode(data).decode()}


def test_build_user_message_uses_the_type_the_bytes_show():
    webp = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 ").decode()
    for data, expected in [(webp, "image/webp"), (base64.b64encode(b"\xff\xd8\xff\xe0").decode(), "image/jpeg"),
                           (base64.b64encode(b"GIF89a").decode(), "image/gif"), (PNG, "image/png")]:
        message = build_user_message("", [{"type": "image", "name": "a.jpg", "media_type": "image/jpeg", "data": data}])
        assert message["message"]["content"][0]["source"]["media_type"] == expected


def test_image_limit_is_on_the_base64_length():
    # The API's 5 MB limit is on the base64 data: 3 932 160 bytes make exactly 5 242 880 characters.
    assert build_user_message("", [image(3_932_160)])["message"]["content"][0]["type"] == "image"
    with pytest.raises(ValueError):
        build_user_message("", [image(3_932_161)])


@pytest.mark.parametrize("attachments", [
    [image(media_type="image/svg+xml")],
    [{**image(), "data": "not base64!"}],
    [image(5_000_001)],
    [{**image(), "data": base64.b64encode(b"random bytes, not an image").decode()}],
    [image()] * 11,
    [image(3_000_000)] * 3,
    [image(name=3)],
    [image(name="")],
    [{"type": "text", "name": "big.txt", "text": "x" * 200_001}],
    [{"type": "text", "name": "a.txt", "text": 3}],
    [{"type": "video", "name": "a.mp4"}],
    ["junk"],
    "junk",
])
def test_build_user_message_refuses(attachments):
    with pytest.raises(ValueError):
        build_user_message("hi", attachments)


def git_init(path):
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    return path


def test_git_diff_of_a_huge_file_is_capped(tmp_path):
    git_init(tmp_path)
    (tmp_path / "big.txt").write_text("x" * (MAX_DIFF * 2))
    text, truncated = git_diff(tmp_path, tmp_path / "big.txt")
    assert len(text) == MAX_DIFF and truncated is True and text.startswith("diff --git")


def test_git_diff_small_is_not_truncated(tmp_path):
    git_init(tmp_path)
    (tmp_path / "a.txt").write_text("hello\n")
    text, truncated = git_diff(tmp_path, tmp_path / "a.txt")
    assert "+hello" in text and truncated is False
    # Before the first commit, a staged file is compared with the index.
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.txt"], check=True)
    (tmp_path / "a.txt").write_text("bye\n")
    text, truncated = git_diff(tmp_path, tmp_path / "a.txt")
    assert "-hello" in text and "+bye" in text and truncated is False


def test_list_files_git_respects_gitignore(tmp_path):
    git_init(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "build").mkdir()
    for name, text in [("a.py", ""), ("sub/b.py", ""), (".gitignore", "secret.env\nbuild/\n"), ("secret.env", "x"),
                       ("build/x", "")]:
        (tmp_path / name).write_text(text)
    assert list_files(tmp_path) == ([".gitignore", "a.py", "sub/b.py"], False)
    assert list_files(tmp_path, limit=2) == ([".gitignore", "a.py"], True)


def test_list_files_keeps_tracked_files_before_untracked_ones(tmp_path):
    git_init(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("")
    subprocess.run(["git", "-C", str(tmp_path), "add", "src/a.py"], check=True)
    (tmp_path / "node_modules").mkdir()
    for i in range(30):
        (tmp_path / "node_modules" / f"m{i}.js").write_text("")
    files, truncated = list_files(tmp_path, limit=10)
    assert "src/a.py" in files and len(files) == 10 and truncated


def test_list_files_without_git_skips_hidden_and_caps(tmp_path):
    for folder in [".hidden", "node_modules", "src"]:
        (tmp_path / folder).mkdir()
    (tmp_path / ".hidden" / "x").write_text("")
    (tmp_path / "node_modules" / "y").write_text("")
    (tmp_path / ".env").write_text("")
    for i in range(30):
        (tmp_path / ("src" if i % 2 else ".") / f"f{i}.txt").write_text("")
    files, truncated = list_files(tmp_path, limit=10)
    assert len(files) == 10 and truncated and files == sorted(files)
    assert not any(f.startswith((".", "node_modules/")) for f in files)
    files, truncated = list_files(tmp_path)
    assert len(files) == 30 and not truncated and "src/f1.txt" in files


def test_history_shows_attached_text_files_by_name():
    text = build_user_message("look", [{"type": "text", "name": "a&b.txt", "text": "x\ny"},
                                       {"type": "text", "name": "empty.txt", "text": ""}])["message"]["content"][0]["text"]
    assert history_parts([session_message("user", [{"type": "text", "text": text}])]) == [{"role": "You", "parts": [
        {"kind": "text", "text": "look"}, {"kind": "file", "name": "a&b.txt"}, {"kind": "file", "name": "empty.txt"}]}]


def test_history_shows_images_as_files():
    image_block = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}
    assert history_parts([session_message("user", [{"type": "text", "text": "see"}, image_block]),
                          session_message("user", [image_block])]) == [
        {"role": "You", "parts": [{"kind": "text", "text": "see"}, {"kind": "file", "name": "image"}]},
        {"role": "You", "parts": [{"kind": "file", "name": "image"}]},
    ]


def test_history_keeps_text_that_only_mentions_attached_file():
    text = 'use <attached_file name="x"> tags'
    assert history_parts([session_message("user", text)]) == [{"role": "You", "parts": [{"kind": "text", "text": text}]}]
