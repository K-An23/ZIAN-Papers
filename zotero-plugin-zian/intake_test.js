/*
 * zian-intake.js（推送清单消费端）的离线测试。
 *
 * 为什么必须有（这个仓库已经吃过两次"没测试"或"桩件比真实现宽松"的亏）：
 *   · 2026-09-28 的 Fulltext.getItemContent 事故：桩件实现了一个**不存在**的 API，
 *     离线全绿、真机把所有 PDF 误报成"扫描件"；
 *   · 2026-09-29 的 cbcModel 事故：桩件的 pref() 比真实现宽松（不折空串），
 *     "不指定模型"那条断言一直是假绿。
 * 所以这里的规矩是：**桩件照着被调用的真实现语义写**，并且要有一条断言专门证明
 * "假 store 与真 store 同语义"（未知字段必须抛，与 zian-store.js 的 upsertPaper 一致）。
 *
 * 覆盖的是 intake 最要紧的性质：三级查重、幂等、集合链、主题行只登记不写报告、
 * 元数据补齐链路（清单 → 池 → arXiv）、回执内容、错误路径不建条目。
 *
 * 用法：node intake_test.js
 */

const fs = require("fs");
const os = require("os");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian-intake.js");
const SRC_STORE = path.join(__dirname, "chrome", "content", "zian-store.js");

let pass = 0;
const fails = [];
function check(name, cond, detail) {
	if (cond) {
		pass++;
		console.log("  ✓ " + name);
	}
	else {
		fails.push(name);
		console.log("  ✗ " + name + (detail ? "  → " + detail : ""));
	}
}
function eq(a, b, name) {
	check(name, a === b, "期望 " + JSON.stringify(b) + "，实际 " + JSON.stringify(a));
}

/* ---------------------------------------------------------------- 临时目录 */

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "zian-intake-"));
process.on("exit", () => {
	try {
		fs.rmSync(TMP, { recursive: true, force: true });
	}
	catch (e) {}
});
const DATA_DIR = path.join(TMP, "data");
const ZIAN_DIR = path.join(DATA_DIR, "zian");
fs.mkdirSync(ZIAN_DIR, { recursive: true });
const MANIFEST = path.join(ZIAN_DIR, "zian-intake.json");
const RECEIPT = path.join(ZIAN_DIR, "zian-intake-result.json");

/* ---------------------------------------------------------------- IOUtils / Zotero 桩 */

const ioLog = [];
const IOUtilsStub = {
	async exists(p) {
		return fs.existsSync(p);
	},
	async readUTF8(p) {
		return fs.readFileSync(p, "utf8");
	},
	async writeUTF8(p, s) {
		fs.mkdirSync(path.dirname(p), { recursive: true });
		fs.writeFileSync(p, s, "utf8");
	},
	async remove(p) {
		ioLog.push("remove:" + path.basename(p));
		fs.rmSync(p, { force: true, recursive: true });
	},
	async makeDirectory(p) {
		fs.mkdirSync(p, { recursive: true });
	},
	async move(from, to) {
		ioLog.push("move:" + path.basename(from) + "->" + path.basename(to));
		fs.renameSync(from, to);
	},
	async stat(p) {
		const st = fs.statSync(p);
		return { lastModified: st.mtimeMs, size: st.size };
	},
};

function fakeFile(p) {
	return {
		path: p,
		exists() { return fs.existsSync(p); },
		get lastModifiedTime() { return fs.existsSync(p) ? fs.statSync(p).mtimeMs : 0; },
	};
}

/* --- Zotero 条目 / 集合：只实现被 intake 用到的那些方法 ---------------------- */

let itemSeq = 0;
const items = new Map();      // id -> item
const collections = new Map(); // id -> collection
let colSeq = 100;

/*
 * ⚠️ 集合成员表模拟 Zotero 的 `collectionItems` 表 —— 它是**唯一真相**。
 * 桩件必须照真实现语义写，否则 2026-09-30 那个静默失败会再次溜过去。
 * 真实行为（F:\Zotero\app\omni.ja 的 xpcom/data/collection.js:399/413/422）：
 *   Collection.addItem(id) → addItems([id])（async）
 *   addItems 第一件事：Zotero.DB.requireTransaction()   // 不在事务里就失败
 *   失败形态：**被拒绝的 Promise**（不是同步抛错）→ 不 await 就被静默吞掉。
 */
const memberships = new Map();   // colId -> Set<itemID>
function membersOfCol(colId) {
	const k = Number(colId);
	if (!memberships.has(k)) { memberships.set(k, new Set()); }
	return memberships.get(k);
}
let inTransaction = false;
/** 测试旋钮：模拟"集合侧 API 不可用"（事务抛错）与"item 侧落库也不生效" */
let failNextTx = false;
let breakItemMembership = false;

const ZoteroStub = {
	debug: () => {},
	DataDirectory: { dir: DATA_DIR },
	Libraries: { userLibraryID: 1 },
	Prefs: { get: () => undefined, set: () => {} },
	DB: {
		async executeTransaction(fn) {
			if (failNextTx) {
				failNextTx = false;
				throw new Error("模拟：事务不可用");
			}
			const prev = inTransaction;
			inTransaction = true;
			try {
				return await fn();
			}
			finally {
				inTransaction = prev;
			}
		},
		async queryAsync(sql, params) {
			if (/collectionItems/i.test(String(sql))) {
				const a = Array.isArray(params) ? Number(params[0]) : Number(params);
				const b = Array.isArray(params) ? Number(params[1]) : NaN;
				const set = memberships.get(a);
				return (set && set.has(b)) ? [{ collectionID: a, itemID: b }] : [];
			}
			return [];
		},
	},
	File: {
		getContents(p) {
			if (!fs.existsSync(p)) {
				throw new Error("file does not exist: " + p);
			}
			return fs.readFileSync(p, "utf8");
		},
		putContents(file, text) {
			fs.mkdirSync(path.dirname(file.path), { recursive: true });
			fs.writeFileSync(file.path, text, "utf8");
		},
		pathToFile(p) { return fakeFile(p); },
	},
	Items: {
		get(id) { return items.get(Number(id)) || null; },
		getByLibraryAndKey(libID, key) {
			for (const it of items.values()) {
				if (it.key === key) { return it; }
			}
			return null;
		},
	},
	Collections: {
		async getAsync(id) { return collections.get(Number(id)) || null; },
	},
	Collection: function () {
		const self = this;
		this.libraryID = 1;
		this.name = "";
		this.parentID = false;
		this.saveTx = async () => {
			if (!self.id) {
				self.id = ++colSeq;
			}
			const col = mkCollection(self.id, self.name, self.parentID || false);
			col.libraryID = self.libraryID;
			return self.id;
		};
	},
	Item: function (type) {
		const self = this;
		this.id = ++itemSeq;
		this.key = "K" + String(self.id).padStart(7, "0");
		this.itemType = type;
		this.libraryID = 1;
		this.deleted = false;
		this.fields = {};
		this.creators = [];
		this.collectionIDs = new Set();
		this._pendingCols = new Set();   // addToCollection 后待 saveTx 落库的集合
		this.setField = (k, v) => { self.fields[k] = String(v == null ? "" : v); };
		this.getField = (k) => self.fields[k] || "";
		this.setCreators = (list) => { self.creators = list.slice(); };
		this.isRegularItem = () => true;
		// 真实现：item.addToCollection(id) 只改内存，saveTx() 才落库（自带事务）
		this.addToCollection = (cid) => { self._pendingCols.add(Number(cid)); };
		this.saveTx = async () => {
			items.set(self.id, self);
			for (const cid of self._pendingCols) {
				if (!breakItemMembership) {
					membersOfCol(cid).add(self.id);
				}
				self.collectionIDs.add(cid);
			}
			self._pendingCols.clear();
			return self.id;
		};
	},
};

