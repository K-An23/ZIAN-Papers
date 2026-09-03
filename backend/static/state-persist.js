/*
 * 跨页面切换的"检索/筛选状态"持久化工具。
 *
 * 背景：本站 7 个主页面均为独立静态 HTML，通过 <a href> 跳转，
 * 浏览器每次都会重新加载整份文档，之前在页面里输入的关键词、
 * 筛选条件、已经拉取到的结果列表等内存状态会全部丢失。
 *
 * 方案：在每个页面的关键状态发生变化时（提交搜索、切换筛选项、
 * 拿到新的接口结果等），把状态写入 sessionStorage；页面重新加载时
 * 优先从 sessionStorage 恢复，恢复成功则跳过“加载中”空状态直接渲染，
 * 用户感觉不到状态丢失。sessionStorage 只在当前标签页生命周期内有效，
 * 关闭标签页或全新打开会自然清空，不会污染其他会话。
 *
 * 用法：
 *   PageState.save('search', { keywords, year, maxResults, papers });
 *   const cached = PageState.load('search', 30 * 60 * 1000); // 30 分钟内有效
 *   if (cached) { ...用 cached 直接渲染... }
 *   PageState.clear('search'); // 需要强制清空缓存时调用（例如用户手动刷新按钮）
 */
(function (global) {
    const STORAGE_PREFIX = 'academic_platform_page_state:';

    function keyFor(pageKey) {
        return STORAGE_PREFIX + pageKey;
    }

    function save(pageKey, data) {
        try {
            const payload = JSON.stringify({ savedAt: Date.now(), data: data });
            sessionStorage.setItem(keyFor(pageKey), payload);
        } catch (error) {
            // 存储空间已满或处于隐私模式等场景下静默失败，不影响主流程。
            console.warn('[PageState] 保存状态失败：', error);
        }
    }

    function load(pageKey, maxAgeMs) {
        try {
            const raw = sessionStorage.getItem(keyFor(pageKey));
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            if (!parsed || typeof parsed.savedAt !== 'number') return null;
            if (typeof maxAgeMs === 'number' && Date.now() - parsed.savedAt > maxAgeMs) {
                // 状态过期（比如隔了很久才切回来），丢弃缓存，让页面走正常请求逻辑。
                clear(pageKey);
                return null;
            }
            return parsed.data;
        } catch (error) {
            console.warn('[PageState] 读取状态失败：', error);
            return null;
        }
    }

    function clear(pageKey) {
        try {
            sessionStorage.removeItem(keyFor(pageKey));
        } catch (error) {
            // 忽略
        }
    }

    // 记录并恢复页面滚动位置，配合 load/save 一起使用体验更完整。
    function saveScroll(pageKey) {
        try {
            sessionStorage.setItem(keyFor(pageKey) + ':scroll', String(window.scrollY || 0));
        } catch (error) {
            // 忽略
        }
    }

    function restoreScroll(pageKey) {
        try {
            const raw = sessionStorage.getItem(keyFor(pageKey) + ':scroll');
            if (raw == null) return;
            const y = Number(raw);
            if (!Number.isFinite(y)) return;
            // 等待当前帧渲染完成后再滚动，避免内容还没渲染出来导致滚动无效。
            requestAnimationFrame(function () {
                requestAnimationFrame(function () {
                    window.scrollTo(0, y);
                });
            });
        } catch (error) {
            // 忽略
        }
    }

    // ------------------------------------------------------------------
    // “最近查看的主题详情页”记录，供全站导航栏“主题管理”链接使用。
    //
    // 背景：主题管理相关有两个页面——列表页 themes.html 和详情页
    // theme_detail.html?theme=xxx。此前所有页面的“主题管理”导航链接都
    // 硬编码指向 themes.html，导致用户在详情页中点开其他页面后，
    // 想通过导航栏“返回”时只能回到主题列表，而不是之前正在看的具体主题，
    // 体验上像是“状态丢失”。
    //
    // 方案：详情页每次成功加载后记录当前主题名到 sessionStorage；
    // 导航栏“主题管理”链接改为调用 goToThemes()，若最近访问记录未过期
    // （30 分钟内）则优先跳回该主题详情页，否则跳到主题列表页。
    // 用户仍可在主题列表页明确点击“查看全部主题”清除该记录。
    const LAST_THEME_KEY = STORAGE_PREFIX + 'last_viewed_theme';
    const LAST_THEME_MAX_AGE_MS = 30 * 60 * 1000;

    function rememberViewedTheme(themeName) {
        if (!themeName) return;
        try {
            sessionStorage.setItem(LAST_THEME_KEY, JSON.stringify({ theme: themeName, savedAt: Date.now() }));
        } catch (error) {
            // 忽略
        }
    }

    function getRememberedTheme() {
        try {
            const raw = sessionStorage.getItem(LAST_THEME_KEY);
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            if (!parsed || !parsed.theme || typeof parsed.savedAt !== 'number') return null;
            if (Date.now() - parsed.savedAt > LAST_THEME_MAX_AGE_MS) {
                sessionStorage.removeItem(LAST_THEME_KEY);
                return null;
            }
            return parsed.theme;
        } catch (error) {
            return null;
        }
    }

    function forgetViewedTheme() {
        try {
            sessionStorage.removeItem(LAST_THEME_KEY);
        } catch (error) {
            // 忽略
        }
    }

    // “主题管理”导航固定进入主题列表；最近主题只由列表页的“继续查看”入口恢复。
    function goToThemes() {
        window.location.href = 'themes.html';
    }

    global.PageState = {
        save: save,
        load: load,
        clear: clear,
        saveScroll: saveScroll,
        restoreScroll: restoreScroll,
        rememberViewedTheme: rememberViewedTheme,
        getRememberedTheme: getRememberedTheme,
        forgetViewedTheme: forgetViewedTheme,
    };
    global.goToThemes = goToThemes;

    // 页面卸载前（离开去往其他页面/关闭标签页）自动记录滚动位置。
    // 各页面仍需自行调用 PageState.save 保存业务数据，此处仅统一处理滚动。
    global.addEventListener('beforeunload', function () {
        if (global.PAGE_STATE_KEY) {
            saveScroll(global.PAGE_STATE_KEY);
        }
    });
})(window);
