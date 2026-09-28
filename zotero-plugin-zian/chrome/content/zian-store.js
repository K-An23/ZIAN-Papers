/*
 * ZIAN-Papers for Zotero —— 插件自有数据库（zian-store）
 *
 * ============================ 为什么会有这个文件 ============================
 *
 * 旧架构：把 Zotero 的文件夹结构当成主题真相，再把结果**写回 ZIAN 的 arxiv.db**
 * （`UPDATE papers SET theme=...`）。那条路带来了一整套复杂性：
 *   - outbox（zian-outbox.json）+ Python 执行器（zian-apply.py）跨进程落库
 *   - 三道写入闸门（writeEnabled / 后端让位 / 写前备份）
 *   - Notifier 观察者 + 防抖自动同步 + 待同步计数
 *   - `zotero_theme_map.json` 这种"文件夹名 → 主题名"的映射文件
 * 结果：任何一环没跑起来，用户改了就是没生效，而且**改一个字段要跨两个数据库**。
 *
 * 新架构（本文件）：**插件拥有自己的库**。
 *   - 作用域 `ZIAN-Papers` 里的一切条目都属于这个插件自己的论文库
 *   - ZIAN 专属字段（核心问题 / 人工修订 / AI 抽取 / 八点总结 / 主题）存在这里
 *   - 主题 = 该条目在作用域内的**叶子文件夹路径**（A/B/C → A·B·C，多个用 | 连接）
 *   - 不再往 arxiv.db 写任何东西 ⇒ 闸门、outbox、执行器全部消失
 *   - arxiv.db 退化为**只读论文池**（外部检索的来源），见 zian.js 的池读取路径
 *
 * ============================ 存储实现的选择 ============================
 *
 * 用 `new Zotero.DBConnection(绝对路径)`，不用 `Services.storage.openDatabase`：
 *
 *   1. 这是 Zotero 自己写 zotero.sqlite 用的同一条路径
 *      （`chrome/content/zotero/xpcom/db.js`，实测已核对源码），
 *      派生类/降级逻辑都在，出错信息也带 `[QUERY: ...]` 便于诊断。
 *   2. 路径里带 `\`（Windows 绝对路径）时 `_externalDB = true`（db.js L80-89），
 *      这条分支**跳过** WAL 转换、`locking_mode=EXCLUSIVE`、page_size/cache_size
 *      等一堆 PRAGMA（db.js L1611-1647），只做 `Sqlite.openConnection({path})`。
 *      这正是我们要的：库里就一个文件，Python 侧（迁移/审计/备份）能直接开。
 *   3. 旧路径 `Services.storage.openDatabase` + `createStatement` 在 ZIAN 的
 *      `papers` 表上**prepare 写语句会失败**（NS_ERROR_FAILURE，疑与 FTS5 触发器有关，
 *      详见 zian.js 里 installTempFtsTriggers 的注释）。换库不如换通道。
 *
 * 写入用**位置参数 `?`**，因为 `Zotero.DBConnection.parseQueryAndParams` 只认
 * `?`/`?1`（db.js L152-195），不认 `:name`；而且它显式拒绝 boolean 参数
 * （"Invalid boolean parameter"，L206-207），所以本模块统一做
 * `undefined/null → NULL`、`boolean → 0/1` 的归一化。
 *
 * ============================ 数据模型 ============================
 *
 *   zian_papers  一张表装下所有论文的 ZIAN 字段（item_key 主键 = Zotero 条目 key）
 *   zian_themes  一张表装下主题（关键词 / 父组 / 论文数 / 调研报告）
 *   zian_meta    杂项键值（schema 版本、上次迁移时间…）
 *
 * 为什么是"表"而不是"每篇一个文件"：1054 篇的总结 3.0 MB、抽取 3.7 MB、
 * 摘要 1.32 MB —— 合起来一个几 MB 的文件；拆成一千个文件除了让备份/同步/统计变难，
 * 没有任何好处（超过 1 MB/条的 PDF 才值得拆文件）。
 */

/* eslint-disable no-undef */
// 上面这条仅为静态检查器：Zotero / Services / Ci / IOUtils 由宿主提供。

