import asyncio
import base64
import json
import os
import subprocess
import sys
import time

import pytest
from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ResultMessage, SDKSessionInfo, SessionMessage, SystemMessage
from claude_agent_sdk.types import StreamEvent, ToolPermissionContext
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import conversation
import main

KEY = "k" * 64
# TestClient's server port is 80: the launch key's cookie is tillerhand_80. websocket_connect sends it too.
client = TestClient(main.app, base_url="http://localhost", cookies={"tillerhand_80": KEY})
# websocket_connect ignores base_url (it joins onto ws://testserver), so give it an allowed host.
WS = "ws://localhost/api/ws"

SCRIPT = [
    SystemMessage(subtype="init", data={"session_id": "s1", "slash_commands": ["review"]}),
    StreamEvent(uuid="u", session_id="s1", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": "hi"}}),
    ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s1"),
]


class FakeClient:
    def __init__(self):
        self.options = None
        self.connected = False
        self.disconnected = False
        self.queries = []
        self.fail_connect = None
        self.fail_query = None
        self.script = SCRIPT
        self.interrupts = 0
        self.blocking = False  # the turn waits after its text until interrupt() releases it
        self.cancelled = False
        self.stderr_lines = []
        self.released = None
        self.connect_stderr = []
        self.interrupt_blocks = False
        self.release_after = 1  # interrupt() releases a blocking turn from this many calls on
        self.modes = []
        self.models = []
        self.permission_calls = []  # [(tool, input)]: the turn asks can_use_tool for each before its result
        self.mode_blocks = False
        self.model_blocks = False  # set_model never returns, like a CLI slow to answer
        self.permission_results = []
        self.unprompted = []  # what Claude Code sends on its own after a turn, as when a background command ends
        self.exits = False  # Claude Code exits after the first turn
        self.sent = asyncio.Queue()
        self.server_info = {"commands": [{"name": "review", "description": "Review the code"}]}

    async def connect(self):
        for line in self.connect_stderr:
            self.options.stderr(line)
        await asyncio.sleep(0.05)
        if self.fail_connect:
            raise self.fail_connect
        self.connected = True

    async def query(self, text):
        if self.fail_query:
            raise self.fail_query
        if not isinstance(text, str):  # an async iterable of user messages, as with attachments
            text = [message async for message in text]
        self.queries.append(text)
        self.sent.put_nowait(text)

    async def receive_messages(self):
        while True:
            await self.sent.get()
            async for message in self.receive_response():
                yield message
            if self.exits:
                return
            for message in self.unprompted:
                yield message

    async def receive_response(self):
        for line in self.stderr_lines:
            self.options.stderr(line)
        await asyncio.sleep(0.05)  # the SDK reads stderr in its own task: give the notices time to go out
        for message in self.script[:-1]:
            yield message
        if self.blocking:
            self.released = self.released or asyncio.Event()
            try:
                await self.released.wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        for call in self.permission_calls:
            async def ask():
                self.permission_results.append(await self.options.can_use_tool(*call, ToolPermissionContext()))
            # Like the SDK: the callback runs in its own task, so cancelling the turn does not cancel it.
            self.callback = asyncio.create_task(ask())
            await asyncio.shield(self.callback)
        for message in self.script[-1:]:
            yield message

    async def interrupt(self):
        self.interrupts += 1
        if self.interrupt_blocks:
            await asyncio.Event().wait()
        if self.interrupts >= self.release_after:
            self.released = self.released or asyncio.Event()
            self.released.set()

    async def get_server_info(self):
        return self.server_info

    async def disconnect(self):
        self.disconnected = True

    async def set_model(self, model=None):
        self.models.append(model)
        if self.model_blocks:
            await asyncio.Event().wait()

    async def set_permission_mode(self, mode):
        self.modes.append(mode)
        if self.mode_blocks:
            await asyncio.Event().wait()


@pytest.fixture
def config_dir(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("claude-config")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    monkeypatch.setattr(conversation, "MANAGED_SETTINGS", path / "managed-settings.json")
    # Every test folder lives under the pytest base temp dir: trust it, as the CLI's trust dialog would.
    trust(path, tmp_path_factory.getbasetemp().resolve())
    return path


def trust(config_dir, *folders):
    projects = {str(f): {"hasTrustDialogAccepted": True} for f in folders}
    (config_dir / ".claude.json").write_text(json.dumps({"projects": projects}))


@pytest.fixture
def fake(monkeypatch, config_dir):
    fake = FakeClient()

    def make_client(options):
        fake.options = options
        return fake

    monkeypatch.setattr(main, "make_client", make_client)
    monkeypatch.setattr(main, "CLAUDE_PATH", "/usr/bin/claude")
    return fake


@pytest.fixture(autouse=True)
def launch_key(monkeypatch):
    monkeypatch.setattr(main, "LAUNCH_KEY", KEY)


def info(**kw):
    return SDKSessionInfo(session_id="x", summary="", **kw)


def test_refuses_foreign_host_and_origin_on_http():
    assert client.get("/api/projects", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/api/projects", headers={"origin": "http://evil.test"}).status_code == 403


def test_refuses_foreign_host_on_websocket():
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://evil.test/api/ws") as ws:
            ws.receive_json()


def test_refuses_foreign_origin_on_websocket():
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(WS, headers={"origin": "http://evil.test"}) as ws:
            ws.receive_json()


def test_requests_without_the_key_are_refused(fake):
    bare = TestClient(main.app, base_url="http://localhost")
    response = bare.get("/api/projects")
    assert response.status_code == 401 and "./tillerhand" in response.text
    # Accepted, then closed: a browser sees a refused handshake as 1006, and the page could not say why.
    with bare.websocket_connect(WS) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 1008 and fake.options is None


# The launcher opens the link from a file:// page, so the browser calls the navigation cross-site.
PAGE = {"sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}


def test_the_key_is_not_passed_on_to_claude():
    # claude, and the commands, hooks and MCP servers it runs, inherit the server's environment.
    check = "import os, main; assert main.LAUNCH_KEY == 'x' * 64 and 'TILLERHAND_TOKEN' not in os.environ"
    subprocess.run([sys.executable, "-c", check], env={**os.environ, "TILLERHAND_TOKEN": "x" * 64}, check=True)


@pytest.mark.parametrize("headers", [{}, {**PAGE, "sec-fetch-site": "cross-site"}, {**PAGE, "sec-fetch-site": "none"}])
def test_token_link_sets_the_cookie_and_hides_the_key(headers):
    response = TestClient(main.app, base_url="http://localhost").get(f"/?token={KEY}", headers=headers, follow_redirects=False)
    assert response.status_code == 200 and KEY not in response.text
    # A page that moves on to / by itself: that navigation starts on this origin, so the Strict cookie goes with it.
    assert '<meta http-equiv="refresh" content="0;url=/">' in response.text and 'href="/"' in response.text
    assert response.headers["referrer-policy"] == "no-referrer" and response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    assert f"tillerhand_80={KEY}" in cookie and "HttpOnly" in cookie and "Path=/" in cookie
    assert "samesite=strict" in cookie.lower()


@pytest.mark.parametrize("headers, token", [
    ({"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"}, KEY),
    ({"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe"}, KEY),
    ({"sec-fetch-site": "cross-site", "sec-fetch-mode": "cors", "sec-fetch-dest": "empty"}, KEY),
    ({"sec-fetch-site": "cross-site", **PAGE}, "0" * 64),
    ({"sec-fetch-site": "cross-site", **PAGE, "origin": "http://evil.test"}, "0" * 64),
])
def test_cross_site_token_link_must_be_a_page_with_the_key(headers, token):
    response = TestClient(main.app, base_url="http://localhost").get(f"/?token={token}", headers=headers, follow_redirects=False)
    assert response.status_code == 403 and "set-cookie" not in response.headers


def test_wrong_key_or_wrong_path_is_refused():
    bare = TestClient(main.app, base_url="http://localhost")
    response = bare.get("/?token=" + "0" * 64, follow_redirects=False)
    assert response.status_code == 401 and "set-cookie" not in response.headers
    response = bare.get(f"/api/projects?token={KEY}", follow_redirects=False)
    assert response.status_code == 401 and "set-cookie" not in response.headers
    assert bare.get("/?token=é", follow_redirects=False).status_code == 401
    cross_site = {"sec-fetch-site": "cross-site", **PAGE}
    assert bare.get(f"/api/projects?token={KEY}", headers=cross_site, follow_redirects=False).status_code == 403


def test_websocket_with_the_key_in_its_address_but_no_cookie_is_refused(fake):
    with pytest.raises(WebSocketDisconnect) as closed:
        with TestClient(main.app, base_url="http://localhost").websocket_connect(f"{WS}?token={KEY}") as ws:
            ws.receive_json()
    assert closed.value.code == 1008 and fake.options is None


def test_cookie_of_another_port_or_launch_is_refused(fake):
    other = TestClient(main.app, base_url="http://localhost", cookies={"tillerhand_8788": KEY})
    assert other.get("/api/projects").status_code == 401
    earlier = TestClient(main.app, base_url="http://localhost", cookies={"tillerhand_80": "0" * 64})
    with pytest.raises(WebSocketDisconnect) as closed:
        with earlier.websocket_connect(WS) as ws:
            ws.receive_json()
    assert closed.value.code == 1008 and fake.options is None


def test_cookie_lets_requests_through(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(main, "list_sessions", lambda: [])
    assert client.get("/api/projects").status_code == 200
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json()["type"] == "started"


def test_full_turn_streams_events(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "started", "cwd": str(tmp_path.resolve()), "permission_mode": "default", "ignored_setting": None,
                                     "model": None, "effort": None, "git": False, "slash_commands": ["review"]}
        ws.send_json({"type": "message", "text": "--help"})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    assert fake.queries == ["--help"] and fake.disconnected
    assert str(fake.options.cli_path) == "/usr/bin/claude"


def test_tilde_and_trailing_slash_paths_work(fake, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": "~/"})
        assert ws.receive_json()["cwd"] == str(tmp_path.resolve())


def test_rejects_bad_start(tmp_path, fake):
    for start in [{"type": "message", "text": "hi"},
                  {"type": "start", "cwd": "relative/dir"},
                  {"type": "start", "cwd": str(tmp_path / "missing")},
                  {"type": "start", "cwd": 42},
                  {"type": "start", "cwd": str(tmp_path), "permission_mode": ["plan"]},
                  {"type": "start", "cwd": str(tmp_path), "permission_mode": "bypassPermissions"}]:
        with client.websocket_connect(WS) as ws:
            ws.send_json(start)
            assert ws.receive_json()["type"] == "error"
    assert fake.connected is False


def test_user_bypass_setting_starts_in_default(tmp_path, fake, config_dir):
    (config_dir / "settings.json").write_text('{"permissions": {"defaultMode": "bypassPermissions"}}')
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        started = ws.receive_json()
    assert started["permission_mode"] == "default" and started["ignored_setting"] == "bypassPermissions"
    assert fake.options.permission_mode == "default"


def test_bad_messages_keep_conversation_alive(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_text("{oops"); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "dance"}); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "message", "text": ""}); assert ws.receive_json()["type"] == "error"
        ws.send_bytes(b"\x00"); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "message", "text": "hi"}); assert ws.receive_json()["type"] == "ready"


def test_connect_failure_reports_error(tmp_path, fake):
    fake.fail_connect = RuntimeError("not logged in")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "error", "message": "not logged in", "ends_turn": True}
    assert fake.disconnected


