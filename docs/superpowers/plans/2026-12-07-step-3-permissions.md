# Step 3 — Permissions: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When Claude Code needs the user's approval, Tillerhand shows exactly what will happen and lets the user allow or deny it; Claude's questions (`AskUserQuestion`) and plan approval (`ExitPlanMode`) get their own cards; the permission mode can be changed during a conversation.

**Architecture:** A new `server/permissions.py` holds a `PermissionBroker` per conversation: it is the SDK's `can_use_tool` callback, sends a `permission_request` event, and waits for the browser's answer (or a timeout, Stop, or a closed tab, which all deny). `server/main.py` wires it in and routes `permission` and `mode` messages. In the UI a request is a *part* of the Claude reply, like text and tools, rendered by a card per kind.

**Tech Stack:** unchanged (no new dependency).

**Spec:** `docs/superpowers/specs/2026-12-07-tillerhand-etapes-1-4-design.md`, sections "Sécurité" and "Étape 3 — Permissions" (French). Steps 1–2 are on `main`.

## Global Constraints

- Everything in the Global Constraints of steps 1 and 2 still holds (`docs/superpowers/plans/2026-12-07-step-1-host-claude.md`, `…-step-2-daily-use.md`).
- **Nothing runs without an explicit "allow" from the user**, except what the user's own settings or the chosen mode already allow (the SDK only calls `can_use_tool` when a prompt is needed). Do not set `allowed_tools`.
- Every way a request can end without an answer denies it: timeout (`PERMISSION_TIMEOUT = 600` seconds, module constant), Stop, closed tab, server shutdown.
- Modes accepted from the browser, at start or mid-conversation: exactly `ALLOWED_MODES` (`default`, `acceptEdits`, `plan`). After `ExitPlanMode` only `default` or `acceptEdits`.
- An allow always returns `updated_input` (the original input, or the question answers): older Claude Code versions reject an allow without it.
- No "always allow" / `updated_permissions` in this step (nothing is written to the user's settings).
- Branch `step-3-permissions` (already created from `main`). Never push. Do not commit `.claude/`. The user may run Tillerhand on 8787: never touch that port; use 8788 for checks.

## Protocol additions

Browser → server:
- `{"type": "permission", "id": str, "allow": bool, "message"?: str, "mode"?: str, "answers"?: dict}` — `message` (≤ 2000 chars) is passed to Claude with a denial; `mode` is required when allowing `ExitPlanMode` (`default` or `acceptEdits`); `answers` is required when allowing `AskUserQuestion`.
- `{"type": "mode", "permission_mode": str}`.

Server → browser:
- `{"type": "permission_request", "id": str, "tool": str, "kind": "tool" | "question" | "plan", "summary": str, "input": dict, "title": str | null, "description": str | null, "reason": str | null, "blocked_path": str | null}` — `input` is a display copy where every string longer than 50 000 characters is cut with `"\n… (truncated)"`; `reason` is `ToolPermissionContext.decision_reason`.
- `{"type": "permission_closed", "id": str, "reason": "timeout" | "stopped" | "closed"}`.
- `{"type": "mode_changed", "permission_mode": str}`.
- Errors from bad `permission`/`mode` messages: `error` with `ends_turn: false`; the request stays pending.

## Review Focus

1. The user answers a card after it timed out or after Stop → `error` "this request is no longer pending", nothing runs. Test in Task 1.
2. Tab closed while a request is pending → the request is denied, `claude` is disconnected, nothing hangs. Test in Task 2.
3. Two requests pending at once (Claude can call tools in parallel) → each card answers its own request. Test in Task 1.
4. A `Write` of a 5 MB file → the card shows a cut preview, but the allowed write uses the full original content. Test in Task 1.
5. A crafted `permission` message tries `mode: "bypassPermissions"` or `answers` for a question that was not asked → refused, request still pending. Test in Task 1.

---

### Task 1: `PermissionBroker` (`server/permissions.py`)

**Files:** Create `server/permissions.py`, `server/test_permissions.py`.

**Interfaces:**
- `PERMISSION_TIMEOUT: float = 600`.
- `class PermissionBroker:`
  - `__init__(self, send: Callable[[dict], Awaitable[None]], set_mode: Callable[[str], Awaitable[None]], timeout: float = PERMISSION_TIMEOUT)`.
  - `async def can_use_tool(self, tool_name: str, tool_input: dict, context: ToolPermissionContext) -> PermissionResultAllow | PermissionResultDeny` — creates an id (`uuid4().hex`), sends `permission_request` (kind: `"question"` for `AskUserQuestion`, `"plan"` for `ExitPlanMode`, else `"tool"`; `summary` from `conversation.summarize_tool`), waits for the answer with `asyncio.wait_for(…, timeout)`. Timeout → sends `permission_closed` (`timeout`) and denies with message `"No answer in Tillerhand within 10 minutes."`. The pending entry is always removed when it ends.
  - `async def answer(self, message: dict) -> str | None` — validates and resolves; returns an error text (request left pending) or `None`. Errors: unknown/finished id → `"this request is no longer pending"`; `allow` not a bool; `message` not a string or longer than 2000; `ExitPlanMode` allowed without `mode` in `{"default", "acceptEdits"}`; `AskUserQuestion` allowed without valid `answers` (a dict whose keys are exactly some of the asked `question` texts and whose values are a non-empty string or a non-empty list of strings).
  - Results: allow → `PermissionResultAllow(updated_input=tool_input)`; allow `AskUserQuestion` → `updated_input={"questions": tool_input["questions"], "answers": answers}`; allow `ExitPlanMode` → `await set_mode(mode)` first, then the allow with the original input; deny → `PermissionResultDeny(message=user message or "The user denied this in Tillerhand.")`.
  - `async def close_all(self, reason: str)` — denies every pending request (message `"Stopped in Tillerhand."` for `stopped`, `"Tillerhand closed."` otherwise) and sends `permission_closed` with that reason for each.
- `display_input(value) -> Any` — deep copy with strings over 50 000 chars cut.

- [ ] **Step 1: Failing tests** (`server/test_permissions.py`, `pytest` + `asyncio.run` or `anyio`; a `Recorder` collects sent events and set modes; a `ctx()` helper builds `ToolPermissionContext()`):
  - `test_allow_returns_original_input`: request `Bash {"command": "rm -rf build"}`; the sent event has `kind == "tool"`, `summary == "rm -rf build"`; answer `{"id", "allow": True}` → `PermissionResultAllow` with `updated_input == {"command": "rm -rf build"}`.
  - `test_deny_with_and_without_message`: deny → `PermissionResultDeny` message `"The user denied this in Tillerhand."`; deny with `message: "use make clean"` → that message.
  - `test_timeout_denies_and_tells_browser`: broker with `timeout=0.05` → deny, then `permission_closed` `timeout` sent; a late answer → `"this request is no longer pending"`.
  - `test_close_all_denies_every_pending_request`: two parallel requests, `close_all("stopped")` → both denied with `"Stopped in Tillerhand."`, two `permission_closed` events.
  - `test_parallel_requests_resolve_independently`: answer the second allow and the first deny → each gets its own result.
  - `test_bad_answers_keep_request_pending`: `allow: "yes"`, unknown id, `message` of 2001 chars → errors; then a valid answer still resolves it.
  - `test_question_answers`: `AskUserQuestion` input with questions `"Tea or coffee?"` (single) and `"Which days?"` (multiSelect) → `kind == "question"`; answers `{"Tea or coffee?": "Coffee", "Which days?": ["Mon", "Tue"]}` → allow with `updated_input == {"questions": <same>, "answers": <same>}`; answers for an unknown question, an empty string, or a list with a non-string → error, still pending; allow without `answers` → error.
  - `test_plan_approval_switches_mode_first`: `ExitPlanMode {"plan": "1. do x"}` → `kind == "plan"`; allow with `mode: "acceptEdits"` → `set_mode("acceptEdits")` recorded before the result; allow with `mode: "bypassPermissions"` or no mode → error, nothing recorded; deny with message → deny.
  - `test_display_copy_is_cut_but_allow_uses_full_input`: `Write` with 60 000-char content → sent `input["content"]` ends with `"… (truncated)"` and is shorter; the allow's `updated_input["content"]` has all 60 000 chars.
- [ ] **Step 2:** `cd server && uv run pytest -q test_permissions.py` → fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same command → pass.
- [ ] **Step 5:** Commit ("Add the permission broker").

---

### Task 2: Wire permissions and mode changes into the server

**Files:** Modify `server/conversation.py` (`build_options` gains `can_use_tool=None`), `server/main.py`, `server/test_main.py`, `server/test_conversation.py`.

**Interfaces:**
- `build_options(..., can_use_tool=None)` passes it through.
- In the WebSocket handler: one `PermissionBroker(send=…, set_mode=…)` per conversation, created before the client; `set_mode(m)` = `await client.set_permission_mode(m)` then send `mode_changed`. Its `can_use_tool` goes into the options.
- Messages: `permission` → `error_text = await broker.answer(message)`; if not `None`, `send_error(error_text)` (not ending the turn). `mode` → `permission_mode` must be in `ALLOWED_MODES`, else `error` "permission mode not allowed: …"; valid → `set_mode`. Both are accepted while a turn runs.
- Stop: before interrupting, `await broker.close_all("stopped")`.
- Cleanup (`finally`, shielded, before `client.disconnect()`): `await broker.close_all("closed")` (sends are already no-ops on a closed socket).
- Silence the SDK's `CanUseToolShadowedWarning` (auto-approved calls are expected) with `warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)` in `conversation.py`, with a one-line why.
- The fake client gains `set_permission_mode(mode)` (records) and its scripted turns can call `self.options.can_use_tool(...)` and yield a result built from the answer.

- [ ] **Step 1: Failing tests** (`server/test_main.py`):
  - `test_options_get_the_broker_callback`: after start, `fake.options.can_use_tool` is callable.
  - `test_permission_round_trip`: the fake's turn calls `can_use_tool("Write", {...}, ctx)`; the browser receives `permission_request`, answers allow → the fake gets `PermissionResultAllow` and the turn ends with `result`; same with deny → `PermissionResultDeny`.
  - `test_bad_permission_answer_keeps_turn_running`: answer with `allow: "yes"` → `error` with `ends_turn: false`; a valid answer still works.
  - `test_mode_change`: `{"type": "mode", "permission_mode": "acceptEdits"}` → `fake.modes == ["acceptEdits"]` and `mode_changed` event; `"bypassPermissions"` → `error`, no call.
  - `test_stop_denies_pending_request`: pending request, `stop` → `permission_closed` `stopped`, the fake's callback got a deny, `interrupt` called.
  - `test_closing_tab_denies_pending_request`: pending request, close the socket → callback denied, `fake.disconnected` within 1 second.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** `cd server && uv run pytest -q` → all pass.
- [ ] **Step 5:** Commit ("Ask the browser for permissions; change mode mid-conversation").

---

### Task 3: UI — cards and mode selector

**Files:** Create `web/src/PermissionCard.jsx`; modify `web/src/events.js`, `web/src/events.test.js`, `web/src/useConversation.js`, `web/src/Thread.jsx`, `web/src/App.jsx`, `web/src/style.css`, `README.md` (permissions now work, modes, 10-minute timeout).

**Interfaces:**
- `events.js`:
  - `permission_request` → new part `{kind: "permission", id, tool, requestKind: event.kind, summary, input, title, description, reason, blocked_path, state: "pending"}`.
  - `answerPermission(messages, id, state)` → sets that part's `state` (`"allowed"` or `"denied"`); pure.
  - `permission_closed` → part `state` = `"expired"` (timeout) or `"cancelled"` (stopped/closed).
  - On `result` or a turn-ending `error`: parts still `pending` become `"cancelled"`.
  - Tests in `events.test.js`: request adds a pending part after the current text; answer sets state; closed by timeout → expired; result cancels pending parts; inputs not mutated.
- `useConversation`: `answer(id, payload)` sends `{type: "permission", id, ...payload}` and applies `answerPermission`; `setMode(mode)` sends `mode`; `mode` state from `started.permission_mode`, updated on `mode_changed`.
- `PermissionCard({part, onAnswer})` — header: `title` or `"Claude wants to use <tool>"`, `description`/`reason` if any. Body by tool:
  - `Bash`: the command in `<pre>`, plus `input.description` if present.
  - `Edit` / `MultiEdit`: the file path, then for each edit the old text as `-` lines and the new text as `+` lines (no diff library).
  - `Write`: the file path and the content in `<pre>`.
  - other tools: pretty-printed JSON of `input`.
  - Buttons **Allow** / **Deny**; a "Deny with a note" text field sends `message`.
  - `kind === "question"`: one fieldset per question (`header`, `question`), radios or checkboxes (`multiSelect`) from `options` (`label` + `description`), plus an "Other" choice with a text field; **Send answers** (disabled until every question has an answer) and **Dismiss** (deny).
  - `kind === "plan"`: the plan (`input.plan`) through the Markdown component; **Approve, normal mode** (`mode: "default"`), **Approve, accept edits** (`mode: "acceptEdits"`), **Keep planning** (deny, with the optional note).
  - Once not `pending`, the card shows its outcome ("Allowed", "Denied", "Expired after 10 minutes", "Cancelled") and no buttons.
  - A newly pending card never moves the focus to an approving button: if the user is typing in a text field (input, textarea, contenteditable) the focus stays there; otherwise the card container (`tabIndex={-1}`, labelled by its heading) gets the focus. All controls are keyboard reachable.
- Header: a `<select>` "Mode" with Normal (`default`), Accept edits (`acceptEdits`), Plan (`plan`), reflecting `mode`; changing it calls `setMode`. The ignored-setting notice from step 1 stays.
- `Thread` renders permission parts with `PermissionCard`; the "Blocked (no permission)" line stays for denials that never reached the user.

- [ ] **Step 1:** Reducer tests; `cd web && npm test` → fail. **Step 2:** Reducer; `npm test` → pass.
- [ ] **Step 3:** Components; `cd web && npm run build` → succeeds, no warnings.
- [ ] **Step 4:** Commit ("UI: permission, question and plan cards; mode selector").

---

### Task 4: End-to-end check with the real `claude`

No browser: start your own server on **8788** (the uvicorn command from `tillerhand` with `--port 8788`), drive the WebSocket from a Python script in `/private/tmp/claude-501/s/867488514194/scratchpad` (`uv run --project server python <script>`). Use a fresh folder in the scratchpad as `cwd` with `"trust": true`, not this repository. Stop your server at the end.

- [ ] **Step 1 (deny):** "Create a file named probe.txt containing hi" → a `permission_request` for `Write` (or `Bash`); deny → no file; `result` arrives.
- [ ] **Step 2 (allow):** same request → allow → `probe.txt` exists with `hi`.
- [ ] **Step 3 (question):** "Use the AskUserQuestion tool to ask me whether I prefer tea or coffee, then tell me my answer" → `kind: "question"`; answer `Coffee` → the reply mentions coffee.
- [ ] **Step 4 (plan):** start with `permission_mode: "plan"`; "Plan how to add a line 'bye' to probe.txt, then ask to exit plan mode" → `kind: "plan"` with a `plan`; approve with `mode: "acceptEdits"` → `mode_changed` `acceptEdits`, and the edit happens without another request.
- [ ] **Step 5 (mode):** send `mode` `default` → `mode_changed`; `bypassPermissions` → `error`.
- [ ] **Step 6:** `cd server && uv run pytest -q` and `cd web && npm test && npm run build` → all pass. Report the events seen at each step; fix and commit anything found.
