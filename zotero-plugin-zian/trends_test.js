/*
 * 趋势窗口（trends.xhtml）渲染的离线测试。
 *
 * 为什么必须测：趋势窗口是"看主题调研报告与结构化统计"的唯一界面，它要处理几种
 * "一半有一半没有"的情况：只有报告没统计 / 只有统计没报告 / 只有论文没有主题行 /
 * 什么都还没有（首次安装）。这些全靠代码分支，不跑一遍就是猜。
 *
 * 数据来源已从"直接只读 arxiv.db 的两张表"改成**插件自有库**
 * （theme_analysis / theme_stats 由「ZIAN：导入主题调研报告」一次性搬进 zian_themes），
 * 所以这里用一个假 store 顶替，断言左侧列表与右侧正文。
 *
 * 用法：node trends_test.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "trends.xhtml");
const html = fs.readFileSync(SRC, "utf8");
const m = html.match(/<!\[CDATA\[([\s\S]*?)\]\]>/);
if (!m) {
	throw new Error("在 trends.xhtml 里找不到 CDATA 脚本块");
}
const src = m[1];

/* ---------------------------------------------------------------- DOM 桩 */

function makeEl(tag) {
	const el = {
		tagName: String(tag).toUpperCase(),
		children: [],
		classList: {
			_s: new Set(),
			add(c) { this._s.add(c); },
			contains(c) { return this._s.has(c); },
			toggle(c, on) { if (on) { this._s.add(c); } else { this._s.delete(c); } },
		},
		style: {},
		textContent: "",
		innerHTML: "",
		firstChild: null,
		_appendChild(c) { this.children.push(c); if (!this.firstChild) { this.firstChild = c; } },
		appendChild(c) { this._appendChild(c); return c; },
		replaceChildren() { this.children = []; this.firstChild = null; },
		addEventListener() {},
		setAttribute() {},
		querySelectorAll() { return []; },
	};
	return el;
}

function makeDoc() {
	const map = {};
	return {
		getElementById(id) {
			if (!map[id]) {
				map[id] = makeEl("div");
			}
			return map[id];
		},
		createElementNS(ns, tag) { return makeEl(tag); },
		createElement(tag) { return makeEl(tag); },
		createTextNode(t) { const e = makeEl("#text"); e.textContent = t; return e; },
		querySelectorAll() { return []; },
		addEventListener() {},
		_allText(node, out) {
			out = out || [];
			if (node.textContent) { out.push(String(node.textContent)); }
			if (node.innerHTML) { out.push(String(node.innerHTML)); }
			for (const c of (node.children || [])) { this._allText(c, out); }
			return out;
		},
	};
}

/* ---------------------------------------------------------------- 假 store */

/** themeRows: [{theme, analysis?, analysisAt?, paperCount?, stats?, statsAt?, source?}] */
/** counts: Map<theme, n> */
let THEMES = [];
let COUNTS = new Map();

const fakeStore = {
	async open() {},
	async themes() { return THEMES.map((t) => Object.assign({ theme: "", analysis: "", stats: "", keywords: "" }, t)); },
	async countByTheme() { return new Map(COUNTS); },
};

/* ---------------------------------------------------------------- 载入脚本 */

