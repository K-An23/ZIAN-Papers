/*
 * renderMath 的结构性回归测试（笔记里"公式吞掉后文"的真实事故）。
 *
 * 两起事故（2026-10-04 排查，都在用户库里复现过）：
 *
 * ① FadeMem 那篇（条目 HFTKA75R）：公式里出现 `|\tau_i-\tau_k|<T_{window}`，
 *    LaTeX 被**原样**写进 HTML，浏览器把 `<T_{window}\}$$</pre>` 当成一个标签，
 *    把紧跟的 `</pre>` 一起吃掉 —— 那个 `pre.math` 从此不闭合，**整篇笔记剩下的内容
 *    （第 5–8 节 + 页脚）全落进这一条公式**，Zotero 再把这段 textContent 交给 KaTeX。
 *    全库扫描：41 篇笔记的块级公式吞掉了后文。
 *
 * ② 同一篇里 summary 漏写一个 `$`（`在时刻 $t 表示为五元组`）：行内 `$…$` 的正则
 *    跑在整段 HTML 上、`[\s\S]` 能跨 `</p>` 与 `@@ZIANMATH0@@`，于是匹配出
 *    `<span class="math">$t$ 表示为五元组</p>@@ZIANMATH0@@<p>其中 $c_i</span>`：
 *    公式里是中文、**五元组公式整条丢失**、占位符字面量留在笔记里。
 *
 * 核心不变量（本文件锁死）：**数学节点正文里一个 `<` 都不许有**。
 * 只要这条成立，浏览器就不可能把公式里的字符当成标签，`</pre>` / `</span>` 就不可能被吃掉。
 *
 * 用法：node note_math_test.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");

const prefs = {};
const ctx = {
	console,
	setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
	HTML_NS: "http://www.w3.org/1999/xhtml", CSS: { escape: (s) => s }, Services: {},
	IOUtils: { readUTF8: async () => "{}" }, PathUtils: { join: (...a) => a.join("\\") },
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: { get: (k) => prefs[k], set: () => true },
		debug() {}, warn() {}, logError() {},
		File: { pathToFile: () => ({ exists: () => true, fileSize: 1, path: "x" }), getContentsAsync: async () => "{}" },
		Items: { get: () => null }, Item: class { constructor(t) { this.itemType = t; } },
		Search: class { async search() { return []; } },
		Collections: { get: () => false, getAsync: async () => null, getByLibrary: () => [] },
		DB: { queryAsync: async () => [] },
		ItemPaneManager: {},
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__Z = ZIAN;", ctx, { filename: SRC });
const Z = ctx.__Z;
Z._diag = [];
Z.d = () => {};
Z.flushDiag = () => {};

const fails = [];
const check = (name, cond, detail) => {
	if (cond) { console.log("  ✓ " + name); }
	else { console.log("  ✗ " + name + (detail ? "  → " + detail : "")); fails.push(name); }
};

/* ------------------------------------------------------------------ 工具 */

/** 取出所有数学节点的正文（<pre class="math">…</pre> / <span class="math">…</span>） */
const mathBodies = (html) => {
	const out = [];
	const re = /<(pre|span) class="math">([\s\S]*?)<\/\1>/g;
	let m;
	while ((m = re.exec(html))) { out.push(m[2]); }
	return out;
};

/**
 * 结构体检：数学节点正文里不许出现 `<`。
 *
 * 为什么这条够了：`<` 是唯一能把公式正文变成"标签起始"的字符。只要数学节点正文里没有
 * `<`，浏览器解析时就不可能吃掉 `</pre>` / `</span>`，也就不可能吞掉后文。
 * （`&lt;` / `&gt;` / `&amp;` 是实体，DOM 解析后 textContent 仍是原始字符，KaTeX 拿得到。）
 */
const rawAngleInMath = (html) => mathBodies(html).filter((b) => b.indexOf("<") >= 0);

/** 标签配对（开=闭），用于抓 `</p></p>` / `<p><p>` 这类错位 */
const tagCount = (html, tag) => [
	(html.match(new RegExp("<" + tag + "[ >]", "g")) || []).length,
	(html.match(new RegExp("</" + tag + ">", "g")) || []).length,
];
const balanced = (html, tags) => {
	for (const t of tags) {
		const [o, c] = tagCount(html, t);
		if (o !== c) { return t + " 开=" + o + " 闭=" + c; }
	}
	return "";
};