def test_turn_failure_reports_error(tmp_path, fake):
    fake.fail_query = RuntimeError("claude exited")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        assert ws.receive_json() == {"type": "error", "message": "claude exited", "ends_turn": True}
    assert fake.disconnected


def test_untrusted_folder_asks_for_trust_first(tmp_path, fake, config_dir):
    trust(config_dir)
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "untrusted", "cwd": str(tmp_path.resolve())}
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert fake.options is None and fake.connected is False


def test_trusting_a_folder_starts_it(tmp_path, fake, config_dir):
    trust(config_dir)
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path), "trust": True})
        assert ws.receive_json()["type"] == "started"
    assert fake.connected


def test_folder_under_trusted_parent_starts_directly(tmp_path, fake, config_dir):
    (tmp_path / "repo").mkdir()
    trust(config_dir, tmp_path.resolve())
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path / "repo")})
        assert ws.receive_json()["type"] == "started"


def test_malformed_global_config_means_untrusted(tmp_path, fake, config_dir):
    (config_dir / ".claude.json").write_text("{not json")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json()["type"] == "untrusted"


def test_non_bool_trust_is_refused(tmp_path, fake, config_dir):
    trust(config_dir)
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path), "trust": "yes"})
        assert ws.receive_json()["type"] == "error"
    assert fake.options is None


