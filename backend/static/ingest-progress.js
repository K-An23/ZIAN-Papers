(() => {
  const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);
  const STAGE_LABELS = {
    matched: "库中已有",
    fetched: "检索补齐",
    created: "原始信息入库",
    summarized: "总结完成",
    failed: "处理失败",
  };

  let timer = null;
  let activeTaskId = null;
  // 防止用户在取消/重试请求进行中重复点击导致重复请求（如连续两次取消、
  // 或取消尚未返回时又点重试）。
  let actionInFlight = false;

  const escapeHtml = (value) => String(value || "").replace(/[&<>'"]/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", "\"": "&quot;",
  }[char]));

  function getElements() {
    return {
      banner: document.getElementById("ingest-task-banner"),
      drawer: document.getElementById("ingest-progress-drawer"),
      content: document.getElementById("ingest-progress-content"),
    };
  }

  function render(task) {
    const { banner, drawer, content } = getElements();
    if (!banner || !drawer || !content) return;
    const failures = task.details.filter((item) => item.stage === "failed");
    const current = task.message || "等待处理...";
    banner.classList.remove("hidden");
    // 文案随状态变化，避免任务结束后仍显示「导入中」
    const bannerStyle = {
      completed: "bg-green-900/80 border-green-400",
      failed: "bg-red-900/80 border-red-400",
      cancelled: "bg-gray-800 border-gray-500",
    }[task.status] || "bg-blue-900/80 border-blue-400";
    const bannerText = {
      completed: `导入完成：共 ${task.total} 篇（库中已有 ${task.matched}、新增 ${task.fetched + task.created}、总结 ${task.summarized}${task.failed || task.not_found ? `、未成功 ${task.failed + task.not_found}` : ""}）`,
      failed: `导入失败：${escapeHtml(task.message || "请展开查看详情")}`,
      cancelled: "导入已取消",
    }[task.status] || `导入中：${task.processed}/${task.total}（${task.progress}%）`;
    banner.innerHTML = `<button class="w-full text-left ${bannerStyle} border rounded-lg px-4 py-3 text-white" onclick="window.ThemeIngestProgress.open()">主题「${escapeHtml(task.theme)}」${bannerText}</button>`;
    content.innerHTML = `
      <div class="flex items-start justify-between gap-4 mb-5">
        <div><h2 class="text-xl font-bold text-white">推送到主题「${escapeHtml(task.theme)}」</h2><p class="text-sm text-gray-400 mt-1">${escapeHtml(current)}</p></div>
        <button class="text-gray-300 hover:text-white text-2xl" onclick="window.ThemeIngestProgress.close()">&times;</button>
      </div>
      <div class="grid grid-cols-5 gap-2 text-xs mb-5 text-center">
        ${["matching", "searching", "inserting", "summarizing", "finalizing"].map((phase) => `<div class="rounded p-2 ${task.phase === phase ? "bg-blue-600 text-white" : "bg-gray-700 text-gray-300"}">${({ matching: "匹配库", searching: "检索补齐", inserting: "入库", summarizing: "AI 总结", finalizing: "完成" })[phase]}</div>`).join("")}
      </div>
      <div class="flex justify-between text-sm text-gray-300 mb-2"><span>总进度</span><span>${task.progress}%</span></div>
      <div class="w-full h-3 bg-gray-700 rounded-full mb-5"><div class="h-3 bg-blue-500 rounded-full transition-all" style="width:${task.progress}%"></div></div>
      <div class="grid grid-cols-3 sm:grid-cols-6 gap-2 mb-5 text-center">
        ${[["库中已有", task.matched, "text-slate-300"], ["检索补齐", task.fetched, "text-blue-400"], ["新入库", task.created, "text-cyan-400"], ["总结完成", task.summarized, "text-green-400"], ["失败", task.failed, "text-red-400"], ["未找到", task.not_found, "text-amber-400"]].map(([label, value, color]) => `<div class="bg-gray-800 rounded-lg p-3"><div class="font-mono text-2xl ${color}">${value}</div><div class="text-xs text-gray-400">${label}</div></div>`).join("")}
      </div>
      <div class="flex justify-between items-center mb-2"><h3 class="font-semibold text-white">处理明细</h3><span class="text-xs text-red-400">失败 ${failures.length} 项</span></div>
      <div class="space-y-2 max-h-80 overflow-y-auto">${task.details.length ? task.details.map((item) => `<div class="bg-gray-800 rounded p-3 text-sm"><div class="font-medium ${item.stage === "failed" ? "text-red-300" : "text-white"}">${item.stage === "failed" ? "✗" : "✓"} ${escapeHtml(item.title)}</div><div class="text-xs text-gray-400 mt-1">${escapeHtml(STAGE_LABELS[item.stage] || item.stage)}${item.matched_by ? ` · ${escapeHtml(item.matched_by)}` : ""}${item.error ? `：${escapeHtml(item.error)}` : ""}</div></div>`).join("") : "<p class=\"text-sm text-gray-400\">尚无已完成项目</p>"}</div>
      <div class="mt-5 flex justify-between gap-3">${TERMINAL_STATUSES.has(task.status) ? "" : `<button class="px-3 py-2 bg-red-700 hover:bg-red-600 rounded text-white text-sm" onclick="window.ThemeIngestProgress.cancel()">取消任务</button>`}${failures.length ? `<button class="ml-auto px-3 py-2 bg-amber-600 hover:bg-amber-500 rounded text-white text-sm" onclick="window.ThemeIngestProgress.retry()">重试失败项 (${failures.length})</button>` : ""}</div>`;
  }

  // 停止轮询并清理本地记录的任务 ID，避免任务失效后无限重试。
  function stopPolling() {
    clearInterval(timer);
    timer = null;
    activeTaskId = null;
    localStorage.removeItem("active_theme_ingest_task");
  }

  async function fetchTask() {
    if (!activeTaskId) return;
    let result;
    try {
      result = await api.themes.getIngestTask(activeTaskId);
    } catch (error) {
      // 任务已失效（如 404）或请求异常：停止轮询，清理状态，避免无限重试刷屏报错。
      console.error("获取推送任务状态失败，已停止轮询：", error);
      stopPolling();
      return;
    }
    const task = result?.data;
    if (!task) {
      console.error("推送任务返回数据为空，已停止轮询");
      stopPolling();
      return;
    }
    render(task);
    if (TERMINAL_STATUSES.has(task.status)) {
      const wasCompleted = task.status === "completed";
      stopPolling();
      if (wasCompleted && window.themeUtils?.initThemesPage) window.themeUtils.initThemesPage();
    }
  }

  function start(taskId) {
    activeTaskId = taskId;
    localStorage.setItem("active_theme_ingest_task", taskId);
    clearInterval(timer);
    fetchTask().catch(console.error);
    timer = setInterval(() => fetchTask().catch(console.error), 1500);
    open();
  }

  window.ThemeIngestProgress = {
    start,
    open: () => getElements().drawer?.classList.remove("hidden"),
    close: () => getElements().drawer?.classList.add("hidden"),
    async cancel() {
      // 原实现没有 try/catch，请求失败时会变成未处理的 Promise rejection，
      // 控制台报错但界面无任何反馈，用户会误以为点击没反应而反复点击。
      if (actionInFlight) return;
      actionInFlight = true;
      try {
        await api.themes.cancelIngestTask(activeTaskId);
        await fetchTask();
      } catch (error) {
        console.error("取消导入任务失败：", error);
        if (window.PlatformDialog) {
          window.PlatformDialog.toast("取消任务失败：" + (error.message || "网络错误"), "error");
        }
      } finally {
        actionInFlight = false;
      }
    },
    async retry() {
      if (actionInFlight) return;
      actionInFlight = true;
      try {
        const result = await api.themes.retryIngestTask(activeTaskId);
        if (result.data?.id) start(result.data.id);
      } catch (error) {
        console.error("重试导入任务失败：", error);
        if (window.PlatformDialog) {
          window.PlatformDialog.toast("重试失败：" + (error.message || "网络错误"), "error");
        }
      } finally {
        actionInFlight = false;
      }
    },
    restore() {
      const taskId = localStorage.getItem("active_theme_ingest_task");
      if (taskId) start(taskId);
    },
  };
})();
