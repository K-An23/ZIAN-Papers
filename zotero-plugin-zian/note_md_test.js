/*
 * mdToHTML 的嵌套列表修复测试。
 *
 * 触发这个修复的真实 bug（用户报的）：
 *   笔记里出现"一堆 -"，层级全丢。根因是 mdToHTML 每行 raw.trim()，
 *   缩进被吃掉后所有子项都变成同级 <li>；而编号子列表（1. 2. 3.）连匹配都没有，
 *   直接降级成段落。
 *
 * 原始 markdown（ZIAN 库里真实存在，论文 2502.15097）：
 *   - **核心问题**：需要 comprehensive benchmarks 来评估 unlearning 算法。论文定义应满足：
 *     1. 有效移除待 unlearn 信息；
 *     2. 计算量与待遗忘数据规模相称；
 *   还有这种（嵌套在列表项里的子项）：
 *   - **GPT-J (6B)**：
 *     - Checkpoint：`EleutherAI/gpt-j-6B`
 *     - 精度：fp32
 *
 * 用法：node note_md_test.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");

const ctx = {
	console,
	setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
	HTML_NS: "http://www.w3.org/1999/xhtml", CSS: { escape: (s) => s }, Services: {},
	IOUtils: { readUTF8: async () => "{}" }, PathUtils: { join: (...a) => a.join("\\") },
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: { get: () => undefined, set: () => true },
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

/* ---- 用例 1：编号子列表（真实内容，论文 2502.15097） ---- */
console.log("1) 列表项下面跟编号子列表 → 必须嵌成 <ol>，不能降级成段落");
const md1 = [
	"- **核心问题**：需要 comprehensive benchmarks 来评估 unlearning 算法。论文定义有效算法应满足：",
	"  1. 有效移除待 unlearn 信息；",
	"  2. 计算量与待遗忘数据规模相称；",
	"  3. 不损害模型通用能力。",
	"- **验证场景**：TOFU、MUSE 等基准。",
].join("\n");
const h1 = Z.mdToHTML(md1);
check("有嵌套 <ol>", /<ol>/.test(h1), h1.slice(0, 220));
check("编号项在 <ol> 里", /<ol>\s*<li>有效移除/.test(h1), h1.slice(0, 260));
check("编号项不再是裸段落", !/<p>1\. 有效移除/.test(h1), h1.slice(0, 260));
check("父项与子列表在同一个 <li> 里（层级正确）",
	/<li>.*核心问题[\s\S]*<ol>[\s\S]*<\/ol>\s*<\/li>/.test(h1), h1.slice(0, 400));

/* ---- 用例 2：嵌套的 - 子项（用户举的例子） ---- */
console.log("\n2) 列表项下面跟缩进的 - 子项 → 必须嵌成内层 <ul>");
const md2 = [
	"- **GPT-J (6B)**：",
	"  - Checkpoint：`EleutherAI/gpt-j-6B`",
	"  - 精度：fp32",
	"- **LLaMA (7B)**：",
	"  - 精度：fp16",
].join("\n");
const h2 = Z.mdToHTML(md2);
check("出现外层 + 两个内层共 3 个 <ul>",
	(h2.match(/<ul>/g) || []).length === 3, (h2.match(/<ul>/g) || []).length + " 个: " + h2);
check("子项嵌在父项的 <li> 里（层级正确）",
	/<li><strong>GPT-J \(6B\)<\/strong>：<ul><li>Checkpoint[\s\S]*?<\/ul><\/li>/.test(h2), h2);
check("两个父项各带一个子列表",
	/<ul><li><strong>GPT-J[\s\S]*?<\/ul><\/li><li><strong>LLaMA[\s\S]*?<\/ul><\/li><\/ul>$/.test(h2), h2);
check("子项里的反引号被转成行内代码",
	/<code>EleutherAI\/gpt-j-6B<\/code>/.test(h2), h2);
check("标签配对平衡（开=闭）", (function () {
	for (const t of ["ul", "ol", "li", "p", "h3", "strong", "em", "code"]) {
		const open = (h2.match(new RegExp("<" + t + "[ >]", "g")) || []).length;
		const close = (h2.match(new RegExp("</" + t + ">", "g")) || []).length;
		if (open !== close) { return false; }
	}
	return true;
})(), h2);

