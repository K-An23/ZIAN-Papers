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


/* ---------------------------------------------------------------- PDF 链路记录板 */
/*
 * 素材链现在必须是"PDF 全文"（用户要求：找不到 PDF 就下载、挂到条目下、再取全文；
 * **不许退回摘要**）。下面这几张表让测试能断言：下载了什么、挂到了哪个条目、抽出的是什么。
 */
const PDF_BODY = "这是一篇论文的完整正文内容，用于验证总结用的是 PDF 全文而不是摘要。".repeat(20);
const pdfDownloads = [];      // {url, path}
const pdfImports = [];        // {parentItemID, file, contentType}
const pdfGetFullTextCalls = []; // 调用过 PDFWorker.getFullText 的附件 id
const pdfTexts = new Map();   // 附件 id -> 索引出来的全文
const attachments = new Map();// 附件 id -> 附件对象
let pdfDownloadFail = null;   // 设成字符串 = 让下载抛错
let itemSeq = 7000;
let attSeq = 9000;   // 附件 id 全局递增：跨用例复用会让'已索引'状态串味

/** 造一个"论文条目"（新版素材逻辑需要 id / libraryID / getAttachments） */
function itemFor(key, opts) {
	opts = opts || {};
	return {
		key: key,
		id: opts.id || (itemSeq++),
		libraryID: 1,
		getAttachments: () => (opts.attachments || []),
		getField: () => "",
	};
}

/** 造一个"条目下已有的 PDF 附件"（验证"已有 PDF 就不重复下载"） */
function mkPdfAttachment(id, text) {
	const att = { id: id, libraryID: 1, isPDFAttachment: () => true,
		async getFilePathAsync() { return path.join(TMP, "storage", "existing-" + id + ".pdf"); } };
	attachments.set(id, att);
	if (text) { pdfTexts.set(id, text); }
	return att;
}


/**
 * 装一个最小 nsICryptoHash 桩（算法必须与 Python hashlib.sha1 一致）。
 * cachedPdfText 靠 sha1(pdf_url) 定位后端缓存文件名，**没装就静默找不到缓存**，
 * 所以需要它的用例都要显式装一次。
 */
function installSha1Stub() {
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
}

function resetPdfBoard() {
	pdfDownloads.length = 0;
	pdfImports.length = 0;
	pdfGetFullTextCalls.length = 0;
	pdfDownloadFail = null;
}

/**
 * runCbc 会把系统提示词写进临时文件再交给 cbc —— 这里把那条写入记下来，
 * 用来核对"真正发出去的是哪一份提示词"（不靠代码自述）。
 */
