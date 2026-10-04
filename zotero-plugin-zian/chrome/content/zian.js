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
/**
 * 面板上可编辑的 ZIAN 字段。
 *
 * 为什么需要这张表：**Zotero 不支持自定义字段**（customFields / customItemTypes 全是 0 行，
 * 已核对库），所以 ZIAN 那些超出 Zotero 的字段无法用 Zotero 自己的编辑界面改。
 * 面板就是这些字段唯一的展示 + 编辑入口（原来的三行 Info 栏已按用户要求撤掉），改完写自有库。
 *
 * kind 决定界面形态（用户要求"一条一条展示、点一下就能编辑"）：
 *   line     —— 单值文本（核心问题），点开就是一个多行输入框
 *   text     —— 条目列表（普遍现象），一条一行、可增删
 *   solution —— 「方法：方案」条目列表（方法·方案），一条两个输入格
 *
 * key 是面板/paper 对象的键名，col 是自有库的列名，aiKey 是"AI 原值"所在键
 * （人工条目与 AI 原值分开显示，语义上人工改过的更可信）。
 */
const EDIT_FIELDS = [
	{ key: "coreQuestion", col: "core_question", label: "核心问题", kind: "line", aiKey: null, editable: true },
	{ key: "manualPhenomena", col: "manual_phenomena", label: "普遍现象", kind: "text", aiKey: "generalPhenomena", editable: true },
	{ key: "manualSolutions", col: "manual_solutions", label: "方法 / 方案", kind: "solution", aiKey: "methodSolutionsJson", editable: true },
];

/**
 * **已经没有任何代码读**的偏好键，插件启动时自己清掉。
 *
 * 为什么要有这份清单、又为什么要插件自己清（2026-09-28 的教训）：
 * 这些键属于已经删掉的功能（旧的同步层、按主题批量导入、面板上的总结文本块、
 * 一次性的库迁移、旧的启动自检）。留着它们在「配置编辑器」里可见，
 * 会让人以为改了有用 —— 所以必须删。
 *
 * 一开始的做法是让**安装脚本**改 prefs.js。但那条路要求 Zotero 完全退出，
 * 而 Zotero 退出时会用内存里的快照把整个 prefs.js 重写一遍；
 * 实测两个安装脚本撞在一起时，12 个死键**一个都没删掉**。
 * 改成插件在启动时用 Zotero.Prefs.clear() 清：不用关 Zotero，
 * 清的是偏好服务里真正生效的那份，之后 Zotero 自己写回 prefs.js 时它们就不在了。
 *
 * 注意：`Zotero.Prefs.clear("extensions.zian.x")` 内部补 `extensions.zotero.` 前缀，
 * 实际清的是 `extensions.zotero.extensions.zian.x` —— 和 prefs.js 里见到的一致
 * （见 zotero/xpcom/prefs.js 的 `this.clear`：`ZOTERO_CONFIG.PREF_BRANCH + pref`）。
 */
const STALE_PREFS = [
	// 旧同步层（整套已删）
	"autoSyncTheme", "writeEnabled", "onceReport", "diagWrite",
	// 旧的"按主题批量导入论文"流程（已删）
	"importTagThemes", "pilotTheme", "allThemes",
	// 面板不再渲染 AI 总结文本块之后就没用了
	"maxSummaryChars", "showAbstractFallback",
	// 一次性库迁移，早已做完
	"onceImportFromPool",
	// 旧的启动自检探针
	"selftest", "selftestProbe",
];
// 注：`onceWriteNotes` / `onceRefreshNotes` / `onceCreateFolders` **不在**上面这份清单里 ——
// 它们是**还被代码读**的一次性开关。毛病不是"键没用"，而是"跑完忘了复位、于是每次启动都重跑"。
// 修法是让它们各自跑完把自己置回 false（见 runOneShot），而不是在这里删键
// （在这里删会把用户还没跑成的那一次一起吞掉）。

/**
 * **构建指纹**。每次改动准备发版时就改这里的值。
 *
 * 为什么需要（2026-09-28 踩的坑）：出现过"磁盘上明明是 0.14.0，正在跑的却是旧代码"的情况 ——
 * 诊断文件里冒出一句**磁盘上任何文件都不含**的日志（`registerInfoRows：注册 3 行`，
 * 新版里这句只剩注释），而新版该有的界面日志一行都没有。
 * 光看"版本号"分辨不出来：`startup version=` 来自 extensions.json，只要安装器改过它就变了，
 * 跟**实际执行的是哪份字节**无关。
 *
 * 所以这里做两件事：
 *   1. 打一个只存在于本次构建里的标记（BUILD_TAG）—— 它在诊断文件里出现，才证明新代码真的在跑；
 *   2. 把"通过 rootURI 读到的 zian.js 到底有多少字符/多少字节/哈希多少"记下来 ——
 *      与 XPI 里的实际内容对比，就能判断 Zotero 是不是在拿缓存里的旧脚本喂给我们。
 */
