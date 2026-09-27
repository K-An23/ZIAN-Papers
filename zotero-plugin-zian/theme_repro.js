/*
 * 用**真实的 Zotero 集合树数据**跑一遍插件里的主题计算逻辑，定位"为什么会算出空主题"。
 *
 * 数据来源：从 zotero.sqlite 导出的 JSON（见 collections_real.json），
 * 保证测的是插件代码 + 真实数据，而不是我手搓的桩件。
 *
 * 用法：node theme_repro.js
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "chrome", "content", "zian.js");
const src = fs.readFileSync(SRC, "utf8");
const DATA = JSON.parse(fs.readFileSync(path.join(__dirname, ".probe-omni", "collections_real.json"), "utf8"));

const COLLECTIONS = DATA.collections;                 // [{id,name,parent}]
const ITEM_COLLECTIONS = DATA.itemCollections;        // { itemID: [collectionID...] }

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
		Collections: {
			get: (id) => (COLLECTIONS.find((c) => c.id === id)
				? { id, name: COLLECTIONS.find((c) => c.id === id).name, libraryID: 1, key: "K" + id, deleted: false }
				: false),
			getAsync: async (id) => ({ id, name: "K" + id, libraryID: 1, key: "K" + id, deleted: false }),
			getByLibrary: () => [],
		},
		DB: {
			queryAsync: async (sql) => {
				if (/FROM collections/i.test(sql)) {
					return COLLECTIONS.map((c) => ({ id: c.id, name: c.name, parent: c.parent }));
				}
				return [];
			},
		},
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
	console.log("  " + (cond ? "✓" : "✗") + " " + name + (detail && !cond ? "  → " + detail : ""));
	if (!cond) { fails.push(name); }
};

(async () => {
	console.log("真实集合数:", COLLECTIONS.length);
	await Z.refreshCollectionIndex();
	Z._scopeObj = { id: 85, name: "ZIAN-Papers", libraryID: 1, key: "K85", deleted: false };
	const idx = Z.collectionIndex(1);
	console.log("索引: source=" + idx.source + " allIds=" + idx.allIds.length);
	console.log("");

	// 目录级（不应成为主题）与叶子级各举一个，验证判据
	const dpo = idx.byId.get(89);
	console.log("89 = " + (dpo ? dpo.name : "?") + "  children=" + JSON.stringify(idx.children.get(89)));
	console.log("95 = " + (idx.byId.get(95) ? idx.byId.get(95).name : "?") + "  children=" + JSON.stringify(idx.children.get(95)));
	console.log("");

	const itemId = DATA.targetItemId;
	console.log("目标条目 itemID=" + itemId + " 所属集合=" + JSON.stringify(ITEM_COLLECTIONS[itemId]));
	const item = {
		id: itemId,
		deleted: false,
		getField: (f) => (f === "extra" ? "ZIAN:2602.00931\nZIAN-IMPORT:1790482564575" : ""),
		isRegularItem: () => true,
		getCollections: () => ITEM_COLLECTIONS[itemId] || [],
	};

	console.log("");
	console.log("--- themePathsFor 的输出 ---");
	const paths = Z.themePathsFor(item);
	for (const p of paths) {
		console.log("   collectionId=" + p.collectionId + "  path='" + p.path + "'  names=" + JSON.stringify(p.names));
	}
	console.log("");
	console.log("--- themeExpectationForItem 的结果 ---");
	const e = Z.themeExpectationForItem(item, "2602.00931", "DPO·理论根基");
	console.log("   " + JSON.stringify(e));
	console.log("");

	check("该条目应被解析出至少一条主题路径", paths.length > 0, "paths=" + paths.length);
	check("期望主题不应为空", e.expected !== "", "expected='" + e.expected + "'");
	check("期望主题应为 DPO·理论根基", e.expected === "DPO·理论根基", "expected='" + e.expected + "'");
	check("与现值相同 → changed 应为 false", e.changed === false, "changed=" + e.changed + " current=" + e.current);

	console.log("");
	if (fails.length) {
		console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
		process.exit(1);
	}
	console.log("全部通过。");
})();
