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
		setAttribute(k, v) { this.attributes[k] = v; },
		getAttribute(k) { return this.attributes[k]; },
		removeAttribute(k) { delete this.attributes[k]; },
		hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); },
		appendChild(c) { this.children.push(c); c.parentNode = this; if (!this.firstChild) { this.firstChild = c; } return c; },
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
		dispatch(t) { for (const fn of (this.listeners[t] || [])) { fn({}); } },
		querySelector(sel) { return this._find(sel); },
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
	},
};
sandbox.globalThis = sandbox;
sandbox.ZIAN = { mdToHTML: (s) => "<p>" + String(s) + "</p>", escapeHTML: (s) => String(s) };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(SRC, "utf8") + "\n;globalThis.__UI = ZIANUI;", sandbox, { filename: SRC });
const UI = sandbox.__UI;

/** 假的 zian 实例：只实现 ZIANUI 用到的那几个方法 */
const logs = [];
const zian = {
	d: (m) => logs.push(String(m)),
	pref: (k, d) => d,
	alert: () => {},
	confirm: () => true,
	storeReady: () => true,
	store: {
		getPaper: async (k) => storeRows[k] || null,
		themes: async () => [],
		countByTheme: async () => new Map(),
	},
	collectionIndex: () => makeIndex(),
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
	check("主题视图插在横栏与论文列表之间（就是「横栏下面」）",
		container.children[0] === toolbar
		&& container.children[1] === doc.getElementById("zian-theme-view")
		&& container.children[2] === itemsPane,
		container.children.map((c) => c.id).join(","));
	check("主题视图默认隐藏", doc.getElementById("zian-theme-view").hasAttribute("hidden"));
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

	console.log("\n6) 卸载把插进去的东西都拆掉");
	UI.uninstall(zian, win);
	check("按钮与视图都没了",
		!doc.getElementById("zian-tb-summary") && !doc.getElementById("zian-tb-theme")
		&& !doc.getElementById("zian-tb-progress-box") && !doc.getElementById("zian-theme-view"));
	check("横栏里没有留下空壳", bar.children.length === 2, String(bar.children.length));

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
