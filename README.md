# Tillerhand
A local, open-source web interface for the Claude Code installed on your machine. Independent project, not affiliated with Anthropic.


## Run

Requires Docker.

```sh
docker compose up -d --build
docker compose exec tillerhand claude auth login   # once: sign in through Anthropic's own flow
```

Open http://localhost:8787.

- Claude Code works inside `./workspace`. Put the files you want it to see there.
- Your sign-in stays in a Docker volume on your machine, never in this repository.
- Actions that need a permission prompt (such as editing files or running commands) are blocked for now.
- Stop with `docker compose down`. Add `-v` to also erase the sign-in and session history.

## Test

```sh
docker compose run --rm --no-deps -v ./server:/src:ro -w /tmp tillerhand \
  sh -c "cp /src/*.py . && pip install -q pytest httpx && python -m pytest -q -p no:cacheprovider test_main.py"
```
