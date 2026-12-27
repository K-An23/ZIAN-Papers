/*
 * zian-ui.js 的离线测试（论文区上方横栏的按钮 / 主题趋势视图 / 批量作用域）。
 *
 * 为什么必须测 batchTargets：用户对 AI 总结提的**核心要求**就是作用域 ——
 * 「我希望它的作用域应该是在某个主题区域，比如我点开了一个主题区域，那么我就在这个页面上
 *   点击 AI 总结」以及「一键对未总结的再总结」。作用域算错的结果是：要么少总结（用户以为
 * 点了没用），要么多总结几百篇（白花额度，而且一跑几小时）。所以这段逻辑必须有测试。
 *
 * DOM 相关的部分（按钮长什么样、视图怎么排版）在 node 里测不到，只能由用户在 Zotero 里看；
 * 这里用桩验的是"插进去了什么、插在哪儿"以及纯逻辑（作用域 / 进度条数值）。
 *
 * 用法：node ui_test.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian-ui.js");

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

/* ---------------------------------------------------------------- DOM 桩 */

function makeEl(tag) {
	const el = {
		tagName: String(tag).toUpperCase(),
		id: "",
		className: "",
		attributes: {},
		children: [],
		listeners: {},
		style: {},
		textContent: "",
		firstChild: null,
		parentNode: null,
		// 真 DOM 里 innerHTML 会解析成子节点；桩件照做（塞一个承载它的子节点），
		// 否则 zian-ui 的 mdBox 渲染出来的内容会整块看不见 —— 断言就变成"永远失败"。
		set innerHTML(v) {
			this.children = [];
			this.firstChild = null;
			const holder = makeEl("div");
			holder.textContent = String(v == null ? "" : v);
			this.appendChild(holder);
		},
		get innerHTML() { return ""; },
		setAttribute(k, v) { this.attributes[k] = v; },
		getAttribute(k) { return this.attributes[k]; },
		removeAttribute(k) { delete this.attributes[k]; },
		hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); },
		appendChild(c) {
			// 真 DOM 里 appendChild 会把节点从原父节点**摘下来**（移动而不是复制）；
			// 桩件也必须这样：mdBox 靠 `while (tmp.firstChild) wrap.appendChild(tmp.firstChild)`
			// 把 innerHTML 的内容搬进 wrapper，不摘就等于死循环（实测跑到 Invalid array length）。
			if (c.parentNode && c.parentNode !== this && c.parentNode.removeChild) {
				c.parentNode.removeChild(c);
			}
			this.children.push(c);
			c.parentNode = this;
			if (!this.firstChild) { this.firstChild = c; }
			return c;
		},
		insertBefore(c, ref) {
			const i = ref ? this.children.indexOf(ref) : -1;
			if (i < 0) { return this.appendChild(c); }
			this.children.splice(i, 0, c);
			c.parentNode = this;
			this.firstChild = this.children[0] || null;
			return c;
		},
		removeChild(c) {
			const i = this.children.indexOf(c);
			if (i >= 0) { this.children.splice(i, 1); }
			this.firstChild = this.children[0] || null;
			return c;
		},
		addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
		// 事件对象可传：拖拽 resizer 要用 ev.clientY / ev.preventDefault，
		// 桩件只传 {} 的话拖拽逻辑永远读到 undefined（第一版就是这么假通过的）
		dispatch(t, ev) { for (const fn of (this.listeners[t] || [])) { fn(ev || {}); } },
		// 真 DOM 的 localName 是小写标签名（界面自检里用来报"插在哪个父元素下"）
		get localName() { return String(this.tagName).toLowerCase(); },
		// 尺寸可控：默认 26x24（像个按钮），测试要模拟"插进去但宽高为 0"时改 _rect。
		// hidden 元素在真 DOM 里量出来就是 0x0（不参与布局），桩件也必须这样，
		// 否则"默认隐藏的进度条/主题视图"会被量成 26x24，自检结论就没意义了。
		getBoundingClientRect() {
			if (this._rect) {
				return { width: this._rect.width, height: this._rect.height };
			}
			if (this.hasAttribute("hidden")) {
				return { width: 0, height: 0 };
			}
			return { width: 26, height: 24 };
		},
		querySelector(sel) { return this._find(sel); },
		// 断言用：把一棵子树里的文字全收集起来（真 DOM 里没有这个方法，仅测试桩需要）
		_findAll(pred, out) {
			out = out || [];
			for (const c of this.children) {
				if (pred(c)) { out.push(c); }
				if (c._findAll) { c._findAll(pred, out); }
			}
			return out;
		},
		_find(sel) {
			const tag = String(sel).toUpperCase();
			for (const c of this.children) {
				if (c.tagName === tag) { return c; }
				const r = c._find ? c._find(sel) : null;
				if (r) { return r; }
			}
			return null;
		},
	};
	if (tag === "toolbarbutton") { el.tagName = "TOOLBARBUTTON"; }
	return el;
}

function makeDoc() {
	const map = {};
	const doc = {
		createXULElement(tag) { return makeEl(tag); },
		createElementNS(ns, tag) { return makeEl(tag); },
		// 真 document 按 id 全树查找，桩件也必须这样：被测代码赋的是 el.id = "..."，
		// 不是 setAttribute("id")，所以只用一张注册表会"找不到刚创建的元素"。
		getElementById(id) {
			for (const root of Object.values(map)) {
				const hit = doc._findById(root, id);
				if (hit) {
					return hit;
				}
			}
			return null;
		},
		_findById(el, id) {
			if (el.id === id) {
				return el;
			}
			for (const c of (el.children || [])) {
				const hit = doc._findById(c, id);
				if (hit) {
					return hit;
				}
			}
			return null;
		},
		_register(id, el) { el.id = id; map[id] = el; return el; },
		_map: map,
		// 拖拽 resizer 的监听挂在 document 上（真 DOM 就是这样：鼠标移出元素也要跟手）
		_listeners: {},
		addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
		removeEventListener(t, fn) {
			const a = this._listeners[t] || [];
			const i = a.indexOf(fn);
			if (i >= 0) { a.splice(i, 1); }
		},
		dispatchDoc(t, ev) { for (const fn of (this._listeners[t] || []).slice()) { fn(ev || {}); } },
	};
	return doc;
}

/* ---------------------------------------------------------------- Zotero / zian 桩 */

// 集合树：ZIAN-Papers(85) → DPO(89) → 免参考与margin(90)；GRPO(91) → 理论基础(92)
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
		byId.set(c.id, c);
		if (!children.has(c.parent)) { children.set(c.parent, []); }
		if (c.parent === null) { rootIds.push(c.id); } else { children.get(c.parent).push(c.id); }
	}
	return { ts: Date.now(), libID: 1, byId, children, rootIds, allIds: COLS.map((c) => c.id), source: "db" };
}

function mkItem(id, key) {
	// isRegularItem 必须有：batchTargets 的「总结选中的条目」分支靠它过滤
	return { id: id, key: key, deleted: false, isRegularItem: () => true };
}
const ITEMS = {
	89: [mkItem(1, "K1"), mkItem(2, "K2")],
	90: [mkItem(3, "K3"), mkItem(4, "K4")],
	91: [mkItem(5, "K5")],
	92: [mkItem(6, "K6")],
	85: [mkItem(7, "K7")],
};
const storeRows = { K1: { summary: "x".repeat(500) }, K2: { summary: "" }, K3: {}, K4: { summary: "y".repeat(500) } };

let selectedCollection = null;
let selectedItems = [];
/** pref 桩：拖拽后的面板高度会写进来，测试要能读到 */
const prefsMap = {};
/** 计数：验证"切页签不重新读库"（读一次主题论文 = 一次 store 查询） */
let papersByThemeCalls = 0;

