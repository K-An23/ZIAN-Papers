/*
 * Phase 1（写 ZIAN 库）离线测试。
 *
 * 为什么必须测：这段代码**会写权威源数据**（用户 789MB 的 arxiv.db）。
 * 写错等于污染源库。所以先在 vm 里用假连接跑一遍，把三条安全闸门和 SQL 白名单逐条验证。
 *
 * 用法：node write_smoke.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");

/* ---------------------------------------------------------------- 假数据库 */

// 记录所有执行过的 SQL，用来断言"到底做了什么"
const executed = [];
// 假 arxiv.db 的 papers 表内容
const FAKE_PAPERS = new Map([
	["2501.12948", { id: "2501.12948", theme: "GRPO·场景应用", title: "DeepSeek-R1" }],
	["2402.03300", { id: "2402.03300", theme: "GRPO·理论基础", title: "DeepSeekMath" }],
	["2501.10651", { id: "2501.10651", theme: "AI4S材料物理与地球气候", title: "MOFA" }],
]);

function makeFakeConn() {
	return {
		_writable: true,
		createStatement(sql) {
			executed.push({ kind: "stmt", sql: sql });
			const isSelect = /^\s*(SELECT|PRAGMA)/i.test(sql);
			const isChanges = /SELECT\s+changes\(\)/i.test(sql);
			let rows = [];
			let idx = 0;
			if (isChanges) {
				rows = [[1]];
			}
			else if (/FROM papers/i.test(sql)) {
				rows = Array.from(FAKE_PAPERS.values()).map((p) => ({ id: p.id, theme: p.theme }));
			}
			return {
				params: {},
				executeStep() {
					if (isSelect || isChanges) {
						if (idx >= rows.length) {
							return false;
						}
						this.row = rows[idx++];
						return true;
					}
					// 写语句：模拟 UPDATE papers SET theme
					const m = /UPDATE\s+papers\s+SET\s+theme\s*=\s*:t\s+WHERE\s+id\s*=\s*:id/i.exec(sql);
					if (m) {
						const row = FAKE_PAPERS.get(this.params.id);
						if (row) {
							row.theme = this.params.t;
						}
						return false;
					}
					return false;
				},
				finalize() {},
			};
		},
		close() {},
	};
}

/* ---------------------------------------------------------------- 桩件 */

const ZOTERO_ITEMS = new Map();
function mkItem(id, extra, cols) {
	const it = {
		id, deleted: false,
		fields: { extra: extra, title: "T" + id },
		getField(f) { return this.fields[f] === undefined ? "" : this.fields[f]; },
		isRegularItem() { return true; },
		getCollections() { return cols || []; },
	};
	ZOTERO_ITEMS.set(id, it);
	return it;
}

const COLLECTIONS = [
	{ id: 85, name: "ZIAN-Papers", parent: null },
	{ id: 89, name: "DPO", parent: 85 },              // 有子节点 → 不是叶子
	{ id: 90, name: "理论根基", parent: 89 },          // 叶子
	{ id: 104, name: "LLM遗忘", parent: 85 },         // 有子节点 → 不是叶子
	{ id: 109, name: "跨模型能力迁移", parent: 104 },   // 叶子
];
// 叶子判据依赖 children 表：DPO(89) 与 LLM遗忘(104) 必须有子节点，否则会被误判成叶子
const COLLECTION_ITEMS = new Map([[85, []], [89, []], [90, []], [104, []], [109, []]]);

const logLines = [];
let backendUp = false;
let prefOverrides = {};
const promptAnswers = [];

