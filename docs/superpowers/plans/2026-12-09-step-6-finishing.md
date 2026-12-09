# Step 6 — Finishing touches: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "Allow for this chat" on permission cards, `@file` autocomplete, model changes mid-conversation, and the leftovers of step 4 (big diffs, attachments in history, `/` menu before the first reply, duplicated API error, long paths in the folder list, a launcher check in CI).

**Architecture:** Each task is independent and touches its own slice: `server/permissions.py` + `PermissionCard.jsx` (Task 1), a new `/api/files` endpoint + `web/src/mentions.js` + `Composer.jsx` (Task 2), `run_git` streaming in `server/conversation.py` (Task 3), `history_parts` (Task 4), the `ready` event and `commands.js` (Task 5), a `model` WebSocket message (Task 6), `events.js` (Task 7), CSS (Task 8), CI (Task 9). No new dependency.

**Tech Stack:** unchanged. FastAPI, claude-agent-sdk 0.2.190 (`PermissionUpdate`, `client.set_model`), React 19, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-09-tillerhand-etape-6-design.md` (French). Steps 1–5 are on `main`.

## Global Constraints

- Everything in the Global Constraints of steps 1–5 still holds (127.0.0.1 only, the machine's `claude`, same-origin, trusted-host and launch-key checks, English in code and commits), **except the commit trailer: commits carry no `Co-Authored-By` line at all.**
- Nothing is ever written to Claude Code's settings files. Permission updates sent back to Claude Code always have `destination="session"`.
- Permission modes stay limited to `ALLOWED_MODES`; a permission suggestion of type `setMode` is never applied.
- `/api/files` has exactly the guard of `/api/diff`: the folder must be open in a conversation (`OPEN_FOLDERS`), git runs only through `run_git`.
- Branch `step-6-finishing` (create it from `main`). Never push, tag or release. Do not commit `.claude/`. The user runs Tillerhand on 8787: never touch that port; use 8788.
- Run all tests before each commit: `cd server && uv run pytest -q`, `cd web && npm test && npm run build`.

## Review Focus

1. A permission request with no usable suggestion (none, or only `setMode` / `addDirectories`) → no "Allow for this chat" button, and a forged `for_session: true` answer is refused with the request left pending. Test in Task 1.
2. A folder that is not a git repository, or a huge one (`node_modules` untracked but not ignored, 100 000 files) → `/api/files` answers within the cap, `truncated: true`, without reading the whole tree. Test in Task 2.
3. A file path with a space chosen in the `@` menu → inserted as `@"path with space"`, which Claude Code understands. Test in Task 2.
4. A user message whose own text contains `<attached_file` without being an attachment → shown as typed. Test in Task 4.
5. Changing the model while a reply runs → refused by the server, the selector stays on the current model. Test in Task 6.

---

### Task 1: "Allow for this chat"

**Files:**
- Modify: `server/permissions.py`, `web/src/PermissionCard.jsx`
- Test: `server/test_permissions.py`

**Interfaces:**
- Produces: `session_rules(suggestions: list[PermissionUpdate]) -> list[PermissionUpdate]` in `permissions.py`; the `permission_request` event gains `session_rules: list[str]` (display strings); the browser's answer may carry `for_session: true`.

- [ ] **Step 1: Write the failing tests** in `server/test_permissions.py` (build `ToolPermissionContext(suggestions=[...])` as the existing tests build contexts):

```python
def test_session_rules_keep_allow_rules_and_force_session():
    s = [PermissionUpdate(type="addRules", rules=[PermissionRuleValue("Bash", "npm test:*")], behavior="allow",
                          destination="localSettings"),
         PermissionUpdate(type="setMode", mode="acceptEdits", destination="session"),
         PermissionUpdate(type="addRules", rules=[PermissionRuleValue("Bash", "rm:*")], behavior="deny"),
         PermissionUpdate(type="addDirectories", directories=["/tmp"], destination="session")]
    kept = session_rules(s)
    assert [(u.type, u.destination, u.rules) for u in kept] == [("addRules", "session", [PermissionRuleValue("Bash", "npm test:*")])]
    assert s[0].destination == "localSettings"  # the CLI's own suggestion is not mutated

def test_request_lists_session_rules():  # event["session_rules"] == ["Bash(npm test:*)"]; a rule with rule_content None shows as "WebSearch"
def test_allow_for_chat_returns_session_updates():  # answer {"allow": True, "for_session": True} -> PermissionResultAllow with
    # updated_input == the input and updated_permissions == session_rules(suggestions), all destination "session"