function mkCollection(id, name, parentID) {
	const col = {
		id: id, name: name, libraryID: 1, parentID: parentID || false,
		/*
		 * 真实现（collection.js:399 → addItems）：只转调 async 的 addItems，自己不抛错；
		 * addItems 第一句是 Zotero.DB.requireTransaction()；成员只写进 collectionItems。
		 * 所以这里：不在事务里 → 抛在 async 函数内部（= 被拒绝的 Promise），且**不记成员**。
		 */
		async addItem(iid) {
			if (!inTransaction) {
				throw new Error("Cannot call addItems() outside of a transaction");
			}
			membersOfCol(this.id).add(Number(iid));
		},
		getChildItems() { return Array.from(membersOfCol(this.id)); },
		async saveTx() { collections.set(this.id, this); return this.id; },
	};
	collections.set(id, col);
	return col;
}

/* ---------------------------------------------------------------- zian 桩 */

const logs = [];
const prefs = {};
const poolRows = new Map();      // arxiv_id -> row（模拟只读论文池）
const existingZotero = new Map(); // arxiv_id -> item（模拟库里已有条目）
let arxivResult = null;          // runArxivOnce 的返回值
const arxivCalls = [];

/** 真实现的 normTitle（逐字抄自 zian.js:4125 —— 归一化口径必须一致） */
function normTitle(t) {
	return String(t || "").toLowerCase().replace(/[^a-z0-9一-龥]+/g, "").slice(0, 80);
}

/* --- 假 store：语义照着 zian-store.js 写（未知字段必须抛） ------------------- */

// 从真源码里抽出允许的键，保证"桩件不认识真实现认识的键"这种情况不会发生
const storeSrc = fs.readFileSync(SRC_STORE, "utf8");
const colmapBlock = /const ZIAN_STORE_COLMAP = \[([\s\S]*?)\n\];/.exec(storeSrc);
if (!colmapBlock) {
	throw new Error("没能从 zian-store.js 里抽出 ZIAN_STORE_COLMAP —— 测试桩该更新了");
}
const REAL_PAPER_KEYS = new Set();
const REAL_PAPER_COLS = new Set();
for (const m of colmapBlock[1].matchAll(/\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]/g)) {
	REAL_PAPER_COLS.add(m[1]);
	REAL_PAPER_KEYS.add(m[2]);
}

const storeWrites = [];
const store = {
	_rows: new Map(),        // itemKey -> paper（驼峰形状，与真 store 的 toPaper 一致）
	_themes: new Map(),      // theme -> row
	_meta: new Map(),

	async allPapers() {
		return Array.from(this._rows.values());
	},
	async getPaper(k) { return this._rows.get(String(k)) || null; },
	async upsertPaper(itemKey, patch) {
		const key = String(itemKey || "").trim();
		if (!key) { throw new Error("upsertPaper：item_key 为空"); }
		const cur = Object.assign({ itemKey: key }, this._rows.get(key) || {});
		for (const [k, v] of Object.entries(patch || {})) {
			if (!REAL_PAPER_COLS.has(k) && !REAL_PAPER_KEYS.has(k)) {
				// 与真实现同一句话：拼错列名在过去是最难发现的 bug
				throw new Error("upsertPaper：未知字段「" + k + "」（既不是库列也不是 paper 键）");
			}
			cur[k] = v;
		}
		cur.updatedAt = new Date().toISOString();
		this._rows.set(key, cur);
		storeWrites.push({ kind: "paper", key: key, patch: patch });
		return cur;
	},
	async upsertTheme(theme, patch) {
		const name = String(theme || "").trim();
		if (!name) { throw new Error("upsertTheme：主题名为空"); }
		const known = new Set(["groupPath", "keywords", "paperCount", "analysis", "analysisModel",
			"analysisAt", "stats", "statsAt", "source"]);
		const cur = Object.assign({ theme: name }, this._themes.get(name) || {});
		for (const [k, v] of Object.entries(patch || {})) {
			if (!known.has(k)) { throw new Error("upsertTheme：未知字段「" + k + "」"); }
			cur[k] = v;
		}
		this._themes.set(name, cur);
		storeWrites.push({ kind: "theme", theme: name, patch: patch });
		return cur;
	},
	async countByTheme() {
		const m = new Map();
		for (const r of this._rows.values()) {
			const t = String(r.theme || "");
			if (t) { m.set(t, (m.get(t) || 0) + 1); }
		}
		return m;
	},
	async getMeta(k) { return this._meta.has(k) ? this._meta.get(k) : null; },
	async setMeta(k, v) { this._meta.set(k, v); },
};

const scopeRoot = mkCollection(1, "ZIAN-Papers", false);

