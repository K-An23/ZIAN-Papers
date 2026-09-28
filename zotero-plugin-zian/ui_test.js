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
		dispatch(t) { for (const fn of (this.listeners[t] || [])) { fn({}); } },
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
	},
	parseKeywords: (raw) => (raw ? String(raw).split(",").filter(Boolean) : []),
	joinPath: (dir, name) => String(dir).replace(/[\\/]+$/, "") + "\\" + name,
	agent: null,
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

	console.log("\n7) 主题视图渲染：左侧清单 + 右侧统计/报告");
	themeRows = [
		{ theme: "在线策略蒸馏", analysis: "## 一、主题概览\n报告正文在此。", analysisAt: "2026-09-28T10:00:00",
			stats: "### 实验模型（2 个不同项）\n- Qwen2.5-32B — 5 篇", statsAt: "2026-09-28T10:05:00",
			paperCount: 98, keywords: "GRPO,RLVR" },
		{ theme: "只有统计的主题", analysis: "", stats: "### 数据集（1 个不同项）\n- MATH — 2 篇",
			statsAt: "2026-09-28T09:00:00", paperCount: 30, keywords: "" },
		{ theme: "什么都没有的主题", analysis: "", stats: "", paperCount: 0, keywords: "" },
	];
	themeCounts = new Map([["在线策略蒸馏", 98], ["只有统计的主题", 30], ["什么都没有的主题", 0]]);

	/** 列表按 localeCompare("zh") 排序，位置不固定 → 一律**按主题名找行**（第一版测试写死了下标，被真实排序打脸） */
	function themeRow(d, theme) {
		return d.getElementById("zian-theme-list").children.find((r) => r._findAll(() => true)
			.some((n) => String(n.textContent || "").indexOf(theme) >= 0));
	}
	function bodyTextOf(d) {
		return d.getElementById("zian-theme-body")._findAll(() => true)
			.map((n) => String(n.textContent || "")).join(" | ");
	}
	function listTextOf(d) {
		return d.getElementById("zian-theme-list")._findAll(() => true)
			.map((n) => String(n.textContent || "")).join(" | ");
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

	{
		const { d, w } = mkWin();
		await UI.renderThemeView(zian, w);
		check("左侧列出全部主题", d.getElementById("zian-theme-list").children.length === 3,
			String(d.getElementById("zian-theme-list").children.length));
		check("每行带论文数", /98 篇/.test(listTextOf(d)), listTextOf(d).slice(0, 160));
		check("有报告的行显示体量（k）、没有报告的行写「无报告」",
			/listTextOf/.test("x") || (listTextOf(d).indexOf("无报告") >= 0 && listTextOf(d).indexOf("k") >= 0),
			listTextOf(d).slice(0, 200));
		const firstName = String(d.getElementById("zian-theme-list")
			.children[0].children[0].textContent);
		check("默认选中列表第一行",
			d.getElementById("zian-theme-title").getAttribute("value").indexOf(firstName) > 0,
			d.getElementById("zian-theme-title").getAttribute("value") + " vs " + firstName);

		// 点"在线策略蒸馏"那一行
		themeRow(d, "在线策略蒸馏").dispatch("click");
		await new Promise((r) => setTimeout(r, 20));
		check("点某一行会切换选中（标题跟着变）",
			/在线策略蒸馏/.test(d.getElementById("zian-theme-title").getAttribute("value")),
			d.getElementById("zian-theme-title").getAttribute("value"));
		const bt = bodyTextOf(d);
		check("右侧渲染了统计块（含数据项）", /结构化统计/.test(bt) && /Qwen2\.5-32B/.test(bt), bt.slice(0, 200));
		check("右侧渲染了报告正文", /报告正文在此/.test(bt), bt.slice(0, 200));
		check("关键词也显示出来", /关键词/.test(bt) && /GRPO/.test(bt), bt.slice(0, 160));

		// 只有统计的主题
		themeRow(d, "只有统计的主题").dispatch("click");
		await new Promise((r) => setTimeout(r, 20));
		const bt2 = bodyTextOf(d);
		check("没有报告时显示统计并明确提示", /MATH/.test(bt2) && /还没有调研报告/.test(bt2), bt2.slice(0, 200));

		// 什么都没有的主题
		themeRow(d, "什么都没有的主题").dispatch("click");
		await new Promise((r) => setTimeout(r, 20));
		check("什么都没有的主题给出可执行提示",
			/还没有调研报告与统计/.test(bodyTextOf(d)), bodyTextOf(d).slice(0, 220));
	}

	console.log("\n8) 复制 / 导出：能力从已删除的趋势窗口搬过来后仍然可用");
	{
		const { d, w } = mkWin();
		await UI.toggleThemeView(zian, w);   // 打开并渲染
		check("点主题趋势按钮会展开视图", !d.getElementById("zian-theme-view").hasAttribute("hidden"));

		themeRow(d, "在线策略蒸馏").dispatch("click");
		await new Promise((r) => setTimeout(r, 20));
		const cur = UI.currentMarkdown();
		check("能取出当前主题的 markdown（主题名 + 统计 + 报告）",
			!!cur && cur.md.indexOf("# 在线策略蒸馏") === 0
			&& /## 结构化统计/.test(cur.md) && /报告正文在此/.test(cur.md),
			cur ? cur.md.slice(0, 120) : "null");
		clipboard.length = 0;
		UI.copyReport(zian, w);
		eq(clipboard.length, 1, "复制了一次到剪贴板");
		check("剪贴板内容就是那份 markdown", clipboard[0] === cur.md);
		check("状态行说明复制了什么",
			/已复制/.test(d.getElementById("zian-theme-status").getAttribute("value"))
			&& /在线策略蒸馏/.test(d.getElementById("zian-theme-status").getAttribute("value")),
			d.getElementById("zian-theme-status").getAttribute("value"));

		exported = null;
		UI.exportReport(zian, w);
		check("导出的文件落在 profile 目录、文件名带主题名",
			!!exported && exported.path.indexOf("zian-theme-在线策略蒸馏.md") > 0,
			exported ? exported.path : "null");
		check("导出内容与复制内容一致", !!exported && exported.text === cur.md);

		themeRow(d, "什么都没有的主题").dispatch("click");
		await new Promise((r) => setTimeout(r, 20));
		clipboard.length = 0;
		exported = null;
		UI.copyReport(zian, w);
		check("没有内容时不会往剪贴板塞东西", clipboard.length === 0, String(clipboard.length));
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

	console.log("\n7) bootstrap 必须经 ctx 拿 ZIANUI（裸引用会让按钮静默装不上）");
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
