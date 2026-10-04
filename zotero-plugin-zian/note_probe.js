/*
 * 验证笔记生成里的两个问题（调研报告指出的）：
 *   1) 是否缺少 div[data-schema-version] 容器（缺了未来 Zotero 会把笔记当只读打开）
 *   2) 公式里的 `<` 是否被转义 —— **不转义会破坏笔记结构**：
 *      `|\tau_i-\tau_k|<T_{window}` 里的 `<T` 会被浏览器当成标签起始，把紧跟的
 *      `</pre>` 一起吃成伪元素，那个 pre.math 从此不闭合，整篇笔记剩下的内容
 *      全落进这一条公式（实测 41 篇中招）。
 *
 * ⚠️ 2026-10-04 更正：本文件原来断言的是**反过来**的（"公式内不许有 HTML 实体，
 * 否则 KaTeX 静默失败"）。那个前提没有在 Zotero 里实测过，且与 Zotero 的实现相悖：
 * 笔记编辑器的 math 节点用 `parseDOM.getContent = e.textContent` 取公式，DOM 会把
 * 实体解码回原始字符再交给 KaTeX —— 所以**必须转义**，KaTeX 照样拿到 `<` / `>`。
 *
 * 用法：node note_probe.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");

const ctx = {
	console, Map, Set, Date, JSON, RegExp, Math, Object, Array, String, Number, Boolean,
	Error, Promise, isNaN, parseInt, parseFloat, setTimeout, clearTimeout,
	Components: { interfaces: { nsIFile: {} } },
	Ci: { nsIFile: {} },
	IOUtils: {},
	CSS: { escape: (s) => String(s) },
	Services: { dirsvc: { get: () => ({ path: "C:\\x" }) }, storage: {}, prompt: {} },
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: { get: () => undefined, set: () => true },
		debug: () => {}, warn: () => {}, logError: () => {},
		File: { pathToFile: () => ({ exists: () => false }), putContents: () => true },
		Item: class { constructor(t) { this.itemType = t; this.fields = {}; }
			setField(k, v) { this.fields[k] = v; }
			getField(k) { return this.fields[k] || ""; }
			setNote(h) { this.note = h; }
			getNote() { return this.note || ""; } },
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__Z = ZIAN;", ctx, { filename: SRC });
const Z = ctx.__Z;
Z._diag = [];
Z.d = () => {};
Z.flushDiag = () => {};

const finding = [];
const note = (s) => finding.push(s);

// 构造一段"含被转义字符"的 LaTeX —— 这是真实会出现的：
//   \alpha > \beta（大于号）、a & b、x < y、以及 \text{a > b}
const summary = [
	"## 方法",
	"本文提出用 $\\alpha > \\beta$ 作为判据。",
	"",
	"$$\\frac{a}{b} > \\sqrt{c} \\quad \\text{当 } x < y$$",
	"",
	"- 对比：$P(A) \\& P(B)$",   // 注意 &
].join("\n");

const mathModes = ["native", "text"];
for (const mode of mathModes) {
	Z.pref = (k, d) => (k === "mathMode" ? mode : d);
	const html = Z.renderMath(Z.mdToHTML(summary, 50000));

	console.log("────────────────────────────────────────");
	console.log("mathMode =", mode);
	console.log("────────────────────────────────────────");
	console.log("生成 HTML（公式相关片段）：");
	for (const m of html.matchAll(/<(span|pre) class="math">([\s\S]*?)<\/\1>/g)) {
		console.log("   <" + m[1] + ' class="math">' + m[2] + "</" + m[1] + ">");
	}
	// 检查①：公式正文里**不许出现裸 `<`**（浏览器会把它当标签起始，吃掉 `</pre>`，
	//         那个公式块从此不闭合 → 后文全被吞进公式）。
	// 检查②：给 KaTeX 的原文必须能通过实体还原（模拟 Zotero 的 e.textContent）拿回来。
	const mathParts = Array.from(html.matchAll(/<(span|pre) class="math">([\s\S]*?)<\/\1>/g)).map((m) => m[2]);
	const rawAngle = mathParts.filter((p) => p.indexOf("<") >= 0);
	if (rawAngle.length) {
		note("mathMode=" + mode + "：公式正文里有裸 `<`（浏览器会当标签，笔记结构会被破坏）："
			+ JSON.stringify(rawAngle));
	}
	for (const p of mathParts) {
		const back = Z.unescapeHTML(p).replace(/^\$+|\$+$/g, "");
		if (back.indexOf("\\") < 0 && back.indexOf("^") < 0 && back.indexOf("_") < 0
			&& !/[<>&]/.test(back)) {
			note("mathMode=" + mode + "：实体还原后拿不到原始 LaTeX：" + JSON.stringify(p));
		}
	}
	if (!mathParts.length && mode === "native") {
		note("mathMode=native：没有生成任何 math 节点（公式可能被当成普通文本）");
	}
	// text 模式**本来就不生成** math 节点——它是刻意的回退（只转 Unicode 符号与上下标），
	// 所以这里只断言"没有双重转义"，不断言节点存在。
	if (mode === "text") {
		const supCount = (html.match(/<sup>|<sub>/g) || []).length;
		console.log("   text 模式生成的上下标节点数:", supCount);
		if (/&amp;(sup|sub)&amp;/.test(html)) {
			note("mathMode=text：出现双重转义标签（&amp;sup&amp;）");
		}
		if (/&amp;(lt|gt|amp|frasl);/.test(html)) {
			note("mathMode=text：出现双重转义（&amp;lt; / &amp;gt; / &amp;frasl;）");
		}
	}

	// 检查大括号/反斜杠是否完好（实体转义之外的另一类破坏）
	const joined = mathParts.join(" ");
	if (joined && joined.indexOf("\\frac") < 0 && summary.indexOf("\\frac") >= 0) {
		note("mathMode=" + mode + "：\\frac 丢失（公式被破坏）");
	}
	console.log("");
}

// 检查笔记级容器
console.log("────────────────────────────────────────");
console.log("检查整个笔记 HTML 的容器与结构");
console.log("────────────────────────────────────────");
const data = { found: { via: "测试", paper: { id: "2501.12948", title: "T", year: 2025,
	summary: summary, authors: '["A B"]', theme: "X·Y" } }, folders: [], external: null };
// 桩件要让 findPaper 认得出来（它按 archiveID 等字段找），否则论文为空 → buildNoteHTML 返回 null
const noteItemStub = {
	id: 1, libraryID: 1,
	getField: (f) => (f === "archiveID" ? "arXiv:2501.12948" : (f === "title" ? "T" : "")),
	getNotes: () => [],
	getCollections: () => [],
	dateModified: "",
};
console.log("--- 入参自检 ---");
console.log("   data.found.paper.id      =", data.found && data.found.paper && data.found.paper.id);
console.log("   data.found.paper.summary 长度 =", (data.found.paper.summary || "").length);
console.log("   pref(noteMaxChars)       =", Z.pref("noteMaxChars", 20000));
console.log("   pref(mathMode)           =", Z.pref("mathMode", "native"));
const html2 = Z.buildNoteHTML(noteItemStub, data, []);
// 笔记级检查固定用 native 模式（text 模式走的是另一条路径，单独在上面断言）
Z.pref = (k, d) => (k === "mathMode" ? "native" : d);
const html3 = Z.buildNoteHTML(noteItemStub, data, []);
console.log("--- buildNoteHTML 返回类型:", typeof html2, " 长度:", html2 ? html2.length : "n/a");
console.log("--- 笔记原文（前 700 字符）---");
console.log(html2.slice(0, 700));
console.log("--- 直接测 renderMath(mdToHTML(summary)) ---");
Z.pref = (k, d) => (k === "mathMode" ? "native" : (k === "noteMaxChars" ? 20000 : d));
try {
	const only = Z.renderMath(Z.mdToHTML(summary, 20000));
	console.log("   单独渲染长度:", only.length, " 含 math 节点:", /class="math"/.test(only));
}
catch (e) {
	console.log("   ✗ 抛异常:", e.message);
}
console.log("--- buildNoteHTML 返回（native 模式，长度 " + (html3 ? html3.length : "null") + "）---");
console.log(html3.slice(0, 760));
const checks = [
	["含 div[data-schema-version]", /data-schema-version/.test(html3)],
	["含 class=\"math\" 节点", /class="math"/.test(html3)],
	["含 <!-- zian-note-v --> 标记", /zian-note-v/.test(html3)],
	// 2026-10-04 反转：公式正文里**必须没有裸 `<`**（有就会被浏览器当标签 → 吞掉后文）
	["公式正文里没有裸 `<`",
		!Array.from(html3.matchAll(/<(span|pre) class="math">([\s\S]*?)<\/\1>/g))
			.some((m) => m[2].indexOf("<") >= 0)],
	["公式里的 `<` 已被转义成 &lt;", /&lt;/.test(html3)],
	["markdown 结构标签未被转义（无 &lt;h", !/&lt;h\d/.test(html3)],
	["没有占位符字面量 @@ZIAN…@@ 泄漏", !/@@ZIAN/.test(html3)],
	["没有错位段落 </p></p> / <p><p>", !/<\/p><\/p>|<p><p>/.test(html3)],
];
for (const [label, ok] of checks) {
	console.log("   " + (ok ? "✓" : "✗") + " " + label);
	if (!ok) {
		note("笔记缺少：" + label);
	}
}
const mathInNote = Array.from(html3.matchAll(/<(span|pre) class="math">([\s\S]*?)<\/\1>/g)).map((m) => m[2]);
console.log("   笔记里的公式片段:", JSON.stringify(mathInNote.slice(0, 4)));
const badInNote = mathInNote.filter((p) => p.indexOf("<") >= 0);
if (badInNote.length) {
	note("笔记里的公式正文含裸 `<`（会破坏 HTML 结构）：" + JSON.stringify(badInNote));
}

console.log("");
console.log("══════════════════ 结论 ══════════════════");
if (finding.length) {
	for (const f of finding) {
		console.log("  ⚠ " + f);
	}
	process.exit(1);
}
console.log("未发现问题");
