/*
 * ZIAN-Papers for Zotero —— 主逻辑
 *
 * ============================ 数据归属（解耦后） ============================
 *
 * 1) **插件自有库**（`chrome/content/zian-store.js`，SQLite：
 *    `<Zotero 数据目录>\zian\zian-store.sqlite`）是 ZIAN 字段的唯一存放处：
 *    核心问题 / 人工修订 / AI 抽取 / 八点总结 / 主题 / 主题调研报告。
 *
 * 2) **主题 = 文件夹路径**。作用域 `ZIAN-Papers` 下的**叶子**文件夹路径直接就是主题：
 *    `A/B/C` → `A·B·C`；一篇挂在多个叶子文件夹下就是多主题，用 `|` 连接。
 *    没有"文件夹名 → ZIAN 主题名"的映射表了（`zotero_theme_map.json` 已废弃）——
 *    那条映射是旧架构为了迎合 arxiv.db 里已有的主题名才存在的。
 *
 * 3) `arxiv.db` 退化为**只读论文池**：外部检索窗口从它查（16 万篇）并写入新论文；
 *    条目第一次被渲染时，插件把池里的题录/摘要/总结**导入**自有库，之后一切读写
 *    都只对自有库。⇒ 插件不再往 arxiv.db 写任何东西，
 *    随之删掉了 outbox、Python 执行器、三道写入闸门、Notifier 观察者。
 *
 * 4) AI 总结与主题趋势分析由用户自己的 agent 通道（`cbc` CLI）产出，
 *    结果写进自有库并渲染成子笔记 —— 不调用任何付费 API。
 *
 * 对 Zotero 的写操作只剩两类：创建/更新 ZIAN 子笔记；外部导入时新建条目。
 */

const HTML_NS = "http://www.w3.org/1999/xhtml";

/**
 * 论文信息一律取 ZIAN 的字段（papers 表，35 列）。Zotero 的标题等只用于匹配，不覆盖展示。
 *
 * 分两层：
 *   ZIAN_PAPER_COLS   —— 展示面板/笔记要用的核心字段
 *   ZIAN_EXTRACT_COLS —— AI 抽取类字段（现象 / 方法方案 / 抽取状态 / 提供方）。
 *                        这些字段在 Zotero 里**没有位置**（Zotero 不支持自定义字段，
 *                        实测 customFields 等四张表全为空），只能从 ZIAN 读、在面板上展示。
 */
const ZIAN_PAPER_COLS = [
	"id", "title", "summary", "abstract", "theme", "year", "venue", "conference",
	"authors", "keywords", "core_question", "doi", "published_date", "pdf_url",
	"citation_count", "influential_citation_count",
	"extraction_status", "summary_provider", "summary_model_name",
	"general_phenomena", "method_solutions_json",
	"manual_phenomena", "manual_solutions",
	// 八点总结的结构化产物（发现式读取：老库没有这列时自动降级，不会报错）
	"extraction_data",
];

const ZIAN_EXTRACT_COLS = [
	"extraction_status", "extraction_error", "summary_provider", "summary_model_name",
	"general_phenomena", "method_solutions_json", "manual_phenomena", "manual_solutions",
	"citation_source", "global_sync_status", "global_synced_at",
];

/**
 * 结构化统计的四类元数据（与后端 `paper_extractor.METADATA_TYPES` 一一对应：
 * experimental_model / baseline_method / evaluation_metric / dataset）。
 * 这正是路线图里「实验模型、对比方法、评估指标、数据集」要展示的内容。
 */
const STAT_KINDS = [
	{ type: "experimental_model", label: "实验模型" },
	{ type: "baseline_method", label: "对比方法" },
	{ type: "evaluation_metric", label: "评估指标" },
	{ type: "dataset", label: "数据集" },
];

// 注：这里原本有一个 BODY_XHTML 常量（注册为 bodyXHTML），已删除——它是过期死代码：
//   1. 内容是旧的骨架（写「主题详情」、含已删的「刷新」按钮），与 buildSkeleton 已不一致；
//   2. 真正渲染面板的是 buildSkeleton(doc, target)（ensureContainer 里调用），
//      从未读取 props.body，所以那个常量不管写成什么都不会生效——
//      留着只会让下一个人误以为改它就能改面板。

/**
 * 面板上可编辑的 ZIAN 字段。
 *
 * 为什么需要这张表：**Zotero 不支持自定义字段**（customFields / customItemTypes 全是 0 行，
 * 已核对库），所以 ZIAN 那些超出 Zotero 的字段无法用 Zotero 自己的编辑界面改。
 * 面板就是这些字段唯一的展示 + 编辑入口，改完写回 ZIAN 库。
 *
 * key 是 Zotero 侧的字段名（见 rowToPaper），col 是 ZIAN 库的真实列名，
 * human 标记"这是人工修订列"（面板展示时人工值优先于 AI 值）。
 */
const EDIT_FIELDS = [
	{ key: "coreQuestion", col: "core_question", label: "核心问题", l10n: "zian-info-coreQuestion", aiKey: null, human: false, rows: 3 },
	{ key: "manualPhenomena", col: "manual_phenomena", label: "普遍现象", l10n: "zian-info-manualPhenomena", aiKey: "generalPhenomena", human: true, rows: 5 },
	{ key: "manualSolutions", col: "manual_solutions", label: "方法 / 方案", l10n: "zian-info-manualSolutions", aiKey: "methodSolutionsJson", human: true, rows: 5 },
];