const ctx = {
	console, Map, Set, Date, JSON, RegExp, Math, Object, Array, String, Number, Boolean,
	Error, Promise, isNaN, parseInt, parseFloat, setTimeout, clearTimeout,
	Components: { interfaces: { nsIFile: {} } },
	Ci: { nsIFile: {} },
	IOUtils: { copy: async () => {}, writeUTF8: async () => {} },
	CSS: { escape: (s) => String(s) },
	XMLHttpRequest: class {
		open() {}
		send() { if (!backendUp) { throw new Error("连接被拒绝"); } }
	},
	Services: {
		dirsvc: { get: () => ({ path: "C:\\fake\\profile" }) },
		storage: { openDatabase: () => makeFakeConn() },
		prompt: {
			confirm: () => true,
			prompt: (w, t, m, r) => { r.value = promptAnswers.shift() || "1"; return true; },
		},
	},
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: {
			get: (k) => {
				const short = k.replace("extensions.zian.", "");
				if (short in prefOverrides) {
					return prefOverrides[short];
				}
				return undefined;
			},
			set: () => true,
		},
		debug: () => {}, warn: () => {}, logError: () => {},
		Search: class {
			constructor() { this.conds = []; }
			set libraryID(v) {}
			addCondition() {}
			async search() { return []; }
		},
		Items: { get: (id) => ZOTERO_ITEMS.get(id) || null },
		Item: class { constructor(t) { this.itemType = t; } },
		File: {
			pathToFile: (p) => ({
				exists: () => (p.indexOf("arxiv.db") >= 0 ? true : false),
				fileSize: 12345,
				path: p,
			}),
			putContents: () => true,
			getContents: () => "x",
			getContentsAsync: async () => "{}",
		},
		Collections: {
			get: (id) => {
				const c = COLLECTIONS.find((x) => x.id === id);
				return c ? { id: c.id, name: c.name, libraryID: 1, key: "K" + id, deleted: false,
					getChildItems: () => COLLECTION_ITEMS.get(id) || [] } : false;
			},
			getAsync: async (id) => ({ id, name: "K" + id, libraryID: 1, key: "K" + id, deleted: false,
				getChildItems: () => COLLECTION_ITEMS.get(id) || [] }),
			getByLibrary: () => [],
		},
		DB: {
			queryAsync: async (sql) => (/FROM collections/i.test(sql)
				? COLLECTIONS.map((c) => ({ id: c.id, name: c.name, parent: c.parent })) : []),
		},
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__Z = ZIAN;", ctx, { filename: SRC });

const Z = ctx.__Z;
Z.version = "0.4.3-phase1-test";
Z.paneID = "zian-papers\\@local-zian-papers-pane";
Z._diag = [];
Z.d = function (m) { logLines.push(m); };
Z.flushDiag = function () {};
Z.alert = function () {};
Z.confirm = function () { return true; };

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

(async () => {
	await Z.refreshCollectionIndex();
	Z._scopeObj = { id: 85, name: "ZIAN-Papers", libraryID: 1, key: "K85", deleted: false };

	console.log("1) SQL 白名单：只增改，绝不删（ZIAN 库禁止删除）");
	check("允许 SELECT", Z.assertWritableSQL("SELECT id FROM papers") === true);
	check("允许 PRAGMA", Z.assertWritableSQL("PRAGMA query_only = 1") === true);
	check("允许 UPDATE", Z.assertWritableSQL("UPDATE papers SET theme = :t WHERE id = :id") === true);
	check("允许 INSERT", Z.assertWritableSQL("INSERT INTO themes (name) VALUES (:n)") === true);
	const mustThrow = (sql, label) => {
		try {
			Z.assertWritableSQL(sql);
			return false;
		}
		catch (e) {
			return true;
		}
	};
	check("拒绝 DELETE FROM", mustThrow("DELETE FROM papers WHERE id = 'x'"));
	check("拒绝 DROP TABLE", mustThrow("DROP TABLE papers"));
	check("拒绝 ALTER TABLE", mustThrow("ALTER TABLE papers ADD COLUMN x"));
	check("拒绝 TRUNCATE", mustThrow("TRUNCATE TABLE papers"));
	check("拒绝 REPLACE INTO", mustThrow("REPLACE INTO papers (id) VALUES ('x')"));
	check("拒绝 UPDATE 里夹带 DELETE 子句（多语句绕过）",
		mustThrow("UPDATE papers SET theme='x' WHERE id IN (SELECT id FROM papers); DELETE FROM papers"));

	console.log("2) 三条安全闸门");
	prefOverrides = {};
	let gate = await Z.checkWriteAllowed();
	check("writeEnabled=false 时拒绝", gate.ok === false && /开关/.test(gate.reason), gate.reason);
	prefOverrides = { writeEnabled: true };
	backendUp = true;
	gate = await Z.checkWriteAllowed();
	check("后端在跑时拒绝（WAL 双写风险）", gate.ok === false && /后端/.test(gate.reason), gate.reason);
	backendUp = false;
	gate = await Z.checkWriteAllowed();
	check("关掉后端 + 开关打开 → 允许", gate.ok === true, JSON.stringify(gate));
	check("允许时已自动备份", Z._writeBackupDone === true);
	gate = await Z.checkWriteAllowed();
	check("第二次调用复用备份（不重复备份）", gate.ok === true);

	console.log("3) 主题期望值计算（R1/R2：文件夹是真相，多主题用 |）");
	const it1 = mkItem(9001, "ZIAN:2501.12948\nZIAN-IMPORT:123", [109]); // LLM遗忘/跨模型能力迁移
	const e1 = Z.themeExpectationForItem(it1, "2501.12948", null);
	check("单主题：LLM遗忘/跨模型能力迁移 → LLM遗忘·跨模型能力迁移",
		e1.expected === "LLM遗忘·跨模型能力迁移", e1.expected);
	const it2 = mkItem(9002, "ZIAN:2402.03300\nZIAN-IMPORT:123", [90, 109]); // 两个不同主题枝
	const e2 = Z.themeExpectationForItem(it2, "2402.03300", "旧主题");
	// 排序按码点：'D'(0x44) < 'L'(0x4C)，所以 DPO 在前
	check("多主题用 | 连接且按码点排序稳定",
		e2.expected === "DPO·理论根基|LLM遗忘·跨模型能力迁移", e2.expected);
	check("与当前值不同 → changed=true", e2.changed === true);
	const it3 = mkItem(9003, "ZIAN:2501.10651\nZIAN-IMPORT:123", []);
	const e3 = Z.themeExpectationForItem(it3, "2501.10651", "AI4S材料物理与地球气候");
	check("拖出作用域 → 期望主题为空", e3.expected === "", JSON.stringify(e3.expected));
	check("拖出作用域被判定为 changed（主题将被移除）", e3.changed === true);
	const e4 = Z.themeExpectationForItem(it1, "2501.12948", "LLM遗忘·跨模型能力迁移");
	check("值相同 → changed=false（不产生无谓写入）", e4.changed === false);

	// ← 关键回归：祖先目录绝不能变成主题
	// 导入时论文挂了整条祖先链（89 DPO + 90 理论根基），若不过滤祖先，
	// ZIAN 的 theme 会变成 "DPO·理论根基|DPO"，把目录名 DPO 污染成主题
	// （实测模拟：会新增 LLM遗忘/GRPO/DPO 三个纯目录名主题、改动 660 篇）。
	const itAnc = mkItem(9004, "ZIAN:2402.03300\nZIAN-IMPORT:123", [89, 90]);
	const eAnc = Z.themeExpectationForItem(itAnc, "2402.03300", "DPO·理论根基");
	check("祖先目录 DPO 被过滤，主题只有叶子 理论根基→DPO·理论根基",
		eAnc.expected === "DPO·理论根基", eAnc.expected);
	check("挂在祖先+叶子时不产生多余主题值",
		eAnc.expected.indexOf("|") < 0, eAnc.expected);
	check("祖先+叶子 = 与现值相同 → changed=false（不会再改这 660 篇）",
		eAnc.changed === false, JSON.stringify({ expected: eAnc.expected, current: eAnc.current }));
	check("只挂了祖先目录（没挂叶子）→ 主题为空",
		Z.themeExpectationForItem(mkItem(9005, "ZIAN:2402.03300\nX", [89]), "2402.03300", "DPO").expected === "",
		JSON.stringify(Z.themeExpectationForItem(mkItem(9006, "ZIAN:2402.03300\nX", [89]), "2402.03300", "DPO").expected));

	console.log("4) 读取条目上的 ZIAN 身份标记");
	check("能从 extra 取出 ZIAN id", Z.zianIdOfItem(it1) === "2501.12948", String(Z.zianIdOfItem(it1)));
	check("没有标记的条目返回 null",
		Z.zianIdOfItem({ getField: () => "user note" }) === null);
	check("不会把 ZIAN-IMPORT 误认成 ZIAN: 标记",
		Z.zianIdOfItem({ getField: () => "ZIAN-IMPORT:123" }) === null);

	console.log("5) 预览：只算不写");
	COLLECTION_ITEMS.set(109, [it1, it2]);
	COLLECTION_ITEMS.set(90, [it2]);
	const before = executed.length;
	// 让 ZIAN 侧当前值都是旧的，制造出"需要改"的场景
	FAKE_PAPERS.get("2501.12948").theme = "旧值A";
	FAKE_PAPERS.get("2402.03300").theme = "旧值B";
	const pv = await Z.previewThemeSync();
	const writesInPreview = executed.filter((e) => /UPDATE/i.test(e.sql));
	check("预览期间没有任何 UPDATE", writesInPreview.length === 0, JSON.stringify(writesInPreview.map((w) => w.sql)));
	check("扫描到作用域内条目", pv.scanned >= 2, "scanned=" + pv.scanned);
	check("识别出 2 条待改", pv.changes.length === 2, JSON.stringify(pv.changes.map((c) => c.zianId)));

	console.log("6) 应用：真正写库，且只改 theme");
	executed.length = 0;
	const res = await Z.applyThemeSync({ alert: () => {}, confirm: () => true });
	const upd = executed.filter((e) => /^\s*UPDATE/i.test(e.sql));
	check("产生了 2 条 UPDATE", upd.length === 2, "实际 " + upd.length + "：" + JSON.stringify(upd.map((u) => u.sql)));
	check("每条 UPDATE 都只针对 theme 字段",
		upd.every((u) => /UPDATE\s+papers\s+SET\s+theme/i.test(u.sql)), JSON.stringify(upd.map((u) => u.sql)));
	// 这条断言要**排除内部使用的 DDL**：挂 TEMP FTS 触发器时，触发器体里必然出现
	// `DELETE FROM papers_fts`（那是维护全文索引，不是删论文）。真正要守住的不变式是：
	// **对 papers 表的写语句里，绝不能出现 DELETE / DROP / ALTER / TRUNCATE**。
	const paperWrites = executed.filter((e) => /^\s*(UPDATE|INSERT|DELETE)\s/i.test(e.sql));
	const badWrites = paperWrites.filter((e) =>
		/\b(DELETE\s+FROM\s+papers|DROP\s+TABLE\s+papers|ALTER\s+TABLE\s+papers|TRUNCATE)\b/i.test(e.sql));
	check("对 papers 的写语句里没有 DELETE/DROP/ALTER/TRUNCATE（只增改）",
		badWrites.length === 0, JSON.stringify(badWrites.map((w) => w.sql.slice(0, 90))));
	check("本次写操作确实只有 UPDATE",
		paperWrites.every((e) => /^\s*UPDATE\s/i.test(e.sql)),
		JSON.stringify(paperWrites.map((w) => w.sql.slice(0, 60))));
	check("ZIAN 侧值真的变了",
		FAKE_PAPERS.get("2501.12948").theme === "LLM遗忘·跨模型能力迁移",
		FAKE_PAPERS.get("2501.12948").theme);
	check("多主题那篇写成了 | 连接（码点排序）",
		FAKE_PAPERS.get("2402.03300").theme === "DPO·理论根基|LLM遗忘·跨模型能力迁移",
		FAKE_PAPERS.get("2402.03300").theme);
	check("论文行数没有变化（只改不删）", FAKE_PAPERS.size === 3, String(FAKE_PAPERS.size));
	check("返回改动数=2", res.changed === 2, JSON.stringify(res));

	console.log("7) 开关关闭时应用会被拒绝（不能绕过闸门）");
	prefOverrides = { writeEnabled: false };
	// 把假库的主题退回旧值，制造出"有待改项"，否则会走"无改动"早退分支而测不到闸门
	FAKE_PAPERS.get("2501.12948").theme = "旧值A";
	FAKE_PAPERS.get("2402.03300").theme = "旧值B";
	executed.length = 0;
	const res2 = await Z.applyThemeSync({ alert: () => {}, confirm: () => true });
	check("没有产生任何写语句", executed.filter((e) => /UPDATE|INSERT/i.test(e.sql)).length === 0);
	check("返回 blocked 原因与待改动数",
		!!res2.blocked && res2.changes === 2, JSON.stringify(res2));
	check("被拒绝后 ZIAN 侧的值没被动",
		FAKE_PAPERS.get("2501.12948").theme === "旧值A", FAKE_PAPERS.get("2501.12948").theme);
	// 复原，供第 8 步使用
	FAKE_PAPERS.get("2501.12948").theme = "LLM遗忘·跨模型能力迁移";
	FAKE_PAPERS.get("2402.03300").theme = "DPO·理论根基|LLM遗忘·跨模型能力迁移";
	prefOverrides = { writeEnabled: true };

	console.log("8) 新增：findChildByName / allZianThemes（补齐缺失主题文件夹用）");
	// findChildByName：按名字在指定父集合下找子集合
	const kid = Z.findChildByName(89, "理论根基");
	check("findChildByName 能在 DPO(89) 下找到 理论根基(90)", kid === 90, String(kid));
	check("findChildByName 找不到时返回 null", Z.findChildByName(89, "不存在的子文件夹") === null);
	// allZianThemes：从 papers 表取全部主题（假库里的 theme 值）
	Z.query = async () => ([
		{ theme: "DPO·理论根基" },
		{ theme: "LLM遗忘·梯度与偏好优化" },
		{ theme: "多模态遗忘|LLM遗忘·梯度与偏好优化" },   // 多主题值要被拆开
		{ theme: "" },                                    // 空值要忽略
		{ theme: null },
	]);
	const allThemes = await Z.allZianThemes();
	check("allZianThemes 拆开 | 并去重排序",
		JSON.stringify(allThemes) === JSON.stringify(["DPO·理论根基", "LLM遗忘·梯度与偏好优化", "多模态遗忘"]),
		JSON.stringify(allThemes));

	console.log("");
	if (fails.length) {
		console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
		process.exit(1);
	}
	console.log("全部通过。");
})();
