/*
 * 解耦后的数据通路测试（插件自有库 + 论文池只读导入）。
 *
 * 为什么必须重写这套测试：解耦删掉了整个跨库同步层（outbox / Python 执行器 /
 * 三道写入闸门 / 观察者），旧的 write_smoke.js / edit_test.js 测的正是那些东西，
 * 它们现在要么全失败、要么变成"测一个不存在的行为"的假测试。
 *
 * 这个文件锁住的是**新架构的几条关键性质**（每条都有代价教训）：
 *   1. 结构性防回归：zian.js 里不许再出现任何"写论文池"的语句、不许再有 outbox/闸门调用。
 *      这类东西一旦悄悄长回来，用户就会重新回到"改了不知道有没有生效"的状态。
 *   2. 主题 = 文件夹路径，且**只认叶子文件夹**（中间层目录不算主题，
 *      否则主题集合会被 DPO/GRPO 这种目录名污染 —— 老架构实测把 26 个主题污染成 29 个）。
 *   3. 导入是"只补空字段"：agent/用户写进自有库的内容不会被论文池里的旧值覆盖。
 *   4. 改一个字段不能把别的字段清空（保存"核心问题"不能丢掉总结与人工修订）。
 *   5. 第二次读同一篇论文**不再碰论文池**（解耦的意义就在这：池子只是初始来源）。
 *
 * 真 SQL：node 24 自带 node:sqlite，这里用它同时实现
 *   · Zotero.DBConnection（自有库，位置参数、ON CONFLICT upsert）
 *   · mozIStorageConnection（论文池，只读：createStatement/params/executeStep/row）
 * 所以列名拼错、SQL 语法错都会当场暴露。
 *
 * 用法：node decouple_test.js
 */

const fs = require("fs");
const os = require("os");
const path = require("path");
const vm = require("vm");
const { DatabaseSync } = require("node:sqlite");

const PLUGIN = __dirname;
const STORE_SRC = fs.readFileSync(path.join(PLUGIN, "chrome", "content", "zian-store.js"), "utf8");
const ZIAN_SRC = fs.readFileSync(path.join(PLUGIN, "chrome", "content", "zian.js"), "utf8");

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

/* ---------------------------------------------------------------- 真 SQL 适配器 */

/** Zotero.DBConnection 形状（自有库用；位置参数 ?） */
class StoreConn {
	constructor(p) {
		this.path = p;
		this.db = new DatabaseSync(p);
	}
	_bind(params) {
		if (params === undefined || params === null) {
			return [];
		}
		if (!Array.isArray(params)) {
			params = [params];
		}
		return params.map((v, i) => {
			if (typeof v === "boolean") {
				throw new Error("Invalid boolean parameter " + i);
			}
			if (v === undefined) {
				throw new Error("参数 " + i + " 是 undefined");
			}
			return v;
		});
	}
	async queryAsync(sql, params) {
		const st = this.db.prepare(sql);
		if (/^\s*(select|pragma)/i.test(sql)) {
			return st.all(...this._bind(params));
		}
		st.run(...this._bind(params));
		return [];
	}
	async valueQueryAsync(sql, params) {
		const rows = this.db.prepare(sql).all(...this._bind(params));
		return rows.length ? Object.values(rows[0])[0] : false;
	}
	async closeDatabase() {
		this.db.close();
	}
}

/** mozIStorageConnection 形状（论文池用；命名参数、同步语句 API），并统计被问了几次 */
class PoolConn {
	constructor(p, stats) {
		this.db = new DatabaseSync(p);
		this.stats = stats;
	}
	createStatement(sql) {
		this.stats.statements++;
		if (/^\s*(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|REPLACE)/i.test(sql)) {
			this.stats.writes.push(sql);
		}
		const st = this.db.prepare(sql);
		const params = {};
		let rows = null;
		return {
			params,
			executeStep() {
				if (rows === null) {
					// node:sqlite 的命名参数按"裸名字"匹配（键带 : $ @ 前缀反而会
					// 报 Unknown named parameter）—— 适配器这里必须和真行为一致。
					const named = {};
					for (const [k, v] of Object.entries(params)) {
						named[k] = v;
					}
					rows = st.all(named);
				}
				if (!rows.length) {
					return false;
				}
				this.row = rows.shift();
				return true;
			},
			finalize() {},
		};
	}
	close() {}
}

/* ---------------------------------------------------------------- 极简 DOM 桩 */

/**
 * 面板渲染（paint）必须真跑一遍。
 *
 * 为什么值得为它写桩：paint 是**用户唯一看得见**的路径，而且它有一堆
 * "拿 A 当数组遍历、拿 B 当对象取属性"的地方。实测踩过一次：
 * renderContent 把 themeCardsFor 的整个返回对象塞进 data.cards，
 * 而 paint 里 `for (const c of cards)` → 对普通对象 for...of 直接抛
 * "is not iterable"，表现是**面板整块渲染不出来**。这类错误在 node 里跑一遍就现形。
 */
let nodeSeq = 0;
function makeNode(tag) {
	const node = {
		tagName: String(tag).toUpperCase(),
		_nodeId: ++nodeSeq,
		children: [],
		attributes: {},
		listeners: {},
		style: {},
		textContent: "",
		value: "",
		rows: 0,
		ownerDocument: null,
		setAttribute(k, v) {
			this.attributes[k] = v;
			if (k === "class") {
				this.className = v;
			}
			if (k === "style") {
				for (const part of String(v).split(";")) {
					const i = part.indexOf(":");
					if (i > 0) {
						this.style[part.slice(0, i).trim()] = part.slice(i + 1).trim();
					}
				}
			}
		},
		getAttribute(k) { return this.attributes[k]; },
		appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
		removeChild(c) {
			const i = this.children.indexOf(c);
			if (i >= 0) { this.children.splice(i, 1); }
			return c;
		},
		replaceChildren() {
			this.children = [];
			this.textContent = "";
		},
		addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
		focus() { this.focused = true; },
		querySelector(sel) {
			const cls = sel.replace(/^\./, "");
			if (this.className === cls) { return this; }
			return this._find((n) => n.className === cls);
		},
		_find(pred) {
			for (const c of this.children) {
				if (pred(c)) { return c; }
				const r = c._find ? c._find(pred) : null;
				if (r) { return r; }
			}
			return null;
		},
		_findAll(pred, out) {
			out = out || [];
			for (const c of this.children) {
				if (pred(c)) { out.push(c); }
				if (c._findAll) { c._findAll(pred, out); }
			}
			return out;
		},
	};
	return node;
}

function makeDoc() {
	const doc = {
		createElementNS(ns, tag) {
			const n = makeNode(tag);
			n.ownerDocument = doc;
			return n;
		},
	};
	return doc;
}

/* ---------------------------------------------------------------- 临时目录与桩件 */

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "zian-decouple-"));
const DATA_DIR = path.join(TMP, "zotero-data");
fs.mkdirSync(DATA_DIR, { recursive: true });
const PROFILE_DIR = path.join(TMP, "profile");
fs.mkdirSync(PROFILE_DIR, { recursive: true });

