/*
 * zian-store.js 离线测试。
 *
 * 为什么这么测：这个模块是**插件自有库**的唯一入口 —— 用户的 AI 总结、
 * 人工修订的字段、主题调研报告全在里面。字段映射写错一个字母，
 * 表现就是"改了没反应"或"改一个字段把别的字段清了"，而且在 Zotero 里
 * 极难排查（要开诊断日志翻 diag）。所以这里在 node 里把真 SQL 跑一遍。
 *
 * 关键点：**不用假 SQL**。node 24 自带 `node:sqlite`，这里用它实现一个
 * 与 `Zotero.DBConnection` 同形的适配器，把 zian-store.js 里的每条 SQL
 * 真交给 SQLite 执行 —— 列名拼错、`ON CONFLICT` 语法错、参数个数不匹配
 * 都会当场报错，而不是等到用户点保存时才发现。
 *
 * 用法：node store_test.js
 */

const fs = require("fs");
const os = require("os");
const path = require("path");
const vm = require("vm");
const { DatabaseSync } = require("node:sqlite");

const SRC = path.join(__dirname, "chrome", "content", "zian-store.js");
const src = fs.readFileSync(SRC, "utf8");

let pass = 0;
let fail = 0;
const failures = [];
function ok(cond, label, extra) {
	if (cond) {
		pass++;
	}
	else {
		fail++;
		failures.push(label + (extra ? "  → " + extra : ""));
		console.log("  ✗ " + label + (extra ? "  → " + extra : ""));
	}
}
function eq(a, b, label) {
	ok(a === b, label, "期望 " + JSON.stringify(b) + "，实际 " + JSON.stringify(a));
}

/* ---------------------------------------------------------------- 真 SQL 适配器 */

/**
 * 用一个真 SQLite 文件实现 Zotero.DBConnection 的对外形状。
 *
 * 只实现 zian-store.js 真正用到的那几个方法：
 *   queryAsync / valueQueryAsync / closeDatabase
 * 语义照 db.js：
 *   - 位置参数 `?`
 *   - boolean 被拒绝（这里也拒绝，免得测试通过了线上却报错）
 *   - undefined 会被当成"没给参数" → 同样拒绝
 */
class SqliteDBConnection {
	constructor(p) {
		this.path = p;
		this.db = new DatabaseSync(p);
		this.calls = 0;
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
				throw new Error("Invalid boolean parameter " + i + " '" + v + "' [QUERY]");
			}
			if (v === undefined) {
				throw new Error("参数 " + i + " 是 undefined（db.js 会把它当成没给参数）");
			}
			return v;
		});
	}
	async queryAsync(sql, params) {
		this.calls++;
		const st = this.db.prepare(sql);
		const p = this._bind(params);
		if (/^\s*(select|pragma)/i.test(sql)) {
			return st.all(...p);
		}
		st.run(...p);
		return [];
	}
	async valueQueryAsync(sql, params) {
		this.calls++;
		const st = this.db.prepare(sql);
		const rows = st.all(...this._bind(params));
		if (!rows.length) {
			return false;
		}
		return Object.values(rows[0])[0];
	}
	async closeDatabase() {
		this.db.close();
	}
}

/* ---------------------------------------------------------------- 桩件 */

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "zian-store-test-"));
const DATA_DIR = path.join(TMP, "zotero-data");
fs.mkdirSync(DATA_DIR, { recursive: true });

const IOUtilsStub = {
	async makeDirectory(p) {
		fs.mkdirSync(p, { recursive: true });
	},
	async exists(p) {
		return fs.existsSync(p);
	},
	async copy(a, b) {
		fs.copyFileSync(a, b);
	},
	async remove(p) {
		fs.rmSync(p, { force: true });
	},
	async getChildren(p) {
		return fs.readdirSync(p).map((n) => path.join(p, n));
	},
};

