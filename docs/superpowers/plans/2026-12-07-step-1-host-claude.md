# Step 1 — Use the Machine's Claude Code: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tillerhand runs directly on the machine (no Docker), drives the user's own `claude` through the Claude Agent SDK over one WebSocket per conversation, and lets the user pick the working folder.

**Architecture:** FastAPI server on `127.0.0.1:8787`. `server/conversation.py` holds everything SDK-specific (options, start mode, SDK message → browser event translation). `server/main.py` holds HTTP/WebSocket plumbing and security. The React UI is split into components and talks only the JSON event protocol below, never SDK types.

**Tech Stack:** Python ≥ 3.10 with `uv`, FastAPI, `uvicorn[standard]`, `claude-agent-sdk==0.2.190`, pytest; React 19 + Vite 7.

**Spec:** `docs/superpowers/specs/2026-12-07-tillerhand-etapes-1-4-design.md` (French). This plan covers its "Lancement", "Transport", "Sécurité" and "Étape 1" sections.

## Global Constraints

- Server listens on `127.0.0.1:8787` only.
- `claude` comes from the user's `PATH` (`shutil.which("claude")`) and is always passed as `cli_path`. Never use the CLI bundled in the SDK.
- Every SDK client gets `setting_sources=["user", "project", "local"]` explicitly.
- Allowed permission modes: exactly `default`, `acceptEdits`, `plan`. Never send anything else to the SDK.
- Trusted hosts: `localhost`, `127.0.0.1`. Any request (HTTP, any method, or WebSocket) whose `Origin` header is present and whose netloc differs from `Host` is refused.
- Code, comments, UI text, README, commit messages: English. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No new dependency beyond those listed here.
- Work on branch `step-1-host-claude` (already created). Never push.

## Browser ↔ server protocol (step 1 subset)

Browser → server, JSON over `ws://localhost:8787/api/ws`:
- `{"type": "start", "cwd": str, "resume"?: str, "permission_mode"?: str}` — must be the first message.
- `{"type": "message", "text": str}` — 1 to 100 000 characters.

Server → browser:
- `{"type": "started", "cwd": str, "permission_mode": str, "ignored_setting": str | null}`
- `{"type": "ready", "session_id": str, "slash_commands": list[str]}` (from the SDK `init` system message)
- `{"type": "text", "text": str}` (streamed delta)
- `{"type": "result", "session_id": str, "is_error": bool, "error": str | null, "denied": list[str], "usage": dict | null, "cost_usd": float | null}`
- `{"type": "error", "message": str}`

## Review Focus

1. User types `~/Developer/foo` or a path with a trailing slash → it works (expand `~`, normalise). Test in Task 2.
2. User closes the tab while Claude is answering → the SDK client is disconnected, no orphan `claude` process. Test in Task 2.
3. `claude` fails to start or is not signed in (`connect()` raises) → the browser gets an `error` event, the server keeps running. Test in Task 2.
4. Browser sends invalid JSON or an unknown `type` mid-conversation → `error` event, conversation continues. Test in Task 2.
5. A folder in the recent list was deleted since → it is not listed. Test in Task 2.

---

### Task 1: SDK layer (`server/conversation.py`) and uv project

**Files:**
- Create: `server/pyproject.toml`, `server/uv.lock` (generated), `server/conversation.py`, `server/test_conversation.py`
- Delete: `server/requirements.txt`