const zian = {
	MARK_ITEM: "ZIAN:",
	store: store,
	pref: (k, d) => (prefs[k] === undefined || prefs[k] === null || prefs[k] === "" ? d : prefs[k]),
	prefRaw: (k, d) => (prefs[k] === undefined || prefs[k] === null ? d : prefs[k]),
	d: (m) => logs.push(String(m)),
	flushDiag: () => {},
	normTitle: normTitle,
	joinPath: (a, b) => String(a).replace(/[\\/]+$/, "") + "\\" + String(b),
	dataPath: (n) => path.join(ZIAN_DIR, n),
	async fileExists(p) { return fs.existsSync(p); },

	// 论文池（只读）
	async paperColumns() { return ["id", "title", "abstract", "authors", "year", "venue", "doi", "pdf_url"]; },
	async query(sql, params, cols) {
		const row = poolRows.get(String(params && params.pid));
		if (!row) { return []; }
		const out = {};
		for (const c of cols) { out[c] = row[c] === undefined ? null : row[c]; }
		return [out];
	},
	paperFromRow(r) {
		return {
			id: r.id, title: r.title, abstract: r.abstract, authors: r.authors,
			year: r.year, venue: r.venue, doi: r.doi, pdfUrl: r.pdf_url,
		};
	},

	// 集合
	async resolveScopeAsync() { return scopeRoot; },
	async refreshCollectionIndex() {
		const allIds = Array.from(collections.keys());
		const rootIds = [];
		const byId = new Map();
		for (const c of collections.values()) {
			byId.set(c.id, { id: c.id, name: c.name, parentID: c.parentID || null });
			if (!c.parentID) { rootIds.push(c.id); }
		}
		return { allIds: allIds, rootIds: rootIds, byId: byId };
	},
	findChildByName(pid, name) {
		for (const c of collections.values()) {
			if (Number(c.parentID || 0) === Number(pid) && c.name === name) { return c.id; }
		}
		return null;
	},
	col(id) { return collections.get(Number(id)) || null; },
	async createCollection(parent, name) {
		const id = ++colSeq;
		const col = mkCollection(id, name, parent.id);
		if (parent._children) { parent._children.push(id); }
		collections.set(id, col);
		return await ZoteroStub.Collections.getAsync(id);
	},
	async collectItemsIn(cids) {
		const out = [];
		for (const cid of cids) {
			const c = collections.get(Number(cid));
			if (!c) { continue; }
			for (const iid of c.getChildItems()) {
				const it = items.get(Number(iid));
				if (it && !it.deleted) { out.push(it); }
			}
		}
		return out;
	},

	// 查重（真实现是 Zotero.Search 三级复核，这里按 arxiv_id / 标题映射模拟）
	async findZoteroItem(paper) {
		const id = String((paper && paper.id) || "").trim();
		if (id && existingZotero.has(id)) { return existingZotero.get(id); }
		return null;
	},

	async runArxivOnce(action, payload, timeout) {
		arxivCalls.push({ action: action, payload: payload, timeout: timeout });
		return arxivResult;
	},
};

/* ---------------------------------------------------------------- 载入被测模块 */

