# Step 5 — Open-source release: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Only the person who launched Tillerhand can use it (a secret key per launch), anyone can install it with one line, GitHub runs the tests on every push, and the repository is ready for a first public release (`v0.5.0`).

**Architecture:** `./tillerhand` creates a random key and passes it to the server in the environment. A new ASGI middleware in `server/main.py` trades `GET /?token=<key>` for an `HttpOnly` cookie named after the port and refuses every other request without that cookie. The browser opens through a private HTML redirect file, so the key never appears in a command line. A GitHub Actions workflow runs the existing tests; README, CONTRIBUTING and ROADMAP are updated.

**Tech Stack:** unchanged (no new dependency). GitHub Actions: `actions/checkout@v4`, `astral-sh/setup-uv@v6`, `actions/setup-node@v4`.

**Spec:** `docs/superpowers/specs/2026-12-09-tillerhand-etape-5-design.md` (French). Steps 1–4 are on `main`.

## Global Constraints

- Everything in the Global Constraints of steps 1–4 still holds (`docs/superpowers/plans/2026-12-07-step-*.md`, `2026-12-08-step-4-comfort.md`): 127.0.0.1 only, the machine's `claude`, same-origin and trusted-host checks, English in code and commits, commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- The key: 64 lowercase hex characters from `/dev/urandom`, in the environment variable `TILLERHAND_TOKEN`, **never** in any process's arguments. Compared with `secrets.compare_digest`.
- Cookie: name `tillerhand_<port>` (`port` = `scope["server"][1]`), value the key, `HttpOnly; SameSite=Strict; Path=/`. No `Max-Age` (it ends with the browser session).
- The key is accepted from the URL only as `GET /?token=<key>` (path exactly `/`), and the answer is `303` to `/`, so the key leaves the address bar and history.
- Launcher environment variables: `TILLERHAND_PORT` (default `8787`, digits only, else exit 1 with a message) and `TILLERHAND_NO_BROWSER=1` (do not open a browser). Nothing else new.
- CI: `on: [push, pull_request]`, `permissions: contents: read`, no secrets used.
- Branch `step-5-release` (create it from `main`). Never push, never tag, never create a release: the coordinator does those after the user agrees. Do not commit `.claude/`. The user may run Tillerhand on 8787: never touch that port; use 8788.

## Review Focus

1. A WebSocket opened without the cookie, or with another launch's cookie → closed with 1008 before any `claude` client is created. Test in Task 1.
2. `?token=<key>` on any path other than `/` (e.g. `/api/projects?token=<key>`), or a wrong key on `/` → 401, no cookie set. Test in Task 1.
3. Two Tillerhand servers on different ports in the same browser → each keeps its own cookie; logging into one does not log out the other. Test in Task 1 (cookie name depends on the port).
4. The key never shows in `ps` while Tillerhand runs, and the redirect file is readable only by its owner. Checked in Task 5.
5. The server tests pass on Python 3.10 and without a global git identity (CI runners have none). Checked in Task 3.

---

### Task 1: Launch key middleware

**Files:**
- Modify: `server/main.py`
- Test: `server/test_main.py` (and an autouse fixture so the existing tests carry the cookie)

**Interfaces:**
- Produces: `LAUNCH_KEY: str` in `main.py` = `os.environ.get("TILLERHAND_TOKEN")` or, when unset or empty, `secrets.token_hex(32)` (and the lifespan prints `Tillerhand: open /?token=<key> on this server's address` so a developer running uvicorn directly can get in). `cookie_name(port: int) -> str` returns `f"tillerhand_{port}"`. ASGI class `RequireLaunchKey(app)`, added so that it runs **after** `TrustedHostMiddleware` and `SameOriginOnly` (in Starlette the last `add_middleware` is the outermost: add this one first).