const BUILD_TAG = "2026-10-05-fp30";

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
		// 只落真正会被读的开关（清理时把 importTagThemes / pilotTheme / allThemes 三个删了：
		// 它们属于早期"按主题批量导入论文"的那条流程，那条流程早就没有了，
		// 三个键只有默认值、没有任何代码读它们 —— 留着只会让人以为改了有用）。
		for (const [key, def] of [
			["autoNote", true],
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
		// 注：这里原本还会调 registerInfoRows()，往 Zotero 原生信息栏插三行可编辑字段。
		// 用户 2026-09-28 明确要求"信息部分按 Zotero 原样、只在下面的面板里改"；
		// 而且那三行的数据来自面板渲染快照（onGetData 是同步回调），点开会有延迟感。
		// 所以整块撤掉，编辑统一在面板里做（见 renderFields）。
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

		// 残留偏好键：插件自己清（不再依赖"关掉 Zotero 让安装脚本改 prefs.js"）。
		// 详见 STALE_PREFS 的注释 —— 2026-09-28 两个安装脚本撞车，12 个死键一个都没删掉。
		const cleared = this.clearStalePrefs();
		if (cleared.length) {
			this.d("已清理残留偏好键: " + cleared.join(", "));
		}

		// 构建指纹：证明"正在跑的是哪份代码"，见 BUILD_TAG 的注释。
		this.codeFingerprint();

		// 依赖的 Zotero API 到底在不在（一行写进诊断）。见 apiSelfCheck 的注释：
		// 上一版就是依赖了一个**不存在的方法**，静默失败后把所有 PDF 误报成"扫描件"。
		try {
			if (this.agent && this.agent.apiSelfCheck) {
				this.agent.apiSelfCheck(this);
			}
		}
		catch (e) {
			this.d("API 自检失败: " + ((e && e.message) ? e.message : e));
		}

		// 三个一次性开关。**统一走 runOneShot：跑之前先把自己置回 false**，
		// 这样"任务失败"或"跑一半被打断"最多只影响这一次，绝不会每次启动都重跑。
		// （`onceWriteNotes` 就吃过这个亏：从来没有代码复位它，于是每次启动都白扫 1054 篇。）
		//
		// 注：这里曾经有一段 `onceImportFromPool` 一次性批量导入（把旧库的 1054 篇搬进自有库）。
		// 那件事已经做完（zian-store-migrate.py，已逐项核对），用户也明确不要长期设置项，
		// 所以整段删掉。日常新论文由 findPaper 的懒导入处理。

		// 1) 补齐缺失的主题文件夹（像 `LLM前的遗忘学习` 这种主题可能还没文件夹，
		//    而我没有 GUI 通道，只能让插件在启动时自己跑一次）。
		this.runOneShot("onceCreateFolders", 20000, "补齐缺失主题文件夹",
			() => this.createMissingThemeFolders(null));

		// 2) 给"有 AI 总结但论文下还没有 ZIAN 笔记"的条目批量补写笔记。
		//    笔记原本只在**面板渲染**（点开某篇论文）时生成，所以没点开过的条目会缺笔记。
		this.runOneShot("onceWriteNotes", 25000, "补写缺失笔记",
			() => this.bulkWriteMissingNotes());

		// 3) **把已有笔记全部按当前版面重写一遍**（overwrite）。
		//    为什么需要：2) 是"补缺失的"，命中已有笔记就 skip —— 所以改了笔记版面之后，
		//    1054 条旧笔记一条都不会更新（实测 0.10.4 启动后日志是"新写 0，跳过 1054"）。
		this.runOneShot("onceRefreshNotes", 30000, "刷新全部笔记版面",
			() => this.bulkWriteMissingNotes({ overwrite: true }));

		// 4) cbc 通道自检（**零额度**）：跑 `cbc --version`，把 stdout/stderr/真实退出码写进诊断。
		//    为什么要有：这条路以前"花额度才知道通不通"。而用户实测遇到过
		//    「cbc 退出码 0，输出为空」的秒退，当时因为旧接口丢掉了 stderr，谁也看不出原因。
		this.runOneShot("onceTestCbc", 12000, "测试 cbc 通道（零额度）",
			() => this.testCbcChannel());

		// 5) 模型/推理强度自检（**会花 1 次额度**，约 10~30 秒）：
		//    用当前设置真跑一次最小调用，把"实际用的模型 + 思考 token 数"写进诊断。
		this.runOneShot("onceProbeModel", 14000, "测当前模型与推理强度（1 次调用）",
			() => this.probeModelSetup());

		// 6) 清理自己下载出来的重复 PDF 附件与中转副本（一次性；也可从工具菜单再点）。
		//    为什么要做成动作：批量失败后没清理，用户实测发现 3 篇各挂了 2 份 PDF。
		this.runOneShot("onceCleanupPdfDupes", 15000, "清理重复 PDF 与中转副本",
			() => this.cleanupPdfDupes());

		// 7) 推送清单轮询（WorkBuddy 调研结果 → Zotero，见 zian-intake.js）。
		//    为什么是轮询而不是"按键"：用户要求推送**全自动落库**（决策文档 D3），
		//    WorkBuddy 写完清单不该还需要人在 Zotero 这边点一下。
		//    成本极低：每 60 秒只 stat 一次文件的 mtime，变化了才处理。
		this.startIntakeWatch();
	},

	/**
	 * 起「推送清单」轮询。实现全在 zian-intake.js（那边知道协议与幂等规则），
	 * 这里只负责"在正确的时机调用 + 在 shutdown 时收摊"。
	 */
	startIntakeWatch() {
		try {
			if (typeof ZIANIntake === "undefined" || !ZIANIntake) {
				// 不静默跳过：这一行必须能解释"为什么推送了没反应"
				this.d("[intake] **zian-intake.js 未加载**，推送清单不会被消费");
				this.flushDiag();
				return;
			}
			ZIANIntake.watchStart(this);
		}
		catch (e) {
			this.d("[intake] 起轮询失败：" + ((e && e.message) ? e.message : e));
			this.flushDiag();
		}
	},

	stopIntakeWatch() {
		try {
			if (typeof ZIANIntake !== "undefined" && ZIANIntake && ZIANIntake.watchStop) {
				ZIANIntake.watchStop();
			}
		}
		catch (e) {}
	},

	/** 手动处理一次推送清单（工具菜单兜底；正常由轮询自动跑） */
	async runIntakeNow() {
		if (typeof ZIANIntake === "undefined" || !ZIANIntake) {
			return { ok: false, reason: "zian-intake.js 未加载" };
		}
		return await ZIANIntake.runNow(this);
	},

	/**
	 * 把"我正在跑哪份代码"写进诊断文件。见 BUILD_TAG 的注释（2026-09-28 那次事故）。
	 *
	 * 关键点在**第二行**：它通过自己的 rootURI 把 zian.js / zian-ui.js 读回来，
	 * 报出字符数、UTF-8 字节数、以及一个滚动哈希。拿这三个数与 XPI 里的真实内容
	 * （`build_xpi.py` 之后可以用 Python 同样算一遍）对比：
	 *   · 三个数都对得上 → Zotero 执行的是磁盘上的新代码；
	 *   · 对不上 → Zotero 在拿**缓存的旧脚本**喂给我们（startupCache / 字节码缓存），
	 *     那就要清缓存 —— 安装脚本现在会在 Zotero 关闭时顺带清掉 `startupCache`。
	 * 之前只打版本号是不够的：版本号来自 extensions.json，改了它就会变，
	 * 跟"实际执行的字节"完全是两回事。
	 */
	codeFingerprint() {
		try {
			const ui = (typeof ZIANUI === "undefined")
				? "undefined"
				: ("object(THEME_LIMIT=" + ZIANUI.THEME_LIMIT + ")");
			const stale = (typeof STALE_PREFS === "undefined") ? -1 : STALE_PREFS.length;
			this.d("代码指纹 tag=" + BUILD_TAG + " ui=" + ui + " STALE_PREFS=" + stale
				+ " rootURI=" + this.rootURI);
			for (const rel of ["chrome/content/zian.js", "chrome/content/zian-ui.js"]) {
				this.d("代码指纹文件 " + rel + " → " + this.fileFingerprint(rel));
			}
		}
		catch (e) {
			this.d("代码指纹失败: " + ((e && e.message) ? e.message : e));
		}
	},

	/** 读出某个相对路径的内容并算指纹：字符数 / UTF-8 字节数 / 32 位滚动哈希 */
	fileFingerprint(rel) {
		const url = this.rootURI + rel;
		// 必须走 getResourceAsync（NetUtil + system principal）：XPI 的 jar: URL 里带 `@`
		// （zian-papers@local.xpi），同步的 getContentsFromURL/pathToFile 会直接
		// 报 NS_ERROR_FILE_UNRECOGNIZED_PATH —— 第一次加这段时就是这么失败的。
		Promise.resolve()
			.then(() => Zotero.File.getResourceAsync(url))
			.then((txt) => {
				if (typeof txt !== "string") {
					this.d("代码指纹文件 " + rel + " → 读到非字符串（" + typeof txt + "）");
					return;
				}
				let utf8 = -1;
				try {
					utf8 = new TextEncoder().encode(txt).length;
				}
				catch (e) {}
				// 32 位滚动哈希 h = h*31 + charCode（保持 uint32）。
				// Python 侧把文本编成 UTF-16-LE、按 16 位单元同样累加即可复现。
				let h = 0;
				for (let i = 0; i < txt.length; i++) {
					h = (Math.imul(h, 31) + txt.charCodeAt(i)) >>> 0;
				}
				this.d("代码指纹文件 " + rel + " → 字符=" + txt.length + " utf8=" + utf8
					+ " hash=" + h);
			})
			.catch((e) => {
				this.d("代码指纹文件 " + rel + " 读取失败: " + ((e && e.message) ? e.message : e));
			});
		return "(异步读取中)";
	},

	/**
	 * 跑一个"一次性开关"：先复位 pref，再执行任务。
	 *
	 * 顺序很要紧：**先复位再执行**。若反过来（像最早的 onceRefreshNotes 那样跑在末尾），
	 * 任务抛错或 Zotero 在此期间被关掉，pref 就留在 true，下次启动又跑一遍。
	 * 复位失败也只是"会再跑一次"，不影响本次执行。
	 */
	runOneShot(key, delayMs, label, fn) {
		if (this.pref(key, false) !== true) {
			return false;
		}
		// 立刻复位：此刻之后无论发生什么，这次启动都是最后一次。
		if (this.setPref(key, false)) {
			this.d("一次性任务已复位 " + key + "（不再每次启动重跑）");
		}
		else {
			this.d("复位 " + key + " 失败（下次启动会再跑一次）");
		}
		setTimeout(async () => {
			try {
				this.d("一次性任务：" + label);
				await fn();
			}
			catch (e) {
				this.d("一次性任务失败（" + label + "）: " + ((e && e.message) ? e.message : e));
			}
			this.flushDiag();
		}, delayMs);
		return true;
	},

	/**
	 * 清掉 STALE_PREFS 里那些**已经没有任何代码读**的偏好键。
	 * 返回真正被清掉的键名数组（只清"用户确实设过值"的，避免无谓调用）。
	 * 任何一环失败都只记录、不抛 —— 清理失败绝不能挡住插件启动。
	 */
	clearStalePrefs() {
		const done = [];
		for (const key of STALE_PREFS) {
			try {
				const full = "extensions.zian." + key;
				// prefHasUserValue 同样会自动补 `extensions.zotero.` 前缀。
				if (typeof Zotero.Prefs.prefHasUserValue === "function"
					&& !Zotero.Prefs.prefHasUserValue(full)) {
					continue;
				}
				Zotero.Prefs.clear(full);
				done.push(key);
			}
			catch (e) {
				this.d("清理残留偏好键失败（" + key + "）: " + ((e && e.message) ? e.message : e));
			}
		}
		return done;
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
			// 诊断文件也放数据目录（D 盘），不再写 C 盘 profile —— 见 dataPath() 的说明。
			const path = this.dataPath("zian-diag.json");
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
		// 推送清单轮询也要收摊：脚本一卸载，定时器里的回调就指向不存在的对象
		this.stopIntakeWatch();
		if (this.paneID) {
			try {
				Zotero.ItemPaneManager.unregisterSection(this.paneID);
			}
			catch (e) {
				Zotero.debug("[zian] unregister section failed: " + e);
			}
			this.paneID = null;
		}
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
					this.clear(target, ".zian-meta");
					this.clear(target, ".zian-fields");
					this.clear(target, ".zian-stats");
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

	/**
	 * 读偏好，**但把"用户显式写成的空串"当成一个真实的值返回**。
	 *
	 * 为什么需要这个（2026-09-29 查出来的真 bug）：
	 * `pref()` 把空串一律当"没设"→ 返回 fallback。可设置里有几个选项**特意用空串表示
	 * "不指定"**（模型 = 不传 `--model`、推理强度 = 不传 `--effort`），于是
	 * 「不指定（用 cbc 自己的默认）」在真机上会被静默替换成默认模型 deepseek-v4.1-flash：
	 * 用户在设置里明明选了"不指定"，跑起来还是默认模型 —— 也就是他说的"我没法选择"。
	 *
	 * ⚠️ 这个 bug 能藏住，是因为 **测试桩比真实现宽松**：agent_test 里的
	 * `pref: (k,d) => (prefs[k] === undefined ? d : prefs[k])` 把 "" 原样返回，
	 * 于是"留空 = 不传 --model"这条断言一直是绿的，真机却不是。
	 * 修法：agent 侧改读 prefRaw（下面的桩也改成与真实现一致），并补一条断言钉住。
	 */
	prefRaw(key, fallback) {
		try {
			const v = Zotero.Prefs.get("extensions.zian." + key);
			if (v === undefined || v === null) {
				return fallback;
			}
			return v;          // "" 也原样返回：它表示"用户选了不指定"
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
				// 主窗口可能已经没了（正在退出 Zotero、或正在重建窗口）：
				// `Zotero.getMainWindow()` 这时返回 null，硬取 `.document` 会每 3 秒抛一条
				// TypeError。2026-10-05 排查"关 Zotero 要等几十秒"时，一次退出刷了 20 条
				// 这种报错，把真正的退出问题（AsyncShutdown timeout）淹了。静默跳过。
				const w = Zotero.getMainWindow();
				if (!w) {
					return;
				}
				const t = this.ensureContainer({ doc: w.document });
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
	/**
	 * 面板骨架。
	 *
	 * 版面按用户 2026-09-28 的要求重排（原话归纳）：
	 *   · 「信息部分就按照 zotero 原样就好了（不需要 ZIAN.方法/方案这些），我们只在下面的部分进行修改」
	 *     → 撤掉我们加在 Zotero 原生信息栏里的三行，编辑只在下面这块做
	 *   · 「下面的 AI 总结部分不需要再展示了（因为已经记在笔记里了）」
	 *     → 面板不再重复渲染总结正文（总结在子笔记里看）
	 *   · 「主题部分也不应该记录到面板上，主题部分应该是做成按钮放在上面」
	 *     → 主题卡片整块撤掉，改到上方横栏的按钮里看
	 *   · 「作者那一栏应该要有所展示」
	 *     → 加一块题录（标题/作者/年份·来源/引用数/主题）
	 *   · 「那些方法/方案、现象什么的一条一条展示就好了…我可以继续增加，点一下就能编辑」
	 *     → 抽取字段按条目呈现，点击就地编辑，可逐条增删
	 *
	 * 现在的结构：题录 → ZIAN 字段（可逐条编辑）→ 结构化统计 → 库状态。
	 */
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

		// 题录（含作者）：用户明确要求"作者那一栏要有所展示"
		root.appendChild(this.el(doc, "div", "", null, "zian-meta"));
		root.appendChild(this.el(doc, "div", "opacity:0.7;font-size:11px;", "", "zian-match"));

		// ZIAN 自己的字段：逐条展示 + 点击即改 + 可增删
		const f = this.el(doc, "div", "", null, "zian-fields-wrap");
		f.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:2px;", "ZIAN 字段（点条目即可改）"));
		f.appendChild(this.el(doc, "div", "", "", "zian-fields"));
		root.appendChild(f);

		// 结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集）——数据来自 extraction_json
		const s4 = this.el(doc, "div", "", null, "zian-stats-wrap");
		s4.appendChild(this.el(doc, "div", "font-weight:500;margin-bottom:4px;", "结构化统计"));
		s4.appendChild(this.el(doc, "div", "", "", "zian-stats"));
		root.appendChild(s4);

		// 库状态行：只在库不可用/写入失败时才有字（正常时留空）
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
		/*
		 * 书目字段以**条目自身**为准（只补空）：手拖进来的 PDF 条目也要有标题与 arXiv，
		 * 不依赖 WorkBuddy 推送清单或旧论文池 arxiv.db（用户明确要求）。见 itemBibFields。
		 *
		 * ⚠️ 位置很要紧：**先按"原始行"决定要不要回论文池**，补空放在返回之前。
		 * 反过来的话（先补空再判断），空壳行会被补上一个标题，于是这条判断不再成立、
		 * 论文池那条路永远走不到 —— 池子里的八点总结就再也导不进来了
		 * （decouple_test 的"空壳行会回池子补齐"当场抓住）。
		 */
		const rowHadContent = !!(row && (row.summary || row.title || row.id));
		if (rowHadContent) {
			const filled = await this.fillBibFromItem(item, row);
			return {
				paper: this.decoratePaper(filled || row),
				via: "自有库",
				itemKey: itemKey,
			};
		}
		// 库里没有（或只有一行空壳）→ 从论文池导入
		const imp = await this.importFromPool(item);
		if (imp && imp.paper) {
			// 池子给不了的字段（例如池里没有的 venue/doi）再由条目自身补上
			const filled = await this.fillBibFromItem(item, imp.paper);
			return {
				paper: this.decoratePaper(filled || imp.paper),
				via: imp.via,
				itemKey: itemKey,
			};
		}
		// 池里也没有：空壳行仍可退化成"用条目自身的书目字段"，总比一行空的强
		const filled = row ? await this.fillBibFromItem(item, row) : null;
		return {
			paper: (filled || row) ? this.decoratePaper(filled || row) : null,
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
	 * 从条目自身解析 arXiv ID。
	 *
	 * 为什么需要：Zotero 自己识别出来的条目，arXiv 号可能在四个不同的地方
	 * （实测手拖 PDF 进来的那篇 `Finding the Right Fit`：`archiveID = "arXiv:2610.00917"`，
	 *  `DOI = "10.48550/arXiv.2610.00917"`，`url = "http://arxiv.org/abs/2610.00917"`）。
	 * 依次探测，命中即返回**不带版本号**的 id（与库里的 `arxiv_id` 格式一致）。
	 */
	arxivIdFromItem(item) {
		const g = (k) => {
			try {
				return String((item && item.getField) ? (item.getField(k) || "") : "").trim();
			}
			catch (e) {
				return "";
			}
		};
		const pick = (s) => {
			const m = String(s || "").match(/arXiv[:\s]*([0-9]{4}\.[0-9]{4,5})(?:v\d+)?/i)
				|| String(s || "").match(/^([0-9]{4}\.[0-9]{4,5})(?:v\d+)?$/);
			return m ? m[1] : "";
		};
		return pick(g("archiveID")) || pick(g("extra"))
			|| (g("url").match(/arxiv\.org\/(?:abs|pdf)\/([0-9]{4}\.[0-9]{4,5})/i) || [])[1]
			|| (g("DOI").match(/10\.48550\/arXiv\.([0-9]{4}\.[0-9]{4,5})/i) || [])[1]
			|| "";
	},

	/**
	 * 从**条目自身**读出书目字段（只返回非空值，key 用 paper 驼峰名）。
	 *
	 * 为什么要有这条路径（2026-10-04 用户报的）：用户手拖一份下载好的 PDF 进 Zotero，
	 * Zotero 自己识别出了**正常的条目**（`preprint` + 标题 + arXiv ID + 作者 + DOI），
	 * 但插件自有库那一行没人填书目信息 —— 会填的只有两条路（WorkBuddy 推送清单、
	 * 旧论文池 arxiv.db），这条两都没走到。结果「AI 总结」只写 AI 字段，笔记头部
	 * 没有「标题」行、标注行也没有 arXiv 号（实测 1056 篇有总结的论文里那 2 篇 title
	 * 为空，正是手拖进来的）。
	 *
	 * 用户明确要求：**插件直接读条目自己的，不依赖推送结果与 arxiv.db**。
	 * 所以推送清单与论文池降级成"补充来源"，条目自身才是书目信息的基准。
	 */
	itemBibFields(item) {
		const g = (k) => {
			try {
				return String((item && item.getField) ? (item.getField(k) || "") : "").trim();
			}
			catch (e) {
				return "";
			}
		};
		const out = {};
		const put = (k, v) => {
			if (v) {
				out[k] = v;
			}
		};
		put("title", g("title"));
		// 作者：库里存 JSON 数组字符串（`["Lei Wei", "Xiao Peng"]`），与推送清单/论文池一致
		try {
			const creators = (item && typeof item.getCreators === "function") ? (item.getCreators() || []) : [];
			const names = [];
			for (const c of creators) {
				if (!c) {
					continue;
				}
				// fieldMode=1 是"单字段姓名"（机构/整名），直接用 name
				const n = (c.fieldMode === 1)
					? String(c.name || c.lastName || "").trim()
					: ((String(c.firstName || "").trim() + " " + String(c.lastName || "").trim()).trim());
				if (n) {
					names.push(n);
				}
			}
			if (names.length) {
				out.authors = JSON.stringify(names);
			}
		}
		catch (e) {
			this.d("读条目作者失败: " + ((e && e.message) ? e.message : e));
		}
		const date = g("date");
		const ym = date.match(/(1[89]\d{2}|20\d{2})/);
		put("year", ym ? ym[1] : "");
		put("publishedDate", date);
		// 期刊/会议/预印本仓库：不同条目类型字段不同，按可能性依次取
		put("venue", g("publicationTitle") || g("proceedingsTitle") || g("repository")
			|| g("institution") || g("university") || g("bookTitle") || "");
		put("doi", g("DOI"));
		put("abstract", g("abstractNote"));
		put("id", this.arxivIdFromItem(item));
		return out;
	},

	/**
	 * 把条目自身的书目字段"补空"进自有库（**已有非空值一律不动**）。
	 *
	 * 为什么只补空而不覆盖：库里的值可能来自用户手改或推送清单，覆盖会静默销毁数据
	 * （与 importFromPool 的合并规则同一个理由）。补空足够解决"手拖 PDF 条目没有标题"
	 * 这类问题，也绝不会把用户已经看惯的内容换掉。
	 *
	 * 只在**库里已有这一行**时才补：没有行说明这篇还没进自有库，凭空建行会让
	 * "未收录"的论文看起来像已收录（旧代码特意避免写"半条空记录"）。
	 *
	 * @returns {Object|null} 补过之后的 paper 对象；没有可补的直接返回 null
	 */
	async fillBibFromItem(item, row) {
		const itemKey = (item && item.key) ? String(item.key) : "";
		if (!itemKey || !this.store) {
			return null;
		}
		try {
			let cur = row || null;
			if (!cur) {
				cur = await this.store.getPaper(itemKey);
			}
			if (!cur) {
				return null;
			}
			const patch = this.itemBibFields(item);
			const out = {};
			for (const k of Object.keys(patch)) {
				const has = cur[k] !== undefined && cur[k] !== null && String(cur[k]).length > 0;
				if (!has) {
					out[k] = patch[k];
				}
			}
			const keys = Object.keys(out);
			if (!keys.length) {
				return null;
			}
			await this.store.upsertPaper(itemKey, out);
			this.d("书目补空（读条目自身）：" + itemKey + " → " + keys.join(","));
			return Object.assign({}, cur, out);
		}
		catch (e) {
			this.d("书目补空失败 " + itemKey + ": " + ((e && e.message) ? e.message : e));
			return null;
		}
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
	 * ⚠️ 当前**没有 UI 入口**，这是刻意的：它是一次性动作（首次迁移/换机恢复），
	 * 用户明确说过不要为它留设置或按钮。真要再搬一次就跑
	 * `python zian-store-migrate.py --apply`（那份脚本更快、还能逐项核对），
	 * 或者从控制台调这个方法。日常新论文由 findPaper 的懒导入负责。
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

	/**
	 * 素材来源是不是「PDF 全文」——面板与笔记里那句"基于全文/仅标题+摘要"的唯一判据。
	 *
	 * ⚠️ 为什么必须收敛成一个函数：原来两处（面板 `renderStats` 与笔记 `buildNoteHTML`）
	 * 各写了一遍 `source.indexOf("full_text") === 0`，只认 `full_text` 前缀。可是
	 * **插件自己下载 PDF 那条路打的标签是 `downloaded`**（`zian-agent.ensurePdfAndText`
	 * 第 754 行）、缓存那条是 `full_text_cache`，它们都以 `full_text` 开头吗？——
	 * 不。于是 `downloaded` 被显示成"基于标题+摘要"。
	 *
	 * 2026-10-02 用户实测踩到的正是这个：主题「智能体记忆删除与治理」里 46 篇笔记
	 * 明明是对着 PDF 全文写的总结，笔记上却写着"来源：基于标题+摘要抽取"，
	 * 让人以为模型只读了摘要（他据此问"为什么只对摘要总结"）。
	 *
	 * 认得的三种：插件下载路径 `downloaded`、插件缓存路径 `full_text_cache`、
	 * 老脚本/后端的 `full_text`（含 `full_text(cache)`）。`abstract_only(...)` 一律不算。
	 */
	isFullTextSource(source) {
		const s = String(source || "").trim();
		if (!s) {
			return false;
		}
		return s === "downloaded" || s === "full_text_cache" || s.indexOf("full_text") === 0;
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

	/* ==================================================================
	 *              题录 + ZIAN 字段（逐条展示、点击即改）
	 * ================================================================== */

	/**
	 * 渲染题录块：标题 / 作者 / 年份·来源 / 引用数 / 主题。
	 *
	 * 为什么要这块：用户明确要求"作者那一栏应该要有所展示"。顺带把主题用**一行**表示
	 * （主题卡片那一整块已按要求撤掉，改到上方横栏的按钮里看趋势）。
	 * 题录全部来自自有库（从论文池导入的那一份），没有就退回 Zotero 条目自己的字段。
	 */
	renderMeta(body, doc, paper, item) {
		const box = this.clear(body, ".zian-meta");
		if (!box) {
			return;
		}
		const get = (f) => {
			try {
				return item && item.getField ? (item.getField(f) || "") : "";
			}
			catch (e) {
				return "";
			}
		};
		const title = (paper && paper.title) || get("title");
		const authors = (paper && paper.authors) ? this.authorLine(paper, 6)
			: (get("creator") || "");
		const year = (paper && paper.year) || String(get("date") || "").slice(0, 4);
		const venue = (paper && paper.venue) || get("publicationTitle") || get("repository") || "";
		const themes = this.computeThemes(item);

		const row = (label, value, style) => {
			if (!value) {
				return;
			}
			const d = this.el(doc, "div", "font-size:11px;line-height:1.5;" + (style || ""));
			d.appendChild(this.el(doc, "span", "opacity:0.6;", label + "："));
			d.appendChild(this.el(doc, "span", "word-break:break-word;", String(value)));
			box.appendChild(d);
		};
		row("标题", title, "font-weight:500;");
		row("作者", authors);
		row("年份", [year, venue].filter(Boolean).join(" · "));
		row("引用", (paper && paper.citationCount) ? String(paper.citationCount)
			+ ((paper.influentialCount) ? ("（高影响力 " + paper.influentialCount + "）") : "") : "");
		row("主题", themes.join(" ｜ "));
		if (paper && paper.summaryAt) {
			row("总结", "生成于 " + String(paper.summaryAt).replace("T", " ").slice(0, 19)
				+ (paper.summaryProvider ? "（" + paper.summaryProvider + "）" : ""));
		}
	},

	/**
	 * 把「普遍现象 / 方法·方案」这类字段解析成**条目数组**。
	 *
	 * 为什么要解析成条目：用户的要求是「一条一条展示就好了，不要直接把原来的内容放上去，
	 * 然后我可以继续增加之类的，点一下就能编辑」。所以字段在 UI 上是条目，不是一个文本块。
	 * 兼容三种存量格式（库里老数据 + 模型输出可能长成任何样子）：
	 *   · JSON 数组（[{method, solution}] 或 ["一行"]）
	 *   · 纯文本多行
	 *   · 单个字符串（含分号/换行分隔）
	 */
	parseItems(raw, kind) {
		const out = [];
		const push = (method, text) => {
			const m = String(method == null ? "" : method).trim();
			const t = String(text == null ? "" : text).trim();
			if (m || t) {
				out.push({ method: m, solution: t });
			}
		};
		if (raw === null || raw === undefined || raw === "") {
			return out;
		}
		let d = raw;
		if (typeof raw === "string") {
			const s = raw.trim();
			if (s.charAt(0) === "[" || s.charAt(0) === "{") {
				try {
					d = JSON.parse(s);
				}
				catch (e) {
					d = s;
				}
			}
			else {
				d = s;
			}
		}
		if (Array.isArray(d)) {
			for (const it of d) {
				if (it && typeof it === "object") {
					push(it.method || it.name || it["方法"], it.solution || it.value || it["方案"]);
				}
				else {
					push("", it);
				}
			}
			return out;
		}
		if (d && typeof d === "object") {
			for (const k of Object.keys(d)) {
				const v = d[k];
				if (Array.isArray(v)) {
					for (const x of v) {
						push(k, x);
					}
				}
				else {
					push(k, v);
				}
			}
			return out;
		}
		const text = String(d == null ? "" : d);
		for (const line of text.split(/\r?\n/)) {
			const t = line.trim().replace(/^[-*·•]\s*/, "");
			if (!t) {
				continue;
			}
			if (kind === "solution") {
				// 形如「方法：方案」的行拆成两段；没有分隔符就整行当方案
				const m = /^([^：:]{1,40})[：:]\s*(.+)$/.exec(t);
				if (m) {
					push(m[1], m[2]);
					continue;
				}
			}
			push("", t);
		}
		return out;
	},

	/** 条目数组 → 存库字符串（方法·方案用 JSON，纯文本字段用多行） */
	serializeItems(items, kind) {
		const list = items || [];
		if (kind === "solution") {
			return JSON.stringify(list.map((it) => ({
				method: String(it.method || ""), solution: String(it.solution || ""),
			})).filter((it) => it.method || it.solution));
		}
		return list.map((it) => String(it.solution || it.method || "").trim()).filter(Boolean).join("\n");
	},

	/** 一条文本在界面上怎么显示（方法·方案显示成「方法：方案」） */
	itemLabel(it) {
		const m = String(it.method || "").trim();
		const s = String(it.solution || "").trim();
		return m ? (m + "：" + s) : s;
	},

	/**
	 * 渲染 ZIAN 字段区：每个字段一组「人工条目 + AI 条目」。
	 *
	 * 交互（用户要的"点一下就能编辑"）：
	 *   · 点某一条 → 原地变成输入框（Enter 保存 / Esc 取消 / 失焦保存）
	 *   · 每条右边一个 ×  → 删掉这一条
	 *   · 组下方「＋ 添加一条」→ 直接在末尾长出一个空输入框
	 * 不再有"先点改、再点保存"两步（那是上一版的交互，用户觉得别扭）。
	 */
	renderFields(body, doc, paper, item) {
		const box = this.clear(body, ".zian-fields");
		if (!box) {
			return;
		}
		if (!paper) {
			box.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.7;",
				"自有库里还没有这篇（打开时会自动从论文池导入；也可以先在论文池里检索导入）。"));
			return;
		}
		for (const f of EDIT_FIELDS) {
			this.renderFieldGroup(box, doc, paper, item, f);
		}
	},

	renderFieldGroup(box, doc, paper, item, field) {
		const wrap = this.el(doc, "div", "margin-bottom:6px;");
		const head = this.el(doc, "div", "font-size:11px;opacity:0.7;margin-bottom:2px;");
		head.textContent = field.label;
		wrap.appendChild(head);

		// 单值字段（核心问题）：一个点击即编辑的文本块
		if (field.kind === "line") {
			const cur = String(paper[field.key] || "").trim();
			const el = this.el(doc, "div",
				"font-size:11px;cursor:text;padding:2px 3px;border-radius:3px;"
				+ "white-space:pre-wrap;word-break:break-word;"
				+ (cur ? "" : "opacity:0.55;"),
				cur || "（空，点击输入）");
			el.addEventListener("click", () => {
				if (el._editing) {
					return;
				}
				el._editing = true;
				const ta = this.el(doc, "textarea",
					"width:100%;box-sizing:border-box;font:inherit;font-size:11px;padding:2px 3px;resize:vertical;");
				ta.rows = 3;
				ta.value = cur;
				el.replaceChildren(ta);
				try {
					ta.focus();
				}
				catch (e) {}
				let done = false;
				const finish = async (commit) => {
					if (done) {
						return;
					}
					done = true;
					el._editing = false;
					if (commit && String(ta.value).trim() !== cur) {
						await this.saveFieldItems(item, paper, field, [{ method: "", solution: String(ta.value).trim() }]);
					}
					else {
						el.textContent = cur || "（空，点击输入）";
					}
				};
				ta.addEventListener("keydown", (ev) => {
					if (ev.key === "Enter" && !ev.shiftKey) {
						ev.preventDefault();
						finish(true);
					}
					else if (ev.key === "Escape") {
						ev.preventDefault();
						finish(false);
					}
				});
				ta.addEventListener("blur", () => setTimeout(() => finish(true), 150));
			});
			wrap.appendChild(el);
			box.appendChild(wrap);
			return;
		}

		const human = this.parseItems(paper[field.key], field.kind);
		const ai = field.aiKey ? this.parseItems(paper[field.aiKey], field.kind) : [];

		// 人工条目（可编辑）
		const listEl = this.el(doc, "div", "", null, "zian-items");
		wrap.appendChild(listEl);
		const redraw = (items) => {
			listEl.replaceChildren();
			items.forEach((it, idx) => {
				listEl.appendChild(this.itemRow(doc, it, {
					onSave: async (text) => {
						const next = items.slice();
						next[idx] = { method: "", solution: text };
						await this.saveFieldItems(item, paper, field, next);
					},
					onEditPair: field.kind === "solution" ? async (method, solution) => {
						const next = items.slice();
						next[idx] = { method: method, solution: solution };
						await this.saveFieldItems(item, paper, field, next);
					} : null,
					onDelete: async () => {
						const next = items.slice();
						next.splice(idx, 1);
						await this.saveFieldItems(item, paper, field, next);
					},
				}));
			});
			if (!items.length) {
				listEl.appendChild(this.el(doc, "div", "font-size:11px;opacity:0.55;",
					"（空，点下方「＋ 添加一条」）"));
			}
		};
		redraw(human);

		{
			const add = this.el(doc, "span",
				"cursor:pointer;font-size:11px;opacity:0.8;text-decoration:underline;margin-top:2px;display:inline-block;",
				"＋ 添加一条");
			add.addEventListener("click", () => {
				const row = this.itemRow(doc, { method: "", solution: "" }, {
					startEditing: true,
					onSave: async (text) => {
						const next = human.concat([{ method: "", solution: text }]);
						await this.saveFieldItems(item, paper, field, next);
					},
					onEditPair: field.kind === "solution" ? async (method, solution) => {
						const next = human.concat([{ method: method, solution: solution }]);
						await this.saveFieldItems(item, paper, field, next);
					} : null,
					onDelete: async () => { redraw(human); },
					onCancelNew: () => { row.remove(); },
				});
				listEl.appendChild(row);
			});
			wrap.appendChild(add);
		}

		// AI 原始条目：只读、折叠展示（避免和人工条目混淆）
		if (ai.length && !(human.length && ai.length === human.length
				&& ai.every((x, i) => this.itemLabel(x) === this.itemLabel(human[i])))) {
			const det = this.el(doc, "div", "font-size:11px;opacity:0.75;margin-top:2px;", null, "zian-ai-items");
			det.appendChild(this.el(doc, "div", "opacity:0.8;",
				"AI 抽取值（只读，共 " + ai.length + " 条）："));
			for (const it of ai.slice(0, 12)) {
				det.appendChild(this.el(doc, "div", "padding-left:2px;", "· " + this.itemLabel(it)));
			}
			if (ai.length > 12) {
				det.appendChild(this.el(doc, "div", "padding-left:2px;opacity:0.7;",
					"…另有 " + (ai.length - 12) + " 条"));
			}
			wrap.appendChild(det);
		}
		box.appendChild(wrap);
	},

	/**
	 * 一条可编辑的条目。
	 *
	 * 点它 → 变成输入框（就是用户要的"点一下就能编辑"）；方法·方案用两个输入框
	 * （方法 / 方案各一个），保存时一起提交，避免"用冒号分隔"这种会丢信息的写法。
	 */
	itemRow(doc, it, handlers) {
		const h = handlers || {};
		const row = this.el(doc, "div",
			"display:flex;gap:6px;align-items:flex-start;font-size:11px;padding:1px 0;border-radius:3px;");
		const bullet = this.el(doc, "span", "opacity:0.5;flex:none;", "·");
		const textEl = this.el(doc, "span",
			"flex:1;word-break:break-word;cursor:text;padding:0 2px;border-radius:3px;",
			this.itemLabel(it) || "（空，点击输入）");
		const del = this.el(doc, "span",
			"cursor:pointer;opacity:0.45;flex:none;padding:0 2px;", "×");
		row.appendChild(bullet);
		row.appendChild(textEl);
		row.appendChild(del);

		const startEdit = () => {
			const editor = this.el(doc, "span", "flex:1;display:flex;gap:4px;align-items:flex-start;");
			const mk = (val, ph) => {
				const inp = this.el(doc, "input",
					"flex:1;min-width:40px;font:inherit;font-size:11px;padding:1px 3px;");
				inp.type = "text";
				inp.value = String(val || "");
				inp.placeholder = ph || "";
				return inp;
			};
			const isPair = typeof h.onEditPair === "function";
			const mIn = isPair ? mk(it.method, "方法") : null;
			const sIn = mk(it.solution, "内容");
			if (mIn) {
				editor.appendChild(mIn);
			}
			editor.appendChild(sIn);
			row.replaceChild(editor, textEl);
			try {
				sIn.focus();
			}
			catch (e) {}
			let done = false;
			const finish = async (commit) => {
				if (done) {
					return;
				}
				done = true;
				if (!commit) {
					if (typeof h.onCancelNew === "function") {
						h.onCancelNew();
						return;
					}
					row.replaceChild(textEl, editor);
					return;
				}
				const val = String(sIn.value || "").trim();
				const meth = mIn ? String(mIn.value || "").trim() : "";
				if (!val && !meth) {
					if (typeof h.onDelete === "function") {
						await h.onDelete();
					}
					return;
				}
				if (isPair) {
					await h.onEditPair(meth, val);
				}
				else {
					await h.onSave(val);
				}
			};
			for (const inp of [mIn, sIn].filter(Boolean)) {
				inp.addEventListener("keydown", (ev) => {
					if (ev.key === "Enter") {
						ev.preventDefault();
						finish(true);
					}
					else if (ev.key === "Escape") {
						ev.preventDefault();
						finish(false);
					}
				});
				inp.addEventListener("blur", () => {
					// 失焦即保存：用户点到别处通常就是"我改完了"
					setTimeout(() => finish(true), 150);
				});
			}
		};

		textEl.addEventListener("click", startEdit);
		del.addEventListener("click", async (ev) => {
			if (ev && ev.stopPropagation) {
				ev.stopPropagation();
			}
			if (typeof h.onDelete === "function") {
				await h.onDelete();
			}
		});
		if (h.startEditing) {
			setTimeout(startEdit, 0);
		}
		return row;
	},

	/**
	 * 保存一个字段的条目列表到自有库。
	 *
	 * 与老的 applyFieldEdit 的差别：这里写的是**整列**（条目列表的新状态），
	 * 而不是"某个文本值"——因为增删条目本质上就是在改整列。
	 * 保护措施不变：首次编辑前备份一次库（用户手打的字段没有第二份）。
	 */
	async saveFieldItems(item, paper, field, items) {
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			this.alert(Zotero.getMainWindow(), "这个条目还没有 key（未保存？），无法写库。");
			return { ok: false, reason: "no-item-key" };
		}
		if (!this.storeReady()) {
			this.alert(Zotero.getMainWindow(), "插件自有库不可用，改动没有保存。");
			return { ok: false, reason: "no-store" };
		}
		const value = this.serializeItems(items, field.kind);
		// 值没变就不写：编辑框失焦会触发一次保存（用户可能只是点开又点走），
		// 不比对的话每次点条目都会白写一遍库、还会更新 updated_at 并重画面板。
		const before = String((paper && paper[field.key]) || "");
		if (before === value) {
			return { ok: true, unchanged: true, items: (items || []).length };
		}
		try {
			await this.store.open();
			if (!this._fieldBackupDone) {
				this._fieldBackupDone = true;
				const bak = await this.store.backup(5);
				this.d("字段编辑前备份：" + (bak.ok ? bak.path : ("失败 " + bak.error)));
			}
			await this.store.upsertPaper(itemKey, { [field.key]: value });
		}
		catch (e) {
			const msg = (e && e.message) ? e.message : String(e);
			this.d("字段写入失败 " + field.col + " " + itemKey + ": " + msg);
			this.flushDiag();
			this.alert(Zotero.getMainWindow(), "保存失败：" + msg);
			return { ok: false, reason: msg };
		}
		// 本地快照 + 重画（列表已经由调用方按新数组重画，这里只同步快照与状态行）
		if (paper) {
			paper[field.key] = value;
		}
		this.d("字段已保存 " + field.col + " item=" + itemKey + " 条目数=" + (items || []).length);
		this.flushDiag();
		await this.repaintCurrent(item, { keepFields: true });
		return { ok: true, items: (items || []).length };
	},

	/** 用最近一次渲染的参数重画面板（改了库里的东西之后必须走这条路，缓存也要失效） */
	async repaintCurrent(item, opts) {
		try {
			this._cache.delete(this.summaryCacheKey(item));
		}
		catch (e) {}
		const last = this._lastRender;
		if (last && last.item && last.item.id === item.id) {
			await this.renderContent(last);
		}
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
			bits.push(this.isFullTextSource(stats.source) ? "基于全文" : "仅标题+摘要");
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
		// 记下这次渲染的入参：生成总结 / 改字段之后要**用同一套参数重画**（见 repaintCurrent）
		this._lastRender = { body, doc, item, setSectionSummary };
		if (!this.inScope(item)) {
			// 出了作用域文件夹就不作用
			this.setText(body, ".zian-match", "不在 ZIAN-Papers 作用域文件夹内");
			this.clear(body, ".zian-meta");
			this.clear(body, ".zian-fields");
			this.clear(body, ".zian-stats");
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
			this.clear(body, ".zian-meta");
			this.clear(body, ".zian-fields");
			this.clear(body, ".zian-stats");
			this.flushDiag();
			return;
		}

		this._cache.set(cacheKey, { ts: Date.now(), data });
		await this.paint({ body, doc, item, setSectionSummary }, data);
	},

	async paint({ body, doc, item, setSectionSummary }, data) {
		const { found, cards, folders } = data;
		const paper = found.paper;

		// 题录（标题/作者/年份·来源/引用/主题）
		this.renderMeta(body, doc, paper, item);

		// 匹配状态行
		this.setText(body, ".zian-match", paper
			? ("数据来源：" + found.via + (paper.summary ? "" : "（这篇还没有 AI 总结）"))
			: ("自有库与论文池里都没有这篇：" + found.via));
		// 库没起来时必须说清楚：否则用户改了字段会以为保存了
		this.setText(body, ".zian-syncstatus", this.storeReady() ? ""
			: "⚠ 插件自有库不可用（字段无法保存）。见诊断文件 zian-diag.json 里的 [zian-store] 行。");

		// ZIAN 字段（逐条展示、点击即改）
		this.renderFields(body, doc, paper, item);

		// 结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集）
		this.renderStats(body, doc, paper);

		// 主题卡片那一整块已按用户要求撤掉：主题现在只作为题录里的一行出现，
		// 主题趋势与数据集统计改到上方横栏的按钮里看（见 openThemeView）。
		// 但 folders / cards 仍然要算 —— 子笔记里用到它们（主题（文件夹路径）与主题分析卡片）。
		const summaryBit = [];
		for (const c of (cards || [])) {
			if (c.count != null) {
				summaryBit.push(c.count + " 篇 · " + c.theme);
			}
		}

		if (typeof setSectionSummary === "function") {
			const themes = this.computeThemes(item);
			setSectionSummary(themes.length ? themes[0] : (paper ? "已收录" : "未收录"));
		}

		// 笔记同步：autoNote=true（默认）时每次打开/切换论文都自动写入。
		// 写入是幂等的（内容相同返回 unchanged），所以不需要手动触发按钮。
		if (item && this.pref("autoNote", true)) {
			await this.syncNote(item, data, cards, {});
		}
	},

	/** 面板渲染缓存的键（生成总结后要按它失效缓存，否则面板还是旧内容） */
	summaryCacheKey(item) {
		return item.id + "|" + (item.dateModified || "");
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
	 * 为什么必须：`renderMath` 是在**已转义过的 HTML** 上工作的，所以从里面取出来的
	 * LaTeX 已经被转义（`>` → `&gt;`、`&` → `&amp;`）。要拿去给 KaTeX 与作判据的
	 * 正则用，就得先是原始字符。
	 *
	 * ⚠️ 2026-10-04 更正一处**旧误解**：这里曾写着"实测（note_probe.js）KaTeX 拿到
	 * `&gt;` 会静默失败"。那个依据只是 note_probe.js 对生成串做静态检查，**从没在
	 * Zotero 里实测过**。按 Zotero 笔记编辑器的真实现（omni.ja → resource/note-editor/
	 * editor.js）：`math_inline`/`math_display` 取公式用的是
	 * `parseDOM.getContent = e.textContent`，DOM 会把实体解码回原始字符再交给 KaTeX——
	 * 也就是说**实体转义是安全的**。
	 * 而"为了避开这个假问题把 `<` 原样写回 HTML"恰恰是真的 bug：LaTeX 里的 `<T_{window}`
	 * 会被浏览器当成标签起始，吃掉后面的 `</pre>`，让整篇笔记后文都落进那一条公式。
	 * 所以现在的规矩是：**给 KaTeX 的用还原后的原文（内存里），写回 HTML 的必须转义。**
	 *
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
			//
			// 2026-10-04 改：`mathInline` 的产物**先抠成占位符**再统一转义。
			// 旧写法在末尾对整个字符串又 escapeMathHTML 一次，把 mathInline 已经转义好的
			// 正文二次转义（`&lt;` → `&amp;lt;`，`a<b` 这类公式会显示成 `&lt;`）。
			// 现在：公式产物走占位符（不再被碰），只有"文本段里剩下的裸文本"被转义一次。
			const frags = [];
			const put = (frag) => {
				frags.push(frag);
				return "\u0002H" + (frags.length - 1) + "\u0002";
			};
			s = this.mapTextSegments(s, (seg) => {
				let t = this.unescapeHTML(seg);
				t = t.replace(/\\\[([\s\S]+?)\\\]/g, (m, a) => put(this.mathInline(a, 0)));
				t = t.replace(/\$\$([\s\S]+?)\$\$/g, (m, a) => put(this.mathInline(a, 0)));
				t = t.replace(/\\\(([\s\S]+?)\\\)/g, (m, a) => put(this.mathInline(a, 0)));
				// 不像公式的 `$…$`（如 `$5 元`）：**原样留着**，交给下面的
				// escapeMathHTML 统一转义。早先这里自己 escapeHTML 了一次，
				// 于是又被 escapeMathHTML 转义第二次 → 笔记里显示成 `&lt;`（踩过）。
				// 匹配式与 native 模式共用 INLINE_MATH_RE（正文不许含 `$`、不许跨行、
				// 允许单字符 —— 否则 `$b$` 会一路吞到下一个公式，见那里的注释）。
				t = t.replace(this.INLINE_MATH_RE, (m, a) =>
					((this.isMathLike(a) && a.indexOf("\u0002") < 0)
						? put(this.mathInline(a, 0)) : m));
				t = this.mathLoose(t);
				t = this.escapeMathHTML(t);
				return t.replace(/\u0002H(\d+)\u0002/g, (m, i) =>
					(frags[Number(i)] === undefined ? m : frags[Number(i)]));
			});
			return s;
		}

		const keep = [];
		const stash = (latex, block) => {
			// 关键：KaTeX 要的是**原始** LaTeX，而这里的 latex 来自已转义的 HTML。
			// 不还原的话，`\alpha > \beta` 会以 `\alpha &gt; \beta` 进入 KaTeX。
			//
			// 注意（2026-10-04 更正）：还原成原始字符**只在内存里**成立，写回 HTML 时
			// 必须再转义一次（见下面套节点那段）。曾经认为"KaTeX 拿到 &gt; 会静默失败"，
			// 依据是 note_probe.js 的静态串检查、并没有在 Zotero 里实测；按 editor.js 的
			// `parseDOM.getContent = e.textContent`，实体在进 KaTeX 前就被 DOM 解码回原字符，
			// 所以转义是安全的 —— 而不转义会让 LaTeX 里的 `<` 直接破坏笔记结构。
			keep.push({ latex: this.unescapeHTML(String(latex)).trim(), block: !!block });
			return "@@ZIANMATH" + (keep.length - 1) + "@@";
		};

		// 公式定界符只在**同一个文本段内**匹配（不跨标签、不跨块级公式占位符）。
		// 旧写法把正则跑在整段 HTML 上，`[\s\S]{0,200}?` 能跨过 `</p>`、`<pre>`、`@@ZIANMATHn@@`：
		// summary 里一个漏写的 `$` 就足以让「`</p>@@ZIANMATH0@@<p>`」整段被吃进公式，
		// 结果是公式变成一句中文、真公式被顶掉、占位符字面量留在笔记里（8 篇笔记中招）。
		s = this.mapTextSegments(s, (seg) => {
			let t = seg.replace(/\\\[([\s\S]+?)\\\]/g, (m, a) => stash(a, true));
			t = t.replace(/\$\$([\s\S]{1,400}?)\$\$/g, (m, a) => stash(a, true));
			t = t.replace(/\\\(([\s\S]+?)\\\)/g, (m, a) => stash(a, false));
			t = t.replace(this.INLINE_MATH_RE, (m, a) =>
				((this.isMathLike(a) && a.indexOf("@@ZIAN") < 0) ? stash(a, false) : m));
			// 没有定界符的裸 LaTeX 仍然收敛一下，免得满屏反斜杠
			return this.mathLoose(t);
		});

		// 套成 KaTeX 节点。LaTeX 一律**转义后**写进 HTML：
		// 不转义时 `|\tau_i-\tau_k|<T_{window}` 里的 `<T` 会被浏览器当成标签起始，
		// 把紧跟其后的 `</pre>` 一起吃成一个伪元素 —— 那个 pre.math 从此不闭合，
		// 整篇笔记剩下的内容全落进这一条公式（实测 41 篇中招，FadeMem 那篇第 5–8 节全没了）。
		s = s.replace(/@@ZIANMATH(\d+)@@/g, (m, i) => {
			const k = keep[Number(i)];
			if (!k || !k.latex) {
				return m;
			}
			// 明显坏掉的 LaTeX（模型写错，渲染器修不了）不做成 KaTeX 节点：
			// 做成节点后 Zotero 会在笔记里渲染出一行红色的 "KaTeX parse error: …"，
			// 反而不如老实显示源码。见 mathLooksBroken 的注释。
			const broken = this.mathLooksBroken(k.latex);
			if (broken) {
				this.d("公式跳过 KaTeX（" + broken + "）：" + k.latex.slice(0, 80));
				return this.escapeHTML(k.latex);
			}
			const tex = this.escapeHTML(k.latex);
			return k.block
				? '<pre class="math">$$' + tex + '$$</pre>'
				: '<span class="math">$' + tex + '$</span>';
		});

		// pre.math 是块级节点，不能待在 <p> 里：只把**真的被段落包住**的摘出来
		s = this.splitBlockMathFromParagraphs(s);
		return s;
	},

	/**
	 * 把 HTML 切成 [文本, 标签, 文本, 标签, …]，只把 fn 作用在**文本段**上。
	 *
	 * 为什么需要（2026-10-04，两起真实事故的共同根因）：公式定界符原本在整段 HTML 上做
	 * 正则替换，而 `[\s\S]` 把标签、块级公式占位符也当成普通字符，于是"公式"可以横跨
	 * `</p>` 与 `@@ZIANMATHn@@`，把一段结构吃进公式里。按标签切开之后，匹配范围天然被
	 * 限制在"同一个元素的同一段文本"内 —— 跨块匹配从结构上不可能发生。
	 *
	 * 前提：入参是**已经转义过的 HTML**（mdToHTML 的输出满足；正文里的 `<` 都是 `&lt;`），
	 * 所以 `<…>` 只可能是我们自己生成的标签。
	 */
	mapTextSegments(html, fn) {
		return String(html == null ? "" : html)
			.split(/(<[^>]*>)/)
			.map((part, i) => (i % 2 ? part : fn(part)))
			.join("");
	},

	/**
	 * 把**被 `<p>` 包住**的块级公式摘出来成独立块（PM 的 paragraph 只收行内节点）。
	 *
	 * 旧实现是一条 `<p>([\s\S]*?)<pre class="math">([\s\S]*?)<\/pre>([\s\S]*?)<\/p>`：
	 * 三处 `[\s\S]*?` 会把**前一段的 `</p>`** 吃进第一组、把**后一段的 `<p>`** 吃进第三组，
	 * 然后各自再补一层标签 —— 于是每出现一次块级公式就多吐一对 `</p></p>` / `<p><p>`，
	 * 段落边界整体错位（实测 167 篇笔记带着这个痕迹）。现在严格按 `<p>…</p>` 配对，
	 * 段内再按公式块切分，一个标签都不会多出。
	 */
	splitBlockMathFromParagraphs(html) {
		return String(html == null ? "" : html).replace(/<p>([\s\S]*?)<\/p>/g, (whole, inner) => {
			if (inner.indexOf('<pre class="math">') < 0) {
				return whole;   // 常态：段落里没有块级公式，原样返回
			}
			const parts = inner.split(/(<pre class="math">[\s\S]*?<\/pre>)/);
			let out = "";
			for (let i = 0; i < parts.length; i += 1) {
				const piece = parts[i];
				if (!piece) {
					continue;
				}
				out += (i % 2) ? piece : ("<p>" + piece + "</p>");
			}
			return out;
		});
	},

	/**
	 * 行内公式 `$...$` 的匹配式（native 与 text 两条路都用它）。
	 *
	 * 为什么长这样（2026-10-04，全库 8015 个公式节点里查出 121 个 KaTeX 解析失败）：
	 *
	 * 旧式是 `\$([^\s$][\s\S]{0,200}?[^\s$])\$` —— 中间那段 `[\s\S]` **允许含 `$`**，而且
	 * 首尾各要一个字符，于是**单字符公式 `$b$` / `$t$` / `$f$` 根本匹配不上**（凑不满两个字符）。
	 * 结果正则在 `$b$` 位置失败后向后扩张，一路吞到下一个能收尾的 `$`，把中间的中文散文和
	 * 后一个公式整个咬进同一个公式节点：
	 *
	 *     `… 树宽 $b$ 为块数）；Semantic Search $O(\log n + k)$ …`
	 *     → `<span class="math">$b$ 为块数）；Semantic Search $O(\log n + k)$</span>`
	 *
	 * KaTeX 拿到这段就会报 `Can't use function '$' in math mode`，笔记里出现红色 parse error
	 * （实测 63 篇笔记、121 处，其中 82 处正是"单字母 + $ + 空格"这个签名）。
	 *
	 * 现在：**正文里不许有 `$`、不许跨行**，并且允许单字符正文（可选的分组兜住多字符）。
	 * 金额不会被误伤：右定界符必须紧跟在一个非空格字符后面，`成本 $5 元 … $` 这类匹配不上。
	 */
	INLINE_MATH_RE: /\$([^\s$](?:[^$\n]{0,198}?[^\s$])?)\$/g,

	/**
	 * 判断 LaTeX 是否**明显**坏了 —— 坏了就不做成 KaTeX 节点。
	 *
	 * 为什么要有：做成 `<span class="math">` 之后 KaTeX 解析失败会在笔记里渲染成红色的
	 * `KaTeX parse error: …`，比直接显示源码更吓人；而这类坏公式来自**模型本身**
	 * （实测全库 2 处：一个多写了一个 `}`、一个行尾留了孤立 `\`），渲染器修不了内容，
	 * 只能选择"退化成文本 + 记一条诊断"，同时让提示词要求模型别再写坏。
	 *
	 * 判据只查**结构性**错误，避免把合法公式误判：
	 *   · 正文里还有 `$`（定界符已被剥掉，剩下的 `$` 一定是多余的）
	 *   · 花括号不配平（先把 `\{` / `\}` 这类转义去掉再数）
	 *   · 行尾有奇数个反斜杠（`\\` 是换行，合法；单个 `\` 是残句）
	 *   · `\begin{env}` 与 `\end{env}` 数量不一致
	 */
	mathLooksBroken(tex) {
		const s = String(tex == null ? "" : tex);
		if (s.indexOf("$") >= 0) {
			return "正文里还有 $";
		}
		const noEsc = s.replace(/\\[{}]/g, "");
		const open = (noEsc.match(/\{/g) || []).length;
		const close = (noEsc.match(/\}/g) || []).length;
		if (open !== close) {
			return "花括号不配平(" + open + "/" + close + ")";
		}
		const tail = /\\+$/.exec(s);
		if (tail && tail[0].length % 2 === 1) {
			return "行尾孤立的反斜杠";
		}
		const begins = (s.match(/\\begin\s*\{/g) || []).length;
		const ends = (s.match(/\\end\s*\{/g) || []).length;
		if (begins !== ends) {
			return "\\begin/\\end 不配对(" + begins + "/" + ends + ")";
		}
		return "";
	},

	/** 判断一段文本是否像 LaTeX（用于区分 $5 元 与 $x^2$） */
	isMathLike(a) {
		const s = String(a == null ? "" : a);
		// 单个 ASCII 字母也算公式：`$b$` `$t$` `$f$` `$m$` 在 ZIAN 的总结里极常见
		//（实测 82 处），旧判据把它们当"不像公式"，于是既渲染不出来、又把后面那段文字
		// 一起咬进公式（见 INLINE_MATH_RE 的注释）。金额仍安全：正则要求右定界符紧跟
		// 非空格字符，`$5` 这种数字也不在这个分支里。
		if (/^[A-Za-z]$/.test(s)) {
			return true;
		}
		return /[\\^_{}]|frac|sqrt|sum|prod|int|alpha|beta|gamma|delta|theta|lambda|sigma|phi|pi|mu|tau|leq|geq|times|cdot/.test(s);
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
				src.push(this.isFullTextSource(paper.stats.source) ? "基于全文抽取" : "基于标题+摘要抽取");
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
	 * 把某篇的笔记**立刻**刷成库里的当前内容（总结/抽取刚落库时调用）。
	 *
	 * 为什么必须有这个入口：笔记原来只在**面板渲染**（在 Zotero 里点开某篇论文）时才写。
	 * 于是"重新总结"这件事在库里生效了、在笔记里没生效 —— 而用户看的多半是笔记
	 *（点开**笔记**不会触发论文面板渲染，也就不会触发那条自动写笔记的路）。
	 *
	 * 2026-10-02 实测后果：被插件重做过全文总结的 54 篇，笔记 **54/54 全是旧的**
	 * （里面还写着"摘要未给出内部模块…"），用户据此以为"AI 总结只读了摘要"。
	 *
	 * 返回 "created" / "updated" / "unchanged"；出错返回 null。
	 * **绝不抛错**：刷新笔记失败不能影响"总结已落库"这件事。
	 */
	async refreshNote(item) {
		const who = (item && (item.key || item.id)) || "?";
		try {
			if (!item || (typeof item.isRegularItem === "function" && !item.isRegularItem())) {
				return null;
			}
			// 面板渲染缓存必须先失效：否则用户下次点开这篇时，paint 会拿缓存里的旧 data
			// 把刚刷新的笔记又写回去（缓存键是 item.id + dateModified）。
			try {
				this._cache.delete(this.summaryCacheKey(item));
			}
			catch (e) {}
			const found = await this.findPaper(item);
			const tc = await this.themeCardsFor(item, found && found.paper);
			const data = {
				found: found,
				inScope: this.inScope(item),
				folders: tc.folders,
				cards: tc.cards,
			};
			const how = await this.syncNote(item, data, tc.cards, {});
			this.d("刷新笔记（总结后）：" + how + " item=" + who);
			return how;
		}
		catch (e) {
			this.d("刷新笔记（总结后）失败 item=" + who + ": " + ((e && e.message) ? e.message : e));
			return null;
		}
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

	/** 取作用域内全部论文条目 */
	async collectScopeItems() {
		const root = await this.resolveScopeAsync();
		if (!root) {
			return [];
		}
		return await this.collectItemsIn(this.scopeIDs(root) || []);
	},

	/**
	 * 取「给定这些集合」里的全部常规条目（去重）。
	 *
	 * 为什么要单独一个方法：横栏的 AI 总结按钮作用域是"当前打开的主题区域"，
	 * 也就是选中的那个文件夹及其子文件夹（见 zian-ui.js 的 batchTargets），
	 * 而 collectScopeItems 只覆盖整个作用域。两者共用这一段取条目的逻辑，避免两套写法走样。
	 */
	async collectItemsIn(cids) {
		const out = [];
		const seen = new Set();
		for (const cid of (cids || [])) {
			try {
				const c = this.col(cid) || await Zotero.Collections.getAsync(cid);
				if (!c) {
					continue;
				}
				for (const kid of (c.getChildItems() || [])) {
					const it = (typeof kid === "object" && kid) ? kid : Zotero.Items.get(kid);
					if (it && !it.deleted && typeof it.isRegularItem === "function"
						&& it.isRegularItem() && !seen.has(it.id)) {
						seen.add(it.id);
						out.push(it);
					}
				}
			}
			catch (e) {}
		}
		return out;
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

	/**
	 * 插件自己的数据目录：**统一放在 Zotero 数据目录下**，不放 C 盘 profile。
	 *
	 * 为什么（2026-09-28 用户要求）：「下载副本或者任何的中间产物不要存到C盘，
	 * 存在D盘的一个区域即可」。之前 zian-pdf / zian-agent-tmp / 桥接 json / 诊断文件
	 * 都写在 profile（= C:\Users\hp\AppData\Roaming\...），一次批量总结能往 C 盘写几百 MB。
	 *
	 * 现在全部落在 `<Zotero 数据目录>/zian/`（本机 = `D:\zotero_data\zian`）——
	 * 与插件自有库 `zian-store.sqlite` 同一处，用户找东西只有一个地方。
	 * 拿不到数据目录时退回 profile（宁可临时写到 C 盘，也不能让功能直接失效），并如实记日志。
	 */
	dataPath(name) {
		let base = "";
		try {
			base = (Zotero.DataDirectory && Zotero.DataDirectory.dir) || "";
		}
		catch (e) {
			base = "";
		}
		if (base) {
			return this.joinPath(this.joinPath(base, "zian"), name);
		}
		this.d("拿不到 Zotero 数据目录，临时退回 profile：" + name);
		return this.externalPath(name);
	},

	/** profile 目录下的文件（只留给"插件脚本/后端桥接"这类历史路径用，业务中间产物走 dataPath） */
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
	 * 跑一次外部进程，取回 **stdout + stderr + 真实退出码**（带超时）。
	 *
	 * ⚠️ 2026-09-28 的教训（用户实测：批量 3 篇全报「cbc 退出码 0，输出为空」，36 毫秒返回）：
	 * 这里原来用的是 `Zotero.Utilities.Internal.subprocess()`，而它**只返回 stdout 的字符串**
	 * （见 omni.ja 的 `xpcom/utilities_internal.js`：它只 `proc.stdout.readString()` 循环后 return），
	 * **既不返回退出码、也不给你 stderr**。于是：
	 *   · 我在代码里把 `code` 写死成 0 —— 那句"退出码 0"是假的；
	 *   · cbc.cmd 真正的报错（写在 stderr 上）被整段丢掉，只剩"输出为空"这种没法排查的信息。
	 * 现在直接用 Gecko 的 `Subprocess.sys.mjs`：显式开 stdout/stderr 两个管道、stdin 直接 ignore
	 * （cbc 不需要），并且读回**真实 exitCode**。
	 *
	 * 两个管道必须**并发读**：只读一个的话，另一个管道写满缓冲区就死锁（--help 就有 12 KB）。
	 *
	 * 超时只能"不再等"，杀不掉进程 —— 所以超时信息里带上"进程可能还在跑"，
	 * 不假装已经终止（假装的后果是用户重复点，跑出好几份重复任务）。
	 */
	async runProcess(exe, args, timeoutMs) {
		const job = this._runProcessReal(exe, args)
			.catch((e) => ({ code: -1, out: "",
				err: "启动失败：" + ((e && e.message) ? e.message : e) }));
		let timer = null;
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

	/** 真正把子进程跑起来（stdout/stderr 双管道 + 真实退出码） */
	async _runProcessReal(exe, args) {
		let Subprocess = null;
		try {
			Subprocess = ChromeUtils.importESModule("resource://gre/modules/Subprocess.sys.mjs").Subprocess;
		}
		catch (e) {
			Subprocess = null;
		}
		if (!Subprocess || typeof Subprocess.call !== "function") {
			// 老接口兜底：拿不到 stderr / 退出码，必须**如实说明**，不能再假装 code=0
			const Internal = (Zotero.Utilities && Zotero.Utilities.Internal) || null;
			if (!Internal || typeof Internal.subprocess !== "function") {
				return { code: -1, out: "", err: "Subprocess 与 Zotero.Utilities.Internal 都不可用" };
			}
			const out = await Internal.subprocess(exe, args);
			return { code: -1, out: String(out == null ? "" : out),
				err: "（旧接口：拿不到 stderr 与退出码，无法判断进程是否真的成功）" };
		}
		const proc = await Subprocess.call({
			command: exe,
			arguments: args,
			stdin: "ignore",
			stdout: "pipe",
			stderr: "pipe",
		});
		let out = "";
		let err = "";
		const drain = async (stream, push) => {
			let s;
			while ((s = await stream.readString())) {
				push(s);
			}
		};
		await Promise.all([
			drain(proc.stdout, (s) => { out += s; }),
			drain(proc.stderr, (s) => { err += s; }),
		]);
		const { exitCode } = await proc.wait();
		return { code: (typeof exitCode === "number") ? exitCode : -1, out: out, err: err };
	},

	/**
	 * 零额度通道自检：跑 `cbc --version`（不调用模型、不花额度），把
	 * **stdout / stderr / 真实退出码 / 耗时** 写进诊断文件。
	 *
	 * 为什么值得有：cbc 这条路以前是"花额度才知道通不通"。而 `--version` 只 1 秒、
	 * 不花额度，却能一次性验证「能不能启动、能不能收 stdout、stderr 有没有报错」。
	 */
	async testCbcChannel() {
		const cbc = this.cbcExe();
		const t0 = Date.now();
		if (!(await this.fileExists(cbc))) {
			const msg = "找不到 cbc：" + cbc;
			this.d("[cbc 自检] 失败：" + msg);
			return { ok: false, error: msg };
		}
		const r = await this.runProcess(cbc, ["--version"], 60000);
		const out = String(r.out || "").trim();
		const err = String(r.err || "").trim();
		this.d("[cbc 自检 1/2] cbc=" + cbc + " 退出码=" + r.code + "，stdout="
			+ JSON.stringify(out.slice(0, 60)) + "，stderr="
			+ (err ? JSON.stringify(err.slice(0, 200)) : "(空)"));
		// ② **失败路径也要看得见**：故意给一个不存在的参数，应当非零退出且 stderr 有话说。
		//    用户遇到的"退出码 0、输出为空"就是因为旧接口把 stderr 丢了 ——
		//    这一条保证以后任何失败都留有可读原因（零额度：这一步走不到模型）。
		const bad = await this.runProcess(cbc, ["-p", "--this-flag-does-not-exist", "x"], 60000);
		const bErr = String(bad.err || "").trim();
		this.d("[cbc 自检 2/2] 故意用错参数 → 退出码=" + bad.code + "，stderr="
			+ (bErr ? JSON.stringify(bErr.slice(0, 200)) : "(空)"));
		// ③ 大输出也要收全：`--help` 有 12.8 KB，和一次真实八点总结的输出量级相当。
		//    （管道读不干净会截断成半篇，那种失败最难发现 —— 格式校验会报"缺小节"。）
		const big = await this.runProcess(cbc, ["--help"], 60000);
		const bigLen = String(big.out || "").length;
		this.d("[cbc 自检 3/3] --help 输出 " + bigLen + " 字符（退出码 " + big.code
			+ "）—— 用来确认管道不会截断大输出");
		const secs = Math.round((Date.now() - t0) / 1000);
		const ok = (r.code === 0) && !!out && (bad.code !== 0) && !!bErr
			&& big.code === 0 && bigLen >= 10000;
		if (ok) {
			this.d("[cbc 自检] 结论：通道正常（能启动、能收 stdout、失败也看得见），耗时 "
				+ secs + "s");
		}
		else {
			const why = [];
			if (r.code !== 0 || !out) {
				why.push("启动/输出异常（退出码 " + r.code + (out ? "" : "，stdout 为空")
					+ (err ? "，stderr=" + err.slice(0, 120) : "") + "）");
			}
			if (bad.code === 0 || !bErr) {
				why.push("失败信息收不到（出错时退出码=" + bad.code + "，stderr="
					+ (bErr ? "有" : "空") + "）");
			}
			if (big.code !== 0 || bigLen < 10000) {
				why.push("大输出被截断（--help 只收到 " + bigLen + " 字符，应 ≥ 10000）");
			}
			this.d("[cbc 自检] 结论：通道**不正常** —— " + why.join("；")
				+ "。这就是「AI 总结」会秒退报错的原因。");
		}
		return { ok: ok, code: r.code, out: out, stderr: err,
			badCode: bad.code, badStderr: bErr, bigLen: bigLen, secs: secs };
	},

	/**
	 * 清理"我自己下载出来的重复 PDF 附件"与中转副本。
	 *
	 * 背景（2026-09-28）：批量失败后我没清理，3 篇论文各挂了 2 份 PDF（用户自己发现的），
	 * D 盘中转目录还留着 26 MB。用户的批评是对的：跑完（尤其失败）就该收拾自己产生的东西。
	 *
	 * 两条实现约束（都有实测原因）：
	 *   1. **只用已经核对过存在的 item API**（`Zotero.Items.getByLibraryAndKey` / `getAttachments`
	 *      / `eraseTx`）。第一版用 `Zotero.DB.queryAsync` 扫附件表，结果**整个任务静默挂住**
	 *      （日志停在"一次性任务：清理…"，连收尾的 flush 都没有）—— 不再走那条路。
	 *   2. **必须能被超时打断**：无论卡在哪一步，都不能让用户的界面动作永远等下去（见下面的 race）。
	 *
	 * 只碰自己下载的那批：文件名必须是 `<条目key>-<13位时间戳>-<序号>.pdf`。
	 * 用户自己的 PDF、不符合该模式的附件一律不动。同一父条目下留**最早一份**，其余视为重复删除。
	 */
	async cleanupPdfDupes() {
		const res = { scanned: 0, items: 0, groups: 0, erased: [], kept: [],
			filesRemoved: [], filesKept: [], errors: [], timedOut: false };
		const PAT = /-(\d{10,})-(\d+)\.pdf$/i;
		const msg = (e) => ((e && e.message) ? e.message : String(e));
		const t0 = Date.now();
		const work = (async () => {
			// ── ① 候选条目：自有库里的全部论文 key ∪ 中转目录里文件名带出来的 key
			const keys = new Set();
			try {
				const papers = await this.store.allPapers();
				for (const p of (papers || [])) {
					const k = p && (p.key || p.itemKey);
					if (k) {
						keys.add(String(k));
					}
				}
			}
			catch (e) {
				res.errors.push("读自有库论文清单失败：" + msg(e));
			}
			const dir = this.dataPath("pdf");
			let files = [];
			try {
				if (dir && await this.fileExists(dir)) {
					files = (await IOUtils.getChildren(dir)).map((p) => String(p));
				}
			}
			catch (e) {
				res.errors.push("列中转目录失败：" + msg(e));
			}
			for (const p of files) {
				const base = p.split(/[\\/]/).pop();
				if (PAT.test(base)) {
					keys.add(base.replace(PAT, ""));
				}
			}
			this.d("[清理] 候选条目 " + keys.size + " 个，中转文件 " + files.length + " 个，开始扫描");
			const libID = Zotero.Libraries.userLibraryID;

			// ── ② 每个条目：把自己下载的 PDF 按时间排序，留最早一份
			for (const key of keys) {
				let item = null;
				try {
					item = Zotero.Items.getByLibraryAndKey(libID, key);
				}
				catch (e) {
					item = null;
				}
				if (!item || !item.id) {
					continue;
				}
				res.items++;
				const mine = [];
				for (const aid of (item.getAttachments ? item.getAttachments() : [])) {
					const att = Zotero.Items.get(aid);
					if (!att || !att.isPDFAttachment || !att.isPDFAttachment()) {
						continue;
					}
					res.scanned++;
					const path = String(att.attachmentPath || "");
					if (!PAT.test(path)) {
						continue;   // 不是我们下载的，绝不动
					}
					mine.push({ att: att, path: path, added: String(att.dateAdded || "") });
				}
				if (mine.length < 2) {
					continue;
				}
				res.groups++;
				mine.sort((a, b) => a.added.localeCompare(b.added));
				res.kept.push({ parent: item.id, itemID: mine[0].att.id, path: mine[0].path });
				for (const dup of mine.slice(1)) {
					try {
						const id = dup.att.id;
						await dup.att.eraseTx();
						res.erased.push({ parent: item.id, itemID: id, path: dup.path });
						this.d("[清理] 删掉重复 PDF 附件 #" + id + "（" + dup.path
							+ "）；条目 " + key + " 保留 #" + mine[0].att.id);
					}
					catch (e) {
						res.errors.push("删附件 #" + dup.att.id + " 失败：" + msg(e));
					}
				}
			}

			// ── ③ 中转副本：条目一旦还挂着 PDF，这份中转就是多余的
			for (const p of files) {
				const base = p.split(/[\\/]/).pop();
				if (!PAT.test(base)) {
					res.filesKept.push(base);
					continue;
				}
				const key = base.replace(PAT, "");
				let hasPdf = false;
				try {
					hasPdf = await this.itemHasPdf(Zotero.Items.getByLibraryAndKey(libID, key));
				}
				catch (e) {}
				if (hasPdf) {
					try {
						await IOUtils.remove(p);
						res.filesRemoved.push(base);
					}
					catch (e) {
						res.errors.push("删中转副本失败（" + base + "）：" + msg(e));
					}
				}
				else {
					res.filesKept.push(base);
				}
			}
			return res;
		})();
		// 超时保护：卡住也必须结束（第一版就是静默挂住，用户什么都看不到）
		const timeout = new Promise((resolve) => setTimeout(() => {
			res.timedOut = true;
			resolve(res);
		}, 60000));
		const out = await Promise.race([work, timeout]).catch((e) => {
			res.errors.push("清理异常：" + msg(e));
			return res;
		});
		this.d("[清理] 结果：条目 " + (out.items || 0) + " 个、扫过 PDF 附件 " + (out.scanned || 0)
			+ " 个，重复组 " + (out.groups || 0) + "，删重复附件 " + out.erased.length
			+ " 个，删中转副本 " + out.filesRemoved.length + " 个，耗时 "
			+ Math.round((Date.now() - t0) / 1000) + "s"
			+ (out.timedOut ? "（**超时中断**，可能还没跑完）" : "")
			+ (out.errors.length ? ("，错误 " + out.errors.length + "：" + out.errors.slice(0, 3).join("；")) : ""));
		return out;
	},

	/** 条目下是否挂着 PDF 附件（清理中转副本时用） */
	async itemHasPdf(item) {
		try {
			if (!item || !item.id) {
				return false;
			}
			for (const id of (item.getAttachments ? item.getAttachments() : [])) {
				const att = Zotero.Items.get(id);
				if (att && att.isPDFAttachment && att.isPDFAttachment()) {
					return true;
				}
			}
		}
		catch (e) {}
		return false;
	},


	/**
	 * 「测试当前模型与推理强度」：用**当前设置**真跑一次最小调用（1 次额度，约 10~30 秒），
	 * 把**实际生效的东西**写进诊断：真实模型名、思考 token 数、api 耗时、返回内容。
	 *
	 * 为什么值得有：cbc 不暴露"默认推理强度"，也不告诉你它到底用了哪个模型 ——
	 * 只有 `--output-format json` 的返回里有 `providerData.model` 与
	 * `rawUsage.completion_tokens_details.reasoning_tokens`。改完设置跑一次就能确认生效。
	 */
	async probeModelSetup() {
		const agent = this.agent;
		if (!agent) {
			return { ok: false, error: "AI 通道未加载（zian-agent.js）" };
		}
		const cbc = this.cbcExe();
		if (!(await this.fileExists(cbc))) {
			return { ok: false, error: "找不到 cbc：" + cbc };
		}
		// 极小的系统提示词 + 极短提示：只为看"谁在回答、想了多少"
		const dir = this.dataPath("tmp");
		try {
			await IOUtils.makeDirectory(dir, { ignoreExisting: true, createAncestors: true });
		}
		catch (e) {}
		const sysFile = this.joinPath(dir, "probe-" + Date.now() + ".txt");
		try {
			await IOUtils.writeUTF8(sysFile, "你是测试助手。严格按用户要求回答。\n");
		}
		catch (e) {
			return { ok: false, error: "写探针提示词文件失败：" + e };
		}
		const extras = agent.cbcModelArgs(this);
		const args = ["/c", cbc, "-p", "--tools=", "--max-turns", "1",
			"--no-session-persistence", "--output-format", "json"].concat(extras)
			.concat(["--system-prompt-file", sysFile, "只回复一个数字：1+1 等于几？"]);
		const comspec = (function () {
			try {
				const e = Services.env.get("COMSPEC");
				if (e) {
					return e;
				}
			}
			catch (err) {}
			return "C:\\Windows\\System32\\cmd.exe";
		})();
		const t0 = Date.now();
		let r = null;
		try {
			r = await this.runProcess(comspec, args, 300000);
		}
		catch (e) {
			r = { code: -1, out: "", err: String(e) };
		}
		const secs = Math.round((Date.now() - t0) / 1000);
		try {
			await IOUtils.remove(sysFile);
		}
		catch (e) {}

		// 解析返回的 JSON 数组，取出真实模型与思考 token 数
		let info = { model: "", reasoningTokens: null, apiMs: null, answer: "" };
		try {
			const arr = JSON.parse(String(r.out || ""));
			for (const el of (Array.isArray(arr) ? arr : [])) {
				const pd = (el && el.providerData) || {};
				if (pd.rawUsage) {
					info.model = pd.model || info.model;
					const det = pd.rawUsage.completion_tokens_details || {};
					info.reasoningTokens = det.reasoning_tokens;
				}
				if (el && el.type === "result") {
					info.apiMs = el.duration_api_ms;
					info.answer = String(el.result || "").slice(0, 40);
				}
			}
		}
		catch (e) {
			this.d("[模型自检] 返回不是 JSON，原文前 200 字：" + String(r.out || "").slice(0, 200));
		}
		const wantModel = agent.modelInArgs(args) || "（cbc 默认）";
		const wantEffort = agent.effortInArgs(args) || "（cbc 默认）";
		const ok = (r.code === 0) && !!info.model;
		this.d("[模型自检] 设置=" + wantModel + " / 强度=" + wantEffort
			+ " → 实际模型=" + (info.model || "?") + "，thinking=" + info.reasoningTokens
			+ " tokens，api=" + info.apiMs + "ms，总耗时 " + secs + "s，回答="
			+ JSON.stringify(info.answer));
		if (!ok) {
			this.d("[模型自检] 失败（退出码 " + r.code + "）："
				+ String(r.err || "").slice(0, 300));
		}
		return { ok: ok, code: r.code, seconds: secs, wantModel: wantModel,
			wantEffort: wantEffort, model: info.model, reasoningTokens: info.reasoningTokens,
			apiMs: info.apiMs, answer: info.answer, stderr: String(r.err || "") };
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
		const reqPath = this.dataPath("arxiv-request.json");
		const resPath = this.dataPath("arxiv-result.json");
		if (!reqPath || !resPath) {
			return { ok: false, error: "拿不到插件数据目录" };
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
						/*
						 * ⚠️ 必须放在事务里并 **await**（2026-09-30 的事故）：
						 * `Collection.addItem` 转调 async 的 `addItems`，而 `addItems` 第一件事是
						 * `Zotero.DB.requireTransaction()`（xpcom/data/collection.js:399/413/422）。
						 * 没有事务时它**以「被拒绝的 Promise」失败，不是同步抛错** ——
						 * 老写法 `colObj.addItem(id); await colObj.saveTx();`（没 await addItem）
						 * 会把那个 rejection 静默吞掉：条目建了、但**没有挂进任何文件夹**，
						 * 而且日志里看不出问题（用户在 Zotero 树上什么也看不到）。
						 */
						try {
							await Zotero.DB.executeTransaction(async () => {
								await colObj.addItem(it.id);
							});
						}
						catch (e) {
							failed++;
							this.d("挂集合失败（条目已建但未归档）item=" + it.key
								+ " col=" + targetCol + "：" + ((e && e.message) ? e.message : e));
						}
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

			// 说明：这里曾经有两个一次性菜单项（「从论文池导入全部条目」「导入主题调研报告」）。
			// 它们是"把旧库数据搬进自有库"这一次性动作的入口，而这件事已经做完了
			// （用 zian-store-migrate.py，1054 篇 + 26 份报告已搬完并逐项核对过）。
			// 用户明确说了「后续不会主动再做了，不需要再搞一个什么设置」，
			// 所以撤掉 UI 入口，不再留一份长期没人点的按钮。
			// 真正需要再搬一次时（换机 / 库丢了）跑那个脚本即可；日常的新论文由
			// findPaper 的懒导入负责（打开哪篇导哪篇）。

			// 主题趋势的入口现在是**论文区上方横栏**的按钮（见 zian-ui.js），这里不再重复：
			// 用户明确说过主题部分不要放 tools，而且独立窗口与横栏视图本来是同一份内容的两条入口
			// （窗口删掉后，它的复制/导出能力搬进了横栏视图）。
			mk("zian-tools-search", "ZIAN：检索外部论文库…", () => this.openSearch(win));

			// 推送清单的手动入口（兜底）：正常情况由后台轮询自动消费，
			// 这里只是"我想现在就看一眼"和"上一次失败了想重跑"的出口。
			mk("zian-tools-intake", "ZIAN：处理推送清单（WorkBuddy 推送）", async () => {
				const r = await this.runIntakeNow();
				this.flushDiag();
				if (!r || r.ok === false && !r.counts) {
					this.alert(win, "处理推送清单失败：\n\n" + ((r && r.reason) || "未知原因"));
					return;
				}
				const c = (r && r.counts) || { created: 0, skipped: 0, failed: 0 };
				this.alert(win, "推送清单处理完成。\n\n"
					+ "清单：" + ((r && r.manifest) || "?") + "\n"
					+ "新建：" + c.created + " 篇\n"
					+ "跳过：" + c.skipped + " 篇（已在库）\n"
					+ "失败：" + c.failed + " 篇\n"
					+ "回执：" + ((r && r.result) || "?")
					+ (r && r.reason ? ("\n\n说明：" + r.reason) : ""));
			});

			// 说明：这里原来还有两个菜单项（「AI 总结（补齐缺失，后台并行）」「停止批量总结」）。
			// 用户要求 AI 总结统一放到**论文区上方的横栏**，而且作用域是「当前打开的主题区域」
			// 而不是整个 ZIAN-Papers，所以它们搬到了横栏按钮的下拉里（见 zian-ui.js）。
			// 工具菜单只留窗口类入口（主题趋势窗口 / 外部检索窗口 / 状态概况）。

			// 一次性操作，适合放菜单：清理的是"插件自己下载出来的"重复 PDF 与中转副本
			mk("zian-tools-cleanup-pdf", "ZIAN：清理重复 PDF 与中转副本", async () => {
				try {
					const res = await this.cleanupPdfDupes();
					this.flushDiag();
					this.alert(win, "清理结果\n\n"
						+ "扫过的 PDF 附件：" + res.scanned + " 个\n"
						+ "重复的分组：" + res.groups + " 组\n"
						+ "删掉的重复附件：" + res.erased.length + " 个\n"
						+ "删掉的中转副本：" + res.filesRemoved.length + " 个\n"
						+ (res.filesKept.length ? "保留的中转副本：" + res.filesKept.length + " 个\n" : "")
						+ (res.errors.length ? ("\n出错的：" + res.errors.slice(0, 5).join("；")) : ""));
				}
				catch (e) {
					this.alert(win, "清理失败：" + ((e && e.message) ? e.message : e));
				}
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
				// cbc 通道自检（**零额度**：只跑 --version，不调用模型）。
				// 那一堆"秒退、输出为空"的失败，看这一段就能定性。
				lines.push("");
				lines.push("— cbc 通道自检（零额度）—");
				lines.push("cbc 路径：" + this.cbcExe());
				try {
					const t = await this.testCbcChannel();
					lines.push("启动+stdout：退出码 " + t.code + "，输出 "
						+ (t.out ? t.out.slice(0, 60) : "(空)")
						+ (t.stderr ? "，stderr " + t.stderr.slice(0, 200) : ""));
					lines.push("失败可见性：故意用错参数 → 退出码 " + t.badCode + "，stderr "
						+ (t.badStderr ? t.badStderr.slice(0, 120) : "(空)"));
					lines.push("大输出：--help 收到 " + t.bigLen + " 字符（≥10000 才算没截断）");
					lines.push("耗时：" + t.secs + " 秒");
					lines.push("结论：" + (t.ok ? "通道正常" : "**通道异常**"));
				}
				catch (e) {
					lines.push("自检失败：" + ((e && e.message) ? e.message : e));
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
					+ "主题来自插件自有库（论文的 theme 字段与主题表）。要么库里还没有数据，"
					+ "要么这篇都还没被打开过（打开论文会自动把该篇从论文池导入）。\n\n"
					+ "如果库里整体是空的，跑一次：\n"
					+ "  E:\\syn_anaconda\\envs\\zian-papers\\python.exe "
					+ "E:\\ZIAN-Papers-system\\zotero-plugin-zian\\zian-store-migrate.py --apply");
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