/* ------------------------------------------------- 1) 真实事故①：<T_{window} */

console.log("1) 公式里出现 `<T_{window}`（真实事故①）——后文不得被吞进公式");
const md1 = [
	"**自适应记忆融合**。融合候选由时间—语义聚类给出：",
	"",
	"$$C_k = \\{m_i: sim(c_i,c_k)>\\theta_{fusion} \\ \\wedge\\ |\\tau_i-\\tau_k|<T_{window}\\}$$",
	"",
	"融合后继承聚合属性并裁剪到 $[0,1]$。",
	"",
	"## 5. 实验数据集与预处理",
	"",
	"这一节必须还在正文里。",
].join("\n");
const h1 = Z.renderMath(Z.mdToHTML(md1, 20000));
check("数学节点正文里没有裸 `<`", rawAngleInMath(h1).length === 0,
	JSON.stringify(rawAngleInMath(h1)));
check("LaTeX 里的 `<` 被转义成 &lt;", /&lt;T_\{window\}/.test(h1), h1.slice(0, 300));
check("块级公式仍是 pre.math", /<pre class="math">\$\$C_k[\s\S]*?<\/pre>/.test(h1), h1.slice(0, 300));
check("公式后面那一段正文仍在 <p> 里（没被吞进 pre）",
	/<\/pre><p>融合后继承聚合属性[\s\S]*?<\/p>/.test(h1), h1.slice(0, 420));
check("第 5 节标题没被吞进公式",
	!/<pre class="math">(?:(?!<\/pre>)[\s\S])*<h3>5\./.test(h1), h1.slice(-260));
check("pre / p / span 标签配对", balanced(h1, ["pre", "p", "span"]) === "",
	balanced(h1, ["pre", "p", "span"]));
check("没有错位段落 </p></p> 或 <p><p>", !/<\/p><\/p>|<p><p>/.test(h1), h1);

/* ------------------------------------- 2) 真实事故②：漏写一个 $ 不再跨块匹配 */

console.log("\n2) summary 漏写一个 `$`（真实事故②）——不许跨块匹配、不许丢公式");
const md2 = [
	"**记忆表示**。每条记忆 $m_i$ 在时刻 $t 表示为五元组",
	"",
	"$$m_i(t) = (c_i, s_i, v_i(t), \\tau_i, f_i)$$",
	"",
	"其中 $c_i$ 为内容嵌入，$f_i$ 为访问频率。",
].join("\n");
const h2 = Z.renderMath(Z.mdToHTML(md2, 20000));
check("输出里没有占位符字面量 @@ZIAN…@@", !/@@ZIAN/.test(h2), h2);
check("五元组公式没丢（仍是 pre.math）",
	/<pre class="math">\$\$m_i\(t\) = \(c_i, s_i, v_i\(t\), \\tau_i, f_i\)\$\$<\/pre>/.test(h2), h2);
check("行内公式里没有中文散文",
	mathBodies(h2).every((b) => !/为内容嵌入|表示为五元组/.test(b)), JSON.stringify(mathBodies(h2)));
check("行内公式里没有段落标签",
	mathBodies(h2).every((b) => !/<\/?p>/.test(b)), JSON.stringify(mathBodies(h2)));
check("`$c_i$` 仍是独立行内公式", /<span class="math">\$c_i\$<\/span>/.test(h2), h2);
check("漏写的那个 `$` 只当普通字符留下（不吞内容）",
	/在时刻 \$t 表示为五元组/.test(h2), h2);
check("数学节点正文里没有裸 `<`", rawAngleInMath(h2).length === 0, JSON.stringify(rawAngleInMath(h2)));

/* ------------------------------------------- 3) 写在段落中间的块级公式仍要摘出来 */

console.log("\n3) 段落中间的 $$…$$ 要被摘成独立块，且不产生错位段落");
const md3 = "其代价不超过 $$x^2 + y^2$$ 的下界。";
const h3 = Z.renderMath(Z.mdToHTML(md3, 20000));
check("公式被摘出 <p>",
	/<p>其代价不超过 <\/p><pre class="math">\$\$x\^2 \+ y\^2\$\$<\/pre><p> 的下界。<\/p>/.test(h3), h3);
