/*
 * 面板「可编辑字段」+ 结构化统计 + 笔记的离线测试。
 *
 * 解耦后这条写路径的目标是**插件自有库**（zian-store），不再是 outbox + Python 执行器，
 * 所以本文件里原来那几条"闸门 / 生成 UPDATE papers / 白名单"的用例已经删掉
 * （那些行为不存在了，继续留着就是假测试）。数据通路本身由 decouple_test.js 覆盖。
 *
 * 这里保留并继续锁住的是**界面与契约**部分：
 *   1. EDIT_FIELDS 与 locale/*.ftl 的 l10n 契约（漏了只表现为"Info 行注册失败"，极难查）
 *   2. 编辑按钮切换编辑器、保存真的写库、人工值有「还原为 AI 值」入口
 *   3. AI 抽取值以可读形式给参考（不让人直接编辑 JSON）
 *   4. extraction_data 解析（四类结构化统计、坏数据降级）
 *   5. 笔记里带上结构化统计（路线图要求"在下面展示"）
 *
 * 用法：node edit_test.js
 */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");

/* ---------------------------------------------------------------- 极简 DOM 桩 */

let nodeSeq = 0;
function makeNode(tag) {
	const node = {
		tagName: String(tag).toUpperCase(),
		_nodeId: ++nodeSeq,
		children: [],
		attributes: {},
		listeners: {},
		style: {},
		textContent: "",
		value: "",
		rows: 0,
		ownerDocument: null,
		setAttribute(k, v) {
			this.attributes[k] = v;
			if (k === "class") {
				this.className = v;
			}
			// 真 DOM 会把 style 属性解析成 CSSStyleDeclaration；
			// 桩件也必须这样，否则 el() 写的 "display:none" 在测试里读不到（踩过）
			if (k === "style") {
				for (const part of String(v).split(";")) {
					const i = part.indexOf(":");
					if (i > 0) {
						const prop = part.slice(0, i).trim();
						const val = part.slice(i + 1).trim();
						if (prop) {
							this.style[prop] = val;
						}
					}
				}
			}
		},
		getAttribute(k) {
			return this.attributes[k];
		},
		appendChild(c) {
			this.children.push(c);
			c.parentNode = this;
			return c;
		},
		removeChild(c) {
			const i = this.children.indexOf(c);
			if (i >= 0) {
				this.children.splice(i, 1);
			}
			return c;
		},
		replaceChild(newNode, oldNode) {
			const i = this.children.indexOf(oldNode);
			if (i >= 0) {
				this.children[i] = newNode;
			}
			newNode.parentNode = this;
			return oldNode;
		},
		replaceChildren() {
			this.children = [];
			this.textContent = "";
		},
		remove() {
			if (this.parentNode) {
				this.parentNode.removeChild(this);
			}
		},
		addEventListener(type, fn) {
			(this.listeners[type] = this.listeners[type] || []).push(fn);
		},
		dispatch(type, ev) {
			for (const fn of (this.listeners[type] || [])) {
				fn(ev || {});
			}
		},
		focus() {
			this.focused = true;
		},
		querySelector(sel) {
			const cls = sel.replace(/^\./, "");
			// 真 DOM 的 querySelector 会先看节点自身，桩件也必须这样，
			// 否则 row.querySelector('.zian-edit') 会漏掉 row 自己（测试踩过）
			if (this.className === cls) {
				return this;
			}
			return this._find((n) => n.className === cls);
		},
		_find(pred) {
			for (const c of this.children) {
				if (pred(c)) {
					return c;
				}
				const r = c._find ? c._find(pred) : null;
				if (r) {
					return r;
				}
			}
			return null;
		},
		_findAll(pred, out) {
			out = out || [];
			for (const c of this.children) {
				if (pred(c)) {
					out.push(c);
				}
				if (c._findAll) {
					c._findAll(pred, out);
				}
			}
			return out;
		},
		click() {
			for (const fn of (this.listeners.click || [])) {
				fn({});
			}
		},
	};
	return node;
}

