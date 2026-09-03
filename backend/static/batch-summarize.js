/*
 * batch-summarize.js — 批量总结 / 一键总结 共用执行引擎
 *
 * 会议论文集页（conferences.html）与主题详情页（theme_detail.html）共用本模块，
 * 保证两页的批量总结行为完全一致（并发 Worker 池、进度条、取消、force 语义、
 * 失败标记、并发数设置与记忆），避免在两份页面代码里重复维护同样的逻辑。
 *
 * 页面用法：
 *   window.BatchSummarize 在页面加载后调用 createController(adapter) 生成控制器，
 *   之后控制器 .run(papers, { forceAll, skippedCount, infoMsg }) 即可执行批量总结。
 *   适配器 adapter 说明见 createController 下方注释。
 */
(function (global) {
  'use strict';

  const STORAGE_KEY = 'zian_summary_concurrency';
  const DEFAULT_CONCURRENCY = 10;
  const MIN_CONCURRENCY = 1;
  const MAX_CONCURRENCY = 20;

  function isFailedSummaryText(text) {
    if (!text) return false;
    const trimmed = text.trim();
    if (!trimmed) return false;
    return trimmed.startsWith('[SUMMARY_FAILED]') || trimmed.startsWith('❌') || trimmed.includes('**总结失败**');
  }

  function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
  }

  function clampConcurrency(value) {
    return Math.min(MAX_CONCURRENCY, Math.max(MIN_CONCURRENCY, Math.round(Number(value) || DEFAULT_CONCURRENCY)));
  }

  /**
   * adapter 字段说明：
   *   elements: { progress, progressBar, progressCount, progressStatus,
   *               cancelButton, mainButton, concurrency } —— 均为元素 id
   *   mainButtonIdleText: 空闲时主按钮文案（默认 '🤖 一键总结'）
   *   toast(message, type): 提示
   *   getSummaryOptions(): 读取当前页总结参数（不含 force，引擎按需置 force=true），
   *                        出错时抛错（引擎会 toast 并中止）
   *   paperConfOf(paper): 返回该论文所属数据库 conference（不允许返回空，引擎会判失败）
   *   summarizePaper(paper, conf, options): 调 api.papers.summarize(...)
   *   onRunStart({ total, concurrency, options }): 开始处理前回调（可写状态文本）
   *   onSuccess(paper, summary, conf, result): 单篇成功（可选）
   *   onFailure(paper, displayMsg, conf, rawMsg): 单篇失败（可选）
   *   onAfterEach(paper): 每篇处理后回调（例如整页重绘）
   *   onFinished({ cancelled, successCount, failCount, skippedCount, completed }): 全部结束
   *   setButtonsDisabled(disabled): 批量期间禁用/恢复页面其他入口按钮（可选）
   */
  function createController(adapter) {
    let isSummarizing = false;
    let isCancelled = false;

    function el(name) {
      const id = adapter.elements && adapter.elements[name];
      return id ? document.getElementById(id) : null;
    }

    function getConcurrency() {
      const input = el('concurrency');
      let raw = Number(input && input.value);
      if (!Number.isFinite(raw) || raw <= 0) {
        let saved = NaN;
        try { saved = Number(global.localStorage.getItem(STORAGE_KEY)); } catch (e) { /* ignore */ }
        raw = Number.isFinite(saved) && saved > 0 ? saved : DEFAULT_CONCURRENCY;
      }
      return clampConcurrency(raw);
    }

    function restoreConcurrency() {
      const input = el('concurrency');
      if (!input) return;
      let saved = NaN;
      try { saved = Number(global.localStorage.getItem(STORAGE_KEY)); } catch (e) { /* ignore */ }
      const raw = Number.isFinite(saved) && saved > 0 ? saved : Number(input.value) || DEFAULT_CONCURRENCY;
      input.value = String(clampConcurrency(raw));
    }

    function persistConcurrency() {
      const input = el('concurrency');
      if (!input) return;
      const normalized = getConcurrency();
      input.value = String(normalized);
      try { global.localStorage.setItem(STORAGE_KEY, String(normalized)); } catch (e) { /* ignore */ }
    }

    function showProgress(current, total, text) {
      const bar = el('progressBar');
      const count = el('progressCount');
      const status = el('progressStatus');
      const percent = total > 0 ? Math.round((current / total) * 100) : 0;
      if (bar) bar.style.width = `${percent}%`;
      if (count) count.textContent = `${current}/${total}`;
      if (status) status.textContent = text;
    }

    function setProgressVisible(visible) {
      const box = el('progress');
      if (box) box.classList.toggle('hidden', !visible);
    }

    function resetState() {
      isSummarizing = false;
      const main = el('mainButton');
      if (main) {
        main.disabled = false;
        main.classList.remove('opacity-50', 'cursor-not-allowed');
        if (adapter.mainButtonIdleText) main.textContent = adapter.mainButtonIdleText;
      }
      if (adapter.setButtonsDisabled) adapter.setButtonsDisabled(false);
    }

    function notify(message, type) {
      if (adapter.toast) adapter.toast(message, type);
    }

    /**
     * 执行批量总结：
     *   papers: 本次要处理的论文数组
     *   forceAll: true 时全部强制覆盖已有总结；false 时仅失败论文强制（用于一键总结）
     *   skippedCount / infoMsg: 用于“跳过已总结 N 篇”与空队列提示
     * 返回 true 表示已启动执行，false 表示已有任务在跑/未启动。
     */
    async function run(papers, options) {
      if (isSummarizing) {
        notify('已有批量总结任务正在运行，请等待完成', 'warning');
        return false;
      }
      const opts = options || {};
      const list = papers || [];
      const forceAll = !!opts.forceAll;
      const skippedCount = opts.skippedCount || 0;
      const infoMsg = opts.infoMsg || null;

      isSummarizing = true;
      isCancelled = false;

      const cancelBtn = el('cancelButton');
      if (cancelBtn) {
        cancelBtn.disabled = false;
        cancelBtn.textContent = '⏹ 取消';
      }
      const main = el('mainButton');
      if (main) {
        main.disabled = true;
        main.classList.add('opacity-50', 'cursor-not-allowed');
        main.textContent = '⏳ 总结中...';
      }
      if (adapter.setButtonsDisabled) adapter.setButtonsDisabled(true);
      setProgressVisible(true);
      showProgress(0, 1, '准备中...');

      if (!list.length) {
        const message = infoMsg || '当前没有需要处理的论文';
        showProgress(0, 0, message);
        resetState();
        notify(message, 'info');
        setTimeout(() => setProgressVisible(false), 2500);
        return false;
      }

      let baseOptions;
      try {
        baseOptions = adapter.getSummaryOptions ? adapter.getSummaryOptions() : null;
      } catch (err) {
        notify((err && err.message) ? err.message : String(err), 'error');
        resetState();
        setProgressVisible(false);
        return false;
      }

      const total = list.length;
      const concurrency = Math.min(getConcurrency(), total);
      if (adapter.onRunStart) adapter.onRunStart({ total, concurrency, options: baseOptions });

      let completed = 0;
      let successCount = 0;
      let failCount = 0;

      if (skippedCount > 0) {
        showProgress(0, total, `跳过 ${skippedCount} 篇已总结论文，开始处理剩余 ${total} 篇...`);
        await sleep(800);
      }

      async function processOne(paper, index) {
        let conf;
        try {
          conf = adapter.paperConfOf ? adapter.paperConfOf(paper) : (paper.source_lib || paper.conference || null);
        } catch (e) {
          conf = null;
        }
        // 一键总结对“总结失败”的论文、以及“重新总结选中”的全部论文，都必须 force=true，
        // 否则后端会命中“已有总结直接返回缓存”分支（旧的失败文案长度通常超过 100 字符）。
        const needForce = forceAll || isFailedSummaryText(paper.summary);
        const paperOptions = needForce
          ? Object.assign({}, baseOptions, { force: true })
          : baseOptions;

        try {
          if (!conf) throw new Error('无法确定论文所属数据库');
          const result = await adapter.summarizePaper(paper, conf, paperOptions);
          const summary = result.data && (result.data.raw_response || result.data.summary);
          if (result.success && summary) {
            successCount++;
            showProgress(completed, total, `✅ 论文 ${index + 1}/${total} 总结成功：${String(paper.title || '').substring(0, 30)}...`);
            if (adapter.onSuccess) await adapter.onSuccess(paper, summary, conf, result);
          } else {
            failCount++;
            const rawMsg = (result && result.message) || '未知错误';
            const displayMsg = `总结失败: ${rawMsg}`;
            showProgress(completed, total, `❌ 论文 ${index + 1}/${total} 总结失败: ${rawMsg}`);
            if (adapter.onFailure) await adapter.onFailure(paper, displayMsg, conf, rawMsg);
          }
        } catch (error) {
          failCount++;
          const body = (error && error.body) || {};
          const rawMsg = body.message || (error && error.message) || '未知错误';
          let displayMsg;
          if (body.step === 'download') {
            displayMsg = `下载失败: ${rawMsg}`;
          } else if (body.step === 'upload') {
            displayMsg = `上传失败: ${rawMsg}`;
          } else {
            displayMsg = `请求异常: ${rawMsg}`;
          }
          showProgress(completed, total, `❌ 论文 ${index + 1}/${total} ${displayMsg}`);
          if (adapter.onFailure) await adapter.onFailure(paper, displayMsg, conf, rawMsg);
        }

        completed++;
        showProgress(completed, total, `已完成 ${completed}/${total}（成功 ${successCount}，失败 ${failCount}）`);
        if (adapter.onAfterEach) await adapter.onAfterEach(paper);
      }

      // 并发 Worker 池：共享游标 nextIndex，任意时刻在途请求数恒定为 concurrency
      let nextIndex = 0;
      async function worker() {
        while (nextIndex < list.length) {
          if (isCancelled) return;
          const currentIndex = nextIndex++;
          await processOne(list[currentIndex], currentIndex);
        }
      }
      await Promise.all(Array.from({ length: concurrency }, () => worker()));

      if (isCancelled) {
        showProgress(completed, total, `⚠️ 已取消，完成 ${completed}/${total}，成功 ${successCount}，失败 ${failCount}`);
      } else {
        let msg = `🎉 全部完成！成功 ${successCount} 篇，失败 ${failCount} 篇`;
        if (skippedCount > 0) msg += `，跳过 ${skippedCount} 篇`;
        showProgress(total, total, msg);
      }

      resetState();
      if (adapter.onFinished) {
        try {
          await adapter.onFinished({ cancelled: isCancelled, successCount, failCount, skippedCount, completed });
        } catch (e) { /* 页面回调异常不影响引擎状态 */ }
      }
      setTimeout(() => setProgressVisible(false), 5000);
      return true;
    }

    function cancel() {
      if (!isSummarizing) return;
      isCancelled = true;
      const cancelBtn = el('cancelButton');
      if (cancelBtn) {
        cancelBtn.disabled = true;
        cancelBtn.textContent = '取消中...';
      }
      showProgress(0, 0, '⏳ 正在取消，请稍候...');
    }

    return {
      run,
      cancel,
      isBusy: () => isSummarizing,
      getConcurrency,
      restoreConcurrency,
      persistConcurrency,
      isFailedSummaryText,
    };
  }

  global.BatchSummarize = {
    createController,
    isFailedSummaryText,
    DEFAULT_CONCURRENCY,
    MAX_CONCURRENCY,
  };
})(window);
