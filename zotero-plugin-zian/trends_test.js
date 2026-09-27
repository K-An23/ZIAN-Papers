/*
 * 趋势窗口（trends.xhtml）渲染的离线测试。
 *
 * 为什么必须测：趋势窗口是 Phase 4 的**展示端**，它要在同一个页面里合并两张表
 *   · theme_analysis —— 调研报告长文（+ 新增的 paper_count 列）
 *   · theme_stats    —— 跨论文聚合统计（zian-theme-stats.py 写入）
 * 并且要处理两种"一边有一边没有"的情况（只有统计没报告 / 只有报告没统计），
 * 以及**老库没有 paper_count 列**的情况。这些都靠代码分支，不跑一遍就是猜。
 *
 * 做法：把 trends.xhtml 里的 <script> 抠出来，在 vm 里配上 DOM 桩与假 Zotero 连接，
 * 然后断言左侧列表与右侧正文的渲染结果。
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
		classList: { _s: new Set(), add(c) { this._s.add(c); }, contains(c) { return this._s.has(c); },
			toggle(c, on) { if (on) { this._s.add(c); } else { this._s.delete(c); } } },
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

function makeDoc(ids) {
	const map = {};
	const doc = {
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
		_dump(node, depth) {
			depth = depth || 0;
			let s = "";
			const pad = "  ".repeat(depth);
			const own = (node.textContent || "").toString().trim();
			if (own) {
				s += pad + own.replace(/\n+/g, " ") + "\n";
			}
			const inner = (node.innerHTML || "").toString();
			if (inner) {
				s += pad + "[innerHTML] " + inner.replace(/\n+/g, " ").slice(0, 400) + "\n";
			}
			for (const c of (node.children || [])) {
				s += this._dump(c, depth + 1);
			}
			return s;
		},
		_allText(node, out) {
			out = out || [];
			if (node.textContent) { out.push(String(node.textContent)); }
			if (node.innerHTML) { out.push(String(node.innerHTML)); }
			for (const c of (node.children || [])) { this._allText(c, out); }
			return out;
		},
	};
	return doc;
}

/* ---------------------------------------------------------------- 假数据库 */

// 由测试用例填充：sql 片段 -> 行数组
let FAKE = {};

function fakeQuery(sql, cols) {
	for (const key of Object.keys(FAKE)) {
		if (sql.indexOf(key) >= 0) {
			return FAKE[key];
		}
	}
	// PRAGMA table_info(...) 的默认返回
	if (/PRAGMA table_info/.test(sql)) {
		return (FAKE.__pragma || []).map((n) => ({ name: n }));
	}
	return [];
}

/* ---------------------------------------------------------------- 载入脚本 */

let doc = makeDoc();
const ctx = {
	console,
	window: { opener: null },
	document: doc,
	Zotero: {
		Prefs: { get: () => "E:\\ZIAN-Papers-system\\backend\\db\\arxiv.db" },
		File: { pathToFile: (p) => ({ path: p }) },
		getMainWindow: () => ({ Zotero: { Prefs: { get: () => null } } }),
	},
	Services: {
		storage: {
			openDatabase: () => ({
				createStatement: (sql) => ({
					_rowIndex: 0,
					executeStep() {
						const rows = fakeQuery(sql);
						if (this._rowIndex >= rows.length) { return false; }
						this.row = rows[this._rowIndex++];
						return true;
					},
					finalize() {},
				}),
				close() {},
			}),
		},
	},
	document_dummy: null,
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__T = ZianTrends;", ctx, { filename: SRC });

const T = ctx.__T;
// 用测试自己的 query 替换（避免不同情况下走到真连接）
T.query = (sql, cols) => fakeQuery(sql, cols);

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
	// 脚本内部用的是闭包里的 document 吗？不是——它每次调 document.getElementById，
	// 所以换掉 ctx.document 就够（见脚本里用的是全局 document）
	return doc;
}

function textOf(id) {
	const d = ctx.document;
	return d._allText(d.getElementById(id)).join(" \n ");
}

