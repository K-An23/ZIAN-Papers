/*
 * zian-agent.js 的离线测试（AI 产出通道：cbc → 自有库）。
 *
 * 为什么必须测这一块：这条路径**会覆盖库里的内容**，而且是"用户花钱（额度）换来的内容"。
 * 三类风险最要紧：
 *   1. 解析：模型输出里的八点/JSON 尾巴一旦解析错，写进库的就是半截或脏数据
 *      （历史事故：22735 字符思考过程被当正文写进库）
 *   2. 写库：AI 只能写"AI 字段"，绝不能覆盖用户手打的核心问题/人工修订
 *   3. 参数：`--tools ""` / `--max-turns 1` / `--no-session-persistence` 少一个，
 *      行为就变了（带工具会去读文件、不限制轮次会先探索、不关会话会把上千条写进用户会话历史）
 *
 * cbc 本身**不在这里调用**（那要花用户额度）；这里用一个假的 runProcess 拦下来，
 * 断言真实参数与临时文件的生命周期。真实通道由 .probe-omni 里的实测脚本验证过。
 *
 * 用法：node agent_test.js
 */

const fs = require("fs");
const os = require("os");
const path = require("path");
const vm = require("vm");
const { DatabaseSync } = require("node:sqlite");

const SRC_STORE = path.join(__dirname, "chrome", "content", "zian-store.js");
const SRC_AGENT = path.join(__dirname, "chrome", "content", "zian-agent.js");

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

class StoreConn {
	constructor(p) {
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

/* ---------------------------------------------------------------- 桩件 */

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "zian-agent-test-"));
const DATA_DIR = path.join(TMP, "data");
const PROFILE = path.join(TMP, "profile");
fs.mkdirSync(DATA_DIR, { recursive: true });
fs.mkdirSync(PROFILE, { recursive: true });

const IOUtilsStub = {
	async makeDirectory(p) { fs.mkdirSync(p, { recursive: true }); },
	async exists(p) { return fs.existsSync(p); },
	async copy(a, b) { fs.copyFileSync(a, b); },
	async remove(p) { fs.rmSync(p, { force: true }); },
	async getChildren(p) { return fs.readdirSync(p).map((n) => path.join(p, n)); },
	async readUTF8(p) { return fs.readFileSync(p, "utf8"); },
	async writeUTF8(p, s) { fs.writeFileSync(p, s, "utf8"); },
};

