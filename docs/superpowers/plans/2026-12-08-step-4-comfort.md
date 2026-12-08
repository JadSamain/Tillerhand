# Step 4 — Comfort: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The user picks the model and effort for a conversation, sees tokens and an estimated cost under each reply, can review the files Claude changed (as a git diff, or as the edits themselves outside git), can attach images and text files to a message, and gets a completion menu for `/` commands.

**Architecture:** Five independent features on the existing WebSocket protocol. Model and effort are new `start` fields passed to `ClaudeAgentOptions`. Usage and cost already travel in `result`; only the UI changes. Edit tools' `tool` events gain `file_path` and a display copy of the edit; a new `GET /api/diff` returns a git diff for a file inside the folder. Attachments travel in the `message` event and become content blocks of one user message sent with `client.query()`'s async-iterable form. The `/` menu uses the `slash_commands` already in `ready`.

**Tech Stack:** unchanged (no new dependency). `git` is optional: without it, or outside a repository, the files view shows the edits.

**Spec:** `docs/superpowers/specs/2026-12-07-tillerhand-etapes-1-4-design.md`, section "Étape 4 — Confort" (French). Steps 1–3 and the late-reply fix are on `main`.

## Global Constraints

- Everything in the Global Constraints of steps 1, 2 and 3 still holds (`docs/superpowers/plans/2026-12-07-step-*.md`): 127.0.0.1 only, the machine's `claude`, explicit `setting_sources`, allowed modes, trust check, same-origin on HTTP and WebSocket, Markdown without raw HTML, English in code and commits, commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Models offered: exactly the CLI aliases `opus`, `sonnet`, `haiku`, or none (the user's own default). Efforts: exactly `low`, `medium`, `high`, `xhigh`, `max` (the SDK's `EffortLevel`), or none. Anything else in `start` is refused like a bad mode.
- The cost is always labelled "estimated": the user may be on a claude.ai subscription and pay nothing per token.
- `GET /api/diff` only ever runs `git` on a path that resolves (symlinks included) inside `cwd`, with arguments as a list (never a shell), `--no-ext-diff --no-textconv`, a `--` before the path, a 10 s timeout, and output cut at 500 000 characters.
- Attachment limits (module constants in `server/conversation.py`, mirrored in the UI): at most `MAX_ATTACHMENTS = 10`; images `image/png`, `image/jpeg`, `image/gif`, `image/webp` only, each at most `MAX_IMAGE_BYTES = 5_000_000` decoded; text files at most `MAX_TEXT_CHARS = 200_000` each. uvicorn's WebSocket frame limit (16 MiB) must stay above the largest valid message: 10 images of 5 MB would not fit, so also cap the total decoded image size at `MAX_TOTAL_BYTES = 8_000_000` (about 10.7 MB as base64, plus at most 2 MB of text).
- Branch `step-4-comfort` (create it from `main`). Never push. Do not commit `.claude/`. The user may run Tillerhand on 8787: never touch that port; use 8788 for checks.

## Protocol additions

Browser → server:
- `start` gains `"model"?: "opus" | "sonnet" | "haiku"` and `"effort"?: "low" | "medium" | "high" | "xhigh" | "max"`.
- `message` gains `"attachments"?: [{"type": "image", "name": str, "media_type": str, "data": base64 str} | {"type": "text", "name": str, "text": str}]`. With attachments, `text` may be empty (0–100 000 chars); without, it stays 1–100 000.

Server → browser:
- `started` gains `"model": str | null, "effort": str | null, "git": bool` (`git`: `cwd` is inside a git work tree).
- `ready.slash_commands` no longer lists the entries of the init message's `terminal_slash_commands` (they only work in the terminal UI).
- `tool` events for `Edit`, `MultiEdit`, `Write` and `NotebookEdit` gain `"file_path": str` (the full path from the input) and `"edit": dict` (the input's display copy from `permissions.display_input`).
- Errors about attachments: `error` with `ends_turn: false`; nothing is sent to Claude.

HTTP:
- `GET /api/diff?cwd=…&path=…` → `{"diff": str}` (may be empty: no change against `HEAD`). 400 if `cwd` is not a folder, the path is not inside it, or `cwd` is not in a git work tree; 404 if the file does not exist and git knows nothing of it.

## Review Focus

1. `GET /api/diff` with `path=../../etc/passwd`, an absolute path outside `cwd`, or a symlink inside `cwd` pointing outside → 400, and `git` is never run. Test in Task 3.
2. A crafted `message` with an `image/svg+xml` attachment, invalid base64, a 6 MB image, 11 attachments, or a non-string `name` → `error` with `ends_turn: false`, no `query`, and the next valid message works. Test in Task 4.
3. `start` with `model: "opus --dangerously-skip-permissions"` or `effort: "extreme"` → refused, no client created. Test in Task 1.
4. Pasting plain text into the message box still pastes it as text; only pasted files become attachments. Checked in Task 6, step 4.
5. With the `/` menu open, Enter completes the highlighted command instead of sending a half-typed `/re`; with the menu closed, Enter sends as before. Test in Task 5 (helper) and checked in Task 6.

---

### Task 1: Model and effort

**Files:**
- Modify: `server/conversation.py` (`build_options`, new constants), `server/main.py` (`start` handling, `started`)
- Modify: `web/src/useConversation.js`, `web/src/App.jsx`
- Test: `server/test_conversation.py`, `server/test_main.py`

**Interfaces:**
- Produces: `MODELS = ("opus", "sonnet", "haiku")`, `EFFORTS = ("low", "medium", "high", "xhigh", "max")` in `conversation.py`; `build_options(..., model: str | None = None, effort: str | None = None)` passes them as `ClaudeAgentOptions(model=…, effort=…)`, leaving each `None` when not given. `started` carries `model` and `effort` (Task 3 adds `git`).
- `useConversation(cwd, resumeId, { model, effort })`: sends them in `start` when set; a change of either reconnects like a new `attempt`.

- [ ] **Step 1: Failing tests**
  - `test_build_options_passes_model_and_effort`: `build_options(..., model="sonnet", effort="high")` → `.model == "sonnet"`, `.effort == "high"`; without them both `None`.
  - `test_start_with_model_and_effort`: `start` with `model: "haiku", effort: "low"` → `started` has `"model": "haiku", "effort": "low"`; `fake.options.model == "haiku"`.
  - `test_start_refuses_unknown_model_or_effort`: parametrize `{"model": "opus --dangerously-skip-permissions"}`, `{"model": 3}`, `{"effort": "extreme"}` → an `error` with `ends_turn: True`, socket closed, `fake.options is None`.
- [ ] **Step 2:** Run `cd server && uv run pytest -q -k "model or effort"` → the three fail.
- [ ] **Step 3: Server.** Validate in `conversation()` next to `resume`/`permission_mode` with `refuse()`; message text `model must be one of opus, sonnet, haiku` / `effort must be one of low, medium, high, xhigh, max`.
- [ ] **Step 4: UI.** In the header, two `<select>`s next to Mode: "Model" (Default, Opus, Sonnet, Haiku) and "Effort" (Default, Low, Medium, High, Extra high, Max). Kept in `localStorage` (`tillerhand.model`, `tillerhand.effort`; empty = default). They are enabled only while the conversation has no message yet (changing one reconnects); once a message exists they show the conversation's values from `started`, disabled, with `title="Start a new chat to change"`. New chat and resume use the stored values.
- [ ] **Step 5:** `cd server && uv run pytest -q` and `cd web && npm test && npm run build` → pass. Commit "Choose the model and effort for a conversation".

### Task 2: Tokens and estimated cost under each reply

**Files:**
- Create: `web/src/usage.js`, `web/src/usage.test.js`
- Modify: `web/src/events.js` (`result` keeps `usage` and `cost_usd` on the reply), `web/src/Thread.jsx`

**Interfaces:**
- Produces: `formatUsage(usage: object | null, costUsd: number | null) -> string | null` in `usage.js`. Input tokens = `input_tokens + cache_read_input_tokens + cache_creation_input_tokens` (missing keys count 0).

- [ ] **Step 1: Failing tests** (`usage.test.js`):
  - `formatUsage({input_tokens: 1200, cache_read_input_tokens: 3000, output_tokens: 450}, 0.01234)` → `"4,200 tokens in · 450 out · $0.0123 estimated"`.
  - Cost `null` → `"4,200 tokens in · 450 out"`; usage `null` and cost `null` → `null`; cost `0` → `"… · $0.0000 estimated"`.
  - In `events.test.js`: a `result` with `usage` and `cost_usd` → the reply has `usage` and `cost` set.
- [ ] **Step 2:** `cd web && npm test` → they fail.
- [ ] **Step 3:** Implement with `toLocaleString('en-US')` and `toFixed(4)`. Thread shows it as a muted line at the end of a finished reply, `title="Estimated from token counts; a claude.ai subscription is not billed per token"`.
- [ ] **Step 4:** Find out whether `ResultMessage.total_cost_usd` is per turn or a running total for the session (Task 6 step 2 checks it against the real `claude`). If it is a running total, the reply shows the difference from the previous `result`'s cost in this conversation (store the last total in `useConversation`, not in the reducer's replies), and say so in the commit message.
- [ ] **Step 5:** Tests and build pass. Commit "Show tokens and estimated cost under each reply".

### Task 3: Files changed, with their diff

**Files:**
- Modify: `server/conversation.py` (`to_events` for edit tools, `is_git_repo`, `git_diff`), `server/main.py` (`GET /api/diff`, `started.git`)
- Create: `web/src/ChangedFiles.jsx`, `web/src/changedFiles.js`, `web/src/changedFiles.test.js`
- Modify: `web/src/PermissionCard.jsx` (export `ToolBody` for reuse), `web/src/events.js` (keep `file_path` and `edit` on tool parts), `web/src/App.jsx`
- Test: `server/test_conversation.py`, `server/test_main.py`

**Interfaces:**
- Consumes: `display_input(value) -> (copy, cut_paths)` from `server/permissions.py`.
- Produces:
  - `EDIT_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")`; `tool` events for them carry `file_path` (`input["file_path"]`, or `notebook_path` for NotebookEdit) and `edit` (the display copy), only when that path is a string.
  - `is_git_repo(cwd: Path) -> bool`: `git -C cwd rev-parse --is-inside-work-tree` exits 0 with `true`; `False` if git is missing or times out.
  - `git_diff(cwd: Path, path: Path) -> str`: `git -C cwd diff --no-color --no-ext-diff --no-textconv HEAD -- <path>`; if that fails (no commit yet) the same without `HEAD`; if the file is untracked (`git ls-files --error-unmatch` fails) `git diff --no-index … -- /dev/null <path>` (exit code 1 is normal there). Raises `FileNotFoundError` when the file is missing and git has no diff for it.
  - `changedFiles(messages) -> [{path, edits: [{tool, edit, status}]}]` in `changedFiles.js`: every Claude reply's tool parts with a `file_path`, in first-seen order, one entry per path; tools whose status is `error` are left out.

- [ ] **Step 1: Failing server tests**
  - `test_edit_tool_event_has_path_and_edit`: an `AssistantMessage` with a `ToolUseBlock` `Edit` `{file_path: "/a/b.py", old_string: "x", new_string: "y"}` → the `tool` event has `file_path == "/a/b.py"` and `edit == {"file_path": "/a/b.py", "old_string": "x", "new_string": "y"}`; a `Bash` tool event has neither key.
  - `test_diff_of_a_changed_file` (real git in `tmp_path`: `git init`, commit `a.txt` with `one`, then write `two`): `GET /api/diff` → 200, the diff contains `-one` and `+two`.
  - `test_diff_of_an_untracked_file`: a new `b.txt` → the diff contains `+hello`.
  - `test_diff_refuses_paths_outside_the_folder`: parametrize `../outside.txt`, an absolute path outside, a symlink in `cwd` to a file outside → 400; monkeypatch `subprocess.run` to fail the test if called.
  - `test_diff_outside_git_is_400`, `test_started_says_git`: `started.git` is `True` in an initialised repo, `False` in a plain folder.
- [ ] **Step 2:** `cd server && uv run pytest -q -k "diff or edit_tool or git"` → they fail.
- [ ] **Step 3: Server.** `path` may be relative (to `cwd`) or absolute; resolve it with `strict=False` and require `resolved.is_relative_to(cwd.resolve())`. Sync endpoint (FastAPI runs it in a thread), like `/api/sessions`.
- [ ] **Step 4: Failing UI tests** (`changedFiles.test.js`): two Edits on `a.py` and one Write on `b.py` across two replies → `[{path: 'a.py', edits: [2 items]}, {path: 'b.py', edits: [1]}]`; an Edit with status `error` is left out; a reply with no edit tools → `[]`.
- [ ] **Step 5: UI.** A header button "Files changed (N)", shown when N > 0, toggles a panel in place of the thread (like History). The panel lists the paths (shown relative to `cwd` when inside it). Opening one shows the `git_diff` result (`started.git` true and the path inside `cwd`) in a `<pre>`, colouring lines starting with `+`/`-` with the existing diff classes; otherwise, or if the request fails, its edits rendered with `ToolBody` from `PermissionCard.jsx`, with a line saying why ("Not a git repository: showing Claude's edits." / "Outside this folder: showing Claude's edits."). The diff is fetched each time the file is opened (it changes as Claude works).
- [ ] **Step 6:** Tests and build pass. Commit "List the files Claude changed, with their diff".

### Task 4: Attachments (images and text files)

**Files:**
- Modify: `server/conversation.py` (`build_user_message`, limits), `server/main.py` (`message` handling, `send_query`)
- Create: `web/src/attachments.js`, `web/src/attachments.test.js`
- Modify: `web/src/Composer.jsx`, `web/src/useConversation.js` (`send(text, attachments)`), `web/src/events.js` (`addUserMessage(messages, text, names = [])`), `web/src/Thread.jsx`
- Test: `server/test_conversation.py`, `server/test_main.py`

**Interfaces:**
- Produces:
  - `build_user_message(text: str, attachments: list) -> dict` in `conversation.py`: the SDK user message `{"type": "user", "message": {"role": "user", "content": [blocks]}, "parent_tool_use_id": None}`. Blocks: first one `text` block with the message text followed, for each text attachment, by `\n\n<attached_file name="NAME">\nTEXT\n</attached_file>` (`NAME` with `"`, `<`, `>`, `&` escaped); then one `{"type": "image", "source": {"type": "base64", "media_type": …, "data": …}}` per image, in order. Raises `ValueError` with a user-facing message on any invalid attachment (limits in Global Constraints; decode with `base64.b64decode(data, validate=True)`; `name` a string of 1–255 chars).
  - `send_query(ws, client, text, attachments)`: without attachments `client.query(text)` as now; with attachments `client.query(one_message())`, where `one_message` is an async generator yielding `build_user_message(...)`.
  - `readAttachment(file: File) -> Promise<{type, name, media_type?, data?, text?}>` in `attachments.js`, rejecting with a user-facing `Error` (unsupported type, too large, binary text: contains `\u0000`). `checkTotal(list) -> string | null` returns the error for too many or too large in total.

- [ ] **Step 1: Failing server tests**
  - `test_build_user_message_with_text_file_and_image`: text `"look"`, a text file `notes.md` with `"hi"` and a PNG → content is `[{"type": "text", "text": "look\n\n<attached_file name=\"notes.md\">\nhi\n</attached_file>"}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": DATA}}]`.
  - `test_build_user_message_refuses`: parametrize `image/svg+xml`, `data: "not base64!"`, 5 000 001 decoded bytes, 11 attachments, images over 8 000 000 bytes in total, `name: 3`, a text over 200 000 chars, an unknown `type` → `ValueError`.
  - `test_message_with_attachments_reaches_claude`: the fake's `query` records an async iterable; the test reads it and finds one message with an image block.
  - `test_bad_attachment_keeps_conversation_alive`: invalid attachment → `error` `ends_turn: False`, `fake.queries == []`; then a plain message → `ready`, `text`, `result`.
  - `test_empty_text_needs_attachments`: `text: ""` without attachments → the existing length error.
- [ ] **Step 2:** `cd server && uv run pytest -q -k "attach or build_user_message or empty_text"` → they fail.
- [ ] **Step 3: Server.** Build the message (which validates it) before setting `state["turn"]`, so a refused message starts no turn; a valid message while a reply runs still gets "a reply is already running". Extend `FakeClient.query` in `test_main.py` to accept an async iterable: it drains it and records the list of messages in `fake.queries`.
- [ ] **Step 4: Failing UI tests** (`attachments.test.js`, with `new File([...], name, {type})`): a PNG → `{type: 'image', media_type: 'image/png', data: <base64>}`; a `.md` file → `{type: 'text', text}`; an SVG, a 6 MB image, a text containing `\u0000` → rejected with a message; `checkTotal` of 11 items → an error.
- [ ] **Step 5: UI.** The composer accepts files by paste (only when `clipboardData.files` is not empty; otherwise the paste is left alone), by drop on the form, and by a "Attach" button (`<input type="file" multiple hidden>`). Attached files show as removable chips above the textarea (name, and a small thumbnail for images); errors show under the composer and disappear on the next change. Send is enabled with text or at least one attachment. The user's message in the thread shows the text and one chip per file name (no image data kept in the thread).
- [ ] **Step 6:** Tests and build pass. Commit "Attach images and text files to a message".

### Task 5: `/` command menu

**Files:**
- Modify: `server/conversation.py` (`to_events` init: drop `terminal_slash_commands`)
- Create: `web/src/commands.js`, `web/src/commands.test.js`
- Modify: `web/src/useConversation.js` (keep `ready.slash_commands` as `commands`), `web/src/Composer.jsx`, `web/src/App.jsx`
- Test: `server/test_conversation.py`

**Interfaces:**
- Produces: `matchCommands(commands: string[], input: string) -> string[]` in `commands.js`: when `input` is `/` followed by no whitespace, the commands (without their leading `/` if any) that start with the typed part, case-insensitive, sorted, at most 8; otherwise `[]`. `completeCommand(name) -> string` returns `/${name} `.

- [ ] **Step 1: Failing tests**
  - Server `test_ready_leaves_out_terminal_commands`: init data `slash_commands: ["review", "clear", "my-skill"]`, `terminal_slash_commands: ["clear"]` → `ready.slash_commands == ["review", "my-skill"]`.
  - `commands.test.js`: `matchCommands(['review', 'release', 'compact'], '/re')` → `['release', 'review']`; `'/RE'` → same; `'/'` → all three sorted; `'/review now'` → `[]`; `'hello /re'` → `[]`; 20 matches → 8.
- [ ] **Step 2:** Run both test suites → they fail.
- [ ] **Step 3: Composer.** When `matchCommands` is not empty and the reply is not running, a list appears above the textarea. ARIA combobox: the textarea gets `role="combobox"`, `aria-expanded`, `aria-controls`, `aria-activedescendant`; the list `role="listbox"` with `role="option"` items. Up/Down move the highlight, Enter or Tab inserts `completeCommand(name)`, Escape closes the list (until the input changes), a click inserts too. While the list is open Enter never sends.
- [ ] **Step 4:** Tests and build pass. Commit "Complete / commands in the message box".

### Task 6: End-to-end check with the real `claude`

Start your own server on **8788** (the uvicorn command from `tillerhand` with `--port 8788`). Drive it with a Python WebSocket script in `/private/tmp/claude-501/s/867488514194/scratchpad` (`uv run --project server python <script>`), in a fresh scratchpad folder as `cwd` with `"trust": true`, not this repository. Stop your server at the end.

- [ ] **Step 1 (model):** `start` with `model: "haiku", effort: "low"`; "Which model are you? One line." → the reply names Haiku.
- [ ] **Step 2 (cost):** two short messages in one conversation; record `cost_usd` and `usage` of both `result`s. Decide Task 2 step 4 from this (a second cost lower than or close to the first means per turn), and report the numbers.
- [ ] **Step 3 (files):** `git init` the folder and commit `a.txt`; in `acceptEdits` mode, "Replace the content of a.txt with 'two'" → a `tool` event with `file_path` and `edit`; `GET /api/diff` for it shows `+two`.
- [ ] **Step 4 (attachments):** send a small PNG (generate one, e.g. a 2×2 red square) with "What colour is this image? One word." → the reply says red. Send a text attachment `secret.txt` containing `the word is pineapple` with "What is the word?" → pineapple.
- [ ] **Step 5 (commands):** report the `ready.slash_commands` seen; send `/` + one of them that does not change state (for example a skill or `/cost` if listed), and report what came back.
- [ ] **Step 6:** `cd server && uv run pytest -q` and `cd web && npm test && npm run build` → all pass. Add one README line per feature. Report the events seen at each step; fix and commit anything found.
