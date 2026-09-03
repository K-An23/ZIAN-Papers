#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
LOG_DIR="${BACKEND_DIR}/logs"
TIMESTAMP="$(date '+%Y%m%d_%H%M%S')"
LOG_FILE="${LOG_DIR}/create_paper_library_${TIMESTAMP}.log"

mkdir -p "${LOG_DIR}"

if [ "$#" -eq 0 ]; then
  echo "用法: $0 <library_name> [--force]"
  echo "示例: $0 emnlp_2026"
  exit 1
fi

nohup python3 "${SCRIPT_DIR}/create_paper_library.py" "$@" \
  >"${LOG_FILE}" 2>&1 &
PID=$!

echo "论文库创建任务已启动，PID: ${PID}"
echo "日志查看方式: tail -f \"${LOG_FILE}\""
