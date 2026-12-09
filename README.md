# Tillerhand

[![tests](https://github.com/JadSamain/Tillerhand/actions/workflows/tests.yml/badge.svg)](https://github.com/JadSamain/Tillerhand/actions/workflows/tests.yml)

A local, open-source web interface for the Claude Code installed on your machine: your own `claude`, its sign-in, your settings, permission rules, hooks, plugins and MCP servers, your projects. Independent project, not affiliated with Anthropic.

## Requirements

- [Claude Code](https://docs.claude.com/en/docs/claude-code), installed and signed in (`claude` in your `PATH`)
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 20 or later

## Install

```sh
git clone https://github.com/JadSamain/Tillerhand && cd Tillerhand && ./tillerhand
```

## Run

```sh
./tillerhand
```

It builds the interface when needed, starts the server on http://127.0.0.1:8787 (this machine only) and opens it in your browser. Pick a folder, then chat. Stop with Ctrl+C.

The terminal prints a link with this launch's secret key (`Tillerhand: http://127.0.0.1:8787/?token=…`): open it to get in, or to reopen a closed tab. It is the reliable way in: if the page opens in an editor, or the browser shows "file not found" (as a snap or Flatpak browser on Linux can, since it cannot read the launcher's temporary file), paste that link into your browser.

- `TILLERHAND_PORT=8790 ./tillerhand` uses another port.
- `TILLERHAND_NO_BROWSER=1 ./tillerhand` only prints the link.

In a conversation:

- Replies render as Markdown (raw HTML is never rendered).
- Each tool Claude uses (a command, a file read or edit…) shows as a folded line under the reply; open it to see the output.
- **Stop** (or Escape) interrupts the current reply; the conversation goes on.
- Warnings Claude Code prints are kept apart, in a folded "Claude Code warnings" line.
- **History** lists the folder's past conversations; pick one to see it and continue it.
- When Claude Code needs your approval, a card shows exactly what will happen (the command, the edit as removed and added lines, the file to write, or the tool's input) with **Allow** and **Deny**; a denial can carry a note for Claude. Nothing runs without your answer. Claude's questions get a card with their choices, and a finished plan gets **Approve, normal mode**, **Approve, accept edits** or **Keep planning**.
- **Allow for this chat** allows the action and the same kind of action (the rule Claude Code suggests, such as `Bash(npm test:*)`, shown on the card) until the conversation ends. It lives in Claude Code's session only: nothing is saved.
- Every parameter of a request is shown; running outside the sandbox is flagged as a warning. A request too large to show in full can only be denied, except a large file write, whose content is shown cut.
- A request left unanswered for 10 minutes, or still pending when you press Stop or close the tab, is denied.
- The **Mode** selector switches the conversation between Normal, Accept edits and Plan at any time. Your own permission rules still apply first: what your settings already allow or deny never shows a card.
- **Model** and **Effort** choose them for a new conversation (Default keeps your own). The model can also be changed during a conversation, between replies; the effort is fixed once it has a message.
- Under each reply: its tokens and an estimated cost (a claude.ai subscription is not billed per token).
- **Files changed** lists the files Claude edited, with their git diff (or Claude's edits, outside a git repository).
- **Attach**, paste or drop images (PNG, JPEG, GIF, WebP, up to 3.9 MB each, 8 MB in all) and text files to send them with a message.
- Typing `/` lists the conversation's commands and skills: arrows to choose, Enter or Tab to complete.
- Typing `@` lists the folder's files (those git does not ignore) to mention one; Claude Code reads the file.

- Tillerhand drives your own `claude` with your own settings and sign-in. It installs nothing and never touches your credentials.
- Each launch makes a secret key, so other accounts on this machine cannot use Tillerhand: only a browser that opened the printed link gets in, until Tillerhand stops. The key never appears on a command line.
- Browsers send a host's cookies to all its ports: while Tillerhand runs, other services you open on 127.0.0.1 also receive the cookie that holds the key.
- Opening a folder you have not trusted in Claude Code asks you to confirm first, like the CLI's trust dialog: a folder's settings can run hooks and pre-approve actions. Tillerhand does not record your answer.
- If your default permission mode is `bypassPermissions` (or any mode other than default, `acceptEdits` and `plan`), Tillerhand does not honour it and starts in normal mode.
- "Always allow" is not offered: Tillerhand never writes to your Claude Code settings. **Allow for this chat** ends with the conversation.

## Screenshots

![A conversation](docs/screenshots/conversation.png)

![A permission request](docs/screenshots/permission.png)

![Files changed, with their diff](docs/screenshots/files-changed.png)

## Test

```sh
cd server && uv run pytest -q
cd web && npm test
```

See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute and [ROADMAP.md](ROADMAP.md) for what comes next.
