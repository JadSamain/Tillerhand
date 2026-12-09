import asyncio
import json
import os
import secrets
import shutil
import subprocess
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import anyio
from claude_agent_sdk import ClaudeSDKClient, get_session_messages, list_sessions
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import HTTPConnection
from starlette.websockets import WebSocketState

from conversation import (ALLOWED_MODES, EFFORTS, MODELS, build_options, build_user_message, command_names, git_diff,
                          global_config_path, history_parts, is_git_repo, is_trusted, list_files, resolve_start_mode, to_events,
                          user_config_dir)
from permissions import PermissionBroker

CLAUDE_PATH: str | None = None
make_client = ClaudeSDKClient
STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"
# Folders with a started conversation now, and how many. /api/diff and /api/files run git, and a repository's config can make git
# run programs (clean filters): only in a folder the user opened, and so trusted, where Claude Code runs git anyway.
OPEN_FOLDERS: Counter[Path] = Counter()
# ./tillerhand passes the launch key in the environment, never on a command line where `ps` would show it. Taken out
# once read: claude, and the commands, hooks and MCP servers it runs, inherit this environment.
GIVEN_KEY = os.environ.pop("TILLERHAND_TOKEN", "")
LAUNCH_KEY = GIVEN_KEY or secrets.token_hex(32)


@asynccontextmanager
async def lifespan(_app):
    global CLAUDE_PATH
    CLAUDE_PATH = shutil.which("claude")
    if CLAUDE_PATH is None:
        raise RuntimeError("claude not found in PATH. Install Claude Code first.")
    if not GIVEN_KEY:
        print(f"Tillerhand: open /?token={LAUNCH_KEY} on this server's address", flush=True)
    yield


def cookie_name(port: int) -> str:
    return f"tillerhand_{port}"  # one per port: two Tillerhands in the same browser keep their own


def is_launch_key(value: str) -> bool:
    return secrets.compare_digest(value.encode(), LAUNCH_KEY.encode())