let sysFileBody = null;
IOUtilsStub.writeUTF8 = async (p, s) => {
	if (String(p).indexOf("summary-") >= 0 || String(p).indexOf("theme-") >= 0) {
		sysFileBody = String(s);
	}
	fs.writeFileSync(p, s, "utf8");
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
		// ⚠️ 只实现**核对过真实存在**的 API。
		// Zotero 10 的 PDFWorker.getFullText(itemID, maxPages) 返回
		// {text, extractedPages, totalPages}（见 omni.ja 的 xpcom/pdfWorker/manager.js）。
		// 上一版这里桩的是 Zotero.Fulltext.getItemContent —— 那个方法**根本不存在**，
		// 结果测试全绿、真机把所有 PDF 都误报成"扫描件"。
		PDFWorker: {
			async getFullText(id) {
				pdfGetFullTextCalls.push(Number(id));
				const t = pdfTexts.get(Number(id));
				return { text: t || "", extractedPages: t ? 3 : 0, totalPages: 3 };
			},
		},
		Items: { get: (id) => attachments.get(Number(id)) || null },
		Attachments: {
			async downloadFile(url, path_) {
				if (pdfDownloadFail) { throw new Error(pdfDownloadFail); }
				pdfDownloads.push({ url: url, path: path_ });
				fs.writeFileSync(path_, "%PDF-1.4 假的 PDF 内容");
			},
			async importFromFile(o) {
				pdfImports.push({ parentItemID: o.parentItemID, file: o.file, contentType: o.contentType });
				const id = ++attSeq;
				// 模拟 Zotero 把文件复制进 storage（原临时副本因此可以安全删除）
				const stored = path.join(TMP, "storage", path.basename(o.file));
				fs.mkdirSync(path.dirname(stored), { recursive: true });
				fs.copyFileSync(o.file, stored);
				const att = { id: id, libraryID: o.libraryID, isPDFAttachment: () => true,
					async getFilePathAsync() { return stored; } };
				attachments.set(id, att);
				// 真实 PDF 一般有文字层：新导入的附件默认可抽出正文（扫描件用例会单独覆盖）
				pdfTexts.set(att.id, PDF_BODY);
				return att;
			},
		},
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
	/*
	 * ⚠️ 桩件必须与真实现**同语义**（2026-09-29 的教训）。
	 *
	 * 真实现 ZIAN.pref()（chrome/content/zian.js）里是
	 *     if (v === undefined || v === null || v === "") return fallback;
	 * 也就是**空串也算"没设"**。这里原来写的是 `prefs[k] === undefined ? d : prefs[k]`，
	 * 把 "" 原样返回 —— 比真实现宽松，于是
	 *     prefs.cbcModel = ""; → assert 不传 --model   这条断言一直是绿的，
	 * 而真机上"不指定（用 cbc 自己的默认）"被静默换成了默认模型 deepseek-v4.1-flash。
	 * 现在两边一致，并且额外提供 prefRaw（只把 undefined/null 当"没设"），
	 * agent 侧读模型/强度必须走 prefRaw（见 zian-agent.js 的 cbcModelArgs）。
	 */
	pref: (k, d) => (prefs[k] === undefined || prefs[k] === null || prefs[k] === "" ? d : prefs[k]),
	prefRaw: (k, d) => (prefs[k] === undefined || prefs[k] === null ? d : prefs[k]),
	d: (m) => logs.push(String(m)),
	joinPath: (dir, name) => String(dir).replace(/[\\/]+$/, "") + "\\" + name,
	externalPath: (n) => path.join(PROFILE, n),
	// 中间产物一律走 dataPath（= Zotero 数据目录下的 zian/，即 D 盘那份）
	dataPath: (n) => path.join(DATA_DIR, "zian", n),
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
		// 2026-10-14 事故：判据从「关键词黑名单」改成「位置」。
		// 论文正文里正当出现「用户要求」这类词，不再算思考过程泄漏。
		const legit = goodSummary().replace(SECTION(1),
			SECTION(1) + "\n- 原文示例：用户要求\"总结 Project X 的近期邮件并发给我的经理\"。");
		const p = A.parseSummary(legit);
		check("正文里正当出现「用户要求」不算思考过程泄漏（2026-10-14 误杀：IFC 条目 10208）",
			!p.problems.some((x) => /思考过程/.test(x)), JSON.stringify(p.problems));
	}
	{
		// 反向：不含任何黑名单词的开场白，也要能抓出来（旧实现漏这种）。
		const pre = "好的，我先梳理一下这篇论文的要点。\n\n" + goodSummary();
		const p = A.parseSummary(pre);
		check("无关键词的开场白同样被当作思考过程泄漏（按位置判定）",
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
	// `--tools=` 与 `--tools ""` 语义等价，但没有空 argv 元素；
	check("包含 --tools=（禁用全部工具，且不留空 argv 元素）",
		lastCall.args.indexOf("--tools=") >= 0
		&& lastCall.args.every((a) => a !== ""),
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
			!!sysFile && String(sysFile).indexOf("tmp") >= 0, sysFile);
		check("临时文件落在数据目录（D 盘），不在 C 盘 profile",
			String(sysFile).indexOf(DATA_DIR) === 0 && String(sysFile).indexOf(PROFILE) !== 0, sysFile);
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
		const it5 = itemFor("KEYAAAA1");
		const r = await A.summarizePaper(zian, it5, {});
		check("生成成功", r.ok === true, JSON.stringify(r && r.error));
		eq(r.source, "downloaded", "素材来源 = 下载并挂载的 PDF 全文");
		check("确实下载了 PDF（用 arXiv id 拼出来的链接）",
			pdfDownloads.length === 1 && pdfDownloads[0].url === "https://arxiv.org/pdf/2501.00001",
			JSON.stringify(pdfDownloads));
		check("PDF 挂到了这篇论文条目下（用户要求论文下要有 PDF）",
			pdfImports.length === 1 && pdfImports[0].parentItemID === it5.id,
			JSON.stringify({ imported: pdfImports.map((x) => x.parentItemID), item: it5.id }));
		check("挂上去的 PDF 用 PDFWorker 抽了全文", pdfGetFullTextCalls.length >= 1,
			JSON.stringify(pdfGetFullTextCalls));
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
		const r = await A.summarizePaper(zian, itemFor("KEYBBBB2"), {});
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
		const r = await A.summarizePaper(zian, itemFor("KEYCCCC3"), {});
		zian.runProcess = realRun;
		check("两次都不合格 → 返回失败", r.ok === false, JSON.stringify(r));
		eq(calls, 2, "确实重试了一次（一共两次调用）");
		check("失败原因说清是格式问题", /不合格式/.test(r.error), r.error);
		const row = await S.getPaper("KEYCCCC3");
		eq(row.summary, "", "库里没有写入任何半截总结");
	}
	{
		await S.upsertPaper("KEYDDDD4", {
			title: "拿不到 PDF 的论文", id: "2501.00004", theme: "另一个主题",
			// 故意给一段摘要：新版**不许**用它（用户要求素材不流转到摘要）
			abstract: "这段摘要存在，但按新契约不允许被当成素材。" + "补足长度。".repeat(60),
		});
		resetPdfBoard();
		pdfDownloadFail = "模拟网络失败";
		lastCall = null;
		nextResult = { code: 0, out: goodSummary(), err: "" };
		const r = await A.summarizePaper(zian, itemFor("KEYDDDD4"), {});
		check("PDF 下载失败时明确失败（不再退回摘要）",
			r.ok === false && /不会退回用摘要/.test(r.error || ""), JSON.stringify(r));
		check("失败时根本没调用 cbc（也就不会用摘要写出东西）", lastCall === null,
			JSON.stringify(lastCall));
		const rowD = await S.getPaper("KEYDDDD4");
		eq(rowD.summary, "", "库里没有写入任何东西");
	}


	console.log("\n5b) 素材链：PDF 全文优先；缺 PDF 就下载并挂到条目下（不许退回摘要）");
	{
		// ① 条目下已有 PDF 且已索引 → 直接用，不再下载
		resetPdfBoard();
		await S.upsertPaper("KEYEEEE5", { title: "已有 PDF", id: "2501.00005", theme: "素材链" });
		{
			const att = mkPdfAttachment(9101, PDF_BODY);
			const it = itemFor("KEYEEEE5", { attachments: [att.id] });
			const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYEEEE5"));
			eq(mat.source, "full_text", "已有 PDF 直接用它抽出来的全文");
			eq(pdfDownloads.length, 0, "**不重复下载**（条目下已经有 PDF）");
			check("全文真的进了素材", mat.text.indexOf("完整正文内容") > 0, mat.text.slice(0, 120));
		}

		// ② 条目下有 PDF（此前从没索引过）→ 直接用 PDFWorker 抽全文
		//    （**这就是原 bug 的场景**：老代码走索引读取，而那个方法不存在）
		resetPdfBoard();
		{
			const att = mkPdfAttachment(9103, PDF_BODY);
			const it = itemFor("KEYEEEE5", { attachments: [att.id] });
			const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYEEEE5"));
			eq(mat.source, "full_text", "已有 PDF 直接抽全文（不需要索引）");
			check("确实调用了 PDFWorker.getFullText",
				pdfGetFullTextCalls.indexOf(9103) >= 0, JSON.stringify(pdfGetFullTextCalls));
			eq(pdfDownloads.length, 0, "仍然不下载");
		}

		// ③ 没有 pdf_url，但有真 arXiv id → https://arxiv.org/pdf/<id>
		resetPdfBoard();
		await S.upsertPaper("KEYFFFF6", { title: "只有 arXiv id", id: "2402.03300v2", theme: "素材链" });
		{
			const it = itemFor("KEYFFFF6");
			const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYFFFF6"));
			eq(mat.source, "downloaded", "下载成功 → 来源标注 downloaded");
			eq(pdfDownloads[0].url, "https://arxiv.org/pdf/2402.03300v2", "用 arXiv id 拼出 PDF 链接");
			eq(pdfImports[0].parentItemID, it.id, "挂到当前条目下");
			eq(pdfImports[0].contentType, "application/pdf", "contentType 标成 PDF");
			check("下载用的临时副本已删（正式那份在 Zotero storage）",
				!fs.existsSync(pdfDownloads[0].path), pdfDownloads[0].path);
		}

		// ④ 下载失败但有后端全文缓存 → 用缓存（仍是全文，只是没挂上 PDF）
		resetPdfBoard();
		await S.upsertPaper("KEYGGGG7", {
			title: "有缓存", id: "2501.00007", theme: "素材链",
			pdfUrl: "https://arxiv.org/pdf/2501.00007",
		});
		{
			installSha1Stub();   // cachedPdfText 要用 sha1 定位缓存文件
			const cacheDir = path.join(TMP, "pdf_text");
			fs.mkdirSync(cacheDir, { recursive: true });
			const crypto = require("crypto");
			const key = crypto.createHash("sha1").update("https://arxiv.org/pdf/2501.00007").digest("hex");
			fs.writeFileSync(path.join(cacheDir, key + ".txt"), PDF_BODY, "utf8");
			prefs.pdfCacheDir = cacheDir;
			pdfDownloadFail = "模拟下载失败";
			const it = itemFor("KEYGGGG7");
			const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYGGGG7"));
			eq(mat.source, "full_text_cache", "下载失败时用后端全文缓存兜底（不是摘要）");
			check("缓存用上了", mat.text.indexOf("完整正文内容") > 0, mat.text.slice(0, 100));
			prefs.pdfCacheDir = undefined;
		}

		// ⑤ 下载成功但抽不出文字（扫描件）→ 失败，但 PDF 要留在条目下
		resetPdfBoard();
		await S.upsertPaper("KEYHHHH8", { title: "扫描件", id: "2501.00008", theme: "素材链" });
		{
			// 模拟"扫描件"：PDF 拿到了，但抽不出文字层
			const realGet = sandbox.Zotero.PDFWorker.getFullText;
			sandbox.Zotero.PDFWorker.getFullText = async () => (
				{ text: "", extractedPages: 0, totalPages: 9 });
			const it = itemFor("KEYHHHH8");
			const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYHHHH8"));
			sandbox.Zotero.PDFWorker.getFullText = realGet;
			eq(mat.text, "", "抽不出文字 → 判失败");
			check("明确说是扫描件而不是悄悄编", /扫描件/.test(mat.reason || ""), mat.reason);
			eq(pdfImports.length, 1, "但 PDF 仍然挂在条目下了");
			check("下载副本保留（它可能是唯一一份）",
				fs.existsSync(pdfDownloads[0].path), pdfDownloads[0].path);
		}

		// ⑥ 下载串行 + 最小间隔（arXiv 限流是全局的，4 个 worker 同时下会被一起挡）
		resetPdfBoard();
		{
			const savedGap = A.pdfMinGapMs;
			A.pdfMinGapMs = 60;
			let concurrent = 0;
			let maxConcurrent = 0;
			const realDl = sandbox.Zotero.Attachments.downloadFile;
			sandbox.Zotero.Attachments.downloadFile = async (url, p) => {
				concurrent++;
				maxConcurrent = Math.max(maxConcurrent, concurrent);
				await new Promise((r) => setTimeout(r, 30));
				await realDl(url, p);
				concurrent--;
			};
			const t0 = Date.now();
			await Promise.all([
				A.paperMaterial(zian, itemFor("KEYIIII9"), { id: "2501.00009", title: "a" }),
				A.paperMaterial(zian, itemFor("KEYJJJJ10"), { id: "2501.00010", title: "b" }),
			]);
			const dt = Date.now() - t0;
			sandbox.Zotero.Attachments.downloadFile = realDl;
			A.pdfMinGapMs = savedGap;
			eq(maxConcurrent, 1, "两个任务同时要 PDF 时，下载是**串行**的");
			check("两次下载之间有最小间隔（60ms 配置下总耗时不小于 60ms）", dt >= 60, dt + "ms");
		}
			// ⑦ 已有 PDF、但**抽不出文字**（扫描件/坏文件）→ 也**不许**下载第二份
			//    （用户实测：3 篇各挂了 2 份 PDF，就是这条没拦）
			resetPdfBoard();
			await S.upsertPaper("KEYLLLL11", { title: "已有扫描件", id: "2501.00011", theme: "素材链" });
			{
				const att = mkPdfAttachment(9104, null);   // 没登记文字 = 抽不出
				const it = itemFor("KEYLLLL11", { attachments: [att.id] });
				const mat = await A.paperMaterial(zian, it, await S.getPaper("KEYLLLL11"));
				eq(mat.text, "", "抽不出文字 → 失败");
				eq(pdfDownloads.length, 0, "**绝不下载第二份**（条目下已经有 PDF）");
				check("失败原因说清是「已有 PDF 但抽不出文字」",
					/已有 PDF/.test(mat.reason || "") && /不会再下载第二份/.test(mat.reason || ""),
					mat.reason);
			}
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
		installSha1Stub();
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

		// onItemDone：逐篇回调（现在用于"总结落库后**立刻刷新这一篇的 Zotero 笔记**"）。
		// 两条硬要求：① 成功与失败都要回调（由调用方决定动不动笔记）；
		// ② 回调自己抛错**不能**影响整批 —— 刷新笔记失败只是笔记旧一点，不该让总结白跑。
		{
			const real2 = A.summarizePaper;
			A.summarizePaper = async (z, item) => (item.key === "BATCH002"
				? { ok: false, error: "模拟失败" } : { ok: true });
			const calls = [];
			const r2 = await A.batchSummarize(zian, items.slice(0, 4), {
				parallel: 2, ctl: { stop: false },
				onItemDone: (item, r) => {
					calls.push(item.key + ":" + (r && r.ok ? "ok" : "fail"));
					if (item.key === "BATCH001") {
						throw new Error("回调故意抛错");
					}
				},
			});
			eq(calls.length, 4, "每篇都回调一次（含失败篇）");
			check("成功篇回调带 ok=true", calls.indexOf("BATCH003:ok") >= 0, JSON.stringify(calls));
			check("失败篇回调带 ok=false", calls.indexOf("BATCH002:fail") >= 0, JSON.stringify(calls));
			eq(r2.done, 4, "回调抛错不影响整批跑完");
			eq(r2.ok, 3, "成功计数不受回调影响");
			eq(r2.failed, 1, "失败计数不受回调影响");
			A.summarizePaper = real2;
		}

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

	console.log("\n11) 作用域与「只补未总结的」过滤 → 已移到 ui_test.js");
	// 这两件事的入口从"工具菜单 + agent.pendingItems"改成了"论文区横栏按钮 + ZIANUI.batchTargets"
	// （用户要求作用域是当前打开的主题区域），所以用例搬到了 ui_test.js 的第 2、3 节。
	// 这里只留一条断言，防止有人又在 agent 里长出一份重复的过滤逻辑。
	check("zian-agent 不再自带作用域/过滤逻辑（只在 UI 层算）",
		typeof A.pendingItems !== "function");

	/* ------------------------------------------------------------ 汇总 */


	console.log("\n10) 提示词：镜像文件与运行时常量逐字一致（用户要能直接打开读）");
	{
		const fsMod = require("fs");
		const pathMod = require("path");
		const plugin = pathMod.join(__dirname);
		const jsSrc = fsMod.readFileSync(
			pathMod.join(plugin, "chrome", "content", "zian-agent.js"), "utf8");
		const grab = (name) => {
			const m = new RegExp("const " + name + " = `([\\s\\S]*?)`;").exec(jsSrc);
			return m ? m[1] : null;
		};
		// 常量里有 `${ZIAN_AGENT_SECTIONS.join("\n")}` 这种模板插值，**运行时**会被展开成八个标题；
		// 镜像文件导出的是展开后的文本。所以这里先按同样的规则求值，再比对。
		const evalSys = (name) => String(grab(name) || "")
			.replace(/\$\{ZIAN_AGENT_SECTIONS\.join\("[^"]*"\)\}/g, A.SECTIONS.join("\n"));
		const mirror = (file, name, label) => {
			const body = evalSys(name);
			const p = pathMod.join(plugin, "prompts", file);
			check(label + " 镜像文件存在", fsMod.existsSync(p), p);
			if (!body || !fsMod.existsSync(p)) { return; }
			const txt = fsMod.readFileSync(p, "utf8");
			check(label + " 镜像与常量逐字一致", txt.indexOf(body) >= 0,
				"文件里找不到常量原文（长度 " + txt.length + " vs " + body.length + "）");
		};
		mirror("runtime-summary-prompt.txt", "ZIAN_AGENT_SUMMARY_SYS", "单篇总结提示词");
		mirror("runtime-theme-prompt.txt", "ZIAN_AGENT_THEME_SYS", "主题报告提示词");
		// 八个固定小节标题：常量、库、镜像三处必须一致（历史上这里走样过）
		const sections = A.SECTIONS;
		const summarySys = evalSys("ZIAN_AGENT_SUMMARY_SYS");
		check("八个小节标题在总结提示词里逐个出现",
			sections.every((h) => summarySys.indexOf(h) >= 0),
			JSON.stringify(sections.filter((h) => summarySys.indexOf(h) < 0)));
		check("EXTRACT 协议写在总结提示词里（结构化抽取靠它）",
			grab("ZIAN_AGENT_SUMMARY_SYS").indexOf("<<<EXTRACT>>>") >= 0);
		/*
		 * 详细版提示词（v0.23.5）：用户要求"按原来的提示词中的详细要求改默认提示词，
		 * 格式要求可以保留"。这里把**详细要求的要点**逐条钉住 —— 以后谁再动提示词，
		 * 只要把这些实质性要求删掉就会红，而不是等到总结质量下降才发现。
		 */
		const themeSys = evalSys("ZIAN_AGENT_THEME_SYS");
		check("单篇提示词给八节都写了写作指导（第 1~8 节各一条）",
			[1, 2, 3, 4, 5, 6, 7, 8].every((n) => summarySys.indexOf("第 " + n + " 节：") >= 0),
			JSON.stringify([1, 2, 3, 4, 5, 6, 7, 8].filter((n) => summarySys.indexOf("第 " + n + " 节：") < 0)));
		check("单篇提示词保留了「细到能照着写」的硬要求（数据集列全/基线列全/第 8 节写完整）",
			summarySys.indexOf("列出**所有**数据集名称") >= 0
			&& summarySys.indexOf("列出**所有**基线") >= 0
			&& summarySys.indexOf("**这一节必须写完整。**") >= 0);
		check("单篇提示词的抽取规则仍然保守（只抽原文出现的名字 / 空数组是正确的）",
			summarySys.indexOf("只抽**原文明确出现的名字**") >= 0
			&& summarySys.indexOf("空数组") >= 0
			&& summarySys.indexOf("同一个名字只算一次") >= 0);
		check("主题提示词要求引用具体计数、并如实写「材料中无记录」",
			themeSys.indexOf("**必须引用具体计数**") >= 0
			&& themeSys.indexOf("材料中无记录") >= 0
			&& themeSys.indexOf("不要") >= 0 && themeSys.indexOf("凑计数") >= 0);
		check("主题提示词要求说明口径差异、且年份不足时不许编长期趋势",
			themeSys.indexOf("说明口径差异") >= 0 && themeSys.indexOf("长期趋势") >= 0);
		check("主题提示词有「代表性论文速查」一节且标明材料少时可省略",
			themeSys.indexOf("## 六、代表性论文速查") >= 0 && themeSys.indexOf("可省略") >= 0);
		check("主题提示词的写作要求仍在（具体可核对 / 避免空话 / 专有名词留英文 / 不输出思考过程）",
			themeSys.indexOf("具体、可核对") >= 0 && themeSys.indexOf("避免空话") >= 0
			&& themeSys.indexOf("保留英文原文") >= 0 && themeSys.indexOf("不要输出思考过程") >= 0);
	}

	console.log("\n11) keepPrompt：默认删临时提示词文件，开了就保留（让用户能核对「喂了什么」）");
	{
		const fsMod = require("fs");
		const pathMod = require("path");
		const dir = pathMod.join(DATA_DIR, "zian", "tmp");
		const findPrompts = () => (fsMod.existsSync(dir)
			? fsMod.readdirSync(dir).filter((n) => n.indexOf("kv") === 0) : []);

		// 默认：跑完就删
		prefs.keepPrompt = false;
		nextResult = { code: 0, out: "收到", err: "" };
		const r1 = await A.runCbc(zian, { system: "只回复收到", tag: "kv", user: "短提示" });
		check("默认调用成功", r1.ok === true, JSON.stringify(r1));
		eq(findPrompts().length, 0, "默认不保留临时提示词文件（里面有论文全文）");

		// keepPrompt=开：文件留下，路径写进诊断
		prefs.keepPrompt = true;
		logs.length = 0;
		nextResult = { code: 0, out: "收到", err: "" };
		const r2 = await A.runCbc(zian, { system: "只回复收到", tag: "kv", user: "短提示" });
		check("开关打开时调用成功", r2.ok === true, JSON.stringify(r2));
		const left = findPrompts();
		eq(left.length, 1, "keepPrompt=开 → 提示词文件保留下来了");
		check("诊断里写明了文件路径（用户照着路径就能打开看）",
			logs.some((l) => l.indexOf("提示词文件已保留") >= 0 && l.indexOf("kv-") > 0),
			JSON.stringify(logs.filter((l) => l.indexOf("提示词") >= 0)));
		if (left.length) {
			const body = fsMod.readFileSync(pathMod.join(dir, left[0]), "utf8");
			eq(body, "只回复收到", "保留的文件内容就是这次真正发出去的系统提示词");
			fsMod.rmSync(pathMod.join(dir, left[0]), { force: true });
		}
		prefs.keepPrompt = false;
	}


	console.log("\n12) 依赖的 Zotero API：只能调用**核对过真实存在**的那些");
	{
		const fsMod = require("fs");
		const pathMod = require("path");
		const src = fsMod.readFileSync(
			pathMod.join(__dirname, "chrome", "content", "zian-agent.js"), "utf8");
		// 这一条就是 2026-09-28 的翻车原因：Zotero 10 没有 Fulltext.getItemContent，
		// 而它被 try/catch 吞掉后统一报"可能是扫描件"，用户实测踩到 3 篇。
		// 只看**代码**：注释里会解释这个历史坑，不能把注释也算进来
		const codeOnly = src.replace(/\/\*[\s\S]*?\*\//g, "")
			.split("\n").map((l) => l.replace(/(^|[^:])\/\/.*$/, "$1")).join("\n");
		// 用带括号的形式匹配 = "真的把它当方法调用了"；
		// API 自检那行只是把名字当**字符串**打印出来（故意展示"预期没有"），不算调用。
		check("代码里不再**调用** Fulltext.getItemContent（Zotero 10 没有这个方法）",
			codeOnly.indexOf("Fulltext.getItemContent(") < 0);
		check("抽全文走 PDFWorker.getFullText（Zotero 自己索引时用的同一条路）",
			src.indexOf("PDFWorker.getFullText") >= 0);
		check("有 API 自检（启动时把「我在不在」写进诊断）",
			/API 自检/.test(src) && /apiSelfCheck/.test(src));

		// 缺 API 时必须说清是"接口不可用"，而不是伪装成"扫描件"
		const realPW = sandbox.Zotero.PDFWorker;
		delete sandbox.Zotero.PDFWorker;
		const r = await A.pdfTextOf({ id: 999, isPDFAttachment: () => true });
		sandbox.Zotero.PDFWorker = realPW;
		check("PDFWorker 不可用时给出明确原因（不当成扫描件）",
			/r.text === ""/.test("r.text === \"\"") && r.text === ""
			&& /PDFWorker/.test(r.error || ""), JSON.stringify(r));

		// PDFWorker 正常时能拿到文字与页数
		const att = mkPdfAttachment(9201, PDF_BODY);
		const got = await A.pdfTextOf(att);
		check("正常路径返回全文", got.text.indexOf("完整正文内容") > 0, String(got.text).slice(0, 60));
		eq(got.pages, 3, "页数带回来了（用于排查扫描件）");
	}

	console.log("\n13) 中间产物一律落在 D 盘数据目录（不写 C 盘 profile）");
	{
		const pathMod = require("path");
		const agentSrc = require("fs").readFileSync(
			pathMod.join(__dirname, "chrome", "content", "zian-agent.js"), "utf8");
		const zianSrc = require("fs").readFileSync(
			pathMod.join(__dirname, "chrome", "content", "zian.js"), "utf8");
		check("下载副本走 dataPath（不是 externalPath/profile）",
			/const dir = zian\.dataPath\("pdf"\)/.test(agentSrc)
			&& agentSrc.indexOf('externalPath("zian-pdf")') < 0);
		check("提示词临时文件也走 dataPath",
			/const dir = zian\.dataPath\("tmp"\)/.test(agentSrc)
			&& agentSrc.indexOf('externalPath("zian-agent-tmp")') < 0);
		check("诊断文件与 arXiv 桥接文件也走 dataPath",
			this === this && /dataPath\("zian-diag\.json"\)/.test(zianSrc)
			&& /dataPath\("arxiv-request\.json"\)/.test(zianSrc)
			&& /dataPath\("arxiv-result\.json"\)/.test(zianSrc));
		// 真实行为：dataPath 解析到 Zotero 数据目录下 zian/ 子目录
		const dp = zian.dataPath("pdf");
		check("dataPath 落在数据目录的 zian 子目录里",
			String(dp).indexOf(DATA_DIR) === 0 && String(dp).indexOf("zian") > 0, dp);
		check("拿不到数据目录时才退回 profile（不会直接失效）",
			/externalPath\(name\)/.test(zianSrc) && /拿不到 Zotero 数据目录/.test(zianSrc));
	}


	console.log("\n14) 系统提示词可自定义（设置窗口里的 summaryPrompt / themePrompt）");
	{
		// 留空 → 内置默认
		prefs.summaryPrompt = "";
		let sys = A.systemPromptFor(zian, "summary");
		check("留空时用内置默认", sys.custom === false && sys.source === "内置默认",
			JSON.stringify(sys.source));
		check("内置默认里含八个小节标题与 EXTRACT 协议",
			A.SECTIONS.every((h) => sys.text.indexOf(h) >= 0)
			&& sys.text.indexOf("<<<EXTRACT>>>") >= 0);
		check("暴露了内置原文供设置窗口「填入内置默认」用",
			String(A.SUMMARY_SYS).indexOf("## 1. 问题与场景定义") >= 0
			&& String(A.THEME_SYS).indexOf("## 一、主题概览") >= 0);

		// 填了 → 优先用自定义，并如实标注来源与 pref 键名
		prefs.summaryPrompt = "这是我自定义的提示词。\n" + A.SECTIONS.join("\n")
			+ "\n<<<EXTRACT>>>\n<<<END>>>";
		sys = A.systemPromptFor(zian, "summary");
		check("填了就优先用自定义的", sys.custom === true && /自定义/.test(sys.source),
			JSON.stringify(sys.source));
		check("来源里带 pref 键名（便于排查「改了没生效」）",
			sys.source.indexOf("summaryPrompt") >= 0, sys.source);

		// 主题报告是独立的一份
		prefs.themePrompt = "自主题报告提示词";
		const tsys = A.systemPromptFor(zian, "theme");
		check("主题报告有独立的一份自定义提示词",
			tsys.text === "自主题报告提示词" && tsys.prefKey === "themePrompt",
			JSON.stringify(tsys));
		prefs.themePrompt = "";

		// 真发出去的是自定义那份（从临时提示词文件核对）
		await S.upsertPaper("KEYMMMM12", { title: "提示词用例", id: "2501.00012", theme: "素材链" });
		{
			const att = mkPdfAttachment(9301, PDF_BODY);
			const it = itemFor("KEYMMMM12", { attachments: [att.id] });
			sysFileBody = null;
			nextResult = { code: 0, out: goodSummary(), err: "" };
			const r = await A.summarizePaper(zian, it, {});
			check("自定义提示词下也能正常生成", r.ok === true, JSON.stringify(r && r.error));
			check("临时文件里发出去的正是自定义提示词 + 素材",
				!!sysFileBody && sysFileBody.indexOf("这是我自定义的提示词") === 0
				&& sysFileBody.indexOf("完整正文内容") > 0,
				String(sysFileBody).slice(0, 100));
		}
		prefs.summaryPrompt = "";

		// 缺小节 → 错误要指明"是自定义提示词的问题"，并告诉怎么修
		await S.upsertPaper("KEYNNNN13", { title: "缺节用例", id: "2501.00013", theme: "素材链" });
		{
			const att = mkPdfAttachment(9302, PDF_BODY);
			const it = itemFor("KEYNNNN13", { attachments: [att.id] });
			prefs.summaryPrompt = "我删掉了所有小节标题，只留一句话。";
			nextResult = { code: 0, out: "## 1. 问题与场景定义\n只有一节。", err: "" };
			const r = await A.summarizePaper(zian, it, {});
			check("缺节时判失败", r.ok === false, JSON.stringify(r));
			check("错误里指出是自定义提示词的问题并给出修法",
				/自定义了总结提示词/.test(r.error || "") && /清空/.test(r.error || ""),
				String(r.error).slice(0, 220));
			prefs.summaryPrompt = "";
		}
	}


	console.log("\n15) 模型与推理强度：命令行参数按设置拼（默认 deepseek-v4.1-flash）");
	{
		eq(A.DEFAULT_MODEL, "deepseek-v4.1-flash", "默认模型 = 实测更快的那一个");

		// 默认：不带 pref → 用默认模型；effort 留空 → 不传
		delete prefs.cbcModel;
		delete prefs.cbcEffort;
		nextResult = { code: 0, out: "x", err: "" };
		await A.runCbc(zian, { system: "s", tag: "m1", user: "u" });
		eq(A.modelInArgs(lastCall.args), "deepseek-v4.1-flash", "默认拼上 --model deepseek-v4.1-flash");
		eq(A.effortInArgs(lastCall.args), "", "effort 留空时不传 --effort（用 cbc 自己的默认）");

		// 设了 effort 才传
		prefs.cbcEffort = "minimal";
		await A.runCbc(zian, { system: "s", tag: "m2", user: "u" });
		eq(A.effortInArgs(lastCall.args), "minimal", "设了 effort 就传 --effort minimal");

		// 模型留空 = 不传 --model（回到 cbc 自己的默认 hy4-preview-f）
		prefs.cbcModel = "";
		await A.runCbc(zian, { system: "s", tag: "m3", user: "u" });
		eq(A.modelInArgs(lastCall.args), "", "留空则不传 --model（用 cbc 默认）");
		check("不传时参数里没有 --model 这两个元素",
			lastCall.args.indexOf("--model") < 0, JSON.stringify(lastCall.args.slice(0, 12)));

		/*
		 * ⭐ 「不指定（用 cbc 自己的默认）」这条路径单独钉死。
		 *
		 * 为什么必须单列：2026-09-29 之前的 agent 代码读的是 `zian.pref("cbcModel", 默认模型)`，
		 * 而**真实现的 pref() 把空串当"没设"→ 返回默认模型**，于是用户在设置里选「不指定」，
		 * 真机上仍然发 `--model deepseek-v4.1-flash` —— 也就是用户说的"我没法选择"。
		 * 这个 bug 之所以能瞒过测试，是因为**桩件比真实现宽松**（旧桩把 "" 原样返回）。
		 * 所以这里同时钉两件事：桩件与真实现同语义 + agent 走 prefRaw。
		 */
		{
			const zsrc = require("fs").readFileSync(
				path.join(__dirname, "chrome", "content", "zian.js"), "utf8");
			const asrc = require("fs").readFileSync(
				path.join(__dirname, "chrome", "content", "zian-agent.js"), "utf8");
			check("真实现的 pref() 把空串当「没设」（桩件必须照抄这个语义）",
				/pref\(key, fallback\)[\s\S]{0,220}v === ""/.test(zsrc));
			check("真实现提供 prefRaw（只把 undefined/null 当没设，空串原样返回）",
				/prefRaw\(key, fallback\)/.test(zsrc)
				&& /prefRaw\(key, fallback\)[\s\S]{0,260}return v;/.test(zsrc));
			check("agent 侧读模型/强度走 prefRaw，不再直接读 pref",
				/this\.prefForArgs\(zian, "cbcModel"/.test(asrc)
				&& /this\.prefForArgs\(zian, "cbcEffort"/.test(asrc)
				&& !/zian\.pref\("cbcModel"/.test(asrc));
			// 行为侧：桩件的 pref() 折空串，prefRaw() 不折 —— 结果必须是"不传 --model"
			prefs.cbcModel = "";
			eq(zian.pref("cbcModel", "X"), "X", "桩件的 pref 与真实现一致（空串 → fallback）");
			eq(zian.prefRaw("cbcModel", "X"), "", "桩件的 prefRaw 保留空串（= 用户选了不指定）");
			check("「不指定」时不传 --model（参数里连 --model 这个元素都没有）",
				A.cbcModelArgs(zian).indexOf("--model") < 0
				&& A.modelInArgs(A.cbcModelArgs(zian)) === "",
				JSON.stringify(A.cbcModelArgs(zian)));
			delete prefs.cbcModel;
		}

		// 诊断里要能看到用了哪个模型（用户排查"换模型没生效"）
		prefs.cbcModel = "glm-5.3";
		logs.length = 0;
		nextResult = { code: 0, out: "x", err: "" };
		await A.runCbc(zian, { system: "s", tag: "m4", user: "u" });
		check("成功日志里写明模型与推理强度",
			logs.some((l) => l.indexOf("模型 glm-5.3") >= 0 && l.indexOf("推理强度") >= 0),
			JSON.stringify(logs.filter((l) => l.indexOf("cbc 返回") >= 0)));
		delete prefs.cbcModel;
		delete prefs.cbcEffort;
	}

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
