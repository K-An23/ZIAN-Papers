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

function install(data, reason) {}

function zianWriteDiag(lines) {
	try {
		var dir = Services.dirsvc.get("ProfD", Components.interfaces.nsIFile).path;
		var path = dir + (dir.indexOf("\\") >= 0 ? "\\" : "/") + "zian-diag.json";
		Zotero.File.putContents(Zotero.File.pathToFile(path), JSON.stringify({ ts: Date.now(), lines: lines }, null, 2) + "\n");
	}
	catch (e) {
		try {
			Zotero.debug("[zian] diag write failed: " + e);
		}
		catch (_) {}
	}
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

		ctx.ZIAN.init({ id, version, rootURI });
		Zotero.ZIAN = ctx.ZIAN;

		ctx.ZIAN.startup();
		lines.push("zian.startup() done; paneID=" + Zotero.ZIAN.paneID);

		try {
			for (let win of Zotero.getMainWindows()) {
				Zotero.ZIAN.injectFTL(win);
				Zotero.ZIAN.addToolsMenu(win);
				// 横栏按钮（AI 总结 / 主题趋势）与主题视图容器
				ZIANUI.install(Zotero.ZIAN, win);
			}
			lines.push("FTL injected into main windows");
		}
		catch (e) {
			lines.push("FTL inject failed: " + e);
		}

		zianWriteDiag(lines.concat(Zotero.ZIAN._diag || []));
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
		zianWriteDiag(lines);
	}
}

function shutdown({ id, version, resourceURI, rootURI }, reason) {
	if (reason === APP_SHUTDOWN) {
		return;
	}

	// 先把插进主窗口的界面拆掉（横栏按钮、进度条、主题视图容器）：
	// 插件的脚本一卸载，这些元素上的事件监听就指向已经不存在的对象 → 点一下就报错
	try {
		if (typeof ZIANUI !== "undefined" && ZIANUI && Zotero.ZIAN) {
			for (let win of Zotero.getMainWindows()) {
				ZIANUI.uninstall(Zotero.ZIAN, win);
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
			if (typeof ZIANUI !== "undefined" && ZIANUI) {
				ZIANUI.install(Zotero.ZIAN, window);
			}
		}
	}
	catch (e) {}
}

async function onMainWindowUnload({ window }, reason) {
	// 关窗/重载时把界面拆掉，避免残留的按钮监听打到已失效的对象上
	try {
		if (typeof ZIANUI !== "undefined" && ZIANUI && Zotero.ZIAN) {
			ZIANUI.uninstall(Zotero.ZIAN, window);
		}
	}
	catch (e) {}
}
