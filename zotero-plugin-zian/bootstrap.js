/*
 * ZIAN-Papers for Zotero —— bootstrap 入口
 *
 * 设计要点：
 * 1. 启动过程整体包在 try/catch 内，任何异常都不外抛，避免插件被判定为启动失败。
 * 2. 只依赖 Services / Zotero 这类一定存在的全局；IOUtils / PathUtils 等按需探测。
 * 3. 启动结果写入 <profile>\zian-diag.json，便于离线排查（不依赖 Zotero 是否开着）。
 */

var chromeHandle;
var ZIAN;
var ZIAN_ROOT_URI;
/**
 * 载入插件的脚本作用域：zian-store.js / zian-agent.js / zian-ui.js / zian.js 里的
 * `var XXX = {...}` 都是落在**这个对象**上的（loadSubScript 的第二个参数就是它）。
 *
 * ⚠️ 所以 bootstrap 里**绝对不能**裸写 `ZIANUI.xxx(...)`：bootstrap 自己的全局作用域里
 * 没有 ZIANUI，那颗裸引用会抛 `ReferenceError: ZIANUI is not defined`。
 * 2026-09-28 就是这么坏的：横栏按钮一直装不上，而错误被下面的 try/catch 吞掉、
 * 只写进了会被后续 flushDiag 覆盖的那份记录里，查了半天。
 * 用 `typeof ZIANUI !== "undefined"` 这种写法更隐蔽 —— 对未声明标识符 typeof 不抛错，
 * 只会**永远返回 "undefined"**，于是整个安装被静默跳过。
 * 统一走下面的 ZIAN_UI / ZIAN_CTX。
 */
var ZIAN_CTX;
var ZIAN_UI;


function install(data, reason) {}

function zianWriteDiag(lines) {
	try {
		// 与插件主体一致：诊断文件放 Zotero 数据目录（D 盘），不写 C 盘 profile。
		// 启动早期（DataDirectory 还没就绪）才退回 profile —— 那时插件对象也还没建好。
		var dir = "";
		try {
			if (Zotero.DataDirectory && Zotero.DataDirectory.dir) {
				dir = Zotero.DataDirectory.dir + "\\zian";
				IOUtils.makeDirectory(dir, { ignoreExisting: true, createAncestors: true });
			}
		}
		catch (e) {}
		if (!dir) {
			dir = Services.dirsvc.get("ProfD", Components.interfaces.nsIFile).path;
		}
		var sep = dir.indexOf("\\") >= 0 ? "\\" : "/";
		var path = dir + sep + "zian-diag.json";
		Zotero.File.putContents(Zotero.File.pathToFile(path), JSON.stringify({ ts: Date.now(), lines: lines }, null, 2) + "\n");
	}
	catch (e) {
		try {
			Zotero.debug("[zian] diag write failed: " + e);
		}
		catch (_) {}
	}
}

/**
 * 记录 bootstrap 自己的启动步骤。
 *
 * 为什么不能直接 `zianWriteDiag(lines)`：那份文件与 zian.js 的 `flushDiag()` **是同一个路径**，
 * 而 flushDiag 只写它自己内存里的 `_diag`。bootstrap 在启动末尾写一次，之后任何一次
 * flushDiag（打开库、渲染面板、看门狗…）都会把 bootstrap 这些行**整段抹掉**。
 * 2026-09-28 的启动错误就是这么消失的：文件里只剩 zian.js 的记录，看不到 bootstrap 的报错。
 *
 * 所以改成"塞进插件的 _diag 并立刻落盘"：两边共用一条时间线，谁也不会覆盖谁。
 * 插件还没就绪时退回写独立文件，保证任何情况下都有凭据。
 */
function zianLog(lines) {
	try {
		if (Zotero.ZIAN && typeof Zotero.ZIAN.d === "function") {
			for (var i = 0; i < lines.length; i++) {
				Zotero.ZIAN.d("[bootstrap] " + lines[i]);
			}
			if (typeof Zotero.ZIAN.flushDiag === "function") {
				Zotero.ZIAN.flushDiag();
			}
			return;
		}
	}
	catch (e) {}
	zianWriteDiag(lines);
}

