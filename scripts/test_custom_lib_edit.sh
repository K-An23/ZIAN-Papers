#!/usr/bin/env bash
# 运行自定义论文库编辑相关公开测试。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOG_DIR="${PROJECT_ROOT}/logs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/test_custom_lib_edit_${TIMESTAMP}.log"

mkdir -p "${LOG_DIR}"
cd "${PROJECT_ROOT}"
nohup python3 -m pytest tests/test_custom_lib_edit.py -v --tb=short >>"${LOG_FILE}" 2>&1 &
PID=$!
printf 'Test PID: %s\nFollow log: tail -f %s\n' "${PID}" "${LOG_FILE}"

if wait "${PID}"; then EXIT_CODE=0; else EXIT_CODE=$?; fi
SUMMARY="$(grep -E '[0-9]+ (passed|failed|error)' "${LOG_FILE}" | tail -n 1 || true)"
printf 'Exit code: %s\n%s\nLog: %s\n' "${EXIT_CODE}" "${SUMMARY:-No pytest summary found; inspect the log.}" "${LOG_FILE}"
if [[ "${EXIT_CODE}" -ne 0 ]]; then tail -n 80 "${LOG_FILE}"; fi
exit "${EXIT_CODE}"
