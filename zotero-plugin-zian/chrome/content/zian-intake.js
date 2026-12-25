/*
 * ZIAN-Papers for Zotero —— 「推送清单」消费端（intake）
 *
 * ============================ 为什么有这个文件 ============================
 *
 * 用户要把 WorkBuddy（`E:\DRZIAN` 工作区）的文献调研结果**直接推进 Zotero**：
 * 「调研得到的结果可以让其推送到对应的 zian 系统，现在由于 zian 系统废弃了，
 *   因此我想要将调研的结果直接推送到对应的 zotero 中，使得推送后 agent 可以直接
 *   创建对应的文件夹（创建对应的主题）或者直接在已有的文件夹下进行对应的文献写入」。
 *
 * 规范是 `E:\DRZIAN\docs\zian-push-migration\DECISION_推送改投Zotero_2026-09-29.md`：
 *   · WorkBuddy 写清单 `zian-intake.json`（临时文件 + 原子替换）；
 *   · 插件（本文件）消费清单 → 建条目 / 建集合链 / 写自有库 → 写回执 `zian-intake-result.json`；
 *   · **成功判据只认回执**，不认"清单已写入"，也不认退出码。
 *
 * ============================ 四条硬约束（决策文档 D1~D4） ============================
 *
 *   D1 论文池 `arxiv.db` 只读：这里只用 `zian.query()`（只读连接）查题录，
 *      缺的走 `zian.runArxivOnce("search")`。**绝不**走 `zian.importExternal()` ——
 *      那条路会让 Python 写池，而池已经降级为纯只读元数据源。
 *   D2 不产生任何 AI 内容：本文件不认识 cbc，也不写总结。
 *   D3 全自动：没有人工按键也要落库 → 由 zian.js 的轮询调用 `process()`；
 *      工具菜单里的「ZIAN：处理推送清单」只是兜底入口。
 *   D4 不写 `analysis_md`：主题行只登记（主题名 + 篇数 + source），
 *      调研报告与八点总结一律由用户在横栏按钮上手动触发。
 *
 * ============================ 幂等（这条最要紧） ============================
 *
 * 轮询会反复看到同一份清单（mtime 变化就处理一次），WorkBuddy 也可能重推同一批论文。
 * 所以每条都走**三级查重**，命中即 `skipped`，绝不重复建条目：
 *   ① 自有库 `zian_papers.arxiv_id` 命中；
 *   ② 自有库**归一化标题**命中（`zian.normTitle`，与既有查重口径一致）；
 *   ③ Zotero 库里已有条目（复用 `zian.findZoteroItem`：先看 extra 里的 `ZIAN:<id>` 标记，
 *      再看 archiveID/标题，且逐条复核）。
 * 其中 ① 之外的"已在库"还有一种情况：条目在 Zotero 里但不在本次要挂的集合下 ——
 * 那就**只补挂集合**（用户明确要的能力："直接在已有的文件夹下进行对应的文献写入"），
 * 状态仍报 `skipped`，但 reason 里写清补挂了哪个集合。
 *
 * ============================ 落库都写了什么 ============================
 *
 *   · Zotero：新建 `preprint` 条目（题录字段 + `extra` 里写 `ZIAN:<arxiv_id>` 身份标记，
 *     与既有条目完全一致，插件的面板/笔记/统计照常认它），并挂到主题对应的集合链下。
 *   · 自有库 `zian_papers`：题录（title/authors/year/venue/doi/pdf_url/abstract/theme）。
 *     **不写 summary/extraction**（D4）。
 *   · 自有库 `zian_themes`：登记主题行（source=intake + 当前篇数），**不写 analysis_md**。
 *   · 回执文件：逐条 ok/skipped/failed + 原因，供 WorkBuddy 核验。
 *
 * ============================ 不做什么（有意为之） ============================
 *
 *   · **不下载 PDF**：清单里的 `pdf_url` 只落库，不拉文件。PDF 由用户点「AI 总结」时
 *     按既有链路下载并挂到条目下（zian-agent.js 的 ensurePdfAndText）。理由：推送要快、
 *     要能几十篇一次跑完，而下载 PDF 会引入 arXiv 限流与大量磁盘写入。
 *   · **不改论文池**、不动用户在 Zotero 里已有的条目字段（只补挂集合）。
 */