async function startup({ id, version, resourceURI, rootURI }, reason) {
	var lines = ["bootstrap.startup entered"];
	try {
		await Zotero.initializationPromise;
		lines.push("initializationPromise resolved");

		if (!rootURI) {
			rootURI = resourceURI.spec;
		}
		ZIAN_ROOT_URI = rootURI;

		var aomStartup = Components.classes["@mozilla.org/addons/addon-manager-startup;1"]
			.getService(Components.interfaces.amIAddonManagerStartup);
		var manifestURI = Services.io.newURI(rootURI + "manifest.json");
		chromeHandle = aomStartup.registerChrome(manifestURI, [
			["content", "zian-papers", rootURI + "chrome/content/"],
		]);
		lines.push("chrome registered");

		var ctx = {
			rootURI,
			id,
			version,
			Zotero,
			Services,
			Components,
			Cc,
			Ci,
		};
		ctx._globalThis = ctx;
		try {
			ctx.IOUtils = IOUtils;
		}
		catch (e) {
			lines.push("IOUtils unavailable");
		}
		try {
			ctx.PathUtils = PathUtils;
		}
		catch (e) {
			lines.push("PathUtils unavailable");
		}

		// 插件自有库（zian-store）必须**先**加载：zian.js 的展示/编辑/笔记
		// 全部改成读写这个库，加载顺序反了的话首次渲染会取不到 ZIANStore。
		Services.scriptloader.loadSubScript(rootURI + "chrome/content/zian-store.js", ctx);
		lines.push("zian-store.js loaded; typeof ctx.ZIANStore=" + (typeof ctx.ZIANStore));
		if (!ctx.ZIANStore) {
			throw new Error("zian-store.js 未导出 ZIANStore 对象");
		}

		// AI 产出通道（cbc CLI）：总结与主题报告都走用户自己的 agent 额度，
		// 插件的任何路径都不会调用付费 API。放在 zian.js 之前加载。
		Services.scriptloader.loadSubScript(rootURI + "chrome/content/zian-agent.js", ctx);
		lines.push("zian-agent.js loaded; typeof ctx.ZIANAgent=" + (typeof ctx.ZIANAgent));
		if (!ctx.ZIANAgent) {
			throw new Error("zian-agent.js 未导出 ZIANAgent 对象");
		}

		// 主窗口界面装配（论文区上方横栏的按钮 + 横栏下面的主题趋势视图）
		Services.scriptloader.loadSubScript(rootURI + "chrome/content/zian-ui.js", ctx);
		lines.push("zian-ui.js loaded; typeof ctx.ZIANUI=" + (typeof ctx.ZIANUI));
		if (!ctx.ZIANUI) {
			throw new Error("zian-ui.js 未导出 ZIANUI 对象");
		}

		Services.scriptloader.loadSubScript(rootURI + "chrome/content/zian.js", ctx);
		lines.push("zian.js loaded; typeof ctx.ZIAN=" + (typeof ctx.ZIAN));
		if (!ctx.ZIAN) {
			throw new Error("zian.js 未导出 ZIAN 对象");
		}

		// 推送清单消费端（WorkBuddy 调研结果 → Zotero）。
		// 放在 zian.js 之后：它调用的是 Zotero.ZIAN 上的既有能力
		// （查重/建集合/建条目/自有库），本身不碰任何界面。
		// ⚠️ 这一个**不 throw**：清单通道坏掉不该让整个插件起不来，
		// 但要在诊断里明确写出"没加载"，否则会表现成"推送了但没反应"而查不出原因。
		Services.scriptloader.loadSubScript(rootURI + "chrome/content/zian-intake.js", ctx);
		lines.push("zian-intake.js loaded; typeof ctx.ZIANIntake=" + (typeof ctx.ZIANIntake));
		if (!ctx.ZIANIntake) {
			lines.push("**zian-intake.js 没导出 ZIANIntake —— 推送清单不会被消费**");
		}

		ctx.ZIAN.init({ id, version, rootURI });
		Zotero.ZIAN = ctx.ZIAN;
		// 给后续所有回调（onMainWindowLoad / onMainWindowUnload / shutdown）留一条通路：
		// 那些函数看不到 startup 里的局部变量 ctx。
		ZIAN_CTX = ctx;
		ZIAN_UI = ctx.ZIANUI;

		ctx.ZIAN.startup();
		lines.push("zian.startup() done; paneID=" + Zotero.ZIAN.paneID);

		try {
			for (let win of Zotero.getMainWindows()) {
				Zotero.ZIAN.injectFTL(win);
				Zotero.ZIAN.addToolsMenu(win);
				// 横栏按钮（AI 总结 / 主题趋势）与主题视图容器。
				// 注意这里是 ZIAN_UI 而不是裸 ZIANUI —— 原因见文件顶部 ZIAN_CTX 的注释。
				ZIAN_UI.install(Zotero.ZIAN, win);
			}
			lines.push("横栏按钮安装完成（主窗口 " + Zotero.getMainWindows().length + " 个）");
		}
		catch (e) {
			// 不再只记在 lines 里：这一步失败=用户根本看不到按钮，必须能在诊断文件里查到。
			lines.push("横栏按钮安装失败: " + ((e && e.message) ? e.message : e));
			try {
				Zotero.ZIAN.d("bootstrap 安装界面失败: " + ((e && e.stack) ? e.stack : e));
			}
			catch (_) {}
		}

		zianLog(lines);
	}
	catch (e) {
		lines.push("STARTUP FAILED: " + (e && e.message ? e.message : e));
		try {
			lines.push("stack: " + (e && e.stack ? String(e.stack).substr(0, 500) : "n/a"));
		}
		catch (_) {}
		if (Zotero.ZIAN && Zotero.ZIAN._diag) {
			lines = lines.concat(Zotero.ZIAN._diag);
		}
		zianLog(lines);
	}
}