// 论文池：真建一个 sqlite，只有 papers 表（插件只允许读它）
const POOL_PATH = path.join(TMP, "pool.sqlite");
const poolStats = { statements: 0, writes: [] };
{
	const db = new DatabaseSync(POOL_PATH);
	db.exec(`CREATE TABLE papers (
		id TEXT PRIMARY KEY, title TEXT, authors TEXT, abstract TEXT, pdf_url TEXT,
		year TEXT, summary TEXT, theme TEXT, published_date TEXT, conference TEXT,
		keywords TEXT, core_question TEXT, general_phenomena TEXT,
		method_solutions_json TEXT, manual_phenomena TEXT, manual_solutions TEXT,
		summary_provider TEXT, summary_model_name TEXT, citation_count INTEGER,
		influential_citation_count INTEGER, doi TEXT, venue TEXT, extraction_data TEXT)`);
	const ins = db.prepare(`INSERT INTO papers VALUES (
		:id, :title, :authors, :abstract, :pdf, :year, :summary, :theme, :pdate, :conf,
		:kw, :cq, :gp, :msj, :mp, :ms, :sp, :sm, :cc, :ic, :doi, :venue, :ed)`);
	const rows = [
		{
			id: "2501.12948", title: "池里的 DeepSeek-R1", authors: '["A","B"]',
			abstract: "池里的摘要", pdf: "http://x/1.pdf", year: "2025",
			summary: "## 一、核心问题\n池里的八点总结", theme: "池里的主题·不该用",
			pdate: "2025-01-21", conf: "arXiv", kw: '["RL","GRPO"]',
			cq: "池里的核心问题", gp: "池里抽的现象", msj: '[{"method":"M1","solution":"S1"}]',
			mp: "池里的人工现象", ms: "池里的人工方案", sp: "skill", sm: "agent",
			cc: 120, ic: 30, doi: "10.48550/arXiv.2501.12948", venue: "arXiv",
			ed: '{"sections":{"a":"A"},"extract":{"metadata":[{"type":"dataset","name":"MATH"}]}}',
		},
		{
			id: "2402.03300", title: "池里的 DeepSeekMath", authors: '["C"]',
			abstract: "摘要2", pdf: "", year: "2024", summary: "", theme: "池里的主题2",
			pdate: "2024-02-05", conf: "arXiv", kw: "[]", cq: "", gp: "", msj: "", mp: "", ms: "",
			sp: "", sm: "", cc: 0, ic: 0, doi: "", venue: "arXiv", ed: "",
		},
	];
	for (const r of rows) {
		ins.run({
			id: r.id, title: r.title, authors: r.authors, abstract: r.abstract, pdf: r.pdf,
			year: r.year, summary: r.summary, theme: r.theme, pdate: r.pdate, conf: r.conf,
			kw: r.kw, cq: r.cq, gp: r.gp, msj: r.msj, mp: r.mp, ms: r.ms, sp: r.sp, sm: r.sm,
			cc: r.cc, ic: r.ic, doi: r.doi, venue: r.venue, ed: r.ed,
		});
	}
	db.close();
}

const IOUtilsStub = {
	async makeDirectory(p) { fs.mkdirSync(p, { recursive: true }); },
	async exists(p) { return fs.existsSync(p); },
	async copy(a, b) { fs.copyFileSync(a, b); },
	async remove(p) { fs.rmSync(p, { force: true }); },
	async getChildren(p) { return fs.readdirSync(p).map((n) => path.join(p, n)); },
	async readUTF8(p) { return fs.readFileSync(p, "utf8"); },
};