- [ ] **Step 1: Failing tests** (use `monkeypatch.setattr(main, "LAUNCH_KEY", "k" * 64)` where a known key helps; `TestClient`'s server port is 80 unless your check shows otherwise, so the cookie is `tillerhand_80`):
  - `test_requests_without_the_key_are_refused`: a fresh `TestClient` without cookie → `GET /api/projects` is 401 with a body containing `./tillerhand`; a WebSocket to `WS` is closed (`WebSocketDisconnect`, code 1008) and `fake.options is None`.
  - `test_token_link_sets_the_cookie_and_hides_the_key`: `GET /?token=<key>` with `follow_redirects=False` → 303, `location == "/"`, `set-cookie` contains `tillerhand_80=<key>`, `HttpOnly`, `SameSite=Strict`, `Path=/`.
  - `test_wrong_key_or_wrong_path_is_refused`: `GET /?token=<other>` → 401 and no `set-cookie`; `GET /api/projects?token=<key>` → 401.
  - `test_cookie_of_another_port_is_refused`: cookie `tillerhand_8788=<key>` on the port-80 client → 401.
  - `test_cookie_lets_requests_through`: with `tillerhand_80=<key>` → `GET /api/projects` 200; the WebSocket gets `started`.
- [ ] **Step 2:** `cd server && uv run pytest -q -k "key or cookie"` → they fail.
- [ ] **Step 3:** Implement. Read the cookie with `starlette.requests.HTTPConnection(scope).cookies`. Refusal: HTTP → `HTMLResponse(status_code=401)` with one short sentence telling the user to open Tillerhand with the link `./tillerhand` printed in their terminal; WebSocket → `{"type": "websocket.close", "code": 1008}`, as `SameOriginOnly` does.
- [ ] **Step 4:** Make the existing tests pass: an autouse fixture in `test_main.py` sets `LAUNCH_KEY` to a known value and puts the matching cookie on the shared `client` (check that `websocket_connect` sends the client's cookies; if not, pass a `cookie` header). Tests that build their own `TestClient` get the cookie too.
- [ ] **Step 5:** `cd server && uv run pytest -q` passes. Commit "Require a secret key per launch".

### Task 2: Launcher

**Files:**
- Modify: `tillerhand`

**Interfaces:**
- Consumes: `TILLERHAND_TOKEN` read by Task 1's `LAUNCH_KEY`.

- [ ] **Step 1:** Port: `port="${TILLERHAND_PORT:-8787}"`, refuse anything that is not digits. Use it in uvicorn's `--port` and in the link.
- [ ] **Step 2:** Key: `TILLERHAND_TOKEN="$(LC_ALL=C tr -dc 0-9a-f </dev/urandom | head -c 64)"`, exported, never passed as an argument.
- [ ] **Step 3:** Redirect file: under `umask 077`, `dir="$(mktemp -d)"`, write `$dir/open.html` with a `<meta http-equiv="refresh" content="0; url=http://localhost:$port/?token=$TILLERHAND_TOKEN">` and the same URL as a link. Print `Tillerhand: http://localhost:$port/?token=…` (the full link) to the terminal. In the background: `sleep 2`; unless `TILLERHAND_NO_BROWSER=1`, run the opener on the **file path**; then `sleep 60` and `rm -rf "$dir"`.
- [ ] **Step 4:** Check: `bash -n tillerhand`; with `TILLERHAND_PORT=abc ./tillerhand` → exits 1 with a message, starts nothing. Commit "Open Tillerhand with a per-launch key, never on a command line".

### Task 3: Continuous integration

**Files:**
- Create: `.github/workflows/tests.yml`

- [ ] **Step 1:** One job `tests`, `strategy.matrix.include`: `{os: ubuntu-latest, python: "3.10"}`, `{os: ubuntu-latest, python: "3.13"}`, `{os: macos-latest, python: "3.13"}`. Steps: checkout; `astral-sh/setup-uv@v6` with `python-version: ${{ matrix.python }}`; `actions/setup-node@v4` with `node-version: 20`, `cache: npm`, `cache-dependency-path: web/package-lock.json`; `uv run pytest -q` in `server`; `npm ci && npm test && npm run build` in `web`.
- [ ] **Step 2:** Check locally what the runners will do:
  - `cd server && GIT_CONFIG_GLOBAL=/dev/null uv run --python 3.10 pytest -q` → passes (uv fetches 3.10 if needed). Fix any test that needs a global git identity (pass `-c user.name=… -c user.email=…`) or any code that needs Python > 3.10.
  - The workflow file parses: `uv run --no-project --with pyyaml python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/tests.yml'))"`.
- [ ] **Step 3:** Commit "Run the tests on GitHub for every push".

### Task 4: README, contributing guide, roadmap

**Files:**
- Modify: `README.md`, `ROADMAP.md`
- Create: `CONTRIBUTING.md`

- [ ] **Step 1: README.**
  - A tests badge for the workflow of Task 3 (`https://github.com/JadSamain/Tillerhand/actions/workflows/tests.yml/badge.svg`), under the title.
  - An "Install" section with the one line `git clone https://github.com/JadSamain/Tillerhand && cd Tillerhand && ./tillerhand`.
  - Under "Run": the link printed in the terminal, `TILLERHAND_PORT` and `TILLERHAND_NO_BROWSER`, and what to do if the page opens in an editor instead of a browser (use the printed link).
  - A "Screenshots" section showing `docs/screenshots/conversation.png`, `docs/screenshots/permission.png` and `docs/screenshots/files-changed.png` (the coordinator adds the images).
  - In the security list, one line on the launch key.
  - Keep "Independent project, not affiliated with Anthropic."
- [ ] **Step 2: CONTRIBUTING.md**, short:
  - how to run in development (the launcher, or uvicorn plus `npm run build`, and the printed key);
  - the test commands;
  - one branch and one pull request per change, with tests;
  - the rules a change must not weaken: no `bypassPermissions` or skipped permission checks, the folder trust check, same-origin and trusted-host checks, the launch key, Markdown without raw HTML, nothing written to the user's Claude Code settings.
- [ ] **Step 3: ROADMAP.md**, step 5: first release `v0.5.0` instead of `v0.1.0`, with one line on why (tags `v0.1`–`v0.4` mark steps 1–4); add the launch key to its list.
- [ ] **Step 4:** Commit "Document install, contributing and the launch key".

### Task 5: End-to-end check

Start the launcher on **8788** without a browser, in the background: `TILLERHAND_PORT=8788 TILLERHAND_NO_BROWSER=1 ./tillerhand`. Stop it at the end (and make sure nothing is left listening on 8788).

- [ ] **Step 1:** The terminal shows the link. `curl -s -o /dev/null -w '%{http_code}' http://localhost:8788/api/projects` → `401`.
- [ ] **Step 2:** `curl -i` on the link → `303`, `location: /`, the cookie; `curl` with that cookie on `/api/projects` → `200`; with `-H 'Origin: http://evil.example'` and the cookie → still refused (403).
- [ ] **Step 3:** Save `ps -axww -o args` to a file, then search it for the key → not found. The redirect file is mode `600` in a `700` folder, and both are gone about 60 s later.
- [ ] **Step 4:** `cd server && uv run pytest -q` and `cd web && npm test && npm run build` pass. Report what each step showed; fix and commit anything found.

### Coordinator steps (not for the implementer)

After review and merge: take the three screenshots in the browser with a demo folder outside the home folder, add them under `docs/screenshots/`, push with the user's agreement and check the CI run, then, after the user confirms, tag `v0.5.0` and create the GitHub release.
