import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

CLAUDE = "claude"

app = FastAPI()
# Blocks DNS rebinding: only local host names may reach the server.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    # Another website open in the same browser must not be able to drive Claude Code.
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
    return await call_next(request)


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=100_000)
    session_id: UUID | None = None


async def run_claude(chat: Chat):
    args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    if chat.session_id:
        args += ["--resume", str(chat.session_id)]
    try:
        process = await asyncio.create_subprocess_exec(
            CLAUDE, *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=16 * 1024 * 1024,  # one JSON event per line, and lines can be large
        )
    except OSError as error:
        yield json.dumps({"type": "result", "is_error": True, "result": str(error)}) + "\n"
        return
    try:
        # stdin, not argv: a message starting with "-" must never be read as an option.
        process.stdin.write(chat.message.encode())
        await process.stdin.drain()
        process.stdin.close()
        async for line in process.stdout:
            yield line.decode(errors="replace")
        await process.wait()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


@app.post("/api/chat")
async def chat(body: Chat):
    return StreamingResponse(run_claude(body), media_type="application/x-ndjson")


static = Path(__file__).parent / "static"
if static.is_dir():
    app.mount("/", StaticFiles(directory=static, html=True))