function makeDoc() {
	const doc = {
		createElementNS(ns, tag) {
			const n = makeNode(tag);
			n.ownerDocument = doc;
			return n;
		},
	};
	return doc;
}

/* ---------------------------------------------------------------- 桩件 */

let prefOverrides = {};
let backendUp = false;
const alerted = [];

const ctx = {
	console,
	// 必须用**真的**定时器：面板里"点＋添加一条就长出输入框"是靠 setTimeout(0) 触发的，
	// 失焦保存也有 150ms 延迟。桩成空函数的话这两条路径根本不会执行（测试会误报）。
	setTimeout: (fn, ms) => global.setTimeout(fn, Math.min(ms || 0, 5)),
	clearTimeout: (id) => global.clearTimeout(id),
	setInterval: () => 0,
	clearInterval: () => {},
	HTML_NS: "http://www.w3.org/1999/xhtml",
	CSS: { escape: (s) => String(s) },
	IOUtils: { readUTF8: async () => "{}" },
	PathUtils: { join: (...a) => a.join("\\") },
	Services: {},
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: {
			get: (k) => {
				const short = k.replace("extensions.zian.", "");
				return (short in prefOverrides) ? prefOverrides[short] : undefined;
			},
			set: () => true,
		},
		debug: () => {}, warn: () => {}, logError: () => {},
		getMainWindow: () => ({ document: makeDoc() }),
		File: {
			pathToFile: (p) => ({ exists: () => true, fileSize: 1, path: p }),
			getContentsAsync: async () => "{}",
		},
		Items: { get: () => null },
		Item: class { constructor(t) { this.itemType = t; } },
		Search: class {
			async search() { return []; }
		},
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + "\n;globalThis.__Z = ZIAN;\nglobalThis.__EDIT_FIELDS = EDIT_FIELDS;", ctx, { filename: SRC });

const Z = ctx.__Z;
const logLines = [];
Z._diag = [];
Z.d = (m) => logLines.push(m);
Z.flushDiag = () => {};
Z.alert = (win, msg) => alerted.push(msg);
Z.confirm = () => true;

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

/* 用一个内存版自有库顶替真库：本文件只验证"界面与契约"，
 * 真 SQL 与字段合并语义由 decouple_test.js + store_test.js 覆盖。 */
const storeRows = {};
const storeWrites = [];
Z.store = {
	isReady: () => true,
	async open() {},
	async backup() { return { ok: true, path: "fake" }; },
	async getPaper(k) { return storeRows[k] ? Object.assign({}, storeRows[k]) : null; },
	async upsertPaper(k, patch) {
		storeWrites.push({ key: k, patch: patch });
		storeRows[k] = Object.assign({}, storeRows[k] || {}, patch);
		return Object.assign({}, storeRows[k]);
	},
};

const eq2 = (a, b, name) =>
	check(name, a === b, "期望 " + JSON.stringify(b) + "，实际 " + JSON.stringify(a));

const FIELDS = ctx.__EDIT_FIELDS;

