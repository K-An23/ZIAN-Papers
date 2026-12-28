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
        },
        version: '2.0.0'
    };
    document.addEventListener('DOMContentLoaded', function () {
        var navBrand = document.querySelector('nav .text-gradient');
        if (navBrand && navBrand.parentElement && !navBrand.parentElement.querySelector('[data-app-ver]')) {
            if (navBrand.textContent.includes('v2.0.0') || navBrand.parentElement.textContent.includes('v2.0.0')) return;
            var badge = document.createElement('span');
            badge.setAttribute('data-app-ver', '2.0.0');
            badge.textContent = 'v2.0.0';
            badge.style.cssText = 'margin-left:8px;padding:2px 8px;font-size:11.5px;font-weight:600;border-radius:999px;background:rgba(8,51,68,0.85);color:#67e8f9;border:1px solid rgba(14,116,144,0.6);white-space:nowrap';
            navBrand.parentElement.appendChild(badge);
        }
    });
})();
