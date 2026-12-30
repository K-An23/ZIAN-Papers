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
			/*
			 * 每篇落库后**立刻刷新这一篇的 Zotero 笔记**（失败的不动）。
			 *
			 * 不刷的话会出一个很难自己发现的错位：库里是刚写好的全文总结，笔记里还是几小时前
			 * 那份旧的（甚至旧到"仅摘要"版本），而用户看的多半是笔记 —— 于是会以为
			 * "AI 总结只读了摘要"。2026-10-02 用户实测就是这个现象，查了一整轮才发现
			 * 是笔记没同步（被重做过全文总结的 54 篇，笔记 54/54 全是旧的）。
			 * 面板渲染时那条自动写笔记的路也留着（点开哪篇刷哪篇），这里是批量侧的补齐。
			 */
			onItemDone: async (item, r) => {
				if (!r || !r.ok || !zian.refreshNote) {
					return;
				}
				await zian.refreshNote(item);
			},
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

	/**
	 * 面板的位置与手感：**照 Zotero Graph View（zoterostyle）的做法** —— 这不是猜的，
	 * 是从本机装的 `zoterostyle@polygon.org.xpi` 里读出来的（`chrome/content/scripts/zoterostyle.js`
	 * 的 `createContainer()`）：
	 *
	 *   · 挂在论文列表**下方**（它是 `mainNode.append(container)`，mainNode = `#item-tree-main`）；
	 *     我们挂在 `#zotero-items-pane-container` 的**末尾** —— 位置一样在列表下面，
	 *     但比挂在动态生成的 `#item-tree-main` 稳（那个节点会被虚拟表格重建，可能把面板一起清掉）。
	 *     论文列表是 `flex="1"`，会自动让出高度。
	 *   · 顶部一条**可拖拽的 resizer**（`cursor: ns-resize`），高度存 pref，下次打开还在；
	 *   · 拖动时**先把内容藏起来**再改高度 —— 每帧重排整块内容会明显卡顿
	 *     （Graph View 的做法是拖动期间 `frame.style.display = "none"`）。
	 *
	 * 另外，面板里**只显示当前主题**。以前是"左边一列 26 个主题的清单 + 右边详情"，
	 * 有两个问题：每次渲染都要把全部主题读一遍（这是"不丝滑"的主因），
	 * 而且不是用户要的东西 —— 用户原话：「主题趋势以及数据集统计应该是在当前的主题下，
	 * 而不是展示所有」。现在作用域跟「AI 总结」完全一致：**当前打开的文件夹（或其子树）**。
	 */

	MIN_H: 140,
	MAX_H: 900,
	DEF_H: 300,
	/** 每个统计组最多列出多少项（其余折叠成一行说明） */
	TOP_N: 12,
	/** 年份趋势最多显示多少年 */
	YEAR_N: 14,

	/**
	 * 面板内容分成几块，每块一个**页签**（不是纵向堆在一起）。
	 *
	 * 用户的要求：「年份趋势、实验模型等这些部分不是下拉排列展示的，而是可以在这个展示页面上方
	 * 有个按键，点一下就能展示对应的部分，类似于之前我们的 zian 系统中前端页面展示的那样」。
	 * 原 ZIAN 前端的写法（`backend/static/theme_detail.html`）就是：顶部一排
	 * `<button onclick="switchTab('x')">`，选中项白字 + 底部 2px 蓝边，
	 * 下面每个 `<div class="tab-content">` 用 hidden 切换。这里照同一套做法。
	 */
	TAB_DEFS: [
		["years", "年份趋势"],
		["model", "实验模型"],
		["baseline", "对比方法"],
		["metric", "评估指标"],
		["dataset", "数据集"],
		["report", "调研报告"],
	],

	/** 面板高度：优先用上次拖拽存下的 pref */
	panelHeight() {
		let h = 0;
		try {
			h = parseInt(Zotero.Prefs.get("extensions.zian.panelHeight"), 10) || 0;
		}
		catch (e) {
			h = 0;
		}
		if (!h) {
			return this.DEF_H;
		}
		return Math.max(this.MIN_H, Math.min(this.MAX_H, h));
	},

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
		view.style.height = this.panelHeight() + "px";
		view.style.minHeight = this.MIN_H + "px";
		view.style.borderTop = "1px solid rgba(128,128,128,0.35)";

		// 拖拽条：视觉上是 1 条细线，热区 6px（1px 太难抓，Graph View 也是 1px）
		const rz = doc.createXULElement("hbox");
		rz.id = "zian-theme-resizer";
		rz.setAttribute("align", "center");
		rz.setAttribute("pack", "center");
		rz.style.height = "6px";
		rz.style.cursor = "ns-resize";
		const rzLine = doc.createXULElement("hbox");
		rzLine.style.width = "46px";
		rzLine.style.height = "2px";
		rzLine.style.borderRadius = "2px";
		rzLine.style.background = "rgba(128,128,128,0.45)";
		rzLine.style.transition = "background .18s linear";
		rz.appendChild(rzLine);
		rz.addEventListener("mousedown", (ev) => this.startResize(zian, win, ev));
		rz.addEventListener("mouseover", () => { rzLine.style.background = "rgba(90,150,220,0.95)"; });
		rz.addEventListener("mouseout", () => { rzLine.style.background = "rgba(128,128,128,0.45)"; });

		const bar = doc.createXULElement("hbox");
		bar.setAttribute("align", "center");
		bar.style.padding = "2px 8px 4px";
		bar.style.minHeight = "0";
		const title = doc.createXULElement("label");
		title.id = "zian-theme-title";
		title.setAttribute("value", "主题趋势");
		title.style.fontWeight = "600";
		const verLbl = doc.createXULElement("label");
		verLbl.id = "zian-theme-ver";
		verLbl.setAttribute("value", "v0.23.18");
		verLbl.style.fontSize = "11px";
		verLbl.style.opacity = "0.68";
		verLbl.style.marginLeft = "4px";
		// 主题选择器：**只在当前区域解析出多个主题时才显示**（例如停在 ZIAN-Papers 根上）。
		// 用 toolbarbutton+menupopup（与横栏那个「AI 总结」下拉同一套，实测可用），
		// 不用 XUL menulist（新版 Gecko 对它支持不稳）。
		const picker = doc.createXULElement("toolbarbutton");
		picker.id = "zian-theme-picker";
		picker.setAttribute("type", "menu");
		picker.setAttribute("wantdropmarker", "true");
		picker.setAttribute("label", "主题");
		picker.setAttribute("hidden", "true");
		picker.className = "zotero-tb-button";
		picker.style.maxWidth = "260px";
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
		const bStats = mkBtn("zian-theme-stats", "重算统计",
			() => this.recomputeStats(zian, win));
		const bCopy = mkBtn("zian-theme-copy", "复制报告", () => this.copyReport(zian, win));
		const bExport = mkBtn("zian-theme-export", "导出 Markdown",
			() => this.exportReport(zian, win));
		const bClose = mkBtn("zian-theme-close", "关闭", () => this.toggleThemeView(zian, win, false));
		const status = doc.createXULElement("label");
		status.id = "zian-theme-status";
		status.style.fontSize = "11px";
		status.style.opacity = "0.75";
		status.style.marginRight = "6px";
		for (const el of [title, verLbl, picker, spacer, status, bStats, bCopy, bExport, bGen, bClose]) {
			bar.appendChild(el);
		}

		const body = doc.createXULElement("vbox");
		body.id = "zian-theme-body";
		body.setAttribute("flex", "1");
		body.style.overflow = "auto";
		body.style.padding = "2px 10px 10px";
		body.style.minHeight = "0";

		// 页签条：放在工具行下面、内容上面（用户：'在这个展示页面上方有个按键'）。
		// 里面是 HTML button（不是 XUL button）—— 只有 HTML 才能做出原 ZIAN 前端那种
		// "底部 2px 高亮边 + 悬停变亮"的观感，XUL button 的原生样式压不住。
		const tabs = doc.createXULElement("hbox");
		tabs.id = "zian-theme-tabs";
		tabs.setAttribute("align", "center");
		tabs.style.padding = "0 8px";
		tabs.style.minHeight = "26px";
		tabs.style.borderBottom = "1px solid rgba(128,128,128,0.25)";

		view.appendChild(rz);
		view.appendChild(bar);
		view.appendChild(tabs);
		view.appendChild(body);
		// 追加到容器末尾 = 论文列表**下方**（用户：展示要在最下面，像 Graph View）
		container.appendChild(view);
		zian.d("ZIANUI：主题视图已挂到论文列表下方（父容器=" + (container.id || container.tagName)
			+ "，高度=" + view.style.height + "）");
		return view;
	},

	/** 拖拽改高度：拖动期间藏内容（避免每帧重排），松手存 pref */
	startResize(zian, win, ev) {
		const doc = win.document;
		const view = doc.getElementById("zian-theme-view");
		const body = doc.getElementById("zian-theme-body");
		if (!view) {
			return;
		}
		try {
			ev.preventDefault();
		}
		catch (e) {}
		const startY = ev.clientY;
		const rect = view.getBoundingClientRect ? view.getBoundingClientRect() : { height: 0 };
		const startH = rect && rect.height ? rect.height : this.panelHeight();
		if (body) {
			body.style.visibility = "hidden";
		}
		const move = (e) => {
			const h = Math.round(Math.max(this.MIN_H,
				Math.min(this.MAX_H, startH + (startY - e.clientY))));
			view.style.height = h + "px";
		};
		const up = () => {
			try {
				doc.removeEventListener("mousemove", move, true);
				doc.removeEventListener("mouseup", up, true);
			}
			catch (e) {}
			if (body) {
				body.style.visibility = "";
			}
			try {
				Zotero.Prefs.set("extensions.zian.panelHeight",
					parseInt(view.style.height, 10) || this.DEF_H);
			}
			catch (e) {}
			try {
				zian.d("主题视图高度已保存：" + view.style.height);
			}
			catch (e) {}
		};
		doc.addEventListener("mousemove", move, true);
		doc.addEventListener("mouseup", up, true);
	},

	async toggleThemeView(zian, win, force) {
		const view = this.ensureThemeView(zian, win);
		if (!view) {
			zian.alert(win, "无法在论文列表下方创建主题视图（Zotero 的 DOM 结构与预期不同）。");
			return;
		}
		const show = (force === undefined) ? view.hasAttribute("hidden") : !!force;
		if (show) {
			view.removeAttribute("hidden");
			await this.renderThemeView(zian, win);
		}
		else {
			view.setAttribute("hidden", "true");
		}
	},

	/** 清空一个节点（面板每次重渲染都从零开始，避免残留旧内容） */
	clearNode(el) {
		while (el && el.firstChild) {
			el.removeChild(el.firstChild);
		}
	},

	/**
	 * **当前主题作用域**：与「AI 总结」的规则一致 —— 当前打开的文件夹（含子树）。
	 *
	 * 依次尝试：
	 *   1. 当前选中的集合（必须在 ZIAN-Papers 作用域内）：
	 *      · 它本身是叶子文件夹 → 就是它（`A/B/C` → `A·B·C`）
	 *      · 它是中间层 → 取子树里所有叶子主题
	 *   2. 没选中集合 → 用当前列表中选中条目所属的主题
	 *   3. 都没有 → 整个作用域里的主题（此时面板会显示选择器，仍是一次只看一个主题）
	 * 返回 { themes, source, area }
	 */
	async themeScopeFor(zian) {
		const ZP = Zotero.getActiveZoteroPane ? Zotero.getActiveZoteroPane() : null;
		const root = zian.resolveScope();
		const idx = await zian.refreshCollectionIndex();
		const allowed = root && idx ? zian.scopeIDs(root) : null;
		const rootName = root ? String(root.name) : "";

		const leavesUnder = (cid) => {
			const out = [];
			const stack = [cid];
			let guard = 0;
			while (stack.length && guard++ < 5000) {
				const cur = stack.pop();
				const kids = idx.children.get(cur) || [];
				if (!kids.length) {
					const chain = zian.chainOf(cur, idx) || [];
					const names = (rootName && String(chain[0]) === rootName) ? chain.slice(1) : chain;
					if (names.length) {
						out.push(names.join("·"));
					}
					continue;
				}
				for (const k of kids) {
					stack.push(k);
				}
			}
			return Array.from(new Set(out)).sort((a, b) => String(a).localeCompare(String(b), "zh"));
		};

		// 1) 当前选中的集合
		let col = null;
		try {
			col = (ZP && ZP.getSelectedCollection) ? ZP.getSelectedCollection() : null;
		}
		catch (e) {
			col = null;
		}
		if (col && col.id && allowed && idx && allowed.has(col.id)) {
			const chain = zian.chainOf(col.id, idx) || [];
			const names = (rootName && String(chain[0]) === rootName) ? chain.slice(1) : chain;
			const area = names.length ? names.join("/") : rootName;
			const kids = (idx.children.get(col.id) || []);
			if (!kids.length && names.length) {
				return { themes: [names.join("·")], source: "当前文件夹", area: area };
			}
			const leaves = leavesUnder(col.id);
			if (leaves.length) {
				return { themes: leaves, source: "当前文件夹子树", area: area || rootName };
			}
		}

		// 2) 当前选中条目所属的主题
		let themes = [];
		try {
			const sel = (ZP && ZP.getSelectedItems) ? (ZP.getSelectedItems() || []) : [];
			for (const it of sel) {
				if (!it || !it.isRegularItem || !it.isRegularItem()) {
					continue;
				}
				for (const t of zian.computeThemes(it)) {
					themes.push(t);
				}
			}
			themes = Array.from(new Set(themes)).sort((a, b) => String(a).localeCompare(String(b), "zh"));
		}
		catch (e) {
			themes = [];
		}
		if (themes.length) {
			return { themes: themes, source: "当前选中条目", area: "" };
		}

		// 3) 整个作用域（面板会显示主题选择器；仍然一次只看一个主题的统计）
		const all = root && allowed ? leavesUnder(root.id) : [];
		return { themes: all, source: "整个作用域", area: rootName };
	},

	/** 主题选择器（只在候选多于一个时显示） */
	setThemeChoices(zian, win, themes, current) {
		const doc = win.document;
		const p = doc.getElementById("zian-theme-picker");
		if (!p) {
			return;
		}
		while (p.firstChild) {
			p.removeChild(p.firstChild);
		}
		const pop = doc.createXULElement("menupopup");
		for (const t of themes) {
			const mi = doc.createXULElement("menuitem");
			mi.setAttribute("label", t);
			mi.setAttribute("type", "radio");
			if (t === current) {
				mi.setAttribute("checked", "true");
			}
			mi.addEventListener("command", () => {
				this._selected = t;
				this.setThemeChoices(zian, win, themes, t);
				const tt = doc.getElementById("zian-theme-title");
				if (tt) {
					tt.setAttribute("value", "主题趋势 · " + t);
				}
				this.renderThemeDetail(zian, win, t);
			});
			pop.appendChild(mi);
		}
		p.appendChild(pop);
		p.setAttribute("label", "主题："
			+ String(current || "").slice(0, 24));
		if (themes.length > 1) {
			p.removeAttribute("hidden");
		}
		else {
			p.setAttribute("hidden", "true");
		}
	},

	async renderThemeView(zian, win) {
		const doc = win.document;
		const body = doc.getElementById("zian-theme-body");
		if (!body) {
			return;
		}
		this.clearNode(body);
		const title = doc.getElementById("zian-theme-title");
		if (!zian.storeReady()) {
			body.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"插件自有库不可用。"));
			return;
		}
		let ctx = null;
		try {
			ctx = await this.themeScopeFor(zian);
		}
		catch (e) {
			zian.d("themeScopeFor 失败: " + ((e && e.message) ? e.message : e));
		}
		const themes = (ctx && ctx.themes) || [];
		if (!themes.length) {
			if (title) {
				title.setAttribute("value", "主题趋势");
			}
			this.setThemeChoices(zian, win, [], "");
			body.appendChild(this.html(doc, "div",
				"font-size:12px;opacity:0.8;line-height:1.7;",
				"当前区域里没有识别到主题。\n"
				+ "主题 = ZIAN-Papers 下**叶子文件夹**的路径（例如 ZIAN-Papers/DPO/免参考与margin"
				+ " → `免参考与margin`）。请在上面点开某个主题文件夹，"
				+ "或者选中该主题下的一篇论文再点「主题趋势」。"));
			return;
		}
		this._choices = themes;
		const current = (this._selected && themes.indexOf(this._selected) >= 0)
			? this._selected : themes[0];
		this._selected = current;
		this.setThemeChoices(zian, win, themes, current);
		if (title) {
			title.setAttribute("value", "主题趋势 · " + current);
		}
		zian.d("主题视图：作用域=" + ((ctx && ctx.source) || "?")
			+ (ctx && ctx.area ? "（" + ctx.area + "）" : "")
			+ "，候选主题 " + themes.length + " 个，当前显示「" + current + "」");
		await this.renderThemeDetail(zian, win, current);
		return ctx;
	},

	/** 只读当前主题 -> 详情图表（本地聚合，0 次模型调用） */
	async renderThemeDetail(zian, win, theme) {
		const doc = win.document;
		const body = doc.getElementById("zian-theme-body");
		if (!body) {
			return;
		}
		this.clearNode(body);
		this._selected = theme;
		let rows = [];
		let meta = null;
		try {
			rows = await zian.store.papersByTheme(theme);
			meta = await zian.store.getTheme(theme);
		}
		catch (e) {
			body.appendChild(this.html(doc, "div", "font-size:12px;color:#c60;",
				"读主题失败：" + ((e && e.message) ? e.message : e)));
			return;
		}
		this._meta = meta || null;

		let stats = null;
		if (zian.agent && zian.agent.themeStats) {
			try {
				stats = await zian.agent.themeStats(zian, theme, rows);
			}
			catch (e) {
				zian.d("themeStats 失败（图表退化为空）: " + ((e && e.message) ? e.message : e));
			}
		}

		// ① 概览：**常显**（一行，给上下文；页签只切下面那几块）
		const report = (meta && meta.analysis) ? String(meta.analysis) : "";
		const nPapers = rows.length;
		const nSum = stats ? stats.withSummary : 0;
		const nExt = stats ? stats.withExtract : 0;
		const years = this.yearCounts(rows);
		const span = years.length ? (years[0][0] + "–" + years[years.length - 1][0]) : "无年份";
		body.appendChild(this.html(doc, "div",
			"font-size:12px;opacity:0.85;margin:4px 0 6px;",
			"论文 " + nPapers + " 篇 · 有八点精读 " + nSum + " 篇 · 有结构化抽取 " + nExt
			+ " 篇 · 年份 " + span
			+ (meta && meta.statsAt
				? " · 统计生成于 " + String(meta.statsAt).slice(0, 19).replace("T", " ") : "")));

		// ② 六块内容各建一个"页签面板"（互斥显示，见 setTab）。
		//    数据全部先算好、一次性建出来，之后切换只是改 hidden —— 所以点页签是瞬时的，
		//    不会重新读库、不会重画图表（"丝滑"的第二层含义）。
		const section = (key) => {
			const sec = this.html(doc, "div", "padding-top:2px;", null);
			sec.id = "zian-tab-sec-" + key;
			sec.setAttribute("hidden", "true");
			return sec;
		};
		const secYears = section("years");
		const secModel = section("model");
		const secBaseline = section("baseline");
		const secMetric = section("metric");
		const secDataset = section("dataset");
		const secReport = section("report");

		// 年份趋势（从左到右 = 从早到晚）
		if (years.length) {
			secYears.appendChild(this.sectionTitle(doc, "年份趋势（每年论文数）"));
			secYears.appendChild(this.yearChart(zian, win, years));
		}
		else {
			secYears.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"这个主题下的论文没有年份信息（Zotero 条目的年份字段为空）。"));
		}

		// ③ 四组条形统计（数据来自每篇论文的 AI 结构化抽取，这里是本地聚合）
		const groups = [
			["experimental_model", "实验模型", secModel],
			["baseline_method", "对比方法", secBaseline],
			["evaluation_metric", "评估指标", secMetric],
			["dataset", "数据集", secDataset],
		];
		const counts = (stats && stats.counts) || null;
		let anyGroup = false;
		const forExport = [];
		for (const [key, label, sec] of groups) {
			const arr = counts && counts[key]
				? Array.from(counts[key].values()).sort((a, b) => b.n - a.n
					|| String(a.name).localeCompare(String(b.name))) : [];
			if (arr.length) {
				anyGroup = true;
			}
			forExport.push([label, arr]);
			sec.appendChild(this.sectionTitle(doc, label + "（" + arr.length + " 个不同项）"));
			sec.appendChild(this.barGroup(zian, win, arr));
		}
		if (!anyGroup) {
			// 四块都空时，把提示放进"数据集"那一页（默认页签是年份趋势，不能让它一片空白）
			secDataset.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"这个主题下还没有结构化抽取结果 —— 先对它的论文做「AI 总结」"
				+ "（八点总结与结构化抽取是同一次调用产出的）。"));
		}
		// 缓存这一份，导出/复制直接用（不再为导出重算一遍）
		this._detail = {
			theme: theme,
			papers: nPapers,
			withSummary: nSum,
			withExtract: nExt,
			span: years.length ? (years[0][0] + "–" + years[years.length - 1][0]) : "",
			years: years,
			groups: forExport,
			report: report,
		};

		// ④ 调研报告
		if (report.trim()) {
			secReport.appendChild(this.mdBox(doc, report));
		}
		else {
			secReport.appendChild(this.html(doc, "div", "font-size:12px;opacity:0.75;",
				"这个主题还没有调研报告 —— 点右上「生成/重写调研报告（agent）」"
				+ "（走你自己的 cbc 额度，素材是该主题下所有精读过的论文）。"));
		}

		for (const sec of [secYears, secModel, secBaseline, secMetric, secDataset, secReport]) {
			body.appendChild(sec);
		}
		// 页签条与默认页签（记住上次看的是哪一页，切主题时不跳回第一页）
		this.buildTabs(zian, win);
		this.setTab(zian, win, this._tab || this.TAB_DEFS[0][0]);
	},

	/** 画页签按钮（切换逻辑见 setTab）。样式对齐原 ZIAN 前端：选中 = 加粗 + 2px 蓝底边 */
	buildTabs(zian, win) {
		const doc = win.document;
		const bar = doc.getElementById("zian-theme-tabs");
		if (!bar) {
			return;
		}
		this.clearNode(bar);
		for (const [key, label] of this.TAB_DEFS) {
			const b = doc.createElementNS(this.HTML_NS, "button");
			b.id = "zian-tab-" + key;
			b.textContent = label;
			b.setAttribute("style", this.tabStyle(false));
			b.addEventListener("click", () => this.setTab(zian, win, key));
			bar.appendChild(b);
		}
	},

	tabStyle(active) {
		return "background:transparent;border:none;"
			+ "border-bottom:2px solid " + (active ? "rgb(64,132,224)" : "transparent") + ";"
			+ "color:" + (active ? "inherit" : "rgba(128,128,128,0.95)") + ";"
			+ "font-size:12px;" + (active ? "font-weight:600;" : "")
			+ "padding:4px 10px 3px;cursor:pointer;"
			+ "transition:color .18s linear,border-color .18s linear;";
	},

	/**
	 * 切页签：只显示对应那一块，其余隐藏。
	 * 数据在 renderThemeDetail 里就已经全部算好并建好了，所以这里只是改 hidden ——
	 * 点一下立刻见效，不会重新读库、不会重画图表。
	 */
	setTab(zian, win, key) {
		const doc = win.document;
		if (!this.TAB_DEFS.some(([k]) => k === key)) {
			key = this.TAB_DEFS[0][0];
		}
		this._tab = key;
		for (const [k] of this.TAB_DEFS) {
			const btn = doc.getElementById("zian-tab-" + k);
			if (btn) {
				btn.setAttribute("style", this.tabStyle(k === key));
			}
			const sec = doc.getElementById("zian-tab-sec-" + k);
			if (sec) {
				if (k === key) {
					sec.removeAttribute("hidden");
				}
				else {
					sec.setAttribute("hidden", "true");
				}
			}
		}
		return key;
	},

	sectionTitle(doc, text) {
		return this.html(doc, "div",
			"font-size:11px;font-weight:600;opacity:0.75;margin:10px 0 4px;"
			+ "border-bottom:1px solid rgba(128,128,128,0.22);padding-bottom:2px;", text);
	},

	/** 每年论文数（升序数组 [[year, n], ...]） */
	yearCounts(rows) {
		const m = new Map();
		for (const r of rows || []) {
			const y = String((r && r.year) || "").trim().slice(0, 4);
			if (!/^\d{4}$/.test(y)) {
				continue;
			}
			m.set(y, (m.get(y) || 0) + 1);
		}
		return Array.from(m.entries()).sort((a, b) => a[0].localeCompare(b[0]));
	},

	/**
	 * 年份柱状图。柱子从 0 长到目标高度（下一帧再设真值，触发 CSS transition）——
	 * 这是"丝滑"的来源，纯 CSS，不用任何库。
	 */
	yearChart(zian, win, years) {
		const doc = win.document;
		const use = years.slice(-this.YEAR_N);
		const max = Math.max(1, ...use.map((e) => e[1]));
		const H = 74;
		const wrap = this.html(doc, "div",
			"display:flex;align-items:flex-end;gap:4px;min-height:" + (H + 22)
			+ "px;padding:0 2px;", null);
		const later = [];
		for (const [y, n] of use) {
			const col = this.html(doc, "div",
				"flex:1;min-width:16px;display:flex;flex-direction:column;"
				+ "justify-content:flex-end;align-items:center;height:" + (H + 18) + "px;", null);
			const num = this.html(doc, "div",
				"font-size:10px;opacity:0.7;line-height:1.1;transition:opacity .3s linear;"
				+ "opacity:0;", String(n));
			const bar = this.html(doc, "div",
				"width:72%;height:0;border-radius:3px 3px 0 0;"
				+ "background:linear-gradient(180deg,rgba(64,132,224,0.92),rgba(64,132,224,0.45));"
				+ "transition:height .38s cubic-bezier(.2,.7,.3,1);", null);
			bar.setAttribute("title", y + " 年 " + n + " 篇");
			const lab = this.html(doc, "div", "font-size:10px;opacity:0.6;line-height:1.2;", y);
			col.appendChild(num);
			col.appendChild(bar);
			col.appendChild(lab);
			wrap.appendChild(col);
			later.push([bar, Math.max(2, Math.round(n / max * H)), num]);
		}
		const t = (win.setTimeout || setTimeout);
		try {
			t(() => {
				for (const [bar, h, num] of later) {
					bar.style.height = h + "px";
					num.style.opacity = "1";
				}
			}, 20);
		}
		catch (e) {}
		return wrap;
	},

	/** 一组横向条形：名称 + 篇数 + 按最大值归一化的条 */
	barGroup(zian, win, arr) {
		const doc = win.document;
		if (!arr.length) {
			return this.html(doc, "div", "font-size:11px;opacity:0.6;padding:2px 0;",
				"暂无数据");
		}
		const use = arr.slice(0, this.TOP_N);
		const max = Math.max(1, ...use.map((x) => x.n));
		const wrap = this.html(doc, "div", "display:flex;flex-direction:column;gap:3px;", null);
		const later = [];
		for (const it of use) {
			const row = this.html(doc, "div",
				"display:flex;align-items:center;gap:6px;font-size:11px;", null);
			const name = this.html(doc, "div",
				"flex:0 0 42%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
				+ "opacity:0.9;", it.name);
			name.setAttribute("title", it.name + " — " + it.n + " 篇");
			const track = this.html(doc, "div",
				"flex:1;height:12px;border-radius:6px;background:rgba(128,128,128,0.16);"
				+ "overflow:hidden;", null);
			const fill = this.html(doc, "div",
				"height:100%;width:0;border-radius:6px;"
				+ "background:linear-gradient(90deg,rgba(64,132,224,0.85),rgba(120,180,240,0.7));"
				+ "transition:width .42s cubic-bezier(.2,.7,.3,1);", null);
			track.appendChild(fill);
			const num = this.html(doc, "div",
				"flex:0 0 42px;text-align:right;opacity:0.7;font-variant-numeric:tabular-nums;",
				it.n + " 篇");
			row.appendChild(name);
			row.appendChild(track);
			row.appendChild(num);
			wrap.appendChild(row);
			later.push([fill, Math.max(3, Math.round(it.n / max * 100))]);
		}
		if (arr.length > use.length) {
			wrap.appendChild(this.html(doc, "div", "font-size:10px;opacity:0.6;",
				"…另有 " + (arr.length - use.length) + " 个未列出"));
		}
		const t = (win.setTimeout || setTimeout);
		try {
			t(() => {
				for (const [fill, w] of later) {
					fill.style.width = w + "%";
				}
			}, 20);
		}
		catch (e) {}
		return wrap;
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
			zian.alert(win, "先点开一个主题文件夹（或选中该主题下的论文），再点「主题趋势」。");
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
	 *
	 * 现在的导出内容是**面板上真实看到的那份**：概览 + 年份趋势表 + 四组统计表 + 调研报告，
	 * 全部由 `renderThemeDetail` 缓存下来的 `this._detail` 生成 —— 之前是从"主题清单"里取
	 * `stats`/`analysis` 两段文本，而清单已经按用户要求撤掉了（一次只看当前主题）。
	 */
	currentMarkdown() {
		const d = this._detail;
		if (!d || !d.theme) {
			return null;
		}
		const parts = ["# " + d.theme, ""];
		parts.push("论文 " + d.papers + " 篇 · 有八点精读 " + d.withSummary + " 篇 · 有结构化抽取 "
			+ d.withExtract + " 篇" + (d.span ? " · 年份 " + d.span : ""), "");
		if (d.years && d.years.length) {
			parts.push("## 年份趋势", "", "| 年份 | 论文数 |", "|---|---|");
			for (const [y, n] of d.years) {
				parts.push("| " + y + " | " + n + " |");
			}
			parts.push("");
		}
		let groups = 0;
		for (const [label, arr] of (d.groups || [])) {
			if (!arr.length) {
				continue;
			}
			groups++;
			parts.push("## " + label + "（" + arr.length + " 个不同项）", "",
				"| 名称 | 论文数 |", "|---|---|");
			for (const it of arr.slice(0, 40)) {
				parts.push("| " + String(it.name).replace(/\|/g, "\\|") + " | " + it.n + " |");
			}
			parts.push("");
		}
		if ((d.report || "").trim()) {
			parts.push("## 调研报告", "", String(d.report).trim(), "");
		}
		const md = parts.join("\n").trim();
		const what = (d.years && d.years.length) || groups ? "统计" : "";
		return { theme: d.theme, md: md,
			what: what + ((d.report || "").trim() ? "报告" : "") };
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
			zian.alert(win, "先点开一个主题文件夹（或选中该主题下的论文），再点「主题趋势」。");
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
