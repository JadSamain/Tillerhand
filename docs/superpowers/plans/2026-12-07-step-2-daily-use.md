# Step 2 — Daily Use: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tillerhand is usable all day: Claude Code warnings shown apart, Markdown replies, visible tool activity, a Stop button, and the folder's conversation history with resume.

**Architecture:** The WebSocket handler becomes two concurrent tasks (one reads the browser, one runs the turn) so Stop and tab-close are handled mid-turn. The server keeps translating SDK messages into the JSON protocol (`server/conversation.py`). The UI turns events into an ordered list of *parts* (text, tool) per Claude reply, through a pure reducer tested with Node's built-in test runner.

**Tech Stack:** as step 1, plus `react-markdown` and `remark-gfm` (tables are common in Claude's replies). Node's built-in `node --test` for the reducer (no test framework added).

**Spec:** `docs/superpowers/specs/2026-12-07-tillerhand-etapes-1-4-design.md`, section "Étape 2 — Quotidien" (French). Step 1 code is on `main`.

## Global Constraints

- Everything in step 1's Global Constraints still holds (`docs/superpowers/plans/2026-12-07-step-1-host-claude.md`): 127.0.0.1 only, the machine's `claude` as `cli_path`, explicit `setting_sources`, allowed modes `default`/`acceptEdits`/`plan`, trust check, same-origin on HTTP and WebSocket, English everywhere, commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Markdown: `react-markdown` + `remark-gfm` only. **Never** `rehype-raw` or any raw-HTML rendering; keep react-markdown's default URL sanitising. Links open with `target="_blank" rel="noopener noreferrer"`.
- New HTTP endpoints validate `cwd` with the existing `folder()` helper and go through the same middlewares.
- Branch `step-2-daily-use` (already created from `main`). Never push. Do not commit the untracked `.claude/` folder.

## Protocol additions

Browser → server: `{"type": "stop"}`.

Server → browser:
- `{"type": "notice", "text": str}` — one stderr line from Claude Code.
- `{"type": "tool", "id": str, "name": str, "summary": str}` — a top-level tool call started.
- `{"type": "tool_result", "id": str, "is_error": bool, "output": str}` — `output` at most 2000 characters, cut with `"\n… (truncated)"`.
- `result` gains `"stopped": bool` (true when the user pressed Stop during this turn).
- `ready`: unchanged.

HTTP:
- `GET /api/sessions?cwd=<path>` → `[{"id": str, "title": str, "last_used": int}]`, newest first, at most 100. `title` = `custom_title` or `summary` or `first_prompt` or `"Untitled"`, cut to 120 characters.
- `GET /api/sessions/{id}?cwd=<path>` → `[{"role": "You" | "Claude", "parts": [...]}]`, parts as in the UI model below. Invalid `cwd` → 400; `id` not a UUID → 400; unknown session → 404.

## Review Focus

1. Stop pressed just as the turn ends, or twice → no error, no second `result`, UI back to idle. Test in Task 2.
2. Tab closed during a long, silent tool run → client disconnected within a second, not at the next send. Test in Task 2.
3. Claude's text contains `<img src=x onerror=alert(1)>` or `[x](javascript:alert(1))` → shown inert. Checked in Task 5 (manual, the only UI-render check).
4. A tool prints megabytes (e.g. `cat` of a big file) → the event carries at most 2000 characters. Test in Task 1.
5. A folder with no past conversation → the History panel says so instead of showing an empty box. Checked in Task 5.

---

### Task 1: Event translation for tools and warnings (`server/conversation.py`)

**Files:** Modify `server/conversation.py`, `server/test_conversation.py`.

**Interfaces:**
- `summarize_tool(name: str, input: dict) -> str` — `Bash` → `command`; `Read`/`Write`/`Edit`/`MultiEdit`/`NotebookEdit` → `file_path` (or `notebook_path`); `Grep`/`Glob` → `pattern`; `WebFetch` → `url`; `WebSearch` → `query`; `Task`/`Agent` → `description`; otherwise the first string value, else `""`. Result cut to 200 characters, newlines replaced by spaces.
- `tool_output(content) -> str` — `ToolResultBlock.content` (str, list of `{"type": "text", "text"}` dicts, or None) → text, cut to 2000 characters with `"\n… (truncated)"`.
- `to_events` adds: `AssistantMessage` with `parent_tool_use_id is None` → one `tool` event per `ToolUseBlock` (text blocks stay ignored: text comes from stream deltas); `UserMessage` with `parent_tool_use_id is None` → one `tool_result` event per `ToolResultBlock`. Messages from subagents (`parent_tool_use_id` set) produce nothing.
- `build_options(..., on_stderr: Callable[[str], None] | None = None)` passes `stderr=on_stderr`.

- [ ] **Step 1: Failing tests** in `server/test_conversation.py`:
  - `test_summaries`: `summarize_tool("Bash", {"command": "npm test"}) == "npm test"`, `("Edit", {"file_path": "/a/b.py", ...}) == "/a/b.py"`, `("Grep", {"pattern": "TODO"}) == "TODO"`, `("Mystery", {"n": 1, "x": "y"}) == "y"`, `("Mystery", {}) == ""`, a 500-character command gives 200 characters, `"a\nb"` gives `"a b"`.
  - `test_tool_output_truncates`: `tool_output("x" * 5000)` starts with 2000 `x` and ends with `"… (truncated)"`; `tool_output([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "a\nb"`; `tool_output(None) == ""`.
  - `test_tool_use_becomes_tool_event`: `AssistantMessage(content=[TextBlock("hi"), ToolUseBlock(id="t1", name="Bash", input={"command": "ls"})], model="m")` → `[{"type": "tool", "id": "t1", "name": "Bash", "summary": "ls"}]`.
  - `test_tool_result_becomes_event`: `UserMessage(content=[ToolResultBlock(tool_use_id="t1", content="out", is_error=False)])` → `[{"type": "tool_result", "id": "t1", "is_error": False, "output": "out"}]`; `is_error=None` gives `False`.
  - `test_subagent_messages_are_dropped`: the two messages above with `parent_tool_use_id="p"` → `[]`.
  - `test_options_pass_stderr_callback`: `build_options(..., on_stderr=f).stderr is f`.
- [ ] **Step 2:** `cd server && uv run pytest -q test_conversation.py` → the new tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same command → all pass.
- [ ] **Step 5:** Commit ("Translate tool calls and Claude Code warnings into events").

---

### Task 2: Concurrent conversation loop: Stop, notices, prompt disconnect (`server/main.py`)

**Files:** Modify `server/main.py`, `server/test_main.py`.

**Interfaces:**
- Consumes Task 1.
- After `started`, the handler runs a **reader** (this coroutine) and at most one **turn task** at a time:
  - `message` while a turn runs → `error` "a reply is already running"; otherwise start the turn task (`query` + forward `to_events` until `receive_response()` ends; same "ended without a result" error as step 1; any exception → `error` event, close 1011).
  - `stop` while a turn runs → `await client.interrupt()` once (a second `stop` in the same turn does nothing), and mark the turn stopped; the turn task keeps draining `receive_response()` (the SDK requires it) and its `result` event gets `"stopped": true`. `stop` with no turn running → ignored.
  - Browser disconnect at any time → cancel the turn task, then `client.disconnect()` in `finally`.
  - Every `result` event carries `stopped` (false unless stopped).
- stderr: the handler creates the callback passed as `on_stderr`; it must be safe whether the SDK calls it on the event loop or another thread: `loop.call_soon_threadsafe(queue.put_nowait, line)`, and a small task forwards each line as `notice` while the socket is open. Blank lines are dropped.
- `make_client` fakes now also need `interrupt()`.

- [ ] **Step 1: Failing tests** in `server/test_main.py`. Extend `FakeClient` with `interrupt()` (records calls and releases a blocked script) and a way to script a turn that blocks until released (`asyncio.Event`), plus `options.stderr` access to emit lines:
  - `test_stop_interrupts_running_turn`: start, send message on a blocking fake, send `stop` → `fake.interrupts == 1`; the next events end with a `result` whose `stopped` is `True`.
  - `test_double_stop_and_late_stop_are_harmless`: two `stop`s during a turn → one interrupt; a `stop` after the `result` → no event, no interrupt; the next `message` works.
  - `test_message_during_turn_is_refused`: second `message` while blocked → `error` "a reply is already running"; only one query recorded.
  - `test_closing_tab_mid_turn_disconnects_promptly`: blocking fake that never releases; close the socket; `fake.disconnected` becomes true within 1 second (poll with a short timeout), and the fake's blocked `receive_response()` saw `asyncio.CancelledError`.
  - `test_stderr_lines_become_notices`: the fake calls `options.stderr("warning: x")` during the turn → a `{"type": "notice", "text": "warning: x"}` event arrives before `result`.
  - `test_result_has_stopped_false_normally`: plain turn → `result["stopped"] is False`.
  - Existing step 1 tests keep passing (update the expected `result` shape where they compare it).
- [ ] **Step 2:** `cd server && uv run pytest -q test_main.py` → new tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `cd server && uv run pytest -q` → all pass.
- [ ] **Step 5:** Commit ("Run turns concurrently: Stop, warnings, prompt disconnect").

---

### Task 3: History endpoints (`server/main.py`, `server/conversation.py`)

**Files:** Modify `server/main.py`, `server/conversation.py`, both test files.

**Interfaces:**
- `conversation.history_parts(messages: list[SessionMessage]) -> list[dict]` — returns `[{"role": "You" | "Claude", "parts": [...]}]`: a `user` message whose `message["content"]` is a string, or has text blocks, becomes a `You` entry with one text part; `user` messages holding only `tool_result` blocks are not entries but fill the matching tool part (`status` `"done"` or `"error"`, `output` via `tool_output`); `assistant` messages append to the current `Claude` entry (consecutive assistant messages merge): text blocks → text parts, `tool_use` blocks → tool parts `{"kind": "tool", "id", "name", "summary", "status": "done", "output": ""}`; other block types and messages with `parent_tool_use_id` set are skipped. Unknown shapes are skipped, never raise.
- `main.get_session_messages`, `main.list_sessions`: imported into `main` so tests patch them.
- Endpoints as in "Protocol additions". `list_sessions(directory=str(cwd), limit=100)`.

- [ ] **Step 1: Failing tests:**
  - `test_history_parts` (conversation): a scripted list — user string "hi"; assistant [text "Let me look", tool_use t1 Bash `{"command": "ls"}`]; user [tool_result t1 "a.py"]; assistant [text "Done"] — gives `[{"role": "You", "parts": [{"kind": "text", "text": "hi"}]}, {"role": "Claude", "parts": [{"kind": "text", "text": "Let me look"}, {"kind": "tool", "id": "t1", "name": "Bash", "summary": "ls", "status": "done", "output": "a.py"}, {"kind": "text", "text": "Done"}]}]`. A garbage message (`message=None`) is skipped.
  - `test_sessions_list` (main): patched `list_sessions` returning infos with/without `custom_title`/`summary` → titles, order, `last_used`; `cwd` missing or not a folder → 400.
  - `test_session_messages` (main): patched `get_session_messages` → parts; `id="../x"` → 400; patched to return `[]` for an unknown UUID → 404.
  - `test_sessions_refuse_foreign_origin`: `Origin: http://evil.test` → 403.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** `cd server && uv run pytest -q` → all pass.
- [ ] **Step 5:** Commit ("Add conversation history endpoints").

---

### Task 4: UI — parts, Markdown, activity, Stop, warnings, history

**Files:**
- Create: `web/src/events.js`, `web/src/events.test.js`, `web/src/Markdown.jsx`, `web/src/History.jsx`
- Modify: `web/src/useConversation.js`, `web/src/Thread.jsx`, `web/src/App.jsx`, `web/src/Composer.jsx`, `web/src/style.css`, `web/package.json` (deps `react-markdown`, `remark-gfm`; script `"test": "node --test src/"`), `README.md` (features, `npm test`)

**Interfaces:**
- `events.js`: `applyEvent(messages, event) -> messages` (pure, never mutates). Claude reply = `{role: "Claude", parts: [], error?, denied?, stopped?, done?}`; user = `{role: "You", parts: [{kind: "text", text}]}`. `text` → appended to the last part if it is a text part, else a new text part; `tool` → new tool part `{kind: "tool", id, name, summary, status: "running", output: ""}`; `tool_result` → the tool part with that `id` gets `status` `"error"`/`"done"` and `output`; `result` → `done`, `stopped`, `denied` (array), `error` (not set when `stopped`); `error` → appended to the last Claude reply's `error`, or a new Claude reply if the last entry is not one. Also `addUserMessage(messages, text) -> messages` (user entry + empty Claude reply).
- `events.test.js` (`node:test` + `node:assert`): text deltas merge; text after a tool starts a new text part; tool_result fills the right tool by id; a stopped result has `stopped: true` and no error; an `error` with no Claude reply yet creates one; inputs are not mutated.
- `useConversation(cwd, resumeId)`: uses `applyEvent`; keeps `notices` (array of strings) apart from messages; exposes `stop()` (sends `stop`); when `resumeId` is set, first loads `GET /api/sessions/{resumeId}?cwd=` into `messages`, then opens the socket with `start.resume`. Status stays `busy` until `result` or `error`.
- `Thread`: per message, render parts in order — text parts through `Markdown` (Claude) or plain text (You); tool parts as `<details>` (closed by default) whose summary reads `name · summary` with a running/done/error marker, and whose body is the output in `<pre>`. Stopped replies show "Stopped." in muted style, not as an error.
- `Composer`: while busy, the Send button becomes **Stop** (calls `stop()`); Escape also stops.
- Warnings: below the header, a closed `<details>` "Claude Code warnings (n)" listing `notices`; hidden when there are none.
- `History`: header button "History" opens a panel listing `GET /api/sessions?cwd=` (title, relative date); "No past conversations in this folder." when empty; clicking one resumes it; "New chat" still starts fresh.

- [ ] **Step 1:** Write `events.test.js`; `cd web && npm test` → fails (no `events.js`).
- [ ] **Step 2:** Implement `events.js`; `npm test` → passes.
- [ ] **Step 3:** Implement the components; `cd web && npm run build` → succeeds, no warnings.
- [ ] **Step 4:** Commit ("UI: Markdown, tool activity, Stop, warnings and history").

---

### Task 5: End-to-end check with the real `claude`

No browser here: as in step 1, start the server, drive `ws://localhost:8787/api/ws` from a Python script in `/private/tmp/claude-501/s/867488514194/scratchpad` (run with `uv run --project server python <script>`), cwd = this repo (trusted), then stop the server and leave port 8787 free.

- [ ] **Step 1:** Ask "List the files in this folder with a shell command, then reply with a markdown table of the first three" → events include `tool` (Bash, summary = the command), possibly `tool_result` or a denied tool, text with a table, `result` with `stopped: false`.
- [ ] **Step 2:** Ask "Count slowly from 1 to 200, one number per line"; send `stop` after the first `text` event → `result` arrives with `stopped: true` within a few seconds; then a new message gets a normal reply.
- [ ] **Step 3:** `curl "http://localhost:8787/api/sessions?cwd=$PWD"` lists the session just used; `curl ".../api/sessions/<that id>?cwd=$PWD"` returns its parts; open a new socket with `start.resume = <id>` and ask "What did I ask you first?" → the reply refers to the earlier question.
- [ ] **Step 4:** `cd server && uv run pytest -q` and `cd web && npm test && npm run build` → all pass. Report the observed events; fix and commit anything found.
