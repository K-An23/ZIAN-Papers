/*
 * ZIAN-Papers for Zotero —— 论文区上方横栏的按钮 + 横栏下面的主题趋势视图
 *
 * ============================ 为什么单独一个文件 ============================
 *
 * 用户的要求（2026-09-28）：
 *   · 「主题部分应该是做成按钮放在上面（不是放在 tools 那个地方），是放在论文区的上方
 *     （那一横栏，包括有 展示/折叠侧边栏、新建条目、通过标识符添加条目等那一栏），
 *     我希望是点一下，然后下面就会展示对应的主题趋势内容还有对应的数据集统计等
 *     （类似于点击 graph view 的效果）」
 *   · 「AI 总结…这个应该也放在上方的那个横栏的按钮，而不应该放到 tools，
 *     点一下默认能够一键对没总结的论文条目进行总结（这个按键应该有一个下拉：
 *     一键全部重新总结、一键对未总结的再总结、多选进行总结），在后台跑，
 *     最好可以在上方显示进度条」
 *   · 「AI 总结的作用域…应该是在某个主题区域，比如我点开了一个主题区域，
 *     那么我就在这个页面上点击 AI 总结」（→ 作用域 = 当前选中的文件夹子树，不是整个库）
 *
 * 这些都是**主窗口的界面装配**（往 Zotero 自己的 DOM 里插东西），与 zian.js 里的
 * 数据/渲染逻辑是两件事，混在一起会让那个文件更难读，所以单独放这里。
 * 本文件不碰数据库，只调 zian 实例与 zian-agent 的方法。
 *
 * ============================ 插在哪儿（查过 Zotero 源码） ============================
 *
 * 从 `omni.ja` 里的 `chrome/content/zotero/zoteroPane.xhtml` 读到：
 *   <vbox id="zotero-items-pane-container">
 *     <toolbar id="zotero-toolbar-item-tree">
 *       <hbox id="zotero-items-toolbar"> …各种按钮… <spacer flex="1"/> <quick-search-textbox/> </hbox>
 *     </toolbar>
 *     <hbox id="zotero-items-pane" class="virtualized-table-container" flex="1">
 *       <html:div id="zotero-items-tree"></html:div>
 *     </hbox>
 *   </vbox>
 * 所以：
 *   · 两个按钮插进 `#zotero-items-toolbar`，放在 `<spacer>` **之前**（与新建条目等按钮同组、左对齐）
 *   · 主题视图插在 `#zotero-toolbar-item-tree` 与 `#zotero-items-pane` **之间**：
 *     它就在横栏正下方，显示时占用垂直空间、论文列表自动缩小（论文列表是 flex="1"）
 *
 * ============================ 图形怎么来 ============================
 *
 * Zotero 自己的按钮靠 CSS 给 `#zotero-tb-xxx` 设 `background-image`，插件加不了自己的 CSS 规则
 * 到那份样式表里，所以这里**用内联样式**给按钮设我们自己的图标
 * （`chrome://zian-papers/content/icons/zian-16.svg`，与侧栏竖栏图标同一套视觉）。
 */

