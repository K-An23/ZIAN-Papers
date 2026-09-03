#!/usr/bin/env bash
# =============================================================================
# 批量总结并发逻辑试跑 —— 后台执行入口
#
# 用法:
#   bash scripts/run_batch_summarize_test.sh [并发数] [论文数量] [会议] [--force]
#
# 示例:
#   bash scripts/run_batch_summarize_test.sh 2 2 all
#   bash scripts/run_batch_summarize_test.sh 5 5 arxiv --force
# =============================================================================
set -euo pipefail

# ----------------------------- 路径与日志 ----------------------------------- #
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

LOG_DIR="${PROJECT_ROOT}/logs"
mkdir -p "${LOG_DIR}"

TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/batch_summarize_nohup_${TIMESTAMP}.log"

# ----------------------------- 参数解析 ------------------------------------- #
CONCURRENCY="${1:-2}"
SIZE="${2:-2}"
CONFERENCE="${3:-all}"
FORCE_FLAG="${4:-}"

# ----------------------------- 启动 ----------------------------------------- #
echo "========================================" | tee -a "${LOG_FILE}"
echo "批量总结并发试跑" | tee -a "${LOG_FILE}"
echo "  并发数:   ${CONCURRENCY}" | tee -a "${LOG_FILE}"
echo "  论文数:   ${SIZE}" | tee -a "${LOG_FILE}"
echo "  会议:     ${CONFERENCE}" | tee -a "${LOG_FILE}"
echo "  强制重试: ${FORCE_FLAG:-否}" | tee -a "${LOG_FILE}"
echo "  日志文件: ${LOG_FILE}" | tee -a "${LOG_FILE}"
echo "========================================" | tee -a "${LOG_FILE}"

# nohup 后台运行，标准输出和错误输出均记录到日志文件
nohup python3 "${SCRIPT_DIR}/test_batch_summarize.py" \
    --concurrency "${CONCURRENCY}" \
    --size "${SIZE}" \
    --conference "${CONFERENCE}" \
    ${FORCE_FLAG} \
    >> "${LOG_FILE}" 2>&1 &

PID=$!
echo ""
echo "✅ 已在后台启动，PID = ${PID}"
echo ""
echo "📋 查看日志:  tail -f ${LOG_FILE}"
echo "🛑 停止任务:  kill ${PID}"