const sandbox = {
	console,
	Date,
	JSON,
	Math,
	Set,
	Map,
	Array,
	Object,
	String,
	Number,
	Boolean,
	Promise,
	Error,
	RegExp,
	parseInt,
	parseFloat,
	isNaN,
	setTimeout,
	clearTimeout,
	IOUtils: IOUtilsStub,
	Zotero: {
		debug() {},
		DataDirectory: { dir: DATA_DIR },
		DBConnection: SqliteDBConnection,
	},
	Services: {
		dirsvc: {
			get() {
				return { path: path.join(TMP, "profile") };
			},
		},
	},
	Ci: { nsIFile: function () {} },
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

/* ---------------------------------------------------------------- 载入模块 */

console.log("== zian-store.js 离线测试 ==");
try {
	vm.runInContext(src, sandbox, { filename: SRC });
}
catch (e) {
	console.log("加载 zian-store.js 失败：" + e);
	process.exit(1);
}
const S = sandbox.ZIANStore;
ok(!!S, "ZIANStore 已导出到全局");

/* ---------------------------------------------------------------- 1. schema 文本 */

console.log("\n-- 1. schema 唯一真相（Python 迁移脚本也读这份文本）");
const schemaSql = (src.match(/`(CREATE (?:TABLE|INDEX)[^`]+)`/g) || []).map((s) => s.slice(1, -1));
eq(schemaSql.length, 5, "从源码里抽到 5 条 schema 语句（3 表 + 2 索引）");
for (const t of ["zian_papers", "zian_themes", "zian_meta"]) {
	ok(schemaSql.some((s) => new RegExp("CREATE TABLE IF NOT EXISTS " + t + "\\b").test(s)),
		"schema 里含 " + t);
}
ok(/CREATE INDEX IF NOT EXISTS idx_zian_papers_arxiv/.test(schemaSql.join("\n")),
	"schema 里有 arxiv 索引");
ok(/CREATE INDEX IF NOT EXISTS idx_zian_papers_theme/.test(schemaSql.join("\n")),
	"schema 里有 theme 索引");

/* ---------------------------------------------------------------- 2. 打开与建表 */

(async () => {
	console.log("\n-- 2. 打开：建目录 / 建表 / 自检");
	const conn = await S.open();
	ok(!!conn, "open() 返回连接");
	ok(S.isReady(), "isReady() 为真");
	const storePath = S.storePath();
	ok(fs.existsSync(storePath), "库文件真的被创建：" + storePath);
	ok(/[\\/]zian[\\/]zian-store\.sqlite$/.test(storePath), "库落在 数据目录/zian/zian-store.sqlite");

	const raw = new DatabaseSync(storePath);
	const tables = raw.prepare("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
		.all().map((r) => r.name);
	for (const t of ["zian_papers", "zian_themes", "zian_meta"]) {
		ok(tables.includes(t), "库里表 " + t + " 存在");
	}
	ok(!tables.includes("zz_zian_selftest"), "自检用的临时表已被清掉（不留垃圾）");
	const idx = raw.prepare("SELECT name FROM sqlite_master WHERE type='index'").all().map((r) => r.name);
	ok(idx.includes("idx_zian_papers_arxiv") && idx.includes("idx_zian_papers_theme"), "两个索引都建了");
	eq(raw.prepare("SELECT v FROM zian_meta WHERE k='schema_version'").get().v,
		String(S.SCHEMA_VERSION), "schema_version 已写入");
	raw.close();
	ok(S.takeDiag().some((l) => /自检（读\+写\+DROP）: 通过/.test(l)), "diag 里有自检通过记录");

	/* ------------------------------------------------------------ 3. 论文读写 */

	console.log("\n-- 3. 论文写入 / 读回 / 字段映射");
	const paper1 = await S.upsertPaper("ABCD2345", {
		id: "2503.06639",
		title: "Test Paper",
		authors: '["A","B"]',
		year: "2025",
		theme: "GRPO·理论基础",
		summary: "## 一、核心问题\n内容",
		extractionData: '{"sections":{}}',
		coreQuestion: "为什么会遗忘？",
		manualPhenomena: "人工填的现象",
		citationCount: 12,
	});
	eq(paper1.itemKey, "ABCD2345", "itemKey 回读");
	eq(paper1.id, "2503.06639", "arxiv_id → paper.id");
	eq(paper1.title, "Test Paper", "title");
	eq(paper1.coreQuestion, "为什么会遗忘？", "core_question → coreQuestion");
	eq(paper1.manualPhenomena, "人工填的现象", "manual_phenomena → manualPhenomena");
	eq(paper1.extractionData, '{"sections":{}}', "extraction_json → extractionData");
	eq(paper1.citationCount, 12, "citationCount 是数字");
	eq(paper1.theme, "GRPO·理论基础", "theme");
	ok(!!paper1.createdAt && !!paper1.updatedAt, "createdAt / updatedAt 自动写入");

	const again = await S.getPaper("ABCD2345");
	eq(again.coreQuestion, "为什么会遗忘？", "getPaper 读回同一份数据");
	eq(again.summary, "## 一、核心问题\n内容", "summary 里的换行没被破坏");

	/* ------------------------------------------------------------ 4. 局部更新 */

	console.log("\n-- 4. 局部更新不动其它字段（改一个字段把别的清空 = 灾难）");
	await S.upsertPaper("ABCD2345", { coreQuestion: "改过的核心问题" });
	const after = await S.getPaper("ABCD2345");
	eq(after.coreQuestion, "改过的核心问题", "被改的字段生效");
	eq(after.summary, "## 一、核心问题\n内容", "summary 没被动");
	eq(after.theme, "GRPO·理论基础", "theme 没被动");
	eq(after.manualPhenomena, "人工填的现象", "人工列没被动");
	eq(after.extractionData, '{"sections":{}}', "抽取 JSON 没被动");
	eq(await S.countPapers(), 1, "改字段不会多出一行（ON CONFLICT 生效）");

	await S.upsertPaper("ABCD2345", { manualPhenomena: "" });
	eq((await S.getPaper("ABCD2345")).manualPhenomena, "", "清空一个字段能做到（还原为 AI 值）");
	eq((await S.getPaper("ABCD2345")).summary, "## 一、核心问题\n内容", "清空人工列不影响 summary");

	/* ------------------------------------------------------------ 5. 键名与取值 */

	console.log("\n-- 5. 键名/取值防御");
	let threw = null;
	try {
		await S.upsertPaper("ABCD2345", { core_questoin: "拼错的列名" });
	}
	catch (e) {
		threw = e;
	}
	ok(!!threw, "拼错的字段名被拒绝（而不是静默丢弃）");
	ok(threw && /未知字段/.test(String(threw.message)), "报错信息指出是未知字段");

	threw = null;
	try {
		await S.upsertPaper("", { title: "x" });
	}
	catch (e) {
		threw = e;
	}
	ok(!!threw, "空 item_key 被拒绝");

	await S.upsertPaper("EFGH6789", {
		title: "Bool/Null 测试",
		citationCount: true,
		influentialCount: 0,
		authors: null,
		pdfUrl: undefined,
	});
	const b = await S.getPaper("EFGH6789");
	eq(b.citationCount, 1, "boolean true → 1（db.js 拒绝 boolean 参数）");
	eq(b.influentialCount, 0, "数字 0 不被当成空");
	eq(b.authors, "", "null → 空字符串");
	eq(b.pdfUrl, "", "undefined → 空字符串");

	/* ------------------------------------------------------------ 6. 多主题与统计 */

	console.log("\n-- 6. 多主题 `|` 与按主题计数");
	await S.upsertPaper("IJKL3456", { theme: "DPO·免参考|LLM遗忘" });
	const byTheme = await S.countByTheme();
	eq(byTheme.get("DPO·免参考"), 1, "多主题第一段计入");
	eq(byTheme.get("LLM遗忘"), 1, "多主题第二段也计入");
	ok(!byTheme.has("DPO·免参考|LLM遗忘"), "不会把整串当成一个主题");
	eq(byTheme.get("GRPO·理论基础"), 1, "单主题计数正确");
	const names = await S.distinctThemes();
	eq(names.length, 3, "去重后的主题数 = 3");
	ok(names.includes("DPO·免参考") && names.includes("LLM遗忘") && names.includes("GRPO·理论基础"),
		"主题清单内容正确");
	const ti = await S.themeIndex();
	eq(ti.get("IJKL3456"), "DPO·免参考|LLM遗忘", "themeIndex 给出条目→主题串");

	/* ------------------------------------------------------------ 7. 主题表 */

	console.log("\n-- 7. 主题表（关键词 / 父组 / 调研报告）");
	const t1 = await S.upsertTheme("GRPO·理论基础", {
		keywords: '["GRPO","RLVR"]',
		groupPath: "GRPO",
		paperCount: 30,
	});
	eq(t1.theme, "GRPO·理论基础", "主题名回读");
	eq(t1.keywords, '["GRPO","RLVR"]', "keywords 回读");
	eq(t1.paperCount, 30, "paperCount 是数字");
	eq(t1.analysis, "", "还没调研报告时为空");

	await S.upsertTheme("GRPO·理论基础", { analysis: "# 调研报告\n正文", analysisModel: "agent" });
	const t2 = await S.getTheme("GRPO·理论基础");
	eq(t2.analysis, "# 调研报告\n正文", "调研报告写入");
	eq(t2.analysisModel, "agent", "记录是谁写的");
	eq(t2.keywords, '["GRPO","RLVR"]', "补写报告不会清掉关键词");
	eq(t2.paperCount, 30, "补写报告不会清掉论文数");
	eq((await S.themes()).length, 1, "主题表只有 1 行");

	await S.upsertTheme("GRPO·理论基础", { stats: "## 统计\n- 论文 30 篇", statsAt: "2026-09-28" });
	const t3 = await S.getTheme("GRPO·理论基础");
	eq(t3.stats, "## 统计\n- 论文 30 篇", "统计块写入");
	eq(t3.statsAt, "2026-09-28", "统计生成时间写入");
	eq(t3.analysis, "# 调研报告\n正文", "补写统计不会清掉调研报告");
	eq(t3.keywords, '["GRPO","RLVR"]', "补写统计不会清掉关键词");

	threw = null;
	try {
		await S.upsertTheme("GRPO·理论基础", { analysys: "拼错" });
	}
	catch (e) {
		threw = e;
	}
	ok(!!threw, "主题里拼错的字段名同样被拒绝");

	threw = null;
	try {
		await S.upsertTheme("GRPO·理论基础", { theme: "改名" });
	}
	catch (e) {
		threw = e;
	}
	ok(!!threw, "主题改名走 upsert 的参数被拒绝（改主键会静默丢原行）");

	/* ------------------------------------------------------------ 8. meta */

	console.log("\n-- 8. meta 键值");
	await S.setMeta("migrated_at", "2026-09-28T00:00:00Z");
	eq(await S.getMeta("migrated_at"), "2026-09-28T00:00:00Z", "setMeta/getMeta 往返");
	eq(await S.getMeta("不存在的键"), null, "取不存在的键返回 null");

	/* ------------------------------------------------------------ 9. 持久化 */

	console.log("\n-- 9. 关掉再开：数据还在（换进程/重启 Zotero 的场景）");
	await S.close();
	ok(!S.isReady(), "close() 之后未就绪");
	const S2 = sandbox.ZIANStore;
	const n1 = await S2.countPapers();
	eq(n1, 3, "重开后论文数还是 3");
	eq((await S2.getPaper("ABCD2345")).coreQuestion, "改过的核心问题", "重开后字段还在");
	eq((await S2.getTheme("GRPO·理论基础")).analysis, "# 调研报告\n正文", "重开后主题报告还在");

	/* ------------------------------------------------------------ 10. 备份与清理 */

	console.log("\n-- 10. 备份 + 只留最近 N 份");
	const bak = await S2.backup(2);
	ok(bak.ok, "备份成功");
	ok(fs.existsSync(bak.path), "备份文件存在");
	const made = [];
	for (let i = 0; i < 3; i++) {
		// 时间戳只到秒，连做三次可能同名；手动改名保证有 4 份候选
		const p = storePath + ".bak-2026092800" + (10 + i) + "0" + i;
		fs.copyFileSync(storePath, p);
		made.push(p);
	}
	const kept = await S2.pruneBackups(storePath, 2);
	eq(kept, 2, "pruneBackups 保留 2 份");
	const left = fs.readdirSync(S2.storeDir()).filter((n) => n.includes(".bak-"));
	eq(left.length, 2, "目录里只剩 2 个备份文件");

	/* ------------------------------------------------------------ 11. summary */

	console.log("\n-- 11. 概况数字");
	await S2.upsertPaper("ABCD2345", { extraction_json: '{"a":1}' });
	const sum = await S2.summary();
	ok(sum.ok, "summary() 正常返回");
	eq(sum.papers, 3, "论文数");
	eq(sum.themes, 3, "主题数（按 papers.theme 拆开去重）");
	eq(sum.withSummary, 1, "有总结的论文数");
	eq(sum.withExtract, 1, "有抽取数据的论文数");
	eq(sum.analyzedThemes, 1, "已出调研报告的主题数");

	/* ------------------------------------------------------------ 12. 删除 */

	console.log("\n-- 12. 删库行");
	await S2.deletePaper("EFGH6789");
	eq(await S2.countPapers(), 2, "删除后少了一行");
	eq(await S2.getPaper("EFGH6789"), null, "被删的读回 null");

	/* ------------------------------------------------------------ 汇总 */

	console.log("\n== 结果 ==");
	console.log("  通过 " + pass + "，失败 " + fail);
	if (failures.length) {
		console.log("\n失败清单：");
		for (const f of failures) {
			console.log("  - " + f);
		}
	}
	try {
		fs.rmSync(TMP, { recursive: true, force: true });
	}
	catch (e) {}
	process.exit(fail ? 1 : 0);
})().catch((e) => {
	console.log("\n测试自身抛异常（多半是 SQL 或 API 用法错了）：");
	console.log(e && e.stack ? e.stack : e);
	process.exit(1);
});