const prefs = {};
const logLines = [];
const ctx = {
	console,
	setTimeout: (fn) => { void fn; return 0; },
	clearTimeout: () => {},
	setInterval: () => 0,
	clearInterval: () => {},
	HTML_NS: "http://www.w3.org/1999/xhtml",
	CSS: { escape: (s) => String(s) },
	IOUtils: IOUtilsStub,
	PathUtils: { join: (...a) => a.join("\\") },
	Components: { interfaces: {} },
	Ci: { nsIFile: function () {} },
	Cc: {},
	Services: {
		dirsvc: { get: () => ({ path: PROFILE_DIR }) },
		storage: {
			openDatabase() {
				return new PoolConn(POOL_PATH, poolStats);
			},
		},
	},
	Zotero: {
		debug: (m) => logLines.push(String(m)),
		warn: () => {},
		logError: (e) => logLines.push("ERR " + e),
		DataDirectory: { dir: DATA_DIR },
		DBConnection: StoreConn,
		Libraries: { userLibraryID: 1 },
		Prefs: {
			get: (k) => prefs[k.replace("extensions.zian.", "")],
			set: (k, v) => { prefs[k.replace("extensions.zian.", "")] = v; },
			// 真 Zotero 的这两个都会自动补 `extensions.zotero.` 前缀（xpcom/prefs.js），
			// 桩件同样只留下 `extensions.zian.` 之后的那一段作为键。
			prefHasUserValue: (k) => Object.prototype.hasOwnProperty.call(
				prefs, k.replace("extensions.zian.", "")),
			clear: (k) => { delete prefs[k.replace("extensions.zian.", "")]; },
		},
		File: {
			pathToFile: (p) => ({ exists: () => fs.existsSync(p), path: p }),
			getContents: (p) => fs.readFileSync(p, "utf8"),
			putContents: () => {},
			getContentsAsync: async (p) => fs.readFileSync(p, "utf8"),
		},
		Items: { get: () => null },
		Item: class { constructor(t) { this.itemType = t; } },
		Search: class { async search() { return []; } },
		getMainWindow: () => null,
		Utilities: { Internal: { subprocess: async () => "" } },
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(
	STORE_SRC + "\n;globalThis.__S = ZIANStore;\n"
	+ ZIAN_SRC + "\n;globalThis.__Z = ZIAN;\n;globalThis.__EF = EDIT_FIELDS;\n"
	+ ";globalThis.__STALE = STALE_PREFS;\n",
	ctx, { filename: "zian-bundle.js" });

const S = ctx.__S;
const Z = ctx.__Z;
Z.d = (m) => logLines.push(m);
Z.flushDiag = () => {};
Z.alert = () => {};
Z.confirm = () => true;
Z.init({ id: "zian-papers@local", version: "test", rootURI: "file:///E:/x/" });

/* ---------------------------------------------------------------- 集合树索引 */

/**
 * 造一棵真实形状的集合树：
 *   ZIAN-Papers(85)
 *     ├ DPO(89)                ← 有子文件夹：分类目录，不算主题
 *     │   └ 免参考与margin(90)  ← 叶子
 *     └ GRPO(91)
 *         └ 理论基础(92)        ← 叶子
 * 论文 A 挂在 89/90（整条祖先链，与真实导入一致）→ 主题应只有 免参考与margin 那条
 * 论文 B 挂在 92 与 90 → 多主题，必须按码点排序并用 | 连接
 */
const COLS = [
	{ id: 85, name: "ZIAN-Papers", parent: null },
	{ id: 89, name: "DPO", parent: 85 },
	{ id: 90, name: "免参考与margin", parent: 89 },
	{ id: 91, name: "GRPO", parent: 85 },
	{ id: 92, name: "理论基础", parent: 91 },
];
function makeIndex() {
	const byId = new Map();
	const children = new Map();
	const rootIds = [];
	for (const c of COLS) {
		byId.set(c.id, { id: c.id, name: c.name, parent: c.parent });
		if (!children.has(c.parent)) {
			children.set(c.parent, []);
		}
		if (c.parent === null) {
			rootIds.push(c.id);
		}
		else {
			children.get(c.parent).push(c.id);
		}
	}
	return {
		ts: Date.now(), libID: 1, byId, children, rootIds,
		allIds: COLS.map((c) => c.id), source: "db",
	};
}
Z._colIdx = makeIndex();
Z.resolveScope = () => ({ id: 85, name: "ZIAN-Papers", libraryID: 1 });
Z.scopeIDs = () => new Set(COLS.map((c) => c.id));

function mkItem(key, id, cols) {
	return {
		key: key,
		id: id,
		libraryID: 1,
		fields: { title: "Zotero 里的标题 " + key, extra: "ZIAN:" + key },
		getField(f) { return this.fields[f] === undefined ? "" : this.fields[f]; },
		getCollections() { return cols; },
		isRegularItem() { return true; },
	};
}

/**
 * 抹掉注释后再做结构性检查。
 *
 * 为什么必须这么做：zian.js 里**故意**留着解释性的注释（例如
 * "解耦前这里要过三道闸门（writeEnabled…）再走 outbox 交给 Python 执行器"）——
 * 那是给下一个人看的历史说明，不是代码。不做这一步，防回归检查会被注释本身误伤，
 * 然后我就会为了"让测试变绿"去删掉有用的注释（本末倒置）。
 *
 * 只抹 `//` 开头到行尾、以及 `/* … *\/` 整块；`http://` 这类出现在字符串里的
 * 双斜杠前面是 `:`，不会被误伤。
 *
 * ⚠️ 行注释这里写的是 `[^\n]*` 而不是 `.*$`：文件是 CRLF，而 JS 的 `.`
 * **不匹配 `\r`**，所以 `.*$` 在行尾有 `\r` 时永远匹配不上（专门踩过这一脚，
 * 表现是"注释明明抹了却还在"，很容易误判成防回归逻辑有问题）。
 */
function stripComments(s) {
	return String(s)
		.replace(/\/\*[\s\S]*?\*\//g, "")
		.split("\n")
		.map((l) => l.replace(/(^|\s)\/\/[^\n]*/, "$1"))
		.join("\n");
}
const ZIAN_CODE = stripComments(ZIAN_SRC);

(async () => {
	/* ------------------------------------------------------------ 0. 结构性防回归 */

	console.log("0) 结构性防回归：删掉的东西不许长回来");
	check("zian.js 里没有 UPDATE/INSERT/DELETE papers（不再写论文池）",
		!/\b(UPDATE|INSERT\s+INTO|DELETE\s+FROM)\s+papers\b/i.test(ZIAN_CODE),
		(ZIAN_CODE.match(/\b(UPDATE|INSERT\s+INTO|DELETE\s+FROM)\s+papers\b/gi) || []).join(","));
	check("zian.js 里没有 outbox / 执行器提交 / 写入闸门",
		!/submitOps\s*\(|checkWriteAllowed\s*\(|writeZian\s*\(|zian-outbox|zian-apply\.py/.test(ZIAN_CODE),
		(ZIAN_CODE.match(/submitOps\s*\(|checkWriteAllowed\s*\(|writeZian\s*\(|zian-outbox|zian-apply\.py/g) || []).join(","));
	check("zian.js 里没有 Notifier 主题观察者与自动同步",
		!/startSyncWatch\s*\(|autoSyncNow\s*\(|scheduleAutoSync\s*\(/.test(ZIAN_CODE));
	check("zian.js 里不再读 zotero_theme_map.json", ZIAN_CODE.indexOf("zotero_theme_map") < 0);
	check("zian.js 不再依赖 start-executor.ps1（自己拉起进程）",
		ZIAN_CODE.indexOf("start-executor.ps1") < 0);
	check("插件不再引用 zian-summarize / zian-theme-analysis（总结改走 agent 通道）",
		!/zian-summarize\.py|zian-theme-analysis\.py/.test(ZIAN_CODE),
		(ZIAN_CODE.match(/zian-summarize\.py|zian-theme-analysis\.py/g) || []).join(","));
	{
		const pj = fs.readFileSync(path.join(PLUGIN, "prefs.js"), "utf8");
		check("默认偏好里删掉了 writeEnabled / autoSyncTheme",
			pj.indexOf("writeEnabled") < 0 && pj.indexOf("autoSyncTheme") < 0);
		check("默认偏好里新增了 pythonExe / cbcExe",
			/pythonexe/i.test(pj) && /cbcexe/i.test(pj));
	}

	/* ------------------------------------------------------------ 1. 自有库 */

	console.log("\n1) 自有库：打开 / 自检 / 建表");
	const st = await Z.openStore();
	check("openStore() 拿到 store", !!st && Z.storeReady());
	check("库文件落在 数据目录/zian/zian-store.sqlite",
		/[\\/]zian[\\/]zian-store\.sqlite$/.test(Z.store.storePath()), Z.store.storePath());
	check("诊断里有自检通过记录",
		logLines.some((l) => /自检（读\+写\+DROP）: 通过/.test(l)),
		logLines.filter((l) => /自检/.test(l)).join(" | "));
	eq(await Z.store.countPapers(), 0, "新库是空的");
	await Z.store.upsertTheme("GRPO·理论基础", {
		keywords: '["GRPO","RLVR"]',
		stats: "## 结构化统计\n- 模型 A",
		analysis: "# 调研报告\n正文",
	});
	await Z.store.upsertTheme("免参考与margin", { keywords: '["DPO"]' });

	/* ------------------------------------------------------------ 2. 主题推导 */

	console.log("\n2) 主题 = 叶子文件夹路径（多主题按码点排序）");
	const itemA = mkItem("2501.12948", 101, [89, 90]);
	const itemB = mkItem("2402.03300", 102, [92, 90]);
	const itemC = mkItem("2405.00001", 103, [85, 89]);   // 只挂在分类目录上（非叶子）
	// 主题名是**相对作用域根的完整路径**（· 连接）：DPO/免参考与margin → DPO·免参考与margin。
	// "只认叶子"约束的是**哪些文件夹能贡献主题**，不是把路径截断成最后一段。
	eq(JSON.stringify(Z.computeThemes(itemA)), JSON.stringify(["DPO·免参考与margin"]),
		"DPO 不是叶子所以不单独成主题；叶子给出完整相对路径");
	eq(JSON.stringify(Z.computeThemes(itemB)),
		JSON.stringify(["DPO·免参考与margin", "GRPO·理论基础"].sort()),
		"多主题：多个路径各自成主题并按码点排序（幂等）");
	eq(JSON.stringify(Z.computeThemes(itemC)), "[]",
		"只挂在分类目录（非叶子）上的论文没有主题");
	eq(JSON.stringify(Z.computeThemes(mkItem("x", 104, [85]))), "[]",
		"直接挂在作用域根上不算主题（根不是主题）");
	eq(JSON.stringify(Z.computeThemes(mkItem("y", 105, []))), "[]", "没有文件夹就没有主题");

	/* ------------------------------------------------------------ 3. 从论文池导入 */

	console.log("\n3) 从论文池导入自有库（只读池子）");
	poolStats.statements = 0;
	poolStats.writes.length = 0;
	const impA = await Z.importFromPool(itemA);
	check("导入成功（写库没有报错）", !!(impA && impA.paper) && !impA.reason,
		JSON.stringify(impA && impA.reason));
	eq(impA.paper.title, "池里的 DeepSeek-R1", "题录来自论文池");
	eq(impA.paper.abstract, "池里的摘要", "摘要来自论文池");
	eq(impA.paper.summary, "## 一、核心问题\n池里的八点总结", "八点总结来自论文池");
	eq(impA.paper.coreQuestion, "池里的核心问题", "核心问题来自论文池");
	eq(impA.paper.id, "2501.12948", "arxiv id 记下来了");
	eq(impA.paper.manualPhenomena, "池里的人工现象", "人工列也搬过来了");
	eq(impA.paper.theme, "DPO·免参考与margin", "**主题以文件夹路径为准**，不用池里那个");
	eq(impA.paper.citationCount, 120, "引用数是数字");
	check("池子全程只被读（没有任何写语句）", poolStats.writes.length === 0,
		JSON.stringify(poolStats.writes));
	const row = await Z.store.getPaper("2501.12948");
	check("库行真的落盘了", !!row && row.title === "池里的 DeepSeek-R1");
	eq(await Z.store.countPapers(), 1, "库里 1 篇");

	const impB = await Z.importFromPool(itemB);
	eq(impB.paper.theme, "DPO·免参考与margin|GRPO·理论基础", "多主题用 | 连接（排序后）");
	eq(impB.paper.summary, "", "池里没有总结就是空（不是造一个假总结）");

	/* ------------------------------------------------------------ 4. 只补空字段 */

	console.log("\n4) 反复导入不会覆盖库里已有的内容（agent/用户写的不许被池里的旧值冲掉）");
	await Z.store.upsertPaper("2501.12948", {
		summary: "agent 新写的八点总结",
		manualPhenomena: "人工修订过的现象",
	});
	const again = await Z.importFromPool(itemA);
	eq(again.paper.summary, "agent 新写的八点总结", "新总结没有被池里的旧总结覆盖");
	eq(again.paper.manualPhenomena, "人工修订过的现象", "人工修订没有被覆盖");
	eq(again.paper.title, "池里的 DeepSeek-R1", "池里独有的字段仍然补齐");
	eq(again.paper.theme, "DPO·免参考与margin", "主题仍然按文件夹重算");
	{
		// overwrite=true 才是"以池子为准刷一遍"
		const forced = await Z.importFromPool(itemA, { overwrite: true });
		eq(forced.paper.summary, "## 一、核心问题\n池里的八点总结",
			"overwrite=true 时才用池里的值覆盖（明确的动作，不是默认行为）");
		// 刷完把"库里改过的内容"还原回去，后面的用例要继续验证它们不被覆盖
		await Z.store.upsertPaper("2501.12948", {
			summary: "agent 新写的八点总结",
			manualPhenomena: "人工修订过的现象",
		});
	}

	/* ------------------------------------------- 4b. 书目字段以条目自身为准 */

	console.log("\n4b) 书目字段以**条目自身**为准（手拖 PDF 进来的条目也要有标题与 arXiv）");
	// 真实事故（2026-10-04）：用户手拖一份 PDF 进 Zotero，Zotero 自己识别出正常条目
	//（preprint + 标题 + arXiv + 作者），但插件自有库那行没人填书目字段 —— 会填的只有
	// 推送清单与旧论文池两条路，这条都没走到；「AI 总结」只写 AI 字段，于是笔记头部
	// 没有「标题」行、标注行没有 arXiv 号。用户要求：**直接读条目自己的**，不依赖那两条路。
	const mkPdfItem = () => ({
		key: "PKH96NRQ",
		id: 9901,
		libraryID: 1,
		fields: {
			title: "Finding the Right Fit: Model-Harness Interactions across Agent Tasks",
			archiveID: "arXiv:2610.00917",
			DOI: "10.48550/arXiv.2610.00917",
			url: "http://arxiv.org/abs/2610.00917",
			repository: "arXiv",
			date: "2026-10-01 2026-10-01",
			abstractNote: "Choosing an agent system means choosing a language model and a harness.",
			extra: "arXiv:2610.00917 [cs.AI]",
		},
		getField(f) { return this.fields[f] === undefined ? "" : this.fields[f]; },
		getCreators() {
			return [
				{ firstName: "Yixuan", lastName: "Li", fieldMode: 0 },
				{ firstName: "Yao Long", lastName: "Teng", fieldMode: 0 },
				{ name: "ZIAN 研究组", fieldMode: 1 },
			];
		},
		getCollections() { return [90]; },
		isRegularItem() { return true; },
	});
	{
		const item = mkPdfItem();
		// arXiv 号的四个可能位置（Zotero 识别出来的条目实测四个都有值）
		eq(Z.arxivIdFromItem(item), "2610.00917", "archiveID 里能取出 arXiv 号");
		eq(Z.arxivIdFromItem({ getField: (f) => (f === "extra" ? "arXiv:2501.12948 [cs.CL]" : "") }),
			"2501.12948", "extra 是第二来源");
		eq(Z.arxivIdFromItem({ getField: (f) => (f === "url" ? "https://arxiv.org/abs/2402.03300v2" : "") }),
			"2402.03300", "url 是第三来源（且剥掉版本号）");
		eq(Z.arxivIdFromItem({ getField: (f) => (f === "DOI" ? "10.48550/arXiv.2405.00001" : "") }),
			"2405.00001", "DOI 是第四来源");
		eq(Z.arxivIdFromItem({ getField: () => "" }), "", "都没有就返回空（不编）");

		// 库里这一行是「AI 总结」刚建的：只有 summary，没有书目字段
		await Z.store.upsertPaper("PKH96NRQ", { summary: "## 1. 问题与场景定义\n某篇的总结" });
		const before = await Z.store.getPaper("PKH96NRQ");
		eq(before.title, "", "前提：库里那行确实没有标题（复现事故现场）");
		const poolBase = { statements: poolStats.statements, writes: poolStats.writes.length };

		const found = await Z.findPaper(item);
		eq(found.paper.title, item.fields.title, "标题从条目自身补上了");
		eq(found.paper.id, "2610.00917", "arXiv 号从条目自身补上了");
		eq(found.paper.authors, '["Yixuan Li","Yao Long Teng","ZIAN 研究组"]',
			"作者按库里的 JSON 数组格式存（含 fieldMode=1 的整名）");
		eq(found.paper.year, "2026", "年份从 date 里取");
		eq(String(found.paper.venue), "arXiv", "预印本用 repository 当 venue");
		eq(found.paper.summary, "## 1. 问题与场景定义\n某篇的总结", "总结原样保留");
		check("补空有诊断可查", logLines.some((l) => /书目补空（读条目自身）：PKH96NRQ/.test(l)),
			logLines.filter((l) => /书目补空/.test(l)).join(" | "));
		const after = await Z.store.getPaper("PKH96NRQ");
		eq(after.title, item.fields.title, "落盘了（不是只在内存里补）");
		check("整条路径不依赖论文池（池里根本没有这篇）",
			poolStats.writes.length === poolBase.writes && poolStats.statements === poolBase.statements,
			"writes " + poolBase.writes + "→" + poolStats.writes.length
			+ " statements " + poolBase.statements + "→" + poolStats.statements);

		// 只补空：库里已有的非空值不许被条目覆盖（可能来自推送清单或用户手改）
		await Z.store.upsertPaper("PKH96NRQ", { title: "用户手改过的标题", venue: "手填的会议" });
		await Z.fillBibFromItem(item, null);
		const kept = await Z.store.getPaper("PKH96NRQ");
		eq(kept.title, "用户手改过的标题", "已有非空标题不被覆盖");
		eq(String(kept.venue), "手填的会议", "已有非空 venue 不被覆盖");
		eq(kept.id, "2610.00917", "空着的字段仍然被补上（只补空，不是不补）");

		// 没有库行就不建行：免得"未收录"的论文凭空看起来像已收录
		await Z.store.deletePaper("PKH96NRQ");
		const created = await Z.fillBibFromItem(item, null);
		check("库里没有这行时不建新行", created === null, JSON.stringify(created));
		eq(await Z.store.getPaper("PKH96NRQ"), null, "确认没有凭空建出行");
	}

	/* ------------------------------------------------------------ 5. 改字段 */

	console.log("\n5) 改一个字段不能动别的字段（保存核心问题不许丢总结）");
	const FIELDS = ctx.__EF;
	const fCore = FIELDS.find((f) => f.key === "coreQuestion");
	const paper = await Z.store.getPaper("2501.12948");
	// 面板现在的写入接口是 saveFieldItems（整列写；核心问题属"单值"形态，用一条表示）
	const r = await Z.saveFieldItems(itemA, paper, fCore, [{ method: "", solution: "人工改过的核心问题" }]);
	check("保存成功", r.ok === true, JSON.stringify(r));
	const after = await Z.store.getPaper("2501.12948");
	eq(after.coreQuestion, "人工改过的核心问题", "新值落盘");
	eq(after.summary, "agent 新写的八点总结", "总结没被动");
	eq(after.manualPhenomena, "人工修订过的现象", "人工列没被动");
	eq(after.theme, "DPO·免参考与margin", "主题没被动");
	eq(after.title, "池里的 DeepSeek-R1", "题录没被动");
	check("界面快照同步更新", paper.coreQuestion === "人工改过的核心问题");
	{
		const r2 = await Z.saveFieldItems(itemA, after, fCore, [{ method: "", solution: "人工改过的核心问题" }]);
		eq(r2.unchanged, true, "值没变就不写（省一次无谓写入）");
		const r3 = await Z.saveFieldItems({ key: "" }, after, fCore, [{ method: "", solution: "x" }]);
		eq(r3.reason, "no-item-key", "没有条目 key 时拒绝，而不是写进一条空壳");
	}

	/* ------------------------------------------------------------ 6. 二次读取不碰池子 */

	console.log("\n6) 第二次读同一篇论文不再碰论文池（解耦的意义）");
	poolStats.statements = 0;
	const found = await Z.findPaper(itemA);
	eq(found.via, "自有库", "直接命中自有库");
	eq(poolStats.statements, 0, "一条池子查询都没发");
	// 只有主题、没有题录的空壳行 → 必须回池子补齐，不能显示成"空论文"
	await Z.store.upsertPaper("2501.12948", { title: "", summary: "", abstract: "", id: "" });
	poolStats.statements = 0;
	const found2 = await Z.findPaper(itemA);
	check("空壳行会回池子补齐", poolStats.statements > 0 && /论文池/.test(found2.via), found2.via);
	eq(found2.paper.title, "池里的 DeepSeek-R1", "补齐后题录可用");

	/* ------------------------------------------------------------ 7. 主题卡片 */

	console.log("\n7) 主题卡片：论文数与报告来自自有库");
	const cards = await Z.themeCardsFor(itemB, await Z.store.getPaper("2402.03300"));
	eq(cards.folders.length, 2, "两个文件夹路径都被列出");
	check("非叶子文件夹被标出来（不算主题）",
		cards.folders.every((f) => f.isLeaf === (f.name !== "GRPO" && f.name !== "DPO")),
		JSON.stringify(cards.folders.map((f) => f.name + ":" + f.isLeaf)));
	const t1 = cards.cards.find((c) => c.theme === "GRPO·理论基础");
	check("有 GRPO·理论基础 的卡片", !!t1, JSON.stringify(cards.cards.map((c) => c.theme)));
	eq(t1.count, 1, "论文数从自有库实时算（不是主题表里那个可能过期的值）");
	eq(JSON.stringify(t1.keywords), JSON.stringify(["GRPO", "RLVR"]), "关键词来自主题表");
	eq(t1.analysis, "# 调研报告\n正文", "调研报告来自主题表");

	/* ------------------------------------------------------------ 7.5 面板渲染 */

	console.log("\n7.5) 面板渲染（paint）：整条路径不抛异常、内容落到正确位置");
	{
		const doc = makeDoc();
		const body = makeNode("div");
		body.ownerDocument = doc;
		Z.buildSkeleton(doc, body);
		Z.container = body;
		let sectionSummary = null;
		let noteCall = null;
		Z.syncNote = async (it, data, cards) => { noteCall = { item: it, data: data, cards: cards }; };
		prefs.autoNote = true;
		// 第 6 节为了验证"空壳行会回池子补齐"把这个库行清空过，这里把要断言的内容放回去
		await Z.store.upsertPaper("2501.12948", {
			summary: "agent 新写的八点总结",
			extractionData: JSON.stringify({
				extract: { metadata: [{ type: "dataset", name: "MATH" }] },
				meta: { source: "full_text", model: "agent" },
			}),
		});
		await Z.renderContent({
			body: body, doc: doc, item: itemA,
			setSectionSummary: (s) => { sectionSummary = s; },
		});
		// 注意：桩件的 textContent 是独立属性、appendChild 不会改它，
		// 所以"内容有没有渲染出来"只能靠遍历子节点（html()）判断，不能看 wrapper 的 textContent。
		const txt = (sel) => {
			const el = body.querySelector(sel);
			return el ? String(el.textContent || "") : "(未找到 " + sel + ")";
		};
		const html = (sel) => {
			const el = body.querySelector(sel);
			return el ? el._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ") : "";
		};
		check("匹配状态行说明数据来自自有库", /自有库/.test(txt(".zian-match")), txt(".zian-match"));
		// 面板已按用户要求改版：不再重复渲染总结正文、不再有主题卡片，
		// 改为"题录（含作者）+ ZIAN 字段逐条 + 结构化统计"。
		check("题录区渲染了作者",
			/作者/.test(html(".zian-meta")) && /A、B/.test(html(".zian-meta")),
			html(".zian-meta").slice(0, 160));
		check("题录区渲染了标题与年份", /标题/.test(html(".zian-meta")) && /2025/.test(html(".zian-meta")),
			html(".zian-meta").slice(0, 160));
		check("ZIAN 字段区渲染了三个字段标题",
			["核心问题", "普遍现象", "方法 / 方案"].every((k) => html(".zian-fields").indexOf(k) >= 0),
			html(".zian-fields").slice(0, 200));
		check("字段内容逐条列出（人工修订的那条现象）",
			/人工修订过的现象/.test(html(".zian-fields")), html(".zian-fields").slice(0, 200));
		check("结构化统计区渲染了数据集", /MATH|数据集/.test(html(".zian-stats")),
			html(".zian-stats").slice(0, 160));
		check("面板不再有 AI 总结正文块与主题卡片容器（已按要求撤掉）",
			!body.querySelector(".zian-summary") && !body.querySelector(".zian-themes")
			&& !body.querySelector(".zian-extract"));
		check("库状态行为空（库正常时不该出现警告）", txt(".zian-syncstatus") === "",
			txt(".zian-syncstatus"));
		check("section 摘要被设置", sectionSummary !== null);
		check("自动写笔记被触发，且 data.folders / cards 都是数组",
			!!noteCall && Array.isArray(noteCall.data.folders) && Array.isArray(noteCall.cards),
			JSON.stringify(noteCall && {
				folders: noteCall.data.folders && noteCall.data.folders.length,
				cards: noteCall.cards && noteCall.cards.length,
			}));
		prefs.autoNote = false;
	}

	/* ------------------------------------------------------------ 8. 主题清单与文件夹补齐 */

	console.log("\n8) 主题清单 = 主题表 ∪ 论文的 theme 字段");
	const names = await Z.allZianThemes();
	check("两个主题都在清单里",
		names.indexOf("GRPO·理论基础") >= 0 && names.indexOf("免参考与margin") >= 0,
		JSON.stringify(names));
	await Z.store.upsertTheme("只有报告没有论文的主题", { analysis: "x" });
	const names2 = await Z.allZianThemes();
	check("只有主题行、没有论文的主题也算（否则补齐文件夹会漏）",
		names2.indexOf("只有报告没有论文的主题") >= 0, JSON.stringify(names2));

	/* ------------------------------------------------------------ 9. 备份 */

	console.log("\n9) 首次编辑前自动备份（用户手打的字段没有第二份）");
	const bak = await Z.store.backup(3);
	check("备份成功", bak.ok && fs.existsSync(bak.path), JSON.stringify(bak));
	check("备份就在库旁边（同目录，用户找得到）", String(bak.path).indexOf("zian-store.sqlite.bak-") > 0);

	/* ------------------------------------------------------------ 10. 笔记 */

	console.log("\n10) 笔记仍然带结构化统计与文件夹路径主题");
	// 走真实的读路径（findPaper 会补上 stats 等派生字段）——
	// 早先这里手动给 paper.stats 赋值，结果把"解耦后 stats 不再被补上"这个 bug 掩盖掉了
	const foundForNote = await Z.findPaper(itemA);
	const withStats = foundForNote.paper;
	check("findPaper 补上了派生字段 stats（结构化统计靠它渲染）",
		!!withStats && !!withStats.stats && Z.statsHasAny(withStats.stats),
		JSON.stringify(withStats && withStats.stats && withStats.stats.byKind));
	const html = Z.buildNoteHTML(itemA, {
		found: { paper: withStats, via: "自有库" },
		folders: cards.folders,
	}, cards.cards);
	check("笔记里有结构化统计标题", !!html && /结构化统计/.test(html));
	check("数据集 MATH 写进笔记", !!html && html.indexOf("MATH") >= 0);
	check("主题那一行写的是文件夹路径", !!html && html.indexOf("免参考与margin") >= 0);

	/* ------------------------------------------------------------ 11. 残留偏好键 */

	console.log("\n11) 残留偏好键由插件自己清（不再依赖关 Zotero 改 prefs.js）");
	const stale = ctx.__STALE;
	check("zian.js 导出了残留键清单", Array.isArray(stale) && stale.length >= 12,
		JSON.stringify(stale && stale.length));
	// 1) 清单里的每个键都必须**没有读者**：源码里不许再出现 pref("<key>" / setPref("<key>"
	//    （否则就是"把还在用的键当垃圾删了"，比留着更糟）
	const alive = stale.filter((k) =>
		ZIAN_SRC.indexOf('pref("' + k + '"') >= 0 || ZIAN_SRC.indexOf("pref('" + k + "'") >= 0);
	check("清单里的键在 zian.js 里都没有读点", alive.length === 0, JSON.stringify(alive));
	// 2) 反向：真正在用的一次性开关**不许**进这张清单（进了就等于把待办的活吞掉）
	const oneShots = ["onceCreateFolders", "onceWriteNotes", "onceRefreshNotes"];
	check("在用的一次性开关不在残留清单里",
		oneShots.every((k) => stale.indexOf(k) < 0),
		JSON.stringify(stale.filter((k) => oneShots.indexOf(k) >= 0)));
	// 3) 清理行为：只清用户设过值的残留键，活着的键一个都不许动
	prefs["allThemes"] = false;          // 残留（旧批量导入流程）
	prefs["selftestProbe"] = true;       // 残留（旧启动自检）
	prefs["cbcExe"] = "C:\\x\\cbc.cmd";  // 活着的设置，绝不能被清
	prefs["scopeCollectionName"] = "ZIAN-Papers";
	const cleared = Z.clearStalePrefs();
	check("清理结果里含两条残留键",
		cleared.indexOf("allThemes") >= 0 && cleared.indexOf("selftestProbe") >= 0,
		JSON.stringify(cleared));
	check("残留键真的从偏好里消失了",
		!Object.prototype.hasOwnProperty.call(prefs, "allThemes")
		&& !Object.prototype.hasOwnProperty.call(prefs, "selftestProbe"));
	check("活着的设置原样保留",
		prefs.cbcExe === "C:\\x\\cbc.cmd" && prefs.scopeCollectionName === "ZIAN-Papers",
		JSON.stringify({ cbcExe: prefs.cbcExe, scope: prefs.scopeCollectionName }));
	check("没设过值的残留键不算被清（避免无谓调用）",
		cleared.indexOf("pilotTheme") < 0, JSON.stringify(cleared));
	check("清理返回值就是被清掉的键名，没有多余项",
		cleared.every((k) => stale.indexOf(k) >= 0), JSON.stringify(cleared));

	// 4) 一次性开关：**先复位再执行**（跑失败/被打断也绝不再跑第二遍）
	console.log("\n11b) 一次性开关跑完自复位");
	prefs["onceCreateFolders"] = true;
	let ran = 0;
	const ranNow = Z.runOneShot("onceCreateFolders", 0, "测试任务", async () => { ran++; });
	check("开关为 true 时返回 true（说明认领了这个任务）", ranNow === true);
	check("认领时立刻把 pref 复位成 false（不是等任务跑完）",
		prefs["onceCreateFolders"] === false, String(prefs["onceCreateFolders"]));
	const ranAgain = Z.runOneShot("onceCreateFolders", 0, "测试任务", async () => { ran++; });
	check("第二次调用不再认领（同一启动不会重复跑）", ranAgain === false);
	check("任务体没有在复位阶段被执行", ran === 0, String(ran));
	// 5) 真 Zotero 的 pref 前缀契约：clear / prefHasUserValue 都自动补 `extensions.zotero.`
	//    （xpcom/prefs.js 的 this.clear = pref => rootBranch.clearUserPref(PREF_BRANCH + pref)），
	//    所以代码里写 "extensions.zian.x" 是对的。这里锁住"用偏好 API 清、不自己改文件"。
	check("用 Zotero.Prefs.clear 清键（不自己改 prefs.js）",
		/Zotero\.Prefs\.clear\(/.test(ZIAN_SRC)
		&& !/readFileSync\(.*prefs\.js|WriteAllText\(.*prefs\.js/.test(ZIAN_SRC));

	
/* ------------------------------------------------------------ 12. 子进程契约 */

console.log("\n12) runProcess：stdout / stderr / 真实退出码 都要拿回来（旧接口只有 stdout）");
{
	/*
	 * 背景（用户 2026-09-28 实测）：批量 3 篇全报「cbc 退出码 0，输出为空」，36 毫秒返回。
	 * 真因是 `Zotero.Utilities.Internal.subprocess()` **只返回 stdout**：没有 stderr、没有退出码，
	 * 而插件把 code 写死成 0 —— cbc.cmd 写在 stderr 上的真话被整段丢掉。
	 * 这一节把新契约钉死：三样都要有，两个管道都要并发读完，失败路径也必须能看见原因。
	 */
	const fake = { callopts: null, queue: [], lastReads: null, moduleURL: null };
	const fakeSubprocess = {
		async call(opts) {
			fake.callopts = opts;
			const r = fake.queue.length ? fake.queue.shift()
				: { exitCode: 0, out: "", err: "" };
			let readOut = 0;
			let readErr = 0;
			const mk = (kind) => ({
				async readString() {
					if (kind === "out") {
						readOut++;
						return readOut === 1 ? r.out : null;
					}
					readErr++;
					return readErr === 1 ? r.err : null;
				},
			});
			fake.lastReads = () => ({ o: readOut, e: readErr });
			return {
				stdout: mk("out"),
				stderr: mk("err"),
				async wait() { return { exitCode: r.exitCode }; },
			};
		},
	};
	ctx.ChromeUtils = {
		importESModule(url) {
			fake.moduleURL = url;
			return { Subprocess: fakeSubprocess };
		},
	};

	fake.queue = [{ exitCode: 0, out: "2.158.0", err: "" }];
	let r = await Z.runProcess("C:\\\\x\\\\cbc.cmd", ["--version"], 5000);
	check("成功路径：拿到 stdout 与退出码",
		r.out === "2.158.0" && r.code === 0, JSON.stringify(r));
	check("用的是 Gecko 的 Subprocess 模块（不是只回 stdout 的那个旧接口）",
		String(fake.moduleURL).indexOf("Subprocess.sys.mjs") > 0, String(fake.moduleURL));
	check("显式开 stdout/stderr 两个管道、stdin 直接 ignore",
		fake.callopts.stdout === "pipe" && fake.callopts.stderr === "pipe"
		&& fake.callopts.stdin === "ignore", JSON.stringify(fake.callopts));
	check("两个管道都被读了（并发读，避免写满缓冲死锁）",
		fake.lastReads().o >= 2 && fake.lastReads().e >= 1, JSON.stringify(fake.lastReads()));

	// ⭐ 这条就是用户踩到的场景：退出码 0、stdout 空，但 stderr 里有真话
	fake.queue = [{ exitCode: 0, out: "", err: "cbc: node not found in PATH" }];
	r = await Z.runProcess("C:\\\\x\\\\cbc.cmd", ["-p"], 5000);
	check("stdout 为空时**仍然拿到 stderr**",
		r.err.indexOf("node not found") > 0, JSON.stringify(r));
	fake.queue = [{ exitCode: 3, out: "", err: "" }];
	r = await Z.runProcess("C:\\\\x\\\\cbc.cmd", ["-p"], 5000);
	check("非零退出码如实返回（不再硬编码 0）", r.code === 3, String(r.code));

	// 老接口兜底路径：必须**如实说明**拿不到 stderr/退出码，不能再假装成功
	ctx.ChromeUtils = { importESModule() { throw new Error("模块不可用"); } };
	r = await Z.runProcess("C:\\\\x\\\\cbc.cmd", ["--version"], 5000);
	check("兜底路径不假装成功（明说拿不到 stderr 与退出码）",
		r.code === -1 && /拿不到 stderr/.test(r.err), JSON.stringify(r));
	ctx.ChromeUtils = {
		importESModule(url) {
			fake.moduleURL = url;
			return { Subprocess: fakeSubprocess };
		},
	};

	// 零额度通道自检：① --version 要能启动并收 stdout ② 故意用错参数要能看到 stderr
	const realFileExists = Z.fileExists;
	Z.fileExists = async () => true;   // 自检只关心"能不能启动"，路径存在性另有用例
	fake.queue = [
		{ exitCode: 0, out: "2.158.0", err: "" },
		{ exitCode: 1, out: "", err: "error: unknown option '--this-flag-does-not-exist'" },
		{ exitCode: 0, out: "x".repeat(12000), err: "" },   // --help 那种大输出
	];
	const t1 = await Z.testCbcChannel();
	check("自检：能启动 + 失败可见 → 通道正常", t1.ok === true, JSON.stringify(t1));
	check("自检记下了失败路径的退出码与 stderr",
		t1.badCode === 1 && /unknown option/.test(t1.badStderr), JSON.stringify(t1));
	check("自检确认大输出没被截断（--help 12KB 量级）", t1.bigLen >= 10000, String(t1.bigLen));
	check("自检把三步结论都写进诊断",
		logLines.some((l) => l.indexOf("[cbc 自检 1/2]") >= 0)
		&& logLines.some((l) => l.indexOf("[cbc 自检 2/2]") >= 0)
		&& logLines.some((l) => l.indexOf("[cbc 自检 3/3]") >= 0)
		&& logLines.some((l) => l.indexOf("通道正常") >= 0),
		JSON.stringify(logLines.filter((l) => l.indexOf("[cbc 自检") >= 0).slice(-3)));

	fake.queue = [
		{ exitCode: 0, out: "2.158.0", err: "" },
		{ exitCode: 0, out: "", err: "" },   // 出错却什么都不说 = 不可接受
		{ exitCode: 0, out: "x".repeat(12000), err: "" },
	];
	const t2 = await Z.testCbcChannel();
	check("自检：失败信息收不到 → 判为通道不正常", t2.ok === false, JSON.stringify(t2));
	check("并明确指出是哪一环不行",
		logLines.some((l) => l.indexOf("失败信息收不到") >= 0),
		JSON.stringify(logLines.filter((l) => l.indexOf("通道**不正常**") >= 0).slice(-1)));
	Z.fileExists = realFileExists;
}

/* ------------------------------------------------------------ 13. 清理重复 PDF */

console.log("\n13) 清理自己下载的重复 PDF 与中转副本（只碰自己的，用户的一份不动）");
{
	/*
	 * 背景：2026-09-28 批量失败后我没有清理，3 篇论文各挂了 2 份 PDF，D 盘中转目录留了 26 MB。
	 * 第一版实现用 Zotero.DB.queryAsync 扫附件表 —— 真机上**整个任务静默挂住**（连收尾日志都没有），
	 * 所以改成只用 item API（getByLibraryAndKey / getAttachments / eraseTx）+ 超时保护。
	 * 这一节锁住清理的边界：
	 *   · 只认文件名 `<条目key>-<13位时间戳>-<序号>.pdf`（插件下载时的命名）；
	 *   · 同一父条目下留**最早一份**，其余删；
	 *   · 用户自己的 PDF（不符合命名）一个都不许动；
	 *   · 中转副本只在"该条目仍挂着 PDF"时才删。
	 */
	const PDF_DIR = path.join(DATA_DIR, "zian", "pdf");
	fs.mkdirSync(PDF_DIR, { recursive: true });

	const items = new Map();
	const byKey = new Map();
	const erased = [];
	const mkPdf = (id, parentID, filename, added) => {
		const att = {
			id: id,
			attachmentPath: "storage:" + filename,
			dateAdded: added,
			isPDFAttachment: () => true,
			async eraseTx() { erased.push(id); },
		};
		return att;
	};
	const mkItem = (id, key, atts) => {
		const it = { id: id, key: key, getAttachments: () => atts.map((a) => a.id) };
		items.set(id, it);
		byKey.set(key, it);
		return it;
	};

	const A = mkItem(101, "KEYA", []);
	const B = mkItem(102, "KEYB", []);
	const atts = {
		201: mkPdf(201, 101, "KEYA-1790608614440-1.pdf", "2026-09-28 15:16:55"),
		202: mkPdf(202, 101, "KEYA-1790608665415-4.pdf", "2026-09-28 15:17:45"),
		203: mkPdf(203, 101, "用户自己下载的论文.pdf", "2026-05-01 10:00:00"),
		204: mkPdf(204, 102, "KEYB-1790608614441-2.pdf", "2026-09-28 15:16:57"),
	};
	A.getAttachments = () => [201, 202, 203];
	B.getAttachments = () => [204];

	ctx.Zotero.Items = Object.assign(ctx.Zotero.Items || {}, {
		get: (id) => atts[Number(id)] || null,
		getByLibraryAndKey: (lib, key) => byKey.get(String(key)) || null,
	});
	ctx.Zotero.Libraries = { userLibraryID: 1 };

	// 候选条目来自自有库清单（stub 掉，避免依赖测试库里的真实 key）
	const realAllPapers = Z.store.allPapers;
	Z.store.allPapers = async () => [{ itemKey: "KEYA" }, { itemKey: "KEYB" }];

	// 中转副本：KEYA 那条（条目仍挂 PDF → 应删）、KEYC 那条（条目已无 PDF → 保留）、手工文件（保留）
	const f1 = path.join(PDF_DIR, "KEYA-1790608614440-1.pdf");
	const f2 = path.join(PDF_DIR, "KEYC-1790699999999-9.pdf");
	const f3 = path.join(PDF_DIR, "随便放的手工文件.pdf");
	for (const p of [f1, f2, f3]) {
		fs.writeFileSync(p, "%PDF-1.4 fake");
	}

	const res = await Z.cleanupPdfDupes();
	Z.store.allPapers = realAllPapers;

	check("扫过全部 PDF 附件", res.scanned === 4, String(res.scanned));
	check("没超时", res.timedOut === false);
	eq(res.groups, 1, "只有 KEYA 那一组算重复");
	check("留的是最早那份（15:16 那份）",
		res.kept.length === 1 && res.kept[0].itemID === 201, JSON.stringify(res.kept));
	check("删掉了后加入的那份",
		res.erased.length === 1 && res.erased[0].itemID === 202, JSON.stringify(res.erased));
	check("用户自己的 PDF 一个都没动",
		!erased.includes(203), JSON.stringify(erased));
	check("只有一份的条目不动（KEYB）", !erased.includes(204), JSON.stringify(erased));
	check("中转副本：条目仍有 PDF 的那份删了",
		!fs.existsSync(f1) && res.filesRemoved.indexOf("KEYA-1790608614440-1.pdf") >= 0,
		JSON.stringify(res.filesRemoved));
	check("中转副本：条目已无 PDF 的那份保留", fs.existsSync(f2), JSON.stringify(res.filesKept));
	check("不符合命名的手工文件保留",
		fs.existsSync(f3) && res.filesKept.indexOf("随便放的手工文件.pdf") >= 0,
		JSON.stringify(res.filesKept));
	check("没有报错", res.errors.length === 0, JSON.stringify(res.errors));
	check("结论写进了诊断（出现即说明没静默挂住）",
		logLines.some((l) => l.indexOf("[清理] 结果：") >= 0),
		JSON.stringify(logLines.filter((l) => l.indexOf("[清理]") >= 0).slice(-2)));

	fs.rmSync(PDF_DIR, { recursive: true, force: true });
}

/* ------------------------------------------------------------ 汇总 */

	console.log("\n== 结果 ==");
	console.log("  通过 " + pass + "，失败 " + fails.length);
	if (fails.length) {
		console.log("  失败：" + fails.join("；"));
	}
	try {
		fs.rmSync(TMP, { recursive: true, force: true });
	}
	catch (e) {}
	process.exit(fails.length ? 1 : 0);
})().catch((e) => {
	console.log("\n测试自身抛异常（多半是桩件或 SQL 用法错了）：");
	console.log(e && e.stack ? e.stack : e);
	process.exit(1);
});