def is_launch_link(scope) -> bool:
    """The link ./tillerhand prints, opened as a page. From the launcher's file:// page the browser calls it cross-site:
    safe to let through, since it must carry the key. An <img>, a fetch or a frame stays refused."""
    if scope["type"] != "http" or scope["method"] != "GET" or scope["path"] != "/":
        return False
    headers = Headers(scope=scope)
    page = headers.get("sec-fetch-mode") == "navigate" and headers.get("sec-fetch-dest") == "document"
    no_metadata = not any(name in headers for name in ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest"))  # curl
    return (page or no_metadata) and is_launch_key(HTTPConnection(scope).query_params.get("token", ""))


class SameOriginOnly:
    """Another website open in the same browser must not be able to drive Claude Code or read its data."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and not is_launch_link(scope):
            headers = Headers(scope=scope)
            origin, site = headers.get("origin"), headers.get("sec-fetch-site")
            # Sec-Fetch-Site also catches requests that carry no Origin, such as an <img> on another site.
            if (origin and urlsplit(origin).netloc != headers.get("host")) or (site and site not in ("same-origin", "none")):
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1008})
                response = JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


class RequireLaunchKey:
    """Other accounts on this machine can reach 127.0.0.1 too: only the browser given this launch's key gets in."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            name = cookie_name(scope["server"][1])
            if is_launch_link(scope):
                # Trade the key for a cookie, then move on to / from this origin: a redirect would keep the cross-site
                # chain, and the Strict cookie would not be sent. The key leaves the address bar.
                page = '<!doctype html><meta http-equiv="refresh" content="0;url=/"><a href="/">Open Tillerhand</a>'
                response = HTMLResponse(page, headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
                response.set_cookie(name, LAUNCH_KEY, httponly=True, samesite="strict")
                return await response(scope, receive, send)
            if not is_launch_key(HTTPConnection(scope).cookies.get(name, "")):
                if scope["type"] == "websocket":
                    # Accepted, then closed: a browser sees a refused handshake as 1006, so a tab from an earlier
                    # launch could not tell the user why. Nothing is read or run before the close.
                    await receive()
                    await send({"type": "websocket.accept"})
                    return await send({"type": "websocket.close", "code": 1008})
                page = "<p>Open Tillerhand with the link <code>./tillerhand</code> printed in your terminal.</p>"
                response = HTMLResponse(page, status_code=401)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


app = FastAPI(lifespan=lifespan)
# The last middleware added runs first: host, then origin, then the launch key.
app.add_middleware(RequireLaunchKey)
app.add_middleware(SameOriginOnly)
# Blocks DNS rebinding: only local host names may reach the server.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.get("/api/projects")
def projects():
    latest: dict[str, int] = {}
    for session in list_sessions():
        if session.cwd:
            latest[session.cwd] = max(latest.get(session.cwd, 0), session.last_modified)
    found = [{"path": path, "last_used": used} for path, used in latest.items() if Path(path).is_dir()]
    return sorted(found, key=lambda p: p["last_used"], reverse=True)[:50]


def require_folder(cwd: str | None) -> Path:
    path = folder(cwd)
    if path is None:
        raise HTTPException(400, "cwd must be the absolute path of an existing folder")
    return path


@app.get("/api/sessions")
def sessions(cwd: str | None = None):
    found = list_sessions(directory=str(require_folder(cwd)), limit=100, include_worktrees=False)
    return [{"id": s.session_id, "title": (s.custom_title or s.first_prompt or s.summary or "Untitled")[:120],
             "last_used": s.last_modified}
            for s in sorted(found, key=lambda s: s.last_modified, reverse=True)]


@app.get("/api/sessions/{session_id}")
def session(session_id: str, cwd: str | None = None):
    directory = str(require_folder(cwd))
    try:
        session_id = str(uuid.UUID(session_id))
    except ValueError:
        raise HTTPException(400, "invalid session id") from None
    messages = get_session_messages(session_id, directory=directory)
    if not messages:
        raise HTTPException(404, "no such conversation in this folder")
    return history_parts(messages)


def require_open_folder(cwd: str | None) -> Path:
    root = require_folder(cwd)
    if not OPEN_FOLDERS[root]:
        raise HTTPException(403, "open this folder in a conversation first")
    return root


@app.get("/api/files")
def files(cwd: str | None = None):
    """The folder's files, for @ mentions. A plain def: FastAPI runs it in a thread, so git never blocks the loop."""
    root = require_open_folder(cwd)
    try:
        found, truncated = list_files(root)
    except subprocess.SubprocessError:
        raise HTTPException(500, "git failed") from None
    return {"files": found, "truncated": truncated}


@app.get("/api/diff")
def diff(cwd: str | None = None, path: str | None = None):
    root = require_open_folder(cwd)
    try:
        target = (root / (path or "")).resolve()  # an absolute path replaces root; symlinks are followed
    except (OSError, ValueError):
        target = None
    # Checked before git runs: nothing outside the folder is ever read.
    if not path or target is None or not target.is_relative_to(root):
        raise HTTPException(400, "path must be inside the folder")
    if target.is_dir():  # a folder, "." included, would give a whole tree's diff
        raise HTTPException(400, "path must be a file")
    if not is_git_repo(root):
        raise HTTPException(400, "not a git repository")
    try:
        text, truncated = git_diff(root, target)
        return {"diff": text, "truncated": truncated}
    except FileNotFoundError:
        raise HTTPException(404, "no such file") from None
    except subprocess.SubprocessError:
        raise HTTPException(500, "git failed") from None


async def receive_json(ws: WebSocket) -> dict | None:
    """Next browser message as a dict, or None if it is not a JSON object."""
    message = await ws.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    try:
        data = json.loads(message.get("text") or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def is_open(ws: WebSocket) -> bool:
    return ws.application_state == WebSocketState.CONNECTED and ws.client_state == WebSocketState.CONNECTED


async def send(ws: WebSocket, event: dict):
    # A turn or a late warning may still be finishing after the socket closed: drop what it sends.
    if is_open(ws):
        await ws.send_json(event)


async def send_error(ws: WebSocket, message: str, ends_turn: bool = False, **extra):
    """ends_turn tells the browser the reply is over (a refused request leaves a running reply running)."""
    await send(ws, {"type": "error", "message": message, "ends_turn": ends_turn, **extra})


async def refuse(ws: WebSocket, message: str, code: int = 1008):
    await send_error(ws, message, ends_turn=True)
    if is_open(ws):
        await ws.close(code)


def folder(text) -> Path | None:
    if not isinstance(text, str):
        return None
    try:
        path = Path(text).expanduser()
    except RuntimeError:  # ~unknownuser
        return None
    return path.resolve() if path.is_absolute() and path.is_dir() else None


async def forward_notices(ws: WebSocket, notices: asyncio.Queue):
    while True:
        line = (await notices.get()).rstrip()
        if line.strip():
            await send(ws, {"type": "notice", "text": line})


# Events that mean Claude Code is replying; "ready" and "mode_changed" also come with every turn's start.
REPLY_EVENTS = {"text", "tool", "tool_result"}


def new_turn() -> dict:
    return {"stopped": False, "interrupt": None}


async def read_replies(ws: WebSocket, client, state: dict):
    """The one reader of Claude Code's output, for the whole conversation.

    Claude Code also replies on its own, with a result of its own, when a background command ends:
    reading one response per message would leave that reply, and every later one, a message behind.
    """
    try:
        async for sdk_message in client.receive_messages():
            for event in to_events(sdk_message):
                if event["type"] == "result":
                    turn, state["turn"] = state["turn"], None
                    event["stopped"] = bool(turn and turn["stopped"])
                elif event["type"] in REPLY_EVENTS and state["turn"] is None:
                    state["turn"] = new_turn()
                    await send(ws, {"type": "reply_started"})
                await send(ws, event)
        await refuse(ws, "Claude Code stopped unexpectedly", 1011)
    except Exception as exc:
        await refuse(ws, str(exc) or type(exc).__name__, 1011)


async def send_query(ws: WebSocket, client, prompt: str | dict):
    """prompt: the text, or one user message with attachments (the SDK takes those as an async iterable)."""
    async def one_message():
        yield prompt

    try:
        await client.query(prompt if isinstance(prompt, str) else one_message())
    except Exception as exc:
        await refuse(ws, str(exc) or type(exc).__name__, 1011)


async def interrupt(ws: WebSocket, client):
    try:
        await client.interrupt()
    except Exception as exc:
        await send_error(ws, f"could not stop: {exc}")


@app.websocket("/api/ws")
async def conversation(ws: WebSocket):
    await ws.accept()
    client = broker = opened = None
    tasks: set[asyncio.Task] = set()
    try:
        start = await receive_json(ws)
        if not start or start.get("type") != "start":
            return await refuse(ws, "the first message must be start")
        cwd = folder(start.get("cwd"))
        if cwd is None:
            return await refuse(ws, "cwd must be the absolute path of an existing folder")
        resume, requested = start.get("resume"), start.get("permission_mode")
        if not all(v is None or isinstance(v, str) for v in (resume, requested)):
            return await refuse(ws, "resume and permission_mode must be strings")
        model, effort = start.get("model"), start.get("effort")
        if model is not None and model not in MODELS:
            return await refuse(ws, f"model must be one of {', '.join(MODELS)}")
        if effort is not None and effort not in EFFORTS:
            return await refuse(ws, f"effort must be one of {', '.join(EFFORTS)}")
        trust = start.get("trust", False)
        if not isinstance(trust, bool):
            return await refuse(ws, "trust must be true or false")
        # Like the CLI's trust dialog: a folder's hooks and allow rules apply only once the user trusts it.
        if not trust and not is_trusted(cwd, global_config_path()):
            await ws.send_json({"type": "untrusted", "cwd": str(cwd)})
            return await ws.close(1008)
        try:
            mode, ignored = resolve_start_mode(requested, cwd, user_config_dir())
        except ValueError as exc:
            return await refuse(ws, str(exc))

        loop = asyncio.get_running_loop()
        notices: asyncio.Queue[str] = asyncio.Queue()

        def on_stderr(line: str):
            # The SDK may call this from another thread; asyncio queues are not thread-safe.
            loop.call_soon_threadsafe(notices.put_nowait, line)

        async def set_mode(new_mode: str):
            await client.set_permission_mode(new_mode)
            await send(ws, {"type": "mode_changed", "permission_mode": new_mode})

        async def change_mode(new_mode: str):
            try:
                await set_mode(new_mode)
            except Exception as exc:
                await send_error(ws, f"could not change mode: {exc}")

        async def change_model(new_model: str | None):
            try:
                await client.set_model(new_model)
            except Exception as exc:
                return await send_error(ws, f"could not change model: {exc}")
            await send(ws, {"type": "model_changed", "model": new_model})

        broker = PermissionBroker(send=lambda event: send(ws, event), set_mode=set_mode)
        client = make_client(build_options(cwd=str(cwd), claude_path=CLAUDE_PATH, permission_mode=mode, resume=resume,
                                           on_stderr=on_stderr, can_use_tool=broker.can_use_tool, model=model, effort=effort))
        # Forwarding starts before connect(): warnings often explain why Claude Code failed to start.
        tasks.add(asyncio.create_task(forward_notices(ws, notices)))
        try:
            await client.connect()
        except Exception as exc:
            return await refuse(ws, str(exc) or type(exc).__name__, 1011)
        # Open before started is sent: the browser asks /api/files as soon as it gets it.
        OPEN_FOLDERS[cwd] += 1
        opened = cwd
        await send(ws, {"type": "started", "cwd": str(cwd), "permission_mode": mode, "ignored_setting": ignored,
                        "model": model, "effort": effort, "git": await asyncio.to_thread(is_git_repo, cwd),
                        "slash_commands": command_names(await client.get_server_info())})
        state = {"turn": None, "model_change": None}  # the reply running now, if any: from the user's message or started by Claude Code
        tasks.add(asyncio.create_task(read_replies(ws, client, state)))

        # This coroutine keeps reading the browser while a turn runs, so Stop and a closed tab are seen at once.
        while True:
            message = await receive_json(ws)
            if message is None:
                await send_error(ws, "invalid message: expected a JSON object")
                continue
            turn = state["turn"]
            running = turn is not None
            if message.get("type") == "stop":
                # Every Stop denies what is pending, even while an earlier interrupt is still running.
                if running:
                    await broker.close_all("stopped")
                # In its own task, so the browser is still read (a closed tab seen) while Claude Code stops.
                if running and (turn["interrupt"] is None or turn["interrupt"].done()):
                    turn["stopped"] = True
                    turn["interrupt"] = asyncio.create_task(interrupt(ws, client))
                    tasks.add(turn["interrupt"])
                continue
            if message.get("type") == "permission":
                error_text = await broker.answer(message)
                if error_text is not None:
                    # The id lets the browser put that card back to pending, with the error on it.
                    request_id = message.get("id")
                    await send_error(ws, error_text, permission_id=request_id if isinstance(request_id, str) else None)
                continue
            if message.get("type") == "mode":
                new_mode = message.get("permission_mode")
                if not isinstance(new_mode, str) or new_mode not in ALLOWED_MODES:
                    await send_error(ws, f"permission mode not allowed: {new_mode}")
                    continue
                # In its own task, like Stop: Claude Code may take a while to answer.
                tasks.add(asyncio.create_task(change_mode(new_mode)))
                continue
            if message.get("type") == "model":
                new_model = message.get("model")  # None: the user's default
                if new_model is not None and new_model not in MODELS:
                    await send_error(ws, f"model must be one of {', '.join(MODELS)}, or null")
                elif running:
                    await send_error(ws, "a reply is already running")
                else:
                    state["model_change"] = asyncio.create_task(change_model(new_model))
                    tasks.add(state["model_change"])
                continue
            if message.get("type") != "message":
                await send_error(ws, f"unknown message type: {message.get('type')}")
                continue
            if running:
                await send_error(ws, "a reply is already running")
                continue
            if state["model_change"] and not state["model_change"].done():
                # Sent with the change in flight, the message could get either model.
                await send_error(ws, "the model is still changing: send again in a moment", refused_message=True)
                continue
            text, attachments = message.get("text"), message.get("attachments")
            # With attachments the text may be empty.
            if not isinstance(text, str) or not (0 if attachments else 1) <= len(text) <= 100_000:
                # refused_message: no reply started (none is running); the browser takes the message back.
                await send_error(ws, "text must be 1 to 100000 characters", refused_message=True)
                continue
            # Built (and so checked) before the turn starts: a refused attachment starts nothing.
            try:
                prompt = build_user_message(text, attachments) if attachments else text
            except ValueError as exc:
                await send_error(ws, str(exc), refused_message=True)
                continue
            state["turn"] = new_turn()
            # In its own task, so the browser is still read while Claude Code takes the message.
            tasks.add(asyncio.create_task(send_query(ws, client, prompt)))
    except WebSocketDisconnect:
        pass
    finally:
        # Shielded: if this handler is itself cancelled, cleanup must still finish.
        if opened is not None:
            OPEN_FOLDERS[opened] -= 1
            if OPEN_FOLDERS[opened] <= 0:
                del OPEN_FOLDERS[opened]
        with anyio.CancelScope(shield=True):
            # First: a request left unanswered is denied, never left hanging (sends are no-ops once closed).
            if broker is not None:
                await broker.close_all("closed")
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            # Closing the tab must not leave a claude process behind.
            if client is not None:
                await client.disconnect()


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True))