var ZIANIntake = {
	MANIFEST_NAME: "zian-intake.json",
	RESULT_NAME: "zian-intake-result.json",

	/** 启动后第一次扫描的延迟（等 Zotero 与自有库都就绪） */
	SCAN_FIRST_MS: 8000,
	/** 之后的轮询间隔：只比对 mtime，成本极低 */
	SCAN_EVERY_MS: 60000,

	/** 正在处理时不允许重入（轮询 + 菜单可能同时触发） */
	_busy: false,
	_timer: null,
	_firstTimer: null,
	_lastMtime: 0,
	/** 上一次处理的 request_ts：同一份清单不再重复处理（force 可绕过） */
	_lastTs: null,

	/* ------------------------------------------------------------ 路径与读写 */

	/** 清单路径：pref 可改；默认 `<Zotero 数据目录>/zian/zian-intake.json` */
	manifestPath(zian) {
		const p = String(zian.pref("intakePath", "") || "").trim();
		if (p) {
			return p;
		}
		return zian.dataPath(this.MANIFEST_NAME);
	},

	/** 回执与清单**同目录**（WorkBuddy 侧按这个约定读回执） */
	resultPath(zian) {
		const man = this.manifestPath(zian);
		const cut = Math.max(man.lastIndexOf("\\"), man.lastIndexOf("/"));
		if (cut < 0) {
			return this.RESULT_NAME;
		}
		return man.slice(0, cut + 1) + this.RESULT_NAME;
	},

	async readText(path) {
		try {
			return Zotero.File.getContents(path);
		}
		catch (e) {}
		try {
			return await IOUtils.readUTF8(path);
		}
		catch (e) {
			return null;
		}
	},

	/** 写文件：先写临时文件再搬过去，避免对方读到半个文件（清单与回执都走这里） */
	async writeAtomic(path, text) {
		const tmp = path + ".tmp-" + Date.now();
		// 父目录可能还不存在（pref 可以指到任意路径；WorkBuddy 那边目录是它自己建的，
		// 但回执是我们写的，所以这里必须自己保证目录在）——少了这一步会表现为
		// "推送成功但没有回执"，而那正是对方判定失败的理由。
		try {
			const cut = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
			if (cut > 0) {
				await IOUtils.makeDirectory(path.slice(0, cut), { ignoreExisting: true, createAncestors: true });
			}
		}
		catch (e) {}
		let wrote = false;
		try {
			Zotero.File.putContents(Zotero.File.pathToFile(tmp), text);
			wrote = true;
		}
		catch (e) {
			try {
				await IOUtils.writeUTF8(tmp, text);
				wrote = true;
			}
			catch (e2) {
				return { ok: false, error: "写临时文件失败：" + ((e2 && e2.message) ? e2.message : e2) };
			}
		}
		if (!wrote) {
			return { ok: false, error: "写临时文件失败" };
		}
		try {
			await IOUtils.move(tmp, path);
			return { ok: true };
		}
		catch (e) {
			/* 搬不动就退一步：直接写目标文件（原子性丢了，但至少内容是对的） */
			try {
				Zotero.File.putContents(Zotero.File.pathToFile(path), text);
				try {
					await IOUtils.remove(tmp);
				}
				catch (e3) {}
				return { ok: true, degraded: true };
			}
			catch (e2) {
				return { ok: false, error: "写入 " + path + " 失败：" + ((e2 && e2.message) ? e2.message : e2) };
			}
		}
	},

	/** 文件的 lastModifiedTime（毫秒）；拿不到返回 0 */
	async mtimeOf(zian, path) {
		try {
			if (!(await zian.fileExists(path))) {
				return 0;
			}
		}
		catch (e) {}
		try {
			const st = await IOUtils.stat(path);
			return Number(st.lastModified) || 0;
		}
		catch (e) {}
		try {
			const f = Zotero.File.pathToFile(path);
			return Number(f.lastModifiedTime) || 0;
		}
		catch (e) {
			return 0;
		}
	},

	/* ------------------------------------------------------------ 清单归一化 */

	/**
	 * arXiv id 归一化：去掉 `vN` 版本后缀。
	 *
	 * 为什么必须有（复核 WorkBuddy 侧代码时发现的**口径差异**）：对方 `norm_arxiv()` 会剥版本号，
	 * 而这里原来按原样比对 —— 清单里写 `2401.00001v2`、自有库里存 `2401.00001` 时，
	 * 第一级查重（arxiv_id）就会漏，接着只能靠标题兜底；标题再被改写过就会**重复建条目**。
	 * 而且插件的身份标记是 `ZIAN:<id>`，`findZoteroItem` 按它精确匹配 ——
	 * 带 vN 的标记与既有条目的标记对不上，下一次推送又会建一遍。
	 * 池里的 id 实测也不带 vN（1054 行），所以剥掉后缀是与既有数据一致的写法。
	 */
	normArxivId(aid) {
		return String(aid === undefined || aid === null ? "" : aid).trim().replace(/v\d+$/i, "");
	},

	/** 清单里的一条 → 内部对象（字段缺失一律留空，**绝不猜**） */
	normalizeItem(raw, defaults) {
		const s = (v) => String(v === undefined || v === null ? "" : v).trim();
		const d = defaults || {};
		const o = {
			theme: s(raw.theme),
			arxivId: this.normArxivId(s(raw.arxiv_id)),
			title: s(raw.title),
			authors: s(raw.authors),
			year: s(raw.year),
			venue: s(raw.venue),
			doi: s(raw.doi),
			abstract: s(raw.abstract),
			pdfUrl: s(raw.pdf_url),
			topLevel: this.resolveTopLevel(raw, d),
		};
		// 年份可能带月份（"2026-08-11"）→ 只留 4 位年
		const m = /(\d{4})/.exec(o.year);
		o.year = m ? m[1] : "";
		return o;
	},

	/**
	 * 判断是否走顶层集合（不挂在 ZIAN-Papers 作用域根下）：
	 *   · 支持单条覆盖（item.top_level / item.scope）与清单默认（manifest.top_level / manifest.scope）；
	 *   · scope 为 "top" / "root" 或 top_level === true 时返回 true；
	 *   · 未指定时默认 false（100% 兼容既有清单）。
	 */
	resolveTopLevel(raw, defaults) {
		const r = raw || {};
		if (typeof r.top_level === "boolean") {
			return r.top_level;
		}
		const rs = String(r.scope || "").trim().toLowerCase();
		if (rs === "top" || rs === "root") {
			return true;
		}
		if (rs === "default" || rs === "scope" || rs === "zian") {
			return false;
		}
		const d = defaults || {};
		if (typeof d.topLevel === "boolean") {
			return d.topLevel;
		}
		return false;
	},

	/* ------------------------------------------------------------ 查重索引 */

	/**
	 * 自有库的查重索引：`arxiv_id → 行`、`归一化标题 → 行`。
	 * 一次 `allPapers()`（本机 1054 行）换掉逐条 SQL，几十篇的推送也不会拖慢。
	 */
	async storeIndex(zian) {
		const byArxiv = new Map();
		const byTitle = new Map();
		let rows = [];
		try {
			rows = await zian.store.allPapers();
		}
		catch (e) {
			zian.d("[intake] 读自有库失败（查重退化为只看 Zotero 侧）：" + ((e && e.message) ? e.message : e));
			rows = [];
		}
		for (const r of rows) {
			// 两边都按"剥掉 vN"的形态存/查，否则 `2401.00001v2` 与 `2401.00001` 会互相看不见
			const aid = this.normArxivId(r.id);
			if (aid && !byArxiv.has(aid)) {
				byArxiv.set(aid, r);
			}
			const t = zian.normTitle ? zian.normTitle(r.title) : "";
			if (t && !byTitle.has(t)) {
				byTitle.set(t, r);
			}
		}
		return { byArxiv: byArxiv, byTitle: byTitle, count: rows.length };
	},

	/* ------------------------------------------------------------ 元数据补齐 */

	/**
	 * 池里补字段（**只读**）：清单里缺 title/abstract 等时，用 arxiv_id 从池里取一份。
	 * 池里没有就返回 null，由调用方决定是否再去 arXiv 直查。
	 */
	async poolRow(zian, arxivId) {
		if (!arxivId) {
			return null;
		}
		try {
			const cols = await zian.paperColumns();
			const rows = await zian.query(
				"SELECT " + cols.join(", ") + " FROM papers WHERE id = :pid LIMIT 1",
				{ pid: arxivId }, cols);
			if (rows.length) {
				return zian.paperFromRow(rows[0]);
			}
		}
		catch (e) {
			zian.d("[intake] 查论文池失败（按没有处理）：" + ((e && e.message) ? e.message : e));
		}
		return null;
	},

	/**
	 * arXiv 直查（池里没有时）：走既有的"一次请求一个进程"桥接，**不写池**。
	 * 只在标题都拿不到时才动用（真实推送里清单本来就带题录，正常不会走到这）。
	 */
	async arxivLookup(zian, arxivId) {
		if (!arxivId || !zian.runArxivOnce) {
			return null;
		}
		try {
			const got = await zian.runArxivOnce("search",
				{ query: arxivId, source: "arxiv", max: 5 }, 120000);
			if (got && got.ok && Array.isArray(got.papers)) {
				const hit = got.papers.find((p) => String(p.id || "").trim() === arxivId);
				return hit || null;
			}
			zian.d("[intake] arXiv 直查没拿到结果：" + arxivId + " → " + ((got && got.error) || "无"));
		}
		catch (e) {
			zian.d("[intake] arXiv 直查找 " + arxivId + " 失败：" + ((e && e.message) ? e.message : e));
		}
		return null;
	},

	/* ------------------------------------------------------------ 集合（主题） */

	/** 在用户库根层级按名称查找已有顶层集合（找不到返回 null） */
	findTopLevelByName(idx, name) {
		if (!idx || !idx.rootIds || !idx.byId) {
			return null;
		}
		for (const id of idx.rootIds) {
			const e = idx.byId.get(id);
			if (e && e.name === name) {
				return id;
			}
		}
		return null;
	},

	/** 在用户库根层级新建顶层集合 */
	async createTopLevelCollection(zian, name) {
		try {
			const col = new Zotero.Collection();
			col.libraryID = Zotero.Libraries.userLibraryID;
			col.name = name;
			await col.saveTx();
			if (zian.d) {
				zian.d("[intake] createTopLevelCollection: " + name + " → id=" + col.id);
			}
			return col.id ? col : null;
		}
		catch (e) {
			if (zian.d) {
				zian.d("[intake] createTopLevelCollection 失败 " + name + ": " + e);
			}
			return null;
		}
	},

	/**
	 * 主题名 `A·B` → 集合链：
	 *   · 默认（opts.topLevel !== true）：`ZIAN-Papers/A/B`（与 `createMissingThemeFolders` 同一套约定）；
	 *   · 顶层（opts.topLevel === true）：直接从库根查找/新建 `A`，再在其下递归查找/新建 `B`、...
	 * 返回最深一级的集合 id；途中有一步建不出来就退回上一级（不整条失败）。
	 */
	async ensureCollection(zian, theme, opts) {
		const topLevel = !!(opts && opts.topLevel);
		const segs = String(theme || "").split("·").map((s) => s.trim()).filter(Boolean);
		if (topLevel) {
			if (!segs.length) {
				return { colId: null, created: [], reason: "顶层集合模式缺少 theme 路径" };
			}
			const created = [];
			let idx = await zian.refreshCollectionIndex();
			let pid = this.findTopLevelByName(idx, segs[0]);
			if (pid === null) {
				const topCol = await this.createTopLevelCollection(zian, segs[0]);
				if (!topCol) {
					return { colId: null, created: [], reason: "创建顶层集合「" + segs[0] + "」失败" };
				}
				created.push(segs[0]);
				idx = await zian.refreshCollectionIndex();
				pid = topCol.id;
			}
			for (let i = 1; i < segs.length; i++) {
				const seg = segs[i];
				let hit = zian.findChildByName(pid, seg);
				if (hit === null) {
					let parentObj = zian.col(pid);
					if (!parentObj) {
						parentObj = await Zotero.Collections.getAsync(pid);
					}
					if (!parentObj) {
						break;
					}
					const col = await zian.createCollection(parentObj, seg);
					if (!col) {
						break;
					}
					created.push(seg);
					await zian.refreshCollectionIndex();
					hit = col.id;
				}
				pid = hit;
			}
			return { colId: pid, created: created, reason: "" };
		}

		let root = null;
		try {
			root = await zian.resolveScopeAsync();
		}
		catch (e) {}
		if (!root) {
			return { colId: null, created: [], reason: "未找到 ZIAN-Papers 作用域根（请先在设置里选定）" };
		}
		if (!segs.length) {
			return { colId: root.id, created: [], reason: "" };
		}
		await zian.refreshCollectionIndex();
		const created = [];
		let pid = root.id;
		for (const seg of segs) {
			let hit = zian.findChildByName(pid, seg);
			if (hit === null) {
				let parentObj = zian.col(pid);
				if (!parentObj) {
					parentObj = await Zotero.Collections.getAsync(pid);
				}
				if (!parentObj) {
					break;
				}
				const col = await zian.createCollection(parentObj, seg);
				if (!col) {
					break;
				}
				created.push(seg);
				await zian.refreshCollectionIndex();
				hit = col.id;
			}
			pid = hit;
		}
		return { colId: pid, created: created, reason: "" };
	},

	/**
	 * 集合成员缓存：`colId → Set<itemID>`（用插件既有的 `collectItemsIn()` 取，避免依赖
	 * 记不准的 Collection.hasItem）。一次推送里同一个主题只算一次。
	 */
	async membersOf(zian, ctx, colId) {
		if (ctx.members.has(colId)) {
			return ctx.members.get(colId);
		}
		const set = new Set();
		try {
			for (const it of await zian.collectItemsIn([colId])) {
				set.add(it.id);
			}
		}
		catch (e) {
			zian.d("[intake] 取集合成员失败（按空集合处理）：" + ((e && e.message) ? e.message : e));
		}
		ctx.members.set(colId, set);
		return set;
	},

	/**
	 * 条目是否真的在集合里 —— **直读 Zotero DB**（绕开对象缓存）。
	 * 返回 true/false；查不了（DB 不可用）返回 null，调用方据此不要把"查不到"当成失败。
	 */
	async membershipInDb(zian, colId, itemID) {
		try {
			const rows = await Zotero.DB.queryAsync(
				"SELECT collectionID FROM collectionItems WHERE collectionID = ? AND itemID = ?",
				[Number(colId), Number(itemID)]);
			return !!(rows && rows.length);
		}
		catch (e) {
			return null;
		}
	},

	/**
	 * 把条目挂到集合下（幂等：已在里面就不动）。返回 true=这次真的挂了。
	 *
	 * ⚠️⚠️ 这里踩过一个**静默失败**（2026-09-30 真机第一次推送就中招：用户报"推送成功了
	 * 但 Zotero 里看不到"）。证据链：
	 *   · `Zotero.Collection.prototype.addItem` 只是转调 async 的 `addItems`
	 *     （`xpcom/data/collection.js:399`），而 `addItems` 第一件事就是
	 *     `Zotero.DB.requireTransaction()`（同文件 `:413`/`:422`）；
	 *   · 没有事务时它**以「被拒绝的 Promise」失败，而不是同步抛错**；
	 *   · 上一版写的是 `col.addItem(id); await col.saveTx();`（照抄 zian.js 里的老写法，
	 *     **没 await `addItem`**）⇒ 那个 rejection 被静默吞掉 ⇒ 回执报 `created`、
	 *     日志说"新建主题文件夹"，而 `collectionItems` 里一行都没有。
	 *
	 * 所以现在三步走：① 放进 `Zotero.DB.executeTransaction` 里；② **await**；
	 * ③ 挂完**直读 DB 回读确认**，没进去就退回 item 侧 API（`item.addToCollection` + `saveTx`，
	 * 自带事务），两条都不行才抛错 —— 错误会进回执的 `reason`，不再有静默成功。
	 */
	async attachToCollection(zian, ctx, colId, item) {
		const members = await this.membersOf(zian, ctx, colId);
		if (members.has(item.id)) {
			return false;
		}
		const col = Zotero.Collections.getAsync ? await Zotero.Collections.getAsync(colId) : null;
		if (!col) {
			throw new Error("取不到集合对象（collection " + colId + "）");
		}
		let firstErr = null;
		try {
			await Zotero.DB.executeTransaction(async () => {
				await col.addItem(item.id);
			});
		}
		catch (e) {
			firstErr = e;
		}
		let ok = await this.membershipInDb(zian, colId, item.id);
		if (ok !== true) {
			// 退路：item 侧 API（Zotero.Item.prototype.addToCollection + saveTx，自带事务）
			try {
				item.addToCollection(colId);
				await item.saveTx();
			}
			catch (e2) {
				if (!firstErr) {
					firstErr = e2;
				}
			}
			ok = await this.membershipInDb(zian, colId, item.id);
		}
		if (ok === false) {
			throw new Error("挂了集合但回读确认不到（collection " + colId + "）"
				+ (firstErr ? ("；首次尝试报错：" + ((firstErr && firstErr.message) ? firstErr.message : firstErr)) : ""));
		}
		if (ok === null) {
			// 回读不可用：不能证明失败，但也不能假装验证过 —— 如实记一行
			zian.d("[intake] 无法回读确认集合成员（DB 查询不可用），按成功处理：item "
				+ item.key + " → collection " + colId);
		}
		members.add(item.id);
		return true;
	},

	/* ------------------------------------------------------------ 建条目 */

	/**
	 * 建 `preprint` 条目。
	 * 字段写法与 `zian.mirrorPapersToZotero()` **保持一致**（同一种条目形状 + 同一个
	 * `ZIAN:<id>` 身份标记），否则插件的面板/笔记/查重会认不出这些条目。
	 */
	async createItem(zian, it) {
		const item = new Zotero.Item("preprint");
		item.libraryID = Zotero.Libraries.userLibraryID;
		item.setField("title", it.title);
		if (it.abstract) {
			item.setField("abstractNote", it.abstract);
		}
		if (it.authors) {
			try {
				item.setCreators(it.authors.split(/[,;、]\s*/).filter(Boolean)
					.map((n) => ({ creatorType: "author", name: n })));
			}
			catch (e) {
				zian.d("[intake] 作者字段解析失败（留空继续）：" + ((e && e.message) ? e.message : e));
			}
		}
		if (it.year) {
			item.setField("date", it.year);
		}
		if (it.doi) {
			item.setField("DOI", it.doi);
		}
		else if (/^\d{4}\.\d{4,5}(v\d+)?$/.test(it.arxivId)) {
			// 与既有条目一致：arXiv 论文补一个 arXiv DOI
			item.setField("DOI", "10.48550/arXiv." + it.arxivId.replace(/v\d+$/, ""));
		}
		if (it.arxivId) {
			item.setField("url", "https://arxiv.org/abs/" + it.arxivId);
		}
		else if (it.pdfUrl) {
			item.setField("url", it.pdfUrl);
		}
		try {
			item.setField("repository", "arXiv");
			if (it.arxivId) {
				item.setField("archiveID", "arXiv:" + it.arxivId);
			}
			if (it.venue) {
				item.setField("libraryCatalog", it.venue);
			}
			item.setField("language", "en");
		}
		catch (e) {
			// preprint 类型在不同 Zotero 版本里字段名有差异：缺字段不该让整条失败
		}
		// 身份标记（与既有条目完全一致）；非 arXiv 条目用标题兜底，保证查重仍可用
		const key = it.arxivId || ("title:" + zian.normTitle(it.title));
		item.setField("extra", zian.MARK_ITEM + key
			+ (it.theme ? "\nZIAN-THEME:" + it.theme : "")
			+ "\nZIAN-PUSH:" + this.SOURCE_TAG);
		await item.saveTx();
		return item;
	},

	/** 写在 extra 里的来源标记：便于以后统计"哪些条目是推送进来的" */
	SOURCE_TAG: "intake",

	/**
	 * 一个主题串 → 集合链清单。**多主题用 `|` 分隔**（插件既有约定，自有库里有 3 行这样的数据）：
	 *   `A·B|C` → 要挂 [`A/B`, `C`] 两个集合。
	 * 自有库里的 `theme` 字段仍写**原串**（与既有约定一致，不要自作主张拆开）。
	 * WorkBuddy 侧目前每篇只给一个主题，但契约上这里必须容得下 `|`
	 * （对方在交付报告里专门问过这一点）。
	 */
	themeList(theme) {
		return String(theme || "").split("|").map((s) => s.trim()).filter(Boolean);
	},

	/**
	 * 「已在库」也要保证它在**目标文件夹**下 —— 用户明确要的能力：
	 * 「或者直接在已有的文件夹下进行对应的文献写入」。
	 *
	 * 为什么三级查重都要走这一步：论文很可能早就在库里（自有库命中 / Zotero 命中），
	 * 但这次推送把它归到了另一个主题 → 只补挂集合、不重复建条目。
	 * 找不到条目对象就不动（不算失败，原因照旧报 skipped）。
	 */
	async ensureAttached(zian, ctx, it, itemKey, out) {
		const themes = this.themeList(it.theme);
		if (!themes.length || !ctx.colFor) {
			return;
		}
		let item = null;
		try {
			if (Zotero.Items.getByLibraryAndKey) {
				item = Zotero.Items.getByLibraryAndKey(Zotero.Libraries.userLibraryID, itemKey);
			}
		}
		catch (e) {
			item = null;
		}
		if (!item) {
			try {
				item = await zian.findZoteroItem({ id: it.arxivId, title: it.title });
			}
			catch (e) {
				item = null;
			}
		}
		if (!item) {
			return;
		}
		const attached = [];
		for (const theme of themes) {
			const colId = await ctx.colFor(theme, { topLevel: it.topLevel });
			if (!colId) {
				continue;
			}
			try {
				if (await this.attachToCollection(zian, ctx, colId, item)) {
					attached.push(theme);
				}
			}
			catch (e) {
				out.reason += "；补挂「" + theme + "」失败：" + ((e && e.message) ? e.message : e);
			}
		}
		if (attached.length) {
			out.reason += "；已补挂到「" + attached.join("」「") + "」";
		}
	},

	/* ------------------------------------------------------------ 单条处理 */

	async processOne(zian, raw, ctx) {
		const it = this.normalizeItem(raw, ctx.defaults);
		const out = {
			arxiv_id: it.arxivId,
			title: it.title,
			theme: it.theme,
			status: "failed",
			reason: "",
		};

		// ① 自有库 arxiv_id 命中
		if (it.arxivId && ctx.index.byArxiv.has(it.arxivId)) {
			const row = ctx.index.byArxiv.get(it.arxivId);
			out.status = "skipped";
			out.reason = "已在库（自有库 arxiv_id 命中：" + row.itemKey + "）";
			out.item_key = row.itemKey;
			await this.ensureAttached(zian, ctx, it, row.itemKey, out);
			return out;
		}
		// ② 自有库归一化标题命中
		const nt = zian.normTitle ? zian.normTitle(it.title) : "";
		if (nt && ctx.index.byTitle.has(nt)) {
			const row = ctx.index.byTitle.get(nt);
			out.status = "skipped";
			out.reason = "已在库（自有库标题命中：" + row.itemKey + "）";
			out.item_key = row.itemKey;
			await this.ensureAttached(zian, ctx, it, row.itemKey, out);
			return out;
		}
		// ③ Zotero 库里已有条目（extra 标记 / archiveID / 标题，逐条复核）
		let existing = null;
		try {
			existing = await zian.findZoteroItem({ id: it.arxivId, title: it.title });
		}
		catch (e) {
			existing = null;
		}
		if (existing) {
			out.status = "skipped";
			out.reason = "已在库（Zotero 条目 " + existing.key + "）";
			out.item_key = existing.key;
			await this.ensureAttached(zian, ctx, it, existing.key, out);
			return out;
		}

		// 元数据补齐：清单缺什么就用池里那份补（池只读），再不行才去 arXiv 直查
		if (!it.title || !it.abstract || !it.authors) {
			const row = await this.poolRow(zian, it.arxivId);
			if (row) {
				it.title = it.title || String(row.title || "");
				it.abstract = it.abstract || String(row.abstract || "");
				it.authors = it.authors || String(row.authors || "");
				it.year = it.year || String(row.year || "");
				it.venue = it.venue || String(row.venue || "");
				it.doi = it.doi || String(row.doi || "");
				it.pdfUrl = it.pdfUrl || String(row.pdfUrl || "");
			}
			else if (it.arxivId && !it.title) {
				const hit = await this.arxivLookup(zian, it.arxivId);
				if (hit) {
					it.title = it.title || String(hit.title || "");
					it.abstract = it.abstract || String(hit.abstract || "");
					it.pdfUrl = it.pdfUrl || String(hit.pdf_url || hit.pdfUrl || "");
					it.year = it.year || String(hit.year || "");
				}
			}
		}
		if (!it.title) {
			out.reason = "拿不到标题（清单没给，论文池与 arXiv 也没查到）—— 不建条目，避免建出无法辨认的条目";
			return out;
		}
		// 回执里要带上**补齐之后**的标题与 id：WorkBuddy 侧的核验/汇报按它显示条目，
		// 只给 reason 的话那边只能显示 "-"（对方在交付报告里专门提了这一点）。
		out.title = it.title;
		out.arxiv_id = it.arxivId || out.arxiv_id;

		// 建条目 + 挂集合（多主题 `A·B|C` → 每一段都挂）
		const themes = this.themeList(it.theme);
		const colIds = [];
		for (const theme of themes) {
			if (!ctx.colFor) {
				break;
			}
			const colId = await ctx.colFor(theme, { topLevel: it.topLevel });
			if (colId) {
				colIds.push(colId);
			}
			else {
				out.reason = (out.reason ? out.reason + "；" : "")
					+ "主题「" + theme + "」的文件夹没建起来（作用域根缺失？）";
			}
		}
		let item = null;
		try {
			item = await this.createItem(zian, it);
		}
		catch (e) {
			out.reason = "建条目失败：" + ((e && e.message) ? e.message : e);
			return out;
		}
		out.item_key = item.key;
		for (const colId of colIds) {
			try {
				await this.attachToCollection(zian, ctx, colId, item);
			}
			catch (e) {
				out.reason = (out.reason ? out.reason + "；" : "") + ((e && e.message) ? e.message : e);
			}
		}

		// 自有库：题录（**不写 summary / extraction**，D4）
		try {
			await zian.store.upsertPaper(item.key, {
				libraryID: Zotero.Libraries.userLibraryID,
				id: it.arxivId,
				title: it.title,
				authors: it.authors,
				year: it.year,
				venue: it.venue,
				doi: it.doi,
				pdfUrl: it.pdfUrl,
				abstract: it.abstract,
				theme: it.theme,
			});
		}
		catch (e) {
			out.reason = "条目已建，但写自有库失败：" + ((e && e.message) ? e.message : e);
			return out;
		}

		out.status = "created";
		ctx.touchedThemes.add(it.theme);
		return out;
	},

	/* ------------------------------------------------------------ 主题行登记 */

	/** 登记主题行（**不写 analysis_md**）：source=intake + 当前篇数 */
	async registerThemes(zian, themes) {
		const done = [];
		if (!themes.length) {
			return done;
		}
		// 篇数只查一次（countByTheme 是全表聚合；每个主题查一遍纯属浪费）
		let counts = null;
		try {
			counts = await zian.store.countByTheme();
		}
		catch (e) {
			counts = null;
		}
		for (const theme of themes) {
			if (!theme) {
				continue;
			}
			try {
				const n = (counts && counts.has(theme)) ? counts.get(theme) : null;
				const patch = { source: "intake" };
				if (n !== null) {
					patch.paperCount = n;
				}
				await zian.store.upsertTheme(theme, patch);
				done.push(theme + (n === null ? "" : "(" + n + " 篇)"));
			}
			catch (e) {
				zian.d("[intake] 登记主题行失败 " + theme + "：" + ((e && e.message) ? e.message : e));
			}
		}
		return done;
	},

	/* ------------------------------------------------------------ 主流程 */

	/**
	 * 处理一次清单。返回 {ok, reason, counts, details}（失败也给结构，便于回执）。
	 * opts.force = true 时忽略"这份清单已处理过"的短路（菜单兜底用）。
	 */
	async process(zian, opts) {
		const o = opts || {};
		const manPath = this.manifestPath(zian);
		const resPath = this.resultPath(zian);
		const out = {
			ok: false, reason: "", manifest: manPath, result: resPath,
			counts: { created: 0, skipped: 0, failed: 0 }, details: [],
		};
		if (!(await zian.fileExists(manPath))) {
			out.reason = "没有清单文件：" + manPath;
			return out;
		}
		const txt = await this.readText(manPath);
		if (!txt) {
			out.reason = "清单读不出来（空文件或权限问题）：" + manPath;
			return out;
		}
		let man = null;
		try {
			man = JSON.parse(txt);
		}
		catch (e) {
			out.reason = "清单不是合法 JSON：" + ((e && e.message) ? e.message : e);
			await this.writeReceipt(zian, {
				request_ts: null, ok: false, counts: out.counts,
				error: out.reason, details: [],
			});
			return out;
		}
		const ts = man && man.request_ts !== undefined && man.request_ts !== null
			? String(man.request_ts) : "";
		const items = (man && Array.isArray(man.items)) ? man.items : [];
		if (!ts) {
			out.reason = "清单缺少 request_ts（回执无法配对，按失败处理）";
			await this.writeReceipt(zian, {
				request_ts: null, ok: false, counts: out.counts,
				error: out.reason, details: [],
			});
			return out;
		}
		if (!o.force && this._lastTs === ts) {
			out.ok = true;
			out.reason = "这份清单（request_ts=" + ts + "）已经处理过，未重复处理";
			return out;
		}
		// 重启后第一次扫描：内存里的 _lastTs 是空的，但自有库 meta 里记着上次处理的是哪一份。
		// 不读它的话，插件每次重启都会把最后那份清单再走一遍（幂等所以不会建重复条目，
		// 但白跑一遍、还会覆盖回执的时间戳）。
		if (!o.force && this._lastTs === null) {
			try {
				const last = await zian.store.getMeta("intake_last_ts");
				if (last !== null && last !== undefined && String(last) === ts) {
					this._lastTs = ts;
					out.ok = true;
					out.reason = "这份清单（request_ts=" + ts + "）在本次会话之前已处理过（自有库 meta 记着），未重复处理";
					return out;
				}
			}
			catch (e) {}
		}

		zian.d("[intake] 开始处理清单：" + manPath + "，request_ts=" + ts
			+ "，共 " + items.length + " 条（来源 " + String(man.origin || "?") + "）");

		const manifestTopLevel = this.resolveTopLevel(man, { topLevel: false });
		const ctx = {
			defaults: { topLevel: manifestTopLevel },
			index: await this.storeIndex(zian),
			touchedThemes: new Set(),
			// 集合缓存：mode+主题 → 集合 id；以及 集合 id → 成员集合（判重挂用）
			colCache: new Map(),
			members: new Map(),
			colFor: async (theme, opts) => {
				const topLevel = !!(opts && opts.topLevel);
				const cacheKey = (topLevel ? "top:" : "scope:") + theme;
				if (ctx.colCache.has(cacheKey)) {
					return ctx.colCache.get(cacheKey);
				}
				const g = await this.ensureCollection(zian, theme, { topLevel: topLevel });
				ctx.colCache.set(cacheKey, g.colId);
				if (g.created.length) {
					zian.d("[intake] 新建" + (topLevel ? "顶层" : "主题") + "文件夹：" + theme + " → 新建 " + JSON.stringify(g.created));
				}
				if (g.reason) {
					zian.d("[intake] 主题「" + theme + "」的集合有异常：" + g.reason);
				}
				return g.colId;
			},
		};

		const details = [];
		for (const raw of items) {
			let d = null;
			try {
				d = await this.processOne(zian, raw || {}, ctx);
			}
			catch (e) {
				d = {
					arxiv_id: String((raw || {}).arxiv_id || ""),
					title: String((raw || {}).title || ""),
					status: "failed",
					reason: "处理时抛异常：" + ((e && e.message) ? e.message : e),
				};
			}
			details.push(d);
			if (d.status === "created") {
				out.counts.created++;
			}
			else if (d.status === "skipped") {
				out.counts.skipped++;
			}
			else {
				out.counts.failed++;
			}
			if (details.length % 10 === 0) {
				zian.d("[intake] 进度 " + details.length + "/" + items.length
					+ "（新建 " + out.counts.created + "，跳过 " + out.counts.skipped
					+ "，失败 " + out.counts.failed + "）");
				zian.flushDiag();
			}
		}

		const themes = await this.registerThemes(zian, Array.from(ctx.touchedThemes));
		if (themes.length) {
			zian.d("[intake] 主题行已登记：" + themes.join("、"));
		}

		// 回执：WorkBuddy 只认这个文件
		const receipt = {
			request_ts: man.request_ts,
			finished_at: new Date().toISOString(),
			ok: out.counts.failed === 0,
			counts: out.counts,
			origin: String(man.origin || ""),
			source: "zian-papers-zotero-plugin",
			details: details,
		};
		const w = await this.writeReceipt(zian, receipt);
		out.ok = receipt.ok || out.counts.created > 0;
		out.details = details;
		out.receiptWritten = !!w.ok;
		if (!w.ok) {
			out.reason = "回执写失败：" + w.error;
		}
		this._lastTs = ts;
		try {
			await zian.store.setMeta("intake_last_ts", ts);
			await zian.store.setMeta("intake_last_at", receipt.finished_at);
		}
		catch (e) {}
		zian.d("[intake] 处理完成：新建 " + out.counts.created + "，跳过 " + out.counts.skipped
			+ "，失败 " + out.counts.failed + "，回执 " + resPath
			+ (w.degraded ? "（原子替换不可用，直接写的）" : ""));
		zian.flushDiag();
		return out;
	},

	async writeReceipt(zian, receipt) {
		const path = this.resultPath(zian);
		return await this.writeAtomic(path, JSON.stringify(receipt, null, 1) + "\n");
	},

	/* ------------------------------------------------------------ 轮询 */

	/** 起轮询：启动 8 秒后先扫一次，之后每 60 秒只看 mtime */
	watchStart(zian) {
		this.watchStop();
		const tick = async (first) => {
			try {
				if (this._busy) {
					return;
				}
				const path = this.manifestPath(zian);
				const mt = await this.mtimeOf(zian, path);
				if (!mt) {
					return;
				}
				if (!first && mt === this._lastMtime) {
					return;
				}
				this._lastMtime = mt;
				this._busy = true;
				try {
					await this.process(zian, {});
				}
				finally {
					this._busy = false;
				}
			}
			catch (e) {
				this._busy = false;
				zian.d("[intake] 轮询处理失败：" + ((e && e.message) ? e.message : e));
				zian.flushDiag();
			}
		};
		this._firstTimer = setTimeout(() => tick(true), this.SCAN_FIRST_MS);
		this._timer = setInterval(() => tick(false), this.SCAN_EVERY_MS);
		zian.d("[intake] 已起轮询：清单 " + this.manifestPath(zian)
			+ "（启动后 " + Math.round(this.SCAN_FIRST_MS / 1000) + " 秒首扫，之后每 "
			+ Math.round(this.SCAN_EVERY_MS / 1000) + " 秒比对 mtime）");
		// 通道状态也写一行。为什么：真机第一次推送时我只有诊断文件可看，
		// 而"推送了但没反应"最常见的两个原因（清单路径写错 / 目录还没建）在这一行里直接可见。
		this.reportState(zian).catch(() => {});
	},

	/** 把 intake 通道的当前状态写进诊断（清单一句话：有没有/多大/上次处理过哪次） */
	async reportState(zian) {
		const manPath = this.manifestPath(zian);
		let exists = false;
		let mt = 0;
		try {
			exists = await zian.fileExists(manPath);
			mt = await this.mtimeOf(zian, manPath);
		}
		catch (e) {}
		let lastTs = "(未知)";
		try {
			const v = await zian.store.getMeta("intake_last_ts");
			lastTs = (v === null || v === undefined || v === "") ? "(还没处理过)" : String(v);
		}
		catch (e) {}
		const cut = Math.max(manPath.lastIndexOf("\\"), manPath.lastIndexOf("/"));
		let dirOk = false;
		try {
			dirOk = cut <= 0 ? true : await zian.fileExists(manPath.slice(0, cut));
		}
		catch (e) {}
		zian.d("[intake] 通道状态：清单 " + manPath
			+ "｜存在=" + (exists ? "是" : "否")
			+ (exists ? ("（mtime=" + new Date(mt).toISOString() + "）") : "")
			+ "｜所在目录存在=" + (dirOk ? "是" : "**否（路径写错了？）**")
			+ "｜上次处理的 request_ts=" + lastTs);
		zian.flushDiag();
	},

	watchStop() {
		if (this._timer) {
			clearInterval(this._timer);
			this._timer = null;
		}
		if (this._firstTimer) {
			clearTimeout(this._firstTimer);
			this._firstTimer = null;
		}
	},

	/** 手动跑一次（工具菜单兜底）：忽略"已处理过"的短路 */
	async runNow(zian) {
		if (this._busy) {
			return { ok: false, reason: "上一次处理还在跑，稍等" };
		}
		this._busy = true;
		try {
			const r = await this.process(zian, { force: true });
			await this.watchRefreshMtime(zian);
			return r;
		}
		finally {
			this._busy = false;
		}
	},

	/** 手动跑完把 mtime 记下来，免得轮询又立刻处理一遍 */
	async watchRefreshMtime(zian) {
		try {
			this._lastMtime = await this.mtimeOf(zian, this.manifestPath(zian));
		}
		catch (e) {}
	},
};
