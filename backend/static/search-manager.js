/*
 * arXiv 检索任务管理器。
 *
 * 状态由后端持久化到后台任务目录，而不是绑定浏览器 window：用户切换页面、刷新
 * 或重新打开检索页后都能重新查询同一个 task_id，并显示进行中状态或最终结果。
 */
(function (global) {
    const TASK_STORAGE_KEY = 'academic_platform_arxiv_preview_task_id';
    const POLL_INTERVAL_MS = 1500;

    const manager = {
        currentTask: null,
        pollTimer: null,
        listeners: new Set(),

        async startSearch(keywords, year, maxResults) {
            this.stopPolling();
            const payload = await global.api.crawler.startSearchTask(keywords, year, maxResults);
            if (!payload.success || !payload.data?.task_id) {
                throw new Error(payload.message || '无法创建 arXiv 检索任务');
            }
            this.currentTask = {
                id: payload.data.task_id,
                status: 'pending',
                metadata: { keywords, year, max_results: maxResults, results: null },
            };
            sessionStorage.setItem(TASK_STORAGE_KEY, this.currentTask.id);
            this._notify();
            this.poll();
            return this.currentTask.id;
        },

        async restore() {
            const taskId = sessionStorage.getItem(TASK_STORAGE_KEY);
            if (!taskId) return null;
            await this.refresh(taskId);
            return this.currentTask;
        },

        async refresh(taskId) {
            const payload = await global.api.crawler.getSearchTask(taskId);
            if (!payload.success || !payload.data) {
                sessionStorage.removeItem(TASK_STORAGE_KEY);
                this.currentTask = null;
                this.stopPolling();
                this._notify();
                return null;
            }
            this.currentTask = payload.data;
            if (this.isRunning()) {
                this.poll();
            } else {
                this.stopPolling();
            }
            this._notify();
            return this.currentTask;
        },

        poll() {
            if (this.pollTimer || !this.currentTask?.id) return;
            const tick = async () => {
                try {
                    await this.refresh(this.currentTask.id);
                } catch (error) {
                    console.warn('[SearchManager] 读取检索任务失败：', error);
                }
            };
            tick();
            this.pollTimer = global.setInterval(tick, POLL_INTERVAL_MS);
        },

        stopPolling() {
            if (this.pollTimer) global.clearInterval(this.pollTimer);
            this.pollTimer = null;
        },

        isRunning() {
            return ['pending', 'running'].includes(this.currentTask?.status);
        },

        getStatus() {
            return this.currentTask?.status || 'idle';
        },

        getResults() {
            return this.currentTask?.metadata?.results || [];
        },

        getContext() {
            const metadata = this.currentTask?.metadata || {};
            return this.currentTask ? {
                keywords: metadata.keywords || '',
                year: metadata.year || null,
                maxResults: metadata.max_results || 10,
            } : null;
        },

        getError() {
            return this.currentTask?.error || this.currentTask?.message || null;
        },

        subscribe(callback) {
            this.listeners.add(callback);
            return () => this.listeners.delete(callback);
        },

        _notify() {
            this.listeners.forEach(callback => callback(this.currentTask));
        },
    };

    global.SearchManager = manager;
})(window);