/**
 * 建表语句。**这是 schema 的唯一真相**：
 * `zian-store-migrate.py` 用正则从本文件里抽出这些语句来建库，
 * `zian-audit.py` 也用同一份文本核对线上库 —— 所以不要在这里写"只在某个脚本里"的变更。
 */
const ZIAN_STORE_SCHEMA = [
	// 论文表：item_key 是 Zotero 条目的 key（8 位，不含 0/1），是本表的主键。
	// arxiv_id 只是"它对应论文池里的哪一篇"，可以为空（手工新建的条目就没有）。
	`CREATE TABLE IF NOT EXISTS zian_papers (
		item_key TEXT PRIMARY KEY,
		library_id INTEGER DEFAULT 0,
		arxiv_id TEXT DEFAULT '',
		title TEXT DEFAULT '',
		authors TEXT DEFAULT '',
		year TEXT DEFAULT '',
		venue TEXT DEFAULT '',
		doi TEXT DEFAULT '',
		published_date TEXT DEFAULT '',
		pdf_url TEXT DEFAULT '',
		keywords TEXT DEFAULT '',
		abstract TEXT DEFAULT '',
		citation_count INTEGER DEFAULT 0,
		influential_citation_count INTEGER DEFAULT 0,
		theme TEXT DEFAULT '',
		core_question TEXT DEFAULT '',
		manual_phenomena TEXT DEFAULT '',
		manual_solutions TEXT DEFAULT '',
		ai_phenomena TEXT DEFAULT '',
		ai_method_solutions TEXT DEFAULT '',
		summary TEXT DEFAULT '',
		extraction_json TEXT DEFAULT '',
		summary_provider TEXT DEFAULT '',
		summary_model TEXT DEFAULT '',
		summary_at TEXT DEFAULT '',
		note_html_at TEXT DEFAULT '',
		removed_at TEXT DEFAULT '',
		created_at TEXT DEFAULT '',
		updated_at TEXT DEFAULT ''
	)`,
	`CREATE INDEX IF NOT EXISTS idx_zian_papers_arxiv ON zian_papers(arxiv_id)`,
	`CREATE INDEX IF NOT EXISTS idx_zian_papers_theme ON zian_papers(theme)`,
	// 主题表：主题名就是文件夹路径（A/B/C → A·B·C）
	`CREATE TABLE IF NOT EXISTS zian_themes (
		theme TEXT PRIMARY KEY,
		group_path TEXT DEFAULT '',
		keywords TEXT DEFAULT '',
		paper_count INTEGER DEFAULT 0,
		analysis_md TEXT DEFAULT '',
		analysis_model TEXT DEFAULT '',
		analysis_at TEXT DEFAULT '',
		stats_md TEXT DEFAULT '',
		stats_at TEXT DEFAULT '',
		source TEXT DEFAULT '',
		updated_at TEXT DEFAULT ''
	)`,
	`CREATE TABLE IF NOT EXISTS zian_meta (
		k TEXT PRIMARY KEY,
		v TEXT DEFAULT ''
	)`,
];

/** 当前 schema 版本。加列/改列时 +1，并在 migrateSchema() 里补一段升级逻辑。 */
const ZIAN_STORE_VERSION = 1;

/**
 * 列映射表：`[库里的列名, zian.js 里 paper 对象的键名]`。
 *
 * 为什么要有这张表：面板/笔记/统计那一大堆渲染代码都是按 `paper.coreQuestion`
 * 这种驼峰键写的（历史原因：早期这些值来自论文池的 `SELECT ... AS`）。
 * 这里统一做一次双向映射，渲染代码就完全不用改 —— 换库不该让 UI 跟着重写。
 * 两边的键名都在这张表里出现一次，写错名字在 `upsertPaper` 里会被直接拒绝。
 */