check("左右两段文字都没丢", /其代价不超过/.test(h3) && /的下界。/.test(h3), h3);
check("没有错位段落", !/<\/p><\/p>|<p><p>/.test(h3), h3);
check("pre / p 标签配对", balanced(h3, ["pre", "p"]) === "", balanced(h3, ["pre", "p"]));

/* --------------------------------------------------------- 4) 常规公式回归 */

console.log("\n4) 回归：常规行内/块级公式仍生成 KaTeX 节点");
const md4 = [
	"判据是 $\\alpha > \\beta$ 与 $x < y$。",
	"",
	"$$\\frac{a}{b} \\geq \\sqrt{c} \\quad \\text{当 } x < y$$",
].join("\n");
const h4 = Z.renderMath(Z.mdToHTML(md4, 20000));
check("行内公式仍是 span.math", /<span class="math">\$\\alpha &gt; \\beta\$<\/span>/.test(h4), h4);
check("块级公式仍是 pre.math", /<pre class="math">\$\$\\frac\{a\}\{b\}[\s\S]*?<\/pre>/.test(h4), h4);
check("数学节点正文里没有裸 `<`", rawAngleInMath(h4).length === 0, JSON.stringify(rawAngleInMath(h4)));
check("`x < y` 的两处都被转义", (h4.match(/x &lt; y/g) || []).length === 2, h4);
check("实体还原回原文等于原始 LaTeX（模拟 Zotero 的 e.textContent）",
	Z.unescapeHTML(mathBodies(h4)[0]) === "$\\alpha > \\beta$", Z.unescapeHTML(mathBodies(h4)[0]));

/* ------------------------------------------- 5) 回退模式 mathMode=text 也要干净 */

console.log("\n5) mathMode=text（回退模式）不得双重转义、不得留裸 <");
// 注意用**含 LaTeX 特征**的公式：`x < y` 单独的 isMathLike 判为 false（只是普通文本），
// 走不到公式分支 —— 那是既有设计，不是本次的问题。
const md5 = "分数 $\\frac{a}{b}$ 与判据 $x^2 < y$ 成立。";
prefs["extensions.zian.mathMode"] = "text";
const h5 = Z.renderMath(Z.mdToHTML(md5, 20000));
delete prefs["extensions.zian.mathMode"];
const h5native = Z.renderMath(Z.mdToHTML(md5, 20000));
check("text 模式没有双重转义（&amp;lt; / &amp;frasl;）", !/&amp;(lt|gt|amp|frasl);/.test(h5), h5);
check("text 模式里 `$x^2 < y$` 的 `<` 转义成 &lt;（且上下标是真的标签）",
	/x<sup>2<\/sup> &lt; y/.test(h5), h5);
check("text 模式不产生 math 节点（回退模式的契约）", !/class="math"/.test(h5), h5);
check("text 模式的分数仍是上下标形式", /<sup>a<\/sup>&frasl;<sub>b<\/sub>/.test(h5), h5);
check("native 模式仍生成 math 节点", /<span class="math">\$x\^2 &lt; y\$<\/span>/.test(h5native), h5native);
check("native 模式的公式正文没有裸 `<`", rawAngleInMath(h5native).length === 0,
	JSON.stringify(rawAngleInMath(h5native)));

/* 公式节点的定界符内侧内容（`$…$` / `$$…$$` 已由 Zotero 的 parseDOM 剥掉） */
const innerTex = (body) => String(body).replace(/^\$+/, "").replace(/\$+$/, "");

/* --------------------------- 7) 真实事故③：单字母公式 `$b$` 吞掉后文（KaTeX parse error） */

console.log("7) 单字母公式 `$b$` 不得把后面的散文与公式一起吞掉（真实事故③）");
// 全库审计：8015 个公式节点里 123 个 KaTeX 解析失败，其中 121 个就是这个签名
// （`$b$ 为块数）；Semantic Search $O(\\log n + k)$` 被咬进同一个公式节点，
// KaTeX 报 `Can't use function '$' in math mode`）。
const md7 = "树宽 $b$ 为块数）；Semantic Search $O(\\log n + k)$ 与查询复杂度相关。";
const h7 = Z.renderMath(Z.mdToHTML(md7, 20000));
check("`$b$` 单独成公式", /<span class="math">\$b\$<\/span>/.test(h7), h7);
check("`$O(\\log n + k)$` 单独成公式",
	/<span class="math">\$O\(\\log n \+ k\)\$<\/span>/.test(h7), h7);
