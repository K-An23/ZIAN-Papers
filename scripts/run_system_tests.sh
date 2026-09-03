#!/usr/bin/env bash
# 统一运行 backend/tests 下的公开自动化测试。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKEND_DIR="${PROJECT_ROOT}/backend"
LOG_DIR="${PROJECT_ROOT}/logs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/system_test_${TIMESTAMP}.log"
COVERAGE_DIR="${BACKEND_DIR}/htmlcov"

mkdir -p "${LOG_DIR}"
cd "${BACKEND_DIR}"

if ! python3 -m pytest --version >/dev/null 2>&1; then
    printf 'pytest is required; install the project test dependencies first.\n' | tee "${LOG_FILE}"
    exit 2
fi

printf 'ZIAN Papers backend test suite\nStarted: %s\nLog: %s\n' "$(date)" "${LOG_FILE}" | tee "${LOG_FILE}"
nohup python3 -m pytest tests/ -v --tb=short --cov=app --cov-report=term-missing \
    --cov-report="html:${COVERAGE_DIR}" "$@" >>"${LOG_FILE}" 2>&1 &
TEST_PID=$!
printf 'Test PID: %s\nFollow log: tail -f %s\n' "${TEST_PID}" "${LOG_FILE}" | tee -a "${LOG_FILE}"

if wait "${TEST_PID}"; then
    TEST_EXIT_CODE=0
else
    TEST_EXIT_CODE=$?
fi

SUMMARY="$(grep -E '[0-9]+ (passed|failed|error)' "${LOG_FILE}" | tail -n 1 || true)"
printf '\n===== Test summary =====\nExit code: %s\n%s\nCoverage: %s/index.html\nLog: %s\n' \
    "${TEST_EXIT_CODE}" "${SUMMARY:-No pytest summary found; inspect the log.}" \
    "${COVERAGE_DIR}" "${LOG_FILE}" | tee -a "${LOG_FILE}"

if [[ "${TEST_EXIT_CODE}" -ne 0 ]]; then
    printf '\n===== Failure details =====\n' | tee -a "${LOG_FILE}"
    grep -E '^(FAILED|ERROR|E +|.*(FAILED|ERROR).*)' "${LOG_FILE}" | tail -n 80 | tee -a "${LOG_FILE}" || true
fi

exit "${TEST_EXIT_CODE}"
