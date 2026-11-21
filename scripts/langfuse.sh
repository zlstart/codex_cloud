#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"

action="${1:-help}"
if [[ $# -gt 1 ]]; then
  echo 'Usage: scripts/langfuse.sh {init|up|down|status|logs|check}' >&2
  exit 2
fi
case "$action" in
  init)
    exec python3 scripts/langfuse_config.py init "$project_root"
    ;;
  up|down|status|logs|check) ;;
  *)
    echo 'Usage: scripts/langfuse.sh {init|up|down|status|logs|check}'
    echo 'up creates local credentials if absent. down preserves every data volume.'
    exit 0
    ;;
esac

command -v docker >/dev/null || { echo 'Docker with Compose v2 is required.' >&2; exit 1; }
if [[ "$action" == up ]]; then
  python3 scripts/langfuse_config.py init "$project_root"
  # This public config is read by UID 101; a restrictive checkout umask can make it 0600.
  chmod a+r deploy/langfuse/clickhouse-logs.xml
fi
[[ -f .env.langfuse ]] || { echo 'Run scripts/langfuse.sh init first.' >&2; exit 1; }
compose=(docker compose --env-file .env.langfuse -f compose.langfuse.yaml)
case "$action" in
  up)
    "${compose[@]}" up -d --wait --wait-timeout 600
    python3 scripts/langfuse_config.py check "$project_root"
    ;;
  down) "${compose[@]}" down ;;
  status) "${compose[@]}" ps ;;
  logs) "${compose[@]}" logs --tail=100 langfuse-web langfuse-worker ;;
  check)
    "${compose[@]}" ps
    python3 scripts/langfuse_config.py check "$project_root"
    ;;
esac
