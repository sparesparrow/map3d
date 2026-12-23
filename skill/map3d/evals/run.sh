#!/usr/bin/env bash
# Run the skill evals against this checkout: skill/map3d/evals/run.sh [CASE-GLOB] [claude plugin eval options]
# The skill is not a plugin, so this wraps it and the MCP server in a temporary one. Each run is a real claude
# session on your account. Needs mcp/.venv, and on Linux bubblewrap and socat for the sandboxed Bash tool.
# github-repos-by-subject and issue-stream-append need your gh sign-in, which the eval sandbox hides: give their
# prompts to a normal session instead.
# Results stay in skill/map3d/evals/results/. Set EVAL_PORT to run several of these at once.
set -euo pipefail
evals="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$evals/../../.." && pwd)"
case_glob="${1:-*}"; [ $# -gt 0 ] && shift
port="${EVAL_PORT:-18791}"
tmp="$(mktemp -d)"
stop_server() {  # the map server a run started outlives it; its command line names this wrapper's port
  local pid
  for pid in $(pgrep -f 'map3d\.serve run' || true); do
    if tr '\0' '\n' 2>/dev/null < "/proc/$pid/environ" | grep -qx "MAP3D_HTTP_PORT=$port"; then kill "$pid" || true; fi
  done
}
trap 'stop_server; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/.claude-plugin" "$tmp/skills"
cp -r "$root/skill/map3d" "$tmp/skills/map3d"
rm -rf "$tmp/skills/map3d/evals"
cp -r "$evals" "$tmp/evals"
rm -rf "$tmp/evals/results"
echo '{"name": "map3d", "version": "0.1.0"}' > "$tmp/.claude-plugin/plugin.json"
cat > "$tmp/.mcp.json" <<JSON
{"mcpServers": {"map3d": {"command": "$root/mcp/.venv/bin/python", "args": ["$root/mcp/server.py"],
  "env": {"MAP3D_HTTP_PORT": "$port", "MAP3D_HTTPS_PORT": "$((port + 1))", "MAP3D_BIND": "127.0.0.1", "MAP3D_CLAUDE": "true"}}}}
JSON
claude plugin eval "$tmp" --case "$case_glob" --runs 1 --ablation none --trust-plugin --scaffold --mocks off --no-publish \
  --allow-tools Write Edit Bash 'mcp__plugin_map3d_map3d__*' --output-dir "$evals/results/$(date +%Y%m%d-%H%M%S)-$port" "$@"