def test_claude_code_exiting_mid_turn_reports_error(tmp_path, fake):
    fake.script, fake.exits = SCRIPT[:2], True
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        assert [ws.receive_json()["type"] for _ in range(2)] == ["ready", "text"]
        assert ws.receive_json() == {"type": "error", "message": "Claude Code stopped unexpectedly", "ends_turn": True}
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert fake.disconnected


def test_reply_claude_code_starts_on_its_own_is_shown_at_once(tmp_path, fake):
    # A background command that ends makes Claude Code reply unprompted, with a result of its own.
    fake.unprompted = SCRIPT
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        assert ws.receive_json()["type"] == "result"
        assert [ws.receive_json()["type"] for _ in range(4)] == ["ready", "reply_started", "text", "result"]
        fake.unprompted = []
        ws.send_json({"type": "message", "text": "again"})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    assert fake.queries == ["hi", "again"]


def test_stop_works_on_a_reply_claude_code_started(tmp_path, fake):
    fake.unprompted = SCRIPT[:2]  # a long unprompted reply: no result until stopped
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        assert [ws.receive_json()["type"] for _ in range(4)] == ["result", "ready", "reply_started", "text"]
        ws.send_json({"type": "stop"})
        deadline = time.monotonic() + 1
        while fake.interrupts == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
    assert fake.interrupts == 1


