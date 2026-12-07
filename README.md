# Tillerhand
A local, open-source web interface for the Claude Code installed on your machine: your own `claude`, its sign-in, your settings, permission rules, hooks, plugins and MCP servers, your projects. Independent project, not affiliated with Anthropic.

## Requirements

- [Claude Code](https://docs.claude.com/en/docs/claude-code), installed and signed in (`claude` in your `PATH`)
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 20 or later

## Run

```sh
./tillerhand
```

It builds the interface when needed, starts the server on http://localhost:8787 (this machine only) and opens it in your browser. Pick a folder, then chat. Stop with Ctrl+C.

- Tillerhand drives your own `claude` with your own settings and sign-in. It installs nothing and never touches your credentials.
- Opening a folder you have not trusted in Claude Code asks you to confirm first, like the CLI's trust dialog: a folder's settings can run hooks and pre-approve actions. Tillerhand does not record your answer.
- If your default permission mode is `bypassPermissions` (or any mode other than default, `acceptEdits` and `plan`), Tillerhand does not honour it and starts in normal mode.
- Actions that need a permission prompt (such as editing files or running commands) are refused for now. Approving them from the interface comes with roadmap step 3.

## Test

```sh
cd server && uv run pytest -q
```

See [ROADMAP.md](ROADMAP.md) for what comes next.
