#!/usr/bin/env bash
# 模板核验场景一键演练：用全新数据库启动后端 -> 运行 HTTP 场景脚本 -> 关闭后端。
# 用法：bash scripts/run_scenario.sh [端口]
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${1:-${PORT:-8000}}"
DB="runtime/scenario-e2e.sqlite3"
mkdir -p runtime
rm -f "$DB" "$DB-wal" "$DB-shm"

WORKBENCH_DB="$DB" .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT" \
  > runtime/scenario-e2e.log 2>&1 &
SERVER_PID=$!
cleanup() {
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT

echo "等待后端就绪（端口 $PORT）…"
READY=0
for _ in $(seq 1 60); do
  if .venv/bin/python -I -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/api/health', timeout=2)" 2>/dev/null; then
    READY=1
    break
  fi
  sleep 0.5
done
if [ "$READY" -ne 1 ]; then
  echo "后端启动失败，日志见 backend/runtime/scenario-e2e.log" >&2
  tail -40 runtime/scenario-e2e.log >&2 || true
  exit 1
fi

.venv/bin/python scripts/run_scenario.py "http://127.0.0.1:$PORT"
