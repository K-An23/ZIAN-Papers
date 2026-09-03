#!/usr/bin/env bash
# 启动 ZIAN Papers 后端服务（供手动调试 与 launchd 开机自启共用）
#
# - 使用项目自带的 .venv 虚拟环境（uv 管理），避免依赖系统 Python。
# - 后台以 nohup 方式运行 uvicorn，标准输出/错误统一写入 logs/ 目录下的带时间戳日志。
# - launchd 场景下 stdout/stderr 已由 plist 重定向，本脚本仍保留 nohup 以支持手动运行。
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
LOG_DIR="${BACKEND_DIR}/logs"
TIMESTAMP="$(date '+%Y%m%d_%H%M%S')"
LOG_FILE="${LOG_DIR}/backend_${TIMESTAMP}.log"
VENV_UVICORN="${BACKEND_DIR}/.venv/bin/uvicorn"

mkdir -p "${LOG_DIR}"

if [ ! -x "${VENV_UVICORN}" ]; then
  echo "未找到虚拟环境中的 uvicorn: ${VENV_UVICORN}"
  echo "请先在 backend/ 目录下执行: uv sync"
  exit 1
fi

cd "${BACKEND_DIR}"

echo "启动 ZIAN Papers 后端服务…"
echo "工作目录: ${BACKEND_DIR}"
echo "日志文件: ${LOG_FILE}"

nohup "${VENV_UVICORN}" app.main:app --host 0.0.0.0 --port 8000 \
  >>"${LOG_FILE}" 2>&1 &
PID=$!

echo "后端服务已在后台启动，PID: ${PID}"
echo "日志查看方式: tail -f \"${LOG_FILE}\""