def test_closing_tab_mid_turn_disconnects_client(tmp_path, fake):
    async def endless():
        yield SCRIPT[0]
        while True:
            await asyncio.sleep(0.01)
            yield SCRIPT[1]

    fake.receive_response = endless
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        assert ws.receive_json()["type"] == "ready"
    assert fake.disconnected


def start_turn(ws, tmp_path, text="hi"):
    ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
    ws.send_json({"type": "message", "text": text})
    assert [ws.receive_json()["type"] for _ in range(2)] == ["ready", "text"]


def test_stop_interrupts_running_turn(tmp_path, fake):
    fake.blocking = True
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "stop"})
        result = ws.receive_json()
    assert fake.interrupts == 1
    assert result["type"] == "result" and result["stopped"] is True


def test_double_stop_and_late_stop_are_harmless(tmp_path, fake):
    fake.blocking = True
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "stop"}); ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "result"
        ws.send_json({"type": "stop"})
        fake.blocking = False
        ws.send_json({"type": "message", "text": "again"})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    assert fake.interrupts == 1 and fake.queries == ["hi", "again"]


def test_message_during_turn_is_refused(tmp_path, fake):
    fake.blocking = True
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "message", "text": "more"})
        assert ws.receive_json() == {"type": "error", "message": "a reply is already running", "ends_turn": False}
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "result"
    assert fake.queries == ["hi"]


def test_closing_tab_mid_turn_disconnects_promptly(tmp_path, fake):
    fake.blocking = True  # a long, silent tool run: nothing is sent to the browser
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        # Only the browser's close, as uvicorn delivers it; leaving the block would also cancel the app.
        ws.close()
        deadline = time.monotonic() + 1
        while not fake.disconnected and time.monotonic() < deadline:
            time.sleep(0.01)
        assert fake.disconnected and fake.cancelled


def test_stderr_lines_become_notices(tmp_path, fake):
    fake.stderr_lines = ["warning: x", "  "]
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        events = [ws.receive_json() for _ in range(4)]
    assert events[0] == {"type": "notice", "text": "warning: x"}
    assert [e["type"] for e in events] == ["notice", "ready", "text", "result"]