var ZIAN = {
	id: null,
	version: null,
	rootURI: null,
	paneID: null,
	initialized: false,

	db: null,
	_dbc: null,
	dbError: null,
	/** 插件自有库（zian-store.js 的 ZIANStore）—— ZIAN 字段的唯一存放处 */
	store: null,

	/** 集合索引缓存（source 只会是 "db" 或 "empty"；旧的 "cache" 残缺索引已彻底废弃） */
	_colIdx: null,
	/** 索引重建中的 Promise，用于并发去重 */
	_colIdxBuilding: null,
	/** 索引重建的发起代数：await 之后用它判断"我是不是发起者" */
	_colIdxGen: 0,

	_refreshFn: null,
	_diag: [],
	container: null,
	_watchdog: null,
	_cache: new Map(),
	_cacheTTL: 60 * 1000,

	/* ------------------------------------------------------------------ 生命周期 */

	init({ id, version, rootURI }) {
		if (this.initialized) {
			return;
		}
		this.id = id;
		this.version = version;
		this.rootURI = rootURI;
		// 把自动同步笔记的开关显式落一次默认值，这样在「设置 → 高级 → 配置编辑器」
		// 里能直接搜到 extensions.zian.autoNote 并改成 false 关掉自动写入。
		//
		// ⚠️ 配置编辑器里的**完整键名是双前缀**：`extensions.zotero.extensions.zian.autoNote`
		// （Zotero 把所有偏好都挂在 `extensions.zotero.` 下；代码里写 `extensions.zian.x` 是对的，
		// Zotero 内部会自动补前缀）。实测 prefs.js 里存的就是这个双前缀形式，别被搜不到误导。
		for (const [key, def] of [
			["autoNote", true],
			["importTagThemes", true],
			["pilotTheme", ""],
			["allThemes", false],
		]) {
			try {
				const v = Zotero.Prefs.get("extensions.zian." + key);
				if (v === undefined || v === null) {
					Zotero.Prefs.set("extensions.zian." + key, def);
				}
			}
			catch (e) {}
		}
		// 自有库：所有 ZIAN 字段都存这里（见 zian-store.js）。
		// 拿不到就当没装 —— 上层每一处都判空，绝不让插件起不来。
		try {
			this.store = (typeof ZIANStore !== "undefined") ? ZIANStore : null;
		}
		catch (e) {
			this.store = null;
		}
		// AI 产出通道（cbc）：总结/主题报告都走它，**不调用任何付费 API**
		try {
			this.agent = (typeof ZIANAgent !== "undefined") ? ZIANAgent : null;
		}
		catch (e) {
			this.agent = null;
		}
		this.initialized = true;
	},

	startup() {
		this._diag = [];
		this.d("startup version=" + this.version + " rootURI=" + this.rootURI);
		this.d("typeof Zotero.ItemPaneManager=" + (typeof Zotero.ItemPaneManager));
		this.d("typeof Zotero.Plugins=" + (typeof Zotero.Plugins));
		this.d("typeof Zotero.Prefs=" + (typeof Zotero.Prefs));
		this.d("typeof Services.storage=" + (typeof Services.storage));
		try {
			this.d("panes before=" + JSON.stringify(Zotero.ItemPaneManager.customSectionData.options.map((o) => o.paneID)));
		}
		catch (e) {
			this.d("read customSectionData failed: " + e);
		}

		this.registerSection();
		this.d("paneID=" + this.paneID);
		// Info 栏原生可编辑行：与侧栏面板互补（面板偏"看"，Info 栏是"改"最快的地方）
		this.registerInfoRows();
		this.flushDiag();

		// 兜底：若首次注册失败（例如 API 尚未就绪），稍后重试
		for (const ms of [1500, 4000, 9000]) {
			setTimeout(() => {
				if (this.paneID) {
					return;
				}
				this.d("retry@" + ms + "ms");
				this.registerSection();
				this.d("paneID=" + this.paneID);
			}, ms);
		}

		// 容器可能被宿主摘掉，守护重建
		this.startWatchdog();

		// 集合索引：先用 Zotero 的 DB 建全量，再定期刷新；随后预载作用域根对象
		setTimeout(async () => {
			await this.refreshCollectionIndex();
			await this.preloadScope();
		}, 3000);
		this._colIdxTimer = setInterval(async () => {
			await this.refreshCollectionIndex();
			await this.preloadScope();
		}, 120000);

		// 自有库：尽早打开 + 自检，结果写进 diag。
		// 不 await（startup 是同步契约）：后面每个用到库的地方自己会 await store.open()，
		// 所以这里只负责"让它早一点开始打开"，以及把状态落到诊断文件里。
		this.openStore();

		// 一次性动作：pref `extensions.zian.onceCreateFolders` = true 时，
		// 启动后按自有库里的主题清单补齐缺失的文件夹。
		// 存在意义：像 `LLM前的遗忘学习` 这种主题可能还没有文件夹，
		// 而我没有 GUI 通道，只能让插件在启动时自己跑一次。
		if (this.pref("onceCreateFolders", false) === true) {
			setTimeout(async () => {
				try {
					this.d("一次性任务：补齐缺失主题文件夹");
					await this.createMissingThemeFolders(null);
				}
				catch (e) {
					this.d("一次性补齐文件夹失败: " + ((e && e.message) ? e.message : e));
				}
				this.flushDiag();
			}, 20000);
		}

		// 一次性动作：pref `extensions.zian.onceImportFromPool` = true 时，
		// 把作用域内所有条目**从论文池导入自有库**（题录/摘要/八点总结/抽取数据），
		// 主题按所在文件夹路径重算。跑完自动复位该 pref。
		//
		// 为什么需要：自有库是新建的，而用户已有的 1054 篇数据都在论文池里。
		// 逐条懒导入（打开哪篇导哪篇）对"看某篇论文"够用，但批量统计与趋势
		// 需要全量在场，所以留一个一次性全量导入入口。
		if (this.pref("onceImportFromPool", false) === true) {
			setTimeout(async () => {
				try {
					this.d("一次性任务：从论文池批量导入自有库");
					try {
						this.setPref("onceImportFromPool", false);
						this.d("已自动复位 onceImportFromPool");
					}
					catch (e) {
						this.d("复位 onceImportFromPool 失败: " + e);
					}
					await this.importAllFromPool();
				}
				catch (e) {
					this.d("批量导入失败: " + ((e && e.message) ? e.message : e));
				}
				this.flushDiag();
			}, 15000);
		}

		// 一次性动作：pref `extensions.zian.onceWriteNotes` = true 时，
		// 给"ZIAN 有 AI 总结但论文下还没有 ZIAN 笔记"的条目批量补写笔记。
		//
		// 为什么需要：笔记是在**面板渲染**（点开某篇论文）时才生成的，批量导入时并没有
		// "逐篇打开"，所以实测 1054 篇镜像里只有 61 篇有笔记，402 篇有总结的论文里 394 篇缺笔记。
		// 这里做一次补齐；之后新点开的论文仍会按原逻辑自动生成。
		if (this.pref("onceWriteNotes", false) === true) {
			setTimeout(() => this.bulkWriteMissingNotes(), 25000);
		}

		// 一次性动作：pref `extensions.zian.onceRefreshNotes` = true 时，
		// **把已有的笔记全部按当前版面重写一遍**（overwrite 模式）。
		//
		// 为什么需要：`onceWriteNotes` 是"补缺失的笔记"，命中已有笔记就 skip。
		// 所以改了笔记版面之后，1054 条旧笔记一条都不会更新（实测：0.10.4 启动后
		// 日志是"新写 0，跳过 1054"，库里仍是旧版面）。刷新必须显式用 overwrite。
		//
		// ⚠️ 跑完**自动复位该 pref**：这是从"这类 flag 要外部脚本关掉、于是长期为 true"
		// 的旧毛病里学的教训（`onceWriteNotes` 就一直没被复位，每次启动都白跑一遍）。
		if (this.pref("onceRefreshNotes", false) === true) {
			setTimeout(async () => {
				try {
					this.d("一次性任务：刷新全部笔记版面");
					try {
						this.setPref("onceRefreshNotes", false);
						this.d("已自动复位 onceRefreshNotes（避免每次启动都重跑）");
					}
					catch (e) {
						this.d("复位 onceRefreshNotes 失败（下次启动会再跑一次）: " + e);
					}
					await this.bulkWriteMissingNotes({ overwrite: true });
				}
				catch (e) {
					this.d("刷新笔记失败: " + ((e && e.message) ? e.message : e));
				}
				this.flushDiag();
			}, 30000);
		}
	},

	/**
	 * 批量补写缺失的 ZIAN 笔记（一次性任务，也可手动触发）。
	 * 分批处理并让出主线程，避免卡住 Zotero 界面。
	 */
	async bulkWriteMissingNotes(opts) {
		// opts.overwrite=true：**连已有的笔记也重写**（走 writeNote 的内容比对，
		//   内容相同则返回 unchanged，不会做无谓 saveTx）。
		// 为什么需要这个模式：默认逻辑是"补**缺失**的笔记"——命中已有笔记就 skip，
		//   于是改了笔记版面之后，1054 条旧笔记一条都不会更新（实测踩过：
		//   升到 0.10.4 后日志是"新写 0，跳过 1054"，库里仍是旧版面）。
		//   所以"刷新版面"必须显式用 overwrite 模式。
		const overwrite = !!(opts && opts.overwrite);
		const t0 = Date.now();
		try {
			const items = await this.collectScopeItems();
			this.d((overwrite ? "批量刷新笔记" : "批量补笔记")
				+ "：作用域内 " + items.length + " 篇");
			let wrote = 0;
			let skipped = 0;
			let failed = 0;
			let done = 0;
			for (const item of items) {
				done++;
				try {
					// 已有 ZIAN 笔记：默认跳过（findZianNote 认前缀，跨版本不重复建）；
					// overwrite 模式下不跳过，由 writeNote 比对内容决定是否真写
					const existing = await this.findZianNote(item);
					if (existing && !overwrite) {
						skipped++;
						continue;
					}
					const found = await this.findPaper(item);
					// 组装主题卡片：与 paint() 共用同一个 helper（早先两处各写一遍，
					// 结果批量写的笔记缺卡片、和面板写出来的不一致）
					const { folders, cards } = await this.themeCardsFor(item, found && found.paper);
					const data = { found, folders, inScope: true };
					// 没有可写内容（自有库里没命中且池里也没有，或没有总结/摘要）就跳过
					const html = this.buildNoteHTML(item, data, cards);
					if (!html) {
						skipped++;
						continue;
					}
					const how = await this.writeNote(item, html);
					if (how === "unchanged") {
						skipped++;
					}
					else {
						wrote++;
					}
				}
				catch (e) {
					failed++;
					this.d("批量" + (overwrite ? "刷新" : "补") + "笔记失败 " + item.id + ": "
						+ ((e && e.message) ? e.message : e));
				}
				if (done % 20 === 0) {
					await new Promise((r) => setTimeout(r, 0));
				}
			}
			this.d("批量" + (overwrite ? "刷新" : "补") + "笔记完成："
				+ (overwrite ? "改写" : "新写") + " " + wrote + "，跳过 " + skipped
				+ "，失败 " + failed
				+ "，耗时 " + ((Date.now() - t0) / 1000).toFixed(1) + "s");
		}
		catch (e) {
			this.d("bulkWriteMissingNotes 失败: " + ((e && e.message) ? e.message : e));
		}
		this.flushDiag();
	},

	/**
	 * 数据层自检。只读：COUNT + 一条样例行。
	 * 结果写进 zian-diag.json，失败时保留 message 与 stack 前 400 字符。
	 */
	d(msg) {
		if (!this._diag) {
			this._diag = [];
		}
		this._diag.push(new Date().toISOString().substr(11, 12) + " " + msg);
		try {
			Zotero.debug("[zian] " + msg);
		}
		catch (e) {}
	},

	flushDiag() {
		try {
			const dir = Services.dirsvc.get("ProfD", Ci.nsIFile).path;
			const sep = dir.indexOf("\\") >= 0 ? "\\" : "/";
			const path = dir + sep + "zian-diag.json";
			const data = JSON.stringify({ ts: Date.now(), lines: this._diag }, null, 2) + "\n";
			// 优先用 Zotero.File（不依赖 IOUtils 全局）
			try {
				Zotero.File.putContents(Zotero.File.pathToFile(path), data);
				return;
			}
			catch (e1) {
				this.d("putContents failed: " + e1);
			}
			try {
				return IOUtils.writeUTF8(path, data);
			}
			catch (e2) {
				Zotero.debug("[zian] diag write failed: " + e2);
			}
		}
		catch (e) {
			try {
				Zotero.debug("[zian] diag write failed: " + e);
			}
			catch (_) {}
		}
	},

	snapshot(tag) {
		try {
			this.d("registered=" + JSON.stringify(Zotero.ItemPaneManager.customSectionData.options.map((o) => o.paneID)));
		}
		catch (e) {
			this.d("registered read failed: " + e);
		}
		try {
			const win = Zotero.getMainWindow();
			const els = Array.from(win.document.querySelectorAll("item-pane-custom-section[data-pane]"));
			this.d("dom@" + tag + "=" + JSON.stringify(els.map((el) => ({
				pane: el.dataset.pane,
				hidden: !!el.hidden,
				h: Math.round(el.getBoundingClientRect().height),
			}))));
			const btns = Array.from(win.document.querySelectorAll(".btn[data-pane]"));
			this.d("sidenavButtons=" + JSON.stringify(btns.map((b) => b.dataset.pane)));
		}
		catch (e) {
			this.d("dom snapshot failed: " + e);
		}
		this.flushDiag();
	},

	shutdown() {
		if (this._watchdog) {
			clearInterval(this._watchdog);
			this._watchdog = null;
		}
		if (this._colIdxTimer) {
			clearInterval(this._colIdxTimer);
			this._colIdxTimer = null;
		}
		if (this.paneID) {
			try {
				Zotero.ItemPaneManager.unregisterSection(this.paneID);
			}
			catch (e) {
				Zotero.debug("[zian] unregister section failed: " + e);
			}
			this.paneID = null;
		}
		this.unregisterInfoRows();
		this.closeDB();
		this._cache.clear();
		// 表结构缓存也要清：用户可能刚跑过 zian-summarize.py（它会给 papers 加 extraction_data 列），
		// 不清的话本次会话还在用旧的列清单，新列永远读不到。
		this._paperCols = null;
	},

	injectFTL(win) {
		try {
			win.MozXULElement.insertFTLIfNeeded("zian.ftl");
		}
		catch (e) {
			Zotero.debug("[zian] insertFTLIfNeeded failed: " + e);
		}
	},

	registerSection() {
		const icons = this.rootURI + "chrome/content/icons/";
		const opts = {
			paneID: "zian-papers-pane",
			pluginID: this.id,
			header: {
				l10nID: "zian-pane-header",
				icon: icons + "zian-16.svg",
			},
			sidenav: {
				l10nID: "zian-pane-sidenav",
				icon: icons + "zian-20.svg",
			},
			// 不注册 bodyXHTML：面板 DOM 完全由 buildSkeleton 构造
			// （注册一个不会被读取的骨架只会造成"改了它就该生效"的误解）

			onInit: (props) => {
				this._refreshFn = props.refresh;
				this._diagInits = (this._diagInits || 0) + 1;
				this.container = this.ensureContainer(props);
				this.d("hook onInit #" + this._diagInits + " container=" + (this.container ? (this.container.tagName + "." + (this.container.className || "-")) : "null"));
			},

			onDestroy: () => {
				this.closeDB();
			},

			onItemChange: ({ item, setEnabled, setSectionSummary }) => {
				const regular = !!(item && item.isRegularItem && item.isRegularItem());
				let ok = regular;
				if (regular) {
					try {
						ok = this.inScope(item);
						if (!ok) {
							this.d("不在作用域内，区块隐藏 item=" + item.id);
						}
					}
					catch (e) {
						this.d("inScope 判断失败: " + e);
						ok = false;
					}
				}
				setEnabled(ok);
				setSectionSummary("");
				this._diagItem = item || null;
				this.d("hook onItemChange item=" + (item ? item.id : null) + " regular=" + regular + " inScope=" + ok);
			},

			onRender: ({ body, doc, item }) => {
				try {
					if (!this.container || !this.container.isConnected) {
						this.container = this.ensureContainer({ doc: doc, body: body });
					}
				}
				catch (e) {
					this.d("onRender 取容器失败: " + e);
				}
				const target = this.container || body;
				this._diagItem = item || null;
				this.d("hook onRender item=" + (item ? item.id : null) + " target="
					+ (target ? (target.className || target.tagName) : "null"));
				if (!target) {
					return;
				}
				try {
					if (!target.querySelector(".zian-root")) {
						this.buildSkeleton(doc || target.ownerDocument, target);
					}
					this.setText(target, ".zian-match", "读取中…");
					this.setText(target, ".zian-summary", "");
					this.clear(target, ".zian-themes");
					this.clear(target, ".zian-extract");
					this.clear(target, ".zian-stats");
					this.setText(target, ".zian-note", "");
				}
				catch (e) {
					this.d("onRender 出错: " + e);
					this.flushDiag();
				}
			},

			onAsyncRender: async ({ body, doc, item, setSectionSummary }) => {
				try {
					// 容器未就绪（还没找到宿主区块，或旧的容器被宿主摘掉了）就重新解析。
					// 注意这里是「每次渲染都重试」而不是缓存兜底 —— 见 ensureContainer 里的说明。
					if (!this._containerReady || !this.container || !this.container.isConnected) {
						this.container = this.ensureContainer({ doc: doc, body: body });
					}
				}
				catch (e) {
					this.d("onAsyncRender 取容器失败: " + e);
				}
				const target = this.container || body;
				this._diagItem = item || null;
				this.d("hook onAsyncRender item=" + (item ? item.id : null) + " target="
					+ (target ? (target.className || target.tagName) : "null"));
				if (!target) {
					return;
				}
				try {
					await this.renderContent({ body: target, doc: doc || target.ownerDocument, item, setSectionSummary });
					this.d("hook onAsyncRender done");
				}
				catch (e) {
					this.d("onAsyncRender 出错: " + e);
				}
				this.flushDiag();
			},
		};

		// 临时接管日志，捕获注册器内部的告警（校验失败时它会用 Zotero.warn 输出原因）
		const self = this;
		const orig = { warn: Zotero.warn, logError: Zotero.logError, debug: Zotero.debug };
		const grab = (name) => (...args) => {
			try {
				const s = args.map((a) => String(a)).join(" ");
				if (/pane|option|ItemPane|plugin/i.test(s)) {
					self.d("captured[" + name + "] " + s.substr(0, 400));
				}
			}
			catch (e) {}
			try {
				return orig[name].apply(Zotero, args);
			}
			catch (e) {}
		};

		try {
			Zotero.warn = grab("warn");
			Zotero.logError = grab("logError");
			this.paneID = Zotero.ItemPaneManager.registerSection(opts);
		}
		catch (e) {
			this.d("registerSection threw: " + (e && e.message ? e.message : e));
			this.paneID = null;
		}
		finally {
			Zotero.warn = orig.warn;
			Zotero.logError = orig.logError;
		}

		if (!this.paneID) {
			this.d("registerSection 返回 false（校验未通过）");
		}
	},

	/**
	 * 把 ZIAN 字段注册成 **Zotero 原生 Info 栏里的可编辑行**。
	 *
	 * 为什么除了侧栏面板还要做这个（用户原话是「论文携带 ZIAN 自己的字段……在右侧显示和编辑」）：
	 *   · Info 栏是 Zotero 里改字段最自然的位置（不用先找到插件的区块）
	 *   · 原生行有 Zotero 自己的编辑交互（双击进入、Enter 提交、Esc 取消），
	 *     比自己画一个 textarea 更稳、也更快（不需要展开面板才看到）
	 * 侧栏面板仍保留：那里能同时看到 AI 抽取值、来源标注和"还原为 AI 值"。
	 *
	 * 官方 API：`Zotero.ItemPaneManager.registerInfoRow({ rowID, pluginID, label,
	 *   position, multiline, editable, onGetData, onSetData, onItemChange })`
	 * （见 Zotero 源码 itemPaneManager.js 的示例；position 用 afterCreators 最稳）。
	 */
	registerInfoRows() {
		if (!Zotero.ItemPaneManager || typeof Zotero.ItemPaneManager.registerInfoRow !== "function") {
			this.d("registerInfoRows：当前 Zotero 无 registerInfoRow，跳过（面板仍可用）");
			return;
		}
		this._infoRowIDs = [];
		for (const f of EDIT_FIELDS) {
			const rowID = "zian-" + f.key;
			try {
				const ok = Zotero.ItemPaneManager.registerInfoRow({
					rowID: rowID,
					pluginID: this.id,
					// ⚠️ label 只接受 l10nID（Zotero 的 API 定义里 children 只有 l10nID，
					// 直接给 `value` 会被校验拒掉）→ 三个标签必须写在 locale/*/zian.ftl 里
					label: { l10nID: f.l10n },
					position: "afterCreators",
					multiline: f.rows > 3,
					nowrap: false,
					editable: true,
					onGetData: ({ item }) => {
						// 返回当前值（含 AI 原值兜底），让用户看到"现在是什么"
						try {
							const cached = this._lastPaperFor && this._lastPaperFor.itemID === item.id
								? this._lastPaperFor.paper : null;
							if (cached) {
								const cur = String(cached[f.key] || "");
								if (cur) {
									return cur;
								}
								const ai = f.aiKey ? String(cached[f.aiKey] || "") : "";
								return ai ? ("（沿用 AI 值）" + ai) : "";
							}
						}
						catch (e) {}
						return "";
					},
					onSetData: async ({ item, value }) => {
						// 直接写自有库（见 applyFieldEdit）：不再有跨库写入，也没有闸门要过。
						try {
							// 库里还没有这篇就先从论文池导入一次，避免"改一个字把题录挤掉"
							const found = await this.findPaper(item);
							const paper = (found && found.paper) || {};
							const v = String(value == null ? "" : value);
							await this.applyFieldEdit(item, paper, f, v, null);
						}
						catch (e) {
							this.d("Info 行写回失败 " + f.key + ": " + ((e && e.message) ? e.message : e));
						}
					},
					onItemChange: ({ item, setEnabled, setEditable }) => {
						// 作用域内的条目都算这个库的论文，都能改
						// （解耦后不再要求"必须在论文池里有对应记录"——
						//  手工新建的条目也该能写 ZIAN 字段，写的就是自有库那行）
						let inScope = false;
						try {
							inScope = this.inScope(item);
						}
						catch (e) {}
						setEnabled(inScope);
						setEditable(inScope);
					},
				});
				if (ok !== false) {
					this._infoRowIDs.push(rowID);
				}
			}
			catch (e) {
				this.d("registerInfoRow 失败 " + rowID + ": " + ((e && e.message) ? e.message : e));
			}
		}
		this.d("registerInfoRows：注册 " + (this._infoRowIDs || []).length + " 行");
	},

	unregisterInfoRows() {
		try {
			if (Zotero.ItemPaneManager && typeof Zotero.ItemPaneManager.unregisterInfoRow === "function") {
				for (const id of (this._infoRowIDs || [])) {
					Zotero.ItemPaneManager.unregisterInfoRow(id);
				}
			}
		}
		catch (e) {}
		this._infoRowIDs = [];
	},

	/* ------------------------------------------------------------------ 小工具 */

	pref(key, fallback) {
		try {
			const v = Zotero.Prefs.get("extensions.zian." + key);
			if (v === undefined || v === null || v === "") {
				return fallback;
			}
			return v;
		}
		catch (e) {
			return fallback;
		}
	},

	setPref(key, value) {
		try {
			Zotero.Prefs.set("extensions.zian." + key, value);
			return true;
		}
		catch (e) {
			return false;
		}
	},

	setText(root, sel, text) {
		const el = root.querySelector(sel);
		if (el) {
			el.textContent = text == null ? "" : String(text);
		}
	},

	clear(root, sel) {
		const el = root.querySelector(sel);
		if (el) {
			el.replaceChildren();
		}
		return el;
	},

	el(doc, tag, style, text, cls) {
		const node = doc.createElementNS(HTML_NS, tag);
		if (style) {
			node.setAttribute("style", style);
		}
		if (cls) {
			node.setAttribute("class", cls);
		}
		if (text != null) {
			node.textContent = String(text);
		}
		return node;
	},

	/**
	 * 解析出可用的渲染容器。
	 *
	 * Zotero 10.0.3 实测：区块注册后 `collapsible-section` 的子节点（.head 与
	 * [data-type="body"]）会在稍后被摘掉，导致 props.body 写进去的内容变成游离节点。
	 * 因此这里**优先在 host 元素上自建容器**（host 的既有子节点在实测中存活），
	 * 并保留 props.body / DOM body 作为退路。配合 watchdog 处理容器被摘掉的情况。
	 */
	ensureContainer(props) {
		const doc = (props && props.doc) || Zotero.getMainWindow().document;
		let target = null;
		let ownContainer = false;
		try {
			const host = doc.querySelector('item-pane-custom-section[data-pane="' + CSS.escape(this.paneID) + '"]');
			if (host) {
				target = host.querySelector(".zian-body");
				if (!target) {
					target = doc.createElementNS(HTML_NS, "div");
					target.setAttribute("class", "zian-body");
					host.appendChild(target);
					this.d("ensureContainer：宿主区块在，但缺 .zian-body，已自建");
				}
				ownContainer = true;
			}
			if (!target) {
				// 宿主区块还没被 Zotero 渲染出来（常见于刚启动的那几秒）。
				// 这里只**借用** Zotero 自己的 body 容器临时承载，不能当成我们的容器缓存起来：
				// 否则以后每次渲染都直接命中这个兜底，永远不再尝试找宿主，
				// 「面板被塞进 Zotero 自己的区块」这个问题就会被永久掩盖。
				const cs = host && host.querySelector("collapsible-section");
				target = (props && props.body) || (cs && cs.querySelector('[data-type="body"]')) || null;
				if (!this._containerFallbackLogged) {
					this._containerFallbackLogged = true;
					this.d("ensureContainer：宿主区块尚未出现，暂借 Zotero body 承载"
						+ "（找到宿主后会自动切回；本条只记一次）");
				}
			}
			if (target && !target.querySelector(".zian-root")) {
				this.buildSkeleton(doc, target);
			}
		}
		catch (e) {
			this.d("ensureContainer 失败: " + e);
		}
		// 只有真正的自建容器才算「已就绪」；借用来的容器让调用方下一轮继续重试
		this._containerReady = ownContainer;
		if (ownContainer) {
			this._containerFallbackLogged = false;
		}
		return target;
	},

	/* 容器一旦被宿主摘掉就重建并重绘 */
	startWatchdog() {
		if (this._watchdog) {
			return;
		}
		// 只在"状态变化"时写 diag：容器失联是**持续状态**，每 3 秒重复记录会让
		// zian-diag.json 迅速膨胀（实测一小时涨到 1 MB，把真正的信息淹掉）。
		let wasLost = false;
		this._watchdog = setInterval(() => {
			try {
				const c = this.container;
				if (c && c.isConnected) {
					if (wasLost) {
						wasLost = false;
						this.d("watchdog：容器已恢复连接");
						this.flushDiag();
					}
					return;
				}
				this.container = null;
				const t = this.ensureContainer({ doc: Zotero.getMainWindow().document });
				// 首次失联记一条（带重建结果），持续失联则静默
				if (!wasLost) {
					wasLost = true;
					this.d("watchdog：容器失联，重建结果=" + (t ? "ok" : "null")
						+ "（后续持续失联不再重复记录）");
					this.flushDiag();
				}
				if (t && typeof this._refreshFn === "function") {
					this._refreshFn();
				}
			}
			catch (e) {
				this.d("watchdog 出错: " + e);
			}
		}, 3000);
	},

	/** 插桩：带节流的面板诊断；避免 watchdog 反复刷 diag */
	buildSkeleton(doc, body) {
		const root = this.el(doc, "div", "display:flex;flex-direction:column;gap:10px;font-size:12px;line-height:1.6;padding:2px 6px 8px 0;", null, "zian-root");

		// 若 Zotero 的区块标题栏缺失，自带一个标题，避免整块看起来像空白
		let hasHead = false;
		try {
			const host = body.closest("item-pane-custom-section");
			hasHead = !!(host && host.querySelector("collapsible-section .head"));
		}
		catch (e) {}
		if (!hasHead) {
			root.appendChild(this.el(doc, "div", "font-weight:500;font-size:13px;", "ZIAN-Papers"));
		}

		root.appendChild(this.el(doc, "div", "opacity:0.7;font-size:11px;", "", "zian-match"));

		const s1 = this.el(doc, "div");
		s1.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:4px;", "AI 总结"));
		// 按钮与进度在这里动态填（见 renderSummaryActions）：
		// 生成总结要 2~4 分钟（走用户的 cbc 额度），所以必须能看到"跑到第几秒了"
		s1.appendChild(this.el(doc, "div", "margin-bottom:4px;", null, "zian-ai-bar"));
		s1.appendChild(this.el(doc, "div", "white-space:pre-wrap;word-break:break-word;", "", "zian-summary"));
		root.appendChild(s1);

		const s2 = this.el(doc, "div");
		s2.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:4px;", "主题"));
		s2.appendChild(this.el(doc, "div", "", "", "zian-themes"));
		root.appendChild(s2);

		// AI 抽取区：展示 ZIAN 里由 AI 抽取出来的结构化内容。
		// 这些字段在 Zotero 里没有位置（Zotero 不支持自定义字段），所以只能在面板上呈现。
		const s3 = this.el(doc, "div", "", null, "zian-extract-wrap");
		s3.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:4px;", "AI 抽取"));
		s3.appendChild(this.el(doc, "div", "", "", "zian-extract"));
		root.appendChild(s3);

		// 结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集）。
		// 数据来自自有库里的 extraction_json；没有内容时整块隐藏。
		const s4 = this.el(doc, "div", "", null, "zian-stats-wrap");
		s4.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:4px;", "结构化统计"));
		s4.appendChild(this.el(doc, "div", "", "", "zian-stats"));
		root.appendChild(s4);

		// 库状态行：面板上唯一需要"提示"的地方（库没起来 / 写入失败）。
		// 解耦前这里是"待同步 N 条"的计数条；现在没有待同步状态了，
		// 这个位置改为显示库的异常信息，正常时留空。
		root.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.85;color:#c60;", "", "zian-syncstatus"));

		body.appendChild(root);
	},

	/* ------------------------------------------------------------------ 数据访问 */

	/**
	 * 只读打开 **论文池**（`arxiv.db`）。
	 *
	 * 解耦后这个连接只用于两件事：
	 *   1) 外部检索窗口的本地检索（从 16 万篇池子里找）
	 *   2) **导入**：条目第一次出现时，把池里的题录/摘要/八点总结/抽取数据搬进自有库
	 * 除此之外一切读写都走自有库（`this.store`），**本连接永不带写能力**。
	 */
	async getDB() {
		if (this.db || this._dbc) {
			return this.db || this._dbc;
		}
		const path = this.pref("dbPath", "E:\\ZIAN-Papers-system\\backend\\db\\arxiv.db");
		const file = Zotero.File.pathToFile(path);
		if (typeof file.exists === "function" && !file.exists()) {
			throw new Error("论文池文件不存在：" + path);
		}
		const conn = Services.storage.openDatabase(file);

		if (typeof conn.createStatement !== "function") {
			// 退路：Zotero.DBConnection 支持外部库路径（db.js L80-89：路径含 \ 时 _externalDB = true）
			this._dbc = new Zotero.DBConnection(path);
			this.d("getDB：createStatement 不可用，改用 Zotero.DBConnection（只读用途）");
			return this._dbc;
		}

		// 只读保护（这个版本的连接没有 execute()，只能用 statement 执行 PRAGMA）
		for (const pragma of ["PRAGMA query_only = 1", "PRAGMA busy_timeout = 4000"]) {
			try {
				const st = conn.createStatement(pragma);
				try {
					st.executeStep();
				}
				finally {
					st.finalize();
				}
			}
			catch (e) {
				this.d("pragma 失败（忽略）: " + pragma + " -> " + e);
			}
		}

		this.db = conn;
		this.d("getDB：已连接论文池（只读） " + path);
		return conn;
	},

	closeDB() {
		if (this.db) {
			try {
				this.db.close();
			}
			catch (e) {
				Zotero.debug("[zian] close db failed: " + e);
			}
			this.db = null;
		}
		this._dbc = null;
	},

	/* ==================================================================
	 *                        插件自有库（ZIAN 字段的唯一存放处）
	 * ================================================================== */

	/** 自有库是否可用（不可用时面板给一句人话，而不是抛异常） */
	storeReady() {
		try {
			return !!(this.store && this.store.isReady());
		}
		catch (e) {
			return false;
		}
	},

	/**
	 * 后台打开自有库并自检。
	 * 失败不影响插件启动：所有读写入口都会自己再 await store.open() 并报错给渲染层。
	 */
	async openStore() {
		if (!this.store) {
			this.d("自有库不可用：ZIANStore 未加载（检查 zian-store.js 是否随插件打包）");
			return null;
		}
		try {
			await this.store.open();
			for (const line of this.store.takeDiag()) {
				this.d(line);
			}
			const s = await this.store.summary();
			if (s.ok) {
				this.d("自有库概况：论文 " + s.papers + " 篇，主题 " + s.themes + " 个，"
					+ "有总结 " + s.withSummary + "，有抽取 " + s.withExtract + "，"
					+ "已调研主题 " + s.analyzedThemes);
			}
			this.d(this.store.statusLine());
			this.flushDiag();
			return this.store;
		}
		catch (e) {
			this.d("自有库打开失败: " + ((e && e.message) ? e.message : e));
			this.flushDiag();
			return null;
		}
	},

	/**
	 * 按 Zotero 条目读自有库里的论文；**库里没有就从论文池导入一次**。
	 *
	 * 这就是"迁移"：不需要一次性脚本把 1054 篇搬过来 —— 打开哪篇导哪篇，
	 * 加上一个可手动触发的全量导入（importAllFromPool）。好处是：
	 *   - 新导入的论文（外部检索 → 建条目）走同一条路，没有第二套逻辑
	 *   - 池子里的字段之后不再被依赖，改池子不会影响已导入的论文
	 */
	async findPaper(item) {
		if (!this.store) {
			return { paper: null, via: "自有库不可用", itemKey: null };
		}
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			return { paper: null, via: "条目没有 key（未保存？）", itemKey: null };
		}
		let row = null;
		try {
			row = await this.store.getPaper(itemKey);
		}
		catch (e) {
			this.d("读自有库失败 " + itemKey + ": " + ((e && e.message) ? e.message : e));
		}
		if (row && (row.summary || row.title || row.id)) {
			return { paper: this.decoratePaper(row), via: "自有库", itemKey: itemKey };
		}
		// 库里没有（或只有一行空壳）→ 从论文池导入
		const imp = await this.importFromPool(item);
		if (imp && imp.paper) {
			return { paper: this.decoratePaper(imp.paper), via: imp.via, itemKey: itemKey };
		}
		return {
			paper: row ? this.decoratePaper(row) : null,
			via: (imp && imp.reason) ? imp.reason : "自有库与论文池都没有这篇",
			itemKey: itemKey,
		};
	},

	/**
	 * 给自有库读出来的 paper 补上**派生字段**。
	 *
	 * 为什么不把这些字段存进库：它们是"由某个列解析出来的视图"
	 * （`extractionData` → `stats`，用于面板的结构化统计段与笔记里的统计块），
	 * 存进库就等于同一份数据存两遍、还可能不一致。
	 *
	 * ⚠️ 这里曾经漏掉过：解耦后 paper 直接来自 zian-store 的 `toPaper()`，
	 * 而 `stats` 是老的 `paperFromRow()` 里算的 → **结构化统计在面板和笔记里整块消失**，
	 * 而且不报错（`statsHasAny(undefined)` 直接 false）。所以 findPaper 里统一补。
	 */
	decoratePaper(paper) {
		if (!paper) {
			return paper;
		}
		try {
			paper.stats = this.parseExtractionData(paper.extractionData);
		}
		catch (e) {
			paper.stats = this.parseExtractionData("");
		}
		return paper;
	},

	/**
	 * 从论文池（arxiv.db）导入/刷新一篇论文到自有库。
	 *
	 * 身份识别沿用老办法：`extra` 里的 `ZIAN:<论文池 id>` 标记优先，
	 * 其次 arXiv ID 字段探测，最后标题精确/模糊匹配。匹配不到就返回失败原因
	 * （**不写入半条空记录**：宁可库里没有，也不要一行看着像有其实是空的）。
	 *
	 * @param {Object} item Zotero 条目
	 * @param {Object} [opts] opts.overwrite=true 时连已有字段一起刷（默认只补空的）
	 */
	async importFromPool(item, opts) {
		const overwrite = !!(opts && opts.overwrite);
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			return { paper: null, reason: "条目没有 key" };
		}
		let row = null;
		let via = "";
		try {
			const cols = await this.paperColumns();
			const proj = cols;
			const SELECT = "SELECT " + cols.join(", ") + " FROM papers ";

			// 1) extra 里的 ZIAN 标记（我们导入时写的，最可靠）
			const mark = this.zianIdOfItem(item);
			if (mark) {
				const rows = await this.query(SELECT + "WHERE id = :id LIMIT 1", { id: mark }, proj);
				if (rows.length) {
					row = rows[0];
					via = "extra 标记 ZIAN:" + mark;
				}
			}
			// 2) arXiv ID 字段
			if (!row) {
				const arxivId = this.extractArxivId(item);
				if (arxivId) {
					const rows = await this.query(SELECT + "WHERE id = :id LIMIT 1", { id: arxivId }, proj);
					if (rows.length) {
						row = rows[0];
						via = "arXiv ID " + arxivId;
					}
				}
			}
			// 3) 标题精确 → 模糊
			if (!row) {
				let title = "";
				try {
					title = String(item.getField("title") || "").trim();
				}
				catch (e) {}
				if (title) {
					const rows = await this.query(SELECT + "WHERE title = :t LIMIT 1", { t: title }, proj);
					if (rows.length) {
						row = rows[0];
						via = "标题精确匹配";
					}
					else {
						const frag = title.replace(/[%_\\]/g, "").slice(0, 40);
						if (frag.length >= 12) {
							const rows2 = await this.query(SELECT + "WHERE title LIKE :t LIMIT 1",
								{ t: "%" + frag + "%" }, proj);
							if (rows2.length) {
								row = rows2[0];
								via = "标题模糊匹配";
							}
						}
					}
				}
			}
		}
		catch (e) {
			const msg = "读论文池失败：" + ((e && e.message) ? e.message : e);
			this.d("importFromPool " + itemKey + " " + msg);
			return { paper: null, reason: msg };
		}
		if (!row) {
			return { paper: null, reason: "论文池里没有这篇（按标记/arXiv ID/标题都没匹配上）" };
		}

		const paper = this.paperFromRow(row);

		/*
		 * 合并规则（这是解耦后最容易写错、也最要紧的一段）：
		 *
		 *   自有库是**权威**，论文池只是"第一次从哪来"。所以默认模式下
		 *   **池里的值不许覆盖库里已有的非空值** —— 否则 agent 刚写好的八点总结、
		 *   用户在面板上改过的"核心问题"，会在下次打开论文时被池里那份旧值冲掉。
		 *   （第一版写反了：只在"池里值为空"时才保留库里的值，
		 *     于是"只补空字段"名存实亡，被 decouple_test 当场抓住。）
		 *
		 *   两个例外必须永远取新值：
		 *     · theme         —— 主题由文件夹路径决定，用户换了文件夹就该是新主题
		 *     · libraryID     —— 条目的库归属，永远以条目本身为准
		 *
		 *   overwrite=true 时才是"以池子为准刷一遍"（用于池里论文被重新抓取后同步）。
		 */
		let cur = null;
		try {
			cur = await this.store.getPaper(itemKey);
		}
		catch (e) {}

		// 主题：能算出（挂在叶子文件夹上）就用算出来的；
		// 算不出来（没挂任何叶子文件夹）则依次退到 库里已有 → 池里的值
		const themes = this.computeThemes(item);
		const theme = themes.length ? themes.join("|")
			: ((cur && cur.theme) ? cur.theme : String(row.theme || ""));

		const patch = {
			libraryID: (item.libraryID || Zotero.Libraries.userLibraryID),
			// 注意键名：库列是 arxiv_id，对应的 paper 键是 id（见 zian-store 的 COLMAP）
			id: paper.id,
			title: paper.title,
			authors: paper.authors,
			year: paper.year == null ? "" : String(paper.year),
			venue: paper.venue,
			doi: paper.doi,
			publishedDate: paper.publishedDate,
			pdfUrl: paper.pdfUrl,
			keywords: paper.keywords,
			abstract: paper.abstract,
			citationCount: paper.citationCount || 0,
			influentialCount: paper.influentialCount || 0,
			summary: paper.summary,
			summaryProvider: paper.summaryProvider,
			summaryModel: paper.summaryModel,
			extractionData: paper.extractionData,
			generalPhenomena: paper.generalPhenomena,
			methodSolutionsJson: paper.methodSolutionsJson,
			manualPhenomena: paper.manualPhenomena,
			manualSolutions: paper.manualSolutions,
			coreQuestion: paper.coreQuestion,
			theme: theme,
		};
		if (!overwrite && cur) {
			const keep = new Set(["theme", "libraryID", "id"]);
			for (const k of Object.keys(patch)) {
				if (keep.has(k)) {
					continue;
				}
				const has = cur[k] !== undefined && cur[k] !== null && String(cur[k]).length > 0;
				if (has) {
					patch[k] = cur[k];
				}
			}
			// arxiv_id 只在库里没有、池里有的时候才补（补过就不再改，避免认错身份）
			if (cur.id && String(cur.id).length) {
				patch.id = cur.id;
			}
		}
		let saved = null;
		try {
			saved = await this.store.upsertPaper(itemKey, patch);
		}
		catch (e) {
			const msg = "写自有库失败：" + ((e && e.message) ? e.message : e);
			this.d("importFromPool " + itemKey + " " + msg);
			return { paper: paper, reason: msg };
		}
		return { paper: saved, via: "已从论文池导入（" + via + "）" };
	},

	/**
	 * 把作用域内的条目**全部**从论文池导入自有库（批量"迁移"）。
	 *
	 * 逐条已有则只补空字段（overwrite=false）：绝不会用池里的旧总结覆盖
	 * 自有库里 agent 刚写好的新总结。
	 */
	async importAllFromPool(opts) {
		const overwrite = !!(opts && opts.overwrite);
		const t0 = Date.now();
		try {
			if (!this.store) {
				this.d("批量导入中止：自有库不可用");
				return { ok: false, error: "自有库不可用" };
			}
			await this.store.open();
			const items = await this.collectScopeItems();
			this.d("批量导入自有库：作用域内 " + items.length + " 篇"
				+ (overwrite ? "（覆盖模式）" : "（只补空字段）"));
			let imported = 0;
			let themeOnly = 0;
			let missing = 0;
			let failed = 0;
			let done = 0;
			for (const item of items) {
				done++;
				try {
					const r = await this.importFromPool(item, { overwrite: overwrite });
					if (r && r.paper && r.via && r.via.indexOf("已从论文池导入") === 0) {
						imported++;
					}
					else if (r && r.paper) {
						// 池里没有，但条目本身还在作用域里 → 至少把主题写进去
						themeOnly++;
					}
					else {
						missing++;
					}
				}
				catch (e) {
					failed++;
					this.d("批量导入失败 " + item.id + ": " + ((e && e.message) ? e.message : e));
				}
				if (done % 20 === 0) {
					await new Promise((r) => setTimeout(r, 0));
				}
			}
			const s = await this.store.summary();
			const msg = "批量导入完成：导入 " + imported + "，仅主题 " + themeOnly
				+ "，池中未找到 " + missing + "，失败 " + failed
				+ "，自有库现有 " + (s.ok ? s.papers : "?") + " 篇"
				+ "，耗时 " + ((Date.now() - t0) / 1000).toFixed(1) + "s";
			this.d(msg);
			this.flushDiag();
			return { ok: true, imported: imported, missing: missing, failed: failed, message: msg };
		}
		catch (e) {
			this.d("importAllFromPool 失败: " + ((e && e.message) ? e.message : e));
			this.flushDiag();
			return { ok: false, error: String((e && e.message) || e) };
		}
	},

	/**
	 * 把主题调研报告/关键词/分组从论文池导进自有库的主题表。
	 *
	 * 为什么不在趋势窗口里每次直接读池子：解耦后自有库是唯一真相，
	 * 主题分析也要能被 agent 重写（cbc 生成的报告写回自有库），
	 * 池里的那 26 篇旧报告只是初始值。
	 */
	async importThemesFromPool() {
		if (!this.store) {
			return { ok: false, error: "自有库不可用" };
		}
		const out = { ok: true, themes: 0, analyses: 0, stats: 0, keywords: 0, errors: [] };
		try {
			await this.store.open();
			// 1) theme_analysis：主题调研报告（长 Markdown）+ 池里统计的论文数
			//    列名是 analysis_content（实测：不是 analysis），且这张表里自带 paper_count
			let analyses = [];
			try {
				analyses = await this.query(
					"SELECT theme, analysis_content, paper_count, updated_at FROM theme_analysis",
					null, ["theme", "analysis_content", "paper_count", "updated_at"]);
			}
			catch (e) {
				// 老池子没有这张表/这列：不算错，记一句
				out.errors.push("读 theme_analysis 失败（跳过）：" + ((e && e.message) ? e.message : e));
			}
			for (const a of analyses) {
				const theme = String(a.theme || "").trim();
				if (!theme) {
					continue;
				}
				try {
					await this.store.upsertTheme(theme, {
						analysis: String(a.analysis_content || ""),
						analysisModel: "池内旧报告",
						analysisAt: String(a.updated_at || new Date().toISOString()),
						paperCount: parseInt(a.paper_count, 10) || 0,
						source: "arxiv.db/theme_analysis",
					});
					out.analyses++;
				}
				catch (e) {
					out.errors.push(theme + ": " + ((e && e.message) ? e.message : e));
				}
			}
			// 2) theme_stats：池里生成的统计块（列名是 content，没有 paper_count）
			try {
				const stats = await this.query(
					"SELECT theme, content, generated_at, source_papers FROM theme_stats", null,
					["theme", "content", "generated_at", "source_papers"]);
				for (const s of stats) {
					const theme = String(s.theme || "").trim();
					if (!theme) {
						continue;
					}
					await this.store.upsertTheme(theme, {
						stats: String(s.content || ""),
						statsAt: String(s.generated_at || ""),
					});
					out.stats++;
				}
			}
			catch (e) {
				out.errors.push("读 theme_stats 失败（跳过）：" + ((e && e.message) ? e.message : e));
			}
			// 3) 主题关键词/分组（custom_libraries 下的 JSON）——导入一次即自足
			try {
				const dir = this.pref("customLibDir",
					"E:\\ZIAN-Papers-system\\backend\\db\\custom_libraries");
				const kws = await this.readJSON(this.joinPath(dir, "theme_keywords.json"), null);
				if (kws && typeof kws === "object") {
					for (const [theme, v] of Object.entries(kws)) {
						const arr = Array.isArray(v) ? v : (v && Array.isArray(v.keywords) ? v.keywords : []);
						if (!arr.length) {
							continue;
						}
						await this.store.upsertTheme(theme, { keywords: JSON.stringify(arr) });
						out.keywords++;
					}
				}
				const grpRaw = await this.readJSON(this.joinPath(dir, "theme_groups.json"), null);
				const groups = (grpRaw && Array.isArray(grpRaw.groups)) ? grpRaw.groups : [];
				for (const theme of (await this.store.distinctThemes())) {
					const own = groups.filter((g) => (g.theme_names || []).includes(theme));
					if (!own.length) {
						continue;
					}
					const chain = [];
					let cur = own[0];
					let guard = 0;
					while (cur && guard++ < 8) {
						chain.unshift(cur.name);
						cur = groups.find((g) => g.id === cur.parent_id);
					}
					await this.store.upsertTheme(theme, { groupPath: chain.join(" › ") });
				}
			}
			catch (e) {
				out.errors.push("读主题配置 JSON 失败（跳过）：" + ((e && e.message) ? e.message : e));
			}
			// 4) 主题清单兜底：池里出现过的主题也建一行，避免"有论文没主题行"
			for (const theme of await this.themesInPool()) {
				try {
					if (!(await this.store.getTheme(theme))) {
						await this.store.upsertTheme(theme, { source: "arxiv.db/papers.theme" });
					}
					out.themes++;
				}
				catch (e) {}
			}
			this.d("主题导入自有库：调研报告 " + out.analyses + "，统计块 " + out.stats
				+ "，关键词 " + out.keywords + "，主题行 " + out.themes
				+ (out.errors.length ? "；警告 " + JSON.stringify(out.errors.slice(0, 3)) : ""));
			this.flushDiag();
			return out;
		}
		catch (e) {
			this.d("importThemesFromPool 失败: " + ((e && e.message) ? e.message : e));
			return { ok: false, error: String((e && e.message) || e) };
		}
	},

	/** 论文池里出现过的全部主题名（拆多主题、去重排序）。只读。 */
	async themesInPool() {
		try {
			const rows = await this.query(
				"SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme <> ''",
				null, ["theme"]);
			const set = new Set();
			for (const r of rows) {
				for (const part of String(r.theme || "").split("|")) {
					const s = part.trim();
					if (s) {
						set.add(s);
					}
				}
			}
			return Array.from(set).sort();
		}
		catch (e) {
			this.d("themesInPool 失败: " + ((e && e.message) ? e.message : e));
			return [];
		}
	},
	/**
	 * 执行查询。返回值是按 cols 列表从 `stmt.row` 取出的普通对象数组。
	 *
	 * 注意（Zotero 10.0.3 / Gecko 140 实测）：
	 * - mozIStorageConnection **没有** execute() 方法；同步语句 API 是唯一路径：
	 *   createStatement → params.xxx → executeStep() → stmt.row.列名
	 * - 命名参数用 `stmt.params.<name> = value`（SQL 里写 :name），没有 bindByIndex/getResultByIndex
	 */
	async query(sql, params, cols) {
		const conn = await this.getDB();

		if (this._dbc) {
			const rows = await this._dbc.queryAsync(sql, params || {});
			return rows.map((r) => {
				const o = {};
				for (const c of (cols || [])) {
					try {
						o[c] = r[c];
					}
					catch (e) {
						o[c] = null;
					}
				}
				return o;
			});
		}

		const stmt = conn.createStatement(sql);
		try {
			if (params) {
				for (const k of Object.keys(params)) {
					stmt.params[k] = params[k];
				}
			}
			const out = [];
			while (stmt.executeStep()) {
				const row = stmt.row;
				const o = {};
				for (const c of (cols || [])) {
					try {
						o[c] = row[c];
					}
					catch (e) {
						o[c] = null;
					}
				}
				out.push(o);
			}
			return out;
		}
		finally {
			try {
				stmt.finalize();
			}
			catch (e) {}
		}
	},

	/**
	 * 读配置 JSON。**文件不存在不算失败**：这三个配置（theme_keywords /
	 * theme_groups / zotero_theme_map）都是可选的，缺了就用 fallback。
	 * 只有「读到了但解析不了」才是真问题，那种情况才写诊断——
	 * 否则每次启动都会留下一条 "readJSON failed ... file does not exist" 的假告警，
	 * 让人以为插件坏了（实际功能完全正常）。
	 */
	async readJSON(path, fallback) {
		try {
			let txt;
			try {
				txt = await Zotero.File.getContentsAsync(path);
			}
			catch (e1) {
				txt = await IOUtils.readUTF8(path);
			}
			return JSON.parse(txt);
		}
		catch (e) {
			const msg = String((e && e.message) ? e.message : e);
			if (!/does not exist|NotFound|NS_ERROR_FILE_NOT_FOUND/i.test(msg)) {
				this.d("readJSON 解析失败 " + path + " -> " + msg);
			}
			return fallback;
		}
	},

	joinPath(dir, name) {
		const sep = String(dir).indexOf("\\") >= 0 ? "\\" : "/";
		return String(dir).replace(/[\\/]+$/, "") + sep + name;
	},



	/* ------------------------------------------------------------------ 匹配 */

	extractArxivId(item) {
		const fields = ["archiveID", "extra", "DOI", "url", "libraryCatalog", "callNumber", "title"];
		const re = /(?:arXiv[:\s]*|arxiv\.org\/(?:abs|pdf)\/|10\.48550\/arXiv\.)(\d{4}\.\d{4,5})(v\d+)?/i;
		for (const f of fields) {
			let v = "";
			try {
				v = item.getField(f) || "";
			}
			catch (e) {
				continue;
			}
			const m = re.exec(v);
			if (m) {
				return m[1];
			}
		}
		return null;
	},

	/**
	 * 找出 ZIAN 的 papers 表里**实际存在**的列，用来拼 SELECT。
	 *
	 * 为什么不能硬编码：`extraction_data` 是后来加的列。用户的库里可能还没有它
	 * （没跑过 zian-summarize.py 的库就没有），硬编码 SELECT 会直接报
	 * "no such column"，把整篇论文的展示全弄挂。所以先问一次表结构再拼 SQL，
	 * 并且缓存下来（表结构不会在会话中途变）。
	 */
	async paperColumns() {
		if (this._paperCols) {
			return this._paperCols;
		}
		let have = null;
		try {
			const rows = await this.query("PRAGMA table_info(papers)", {}, ["name"]);
			have = new Set(rows.map((r) => String(r.name)));
		}
		catch (e) {
			this.d("paperColumns：取表结构失败，退回全量列名 -> " + ((e && e.message) ? e.message : e));
		}
		this._paperCols = have
			? ZIAN_PAPER_COLS.filter((c) => have.has(c))
			: ZIAN_PAPER_COLS.slice();
		this._paperColsAll = ZIAN_PAPER_COLS.slice();
		return this._paperCols;
	},

	paperFromRow(r) {
		return {
			id: r.id,
			title: r.title,
			summary: r.summary || "",
			abstract: r.abstract || "",
			theme: r.theme || "",
			year: r.year,
			venue: r.venue || r.conference || "",
			authors: r.authors || "",
			keywords: r.keywords || "",
			coreQuestion: r.core_question || "",
			doi: r.doi || "",
			publishedDate: r.published_date || "",
			pdfUrl: r.pdf_url || "",
			citationCount: r.citation_count,
			influentialCount: r.influential_citation_count,
			// AI 抽取类字段（展示用；Zotero 里没有对应字段，只能从 ZIAN 读）
			extractionStatus: r.extraction_status || "",
			summaryProvider: r.summary_provider || "",
			summaryModel: r.summary_model_name || "",
			generalPhenomena: r.general_phenomena || "",
			methodSolutionsJson: r.method_solutions_json || "",
			manualPhenomena: r.manual_phenomena || "",
			manualSolutions: r.manual_solutions || "",
			// 八点总结的结构化产物（extraction_data，JSON 文本；老库没有这列时为 undefined）
			extractionData: r.extraction_data || "",
			stats: this.parseExtractionData(r.extraction_data),
		};
	},

	/**
	 * 解析 `extraction_data`（zian-summarize.py 写入的 JSON）。
	 *
	 * 结构：{"sections": {八点...}, "extract": {metadata/core_question/general_phenomena/method_solutions},
	 *        "meta": {model/at/source}}
	 *
	 * 与 parseMethodSolutions 同样的原则：**解析失败一律降级为"没有结构化数据"，绝不抛错**。
	 * 面板渲染不能因为一个字段的格式问题整块挂掉。
	 */
	parseExtractionData(raw) {
		const empty = { sections: {}, byKind: {}, source: "", model: "", at: "" };
		if (!raw) {
			return empty;
		}
		let d = null;
		try {
			d = typeof raw === "string" ? JSON.parse(raw) : raw;
		}
		catch (e) {
			return empty;
		}
		if (!d || typeof d !== "object") {
			return empty;
		}
		const ext = (d.extract && typeof d.extract === "object") ? d.extract : {};
		const byKind = {};
		for (const k of STAT_KINDS) {
			byKind[k.type] = [];
		}
		const md = Array.isArray(ext.metadata) ? ext.metadata : [];
		const seen = {};
		for (const it of md) {
			if (!it || typeof it !== "object") {
				continue;
			}
			const t = String(it.type || "").trim();
			const n = String(it.name || "").trim();
			if (!t || !n || !byKind[t]) {
				continue;
			}
			// 去重（模型有时会把同一个模型列两次）
			const key = t + "\u0000" + n.toLowerCase();
			if (seen[key]) {
				continue;
			}
			seen[key] = 1;
			byKind[t].push(n);
		}
		const meta = (d.meta && typeof d.meta === "object") ? d.meta : {};
		return {
			sections: (d.sections && typeof d.sections === "object") ? d.sections : {},
			byKind: byKind,
			source: String(meta.source || ""),
			model: String(meta.model || ""),
			at: String(meta.at || ""),
		};
	},

	/** 结构化统计里某一类是否真的有内容 */
	statsHasAny(stats) {
		if (!stats || !stats.byKind) {
			return false;
		}
		for (const k of STAT_KINDS) {
			if ((stats.byKind[k.type] || []).length) {
				return true;
			}
		}
		return false;
	},

	/**
	 * 把 `method_solutions_json` 解析成可读条目。
	 * ZIAN 里这个字段是 JSON（方法/方案的结构化列表），格式不保证稳定，
	 * 所以解析失败就原样返回文本，绝不抛错（面板渲染不能因为一个字段挂掉）。
	 */
	parseMethodSolutions(raw) {
		if (!raw) {
			return { items: [], text: "" };
		}
		const s = String(raw).trim();
		try {
			const v = JSON.parse(s);
			const items = [];
			const push = (method, solution) => {
				const m = String(method == null ? "" : method).trim();
				const so = String(solution == null ? "" : solution).trim();
				if (m || so) {
					items.push({ method: m, solution: so });
				}
			};
			if (Array.isArray(v)) {
				for (const el of v) {
					if (el && typeof el === "object") {
						push(el.method || el.name || el.方法, el.solution || el.方案 || el.value);
					}
					else {
						push("", el);
					}
				}
			}
			else if (v && typeof v === "object") {
				for (const k of Object.keys(v)) {
					const val = v[k];
					if (Array.isArray(val)) {
						for (const x of val) {
							push(k, x);
						}
					}
					else {
						push(k, val);
					}
				}
			}
			if (items.length) {
				return { items: items, text: "" };
			}
		}
		catch (e) {
			// 不是 JSON：当纯文本处理
		}
		return { items: [], text: s };
	},

	/** 作者列表（ZIAN 存的是 JSON 数组字符串） */
	authorLine(paper, max) {
		const raw = paper && paper.authors;
		if (!raw) {
			return "";
		}
		let list = null;
		try {
			list = JSON.parse(raw);
		}
		catch (e) {
			list = String(raw).split(/;\s*|\s+and\s+/).filter(Boolean);
		}
		if (!Array.isArray(list) || !list.length) {
			return "";
		}
		const n = max || 3;
		const head = list.slice(0, n).join("、");
		return list.length > n ? head + " 等 " + list.length + " 人" : head;
	},

	/* ------------------------------------------------------------ 作用域与主题路径 */

	scopeEnabled() {
		return !!this.pref("scopeEnabled", true);
	},

	/**
	 * 作用域根集合（同步）。
	 *
	 * ⚠️ `Zotero.Collections.get(id)` 只查 `_objectCache`：
	 * 未加载且未注册 → 返回 false；已注册 → 抛 UnloadedDataException。
	 * 所以这里一律用索引里已有的 name 比对，只对命中的那个 id 取对象；
	 * 真正的对象由 preloadScope() 在启动后异步预载并缓存到 _scopeObj。
	 */
	resolveScope() {
		if (this._scopeObj && !this._scopeObj.deleted) {
			return this._scopeObj;
		}
		try {
			const libID = Zotero.Libraries.userLibraryID;
			const prefID = parseInt(this.pref("scopeCollectionID", ""), 10);
			if (prefID) {
				const c = Zotero.Collections.get(prefID);
				if (c && !c.deleted) {
					this._scopeObj = c;
					return c;
				}
			}
			const want = String(this.pref("scopeCollectionName", "ZIAN-Papers")).trim();
			if (!want) {
				return null;
			}
			const idx = this.collectionIndex(libID);
			let hit = null;
			for (const id of idx.rootIds) {
				const e = idx.byId.get(id);
				if (e && e.name === want) {
					hit = id;
					break;
				}
			}
			// 顶层没找到就在全部集合里按名字再找一次（用户可能把根建在了子层）
			if (hit === null) {
				for (const id of idx.allIds) {
					const e = idx.byId.get(id);
					if (e && e.name === want) {
						hit = id;
						break;
					}
				}
			}
			if (hit === null) {
				return null;
			}
			const c = this.col(hit);
			if (c && !c.deleted) {
				this._scopeObj = c;
				return c;
			}
		}
		catch (e) {
			this.d("resolveScope 失败: " + e);
		}
		return null;
	},

	/** 取集合对象，未加载时返回 null（避免 get() 抛 UnloadedDataException） */
	col(id) {
		try {
			const c = Zotero.Collections.get(id);
			return c && c !== false ? c : null;
		}
		catch (e) {
			return null;
		}
	},

	/** 作用域根集合（异步，会真正从库里加载对象） */
	async resolveScopeAsync() {
		try {
			const libID = Zotero.Libraries.userLibraryID;
			const prefID = parseInt(this.pref("scopeCollectionID", ""), 10);
			if (prefID) {
				let c = this.col(prefID);
				if (!c) {
					c = await Zotero.Collections.getAsync(prefID);
				}
				if (c && !c.deleted) {
					this._scopeObj = c;
					return c;
				}
			}
			const want = String(this.pref("scopeCollectionName", "ZIAN-Papers")).trim();
			if (!want) {
				return null;
			}
			const idx = await this.refreshCollectionIndex();
			let hit = null;
			for (const id of idx.rootIds) {
				const e = idx.byId.get(id);
				if (e && e.name === want) {
					hit = id;
					break;
				}
			}
			if (hit === null) {
				for (const id of idx.allIds) {
					const e = idx.byId.get(id);
					if (e && e.name === want) {
						hit = id;
						break;
					}
				}
			}
			if (hit === null) {
				this.d("resolveScopeAsync：库里没有名为「" + want + "」的集合（索引共 " + idx.allIds.length + " 个）");
				return null;
			}
			let c = this.col(hit);
			if (!c) {
				c = await Zotero.Collections.getAsync(hit);
			}
			if (c && !c.deleted) {
				this._scopeObj = c;
				return c;
			}
		}
		catch (e) {
			this.d("resolveScopeAsync 失败: " + e);
		}
		return null;
	},

	/** 启动后把作用域根对象预载进缓存，供同步路径使用 */
	async preloadScope() {
		const c = await this.resolveScopeAsync();
		if (c) {
			try {
				this.setPref("scopeCollectionID", String(c.id));
			}
			catch (e) {}
			this.d("作用域根已预载：" + c.name + " (id=" + c.id + ")");
		}
		return c;
	},

	/**
	 * 个人库的集合树索引（**同步**，供 onItemChange / inScope / themePathsFor 这类同步路径用）。
	 *
	 * 两条实测坑（F:\Zotero\app\omni.ja 与运行日志双重凭据）：
	 * 1. `Zotero.Collections.getByLibrary()` 只遍历 `_objectCache`
	 *    （`data/collections.js` 的 `_getByContainer`），**只返回已加载进内存的集合**。
	 * 2. `collection.getChildCollections()` 会 `_requireData('childCollections')`，未加载时抛异常。
	 * 两者叠加的后果：**同步路径会看到一个"集合很少"的残缺索引**，本机曾表现为只数到 22 个
	 * （同期库里实际有 79 个；现在库里是 106 个）。
	 *
	 * 所以索引**唯一可靠来源是 DB 直查**（collections 表），由 refreshCollectionIndex() /
	 * indexFromDB() 建好后放进 `_colIdx`。本函数优先级：
	 *   - 有 DB 索引（source=db）→ 直接给。**陈旧也给**——陈旧只影响"新集合"的可见性，
	 *     不影响正确性；陈旧时顺手触发一次异步刷新，等下一轮就新了
	 *   - 没有 DB 索引但对象缓存里有东西 → 用对象缓存顶一小会儿（source=objcache，
	 *     明确标记为可能不全），同时后台重建。避免启动后头几秒 inScope 因空索引误判为 false
	 *   - 都没有（极端情况）→ 空索引，此时 inScope() 判 false（隐藏面板）
	 *
	 * 历史教训：v0.4.1 在这里写了「超过 30s 就重建」，于是每隔 30~120s，同步路径就会掉回
	 * `getByLibrary()` 的残缺索引，出现 inScope 瞬时判错、主题路径瞬时空掉的现象。
	 * 关键区别：**缓存陈旧不再丢弃索引**，只有"完全没有 DB 索引"这个短暂窗口才会退到对象缓存。
	 */
	collectionIndex(libID) {
		const now = Date.now();
		const cached = this._colIdx;
		if (cached && cached.libID === libID) {
			// 陈旧只触发刷新，不换索引 —— 陈旧 ≠ 不可用
			if (now - cached.ts > 30000) {
				this.refreshCollectionIndex().catch(() => {});
			}
			return cached;
		}
		// 没有 DB 索引：先把重建挂起来
		const rebuilding = this.freshColIndex(libID);
		if (rebuilding && rebuilding.source === "db") {
			return rebuilding;
		}
		// 重建没赶上：用对象缓存顶着，别让同步路径拿到空索引
		const fallback = this.indexFromObjectCache(libID);
		if (fallback) {
			this.d("collectionIndex：DB 索引未就绪，暂用对象缓存（" + fallback.allIds.length + " 个，可能不全）");
			return fallback;
		}
		return rebuilding;
	},

	/** 同步拿到 DB 索引；拿不到就返回空索引（绝不回落到对象缓存） */
	freshColIndex(libID) {
		const existing = this._colIdx;
		if (existing && existing.libID === libID) {
			return existing;
		}
		try {
			this.refreshCollectionIndex().catch(() => {});
		}
		catch (e) {
			this.d("freshColIndex：异步重建失败 " + e);
		}
		if (this._colIdx && this._colIdx.libID === libID) {
			return this._colIdx;
		}
		this.d("freshColIndex：DB 索引尚不可用，返回空索引");
		return { ts: Date.now(), libID, byId: new Map(), children: new Map(), rootIds: [], allIds: [], source: "empty" };
	},

	/**
	 * 从 `Collections.getByLibrary` + `getChildCollections` 建"临时"索引。
	 * 实测它只会包含**已加载进内存**的集合（可能远少于全量），所以只作为 DB 索引就绪前的顶替，
	 * 并且用 source="objcache" 如实标记。返回 null 表示对象缓存里一个集合都没有（那就没意义了）。
	 */
	indexFromObjectCache(libID) {
		let all = [];
		try {
			all = Zotero.Collections.getByLibrary(libID) || [];
		}
		catch (e) {
			this.d("indexFromObjectCache：getByLibrary 失败 " + e);
			return null;
		}
		const idx = { ts: Date.now(), libID, byId: new Map(), children: new Map(), rootIds: [], allIds: [], source: "objcache" };
		for (const c of all) {
			if (c && c.id && !c.deleted) {
				idx.byId.set(c.id, c);
			}
		}
		for (const c of Array.from(idx.byId.values())) {
			let kids = [];
			try {
				kids = c.getChildCollections() || [];
			}
			catch (e) {
				// 未加载时必抛，属预期；子集合的补充靠 DB 索引
			}
			const ids = kids.filter((k) => k && k.id && !k.deleted).map((k) => k.id);
			idx.children.set(c.id, ids);
			for (const id of ids) {
				if (!idx.byId.has(id)) {
					const obj = this.col(id);
					if (obj) {
						idx.byId.set(id, obj);
					}
				}
			}
		}
		const childSet = new Set();
		for (const ids of idx.children.values()) {
			for (const id of ids) {
				childSet.add(id);
			}
		}
		for (const id of idx.byId.keys()) {
			if (!childSet.has(id)) {
				idx.rootIds.push(id);
			}
			idx.allIds.push(id);
		}
		if (!idx.allIds.length) {
			return null;
		}
		// 注意：**不写进 `_colIdx`**。`_colIdx` 只放 DB 全量索引，
		// 否则这份残缺索引会在下次刷新前一直被当成"缓存"用（v0.4.1 的老毛病）。
		return idx;
	},

	/** 从 DB 直查建索引。唯一会产出索引对象的实现（内部用，别在同步路径直接 await）。 */
	async indexFromDB(libID) {
		const rows = await Zotero.DB.queryAsync(
			"SELECT collectionID AS id, collectionName AS name, parentCollectionID AS parent "
			+ "FROM collections WHERE libraryID = ?",
			[libID]
		);
		const idx = {
			ts: Date.now(),
			libID,
			byId: new Map(),
			children: new Map(),
			rootIds: [],
			allIds: [],
			source: "db",
		};
		if (!rows || !rows.length) {
			return idx;
		}
		for (const r of rows) {
			idx.byId.set(r.id, { id: r.id, name: r.name, libraryID: libID });
			idx.allIds.push(r.id);
			idx.children.set(r.id, []);
		}
		for (const r of rows) {
			if (r.parent && idx.children.has(r.parent)) {
				idx.children.get(r.parent).push(r.id);
			}
		}
		for (const r of rows) {
			if (!r.parent || !idx.byId.has(r.parent)) {
				idx.rootIds.push(r.id);
			}
		}
		this._colIdx = idx;
		this.d("集合索引已刷新：DB 直查 " + idx.allIds.length + " 个集合（source=db）");
		return idx;
	},

	/**
	 * 用 Zotero 自己的 DB 建全量集合索引。
	 *
	 * 并发去重：多个调用同时进来复用同一次 DB 查询。
	 * ⚠️ 去重有个坑（冒烟测试实测）：如果调用时**已经有一次刷新在飞**，直接返回它，
	 * 调用者拿到的可能是"上一次的陈旧结果"，而它自己的刷新企图就被静默丢掉了。
	 * 所以用 `_colIdxGen`（发起代数）计数：**await 之后若代数变过，说明自己不是发起者，
	 * 此时再确认一次缓存是否真的更新过，没更新就直接重建**。
	 */
	async refreshCollectionIndex() {
		if (this._colIdxBuilding) {
			const myGen = this._colIdxGen || 0;
			await this._colIdxBuilding;
			// 自己不是发起者：确认这次刷新确实落盘了，否则补一次
			if ((this._colIdxGen || 0) !== myGen + 1 && !this._colIdxFresh(5000)) {
				return this.indexFromDB(Zotero.Libraries.userLibraryID);
			}
			return this._colIdx;
		}
		const libID = Zotero.Libraries.userLibraryID;
		this._colIdxGen = (this._colIdxGen || 0) + 1;
		this._colIdxBuilding = (async () => {
			try {
				return await this.indexFromDB(libID);
			}
			catch (e) {
				this.d("refreshCollectionIndex 失败: " + e);
				// 失败时保留既有缓存（它至少是完整索引），没有缓存才给空索引
				if (this._colIdx && this._colIdx.libID === libID) {
					return this._colIdx;
				}
				return { ts: Date.now(), libID, byId: new Map(), children: new Map(), rootIds: [], allIds: [], source: "empty" };
			}
			finally {
				this._colIdxBuilding = null;
			}
		})();
		return this._colIdxBuilding;
	},

	/** 缓存是否比某时间点更新 */
	_colIdxFresh(withinMs) {
		return !!(this._colIdx && this._colIdx.ts && (Date.now() - this._colIdx.ts) < withinMs);
	},

	/** 作用域内全部集合 id（根自身 + 所有后代）。根不存在时返回 null。 */
	scopeIDs(root) {
		if (!root) {
			return null;
		}
		const idx = this.collectionIndex(root.libraryID);
		const out = new Set();
		const stack = [root.id];
		let guard = 0;
		while (stack.length && guard++ < 5000) {
			const id = stack.pop();
			if (out.has(id)) {
				continue;
			}
			out.add(id);
			for (const k of (idx.children.get(id) || [])) {
				stack.push(k);
			}
		}
		return out;
	},

	/** id → 从库根到该集合的名字链（DFS，找到即返回） */
	chainOf(id, idx) {
		const walk = (curId, acc) => {
			const c = idx.byId.get(curId);
			if (!c) {
				return null;
			}
			const next = acc.concat([c.name]);
			if (curId === id) {
				return next;
			}
			for (const k of (idx.children.get(curId) || [])) {
				const r = walk(k, next);
				if (r) {
					return r;
				}
			}
			return null;
		};
		for (const r of idx.rootIds) {
			const got = walk(r, []);
			if (got) {
				return got;
			}
		}
		return null;
	},

	/**
	 * 主题 = 文件夹路径。
	 * ZIAN-Papers/大模型安全/机器遗忘 → 「大模型安全.机器遗忘」
	 * （默认 relative：不含作用域根名；themePathMode=full 时含根名）
	 */
	themePathsFor(item) {
		let ids = [];
		try {
			ids = item.getCollections() || [];
		}
		catch (e) {
			return [];
		}
		const root = this.resolveScope();
		const allowed = this.scopeEnabled() ? this.scopeIDs(root) : null;
		const libID = (root && root.libraryID) || Zotero.Libraries.userLibraryID;
		const idx = this.collectionIndex(libID);
		const mode = this.pref("themePathMode", "relative");
		const rootName = root ? root.name : null;
		const out = [];
		const seen = new Set();
		for (const cid of ids) {
			if (allowed && !allowed.has(cid)) {
				continue;
			}
			const full = this.chainOf(cid, idx);
			if (!full || !full.length) {
				continue;
			}
			let names = full.slice();
			if (mode !== "full" && rootName) {
				const i = names.indexOf(rootName);
				if (i >= 0) {
					names = names.slice(i + 1);
				}
			}
			if (!names.length) {
				continue;
			}
			const path = names.join(".");
			if (!seen.has(path)) {
				seen.add(path);
				out.push({ path, names, collectionId: cid });
			}
		}
		return out;
	},

	/** 出了作用域就不作用 */
	inScope(item) {
		if (!this.scopeEnabled()) {
			return true;
		}
		const allowed = this.scopeIDs(this.resolveScope());
		if (!allowed) {
			return false;
		}
		let ids = [];
		try {
			ids = item.getCollections() || [];
		}
		catch (e) {
			return false;
		}
		return ids.some((id) => allowed.has(id));
	},

	/**
	 * 条目 → 主题名列表（**文件夹路径就是主题**）。
	 *
	 * 规则（用户定的，全项目统一）：
	 *   - 只认**叶子文件夹**：`A/B/C` 的主题是 `A·B·C`；`A`、`A/B` 只是分类目录，不是主题。
	 *     判据「叶子」= 该文件夹在作用域内没有子文件夹。
	 *     （为什么必须这样：导入时为了让中间层文件夹点进去不为空，给论文挂了**整条祖先链**，
	 *      若不判叶子，`DPO` / `LLM遗忘` 这种纯目录名会被当成主题写进库，
	 *      实测会把主题集合从 26 个污染成 29 个。）
	 *   - 一篇挂多个叶子文件夹 → 多主题，**按码点排序**后用 `|` 连接。
	 *     必须排序：否则同一组文件夹算出的串可能不同，会出现"值没变却反复写"。
	 */
	computeThemes(item) {
		const root = this.resolveScope();
		const idx = root ? this.collectionIndex(root.libraryID) : null;
		const themes = [];
		for (const p of this.themePathsFor(item)) {
			const kids = idx ? (idx.children.get(p.collectionId) || []) : [];
			if (kids.length) {
				continue; // 不是叶子：只是分类目录
			}
			const t = p.names.join("·");
			if (t) {
				themes.push(t);
			}
		}
		return Array.from(new Set(themes)).sort();
	},

	/**
	 * 面板/笔记共用的「文件夹 + 主题卡片」组装。
	 *
	 * 为什么抽成一个方法：早先 paint() 和批量写笔记各写了一遍，结果批量写出来的笔记
	 * 缺主题卡片、和面板显示的内容不一致（实测踩过）。共用一份就不会再走岔。
	 */
	async themeCardsFor(item, paper) {
		const themeList = this.computeThemes(item);
		const folders = this.themePathsFor(item).map((p) => ({
			name: p.path,
			path: p.names.join("·"),
			themePath: p.names.join("·"),
			isLeaf: this.computeThemes(item).indexOf(p.names.join("·")) >= 0,
		}));
		const wanted = new Map();
		for (const t of themeList) {
			wanted.set(t, "所在文件夹路径");
		}
		// 库里的主题（可能是从池里继承的老主题）也算，便于看到"这篇挂在哪个主题下"
		if (paper && paper.theme) {
			for (const t of String(paper.theme).split("|").map((x) => x.trim()).filter(Boolean)) {
				if (!wanted.has(t)) {
					wanted.set(t, "库中记录");
				}
			}
		}
		const cards = [];
		for (const [theme, source] of Array.from(wanted.entries()).slice(0, 4)) {
			try {
				const detail = await this.themeDetail(theme);
				cards.push({
					theme: theme,
					source: source,
					groupPath: detail.groupPath,
					count: detail.count,
					keywords: detail.keywords || [],
					analysis: detail.analysis,
				});
			}
			catch (e) {}
		}
		return { themeList, folders, cards };
	},

	/**
	 * 主题详情：论文数 / 关键词 / 分组 / 调研报告 —— **全部来自自有库**。
	 *
	 * 论文数按"库里有多少篇论文的 theme 含这个主题"实时算（多主题用 | 分隔，逐段算），
	 * 而不是用主题表里那个可能过期的 paper_count。
	 */
	async themeDetail(theme) {
		let count = null;
		let keywords = [];
		let groupPath = null;
		let analysis = null;
		let stats = null;
		try {
			const t = await this.store.getTheme(theme);
			if (t) {
				keywords = this.parseKeywords(t.keywords);
				groupPath = t.groupPath || null;
				analysis = t.analysis || null;
				stats = t.stats || null;
			}
			const byTheme = await this.store.countByTheme();
			count = byTheme.has(theme) ? byTheme.get(theme) : 0;
		}
		catch (e) {
			this.d("主题详情读取失败 " + theme + ": " + ((e && e.message) ? e.message : e));
		}
		return {
			name: theme,
			count: count,
			keywords: (keywords || []).slice(0, 8),
			groupPath: groupPath,
			analysis: analysis,
			stats: stats,
		};
	},

	/** 主题关键词存的是 JSON 数组文本；解析失败就当没有（面板不能因为一个字段挂掉） */
	parseKeywords(raw) {
		if (!raw) {
			return [];
		}
		try {
			const v = JSON.parse(String(raw));
			if (Array.isArray(v)) {
				return v.map((x) => String(x)).filter(Boolean);
			}
		}
		catch (e) {}
		return String(raw).split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
	},
	/* ------------------------------------------------------------------ 渲染 */

	/**
	 * 渲染「AI 抽取」区。
	 *
	 * 展示 ZIAN 里 AI 抽取出来的结构化内容：抽取状态、生成模型、引用数，
	 * 以及三个**可编辑**的字段（核心问题 / 普遍现象 / 方法·方案，见 EDIT_FIELDS）。
	 *
	 * 可编辑字段的展示规则：人工修订值优先于 AI 抽取值 —— 语义上"人工改过的更可信"，
	 * 这也是 ZIAN 后端原本的语义（manual_* 是 general_phenomena / method_solutions_json 的覆盖层）。
	 *
	 * 这些字段**在 Zotero 里没有位置**（Zotero 不支持自定义字段），所以面板是它们唯一的入口。
	 * 没有内容的整块隐藏，避免面板上出现一堆"（空）"。
	 */
	renderExtract(body, doc, paper, item) {
		const wrapEl = body.querySelector(".zian-extract");
		if (!wrapEl) {
			return;
		}
		const box = this.clear(body, ".zian-extract");
		if (!box) {
			return;
		}
		// 整个 AI 抽取区（含标题）在没内容时隐藏
		const outer = body.querySelector(".zian-extract-wrap");

		if (!paper) {
			if (outer) {
				outer.style.display = "none";
			}
			return;
		}

		const rows = [];
		const line = (label, value, style) => {
			const v = String(value == null ? "" : value).trim();
			if (v) {
				rows.push({ label: label, value: v, style: style || "font-size:11px;opacity:0.85;" });
			}
		};

		// 抽取状态：实测 ZIAN 里的取值是 pending / completed / failed
		// （不要想当然写成 published —— 曾经写错过）
		if (paper.extractionStatus) {
			const st = String(paper.extractionStatus);
			const zh = st === "pending" ? "待抽取"
				: (st === "completed" ? "已抽取"
					: (st === "failed" ? "抽取失败" : st));
			line("抽取状态", zh);
		}
		const who = [paper.summaryProvider, paper.summaryModel].filter(Boolean).join(" / ");
		line("总结来源", who);
		if (paper.citationCount) {
			line("引用", paper.citationCount);
		}
		if (paper.influentialCount) {
			line("高影响力引用", paper.influentialCount);
		}

		// paper 存在就整块显示：可编辑字段即使全空也要渲染，
		// 否则「＋ 添加」入口就没了，用户没法给空字段补值。
		if (outer) {
			outer.style.display = "";
		}

		for (const r of rows) {
			const d = this.el(doc, "div", r.style);
			const lab = this.el(doc, "span", "opacity:0.65;", r.label + "：");
			d.appendChild(lab);
			d.appendChild(this.el(doc, "span", "word-break:break-word;", r.value));
			box.appendChild(d);
		}

		// 可编辑的 ZIAN 字段：这三个是**人工可以覆盖 AI 抽取结果**的地方，
		// 也是 Zotero 自己没法改的字段（Zotero 不支持自定义字段）。
		// 放在只读信息之后、末尾，避免打乱"先看总结"的浏览节奏。
		for (const f of EDIT_FIELDS) {
			this.renderEditableField(box, doc, paper, item, f);
		}
	},

	/* ------------------------------------------------- 可编辑的 ZIAN 字段（写回 ZIAN 库） */

	/**
	 * 渲染一块「可编辑字段」。
	 *
	 * 为什么要做成"点按钮才变输入框"而不是常驻输入框：
	 *   面板是只读浏览为主（打开论文先看总结），常驻输入框会让整块看起来很吵，
	 *   而且每次渲染都要重建 DOM。点击编辑只在需要时插入 3 个元素。
	 *
	 * 写回路径：直接写**自有库**（zian-store），不再跨库、不再有写入闸门，
	 * 首次编辑前自动备份一次（见 applyFieldEdit）。
	 */
	renderEditableField(box, doc, paper, item, field) {
		const cur = String(paper[field.key] || "");
		const ai = field.aiKey ? String(paper[field.aiKey] || "") : "";
		const hasVal = !!cur.trim();

		const row = this.el(doc, "div", "margin-top:4px;");
		const head = this.el(doc, "div", "font-size:11px;opacity:0.65;");
		head.appendChild(this.el(doc, "span", "", field.label + (hasVal && field.human ? "（人工修订）" : "") + "："));
		// 编辑入口：有值时是「改」，没值时是「＋ 添加」，语义更清楚
		const btn = this.el(doc, "span",
			"cursor:pointer;text-decoration:underline;margin-left:6px;opacity:0.9;",
			hasVal ? "改" : "＋ 添加");
		head.appendChild(btn);
		// 人工修订过就把 AI 原值也留个入口，方便对照/回退（回退=清空人工列）
		if (field.human && hasVal && ai.trim()) {
			const rev = this.el(doc, "span",
				"cursor:pointer;text-decoration:underline;margin-left:10px;opacity:0.7;", "还原为 AI 值");
			rev.addEventListener("click", () => {
				this.applyFieldEdit(item, paper, field, "");
			});
			head.appendChild(rev);
		}
		row.appendChild(head);

		const valWrap = this.el(doc, "div",
			"font-size:11px;opacity:0.85;white-space:pre-wrap;word-break:break-word;padding-left:2px;",
			hasVal ? (cur.length > 600 ? (cur.slice(0, 600) + "…") : cur)
				: (ai.trim() ? "（沿用 AI 抽取值）" : "（空）"));
		if (hasVal || ai.trim()) {
			row.appendChild(valWrap);
		}

		// 编辑器初始隐藏；点「改」时才显示，避免不必要的 DOM
		const editor = this.el(doc, "div", "display:none;margin-top:3px;", null, "zian-edit");
		const ta = this.el(doc, "textarea", "width:100%;box-sizing:border-box;font-size:11px;"
			+ "font-family:inherit;resize:vertical;padding:3px;");
		ta.rows = field.rows;
		ta.value = cur;
		editor.appendChild(ta);

		// AI 抽取值如果和人工值不同，就在输入框下方以**可读形式**列出来当参考。
		// 为什么不直接把 ai 塞进 textarea：method_solutions_json 是 JSON 原文，
		// 让人直接编辑一个 JSON 数组很容易写坏；要改就用人工列写纯文本覆盖它。
		if (field.human && ai.trim() && ai.trim() !== cur.trim()) {
			editor.appendChild(this.el(doc, "div",
				"margin-top:4px;font-size:11px;opacity:0.6;", "AI 抽取值（只读，供参考）："));
			const sol = field.key === "manualSolutions" ? this.parseMethodSolutions(ai) : null;
			if (sol && sol.items.length) {
				const ul = this.el(doc, "div", "padding-left:2px;");
				for (const it of sol.items.slice(0, 10)) {
					const li = this.el(doc, "div", "font-size:11px;opacity:0.7;margin-bottom:2px;");
					if (it.method) {
						li.appendChild(this.el(doc, "span", "opacity:0.7;", "· " + it.method + "："));
					}
					else {
						li.appendChild(this.el(doc, "span", "opacity:0.7;", "· "));
					}
					li.appendChild(this.el(doc, "span", "word-break:break-word;", it.solution));
					ul.appendChild(li);
				}
				if (sol.items.length > 10) {
					ul.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.6;",
						"另有 " + (sol.items.length - 10) + " 条未显示。"));
				}
				editor.appendChild(ul);
			}
			else {
				const txt = (sol && sol.text) ? sol.text : ai;
				editor.appendChild(this.el(doc, "div",
					"font-size:11px;opacity:0.7;white-space:pre-wrap;word-break:break-word;",
					txt.length > 600 ? (txt.slice(0, 600) + "…") : txt));
			}
		}

		const bar = this.el(doc, "div", "margin-top:3px;display:flex;gap:10px;align-items:center;font-size:11px;",
			null, "zian-edit-bar");
		const okBtn = this.el(doc, "span", "cursor:pointer;text-decoration:underline;", "保存");
		const cancelBtn = this.el(doc, "span", "cursor:pointer;text-decoration:underline;opacity:0.7;", "取消");
		const status = this.el(doc, "span", "opacity:0.8;color:#c60;");
		bar.appendChild(okBtn);
		bar.appendChild(cancelBtn);
		bar.appendChild(status);
		editor.appendChild(bar);
		row.appendChild(editor);

		btn.addEventListener("click", () => {
			const showing = editor.style.display !== "none";
			editor.style.display = showing ? "none" : "";
			if (!showing) {
				ta.value = cur;
				status.textContent = "";
				try {
					ta.focus();
				}
				catch (e) {}
			}
		});
		cancelBtn.addEventListener("click", () => {
			editor.style.display = "none";
			status.textContent = "";
		});
		okBtn.addEventListener("click", () => {
			this.applyFieldEdit(item, paper, field, ta.value, status);
		});

		box.appendChild(row);
	},

	/**
	 * 真正写回一个字段 —— **直接写自有库**。
	 *
	 * 解耦前这里要过三道闸门（writeEnabled / 后端让位 / 写前备份）再走 outbox 交给
	 * Python 执行器；现在目标库是插件自己的，写它不会碰到任何外部权威数据，
	 * 所以只保留一件事：先 `store.backup()` 兜底一次（同一个会话里只备一次）。
	 *
	 * 为什么要备份：这些字段（核心问题 / 人工修订）是**用户手打的**，
	 * 是库里最不可再生的部分；一旦写坏，论文池里没有第二份可以还原。
	 */
	async applyFieldEdit(item, paper, field, newValue, statusEl) {
		const say = (t) => {
			if (statusEl) {
				statusEl.textContent = t;
			}
		};
		if (!this.store) {
			say("自有库不可用");
			return { ok: false, reason: "store-unavailable" };
		}
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			say("条目还没有 key，无法保存");
			return { ok: false, reason: "no-item-key" };
		}
		const val = String(newValue == null ? "" : newValue);
		const cur = String(paper[field.key] || "");
		if (val === cur) {
			say("值没有变化");
			return { ok: false, reason: "unchanged" };
		}

		say("保存中…");
		try {
			await this.store.open();
			if (!this._fieldBackupDone) {
				this._fieldBackupDone = true;
				const bak = await this.store.backup(5);
				this.d("字段编辑前备份：" + (bak.ok ? bak.path : ("失败 " + bak.error)));
			}
			await this.store.upsertPaper(itemKey, { [field.key]: val });
		}
		catch (e) {
			const msg = (e && e.message) ? e.message : String(e);
			say("保存失败：" + msg);
			this.d("字段写回失败 " + field.col + " " + itemKey + ": " + msg);
			this.flushDiag();
			return { ok: false, reason: msg };
		}

		// 更新本地快照：面板与 Info 栏都读这份（Info 栏是同步回调，不能等查库）
		paper[field.key] = val;
		paper.updatedAt = new Date().toISOString();
		say("已保存");
		this.d("字段已保存到自有库 " + field.col + " item=" + itemKey + " 长度=" + val.length);
		this.flushDiag();

		// 立刻重画 AI 抽取区，让界面显示新值。
		// 笔记里的这几个字段会在下一次 paint() 时由 autoNote 自动更新，不在这里手动写。
		try {
			const body = this.container || null;
			if (body) {
				this.renderExtract(body, body.ownerDocument, paper, item);
			}
		}
		catch (e) {}
		return { ok: true };
	},

	/* ------------------------------------------------- 结构化统计（模型/方法/指标/数据集） */

	/**
	 * 渲染「结构化统计」区：实验模型 / 对比方法 / 评估指标 / 数据集。
	 *
	 * 为什么单独一块而不是塞进「AI 抽取」：这一块是**可枚举、可跨论文聚合**的
	 * 实体名（模型名、数据集名…），路线图里明确要求"在下面展示"，
	 * 而且后面要按主题做聚合统计（哪些模型在这个主题里被反复用作 baseline）。
	 * 混在自由文本里就没法聚合了。
	 *
	 * 数据来源是 zian-summarize.py 写进 `extraction_data` 的 metadata，
	 * 与后端 `paper_extractor.METADATA_TYPES` 一一对应。
	 */
	renderStats(body, doc, paper) {
		const wrapEl = body.querySelector(".zian-stats");
		if (!wrapEl) {
			return;
		}
		const box = this.clear(body, ".zian-stats");
		if (!box) {
			return;
		}
		const outer = body.querySelector(".zian-stats-wrap");
		const stats = paper && paper.stats;

		if (!this.statsHasAny(stats)) {
			if (outer) {
				outer.style.display = "none";
			}
			return;
		}
		if (outer) {
			outer.style.display = "";
		}

		for (const kind of STAT_KINDS) {
			const items = (stats.byKind[kind.type] || []);
			if (!items.length) {
				continue;
			}
			const head = this.el(doc, "div", "margin-top:4px;font-size:11px;opacity:0.65;",
				kind.label + "（" + items.length + "）：");
			box.appendChild(head);
			const ul = this.el(doc, "div", "padding-left:2px;");
			for (const name of items.slice(0, 16)) {
				const li = this.el(doc, "div",
					"font-size:11px;opacity:0.85;margin-bottom:2px;word-break:break-word;", "· " + name);
				ul.appendChild(li);
			}
			if (items.length > 16) {
				ul.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.6;",
					"另有 " + (items.length - 16) + " 项未显示。"));
			}
			box.appendChild(ul);
		}

		// 来源与模型：只有带全文总结的才有，用来判断"这条统计可不可信"
		const bits = [];
		if (stats.source) {
			bits.push(stats.source.indexOf("full_text") === 0 ? "基于全文" : "仅标题+摘要");
		}
		if (stats.model) {
			bits.push(stats.model);
		}
		if (bits.length) {
			box.appendChild(this.el(doc, "div", "margin-top:4px;font-size:11px;opacity:0.55;",
				"来源：" + bits.join(" · ")));
		}
	},

	async renderContent({ body, doc, item, setSectionSummary }) {
		if (!item || !item.isRegularItem || !item.isRegularItem()) {
			return;
		}
		// 记下这次渲染的入参：生成总结之后要**用同一套参数重画**（见 generateSummary）
		this._lastRender = { body, doc, item, setSectionSummary };
		if (!this.inScope(item)) {
			// 出了作用域文件夹就不作用
			this.setText(body, ".zian-match", "不在 ZIAN-Papers 作用域文件夹内");
			this.setText(body, ".zian-summary", "");
			this.clear(body, ".zian-themes");
			this.clear(body, ".zian-extract");
			this.clear(body, ".zian-stats");
			this.setText(body, ".zian-note", "");
			return;
		}

		const cacheKey = this.summaryCacheKey(item);
		const cached = this._cache.get(cacheKey);
		if (cached && Date.now() - cached.ts < this._cacheTTL) {
			// ⚠️ 必须 await：paint 是 async，不 await 的话它里面抛的异常会变成
			// **无人处理的 rejection**（面板静默半渲染，日志里一行都没有），
			// 而调用方以为已经渲染完了。实测踩过（渲染路径的 bug 因此藏了很久）。
			await this.paint({ body, doc, item, setSectionSummary }, cached.data);
			return;
		}

		let data;
		try {
			// 自有库里没有就从论文池导入一次（findPaper 内部做），
			// 主题卡片也在这里一次组好 —— 面板与笔记共用同一份（themeCardsFor）
			const found = await this.findPaper(item);
			const tc = await this.themeCardsFor(item, found && found.paper);
			// ⚠️ 展开成 folders / cards 两个数组再放进 data：
			// 早先这里直接塞了 themeCardsFor 的整个返回对象，而 paint 里按数组遍历它
			// → for...of 一个普通对象会抛 "is not iterable"（面板整个渲染不出来）。
			data = {
				found: found,
				inScope: this.inScope(item),
				folders: tc.folders,
				cards: tc.cards,
			};
		}
		catch (e) {
			this.d("render 失败: " + (e && e.message ? e.message : e));
			this.setText(body, ".zian-match", "读取自有库失败：" + (e.message || e));
			this.setText(body, ".zian-summary", "");
			this.clear(body, ".zian-themes");
			this.clear(body, ".zian-extract");
			this.clear(body, ".zian-stats");
			this.setText(body, ".zian-note", "");
			this.flushDiag();
			return;
		}

		this._cache.set(cacheKey, { ts: Date.now(), data });
		// 记下"当前这篇论文的快照"：Info 栏的 onGetData 是同步回调、不能去查库，
		// 所以让它读这份快照来显示当前值（面板每渲染一次就刷新它）。
		try {
			this._lastPaperFor = { itemID: item.id, paper: (data && data.found && data.found.paper) || null };
		}
		catch (e) {}
		await this.paint({ body, doc, item, setSectionSummary }, data);
	},

	async paint({ body, doc, item, setSectionSummary }, data) {
		const { found, cards, folders } = data;
		const paper = found.paper;

		// 匹配状态行
		this.setText(body, ".zian-match", "ZIAN 库：" + found.via);
		// 库没起来时必须说清楚：否则用户改了字段会以为保存了
		this.setText(body, ".zian-syncstatus", this.storeReady() ? ""
			: "⚠ 插件自有库不可用（字段无法保存）。见诊断文件 zian-diag.json 里的 [zian-store] 行。");

		// AI 总结
		const maxChars = parseInt(this.pref("maxSummaryChars", 1500), 10) || 1500;
		let summaryText = "";
		let note = "";
		if (paper) {
			if (paper.summary) {
				summaryText = paper.summary.length > maxChars
					? paper.summary.slice(0, maxChars) + "\n…（已截断，完整内容见笔记）"
					: paper.summary;
			}
			else if (this.pref("showAbstractFallback", true) && paper.abstract) {
				const ab = paper.abstract.length > maxChars
					? paper.abstract.slice(0, maxChars) + "…"
					: paper.abstract;
				summaryText = "【暂无 AI 总结，以下为摘要节选】\n" + ab;
			}
			else {
				summaryText = "该论文暂无 AI 总结。可用「AI 总结」按钮生成。";
			}
			if (paper.citationCount) {
				note = "引用 " + paper.citationCount;
			}
		}
		else {
			summaryText = "自有库与论文池里都没有这篇（依次尝试：extra 标记、arXiv ID、标题精确、标题模糊）。";
		}
		this.setText(body, ".zian-summary", summaryText);

		// 「生成 AI 总结」按钮 + 进度（走用户的 cbc 额度，见 zian-agent.js）
		this.renderSummaryActions(body, doc, item, paper);

		// AI 抽取区（这些字段在 Zotero 里没有位置，只能在这里看/改）
		this.renderExtract(body, doc, paper, item);

		// 结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集）
		this.renderStats(body, doc, paper);

		// 主题
		const wrap = this.clear(body, ".zian-themes");
		if (!wrap) {
			return;
		}

		// 1) 文件夹路径 → 主题（解耦后不再有"映射"，路径本身就是主题）
		if (folders.length) {
			const box = this.el(doc, "div", "margin-bottom:8px;");
			box.appendChild(this.el(doc, "div", "margin-bottom:3px;font-size:11px;opacity:0.7;", "文件夹路径（即主题）"));
			for (const f of folders) {
				const line = f.isLeaf
					? f.name + " → 主题 " + f.themePath
					: f.name + "（有子文件夹，只是分类目录，不算主题）";
				box.appendChild(this.el(doc, "div", "font-size:11px;padding-left:2px;", "· " + line));
			}
			wrap.appendChild(box);
		}
		else {
			wrap.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.7;margin-bottom:8px;", "该条目不在任何文件夹中。"));
		}

		const summaryBit = [];
		for (const c of (cards || [])) {
			const card = this.el(doc, "div", "border-left:2px solid rgba(120,140,170,0.5);padding:2px 0 6px 8px;margin-bottom:8px;");
			card.appendChild(this.el(doc, "div", "font-weight:500;", c.theme));
			card.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.75;", "来源：" + c.source));
			if (c.groupPath) {
				card.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.75;", "分组：" + c.groupPath));
			}
			if (c.count != null) {
				card.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.75;", "论文数：" + c.count));
				summaryBit.push(c.count + " 篇 · " + c.theme);
			}
			if (c.keywords.length) {
				card.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.75;", "关键词：" + c.keywords.join("、")));
			}
			if (c.analysis) {
				const a = c.analysis.replace(/\s+/g, " ").slice(0, 400);
				card.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.8;margin-top:3px;", "主题分析：" + a + (c.analysis.length > 400 ? "…" : "")));
			}
			wrap.appendChild(card);
		}

		if (!(cards || []).length) {
			wrap.appendChild(this.el(
				doc,
				"div",
				"font-size:11px;opacity:0.7;",
				"这篇没有可展示的主题。把论文放进 ZIAN-Papers 下的叶子文件夹（如「GRPO/理论基础」），"
				+ "主题就是该文件夹路径 GRPO·理论基础。"
			));
		}

		this.setText(body, ".zian-note", note);
		if (typeof setSectionSummary === "function") {
			setSectionSummary(summaryBit.length ? summaryBit[0] : (paper ? "已收录" : "未收录"));
		}

		// 笔记同步：autoNote=true（默认）时每次打开/切换论文都自动写入。
		// 写入是幂等的（内容相同返回 unchanged，不做无谓的 saveTx），所以不需要手动触发按钮。
		if (item && this.pref("autoNote", true)) {
			await this.syncNote(item, data, cards, {});
		}
	},

	/** 面板渲染缓存的键（生成总结后要按它失效缓存，否则面板还是旧内容） */
	summaryCacheKey(item) {
		return item.id + "|" + (item.dateModified || "");
	},

	/**
	 * 渲染「AI 总结」那一行的按钮与进度。
	 *
	 * 状态机很简单但每个状态都要能看见（这是唯一会花用户额度的地方，
	 * 不能让用户猜"点了没反应"还是"正在跑"）：
	 *   空闲       → 「生成 AI 总结」/「重新生成 AI 总结」
	 *   运行中     → 按钮变灰 + 「已提交给 cbc，已 N 秒…」（每 5 秒刷新）
	 *   上次结果   → 保留一行结果/失败原因（切换条目就没了，够用）
	 */
	renderSummaryActions(body, doc, item, paper) {
		const bar = body.querySelector(".zian-ai-bar");
		if (!bar) {
			return;
		}
		const clearKids = () => {
			while (bar.firstChild) {
				bar.removeChild(bar.firstChild);
			}
			bar.textContent = "";
		};
		clearKids();
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			return;
		}
		if (!this.agent) {
			bar.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.6;",
				"AI 通道未加载（zian-agent.js），无法生成总结"));
			return;
		}
		const running = this._aiRunning && this._aiRunning.itemKey === itemKey;
		const has = !!(paper && paper.summary);
		const btn = this.el(doc, "span",
			"cursor:pointer;text-decoration:underline;font-size:12px;"
			+ (running ? "opacity:0.45;pointer-events:none;" : ""),
			running ? "生成中…" : (has ? "重新生成 AI 总结" : "生成 AI 总结"));
		const status = this.el(doc, "span", "margin-left:8px;font-size:11px;opacity:0.75;");
		if (running) {
			status.textContent = this._aiRunning.statusText || "已提交给 cbc…";
		}
		else if (this._aiLastResult && this._aiLastResult.itemKey === itemKey) {
			status.textContent = this._aiLastResult.text;
			status.style.color = this._aiLastResult.ok ? "inherit" : "#c60";
		}
		else if (paper && paper.summaryAt) {
			status.textContent = "上次生成：" + String(paper.summaryAt).replace("T", " ").slice(0, 19);
		}
		else {
			status.textContent = "（走你自己的 cbc 额度，一次约 2~4 分钟）";
		}
		btn.addEventListener("click", () => {
			this.generateSummary(item);
		});
		bar.appendChild(btn);
		bar.appendChild(status);
	},

	/** 面板上重新画一次「AI 总结」那行（运行中的进度刷新用，不整块重渲染） */
	refreshAiBar(item) {
		try {
			const body = this.container;
			if (!body) {
				return;
			}
			const paper = (this._lastPaperFor && this._lastPaperFor.itemID === item.id)
				? this._lastPaperFor.paper : null;
			this.renderSummaryActions(body, body.ownerDocument, item, paper);
		}
		catch (e) {
			this.d("refreshAiBar 失败: " + e);
		}
	},

	/**
	 * 给当前论文生成 AI 总结与结构化抽取（**用户的 cbc 通道，不花 API 钱**）。
	 *
	 * 不阻塞界面：cbc 在子进程里跑，进度靠每 5 秒刷新的一行状态文字；
	 * 跑完写自有库 → 失效面板缓存 → 重画（重画会顺带更新子笔记）。
	 */
	async generateSummary(item) {
		if (!this.agent) {
			this.alert(Zotero.getMainWindow(), "AI 通道未加载（zian-agent.js）。");
			return { ok: false, error: "no-agent" };
		}
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			return { ok: false, error: "no-item-key" };
		}
		if (this._aiRunning) {
			// 并发点两次会起两个进程（白花额度），直接拒绝
			this.d("已有总结任务在运行（" + this._aiRunning.itemKey + "），忽略本次点击");
			return { ok: false, error: "busy" };
		}
		if (!this.storeReady()) {
			this.alert(Zotero.getMainWindow(), "插件自有库不可用，生成的结果无处可存。");
			return { ok: false, error: "no-store" };
		}
		this._aiRunning = { itemKey: itemKey, statusText: "已提交给 cbc…" };
		this._aiLastResult = null;
		this.refreshAiBar(item);
		const onProgress = (s) => {
			if (this._aiRunning) {
				this._aiRunning.statusText = s;
				this.refreshAiBar(item);
			}
		};
		let res = null;
		try {
			const found = await this.findPaper(item);
			res = await this.agent.summarizePaper(this, item, {
				paper: found && found.paper,
				onProgress: onProgress,
			});
		}
		catch (e) {
			res = { ok: false, error: String((e && e.message) ? e.message : e) };
		}
		finally {
			this._aiRunning = null;
		}

		if (!res || !res.ok) {
			const msg = (res && res.error) || "未知错误";
			this._aiLastResult = { itemKey: itemKey, ok: false, text: "失败：" + msg };
			this.d("生成总结失败 " + itemKey + "：" + msg);
			this.flushDiag();
			this.refreshAiBar(item);
			return res || { ok: false, error: msg };
		}

		const srcLabel = {
			full_text: "PDF 全文",
			full_text_cache: "全文缓存",
			abstract: "摘要",
		}[res.source] || res.source;
		this._aiLastResult = {
			itemKey: itemKey,
			ok: true,
			text: "已完成（" + res.secs + " 秒，素材：" + srcLabel
				+ (res.extract ? "，抽取 " + res.extract.metadata.length + " 条" : "，无抽取")
				+ (res.problems && res.problems.length ? "；提示：" + res.problems[0] : "")
				+ "）",
		};
		this.flushDiag();

		// 面板缓存必须失效：总结变了但条目的 dateModified 没变，不清缓存会继续显示旧内容
		try {
			this._cache.delete(this.summaryCacheKey(item));
		}
		catch (e) {}
		const last = this._lastRender;
		if (last && last.item && last.item.id === item.id) {
			await this.renderContent(last);
		}
		else {
			this.refreshAiBar(item);
		}
		return res;
	},

	/* ------------------------------------------------------------------ 笔记同步 */

	NOTE_MARKER: "zian-note-v2",
	NOTE_MARKER_PREFIX: "zian-note-v",

	escapeHTML(s) {
		return String(s == null ? "" : s)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;");
	},

	/**
	 * 数学渲染结果的最终转义：**只转义文字，保留我们自己生成的标签**。
	 *
	 * 为什么不直接 escapeHTML：`mathInline` / `mathLoose` 的输出里混着两种东西——
	 * 「来自公式的文本」和「我们生成的标记」。直接 escapeHTML 会把后者也转义，笔记里就显示成乱码。
	 * 做法：把标记抠成占位符 → 转义剩下的一切 → 再还原标记。
	 *
	 * 白名单必须覆盖 `mdToHTML` / `inlineMD` 生成的全部标签（h1-h6 / p / ul / ol / li /
	 * strong / em / code / pre / blockquote / br / hr / a），否则 markdown 结构会被一起转义
	 * —— 实测踩过：漏了 h3/p/ul/li，笔记里直接显示 `&lt;h3&gt;方法&lt;/h3&gt;`。
	 * 白名单是**闭合**的：只有这些标签能通过，其余一律转义，所以不会引入注入面。
	 */
	ESCAPE_MATH_TAGS: "h1|h2|h3|h4|h5|h6|p|ul|ol|li|strong|em|code|pre|blockquote|br|hr|a|sup|sub|span",

	escapeMathHTML(s) {
		const tags = [];
		const re = new RegExp("</?(?:" + this.ESCAPE_MATH_TAGS + ")(?:\\s[^<>]*)?>|&frasl;", "g");
		let t = String(s == null ? "" : s).replace(re, (m) => {
			tags.push(m);
			return "@@ZIANTAG" + (tags.length - 1) + "@@";
		});
		t = this.escapeHTML(t);
		return t.replace(/@@ZIANTAG(\d+)@@/g, (m, i) => {
			const raw = tags[Number(i)];
			return raw === undefined ? m : raw;
		});
	},

	/**
	 * HTML 实体还原（`escapeHTML` 的逆操作）。
	 *
	 * 为什么必须有：`renderMath` 是在**已转义过的 HTML** 上工作的，所以从里面取出来的
	 * LaTeX 已经被转义（`>` → `&gt;`、`&` → `&amp;`）。而 **KaTeX 需要原始字符**——
	 * 实测（note_probe.js）：`$\alpha > \beta$` 会被输出成 `<span class="math">$\alpha &gt; \beta$</span>`，
	 * KaTeX 拿到 `&gt;` 会**静默失败**（不报错、不渲染）。
	 * 数学里 `>` `<` `&` 极常见（不等式、`\&`、`\text{a & b}`），所以这不是边角情况。
	 * 注意替换顺序：`&amp;` 必须最后处理，否则 `&amp;gt;` 会被二次还原成 `>`。
	 */
	unescapeHTML(s) {
		return String(s == null ? "" : s)
			.replace(/&lt;/g, "<")
			.replace(/&gt;/g, ">")
			.replace(/&quot;/g, '"')
			.replace(/&#39;/g, "'")
			.replace(/&nbsp;/g, " ")
			.replace(/&amp;/g, "&");
	},

	/**
	 * 行内 Markdown：先转义再补标签，避免注入。
	 *
	 * 反引号（`` `code` ``）必须先处理：ZIAN 的八点总结里大量用反引号标模型名/数据集名
	 * （如 `` `EleutherAI/gpt-j-6B` ``）。旧版这里只做 **bold** / *italic*，
	 * 反引号原样留在笔记里很难看，且里面的下划线会被后面的 * 规则误伤
	 * （`gpt_j_6B` 这种名字会变成斜体）。
	 */
	inlineMD(s) {
		return this.escapeHTML(s)
			.replace(/`([^`]+)`/g, "<code>$1</code>")
			.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
			.replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
	},

	/**
	 * 把 ZIAN 的总结文本（含 ## / ** 等 Markdown 痕迹）转成笔记可用的 HTML。
	 *
	 * ## 为什么要按缩进分层（这段是修一个真实 bug 后重写的）
	 *
	 * 旧实现是一行行 `raw.trim()` 处理，三个问题叠在一起，让笔记出现"一堆 -"、层级全丢：
	 *   1. **`trim()` 把缩进吃掉了** → `  - 子项` 与 `- 父项` 长得一样，全变成同级 `<li>`；
	 *   2. **正则只有 `[-*+]`，不认编号** → `  1. 有效移除…` 匹配不上，降级成 `<p>1. …</p>`；
	 *   3. **没有"续行"概念** → 一个列表项里的第二行会变成独立的新项。
	 *
	 * ## 为什么是"先建树、再递归渲染"而不是流式吐标签
	 *
	 * 我先按"边扫边吐 `<ul>/<li>`"改了五版**都不对**，逐个原因：
	 *   1. `stack[-1]` 是 undefined → 和 type 比较永不相等 → 无限循环把堆撑爆
	 *   2. 同级收尾时 `</li>` 多发一层
	 *   3. 无条件的"容器不存在就开" → 每个同级项都重开 `<ul>`，产出 `<ul>…</ul><ul>…</ul>`
	 *   4. 发完 `<li>x</li>` 就立刻闭合 → 下钻时子列表跑到父项**外面**
	 *
	 * 根因是流式写法要同时维护"深度 / 列表类型 / 哪个 `<li>` 还开着"三件状态。
	 * 改成先按缩进建树、再递归渲染，**嵌套关系由数据结构保证**，开闭时序问题就不存在了。
	 * 算法先在 `.probe-omni/repl-list-algo.js` 里用 5 个用例（含三层嵌套）推演通过才回填。
	 */
	mdToHTML(text, maxChars) {
		let t = String(text == null ? "" : text);
		if (maxChars && t.length > maxChars) {
			t = t.slice(0, maxChars) + "\n…（已截断，完整内容见 ZIAN）";
		}
		// 缩进宽度：2 空格算一级（ZIAN 的总结实际就是 2 空格缩进）
		const IND = 2;
		const depthOf = (s) => {
			let n = 0;
			for (const ch of s) {
				if (ch === " ") {
					n += 1;
				}
				else if (ch === "\t") {
					n += IND;
				}
				else {
					break;
				}
			}
			return Math.floor(n / IND);
		};
		const itemRe = /^\s*(?:([-*+])\s+(.*)|\d+[.)]\s+(.*))\s*$/;

		// 第一遍：把正文切成"块"（列表块 与 其它块，按出现顺序）
		const blocks = [];
		let curList = null;
		let lastItem = null;   // 用于把续行并进同一个列表项
		const flushList = () => {
			if (curList && curList.length) {
				blocks.push({ kind: "list", items: curList });
			}
			curList = null;
			lastItem = null;
		};

		// 块级公式可能跨多行：ZIAN 的总结里就是
		//     \[
		//     A_{\pi_{\mathrm{old}}}(q,o)=\frac{r-p}{\sqrt{p(1-p)}},
		//     \]
		// 旧实现只认"整行就是 $$ 或 \[ "，跨行的公式会被**逐行拆成多个 <p>**，
		// 公式彻底报废（实测库里 2503.06639 这种以公式为主的理论论文受害最重）。
		const startsBlockMath = (s) => /^(\$\$|\\\[)/.test(s);
		const closesBlockMath = (s) => /\\\]\s*$|\$\$\s*$/.test(s) && s.length >= 4;
		let inMath = false;
		let mathBuf = [];

		for (const raw of t.split(/\r?\n/)) {
			const line = raw.replace(/\s+$/, "");
			if (inMath) {
				// 累积到出现收尾符为止，整体作为一个公式块送进 renderMath
				mathBuf.push(line);
				if (/\\\]|\$\$\s*$/.test(line)) {
					inMath = false;
					blocks.push({
						kind: "raw",
						html: this.escapeHTML(mathBuf.join("\n")),
					});
					mathBuf = [];
				}
				continue;
			}
			if (!line.trim()) {
				continue;   // 空行只作分隔，不输出
			}
			if (startsBlockMath(line.trim())) {
				flushList();
				mathBuf = [line.trim()];
				// 收尾符不在同一行 → 进入累积模式
				if (!/\\\]|\$\$\s*$/.test(line.trim()) || line.trim().length < 4) {
					inMath = true;
				}
				else {
					blocks.push({ kind: "raw", html: this.escapeHTML(line.trim()) });
					mathBuf = [];
				}
				continue;
			}
			const m = itemRe.exec(line);
			if (m) {
				// 这一行本身是列表项 → 直接收进当前列表（不再走"续行"分支）。
				// ⚠️ 早先把"缩进更深"一律当续行，结果父项后面的子列表项
				// （`  - Checkpoint`）被并进父项文本，整个子列表消失（踩过）
				if (!curList) {
					curList = [];
				}
				const it = {
					depth: depthOf(line),
					type: m[1] ? "ul" : "ol",
					text: (m[2] != null ? m[2] : m[3]) || "",
				};
				curList.push(it);
				lastItem = it;
				continue;
			}
			// 不是列表项、但缩进比当前项更深 → 这是"续行"，并进同一项
			if (lastItem && depthOf(line) > lastItem.depth) {
				lastItem.text += "\n" + line.trim();
				continue;
			}
			// 列表后面紧跟的非列表行：**必须缩进更深**才算续行。
			// ⚠️ 不能无条件吞——无缩进的标题/段落会被并进上一个列表项（踩过）。
			// 真实数据里列表项的续行都是缩进的（如 `  第一步先做 A；`）。
			if (lastItem && curList && curList.length && depthOf(line) > lastItem.depth) {
				lastItem.text += "\n" + line.trim();
				continue;
			}
			flushList();
			const h = /^(#{1,6})\s+(.*)$/.exec(line.trim());
			if (h) {
				const lv = Math.min(h[1].length + 1, 6);
				blocks.push({ kind: "raw",
					html: "<h" + lv + ">" + this.inlineMD(h[2]) + "</h" + lv + ">" });
				continue;
			}
			if (/^>\s?/.test(line.trim())) {
				blocks.push({ kind: "raw",
					html: "<blockquote>" + this.inlineMD(line.trim().replace(/^>\s?/, ""))
						+ "</blockquote>" });
				continue;
			}
			blocks.push({ kind: "raw", html: "<p>" + this.inlineMD(line.trim()) + "</p>" });
		}
		flushList();

		// 第二遍：列表块走树渲染，其它块原样拼
		const out = [];
		for (const b of blocks) {
			out.push(b.kind === "raw" ? b.html : this.__renderListTree(this.__buildListTree(b.items)));
		}
		return out.join("");
	},

	/** 按缩进深度把列表项建成树：同深度成兄弟，更深的是上一个项的子女 */
	__buildListTree(items) {
		const roots = [];
		const chain = [];   // chain[i] = 当前深度 i 上的节点
		for (const it of items) {
			const node = { text: it.text, type: it.type, children: [] };
			const parent = it.depth > 0 ? chain[it.depth - 1] : null;
			if (parent) {
				parent.children.push(node);
			}
			else {
				// depth===0，或缩进跳级且找不到父项：当顶层处理，别丢内容
				roots.push(node);
			}
			chain[it.depth] = node;
			chain.length = it.depth + 1;
		}
		return roots;
	},

	/** 递归渲染列表树；同一个父节点下连续同类型的项归进一个容器 */
	__renderListTree(nodes) {
		let html = "";
		let i = 0;
		while (i < nodes.length) {
			const t = nodes[i].type;
			html += "<" + t + ">";
			while (i < nodes.length && nodes[i].type === t) {
				const n = nodes[i];
				// 项内换行保留为 <br/>，否则 HTML 会把换行折叠成空格
				const body = this.inlineMD(n.text).replace(/\n+/g, "<br/>");
				html += "<li>" + body
					+ (n.children.length ? this.__renderListTree(n.children) : "")
					+ "</li>";
				i += 1;
			}
			html += "</" + t + ">";
		}
		return html;
	},

	/**
	 * 数学公式：Zotero 的笔记编辑器不支持 MathJax / KaTeX，也没有 MathML 节点，
	 * 真正排版出来的公式做不到。退而求其次——把 LaTeX 转成可读的排版：
	 * 上下标、分数、根号、希腊字母与常用运算符，剩下的反斜杠命令去掉斜杠保留名字。
	 */
	SYMBOLS: {
		"\\times": "×", "\\cdot": "·", "\\leq": "≤", "\\le": "≤", "\\geq": "≥", "\\ge": "≥",
		"\\neq": "≠", "\\ne": "≠", "\\approx": "≈", "\\sim": "∼", "\\equiv": "≡", "\\propto": "∝",
		"\\in": "∈", "\\notin": "∉", "\\subset": "⊂", "\\subseteq": "⊆", "\\cup": "∪", "\\cap": "∩",
		"\\rightarrow": "→", "\\to": "→", "\\Rightarrow": "⇒", "\\leftarrow": "←", "\\mapsto": "↦",
		"\\forall": "∀", "\\exists": "∃", "\\infty": "∞", "\\sum": "∑", "\\prod": "∏",
		"\\int": "∫", "\\partial": "∂", "\\nabla": "∇", "\\pm": "±", "\\mp": "∓",
		"\\ll": "≪", "\\gg": "≫", "\\star": "⋆", "\\circ": "∘", "\\otimes": "⊗", "\\oplus": "⊕",
		"\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\epsilon": "ε", "\\varepsilon": "ε",
		"\\zeta": "ζ", "\\eta": "η", "\\theta": "θ", "\\iota": "ι", "\\kappa": "κ", "\\lambda": "λ",
		"\\mu": "μ", "\\nu": "ν", "\\xi": "ξ", "\\pi": "π", "\\rho": "ρ", "\\sigma": "σ", "\\tau": "τ",
		"\\upsilon": "υ", "\\phi": "ϕ", "\\varphi": "φ", "\\chi": "χ", "\\psi": "ψ", "\\omega": "ω",
		"\\Gamma": "Γ", "\\Delta": "Δ", "\\Theta": "Θ", "\\Lambda": "Λ", "\\Xi": "Ξ", "\\Pi": "Π",
		"\\Sigma": "Σ", "\\Phi": "Φ", "\\Psi": "Ψ", "\\Omega": "Ω",
		"\\ell": "ℓ", "\\hbar": "ℏ", "\\ldots": "…", "\\dots": "…", "\\prime": "′",
	},

	/** 单条公式内部：分数 / 根号 / 上下标 / 符号表 / 清理 */
	/**
	 * 数学公式的「纯文本 → HTML」渲染（仅用于 mathMode=text 的回退模式）。
	 *
	 * **契约（很重要，之前这里踩过坑）**：
	 *   - 入参是**未转义的纯文本**（由 renderMath 在调用前 unescapeHTML）
	 *   - 返回值是**可直接放进笔记的 HTML 片段**（含 `<sup>` / `<sub>` / `&frasl;` 等）
	 *   - 内部对「文本内容」用 escapeHTML，对「我自己生成的标签」绝不再转义
	 *
	 * 为什么要把契约写死：同一个函数在 native 模式下处理的是**已转义**的 HTML，
	 * 两种输入形态混用导致过两次 bug ——（1）`\alpha > \beta` 的 `&gt;` 被当字面量、
	 * （2）在 text 模式末尾又 escapeHTML 一次，把 `<sup>` 转义成 `&lt;sup&gt;`。
	 * 所以现在统一：**调用方负责 unescape，本函数只输出 HTML、不探测输入是否已转义。**
	 */
	mathInline(src, depth) {
		let s = String(src == null ? "" : src);
		if (depth > 3) {
			return this.escapeHTML(s);
		}

		// \text{...} \mathrm{...} 等：内容要**先保护起来**，否则后面的 escapeHTML 会把它转义，
		// 但里面的 LaTeX（如 \alpha）又需要保留给后面的处理——所以先抠成占位符。
		const texts = [];
		s = s.replace(/\\(?:text|mathrm|operatorname|mathbf|mathit|mbox)\s*\{([^{}]*)\}/g,
			(m, a) => {
				texts.push(a);
				return "@@ZIANTEXT" + (texts.length - 1) + "@@";
			});
		s = s.replace(/\\mathbb\s*\{([^{}]*)\}/g, (m, a) => this.doubleStruck(a));
		s = s.replace(/\\mathcal\s*\{([^{}]*)\}/g, (m, a) => a);

		// \frac{a}{b}
		s = s.replace(/\\(?:frac|dfrac|tfrac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, (m, a, b) =>
			"<sup>" + this.mathInline(a, depth + 1) + "</sup>&frasl;<sub>" + this.mathInline(b, depth + 1) + "</sub>");

		// \sqrt{a}
		s = s.replace(/\\sqrt\s*\{([^{}]*)\}/g, (m, a) => "√(" + this.mathInline(a, depth + 1) + ")");

		// 上下标：先花括号形式，再单字符形式
		s = s.replace(/\^\s*\{([^{}]*)\}/g, (m, a) => "<sup>" + this.mathInline(a, depth + 1) + "</sup>");
		s = s.replace(/_\s*\{([^{}]*)\}/g, (m, a) => "<sub>" + this.mathInline(a, depth + 1) + "</sub>");
		s = s.replace(/\^\s*([A-Za-z0-9])/g, "<sup>$1</sup>");
		s = s.replace(/_\s*([A-Za-z0-9])/g, "<sub>$1</sub>");

		// 符号表（先长后短，避免 \le 吃掉 \leq）
		const keys = Object.keys(this.SYMBOLS).sort((a, b) => b.length - a.length);
		for (const k of keys) {
			if (s.indexOf(k) >= 0) {
				s = s.split(k).join(this.SYMBOLS[k]);
			}
		}

		// 排版控制词与分隔符
		s = s.replace(/\\(?:left|right|displaystyle|textstyle|limits|nolimits)(?![A-Za-z])/g, "");
		s = s.replace(/\\(?:,|;|!|:|quad|qquad|\s)\s*/g, " ");
		s = s.replace(/\\\\/g, " ");
		s = s.replace(/[{}]/g, "");
		// 兜底：没认出来的命令去掉反斜杠，保留名字，不留噪音
		s = s.replace(/\\([A-Za-z]+)/g, "$1");
		s = s.replace(/\s{2,}/g, " ").trim();

		// 现在 s 里既有"待显示的文本"又有"我生成的标签"。分两步：
		//   1) 先把标签抠出来暂存（否则会被转义）
		//   2) 对剩余文本做转义
		//   3) 还原标签与 \text 内容
		const tags = [];
		s = s.replace(/<\/?(?:sup|sub)>|&frasl;/g, (m) => {
			tags.push(m);
			return "@@ZIANTAG" + (tags.length - 1) + "@@";
		});
		s = this.escapeHTML(s);
		// \text{...} 的内容：其中已识别的 LaTeX 命令已在上面被替换成符号，这里只做转义
		s = s.replace(/@@ZIANTEXT(\d+)@@/g, (m, i) => {
			const raw = texts[Number(i)];
			return raw === undefined ? m : this.escapeHTML(raw);
		});
		s = s.replace(/@@ZIANTAG(\d+)@@/g, (m, i) => {
			const raw = tags[Number(i)];
			return raw === undefined ? m : raw;
		});
		return s;
	},

	doubleStruck(a) {
		const map = { R: "ℝ", N: "ℕ", Z: "ℤ", Q: "ℚ", C: "ℂ", E: "𝔼", P: "ℙ", H: "ℍ" };
		return map[a] || a;
	},

	/**
	 * 在已经转义过的 HTML 上处理 LaTeX。
	 *
	 * Zotero 10.0.3 的笔记编辑器**内置 KaTeX**（`F:\Zotero\app\omni.ja` 里
	 * `resource/note-editor/` 带一整套 KaTeX 字体），schema 里有两个数学节点：
	 *   - `math_inline`  parseDOM tag = `span.math`，内容两端的 $ 会被剥掉
	 *   - `math_display` parseDOM tag = `pre.math`，内容两端的 $$ 会被剥掉
	 * nodeView 用 `katexOptions:{displayMode:false/true}` 渲染。
	 * 所以只要输出 `<span class="math">$…$</span>` / `<pre class="math">$$…$$</pre>`，
	 * 就是**真正的公式渲染**，不需要改 Zotero 源码。
	 *
	 * 做法：先把带定界符的公式整段取出暂存（保留 LaTeX 原文），对剩下的裸 LaTeX
	 * 做保守收敛，最后把暂存的内容套成 KaTeX 节点。
	 */
	renderMath(html) {
		if (!html) {
			return html;
		}
		let s = String(html);

		if (this.pref("mathMode", "native") === "text") {
			// 回退：不做成 KaTeX 节点，只转成上下标与 Unicode 符号。
			//
			// 统一契约：**先 unescape 成纯文本**，全程按纯文本处理，各替换函数输出 HTML 片段，
			// **最后只转义一次**。这样 `<sup>` / `<sub>` / `&frasl;` 不会被转义成 `&lt;sup&gt;`。
			// （这里曾经在末尾多转义一次，把生成的标签全毁了 —— 见 note_probe.js 的回归断言。）
			s = this.unescapeHTML(String(s));
			s = s.replace(/\\\[([\s\S]+?)\\\]/g, (m, a) => this.mathInline(a, 0));
			s = s.replace(/\$\$([\s\S]+?)\$\$/g, (m, a) => this.mathInline(a, 0));
			s = s.replace(/\\\(([\s\S]+?)\\\)/g, (m, a) => this.mathInline(a, 0));
			s = s.replace(/\$([^\s$][\s\S]{0,200}?[^\s$])\$/g, (m, a) =>
				(this.isMathLike(a) ? this.mathInline(a, 0) : this.escapeHTML(a)));
			s = this.mathLoose(s);
			return this.escapeMathHTML(s);
		}

		const keep = [];
		const stash = (latex, block) => {
			// 关键：KaTeX 要的是**原始** LaTeX，而这里的 latex 来自已转义的 HTML。
			// 不还原的话，`\alpha > \beta` 会以 `\alpha &gt; \beta` 进入 KaTeX 并静默失败。
			keep.push({ latex: this.unescapeHTML(String(latex)).trim(), block: !!block });
			return "@@ZIANMATH" + (keep.length - 1) + "@@";
		};

		s = s.replace(/\\\[([\s\S]+?)\\\]/g, (m, a) => stash(a, true));
		s = s.replace(/\$\$([\s\S]{1,400}?)\$\$/g, (m, a) => stash(a, true));
		s = s.replace(/\\\(([\s\S]+?)\\\)/g, (m, a) => stash(a, false));
		s = s.replace(/\$([^\s$][\s\S]{0,200}?[^\s$])\$/g, (m, a) => (this.isMathLike(a) ? stash(a, false) : m));

		// 没有定界符的裸 LaTeX 仍然收敛一下，免得满屏反斜杠
		s = this.mathLoose(s);

		s = s.replace(/@@ZIANMATH(\d+)@@/g, (m, i) => {
			const k = keep[Number(i)];
			if (!k || !k.latex) {
				return m;
			}
			return k.block
				? '<pre class="math">$$' + k.latex + '$$</pre>'
				: '<span class="math">$' + k.latex + '$</span>';
		});

		// pre.math 是块级节点，不能待在 <p> 里：把段落切开
		s = s.replace(/<p>([\s\S]*?)<pre class="math">([\s\S]*?)<\/pre>([\s\S]*?)<\/p>/g, (m, a, b, c) => {
			let out = "";
			if (a.trim()) {
				out += "<p>" + a + "</p>";
			}
			out += '<pre class="math">' + b + "</pre>";
			if (c.trim()) {
				out += "<p>" + c + "</p>";
			}
			return out;
		});
		return s;
	},

	/** 判断一段文本是否像 LaTeX（用于区分 $5 元 与 $x^2$） */
	isMathLike(a) {
		return /[\\^_{}]|frac|sqrt|sum|prod|int|alpha|beta|gamma|delta|theta|lambda|sigma|phi|pi|mu|tau|leq|geq|times|cdot/.test(a);
	},

	/**
	 * 裸 LaTeX 的保守处理：只动花括号形式的上下标与明确的命令，
	 * 不碰 x_y 这种普通下划线，也不动 Windows 路径里的反斜杠。
	 *
	 * **契约**：入参是**未转义的纯文本**，返回值是**HTML 片段**。
	 * 调用方（renderMath）保证先 unescapeHTML；生成标签后由调用方负责最终转义。
	 */
	mathLoose(s) {
		let t = String(s == null ? "" : s);
		t = t.replace(/\\(?:frac|dfrac|tfrac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g,
			(m, a, b) => "<sup>" + a + "</sup>&frasl;<sub>" + b + "</sub>");
		t = t.replace(/\\sqrt\s*\{([^{}]*)\}/g, (m, a) => "√(" + a + ")");
		t = t.replace(/\\(?:text|mathrm|operatorname|mathbf|mathit|mbox)\s*\{([^{}]*)\}/g, "$1");
		t = t.replace(/\\mathbb\s*\{([^{}]*)\}/g, (m, a) => this.doubleStruck(a));
		t = t.replace(/\\(?:mathcal|hat|bar|tilde|vec|dot)\s*\{([^{}]*)\}/g, "$1");

		const keys = Object.keys(this.SYMBOLS).sort((a, b) => b.length - a.length);
		for (const k of keys) {
			if (t.indexOf(k) >= 0) {
				t = t.split(k).join(this.SYMBOLS[k]);
			}
		}

		t = t.replace(/\^\s*\{([^{}]*)\}/g, "<sup>$1</sup>");
		t = t.replace(/_\s*\{([^{}]*)\}/g, "<sub>$1</sub>");

		const words = ["log", "exp", "min", "max", "arg", "sin", "cos", "tan", "lim", "sup", "inf",
			"det", "dim", "ker", "Pr", "KL", "softmax", "sigmoid", "relu"];
		for (const w of words) {
			t = t.split("\\" + w).join(w);
		}

		t = t.replace(/\\\|/g, "‖");
		t = t.replace(/\\(?:left|right|displaystyle|textstyle|limits|nolimits)(?![A-Za-z])/g, "");
		t = t.replace(/\\(?:,|;|!|:|quad|qquad)\s*/g, " ");
		t = t.replace(/\\\\/g, " ");
		return t;
	},

	/** 生成笔记 HTML。返回 null 表示这篇没有可写内容（未命中 ZIAN 且没有外部总结）。 */
	buildNoteHTML(item, data, cards) {
		const paper = data && data.found && data.found.paper;
		const ext = data && data.external;
		if (!paper && !ext) {
			return null;
		}
		if (paper && !paper.summary && !paper.abstract && !ext) {
			return null;
		}

		const maxChars = parseInt(this.pref("noteMaxChars", 20000), 10) || 20000;
		const sep = this.pref("themePathSeparator", ".");
		const meta = [];
		if (ext && ext.arxiv_id) {
			meta.push("arXiv:" + this.escapeHTML(ext.arxiv_id));
		}
		else if (paper && paper.id) {
			meta.push("arXiv:" + this.escapeHTML(paper.id));
		}
		// 论文信息一律用 ZIAN 的字段
		if (paper && paper.year) {
			meta.push(String(paper.year));
		}
		if (paper && paper.venue) {
			meta.push(this.escapeHTML(paper.venue));
		}
		if (paper && paper.citationCount) {
			meta.push("引用：" + paper.citationCount);
		}
		if (paper && paper.influentialCount) {
			meta.push("高影响力引用：" + paper.influentialCount);
		}
		if (data && data.found && data.found.via) {
			meta.push("ZIAN 匹配：" + this.escapeHTML(data.found.via));
		}

		// 主题以 Zotero 文件夹路径为准（A/B/C → A.B.C）
		const paths = (data && data.folders) || [];
		const zianThemes = paper && paper.theme
			? String(paper.theme).split("|").map((x) => x.trim()).filter(Boolean)
			: [];

		let h = "<!-- " + this.NOTE_MARKER + " -->";

		// ── 版面：用表格 + 内联颜色做视觉分层 ──
		//
		// 依据（实测库里 1002 条非插件笔记反推，见 .probe-omni/probe_note_styles.py）：
		//   · Zotero 笔记**支持** table/tr/td/span/u/img/code/ol 与内联 color/background-color/text-align
		//   · **自定义 class 不可依赖**（Zotero 只保留 zotero-note/znv1/math）→ 样式必须内联
		//   · 改之前插件笔记用了 0 个 table、0 个内联样式，所以看起来很"素"
		// 用户已看过新旧对比样例（note-style-preview.html）并认可这个方向。
		const ACCENT = "rgb(183, 36, 21)";   // 与 Zotero 用户自己笔记同色系
		const MUTED = "rgb(120, 120, 120)";
		const title = (ext && ext.title) || (paper && paper.title);
		const authors = this.authorLine(paper, 5);
		h += '<h1 style="margin:0 0 2px 0"><span style="color:' + ACCENT
			+ '">ZIAN-Papers · 论文总结</span></h1>';
		// 元信息用两列表格：比一串 " · " 更好扫读
		if (meta.length) {
			h += '<table style="border-collapse:collapse;margin:4px 0 8px 0"><tbody>';
			h += '<tr><td style="padding:1px 10px 1px 0;color:' + MUTED
				+ ';white-space:nowrap"><strong>标注</strong></td>'
				+ '<td style="padding:1px 0">' + meta.join(" · ") + "</td></tr>";
			if (title) {
				h += '<tr><td style="padding:1px 10px 1px 0;color:' + MUTED
					+ ';white-space:nowrap"><strong>标题</strong></td>'
					+ '<td style="padding:1px 0"><strong>'
					+ this.escapeHTML(title) + "</strong></td></tr>";
			}
			if (authors) {
				h += '<tr><td style="padding:1px 10px 1px 0;color:' + MUTED
					+ ';white-space:nowrap"><strong>作者</strong></td>'
					+ '<td style="padding:1px 0">' + this.escapeHTML(authors) + "</td></tr>";
			}
			if (paths.length) {
				h += '<tr><td style="padding:1px 10px 1px 0;color:' + MUTED
					+ ';white-space:nowrap"><strong>主题</strong></td>'
					+ '<td style="padding:1px 0">'
					+ this.escapeHTML(paths.map((p) => p.name).join(" ； ")) + "</td></tr>";
			}
			if (zianThemes.length) {
				h += '<tr><td style="padding:1px 10px 1px 0;color:' + MUTED
					+ ';white-space:nowrap"><strong>标签</strong></td>'
					+ '<td style="padding:1px 0">'
					+ this.escapeHTML(zianThemes.join("、")) + "</td></tr>";
			}
			h += "</tbody></table>";
		}
		else {
			if (title) {
				h += "<p><strong>" + this.escapeHTML(title) + "</strong></p>";
			}
			if (authors) {
				h += "<p>" + this.escapeHTML(authors) + "</p>";
			}
		}
		if (paper && paper.coreQuestion) {
			h += '<p style="margin:2px 0 8px 0"><strong>核心问题：</strong>'
				+ this.escapeHTML(paper.coreQuestion) + "</p>";
		}


		// 1) WorkBuddy 的外部总结（读 PDF 得到的），优先级最高
		if (ext) {
			h += "<h2>WorkBuddy 总结</h2>";
			h += ext.html
				? this.renderMath(ext.html)
				: this.renderMath(this.mdToHTML(ext.text || "", maxChars));
			if (ext.source_file) {
				h += "<p>来源文件：" + this.escapeHTML(ext.source_file) + "</p>";
			}
			if (ext.generated_at) {
				h += "<p>生成时间：" + this.escapeHTML(ext.generated_at) + "</p>";
			}
		}

		// 2) ZIAN 库里已有的 AI 总结
		if (paper && (paper.summary || paper.abstract)) {
			if (paper.summary) {
				h += "<h2>ZIAN AI 总结</h2>" + this.renderMath(this.mdToHTML(paper.summary, maxChars));
			}
			else {
				h += "<h2>摘要（ZIAN 暂无 AI 总结）</h2>" + this.renderMath(this.mdToHTML(paper.abstract, maxChars));
			}
		}

		// 注：原来这里会输出一整段「主题详情」（每个主题的名称/分组/论文数/关键词/主题分析）。
		// 已移除，原因：
		//   1. 主题现在就是"文件夹路径"，笔记开头已经写了「主题（文件夹路径）」与「ZIAN 主题标签」，重复
		//   2. 它会被自动写进每篇论文的笔记，用户每次打开都看到一大段与本人无关的统计
		//   3. 主题层面的趋势/统计属于"主题视图"的内容，应该在面板上按主题看，而不是塞进每篇论文的笔记
		// 若将来需要主题分析，做成面板上的独立展示区（见 ARCHITECTURE.md 的 Phase 4）。

		// 3) 结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集）
		//    路线图里明确要求"在下面展示"这些结构化统计。放在 AI 总结之后，
		//    因为它是更好检索的实体名清单（模型名/数据集名），适合放在末尾速查。
		if (paper && this.statsHasAny(paper.stats)) {
			h += "<h2>结构化统计</h2>";
			for (const kind of STAT_KINDS) {
				const items = (paper.stats.byKind[kind.type] || []);
				if (!items.length) {
					continue;
				}
				h += "<p><strong>" + kind.label + "</strong>：" + this.escapeHTML(items.join("、")) + "</p>";
			}
			const src = [];
			if (paper.stats.source) {
				src.push(paper.stats.source.indexOf("full_text") === 0 ? "基于全文抽取" : "基于标题+摘要抽取");
			}
			if (paper.stats.model) {
				src.push(paper.stats.model);
			}
			if (src.length) {
				h += "<p><em>来源：" + this.escapeHTML(src.join(" · ")) + "</em></p>";
			}
		}

		h += "<hr/><p><em>由 ZIAN-Papers 插件写入。论文的字段与主题以 ZIAN 库为准；"
			+ "在 Zotero 里拖动论文换文件夹即改变它的主题，插件会自动写回（只增改、不删除论文）。</em></p>";
		// ⚠️ 必须包在 div[data-schema-version] 里：
		// zotero/note-editor 的 schema README 规定这个容器必须保留，缺失时未来版本客户端
		// 会把笔记当只读打开。我们直接写在笔记顶层的所有节点都应该装在里面。
		return '<div data-schema-version="9">' + h + "</div>";
	},

	/** 找到我们之前写过的那条子笔记；没有则返回 null。 */
	async findZianNote(item) {
		try {
			let ids = [];
			try {
				ids = item.getNotes() || [];
			}
			catch (e) {
				this.d("getNotes 失败: " + e);
				return null;
			}
			for (const id of ids) {
				const it = (typeof id === "object" && id) ? id : Zotero.Items.get(id);
				if (!it) {
					continue;
				}
				let html = "";
				try {
					html = typeof it.getNote === "function" ? it.getNote() : (typeof it.getNoteText === "function" ? it.getNoteText() : "");
				}
				catch (e) {
					continue;
				}
				// 认领 v1/v2 都认，避免换版本后在条目下留下第二条笔记
				if (html && html.indexOf(this.NOTE_MARKER_PREFIX) >= 0) {
					return it;
				}
			}
		}
		catch (e) {
			this.d("findZianNote 出错: " + e);
		}
		return null;
	},

	/**
	 * 把总结写进条目下的子笔记。幂等：内容一致就不写。
	 * 这是本插件唯一会改动 Zotero 库的地方。
	 */
	async syncNote(item, data, cards, opts) {
		const statusEl = opts && opts.statusEl;
		const say = (t) => {
			if (statusEl) {
				statusEl.textContent = t || "";
			}
		};
		try {
			if (!item || item.deleted) {
				say("笔记：条目不可写入，跳过");
				return null;
			}
			if (typeof item.isRegularItem === "function" && !item.isRegularItem()) {
				say("笔记：该条目类型不支持子笔记");
				return null;
			}
			const html = this.buildNoteHTML(item, data, cards);
			if (!html) {
				say("");
				return null;
			}
			const how = await this.writeNote(item, html);
			say(how === "created" ? "笔记：已创建子笔记" : (how === "updated" ? "笔记：已更新" : "笔记：已是最新"));
			this.d("syncNote：" + how + " item=" + item.id + " 长度=" + html.length);
			return how;
		}
		catch (e) {
			const msg = (e && e.message) ? e.message : String(e);
			say("笔记：写入失败 " + msg);
			this.d("syncNote 失败: " + msg);
			try {
				this.d("syncNote stack: " + String((e && e.stack) || "").slice(0, 300));
			}
			catch (_) {}
			return null;
		}
	},

	/** 真正落库的一步。返回 created / updated / unchanged。 */
	async writeNote(item, html) {
		const existing = await this.findZianNote(item);
		if (existing) {
			let old = "";
			try {
				old = existing.getNote() || "";
			}
			catch (e) {}
			if (old === html) {
				return "unchanged";
			}
			existing.setNote(html);
			await existing.saveTx();
			return "updated";
		}
		const note = new Zotero.Item("note");
		note.libraryID = item.libraryID;
		note.setNote(html);
		note.parentItemID = item.id;
		await note.saveTx();
		return "created";
	},

	/* ------------------------------------------------------------ 导入 ZIAN 主题论文 */
	/*
	 * 设计取舍（已与用户确认）：
	 *   - 只导入"有 theme 标签"的论文（当前 1054 篇）。全库 168473 篇里绝大多数没有主题，
	 *     导进来只会得到一堆没有文件夹归属的空壳条目。
	 *   - **不下载 PDF**（用户明确暂不需要）。只建条目 + 挂文件夹 + 打主题标签。
	 *   - 条目类型固定 preprint（Zotero 10 的 preprint 支持 repository/archiveID/DOI 三个字段，
	 *     已用库里 394 篇存量 preprint 核对过：386 篇 archiveID、390 篇 repository、364 篇 DOI）。
	 *   - 查重：arXiv ID 优先，标题归一化兜底（与 findPaper 同序）。命中就跳过建条目，
	 *     不重复建、也不改动已有条目。
	 *   - 标签只写 ZIAN 主题，不写 theme_keywords.json 的关键词（关键词是流水线中间产物，噪声大）。
	 */

	/** 唯一匹配 arXiv ID 的严格正则；ZIAN 的 id 并非都是 arXiv ID（有 agent-xxxx 这种） */
	ARXIV_ID_RE: /^(\d{4})\.(\d{4,5})(v\d+)?$/,

	isArxivId(id) {
		return this.ARXIV_ID_RE.test(String(id || "").trim());
	},

	/**
	 * 按主题取 ZIAN 论文（一次查完，不给 1054 篇每人一次查询）。
	 *
	 * ⚠️ 查询词必须按 "|" 拆开：ZIAN 里实测存在 theme = "多模态遗忘|LLM遗忘·梯度与偏好优化"
	 * 这样的并列值，而 `mapPathToThemes()` 的候选是**单个**主题名，所以：
	 *   - 建索引/查库时按单个主题匹配（IN (A, B) 命中不了 "A|B" 这个整串）
	 *   - 拿到论文后再用 `themesOf()` 把它拆成多个主题分别挂文件夹
	 */
	resolveThemeFolders(theme) {
		const chain = [];
		const want = String(theme || "").trim();
		const root = this.resolveScope();
		if (!root || !want) {
			return chain;
		}
		const idx = this.collectionIndex(root.libraryID);
		let pid = root.id;
		for (const seg of want.split("·").map((x) => x.trim()).filter(Boolean)) {
			const kids = idx.children.get(pid) || [];
			let hit = null;
			for (const kid of kids) {
				const e = idx.byId.get(kid);
				if (e && e.name === seg) {
					hit = e.id;
					break;
				}
			}
			if (hit === null) {
				return chain; // 缺层级 → 视为不完整，交调用方用 pushScopeFolders 建
			}
			chain.push({ name: seg, id: hit });
			pid = hit;
		}
		return chain;
	},

	/**
	 * 把一篇 ZIAN 论文组建成 Zotero preprint 条目。
	 * 字段依据：库里 394 篇存量 preprint 的真实快照（itemID 28）——
	 *   repository=arXiv / archiveID="arXiv:2406.12814" / DOI="10.48550/arXiv.2406.12814"
	 *   libraryCatalog="arXiv.org" / language="en" / url="https://arxiv.org/abs/..."
	 *
	 * `extra` 里会写入两行机器可读的标记，专门给回滚用：
	 *   `ZIAN:<arxiv id>`          —— 单个条目的身份标记（导入时按行插入）
	 *   `ZIAN-IMPORT:<批次>`       —— 某一次导入的批次标记（回滚时用来定位汇总笔记）
	 * 有了它，"这个条目是不是插件建的"是**可判定**的，回滚不必猜。
	 */
	themesOf(paper) {
		const out = [];
		for (const t of String((paper && paper.theme) || "").split("|").map((x) => x.trim()).filter(Boolean)) {
			if (!out.includes(t)) {
				out.push(t);
			}
		}
		return out;
	},

	/**
	 * 查这条 ZIAN 论文在 **Zotero 库里**是不是已经有条目了。
	 *
	 * ⚠️ 这里绝不能复用 `findPaper()`：那个函数查的是 **ZIAN 的 arxiv.db**（"这篇论文
	 * ZIAN 里有没有"），拿它当"Zotero 里有没有"用会造成灾难性误判——
	 * Zotero 里没有（必然）＋ ZIAN 里有 ⇒ 全部被判为"已存在"，结果一篇都不导入。
	 * 这个 bug 真的发生过：试运行报"命中 1045 篇，会新建 0 个，跳过样例 2501.10651 → 2501.10651"。
	 *
	 * 正确做法：用 Zotero.Search 在库里按 arXiv ID / 标题查，
	 * 再对命中项逐个用 `extractArxivId()` 复核，避免"包含"式命中导致误判。
	 * 返回命中的 Zotero.Item，没命中返回 null。
	 */
	async findZoteroItem(paper) {
		try {
			const id = String(paper.id || "").trim();
			if (!id) {
				return null;
			}
			const isArxiv = this.isArxivId(id);
			const title = String(paper.title || "").trim();

			// ① 先用插件自己的身份标记精确匹配。
			//    每个导入条目的 extra 里都有 `ZIAN:<id>`，它**唯一且不受 arXiv 限制**，
			//    所以对非 arXiv 条目（实测有 13 个 agent-* 这类 id）也能可靠命中。
			//    这一条是必需的：没有它，非 arXiv 条目只能靠标题查重，而这些条目
			//    标题缺失/不一致 ⇒ 重复导入时会重复建条目（实测回查里 13 条"查不到"就是这个缺口）。
			const byMark = await this.searchNotesItem(this.MARK_ITEM + id);
			if (byMark) {
				return byMark;
			}

			// ② 再用 Zotero 的检索条件查（archiveID / extra / 标题）
			const s = new Zotero.Search();
			s.libraryID = (this._scopeObj && this._scopeObj.libraryID) || Zotero.Libraries.userLibraryID;
			s.addCondition("joinMode", "any");
			if (isArxiv) {
				s.addCondition("archiveID", "contains", id);
				s.addCondition("extra", "contains", id);
			}
			if (title) {
				s.addCondition("title", "contains", title.slice(0, 60));
			}
			const ids = await s.search();
			const wantTitle = this.normTitle(title);
			for (const iid of ids) {
				let it = null;
				try {
					it = Zotero.Items.get(iid);
				}
				catch (e) {
					it = null;
				}
				if (!it || it.deleted) {
					continue;
				}
				// 复核：arXiv ID 相等，或归一化标题相等，才算同一个
				const gotId = this.extractArxivId(it);
				if (isArxiv && gotId === id) {
					return it;
				}
				if (wantTitle && this.normTitle(it.getField("title")) === wantTitle) {
					return it;
				}
			}
			return null;
		}
		catch (e) {
			this.d("findZoteroItem 失败（按未存在处理）: " + e);
			return null;
		}
	},

	/**
	 * 按 extra 里的身份标记精确找条目（`ZIAN:<id>`）。
	 * 搜出来的候选要逐条复核 extra 里确实有那一行，避免"包含"式误命
	 * （例如查 `ZIAN:2501.12948` 时不该命中 `ZIAN-IMPORT:...` 或别的 id）。
	 */
	async searchNotesItem(mark) {
		try {
			const s = new Zotero.Search();
			s.libraryID = Zotero.Libraries.userLibraryID;
			s.addCondition("extra", "contains", mark);
			const ids = await s.search();
			const re = new RegExp("^" + mark.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\s*$", "m");
			for (const iid of ids) {
				let it = null;
				try {
					it = Zotero.Items.get(iid);
				}
				catch (e) {
					continue;
				}
				if (!it || it.deleted) {
					continue;
				}
				let extra = "";
				try {
					extra = String(it.getField("extra") || "");
				}
				catch (e) {
					extra = "";
				}
				if (re.test(extra)) {
					return it;
				}
			}
		}
		catch (e) {
			this.d("searchNotesItem 失败: " + e);
		}
		return null;
	},

	MARK_ITEM: "ZIAN:",
	MARK_BATCH: "ZIAN-IMPORT:",
	/** 从条目的 extra 里取 ZIAN id（`ZIAN:<id>` 标记行） */
	zianIdOfItem(item) {
		try {
			const extra = String(item.getField("extra") || "");
			const m = new RegExp("^" + this.MARK_ITEM + "(\\S+)\\s*$", "m").exec(extra);
			return m ? m[1] : null;
		}
		catch (e) {
			return null;
		}
	},

	/** 取作用域内全部论文条目（用于同步扫描） */
	async collectScopeItems() {
		const out = [];
		const root = await this.resolveScopeAsync();
		if (!root) {
			return out;
		}
		const ids = Array.from(this.scopeIDs(root) || []);
		for (const cid of ids) {
			try {
				const c = this.col(cid) || await Zotero.Collections.getAsync(cid);
				if (!c) {
					continue;
				}
				for (const kid of (c.getChildItems() || [])) {
					const it = (typeof kid === "object" && kid) ? kid : Zotero.Items.get(kid);
					if (it && !it.deleted && typeof it.isRegularItem === "function" && it.isRegularItem()) {
						out.push(it);
					}
				}
			}
			catch (e) {}
		}
		// 去重
		const seen = new Set();
		return out.filter((it) => (seen.has(it.id) ? false : (seen.add(it.id), true)));
	},
	/**
	 * FTS / 触发器兼容性探测（只读 + 自建临时表，绝不碰 papers 数据）。
	 *
	 * 目的：确认"Gecko 为什么拒绝写 papers"的根因。
	 * 已知事实：papers 上有 3 个 FTS5 同步触发器
	 *   papers_fts_ai / papers_fts_au / papers_fts_ad
	 * 分别 AFTER INSERT/UPDATE/DELETE ON papers，触发器体里会写 FTS5 虚表 papers_fts。
	 * SQLite 在 prepare 阶段就会编译触发器程序，所以"写 papers 的准备失败"
	 * 指向"触发器体里的 FTS5 引用在 Gecko 连接里解析不了"。
	 *
	 * 本探测逐项区分：
	 *   1) 能不能读 papers_fts（虚表是否可见）
	 *   2) 能不能准备一个"引用 papers_fts 的写语句"（复现失败条件，但不执行）
	 *   3) 能不能建一张自己的 FTS5 表并写入（FTS5 模块是否存在）
	 */
	normTitle(t) {
		return String(t || "").toLowerCase().replace(/[^a-z0-9一-龥]+/g, "").slice(0, 80);
	},

	/**
	 * 打开「主题趋势」窗口。
	 *
	 * 展示 ZIAN 的 `theme_analysis`（主题调研/趋势分析）。实测共 14 个主题、
	 * 内容是长篇 Markdown 调研报告（1.7K ~ 28.5K 字符），塞进侧栏面板不现实，
	 * 所以做成独立窗口（用户原话是"上面有个按钮，点击后可以在下面展示对应的内容"）。
	 */
	openTrends(win) {
		try {
			const w = win || Zotero.getMainWindow();
			w.openDialog("chrome://zian-papers/content/trends.xhtml", "zian-trends",
				"chrome,centerscreen,resizable,width=940,height=700",
				{ ZIAN: this });
			this.d("已打开主题趋势窗口");
		}
		catch (e) {
			this.d("openTrends 失败: " + e);
		}
	},

	/* ------------------------------------------- 外部论文库检索（Phase 6） */

	/**
	 * 打开「检索外部论文库」窗口。
	 *
	 * 设计：**插件不自己发网络请求**。arXiv 有硬限流（实测连发几次就 406/429，
	 * 换 UA 完全没用），节流与退避放在 Python 侧集中控制；而且往论文池里写新论文
	 * 也需要池的作者权限。所以窗口 → 写请求文件 → **插件自己拉起** Python 处理一次 →
	 * 读结果文件。
	 *
	 * ⚠️ 解耦前这里依赖一个常驻的 Python 执行器（`start-executor.ps1` 里的
	 * `zian-apply.py --watch`）：那个进程不是为了外部检索才起的，用户忘了开就"点了没反应"。
	 * 现在改成**每次请求由插件 spawn 一个一次性进程**（见 runArxivOnce），
	 * 不依赖任何常驻进程 —— 代价是每次多花约 1 秒的解释器启动时间，值得。
	 */
	openSearch(win) {
		try {
			const w = win || Zotero.getMainWindow();
			w.openDialog("chrome://zian-papers/content/search.xhtml", "zian-search",
				"chrome,centerscreen,resizable,width=900,height=700",
				{ ZIAN: this });
			this.d("已打开外部检索窗口");
		}
		catch (e) {
			this.d("openSearch 失败: " + e);
			this.alert(win || Zotero.getMainWindow(), "打开检索窗口失败：" + ((e && e.message) ? e.message : e));
		}
	},

	externalPath(name) {
		try {
			const dir = Services.dirsvc.get("ProfD", Ci.nsIFile).path;
			const sep = dir.indexOf("\\") >= 0 ? "\\" : "/";
			return dir + sep + name;
		}
		catch (e) {
			return null;
		}
	},

	/**
	 * 插件脚本目录（论文池脚本等 .py 所在处）。
	 *
	 * ⚠️ 不能想当然地用 rootURI：插件是**以 XPI（zip）安装**的
	 * （实测 rootURI = `jar:file:///…/extensions/zian-papers@local.xpi!/`），
	 * zip 里只有 bootstrap/manifest/chrome/locale，**没有** .py 脚本。
	 * 所以默认指向源码目录（与 pythonExe 一样是可配置项），
	 * 只有插件以目录形式（开发模式）安装时才从 rootURI 推导。
	 */
	scriptDir() {
		const pref = this.pref("scriptDir", "");
		if (pref) {
			return String(pref).replace(/[\\/]+$/, "");
		}
		try {
			const uri = String(this.rootURI || "");
			if (uri.indexOf("file:///") === 0 && uri.indexOf("!/") < 0) {
				return decodeURIComponent(uri.slice("file:///".length)).replace(/[\\/]+$/, "").replace(/\//g, "\\");
			}
		}
		catch (e) {}
		return "E:\\ZIAN-Papers-system\\zotero-plugin-zian";
	},

	/** 论文池脚本的绝对路径 */
	arxivScript() {
		const dir = this.scriptDir();
		const sep = dir.indexOf("\\") >= 0 ? "\\" : "/";
		return dir + sep + "zian-arxiv.py";
	},

	/** AI 通道（cbc）可执行文件路径 */
	cbcExe() {
		return this.pref("cbcExe", "C:\\Users\\hp\\.local\\bin\\cbc.cmd");
	},

	/**
	 * 跑一次外部进程并取回 stdout（带超时）。
	 *
	 * 用 `Zotero.Utilities.Internal.subprocess()`（Zotero 7+ 官方封装，
	 * 内部走 Subprocess.sys.mjs 并**把 stdout 收全**）而不是自己拿 nsIProcess +
	 * runAsync + nsIObserver：后者要自己拼 observer、也拿不到输出，
	 * 而后面「AI 总结」按钮正需要拿到 agent 的完整输出。
	 *
	 * 超时只能"不再等"，杀不掉进程 —— 所以超时信息里带上"进程可能还在跑"，
	 * 不假装已经终止（假装的后果是用户重复点，跑出好几份重复任务）。
	 */
	async runProcess(exe, args, timeoutMs) {
		const Internal = (Zotero.Utilities && Zotero.Utilities.Internal) || null;
		if (!Internal || typeof Internal.subprocess !== "function") {
			return { code: -1, out: "", err: "Zotero.Utilities.Internal.subprocess 不可用（版本太旧？）" };
		}
		let timer = null;
		const job = Promise.resolve()
			.then(() => Internal.subprocess(exe, args))
			.then((out) => ({ code: 0, out: String(out == null ? "" : out), err: "" }))
			.catch((e) => ({ code: -1, out: "", err: String((e && e.message) ? e.message : e) }));
		const to = new Promise((resolve) => {
			timer = setTimeout(() => resolve({
				code: -1, out: "",
				err: "等待超过 " + Math.round((timeoutMs || 180000) / 1000) + " 秒（进程可能仍在后台运行）",
			}), timeoutMs || 180000);
		});
		try {
			return await Promise.race([job, to]);
		}
		finally {
			if (timer) {
				clearTimeout(timer);
			}
		}
	},

	/** Python 解释器：优先用配置里指定的（默认 anaconda 的 zian-papers 环境） */
	pythonExe() {
		return this.pref("pythonExe", "E:\\syn_anaconda\\envs\\zian-papers\\python.exe");
	},

	/**
	 * 让 Python 脚本处理一次插件写下的请求文件（检索或导入）。
	 * 返回结果对象；失败时给的是**能读懂的原因**，不是"超时"。
	 */
	async runArxivOnce(action, payload, timeoutMs) {
		const reqPath = this.externalPath("zian-arxiv-request.json");
		const resPath = this.externalPath("zian-arxiv-result.json");
		if (!reqPath || !resPath) {
			return { ok: false, error: "拿不到 profile 目录" };
		}
		const ts = Date.now();
		const body = Object.assign({ ts: ts, action: action }, payload || {});
		try {
			await Zotero.File.putContentsAsync(reqPath, JSON.stringify(body, null, 1));
		}
		catch (e) {
			return { ok: false, error: "写请求文件失败：" + ((e && e.message) ? e.message : e) };
		}
		this.d("外部请求已写入：" + action + " ts=" + ts);

		const script = this.arxivScript();
		if (!(await this.fileExists(script))) {
			return { ok: false, error: "找不到论文池脚本：" + script };
		}
		const py = this.pythonExe();
		if (!(await this.fileExists(py))) {
			return { ok: false, error: "找不到 Python：" + py + "（可在设置里改）" };
		}
		this.d("拉起 Python：" + py + " zian-arxiv.py handle --path " + reqPath);
		const r = await this.runProcess(py, [script, "handle", "--path", reqPath], timeoutMs || 180000);
		if (r.code !== 0) {
			this.d("Python 退出码 " + r.code + (r.err ? "（" + r.err + "）" : ""));
		}
		// 无论进程结果如何，都以结果文件为准（脚本可能已写成失败结果）
		let got = null;
		try {
			got = JSON.parse(Zotero.File.getContents(resPath));
		}
		catch (e) {
			got = null;
		}
		if (got && got.requestTs === ts) {
			this.d("外部请求结果：" + (got.ok ? ("成功（" + (got.count || got.added || 0) + "）") : ("失败 " + got.error)));
			return got;
		}
		return {
			ok: false,
			error: "脚本跑完但没有写出结果（退出码 " + r.code + (r.err ? "，" + r.err : "")
				+ "）。可直接手动跑一次看报错：\n" + py + " " + script + " handle --path " + reqPath,
		};
	},

	async fileExists(path) {
		try {
			const f = Zotero.File.pathToFile(path);
			if (typeof f.exists === "function") {
				return f.exists();
			}
		}
		catch (e) {}
		try {
			return await IOUtils.exists(path);
		}
		catch (e) {
			return false;
		}
	},

	/** 检索外部论文库（一次请求一个进程，不依赖常驻执行器） */
	async searchExternal(query, source, max) {
		return await this.runArxivOnce("search",
			{ query: query, source: source || "auto", max: max || 20 }, 120000);
	},

	/**
	 * 把选中的外部论文写进**论文池**（由 Python 落库）。
	 *
	 * 注意职责划分：这一步只负责"池子里有这篇论文"（含 AI 总结）；
	 * 是否出现在 Zotero / ZIAN-Papers 里由 mirrorPapersToZotero 决定，
	 * 而它在建好条目后会立刻把池里的字段导进自有库（findPaper → importFromPool）。
	 */
	async importExternal(papers, theme) {
		const got = await this.runArxivOnce("import",
			{ papers: papers, theme: theme || "" }, 300000);
		if (got && got.ok) {
			this.d("外部导入论文池完成: 新增 " + got.added + " 更新 " + got.updated + " 跳过 " + got.skipped);
		}
		return got;
	},

	/**
	 * 把刚导入 ZIAN 的论文**同时建到 Zotero**（Phase 6 的最后一公里）。
	 *
	 * 为什么要这一步：只写进 ZIAN 库的话，用户在 Zotero 里看不到它们，
	 * 还得等下一次导入脚本才出现。这里直接把条目建好、挂到该主题对应的
	 * 文件夹下（主题名 A·B → 文件夹 A/B，与 createMissingThemeFolders 的约定一致）。
	 *
	 * 身份标记：extra 里写 `ZIAN:<id>`，与既有条目完全一致，
	 * 所以插件后续的主题同步、笔记写入都会照常认它。
	 */
	async mirrorPapersToZotero(papers, theme) {
		let created = 0;
		let failed = 0;
		let root = null;
		try {
			root = await this.resolveScopeAsync();
		}
		catch (e) {}
		if (!root) {
			return { created: 0, failed: papers.length, reason: "未找到 ZIAN-Papers 作用域根" };
		}

		// 主题 → 文件夹链：A·B → [A, B]
		let targetCol = root.id;
		if (theme) {
			await this.refreshCollectionIndex();
			const segs = String(theme).split("·").map((s) => s.trim()).filter(Boolean);
			let pid = root.id;
			for (const seg of segs) {
				let hit = this.findChildByName(pid, seg);
				if (hit === null) {
					let parentObj = this.col(pid);
					if (!parentObj) {
						parentObj = await Zotero.Collections.getAsync(pid);
					}
					if (!parentObj) {
						break;
					}
					const col = await this.createCollection(parentObj, seg);
					if (!col) {
						break;
					}
					await this.refreshCollectionIndex();
					hit = col.id;
				}
				pid = hit;
			}
			targetCol = pid;
		}

		for (const p of papers) {
			try {
				const zid = (p.id || "").trim();
				if (!zid) {
					failed++;
					continue;
				}
				// 已经从 ZIAN 读一次，拿到干净字段（前端搜到的可能是 arXiv 原始值）
				let paper = null;
				try {
					const rows = await this.query(
						"SELECT " + (await this.paperColumns()).join(", ") + " FROM papers WHERE id = :pid LIMIT 1",
						{ pid: zid }, await this.paperColumns());
					if (rows.length) {
						paper = this.paperFromRow(rows[0]);
					}
				}
				catch (e) {}

				const it = new Zotero.Item("preprint");
				it.libraryID = Zotero.Libraries.userLibraryID;
				const title = (paper && paper.title) || p.title || zid;
				it.setField("title", title);
				const abs = (paper && paper.abstract) || p.abstract || "";
				if (abs) {
					it.setField("abstractNote", abs);
				}
				const year = (paper && paper.year) || p.year;
				if (year) {
					it.setField("date", String(year));
				}
				const doi = (paper && paper.doi) || p.doi || "";
				if (doi) {
					it.setField("DOI", doi);
				}
				else if (/^\d{4}\.\d{4,5}$/.test(zid)) {
					it.setField("DOI", "10.48550/arXiv." + zid);
				}
				it.setField("url", "https://arxiv.org/abs/" + zid);
				try {
					it.setField("repository", "arXiv");
					it.setField("archiveID", "arXiv:" + zid);
					it.setField("libraryCatalog", "arXiv.org");
					it.setField("language", "en");
				}
				catch (e) {
					// 某些 Zotero 版本的 preprint 类型字段名不同，缺字段不该让整条失败
				}
				// 身份标记：与既有条目完全一致，插件后续照常认它
				it.setField("extra", this.MARK_ITEM + zid
					+ (theme ? "\nZIAN-THEME:" + theme : ""));
				await it.saveTx();
				if (targetCol) {
					const colObj = this.col(targetCol) || await Zotero.Collections.getAsync(targetCol);
					if (colObj) {
						colObj.addItem(it.id);
						await colObj.saveTx();
					}
				}
				created++;
			}
			catch (e) {
				failed++;
				this.d("镜像到 Zotero 失败 " + (p && p.id) + ": " + ((e && e.message) ? e.message : e));
			}
		}
		this.d("镜像到 Zotero 完成：新建 " + created + "，失败 " + failed + "，主题=" + (theme || "(无)"));
		this.flushDiag();
		try {
			await this.refreshCollectionIndex();
		}
		catch (e) {}
		return { created: created, failed: failed };
	},

	/** 批量任务的当前状态（一行字，菜单里用来告诉用户"跑到哪了"） */
	_batchStatus() {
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

	openPrefs(win) {		try {
			const w = win || Zotero.getMainWindow();
			this._colIdx = null;
			w.openDialog("chrome://zian-papers/content/prefs.xhtml", "zian-prefs", "chrome,centerscreen,resizable");
			this.d("已打开设置窗口");
		}
		catch (e) {
			this.d("openPrefs 失败: " + e);
		}
	},

	addToolsMenu(win) {
		try {
			const doc = win.document;
			const popup = doc.getElementById("menu_ToolsPopup");
			if (!popup) {
				this.d("addToolsMenu：未找到 menu_ToolsPopup");
				return;
			}
			const mk = (id, label, fn) => {
				if (doc.getElementById(id)) {
					return;
				}
				const mi = doc.createXULElement
					? doc.createXULElement("menuitem")
					: doc.createElementNS("http://www.mozilla.org/keymaster/gatekeeper/there.is.only.xul", "menuitem");
				mi.id = id;
				mi.setAttribute("label", label);
				mi.addEventListener("command", fn);
				popup.appendChild(mi);
			};

			mk("zian-tools-prefs", "ZIAN：设置", () => this.openPrefs(win));

			mk("zian-tools-createfolders", "ZIAN：补齐缺失的主题文件夹", async () => {
				await this.createMissingThemeFolders(win);
			});

			mk("zian-tools-importpool", "ZIAN：从论文池导入全部条目", async () => {
				const ok = this.confirm(win,
					"把 ZIAN-Papers 作用域内的所有条目从论文池（arxiv.db）导入插件自有库。\n\n"
					+ "· 只读论文池，**不写论文池**\n"
					+ "· 已有的字段不会被覆盖（只补空的），主题按所在文件夹路径重算\n"
					+ "· 首次安装/换机后跑一次即可，之后新条目会自己导入\n\n继续？");
				if (!ok) {
					return;
				}
				const r = await this.importAllFromPool();
				this.alert(win, r.ok ? r.message : ("导入失败：" + r.error));
			});

			mk("zian-tools-importthemes", "ZIAN：导入主题调研报告", async () => {
				const r = await this.importThemesFromPool();
				this.alert(win, r.ok
					? ("主题导入完成。\n\n调研报告：" + r.analyses + " 个\n统计块：" + r.stats
						+ " 个\n关键词：" + r.keywords + " 个主题\n主题行：" + r.themes
						+ (r.errors.length ? ("\n\n警告：\n" + r.errors.slice(0, 5).join("\n")) : ""))
					: ("导入失败：" + r.error));
			});

			mk("zian-tools-trends", "ZIAN：主题趋势分析…", () => this.openTrends(win));
			mk("zian-tools-search", "ZIAN：检索外部论文库…", () => this.openSearch(win));

			// 批量生成总结：并行跑 cbc（用户明确说可以并行 10 个）。
			// 时长要**如实说**：实测单篇约 200 秒，1054 篇并行 4 也要十几个小时。
			mk("zian-tools-batchsummary", "ZIAN：AI 总结（补齐缺失，后台并行）", async () => {
				if (!this.agent) {
					this.alert(win, "AI 通道未加载（zian-agent.js）。");
					return;
				}
				if (this._batch) {
					this.alert(win, "已有一个批量任务在跑：\n\n" + this._batchStatus());
					return;
				}
				const items = await this.agent.pendingItems(this);
				if (!items.length) {
					this.alert(win, "作用域内的论文都已有总结（超过 400 字符即算有）。");
					return;
				}
				const parallel = Math.max(1, Math.min(10, parseInt(this.pref("batchParallel", 4), 10) || 4));
				const perMin = 200 / 60;
				const hours = (items.length * perMin / 60 / parallel).toFixed(1);
				const ok = this.confirm(win,
					"为 " + items.length + " 篇还没有总结的论文生成八点总结 + 结构化抽取。\n\n"
					+ "· 走你自己的 cbc 额度（不调用付费 API），**异步后台跑**，不阻塞 Zotero\n"
					+ "· 并行 " + parallel + " 个（可用偏好 extensions.zian.batchParallel 调整，上限 10）\n"
					+ "· 实测单篇约 200 秒 → 本次预计 **" + hours + " 小时**\n"
					+ "· 每篇跑完立即写库；中途可以用菜单「ZIAN：停止批量总结」停下，已完成的保留\n"
					+ "· 进度写在诊断文件 zian-diag.json 里的 [agent] 批量 行\n\n开始吗？");
				if (!ok) {
					return;
				}
				const ctl = { stop: false };
				this._batch = { ctl: ctl, startedAt: Date.now(), total: items.length, res: null, parallel: parallel };
				this.d("[agent] 用户启动批量总结：" + items.length + " 篇，并行 " + parallel);
				this.flushDiag();
				this.agent.batchSummarize(this, items, {
					parallel: parallel,
					ctl: ctl,
					onProgress: (res) => { this._batch.res = res; },
				}).then((res) => {
					this._batch = null;
					this.alert(win, "批量总结结束。\n\n共 " + res.total + " 篇，成功 " + res.ok
						+ "，失败 " + res.failed + (res.stopped ? "（被停止）" : "")
						+ "\n耗时 " + (res.secs / 60).toFixed(1) + " 分钟"
						+ (res.failures.length ? "\n\n失败样例：\n" + res.failures.slice(0, 5)
							.map((f) => "  " + f.key + "：" + String(f.error).slice(0, 80)).join("\n") : ""));
				}).catch((e) => {
					this._batch = null;
					this.d("[agent] 批量总结异常：" + ((e && e.message) ? e.message : e));
					this.flushDiag();
				});
				this.alert(win, "已在后台开始（" + items.length + " 篇，并行 " + parallel + "）。\n\n"
					+ "可以继续正常用 Zotero；想看进度就打开诊断文件 zian-diag.json。");
			});

			mk("zian-tools-batchstop", "ZIAN：停止批量总结", () => {
				if (!this._batch) {
					this.alert(win, "当前没有在跑的批量任务。");
					return;
				}
				this._batch.ctl.stop = true;
				this.d("[agent] 用户请求停止批量总结（已在跑的 " + this._batch.parallel + " 篇会跑完）");
				this.flushDiag();
				this.alert(win, "已请求停止：不再派发新任务，正在跑的几篇跑完即止，已完成的都已落库。");
			});

			mk("zian-tools-status", "ZIAN：状态概况", async () => {
				const lines = [];
				const root = this.resolveScope();
				lines.push("作用域根：" + (root ? (root.name + "（id=" + root.id + "）") : "未找到（请先在设置里选定）"));
				const idx = await this.refreshCollectionIndex();
				lines.push("库内集合：" + idx.allIds.length + " 个（来源：" + idx.source + "）");
				if (root) {
					lines.push("作用域内集合：" + this.scopeIDs(root).size + " 个");
				}
				lines.push("");
				lines.push("— 插件自有库 —");
				if (!this.store) {
					lines.push("不可用：ZIANStore 未加载");
				}
				else {
					lines.push("位置：" + (this.store.storePath() || "?"));
					try {
						const s = await this.store.summary();
						if (s.ok) {
							lines.push("论文：" + s.papers + " 篇（有总结 " + s.withSummary
								+ "，有抽取 " + s.withExtract + "，人工修订 " + s.manual + "）");
							lines.push("主题：" + s.themes + " 个，已出调研报告 " + s.analyzedThemes + " 个");
							lines.push("本次会话写入次数：" + s.writes);
						}
						else {
							lines.push("读取失败：" + s.error);
						}
					}
					catch (e) {
						lines.push("读取失败：" + ((e && e.message) ? e.message : e));
					}
					lines.push("可写自检：" + (this.store.isReady() ? "通过（启动时已验过读+写）" : "未通过"));
					lines.push("自动写笔记 autoNote：" + (this.pref("autoNote", true) ? "开" : "关"));
					lines.push("论文池（只读）：" + this.pref("dbPath", "E:\\ZIAN-Papers-system\\backend\\db\\arxiv.db"));
				}
				lines.push("");
				lines.push("— 作用域条目 —");
				try {
					const items = await this.collectScopeItems();
					lines.push("条目数：" + items.length);
					const store = this.store ? await this.store.themeIndex() : new Map();
					const inStore = items.filter((it) => store.has(String(it.key))).length;
					lines.push("其中已在自有库：" + inStore + "，尚未导入：" + (items.length - inStore));
				}
				catch (e) {
					lines.push("扫描失败：" + ((e && e.message) ? e.message : e));
				}
				this.flushDiag();
				this.alert(win, "ZIAN 状态\n\n" + lines.join("\n"));
			});

			this.d("已挂载工具菜单项");
		}
		catch (e) {
			this.d("addToolsMenu 失败: " + e);
		}
	},

	/**
	 * 按名字找子集合：以 DB 索引为准，避免 `getChildCollections()` 抛异常导致误判为「不存在」。
	 * **签名约定**：入参 parentId 是集合 id（不是对象），返回集合 id 或 null。
	 * （早期版本传对象/返回对象，导致调用处拿到的 id 变成对象、后续查找失败。）
	 */
	findChildByName(parentId, name) {
		try {
			const idx = this.collectionIndex(Zotero.Libraries.userLibraryID);
			const kids = idx.children.get(parentId) || [];
			for (const k of kids) {
				const e = idx.byId.get(k);
				if (e && e.name === name) {
					return k;
				}
			}
		}
		catch (e) {}
		return null;
	},

	/**
	 * **全部主题**（权威清单）= 自有库里主题表 ∪ 自有库里论文的 theme 字段。
	 *
	 * 为什么要并两处：主题表里可能有"还没有论文"的主题（例如刚建了文件夹，
	 * 或调研报告先到），而论文的 theme 字段可能出现主题表还没登记的值。
	 * 过去这里是从 `papers.theme`（论文池）取的，解耦后主题的真相在自有库。
	 */
	async allZianThemes() {
		const set = new Set();
		try {
			if (this.store) {
				for (const t of await this.store.allThemeNames()) {
					set.add(t);
				}
			}
		}
		catch (e) {
			this.d("allZianThemes 读自有库失败: " + ((e && e.message) ? e.message : e));
		}
		// 兜底：自有库还没导入过任何东西时，用论文池的主题清单顶上，
		// 否则"补齐文件夹"会在首次安装时什么也不做（用户会以为功能坏了）。
		if (!set.size) {
			for (const t of await this.themesInPool()) {
				set.add(t);
			}
			if (set.size) {
				this.d("allZianThemes：自有库还没有主题，暂用论文池的主题清单（" + set.size + " 个）");
			}
		}
		return Array.from(set).sort();
	},

	/**
	 * 按 ZIAN 的主题清单，在作用域根下**补齐缺失的文件夹**。
	 *
	 * 主题名用 `·` 分级（如 `DPO·理论根基`）→ 拆成 `DPO/理论根基` 两级文件夹，
	 * 与「文件夹路径 A.B ↔ 主题 A·B」一一对应。
	 * 幂等：同名文件夹已存在就复用。**只建文件夹，不动任何论文。**
	 */
	async createMissingThemeFolders(win) {
		// win 为 null 时（一次性任务/程序化调用）用合成窗口，只在结束时写 diag，不弹窗
		const say = (msg) => {
			if (win) {
				this.alert(win, msg);
			}
			else {
				this.d("[createMissingThemeFolders] " + String(msg).replace(/\n+/g, " | "));
			}
		};
		try {
			const root = await this.resolveScopeAsync();
			if (!root) {
				say("未找到作用域根文件夹。请先在「ZIAN：设置」里选定。");
				return;
			}
			const themes = await this.allZianThemes();
			if (!themes.length) {
				say("没有读到任何主题。\n\n"
					+ "主题来自自有库（论文的 theme 字段与主题表）。首次使用请先跑一次\n"
					+ "「ZIAN：从论文池导入全部条目」。");
				return;
			}
			await this.refreshCollectionIndex();
			const created = [];
			for (const theme of themes) {
				const segs = String(theme).split("·").map((s) => s.trim()).filter(Boolean);
				let pid = root.id;
				for (const seg of segs) {
					const hit = this.findChildByName(pid, seg);
					if (hit !== null) {
						pid = hit;
						continue;
					}
					let parentObj = this.col(pid);
					if (!parentObj) {
						parentObj = await Zotero.Collections.getAsync(pid);
					}
					if (!parentObj) {
						break;
					}
					const col = await this.createCollection(parentObj, seg);
					if (!col) {
						break;
					}
					created.push(seg);
					pid = col.id;
					// 新建后必须刷新索引，否则同一轮里 findChildByName 看不到它 → 会重复建
					await this.refreshCollectionIndex();
				}
			}
			await this.refreshCollectionIndex();
			this.d("createMissingThemeFolders：自有库主题 " + themes.length + " 个，新建文件夹 "
				+ created.length + " 个：" + JSON.stringify(created));
			this.flushDiag();
			say("按主题清单核对完成。\n\n"
				+ "主题：" + themes.length + " 个\n"
				+ "新建文件夹：" + (created.length ? created.length + " 个（" + created.slice(0, 12).join("、")
					+ (created.length > 12 ? "…" : "") + "）" : "0 个（都已存在）")
				+ "\n\n只建文件夹，未改动任何论文。");
		}
		catch (e) {
			this.d("createMissingThemeFolders 失败: " + ((e && e.message) ? e.message : e));
			say("补齐文件夹失败：" + ((e && e.message) ? e.message : e));
		}
	},

	/** 在 parent 下新建子集合。parent 必须是已加载的 Zotero.Collection（要有 key）。 */
	async createCollection(parent, name) {
		try {
			const col = new Zotero.Collection();
			col.libraryID = parent.libraryID;
			col.name = name;
			let ok = false;
			if (parent.key) {
				try {
					col.parentKey = parent.key;
					ok = true;
				}
				catch (e) {
					this.d("createCollection: parentKey 赋值失败 " + e);
				}
			}
			if (!ok) {
				try {
					col.parentID = parent.id;
				}
				catch (e) {
					this.d("createCollection: parentID 赋值失败 " + e);
				}
			}
			await col.saveTx();
			this.d("createCollection: " + name + " → id=" + col.id + " parent=" + (parent.id));
			if (!col.id) {
				return null;
			}
			return col;
		}
		catch (e) {
			this.d("createCollection 失败 " + name + ": " + e);
			return null;
		}
	},

	confirm(win, msg) {
		try {
			if (Services.prompt && typeof Services.prompt.confirm === "function") {
				return Services.prompt.confirm(win, "ZIAN-Papers", msg);
			}
		}
		catch (e) {}
		try {
			return win.confirm(msg);
		}
		catch (e) {
			return false;
		}
	},

	alert(win, msg) {
		try {
			if (Services.prompt && typeof Services.prompt.alert === "function") {
				Services.prompt.alert(win, "ZIAN-Papers", msg);
				return;
			}
		}
		catch (e) {}
		try {
			win.alert(msg);
		}
		catch (e) {}
	},
};
