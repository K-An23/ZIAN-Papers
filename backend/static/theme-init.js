/*
 * 主题偏好脚本预留入口。
 *
 * 深浅色模式的跨页面同步功能正在开发中；当前版本始终使用默认深色主题，
 * 不读取或应用历史 localStorage 偏好，避免旧数据导致页面主题不一致。
 */
(function () {
    window.themePreferences = {
        get: function () {
            return { darkMode: true };
        },
        apply: function () {
            // 功能预留：深浅色主题切换上线后在此实现。
        }
    };
})();