def test_result_has_stopped_false_normally(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        assert ws.receive_json()["stopped"] is False


def test_closing_tab_disconnects_client(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
    assert fake.disconnected


def test_projects_lists_existing_folders_newest_first(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"; a.mkdir(); b.mkdir()
    monkeypatch.setattr(main, "list_sessions", lambda: [
        info(cwd=str(a), last_modified=1), info(cwd=str(b), last_modified=5),
        info(cwd=str(a), last_modified=9), info(cwd=str(tmp_path / "gone"), last_modified=99), info(cwd=None, last_modified=7)])
    assert client.get("/api/projects").json() == [{"path": str(a), "last_used": 9}, {"path": str(b), "last_used": 5}]


def test_server_refuses_to_start_without_claude(monkeypatch):
    monkeypatch.setattr(main.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="claude not found"):
        with TestClient(main.app):
            pass


SESSION_ID = "550e8400-e29b-41d4-a716-446655440000"


def test_sessions_list(tmp_path, monkeypatch):
    calls = []

    def fake_list(**kw):
        calls.append(kw)
        return [SDKSessionInfo(session_id="a", summary="Latest", first_prompt="First", last_modified=1),
                SDKSessionInfo(session_id="e", summary="Sum", last_modified=0),
                SDKSessionInfo(session_id="b", summary="Sum", custom_title="Mine", last_modified=9),
                SDKSessionInfo(session_id="c", summary="", first_prompt="x" * 300, last_modified=5),
                SDKSessionInfo(session_id="d", summary="", last_modified=3)]

    monkeypatch.setattr(main, "list_sessions", fake_list)
    assert client.get("/api/sessions", params={"cwd": str(tmp_path)}).json() == [
        {"id": "b", "title": "Mine", "last_used": 9}, {"id": "c", "title": "x" * 120, "last_used": 5},
        {"id": "d", "title": "Untitled", "last_used": 3}, {"id": "a", "title": "First", "last_used": 1},
        {"id": "e", "title": "Sum", "last_used": 0}]
    assert calls == [{"directory": str(tmp_path.resolve()), "limit": 100, "include_worktrees": False}]
    assert client.get("/api/sessions").status_code == 400
    assert client.get("/api/sessions", params={"cwd": str(tmp_path / "missing")}).status_code == 400


def test_session_messages(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "get_session_messages", lambda session_id, directory: [
        SessionMessage(type="user", uuid="u", session_id=session_id, message={"role": "user", "content": "hi"})]
        if session_id == SESSION_ID else [])
    cwd = {"cwd": str(tmp_path)}
    assert client.get(f"/api/sessions/{SESSION_ID}", params=cwd).json() == [{"role": "You", "parts": [{"kind": "text", "text": "hi"}]}]
    assert client.get("/api/sessions/..x", params=cwd).status_code == 400
    assert client.get("/api/sessions/..%2Fx", params=cwd).status_code in (400, 404)
    assert client.get(f"/api/sessions/{SESSION_ID.replace('5', '6')}", params=cwd).status_code == 404
    assert client.get(f"/api/sessions/{SESSION_ID}", params={"cwd": "relative"}).status_code == 400


def test_sessions_refuse_foreign_origin(tmp_path):
    origin = {"origin": "http://evil.test"}
    assert client.get("/api/sessions", params={"cwd": str(tmp_path)}, headers=origin).status_code == 403
    assert client.get(f"/api/sessions/{SESSION_ID}", params={"cwd": str(tmp_path)}, headers=origin).status_code == 403


def poll(condition, seconds=1):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_stop_does_not_block_the_reader(tmp_path, fake):
    fake.blocking = fake.interrupt_blocks = True
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "stop"}); ws.send_json({"type": "stop"})
        ws.send_json({"type": "message", "text": "more"})
        assert ws.receive_json() == {"type": "error", "message": "a reply is already running", "ends_turn": False}
        assert fake.interrupts == 1  # a Stop while the previous one is still running does nothing
        ws.close()
        assert poll(lambda: fake.disconnected)


def test_stop_again_once_the_interrupt_returned(tmp_path, fake):
    fake.blocking, fake.release_after = True, 2
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "stop"})
        assert poll(lambda: fake.interrupts == 1)
        ws.send_json({"type": "stop"})
        result = ws.receive_json()
    assert fake.interrupts == 2 and result["type"] == "result" and result["stopped"] is True


def test_no_send_after_the_socket_closed(tmp_path, fake):
    fake.fail_query = RuntimeError("claude exited")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        assert ws.receive_json()["ends_turn"] is True
        # The server has closed: a late message and a late warning must not make it send (and raise).
        ws.send_json({"type": "dance"})
        fake.options.stderr("late warning")
        time.sleep(0.2)
    # Leaving the block re-raises any exception that escaped the handler.
    assert fake.disconnected


def test_warnings_from_a_failed_start_come_first(tmp_path, fake):
    fake.connect_stderr = ["Invalid settings file"]
    fake.fail_connect = RuntimeError("claude exited")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "notice", "text": "Invalid settings file"}
        assert ws.receive_json()["type"] == "error"


def test_sec_fetch_site_must_be_same_origin(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "list_sessions", lambda **kw: [])
    url, cwd = "/api/sessions", {"cwd": str(tmp_path)}
    for site, status in [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)]:
        assert client.get(url, params=cwd, headers={"sec-fetch-site": site}).status_code == status, site
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(WS, headers={"sec-fetch-site": "cross-site"}) as ws:
            ws.receive_json()