**Interfaces:**
- Produces:
  - `ALLOWED_MODES: frozenset[str]` = `{"default", "acceptEdits", "plan"}`
  - `resolve_start_mode(requested: str | None, cwd: Path, config_dir: Path) -> tuple[str, str | None]` — returns `(mode, ignored_setting)`. Raises `ValueError` if `requested` is not `None` and not in `ALLOWED_MODES`. When `requested` is `None`: read `permissions.defaultMode` from, in priority order, `cwd/.claude/settings.local.json`, `cwd/.claude/settings.json`, `config_dir/settings.json`; first file that defines it wins; missing or unreadable JSON files are skipped. Allowed value → `(value, None)`; other value → `("default", value)`; none → `("default", None)`.
  - `user_config_dir() -> Path` — `Path(os.environ["CLAUDE_CONFIG_DIR"])` if set, else `Path.home() / ".claude"`.
  - `build_options(*, cwd: str, claude_path: str, permission_mode: str, resume: str | None) -> ClaudeAgentOptions` — sets `cwd`, `cli_path`, `permission_mode`, `resume`, `setting_sources=["user", "project", "local"]`, `include_partial_messages=True`.
  - `to_events(message) -> list[dict]` — SDK message → protocol events: `StreamEvent` whose `event` is a `content_block_delta` with `delta.type == "text_delta"` → `text`; `SystemMessage` subtype `init` → `ready`; `ResultMessage` → `result` (`error` = `result` or `subtype` when `is_error`, else `None`; `denied` = unique `tool_name`s from `permission_denials`, order kept; `cost_usd` = `total_cost_usd`); anything else → `[]`.

- [ ] **Step 1: Create the uv project**

`server/pyproject.toml`: `[project]` name `tillerhand-server`, version `0.1.0`, `requires-python = ">=3.10"`, dependencies `fastapi>=0.115,<1`, `uvicorn[standard]>=0.30,<1`, `claude-agent-sdk==0.2.190`; `[dependency-groups] dev = ["pytest", "httpx"]`. No build system (virtual project). Run `cd server && uv sync` and commit `uv.lock`. Delete `server/requirements.txt`.

- [ ] **Step 2: Write the failing tests in `server/test_conversation.py`**

```python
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
```

`write_settings(path, mode)` is a small test helper that creates parent dirs and writes `{"permissions": {"defaultMode": mode}}`.

- [ ] **Step 3: Run them to verify they fail**

Run: `cd server && uv run pytest -q test_conversation.py`
Expected: FAIL (import error, `conversation` has no such names).

- [ ] **Step 4: Implement the interfaces above in `server/conversation.py`**

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd server && uv run pytest -q test_conversation.py` → all pass.

- [ ] **Step 6: Commit** — `git add server && git commit` ("Add SDK layer: options, start mode, event translation").

---

### Task 2: Server plumbing (`server/main.py`)

**Files:**
- Rewrite: `server/main.py`, `server/test_main.py`

**Interfaces:**
- Consumes: everything Task 1 produces.
- Produces (module-level names tests patch):
  - `CLAUDE_PATH: str | None` — set by the app lifespan from `shutil.which("claude")`; if `None`, the lifespan raises `RuntimeError("claude not found in PATH. Install Claude Code first.")` so uvicorn refuses to start.
  - `make_client: Callable[[ClaudeAgentOptions], Any]` — defaults to `ClaudeSDKClient`. The object must offer `async connect()`, `async query(text)`, `receive_response()` (async iterator of SDK messages), `async disconnect()`.
  - `list_sessions` — imported from `claude_agent_sdk` into `main`'s namespace so tests can patch `main.list_sessions`.
  - `STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"`, mounted at `/` when it exists.
- Security: replace the `@app.middleware("http")` with a pure ASGI middleware covering both `http` and `websocket` scopes, any method: `Origin` present and netloc ≠ `Host` → HTTP 403 JSON `{"detail": "cross-origin request refused"}`, or for a WebSocket, close before accept with code 1008. Keep `TrustedHostMiddleware(allowed_hosts=["localhost", "127.0.0.1"])`.
- `GET /api/projects` → `[{"path": str, "last_used": int}]`: from `list_sessions()` (all projects), group by `cwd`, keep the max `last_modified`, drop entries with no `cwd` or whose `cwd` is not an existing directory, sort by `last_used` descending, at most 50.
- `WS /api/ws`: accept; first message must be `start`, else send `error` and close 1008. `cwd` → `Path(cwd).expanduser()`, must be absolute and an existing directory (else `error` + close 1008); send it back normalised (`str(path.resolve())`). `resolve_start_mode(permission_mode, cwd, user_config_dir())` → `ValueError` gives `error` + close 1008. Build options, `make_client(options)`, `await connect()`; an exception there → `error` event with `str(exc)` and close 1011. Send `started`. Then loop: receive text; invalid JSON, unknown `type`, or a `message` whose `text` is not a 1–100 000 character string → `error` event and keep going; valid `message` → `query(text)`, then forward `to_events(m)` for every `m` in `receive_response()` until it ends. Step 1 handles one turn at a time; concurrent reading (Stop) comes in step 2. `finally`: `await client.disconnect()` whenever a client was created.