const ZIAN_STORE_COLMAP = [
	["item_key", "itemKey"],
	["library_id", "libraryID"],
	["arxiv_id", "id"],
	["title", "title"],
	["authors", "authors"],
	["year", "year"],
	["venue", "venue"],
	["doi", "doi"],
	["published_date", "publishedDate"],
	["pdf_url", "pdfUrl"],
	["keywords", "keywords"],
	["abstract", "abstract"],
	["citation_count", "citationCount"],
	["influential_citation_count", "influentialCount"],
	["theme", "theme"],
	["core_question", "coreQuestion"],
	["manual_phenomena", "manualPhenomena"],
	["manual_solutions", "manualSolutions"],
	["ai_phenomena", "generalPhenomena"],
	["ai_method_solutions", "methodSolutionsJson"],
	["summary", "summary"],
	["extraction_json", "extractionData"],
	["summary_provider", "summaryProvider"],
	["summary_model", "summaryModel"],
	["summary_at", "summaryAt"],
	["note_html_at", "noteHtmlAt"],
	["removed_at", "removedAt"],
	["created_at", "createdAt"],
	["updated_at", "updatedAt"],
];

/** paper 键 → 库列（由 COLMAP 反转得到，只算一次） */
const ZIAN_STORE_KEY2COL = (() => {
	const m = {};
	for (const [col, key] of ZIAN_STORE_COLMAP) {
		m[key] = col;
	}
	return m;
})();

/** 库列集合，用于拒绝未知列名 */
const ZIAN_STORE_COLS = new Set(ZIAN_STORE_COLMAP.map(([c]) => c));