(async () => {
	console.log("0) EDIT_FIELDS 契约（列名 / 界面形态 / 可编辑）");
	const expect = {
		coreQuestion: "core_question",
		manualPhenomena: "manual_phenomena",
		manualSolutions: "manual_solutions",
	};
	check("三个可编辑字段齐全且列名正确",
		FIELDS.length === 3 && FIELDS.every((f) => expect[f.key] === f.col),
		JSON.stringify(FIELDS.map((f) => f.key + "=" + f.col)));
	check("每个字段都声明了界面形态 kind（line/text/solution）",
		FIELDS.every((f) => ["line", "text", "solution"].indexOf(f.kind) >= 0),
		JSON.stringify(FIELDS.map((f) => f.key + ":" + f.kind)));
	check("每个字段都可编辑（用户在面板里点条目即改）",
		FIELDS.every((f) => f.editable === true));
	check("方法/方案用 solution 形态（两个输入格，不用冒号拼串）",
		FIELDS.find((f) => f.key === "manualSolutions").kind === "solution");
	check("不再依赖 l10n / human / rows 这些旧字段（Info 栏那套已撤掉）",
		FIELDS.every((f) => f.l10n === undefined && f.human === undefined && f.rows === undefined));
	{
		// ftl 里必须留着侧栏区块与竖栏图标两条 —— 少一条表现为"名称不显示"，
		// 而竖栏那条写成普通消息会让图标旁边多出一段字（实测踩过），所以这里锁住写法。
		const fsx = require("fs");
		const pathx = require("path");
		const problems = [];
		for (const loc of ["zh-CN", "en-US"]) {
			const p = pathx.join(__dirname, "locale", loc, "zian.ftl");
			let txt = "";
			try {
				txt = fsx.readFileSync(p, "utf8");
			}
			catch (e) {
				problems.push(loc + "(文件缺失)");
				continue;
			}
			if (txt.indexOf("zian-pane-header =") < 0) {
				problems.push(loc + "/zian-pane-header");
			}
			if (!/zian-pane-sidenav =\s*\n\s+\.tooltiptext =/.test(txt)) {
				problems.push(loc + "/zian-pane-sidenav 必须是 .tooltiptext 属性写法");
			}
			// 只看是否还**定义**了这些消息（注释里提到它们是有意保留的历史说明）
			if (/^zian-info-/m.test(txt)) {
				problems.push(loc + "/仍有 zian-info-* 定义残留（Info 栏那三行已撤掉）");
			}
		}
		check("两个语种的 ftl：区块标题在、竖栏用 .tooltiptext、没有 Info 栏残留",
			problems.length === 0, problems.join("、"));
	}

	console.log("\n1) 字段解析：三种存量格式都要能读懂");
	{
		const asJson = Z.parseItems('[{"method":"VC-GRPO","solution":"加方差上界"},{"method":"","solution":"纯文本行"}]', "solution");
		check("JSON 数组 → 两条，方法/方案都在",
			asJson.length === 2 && asJson[0].method === "VC-GRPO" && asJson[0].solution === "加方差上界"
			&& asJson[1].method === "" && asJson[1].solution === "纯文本行",
			JSON.stringify(asJson));
		const asText = Z.parseItems("现象甲\n- 现象乙\n\n· 现象丙", "text");
		check("多行纯文本 → 每行一条（去掉 -/·/• 前缀与空行）",
			asText.length === 3 && asText.map((x) => x.solution).join("|") === "现象甲|现象乙|现象丙",
			JSON.stringify(asText));
		const asPairs = Z.parseItems("方法A：方案A\n没有冒号的一行", "solution");
		check("「方法：方案」文本行 → 拆成方法与方案",
			asPairs[0].method === "方法A" && asPairs[0].solution === "方案A"
			&& asPairs[1].method === "" && asPairs[1].solution === "没有冒号的一行",
			JSON.stringify(asPairs));
		check("空值 → 空数组（面板显示「空」而不是 (null)）",
			Z.parseItems("", "text").length === 0 && Z.parseItems(null, "text").length === 0);
		check("坏 JSON 不抛错，降级当文本处理",
			Z.parseItems("[不是合法 json", "text").length === 1);
	}
	{
		const items = [{ method: "M1", solution: "S1" }, { method: "", solution: "S2" }];
		const s = Z.serializeItems(items, "solution");
		check("方法·方案存成 JSON（避免用冒号拼串丢信息）", s.charAt(0) === "[", s);
		check("JSON 能原样往返", JSON.stringify(Z.parseItems(s, "solution")) === JSON.stringify(items));
		const t = Z.serializeItems([{ solution: "甲" }, { solution: "乙" }], "text");
		check("纯文本字段存成多行", t === "甲\n乙", JSON.stringify(t));
	}

	console.log("\n2) 保存：写自有库、只写这一列、值没变就不写");
	storeWrites.length = 0;
	storeRows["TESTKEY1"] = { coreQuestion: "旧值", manualPhenomena: "甲", theme: "T·1" };
	const fCore = FIELDS.find((f) => f.key === "coreQuestion");
	const fPhen = FIELDS.find((f) => f.key === "manualPhenomena");
	const item = { key: "TESTKEY1", id: 11 };
	const paper = Object.assign({}, storeRows["TESTKEY1"]);
	{
		const r = await Z.saveFieldItems(item, paper, fCore, [{ method: "", solution: "新的核心问题" }]);
		check("保存成功", r.ok === true, JSON.stringify(r));
		eq2(storeWrites.length, 1, "只写了一次");
		check("写的是「条目 key + 单列」",
			storeWrites[0].key === "TESTKEY1"
			&& JSON.stringify(storeWrites[0].patch) === JSON.stringify({ coreQuestion: "新的核心问题" }),
			JSON.stringify(storeWrites[0]));
		eq2(storeRows["TESTKEY1"].coreQuestion, "新的核心问题", "库里已是新值");
		eq2(storeRows["TESTKEY1"].manualPhenomena, "甲", "别的字段没被动");
		eq2(paper.coreQuestion, "新的核心问题", "本地快照同步（界面立刻显示新值）");
	}
	{
		storeWrites.length = 0;
		const r = await Z.saveFieldItems(item, paper, fCore, [{ method: "", solution: "新的核心问题" }]);
		check("值没变 → unchanged，且不写库",
			r.ok === true && r.unchanged === true && storeWrites.length === 0,
			JSON.stringify([r, storeWrites]));
	}
	{
		storeWrites.length = 0;
		const r = await Z.saveFieldItems(item, paper, fPhen,
			[{ method: "", solution: "现象一" }, { method: "", solution: "现象二" }]);
		eq2(storeRows["TESTKEY1"].manualPhenomena, "现象一\n现象二", "条目列表按多行写入");
		check("返回条目数", r.ok === true && r.items === 2, JSON.stringify(r));
	}
	{
		storeWrites.length = 0;
		await Z.saveFieldItems(item, paper, fPhen, []);
		eq2(storeRows["TESTKEY1"].manualPhenomena, "", "删空列表 = 写空串（清空这一列）");
	}
	{
		storeWrites.length = 0;
		const r = await Z.saveFieldItems({ key: "" }, paper, fCore, [{ method: "", solution: "x" }]);
		check("没有条目 key → 拒绝，不写空壳",
			r.ok === false && r.reason === "no-item-key" && storeWrites.length === 0, JSON.stringify(r));
	}
	{
		const saved = Z.store;
		Z.store = null;
		storeWrites.length = 0;
		const r = await Z.saveFieldItems(item, paper, fCore, [{ method: "", solution: "y" }]);
		check("自有库不可用 → 如实报错（不假装保存成功）",
			r.ok === false && r.reason === "no-store" && storeWrites.length === 0, JSON.stringify(r));
		Z.store = saved;
	}

	console.log("\n3) 面板渲染：题录含作者、字段逐条、结构化统计在");
	{
		const doc = makeDoc();
		const body = makeNode("div");
		body.ownerDocument = doc;
		Z.buildSkeleton(doc, body);
		const paperFull = {
			title: "SFT Memorizes, RL Generalizes",
			authors: '["A. Zhang","B. Li","C. Wang"]',
			year: "2025", venue: "arXiv", citationCount: 12, influentialCount: 3,
			summaryAt: "2026-09-28T11:00:00",
			coreQuestion: "为什么 RL 泛化更好？",
			manualPhenomena: "现象甲\n现象乙",
			generalPhenomena: "AI 现象一",
			manualSolutions: '[{"method":"VC-GRPO","solution":"加方差上界"}]',
			methodSolutionsJson: "",
		};
		const itemFull = {
			key: "RENDER001", id: 21,
			getField: (f) => ({ title: "Zotero 标题", creator: "Zotero 作者" }[f] || ""),
		};
		// 主题来自文件夹路径（computeThemes），测试里没有集合树，直接钉住一个值，
		// 这样能验证"题录里主题只占一行"而不是去验证集合解析（那由 decouple_test 覆盖）
		const realThemes = Z.computeThemes;
		Z.computeThemes = () => ["GRPO·理论基础"];
		Z.renderMeta(body, doc, paperFull, itemFull);
		Z.computeThemes = realThemes;
		const metaText = (body.querySelector(".zian-meta")._findAll(() => true) || [])
			.map((n) => String(n.textContent || "")).join(" | ");
		check("题录里有作者（用户明确要求）",
			/作者/.test(metaText) && /A\. Zhang/.test(metaText), metaText.slice(0, 200));
		check("题录里有标题/年份来源/引用", /标题/.test(metaText) && /2025/.test(metaText)
			&& /引用/.test(metaText), metaText.slice(0, 200));
		check("题录里主题只占一行（主题卡片整块已撤掉）",
			/主题/.test(metaText) && metaText.indexOf("主题分析") < 0, metaText.slice(0, 200));

		Z.renderFields(body, doc, paperFull, itemFull);
		const fieldsText = (body.querySelector(".zian-fields")._findAll(() => true) || [])
			.map((n) => String(n.textContent || "")).join(" | ");
		check("三个字段标题都在",
			["核心问题", "普遍现象", "方法 / 方案"].every((k) => fieldsText.indexOf(k) >= 0),
			fieldsText.slice(0, 200));
		check("条目的内容是逐条列出的（不是把整段原文摊上去）",
			/现象甲/.test(fieldsText) && /现象乙/.test(fieldsText)
			&& /VC-GRPO：加方差上界/.test(fieldsText), fieldsText.slice(0, 260));
		check("AI 原值单独标注为只读", /AI 抽取值（只读/.test(fieldsText), fieldsText.slice(0, 260));
		check("每组都有「＋ 添加一条」", (fieldsText.match(/＋ 添加一条/g) || []).length >= 2,
			String((fieldsText.match(/＋ 添加一条/g) || []).length));
		check("没有旧的 AI 总结块与主题卡片容器",
			!body.querySelector(".zian-summary") && !body.querySelector(".zian-themes"));
	}

	console.log("\n4) 交互：点条目就变输入框，Enter 保存，× 删除，＋ 添加");
	{
		const doc = makeDoc();
		const body = makeNode("div");
		body.ownerDocument = doc;
		Z.buildSkeleton(doc, body);
		storeRows["INTERACT1"] = { manualPhenomena: "原始现象" };
		const paper2 = { manualPhenomena: "原始现象" };
		const item2 = { key: "INTERACT1", id: 31, getField: () => "" };
		Z.renderFields(body, doc, paper2, item2);
		const list = body.querySelector(".zian-items");
		const row = list.children[0];
		const textEl = row.children[1];
		eq2(textEl.textContent, "原始现象", "先显示成文本");
		textEl.click();
		const inputs = row._findAll((n) => n.tagName === "INPUT");
		check("点一下就出现输入框（不再需要先点「改」）", inputs.length === 1,
			String(inputs.length));
		eq2(inputs[0].value, "原始现象", "输入框预填当前值");
		storeWrites.length = 0;
		inputs[0].value = "改过的现象";
		inputs[0].dispatch("keydown", { key: "Enter", preventDefault() {} });
		await new Promise((r) => setTimeout(r, 30));
		check("Enter 即保存到库",
			storeWrites.length === 1 && storeWrites[0].patch.manualPhenomena === "改过的现象",
			JSON.stringify(storeWrites));
	}
	{
		const doc = makeDoc();
		const body = makeNode("div");
		body.ownerDocument = doc;
		Z.buildSkeleton(doc, body);
		storeRows["INTERACT2"] = { manualPhenomena: "甲\n乙" };
		const paper3 = { manualPhenomena: "甲\n乙" };
		const item3 = { key: "INTERACT2", id: 32, getField: () => "" };
		Z.renderFields(body, doc, paper3, item3);
		const list = body.querySelector(".zian-items");
		eq2(list.children.length, 2, "两条各占一行");
		storeWrites.length = 0;
		list.children[0].children[2].click();   // × 删除第一条
		await new Promise((r) => setTimeout(r, 30));
		check("点 × 删掉那一条（写回剩下的）",
			storeWrites.length === 1 && storeWrites[0].patch.manualPhenomena === "乙",
			JSON.stringify(storeWrites));
	}
	{
		const doc = makeDoc();
		const body = makeNode("div");
		body.ownerDocument = doc;
		Z.buildSkeleton(doc, body);
		storeRows["INTERACT3"] = { manualSolutions: "" };
		const paper4 = { manualSolutions: "" };
		const item4 = { key: "INTERACT3", id: 33, getField: () => "" };
		Z.renderFields(body, doc, paper4, item4);
		const wrap = body.querySelector(".zian-fields").children[2];
		const addBtn = wrap._findAll((n) => n.textContent === "＋ 添加一条")[0];
		check("方法·方案那组有「＋ 添加一条」", !!addBtn);
		addBtn.click();
		await new Promise((r) => setTimeout(r, 30));
		// ⚠️ 必须在**这一组**里找输入框：每个字段组各有一个 .zian-items，
		// body.querySelector 只会拿到第一个（普遍现象那组）。
		const list = wrap.querySelector(".zian-items");
		const newRow = list._findAll((n) => n.tagName === "INPUT");
		check("点「＋ 添加一条」直接在末尾长出输入框（两个格：方法 / 方案）",
			newRow.length === 2, String(newRow.length));
		storeWrites.length = 0;
		newRow[0].value = "方法X";
		newRow[1].value = "方案Y";
		newRow[1].dispatch("keydown", { key: "Enter", preventDefault() {} });
		await new Promise((r) => setTimeout(r, 30));
		check("方法·方案成对写入（不用冒号拼串）",
			storeWrites.length === 1
			&& storeWrites[0].patch.manualSolutions === '[{"method":"方法X","solution":"方案Y"}]',
			JSON.stringify(storeWrites));
	}

	console.log("8) extraction_data 解析：结构化统计的四类（模型/方法/指标/数据集）");
	check("空值 → 空结果且不抛错", (function () {
		const s = Z.parseExtractionData("");
		return s && s.byKind && Z.statsHasAny(s) === false;
	})());
	check("坏 JSON → 降级为空结果，绝不抛错", (function () {
		try {
			const s = Z.parseExtractionData("{不是合法 json");
			return Z.statsHasAny(s) === false;
		}
		catch (e) {
			return false;
		}
	})());
	const good = JSON.stringify({
		sections: { method: "做法", metrics_findings: "结论" },
		extract: {
			metadata: [
				{ type: "experimental_model", name: "ViT-B/16 CLIP" },
				{ type: "experimental_model", name: "vit-b/16 clip" },
				{ type: "baseline_method", name: "zero-shot CLIP" },
				{ type: "evaluation_metric", name: "Acc@1" },
				{ type: "dataset", name: "ImageNet" },
				{ type: "unknown_type", name: "应被忽略" },
				{ type: "dataset", name: "" },
				null,
			],
		},
		meta: { source: "full_text", model: "deepseek-v4-flash", at: "2026-09-27T18:07:18" },
	});
	const st = Z.parseExtractionData(good);
	check("识别出四类都有内容", Z.statsHasAny(st) === true);
	check("实验模型 2 个（大小写不同的重复项被去重）",
		st.byKind.experimental_model.length === 1 && st.byKind.experimental_model[0] === "ViT-B/16 CLIP",
		JSON.stringify(st.byKind.experimental_model));
	check("对比方法 / 评估指标 / 数据集各 1 个",
		st.byKind.baseline_method.length === 1 && st.byKind.evaluation_metric.length === 1
		&& st.byKind.dataset.length === 1, JSON.stringify(st.byKind));
	check("未知 type 与空 name 被忽略", st.byKind.unknown_type === undefined);
	check("source / model / at 被取出（用于标注可信度）",
		st.source === "full_text" && st.model === "deepseek-v4-flash" && st.at.indexOf("2026-09-27") === 0,
		JSON.stringify([st.source, st.model, st.at]));

	console.log("9) 笔记里也带上结构化统计（路线图要求在下面展示）");
	const paperWithStats = {
		id: "2503.06639",
		title: "GRPO 的损失函数",
		summary: "摘要文本",
		abstract: "",
		theme: "GRPO·理论基础",
		coreQuestion: "",
		manualPhenomena: "",
		manualSolutions: "",
		stats: Z.parseExtractionData(JSON.stringify({
			extract: {
				metadata: [
					{ type: "experimental_model", name: "Qwen2.5-32B" },
					{ type: "baseline_method", name: "Naive GRPO" },
					{ type: "evaluation_metric", name: "AIME 2024" },
					{ type: "dataset", name: "MATH" },
				],
			},
			meta: { source: "full_text", model: "deepseek-v4-flash" },
		})),
	};
	const html = Z.buildNoteHTML(null, {
		found: { paper: paperWithStats, via: "测试" },
		folders: [],
	}, []);
	check("笔记里出现「结构化统计」标题", !!html && /结构化统计/.test(html));
	check("四类标签都在笔记里",
		["实验模型", "对比方法", "评估指标", "数据集"].every((k) => html.indexOf(k) >= 0),
		(html || "").slice(0, 200));
	check("实体名写进了笔记",
		html.indexOf("Qwen2.5-32B") >= 0 && html.indexOf("Naive GRPO") >= 0
		&& html.indexOf("AIME 2024") >= 0 && html.indexOf("MATH") >= 0);
	check("标注了抽取来源（全文/摘要）", /基于全文抽取/.test(html));
	// ⚠️ 2026-10-02 的真 bug：这里原来只认 `full_text` 前缀。可是插件**自己下载 PDF**
	// 那条路打的标签是 `downloaded`、缓存那条是 `full_text_cache` —— 于是"对着 PDF 全文写的"
	// 总结在笔记里被标成"基于标题+摘要抽取"。用户看到这一行，理所当然地以为模型只读了摘要
	// （他据此来问"为什么只对摘要总结"，实测主题「智能体记忆删除与治理」51 篇里 46 篇中招）。
	const noteWithSource = (source) => Z.buildNoteHTML(null, {
		found: {
			paper: Object.assign({}, paperWithStats, {
				stats: Z.parseExtractionData(JSON.stringify({
					extract: { metadata: [{ type: "dataset", name: "MATH" }] },
					meta: { source: source, model: "cbc(agent)" },
				})),
			}),
			via: "测试",
		},
		folders: [],
	}, []);
	for (const s of ["downloaded", "full_text_cache", "full_text", "full_text(cache)"]) {
		check("来源 " + s + " → 判为全文", /基于全文抽取/.test(noteWithSource(s)),
			String(noteWithSource(s)).slice(-200));
	}
	for (const s of ["abstract_only(no-pdf)", "abstract_only(TimeoutError:)", ""]) {
		check("来源 " + (s || "(空)") + " → 不判为全文",
			!/基于全文抽取/.test(noteWithSource(s)), String(noteWithSource(s)).slice(-200));
	}
	check("isFullTextSource：三种全文标签都认，摘要标签与空值不认",
		Z.isFullTextSource("downloaded") === true
		&& Z.isFullTextSource("full_text_cache") === true
		&& Z.isFullTextSource("full_text") === true
		&& Z.isFullTextSource("full_text(cache)") === true
		&& Z.isFullTextSource("abstract_only(no-pdf)") === false
		&& Z.isFullTextSource("") === false && Z.isFullTextSource(null) === false);
	// 没有统计的论文不该出现这一段（否则每篇笔记都多一块空标题）
	const paperNoStats = Object.assign({}, paperWithStats, { stats: Z.parseExtractionData("") });
	const html2 = Z.buildNoteHTML(null, { found: { paper: paperNoStats, via: "测试" }, folders: [] }, []);
	check("没有统计的论文不出现该段", !!html2 && html2.indexOf("结构化统计") < 0);

	console.log("");
	if (fails.length) {
		console.log("失败 " + fails.length + " 项：" + fails.join("；"));
		process.exit(1);
	}
	console.log("全部通过（" + (logLines.length >= 0 ? "可编辑字段" : "") + "）。");
})().catch((e) => {
	console.log("测试自身抛错：" + (e && e.stack ? e.stack : e));
	process.exit(2);
});