WRITE = ("Write", {"file_path": "/tmp/x", "content": "hi"})


def pending_request(ws, tmp_path, fake):
    fake.permission_calls = [WRITE]
    start_turn(ws, tmp_path)
    request = ws.receive_json()
    assert request["type"] == "permission_request" and request["tool"] == "Write" and request["summary"] == "/tmp/x"
    return request


def test_options_get_the_broker_callback(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
    assert callable(fake.options.can_use_tool)


def test_permission_round_trip(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        request = pending_request(ws, tmp_path, fake)
        ws.send_json({"type": "permission", "id": request["id"], "allow": True})
        assert ws.receive_json() == {"type": "permission_closed", "id": request["id"], "reason": "answered"}
        assert ws.receive_json()["type"] == "result"
        ws.send_json({"type": "message", "text": "again"})
        assert [ws.receive_json()["type"] for _ in range(2)] == ["ready", "text"]
        request = ws.receive_json()
        ws.send_json({"type": "permission", "id": request["id"], "allow": False})
        assert ws.receive_json()["reason"] == "answered"
        assert ws.receive_json()["type"] == "result"
    allowed, denied = fake.permission_results
    assert isinstance(allowed, PermissionResultAllow) and allowed.updated_input == WRITE[1]
    assert isinstance(denied, PermissionResultDeny)


def test_bad_permission_answer_keeps_turn_running(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        request = pending_request(ws, tmp_path, fake)
        ws.send_json({"type": "permission", "id": request["id"], "allow": "yes"})
        error = ws.receive_json()
        assert error["type"] == "error" and error["ends_turn"] is False and error["permission_id"] == request["id"]
        ws.send_json({"type": "permission", "id": request["id"], "allow": True})
        assert ws.receive_json()["reason"] == "answered"
        assert ws.receive_json()["type"] == "result"
    assert isinstance(fake.permission_results[0], PermissionResultAllow)


def test_mode_change(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "mode", "permission_mode": "acceptEdits"})
        assert ws.receive_json() == {"type": "mode_changed", "permission_mode": "acceptEdits"}
        for bad in ["bypassPermissions", ["plan"], None]:
            ws.send_json({"type": "mode", "permission_mode": bad})
            error = ws.receive_json()
            assert error["type"] == "error" and error["ends_turn"] is False
    assert fake.modes == ["acceptEdits"]


def test_model_change_calls_set_model(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "model", "model": "sonnet"})
        assert ws.receive_json() == {"type": "model_changed", "model": "sonnet"}
    assert fake.models == ["sonnet"]


def test_message_refused_while_the_model_changes(tmp_path, fake):
    fake.model_blocks = True
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "model", "model": "sonnet"})
        ws.send_json({"type": "message", "text": "hi"})
        error = ws.receive_json()
        assert error["type"] == "error" and error["refused_message"] is True and "model" in error["message"]
    assert fake.queries == []


def test_model_change_to_default_sends_none(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path), "model": "opus"}); ws.receive_json()
        ws.send_json({"type": "model", "model": None})
        assert ws.receive_json() == {"type": "model_changed", "model": None}
    assert fake.models == [None]


def test_model_change_refuses_unknown_model(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        for bad in ["gpt", ["opus"], 3]:
            ws.send_json({"type": "model", "model": bad})
            error = ws.receive_json()
            assert error["type"] == "error" and error["ends_turn"] is False
    assert fake.models == []


def test_model_change_refused_while_a_reply_runs(tmp_path, fake):
    fake.blocking = True
    with client.websocket_connect(WS) as ws:
        start_turn(ws, tmp_path)
        ws.send_json({"type": "model", "model": "haiku"})
        assert ws.receive_json() == {"type": "error", "message": "a reply is already running", "ends_turn": False}
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["type"] == "result"
    assert fake.models == []


def test_model_change_failure_is_reported(tmp_path, fake):
    async def broken(model=None):
        raise RuntimeError("no such model")
    fake.set_model = broken
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "model", "model": "opus"})
        assert ws.receive_json()["message"] == "could not change model: no such model"


def test_stop_denies_pending_request(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        request = pending_request(ws, tmp_path, fake)
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "permission_closed", "id": request["id"], "reason": "stopped"}
        assert ws.receive_json()["type"] == "result"
        assert poll(lambda: fake.interrupts == 1)
    assert isinstance(fake.permission_results[0], PermissionResultDeny)