def test_allow_for_chat_without_rules_is_refused():  # no usable suggestion -> answer() returns an error text, request stays pending
def test_allow_for_chat_refused_for_questions_and_plans():  # AskUserQuestion / ExitPlanMode with for_session -> error, pending
```

- [ ] **Step 2: Run them, expect FAIL** — `cd server && uv run pytest test_permissions.py -q`.
- [ ] **Step 3: Implement.** `session_rules` keeps `type == "addRules"`, `behavior == "allow"`, non-empty `rules`, and returns copies (`dataclasses.replace(u, destination="session")`). `PermissionBroker.pending` stores the rules with each request; the request event carries `session_rules` as `f"{r.tool_name}({r.rule_content})"` or `r.tool_name` when `rule_content` is falsy. In `answer`, `for_session` must be a bool if present; `True` is valid only for kind `"tool"` with rules, else return `"this request cannot be allowed for the whole chat"`.
- [ ] **Step 4: Card.** In `PermissionCard.jsx`, tool cards with `part.session_rules?.length` get a third button **"Allow for this chat"**, between Allow and Deny, `disabled={!allowOk}`, sending `onAnswer({ allow: true, for_session: true })`, with `title={`Until this chat ends: ${rules.join(', ')}`}` and the rules shown as a line under the buttons (`<p className="muted">For this chat: <code>…</code></p>`). `events.js` copies `session_rules` into the permission part.
- [ ] **Step 5: Run all tests, expect PASS. Commit** `Allow a tool for the rest of the chat, with the rule Claude Code suggests`.

### Task 2: `@` file mentions

**Files:**
- Modify: `server/conversation.py`, `server/main.py`, `web/src/Composer.jsx`, `web/src/useConversation.js`, `web/src/App.jsx`
- Create: `web/src/mentions.js`, `web/src/mentions.test.js`
- Test: `server/test_conversation.py`, `server/test_main.py`

**Interfaces:**
- Consumes: `run_git_capped` from Task 3 (if Task 3 is not done yet, do Task 3 first).
- Produces: `list_files(root: Path, limit: int = MAX_FILES) -> tuple[list[str], bool]` (paths relative to root, `/`-separated, sorted; bool = truncated), `MAX_FILES = 5000`; `GET /api/files?cwd=` → `{"files": [...], "truncated": bool}`; in JS `mentionAt(text, caret) -> {start, query} | null`, `matchFiles(files, query) -> string[]` (≤ 8), `completeMention(text, start, caret, path) -> {text, caret}`.

- [ ] **Step 1: Failing server tests:**

```python
def test_list_files_git_respects_gitignore(tmp_path):  # git init; a.py, sub/b.py, .gitignore "secret.env\nbuild/"; secret.env, build/x
    assert list_files(tmp_path) == ([".gitignore", "a.py", "sub/b.py"], False)
def test_list_files_without_git_skips_hidden_and_caps(tmp_path):  # .hidden/x, node_modules/y, 30 files, limit=10
    files, truncated = list_files(tmp_path, limit=10); assert len(files) == 10 and truncated and not any(f.startswith((".", "node_modules/")) for f in files)
def test_files_endpoint_needs_an_open_folder():  # 403 like /api/diff; 200 {"files", "truncated"} while a conversation is open
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement `list_files`.** Git repository: `run_git_capped(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", limit=…)` split on `\0`, deduplicated, stop at `limit`. Otherwise `os.walk` (no symlink following), pruning dirs that start with `.` and `node_modules`, depth ≤ 8, stop at `limit`. `/api/files` in `main.py` copies the `/api/diff` guard and runs `list_files` with `asyncio.to_thread` (or a plain `def` endpoint, as `/api/diff` is).
- [ ] **Step 4: Failing JS tests** (`mentions.test.js`):

```js
assert.deepEqual(mentionAt('see @src/ma', 11), { start: 4, query: 'src/ma' })
assert.equal(mentionAt('mail a@b.c', 10), null)           // @ only after start or whitespace
assert.equal(mentionAt('@a b', 4), null)                  // the caret left the mention
assert.deepEqual(matchFiles(['web/src/main.jsx', 'server/main.py', 'README.md'], 'main'), ['server/main.py', 'web/src/main.jsx'])
// order: basename starts with query, then path contains it; case-insensitive; then shorter path first
assert.deepEqual(completeMention('see @ma now', 4, 7, 'server/main.py'), { text: 'see @server/main.py  now', caret: 20 })
assert.equal(completeMention('@x', 0, 2, 'my file.txt').text, '@"my file.txt" ')
```

