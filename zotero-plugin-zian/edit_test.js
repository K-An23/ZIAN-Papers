/*
 * 可编辑 ZIAN 字段（面板改字段 → outbox → 执行器）的离线测试。
 *
 * 为什么必须测：这条路径**会写权威源数据**。最要紧的三件事：
 *   1. 生成的 SQL 必须是针对 ZIAN 真实列名的 UPDATE，且能过白名单（绝不出现 DELETE/DROP）
 *   2. 闸门（writeEnabled / 后端让位 / 备份）说不行时，一条 op 都不许生成
 *   3. 值没变、没有 ZIAN id 时不能产生无意义写入
 * 另外验证 UI 层：编辑按钮能切换编辑器、保存按钮真的去调写回。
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
		addEventListener(type, fn) {
			(this.listeners[type] = this.listeners[type] || []).push(fn);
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
	setTimeout: () => 0,
	clearTimeout: () => {},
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

/* 捕获提交（不真写 outbox 文件） */
let submitted = null;
const realSubmitOps = Z.submitOps.bind(Z);
Z.submitOps = async (ops, meta) => {
	submitted = { ops: ops, meta: meta };
	// 仍然跑一遍真正的 SQL 白名单，确保生成的语句本身是合法的
	for (const op of ops) {
		Z.assertWritableSQL(op.sql);
	}
	return { ops: ops };
};
// 后端探测：直接给定结论，避免真的去连 8765
Z.backendAlive = async () => backendUp;
Z.readStaticMode = () => null;
Z.ensureWriteBackup = async () => ({ ok: true });

/* ---------------------------------------------------------------- 用例 */

const FIELDS = ctx.__EDIT_FIELDS;

