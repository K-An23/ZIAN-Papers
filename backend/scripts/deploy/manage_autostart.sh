#!/usr/bin/env bash
# 管理 ZIAN Papers 后端服务的 macOS 开机（登录）自启配置。
#
# 用法:
#   scripts/deploy/manage_autostart.sh install   安装并立即启动开机自启服务
#   scripts/deploy/manage_autostart.sh uninstall 卸载开机自启服务
#   scripts/deploy/manage_autostart.sh status    查看当前运行状态
#   scripts/deploy/manage_autostart.sh restart   重启服务（卸载后重新加载）
#
# 实现方式：用户级 launchd（~/Library/LaunchAgents），无需 sudo 权限；
# 登录后自动拉起 backend，异常退出时 KeepAlive 自动重启。
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
LOG_DIR="${BACKEND_DIR}/logs"
LABEL="com.zianpapers.backend"
PLIST_TEMPLATE="${SCRIPT_DIR}/com.zianpapers.backend.plist"
PLIST_TARGET="${HOME}/Library/LaunchAgents/${LABEL}.plist"

mkdir -p "${LOG_DIR}" "${HOME}/Library/LaunchAgents"

install_service() {
  if [ ! -x "${BACKEND_DIR}/.venv/bin/uvicorn" ]; then
    echo "未找到虚拟环境中的 uvicorn: ${BACKEND_DIR}/.venv/bin/uvicorn"
    echo "请先在 backend/ 目录下执行: uv sync"
    exit 1
  fi

  # 将模板中的占位路径替换为当前项目的真实绝对路径，写入用户 LaunchAgents 目录
  sed "s|__BACKEND_DIR__|${BACKEND_DIR}|g" "${PLIST_TEMPLATE}" > "${PLIST_TARGET}"

  # 若已加载则先卸载，避免重复加载报错
  launchctl unload "${PLIST_TARGET}" >/dev/null 2>&1 || true
  launchctl load -w "${PLIST_TARGET}"

  echo "已安装并启动开机自启服务: ${LABEL}"
  echo "配置文件: ${PLIST_TARGET}"
  echo "日志查看方式:"
  echo "  tail -f \"${LOG_DIR}/launchd_backend.log\""
  echo "  tail -f \"${LOG_DIR}/launchd_backend_error.log\""
}

uninstall_service() {
  if [ -f "${PLIST_TARGET}" ]; then
    launchctl unload "${PLIST_TARGET}" >/dev/null 2>&1 || true
    rm -f "${PLIST_TARGET}"
    echo "已卸载开机自启服务: ${LABEL}"
  else
    echo "未发现已安装的开机自启配置: ${PLIST_TARGET}"
  fi
}

status_service() {
  if launchctl list | grep -q "${LABEL}"; then
    echo "服务运行中:"
    launchctl list | grep "${LABEL}"
  else
    echo "服务未运行（未加载或已退出）"
  fi
  if [ -f "${PLIST_TARGET}" ]; then
    echo "已安装配置文件: ${PLIST_TARGET}"
  else
    echo "尚未安装开机自启配置"
  fi
}

case "${1:-}" in
  install)
    install_service
    ;;
  uninstall)
    uninstall_service
    ;;
  restart)
    uninstall_service
    install_service
    ;;
  status)
    status_service
    ;;
  *)
    echo "用法: $0 {install|uninstall|status|restart}"
    exit 1
    ;;
esac