check("公式正文里没有多余的 `$`（KaTeX 会报 Can't use function \"$\"）",
	mathBodies(h7).every((b) => innerTex(b).indexOf("$") < 0), JSON.stringify(mathBodies(h7)));
check("中文散文没被吃进公式",
	mathBodies(h7).every((b) => !/为块数|相关|Semantic/.test(b)), JSON.stringify(mathBodies(h7)));
check("散文仍在正文里", /为块数）；Semantic Search/.test(h7), h7);
check("数学节点正文里没有裸 `<`", rawAngleInMath(h7).length === 0, JSON.stringify(rawAngleInMath(h7)));

/* --------------------------- 8) 模型写坏的 LaTeX 不做成节点（避免红色 parse error） */

console.log("\n8) 模型写坏的 LaTeX 退化成文本，不做成 KaTeX 节点");
const md8 = "梯度满足 $\\partial L/\\partial K_{ie}}=-2C[w_S]_i$ 这一式。";
const h8 = Z.renderMath(Z.mdToHTML(md8, 20000));
check("花括号多一个 `}` → 不产生 math 节点", !/class="math"/.test(h8), h8);
check("坏公式的正文仍保留（不丢内容）", /\\partial L\/\\partial K_\{ie\}\}=/.test(h8), h8);

const md8b = "残句 $a \\ 到这里结束。";
const h8b = Z.renderMath(Z.mdToHTML(md8b, 20000));
check("行尾孤立反斜杠 → 不产生 math 节点", !/class="math"/.test(h8b), h8b);

const md8c = "合法公式不受影响：$\\frac{a}{b}$ 与 $\\begin{cases}x&1\\end{cases}$";
const h8c = Z.renderMath(Z.mdToHTML(md8c, 20000));
check("合法公式仍做成节点（守卫不误伤）",
	(h8c.match(/<span class="math">/g) || []).length === 2, h8c);

/* --------------------------------------------- 9) 金额之类不该被误判成公式 */

console.log("\n9) 金额不误伤（`$5` … `$` 不成对/以空格收尾时不产生公式）");
const md9 = "成本 $5 到 $10 之间，收益另计。";
const h9 = Z.renderMath(Z.mdToHTML(md9, 20000));
check("不产生 math 节点", !/class="math"/.test(h9), h9);
check("原文完整保留", /成本 \$5 到 \$10 之间/.test(h9), h9);

/* --------------------------------------------- 10) 端到端：buildNoteHTML 也要干净 */

console.log("\n10) 端到端：buildNoteHTML 产出的整篇笔记里，公式正文同样不许有裸 `<`");
const stubItem = {
	id: 1, libraryID: 1, dateModified: "",
	getField: (f) => (f === "archiveID" ? "arXiv:2601.18642" : (f === "title" ? "T" : "")),
	getNotes: () => [], getCollections: () => [],
};
const data = {
	found: { via: "自有库", paper: { id: "2601.18642", title: "FadeMem", year: 2026,
		summary: md1, authors: '["Lei Wei"]', theme: "智能体记忆" } },
	folders: [], external: null,
};
const note = Z.buildNoteHTML(stubItem, data, []);
check("buildNoteHTML 有产出", typeof note === "string" && note.length > 200,
	typeof note);
check("整篇笔记里公式正文没有裸 `<`", rawAngleInMath(note).length === 0,
	JSON.stringify(rawAngleInMath(note).slice(0, 2)));
check("整篇笔记里公式正文没有多余的 `$`",
	(Array.from(note.matchAll(/<(?:span|pre) class="math">([\s\S]*?)<\/(?:span|pre)>/g)))
		.every((m) => innerTex(m[1]).indexOf("$") < 0), note.slice(0, 200));
check("整篇笔记里没有占位符字面量", !/@@ZIAN/.test(note));
check("整篇笔记没有错位段落", !/<\/p><\/p>|<p><p>/.test(note));
check("整篇笔记 pre / p / span / li 配对", balanced(note, ["pre", "p", "span", "li"]) === "",
	balanced(note, ["pre", "p", "span", "li"]));

console.log("");
if (fails.length) {
	console.log("失败 " + fails.length + " 项：" + fails.join("；"));
	process.exit(1);
}
console.log("全部通过（renderMath 结构回归）。");