(async () => {
	console.log("0) EDIT_FIELDS 元数据与 ZIAN 真实列名一致");
	const expect = {
		coreQuestion: "core_question",
		manualPhenomena: "manual_phenomena",
		manualSolutions: "manual_solutions",
	};
	check("三个可编辑字段齐全且列名正确",
		FIELDS.length === 3 && FIELDS.every((f) => expect[f.key] === f.col),
		JSON.stringify(FIELDS.map((f) => f.key + "=" + f.col)));
	check("人工修订列都标了 human=true（决定展示优先级与「还原」入口）",
		FIELDS.filter((f) => f.human).length === 2);
	// Info 栏的原生行只接受 l10nID（Zotero 拒绝直接给 label 文本），
	// 所以每个字段都必须有一个 l10n 键、且该键必须真的写在两个 .ftl 里 ——
	// 这是一条跨文件契约，漏了只会表现为"行注册失败"且很难查，所以在这里锁住。
	check("每个字段都有 l10n 键", FIELDS.every((f) => typeof f.l10n === "string" && f.l10n.length > 0),
		JSON.stringify(FIELDS.map((f) => f.l10n)));
	{
		const fsx = require("fs");
		const pathx = require("path");
		const missing = [];
		for (const loc of ["zh-CN", "en-US"]) {
			const p = pathx.join(__dirname, "locale", loc, "zian.ftl");
			let txt = "";
			try {
				txt = fsx.readFileSync(p, "utf8");
			}
			catch (e) {
				missing.push(loc + "(文件缺失)");
				continue;
			}
			for (const f of FIELDS) {
				if (txt.indexOf(f.l10n + " =") < 0) {
					missing.push(loc + "/" + f.l10n);
				}
			}
		}
		check("l10n 键在 zh-CN 与 en-US 的 .ftl 里都存在", missing.length === 0, missing.join("、"));
	}

	console.log("1) 写回：生成针对真实列名的 UPDATE，且过白名单");
	prefOverrides = { writeEnabled: true };
	backendUp = false;
	const paper = {
		id: "2501.12948",
		coreQuestion: "旧的核心问题",
		manualPhenomena: "",
		generalPhenomena: "AI 抽的现象",
		manualSolutions: "",
		methodSolutionsJson: '[{"method":"M1","solution":"S1"}]',
	};
	const fCore = FIELDS.find((f) => f.key === "coreQuestion");
	const fPhen = FIELDS.find((f) => f.key === "manualPhenomena");

	submitted = null;
	let r = await Z.applyFieldEdit(null, paper, fCore, "新的核心问题", null);
	check("提交成功", r.ok === true, JSON.stringify(r));
	check("生成了 1 条 op", submitted && submitted.ops.length === 1);
	const op = submitted.ops[0];
	check("SQL 指向 papers 表的 core_question 列（参数化）",
		/^UPDATE papers SET core_question = :v WHERE id = :id$/.test(op.sql), op.sql);
	check("参数只带值和 id（无拼接注入面）",
		op.params && op.params.v === "新的核心问题" && op.params.id === "2501.12948",
		JSON.stringify(op.params));
	check("meta 标明是字段编辑", submitted.meta.kind === "fieldEdit" && submitted.meta.field === "core_question",
		JSON.stringify(submitted.meta));
	check("本地快照被更新（界面立刻显示新值）", paper.coreQuestion === "新的核心问题");
	check("note 里带前后对比", /旧的核心问题/.test(op.note) && /新的核心问题/.test(op.note), op.note);

	console.log("2) 闸门关闭时一条 op 都不许生成");
	prefOverrides = { writeEnabled: false };
	submitted = null;
	alerted.length = 0;
	r = await Z.applyFieldEdit(null, paper, fPhen, "想写但会被拒", null);
	check("返回失败", r.ok === false);
	check("没有生成任何 op", submitted === null);
	check("值没有被改动", paper.manualPhenomena === "");
	check("弹窗告诉用户原因（不能静默失败）",
		alerted.length === 1 && /writeEnabled|开关/.test(alerted[0]), JSON.stringify(alerted));

	prefOverrides = { writeEnabled: true };
	backendUp = true;
	submitted = null;
	alerted.length = 0;
	r = await Z.applyFieldEdit(null, paper, fPhen, "后端在跑时也不许写", null);
	check("后端在跑（未宣告静态模式）时拒绝", r.ok === false && submitted === null);
	check("原因提到后端", alerted.length === 1 && /后端/.test(alerted[0]), JSON.stringify(alerted));

	console.log("3) 无意义写入被拦住");
	backendUp = false;
	submitted = null;
	r = await Z.applyFieldEdit(null, paper, fCore, "新的核心问题", null);
	check("值没变 → unchanged，不提交", r.reason === "unchanged" && submitted === null);
	submitted = null;
	r = await Z.applyFieldEdit(null, { }, fCore, "任意值", null);
	check("没有 ZIAN id → 不提交", r.reason === "no-zian-id" && submitted === null);

	console.log("4) 清空人工列（还原为 AI 值）必须是合法的 UPDATE，不能产生空串参数之外的东西");
	backendUp = false;
	paper.manualPhenomena = "人工写的现象";
	submitted = null;
	r = await Z.applyFieldEdit(null, paper, fPhen, "", null);
	check("传空串表示清空", r.ok === true && submitted && submitted.ops[0].params.v === "",
		JSON.stringify(submitted && submitted.ops[0].params));
	check("清空也是 UPDATE（绝不 DELETE）",
		/^UPDATE papers SET manual_phenomena = :v WHERE id = :id$/.test(submitted.ops[0].sql),
		submitted.ops[0].sql);

	console.log("5) UI：编辑按钮切换编辑器、保存按钮触发写回");
	prefOverrides = { writeEnabled: true };
	const doc = makeDoc();
	const box = makeNode("div");
	const uiPaper = {
		id: "2402.03300",
		coreQuestion: "",
		manualPhenomena: "",
		generalPhenomena: "AI 现象",
		manualSolutions: "",
		methodSolutionsJson: "",
	};
	Z.renderEditableField(box, doc, uiPaper, null, fPhen);
	// 结构：row > head(含按钮) + valWrap + editor(textarea + bar)
	const row = box.children[0];
	const head = row.children[0];
	const spans = head.children;
	check("标题旁有编辑入口", spans.length >= 2 && /添加|改/.test(spans[1].textContent), JSON.stringify(spans.map((s) => s.textContent)));
	const editor = row.querySelector(".zian-edit");
	check("编辑器默认隐藏", !!(editor && editor.style.display === "none"),
		editor ? JSON.stringify(editor.style.display) : "未找到 .zian-edit");
	const ta = editor.children.find((c) => c.tagName === "TEXTAREA");
	check("编辑器里有 textarea，行数取自字段定义", !!ta && ta.rows === fPhen.rows);
	check("textarea 预填当前值（空）", ta.value === "");
	spans[1].click();
	check("点「＋ 添加」后编辑器显示", editor.style.display === "", JSON.stringify(editor.style.display));
	check("打开时 textarea 拿到焦点", ta.focused === true);
	// 找到保存按钮并点它
	const bar = editor.querySelector(".zian-edit-bar");
	const okBtn = bar.children[0];
	ta.value = "手动补充的现象";
	submitted = null;
	okBtn.click();
	// click 里的处理是 async，等一拍
	await new Promise((res) => setTimeout(res, 0));
	await new Promise((res) => setTimeout(res, 0));
	check("保存按钮真的提交了 UPDATE",
		!!submitted && /UPDATE papers SET manual_phenomena/.test(submitted.ops[0].sql),
		JSON.stringify(submitted && submitted.ops.map((o) => o.sql)));
	check("提交的是 textarea 里的新值",
		submitted && submitted.ops[0].params.v === "手动补充的现象",
		JSON.stringify(submitted && submitted.ops[0].params));
	check("界面快照已更新", uiPaper.manualPhenomena === "手动补充的现象");

	console.log("6) UI：人工值存在时提供「还原为 AI 值」入口");
	const box2 = makeNode("div");
	const uiPaper2 = {
		id: "2402.03300",
		coreQuestion: "",
		manualPhenomena: "人工改过",
		generalPhenomena: "AI 现象",
		manualSolutions: "",
		methodSolutionsJson: "",
	};
	Z.renderEditableField(box2, doc, uiPaper2, null, fPhen);
	const head2 = box2.children[0].children[0];
	const labels = head2.children.map((s) => s.textContent);
	check("标题标出「人工修订」", labels.some((t) => /人工修订/.test(t)), JSON.stringify(labels));
	check("有「还原为 AI 值」", labels.some((t) => /还原/.test(t)), JSON.stringify(labels));
	const revBtn = head2.children.find((s) => /还原/.test(s.textContent));
	submitted = null;
	revBtn.click();
	await new Promise((res) => setTimeout(res, 0));
	await new Promise((res) => setTimeout(res, 0));
	check("还原 = 把人工列写成空串（保留 AI 值不动）",
		!!submitted && submitted.ops[0].params.v === "" && /manual_phenomena/.test(submitted.ops[0].sql),
		JSON.stringify(submitted && submitted.ops[0].params));

	console.log("7) UI：AI 抽取值以可读形式给参考，不让人直接编辑 JSON");
	const box3 = makeNode("div");
	const uiPaper3 = {
		id: "2402.03300",
		coreQuestion: "",
		manualPhenomena: "",
		generalPhenomena: "",
		manualSolutions: "人工方案",
		methodSolutionsJson: '[{"method":"对比法","solution":"与 baseline 对比"}]',
	};
	const fSol = FIELDS.find((f) => f.key === "manualSolutions");
	Z.renderEditableField(box3, doc, uiPaper3, null, fSol);
	const row3 = box3.children[0];
	const editor3 = row3.querySelector(".zian-edit");
	const text3 = editor3._findAll(() => true).map((n) => n.textContent).join(" | ");
	check("参考区列出了 AI 抽取的方法与方案（可读形式）",
		/对比法/.test(text3) && /与 baseline 对比/.test(text3), text3.slice(0, 160));
	check("textarea 里是人工值，不是 JSON 原文",
		editor3.children.find((c) => c.tagName === "TEXTAREA").value === "人工方案");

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
