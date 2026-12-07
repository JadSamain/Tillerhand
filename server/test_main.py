import pytest
from claude_agent_sdk import ResultMessage, SDKSessionInfo, SystemMessage
from claude_agent_sdk.types import StreamEvent
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main

client = TestClient(main.app, base_url="http://localhost")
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

    async def connect(self):
        if self.fail_connect:
            raise self.fail_connect
        self.connected = True

    async def query(self, text):
        if self.fail_query:
            raise self.fail_query
        self.queries.append(text)

    async def receive_response(self):
        for message in SCRIPT:
            yield message

    async def disconnect(self):
        self.disconnected = True


@pytest.fixture
def config_dir(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("claude-config")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    return path


@pytest.fixture
def fake(monkeypatch, config_dir):
    fake = FakeClient()

    def make_client(options):
        fake.options = options
        return fake

    monkeypatch.setattr(main, "make_client", make_client)
    monkeypatch.setattr(main, "CLAUDE_PATH", "/usr/bin/claude")
    return fake


def info(**kw):
    return SDKSessionInfo(session_id="x", summary="", **kw)


def test_refuses_foreign_host_and_origin_on_http():
    assert client.get("/api/projects", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/api/projects", headers={"origin": "http://evil.test"}).status_code == 403


def test_refuses_foreign_origin_on_websocket():
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(WS, headers={"origin": "http://evil.test"}) as ws:
            ws.receive_json()


def test_full_turn_streams_events(tmp_path, fake):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "started", "cwd": str(tmp_path.resolve()), "permission_mode": "default", "ignored_setting": None}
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
        assert ws.receive_json() == {"type": "error", "message": "not logged in"}
    assert fake.disconnected


def test_turn_failure_reports_error(tmp_path, fake):
    fake.fail_query = RuntimeError("claude exited")
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_json({"type": "message", "text": "hi"})
        assert ws.receive_json() == {"type": "error", "message": "claude exited"}
    assert fake.disconnected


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