/** 假 agent：themeStats 的形状与真实实现一致（真实聚合逻辑由 agent_test.js 覆盖） */
const PAPER_ROWS = {
	"DPO·免参考与margin": [
		{ year: "2023", summary: "s".repeat(500),
			extractionData: JSON.stringify({ extract: { metadata: [
				{ type: "dataset", name: "MATH" },
				{ type: "experimental_model", name: "Qwen2.5-32B" }] } }) },
		{ year: "2024", summary: "s".repeat(500),
			extractionData: JSON.stringify({ extract: { metadata: [
				{ type: "dataset", name: "MATH" },
				{ type: "experimental_model", name: "Qwen2.5-32B" },
				{ type: "evaluation_metric", name: "Pass@1" }] } }) },
		{ year: "2024", summary: "", extractionData: "" },
	],
	"GRPO·理论基础": [
		{ year: "2020", summary: "", extractionData: JSON.stringify({ extract: { metadata: [
			{ type: "baseline_method", name: "SFT" }] } }) },
	],
};
const AGENT_STUB = {
	async themeStats(zian, theme, rowsIn) {
		const rows = rowsIn || PAPER_ROWS[theme] || [];
		const kinds = ["experimental_model", "baseline_method", "evaluation_metric", "dataset"];
		const counts = {};
		for (const t of kinds) { counts[t] = new Map(); }
		let withSummary = 0;
		let withExtract = 0;
		for (const r of rows) {
			if (r.summary && r.summary.length > 200) { withSummary++; }
			let d = null;
			try { d = r.extractionData ? JSON.parse(r.extractionData) : null; } catch (e) { d = null; }
			const md = (d && d.extract && Array.isArray(d.extract.metadata)) ? d.extract.metadata : [];
			if (md.length) { withExtract++; }
			for (const it of md) {
				if (!counts[it.type]) { continue; }
				const rec = counts[it.type].get(it.name) || { name: it.name, n: 0 };
				rec.n++;
				counts[it.type].set(it.name, rec);
			}
		}
		return { md: "", counts: counts, papers: rows.length,
			withSummary: withSummary, withExtract: withExtract };
	},
};

const sandbox = {
	console, Date, JSON, Math, Set, Map, Array, Object, String, Number, Boolean,
	Promise, Error, RegExp, parseInt, parseFloat, isNaN, setTimeout, clearTimeout,
	HTML_NS: "http://www.w3.org/1999/xhtml",
	Zotero: {
		getActiveZoteroPane: () => ({
			getSelectedCollection: () => selectedCollection,
			getSelectedItems: () => selectedItems,
		}),
		debug: () => {},
		// 主题视图高度要存 pref（拖拽后下次打开还在），所以桩件必须真的能存
		Prefs: {
			get: (k) => prefsMap[k],
			set: (k, v) => { prefsMap[k] = v; },
		},
	},
};
sandbox.globalThis = sandbox;
sandbox.ZIAN = { mdToHTML: (s) => "<p>" + String(s) + "</p>", escapeHTML: (s) => String(s) };
// 剪贴板 / profile 目录 / 文件写入：复制报告与导出 Markdown 要用
const clipboard = [];
let exported = null;
sandbox.Cc = {
	"@mozilla.org/widget/clipboardhelper;1": {
		getService: () => ({ copyString: (s) => clipboard.push(String(s)) }),
	},
};
sandbox.Ci = { nsIClipboardHelper: function () {}, nsIFile: function () {} };
sandbox.Services = {
	dirsvc: { get: () => ({ path: "C:\\fake-profile" }) },
};
sandbox.Zotero = Object.assign(sandbox.Zotero, {
	File: {
		pathToFile: (p) => ({ path: p }),
		putContents: (f, s) => { exported = { path: f.path, text: String(s) }; },
	},
});
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(SRC, "utf8") + "\n;globalThis.__UI = ZIANUI;", sandbox, { filename: SRC });
const UI = sandbox.__UI;

/** 假的 zian 实例：只实现 ZIANUI 用到的那几个方法 */
const logs = [];
let themeRows = [];
let themeCounts = new Map();
/** 当前主题的元数据（报告正文在这里）与条目所属主题 */
const themeMeta = {};
const ITEM_THEME = {
	K1: "DPO·免参考与margin", K2: "DPO·免参考与margin", K3: "DPO·免参考与margin", K4: "DPO·免参考与margin",
	K5: "GRPO·理论基础", K6: "GRPO·理论基础",
};
let alerted = [];
let confirmed = true;
const zian = {
	d: (m) => logs.push(String(m)),
	pref: (k, d) => d,
	alert: (w, m) => alerted.push(String(m)),
	confirm: (w, m) => confirmed,
	storeReady: () => true,
	store: {
		getPaper: async (k) => storeRows[k] || null,
		themes: async () => themeRows,
		countByTheme: async () => new Map(themeCounts),
		// 主题视图现在只读**当前主题**：这两条是新数据通路（旧实现读的是全表）
		papersByTheme: async (theme) => { papersByThemeCalls++; return PAPER_ROWS[theme] || []; },
		getTheme: async (theme) => themeMeta[theme] || null,
	},
	parseKeywords: (raw) => (raw ? String(raw).split(",").filter(Boolean) : []),
	joinPath: (dir, name) => String(dir).replace(/[\\/]+$/, "") + "\\" + name,
	// 主题视图画图需要 agent（本地聚合）；报告/重算测试会临时换成别的假 agent
	agent: AGENT_STUB,
	collectionIndex: () => makeIndex(),
	async refreshCollectionIndex() { return makeIndex(); },
	// 集合 id → 从库根到它的名字链（真实实现走 DB 索引）
	chainOf(id, idx) {
		const out = [];
		let cur = id;
		let guard = 0;
		while (cur !== null && cur !== undefined && guard++ < 20) {
			const c = (idx || makeIndex()).byId.get(cur);
			if (!c) { return out.length ? out.reverse() : null; }
			out.push(c.name);
			cur = c.parent;
		}
		return out.reverse();
	},
	// 条目所属主题（真实现按文件夹叶子路径算；这里用一张表代替）
	computeThemes(it) {
		const t = ITEM_THEME[it && it.key];
		return t ? [t] : [];
	},
	resolveScope: () => ({ id: 85, name: "ZIAN-Papers", libraryID: 1 }),
	scopeIDs: () => new Set(COLS.map((c) => c.id)),
	inScope: (it) => it && it.key !== "OUT",
	col: (cid) => (ITEMS[cid] ? { id: cid, getChildItems: () => ITEMS[cid] } : null),
	async collectItemsIn(cids) {
		const out = [];
		const seen = new Set();
		for (const cid of cids) {
			for (const it of (ITEMS[cid] || [])) {
				if (!seen.has(it.id)) { seen.add(it.id); out.push(it); }
			}
		}
		return out;
	},
	async collectScopeItems() {
		return await this.collectItemsIn(COLS.map((c) => c.id));
	},
};

