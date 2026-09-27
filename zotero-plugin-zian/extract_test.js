/*
 * 单元测试：parseMethodSolutions —— 解析 ZIAN 的 method_solutions_json。
 * 实测该字段的真实结构是 {"问题":"方案", ...} 的**字典**（中文键），
 * 所以重点验证字典形式，同时保证任何畸形输入都不抛错（面板渲染不能因一个字段挂掉）。
 *
 * 用法：node extract_test.js
 */
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync("chrome/content/zian.js", "utf8");
const ctx = {
	console, Map, Set, Date, JSON, RegExp, Math, Object, Array, String, Number, Boolean,
	Error, Promise, isNaN, parseInt, parseFloat, setTimeout, clearTimeout,
	Components: { interfaces: { nsIFile: {} } }, Ci: { nsIFile: {} }, IOUtils: {},
	CSS: { escape: (s) => s },
	Services: { dirsvc: { get: () => ({ path: "x" }) }, storage: {}, prompt: {} },
	Zotero: {
		Libraries: { userLibraryID: 1 },
		Prefs: { get: () => undefined, set: () => true },
		debug: () => {}, warn: () => {}, logError: () => {},
		File: { pathToFile: () => ({ exists: () => false }), putContents: () => true },
		Item: class {},
		Collections: { get: () => false, getByLibrary: () => [] },
		DB: { queryAsync: async () => [] },
	},
};
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(src + ";globalThis.__Z=ZIAN;", ctx);
const Z = ctx.__Z;

const fails = [];
const check = (name, cond, detail) => {
	console.log("  " + (cond ? "OK  " : "FAIL") + " " + name + (cond ? "" : "  -> " + detail));
	if (!cond) { fails.push(name); }
};

console.log("1) 字典形式（实测的真实结构）");
const dict = '{"GRPO标准配方是启发式组合": "将GRPO优化重写为加权对比损失", "熵崩溃": "提出Clip-Higher技术"}';
const r1 = Z.parseMethodSolutions(dict);
check("解析出 2 条", r1.items.length === 2, JSON.stringify(r1.items.length));
check("键作为 method", r1.items[0].method.indexOf("GRPO") >= 0, JSON.stringify(r1.items[0]));
check("值作为 solution", r1.items[1].solution.indexOf("Clip-Higher") >= 0, JSON.stringify(r1.items[1]));

console.log("2) 数组形式");
const arr = '[{"method":"M1","solution":"S1"},{"method":"M2","solution":"S2"}]';
const r2 = Z.parseMethodSolutions(arr);
check("解析出 2 条", r2.items.length === 2, JSON.stringify(r2.items.length));
check("method/solution 正确", r2.items[0].method === "M1" && r2.items[1].solution === "S2",
	JSON.stringify(r2.items));

console.log("3) 畸形与边界输入一律不抛错");
const cases = [
	["", "空串"],
	["   ", "空白"],
	["{}", "空字典"],
	["[]", "空数组"],
	["not json at all", "纯文本"],
	["[1, 2, 3]", "数字数组"],
	['{"a": ["x", "y"]}', "字典值是数组"],
	["null", "字面 null"],
];
for (const [inp, label] of cases) {
	let ok = true;
	let res = null;
	try {
		res = Z.parseMethodSolutions(inp);
	}
	catch (e) {
		ok = false;
	}
	check(label + " 不抛错", ok, "抛了异常");
}
// 纯文本要落到 text 而不是丢失
const t = Z.parseMethodSolutions("not json at all");
check("纯文本落到 text 字段", t.text === "not json at all", JSON.stringify(t));
check("字典值是数组时展开成多条",
	Z.parseMethodSolutions('{"a": ["x", "y"]}').items.length === 2,
	JSON.stringify(Z.parseMethodSolutions('{"a": ["x", "y"]}').items));

console.log("");
if (fails.length) {
	console.log("失败 " + fails.length + " 项：" + fails.join(" / "));
	process.exit(1);
}
console.log("全部通过。");
