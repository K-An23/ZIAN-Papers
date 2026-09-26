// API 客户端 - 连接新的后端 API
const API_BASE = '/api/v1';

// 通用请求封装
async function apiRequest(endpoint, options = {}) {
    const url = `${API_BASE}${endpoint}`;
    const defaultOptions = {
        headers: {
            'Content-Type': 'application/json',
        },
    };

    try {
        const response = await fetch(url, { ...defaultOptions, ...options });
        // 非 2xx 响应也尝试解析 JSON body，FastAPI 的 HTTPException 会返回
        // { detail: "..." }，全局异常处理器返回 { success: false, message: "..." }，
        // 优先把这些具体错误信息带给调用方，而不是丢弃成笼统的 HTTP 状态码文案。
        let body = null;
        try {
            body = await response.json();
        } catch (parseError) {
            body = null;
        }
        if (!response.ok) {
            const detail = body && (body.detail || body.message);
            const error = new Error(detail || `HTTP error! status: ${response.status}`);
            error.status = response.status;
            error.body = body;
            throw error;
        }
        return body;
    } catch (error) {
        console.error('API request failed:', error);
        throw error;
    }
}

// API 方法集合
const api = {
    // 论文相关
    papers: {
        // 搜索论文
search: (params = {}) => {
const queryParams = new URLSearchParams();
if (params.q) queryParams.append('q', params.q);
if (params.conference) queryParams.append('conference', params.conference);
if (params.year) queryParams.append('year', params.year);
if (params.theme) queryParams.append('theme', params.theme);
if (params.page) queryParams.append('page', params.page);
if (params.size) queryParams.append('size', params.size);
if (params.sort_by) queryParams.append('sort_by', params.sort_by);
return apiRequest(`/papers/search?${queryParams.toString()}`);
        },

        // 获取论文详情
        get: (paperId, conference) => {
            return apiRequest(`/papers/${paperId}?conference=${conference}`);
        },

        // 更新论文
        update: (paperId, conference, data) => {
            return apiRequest(`/papers/${paperId}?conference=${conference}`, {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 更新论文总结
        updateSummary: (paperId, conference, summary) => {
            return apiRequest(`/papers/${paperId}/summary?conference=${encodeURIComponent(conference)}`, {
                method: 'PATCH',
                body: JSON.stringify({ summary }),
            });
        },

        // 删除论文总结
        deleteSummary: (paperId, conference) => {
            return apiRequest(`/papers/${paperId}/summary?conference=${encodeURIComponent(conference)}`, {
                method: 'DELETE',
            });
        },

        // 调用 LLM 重新/首次生成论文总结
        summarize: (paperId, conference, options = {}) => {
            return apiRequest(`/papers/${paperId}/summarize?conference=${encodeURIComponent(conference)}`, {
                method: 'POST',
                body: JSON.stringify(options),
            });
        },

        // 更新论文主题
        updateTheme: (paperId, conference, theme) => {
            return apiRequest(`/papers/${paperId}/theme?conference=${encodeURIComponent(conference)}`, {
                method: 'PATCH',
                body: JSON.stringify({ theme }),
            });
        },

        // 论文 AI 对话（多轮问答）
        chat: (paperId, conference, data) => {
            return apiRequest(`/papers/${paperId}/chat?conference=${encodeURIComponent(conference)}`, {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 将对话内容融合到总结
        refineSummary: (paperId, conference, data) => {
            return apiRequest(`/papers/${paperId}/summary/refine?conference=${encodeURIComponent(conference)}`, {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 获取统计信息
        getStats: () => {
            return apiRequest('/papers/stats/overview');
        },

        // 获取所有论文库及其可用年份（供前端动态更新年份选择器）
        getLibraries: () => {
            return apiRequest('/papers/libraries');
        },

        // 按标题精确搜索单篇论文（用于"实验现象/问题解决"页面关联论文查找）
        searchByTitle: (query, exact = false) => {
            const queryParams = new URLSearchParams();
            queryParams.append('q', exact ? `"${query}"` : query);
            queryParams.append('size', '20');
            return apiRequest(`/papers/search?${queryParams.toString()}`);
        },
    },

    // 自定义论文库相关
    customLibraries: {
        // 获取所有自定义库
        list: () => {
            return apiRequest('/custom-libraries');
        },

        // 创建自定义库
        create: (name, description = '') => {
            return apiRequest('/custom-libraries', {
                method: 'POST',
                body: JSON.stringify({ name, description }),
            });
        },

        // 重命名/更新描述
        update: (libId, data) => {
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}`, {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 删除自定义库
        remove: (libId) => {
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}`, {
                method: 'DELETE',
            });
        },

        // 分页获取库内论文
        getPapers: (libId, page = 1, pageSize = 9, keywords = '') => {
            const queryParams = new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
            if (keywords) queryParams.append('keywords', keywords);
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}/papers?${queryParams.toString()}`);
        },

        // 添加论文
        addPaper: (libId, paper) => {
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}/papers`, {
                method: 'POST',
                body: JSON.stringify(paper),
            });
        },

        // 更新库内单篇论文
        updatePaper: (libId, paperId, data) => {
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}/papers/${encodeURIComponent(paperId)}`, {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 从自定义论文库中移除一篇论文
        removePaper: (libId, paperId) => {
            return apiRequest(`/custom-libraries/${encodeURIComponent(libId)}/papers/${encodeURIComponent(paperId)}`, {
                method: 'DELETE',
            });
        },
    },

    // 会议论文库数据库文件导入（上传 .db → 严格格式检查 → 覆盖导入）
    libraryDb: {
        // 目标库信息：数据库文件绝对路径、当前论文数、备份目录等
        getInfo: (libId) => {
            return apiRequest(`/library-db/${encodeURIComponent(libId)}/info`);
        },

        // 仅做格式检查（不落任何数据），返回完整校验报告
        validate: (libId, file) => {
            const form = new FormData();
            form.append('file', file, file.name);
            // headers 传空对象覆盖默认的 JSON Content-Type，让浏览器自行补上 multipart 边界
            return apiRequest(`/library-db/${encodeURIComponent(libId)}/validate`, {
                method: 'POST',
                body: form,
                headers: {},
            });
        },

        // 校验通过则覆盖替换该库的数据库文件（自动备份原文件）
        importFile: (libId, file) => {
            const form = new FormData();
            form.append('file', file, file.name);
            return apiRequest(`/library-db/${encodeURIComponent(libId)}/import`, {
                method: 'POST',
                body: form,
                headers: {},
            });
        },
    },

    // 主题相关
    themes: {
        // 获取所有主题
        list: () => {
            return apiRequest('/themes');
        },

        // 新建（预建）空主题：不要求已经有论文，供"先把主题/目录建好、再往里放论文"使用。
        // 主题由论文的 theme 字段推导，本方法把它登记进后端的 theme_registry.json，
        // 登记后它会立刻出现在主题列表、文件夹树与「更改主题」弹窗里（paper_count=0）。
        create: (name, keywords) => {
            const body = { name };
            if (Array.isArray(keywords) && keywords.length) body.keywords = keywords;
            return apiRequest('/themes', {
                method: 'POST',
                body: JSON.stringify(body),
            });
        },

        // 获取主题关联图数据（基于真实共现统计）
        getRelationships: () => {
            return apiRequest('/themes/relationships');
        },

        // ── 主题分组（子树目录）API ──

        // 获取分组树结构
        getGroups: () => {
            return apiRequest('/themes/groups');
        },

        // 创建新分组（parentId 非空时创建为其子文件夹）
        createGroup: (name, parentId = null) => {
            return apiRequest('/themes/groups', {
                method: 'POST',
                body: JSON.stringify({ name, parent_id: parentId || null }),
            });
        },

        // 重命名分组
        renameGroup: (groupId, newName) => {
            return apiRequest(`/themes/groups/${encodeURIComponent(groupId)}`, {
                method: 'PUT',
                body: JSON.stringify({ name: newName }),
            });
        },

        // 删除分组
        deleteGroup: (groupId) => {
            return apiRequest(`/themes/groups/${encodeURIComponent(groupId)}`, {
                method: 'DELETE',
            });
        },

        // 将主题移入分组
        assignThemeToGroup: (themeName, groupId) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/group`, {
                method: 'PUT',
                body: JSON.stringify({ group_id: groupId }),
            });
        },

        // 获取主题下的论文
        getPapers: (themeName) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/papers`);
        },

        // 获取主题统计
        getStats: (themeName) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/stats`);
        },

        // 设置主题关键词
        setKeywords: (themeName, keywords) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/keywords`, {
                method: 'POST',
                body: JSON.stringify(keywords),
            });
        },

        // 重命名主题
        rename: (oldName, newName) => {
            return apiRequest(`/themes/${encodeURIComponent(oldName)}`, {
                method: 'PUT',
                body: JSON.stringify({ new_name: newName }),
            });
        },

        // 获取主题分析
        getAnalysis: (themeName) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/analysis`);
        },

        // 更新主题分析（analysis_content 字段）
        updateAnalysis: (themeName, content) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/analysis`, {
                method: 'POST',
                body: JSON.stringify({ analysis_content: content }),
            });
        },

        // AI 生成主题分析
        generateAnalysis: (themeName, options) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/generate-analysis`, {
                method: 'POST',
                body: JSON.stringify(options),
            });
        },

        // 获取主题元数据统计
        getMetadataStats: (themeName) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/metadata-stats`);
        },

        // 导入论文到主题
        ingest: (themeName, data) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}/ingest`, {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 删除主题（清空论文主题标签，不删除论文）
        remove: (themeName) => {
            return apiRequest(`/themes/${encodeURIComponent(themeName)}`, {
                method: 'DELETE',
            });
        },

        // 获取导入任务状态
        getIngestTask: (taskId) => {
            return apiRequest(`/themes/ingest/tasks/${encodeURIComponent(taskId)}`);
        },

        // 取消导入任务
        cancelIngestTask: (taskId) => {
            return apiRequest(`/themes/ingest/tasks/${encodeURIComponent(taskId)}/cancel`, {
                method: 'POST',
            });
        },

        // 重试导入任务中的失败项
        retryIngestTask: (taskId) => {
            return apiRequest(`/themes/ingest/tasks/${encodeURIComponent(taskId)}/retry`, {
                method: 'POST',
            });
        },
    },

    // 系统设置相关
    settings: {
        // 获取 API 配置列表
        getApiProfiles: () => {
            return apiRequest('/settings/api-profiles');
        },

        // 获取指定类型提示词
        getPrompt: (promptType) => {
            return apiRequest(`/settings/prompts/${promptType}`);
        },

        // 更新指定类型提示词
        updatePrompt: (promptType, content) => {
            return apiRequest(`/settings/prompts/${promptType}`, {
                method: 'PUT',
                body: JSON.stringify({ content }),
            });
        },

        // 重置指定类型提示词
        resetPrompt: (promptType) => {
            return apiRequest(`/settings/prompts/${promptType}/reset`, {
                method: 'POST',
            });
        },

        // 获取用户偏好
        getUserPreferences: () => {
            return apiRequest('/settings/user-preferences');
        },

        // 更新用户偏好
        updateUserPreferences: (data) => {
            return apiRequest('/settings/user-preferences', {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 获取后台任务列表
        getBackgroundTasks: (limit = 30) => {
            return apiRequest(`/settings/background-tasks?limit=${limit}`);
        },
    },

    // 系统监控相关
    system: {
        // 获取系统状态（CPU/内存/磁盘/网络）
        getStatus: () => {
            return apiRequest('/system/status');
        },

        // 获取系统日志
        getLogs: (params = {}) => {
            const queryParams = new URLSearchParams();
            if (params.limit) queryParams.append('limit', params.limit);
            if (params.levels) queryParams.append('levels', params.levels);
            return apiRequest(`/system/logs?${queryParams.toString()}`);
        },

        // 获取数据库结构信息（表结构、记录数）
        getDbSchema: () => {
            return apiRequest('/system/db-schema');
        },
    },

    // 数据源检测
    dataSources: {
        // 获取数据源状态
        getStatus: (force = false) => {
            return apiRequest(`/data-sources/status${force ? '?force=true' : ''}`);
        },
    },

    // 仪表盘
    dashboard: {
        // 获取仪表盘概览数据
        getOverview: () => {
            return apiRequest('/dashboard/overview');
        },
    },

    // AI 每日情报
    dailyBriefing: {
        // 获取可用日期列表
        getDates: () => {
            return apiRequest('/daily-briefing/dates');
        },

        // 获取指定日期日报
        get: (date, refresh = false) => {
            const queryParams = new URLSearchParams();
            if (date) queryParams.append('date', date);
            if (refresh) queryParams.append('refresh', 'true');
            return apiRequest(`/daily-briefing?${queryParams.toString()}`);
        },

        // 创建日报生成任务
        generate: () => {
            return apiRequest('/daily-briefing/generate', { method: 'POST' });
        },

        // 同步量子位当天内容
        syncQbitai: () => {
            return apiRequest('/daily-briefing/qbitai/sync', { method: 'POST' });
        },
    },

    // ArXiv 爬取相关
    crawler: {
        // 创建可跨页面恢复的 ArXiv 预览检索任务
        startSearchTask: (keywords, year, maxResults = 10) => {
            return apiRequest('/arxiv/search/tasks', {
                method: 'POST',
                body: JSON.stringify({ keywords, year, max_results: maxResults }),
            });
        },

        // 查询 ArXiv 预览检索任务状态与完成结果
        getSearchTask: (taskId) => apiRequest(`/arxiv/search/tasks/${encodeURIComponent(taskId)}`),

        // 兼容旧页面的同步式搜索接口
        search: (keywords, year, maxResults = 10) => {
            return apiRequest('/arxiv/search', {
                method: 'POST',
                body: JSON.stringify({ keywords, year, max_results: maxResults }),
            });
        },

        // 启动批量爬取（按关键词 + 年份列表）
        crawl: (keywords, years, maxResultsPerYear = 100) => {
            return apiRequest('/arxiv/crawl', {
                method: 'POST',
                body: JSON.stringify({ keywords, years, max_results_per_year: maxResultsPerYear }),
            });
        },

        // 导入论文到本地 arXiv 论文库
        importPapers: (papers) => {
            return apiRequest('/arxiv/import', {
                method: 'POST',
                body: JSON.stringify({ papers }),
            });
        },

        // 获取任务状态
        getTask: (taskId) => {
            return apiRequest(`/arxiv/tasks/${taskId}`);
        },

        // 获取所有任务
        getTasks: () => {
            return apiRequest('/arxiv/tasks');
        },

        // 获取今日统计（兼容旧接口）
        getTodayStats: async () => {
            try {
                const response = await apiRequest('/arxiv/tasks');
                const tasks = response.data || [];
                const today = new Date().toISOString().split('T')[0];
                const todayTasks = tasks.filter(t => t.created_at && t.created_at.startsWith(today));

                return {
                    success: true,
                    stats: {
                        total_added: todayTasks.reduce((sum, t) => sum + (t.papers_added || 0), 0),
                        tasks: todayTasks,
                        last_update: todayTasks.length > 0 ? todayTasks[0].created_at : null,
                    }
                };
            } catch (e) {
                return { success: false, stats: { total_added: 0, tasks: [] } };
            }
        },

        // 获取爬取状态（兼容旧接口）
        getStatus: async () => {
            try {
                const response = await apiRequest('/arxiv/tasks');
                const tasks = response.data || [];
                const runningTask = tasks.find(t => t.status === 'running');

                return {
                    success: true,
                    status: {
                        current_task: runningTask || null,
                        next_daily_crawl: null, // 新后端暂无此字段
                    }
                };
            } catch (e) {
                return { success: false, status: { current_task: null } };
            }
        },
    },

    // 提取相关（现象、问题解决方案）
    extraction: {
        // 获取现象列表（可选搜索关键词，后端过滤）
        getPhenomena: (search) => {
            const queryParams = new URLSearchParams();
            if (search) queryParams.append('search', search);
            const qs = queryParams.toString();
            return apiRequest(`/extraction/phenomena${qs ? '?' + qs : ''}`);
        },

        // 创建现象（content 必填，paper_ids 可选）
        createPhenomenon: (data) => {
            return apiRequest('/extraction/phenomena', {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 更新现象
        updatePhenomenon: (id, data) => {
            return apiRequest(`/extraction/phenomena/${id}`, {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 删除现象
        deletePhenomenon: (id) => {
            return apiRequest(`/extraction/phenomena/${id}`, {
                method: 'DELETE',
            });
        },

        // 合并现象：将 sourceId 合并进 targetId
        mergePhenomena: (targetId, sourceId) => {
            return apiRequest(`/extraction/phenomena/${targetId}/merge`, {
                method: 'POST',
                body: JSON.stringify({ source_id: sourceId, target_id: targetId }),
            });
        },

        // 获取问题解决方案列表
        getProblemSolutions: (search) => {
            const queryParams = new URLSearchParams();
            if (search) queryParams.append('search', search);
            const qs = queryParams.toString();
            return apiRequest(`/extraction/problem-solutions${qs ? '?' + qs : ''}`);
        },

        // 创建问题-解决方案
        createProblemSolution: (data) => {
            return apiRequest('/extraction/problem-solutions', {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 更新问题-解决方案
        updateProblemSolution: (id, data) => {
            return apiRequest(`/extraction/problem-solutions/${id}`, {
                method: 'PUT',
                body: JSON.stringify(data),
            });
        },

        // 删除问题-解决方案
        deleteProblemSolution: (id) => {
            return apiRequest(`/extraction/problem-solutions/${id}`, {
                method: 'DELETE',
            });
        },

        // 合并问题-解决方案：将 sourceId 合并进 targetId
        mergeProblemSolutions: (targetId, sourceId) => {
            return apiRequest(`/extraction/problem-solutions/${targetId}/merge`, {
                method: 'POST',
                body: JSON.stringify({ source_id: sourceId, target_id: targetId }),
            });
        },

        // 检查论文是否已发布
        checkPublished: (paperId) => {
            return apiRequest(`/extraction/check-published/${paperId}`);
        },

        // 查询论文关联的提取结果（现象 + 解决方案）
        getByPaperId: (paperId) => {
            return apiRequest(`/extraction/by-paper/${encodeURIComponent(paperId)}`);
        },

        // 发布论文
        publish: (paperId, data) => {
            return apiRequest('/extraction/publish', {
                method: 'POST',
                body: JSON.stringify({ paper_id: paperId, ...data }),
            });
        },

        // 手动发布
        publishManual: (data) => {
            return apiRequest('/extraction/publish-manual', {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 提取单篇论文
        extractPaper: (data) => {
            return apiRequest('/extraction/extract-paper', {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 发布到全局数据库（force=true 时覆盖已有记录）
        publishWithForce: (data, force = false) => {
            return apiRequest(`/extraction/publish?force=${force ? 'true' : 'false'}`, {
                method: 'POST',
                body: JSON.stringify(data),
            });
        },

        // 从全局知识库移除某论文的自动提取发布记录（论文提取/总结失败后的同步清理，幂等）
        unpublishPaper: (paperId) => {
            return apiRequest(`/extraction/paper/${encodeURIComponent(paperId)}/unpublish`, {
                method: 'POST',
            });
        },
    },
};

// 导出 API
window.api = api;
window.API_BASE = API_BASE;
