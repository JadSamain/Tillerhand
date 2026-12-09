#!/usr/bin/env bash
# Start ./tillerhand for real, with a fake claude, and check its launch key: refused without it, let in with the
# printed link. Never prints the link or the key.
set -euo pipefail
cd "$(dirname "$0")/.."

port=8798
base="http://127.0.0.1:$port"
tmp="$(mktemp -d)"
out="$tmp/out"
server=""

cleanup() {
  # The launcher's whole process group: uv, uvicorn and the launcher's own background cleanup.
  if [ -n "$server" ]; then kill -- "-$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true; fi
  rm -rf "$tmp"
}
trap cleanup EXIT

fail() {
  echo "launcher check failed: $1" >&2
  sed 's/token=[0-9a-f]*/token=(hidden)/' "$out" >&2 || true
  exit 1
}

# The server only needs a claude on PATH to start; nothing here runs it.
mkdir "$tmp/bin"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/claude"
chmod +x "$tmp/bin/claude"

set -m  # the launcher gets its own process group, so cleanup can stop all of it
# TMPDIR: the launcher's key file goes under $tmp, removed by cleanup (its own remover is killed with it).
TMPDIR="$tmp" PATH="$tmp/bin:$PATH" TILLERHAND_NO_BROWSER=1 TILLERHAND_PORT=$port ./tillerhand >"$out" 2>&1 &
server=$!
set +m

link=""
for _ in $(seq 60); do
  link="$(grep -o -m1 "http://127.0.0.1:$port/?token=[0-9a-f]*" "$out" || true)"
  if [ -n "$link" ] && curl -s -o /dev/null "$base/api/projects"; then break; fi
  kill -0 "$server" 2>/dev/null || fail "the launcher exited"
  link=""
  sleep 1
done
[ -n "$link" ] || fail "the server did not answer within 60 s"

code="$(curl -s -o /dev/null -w '%{http_code}' "$base/api/projects" || true)"
[ "$code" = 401 ] || fail "/api/projects without the key answered $code, not 401"

code="$(curl -s -o /dev/null -D "$tmp/headers" -c "$tmp/cookies" -w '%{http_code}' "$link" || true)"
[ "$code" = 200 ] || fail "the printed link answered $code, not 200"
grep -qi "^set-cookie: tillerhand_$port=" "$tmp/headers" || fail "the printed link set no tillerhand_$port cookie"

code="$(curl -s -o /dev/null -b "$tmp/cookies" -w '%{http_code}' "$base/api/projects" || true)"
[ "$code" = 200 ] || fail "/api/projects with the cookie answered $code, not 200"

echo "launcher check passed"