const timers = { timeouts: [], intervals: [] };
const sandbox = {
	console, Date, JSON, Math, Set, Map, Array, Object, String, Number, Boolean,
	Promise, Error, RegExp, TypeError, parseInt, parseFloat, isNaN,
	setTimeout: (fn, ms) => { timers.timeouts.push({ fn: fn, ms: ms }); return timers.timeouts.length; },
	clearTimeout: () => {},
	setInterval: (fn, ms) => { timers.intervals.push({ fn: fn, ms: ms }); return timers.intervals.length; },
	clearInterval: () => {},
	IOUtils: IOUtilsStub,
	Zotero: ZoteroStub,
	Components: { classes: {}, interfaces: {} },
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(`${fs.readFileSync(SRC, "utf8")}\n;globalThis.__I = ZIANIntake;`, sandbox,
	{ filename: "zian-intake.js" });
const I = sandbox.__I;

/* ---------------------------------------------------------------- 工具 */

function resetWorld() {
	// 清库与库外状态（集合里只留作用域根）
	for (const id of Array.from(collections.keys())) {
		if (id !== 1) { collections.delete(id); }
	}
	scopeRoot._itemIDs = [];
	memberships.clear();          // 集合成员表（= Zotero 的 collectionItems）
	inTransaction = false;
	failNextTx = false;
	breakItemMembership = false;
	items.clear();
	store._rows.clear();
	store._themes.clear();
	store._meta.clear();
	storeWrites.length = 0;
	logs.length = 0;
	existingZotero.clear();
	poolRows.clear();
	arxivCalls.length = 0;
	arxivResult = null;
	ioLog.length = 0;
	I._lastMtime = 0;
	I._lastTs = null;
	I._busy = false;
	fs.rmSync(MANIFEST, { force: true });
	fs.rmSync(RECEIPT, { force: true });
}

function writeManifest(obj) {
	fs.writeFileSync(MANIFEST, JSON.stringify(obj, null, 1), "utf8");
}

function readReceipt() {
	return JSON.parse(fs.readFileSync(RECEIPT, "utf8"));
}

function manifestOf(items, ts) {
	return {
		request_ts: ts || 1759163000000,
		generated_at: "2026-09-29T21:10:00+08:00",
		origin: "workbuddy:zian-push",
		items: items,
	};
}

function mkVals(v) { return v; }

(async () => {
	/* ------------------------------------------------------------ 0. 桩件保真性 */

	console.log("0) 桩件保真性：假 store 必须与真 store 同语义（否则测试会假绿）");
	{
		let threw = false;
		try {
			await store.upsertPaper("K0000001", { 不存在字段: 1 });
		}
		catch (e) {
			threw = /未知字段/.test(String(e.message));
		}
		check("假 store 对未知字段抛错（与 zian-store.js 的 upsertPaper 一致）", threw);
		let threw2 = false;
		try {
			await store.upsertTheme("T", { analysisMd: "x" });
		}
		catch (e) {
			threw2 = /未知字段/.test(String(e.message));
		}
		check("假 store 的 upsertTheme 也拒绝未知字段（analysisMd 不是合法键）", threw2);
		check("允许的 paper 键是从真源码抽出来的（不是手抄）",
			REAL_PAPER_KEYS.has("pdfUrl") && REAL_PAPER_KEYS.has("theme") && REAL_PAPER_KEYS.size > 15,
			String(REAL_PAPER_KEYS.size));

		/*
		 * 集合挂载的桩件保真性 —— 这条是 2026-09-30 真机事故（用户在 Zotero 里什么都看不到）
		 * 的回归闸门。真实现：`Collection.addItem` 转调 async 的 `addItems`，而 `addItems`
		 * 第一句是 `Zotero.DB.requireTransaction()`；不在事务里时它**以被拒绝的 Promise 失败**，
		 * 成员也不会写进 `collectionItems`。旧代码正是没 await 它 → 静默成功。
		 */
		{
			const col = mkCollection(999, "桩件保真", 1);
			let rejected = false;
			try {
				await col.addItem(12345);
			}
			catch (e) {
				rejected = true;
			}
			check("桩件保真：不在事务里调 collection.addItem 会失败（真实现是被拒绝的 Promise）", rejected);
			check("桩件保真：失败时成员**不会**进 collectionItems（= 真机现象）",
				membersOfCol(999).size === 0);
			await ZoteroStub.DB.executeTransaction(async () => { await col.addItem(12345); });
			check("桩件保真：放进事务里就真的记上了", membersOfCol(999).has(12345));
			collections.delete(999);
			memberships.delete(999);
		}
	}

	/* ------------------------------------------------------------ 1. 清单缺失/坏掉 */

	console.log("\n1) 清单缺失 / 坏掉 / 缺 request_ts：回执要如实说，且不能瞎建条目");
	{
		resetWorld();
		const r = await I.process(zian, {});
		eq(r.ok, false, "没有清单文件时 ok=false");
		check("说明里给出清单路径", String(r.reason).indexOf(MANIFEST) >= 0, r.reason);
		check("没有清单就不写回执（避免污染对方的轮询）", !fs.existsSync(RECEIPT));

		resetWorld();
		fs.writeFileSync(MANIFEST, "{ 这不是 JSON", "utf8");
		const r2 = await I.process(zian, {});
		eq(r2.ok, false, "非法 JSON 时 ok=false");
		check("写了失败回执（对方轮询要知道失败）", fs.existsSync(RECEIPT));
		eq(readReceipt().ok, false, "回执里 ok=false");

		resetWorld();
		writeManifest({ items: [{ arxiv_id: "2501.00001", title: "无 ts" }] });
		const r3 = await I.process(zian, {});
		eq(r3.ok, false, "缺 request_ts 时 ok=false");
		check("原因里点明 request_ts（否则回执没法配对）",
			String(r3.reason).indexOf("request_ts") >= 0, r3.reason);
		eq(items.size, 0, "缺 request_ts 时不建任何条目");
	}

	/* ------------------------------------------------------------ 2. 正常落库 */

	console.log("\n2) 正常三条：新建（含建集合链）/ 自有库查重跳过 / Zotero 已有条目跳过并补挂");
	{
		resetWorld();
		// ① 已存在于自有库（arxiv_id 命中）
		await store.upsertPaper("K0000099", { id: "2501.00099", title: "已进自有库的论文", theme: "老主题" });
		// ② 已存在于 Zotero（条目存在但不在目标集合下 → 应补挂）
		const oldItem = new ZoteroStub.Item("preprint");
		oldItem.key = "OLDITEM1";
		await oldItem.saveTx();
		await store.upsertPaper("OLDITEM1", { id: "2501.00098", title: "Zotero 里已有的论文" });
		existingZotero.set("2501.00098", oldItem);
		// 上面两行是**测试自己在铺数据**，也会走 storeWrites —— 从这里开始清一次，
		// 后面断言"intake 写了什么"才不会被铺数据的写入污染（这个坑一开始就踩了）。
		storeWrites.length = 0;

		writeManifest(manifestOf([
			{ theme: "多模态遗忘·梯度与偏好优化", arxiv_id: "2604.13016", title: "A New Paper",
				authors: "Ada L, Bo Z", year: "2026", venue: "arXiv", doi: "", abstract: "abs",
				pdf_url: "https://arxiv.org/pdf/2604.13016" },
			{ theme: "老主题", arxiv_id: "2501.00099", title: "已进自有库的论文" },
			{ theme: "多模态遗忘·梯度与偏好优化", arxiv_id: "2501.00098", title: "Zotero 里已有的论文" },
		]));
		const r = await I.process(zian, {});
		eq(r.counts.created, 1, "新建 1 篇");
		eq(r.counts.skipped, 2, "跳过 2 篇");
		eq(r.counts.failed, 0, "失败 0 篇");

		// 集合链：ZIAN-Papers/多模态遗忘/梯度与偏好优化
		const lvl1 = zian.findChildByName(1, "多模态遗忘");
		check("按 `·` 建了一级集合（多模态遗忘）", lvl1 !== null);
		const lvl2 = lvl1 === null ? null : zian.findChildByName(lvl1, "梯度与偏好优化");
		check("按 `·` 建了二级集合（梯度与偏好优化）", lvl2 !== null);
		const created = Array.from(items.values()).filter((i) => i.fields.title === "A New Paper");
		eq(created.length, 1, "新建条目只有一条");
		const it = created[0];
		eq(it.itemType, "preprint", "条目类型是 preprint（与既有条目一致）");
		eq(it.fields.title, "A New Paper", "标题写进去了");
		eq(it.fields.date, "2026", "年份写进 date");
		check("extra 里写了身份标记 ZIAN:<arxiv_id>（插件后续照常认它）",
			String(it.fields.extra).indexOf("ZIAN:2604.13016") >= 0, it.fields.extra);
		check("extra 里也写了主题（ZIAN-THEME:）",
			String(it.fields.extra).indexOf("ZIAN-THEME:多模态遗忘·梯度与偏好优化") >= 0, it.fields.extra);
		check("条目挂到了目标集合下",
			lvl2 !== null && collections.get(lvl2).getChildItems().indexOf(it.id) >= 0);
		check("作者被写进 creators", it.creators.length === 2, JSON.stringify(it.creators));

		// 已有的条目：补挂到目标集合
		check("已在 Zotero 的条目被补挂到目标集合（用户要的「写入已有文件夹」）",
			lvl2 !== null && collections.get(lvl2).getChildItems().indexOf(oldItem.id) >= 0);
		const d3 = r.details.find((d) => d.arxiv_id === "2501.00098");
		check("该条状态是 skipped，且 reason 里说明补挂了集合",
			d3 && d3.status === "skipped" && String(d3.reason).indexOf("补挂") >= 0,
			JSON.stringify(d3));
		const d1 = r.details.find((d) => d.arxiv_id === "2501.00099");
		check("自有库命中的那条 reason 指向自有库",
			d1 && d1.status === "skipped" && String(d1.reason).indexOf("自有库") >= 0,
			JSON.stringify(d1));

		// 回执
		const rc = readReceipt();
		eq(String(rc.request_ts), "1759163000000", "回执回填了同一个 request_ts（配对键）");
		eq(rc.counts.created, 1, "回执里 counts.created=1");
		eq(rc.details.length, 3, "回执里逐条列出 3 条");
		check("回执有 finished_at", !!rc.finished_at);
		check("回执写明来源是插件（便于对方核对）", rc.source === "zian-papers-zotero-plugin");

		// 自有库写入：题录有，summary 没有
		const w = storeWrites.filter((x) => x.kind === "paper");
		eq(w.length, 1, "自有库只写了一行（跳过的两条不写）");
		check("写的是题录字段（title/theme/pdfUrl）",
			w[0].patch.title === "A New Paper" && w[0].patch.theme === "多模态遗忘·梯度与偏好优化"
			&& String(w[0].patch.pdfUrl).indexOf("arxiv.org") >= 0,
			JSON.stringify(w[0].patch));
		check("没有写 summary / extractionData（D4：AI 内容一律由用户按键触发）",
			w[0].patch.summary === undefined && w[0].patch.extractionData === undefined);
		const tw = storeWrites.filter((x) => x.kind === "theme");
		eq(tw.length, 1, "主题行登记了 1 个（只登记 touched 的主题）");
		eq(tw[0].theme, "多模态遗忘·梯度与偏好优化", "登记的是新建那条的主题");
		check("主题行只写 source/paperCount，不写调研报告（不写 analysis）",
			tw[0].patch.analysis === undefined && tw[0].patch.source === "intake",
			JSON.stringify(tw[0].patch));

		// 元数据不再去问 arXiv（清单里题录齐全）
		eq(arxivCalls.length, 0, "清单题录齐全时不调用 arXiv（省时间、避限流）");
	}

	/* ------------------------------------------------------------ 3. 幂等 */

	console.log("\n3) 幂等：同一份清单再跑一次（含 force）不能重复建条目");
	{
		const before = items.size;
		const r = await I.process(zian, { force: true });
		eq(r.counts.created, 0, "重跑时新建 0 篇");
		eq(r.counts.skipped, 3, "重跑时三条全部跳过");
		eq(items.size, before, "库里条目数没变（没有重复建条目）");
		check("重跑也会写回执（对方每次都能拿到结果）", fs.existsSync(RECEIPT));
		// 不带 force 时应该短路，不重复处理
		const r2 = await I.process(zian, {});
		check("不带 force 时短路上一次处理过的清单（记在 meta 里）",
			r2.ok === true && String(r2.reason).indexOf("已经处理过") >= 0, JSON.stringify(r2.reason));
		eq(r2.counts.created, 0, "短路时不建条目");
		const metaTs = await store.getMeta("intake_last_ts");
		eq(String(metaTs), "1759163000000", "request_ts 记进了自有库 meta（便于排查）");

		// 模拟"插件重启"：内存里的 _lastTs 清空，但 meta 里记着 → 不该重复处理
		const writesBefore = storeWrites.length;
		I._lastTs = null;
		const r3 = await I.process(zian, {});
		check("重启后第一次扫描也会短路（读自有库 meta，不白跑一遍）",
			r3.ok === true && String(r3.reason).indexOf("本次会话之前已处理过") >= 0,
			JSON.stringify(r3.reason));
		eq(storeWrites.length, writesBefore, "短路时不写自有库");
	}

	/* ------------------------------------------------------------ 4. 元数据补齐 */

	console.log("\n4) 元数据补齐：清单缺 → 论文池（只读）→ arXiv 直查 → 都没有就不建条目");
	{
		// ① 池里有
		resetWorld();
		poolRows.set("2501.00077", { id: "2501.00077", title: "池里的标题", abstract: "池里的摘要",
			authors: "池里的作者", year: "2024", venue: "arXiv", doi: "", pdf_url: "https://arxiv.org/pdf/2501.00077" });
		writeManifest(manifestOf([
			{ theme: "素材链", arxiv_id: "2501.00077" },   // 只给了 id
		], 1759163000001));
		const r1 = await I.process(zian, {});
		eq(r1.counts.created, 1, "池里有题录时能建成条目");
		const got1 = Array.from(items.values()).find((i) => i.fields.title === "池里的标题");
		check("标题来自论文池（只读查询）", !!got1, JSON.stringify(Array.from(items.values()).map((i) => i.fields.title)));
		eq(arxivCalls.length, 0, "池里能拿到时不去打 arXiv（避免限流）");

		// ② 池里没有 → arXiv 直查
		resetWorld();
		arxivResult = { ok: true, count: 1, papers: [{ id: "2501.00066", title: "arXiv 上的标题",
			abstract: "arXiv 上的摘要", pdf_url: "https://arxiv.org/pdf/2501.00066", year: "2025", source: "arxiv" }] };
		writeManifest(manifestOf([{ theme: "素材链", arxiv_id: "2501.00066" }], 1759163000002));
		const r2 = await I.process(zian, {});
		eq(r2.counts.created, 1, "池里没有时用 arXiv 直查也能建");
		eq(arxivCalls.length, 1, "调用了一次 arXiv 桥接");
		eq(arxivCalls[0].action, "search", "走的是 search（绝不走 import：那条路会写池）");
		check("没有调用 importExternal（D1：论文池只读）",
			arxivCalls.every((c) => c.action !== "import"));

		// ③ 都拿不到 → failed，绝不建无法辨认的条目
		resetWorld();
		arxivResult = { ok: false, error: "arXiv 429" };
		writeManifest(manifestOf([{ theme: "素材链" }], 1759163000003));
		const r3 = await I.process(zian, {});
		eq(r3.counts.created, 0, "拿不到标题时不建条目");
		eq(r3.counts.failed, 1, "如实报失败");
		eq(items.size, 0, "库里没有新条目");
		check("失败原因说清是拿不到标题", String(r3.details[0].reason).indexOf("标题") >= 0,
			JSON.stringify(r3.details[0]));
	}

	/* ------------------------------------------------------------ 5. 路径与原子写 */

	console.log("\n5) 路径与原子写：pref 可覆盖、默认落在数据目录、回执与清单同目录");
	{
		delete prefs.intakePath;
		eq(I.manifestPath(zian), path.join(ZIAN_DIR, "zian-intake.json"), "默认清单路径 = 数据目录/zian/");
		eq(I.resultPath(zian), path.join(ZIAN_DIR, "zian-intake-result.json"), "回执与清单同目录");
		prefs.intakePath = path.join(TMP, "别处", "清单.json");
		eq(I.manifestPath(zian), prefs.intakePath, "pref 指定时以 pref 为准");
		eq(I.resultPath(zian), path.join(TMP, "别处", "zian-intake-result.json"),
			"回执跟着清单走（同目录）");
		delete prefs.intakePath;

		// 原子写：先写 .tmp 再 move，且不留残渣
		const target = path.join(ZIAN_DIR, "原子写测试.json");
		const w = await I.writeAtomic(target, "{\"a\":1}\n");
		check("writeAtomic 成功", w.ok === true, JSON.stringify(w));
		eq(fs.readFileSync(target, "utf8"), "{\"a\":1}\n", "内容正确落地");
		const leftover = fs.readdirSync(ZIAN_DIR).filter((n) => n.indexOf(".tmp-") >= 0);
		eq(leftover.length, 0, "没有残留的 .tmp 文件");
		check("先写临时文件再 move（对方读不到半个文件）",
			ioLog.some((l) => l.indexOf("move:") === 0 && l.indexOf("原子写测试.json") >= 0),
			JSON.stringify(ioLog));
		fs.rmSync(target, { force: true });

		// 回执要写到一个**还不存在**的目录里时，也必须自己建目录 ——
		// 少了这一步，表现就是"推送成功但没有回执"，而对方只认回执 ⇒ 判定失败。
		const deepDir = path.join(TMP, "还不存在的目录", "更深");
		const deepPath = path.join(deepDir, "zian-intake-result.json");
		const w2 = await I.writeAtomic(deepPath, "{\"ok\":true}\n");
		check("目标目录不存在时会自己建目录（否则永远没有回执）", w2.ok === true, JSON.stringify(w2));
		check("深层路径的文件真的写出来了", fs.existsSync(deepPath));
	}

	/* ------------------------------------------------------------ 6. 轮询 */

	console.log("\n6) 轮询：启动 8 秒首扫、之后 60 秒看 mtime；mtime 不变不重复处理");
	{
		resetWorld();
		timers.timeouts.length = 0;
		timers.intervals.length = 0;
		writeManifest(manifestOf([{ theme: "轮询主题", arxiv_id: "2501.00055", title: "轮询论文" }], 1759163000004));
		I.watchStart(zian);
		eq(timers.timeouts.length, 1, "注册了一个首扫定时器");
		eq(timers.timeouts[0].ms, I.SCAN_FIRST_MS, "首扫延迟 = 8000ms");
		eq(timers.intervals.length, 1, "注册了一个轮询定时器");
		eq(timers.intervals[0].ms, I.SCAN_EVERY_MS, "轮询间隔 = 60000ms");
		check("启动时把清单路径写进诊断（用户能看到在盯哪个文件）",
			logs.some((l) => l.indexOf("[intake] 已起轮询") >= 0 && l.indexOf("zian-intake.json") >= 0),
			JSON.stringify(logs.filter((l) => l.indexOf("intake") >= 0)));

		// 手动触发首扫
		await timers.timeouts[0].fn();
		eq(store._rows.size, 1, "首扫处理了清单（建了 1 篇）");
		// 再触发轮询：mtime 未变 → 不应再处理
		const before = storeWrites.length;
		await timers.intervals[0].fn();
		eq(storeWrites.length, before, "mtime 未变时轮询不做事");
		// mtime 变化 → 处理（同一份清单因为 _lastTs 短路，但会走一遍 process）
		fs.writeFileSync(MANIFEST, JSON.stringify(manifestOf([{ theme: "轮询主题", arxiv_id: "2501.00055", title: "轮询论文" }], 1759163000005), null, 1));
		await timers.intervals[0].fn();
		check("mtime 变化后轮询会再看一次清单",
			logs.some((l) => l.indexOf("request_ts=1759163000005") >= 0),
			JSON.stringify(logs.slice(-4)));
		// 通道状态行：真机第一次推送时只有诊断可看，"路径写错/目录没建"要能一眼看出来
		logs.length = 0;
		await I.reportState(zian);
		const stateLine = logs.find((l) => l.indexOf("[intake] 通道状态") >= 0) || "";
		check("启动时把通道状态写进诊断（清单路径/存在/目录/上次 ts）",
			stateLine.indexOf("zian-intake.json") >= 0 && stateLine.indexOf("存在=") >= 0
			&& stateLine.indexOf("上次处理的 request_ts=") >= 0, stateLine);
		I.watchStop();
	}

	console.log("\n7) 跨仓契约：WorkBuddy 侧真实产出的清单（writeIntake 跑出来的原文）必须能消费");
	{
		/*
		 * 这份 JSON 不是手编的：是用 DRZIAN 侧**真实的**写清单代码产出的
		 *   （`.catpaw/skills/zian-push/scripts/zian_common.py` 的 normalize_item + writeIntake，
		 *    即 push.py 的那条路径），只把 intake_dir 指到临时目录。原样贴在这里当契约样本，
		 * 这样"两边字段口径走样"会在离线就被抓住，而不是等到真机推送失败。
		 *
		 * 样本特意覆盖了三个边界：
		 *   ① authors/year 是**字符串**（真实路径会 normalize；我的消费端也要能容下 list/int，见下方断言）
		 *   ② theme 带 `|`（多主题）→ 两个集合都要挂上
		 *   ③ 多了一个协议外的 generated_at → 必须被忽略而不是整单拒绝
		 */
		const FIXTURE = {
			request_ts: 1790688775958,
			generated_at: "2026-09-29T21:32:55+0800",
			origin: "workbuddy:zian-push",
			items: [
				{ theme: "多模态遗忘·梯度与偏好优化", arxiv_id: "2604.13016",
					title: "Sample Paper One", authors: "Ada L, Bo Z", year: "2026",
					venue: "arXiv", doi: "", abstract: "abs one",
					pdf_url: "https://arxiv.org/pdf/2604.13016" },
				{ theme: "DPO·理论根基|素材链", arxiv_id: "2501.00042",
					title: "Multi Theme Paper", authors: "Solo Author", year: "2024",
					venue: "ICLR", doi: "10.1/x", abstract: "abs two", pdf_url: "" },
				{ theme: "素材链", arxiv_id: "2501.00043", title: "Enrich Me",
					authors: "", year: "", venue: "", doi: "", abstract: "", pdf_url: "" },
			],
		};
		check("契约样本的顶层键与协议一致（多一个 generated_at，应被忽略）",
			Object.keys(FIXTURE).join(",") === "request_ts,generated_at,origin,items");
		check("契约样本每个 item 恰好是协议那 9 个字段",
			FIXTURE.items.every((it) => Object.keys(it).join(",")
				=== "theme,arxiv_id,title,authors,year,venue,doi,abstract,pdf_url"),
			JSON.stringify(Object.keys(FIXTURE.items[0])));
		check("契约样本里没有 summary / analysis（D4）",
			JSON.stringify(FIXTURE).indexOf("summary") < 0
			&& JSON.stringify(FIXTURE).indexOf("analysis") < 0);

		// 消费端要容下"没走 normalize 的输入"（list/int / 缺字段）—— 真实路径虽然会 normalize，
		// 但契约上不能假设对方一定 normalize：这里直接喂 list + int 验证它不炸。
		const n1 = I.normalizeItem({ theme: "T", arxiv_id: "x", title: "t",
			authors: ["A", "B"], year: 2026 });
		eq(n1.authors, "A,B", "authors 是数组时被合成字符串（不炸）");
		eq(n1.year, "2026", "year 是整数时被转成字符串（不炸）");

		resetWorld();
		// 池里给第三篇准备题录（它清单里是空的）→ 验证补齐链路在真实样本上工作
		poolRows.set("2501.00043", { id: "2501.00043", title: "Pool Title For Enrich",
			abstract: "pool abs", authors: "Pool Author", year: "2023", venue: "arXiv",
			doi: "", pdf_url: "https://arxiv.org/pdf/2501.00043" });
		writeManifest(FIXTURE);
		const r = await I.process(zian, {});
		eq(r.counts.created, 3, "三篇都建起来了");
		eq(r.counts.skipped, 0, "没有跳过");
		eq(r.counts.failed, 0, "没有失败");

		// 多主题：`DPO·理论根基|素材链` → 两个集合都要有这篇
		const dpo = zian.findChildByName(1, "DPO");
		const dpoTheory = dpo === null ? null : zian.findChildByName(dpo, "理论根基");
		const sucai = zian.findChildByName(1, "素材链");
		const multi = Array.from(items.values()).find((i) => i.fields.title === "Multi Theme Paper");
		check("多主题条目的集合链 A·B 建起来了", dpoTheory !== null);
		check("多主题条目挂到了 A/B 下",
			!!multi && dpoTheory !== null && collections.get(dpoTheory).getChildItems().indexOf(multi.id) >= 0);
		check("多主题条目也挂到了第二个主题（C）下",
			!!multi && sucai !== null && collections.get(sucai).getChildItems().indexOf(multi.id) >= 0);
		const mw = storeWrites.find((x) => x.kind === "paper" && x.patch && x.patch.title === "Multi Theme Paper");
		eq(mw && mw.patch.theme, "DPO·理论根基|素材链", "自有库里的 theme 保留原串（多主题约定）");

		// 补齐链路：第三篇清单里 authors/year/abstract 是空的 → 用池里那份补**缺的字段**，
		// 已有的标题保持清单里的值（清单是委托方的意图，不能被池里那份覆盖）。
		// 注：真实 push 侧不会写出空标题的条目（normalize_item 直接拒），所以这里只能这样测。
		const enriched = storeWrites.find((x) => x.kind === "paper" && x.patch && x.patch.id === "2501.00043");
		check("清单缺的字段（作者/摘要/年份）用池里那份补齐",
			!!enriched && enriched.patch.authors === "Pool Author"
			&& enriched.patch.abstract === "pool abs" && enriched.patch.year === "2023",
			JSON.stringify(enriched && enriched.patch));
		eq(enriched && enriched.patch.title, "Enrich Me", "标题保持清单给的值（不被池里那份覆盖）");
		// 回执要能认出每一条（对方核验按它显示）
		const det = r.details || [];
		check("回执逐条带 title 与 arxiv_id（对方核验才能显示是哪篇）",
			det.length === 3 && det.every((x) => !!x.title && "arxiv_id" in x),
			JSON.stringify(det.map((x) => [x.arxiv_id, x.title])));
		const detEnriched = det.find((x) => x.arxiv_id === "2501.00043");
		eq(detEnriched && detEnriched.title, "Enrich Me", "回执里报的是最终的标题（含补齐结果）");
		eq(readReceipt().counts.created, 3, "回执的 counts 与处理结果一致");
		eq(String(readReceipt().origin), "workbuddy:zian-push", "回执回填 origin（便于对方配对来源）");
	}

	console.log("\n8) arXiv id 版本后缀（vN）：两边口径必须一致，否则会重复建条目");
	{
		// 复核 WorkBuddy 侧代码时发现的差异：它的 norm_arxiv() 剥 vN，插件原来看原样。
		// 场景：清单带 `2401.00001v2`、自有库存 `2401.00001`。
		eq(I.normArxivId("2401.00001v2"), "2401.00001", "剥掉 vN 后缀");
		eq(I.normArxivId(" cs/9901001V3 "), "cs/9901001", "老式 id 与大小写 V 也剥");
		eq(I.normArxivId("2401.00001"), "2401.00001", "没有后缀时不动");

		resetWorld();
		await store.upsertPaper("K0000007", { id: "2401.00001", title: "Versioned Paper" });
		writeManifest(manifestOf([
			{ theme: "素材链", arxiv_id: "2401.00001v2", title: "Versioned Paper" },
		], 1759163000006));
		const r = await I.process(zian, {});
		eq(r.counts.created, 0, "带 vN 的清单条目不会重复建（第一级查重命中）");
		eq(r.counts.skipped, 1, "被跳过");
		eq(items.size, 0, "库里没有新条目");

		// 反向：清单不带 vN、自有库带 vN（历史数据可能有）→ 也要命中
		resetWorld();
		await store.upsertPaper("K0000008", { id: "2401.00002v1", title: "Legacy Versioned" });
		writeManifest(manifestOf([
			{ theme: "素材链", arxiv_id: "2401.00002", title: "Legacy Versioned" },
		], 1759163000007));
		const r2 = await I.process(zian, {});
		eq(r2.counts.skipped, 1, "自有库那行带 vN 时也能命中（索引侧也归一化）");

		// 真的新建时，写进 extra 的身份标记也不能带 vN（否则与既有条目对不上）
		resetWorld();
		writeManifest(manifestOf([
			{ theme: "素材链", arxiv_id: "2401.00003v4", title: "Fresh Versioned" },
		], 1759163000008));
		const r3 = await I.process(zian, {});
		eq(r3.counts.created, 1, "库里真没有时照常新建");
		const fresh = Array.from(items.values()).find((i) => i.fields.title === "Fresh Versioned");
		check("条目 extra 里的身份标记写的是剥掉 vN 的 id",
			!!fresh && String(fresh.fields.extra).indexOf("ZIAN:2401.00003") >= 0
			&& String(fresh.fields.extra).indexOf("v4") < 0,
			fresh && fresh.fields.extra);
		const w = storeWrites.find((x) => x.kind === "paper" && x.patch && x.patch.title === "Fresh Versioned");
		eq(w && w.patch.id, "2401.00003", "自有库里的 arxiv_id 也不带 vN");
	}

	console.log("\n9) 挂集合：必须在事务里 + await + 回读确认（2026-09-30 真机静默失败的回归）");
	{
		// ① 正常路径：条目必须**真的**出现在集合成员表里
		resetWorld();
		writeManifest(manifestOf([
			{ theme: "回归主题·子级", arxiv_id: "2401.00009", title: "Attach Me" },
		], 1759163000009));
		const r = await I.process(zian, {});
		eq(r.counts.created, 1, "条目建成");
		const lvl1 = zian.findChildByName(1, "回归主题");
		const lvl2 = lvl1 === null ? null : zian.findChildByName(lvl1, "子级");
		const it = Array.from(items.values()).find((i) => i.fields.title === "Attach Me");
		check("条目真的进了 collectionItems（直读成员表，不看 API 返回值）",
			!!lvl2 && !!it && membersOfCol(lvl2).has(it.id),
			JSON.stringify({ col: lvl2, item: it && it.id, members: lvl2 ? Array.from(membersOfCol(lvl2)) : [] }));
		eq(r.details[0].reason, "", "正常路径下回执里没有异常说明（说明回读确认过）");

		// ② 集合侧 API 失败 → 退路（item.addToCollection + saveTx）要能把它挂上
		resetWorld();
		failNextTx = true;      // 第一次进事务就失败
		writeManifest(manifestOf([
			{ theme: "退路主题", arxiv_id: "2401.00010", title: "Fallback Attach" },
		], 1759163000010));
		const r2 = await I.process(zian, {});
		const col2 = zian.findChildByName(1, "退路主题");
		const it2 = Array.from(items.values()).find((i) => i.fields.title === "Fallback Attach");
		check("集合侧失败时用 item 侧退路挂上了",
			!!col2 && !!it2 && membersOfCol(col2).has(it2.id),
			JSON.stringify({ col: col2, item: it2 && it2.id }));
		eq(r2.details[0].reason, "", "退路成功时回执不报错");

		// ③ 两条路都不生效 → **必须**在回执里说出来，绝不允许静默成功
		resetWorld();
		failNextTx = true;
		breakItemMembership = true;
		writeManifest(manifestOf([
			{ theme: "失败主题", arxiv_id: "2401.00011", title: "Silent Fail" },
		], 1759163000011));
		const r3 = await I.process(zian, {});
		const col3 = zian.findChildByName(1, "失败主题");
		const it3 = Array.from(items.values()).find((i) => i.fields.title === "Silent Fail");
		check("两条路都失败时集合成员确实没有（桩件如实）",
			!!col3 && !!it3 && !membersOfCol(col3).has(it3.id));
		check("**回执里明确写出挂集合失败**（不再静默报 created）",
			String(r3.details[0].reason).indexOf("回读确认不到") >= 0,
			JSON.stringify(r3.details[0]));
	}

	console.log("\n10) 顶层集合（top_level / scope=top）：复用已有顶层 + 新建顶层 + 缓存隔离");
	{
		resetWorld();
		// 预先建一个顶层已有集合「企业大模型」（与 ZIAN-Papers 并列）
		const existingTop = mkCollection(210, "企业大模型", false);

		// ① manifest 级 top_level=true：复用已有顶层「企业大模型」，新建 OpenAI/LLM，绝不碰 ZIAN-Papers
		const man1 = {
			request_ts: 1759163000101,
			origin: "test-top-reuse",
			top_level: true,
			items: [
				{ theme: "企业大模型·OpenAI·LLM", arxiv_id: "2508.10925", title: "gpt-oss" },
			],
		};
		writeManifest(man1);
		const r1 = await I.process(zian, {});
		eq(r1.counts.created, 1, "顶层复用模式下新建 1 篇");
		eq(zian.findChildByName(1, "企业大模型"), null, "ZIAN-Papers 下绝不创建「企业大模型」");
		const openaiId = zian.findChildByName(existingTop.id, "OpenAI");
		const llmId = openaiId === null ? null : zian.findChildByName(openaiId, "LLM");
		check("复用了已有顶层「企业大模型」并在其下建了 OpenAI/LLM", !!openaiId && !!llmId);
		const it1 = Array.from(items.values()).find((i) => i.fields.title === "gpt-oss");
		check("条目确实挂到了顶层「企业大模型/OpenAI/LLM」", !!llmId && !!it1 && membersOfCol(llmId).has(it1.id));

		// ② 混合清单：默认走 ZIAN-Papers，单条 scope="top" 新建全新顶层集合「新顶层·子目录」
		const man2 = {
			request_ts: 1759163000102,
			origin: "test-top-new",
			items: [
				{ theme: "同名主题", arxiv_id: "2508.10926", title: "Under Scope" },
				{ theme: "同名主题", arxiv_id: "2508.10927", title: "Under Top", scope: "top" },
				{ theme: "新顶层·子目录", arxiv_id: "2508.10928", title: "Brand New Top", top_level: true },
			],
		};
		writeManifest(man2);
		const r2 = await I.process(zian, {});
		eq(r2.counts.created, 3, "混合清单新建 3 篇");
		eq(r2.counts.failed, 0, "混合清单失败 0 篇");

		const scopeSameId = zian.findChildByName(1, "同名主题");
		const idx2 = await zian.refreshCollectionIndex();
		const topSameId = I.findTopLevelByName(idx2, "同名主题");
		const newTopId = I.findTopLevelByName(idx2, "新顶层");
		const newSubId = newTopId === null ? null : zian.findChildByName(newTopId, "子目录");

		check("同名主题在 ZIAN-Papers 下和顶层分别独立创建（缓存未串台）",
			!!scopeSameId && !!topSameId && scopeSameId !== topSameId);
		const itScope = Array.from(items.values()).find((i) => i.fields.title === "Under Scope");
		const itTop = Array.from(items.values()).find((i) => i.fields.title === "Under Top");
		const itNew = Array.from(items.values()).find((i) => i.fields.title === "Brand New Top");
		check("Under Scope 挂在 ZIAN-Papers/同名主题", !!itScope && membersOfCol(scopeSameId).has(itScope.id));
		check("Under Top 挂在顶层 同名主题", !!itTop && membersOfCol(topSameId).has(itTop.id));
		check("全新顶层集合「新顶层/子目录」创建成功", !!newTopId && !!newSubId);
		check("Brand New Top 挂在 新顶层/子目录", !!itNew && membersOfCol(newSubId).has(itNew.id));
	}

	console.log("\n== 结果 ==");
	console.log("  通过 " + pass + "，失败 " + fails.length);
	if (fails.length) {
		console.log("  失败：" + fails.join("；"));
	}
	process.exit(fails.length ? 1 : 0);
})().catch((e) => {
	console.log("\n测试自身抛异常（多半是桩件不对）：");
	console.log(e && e.stack ? e.stack : e);
	process.exit(1);
});