let doc = makeDoc();
const ctx = {
	console,
	window: { opener: null, arguments: [{ ZIAN: { store: fakeStore } }] },
	document: doc,
	Zotero: {
		Prefs: { get: () => null },
		File: { pathToFile: (p) => ({ path: p }), putContents: () => {} },
		getMainWindow: () => ({ Zotero: { Prefs: { get: () => null } } }),
	},
	Services: { dirsvc: { get: () => ({ path: "C:\\tmp" }) } },
	Components: { classes: { "@mozilla.org/widget/clipboardhelper;1": { getService: () => ({ copyString() {} }) } },
		interfaces: { nsIClipboardHelper: {}, nsIFile: function () {} } },
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__T = ZianTrends;", ctx, { filename: SRC });

const T = ctx.__T;

const fails = [];
const check = (name, cond, detail) => {
	if (cond) {
		console.log("  ✓ " + name);
	}
	else {
		console.log("  ✗ " + name + (detail ? "  → " + detail : ""));
		fails.push(name);
	}
};

function freshDoc() {
	doc = makeDoc();
	ctx.document = doc;
	return doc;
}

function textOf(id) {
	const d = ctx.document;
	return d._allText(d.getElementById(id)).join(" \n ");
}

/* ---------------------------------------------------------------- 用例 */

(async () => {
	console.log("1) 正常情况：调研报告 + 聚合统计都有");
	freshDoc();
	THEMES = [{
		theme: "在线策略蒸馏",
		analysis: "## 一、主题概览\n\n这是报告正文。",
		analysisAt: "2026-09-27T18:50:00",
		paperCount: 14,
		stats: "### 实验模型（2 个不同项）\n\n- Qwen2.5-32B — 5 篇",
		statsAt: "2026-09-27T18:53:00",
		source: "arxiv.db/theme_analysis",
	}];
	COUNTS = new Map([["在线策略蒸馏", 98]]);
	await T.load(false);
	check("左侧列出该主题", /在线策略蒸馏/.test(textOf("side")), textOf("side").slice(0, 120));
	check("左侧标注了「统计」", /统计/.test(textOf("side")));
	check("状态行给出主题数", /共 1 个主题/.test(textOf("status")), textOf("status"));
	check("状态行说清几个有报告、几个有统计",
		/1 个有调研报告/.test(textOf("status")) && /1 个有结构化统计/.test(textOf("status")),
		textOf("status"));
	T.show("在线策略蒸馏");
	check("标题含论文数", /98 篇论文/.test(textOf("title")), textOf("title"));
	check("标题含「报告基于 N 篇做过精读的论文」",
		/报告基于 14 篇做过精读的论文/.test(textOf("title")), textOf("title"));
	check("正文渲染了聚合统计块", /实验模型/.test(textOf("body")) && /Qwen2\.5-32B/.test(textOf("body")));
	check("正文渲染了调研报告", /这是报告正文/.test(textOf("body")));
	check("正文标出了来源与更新时间", /来源：arxiv\.db\/theme_analysis/.test(textOf("body")),
		textOf("body").slice(0, 200));

	console.log("\n2) 只有统计、没有调研报告的主题");
	freshDoc();
	THEMES = [{
		theme: "GRPO·理论基础",
		stats: "### 数据集（3 个不同项）\n\n- MATH — 2 篇",
		statsAt: "2026-09-27T18:53:00",
	}];
	COUNTS = new Map([["GRPO·理论基础", 19]]);
	await T.load(false);
	check("该主题仍出现在列表", /GRPO·理论基础/.test(textOf("side")));
	T.show("GRPO·理论基础");
	check("能显示统计块", /数据集/.test(textOf("body")) && /MATH/.test(textOf("body")));
	check("明确提示没有调研报告", /还没有调研报告/.test(textOf("body")), textOf("body").slice(0, 160));

	console.log("\n3) 只有调研报告、没有统计的主题");
	freshDoc();
	THEMES = [{
		theme: "DPO·理论根基",
		analysis: "## 一、主题概览\n\n只有报告。",
		paperCount: 0,
	}];
	COUNTS = new Map([["DPO·理论根基", 13]]);
	await T.load(false);
	check("主题在列表里", /DPO·理论根基/.test(textOf("side")), textOf("side").slice(0, 120));
	T.show("DPO·理论根基");
	check("有报告正文", /只有报告/.test(textOf("body")));
	check("标题不出现「报告基于 0 篇」这种误导", !/报告基于/.test(textOf("title")), textOf("title"));
	check("不出现统计块", !/结构化统计/.test(textOf("body")), textOf("body").slice(0, 120));

	console.log("\n4) 只有论文、还没有主题行（首次导入后还没搬报告）");
	freshDoc();
	THEMES = [];
	COUNTS = new Map([["免参考与margin", 7]]);
	await T.load(false);
	check("论文里出现过的主题也会列出来", /免参考与margin/.test(textOf("side")), textOf("side"));
	check("论文数显示正确", /7 篇/.test(textOf("side")), textOf("side"));
	T.show("免参考与margin");
	check("如实说明这个主题还没有报告与统计",
		/没有调研报告，也没有结构化统计/.test(textOf("body")), textOf("body"));

	console.log("\n5) 什么都还没有时给出可执行的提示，而不是白屏");
	freshDoc();
	THEMES = [];
	COUNTS = new Map();
	await T.load(false);
	check("状态行说明要怎么把数据弄进来（指向一次性迁移脚本，而不是已撤掉的菜单项）",
		/zian-store-migrate\.py/.test(textOf("status")) && /打开论文/.test(textOf("status")),
		textOf("status"));
	check("不再引用已经撤掉的菜单项名",
		!/从论文池导入全部条目|导入主题调研报告/.test(textOf("status")), textOf("status"));

	console.log("\n6) 自有库不可用时如实报错");
	freshDoc();
	const realStore = fakeStore;
	ctx.window.arguments[0].ZIAN.store = null;
	await T.load(false);
	check("状态行说自有库不可用", /自有库不可用/.test(textOf("status")), textOf("status"));
	ctx.window.arguments[0].ZIAN.store = realStore;

	console.log("");
	if (fails.length) {
		console.log("失败 " + fails.length + " 项：" + fails.join("；"));
		process.exit(1);
	}
	console.log("全部通过（趋势窗口渲染）。");
})().catch((e) => {
	console.log("测试自身抛错：" + (e && e.stack ? e.stack : e));
	process.exit(2);
});