def test_closing_tab_denies_pending_request(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        pending_request(ws, tmp_path, fake)
        ws.close()
        assert poll(lambda: fake.disconnected)
    assert isinstance(fake.permission_results[0], PermissionResultDeny)


def test_mode_change_does_not_block_the_reader(tmp_path, fake):
    fake.mode_blocks = True
    with client.websocket_connect(WS) as ws:
        request = pending_request(ws, tmp_path, fake)
        ws.send_json({"type": "mode", "permission_mode": "acceptEdits"})
        ws.send_json({"type": "permission", "id": request["id"], "allow": True})
        assert ws.receive_json()["reason"] == "answered"
        assert ws.receive_json()["type"] == "result"
        ws.close()
        assert poll(lambda: fake.disconnected)
    assert fake.modes == ["acceptEdits"]


def test_stop_during_a_running_interrupt_still_denies_new_requests(tmp_path, fake):
    fake.interrupt_blocks = True
    with client.websocket_connect(WS) as ws:
        first = pending_request(ws, tmp_path, fake)
        fake.permission_calls.append(WRITE)
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "permission_closed", "id": first["id"], "reason": "stopped"}
        second = ws.receive_json()
        assert second["type"] == "permission_request"
        ws.send_json({"type": "stop"})  # the first interrupt is still running
        assert ws.receive_json() == {"type": "permission_closed", "id": second["id"], "reason": "stopped"}
        assert ws.receive_json()["type"] == "result"
        ws.close()
        assert poll(lambda: fake.disconnected)
    assert fake.interrupts == 1 and all(isinstance(r, PermissionResultDeny) for r in fake.permission_results)


def test_start_with_model_and_effort(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path), "model": "haiku", "effort": "low"})
        started = ws.receive_json()
    assert started["model"] == "haiku" and started["effort"] == "low"
    assert fake.options.model == "haiku" and fake.options.effort == "low"


@pytest.mark.parametrize("info", [{"commands": [{"name": "review"}, {"name": 3}, "junk", {"name": "__remote-workflow"}]}, {"commands": "junk"}, None])
def test_started_lists_commands_before_any_message(tmp_path, fake, info):
    fake.server_info = info
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json()["slash_commands"] == (["review"] if info and info["commands"] != "junk" else [])


@pytest.mark.parametrize("extra", [{"model": "opus --dangerously-skip-permissions"}, {"model": 3}, {"effort": "extreme"}])
def test_start_refuses_unknown_model_or_effort(tmp_path, fake, extra):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path), **extra})
        error = ws.receive_json()
        assert error["type"] == "error" and error["ends_turn"] is True
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert fake.options is None


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True)


def make_repo(path):
    git(path, "init", "-q")
    (path / "a.txt").write_text("one\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-qm", "first")
    return path


def open_folder(monkeypatch, path):
    """As if a conversation had this folder open: /api/diff serves no other."""
    monkeypatch.setitem(main.OPEN_FOLDERS, path.resolve(), 1)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    open_folder(monkeypatch, tmp_path)
    return make_repo(tmp_path)


def test_diff_of_a_changed_file(repo):
    (repo / "a.txt").write_text("two\n")
    response = client.get("/api/diff", params={"cwd": str(repo), "path": "a.txt"})
    assert response.status_code == 200
    assert "-one" in response.json()["diff"] and "+two" in response.json()["diff"]
    absolute = client.get("/api/diff", params={"cwd": str(repo), "path": str(repo / "a.txt")})
    assert absolute.json() == response.json()


def test_diff_of_an_unchanged_file_is_empty(repo):
    assert client.get("/api/diff", params={"cwd": str(repo), "path": "a.txt"}).json() == {"diff": "", "truncated": False}


def test_diff_of_an_untracked_file(repo):
    (repo / "b.txt").write_text("hello\n")
    assert "+hello" in client.get("/api/diff", params={"cwd": str(repo), "path": "b.txt"}).json()["diff"]


def test_diff_of_a_huge_file_says_truncated(repo):
    (repo / "b.txt").write_text("x" * (conversation.MAX_DIFF + 1))
    data = client.get("/api/diff", params={"cwd": str(repo), "path": "b.txt"}).json()
    assert len(data["diff"]) == conversation.MAX_DIFF and data["truncated"] is True