/* ---------------------------------------------------------------- 用例 */

console.log("1) 正常情况：调研报告 + 聚合统计都有");
freshDoc();
FAKE = {
	__pragma: ["id", "theme", "analysis_content", "created_at", "updated_at", "paper_count"],
	"FROM theme_analysis": [
		{ theme: "在线策略蒸馏", analysis_content: "## 一、主题概览\n\n这是报告正文。", updated_at: "2026-09-27T18:50:00", paper_count: 14 },
	],
	"FROM theme_stats": [
		{ theme: "在线策略蒸馏", content: "### 实验模型（2 个不同项）\n\n- Qwen2.5-32B — 5 篇", generated_at: "2026-09-27T18:53:00", source_papers: 121 },
	],
	"FROM papers": [
		{ theme: "在线策略蒸馏", n: 98 },
	],
};
T.load(false);
check("左侧列出该主题", /在线策略蒸馏/.test(textOf("side")), textOf("side").slice(0, 120));
check("左侧标注了「统计」", /统计/.test(textOf("side")));
check("状态行给出主题数", /1 个主题/.test(textOf("status")), textOf("status"));
T.show("在线策略蒸馏");
check("标题含论文数", /98 篇论文/.test(textOf("title")), textOf("title"));
check("标题含「报告基于 N 篇做过精读的论文」", /报告基于 14 篇做过精读的论文/.test(textOf("title")), textOf("title"));
check("正文渲染了聚合统计块", /实验模型/.test(textOf("body")) && /Qwen2\.5-32B/.test(textOf("body")));
check("正文渲染了调研报告", /这是报告正文/.test(textOf("body")));
check("统计块有覆盖范围标注", /覆盖 121 篇/.test(textOf("body")), textOf("body").slice(0, 200));

console.log("2) 只有统计、没有调研报告的主题也要出现在列表里");
freshDoc();
FAKE = {
	__pragma: ["id", "theme", "analysis_content", "created_at", "updated_at", "paper_count"],
	"FROM theme_analysis": [],
	"FROM theme_stats": [
		{ theme: "GRPO·理论基础", content: "### 数据集（3 个不同项）\n\n- MATH — 2 篇", generated_at: "2026-09-27T18:53:00", source_papers: 30 },
	],
	"FROM papers": [{ theme: "GRPO·理论基础", n: 19 }],
};
T.load(false);
check("该主题仍出现在列表", /GRPO·理论基础/.test(textOf("side")));
T.show("GRPO·理论基础");
check("能显示统计块", /数据集/.test(textOf("body")) && /MATH/.test(textOf("body")));
check("明确提示没有调研报告", /还没有调研报告/.test(textOf("body")), textOf("body").slice(0, 160));

console.log("3) 老库没有 paper_count 列时不能崩，也不能显示 0");
freshDoc();
FAKE = {
	__pragma: ["id", "theme", "analysis_content", "created_at", "updated_at"],
	"FROM theme_analysis": [
		{ theme: "DPO·理论根基", analysis_content: "## 一、主题概览\n\n老库场景。", updated_at: "" },
	],
	"FROM theme_stats": [],
	"FROM papers": [{ theme: "DPO·理论根基", n: 13 }],
};
T.load(false);
check("老库也能加载", /DPO·理论根基/.test(textOf("side")), textOf("side").slice(0, 120));
T.show("DPO·理论根基");
check("有报告正文", /老库场景/.test(textOf("body")));
check("标题不出现「报告基于 0 篇」这种误导", !/报告基于/.test(textOf("title")), textOf("title"));

console.log("4) 两张表都空时给出明确提示，而不是白屏");
freshDoc();
FAKE = { __pragma: [], "FROM theme_analysis": [], "FROM theme_stats": [], "FROM papers": [] };
T.load(false);
check("状态行说明没有内容", /都没有内容/.test(textOf("status")), textOf("status"));

console.log("");
if (fails.length) {
	console.log("失败 " + fails.length + " 项：" + fails.join("；"));
	process.exit(1);
}
console.log("全部通过（趋势窗口渲染）。");