- [ ] **Step 1: Write the failing tests in `server/test_main.py`**

A `FakeClient` records calls (`connected`, `queries`, `disconnected`) and its `receive_response()` yields a scripted list: `SystemMessage("init", {...})`, a text-delta `StreamEvent`, a `ResultMessage`. A fixture patches `main.make_client` to return it, sets `main.CLAUDE_PATH = "/usr/bin/claude"`, and `CLAUDE_CONFIG_DIR` to a temp dir. Client: `TestClient(main.app, base_url="http://localhost")`.

```python
def test_refuses_foreign_host_and_origin_on_http():
    assert client.get("/api/projects", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/api/projects", headers={"origin": "http://evil.test"}).status_code == 403

def test_refuses_foreign_origin_on_websocket():
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers={"origin": "http://evil.test"}) as ws:
            ws.receive_json()

def test_full_turn_streams_events(tmp_path, fake):
    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "started", "cwd": str(tmp_path.resolve()), "permission_mode": "default", "ignored_setting": None}
        ws.send_json({"type": "message", "text": "--help"})
        assert [ws.receive_json()["type"] for _ in range(3)] == ["ready", "text", "result"]
    assert fake.queries == ["--help"] and fake.disconnected

def test_tilde_and_trailing_slash_paths_work(fake, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "start", "cwd": "~/"})
        assert ws.receive_json()["cwd"] == str(tmp_path.resolve())

def test_rejects_bad_start(tmp_path, fake):
    for start in [{"type": "message", "text": "hi"},
                  {"type": "start", "cwd": "relative/dir"},
                  {"type": "start", "cwd": str(tmp_path / "missing")},
                  {"type": "start", "cwd": str(tmp_path), "permission_mode": "bypassPermissions"}]:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_json(start)
            assert ws.receive_json()["type"] == "error"
    assert fake.connected is False

def test_user_bypass_setting_starts_in_default(tmp_path, fake, config_dir):
    (config_dir / "settings.json").write_text('{"permissions": {"defaultMode": "bypassPermissions"}}')
    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        started = ws.receive_json()
    assert started["permission_mode"] == "default" and started["ignored_setting"] == "bypassPermissions"
    assert fake.options.permission_mode == "default"

def test_bad_messages_keep_conversation_alive(tmp_path, fake):
    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)}); ws.receive_json()
        ws.send_text("{oops"); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "dance"}); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "message", "text": ""}); assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "message", "text": "hi"}); assert ws.receive_json()["type"] == "ready"

def test_connect_failure_reports_error(tmp_path, fake):
    fake.fail_connect = RuntimeError("not logged in")
    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"type": "start", "cwd": str(tmp_path)})
        assert ws.receive_json() == {"type": "error", "message": "not logged in"}

def test_closing_tab_disconnects_client(tmp_path, fake):
    with client.websocket_connect("/api/ws") as ws:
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
```

`info(**kw)` builds an `SDKSessionInfo` with `session_id="x"`, `summary=""` and the given fields.

- [ ] **Step 2: Run them to verify they fail** — `cd server && uv run pytest -q test_main.py` → FAIL.
- [ ] **Step 3: Implement `server/main.py` to the interfaces above.**
- [ ] **Step 4: Run all server tests** — `cd server && uv run pytest -q` → all pass.
- [ ] **Step 5: Commit** ("Serve the machine's Claude Code over a WebSocket").

---

### Task 3: Run without Docker