- [ ] **Step 5: Implement `mentions.js`, then the UI.** `useConversation` fetches `/api/files?cwd=` once after `started` and returns `files` (`[]` on error). `Composer` gets `files` and tracks the caret (`selectionStart`, updated on change, keyup and click). One menu for both: `/` commands as now, else `@` matches; the listbox id becomes `suggestions`, options `suggestion-${i}`; Enter/Tab/click complete (`completeMention`, then set the caret with `requestAnimationFrame(() => el.setSelectionRange(caret, caret))`); Escape closes; menu label "Files" for mentions.
- [ ] **Step 6: All tests PASS. Commit** `Autocomplete @file mentions from the conversation's folder`.

### Task 3: Big diffs are read up to the cap

**Files:**
- Modify: `server/conversation.py`, `server/main.py`, `web/src/ChangedFiles.jsx`
- Test: `server/test_conversation.py`, `server/test_main.py`

**Interfaces:**
- Produces: `run_git_capped(cwd: Path, *args: str, limit: int) -> tuple[str, bool]` (stdout text up to `limit` characters, truncated flag; same `git -c core.fsmonitor=false -C` prefix and 10 s timeout as `run_git`, process killed once the cap is reached); `git_diff(cwd, path) -> tuple[str, bool]`; `/api/diff` → `{"diff": str, "truncated": bool}`.

- [ ] **Step 1: Failing tests:** `test_git_diff_of_a_huge_file_is_capped` (untracked file of `MAX_DIFF * 2` characters → `len(text) == MAX_DIFF` and `truncated is True`), `test_git_diff_small_is_not_truncated`, and the existing `/api/diff` tests updated to expect `truncated: False`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** with `subprocess.Popen(..., stdout=PIPE, stderr=DEVNULL, text=True, errors="replace")`, `read(limit + 1)` in a thread-free loop bounded by a deadline, then `kill()` + `wait()`; raise `subprocess.TimeoutExpired` past 10 s. `git_diff` uses it for the diff commands (the `ls-files --error-unmatch` and `rev-parse` checks stay on `run_git`).
- [ ] **Step 4: UI.** `ChangedFiles.jsx` keeps `data.truncated` and shows `<p className="muted">This diff is too large to show in full: only its beginning is shown.</p>` above the diff.
- [ ] **Step 5: All tests PASS. Commit** `Read a big diff only up to the cap`.

### Task 4: Attachments in reopened conversations

**Files:**
- Modify: `server/conversation.py` (`history_parts`)
- Test: `server/test_conversation.py`

- [ ] **Step 1: Failing tests:**