def test_diff_of_an_unknown_file_is_404(repo):
    assert client.get("/api/diff", params={"cwd": str(repo), "path": "nope.txt"}).status_code == 404


def test_diff_refuses_paths_outside_the_folder(repo, tmp_path_factory, monkeypatch):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("secret\n")
    (repo / "link.txt").symlink_to(outside)

    def no_git(*args, **kw):
        raise AssertionError("git must not run")

    monkeypatch.setattr(subprocess, "run", no_git)
    monkeypatch.setattr(subprocess, "Popen", no_git)
    for path in ["../outside.txt", "../../etc/passwd", str(outside), "link.txt", "a\x00b"]:
        assert client.get("/api/diff", params={"cwd": str(repo), "path": path}).status_code == 400, path


def test_diff_refuses_a_directory(repo):
    (repo / "sub").mkdir()
    for path in [".", "sub", str(repo)]:
        assert client.get("/api/diff", params={"cwd": str(repo), "path": path}).status_code == 400, path


def test_diff_only_for_a_folder_open_in_a_conversation(tmp_path, fake, monkeypatch):
    make_repo(tmp_path)
    (tmp_path / "a.txt").write_text("two\n")
    params = {"cwd": str(tmp_path), "path": "a.txt"}
    run = subprocess.run
    calls = []
    popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: calls.append(a) or run(*a, **kw))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: calls.append(a) or popen(*a, **kw))
    # A repository's config can run programs (clean filters) when git diff runs: never for a folder not open.
    response = client.get("/api/diff", params=params)
    assert response.status_code == 403 and calls == []
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        ws.receive_json()
        assert "+two" in client.get("/api/diff", params=params).json()["diff"]
    assert client.get("/api/diff", params=params).status_code == 403


def test_files_endpoint_needs_an_open_folder(tmp_path, fake, monkeypatch):
    make_repo(tmp_path)
    params = {"cwd": str(tmp_path)}

    def no_git(*args, **kw):
        raise AssertionError("git must not run")

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", no_git)
        m.setattr(subprocess, "Popen", no_git)
        assert client.get("/api/files", params=params).status_code == 403
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        ws.receive_json()
        assert client.get("/api/files", params=params).json() == {"files": ["a.txt"], "truncated": False}
    assert client.get("/api/files", params=params).status_code == 403
    assert client.get("/api/files", params={"cwd": "relative"}).status_code == 400


def test_diff_outside_git_is_400(tmp_path, monkeypatch):
    open_folder(monkeypatch, tmp_path)
    (tmp_path / "a.txt").write_text("one\n")
    assert client.get("/api/diff", params={"cwd": str(tmp_path), "path": "a.txt"}).status_code == 400
    assert client.get("/api/diff", params={"cwd": "relative", "path": "a.txt"}).status_code == 400


def test_started_says_git(tmp_path_factory, fake):
    plain = tmp_path_factory.mktemp("plain")
    repo = tmp_path_factory.mktemp("repo")
    git(repo, "init", "-q")
    for folder, expected in [(repo, True), (plain, False)]:
        with client.websocket_connect(WS) as ws:
            ws.send_json({"type": "start", "cwd": str(folder)})
            assert ws.receive_json()["git"] is expected


IMAGE = {"type": "image", "name": "a.png", "media_type": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()}


def test_message_with_attachments_reaches_claude(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "", "attachments": [IMAGE]})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    [sent] = fake.queries
    assert [b["type"] for b in sent[0]["message"]["content"]] == ["image"]


def test_bad_attachment_keeps_conversation_alive(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "look", "attachments": [{**IMAGE, "media_type": "image/svg+xml"}]})
        error = ws.receive_json()
        # refused_message: no reply started, the browser takes the message back
        assert error["type"] == "error" and error["ends_turn"] is False and error["refused_message"] is True
        ws.send_json({"type": "message", "text": "hi"})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    assert fake.queries == ["hi"]


def test_empty_text_needs_attachments(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        for message in [{"text": ""}, {"text": "", "attachments": []}, {"text": "x" * 100_001, "attachments": [IMAGE]}]:
            ws.send_json({"type": "message", **message})
            assert ws.receive_json() == {"type": "error", "message": "text must be 1 to 100000 characters", "ends_turn": False,
                                         "refused_message": True}
    assert fake.queries == []