**Files:**
- Delete: `Dockerfile`, `compose.yaml`, `.dockerignore`, `workspace/`
- Create: `tillerhand` (executable, bash)
- Modify: `.gitignore` (drop the `workspace` lines, add `.venv/`), `README.md`

`tillerhand` does, in order: `set -euo pipefail`; `cd` to its own directory; for each of `claude`, `uv`, `npm` missing from `PATH` print `tillerhand: <name> not found in PATH` to stderr and exit 1; `npm ci` in `web` if `web/node_modules` is missing; `npm run build` in `web` if `web/dist` is missing or any file in `web/src`, `web/index.html`, `web/package.json` is newer than it; open `http://localhost:8787` in the browser after a short delay in the background (`open` on macOS, `xdg-open` elsewhere, ignore failure); `exec uv run --project server uvicorn main:app --app-dir server --host 127.0.0.1 --port 8787`.

README (English): what Tillerhand is (one paragraph, keep the "not affiliated with Anthropic" line); requirements (Claude Code signed in, `uv`, Node ≥ 20); run `./tillerhand`; stop with Ctrl+C; it uses your own `claude`, settings and sign-in; a `bypassPermissions` default is not honoured, Tillerhand starts in normal mode; actions that need permission are still refused (until roadmap step 3); test with `cd server && uv run pytest -q`; link to `ROADMAP.md`.

- [ ] **Step 1: Make the changes above.**
- [ ] **Step 2: Verify** — `./tillerhand` builds the UI, starts, and `curl -s -o /dev/null -w '%{http_code}' http://localhost:8787/` prints `200`; stop it. Then `PATH=/usr/bin:/bin ./tillerhand` prints `tillerhand: claude not found in PATH` and exits 1.
- [ ] **Step 3: Commit** ("Run on the host instead of Docker").

---

### Task 4: UI split and folder picker

**Files:**
- Modify: `web/src/main.jsx` (entry only: render `<App />`), `web/src/style.css`
- Create: `web/src/App.jsx`, `web/src/useConversation.js`, `web/src/ProjectPicker.jsx`, `web/src/Thread.jsx`, `web/src/Composer.jsx`

**Interfaces:**
- `useConversation(cwd: string | null)` → `{status: "connecting" | "idle" | "busy" | "closed", messages, info, send(text), restart()}`. Opens `` `ws://${location.host}/api/ws` `` when `cwd` is set, sends `start`, closes the socket on unmount or `cwd` change. `info` holds the `started` payload. `messages` items: `{role: "You" | "Claude", text, error?, denied?}`, filled from `text`, `result` and `error` events as the prototype did. `restart()` reconnects with no `resume` (new conversation). A socket that closes unexpectedly sets `status: "closed"` and shows an error on the last reply.
- `ProjectPicker({onPick})`: fetches `/api/projects`, lists them (path, relative "last used"), plus a path input with an Open button; empty list shows only the input.
- `App`: no `cwd` → `ProjectPicker`; otherwise header (cwd, "New chat", "Change folder"), a one-line notice when `info.ignored_setting` is set (`Normal mode: your "<setting>" default is not used in Tillerhand.`), `Thread`, `Composer`. The chosen `cwd` is kept in `localStorage` so a reload reopens it.
- `Thread({messages, busy})` and `Composer({onSend, disabled})` carry over the prototype's rendering and Enter-to-send behaviour (including the IME `isComposing` guard).

- [ ] **Step 1: Implement the components.**
- [ ] **Step 2: Verify the build** — `cd web && npm run build` succeeds with no warnings about missing imports.
- [ ] **Step 3: Commit** ("Split UI into components and add folder picker").

---

### Task 5: End-to-end check with the real `claude`

- [ ] **Step 1:** `./tillerhand`; in the browser: the recent projects list shows real folders; open this repository; send `Reply only: ok`; a reply streams in; reload the page → the same folder reopens; "Change folder" returns to the picker.
- [ ] **Step 2:** Ask Claude to create a file → the reply shows the action as blocked (no file is created).
- [ ] **Step 3:** `cd server && uv run pytest -q` → all pass. Report results; fix anything found, commit.