function shutdown({ id, version, resourceURI, rootURI }, reason) {
	if (reason === APP_SHUTDOWN) {
		return;
	}

	// 先把插进主窗口的界面拆掉（横栏按钮、进度条、主题视图容器）：
	// 插件的脚本一卸载，这些元素上的事件监听就指向已经不存在的对象 → 点一下就报错
	try {
		if (ZIAN_UI && Zotero.ZIAN) {
			for (let win of Zotero.getMainWindows()) {
				ZIAN_UI.uninstall(Zotero.ZIAN, win);
			}
		}
	}
	catch (e) {}

	try {
		if (Zotero.ZIAN) {
			Zotero.ZIAN.shutdown();
			Zotero.ZIAN = undefined;
		}
	}
	catch (e) {
		try {
			Zotero.debug("[zian] shutdown error: " + e);
		}
		catch (_) {}
	}

	// 关掉自有库连接（不 await：shutdown 是同步契约，连接也会随进程结束释放）
	try {
		if (typeof ZIANStore !== "undefined" && ZIANStore && ZIANStore.close) {
			ZIANStore.close();
		}
	}
	catch (e) {}

	try {
		if (chromeHandle) {
			chromeHandle.destruct();
			chromeHandle = undefined;
		}
	}
	catch (e) {}
}

function uninstall(data, reason) {}

async function onMainWindowLoad({ window }, reason) {
	try {
		if (Zotero.ZIAN) {
			Zotero.ZIAN.injectFTL(window);
			Zotero.ZIAN.addToolsMenu(window);
			if (ZIAN_UI) {
				ZIAN_UI.install(Zotero.ZIAN, window);
			}
		}
	}
	catch (e) {
		try {
			Zotero.ZIAN.d("新窗口安装界面失败: " + ((e && e.message) ? e.message : e));
		}
		catch (_) {}
	}
}

async function onMainWindowUnload({ window }, reason) {
	// 关窗/重载时把界面拆掉，避免残留的按钮监听打到已失效的对象上
	try {
		if (ZIAN_UI && Zotero.ZIAN) {
			ZIAN_UI.uninstall(Zotero.ZIAN, window);
		}
	}
	catch (e) {}
}