/* ---- 用例 3：列表项内的续行要并入同一个 <li>，不能拆成多个 ---- */
console.log("\n3) 列表项内的续行（无缩进/缩进）要并入同一个 <li>");
const md3 = [
	"- **方法**：分两步。",
	"  第一步先做 A；",
	"  第二步再做 B。",
].join("\n");
const h3 = Z.mdToHTML(md3);
check("只有 1 个 <li>（续行被合并）", (h3.match(/<li>/g) || []).length === 1, h3);
check("续行内容也在里面", /第一步先做 A/.test(h3) && /第二步再做 B/.test(h3), h3);

/* ---- 用例 4：回归——原有能力不能被破坏 ---- */
console.log("\n4) 回归：标题 / 加粗 / 斜体 / 公式 / 转义");
const md4 = [
	"## 8. 评估指标与关键发现",
	"",
	"- 指标 **Acc@1** 与 *ROUGE-L*。",
	"",
	"公式 $\\alpha > \\beta$ 与 <script>alert(1)</script>",
].join("\n");
const h4 = Z.mdToHTML(md4);
check("## 变成标题", /<h3>/.test(h4), h4);
check("** 变 <strong>", /<strong>Acc@1<\/strong>/.test(h4), h4);
check("* 变 <em>", /<em>ROUGE-L<\/em>/.test(h4), h4);
check("脚本标签被转义（无注入）", !/<script>/.test(h4) && /&lt;script&gt;/.test(h4), h4);
check("一层 ul 里只有该层的项", (h4.match(/<ul>/g) || []).length === 1, h4);

/* ---- 用例 5：真机笔记里发现的另一处——列表首行不带 - 的"引言句" ---- */
console.log("\n5) 摘要式的裸段落仍应是 <p>（不要被误当成列表）");
const md5 = "以下审阅笔记严格依据论文原文信息整理，未引入原文未提及的观点或推断。";
const h5 = Z.mdToHTML(md5);
check("裸段落 → <p>", /^<p>/.test(h5.trim()), h5);

/* ---- 用例 6：多行块级公式不能被拆成多个 <p> ---- */
// 这是读预览文件时发现的真 bug：ZIAN 的总结里大量用
//     \[
//     A_{...}=\frac{...}{...},
//     \]
// 这种跨行公式，而旧实现只认"整行就是 $$ 或 \["，
// 于是公式被逐行拆成 <p>\[</p><p>A=</p><p>\frac…</p><p>\]</p>，彻底报废。
console.log("\n6) 多行块级公式必须整体成块");
const md6 = [
	"论文的 whitened advantage 为：",
	"",
	"\\[",
	"A_{\\pi_{\\mathrm{old}}}(q,o)=",
	"\\frac{r(q,o)-p(q)}{\\sqrt{p(q)(1-p(q))}},",
	"\\]",
	"",
	"等价于上面的形式。",
].join("\n");
const h6 = Z.mdToHTML(md6);
check("\\[ 没有被单独包成 <p>", !/<p>\\\[<\/p>/.test(h6), h6.slice(0, 260));
check("\\frac 那行没有被单独包成 <p>", !/<p>[^<]*\\frac/.test(h6), h6.slice(0, 260));
check("公式内容仍在输出里（没被吞掉）", /frac/.test(h6) && /mathrm\{old\}/.test(h6), h6.slice(0, 260));
check("公式收尾符也在", /\\\]/.test(h6), h6.slice(-120));
check("前后文字各自成段",
	/<p>论文的 whitened advantage 为：<\/p>/.test(h6) && /<p>等价于上面的形式。<\/p>/.test(h6),
	h6);
check("公式块数 = 1（没被拆成多块）", (h6.match(/\\\[/g) || []).length === 1, h6);

console.log("");
if (fails.length) {
	console.log("失败 " + fails.length + " 项：" + fails.join("；"));
	process.exit(1);
}
console.log("全部通过（mdToHTML 嵌套列表）。");
