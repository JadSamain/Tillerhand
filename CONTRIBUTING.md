# Contributing to Tillerhand

Thank you for helping. Tillerhand is small on purpose: Python (FastAPI) in `server/`, React (Vite) in `web/src/`, and the `tillerhand` launcher.

## Run in development

The simplest is the launcher, which rebuilds the interface when its sources change:

```sh
./tillerhand
```

Or run the two halves yourself:

```sh
cd web && npm ci && npm run build
cd server && uv run uvicorn main:app --host 127.0.0.1 --port 8787
```

Without `TILLERHAND_TOKEN` the server makes its own launch key and prints `Tillerhand: open /?token=<key> on this server's address`: open `http://localhost:8787/?token=<key>`.

## Test

```sh
cd server && uv run pytest -q
cd web && npm test && npm run build
```

GitHub runs the same on every push and pull request (Linux with Python 3.10 and 3.13, macOS).

## Changes

- One branch and one pull request per change, with tests for what it does.
- Keep the code small and in the style of the code around it. No new dependency without a good reason.

A change must not weaken any of these:

- No `bypassPermissions`, and no permission check skipped: what Claude Code asks permission for goes to the user.
- The folder trust check before a conversation starts in a folder.
- The same-origin and trusted-host checks, and the server listening on 127.0.0.1 only.
- The launch key: no request reaches the API or the WebSocket without it, and it never appears on a command line.
- Markdown rendered without raw HTML.
- Nothing written to the user's Claude Code settings.