```python
def test_history_shows_attached_text_files_by_name():
    # user text = build_user_message("look", [{"type": "text", "name": "a&b.txt", "text": "x\ny"}])'s text
    # -> parts == [{"kind": "text", "text": "look"}, {"kind": "file", "name": "a&b.txt"}]
def test_history_shows_images_as_files():  # an image block -> {"kind": "file", "name": "image"}
def test_history_keeps_text_that_only_mentions_attached_file():  # 'use <attached_file name="x"> tags' stays text
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** with one regex matching exactly what `build_user_message` writes: `re.compile(r'\n*<attached_file name="([^"]*)">\n.*?\n</attached_file>', re.S)`; names go through `html.unescape`; the remaining text (stripped) is the text part when non-empty, files follow in order, then one `{"kind": "file", "name": "image"}` per image block. `Thread.jsx` already renders `kind: 'file'`.
- [ ] **Step 4: PASS. Commit** `Show attachments by name when a conversation is reopened`.

### Task 5: No terminal-only commands before the first reply

Claude Code names its terminal-only commands only in the `init` message, which comes with the first reply; the list sent on connect has no such marker (checked on Claude Code 2.1.337).

**Files:**
- Modify: `server/conversation.py` (`to_events`), `web/src/commands.js`, `web/src/useConversation.js`
- Test: `server/test_conversation.py`, `web/src/commands.test.js`

**Interfaces:**
- Produces: the `ready` event gains `terminal_commands: list[str]`; `withoutTerminal(commands: string[], terminal: string[]) -> string[]` in `commands.js`; localStorage key `tillerhand.terminalCommands` (JSON array).

- [ ] **Step 1: Failing tests:** `ready` carries `terminal_commands == ["exit"]` from an init with `terminal_slash_commands: ["exit"]`; `withoutTerminal(['review', 'exit', '/config'], ['exit', 'config'])` → `['review']`.
- [ ] **Step 2: Implement.** On `ready`, `useConversation` saves the list (JSON) to `tillerhand.terminalCommands`; on `started`, it filters `slash_commands` with the saved list (a missing or invalid value counts as `[]`). The very first conversation in a browser can still list them until its first reply: say so in a one-line comment.
- [ ] **Step 3: PASS. Commit** `Hide terminal-only commands from the / menu before the first reply too`.

### Task 6: Change the model mid-conversation

**Files:**
- Modify: `server/main.py`, `web/src/useConversation.js`, `web/src/App.jsx`
- Test: `server/test_main.py` (`FakeClient` gains `set_model(model)` recording into `self.models`)

**Interfaces:**
- Produces: browser → server `{"type": "model", "model": "opus" | "sonnet" | "haiku" | null}` (`null` = the user's default); server → browser `{"type": "model_changed", "model": …}`; `useConversation` returns `model` (current) and `setModel(model)`.

- [ ] **Step 1: Failing tests:** `test_model_change_calls_set_model` (`"sonnet"` → `client.models == ["sonnet"]` and a `model_changed` event), `test_model_change_to_default_sends_none`, `test_model_change_refuses_unknown_model` (error, nothing called), `test_model_change_refused_while_a_reply_runs` (error `"a reply is already running"`).
- [ ] **Step 2: Implement** in `main.py` like the `mode` message: validate, refuse while `running`, run `client.set_model` in its own task, send `model_changed`, report a failure with `send_error(ws, f"could not change model: {exc}")`.
- [ ] **Step 3: Browser.** `model` leaves the `useConversation` effect's dependencies: it is read from a ref when the socket opens, so changing it never restarts the conversation. The hook keeps the current model from `started.model`, updated by `model_changed`. In `App.jsx` the Model select shows the current model once a conversation is open, is disabled unless `status === 'idle'` (title `Wait for the reply to finish` while busy), saves the choice to `tillerhand.model` and calls `setModel` (`''` → `null`). Effort stays locked as today.
- [ ] **Step 4: PASS. Commit** `Change the model during a conversation`.

### Task 7: An API error is shown once

Claude Code reports an API error twice: as the text of a `<synthetic>` assistant message (shown as reply text) and as the error result.

**Files:**
- Modify: `web/src/events.js`
- Test: `web/src/events.test.js`

- [ ] **Step 1: Failing test:** a reply whose last part is text `"API Error: 529 Overloaded"` then `result` with `error: "API Error: 529 Overloaded"` → the reply has that text once and no `error`; a result error that differs from the last text is still set.
- [ ] **Step 2: Implement** in the `result` case: skip `error` when it equals the last text part's text after `trim()`.
- [ ] **Step 3: PASS. Commit** `Show an API error once`.

### Task 8: Long paths in the folder list

**Files:**
- Modify: `web/src/ProjectPicker.jsx`, `web/src/style.css:19-21`

- [ ] **Step 1:** The path span gets `title={p.path}` and is cut on one line with an ellipsis **at the start**, so the folder's own name stays visible: span `min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; direction: rtl; text-align: left`, text wrapped in `<bdi>` so the path itself reads left to right; `small` gets `flex: none`. Remove `overflow-wrap: anywhere`.
- [ ] **Step 2:** `npm run build` passes. **Commit** `Cut long folder paths so the time stays visible`.

### Task 9: Launcher check in CI, docs

**Files:**
- Create: `scripts/launcher-check.sh`
- Modify: `.github/workflows/tests.yml`, `README.md`, `ROADMAP.md`

- [ ] **Step 1: `scripts/launcher-check.sh`** (bash, `set -euo pipefail`): puts a fake `claude` (`#!/bin/sh\nexit 0`) first on `PATH` in a temp dir, starts `TILLERHAND_NO_BROWSER=1 TILLERHAND_PORT=8798 ./tillerhand` in the background with its output in a temp file, waits up to 60 s for the `Tillerhand: http://…` line and for the port to answer, then checks with `curl`: `/api/projects` without a cookie → `401`; the printed link → `200` with a `Set-Cookie: tillerhand_8798=`; `/api/projects` with that cookie → `200`. Kills the server on exit (`trap`). Never prints the link or the key.
- [ ] **Step 2:** Run it locally: `bash scripts/launcher-check.sh` → exits 0 and prints `launcher check passed`.
- [ ] **Step 3:** `tests.yml`: a last step `Launcher check`, `if: runner.os == 'Linux'`, `run: bash scripts/launcher-check.sh`.
- [ ] **Step 4:** README: one line each for "Allow for this chat" (session only, nothing saved), `@` file mentions and changing the model mid-chat. ROADMAP: an "Étape 6 — Finitions" section listing the spec's goals, in French like the rest of the file.
- [ ] **Step 5: Commit** `Check the launcher on Linux in CI; document step 6`.

### Final check (coordinator, not the implementer)

On port 8788, in the browser: "Allow for this chat" on a real `Bash` request, then the same command again without a card; `@` menu inserts a path and Claude reads the file; model change mid-chat (asked which model it is, Claude names the new one); a drag-and-drop of a text file and an image onto the composer (synthetic `drop` event with a `DataTransfer`) adds both chips; the folder list with a long path.