var ZIANStore = {
	/** 库文件名。放在数据目录的 zian/ 子目录，与 zotero.sqlite 同级但互不干扰。 */
	FILE_NAME: "zian-store.sqlite",
	DIR_NAME: "zian",

	/**
	 * schema 版本，对外暴露一份。
	 *
	 * 为什么要暴露：`ZIAN_STORE_VERSION` 是模块内的顶层 const，通过
	 * loadSubScript 加载时**不会**挂到全局对象上（顶层 const 只活在脚本自己的
	 * 词法环境里，闭包能看见、外面看不见）。审计脚本/测试要核对版本时，
	 * 只能从这个对象上拿。
	 */
	SCHEMA_VERSION: ZIAN_STORE_VERSION,

	_conn: null,
	_path: null,
	_ready: false,
	_lastError: null,
	_diag: [],
	_writes: 0,

	/* ------------------------------------------------------------ 路径与诊断 */

	diag(msg) {
		const line = "[zian-store] " + msg;
		try {
			Zotero.debug(line);
		}
		catch (e) {}
		this._diag.push(new Date().toISOString().substr(11, 12) + " " + msg);
		return line;
	},

	/** 取出本次会话里 store 自己记的诊断行（zian.js 的 diag 会带上它们） */
	takeDiag() {
		const out = this._diag.slice();
		this._diag = [];
		return out;
	},

	/**
	 * 库所在目录：Zotero 数据目录下的 `zian/`。
	 *
	 * 为什么放数据目录而不是 profile：数据目录是用户真正在意的"库"所在
	 * （D:\zotero_data），跟 zotero.sqlite 一起被备份；profile 目录在重置/重建
	 * profile 时会被丢掉。取不到（理论上只有 DataDirectory 未初始化）就退回 profile，
	 * 并把实际用的路径记进诊断 —— 绝不因为拿不到路径就让插件起不来。
	 */
	storeDir() {
		try {
			if (Zotero.DataDirectory && Zotero.DataDirectory.dir) {
				return this.joinPath(Zotero.DataDirectory.dir, this.DIR_NAME);
			}
		}
		catch (e) {
			this.diag("取 DataDirectory 失败，退回 profile 目录: " + e);
		}
		try {
			return this.joinPath(Services.dirsvc.get("ProfD", Ci.nsIFile).path, this.DIR_NAME);
		}
		catch (e) {
			return null;
		}
	},

	joinPath(dir, name) {
		const sep = String(dir).indexOf("\\") >= 0 ? "\\" : "/";
		return String(dir).replace(/[\\/]+$/, "") + sep + name;
	},

	storePath() {
		const dir = this.storeDir();
		return dir ? this.joinPath(dir, this.FILE_NAME) : null;
	},

	/* ------------------------------------------------------------ 打开与建表 */

	/**
	 * 确保库已打开、表已建好。返回 Zotero.DBConnection。
	 *
	 * 幂等：并发调用共享同一个打开过程（面板可能同时渲染多篇）。
	 */
	async open() {
		if (this._ready && this._conn) {
			return this._conn;
		}
		if (this._openPromise) {
			return this._openPromise;
		}
		this._openPromise = this._openInner().finally(() => {
			this._openPromise = null;
		});
		return this._openPromise;
	},

	/**
	 * 真正的打开过程。
	 *
	 * ⚠️ 这里**只能**用 `this._conn` 直接发语句，不能调用下面那些公开方法
	 * （`countPapers()` 之类）：它们第一行就是 `await this.open()`，而此刻
	 * `_openPromise` 正指向本函数 → 自己 await 自己，直接死锁。
	 * 这个坑在写第一版时踩到过，所以专门留这条注释。
	 */
	async _openInner() {
		const path = this.storePath();
		if (!path) {
			throw new Error("拿不到插件库路径（DataDirectory / ProfD 都不可用）");
		}
		// 目录可能不存在 —— 首次运行时就是不存在
		try {
			await IOUtils.makeDirectory(this.storeDir(), { ignoreExisting: true, createAncestors: true });
		}
		catch (e) {
			this.diag("建目录失败（若库文件已存在可忽略）: " + ((e && e.message) ? e.message : e));
		}

		let exists = false;
		try {
			exists = await IOUtils.exists(path);
		}
		catch (e) {}

		const conn = new Zotero.DBConnection(path);
		this._conn = conn;
		this._path = path;
		try {
			await this._ensureSchema();
			this._ready = true;
			this._lastError = null;
			const n = await conn.valueQueryAsync("SELECT COUNT(*) FROM zian_papers");
			const tn = await conn.valueQueryAsync("SELECT COUNT(*) FROM zian_themes");
			this.diag("已打开插件库 " + path + (exists ? "（已存在）" : "（新建）")
				+ "，论文 " + (parseInt(n, 10) || 0) + " 篇，主题 " + (parseInt(tn, 10) || 0) + " 个");
			await this.selfTest();
		}
		catch (e) {
			this._ready = false;
			this._lastError = String((e && e.message) ? e.message : e);
			this.diag("打开/建表失败：" + this._lastError);
			throw e;
		}
		return conn;
	},

	async close() {
		if (!this._conn) {
			return;
		}
		try {
			await this._conn.closeDatabase();
		}
		catch (e) {
			// 没有 closeDatabase 的版本就什么都不做：连接随进程结束释放
		}
		this._conn = null;
		this._ready = false;
	},

	async _ensureSchema() {
		for (const sql of ZIAN_STORE_SCHEMA) {
			await this._conn.queryAsync(sql);
		}
		await this._metaSet("schema_version", String(ZIAN_STORE_VERSION));
		await this._migrateSchema();
	},

	/**
	 * 未来的加列在这里做。
	 *
	 * 现在还没有任何升级动作（版本 1 是初始版本），但先把机制建好：
	 * 读 `zian_meta.schema_version`，比当前版本低就补。
	 * **只加列、不删列**（删列会让老版本的插件直接崩，而老版本可能还装着）。
	 */
	async _migrateSchema() {
		const cur = parseInt(await this._metaGet("schema_version") || "0", 10) || 0;
		if (cur >= ZIAN_STORE_VERSION) {
			return;
		}
		if (cur === 0) {
			this.diag("库是新库，schema 直接记到 v" + ZIAN_STORE_VERSION);
		}
		await this._metaSet("schema_version", String(ZIAN_STORE_VERSION));
	},

	/**
	 * 自检：证明"Gecko 这边**真的能写**这个库"。
	 *
	 * 为什么值得每次启动都跑一遍：旧架构里写库失败的根因始终没有 100% 定论
	 * （只知道 `Services.storage` 通道在 papers 表上 prepare 失败）。
	 * 这里用一张临时表做完整的 建→插→读→删 四步，结果写进诊断文件。
	 * 以后无论谁怀疑"是不是又写不进去了"，看 diag 里这一行就有答案。
	 */
	async selfTest() {
		const t0 = Date.now();
		try {
			await this._conn.queryAsync("CREATE TABLE IF NOT EXISTS zz_zian_selftest (k TEXT, v TEXT)");
			await this._conn.queryAsync("DELETE FROM zz_zian_selftest");
			await this._conn.queryAsync("INSERT INTO zz_zian_selftest (k, v) VALUES (?, ?)",
				["ping", "1"]);
			const rows = await this._conn.queryAsync("SELECT v FROM zz_zian_selftest WHERE k = ?", ["ping"]);
			const ok = rows.length === 1 && String(rows[0].v) === "1";
			await this._conn.queryAsync("DROP TABLE IF EXISTS zz_zian_selftest");
			this.diag("自检（读+写+DROP）: " + (ok ? "通过" : "异常：写进去了但读回来不对")
				+ "，耗时 " + (Date.now() - t0) + "ms");
			return ok;
		}
		catch (e) {
			const msg = String((e && e.message) ? e.message : e);
			this.diag("自检失败（**库不可写**，所有保存都会失败）: " + msg);
			this._lastError = msg;
			return false;
		}
	},

	get conn() {
		return this._conn;
	},

	isReady() {
		return !!(this._ready && this._conn);
	},

	/**
	 * 一条可直接展示给用户的状态行（面板/菜单用）。
	 */
	statusLine() {
		if (!this.isReady()) {
			return "插件库未就绪" + (this._lastError ? "：" + this._lastError : "");
		}
		return "插件库已就绪：" + this._path;
	},

	/* ------------------------------------------------------------ 参数归一化 */

	/**
	 * 参数归一化。
	 *
	 * 两个必须做转换的点（都来自 db.js 的实现约束，见文件头注释）：
	 *   - `undefined` 会被 parseQueryAndParams 当成"没给参数"直接抛错 → 一律转 null
	 *   - `boolean` 会被显式拒绝 → 转成 1/0
	 */
	_val(v) {
		if (v === undefined || v === null) {
			return null;
		}
		if (typeof v === "boolean") {
			return v ? 1 : 0;
		}
		if (typeof v === "number") {
			return Number.isFinite(v) ? v : null;
		}
		return String(v);
	},

	/* ------------------------------------------------------------ 键名映射 */

	/** paper 对象 → 库行（只取已知列，未知键忽略） */
	toRow(paper) {
		const row = {};
		if (!paper || typeof paper !== "object") {
			return row;
		}
		for (const [col, key] of ZIAN_STORE_COLMAP) {
			if (Object.prototype.hasOwnProperty.call(paper, key) && paper[key] !== undefined) {
				row[col] = paper[key];
			}
		}
		return row;
	},

	/** 库行 → paper 对象（渲染代码用的驼峰形状） */
	toPaper(row) {
		const out = {};
		if (!row) {
			return out;
		}
		for (const [col, key] of ZIAN_STORE_COLMAP) {
			let v;
			try {
				v = row[col];
			}
			catch (e) {
				v = null;
			}
			out[key] = (v === null || v === undefined) ? "" : v;
		}
		// 数值列保持数字，避免 UI 上出现 "12 次引用" 变成字符串比较
		for (const k of ["citationCount", "influentialCount"]) {
			const n = parseInt(out[k], 10);
			out[k] = Number.isFinite(n) ? n : 0;
		}
		out.libraryID = parseInt(out.libraryID, 10) || 0;
		return out;
	},

	/* ------------------------------------------------------------ 论文读写 */

	/** 读一行原始库行（找不到返回 null） */
	async getRow(itemKey) {
		if (!itemKey) {
			return null;
		}
		await this.open();
		const rows = await this._conn.queryAsync(
			"SELECT * FROM zian_papers WHERE item_key = ?", [String(itemKey)]);
		return rows.length ? rows[0] : null;
	},

	/** 按 Zotero 条目 key 取论文，返回 paper 形状（找不到返回 null） */
	async getPaper(itemKey) {
		const row = await this.getRow(itemKey);
		return row ? this.toPaper(row) : null;
	},

	/** 按 arXiv id（论文池 id）取论文 */
	async getPaperByArxiv(arxivId) {
		if (!arxivId) {
			return null;
		}
		await this.open();
		const rows = await this._conn.queryAsync(
			"SELECT * FROM zian_papers WHERE arxiv_id = ? LIMIT 1", [String(arxivId)]);
		return rows.length ? this.toPaper(rows[0]) : null;
	},

	/**
	 * 写入（不存在则新建）。patch 的键**可以是库列名，也可以是 paper 驼峰键**。
	 *
	 * 未列出的列保持原值 —— 这是面板改一个字段时最要紧的性质：
	 * 保存"核心问题"绝不能顺手把总结、主题、AI 抽取清空。
	 */
	async upsertPaper(itemKey, patch) {
		const key = String(itemKey || "").trim();
		if (!key) {
			throw new Error("upsertPaper：item_key 为空");
		}
		await this.open();
		const cur = await this.getRow(key);
		const curRow = cur ? this.toPaper(cur) : null;

		const merged = this.toRow(curRow || {});
		// 主键**必须**显式放进列集合：库里 item_key 是可空主键（TEXT PRIMARY KEY 在
		// SQLite 里允许 NULL），漏了它就会插进一行"没有主键"的记录 ——
		// 之后按 key 永远查不到，表现是"保存了但没生效"。
		merged.item_key = key;
		for (const [k, v] of Object.entries(patch || {})) {
			const col = ZIAN_STORE_COLS.has(k) ? k : ZIAN_STORE_KEY2COL[k];
			if (!col) {
				// 拒绝未知键：拼错列名在过去是最难发现的 bug（写进去没有、读出来还是旧值）
				throw new Error("upsertPaper：未知字段「" + k + "」（既不是库列也不是 paper 键）");
			}
			merged[col] = v;
		}
		const now = new Date().toISOString();
		if (!cur) {
			merged.created_at = merged.created_at || now;
		}
		merged.updated_at = now;

		const cols = Object.keys(merged).filter((c) => ZIAN_STORE_COLS.has(c));
		const values = cols.map((c) => this._val(merged[c]));
		const sql = "INSERT INTO zian_papers (" + cols.join(", ") + ") VALUES ("
			+ cols.map(() => "?").join(", ") + ") ON CONFLICT(item_key) DO UPDATE SET "
			+ cols.filter((c) => c !== "item_key").map((c) => c + " = excluded." + c).join(", ");
		await this._conn.queryAsync(sql, values);
		this._writes++;
		return await this.getPaper(key);
	},

	/** 删除库行（条目被彻底删除时用；进回收站不算，见 removed_at） */
	async deletePaper(itemKey) {
		await this.open();
		await this._conn.queryAsync("DELETE FROM zian_papers WHERE item_key = ?", [String(itemKey)]);
		this._writes++;
	},

	/** 全部论文（paper 形状数组） */
	async allPapers() {
		await this.open();
		const rows = await this._conn.queryAsync("SELECT * FROM zian_papers ORDER BY item_key");
		return rows.map((r) => this.toPaper(r));
	},

	async countPapers() {
		await this.open();
		const n = await this._conn.valueQueryAsync("SELECT COUNT(*) FROM zian_papers");
		return parseInt(n, 10) || 0;
	},

	/** 按主题（含多主题 `|` 里的每一段）分组计数 */
	async countByTheme() {
		await this.open();
		const rows = await this._conn.queryAsync(
			"SELECT theme, COUNT(*) AS n FROM zian_papers WHERE theme <> '' GROUP BY theme");
		const out = new Map();
		for (const r of rows) {
			for (const part of String(r.theme || "").split("|")) {
				const t = part.trim();
				if (t) {
					out.set(t, (out.get(t) || 0) + (parseInt(r.n, 10) || 0));
				}
			}
		}
		return out;
	},

	/** 库中出现过的全部主题名（拆开多主题，去重排序） */
	async distinctThemes() {
		const m = await this.countByTheme();
		return Array.from(m.keys()).sort();
	},

	/**
	 * 主题名全集：**论文的 theme 字段 ∪ 主题表**。
	 *
	 * 为什么要并两处：主题表里可能有"还没有论文"的主题（刚建了文件夹、或调研报告先到），
	 * 而论文的 theme 字段里也可能出现主题表还没登记的值。只取一边都会漏。
	 */
	async allThemeNames() {
		const set = new Set();
		for (const t of await this.distinctThemes()) {
			set.add(t);
		}
		for (const t of await this.themes()) {
			if (t.theme) {
				set.add(t.theme);
			}
		}
		return Array.from(set).sort();
	},

	/**
	 * 某主题下的论文（paper 形状）。`theme` 是多主题串（`A|B`），所以匹配要按段：
	 * 等于 T、或以 `T|` 开头、或以 `|T` 结尾、或中间出现 `|T|`。
	 * （与面板上"这篇属于哪些主题"同一套语义；不用 LIKE '%T%' —— 那会把
	 *  `DPO·免参考` 和 `DPO·免参考与margin` 这种前缀关系混在一起。）
	 */
	async papersByTheme(theme) {
		const t = String(theme || "").trim();
		if (!t) {
			return [];
		}
		await this.open();
		const rows = await this._conn.queryAsync(
			"SELECT * FROM zian_papers WHERE theme = ? OR theme LIKE ? OR theme LIKE ? OR theme LIKE ?",
			[t, t + "|%", "%|" + t, "%|" + t + "|%"]);
		return rows.map((r) => this.toPaper(r));
	},

	/**
	 * 按「条目 key → 引用它的主题」批量读取，供"某主题下有哪些论文"用。
	 * 返回 Map<itemKey, theme>。
	 */
	async themeIndex() {
		await this.open();
		const rows = await this._conn.queryAsync(
			"SELECT item_key, theme FROM zian_papers WHERE theme <> ''");
		const m = new Map();
		for (const r of rows) {
			m.set(String(r.item_key), String(r.theme || ""));
		}
		return m;
	},

	/* ------------------------------------------------------------ 主题读写 */

	async themes() {
		await this.open();
		const rows = await this._conn.queryAsync("SELECT * FROM zian_themes ORDER BY theme");
		return rows.map((r) => this.themeFromRow(r));
	},

	async getTheme(theme) {
		if (!theme) {
			return null;
		}
		await this.open();
		const rows = await this._conn.queryAsync("SELECT * FROM zian_themes WHERE theme = ?", [String(theme)]);
		return rows.length ? this.themeFromRow(rows[0]) : null;
	},

	themeFromRow(r) {
		const get = (c) => {
			try {
				return r[c] === null || r[c] === undefined ? "" : r[c];
			}
			catch (e) {
				return "";
			}
		};
		return {
			theme: get("theme"),
			groupPath: get("group_path"),
			keywords: get("keywords"),
			paperCount: parseInt(get("paper_count"), 10) || 0,
			analysis: get("analysis_md"),
			analysisModel: get("analysis_model"),
			analysisAt: get("analysis_at"),
			stats: get("stats_md"),
			statsAt: get("stats_at"),
			source: get("source"),
			updatedAt: get("updated_at"),
		};
	},

	async upsertTheme(theme, patch) {
		const name = String(theme || "").trim();
		if (!name) {
			throw new Error("upsertTheme：主题名为空");
		}
		await this.open();
		const cur = await this.getTheme(name);
		const base = cur ? {
			group_path: cur.groupPath,
			keywords: cur.keywords,
			paper_count: cur.paperCount,
			analysis_md: cur.analysis,
			analysis_model: cur.analysisModel,
			analysis_at: cur.analysisAt,
			stats_md: cur.stats,
			stats_at: cur.statsAt,
			source: cur.source,
		} : {};
		const map = {
			groupPath: "group_path", keywords: "keywords", paperCount: "paper_count",
			analysis: "analysis_md", analysisModel: "analysis_model", analysisAt: "analysis_at",
			stats: "stats_md", statsAt: "stats_at", source: "source",
		};
		const known = new Set(["theme", "group_path", "keywords", "paper_count", "analysis_md",
			"analysis_model", "analysis_at", "stats_md", "stats_at", "source", "updated_at"]);
		const merged = Object.assign({ theme: name }, base);
		for (const [k, v] of Object.entries(patch || {})) {
			const col = known.has(k) ? k : map[k];
			if (!col || col === "theme" || col === "updated_at") {
				throw new Error("upsertTheme：未知字段「" + k + "」");
			}
			merged[col] = v;
		}
		merged.updated_at = new Date().toISOString();
		const cols = Object.keys(merged);
		const sql = "INSERT INTO zian_themes (" + cols.join(", ") + ") VALUES ("
			+ cols.map(() => "?").join(", ") + ") ON CONFLICT(theme) DO UPDATE SET "
			+ cols.filter((c) => c !== "theme").map((c) => c + " = excluded." + c).join(", ");
		await this._conn.queryAsync(sql, cols.map((c) => this._val(merged[c])));
		this._writes++;
		return await this.getTheme(name);
	},

	/* ------------------------------------------------------------ 元数据 */

	/** 内部版（不 open()，只给打开过程用 —— 见 _openInner 的注释） */
	async _metaGet(k) {
		const v = await this._conn.valueQueryAsync("SELECT v FROM zian_meta WHERE k = ?", [String(k)]);
		return v === false ? null : String(v);
	},

	async _metaSet(k, v) {
		await this._conn.queryAsync(
			"INSERT INTO zian_meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
			[String(k), v === null || v === undefined ? "" : String(v)]);
	},

	async getMeta(k) {
		await this.open();
		return await this._metaGet(k);
	},

	async setMeta(k, v) {
		await this.open();
		await this._metaSet(k, v);
	},

	/* ------------------------------------------------------------ 备份 */

	/**
	 * 把库文件拷一份到同目录下的 `zian-store.sqlite.bak-<时间戳>`，只保留最近 keep 份。
	 *
	 * 为什么值得有：这个库现在是**用户 ZIAN 数据的唯一存放处**（面板上改的核心问题、
	 * AI 总结都在里面）。旧架构在写库前自动备份，换架构不能把这个安全网丢掉。
	 */
	async backup(keep) {
		const path = this._path || this.storePath();
		if (!path) {
			return { ok: false, error: "没有库路径" };
		}
		try {
			if (!(await IOUtils.exists(path))) {
				return { ok: false, error: "库文件还不存在" };
			}
			const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
			const dst = path + ".bak-" + stamp;
			await IOUtils.copy(path, dst);
			const n = await this.pruneBackups(path, keep || 5);
			this.diag("已备份插件库 → " + dst + "（保留最近 " + n + " 份）");
			return { ok: true, path: dst, kept: n };
		}
		catch (e) {
			const msg = String((e && e.message) ? e.message : e);
			this.diag("备份失败：" + msg);
			return { ok: false, error: msg };
		}
	},

	async pruneBackups(path, keep) {
		const dir = this.storeDir();
		const prefix = this.FILE_NAME + ".bak-";
		let names = [];
		try {
			names = await IOUtils.getChildren(dir);
		}
		catch (e) {
			return 0;
		}
		const baks = names
			.map((p) => String(p).replace(/.*[\\/]/, ""))
			.filter((n) => n.startsWith(prefix))
			.sort()
			.reverse();
		let kept = 0;
		for (let i = 0; i < baks.length; i++) {
			if (i < keep) {
				kept++;
				continue;
			}
			try {
				await IOUtils.remove(this.joinPath(dir, baks[i]));
			}
			catch (e) {}
		}
		return kept;
	},

	/* ------------------------------------------------------------ 统计（面板用） */

	/**
	 * 一眼能看懂的库概况。给「ZIAN：状态」菜单用。
	 */
	async summary() {
		try {
			const n = await this.countPapers();
			const themes = await this.countByTheme();
			const withSummary = parseInt(
				await this._conn.valueQueryAsync(
					"SELECT COUNT(*) FROM zian_papers WHERE summary <> ''"), 10) || 0;
			const withExtract = parseInt(
				await this._conn.valueQueryAsync(
					"SELECT COUNT(*) FROM zian_papers WHERE extraction_json <> ''"), 10) || 0;
			const manual = parseInt(
				await this._conn.valueQueryAsync(
					"SELECT COUNT(*) FROM zian_papers WHERE manual_phenomena <> '' OR manual_solutions <> ''"),
				10) || 0;
			const analyzed = parseInt(
				await this._conn.valueQueryAsync(
					"SELECT COUNT(*) FROM zian_themes WHERE analysis_md <> ''"), 10) || 0;
			return {
				ok: true,
				path: this._path,
				papers: n,
				themes: themes.size,
				withSummary: withSummary,
				withExtract: withExtract,
				manual: manual,
				analyzedThemes: analyzed,
				writes: this._writes,
			};
		}
		catch (e) {
			return { ok: false, error: String((e && e.message) ? e.message : e) };
		}
	},
};
