import asyncio
import json
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import anyio
from claude_agent_sdk import ClaudeSDKClient, get_session_messages, list_sessions
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from conversation import (build_options, global_config_path, history_parts, is_trusted, resolve_start_mode, to_events,
                          user_config_dir)

CLAUDE_PATH: str | None = None
make_client = ClaudeSDKClient
STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


@asynccontextmanager
async def lifespan(_app):
    global CLAUDE_PATH
    CLAUDE_PATH = shutil.which("claude")
    if CLAUDE_PATH is None:
        raise RuntimeError("claude not found in PATH. Install Claude Code first.")
    yield


class SameOriginOnly:
    """Another website open in the same browser must not be able to drive Claude Code or read its data."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin and urlsplit(origin).netloc != headers.get("host"):
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1008})
                response = JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


app = FastAPI(lifespan=lifespan)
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
    found = list_sessions(directory=str(require_folder(cwd)), limit=100)
    return [{"id": s.session_id, "title": (s.custom_title or s.summary or s.first_prompt or "Untitled")[:120],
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


async def refuse(ws: WebSocket, message: str, code: int = 1008):
    await ws.send_json({"type": "error", "message": message})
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
            await ws.send_json({"type": "notice", "text": line})


async def run_turn(ws: WebSocket, client, text: str, turn: dict):
    """One turn: query, then forward events until the SDK's response ends (it must be drained, even after Stop)."""
    try:
        await client.query(text)
        async for sdk_message in client.receive_response():
            for event in to_events(sdk_message):
                if event["type"] == "result":
                    turn["finished"] = True
                    event["stopped"] = turn["stopped"]
                await ws.send_json(event)
        if not turn["finished"]:
            await ws.send_json({"type": "error", "message": "Claude Code ended the turn without a result"})
    except Exception as exc:
        await refuse(ws, str(exc) or type(exc).__name__, 1011)


@app.websocket("/api/ws")
async def conversation(ws: WebSocket):
    await ws.accept()
    client = None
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

        client = make_client(build_options(cwd=str(cwd), claude_path=CLAUDE_PATH, permission_mode=mode, resume=resume,
                                           on_stderr=on_stderr))
        try:
            await client.connect()
        except Exception as exc:
            return await refuse(ws, str(exc) or type(exc).__name__, 1011)
        await ws.send_json({"type": "started", "cwd": str(cwd), "permission_mode": mode, "ignored_setting": ignored})
        tasks.add(asyncio.create_task(forward_notices(ws, notices)))

        # This coroutine keeps reading the browser while a turn runs, so Stop and a closed tab are seen at once.
        turn = None
        while True:
            message = await receive_json(ws)
            if message is None:
                await ws.send_json({"type": "error", "message": "invalid message: expected a JSON object"})
                continue
            running = turn is not None and not turn["task"].done()
            if message.get("type") == "stop":
                if running and not turn["stopped"] and not turn["finished"]:
                    turn["stopped"] = True
                    try:
                        await client.interrupt()
                    except Exception as exc:
                        await ws.send_json({"type": "error", "message": f"could not stop: {exc}"})
                continue
            if message.get("type") != "message":
                await ws.send_json({"type": "error", "message": f"unknown message type: {message.get('type')}"})
                continue
            text = message.get("text")
            if not isinstance(text, str) or not 1 <= len(text) <= 100_000:
                await ws.send_json({"type": "error", "message": "text must be 1 to 100000 characters"})
                continue
            if running:
                await ws.send_json({"type": "error", "message": "a reply is already running"})
                continue
            turn = {"stopped": False, "finished": False}
            turn["task"] = asyncio.create_task(run_turn(ws, client, text, turn))
            tasks.add(turn["task"])
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        # Shielded: if this handler is itself cancelled, cleanup must still finish.
        with anyio.CancelScope(shield=True):
            await asyncio.gather(*tasks, return_exceptions=True)
            # Closing the tab must not leave a claude process behind.
            if client is not None:
                await client.disconnect()


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True))