var ZIANUI = {
	HTML_NS: "http://www.w3.org/1999/xhtml",

	/** 主题视图一次显示的最大主题数（防止极端情况下卡住界面） */
	THEME_LIMIT: 400,

	/* ------------------------------------------------------------ 装配 */

	/** 幂等安装：按钮 / 进度条 / 主题视图容器。重复调用什么都不做。 */
	install(zian, win) {
		// 第一行就记日志：这样"到底有没有被调用"在诊断文件里是能分辨的。
		// 教训（2026-09-28）：bootstrap 里那颗裸 `ZIANUI.install(...)` 抛了 ReferenceError，
		// 函数压根没进来，而错误被外层 catch 吞进一份随后会被覆盖的记录里 ——
		// 诊断文件看起来"什么都没发生"，其实什么都没装。
		zian.d("ZIANUI.install 进入（win=" + ((win && win.location) ? win.location.href : "?") + "）");
		try {
			const doc = win.document;
			const bar = doc.getElementById("zotero-items-toolbar");
			const container = doc.getElementById("zotero-items-pane-container");
			if (!bar || !container) {
				zian.d("ZIANUI.install：找不到论文区横栏（#zotero-items-toolbar），跳过");
				return false;
			}
			const spacer = bar.querySelector("spacer") || null;

			// 为什么要这么啰嗦地记日志：界面这东西**我离线测不到真机效果**，
			// 而"按钮有没有真的插进去"必须有可核对的凭据（诊断文件），
			// 否则只能靠用户说"没看到"。所以把关键事实逐条写下来。
			zian.d("ZIANUI.install：横栏 #zotero-items-toolbar 找到（子元素 " + bar.children.length
				+ " 个），spacer=" + (spacer ? "有" : "无（按钮会追加到末尾）")
				+ "，已存在按钮=" + (doc.getElementById("zian-tb-summary") ? "是" : "否"));

			if (!doc.getElementById("zian-tb-summary")) {
				const bSum = this.makeButton(zian, doc, "zian-tb-summary",
					"ZIAN：AI 总结（走你自己的 cbc 额度）", "menu");
				const pop = doc.createXULElement("menupopup");
				const mi = (label, fn) => {
					const m = doc.createXULElement("menuitem");
					m.setAttribute("label", label);
					m.addEventListener("command", () => {
						try {
							fn();
						}
						catch (e) {
							zian.d("菜单项执行失败: " + e);
						}
					});
					pop.appendChild(m);
				};
				mi("总结「未总结的」论文（当前主题区域）", () => this.runBatch(zian, win, "missing"));
				mi("全部重新总结（当前主题区域）", () => this.runBatch(zian, win, "all"));
				mi("总结选中的条目", () => this.runBatch(zian, win, "selected"));
				mi("停止当前的批量任务", () => this.stopBatch(zian, win));
				bSum.appendChild(pop);
				bar.insertBefore(bSum, spacer);
				zian.d("ZIANUI：已创建 AI 总结按钮（下拉 " + pop.children.length + " 项）");
			}

			if (!doc.getElementById("zian-tb-theme")) {
				const bTheme = this.makeButton(zian, doc, "zian-tb-theme",
					"ZIAN：主题趋势与数据集统计（在下方展开）", null);
				bTheme.addEventListener("command", () => this.toggleThemeView(zian, win));
				bar.insertBefore(bTheme, spacer);
				zian.d("ZIANUI：已创建主题趋势按钮");
			}

			if (!doc.getElementById("zian-tb-progress-box")) {
				const box = doc.createXULElement("hbox");
				box.id = "zian-tb-progress-box";
				box.setAttribute("align", "center");
				box.setAttribute("hidden", "true");
				box.style.marginLeft = "6px";
				const lab = doc.createXULElement("label");
				lab.id = "zian-tb-progress-label";
				lab.style.fontSize = "11px";
				lab.style.marginRight = "4px";
				const pr = doc.createElementNS(this.HTML_NS, "progress");
				pr.id = "zian-tb-progress";
				pr.setAttribute("max", "100");
				pr.setAttribute("value", "0");
				pr.style.width = "120px";
				box.appendChild(lab);
				box.appendChild(pr);
				bar.insertBefore(box, spacer);
				zian.d("ZIANUI：已创建进度条（默认隐藏）");
			}

			const view = this.ensureThemeView(zian, win);
			zian.d("ZIANUI：横栏按钮与主题视图已就绪"
				+ (view ? "（主题视图 id=" + view.id + "，父容器="
					+ (view.parentNode ? (view.parentNode.id || view.parentNode.tagName) : "?")
					+ "，默认 hidden=" + view.hasAttribute("hidden") + "）" : "（主题视图未创建！）"));
			// 装完稍等再量一次尺寸：刚插入时窗口可能还没完成布局，量出来是 0 会误判。
			// 这一步的目标只有一个 —— 把"插进去了"和"看得见"分开。见 logGeometry 的说明。
			try {
				setTimeout(() => this.logGeometry(zian, win), 3000);
			}
			catch (e) {}
			return true;
		}
		catch (e) {
			zian.d("ZIANUI.install 失败: " + ((e && e.message) ? e.message : e));
			return false;
		}
	},

	/**
	 * 界面自检：量一次真实几何尺寸并写进诊断文件。
	 *
	 * 为什么非要有这个：**"插进 DOM"与"用户看得见"是两件事**。
	 * 元素插对了但宽高是 0（被 `hidden`、被样式吃掉、父容器没布局）在日志里
	 * 和成功一模一样，而我拿不到截图 —— 只能靠尺寸说话：
	 *   · 20x24 这种数字 = 真的渲染出来了
	 *   · 0x0 = 插进去了但看不见（要修）
	 * 所以每次启动都量一次，一行字就能区分这两种情况。
	 *
	 * 注意：进度条与主题视图**默认就是隐藏的**（按设计），它们量出 0x0 是正常的，
	 * 所以只有"本该可见"的两个按钮会进告警。
	 */
	logGeometry(zian, win) {
		try {
			const doc = win.document;
			const parts = [];
			const bad = [];
			// 应该始终可见的
			const mustSee = ["zian-tb-summary", "zian-tb-theme"];
			// 默认隐藏的（量到 0x0 属正常，只记录不告警）
			const mayHide = ["zian-tb-progress-box", "zian-theme-view"];
			for (const id of mustSee.concat(mayHide)) {
				const el = doc.getElementById(id);
				if (!el) {
					parts.push(id + "=缺失");
					if (mustSee.indexOf(id) >= 0) {
						bad.push(id + "=缺失");
					}
					continue;
				}
				let w = -1;
				let h = -1;
				try {
					const r = el.getBoundingClientRect();
					w = Math.round(r.width);
					h = Math.round(r.height);
				}
				catch (e) {}
				const parent = el.parentNode
					? (el.parentNode.id || el.parentNode.localName || el.parentNode.tagName || "?")
					: "无父节点";
				const hidden = el.hasAttribute("hidden") ? "(hidden)" : "";
				parts.push(id + "=" + w + "x" + h + "@" + parent + hidden);
				if (mustSee.indexOf(id) >= 0 && (w <= 0 || h <= 0)) {
					bad.push(id + "=" + w + "x" + h);
				}
			}
			const bar = doc.getElementById("zotero-items-toolbar");
			zian.d("ZIANUI 界面自检：横栏子元素 " + (bar ? bar.children.length : "?") + " 个；"
				+ parts.join("；"));
			if (bad.length) {
				zian.d("ZIANUI 界面自检：**本该可见的元素尺寸为 0 或缺失**（用户很可能看不到按钮）："
					+ bad.join("、"));
			}
			zian.flushDiag();
		}
		catch (e) {
			zian.d("ZIANUI 界面自检失败: " + ((e && e.message) ? e.message : e));
		}
	},

	uninstall(zian, win) {
		try {
			const doc = win.document;
			for (const id of ["zian-tb-summary", "zian-tb-theme", "zian-tb-progress-box",
				"zian-theme-view"]) {
				const el = doc.getElementById(id);
				if (el && el.parentNode) {
					el.parentNode.removeChild(el);
				}
			}
		}
		catch (e) {}
	},

	makeButton(zian, doc, id, tooltip, type) {
		const b = doc.createXULElement("toolbarbutton");
		b.id = id;
		b.className = "zotero-tb-button";
		b.setAttribute("tabindex", "-1");
		b.setAttribute("tooltiptext", tooltip);
		if (type) {
			b.setAttribute("type", type);
			b.setAttribute("wantdropmarker", "true");
		}
		// 图标：内联样式（见文件头说明）
		b.style.backgroundImage = "url(\"chrome://zian-papers/content/icons/zian-16.svg\")";
		b.style.backgroundRepeat = "no-repeat";
		b.style.backgroundPosition = "center";
		b.style.minWidth = "26px";
		b.style.minHeight = "24px";
		return b;
	},

	/* ------------------------------------------------------------ 进度条 */

	/** opts = {done, total, text} ；传 null 表示隐藏 */
	setProgress(zian, win, opts) {
		try {
			const doc = win.document;
			const box = doc.getElementById("zian-tb-progress-box");
			if (!box) {
				return;
			}
			const lab = doc.getElementById("zian-tb-progress-label");
			const pr = doc.getElementById("zian-tb-progress");
			if (!opts) {
				box.setAttribute("hidden", "true");
				return;
			}
			box.removeAttribute("hidden");
			const total = Math.max(1, opts.total || 0);
			const done = Math.max(0, opts.done || 0);
			if (pr) {
				pr.setAttribute("max", String(total));
				pr.setAttribute("value", String(done));
			}
			if (lab) {
				lab.setAttribute("value", (opts.text || ("AI 总结 " + done + "/" + total)).slice(0, 120));
			}
		}
		catch (e) {}
	},

	/* ------------------------------------------------------------ 批量 AI 总结 */

	/**
	 * 取批量任务的目标条目。
	 *
	 * **作用域**（用户明确要求）：以"当前打开的主题区域"为准 ——
	 * 即左栏选中的那个文件夹及其子文件夹；如果选中的不是 ZIAN-Papers 作用域里的文件夹
	 * （或者选的是整个文库/我的文库），就退回整个 ZIAN-Papers 作用域。
	 * 「总结选中的条目」直接用列表里选中的那些（同样限定在作用域内）。
	 */
	async batchTargets(zian, mode) {
		const ZP = (typeof Zotero.getActiveZoteroPane === "function")
			? Zotero.getActiveZoteroPane() : null;
		if (mode === "selected") {
			let sel = [];
			try {
				sel = (ZP && ZP.getSelectedItems ? ZP.getSelectedItems() : []) || [];
			}
			catch (e) {}
			const items = sel.filter((it) => it && it.isRegularItem && it.isRegularItem()
				&& zian.inScope(it));
			zian.d("批量总结（选中）：列表里选了 " + sel.length + " 个，其中作用域内 "
				+ items.length + " 个");
			return items;
		}

		let cids = null;
		try {
			const col = ZP && ZP.getSelectedCollection ? ZP.getSelectedCollection() : null;
			if (col && col.id) {
				const root = zian.resolveScope();
				const allowed = root ? zian.scopeIDs(root) : null;
				if (allowed && allowed.has(col.id)) {
					// 当前选中的是 ZIAN-Papers 里的某个文件夹 → 取它**整棵子树**
					//（在某个主题区域点总结，期望覆盖这个区域；根上点就是整个作用域）
					const idx = zian.collectionIndex(col.libraryID);
					cids = new Set();
					const stack = [col.id];
					while (stack.length) {
						const cur = stack.pop();
						if (cids.has(cur)) {
							continue;
						}
						cids.add(cur);
						for (const k of (idx.children.get(cur) || [])) {
							stack.push(k);
						}
					}
				}
			}
		}
		catch (e) {
			zian.d("取当前文件夹失败（退回整个作用域）: " + e);
		}

		let items = [];
		if (cids && cids.size) {
			items = await zian.collectItemsIn(cids);
			zian.d("批量总结：作用域取当前文件夹子树（" + cids.size + " 个文件夹，"
				+ items.length + " 篇）");
		}
		else {
			items = await zian.collectScopeItems();
			zian.d("批量总结：当前没选中具体主题文件夹，作用域取整个 ZIAN-Papers（"
				+ items.length + " 篇）");
		}

		if (mode === "missing") {
			const out = [];
			for (const it of items) {
				let row = null;
				try {
					row = await zian.store.getPaper(String(it.key));
				}
				catch (e) {}
				if (!(row && row.summary && row.summary.length > 400)) {
					out.push(it);
				}
			}
			zian.d("批量总结（未总结的）：" + out.length + " / " + items.length + " 篇");
			return out;
		}
		return items;
	},

	async runBatch(zian, win, mode) {
		if (!zian.agent) {
			zian.alert(win, "AI 通道未加载（zian-agent.js）。");
			return;
		}
		if (this._batch) {
			zian.alert(win, "已经有一个批量任务在跑：\n\n" + this.batchStatus());
			return;
		}
		const items = await this.batchTargets(zian, mode);
		if (!items.length) {
			zian.alert(win, mode === "missing"
				? "这个范围里的论文都已经有总结了。"
				: "这个范围里没有可总结的条目。");
			return;
		}
		const parallel = Math.max(1, Math.min(10, parseInt(zian.pref("batchParallel", 4), 10) || 4));
		// 实测单篇约 200 秒（波动很大：12 秒到 6 分钟都有），这里按 200 秒给个量级
		const hours = (items.length * (200 / 60) / 60 / parallel).toFixed(1);
		const scopeWhat = mode === "selected" ? "选中的条目" : "当前主题区域";
		const ok = zian.confirm(win,
			"为「" + scopeWhat + "」里的 " + items.length + " 篇论文生成八点总结 + 结构化抽取。\n\n"
			+ "· 走你自己的 cbc 额度，**不调用付费 API**\n"
			+ "· 后台并行 " + parallel + " 个（偏好 extensions.zian.batchParallel，上限 10）\n"
			+ "· 实测单篇约 200 秒 → 本次预计 **" + hours + " 小时**\n"
			+ "· 每篇跑完立即写库；可以随时用下拉里的「停止当前的批量任务」停下，已完成的保留\n"
			+ "· 进度显示在横栏的进度条上，同时写进 zian-diag.json\n\n开始吗？");
		if (!ok) {
			return;
		}
		const ctl = { stop: false };
		this._batch = { ctl: ctl, startedAt: Date.now(), total: items.length, res: null, parallel: parallel };
		zian.d("[ui] 批量总结启动：" + items.length + " 篇，并行 " + parallel + "，范围=" + scopeWhat);
		zian.flushDiag();
		this.setProgress(zian, win, { done: 0, total: items.length,
			text: "AI 总结 0/" + items.length });
		zian.agent.batchSummarize(zian, items, {
			parallel: parallel,
			ctl: ctl,
			onProgress: (res) => {
				this._batch.res = res;
				this.setProgress(zian, win, {
					done: res.done, total: res.total,
					text: "AI 总结 " + res.done + "/" + res.total
						+ "（成功 " + res.ok + " 失败 " + res.failed + "）",
				});
			},
		}).then((res) => {
			this._batch = null;
			this.setProgress(zian, win, null);
			zian.alert(win, "批量总结结束。\n\n共 " + res.total + " 篇，成功 " + res.ok
				+ "，失败 " + res.failed + (res.stopped ? "（被停止）" : "")
				+ "\n耗时 " + (res.secs / 60).toFixed(1) + " 分钟"
				+ (res.failures.length ? "\n\n失败样例：\n" + res.failures.slice(0, 5)
					.map((f) => "  " + f.key + "：" + String(f.error).slice(0, 80)).join("\n") : ""));
			// 面板可能正开着，重画一次让新总结显示出来
			try {
				zian._cache.clear();
			}
			catch (e) {}
		}).catch((e) => {
			this._batch = null;
			this.setProgress(zian, win, null);
			zian.d("[ui] 批量总结异常：" + ((e && e.message) ? e.message : e));
			zian.flushDiag();
		});
	},

	stopBatch(zian, win) {
		if (!this._batch) {
			zian.alert(win, "当前没有在跑的批量任务。");
			return;
		}
		this._batch.ctl.stop = true;
		zian.d("[ui] 用户请求停止批量总结（在跑的 " + this._batch.parallel + " 篇会跑完）");
		zian.flushDiag();
		zian.alert(win, "已请求停止：不再派发新任务，正在跑的几篇跑完即止，已完成的都已落库。");
	},

	batchStatus() {
		const b = this._batch;
		if (!b) {
			return "没有在跑的批量任务";
		}
		const mins = ((Date.now() - b.startedAt) / 60000).toFixed(1);
		const r = b.res;
		return "共 " + b.total + " 篇，并行 " + b.parallel
			+ (r ? "，已完成 " + r.done + "（成功 " + r.ok + "，失败 " + r.failed + "）" : "，刚启动")
			+ "，已跑 " + mins + " 分钟";
	},

	/* ------------------------------------------------------------ 主题趋势视图 */

	ensureThemeView(zian, win) {
		const doc = win.document;
		if (doc.getElementById("zian-theme-view")) {
			return doc.getElementById("zian-theme-view");
		}
		const container = doc.getElementById("zotero-items-pane-container");
		const itemsPane = doc.getElementById("zotero-items-pane");
		if (!container || !itemsPane) {
			zian.d("ensureThemeView：找不到容器（container=" + (container ? "有" : "无")
				+ " itemsPane=" + (itemsPane ? "有" : "无") + "），跳过");
			return null;
		}
		const view = doc.createXULElement("vbox");
		view.id = "zian-theme-view";
		view.setAttribute("hidden", "true");
		// 固定高度：显示时论文列表（flex=1）自动让出空间，隐藏时完全不影响布局
		view.style.height = "320px";
		view.style.minHeight = "140px";
		view.style.borderBottom = "1px solid rgba(128,128,128,0.35)";

		const bar = doc.createXULElement("hbox");
		bar.setAttribute("align", "center");
		bar.style.padding = "4px 8px";
		bar.style.borderBottom = "1px solid rgba(128,128,128,0.25)";
		const title = doc.createXULElement("label");
		title.id = "zian-theme-title";
		title.setAttribute("value", "ZIAN 主题趋势");
		title.style.fontWeight = "600";
		const spacer = doc.createXULElement("spacer");
		spacer.setAttribute("flex", "1");
		const mkBtn = (id, label, fn) => {
			const b = doc.createXULElement("button");
			b.id = id;
			b.setAttribute("label", label);
			b.addEventListener("command", () => {
				try {
					fn();
				}
				catch (e) {
					zian.d("主题视图按钮失败: " + e);
				}
			});
			return b;
		};
		const bGen = mkBtn("zian-theme-gen", "生成/重写调研报告（agent）",
			() => this.generateReport(zian, win));
		const bStats = mkBtn("zian-theme-stats", "重算数据集统计",
			() => this.recomputeStats(zian, win));
		const bCopy = mkBtn("zian-theme-copy", "复制报告", () => this.copyReport(zian, win));
		const bExport = mkBtn("zian-theme-export", "导出 Markdown",
			() => this.exportReport(zian, win));
		const bClose = mkBtn("zian-theme-close", "关闭", () => this.toggleThemeView(zian, win, false));
		const status = doc.createXULElement("label");
		status.id = "zian-theme-status";
		status.style.fontSize = "11px";
		status.style.opacity = "0.75";
		for (const el of [title, spacer, status, bStats, bCopy, bExport, bGen, bClose]) {
			bar.appendChild(el);
		}

		const body = doc.createXULElement("hbox");
		body.setAttribute("flex", "1");
		body.style.minHeight = "0";
		const left = doc.createXULElement("vbox");
		left.id = "zian-theme-list";
		left.style.width = "230px";
		left.style.overflow = "auto";
		left.style.borderRight = "1px solid rgba(128,128,128,0.25)";
		const right = doc.createXULElement("vbox");
		right.id = "zian-theme-body";
		right.setAttribute("flex", "1");
		right.style.overflow = "auto";
		right.style.padding = "6px 10px";
		body.appendChild(left);
		body.appendChild(right);

		view.appendChild(bar);
		view.appendChild(body);
		container.insertBefore(view, itemsPane);
		return view;
	},

	async toggleThemeView(zian, win, force) {
		const view = this.ensureThemeView(zian, win);
		if (!view) {
			zian.alert(win, "无法在论文区上方创建主题视图（Zotero 的 DOM 结构与预期不同）。");
			return;
		}
		const show = (force === undefined) ? view.hasAttribute("hidden") : !!force;
		if (show) {
			view.removeAttribute("hidden");
			try {
				view.focus();
			}
			catch (e) {}
			await this.renderThemeView(zian, win);
		}
		else {
			view.setAttribute("hidden", "true");
		}
	},

	/** 渲染左侧主题清单 + 右侧内容（默认选第一个主题） */
	async renderThemeView(zian, win) {
		const doc = win.document;
		const list = doc.getElementById("zian-theme-list");
		const body = doc.getElementById("zian-theme-body");
		if (!list || !body) {
			return;
		}
		const clear = (el) => {
			while (el.firstChild) {
				el.removeChild(el.firstChild);
			}
		};
		clear(list);
		clear(body);
		if (!zian.storeReady()) {
			body.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"插件自有库不可用。"));
			return;
		}
		let rows = [];
		let counts = new Map();
		try {
			const themes = await zian.store.themes();
			counts = await zian.store.countByTheme();
			rows = themes.map((t) => ({
				theme: t.theme,
				analysis: t.analysis || "",
				stats: t.stats || "",
				statsAt: t.statsAt || "",
				paperCount: t.paperCount || 0,
				keywords: zian.parseKeywords(t.keywords),
			}));
			const have = new Set(rows.map((r) => r.theme));
			for (const [theme, n] of counts) {
				if (!have.has(theme)) {
					rows.push({ theme: theme, analysis: "", stats: "", paperCount: n, keywords: [] });
				}
			}
			rows.sort((a, b) => String(a.theme).localeCompare(String(b.theme), "zh"));
		}
		catch (e) {
			body.appendChild(this.html(doc, "div", "font-size:12px;color:#c60;",
				"读主题失败：" + ((e && e.message) ? e.message : e)));
			return;
		}
		if (!rows.length) {
			body.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"自有库里还没有主题数据。"));
			return;
		}
		this._rows = rows.slice(0, this.THEME_LIMIT);
		let selected = this._selected && this._rows.some((r) => r.theme === this._selected)
			? this._selected : this._rows[0].theme;
		for (const r of this._rows) {
			const item = this.html(doc, "div",
				"padding:4px 8px;cursor:pointer;font-size:12px;display:flex;gap:6px;"
				+ "justify-content:space-between;"
				+ (r.theme === selected ? "background:rgba(60,120,200,0.18);font-weight:600;" : ""),
				null);
			item.appendChild(this.html(doc, "span", "word-break:break-word;", r.theme));
			const n = counts.has(r.theme) ? counts.get(r.theme) : r.paperCount;
			item.appendChild(this.html(doc, "span", "opacity:0.6;font-size:11px;flex:none;",
				nt(r.analysis) + " · " + n + " 篇"));
			item.addEventListener("click", () => {
				this._selected = r.theme;
				this.renderThemeView(zian, win);
			});
			list.appendChild(item);
		}
		this._selected = selected;
		this.renderThemeDetail(zian, win, selected);
		return rows;

		function nt(s) {
			return s ? Math.round(String(s).length / 1000) + "k" : "无报告";
		}
	},

	/** 右侧：选中主题的数据集统计 + 调研报告 */
	renderThemeDetail(zian, win, theme) {
		const doc = win.document;
		const body = doc.getElementById("zian-theme-body");
		const title = doc.getElementById("zian-theme-title");
		if (!body) {
			return;
		}
		while (body.firstChild) {
			body.removeChild(body.firstChild);
		}
		const row = (this._rows || []).find((r) => r.theme === theme);
		if (title) {
			title.setAttribute("value", "ZIAN 主题趋势 · " + theme);
		}
		if (!row) {
			body.appendChild(this.html(doc, "div", "", "（没有这个主题）"));
			return;
		}
		if (row.keywords && row.keywords.length) {
			body.appendChild(this.html(doc, "div", "font-size:11px;opacity:0.7;margin-bottom:4px;",
				"关键词：" + row.keywords.join("、")));
		}
		const hasStats = !!(row.stats || "").trim();
		const hasReport = !!(row.analysis || "").trim();
		if (hasStats) {
			const box = this.html(doc, "div",
				"border:1px solid rgba(128,128,128,0.4);border-radius:5px;padding:4px 10px 8px;"
				+ "margin-bottom:10px;background:rgba(128,128,128,0.06);font-size:12px;", null);
			box.appendChild(this.html(doc, "div", "font-size:11px;opacity:0.7;margin:4px 0;",
				"结构化统计" + (row.statsAt ? "（生成于 "
					+ String(row.statsAt).slice(0, 19).replace("T", " ") + "）" : "")));
			box.appendChild(this.mdBox(doc, row.stats));
			body.appendChild(box);
		}
		if (hasReport) {
			body.appendChild(this.mdBox(doc, row.analysis));
		}
		// 三种"缺内容"的情况都要说清楚，否则用户看到空荡荡的右半边只能猜
		// （已删除的趋势窗口里有这句提示，搬到横栏视图时漏过一次，被 ui_test 抓住）
		if (!hasStats && !hasReport) {
			body.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"这个主题还没有调研报告与统计。可以点上面的「生成/重写调研报告（agent）」"
				+ "（走 cbc 额度），或先给这个主题下的论文做 AI 总结。"));
		}
		else if (!hasReport) {
			body.appendChild(this.html(doc, "div", "font-size:11px;opacity:0.7;margin-top:6px;",
				"（这个主题还没有调研报告，只有上面的结构化统计 —— 可以点上面的"
				+ "「生成/重写调研报告（agent）」补一份）"));
		}
	},

	/** markdown → HTML（复用 zian.js 的渲染器，避免两套实现走样） */
	mdBox(doc, md) {
		const wrap = this.html(doc, "div", "font-size:12px;line-height:1.6;", null);
		let html = "";
		try {
			html = ZIAN.mdToHTML(String(md), 200000);
		}
		catch (e) {
			html = "";
		}
		if (!html) {
			html = ZIAN.escapeHTML(String(md));
		}
		// 用 innerHTML 挂进去（内容是我们自己的渲染器产出的，已转义）
		const tmp = doc.createElementNS(this.HTML_NS, "div");
		tmp.innerHTML = html;
		while (tmp.firstChild) {
			wrap.appendChild(tmp.firstChild);
		}
		return wrap;
	},

	html(doc, tag, style, text) {
		const el = doc.createElementNS(this.HTML_NS, tag);
		if (style) {
			el.setAttribute("style", style);
		}
		if (text !== null && text !== undefined) {
			el.textContent = text;
		}
		return el;
	},

	setThemeStatus(zian, win, text) {
		try {
			const el = win.document.getElementById("zian-theme-status");
			if (el) {
				el.setAttribute("value", String(text || "").slice(0, 160));
			}
		}
		catch (e) {}
	},

	async generateReport(zian, win) {
		const theme = this._selected;
		if (!theme) {
			zian.alert(win, "先在左边选一个主题。");
			return;
		}
		if (!zian.agent) {
			zian.alert(win, "AI 通道未加载（zian-agent.js）。");
			return;
		}
		if (this._busy) {
			zian.alert(win, "已有任务在跑，等它结束。");
			return;
		}
		const ok = zian.confirm(win,
			"用 cbc（你自己的额度）为「" + theme + "」生成调研报告。\n\n"
			+ "· 素材：该主题下所有做过八点精读的论文\n"
			+ "· 预计几分钟到十几分钟，期间可以继续用 Zotero\n"
			+ "· 会覆盖该主题现有的调研报告\n\n继续？");
		if (!ok) {
			return;
		}
		this._busy = true;
		this.setThemeStatus(zian, win, "正在生成…");
		const tick = zian.agent.startTicker((s) => this.setThemeStatus(zian, win, s), "已提交给 cbc");
		let res = null;
		try {
			res = await zian.agent.generateThemeReport(zian, theme,
				{ onProgress: (s) => this.setThemeStatus(zian, win, s) });
		}
		catch (e) {
			res = { ok: false, error: String((e && e.message) ? e.message : e) };
		}
		const secs = tick.stop();
		this._busy = false;
		if (!res || !res.ok) {
			this.setThemeStatus(zian, win, "生成失败：" + ((res && res.error) || "未知错误"));
			return;
		}
		this.setThemeStatus(zian, win, "报告已生成（" + res.report.length + " 字符，"
			+ secs + " 秒，覆盖 " + res.papers + " 篇）");
		await this.renderThemeView(zian, win);
	},

	/**
	 * 复制 / 导出当前主题的 Markdown。
	 *
	 * 这两件事原来只有"主题趋势窗口"里有（那个窗口已按用户要求撤掉 —— 主题部分不该放 tools，
	 * 而且窗口与横栏视图是同一份内容的两条入口）。能力搬到这里，入口只剩一个。
	 * 导出的是**统计块 + 报告正文**拼起来的完整 markdown（比只导出报告更实用），
	 * 没有报告时只导出统计块，并在状态行如实说明导出了什么。
	 */
	currentMarkdown() {
		const row = (this._rows || []).find((r) => r.theme === this._selected);
		if (!row) {
			return null;
		}
		const parts = ["# " + row.theme, ""];
		if ((row.stats || "").trim()) {
			parts.push("## 结构化统计", "", String(row.stats).trim(), "");
		}
		if ((row.analysis || "").trim()) {
			parts.push(String(row.analysis).trim(), "");
		}
		const md = parts.join("\n").trim();
		return { theme: row.theme, md: md,
			what: ((row.stats || "").trim() ? "统计" : "") + ((row.analysis || "").trim() ? "报告" : "") };
	},

	copyReport(zian, win) {
		const cur = this.currentMarkdown();
		if (!cur || !cur.what) {
			this.setThemeStatus(zian, win, "这个主题还没有可复制的内容。");
			return;
		}
		try {
			const clip = Cc["@mozilla.org/widget/clipboardhelper;1"]
				.getService(Ci.nsIClipboardHelper);
			clip.copyString(cur.md);
			this.setThemeStatus(zian, win, "已复制「" + cur.theme + "」的" + cur.what
				+ "（" + cur.md.length + " 字符）到剪贴板。");
		}
		catch (e) {
			this.setThemeStatus(zian, win, "复制失败：" + ((e && e.message) ? e.message : e));
		}
	},

	exportReport(zian, win) {
		const cur = this.currentMarkdown();
		if (!cur || !cur.what) {
			this.setThemeStatus(zian, win, "这个主题还没有可导出的内容。");
			return;
		}
		try {
			const dir = Services.dirsvc.get("ProfD", Ci.nsIFile).path;
			const safe = String(cur.theme).replace(/[\\/:*?"<>|]/g, "_");
			const path = zian.joinPath(dir, "zian-theme-" + safe + ".md");
			Zotero.File.putContents(Zotero.File.pathToFile(path), cur.md);
			this.setThemeStatus(zian, win, "已导出：" + path);
		}
		catch (e) {
			this.setThemeStatus(zian, win, "导出失败：" + ((e && e.message) ? e.message : e));
		}
	},

	async recomputeStats(zian, win) {
		const theme = this._selected;
		if (!theme) {
			zian.alert(win, "先在左边选一个主题。");
			return;
		}
		this.setThemeStatus(zian, win, "正在重算统计…");
		try {
			const r = await zian.agent.refreshThemeStats(zian, theme);
			if (!r.ok) {
				this.setThemeStatus(zian, win, "重算失败：" + r.error);
				return;
			}
			this.setThemeStatus(zian, win, "统计已重算（本地聚合，没有调用模型）：论文 "
				+ r.stats.papers + "，有精读 " + r.stats.withSummary
				+ "，有抽取 " + r.stats.withExtract);
			await this.renderThemeView(zian, win);
		}
		catch (e) {
			this.setThemeStatus(zian, win, "重算失败：" + ((e && e.message) ? e.message : e));
		}
	},
};