(async () => {
	console.log("1) 装配：按钮与进度条插进横栏、主题视图插在横栏下面");
	const doc = makeDoc();
	const bar = makeEl("hbox");
	doc._register("zotero-items-toolbar", bar);
	const spacer = makeEl("spacer");
	bar.appendChild(makeEl("toolbarbutton"));
	bar.appendChild(spacer);
	const container = makeEl("vbox");
	doc._register("zotero-items-pane-container", container);
	const itemsPane = makeEl("hbox");
	doc._register("zotero-items-pane", itemsPane);
	const toolbar = makeEl("toolbar");
	doc._register("zotero-toolbar-item-tree", toolbar);
	container.appendChild(toolbar);
	container.appendChild(itemsPane);
	const win = { document: doc };

	check("install 返回成功", UI.install(zian, win) === true);
	check("横栏里出现了 AI 总结按钮", !!doc.getElementById("zian-tb-summary"));
	check("AI 总结按钮是带下拉的（type=menu）",
		doc.getElementById("zian-tb-summary").getAttribute("type") === "menu");
	check("下拉里有四条：未总结的 / 全部重来 / 选中的 / 停止",
		doc.getElementById("zian-tb-summary").children[0].children.length === 4,
		String(doc.getElementById("zian-tb-summary").children[0].children.length));
	check("横栏里有主题趋势按钮", !!doc.getElementById("zian-tb-theme"));
	check("横栏里有进度条（默认隐藏）",
		!!doc.getElementById("zian-tb-progress-box")
		&& doc.getElementById("zian-tb-progress-box").hasAttribute("hidden"));
	check("三个东西都插在 spacer 之前（与新建条目等按钮同组，左对齐）",
		bar.children.indexOf(doc.getElementById("zian-tb-summary")) < bar.children.indexOf(spacer)
		&& bar.children.indexOf(doc.getElementById("zian-tb-theme")) < bar.children.indexOf(spacer)
		&& bar.children.indexOf(doc.getElementById("zian-tb-progress-box")) < bar.children.indexOf(spacer));
	check("主题视图挂在论文列表**下方**（容器最后一个子节点，照 Graph View 的做法）",
		container.children[0] === toolbar
		&& container.children[1] === itemsPane
		&& container.children[2] === doc.getElementById("zian-theme-view"),
		container.children.map((c) => c.id).join(","));
	check("主题视图默认隐藏", doc.getElementById("zian-theme-view").hasAttribute("hidden"));
	check("顶部有可拖拽的 resizer（光标 ns-resize）",
		doc.getElementById("zian-theme-resizer").style.cursor === "ns-resize");
	check("不再有旧的左侧主题清单（一次只看当前主题）",
		!doc.getElementById("zian-theme-list"));
	check("主题视图里有报告按钮与统计按钮",
		!!doc.getElementById("zian-theme-gen") && !!doc.getElementById("zian-theme-stats"));
	const nBefore = bar.children.length;
	UI.install(zian, win);
	eq(bar.children.length, nBefore, "重复 install 不会插第二遍（幂等）");

	console.log("\n2) 作用域：以「当前打开的主题区域」为准");
	selectedCollection = { id: 89, name: "DPO", libraryID: 1 };
	let items = await UI.batchTargets(zian, "all");
	eq(items.length, 4, "选中 DPO（含子文件夹）→ 4 篇：DPO 目录下 2 篇 + 免参考与margin 下 2 篇");
	check("不包含兄弟目录 GRPO 的论文", !items.some((it) => it.key === "K5"));

	selectedCollection = { id: 90, name: "免参考与margin", libraryID: 1 };
	items = await UI.batchTargets(zian, "all");
	eq(items.length, 2, "选中叶子文件夹 → 只有它自己那 2 篇");

	selectedCollection = { id: 85, name: "ZIAN-Papers", libraryID: 1 };
	items = await UI.batchTargets(zian, "all");
	eq(items.length, 7, "选中根 → 整个作用域（含根上直接挂的 1 篇）");

	selectedCollection = null;
	items = await UI.batchTargets(zian, "all");
	eq(items.length, 7, "没选中具体文件夹（选了整个文库）→ 退回整个作用域");

	selectedCollection = { id: 999, name: "别处的文件夹", libraryID: 1 };
	items = await UI.batchTargets(zian, "all");
	eq(items.length, 7, "选中作用域外的文件夹 → 退回整个作用域（不会去动无关条目）");

	console.log("\n3) 「只补未总结的」过滤（总结短于 400 字符算没有）");
	selectedCollection = { id: 89, name: "DPO", libraryID: 1 };
	items = await UI.batchTargets(zian, "missing");
	eq(items.length, 2, "DPO 子树里 4 篇中 K1/K4 已有总结 → 剩 K2/K3 两篇");
	check("已有总结（500 字符）的 K1 被排除", !items.some((it) => it.key === "K1"));
	check("空总结的 K2/K3 都在", items.some((it) => it.key === "K2") && items.some((it) => it.key === "K3"));

	console.log("\n4) 「总结选中的条目」只看列表选择且在作用域内");
	selectedItems = [mkItem(1, "K1"), Object.assign(mkItem(8, "OUT"), { key: "OUT" }),
		mkItem(5, "K5")];
	items = await UI.batchTargets(zian, "selected");
	eq(items.length, 2, "选了三篇，作用域外的 OUT 被剔除");
	check("作用域内的两篇都在", items.some((it) => it.key === "K1") && items.some((it) => it.key === "K5"));

	console.log("\n5) 进度条数值");
	UI.setProgress(zian, win, { done: 3, total: 12, text: "AI 总结 3/12" });
	const pr = doc.getElementById("zian-tb-progress");
	eq(pr.getAttribute("max"), "12", "进度条 max = 总数");
	eq(pr.getAttribute("value"), "3", "进度条 value = 已完成");
	check("文字标签更新", /3\/12/.test(doc.getElementById("zian-tb-progress-label").getAttribute("value")));
	check("进度条可见", !doc.getElementById("zian-tb-progress-box").hasAttribute("hidden"));
	UI.setProgress(zian, win, null);
	check("传 null 时隐藏", doc.getElementById("zian-tb-progress-box").hasAttribute("hidden"));

		/** 面板正文的全部文字（桩件的 textContent 不会自动聚合，只能遍历收集） */
	function bodyTextOf(d) {
		const b = d.getElementById("zian-theme-body");
		return b ? b._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ") : "";
	}
	function mkWin() {
		const d = makeDoc();
		const bar = makeEl("hbox");
		d._register("zotero-items-toolbar", bar);
		bar.appendChild(makeEl("spacer"));
		const cont = makeEl("vbox");
		d._register("zotero-items-pane-container", cont);
		const ip = makeEl("hbox");
		d._register("zotero-items-pane", ip);
		cont.appendChild(makeEl("toolbar"));
		cont.appendChild(ip);
		const w = { document: d };
		UI.install(zian, w);
		return { d: d, w: w };
	}

	console.log("\n7) 主题作用域：只看**当前主题**（不是全部主题）");
	{
		selectedItems = [];
		// 叶子文件夹 → 就是它
		selectedCollection = { id: 90, name: "免参考与margin", libraryID: 1 };
		let ctx = await UI.themeScopeFor(zian);
		check("选中叶子文件夹 → 主题就是该文件夹路径",
			ctx.themes.length === 1 && ctx.themes[0] === "DPO·免参考与margin",
			JSON.stringify(ctx));

		// 中间层文件夹 → 取子树里的叶子主题（DPO 自己不是主题）
		selectedCollection = { id: 89, name: "DPO", libraryID: 1 };
		ctx = await UI.themeScopeFor(zian);
		check("选中中间层文件夹 → 取子树里的叶子主题（DPO 本身不算主题）",
			ctx.themes.length === 1 && ctx.themes[0] === "DPO·免参考与margin",
			JSON.stringify(ctx));

		// 根 → 候选多于一个（面板给选择器，但仍然一次只看一个）
		selectedCollection = { id: 85, name: "ZIAN-Papers", libraryID: 1 };
		ctx = await UI.themeScopeFor(zian);
		check("停在 ZIAN-Papers 根 → 候选 = 作用域内的叶子主题（2 个）",
			ctx.themes.length === 2 && ctx.themes.indexOf("GRPO·理论基础") >= 0
			&& ctx.themes.indexOf("DPO·免参考与margin") >= 0, JSON.stringify(ctx));

		// 没选文件夹 → 用选中条目所属主题
		selectedCollection = null;
		selectedItems = [mkItem(6, "K6")];
		ctx = await UI.themeScopeFor(zian);
		check("没选文件夹 → 退回当前选中条目所属的主题",
			ctx.themes.length === 1 && ctx.themes[0] === "GRPO·理论基础", JSON.stringify(ctx));

		// 作用域外的文件夹 → 不当作用域
		selectedCollection = { id: 999, name: "别处", libraryID: 1 };
		selectedItems = [];
		ctx = await UI.themeScopeFor(zian);
		check("选中作用域外的文件夹 → 退回整个作用域的主题（不会去动无关条目）",
			ctx.source === "整个作用域" && ctx.themes.length === 2, JSON.stringify(ctx));
	}

	console.log("\n7b) 主题视图渲染：只画当前主题的图（年份趋势 + 四组统计 + 报告）");
	{
		themeMeta["DPO·免参考与margin"] = {
			theme: "DPO·免参考与margin", analysis: "## 一、主题概览\n报告正文在此。",
			stats: "旧文本统计（新版用图表，不再显示这段）", analysisAt: "2026-09-28T10:00:00",
			statsAt: "2026-09-28T10:05:00",
		};
		themeMeta["GRPO·理论基础"] = { theme: "GRPO·理论基础", analysis: "", stats: "", statsAt: "" };

		const { d, w } = mkWin();
		selectedCollection = { id: 90, name: "免参考与margin", libraryID: 1 };
		selectedItems = [];
		await UI.toggleThemeView(zian, w);
		check("点主题趋势按钮会展开视图", !d.getElementById("zian-theme-view").hasAttribute("hidden"));
		check("标题带当前主题名",
			/DPO·免参考与margin/.test(d.getElementById("zian-theme-title").getAttribute("value")),
			d.getElementById("zian-theme-title").getAttribute("value"));
		check("只有一个候选主题时不显示选择器",
			d.getElementById("zian-theme-picker").hasAttribute("hidden"));

		const bt = bodyTextOf(d);
		check("概览行给出论文数/精读数/抽取数",
			/论文 3 篇/.test(bt) && /有八点精读 2 篇/.test(bt) && /有结构化抽取 2 篇/.test(bt),
			bt.slice(0, 200));
		check("年份趋势画出来了（2023/2024）", /年份趋势/.test(bt) && /2023/.test(bt) && /2024/.test(bt),
			bt.slice(0, 240));
		check("数据集统计画出来了（MATH 2 篇）", /数据集/.test(bt) && /MATH/.test(bt) && /2 篇/.test(bt),
			bt.slice(0, 300));
		check("实验模型统计画出来了（Qwen2.5-32B 2 篇）",
			/实验模型/.test(bt) && /Qwen2\.5-32B/.test(bt), bt.slice(0, 300));
		check("评估指标统计画出来了（Pass@1）", /评估指标/.test(bt) && /Pass@1/.test(bt), bt.slice(0, 320));
		check("对照组没有数据时明确写「暂无数据」", /对比方法/.test(bt) && /暂无数据/.test(bt),
			bt.slice(0, 340));
		check("调研报告渲染出来了", /报告正文在此/.test(bt), bt.slice(-260));
		check("不再显示旧的纯文本统计块（新版是图表）", !/旧文本统计/.test(bt));

		// 柱状/条形图的动画：先 0 高度，下一帧再长到目标值（"丝滑"就靠这个 transition）
		const bars = d.getElementById("zian-theme-body")._findAll((n) =>
			String((n.attributes || {}).style || "").indexOf("transition:height") >= 0);
		check("年份柱有 transition（CSS 动画，不用 JS 逐帧）", bars.length === 2, String(bars.length));
		await new Promise((r) => setTimeout(r, 60));
		check("延迟一帧后柱高已设为目标值（动画真的会跑）",
			bars.every((b) => b.style.height && b.style.height !== "0px"),
			JSON.stringify(bars.map((b) => b.style.height)));
		const fills = d.getElementById("zian-theme-body")._findAll((n) =>
			String((n.attributes || {}).style || "").indexOf("transition:width") >= 0);
		check("横向统计条也有 transition 且被设了宽度",
			fills.length >= 3 && fills.every((f) => /%$/.test(String(f.style.width || ""))),
			JSON.stringify(fills.map((f) => f.style.width)));

		// 换主题：从选择器里点另一个（模拟"根区域有多个候选"时的切换）
		selectedCollection = { id: 85, name: "ZIAN-Papers", libraryID: 1 };
		await UI.renderThemeView(zian, w);
		check("候选多于一个时显示选择器（停在根上）",
			!d.getElementById("zian-theme-picker").hasAttribute("hidden"));
		const picker = d.getElementById("zian-theme-picker");
		const items = picker.children[0].children;
		check("选择器里列出候选主题（2 个）", items.length === 2, String(items.length));
		const target = items.find((m) => m.getAttribute("label") === "GRPO·理论基础");
		target.dispatch("command");
		await new Promise((r) => setTimeout(r, 40));
		check("选了另一个主题后标题与内容都跟着换",
			/GRPO·理论基础/.test(d.getElementById("zian-theme-title").getAttribute("value")),
			d.getElementById("zian-theme-title").getAttribute("value"));
		check("换成没有报告的主题时给出可执行提示",
			/还没有调研报告/.test(bodyTextOf(d)), bodyTextOf(d).slice(0, 200));
	}

	console.log("\n7d) 页签切换：点上面的按钮切换要展示的那一块（不是纵向全堆出来）");
	{
		const { d, w } = mkWin();
		selectedCollection = { id: 90, name: "DPO·免参考与margin", libraryID: 1 };
		selectedItems = [];
		papersByThemeCalls = 0;
		await UI.toggleThemeView(zian, w);

		const keys = UI.TAB_DEFS.map(([k]) => k);
		const btns = keys.map((k) => d.getElementById("zian-tab-" + k));
		check("上方有一排页签按钮（6 个）", btns.every(Boolean) && btns.length === 6,
			String(btns.filter(Boolean).length));
		check("页签文字与设计一致（年份趋势/实验模型/对比方法/评估指标/数据集/调研报告）",
			UI.TAB_DEFS.map(([, l]) => l).join(",")
			=== "年份趋势,实验模型,对比方法,评估指标,数据集,调研报告",
			UI.TAB_DEFS.map(([, l]) => l).join(","));
		check("默认停在「年份趋势」",
			!d.getElementById("zian-tab-sec-years").hasAttribute("hidden")
			&& UI._tab === "years", String(UI._tab));
		check("其余五块默认隐藏（不是纵向全堆出来）",
			["model", "baseline", "metric", "dataset", "report"].every((k) =>
				d.getElementById("zian-tab-sec-" + k).hasAttribute("hidden")));
		check("选中的页签有高亮（加粗 + 2px 蓝底边）",
			/font-weight:600/.test(d.getElementById("zian-tab-years").getAttribute("style"))
			&& /border-bottom:2px solid rgb\(64,132,224\)/.test(
				d.getElementById("zian-tab-years").getAttribute("style")),
			d.getElementById("zian-tab-years").getAttribute("style"));
		check("未选中的页签没有高亮边",
			/border-bottom:2px solid transparent/.test(
				d.getElementById("zian-tab-dataset").getAttribute("style")),
			d.getElementById("zian-tab-dataset").getAttribute("style"));

		// 点「数据集」页签 → 只有那一块显示
		const callsBefore = papersByThemeCalls;
		d.getElementById("zian-tab-dataset").dispatch("click");
		check("点「数据集」→ 数据集那块显示、年份趋势收起",
			!d.getElementById("zian-tab-sec-dataset").hasAttribute("hidden")
			&& d.getElementById("zian-tab-sec-years").hasAttribute("hidden"));
		check("高亮跟着走（数据集亮、年份趋势灭）",
			/font-weight:600/.test(d.getElementById("zian-tab-dataset").getAttribute("style"))
			&& /transparent/.test(d.getElementById("zian-tab-years").getAttribute("style")));
		eq(papersByThemeCalls, callsBefore,
			"切页签**不**重新读库（数据早算好了，切换只是改 hidden —— 不卡的关键）");
		check("切过去的那一块真的有数据（MATH 2 篇）",
			/MATH/.test(d.getElementById("zian-tab-sec-dataset")
				._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ")));
		// 内容有没有放错页签（图表都在，但塞进别的块里就是错的）
		const secText = (k) => d.getElementById("zian-tab-sec-" + k)
			._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ");
		check("年份趋势那一块里放的是年份（2023/2024）",
			/2023/.test(secText("years")) && /2024/.test(secText("years")), secText("years").slice(0, 120));
		check("实验模型那一块里放的是模型（Qwen2.5-32B）",
			/Qwen2\.5-32B/.test(secText("model")), secText("model").slice(0, 120));
		check("数据集那一块里**不**混进模型名（分块没串）",
			!/Qwen2\.5-32B/.test(secText("dataset")), secText("dataset").slice(0, 120));

		// 点「调研报告」
		d.getElementById("zian-tab-report").dispatch("click");
		check("点「调研报告」→ 报告那块显示且内容在",
			!d.getElementById("zian-tab-sec-report").hasAttribute("hidden")
			&& /报告正文在此/.test(d.getElementById("zian-tab-sec-report")
				._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ")));

		// 换主题后记住页签
		selectedCollection = { id: 91, name: "GRPO·理论基础", libraryID: 1 };
		await UI.renderThemeView(zian, w);
		check("换主题后记住上次看的页签（仍在「调研报告」）", UI._tab === "report", String(UI._tab));
		d.getElementById("zian-tab-metric").dispatch("click");
		const metricTxt = d.getElementById("zian-tab-sec-metric")
			._findAll(() => true).map((n) => String(n.textContent || "")).join(" | ");
		check("没有数据的页签写「暂无数据」而不是空白", /暂无数据/.test(metricTxt),
			metricTxt.slice(0, 120));

		UI.setTab(zian, w, "不存在的页签");
		eq(UI._tab, "years", "传非法页签名会退回第一个（不留半开状态）");
	}

	console.log("\n7c) 拖拽 resizer：改高度、存 pref、夹在合理区间");
	{
		const { d, w } = mkWin();
		await UI.toggleThemeView(zian, w);
		const view = d.getElementById("zian-theme-view");
		const rz = d.getElementById("zian-theme-resizer");
		view._rect = { width: 500, height: 300 };
		rz.dispatch("mousedown", { clientY: 500, preventDefault() {} });
		check("拖动期间先把内容藏起来（避免每帧重排卡顿）",
			d.getElementById("zian-theme-body").style.visibility === "hidden");
		d.dispatchDoc("mousemove", { clientY: 400 });
		eq(view.style.height, "400px", "往上拖 100px → 面板高 400px");
		d.dispatchDoc("mousemove", { clientY: 5000 });
		eq(view.style.height, UI.MIN_H + "px", "往下狂拖会被夹到最小高度");
		d.dispatchDoc("mousemove", { clientY: -5000 });
		eq(view.style.height, UI.MAX_H + "px", "往上狂拖会被夹到最大高度");
		d.dispatchDoc("mousemove", { clientY: 460 });
		d.dispatchDoc("mouseup", {});
		check("松手后内容恢复可见", d.getElementById("zian-theme-body").style.visibility === "");
		eq(prefsMap["extensions.zian.panelHeight"], parseInt(view.style.height, 10),
			"松手把高度存进 pref");
		check("document 上的拖拽监听已摘掉（不留悬挂监听）",
			(d._listeners.mousemove || []).length === 0 && (d._listeners.mouseup || []).length === 0);

		// 下次打开沿用上次的高度
		const w2 = mkWin();
		eq(w2.d.getElementById("zian-theme-view").style.height,
			prefsMap["extensions.zian.panelHeight"] + "px", "下次打开沿用上次拖出来的高度");
	}

console.log("\n8) 复制 / 导出：能力从已删除的趋势窗口搬过来后仍然可用");
	{
		const { d, w } = mkWin();
		selectedCollection = { id: 90, name: "DPO·免参考与margin", libraryID: 1 };
		selectedItems = [];
		await UI.toggleThemeView(zian, w);   // 打开并渲染
		check("点主题趋势按钮会展开视图", !d.getElementById("zian-theme-view").hasAttribute("hidden"));

		const cur = UI.currentMarkdown();
		check("能取出当前主题的 markdown（主题名 + 年份表 + 统计表 + 报告）",
			!!cur && cur.md.indexOf("# DPO·免参考与margin") === 0
			&& /## 年份趋势/.test(cur.md) && /## 数据集/.test(cur.md)
			&& /报告正文在此/.test(cur.md),
			cur ? cur.md.slice(0, 160) : "null");
		check("导出的 markdown 里有真实数据（MATH / Qwen2.5-32B / 年份 2023）",
			!!cur && /MATH/.test(cur.md) && /Qwen2\.5-32B/.test(cur.md) && /2023/.test(cur.md),
			cur ? cur.md.slice(0, 200) : "null");
		clipboard.length = 0;
		UI.copyReport(zian, w);
		eq(clipboard.length, 1, "复制了一次到剪贴板");
		check("剪贴板内容就是那份 markdown", clipboard[0] === cur.md);
		check("状态行说明复制了什么",
			/已复制/.test(d.getElementById("zian-theme-status").getAttribute("value"))
			&& /DPO·免参考与margin/.test(d.getElementById("zian-theme-status").getAttribute("value")),
			d.getElementById("zian-theme-status").getAttribute("value"));

		exported = null;
		UI.exportReport(zian, w);
		check("导出的文件落在 profile 目录、文件名带主题名",
			!!exported && exported.path.indexOf("zian-theme-DPO·免参考与margin.md") > 0,
			exported ? exported.path : "null");
		check("导出内容与复制内容一致", !!exported && exported.text === cur.md);

		// 什么都没有的主题 → 既不写剪贴板也不落文件，并在状态行如实说明
		UI._selected = "GRPO·理论基础";
		await UI.renderThemeDetail(zian, w, "GRPO·理论基础");
		clipboard.length = 0;
		exported = null;
		UI.copyReport(zian, w);
		check("没有内容时不会往剪贴板塞东西（但仍有统计表 -> 有内容）",
			clipboard.length === 1, String(clipboard.length));
		check("只有统计表时也能导出，状态行说明导出的是什么",
			/已复制/.test(d.getElementById("zian-theme-status").getAttribute("value")),
			d.getElementById("zian-theme-status").getAttribute("value"));

		delete themeMeta["GRPO·理论基础"];
		delete PAPER_ROWS["GRPO·理论基础"];
		await UI.renderThemeDetail(zian, w, "GRPO·理论基础");
		clipboard.length = 0;
		exported = null;
		UI.copyReport(zian, w);
		check("真的没有内容时不会往剪贴板塞东西", clipboard.length === 0, String(clipboard.length));
		check("复制时状态行如实说没有内容",
			/没有可复制的内容/.test(d.getElementById("zian-theme-status").getAttribute("value")),
			d.getElementById("zian-theme-status").getAttribute("value"));
		UI.exportReport(zian, w);
		check("没有内容时不会导出文件", exported === null);
		check("导出时状态行如实说没有内容",
			/没有可导出的内容/.test(d.getElementById("zian-theme-status").getAttribute("value")),
			d.getElementById("zian-theme-status").getAttribute("value"));

		await UI.toggleThemeView(zian, w);
		check("再点一次按钮会收起视图", d.getElementById("zian-theme-view").hasAttribute("hidden"));
	}


	console.log("\n9) 生成报告 / 重算统计（假 agent，不真的调 cbc）");
	{
		const doc4 = makeDoc();
		const bar4 = makeEl("hbox");
		doc4._register("zotero-items-toolbar", bar4);
		bar4.appendChild(makeEl("spacer"));
		const c4 = makeEl("vbox");
		doc4._register("zotero-items-pane-container", c4);
		const ip4 = makeEl("hbox");
		doc4._register("zotero-items-pane", ip4);
		c4.appendChild(makeEl("toolbar"));
		c4.appendChild(ip4);
		const win4 = { document: doc4 };
		UI.install(zian, win4);

		// 没有 agent：应弹提示而不是静默失败
		zian.agent = null;
		alerted = [];
		await UI.generateReport(zian, win4);
		check("AI 通道缺失时提示用户（不静默）", alerted.length === 1 && /AI 通道未加载/.test(alerted[0]),
			JSON.stringify(alerted));

		let genCalled = 0;
		let statsCalled = 0;
		zian.agent = {
			startTicker: () => ({ stop: () => 7, say: () => {} }),
			generateThemeReport: async (z, theme, o) => {
				genCalled++;
				if (o && o.onProgress) { o.onProgress("已提交给 cbc，已 5 秒…"); }
				return { ok: true, report: "x".repeat(700), secs: 250, papers: 98 };
			},
			refreshThemeStats: async () => {
				statsCalled++;
				return { ok: true, stats: { papers: 98, withSummary: 90, withExtract: 88 } };
			},
		};
		confirmed = true;
		await UI.toggleThemeView(zian, win4);   // 打开并渲染，_selected = 第一个主题
		alerted = [];
		await UI.generateReport(zian, win4);
		eq(genCalled, 1, "确实调了一次生成（走 cbc）");
		const st = doc4.getElementById("zian-theme-status").getAttribute("value");
		check("状态行给出结果（字符数/耗时/覆盖篇数）",
			/报告已生成/.test(st) && /700 字符/.test(st) && /\d+ 秒/.test(st) && /98 篇/.test(st), st);

		// 取消确认 → 什么都不做
		genCalled = 0;
		confirmed = false;
		await UI.generateReport(zian, win4);
		eq(genCalled, 0, "用户在确认框选取消 → 不调用 cbc（不白花额度）");

		confirmed = true;
		await UI.recomputeStats(zian, win4);
		eq(statsCalled, 1, "重算统计调了一次本地聚合");
		check("状态行说明这是本地聚合、没调模型",
			/本地聚合/.test(doc4.getElementById("zian-theme-status").getAttribute("value")),
			doc4.getElementById("zian-theme-status").getAttribute("value"));
	}

	console.log("\n9b) 批量总结后自动刷新笔记（接线：onItemDone → ZIAN.refreshNote）");
	{
		// 为什么值得一条用例：2026-10-02 用户实测——被插件重做过全文总结的 54 篇，
		// 笔记 54/54 全是旧的（还写着"摘要未给出…"），于是他以为"总结只读了摘要"。
		// 根因就是"总结落库"与"笔记刷新"之间没人接线：笔记原来只在点开论文时才写。
		const { d, w } = mkWin();
		let batchOpts = null;
		const refreshed = [];
		const realAgent = zian.agent;
		zian.agent = {
			batchSummarize: (z, items, o) => {
				batchOpts = o;
				return Promise.resolve({ total: items.length, done: items.length, ok: items.length,
					failed: 0, stopped: false, failures: [], secs: 1 });
			},
		};
		zian.refreshNote = async (it) => { refreshed.push(it.key); return "updated"; };
		zian.flushDiag = () => {};
		selectedCollection = { id: 89, name: "DPO", libraryID: 1 };
		selectedItems = [];
		confirmed = true;
		alerted = [];
		UI.runBatch(zian, w, "all");
		await new Promise((r) => setTimeout(r, 20));
		check("batchSummarize 收到了 onItemDone 回调",
			!!(batchOpts && typeof batchOpts.onItemDone === "function"));
		await batchOpts.onItemDone({ key: "K1" }, { ok: true });
		await batchOpts.onItemDone({ key: "K2" }, { ok: false, error: "模拟失败" });
		await batchOpts.onItemDone({ key: "K3" }, null);
		eq(refreshed.join(","), "K1", "成功的刷新笔记；失败的与异常的都不动笔记");
		zian.agent = realAgent;
	}

	console.log("\n10) 界面自检：把\"插进去了\"和\"看得见\"分开");
	{
		const { d, w } = mkWin();
		logs.length = 0;
		UI.logGeometry(zian, w);
		const line = logs.find((l) => l.indexOf("ZIANUI 界面自检：横栏子元素") >= 0);
		check("自检写出一行几何信息", !!line, JSON.stringify(logs));
		check("两个按钮都量出了非零尺寸（26x24）",
			/zian-tb-summary=26x24@zotero-items-toolbar/.test(line || "")
			&& /zian-tb-theme=26x24@zotero-items-toolbar/.test(line || ""), String(line).slice(0, 200));
		check("默认隐藏的进度条与主题视图标注为 hidden",
			/progress-box=0x0@zotero-items-toolbar\(hidden\)/.test(line || "")
			&& /zian-theme-view=0x0@zotero-items-pane-container\(hidden\)/.test(line || ""),
			String(line).slice(0, 300));
		check("都插在横栏里（父元素 id 正确）",
			(line || "").indexOf("@zotero-items-toolbar") >= 0);
		check("尺寸正常时**不**报警",
			!logs.some((l) => l.indexOf("本该可见的元素尺寸为 0") >= 0), JSON.stringify(logs));

		// 模拟"插进去了但看不见"：把主题趋势按钮的尺寸改成 0
		const b = d.getElementById("zian-tb-theme");
		b._rect = { width: 0, height: 0 };
		logs.length = 0;
		UI.logGeometry(zian, w);
		check("元素尺寸为 0 时**明确报警**（这是我看不到截图时的唯一线索）",
			logs.some((l) => l.indexOf("本该可见的元素尺寸为 0") >= 0 && l.indexOf("zian-tb-theme=0x0") >= 0),
			JSON.stringify(logs));
		b._rect = { width: 26, height: 24 };
	}

	console.log("\n6) 卸载把插进去的东西都拆掉");
	UI.uninstall(zian, win);
	check("按钮与视图都没了",
		!doc.getElementById("zian-tb-summary") && !doc.getElementById("zian-tb-theme")
		&& !doc.getElementById("zian-tb-progress-box") && !doc.getElementById("zian-theme-view"));
	check("横栏里没有留下空壳", bar.children.length === 2, String(bar.children.length));

	/* ------------------------------------------------ 7. bootstrap 接线（真事故） */

	console.log("\n11) bootstrap 必须经 ctx 拿 ZIANUI（裸引用会让按钮静默装不上）");
	// 事故经过（2026-09-28）：bootstrap.js 里写的是裸 `ZIANUI.install(...)`，
	// 而 zian-ui.js 的全局落在 loadSubScript 的目标对象 ctx 上，bootstrap 自己的作用域里没有它
	// → 抛 ReferenceError → 被外层 catch 吞掉 → 只写进一份随后会被 flushDiag 覆盖的记录里。
	// 表现就是「按钮一直没出现，而诊断文件看起来什么都没发生」。
	// 更隐蔽的是 `typeof ZIANUI !== "undefined"`：对未声明标识符 typeof 不抛错、永远返回
	// "undefined"，于是整段安装被静默跳过。下面几条把它钉死。
	const boot = fs.readFileSync(path.join(__dirname, "bootstrap.js"), "utf8");
	// 去掉注释再查（注释里举例说明"不能裸写 ZIANUI"是合法的）
	const bootCode = boot
		.replace(/\/\*[\s\S]*?\*\//g, "")
		.split("\n").map((l) => l.replace(/(^|[^:])\/\/.*$/, "$1")).join("\n");
	const bareCalls = bootCode.match(/(?<![\w.$])ZIANUI\s*\./g) || [];
	check("bootstrap 里没有裸 ZIANUI.<成员> 调用", bareCalls.length === 0,
		JSON.stringify(bareCalls));
	const silentSkips = bootCode.match(/typeof\s+ZIANUI\s*!==/g) || [];
	check("bootstrap 里没有 `typeof ZIANUI !== ...` 这种静默跳过写法",
		silentSkips.length === 0, JSON.stringify(silentSkips));
	check("bootstrap 通过 ctx 取到 ZIANUI 并存进 ZIAN_UI",
		/ZIAN_UI\s*=\s*ctx\.ZIANUI/.test(bootCode));
	check("安装调用用的是 ZIAN_UI.install",
		/ZIAN_UI\.install\(Zotero\.ZIAN/.test(bootCode));
	check("shutdown / 新窗口回调也走 ZIAN_UI（不是裸引用）",
		/ZIAN_UI\.uninstall\(Zotero\.ZIAN/.test(bootCode)
		&& (bootCode.match(/ZIAN_UI\.install\(Zotero\.ZIAN/g) || []).length >= 2);
	// 记录不能被覆盖：bootstrap 的启动记录必须并进插件的 _diag（否则后续 flushDiag 会整段抹掉）
	check("bootstrap 的启动记录走 zianLog（并进 _diag，不会被 flushDiag 覆盖）",
		/function zianLog\(/.test(bootCode)
		&& (bootCode.match(/\bzianLog\(lines\)/g) || []).length >= 2);
	check("安装失败会记进插件诊断（不再只写进会被覆盖的那份）",
		/横栏按钮安装失败/.test(bootCode));
	// ZIANUI.install 自己也要在第一行留痕：这样"到底有没有被调用"是能分辨的
	const uiSrc = fs.readFileSync(SRC, "utf8");
	check("ZIANUI.install 进入时就记日志（能分辨「没被调用」与「调用后失败」）",
		/ZIANUI\.install 进入/.test(uiSrc));

	/* ------------------- 11b. 退出收尾：APP_SHUTDOWN 不许早退（2026-10-05 事故） */

	console.log("\n11b) 退出收尾：shutdown 不许因 APP_SHUTDOWN 早退（否则 Zotero 被强杀）");
	/*
	 * 事故经过（用户报"关 Zotero 后会冒出一个空白小窗口、要等几十秒才退"，另一个 agent 二分定位，
	 * 我这边用 %TEMP%\zotero_debugtext.log 核实）：bootstrap.js 的 shutdown() 第一句是
	 *   if (reason === APP_SHUTDOWN) return;
	 * Zotero 正常退出时传进来的 reason 正是 APP_SHUTDOWN ⇒ 定时器不清、自有库连接不关：
	 *   · `[zian] watchdog 出错: ... getMainWindow() is null`（一次退出 20 条）
	 *   · `"zian-store.sqlite#0: waiting for shutdown" ... "isCloseRequested":false`
	 *   · `FATAL ERROR: AsyncShutdown timeout in profile-before-change`
	 *   · `###!!! ABORT: file resource://gre/modules/Sqlite.sys.mjs:400`
	 * ⇒ 关一次 Zotero 44~92 秒，而且是被强制中止的；期间还会冒出一个渲染不出来的空白对话框。
	 * 下面几条把"清理不受 reason 影响"钉死。
	 */
	check("shutdown 里没有 `reason === APP_SHUTDOWN` 就直接 return",
		!/if\s*\(\s*reason\s*===\s*APP_SHUTDOWN\s*\)\s*\{?\s*return/.test(bootCode));
	check("退出收尾函数存在：清定时器 + 关自有库连接",
		/function zianCleanup\(/.test(bootCode)
		&& /Zotero\.ZIAN\.shutdown\(\)/.test(bootCode)
		&& /\.close\(\)/.test(bootCode));
	// 第二个坑（同一事故里当场踩到）：bootstrap 的作用域里没有 ZIANStore 这个名字，
	// `typeof ZIANStore !== "undefined"` 永远为 false ⇒ 关库代码从来没执行过。
	// 取法必须经 ctx（与 ZIANUI 同一个道理），裸引用一律钉死。
	// 先连字符串字面量一起抹掉再查 —— 否则日志文案 "ZIANStore.close() started" 会被当成裸引用误伤。
	const bootNoStr = bootCode
		.replace(/`(?:[^`\\]|\\.)*`/g, "``")
		.replace(/"(?:[^"\\]|\\.)*"/g, '""')
		.replace(/'(?:[^'\\]|\\.)*'/g, "''");
	check("自有库实例经 ZIAN_CTX.ZIANStore 取（不是裸 ZIANStore 引用）",
		/ZIAN_CTX\.ZIANStore/.test(bootCode));
	check("bootstrap 里没有裸 ZIANStore.<成员> 调用（代码，不含字符串）",
		((bootNoStr.match(/(?<![\w.$])ZIANStore\s*\./g) || []).length === 0),
		JSON.stringify(bootNoStr.match(/(?<![\w.$])ZIANStore\s*\./g) || []));
	check("bootstrap 里没有 `typeof ZIANStore !== ...` 这种永远为假的静默跳过",
		!/typeof\s+ZIANStore\s*!==/.test(bootNoStr));
	check("拿不到 ZIANStore 时要明确记进诊断（不许静默跳过）",
		/没拿到 ZIANStore/.test(bootCode));
	check("shutdown() **无条件**调用收尾（不受 isAppShutdown 分支影响）",
		/zianCleanup\(isAppShutdown/.test(bootCode));
	check("UI 拆卸仍只在非 APP_SHUTDOWN 时做",
		/if\s*\(!isAppShutdown\)/.test(bootCode));
	check("quit-application 上也挂了收尾（早于 profile-before-change）",
		/addObserver\(zianOnQuitApplication,\s*"quit-application"\)/.test(bootCode));
	check("收尾只跑一次（有幂等闸）", /zianCleanedUp/.test(bootCode));
	check("收尾写了可核对的日志", /退出收尾（/.test(bootCode));
	{
		// watchdog 不能再硬取主窗口：退出路径上 `Zotero.getMainWindow()` 返回 null，
		// 硬取 `.document` 会每 3 秒抛一条 TypeError，把真正的退出问题淹掉。
		const zianSrc = fs.readFileSync(path.join(__dirname, "chrome", "content", "zian.js"), "utf8");
		check("watchdog 取主窗口前判空（退出路径不再刷 TypeError）",
			/const w = Zotero\.getMainWindow\(\);/.test(zianSrc) && /\n\s*if \(!w\) \{/.test(zianSrc),
			(zianSrc.match(/Zotero\.getMainWindow\(\)\.document/g) || []).join(","));
	}


	console.log("\n12) 设置窗口：提示词与并行数可配置（源码级契约）");
	{
		const prefsSrc = fs.readFileSync(path.join(__dirname, "chrome", "content", "prefs.xhtml"), "utf8");
		check("有「单篇总结提示词」输入框", /id="summaryPrompt"/.test(prefsSrc));
		check("有「主题趋势提示词」输入框", /id="themePrompt"/.test(prefsSrc));
		check("有「总结并行数」输入框", /id="batchParallel"/.test(prefsSrc));
		check("保存时写进 pref（留空 = 回落内置默认）",
			/put\("summaryPrompt"/.test(prefsSrc) && /put\("themePrompt"/.test(prefsSrc)
			&& /put = function \(k, v\)[\s\S]{0,120}self\.set\(k, v\)/.test(prefsSrc));
		check("并行数被夹在 1~10（太高会一起排队/限流反而更慢）",
			/if \(!?\(?par >= 1\)?\) par = 4;/.test(prefsSrc) && /if \(par > 10\) par = 10;/.test(prefsSrc),
			"");
		check("有「填入内置默认」与「清空」按钮",
			/btnFillSummary/.test(prefsSrc) && /btnClearSummary/.test(prefsSrc));
		// 选择项：用户 2026-09-29 明确要求「要下拉弹出的，不要全部平铺」，所以用 **XUL 原生 menulist**。
		// 为什么它能替代之前那个会翻车的 html:select：menulist 的 popup 是 XUL menupopup，而 Zotero 的
		// xul.css 里写着 menupopup { position: fixed; -moz-top-layer: auto; z-index: 2147483647 } ——
		// 顶层 + z-index 拉满，**结构上不可能被下方的灰色小字盖住**（html:select 就是栽在这）。
		check("模型是下拉（menulist）且候选来自 cbc --help 的 17 个模型",
			/<menulist id="cbcModelSelect" native="true">/.test(prefsSrc)
			&& (prefsSrc.match(/<menuitem label="[^"]*" value="(deepseek-v4\.1-flash|hy4-preview|deepseek-v4-pro|hy3|hy3-x|glm-5\.3|glm-5\.3-flash|glm-5\.3-flashx|glm-5\.2|glm-5\.1|glm-5v-turbo|minimax-m3-pay|minimax-m2\.7|kimi-k3-2|kimi-k2\.8-preview|kimi-k2\.7|kimi-k2\.6)"\/>/g) || []).length === 17,
			String((prefsSrc.match(/<menuitem label="[^"]*" value="[^"]*"\/>/g) || []).length));
		check("模型下拉里有一项空值 = 不指定（不传 --model）",
			/<menuitem label="不指定（用 cbc 自己的默认）" value=""\/>/.test(prefsSrc));
		check("有「其他（手动填写）」出口", /__custom__/.test(prefsSrc) && /id="cbcModelCustom"/.test(prefsSrc));
		check("推理强度是 7 档下拉（不指定 + 六档）",
			["minimal", "low", "medium", "high", "xhigh", "max"].every((e) =>
				prefsSrc.indexOf('value="' + e + '"') >= 0)
			&& /<menulist id="cbcEffort" native="true">/.test(prefsSrc));
		check("设置里 5 个选择项都是 menulist + menupopup，且不再用 html:select（旧的弹出层会翻车）",
			(prefsSrc.match(/<menulist /g) || []).length === 5
			&& (prefsSrc.match(/<menupopup/g) || []).length === 5
			&& !/<html:select/.test(prefsSrc),
			"menulist=" + (prefsSrc.match(/<menulist /g) || []).length
			+ " menupopup=" + (prefsSrc.match(/<menupopup/g) || []).length);
		// ⚠️ 不能靠 `menulist.value = ""` 选「不指定」：空串是 falsy，menulist 会当成"没指定"，
		// 由 setInitialSelection() 自动选中第 0 项（= 默认模型）—— 用户就会看到"我选的不指定，
		// 它自己跳回默认模型"。所以必须显式设置 selectedItem。
		check("按 value 显式选中项（setPickerVal → selectedItem），不靠 value 赋值",
			/setPickerVal: function/.test(prefsSrc) && /el\.selectedItem = items\[i\]/.test(prefsSrc)
			&& !/cbcModelSelect"\)\.value =/.test(prefsSrc));
		// ⚠️ 弹出层必须自己铺不透明底。用户 2026-09-29 实测「弹出的字和页面其他的字混在一起」= 弹层透明：
		// UA 表（xul.css）只给 menupopup 定位与顶层（position:fixed / -moz-top-layer / z-index），
		// 外观在 **skin** 表（skin/classic/global/popup.css 的 menupopup::part(content)），
		// 而 skin 表不会自动进插件窗口 → 弹层只剩一个透明的壳。所以这三条必须同时存在。
		check("弹出层自己铺了不透明底（宿主 + ::part(content) + --panel-* 变量三保险）",
			/menupopup \{[^}]*background-color: Menu/.test(prefsSrc)
			&& /menupopup::part\(content\)/.test(prefsSrc)
			&& /--panel-background: Menu/.test(prefsSrc));
		// menulist 自己那张皮肤表用的是 var(--button-background-color)（本窗口未定义 → 透明），
		// 所以收起状态的下拉也必须显式给底色，否则同样是"字和页面混在一起"。
		check("收起状态的下拉也显式给了不透明底色（Field/FieldText）",
			/menulist \{[^}]*background-color: Field/.test(prefsSrc)
			&& /menulist \{[^}]*color: FieldText/.test(prefsSrc));
		check("候选项有悬停/选中样式（否则看不出选中了哪一项）",
			/menuitem:hover/.test(prefsSrc) && /menuitem\[selected="true"\]/.test(prefsSrc)
			&& /_moz-menuactive/.test(prefsSrc));
		check("深色系统主题下另给一套弹层底色", /prefers-color-scheme: dark/.test(prefsSrc));
		// 弹层弹出时会被搬到顶层，常常**不再从 body 继承字体** → 回落到浏览器默认 16px，
		// 比窗口文字明显大一圈（用户 2026-09-29：「弹出的字体有点太大了」）。字号必须显式写。
		check("弹出层显式指定了小一号的字号（不再回落到默认 16px）",
			/menupopup \{[^}]*font: 12px/.test(prefsSrc)
			&& /menupopup > menuitem \{[^}]*font-size: 12px/.test(prefsSrc));
		// 用户 2026-09-29：「选择框内的字怎么是加粗大字体？」—— menulist 皮肤表两支里，
		// :host(:not([native])) 那支会给 #label-box 强加 font-weight:600 + 大内边距。
		// 所以 5 个下拉必须都写 native="true"，并且字号字重还要显式钉一遍（双保险）。
		check("5 个下拉都写了 native=\"true\"（否则走按钮式分支：加粗大字）",
			(prefsSrc.match(/<menulist id="[a-zA-Z]+" native="true">/g) || []).length === 5,
			String((prefsSrc.match(/<menulist [^>]*>/g) || []).length));
		check("下拉的字号字重显式钉住（宿主 + ::part(label-box)/::part(label)）",
			/menulist \{[^}]*font-size: 13px; font-weight: 400/.test(prefsSrc)
			&& /menulist::part\(label-box\), menulist::part\(label\) \{ font-weight: 400/.test(prefsSrc));
		// 用户 2026-10-06 报「设置里的下拉点一下没反应」。根因不在 menulist 本身，而在
		// **这个独立窗口没有 Gecko 的菜单皮肤表 menu.css**：
		//   弹层影子根只 link 了 skin/global.css，而 Zotero 10.0.5 的 global.css
		//   只 @import global-shared.css、不含 menu.css（本机 F:\Zotero\omni.ja 实测）⇒
		//   1) menuitem 里两个 label（.menu-text / .menu-highlightable-text）都显示
		//      → 每一项文字画两遍（用户截图里可见）；
		//   2) menu.css:245-250 的 `.menu-text { pointer-events: none }` 缺失
		//      → 点击目标是内层 label 而不是 menuitem，点候选词不生效。
		// 修法三条缺一不可：整张 @import + 文档级兜底两条 + 点候选词的兜底通道。
		check("把 Gecko 的菜单皮肤表引进来（这个窗口缺它，弹层就是残废的）",
			/@import url\("chrome:\/\/global\/skin\/menu\.css"\)/.test(prefsSrc));
		check("兜底：藏掉重复的 label（否则每个候选项的文字画两遍）",
			/menupopup > menuitem > \.menu-highlightable-text[\s\S]{0,240}display: none/.test(prefsSrc));
		check("兜底：内层 label 鼠标穿透（否则点击落在 label 上，点选项没反应）",
			/menupopup > menuitem > \.menu-text,[\s\S]{0,320}pointer-events: none/.test(prefsSrc));
		check("点候选词有兜底通道：5 个下拉都挂，且幂等（已选中就不重复设）",
			/wirePickerFallback: function/.test(prefsSrc)
			&& /pickIds = \["scopeSelect", "themePathMode", "cbcModelSelect", "cbcEffort", "mathMode"\]/.test(prefsSrc)
			&& /el\.selectedItem !== item/.test(prefsSrc));
		// 命名空间：正文里不许出现不带 html: 前缀的内联标签。
		// 本文件根是 XUL 的 window（默认命名空间 = XUL），裸 b / code 会被解析成 XUL 元素，
		// 而 xul.css 里有 `* { display: flex }` → 一句解释被切成好几段（用户实测报过）。
		{
			const body = prefsSrc.slice(0, prefsSrc.indexOf("<html:script"));
			const bare = body.match(/<\/?(b|code|i|em|strong|span|p|ul|li|a|small|pre|br)[\s>/]/g) || [];
			check("正文里没有裸内联标签（都必须带 html: 前缀）", bare.length === 0, JSON.stringify(bare));
			check("样式里显式补了 html|b / html|code 的样式（不依赖 UA 表）",
				/@namespace html url/.test(body) && /html\|b \{/.test(body) && /html\|code \{/.test(body));
		}
		check("保存后回读 pref 并写进诊断（「改了没生效」的取证入口）",
			/verifySaved/.test(prefsSrc) && /\[prefs\] 已保存并回读/.test(prefsSrc));
		check("init 里不再用未定义的 Z 取默认模型（改用 this.zotero()）",
			!/defModel = \(Z && Z\.ZIAN/.test(prefsSrc) && /var Zp = this\.zotero\(\)/.test(prefsSrc));
		check("打开时把下拉的结构证据写进诊断（项数 / 当前值 / 有没有 menupopup）",
			/下拉 /.test(prefsSrc) && /itemCount/.test(prefsSrc) && /没有 menupopup/.test(prefsSrc));
		check("自检还确认「不指定」那一项真的存在（否则空串没法选）",
			/「不指定」项 模型=/.test(prefsSrc));
		check("有「测试当前设置」按钮（1 次调用，能看到实际用了哪个模型）",
			/btnProbeModel/.test(prefsSrc) && /probeModel/.test(prefsSrc));
		// ⭐ 用户实测报过"点开设置没看到提示词和模型" —— 原因是窗口固定高度且内容区不能滚动，
		//    新加的设置被挤到可视区外。这里把"能滚动 + 保存按钮固定"的结构钉住。
		check("内容区可滚动（#zian-prefs-scroll + overflow-y:auto）",
			/id="zian-prefs-scroll"/.test(prefsSrc) && /#zian-prefs-scroll \{[^}]*overflow-y: auto/.test(prefsSrc));
		check("保存/取消固定在底部（不在滚动区里，永远点得到）",
			/id="zian-prefs-actions"/.test(prefsSrc)
			&& prefsSrc.indexOf('id="zian-prefs-actions"') > prefsSrc.indexOf('id="zian-prefs-scroll"')
			&& prefsSrc.indexOf('id="btnSave"') > prefsSrc.indexOf('id="zian-prefs-actions"'));
		check("窗口默认高度够大（≥780）", /height="8[0-9][0-9]"/.test(prefsSrc)
			|| /height="[0-9]{4}"/.test(prefsSrc), (prefsSrc.match(/height="[0-9]+"/) || [""])[0]);
		check("AI 三块排在「数据」之前（打开就能看到，不用滚）",
			prefsSrc.indexOf("AI 提示词") < prefsSrc.indexOf("数据</html:legend>")
			&& prefsSrc.indexOf("AI 模型与推理强度") < prefsSrc.indexOf("数据</html:legend>"));
		check("打开时把控件自检写进诊断（远程能确认窗口里有什么）",
			/selfReport/.test(prefsSrc) && /\[prefs\] 设置窗口已加载/.test(prefsSrc));
		check("缺小节时给出可执行的提示（自定义提示词最容易踩的坑）",
			/个小节标题/.test(prefsSrc) && /<<<EXTRACT>>>/.test(prefsSrc));
		// 两份提示词的校验规则不同：单篇硬校验（八节 + 抽取段），主题宽松校验。
		// 原来共用一套 → 「填入内置默认」填进主题提示词后一直标红说"缺 8 个小节标题"（纯误报）。
		{
			const m = /var checkTheme = function \(\) \{([\s\S]*?)\n      \};/.exec(prefsSrc);
			check("主题提示词用宽松校验（不拿单篇的八节/抽取段规则去误报）",
				!!m && m[1].indexOf("heads") < 0 && m[1].indexOf("EXTRACT") < 0,
				m ? "函数体里混进了 " + (m[1].indexOf("heads") >= 0 ? "heads " : "")
					+ (m[1].indexOf("EXTRACT") >= 0 ? "EXTRACT" : "") : "没找到 checkTheme");
			check("主题提示词的提示语说明了它只做宽松校验",
				/主题报告只做宽松校验/.test(prefsSrc) && /不要求八个单篇小节/.test(prefsSrc));
		}
	}

	console.log("\n13) 推送清单（WorkBuddy → Zotero）：设置项、bootstrap 载入、轮询接线");
	{
		const prefsSrc = fs.readFileSync(path.join(__dirname, "chrome", "content", "prefs.xhtml"), "utf8");
		check("设置里有「推送清单路径」输入框，且保存时写进 pref",
			/id="intakePath"/.test(prefsSrc) && /put\("intakePath"/.test(prefsSrc));
		check("提示里说明了回执与手动入口（用户不用去翻文档）",
			/zian-intake-result\.json/.test(prefsSrc) && /处理推送清单/.test(prefsSrc));

		const bootSrc = fs.readFileSync(path.join(__dirname, "bootstrap.js"), "utf8");
		check("bootstrap 载入 zian-intake.js 并暴露 ZIANIntake",
			/zian-intake\.js"[\s\S]{0,80}ctx\)/.test(bootSrc)
			&& /typeof ctx\.ZIANIntake=/.test(bootSrc));
		check("intake 加载失败**不 throw**（清单通道坏掉不该让插件起不来），但要在诊断里点名",
			!/throw new Error\("zian-intake\.js/.test(bootSrc)
			&& /\*\*zian-intake\.js 没导出/.test(bootSrc));

		const zianSrc = fs.readFileSync(path.join(__dirname, "chrome", "content", "zian.js"), "utf8");
		check("startup 里起了轮询", /this\.startIntakeWatch\(\);/.test(zianSrc));
		check("shutdown 里收摊（否则定时器打到已卸载的脚本上）",
			/shutdown\(\) \{[\s\S]{0,600}this\.stopIntakeWatch\(\);/.test(zianSrc));
		check("工具菜单有手动兜底入口",
			/zian-tools-intake/.test(zianSrc) && /ZIAN：处理推送清单/.test(zianSrc));
		check("未加载 zian-intake.js 时是**显式记诊断**而不是静默跳过",
			/\*\*zian-intake\.js 未加载\*\*/.test(zianSrc));

		const buildSrc = fs.readFileSync(path.join(__dirname, "build_xpi.py"), "utf8");
		check("打包清单条目数已更新到 14（新增 zian-intake.js）",
			/EXPECTED_ENTRIES = 14/.test(buildSrc));
		check("打包说明里列出了 zian-intake.js",
			/chrome\/content\/\{[^}]*zian-intake\.js/.test(buildSrc));
	}

	console.log("\n== 结果 ==");
	console.log("  通过 " + pass + "，失败 " + fails.length);
	if (fails.length) {
		console.log("  失败：" + fails.join("；"));
	}
	process.exit(fails.length ? 1 : 0);
})().catch((e) => {
	console.log("\n测试自身抛异常：");
	console.log(e && e.stack ? e.stack : e);
	process.exit(1);
});