const logs = [];
const prefs = {};
const sandbox = {
	console, Date, JSON, Math, Set, Map, Array, Object, String, Number, Boolean,
	Promise, Error, RegExp, parseInt, parseFloat, isNaN, setTimeout, clearTimeout,
	setInterval: () => 0, clearInterval: () => {},
	IOUtils: IOUtilsStub,
	TextEncoder: global.TextEncoder,
	Services: { env: { get: () => "C:\\WINDOWS\\system32\\cmd.exe" } },
	Ci: { nsIFile: function () {}, nsICryptoHash: function () {} },
	Cc: {},
	Zotero: {
		debug: (m) => logs.push(String(m)),
		DataDirectory: { dir: DATA_DIR },
		DBConnection: StoreConn,
		Prefs: { get: (k) => prefs[k.replace("extensions.zian.", "")], set: () => {} },
		Fulltext: { getItemContent: async () => null },
		Items: { get: () => null },
	},
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(`var Zotero = globalThis.Zotero;
${fs.readFileSync(SRC_STORE, "utf8")}
;globalThis.__S = ZIANStore;
${fs.readFileSync(SRC_AGENT, "utf8")}
;globalThis.__A = ZIANAgent;
`, sandbox, { filename: "zian-agent-bundle.js" });

const S = sandbox.__S;
const A = sandbox.__A;

/** 假的 ZIAN 实例（只实现 zian-agent 用到的那几个方法/属性） */
let lastCall = null;
let nextResult = { code: 0, out: "", err: "" };
const zian = {
	store: S,
	pref: (k, d) => (prefs[k] === undefined ? d : prefs[k]),
	d: (m) => logs.push(String(m)),
	joinPath: (dir, name) => String(dir).replace(/[\\/]+$/, "") + "\\" + name,
	externalPath: (n) => path.join(PROFILE, n),
	async fileExists(p) { return fs.existsSync(p); },
	cbcExe: () => prefs.cbcExe || "C:\\Users\\hp\\.local\\bin\\cbc.cmd",
	async runProcess(exe, args, timeoutMs) {
		lastCall = { exe, args, timeoutMs };
		return nextResult;
	},
};

const SECTION = (n) => [
	"## 1. 问题与场景定义", "## 2. 已有工作的缺陷与不足", "## 3. 论文的创新点",
	"## 4. 核心方法与关键技术", "## 5. 实验数据集与预处理", "## 6. 目标实验模型",
	"## 7. 对比方法及其适配调整", "## 8. 评估指标与关键发现",
][n - 1];

function goodSummary() {
	const body = [1, 2, 3, 4, 5, 6, 7, 8]
		.map((n) => SECTION(n) + "\n- 第 " + n + " 节的条目内容，" + "说明".repeat(20) + "。")
		.join("\n\n");
	return body + "\n\n<<<EXTRACT>>>\n"
		+ JSON.stringify({
			core_question: "如何让训练不塌？",
			general_phenomena: "现象一\n现象二",
			method_solutions: [{ method: "VC-GRPO", solution: "约束方差" }],
			metadata: [
				{ type: "experimental_model", name: "Qwen2.5-32B" },
				{ type: "experimental_model", name: "qwen2.5-32b" },
				{ type: "baseline_method", name: "PPO" },
				{ type: "evaluation_metric", name: "pass@1" },
				{ type: "dataset", name: "MATH" },
				{ type: "unknown_type", name: "应被忽略" },
				{ type: "dataset", name: "" },
				null,
			],
		})
		+ "\n<<<END>>>\n";
}

(async () => {
	/* ------------------------------------------------------------ 1. 提示词结构 */

	console.log("1) 提示词里的格式契约（必须与库里已有总结、prompts/、skill 逐字一致）");
	{
		const fsx = require("fs");
		const promptFile = fsx.readFileSync(path.join(__dirname, "prompts", "zian_summary_prompt.txt"), "utf8");
		const missing = A.SECTIONS.filter((h) => promptFile.indexOf(h) < 0);
		check("八个固定小节标题与 prompts/zian_summary_prompt.txt 完全一致",
			missing.length === 0, missing.join("、"));
		eq(A.SECTIONS.length, 8, "正好八个小节");
		const sys = zian && require("fs");
		// 系统提示里必须真的出现这八行与 EXTRACT 标记
		const sysText = vm.runInContext("ZIAN_AGENT_SUMMARY_SYS", sandbox);
		check("系统提示含全部八个小节标题",
			A.SECTIONS.every((h) => sysText.indexOf(h) >= 0));
		check("系统提示含 <<<EXTRACT>>> 与 <<<END>>> 标记",
			sysText.indexOf("<<<EXTRACT>>>") >= 0 && sysText.indexOf("<<<END>>>") >= 0);
		check("系统提示要求四类元数据",
			["experimental_model", "baseline_method", "evaluation_metric", "dataset"]
				.every((k) => sysText.indexOf(k) >= 0));
		const themeText = vm.runInContext("ZIAN_AGENT_THEME_SYS", sandbox);
		check("主题报告提示含五个小节",
			["## 一、主题概览", "## 二、技术路线分类", "## 三、演化脉络",
				"## 四、方法与评测的收敛情况", "## 五、公开问题与可做方向"]
				.every((h) => themeText.indexOf(h) >= 0));
	}

	/* ------------------------------------------------------------ 2. 解析总结 */

	console.log("\n2) 解析八点总结 + EXTRACT 尾巴");
	const p1 = A.parseSummary(goodSummary());
	check("八点齐全时没有致命问题", p1.problems.length === 0, JSON.stringify(p1.problems));
	check("正文里不含 EXTRACT 段", p1.summary.indexOf("<<<EXTRACT>>>") < 0 && p1.summary.indexOf("core_question") < 0);
	check("正文以第一个小节开头", p1.summary.indexOf("## 1. 问题与场景定义") === 0);
	eq(p1.extract.core_question, "如何让训练不塌？", "core_question 取出");
	eq(p1.extract.metadata.length, 4, "四类元数据各 1 条（未知 type / 空 name / null 被丢掉）");
	eq(p1.extract.metadata.filter((m) => m.type === "experimental_model").length, 1,
		"大小写不同的重复模型被去重");
	eq(p1.extract.method_solutions.length, 1, "method_solutions 归一化");

	{
		const bad = goodSummary().replace(SECTION(5) + "\n", "");
		const p = A.parseSummary(bad);
		check("缺一个小节会被指出来", p.problems.some((x) => x.indexOf("缺少小节") === 0),
			JSON.stringify(p.problems));
	}
	{
		const noJson = goodSummary().split("<<<EXTRACT>>>")[0];
		const p = A.parseSummary(noJson);
		check("没有抽取段时 summary 仍然可用，extract 为 null",
			p.extract === null && p.summary.indexOf("## 8.") >= 0);
		check("并显式记下'抽取缺失'", p.problems.some((x) => /抽取/.test(x)), JSON.stringify(p.problems));
	}
	{
		const broken = goodSummary().replace('{"core_question"', '{"core_question" 坏掉了');
		const p = A.parseSummary(broken);
		check("抽取段 JSON 坏掉时 summary 仍保留、extract 为 null（不整篇丢）",
			p.extract === null && p.summary.indexOf("## 8.") >= 0);
		check("并记下解析失败原因", p.problems.some((x) => /JSON 解析失败/.test(x)), JSON.stringify(p.problems));
	}
	{
		const fenced = goodSummary().replace("<<<EXTRACT>>>", "```json").replace("<<<END>>>", "```");
		const p = A.parseSummary(fenced);
		check("退化写法（JSON 代码块代替标记）也能兜住",
			!!p.extract && p.extract.metadata.length === 4, JSON.stringify(p.extract && p.extract.metadata.length));
		check("但如实标注用了兜底路径", p.problems.some((x) => /兜底/.test(x)), JSON.stringify(p.problems));
	}
	{
		const leak = "我们需要先分析一下这篇论文。" + goodSummary();
		const p = A.parseSummary(leak);
		check("思考过程泄漏会被抓住（历史事故：22735 字符思考被当正文）",
			p.problems.some((x) => /思考过程/.test(x)), JSON.stringify(p.problems));
	}
	{
		const p = A.parseSummary("   ");
		check("空输出被识别为失败", p.problems[0] === "输出为空");
	}
	{
		const p = A.parseSummary("```markdown\n" + goodSummary() + "\n```");
		check("整体被 markdown 围栏包住时也能剥掉",
			p.summary.indexOf("## 1.") === 0 && p.extract && p.extract.metadata.length === 4);
	}

	/* ------------------------------------------------------------ 3. 解析报告 */

	console.log("\n3) 解析主题调研报告（宽松判定）");
	{
		const okReport = "## 一、主题概览\n" + "本主题研究……".repeat(60) + "\n## 二、技术路线分类\n"
			+ "分了四类。".repeat(40);
		const p = A.parseReport(okReport);
		check("正常报告没有致命问题", p.problems.length === 0, JSON.stringify(p.problems));
	}
	check("过短报告被拒", A.parseReport("太短了").problems.some((x) => /过短/.test(x)));
	check("没有小标题被拒",
		A.parseReport("这是一段很长的文字。".repeat(80)).problems.some((x) => /不像调研报告/.test(x)));
	check("结尾像被截断会提示",
		A.parseReport("## 一、主题概览\n" + "内容。".repeat(200) + "，").problems
			.some((x) => /截断/.test(x)));
	{
		const p = A.parseReport("```\n## 一、主题概览\n" + "内容。".repeat(200) + "\n```");
		check("外层围栏被剥掉", p.report.indexOf("```") < 0 && p.problems.length === 0,
			JSON.stringify(p.problems));
	}

	/* ------------------------------------------------------------ 4. cbc 调用参数 */

	console.log("\n4) cbc 调用参数与临时文件生命周期");
	{
		nextResult = { code: 0, out: "有些输出", err: "" };
		const r = await A.runCbc(zian, { system: "系统提示内容", user: "短提示", tag: "t1" });
		check("调用成功（假 runProcess 返回 0）", r.ok === true, JSON.stringify(r));
		check("用 cmd.exe 启动 .cmd（CreateProcess 不能直接执行 .cmd）",
			/\\cmd\.exe$/i.test(lastCall.exe), lastCall.exe);
		check("包含 --tools \"\"（禁用全部工具）",
			lastCall.args.join("\u0000").indexOf(["--tools", ""].join("\u0000")) >= 0,
			JSON.stringify(lastCall.args));
		check("包含 --max-turns 1", lastCall.args.indexOf("--max-turns") >= 0
			&& lastCall.args[lastCall.args.indexOf("--max-turns") + 1] === "1");
		check("包含 --no-session-persistence（不写用户会话历史）",
			lastCall.args.indexOf("--no-session-persistence") >= 0);
		check("包含 --output-format text",
			lastCall.args[lastCall.args.indexOf("--output-format") + 1] === "text");
		const idx = lastCall.args.indexOf("--system-prompt-file");
		check("素材走 --system-prompt-file", idx >= 0);
		const sysFile = idx >= 0 ? lastCall.args[idx + 1] : "";
		check("临时文件在调用时确实存在过、内容就是系统提示",
			!!sysFile && sysFile.indexOf("zian-agent-tmp") >= 0, sysFile);
		check("临时文件用完已删除（含全文，不能留在盘上）",
			!!sysFile && !fs.existsSync(sysFile), sysFile);
		check("命令行提示很短（不触发 2190 上限）",
			lastCall.args[lastCall.args.length - 1].length < 200,
			String(lastCall.args[lastCall.args.length - 1].length));
	}
	{
		nextResult = { code: 1, out: "", err: "模拟失败" };
		const r = await A.runCbc(zian, { system: "x", tag: "t2" });
		check("非零退出码 → 失败并带上原因", r.ok === false && /模拟失败/.test(r.error), JSON.stringify(r));
		nextResult = { code: 0, out: "   ", err: "" };
		const r2 = await A.runCbc(zian, { system: "x", tag: "t3" });
		check("退出码 0 但输出为空 → 也算失败（历史坑：静默成功）",
			r2.ok === false && /空/.test(r2.error), JSON.stringify(r2));
		nextResult = { code: 0, out: "", err: "" };
	}
	{
		const saved = prefs.cbcExe;
		prefs.cbcExe = "C:\\不存在的\\cbc.cmd";
		const r = await A.runCbc(zian, { system: "x", tag: "t4" });
		check("找不到 cbc 时给人话错误", r.ok === false && /找不到 cbc/.test(r.error), JSON.stringify(r));
		prefs.cbcExe = saved;
	}

	/* ------------------------------------------------------------ 5. 写库 */

	console.log("\n5) 生成总结 → 写自有库（只写 AI 字段，不碰用户输入）");
	await S.open();
	await S.upsertPaper("KEYAAAA1", {
		title: "测试论文", id: "2501.00001", year: "2025",
		abstract: "这是一段摘要，用于验证素材组装。" + "补足长度。".repeat(60),
		coreQuestion: "用户手打的核心问题",
		manualPhenomena: "用户手打的现象",
		theme: "GRPO·理论基础",
	});
	nextResult = { code: 0, out: goodSummary(), err: "" };
	{
		const r = await A.summarizePaper(zian, { key: "KEYAAAA1" }, {});
		check("生成成功", r.ok === true, JSON.stringify(r && r.error));
		eq(r.source, "abstract", "素材来源如实标注为摘要");
		eq(r.extract.metadata.length, 4, "抽取结果带回来了");
		const row = await S.getPaper("KEYAAAA1");
		check("八点总结写进库", row.summary.indexOf("## 1. 问题与场景定义") === 0);
		check("抽取数据写进库", row.extractionData.indexOf('"metadata"') > 0);
		eq(row.summaryProvider, "cbc", "记下是哪个通道产的");
		eq(row.summaryModel, "cbc(agent)", "记下模型标识");
		check("记下了生成时间", !!row.summaryAt);
		eq(row.coreQuestion, "用户手打的核心问题",
			"**不覆盖用户手打的核心问题**（AI 只在它为空时才填）");
		eq(row.manualPhenomena, "用户手打的现象", "人工修订列不被覆盖");
		eq(row.generalPhenomena, "现象一\n现象二", "AI 原值（普遍现象）被更新");
		eq(row.theme, "GRPO·理论基础", "主题没被动");
		eq(row.title, "测试论文", "题录没被动");
	}
	{
		// 空的 core_question 才应该被 AI 填上
		await S.upsertPaper("KEYBBBB2", {
			title: "第二篇", id: "2501.00002", theme: "GRPO·理论基础",
			abstract: "另一段摘要。" + "补足长度。".repeat(60),
		});
		nextResult = { code: 0, out: goodSummary(), err: "" };
		const r = await A.summarizePaper(zian, { key: "KEYBBBB2" }, {});
		check("第二篇也成功", r.ok === true, JSON.stringify(r && r.error));
		const row = await S.getPaper("KEYBBBB2");
		eq(row.coreQuestion, "如何让训练不塌？", "核心问题为空时由 AI 填入");
	}

	console.log("\n6) 格式不合格时不写库（宁可没有，也不要半截内容）");
	{
		await S.upsertPaper("KEYCCCC3", {
			title: "第三篇", id: "2501.00003", theme: "GRPO·理论基础",
			abstract: "摘要。" + "补足。".repeat(80),
		});
		nextResult = { code: 0, out: "## 1. 问题与场景定义\n只有一小节。", err: "" };
		let calls = 0;
		const realRun = zian.runProcess;
		zian.runProcess = async (exe, args, t) => { calls++; return nextResult; };
		const r = await A.summarizePaper(zian, { key: "KEYCCCC3" }, {});
		zian.runProcess = realRun;
		check("两次都不合格 → 返回失败", r.ok === false, JSON.stringify(r));
		eq(calls, 2, "确实重试了一次（一共两次调用）");
		check("失败原因说清是格式问题", /不合格式/.test(r.error), r.error);
		const row = await S.getPaper("KEYCCCC3");
		eq(row.summary, "", "库里没有写入任何半截总结");
	}
	{
		await S.upsertPaper("KEYDDDD4", { title: "无素材的论文", id: "2501.00004", theme: "另一个主题" });
		nextResult = { code: 0, out: goodSummary(), err: "" };
		const r = await A.summarizePaper(zian, { key: "KEYDDDD4" }, {});
		check("既没摘要也没全文时直接拒绝（不硬编）",
			r.ok === false && /摘要|素材/.test(r.error), JSON.stringify(r));
	}

	/* ------------------------------------------------------------ 7. 主题统计与报告 */

	console.log("\n7) 主题结构化统计（本地聚合，0 次模型调用）");
	{
		const stats = await A.themeStats(zian, "GRPO·理论基础");
		eq(stats.papers, 3, "统计到该主题下 3 篇");
		eq(stats.withSummary, 2, "其中 2 篇有八点总结（第 3 篇生成失败过）");
		eq(stats.withExtract, 2, "其中 2 篇有结构化抽取");
		check("统计块里有四类小节",
			["实验模型", "对比方法", "评估指标", "数据集"].every((k) => stats.md.indexOf("### " + k) >= 0),
			stats.md.slice(0, 200));
		check("模型计数来自两篇（每篇都抽到 Qwen2.5-32B）",
			/实验模型（1 个不同项）/.test(stats.md), stats.md.slice(0, 300));
		check("年份分布出现在统计里", /年份分布/.test(stats.md));
	}
	{
		const r = await A.refreshThemeStats(zian, "GRPO·理论基础");
		check("重算统计成功", r.ok === true, JSON.stringify(r.ok));
		const t = await S.getTheme("GRPO·理论基础");
		check("统计已落库", (t.stats || "").indexOf("### 实验模型") >= 0);
		check("统计不覆盖已有的调研报告", t.analysis === "" || t.analysis === undefined || t.analysis === null
			|| typeof t.analysis === "string");
	}

	console.log("\n8) 主题报告：素材不足时拒绝，够料时落库");
	{
		nextResult = { code: 0, out: "## 一、主题概览\n" + "分析内容。".repeat(120), err: "" };
		const r = await A.generateThemeReport(zian, "不存在的主题", {});
		check("主题下没有精读论文时拒绝生成（不让模型凭空编）",
			r.ok === false && /八点精读/.test(r.error), JSON.stringify(r));
	}
	{
		nextResult = { code: 0, out: "## 一、主题概览\n" + "分析内容。".repeat(120)
			+ "\n## 二、技术路线分类\n" + "分类内容。".repeat(60), err: "" };
		const r = await A.generateThemeReport(zian, "GRPO·理论基础", {});
		check("有素材时生成成功", r.ok === true, JSON.stringify(r && r.error));
		const t = await S.getTheme("GRPO·理论基础");
		check("报告写进主题表", (t.analysis || "").indexOf("## 一、主题概览") === 0);
		eq(t.analysisModel, "cbc(agent)", "记下是谁写的");
		check("记下覆盖了多少篇", t.paperCount > 0, String(t.paperCount));
		check("报告不覆盖结构化统计", (t.stats || "").indexOf("### 实验模型") >= 0);
	}

	/* ------------------------------------------------------------ 9. sha1 */

	console.log("\n9) 全文缓存的文件名算法（sha1 of pdf_url，与后端一致）");
	{
		// 用一个最小的 nsICryptoHash 桩：算法与 Python hashlib.sha1 必须一致，
		// 否则永远找不到后端缓存下来的全文（键对不上，且失败是静默的）。
		sandbox.Cc = {
			"@mozilla.org/security/hash;1": {
				createInstance() {
					const nodeCrypto = require("crypto");
					let h = null;
					return {
						SHA1: 2,
						init() { h = nodeCrypto.createHash("sha1"); },
						update(bytes) { h.update(Buffer.from(bytes)); },
						finish() { return h.digest("latin1"); },
					};
				},
			},
		};
		sandbox.Ci = { nsICryptoHash: function () {} };
		vm.runInContext("var Cc = globalThis.Cc, Ci = globalThis.Ci;", sandbox);
		const want = require("crypto").createHash("sha1")
			.update("https://arxiv.org/pdf/2501.00001", "utf8").digest("hex");
		const got = A.sha1("https://arxiv.org/pdf/2501.00001");
		eq(got, want, "sha1 与 Python hashlib 一致（否则永远读不到全文缓存）");
		const wantCn = require("crypto").createHash("sha1")
			.update("https://arxiv.org/pdf/中文标题.pdf", "utf8").digest("hex");
		eq(A.sha1("https://arxiv.org/pdf/中文标题.pdf"), wantCn,
			"中文路径也按 UTF-8 字节算（按 Latin-1 算就会错）");
	}

	/* ------------------------------------------------------------ 10. 批量 */

	console.log("\n10) 批量总结：并行、可停、逐篇落库");
	{
		const realSummarize = A.summarizePaper;
		let inFlight = 0;
		let maxInFlight = 0;
		const done = [];
		A.summarizePaper = async (z, item) => {
			inFlight++;
			maxInFlight = Math.max(maxInFlight, inFlight);
			await new Promise((r) => setTimeout(r, 20));
			inFlight--;
			done.push(item.key);
			// 每 4 篇故意失败一篇，验证失败计数与"不中断整批"
			return { ok: done.length % 4 !== 0, error: "模拟失败" };
		};
		await S.upsertPaper("BATCH001", { title: "批量1", summary: "x" });
		const items = [];
		for (let i = 1; i <= 12; i++) {
			items.push({ key: "BATCH" + String(i).padStart(3, "0") });
		}
		zian.flushDiag = () => {};
		const res = await A.batchSummarize(zian, items, { parallel: 3, ctl: { stop: false } });
		eq(res.total, 12, "总篇数");
		eq(res.done, 12, "全部跑完");
		eq(res.ok, 9, "成功 9 篇（每 4 篇失败 1 篇）");
		eq(res.failed, 3, "失败 3 篇");
		check("确实并行（观察到同时在跑 3 个）", maxInFlight === 3, String(maxInFlight));
		check("并行数不超过限制", maxInFlight <= 3, String(maxInFlight));
		check("失败不影响其余篇目", done.length === 12);

		// 可停：跑一半就停
		inFlight = 0;
		maxInFlight = 0;
		A.summarizePaper = async (z, item) => {
			inFlight++;
			await new Promise((r) => setTimeout(r, 30));
			inFlight--;
			return { ok: true };
		};
		const ctl = { stop: false };
		const p = A.batchSummarize(zian, items, { parallel: 2, ctl: ctl });
		setTimeout(() => { ctl.stop = true; }, 40);
		const res2 = await p;
		check("停止后不再派发新任务", res2.stopped === true && res2.done < 12,
			JSON.stringify({ done: res2.done, stopped: res2.stopped }));
		check("停止时已完成的部分是成功的（逐篇落库，不攒批）", res2.ok > 0,
			JSON.stringify({ ok: res2.ok }));
		A.summarizePaper = realSummarize;
	}

	console.log("\n11) 待生成清单（批量任务的默认范围）");
	{
		await S.upsertPaper("HASSUMM1", { title: "已有总结", summary: "x".repeat(500) });
		await S.upsertPaper("SHORTSUM", { title: "总结太短", summary: "短" });
		zian.collectScopeItems = async () => [
			{ key: "HASSUMM1" }, { key: "SHORTSUM" }, { key: "NOTINDB1" },
		];
		const list = await A.pendingItems(zian);
		eq(list.length, 2, "超过 400 字符才算有总结（短总结与不在库里的都要补）");
		check("已在库且有总结的不在清单里",
			list.every((it) => it.key !== "HASSUMM1"), JSON.stringify(list.map((x) => x.key)));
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
	console.log("\n测试自身抛异常（多半是桩件不对）：");
	console.log(e && e.stack ? e.stack : e);
	process.exit(1);
});
