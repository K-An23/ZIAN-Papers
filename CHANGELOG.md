# 变更记录

## 2026-10-06: Zotero 插件 v0.23.16 —— 设置里的下拉「点一下没反应」：**这个窗口没有 Gecko 的菜单皮肤表**

用户报：设置窗口里模型下拉**能弹出来，但点候选项没反应**（20:39 截图）。查下来根因不在 `menulist`
本身，而在**插件自己的独立窗口拿不到 Gecko 的菜单皮肤表 `menu.css`** —— 那个弹层是个"半成品"。

### 截图上的指纹（定位入口）

用户那张截图里，**19 个候选项的每一项文字都画了两遍**。像素量出来：弹层内恒有两列文字，
x≈200–355 与 x≈370–530。正常的 `menupopup` 不会这样。

### 根因链（逐条在 `F:\Zotero\omni.ja` 里核过，不是推的）

| 环节 | 事实 |
|---|---|
| 两个 label 是必然的 | `elements/menu.js:204-216` 的 `MozMenuItem.render()` 固定同时插入 `.menu-text` 与 `.menu-highlightable-text`；谁来藏其中一个由 **skin** 表 `menu.css:313-316` 决定 |
| 这张表进不来 | 弹层影子根只 link 了 `chrome://global/skin/global.css`（`elements/menupopup.js:123`），而 Zotero 10.0.5 的该文件**只 `@import global-shared.css`**，不含 `menu.css` |
| 一起丢掉的还有更要命的一条 | `menu.css:245-250` 的 `.menu-text, .menu-icon, .menu-highlightable-text, .menu-accel { pointer-events: none }` —— 它负责让鼠标事件穿过 label 落到 menuitem 上；缺了它，点在候选词上时事件的目标是内层 label |
| 组件的交互分支也判不出来 | `menupopup.js:167-180` 明确只认 `event.target.localName == "menuitem"` |

补充事实：`chrome/toolkit/content/global/xul.css` 只给 `menupopup` **定位与层级**
（`position: fixed` / `-moz-top-layer` / `z-index` / `-moz-inert: none`）以及 `.menu-text { flex: 1 }`，
**不含**上面那两条。所以"弹层能浮起来、悬停能高亮"与"点不动"并不矛盾。

### 修法（三层，缺一不可）

1. `prefs.xhtml` 样式表**第一行** `@import url("chrome://global/skin/menu.css")` —— 把整张表引进来。
   排在最前还有一个作用：本文件自己写的 menulist / menupopup 规则在同等优先级下仍压过它（保持原有字号等设定）。
2. **文档级兜底两条**（万一 import 那条路被挡）：藏掉 `.menu-highlightable-text`、给内层 label
   `pointer-events: none`；再补 `flex: 1 / min-width: 0`、无图标与无快捷键时不留空位、
   `menulist > menupopup { min-width: 0; font: inherit }`。弹层里的项是 **light DOM**，文档级选择器能命中。
3. **JS 兜底**：`ZianPrefs.wirePickerFallback()` —— 给 5 个下拉的弹层各挂一条 `click`，命中 menuitem 就显式
   `selectedItem = item` 并 `hidePopup()`。幂等（`selectedItem` setter 遇 `oldval == val` 直接 return），
   正常路径下不产生副作用；万一 Gecko 那条 command 链仍然不走，它保证选项照样能选上。

### 记录在案的两件事

- **上一版给的方案是错的**：我一度评为"把 5 个下拉换成主面板那套 `toolbarbutton + menupopup`"。
  `toolbarbutton` 里的 `menupopup` 在同一个独立窗口里**同样**拿不到 `menu.css`，换组件治不了根。
- **未证的推断**：Gecko 的菜单激活在 C++（omni 的 JS 里找不到派发 `command` 的代码），本机无法点 GUI 复现，
  所以"label 成为鼠标目标 ⇒ 点击失效"这一步仍是推断。判别法：聚焦下拉后按 `↓` 或首字母 ——
  `menulist.js:41-83` 的按键处理会直接 `activeChild.doCommand()`，绕开鼠标通路；键盘能改值即锁定鼠标链路。
  旁证：同一下拉在 19:33（UTC 11:33:26）曾成功写入 `cbcModel=glm-5.3-flashx`（见 `zian-diag.json`）。

### 测试

`ui_test` 172 → 176：新增 4 条断言锁住修法（必须 `@import` 到 menu.css、兜底两条规则都在、
`wirePickerFallback` 存在且 5 个下拉都挂）。

## 2026-10-05: Zotero 插件 v0.23.15 —— 关 Zotero 要等几十秒、还冒出一个空白小窗口：**退出收尾从来没跑**

用户报：关闭 Zotero 后会弹出一个小窗口、几秒后才消失，退出明显变慢；怀疑是插件或 `updater.exe`。
排查过程中一度排除过本插件（只做了静态代码审查："插件里没有多余的建窗调用"），**那个结论是错的**，
后来用二分对照实测推翻 —— 因果关系不在"谁建窗"，在"**谁的清理没跑完**"。

### 症状与实测（二分对照）

| 轮次 | 实际启用的插件 | 空白窗口 | 退出耗时 |
|---|---|---|---|
| R1 | zian-papers + Zotero GPT | 2 个 | 44 s |
| R2 | **只有 zian-papers** | **2 个** | 50 s |
| R3 | 一个都没有（安全模式） | **0 个** | 1 s |

R2 与 R3 的唯一差别就是本插件。我这边复核的裸证据（`%TEMP%\zotero_debugtext.log`，703 KB）：

- `WARNING: ... "zian-store.sqlite#0: waiting for shutdown" ... "isCloseRequested":false`（4 次）
- `FATAL ERROR: AsyncShutdown timeout in profile-before-change` → `###!!! ABORT: file resource://gre/modules/Sqlite.sys.mjs:400`
- `[zian] watchdog 出错: TypeError: can't access property "document", Zotero.getMainWindow() is null`（20 次）

⇒ **Zotero 不是正常退出，是被 Gecko 强制中止**（本机复测：`67.1 s` + `WerFault.exe` 崩溃上报）。

### 根因（两层，第二层是我第一版修法踩的新坑）

**第一层：`bootstrap.js:212` 的早退。**
```js
function shutdown({ id, version, resourceURI, rootURI }, reason) {
	if (reason === APP_SHUTDOWN) { return; }   // ← Zotero 正常退出传的就是 APP_SHUTDOWN
```
于是用户关 Zotero 时插件什么都不做：两个定时器继续跑（watchdog 每 3 秒调
`Zotero.getMainWindow().document`，主窗口已销毁 ⇒ 每 3 秒一条 TypeError）、
`zian-store.sqlite` 连接不关。Gecko 的 Sqlite shutdown blocker 在 `profile-before-change`
阶段死等所有连接关闭，等不到就超时 → **ABORT 整个进程**（44~92 秒）。旧注释里
"连接也会随进程结束释放"是错误假设：Gecko 不等进程结束，它先超时强杀。

**那个空白小窗口**是 Zotero 自己的错误框渲染不出来：退出被拖长后，同步 streamer 重连读凭据
撞上已关的登录库 → `Services.prompt.alert()`；可主窗口已经销毁 ⇒
`nsIWindowWatcher.openWindow` 失败（0x8046001e），对话框建出来但没内容。安全模式没加载插件、
1 秒就退完，streamer 来不及报错，所以不出现。

**第二层（我第一版修法为什么无效，v0.23.13）：**沿用老代码那句
`if (typeof ZIANStore !== "undefined" && ZIANStore && ZIANStore.close)`。
bootstrap 自己的作用域里**根本没有 `ZIANStore` 这个名字**（插件脚本是
`loadSubScript(..., ctx)` 载进 ctx 的）——对未声明标识符 `typeof` 不抛错、永远返回
`"undefined"` ⇒ 这个 if 永远不成立，**所谓"关掉自有库连接"从来没执行过**。
实测：修前 `67.1 s` / 修后 `68.8 s`，一模一样（定时器清了、连接照样没关）。
第二版改走 `ZIAN_CTX.ZIANStore`。

### 修法

- 新增 `zianCleanup(reason)`：**无条件**清定时器（`ZIAN.shutdown()`）+ **发起**关自有库连接
  （`ZIANStore.close()` 是异步的；不 await，但必须发起，发起后连接才进入 `isCloseRequested`）。
  取实例统一走 `ZIAN_CTX.ZIANStore`（拿不到就把"没拿到 ZIANStore"写进诊断，不许静默跳过）。
- 两个入口：`quit-application` 观察者（**早于** `profile-before-change`，让关库尽早发起）
  + `shutdown()`（不再对 `APP_SHUTDOWN` 早退）。内部 `zianCleanedUp` 闸保证只跑一次。
- UI 拆卸仍只在"非 APP_SHUTDOWN"时做（那时窗口还在）。
- `zian.js` 的 watchdog：取主窗口前判空（`Zotero.getMainWindow()` 可能返回 null），
  不再每 3 秒刷 TypeError 把真正的退出问题淹掉。
- 收尾结果写进 `zian-diag.json`（退出路径上控制台不一定开着，落盘才查得到）。

### 验证（同机同法，调用 `CloseMainWindow` + 逐 150 ms 监控进程）

| | 修前 0.23.12 | 修后 0.23.15 |
|---|---|---|
| 退出耗时 | **67.1 s** | **1.0 s** |
| `WerFault.exe` 崩溃上报 | 出现 | 无 |
| `zian-store.sqlite#0: waiting for shutdown` | 4 次 | **0** |
| `FATAL ERROR: AsyncShutdown timeout` / `###!!! ABORT` | 有 | **0** |
| `[zian] watchdog 出错` | 20 次 | **0** |
| 调试日志里的收尾行 | 无 | `[zian] 退出收尾（quit-application）：ZIAN.shutdown() ok; ZIANStore.close() started` |

（0.23.14 与 0.23.15 各测一次，均为 1.0~1.1 s；0.23.15 只改了一处日志前缀重复，
仍重新装机复测，避免"验证的构建与提交的源码不一致"。）

`ui_test.js` 新增第 11b 节（9 条源码级断言）：不许 `APP_SHUTDOWN` 早退、收尾必须无条件调用、
UI 拆卸仍受 `isAppShutdown` 约束、`quit-application` 必须挂上、幂等闸、**不许裸引用 `ZIANStore`**、
不许 `typeof ZIANStore !== ...`、拿不到要记诊断、watchdog 判空。
ui_test 160 → **172**，其余测试全绿。

### 遗留（本次不处理）

那条 Alert 的正文是实打实的：「Zotero 无法访问您的登录信息，可能是由于 Zotero 的登录数据库已损坏」。
关机时刻读不到凭据很可能只是时序问题；但若平时同步也报这个，就是 `logins.json` / `key4.db`
真有问题，值得单独查。

## 2026-10-04: Zotero 插件 v0.23.12 —— 书目字段改读**条目自身**，不再依赖推送清单与 arxiv.db

用户指示：「插件直接读条目自己的就可以了，不需要依赖 workbuddy 推送的结果以及 arxiv.db」。

### 背景（上一轮留下的缺口）

用户手拖一份下载好的 PDF 进 Zotero，Zotero 自己识别出了**正常的条目**（`preprint` + 标题 +
arXiv `2610.00917` + 作者 + DOI + 日期），但插件自有库那一行书目字段全空 ⇒ 笔记头部没有
「标题」行、标注行也没有 arXiv 号。原因：会写书目字段的只有两条路（WorkBuddy 推送清单
`zian-intake.js`、旧论文池 `arxiv.db` 的 `importFromPool`），这条都没走到；而「AI 总结」
只写 AI 自己的字段（summary / extraction / provider / model / at / 普遍现象 / 方法方案 /
core_question）。之后 `findPaper` 看到库里那行"有 summary"就直接返回（`via: 自有库`），
于是永远是空的。实测 1056 篇有总结的论文里只有那 2 篇 title 为空，正是手拖进来的。

### 改动

- 新增 `ZIAN.itemBibFields(item)`：从**条目自身**读书目字段（标题 / 作者 / 年份 / 期刊或
  预印本仓库 / DOI / 摘要 / arXiv ID）。
  - 作者按库里的格式存 JSON 数组字符串（`["Yixuan Li", …]`，与推送清单一致；`fieldMode=1`
    的单字段姓名直接用 `name`）。
  - `year` 从 `date` 里取 4 位年份；`venue` 依次取 publicationTitle / proceedingsTitle /
    repository / institution / university / bookTitle（预印本条目用的是 `repository`）。
- 新增 `ZIAN.arxivIdFromItem(item)`：arXiv 号可能在四个地方，依次探测
  `archiveID`（`arXiv:2610.00917`）→ `extra` → `url`（`arxiv.org/abs/…`）→
  `DOI`（`10.48550/arXiv.…`），并统一剥掉版本号。
- 新增 `ZIAN.fillBibFromItem(item, row)`：把上面这些字段**补空**进自有库（已有非空值一律不动，
  与 `importFromPool` 的合并规则同一个理由：库里的值可能来自用户手改，覆盖会静默销毁数据）；
  **只在库里已有这一行时才补** —— 没有行说明这篇还没进自有库，凭空建行会让"未收录"的论文
  看起来像已收录。整条路径不碰论文池。
- 接线两处：`findPaper()` 的每条返回路径（面板、笔记、主题卡片都走它）与 `zian-agent.js`
  写完总结之后的 `fillBibFromItem`（这样"总结完立刻看笔记"也已经有标题）。
- ⚠️ 位置有讲究：`findPaper` 里**先按"原始行"决定要不要回论文池**，补空放在返回之前。
  先补空的话，空壳行会被补上一个标题，那条判断不再成立、论文池的八点总结就再也导不进来 ——
  `decouple_test` 的「空壳行会回池子补齐」当场抓住了这个写法（第一次就是这么写错的）。

### 测试

`decouple_test.js` 新增第 4b 节（20 项）：arXiv 号的四个来源与版本号剥离、手拖 PDF 条目补出
标题/arXiv/作者/年份/venue、只补空（已有的非空 title/venue 不被覆盖）、补空有诊断可查、
真落盘、**整条路径零次论文池查询**、库里没有该行时不建新行。
全量测试：decouple 111 → **131**，其余全绿（note_math、note_md、note_probe、agent 175、
ui 160、edit、intake 117、store 84、extract）。

### 数据修复

`onceRefreshNotes` 重写笔记（本地重算，0 次模型调用），让那 2 篇笔记补上「标题」行与 arXiv 号。

## 2026-10-04: Zotero 插件 v0.23.11 —— 笔记里 `$` 公式渲染成红色 parse error（+ 提示词补排版要求）

用户报两件事：①好几篇笔记里的公式渲染成红色报错；②新总结的一篇（Finding the Right Fit）
里「（1）（2）（3）」被写在同一段，而不是逐条分段。

### ① KaTeX parse error：**121 处是渲染器的锅**，不是模型写坏的

做法：把全库笔记里 **8015 个公式节点**抽出来（含 `-wal` 里的最新写入），用 KaTeX 0.16.11
逐个校验 —— **123 个解析失败，全部是行内公式（`span`），块级（`pre`）0 个**。

| 成因 | 处数 | 归属 |
|---|---|---|
| 公式正文里混进了 `$`（`Can't use function '$' in math mode`） | **121** | **渲染器** |
| 花括号多一个 `}` | 1 | 模型 |
| 行尾孤立反斜杠 | 1 | 模型 |

根因：行内公式的正则 `\$([^\s$][\s\S]{0,200}?[^\s$])\$` 中间那段**允许含 `$`**，而首尾各要一个
字符 ⇒ **单字符公式 `$b$` / `$t$` / `$f$` 匹配不上**。正则在 `$b$` 处失败后向后扩张，一路吞到
下一个能收尾的 `$`，把中间的中文散文**和后一个公式**咬进同一个公式节点：

```
树宽 $b$ 为块数）；Semantic Search $O(\log n + k)$
→ <span class="math">$b$ 为块数）；Semantic Search $O(\log n + k)$</span>   ← KaTeX 报错
```

涉及 **63 篇笔记、121 处**，其中 82 处正是「单字母 + `$` + 空格」这个签名（`$t$` 这类在
ZIAN 的总结里极常见）。这一处是从 v0.23.10 那次「公式吞掉后文」的同一个坑里漏出来的：
上次只堵住了"跨块"，没堵住"同一段内向后扩张"。

修法：新常量 `INLINE_MATH_RE = /\$([^\s$](?:[^$\n]{0,198}?[^\s$])?)\$/g`（**正文不许含 `$`、
不许跨行、允许单字符**，native 与 text 两条路共用）；`isMathLike()` 认可单个 ASCII 字母；
金额不受影响（右定界符必须紧跟非空格字符，`成本 $5 元 … $` 匹配不上）。

另外新增 `mathLooksBroken()` 守卫：只查**结构性**错误（正文含 `$` / 花括号不配平 /
行尾孤立反斜杠 / `\begin` 与 `\end` 数量不一致），明显坏掉的 LaTeX **不做成 KaTeX 节点**，
退化成文本并记一条诊断 —— 做成节点只会在笔记里渲染出一行红色报错，不如显示源码。
剩下那 2 个模型写坏的公式走这条路。

**验证**：受影响的 63 篇 summary 用新代码重渲染 → 2370 个公式节点、解析失败 **0**（修前 123）。

### ② 「（1）（2）写在一段里」：**模型输出本身就是这样**，不是渲染问题

| 事实 | 证据 |
|---|---|
| 那篇 summary 里没有列表语法 | 全篇 0 行以 `-` / `1.` 开头；`（1）（2）（3）` 在**一整行 513 字符**里，`（1）~（5）` 在一行 1100 字符里，`（6）~（9）` 在另一行 952 字符里 |
| 笔记 1:1 照搬 | 一个 520 字符的 `<p>`、一个 1107 字符的 `<p>`；`（6）` 因为模型换了行，确实单独成一个 `<p>` |
| 对照：模型分行写时笔记就分段 | FadeMem 那篇 `（1）（2）（3）` 各占一行 → 笔记里是三个独立 `<p>`（偏移 15/296/473） |

渲染器按换行忠实分段，没有"把多行挤成一段"的行为。渲染器侧能做的只有"把行首 `（n）`
当列表项"，但那对"同一行里连写"无用；按 `（n）` 硬切会误伤正文里正常的编号引用
（如"式（3）与图（2）"），不做。所以改**提示词**：

- 单篇总结提示词（`ZIAN_AGENT_SUMMARY_SYS` + 镜像）新增【硬性要求】第 8 条「排版」：
  并列/枚举每一条独立成行、行首用 `- ` 或 `1. `，明确禁止一段里用「（1）…（2）…」连写；
  段落之间空一行；公式 `$` 成对不跨行、`$$` 单独占行、花括号配平、不留半个公式。
- 主题报告提示词（`ZIAN_AGENT_THEME_SYS` + 镜像）补同样两条 —— 主题视图复用同一份
  markdown 渲染器（`zian-ui.js` 第 1193 行），规则一致才有意义。

提示词只影响**以后**的总结；已有笔记要重跑总结才会变格式（这次只重写版面，不改文字）。

### 数据修复

`onceRefreshNotes` 重写全部笔记（纯本地重算，**0 次模型调用**），随后复核全库公式节点。

## 2026-10-04: Zotero 插件 v0.23.10 —— 笔记里"公式吞掉后文"：LaTeX 里的 `<` 把笔记结构打断了

用户报：**FadeMem**（`HFTKA75R`）那篇的笔记里，「融合候选由时间—语义聚类给出：」**后面的一切**
都被当成一条公式渲染（第 5–8 节、结构化统计、页脚全没了）。问是总结本身写坏了，还是渲染坏了。

### 查证（直读 `zotero.sqlite` / `zian-store.sqlite`，并用真实浏览器解析挖出根因）

| 事实 | 证据 |
|---|---|
| **不是模型写坏的** | 公式是 `$$\{m_i: sim(c_i,c_k)>\theta_{fusion}\ \wedge\ |\tau_i-\tau_k|<T_{window}\}$$`，`<T_{window}` 是合法 LaTeX，`$$` 也成对 |
| **不是 Zotero 渲染坏了** | `omni.ja → resource/note-editor/editor.js` 的 `math_display.parseDOM = pre.math`，`getContent = e.textContent`；它拿到的内容确实就是"公式 + 后文"，按规则渲染没毛病 |
| **是插件生成笔记 HTML 的转义缺了一环** | `zian.js:renderMath` 把 LaTeX 用 `unescapeHTML` 还原成原始字符后**直接拼进 HTML**：`'<pre class="math">$$' + latex + '$$</pre>'` |
| 缺口被浏览器放大成灾难 | 浏览器把 `<T_{window}\}$$</pre>` 当成一个标签（伪元素 `<t_{window}\}$$< pre="">`），**把闭合的 `</pre>` 一起吃掉了** ⇒ 那个 `pre.math` 永不闭合，整篇后文都成了它的 `textContent` ⇒ Zotero 把这一大段合成一条公式交给 KaTeX |
| 用当前代码可复现 | 同一份 summary 跑 `mdToHTML + renderMath`，产出与库里那条笔记**逐字符一致**；Chrome 解析后 `<pre class="math">` 一直吞到文档末尾 |
| 影响面（全库 1058 篇 ZIAN 笔记，逐篇浏览器解析） | 公式文本含「`<` + 字母」的 **77** 篇；实际被破坏 **64** 篇；其中**块级公式吞掉后文 41 篇**（`HFTKA75R` 在内）、行内公式吞掉本段剩余文字 38 篇 |

同一篇里还查出两个同源缺陷（都是"公式定界符的正则在整段 HTML 上跑"的后果）：

1. **行内 `$…$` 跨块匹配**：`[\s\S]{0,200}?` 能跨 `</p>`、跨块级公式占位符，于是
   `$t$ 表示为五元组</p>@@ZIANMATH0@@<p>其中 $c_i` 被当成一条公式（`$t$` 本身只有 1 个字符、
   达不到该正则"至少 2 字符"的下限，于是它一路向后吞）。后果：公式里是中文、
   **五元组公式整条丢失**、`@@ZIANMATH0@@` 字面量留在笔记里（全库 8 篇有这种占位符泄漏）。
2. **块级公式的段落切分正则**把前一段的 `</p>` 与后一段的 `<p>` 吃进捕获组再补一层标签，
   每出现一次块级公式就多吐一对 `</p></p>` / `<p><p>`（全库 167 篇带着这个错位段落）。

### 修法（`zian.js`）

- **写回 HTML 的 LaTeX 一律转义**（`escapeHTML`）。给 KaTeX 的仍是原文：Zotero 用
  `e.textContent` 取公式，实体在进 KaTeX 前就被 DOM 解码回 `<` / `>` / `&`。
  ⚠️ 同时更正了一处**旧误解**：代码注释里写着"KaTeX 拿到 `&gt;` 会静默失败"，
  那个依据只是 `note_probe.js` 的静态串检查、**从没在 Zotero 里实测**；
  当初为绕开它而做的"还原成原始字符"恰恰是这次事故的根因。
- **新增 `mapTextSegments()`**：把 HTML 按标签切成"文本段 / 标签"，公式定界符只在文本段内匹配
  ⇒ 跨块匹配从结构上不可能发生（漏写一个 `$` 只会留下一个普通字符，不再吃掉半篇笔记）。
- **新增 `splitBlockMathFromParagraphs()`** 取代那条会吃标签的正则：严格按 `<p>…</p>` 配对，
  只在段落里真的包住块级公式时才摘出来，不再多吐标签。
- 顺带修掉 `mathMode=text` 回退模式里的二次转义（`mathInline` 已转义过的产物又被
  `escapeMathHTML` 转义一遍 → 笔记里显示 `&lt;`）。

### 测试

- **新增 `note_math_test.js`（31 项）**：核心不变量是**"数学节点正文里一个 `<` 都不许有"**
  （只要没有 `<`，浏览器就不可能把公式字符当标签、不可能吃掉 `</pre>` / `</span>`）；
  另断言公式后文仍在正文、块级公式没丢、无占位符泄漏、无错位段落、标签配对、
  回退模式无二次转义、`buildNoteHTML` 端到端干净。
- `note_probe.js` 断言**反转**（原来是"公式内不许有实体"，现在是"公式正文不许有裸 `<`、
  且实体还原后能拿回原始 LaTeX"）。
- 全绿：note_math 31、note_md、note_probe、agent 175、ui 160、edit、decouple 111、store 84、
  extract、intake 117。（`theme_repro.js` 早就失效：它调用的 `themeExpectationForItem`
  在 HEAD 里已不存在 —— 与本次无关，未处理。）

### 实机验证与数据修复

- 真机 FadeMem summary 跑新旧代码对比：旧产出 1 处公式节点被污染，新产出 0 处；
  59 个公式节点正文无裸 `<`、0 处错位段落、0 处占位符泄漏，**丢失的五元组公式恢复**。
- 用 `onceRefreshNotes` 一次性开关重写全部笔记（纯本地重算，**0 次模型调用**）。

### 遗留（本次不做）

- **单字母行内公式**（`$t$`、`$x$`）仍不会变成 KaTeX 节点：`isMathLike()` 对 `t` / `x` 判为
  "不像公式"（这个判据是为了不误伤 `$5 元` 这类金额），所以它在笔记里显示成字面 `$t$`。
  这是既有的判据设计问题，改动它需要单独评估误伤面。

## 2026-10-02: Zotero 插件 v0.23.9 —— "AI 总结只读了摘要"其实是**笔记没跟着总结更新**

用户报：重做过 AI 总结的论文，笔记里的总结写着"原文称其为 human-centered memory management
框架，但**摘要**未给出内部模块、记忆表示、读写流程或算法伪代码"，看起来模型只读了摘要。

### 查证（直读 `zian-store.sqlite` 与 `zotero.sqlite`，不靠猜）

| 事实 | 证据 |
|---|---|
| 库里那篇的总结**确实是全文** | 8973 字符、`meta.source=downloaded`（PDF 全文），含子模背包、antimatroid、regret 界等摘要里没有的公式；模型自己写出"素材在表 1 与复杂度段落处被截断"（60000 字符上限） |
| **笔记里是另一份旧文本** | 2340 字符、含上述"摘要未给出…"原句，且"来源"行写着 `基于标题+摘要抽取 · deepseek-v4-flash` |
| 笔记什么时候写的 | 2026-09-28 10:22–11:14 之间（该窗口里"表格版面"已引入、`via` 还没包成"已从论文池导入（…）"，可唯一确定） |
| 影响面 | 被插件重做过全文总结的 **54 篇，笔记 54/54 全是旧的**；其中 29 篇正文带"摘要未给出"口吻 |

### 根因（两条独立缺陷）

1. **笔记只在"面板渲染"时才写**：`paint()` → `syncNote`。批量/重做总结后库里已是新内容，
   而笔记要等用户在 Zotero 里点开**那篇论文**才更新；用户看的多半是**笔记**本身
   （点笔记不触发面板渲染）⇒ 一直看到旧文本。
2. **来源标注只认 `full_text` 前缀**（`renderStats` 与 `buildNoteHTML` 各写一遍）：
   插件自己下载 PDF 那条路打的标签是 `downloaded`、缓存那条是 `full_text_cache`
   ⇒ 全文总结被标成"基于标题+摘要抽取"，进一步坐实误判。

### 修法

- **来源判据收敛**为 `ZIAN.isFullTextSource()`：认 `downloaded` / `full_text_cache` /
  `full_text`(`(cache)`)，`abstract_only(...)` 不算；面板与笔记共用（`fix(note)` 提交）。
- **总结落库后自动刷新该篇笔记**：`batchSummarize` 逐篇回调 `onItemDone(item, r)`（成功失败都回调、
  回调抛错不影响整批），`ZIANUI.runBatch` 在成功时调 `ZIAN.refreshNote(item)`
  —— 先失效面板渲染缓存，再 `findPaper → themeCardsFor → syncNote`（`feat(note)` 提交）。

### 测试

`edit_test` 增加四种全文标签 / 三种摘要标签用例与函数单测；`agent_test` 第 10 节锁住
"每篇都回调 / 成功失败都带结果 / 回调抛错不影响整批"；`ui_test` 新增 9b 节锁住接线。
8 个测试文件全绿（agent 175、ui 160、edit、decouple 111、store 84、extract、note_md、intake 117）。

### 遗留（本次不做）

- 库里 848 篇旧总结的 `meta.source` 是 `abstract_only(no-pdf)` —— 那批**真的**只有摘要
  （2026-09-27/28 已删的付费脚本留下的）。要换成全文需要重跑（走 cbc，0 次付费调用，
  848 篇约 11.8 小时），用户本轮决定先不做。
- 顺带记录：`abstract_only` 的 848 篇、以及"未标注来源"的 127 篇，笔记刷新后内容仍然只有摘要 ——
  这次只解决"笔记与库不一致"，不解决"库里那份本身只有摘要"。

## 2026-09-30: Zotero 插件 v0.23.8 —— 推送后"回执说成功、Zotero 里却看不到"（挂集合静默失败）

用户报：WorkBuddy 侧第一次真实推送，回执 `ok: true` / `created: 10`，主题文件夹也建了，
**但 Zotero 里什么都看不到**。

### 现场取证（直读 `zotero.sqlite`，不是猜）

| 事实 | 证据 |
|---|---|
| 10 个条目**确实建出来了** | `items` 表里 key 与回执一致的 10 行 `preprint`，`dateAdded` = 推送时刻 |
| 主题文件夹**确实建出来了** | `collections`：`ZIAN-Papers(85)` → `大模型架构(115)` → `DeepSeek(116)` |
| **条目一个都没归档** | `collectionItems` 表里这 10 个 item 的行数 = **0** |

### 根因（`F:\Zotero\app\omni.ja` 的 `xpcom/data/collection.js:399/413/422`）

```js
Collection.addItem(id) → addItems([id])           // async
addItems 第一句：Zotero.DB.requireTransaction();  // 不在事务里就失败
```

`addItems` 是 async → 没有事务时**以「被拒绝的 Promise」失败，不是同步抛错**。
原代码是 `col.addItem(id); await col.saveTx();`（照抄 `zian.js` 里的老写法，**没 await `addItem`**），
那个 rejection 被静默吞掉 ⇒ 回执与日志全都显示成功。
**同一个老写法在 `zian.js` 的 `mirrorPapersToZotero()` 里也有**，一并修掉。

### 修法（三条缺一不可）

1. 放进 `Zotero.DB.executeTransaction(async () => { await col.addItem(id); })`；
2. **await**；
3. 挂完**直读 DB 回读确认**（`collectionItems`），没进去就退回 item 侧 API
   （`item.addToCollection()` + `saveTx()`，自带事务），两条都失败才抛错 → 错误进回执 `reason`，
   **不再有静默成功**。

### 已经建出来的那 10 篇怎么补救

不用删也不用重推：装上 0.23.8 后点一次 **工具 → ZIAN：处理推送清单**（等价于 force 重跑）。
三级查重会把这 10 篇判为"已在库"，然后走 **"已在库也要补挂目标文件夹"** 那条路
（v0.23.7 就做了这个能力），把它们挂进 `ZIAN-Papers/大模型架构/DeepSeek`，
并且回执里的 `request_ts` 仍是原来的值（WorkBuddy 侧 `verify.py` 仍能配对）。

### 测试（这次的教训是"桩件必须照真实现"）

`intake_test` 107 → **117**。假集合原来把 `addItem` 写成同步成功，所以这个 bug 永远测不出来；
现在桩件与真机同款：**不在事务里调 `addItem` 会失败、且不记成员**。新增断言：
桩件保真（不在事务里必失败、失败不记成员、放进事务就记上）、正常路径条目真的进了
`collectionItems`、集合侧失败时 item 侧退路能挂上、**两条都失败时回执必须写出原因**。
`ARCHITECTURE.md` 新增 §0.5.12 记录事故与规矩：**写数据的 Zotero API 先查源码是否 async/要事务，
拿不准就"写完回读一次"兜底**。

## 2026-09-29: Zotero 插件 v0.23.7 —— 推送链路改投 Zotero（WorkBuddy 调研结果 → 自动落库）

用户：「之前的做法是在 workbuddy 中的 DRZIAN 文件夹工作区中进行文献调研，调研得到的结果
可以让其推送到对应的 zian 系统，现在由于 zian 系统废弃了，因此我想要将调研的结果直接推送到
对应的 zotero 中，使得推送后 agent 可以直接创建对应的文件夹（创建对应的主题）或者
直接在已有的文件夹下进行对应的文献写入」。

实施依据是那份已定夺的决策文档
`E:\DRZIAN\docs\zian-push-migration\DECISION_推送改投Zotero_2026-09-29.md`（D1~D4 + §4 协议 + §5 改动清单）。

### 插件侧（本次新增）

| 文件 | 改动 |
|---|---|
| `chrome/content/zian-intake.js` | **新增**。消费 `zian-intake.json`：三级查重 → 取元数据（论文池只读，缺则 arXiv 直查）→ 建 `preprint` 条目 → 按主题（`·` 分层）建集合链并挂条目 → 写自有库题录 → 登记主题行 → 写回执 `zian-intake-result.json` |
| `chrome/content/zian.js` | `startup()` 起 `startIntakeWatch()`；`shutdown()` 收摊；工具菜单加「ZIAN：处理推送清单（WorkBuddy 推送）」兜底入口 |
| `chrome/content/prefs.xhtml` | 数据区新增「推送清单路径」输入框（保存时回读校验） |
| `prefs.js` | 新增默认值 `extensions.zian.intakePath = D:\zotero_data\zian\zian-intake.json` |
| `bootstrap.js` | 载入 `zian-intake.js`；**这一个不 throw**（清单通道坏掉不该让插件起不来），但会在诊断里明确写出"没导出 ZIANIntake" |
| `build_xpi.py` | 期望包内条目数 13 → 14 |
| `intake_test.js` | **新增**离线测试 74 项 |

### 四条硬约束（决策文档 D1~D4，都写进了 `ARCHITECTURE.md` §0.5.11）

1. **论文池只读**：只用只读连接与 `runArxivOnce("search")`，**绝不**走 `importExternal()`。
2. **不产生 AI 内容**：清单不带 `summary`，intake 也不写 `analysis_md`（主题行只登记
   主题名 + 篇数 + `source=intake`）；八点总结与调研报告仍由用户按键触发。
3. **幂等**：三级查重（自有库 `arxiv_id` → 自有库归一化标题 → Zotero 条目 `extra` 里的
   `ZIAN:<id>` 标记）命中即 `skipped`；处理过的 `request_ts` 记进自有库 meta 并短路重复处理。
4. **「已在库」也补挂集合**：论文早就在库里、只是这次归到另一个主题 → 只补挂目标文件夹，
   不重复建条目（正是用户说的"直接在已有的文件夹下进行文献写入"）。

有意**不做**：**不下载 PDF**（`pdf_url` 只落库；PDF 由「AI 总结」时按既有链路下载并挂到条目下），
理由是推送要几十篇一次跑完，下载会引入 arXiv 限流与大量磁盘写入。

**`|` 多主题**与**回执可识别**（据 WorkBuddy 侧交付报告的 F3/F6 补）：主题 `A·B|C` 会
每一段都建集合链并挂条目（自有库 `theme` 保留原串）；回执明细每条都带 `arxiv_id` 与
**补齐之后**的 `title`，对方核验不会再显示 `-`。

**真机排查**：启动时往诊断写一行 `[intake] 通道状态：清单 …｜存在=是/否｜所在目录存在=是/否｜
上次处理的 request_ts=…` ——"推送了没反应"最常见的两个原因（路径写错、目录没建）一眼可见。

### 测试

`intake_test.js` 74 项：三级查重、幂等（含 force 重跑）、集合链、主题行只登记不写报告、
元数据补齐链路（清单 → 池 → arXiv → 都没有就判失败且**不建条目**）、回执配对与计数、
原子写（先写 .tmp 再 move、无残留）、轮询注册与 mtime 判定。
另有一条断言专门证明**假 store 与真 store 同语义**（未知字段必须抛）—— 这个仓库吃过两次
"桩件比真实现宽松导致假绿"的亏。`ui_test` 148 → 158（新增第 13 节：设置项 / bootstrap 载入 /
轮询接线 / 打包条目数）。

## 2026-09-29: Zotero 插件 v0.23.6 —— 选择框内的字又粗又大（menulist 少了 native="true"）

用户：「窗口选项字体是协调了，但设置中的字体还是没有协调，选择框内的字怎么是加粗大字体？」
根因：`menulist` 自己的皮肤表分两支，靠 `native` 属性切换，`":host(:not([native]))` 那一支
给 `#label-box` 强加 `font-weight: 600` 并带更大内边距 —— 我们没写 `native`，走的就是这支。
修法：5 个下拉都加 `native="true"`，并在文档级显式钉住 `font-size: 13px; font-weight: 400`
（宿主体 + `::part(label-box)` / `::part(label)`，`::part()` 优先级高于影子树内部规则）。

⚠️ 0.23.6 与 0.23.7 一起发布安装（0.23.6 单独构建过但没装机）。

## 2026-09-29: Zotero 插件 v0.23.5 —— 默认提示词改成"详细版"（并入老版要求，格式协议不动）+ 弹层字号

用户：「backend/prompts/paper_summary_prompt.txt 和 zian 系统的生成主题报告部分所使用的 prompt
会更详细一点，请你根据原来的提示词中的详细要求，修改一下目前我们的默认提示词（其中的格式要求可以保留），
尽可能做到细致而有用可靠」，以及「弹出的字体有点太大了，稍微调小点」。

### 提示词：并入老版详细要求，**八节标题与 EXTRACT 协议一个字没改**

| | 改前 | 改后 |
|---|---|---|
| 单篇总结（`ZIAN_AGENT_SUMMARY_SYS`） | 1010 字符：只列 8 个标题 + 6 条硬性要求 | **2243 字符**：每节一条写作指导（第 1~8 节） |
| 主题报告（`ZIAN_AGENT_THEME_SYS`） | 572 字符：五节各一句 | **1449 字符**：五节写细 + 新增可选第六节 |

具体并入的要求（都能在 `prompts/runtime-*.txt` 里直接读到）：

- **单篇 · 每节写什么**（来自后端长版的问题清单 + 老 skill 的写作指导）：
  第 1 节要讲清场景/核心问题/重要性/技术难点，别铺陈背景；第 2 节要具体到**机制**并举反例
  （「依赖强监督对齐信号」而不是「效果不够好」）；第 3 节要说清与已有方法的**本质区别**；
  第 4 节要动机 + 流程 + 组件协同 + 关键公式与符号含义；**第 5 节列出所有数据集**（规模/来源/用途/预处理）；
  第 6 节写主干模型架构（自建模型说明关键组件）；**第 7 节列出所有基线**及为公平比较做的适配改动；
  第 8 节要指标 + 有数据或原文支撑的关键发现 + 消融结论，并**必须写完整**（防截断判据）。
- **单篇 · 抽取规则更保守**：只抽原文明确出现的名字、同名只算一次、不推断/不补全/不翻译，
  并明写「理论类/综述类论文没有这些实体时 metadata 给空数组是**正确**的，不是失败」。
- **单篇 · 篇幅与反空话**：每节 200~400 字（第 4 节可到 800），总计约 1800~3200 字；
  「具有重要意义」「取得了良好效果」一律不要。
- **主题 · 逐节细化**：概览要**说明口径差异**（材料覆盖 18 篇 vs 全主题 83 篇）；
  分类要按方法思路（不是年份/数据集）、每类写核心思想/代表论文(arXiv id)/共性/分歧，
  只有 1 篇的类别也要写；演化脉络要「X 年偏重…Y 年转向…」且年份不足时**直说不足**；
  **第四节必须引用具体计数**并把模型/数据集/指标/对比方法分四段写，计数为 0 就写
  「材料中无记录」（不许用零散提及凑数）；第五节每条都要给「依据：arXiv:xxx 指出……」；
  **新增可选第六节「代表性论文速查」**（材料 ≥5 篇时写，少于 5 篇可省略）。
- **主题 · 写作要求**：具体可核对、数字给出处、专有名词保留英文、公式 LaTeX、
  不输出思考过程、长度一般 3000~8000 字符（材料少的可以更短，但不许凑字数）。

⚠️ **格式协议完全保留**：八个 `## N. 标题` 逐字（校验按字面匹配）、`<<<EXTRACT>>>` + 一行 JSON
（结构化统计靠它）、`<<<END>>>`、中文序号小节标题。镜像文件
`prompts/runtime-summary-prompt.txt` / `runtime-theme-prompt.txt` 已用
`.probe-omni/export_prompts.py` 重新导出，`agent_test` 第 10 节仍锁住"镜像 = 常量"。
主题报告第六节是**可选**的 —— `parseReport` 只做宽松校验，材料少的主题不会因缺这节判失败。

### 弹层字号

用户「弹出的字体有点太大」：弹层弹出时会被搬到顶层/弹出组，**不再从 body 继承**
（`body` 那条 `font: 13px` 到不了它），于是回落到浏览器默认 16px，比窗口文字大一圈。
现在显式写死：`menupopup { font: 12px/1.5 … }` + `menupopup > menuitem { font-size: 12px }`
（文档级规则优先级高于影子树里的 `:host` 规则，所以能压住），条目的内边距同步收到 `3px 10px`。

### 测试

`agent_test` 162 → **169**（每节都有写作指导、数据集/基线列全、第 8 节写完整、抽取规则保守、
主题要计数与「材料中无记录」、口径差异与长期趋势、第六节可选、写作要求还在）；
`ui_test` 145 → **146**（弹层字号必须显式 12px）。

## 2026-09-29: Zotero 插件 v0.23.4 —— 下拉弹出层透明、字与页面混在一起（skin 表不进插件窗口）

用户反馈：「弹出层还是有点问题，就是弹出的字和页面其他的字会混在一起」。这是**弹出层没有底色**
（透明壳），页面文字从下面透上来 —— 根因链条全部从本机 `omni.ja` 读出来，不是猜的：

| 层 | 事实 |
|---|---|
| UA 表 `xul.css` | `menupopup, panel, tooltip { position: fixed; -moz-top-layer: auto; z-index: 2147483647; }` —— 只给**定位与层级**，没有任何 background / border / padding |
| skin 表 `skin/classic/global/popup.css` | 外观全在 `menupopup::part(content)` 里（padding/color/background/border/box-shadow），底色取自 `--panel-*` 变量 |
| 谁加载 skin 表 | **Firefox 自己的 chrome 窗口在每个窗口里以文档级 link `chrome://global/skin/global.css`**。插件的 XUL 窗口没加载 → `::part(content)` 那套规则根本不存在 → 弹层只剩透明壳 |
| 收起状态也一样 | `menulist` 自己的皮肤表（由影子根里的 link 标签加载）走 `:host(:not([native]))` 分支，底色是 `var(--button-background-color)`；这套 token 定义在**文档级**共享表里 → `var()` 解析不出值 ⇒ 该声明在计算值阶段整条失效 ⇒ 同样透明 |

### 修法

- `menupopup`：宿主显式铺底（`background-color: Menu` + `color: MenuText` + 边框/圆角/内边距），
  **同时**把 `popup.css` 那套 `--panel-*` 变量与 `::part(content)` 补齐（双保险，哪条生效都不透明）；
  深色系统主题另给一套底色；候选项加 `:hover` / `[_moz-menuactive]` / `[selected]` 三种状态样式
  （原来连"选中了哪一项"都看不出来）。
- `menulist`：显式 `background-color: Field` + `color: FieldText`。
- 用到的系统色关键字（`Menu` / `MenuText` / `Field` / `FieldText` / `Highlight` / `HighlightText`）
  在本机 Gecko 140 的自带样式表里都在用（`popup.css` / `forms.css` / `findbar.css` 等），所以可用。

### 测试

`ui_test` 141 → 145：弹出层必须显式铺底（宿主 + `::part(content)` + `--panel-*` 三处都在）、
收起状态的下拉必须有 `Field`/`FieldText`、候选项必须有悬停/选中样式、必须有深色主题那套。

## 2026-09-29: Zotero 插件 v0.23.3 —— 选择项改回「下拉弹出」（XUL menulist），不是平铺列表

用户反馈：「我还是希望选择项应该是下拉弹出的，而不是全部展示自己选的」。v0.23.2 为了绕开
"下拉列表被灰色小字盖住"，把 5 个选择项改成了 `size>1` 的平铺列表 —— 功能是通了，但形态不是用户要的。

### 换成 XUL 原生 `menulist`

直接读本机 Zotero 10.0.3（Gecko 140.15.0）的 `omni.ja` 确认过三件事，才敢换：

| 查证 | 结论 |
|---|---|
| `chrome/toolkit/content/global/elements/menulist.js`（11.5 KB） | 完整实现：`value` / `selectedItem` / `itemCount` / `menupopup` / `open`，内部还会自己建 `dropmarker` |
| `chrome/toolkit/content/global/xul.css` 的 `menupopup, panel, tooltip` | `position: fixed; -moz-top-layer: auto; z-index: 2147483647` —— **顶层，结构上不可能被下方灰色小字盖住**（`html:select` 就是栽在这） |
| 同表里 `dropmarker { -moz-default-appearance: -moz-menulist-arrow-button }` | 下拉箭头不用自己画 |

5 个选择项（作用域根文件夹 / 主题路径 / 模型 / 推理强度 / 公式）全部换成 `<menulist><menupopup><menuitem…>`，
作用域那个 100+ 文件夹的列表改为运行时用 `createXULElement("menuitem")` 灌进 menupopup。

### 换的过程里发现两个 menulist 特有的坑（都加了断言）

1. **不能用 `menulist.value = ""` 去选「不指定」**：空串是 falsy，menulist 的
   `setInitialSelection()` 会把它当成"没指定"，于是**自动选中第 0 项**（= 默认模型 deepseek-v4.1-flash）
   —— 表现就是用户选「不指定」，它自己跳回默认模型。现在统一走 `setPickerVal()`：按 `value` 属性
   比对候选项后显式 `ml.selectedItem = item`。
2. **显示文字来自选中项的 `label` 属性**（`selectedItem` setter 会把 label/value/image 同步到 menulist 上），
   候选项写 textContent 是不显示的 —— 所以候选项一律 `label="…" value="…"`。

### 自检改成"结构证据"

原来那行记录的是控件像素尺寸（用来区分"被弹出层盖住"还是"没占位"）。现在换成更有用的一行：

```text
[prefs] 设置窗口已加载：控件自检…；下拉 scopeSelect=109项/值"85"，themePathMode=2项/值"relative"，
        cbcModelSelect=19项/值"deepseek-v4.1-flash"，cbcEffort=7项/值""，mathMode=2项/值"native"；
        「不指定」项 模型=有 强度=有
```

真出问题时，这一行能区分"控件没建起来 / 建起来了但选项是空的 / 值没被选中 / 缺「不指定」项"四种情况。

### 测试

`ui_test` 139 → 141：5 个选择项都必须是 `menulist` + `menupopup`、不得再出现 `<html:select>`、
模型候选仍是 17 个、必须存在 value 为空串的「不指定」项、必须走 `setPickerVal`/`selectedItem`
（不许用 `value` 赋值选空值）、自检行必须含下拉结构证据与「不指定」项检查。
`agent_test` 162 / `store_test` 84 / `decouple_test` 111 全通过。

## 2026-09-29: Zotero 插件 v0.23.2 —— 设置窗口三个可用性缺陷（灰字被切段 / 选不中 / 选了没用）

用户报了三件事：「设置里灰色小字解释部分莫名其妙地分成几段」「模型和推理强度好像我没法选择」
「单篇/主题提示词是不是填上去就生效；和 Zotero 上现在用的那份有没有差别」。
逐条查下去，是**四个独立的缺陷**，全部已修；三处都有实机凭据（不是推测）。

### 1) 灰色小字被切成好几段 —— HTML 标签落进了 XUL 命名空间

`prefs.xhtml` 的根是 XUL 的 `<window>`，**默认命名空间 = XUL**。里面 11 个 `<b>`、13 个 `<code>`
没写 `html:` 前缀 → 被解析成 XUL 元素；而 Zotero 实际安装的
`chrome/toolkit/content/global/xul.css` 第 18-22 行是：

```css
@namespace url("http://www.mozilla.org/keymaster/gatekeeper/there.is.only.xul");
* { -moz-user-focus: ignore; display: flex; box-sizing: border-box; }
```

`*` 带默认命名空间 = **只命中 XUL 命名空间**，于是每个裸内联标签都成了**块级 flex 容器**：
一句话被硬生生切成好几段，而且不再是粗体/等宽。修法：全部改成 `html:b` / `html:code`，
并在 `<html:style>` 里用 `@namespace html …` + `html|b` / `html|code` 显式补样式（不依赖 UA 表）。

### 2) 模型/推理强度"选不中" —— 下拉的列表被下方灰字盖住

用户确认的症状是"有列表，但显示的文字被下面的灰色小字给遮住了"：**弹出层在 XUL 窗口里不可靠**。
修法：设置里**所有选择项**（模型 17 项 + 其他/不指定、推理强度 7 档、作用域根文件夹、
主题路径、公式）一律改成 `size>1` 的**列表选择框** —— 它在文档流里真实占位、没有弹出层，
结构上不可能被盖住；点击即选中，`sel.value` / `options` / `change` 语义不变，其余代码一行没动。

另外把"控件到底占没占位"变成可远程核对的事实：设置窗口自检新增一行
`控件尺寸 cbcModelSelect=…x…，cbcEffort=…x…`（尺寸正常 = 弹出层问题；高度 0 = 布局问题）。

### 3) 选了「不指定」等于没选 —— pref 空串语义（真 bug，之前被测试桩掩盖）

「不指定（用 cbc 自己的默认）」是把 pref 写成**空串**，而 `ZIAN.pref()` 把空串一律当"没设"→
返回 fallback。于是 `cbcModelArgs` 读出来的是默认模型 `deepseek-v4.1-flash`：

```js
// 之前（真机：选「不指定」仍然发 --model deepseek-v4.1-flash）
const model = String(zian.pref("cbcModel", ZIAN_AGENT_DEFAULT_MODEL) || "").trim();
// 现在（prefRaw 只把 undefined/null 当"没设"，空串原样返回）
const model = String(this.prefForArgs(zian, "cbcModel", ZIAN_AGENT_DEFAULT_MODEL) || "").trim();
```

⚠️ 这个 bug 藏了很久，因为**测试桩比真实现宽松**：`agent_test` 里的
`pref: (k,d) => (prefs[k] === undefined ? d : prefs[k])` 把 `""` 原样返回，于是
"留空 = 不传 `--model`"这条断言一直是绿的，而真机不是。现在桩件与真实 `ZIAN.pref()` 同语义，
并新增 `prefRaw`；`agent_test` 第 15 节同时钉住"桩件与真实现一致"和"agent 走 prefRaw"。

### 4) 主题趋势提示词被单篇规则误判（顺带修）

设置窗口原来用**同一套**校验规则检查两份提示词（八个小节标题 + `<<<EXTRACT>>>`）。
可主题报告走的是 `parseReport` 的**宽松**校验（≥600 字符 / 有 markdown 小标题 / 不像被截断 /
开头没有思考过程），内置默认本身就是「一、主题概览 … 五、公开问题与可做方向」五节 ——
于是用户一按「填入内置默认」，主题提示词那行就永远标红说"缺 8 个小节标题、没有抽取段"（纯误报）。
现在 `refreshPromptHints` 拆成 `checkSummary`（硬校验）与 `checkTheme`（宽松校验）两套，
界面文案也把两种判定标准讲清楚。

### 顺带修的两处

- `init()` 里 `defModel = (Z && Z.ZIAN && …)` 中的 `Z` **在该作用域根本不存在**
  （ReferenceError 被 catch 吞掉）→ 永远用硬编码兜底，插件默认模型改了也同步不过来。改用 `this.zotero()`。
- `save()` 现在**逐条回读 pref 并与写入值比对**，结果写进诊断
  `[prefs] 已保存并回读：…`，状态行直接显示"已保存：模型 X，推理强度 Y，并行数 N"
  —— "改了没生效"从此可以远程取证（这个窗口没有 GUI 通道给我验）。

### 用户问"提示词填上就生效吗" —— 是，链路如下

`设置里填 → 保存（写 pref extensions.zian.summaryPrompt / themePrompt） → 每次调用现读
（ZIANAgent.systemPromptFor） → 作为 cbc 的 --system-prompt-file，末尾接素材 → 输出解析校验 → 落库`。
不需要重启 Zotero；「清空」= 空串 = 回落内置默认。**当前这台机器上两份都存的是空串**
（`prefs.js` 里没有这两个键）→ 生效的就是插件内置默认，与 `prompts/runtime-*.txt` 逐字一致；
`backend/prompts/paper_summary_prompt.txt`（服务端那份）与老 skill 的 `eight_point.md` /
`theme_report.md` 都**不是**运行中生效的那份（四者的逐条差别见
`zotero-plugin-zian/ARCHITECTURE.md` 的「三份历史提示词与现行内置默认的差别」）。

### 测试

`agent_test` 162（+6：pref 语义、prefRaw、agent 走 prefRaw、「不指定」不传 `--model`）、
`ui_test` 139（+8：无裸内联标签、样式兜底、5 个 select 都带 `size>=2`、回读取证、
`Z` 未定义回归、控件尺寸自检、主题提示词不再被单篇规则误报）、`store_test` 84、
`decouple_test` 111、`edit_test` / `note_md_test` / `extract_test` 全通过。

## 2026-09-29: Zotero 插件 v0.23.1 —— 修「点开设置看不到提示词和模型」（窗口布局）

用户反馈：「没看到你的提示词和模型设置在哪里啊，我点开 tools 后然后再点 ZIAN:设置的界面没看到啊」。

**排查**（先排除"没装上"）：
- 直接读**已安装 XPI 里**的 `chrome/content/prefs.xhtml`（24,641 字符）→ `summaryPrompt`、
  `themePrompt`、`batchParallel`、`cbcModelSelect`、`cbcEffort`、`btnProbeModel`、"AI 提示词"、
  "AI 模型与推理强度" **全都在**；
- 菜单项 `zian-tools-prefs` → `openPrefs()` → 打开的正是 `chrome://zian-papers/content/prefs.xhtml`。

**真因：窗口布局**。设置窗口是固定 `620×560`，而内容区是一个**不能滚动的 `html:div`**。
我这几轮往里面加了三大块（提示词 textarea ×2、并发、模型/强度），内容高度远超窗口高度 →
**新加的设置在可视区之外，而且滚不到**。

**修法**：
1. **内容区可滚动**：外层改成 flex 列（`height:100vh`），中间是 `#zian-prefs-scroll`
   （`flex:1; overflow-y:auto`），**保存/取消固定在底部** `#zian-prefs-actions`
   （不在滚动区里，永远点得到）。
2. **把 AI 三块提到最前面**（顺序现在是：作用域 → **AI 提示词 → AI 并发 → AI 模型与推理强度**
   → 数据 → 笔记），打开就能看到，不用滚。
3. 窗口默认尺寸放大到 `780×820`（仍是可缩放的）。
4. **打开时自检**：设置窗口加载后会往诊断写一行
   `[prefs] 设置窗口已加载：控件自检…；内容高 X，可视高 Y，需要滚动=是/否`。
   我拿不到截图，有这一行就能区分"没装上 / 控件缺失 / 装上了但被挤出可视区"三种情况；
   界面上也会把这行结论显示在状态行里。

### 测试
`ui_test` 126 → 131：内容区必须可滚动、保存按钮必须在滚动区之外且在底部、窗口默认高度 ≥780、
AI 三块必须排在「数据」之前、打开时必须写自检行。

## 2026-09-29: Zotero 插件 v0.23.0 —— 模型/推理强度做成下拉可选 + 「测试当前设置」按钮（已实机验证生效）

用户要求：「要不 effort 和 model 也在对应的设置中可以选择吧 / 你帮我测试一下」。

### 设置里改成"可选"
- **模型**：文本框 → **下拉**，候选来自 `cbc --help` 里 `--model` 的 "Currently supported"
  （实测本机 2.158.0 共 **17 个**：deepseek-v4.1-flash / deepseek-v4-pro / hy4-preview / hy3 /
  hy3-x / glm-5.3 / glm-5.3-flash / glm-5.3-flashx / glm-5.2 / glm-5.1 / glm-5v-turbo /
  minimax-m3-pay / minimax-m2.7 / kimi-k3-2 / kimi-k2.8-preview / kimi-k2.7 / kimi-k2.6），
  外加「其他（手动填写模型 ID）」与「不指定（用 cbc 自己的默认）」两项。
- **推理强度**：7 档下拉（不指定 / minimal / low / medium / high / xhigh / max）。
- 界面提示里带上实测数据（见下），避免"选哪个"只能靠猜。

### 新增「测试当前模型与强度（1 次调用）」按钮
点一下就用**当前设置**真跑一次最小调用（约 10~30 秒、**消耗 1 次额度**），把
**实际生效的模型 + thinking tokens + api 耗时**显示在设置窗口里，并写进诊断。
为什么需要：cbc 既不暴露"默认推理强度"，也不会主动告诉你它到底用了哪个模型 ——
只有 `--output-format json` 的返回里有 `providerData.model` 与
`rawUsage.completion_tokens_details.reasoning_tokens`。
（同一个动作也有一次性开关 `onceProbeModel`，便于我这种没有 GUI 通道的场景。）

### 实机验证（真机、走插件的完整链路，各 1 次调用）

```text
[模型自检] 设置=deepseek-v4.1-flash / 强度=（cbc 默认） → 实际模型=deepseek-v4.1-flash，
          thinking=0 tokens，api=2460ms，总耗时 9s，回答="2"
[模型自检] 设置=hy4-preview / 强度=max              → 实际模型=hy4-preview，
          thinking=510 tokens，api=12596ms，总耗时 18s，回答="2"
```

→ 设置**确实生效**（换模型、加强度两件事都反映到了真实请求上）：
`deepseek-v4.1-flash` 不思考、2.5 秒；`hy4-preview` + `max` 思考 510 tokens、12.6 秒（约 5 倍）。

验证完已把用户层设置清掉，回到插件默认（`deepseek-v4.1-flash` / 不指定强度）。

### 测试
`ui_test` 121 → 126：模型必须是下拉且**候选正好 17 个**、留空项存在、「其他（手动填写）」出口存在、
推理强度 7 档、以及「测试当前设置」按钮存在。
`agent_test` 156：模型/强度参数抽成**唯一来源** `cbcModelArgs()`（正式调用与探针共用一份，避免两处走样）。

## 2026-09-29: Zotero 插件 v0.22.2 —— 默认改用 deepseek-v4.1-flash，模型与推理强度可在设置里调

用户要求：「使用 deepseek-v4.1-flash，然后默认的推理强度是多少？你帮我测试一下吧」。

### 实测结论（8 次真实调用，约 2.5 分钟额度；全部用 `--output-format json` 取到元数据）

**① cbc 不指定 `--model` 时用的是 `hy4-preview-f`**（从返回 JSON 的 `providerData.model` 读到，
`requestModelName` = "Hy4 preview"）；`total_cost_usd` 是 0 —— 走的是你的额度，不是按美元计费。

**② 默认的"推理强度"CLI 不暴露，只能靠 `reasoning_tokens` 实测。**
同一道鸡兔同笼题（只回一个数字）：

| 配置 | reasoning_tokens（每次） | api 耗时 | 墙钟 |
|---|---|---|---|
| **不指定 effort（默认）** | **147 / 580 / 177** | 7.8~11.4 s | 12.3~16.8 s |
| `--effort minimal` | 233 / 184 | 9.0 / 9.9 s | 12.9 / 14.1 s |
| `--effort high` | 290 | 8.4 s | 12.4 s |
| `--effort max` | 558 | **24.1 s** | **29.3 s** |

→ **默认与 minimal 同档，但方差极大**（默认三次里有一次 580，逼近 max）；
只有 `max` 是稳定变慢的。所以"默认推理强度"这个数**没有官方值**，
想稳就显式选一档。

**③ `deepseek-v4.1-flash` 明显更快、思考更少**（同一道题）：

| 模型 | reasoning_tokens | api 耗时 | 墙钟 |
|---|---|---|---|
| hy4-preview-f（默认） | 147~580 | 8.4~11.4 s | 12~17 s |
| **deepseek-v4.1-flash** | **57**（`--effort max` 时 109） | **2.9 s** | **6.9~8.7 s** |

→ **约快 3 倍、思考少一个量级**，而且它**理会** `--effort`（max 让思考翻倍）。
另外每次调用的输入约 **6.4k tokens**（cbc 自己的基础提示词占大头，不是我们的素材），
这也是每次调用都要消耗的额度基线。

### 改动
- cbc 参数新增 `--model`（pref `cbcModel`，**默认 `deepseek-v4.1-flash`**）与
  `--effort`（pref `cbcEffort`，**默认留空 = 不传**，用 cbc 自己的默认）。
  留空模型时**不拼** `--model`，等于回到 cbc 默认。
- 设置窗口新增「AI 模型与推理强度」：模型输入框（带常用模型候选）+ 推理强度下拉
  （不指定 / minimal / low / medium / high / xhigh / max），并把上面这张实测表写进界面提示。
- 每次调用成功时诊断里也记下"模型 X，推理强度 Y"（排查"换模型没生效"）。

### 测试
`agent_test` 149 → 156：默认模型常量、参数按设置拼（默认带上 deepseek-v4.1-flash、
effort 留空则不传、模型留空则不传 `--model`）、成功日志里带模型与强度。

## 2026-09-29: Zotero 插件 v0.22.1 —— 设置里可改 AI 提示词与总结并行数

用户要求：「我希望能在 ZIAN：设置 中可以设置 AI 总结和趋势分析的提示词；同时也能设置
AI 总结的并行数量」。

### 设置窗口新增两块

**① AI 提示词（留空 = 用内置默认）**

| 控件 | 落到哪 |
|---|---|
| 「单篇总结提示词」输入框 | pref `extensions.zian.summaryPrompt` |
| 「主题趋势提示词」输入框 | pref `extensions.zian.themePrompt` |
| 「填入内置默认」按钮 | 把内置原文灌进输入框，用户在它基础上改（比从零写靠谱） |
| 「清空（回到内置默认）」按钮 | 置空 → 运行时就回落到代码里的内置常量 |

- 运行时的取值逻辑：`ZIANAgent.systemPromptFor(zian, "summary"|"theme")` ——
  **填了就用它，留空回落内置默认**，并返回来源（"自定义（设置里的 summaryPrompt）"/"内置默认"）。
  每次调用都会把来源与长度写进诊断，用户"改了没生效"时一眼能看出用的是哪份。
- **缺节检查**：自定义提示词少了八个小节标题、或没有 `<<<EXTRACT>>>` 抽取段时，
  设置窗口会**实时标红提示**（保存时也会在状态行再提示一次）；
  真跑起来如果不合格，错误信息里会直接说"你在设置里自定义了总结提示词，
  但校验要求八个小节标题逐字出现……请补齐或点清空"——不让用户对着"缺小节"猜。
  这是自定义提示词最容易踩的坑：校验是**逐字**要求那八个标题的。

**② AI 并发 → 「总结并行数」输入框**（pref `extensions.zian.batchParallel`，夹在 1~10，默认 4）

界面上写清了上限由什么决定：每个 cbc 都是独立 Node 进程、请求最终打到服务端，
**并发太高会一起排队/撞限流反而更慢**；超过篇数没有意义。建议先按 4 用。

### 顺带
- 两条内置提示词现在也挂在对象上（`ZIANAgent.SUMMARY_SYS` / `THEME_SYS`），
  设置窗口的「填入内置默认」用它们；`agent_test` 断言镜像文件与它们逐字一致。
- 设置窗口里新增的那段初始化/保存都包了 try/catch：**万一新控件出问题，也不能把整个设置窗口搞崩**
  （数据/笔记那些既有设置必须还能用）。

### 测试
`agent_test` 139 → 149：新增"系统提示词可自定义"一节（留空回落内置默认、填了优先用自定义、
来源带 pref 键名、**从临时提示词文件核对真正发出去的是自定义那份**、缺节时给可执行的错误）。
`ui_test` 114 → 121：新增设置窗口的源码级契约（两个提示词框 + 并行数框 + 1~10 夹取 +
「填入内置默认/清空」按钮 + 缺节提示）。

## 2026-09-28: Zotero 插件 v0.21.1 —— 修"会多挂一份 PDF"的根因 + 清理已有重复 + 记住这条教训

用户的两个问题：**「为什么又会额外产生一个 pdf？」** 和 **「帮我清理掉那些重复的附件和副本，
这你在运行后就应该这么做」**。

### 真因：`ensurePdfAndText` 从不检查"条目下是不是已经有 PDF"
它只信任上层"取不到文字才走到这里"，就直接下载。而取不到文字的原因可能正是
**这份 PDF 是扫描件/坏了**，甚至只是**取文字的接口当时是坏的**（v0.19.0 之前那个
`Fulltext.getItemContent`）→ 于是**每跑一次批量就给条目多挂一份 PDF**。
实测证据：那 3 篇各挂了 2 份，时间戳相差约 50 秒（15:16:55 一份、15:17:45 又一份），
对应我两次批量尝试。

修法：`ensurePdfAndText` 开头先 `pdfAttachmentOf(item)` —— **有 PDF 就只尝试抽文字、
绝不再下载**；抽不出就如实报「条目下已有 PDF（附件 #N）但抽不出文字（原因）……
请手动替换该 PDF，或删掉它再重跑」。

### 清理动作：`ZIAN.cleanupPdfDupes()`（可重复执行）
入口有两个：工具菜单「ZIAN：清理重复 PDF 与中转副本」，以及一次性开关
`extensions.zian.onceCleanupPdfDupes`。**只碰自己下载的那批**：文件名必须匹配
`<条目key>-<13位时间戳>-<序号>.pdf`；同一父条目下留**最早一份**，其余删除（走
Zotero 自己的 `eraseTx`）；中转副本在"该条目仍挂着 PDF"时删除；用户自己的 PDF 一律不动。

实机执行结果（诊断原文）：
```
[清理] 候选条目 1054 个，中转文件 6 个，开始扫描
[清理] 删掉重复 PDF 附件 #9338（2R5MW96Q-…-5.pdf）；条目 2R5MW96Q 保留 #9334
[清理] 删掉重复 PDF 附件 #9339（3TFVQTAA-…-6.pdf）；条目 3TFVQTAA 保留 #9335
[清理] 删掉重复 PDF 附件 #9337（USNQ8YXC-…-4.pdf）；条目 USNQ8YXC 保留 #9333
[清理] 结果：条目 1054 个、扫过 PDF 附件 16 个，重复组 3，删重复附件 3 个，删中转副本 6 个，耗时 0s
```
**关掉 Zotero 后直接读库的权威核对**：3 篇各剩 **1 个** PDF 附件（保留最早那份）、
被删的 3 个附件行不存在、storage 里对应的目录也随附件消失、`D:\zotero_data\zian\pdf\` 已空。

### 过程中的一个坑（值得记）：`Zotero.DB.queryAsync` 把整个任务静默挂住了
清理第一版用 SQL 扫 `itemAttachments` 表 → 真机上任务卡在那一步**永远不返回**，
日志只有"一次性任务：清理…"，连收尾的 flush 都没有。改成**只用 item API**
（`getByLibraryAndKey` / `getAttachments` / `eraseTx`）后 0 秒跑完。
现在这段还加了**60 秒超时保护**与分步日志 —— 任何一步卡住都会留下结论，不会再静默挂住。

### 顺带确认（用户问"是不是串行"）
同一个 3 篇批量（16:45）的诊断显示：三条 cbc 调用在 **2 秒内同时发出**，
`16:48:25 返回 186s / 16:49:26 返回 248s / 16:53:56 返回 519s`，总耗时 **520 秒 ≈ 最慢那一条**，
而不是三条之和（953 秒 ≈ 16 分钟）。**所以是并行的**，8 分钟来自 cbc 单次延迟波动
（同一个提示 12~519 秒都出现过），不是串行。

## 2026-09-28: Zotero 插件 v0.20.2 —— 修「cbc 秒退、输出为空」+ 零额度通道自检

用户第二次实测的失败样例：「共 3 篇，成功 0，失败 3，耗时 0.0 分钟」，
每篇都是「cbc 退出码 0，输出为空」。诊断文件显示：素材已经正常（提示 30820 / 23258 / 61022 字符，
说明 PDF 全文抽取这一环已经修好），但 cmd.exe 在 **36 毫秒**内就退出了。

### 真因：又是"接口契约没核对"——`Internal.subprocess` 只回 stdout
`zian.runProcess` 原来用 `Zotero.Utilities.Internal.subprocess()`，而它
（`omni.ja` 的 `xpcom/utilities_internal.js`）实现是：

```js
let result = "";
while (str = await proc.stdout.readString()) { result += str; }
return result;            // ← 只有 stdout 一个字符串
```

它**不返回退出码、也不给 stderr**。而我在 `runProcess` 里把 `code` **写死成 0**
（`then((out) => ({ code: 0, out: ... }))`）—— 所以那句"退出码 0"是假的；
cbc.cmd 真正写在 stderr 上的报错被整段丢弃，只剩"输出为空"这种没法排查的信息。

### 改法
1. `runProcess` 直接用 Gecko 的 `Subprocess.sys.mjs`：显式开 `stdout`/`stderr` 两个管道、
   `stdin: "ignore"`，**并发读完两个管道**（只读一个会因缓冲区写满而死锁），
   并读回**真实 exitCode**。老接口只保留为兜底，且兜底时必须**如实说明**
   「拿不到 stderr 与退出码」，不再假装成功。
2. 失败时把**全部线索**写进诊断：真实退出码 + stderr（前 400 字符）+ 脱敏后的命令行。
3. cbc 参数里 `--tools ""` 改成 `--tools=`：语义等价，但**不留空 argv 元素**
   （Gecko 拼 Windows 命令行时对空参数的处理没保证 —— 秒退那事它也有嫌疑）。实测可解析。
4. **新增零额度通道自检** `ZIAN.testCbcChannel()`，三步全都不调用模型：
   | 步骤 | 检查什么 |
   |---|---|
   | ① `cbc --version` | 能不能启动、能不能收到 stdout、退出码是不是真的 |
   | ② 故意给一个不存在的参数 | 失败路径**看不看得见**（应当非零退出且 stderr 有话说） |
   | ③ `cbc --help`（12.8 KB） | 大输出会不会被截断（和一次真实总结的量级相当） |
   入口有两个：偏好 `extensions.zian.onceTestCbc=true`（启动时跑一次，跑完自复位），
   以及工具菜单「ZIAN：状态概况」对话框里的那段。真机实测结果：
   ```
   [cbc 自检 1/2] 退出码=0，stdout="2.158.0"，stderr=(空)
   [cbc 自检 2/2] 故意用错参数 → 退出码=1，stderr="error: unknown option '--this-flag-does-not-exist'"
   [cbc 自检 3/3] --help 输出 12816 字符（退出码 0）
   [cbc 自检] 结论：通道正常（能启动、能收 stdout、失败也看得见），耗时 5s
   ```

### 测试
`decouple_test.js` 86 → 99 项：新增"子进程契约"一节 —— 成功路径三样都要有、
`stdout` 为空时**仍要拿到 stderr**、非零退出码如实返回、兜底路径不假装成功、
自检三步的判定（含"失败信息收不到"要判为通道异常）。

**已经失败的那 3 篇不用重新下载**：PDF 已挂在条目下，重跑走"已有 PDF → 抽全文"这条路。

## 2026-09-28: Zotero 插件 v0.19.0 —— 修「抽不出 PDF 文字」的真因 + 中间产物全部搬到 D 盘

### 真因：调了一个**不存在的 Zotero API**（用户实测踩到 3 篇）
用户跑批量后贴出的失败样例是「PDF 已挂在条目下，但抽不出文字（可能是扫描件）」。
排查结论：**不是扫描件**，是我调错了接口。

- 原代码调 `Zotero.Fulltext.getItemContent(att.id)` 取索引全文 —— 而
  **Zotero 10 根本没有这个方法**（`Zotero.Fulltext` 的公开 API 只有
  `indexItems` / `canSearchContent` / `findTextInItems` / `getPages` / `setItemContent` 等；
  见 `omni.ja` 的 `xpcom/fulltext.js`）。于是每次都抛 `TypeError`，
  被 `try/catch` 吞掉 → 所有"下载成功"的论文被统一误报成"可能是扫描件"。
- 更糟的是**测试用桩实现了这个不存在的方法**，所以离线全绿、真机全挂。

修法与防复发：
1. 改用 Zotero **自己索引时用的那条路**：`Zotero.PDFWorker.getFullText(itemID, null)`
   → `{text, extractedPages, totalPages}`（`xpcom/pdfWorker/manager.js` 的 `pdf.getFulltext`，
   本地解析、不联网）。
2. 失败不再一律说"扫描件"：把**真正的原因**（接口不可用 / PDF 无文字层，附抽到几页 / 异常原文）
   写进失败原因与诊断。
3. 启动时加 **API 自检**一行，直接进诊断文件：
   ```
   [agent] Zotero API 自检：PDFWorker.getFullText=有，Attachments.downloadFile=有，
   Attachments.importFromFile=有，Items.get=有，Fulltext.indexItems=有，
   Fulltext.getItemContent=**没有**(预期'没有')
   ```
   这一行就是"我依赖的接口到底在不在"的当场凭据（`zian-verify-live.py` 会核对它）。
4. 测试改成**只桩真实存在的 API**，并加源码级断言：
   代码里不得**调用** `Fulltext.getItemContent(`（注释里解释历史坑不算），必须走 `PDFWorker.getFullText`。

**已经失败的那几篇不用重跑下载**：PDF 已经挂在条目下了，重跑会走"条目下已有 PDF"这条路，
这次能正常抽出全文。

### 中间产物全部搬到 D 盘（用户要求）
> 「下载副本或者任何的中间产物不要存到C盘，存在D盘的一个区域即可」

新增 `ZIAN.dataPath(name)`：统一落在 `<Zotero 数据目录>/zian/`（本机 = `D:\zotero_data\zian`），
与插件自有库同处一地。改用它的是：

| 内容 | 之前 | 现在 |
|---|---|---|
| 下载的 PDF 副本 | `<profile>\zian-pdf\`（C 盘） | `D:\zotero_data\zian\pdf\` |
| 提示词临时文件 | `<profile>\zian-agent-tmp\`（C 盘） | `D:\zotero_data\zian\tmp\` |
| 诊断文件 `zian-diag.json` | profile（C 盘） | `D:\zotero_data\zian\` |
| arXiv 检索桥接 json | profile（C 盘） | `D:\zotero_data\zian\`（`zian-arxiv.py` 同步改） |

拿不到数据目录时**退回 profile**（宁可临时写 C 盘也不让功能失效），并如实记一行日志。

已经存在的 C 盘残留也清理了（每一步都先比对 sha256）：`zian-pdf`（26 MB / 6 个文件）、
桥接 json、诊断文件**搬到 D 盘**；`zian-import-ledger-*.json`、`zian-once-report.json`、
`zian-outbox*`、`zian-static-mode*`（grep 确认 **0 处代码引用**的旧功能残留）**删除**。
结果是 C 盘 profile 里现在**一个 `zian*` 文件都没有**（核对脚本会一直盯这条）。

### 测试
`agent_test.js` 124 → 136 项：新增"依赖的 API 只能调用核对过真实存在的那些"（源码级 +
缺 API 时的错误文案 + 正常路径返回全文与页数）、"中间产物一律落在数据目录"；
`zian-verify-live.py` 21 → **27** 项（新增 API 自检、C 盘无残留、诊断文件与 PDF 目录位置）。

## 2026-09-28: Zotero 插件 v0.18.0 —— 素材必须来自 PDF 全文（缺就下载并挂到条目下）+ 提示词可读 + skill 退役

### 素材链改了：PDF 全文优先，**不再退回摘要**（用户要求）
用户原话：「素材不应该流转到摘要，如果找不到对应 pdf，应该先根据对应的 pdf 链接下载 pdf，
然后将下载好的 pdf 挂在 zotero 相应位置（使得对应论文下应该有对应的 pdf），再取对应的
Pdf 全文再总结，下载好的 pdf 不必再删」。

现在的顺序（`zian-agent.js` 的 `paperMaterial` / `ensurePdfAndText`）：

| 顺序 | 做什么 | `meta.source` |
|---|---|---|
| ① | 条目下**已有 PDF** → 直接取 Zotero 抽的全文；**没索引过就先索引一次**（`Zotero.Fulltext.indexItems`） | `full_text` |
| ② | 没有 PDF → 用 `pdf_url`（没有就用 arXiv id 拼 `https://arxiv.org/pdf/<id>`）**下载 PDF**，`Zotero.Attachments.importFromFile` **挂到该条目下**（进 Zotero storage，永久保留），再索引取全文 | `downloaded` |
| ③ | 下载失败 → 退回后端本地全文缓存（仍是全文，只是这次没挂上 PDF） | `full_text_cache` |
| ④ | 都没有 → **判失败**，并写明"不会退回用摘要" | — |

配套细节：
- **限流**：下载**串行 + 最小间隔 3 秒**（arXiv 的限流是全局的，4 个 worker 同时下会被一起挡）。
- **不重复下载**：条目下已有 PDF 就绝不下载第二份。
- **临时副本**：下载到 `<数据目录>\zian\zian-pdf\`，挂载成功后**先核对附件文件确实在别处**再删；
  抽不出文字（扫描件）或挂载失败时**保留**，并把路径写进诊断 —— 用户要求"下载好的 pdf 不必再删"。
- 覆盖率实测（自有库 1054 篇）：`pdf_url` 有 1041 篇（98.8%），`arxiv_id` 全都有。
  两者都缺的（`agent-*` 那 13 篇）会**明确失败**而不是偷偷用摘要。

### 提示词：现在可以直接打开读了
- 新增两份**逐字镜像**：`prompts/runtime-summary-prompt.txt`（单篇八点总结）、
  `prompts/runtime-theme-prompt.txt`（主题调研报告）。它们就是运行时那两条系统提示词
  （模板插值已展开成八个真实标题），`agent_test.js` 第 10 节锁住"镜像 = 运行时常量"。
- 想看**某一次实际发出去的内容**（含该篇论文的全文素材）：把偏好
  `extensions.zian.keepPrompt` 设为 `true`，提示词临时文件就不再删除，
  路径写在 `zian-diag.json` 的「提示词文件已保留」那一行。默认关（文件里有整篇论文正文）。

### 两个 skill 退役（用户指示「两个 skill 都退役」）
`zian-paper-summary` 与 `zian-theme-trends` 已从 `C:\Users\hp\.workbuddy\skills\` 和
`D:\Personal_Skills\skills_dir\` **挪到 `D:\Personal_Skills\_retired\`**（前后逐文件 sha256
一致，`_retired\README.md` 写清了为什么、以及想复活该怎么做）。

原因是实测的：它们 SKILL.md 里引用的脚本**全部已不存在**（`zian-apply.py` 解耦时删，
`zian-summarize.py` / `zian-theme-analysis.py` / `zian-theme-stats.py` 本次会话删，
outbox 投递机制早已废弃），且写入目标已从论文池 `arxiv.db` 换成插件自有库
`zian-store.sqlite` —— 照文档做必然失败。功能上已被插件按钮覆盖（同样不产生付费调用）。
`AGENTS.md` 的相关资产一节已按现状重写，成本铁律与"不得擅自换执行通道"两条规则**原样保留**。

### 测试
`agent_test.js` 88 → 124 项：素材链六种情况（已有 PDF / 未索引 / arXiv 拼链接 /
下载失败有缓存 / 扫描件 / 串行限流）、"有摘要没 PDF 时**绝不**用摘要"、
提示词镜像一致性、keepPrompt 开关。

## 2026-09-28: Zotero 插件 v0.17.0 —— 主题趋势改成页签切换 + 删掉 5 个付费脚本

### 主题趋势：六块内容改成顶部页签（照原 ZIAN 前端的做法）
用户反馈：「年份趋势、实验模型等这些部分不是下拉排列展示的，而是可以在这个展示页面上方
有个按键，点一下就能展示对应的部分，类似于之前我们的 zian 系统中前端页面展示的那样」。

原 ZIAN 前端的实现就在仓库里（`backend/static/theme_detail.html`）：顶部一排
`<button onclick="switchTab('x')">`，选中项加粗 + 底部 2px 蓝边，下面每个
`<div class="tab-content">` 用 `hidden` 切换。插件里照同一套做法：

- 面板结构变成：概览行（常显，给上下文）→ **页签条**（年份趋势 / 实验模型 / 对比方法 /
  评估指标 / 数据集 / 调研报告）→ 内容区（只显示当前那一块）。
- 六块内容在渲染时**一次全部建好**，切页签只改 `hidden` 与按钮高亮 ——
  **不重新读库、不重画图表**，所以点一下是瞬时的（`ui_test` 里有一条断言专门锁这个：
  切页签前后 `store.papersByTheme` 的调用次数必须不变）。
- 记住上次看的页签，换主题时不跳回第一页；没有数据的页签写「暂无数据」而不是空白。

### 删除 5 个付费 API 脚本（用户："如果没有用就删掉"）
`zian-summarize.py`、`zian-theme-analysis.py`、`zian-theme-stats.py`、
`zian-extract-backfill.py`、`zian-fill-missing.py` —— 全部删除。
它们都直接调后端 `backend/runtime_settings.json` 里的 DeepSeek API（**付费**），
而插件一条都不再调用：八点总结与结构化抽取走 `zian-agent.js#summarizePaper`（用户的 cbc），
主题报告走 `generateThemeReport`，主题统计走 `themeStats`（纯本地聚合，0 次模型调用）。

- `zian-audit.py` 的 Phase 3/4/5 已经按新的实现位置重写（指向 `zian-agent.js` /
  `zian-ui.js` 里的真符号），所以审计仍然是全绿：**80/80**。
- `ARCHITECTURE.md` 的"内容生产端"那张表改成"原脚本 → 现在谁做"，历史参数教训（`max_tokens`
  陷阱等）保留为"为什么现在这么写"的依据。

### ⚠️ 一并发现的问题（没有擅自改，等你拍板）
两个 skill（`zian-paper-summary` / `zian-theme-trends`）里都写着落库要走
`zian-apply.py`，而那个脚本**早已不在仓库里**（删掉这 5 个之前就没了）。
也就是说 skill 现在"能生成内容、但写入通道是断的"。落库目标也已经从论文池
`arxiv.db` 换成插件自有库 `zian-store.sqlite`，所以要写哪个库、走哪个脚本，
需要你定。已记进 `AGENTS.md`。

### 测试
`ui_test.js` 97 → 114 项：新增页签那一节（页签数量与文字、默认页、互斥显示、
高亮样式、切页签不重新读库、内容没串块、换主题记住页签、非法页签名回退）。

## 2026-09-28: Zotero 插件 v0.16.0 —— 主题趋势改成「当前主题」+ 挪到论文列表下方

按使用反馈改的，反馈原话是：「主题趋势以及数据集统计应该是在当前的主题下，而不是展示所有啊，
参考 graph view 这个插件的做法。然后展示也是在最下面而不是最上面……我感觉你也没有那个插件那样丝滑」。

### 面板位置与手感：照 Graph View（zoterostyle）的做法
不是猜的 —— 从你本机装的 `zoterostyle@polygon.org.xpi` 里读出了它的 `createContainer()`：

| Graph View 怎么做 | 我们怎么做 |
|---|---|
| 面板挂在**论文列表下方**（`#item-tree-main` 里 `append`） | 挂在 `#zotero-items-pane-container` 的**末尾**（位置一样在列表下面；比挂在会被虚拟表格重建的 `#item-tree-main` 更稳）。论文列表是 `flex="1"`，自动让出高度 |
| 顶部一条可拖拽 resizer，`cursor: ns-resize` | 同样一条（视觉 1px、热区 6px），拖动改高度 |
| 拖动时先隐藏内容，避免每帧重排（`frame.style.display = "none"`） | 拖动时 `visibility: hidden`，松手恢复 |
| 高度、开关存 pref | 高度存 `extensions.zian.panelHeight`，下次打开还是你拖出来的高度 |

### 内容：只看当前主题，而且改成了图表
- **作用域与「AI 总结」完全一致**：当前打开的文件夹（叶子就是它，`A/B/C → A·B·C`；
  中间层文件夹取子树里的叶子主题）；没选文件夹就用当前选中条目所属主题；
  停在 ZIAN-Papers 根上才会给一个**下拉选择器**（仍然一次只看一个主题）。
  旧实现的"左侧列全部 26 个主题"已删除 —— 它每次渲染都要读全表，这正是"不丝滑"的主因。
- 面板里现在是：概览行（论文数/精读数/抽取数/年份跨度）→ **年份趋势柱状图** →
  **四组横向条形统计**（实验模型 / 对比方法 / 评估指标 / 数据集，取前 12 项，
  写明"另有 N 个未列出"）→ 调研报告。数据全部来自本地聚合，**0 次模型调用**。
- 动画用纯 CSS（柱子从 0 长到目标高度、条宽从 0 拉到百分比，`transition` + 下一帧设值），
  不引任何库、不逐帧跑 JS。
- 「复制报告 / 导出 Markdown」改为导出**面板上真实看到的那份**：概览 + 年份趋势表 +
  四组统计表 + 调研报告正文（旧版只导两段文本）。

### 测试
`ui_test.js` 71 → 97 项，新增：作用域五分支（叶子/中间层/根/条目/作用域外）、
图表真的画出来（MATH 2 篇 / Qwen2.5-32B / Pass@1 / 年份 2023-2024）、
CSS 动画属性存在且延迟一帧后真的设了值、拖拽（含上下限夹取、pref 持久化、
document 上不留悬挂监听）、以及"不再有左侧主题清单"。

**一处需要说明的取舍**：Graph View 的丝滑来自 pixi.js（WebGL）画力导向图；
我们这里是统计图表与报告，不是节点图，所以只对齐了它的**集成方式**（挂载位置、
拖拽、持久化、拖动不卡）与 CSS 动画。如果你要的是"论文按数据集/模型连成网络图"那种
可视化，那是另一件事，我没有擅自扩进去。

## 2026-09-28: Zotero 插件 v0.15.1 —— 横栏按钮其实从来没装上（两个真 bug）

前面几版一直在"修界面"，但**按钮从来没出现在 Zotero 里**：`bootstrap.js` 里那颗
`ZIANUI.install(...)` 一直在抛异常，而异常被吞掉、只写进一份**随后会被覆盖**的记录里。
这一版把它修好，并且补上了"证明自己在跑哪份代码"的手段。

### bug 1（致命）：bootstrap 把 `ZIANUI` 当成了自己的全局变量

`zian-ui.js` 里的 `var ZIANUI = {...}` 落在 `loadSubScript` 的目标对象 `ctx` 上，
而 `bootstrap.js` 自己的作用域里根本没有这个名字。于是：

- `ZIANUI.install(Zotero.ZIAN, win)` → **`ReferenceError: ZIANUI is not defined`**；
- 异常被外层的 `try/catch` 吞掉，只 `lines.push("FTL inject failed: …")`；
- 而那份 `lines` 是用 `zianWriteDiag` 写的，路径与 `zian.js` 的 `flushDiag()` 是**同一个文件**，
  `flushDiag` 只写自己内存里的 `_diag` —— 所以**随后任意一次 flush（打开库、渲染面板、看门狗）
  都会把 bootstrap 的报错整段抹掉**。诊断文件看起来"什么都没发生"。

更隐蔽的是 `typeof ZIANUI !== "undefined"` 这种写法：对**未声明**的标识符 `typeof` 不抛错、
永远返回 `"undefined"`，于是 `onMainWindowLoad` / `shutdown` 里的安装与卸载被**静默跳过**。

修法：
- 新增 `ZIAN_CTX` / `ZIAN_UI` 两个模块级变量，`startup` 里 `ZIAN_UI = ctx.ZIANUI`，
  此后所有回调一律走 `ZIAN_UI`（`install` / `uninstall` 共 4 处）；禁用裸引用与 `typeof` 跳过写法。
- 新增 `zianLog(lines)`：把 bootstrap 的启动记录**并进插件的 `_diag`** 再落盘，
  两边共用一条时间线，谁也不会覆盖谁；安装失败还会额外写进插件诊断。
- `ZIANUI.install` **第一行就记日志**：这样"压根没被调用"与"调用后失败"在诊断里能分辨。
- `ui_test.js` 新增第 7 节，用源码级断言把上面这些钉死（裸引用、`typeof` 跳过、
  必须经 `ctx` 取、必须走 `zianLog`、失败必须留痕）。

### bug 2：Gecko 的编译脚本缓存（startupCache）在喂旧脚本

排查过程中的硬证据：诊断文件里出现了一句
`registerInfoRows：注册 3 行` —— 而这句话**磁盘上任何文件里都没有**
（新版源码里 `registerInfoRows` 只剩一句注释，三个 XPI（当前/上一个/0.4.1 备份）里搜不到该字符串）。
干净重启后仍然复现，所以不是"安装撞车映射到旧字节"（那个结论我写错过，已改）。

真正的机制：Gecko 在**本地 profile** 里维护编译脚本缓存
`%LOCALAPPDATA%\Zotero\Zotero\Profiles\<profile>\startupCache\startupCache.8.little`，
它按 URL 缓存已编译的脚本；XPI 换新以后它仍可能继续拿旧的喂给 `loadSubScript`。
它不清掉，就表现为"文件是新的、跑的是旧的"，而且**只比版本号完全看不出来**
（`startup version=` 来自 extensions.json，安装器改过它就会变）。

修法：
- 安装脚本在 Zotero 关闭时顺带清掉 `startupCache`（它是缓存，下次启动自动重建）。
- 新增**构建指纹**：`BUILD_TAG`（每次发版必须改）+ `codeFingerprint()`，
  把 `typeof ZIANUI`、`STALE_PREFS` 条数、以及**通过自己的 rootURI 读回来的**
  zian.js / zian-ui.js 的 UTF-8 字节数与滚动哈希写进诊断文件。
  与 XPI 里的真实内容对比即可判定"执行的到底是不是这份字节"。
  （第一次实现用 `Zotero.File.getContents` 直接失败：XPI 的 `jar:`
  路径里带 `@`，必须走 `Zotero.File.getResourceAsync`。）
- 新增 `zian-verify-live.py`：21 项独立核对（装的是什么 / 跑的是什么 / 界面装上没有 /
  残留偏好键清掉没有），不依赖 Zotero 是否开着，也不信插件自己说的话。

### 实机核对结果（v0.15.1，Zotero 17:46 启动）

```
代码指纹 tag=2026-09-28-fp2 ui=object(THEME_LIMIT=400) STALE_PREFS=12
代码指纹文件 chrome/content/zian.js → 字符=139058 utf8=174162 hash=2113410316
代码指纹文件 chrome/content/zian-ui.js → 字符=26577 utf8=32344 hash=2716787498
ZIANUI.install 进入（win=chrome://zotero/content/zoteroPane.xhtml）
ZIANUI.install：横栏 #zotero-items-toolbar 找到（子元素 13 个），spacer=有，已存在按钮=否
ZIANUI：已创建 AI 总结按钮（下拉 4 项）／已创建主题趋势按钮／已创建进度条（默认隐藏）
ZIANUI 界面自检：横栏子元素 18 个；zian-tb-summary=40x28@zotero-items-toolbar；
                 zian-tb-theme=28x28@zotero-items-toolbar；进度条与主题视图 hidden
[bootstrap] zian.js loaded; typeof ctx.ZIAN=object / 横栏按钮安装完成（主窗口 1 个）
```

`zian-verify-live.py` → **21/21 通过**（其中两条是"执行的就是 XPI 里的字节"的逐文件比对）。

## 2026-09-28: Zotero 插件 v0.14.0 —— 残留偏好键由插件自己清 + 安装脚本加锁

起因是一次**真实的部署事故**，三个问题一次修掉。这版没有新增功能，全是"让它可靠"。

### 事故：装上了 0.13.0，跑的却是 0.12.0 的代码
我先后挂了**两个**安装看门狗（都是"等 Zotero 退出 → 构建 → 替换 XPI → 拉起"），
它们同时醒来、同时构建、同时替换、同时拉起，互相抢 `prefs.js` 和状态文件：
一个报 `prefs.js 被另一个进程占用`，另一个报状态文件写不进去，**两个都以 exit 1 收场**。
磁盘上是新 XPI、`extensions.json` 也写着 0.13.0，但那个 Zotero 加载到的仍是旧代码。

⚠️ **当时我把这件事当成了旧代码的原因 —— 那是错的**（真正原因是上面 v0.15.1 里的
startupCache 脚本缓存：清掉缓存、重装之后，同样的"干净单进程重启"仍然复现过一次）。
不过"两个安装器同时进场"本身确实是必须杜绝的，竞态也确实真发生了
（`onceCreateFolders` 被其中一个脚本改成 false、另一个脚本又用自己早先读到的副本覆盖回去，
12 个死键一个都没删掉，就是这个丢失更新造成的）。所以这条仍然保留：

- `install-when-zotero-closes.ps1` 加了**锁文件**（`zian-install.lock`，内容是持有者 PID）：
  第二个实例直接 `exit 8` 拒绝启动，并提示锁的路径；持有者进程已消失的**陈旧锁会被自动接管**，
  所以上次崩溃不会把后续安装卡死。所有退出分支都会释放锁。

### 修掉：残留偏好键改由插件自己清
- 以前是让安装脚本改 `prefs.js`（`-CleanStalePrefs`）。这条路有两个硬伤：
  必须等 Zotero 完全退出；而 Zotero 刷写 `prefs.js` 时会按它内存里的状态整份写回，
  于是那次撞车之后，12 个死键**一个都没被删掉**（`allThemes` / `importTagThemes` /
  `selftest` 当时还在配置编辑器里）。
- 现在改成插件启动时自己调 `Zotero.Prefs.clear()`（`ZIAN.STALE_PREFS` + `ZIAN.clearStalePrefs`）：
  不用关 Zotero，清的是偏好服务里真正生效的那份。
  只清"用户确实设过值"的键，任何一环失败只记日志、绝不挡住启动。
- 该开关与 `prefs.js` 那段清理逻辑**一并删掉**（没用的部分不留）。
- 实测（v0.15.1）：`allThemes` / `importTagThemes` / `pilotTheme` / `selftest` 等
  已从 `prefs.js` 里消失。

### 修掉：一次性开关跑完自复位
`onceCreateFolders` 一直是 `true` 却从来没有代码复位它，于是**每次启动都会重扫一遍主题文件夹**；
`onceWriteNotes` 更早也是这个毛病。现在三个一次性开关
（`onceCreateFolders` / `onceWriteNotes` / `onceRefreshNotes`）统一走 `ZIAN.runOneShot()`：
**先把自己置回 false、再执行任务**——顺序很要紧，跑失败或被关掉也绝不会第二次重跑。

### 顺带修掉
- `manifest.json` 的 `description` 里被塞进了 0.13.0 的发布说明（安装列表里会显示一长串），
  恢复成一句话的功能描述。
- 测试从 73 项加到 86 项（decouple）与 71 项（ui），新增小节锁住：清单里的每个残留键
  **都没有读点**（防止误删还在用的键）、清理**不动活着的设置**、一次性开关**先复位再执行**、
  以及 bootstrap 的接线契约。


### 入口收口（一个功能只留一个）
- **删掉工具菜单里的「ZIAN：主题趋势分析…」与那个独立窗口**（`chrome/content/trends.xhtml`）：
  它与横栏里的主题视图是同一份内容的两条入口，而你说过主题部分不要放 tools。
  窗口原有的「复制报告 / 导出 Markdown」搬进了横栏视图（能力不减，入口只剩一个）。
  顺带一句证据：诊断日志里那句"已打开主题趋势窗口"从来没出现过，说明这个窗口没被用过。
- 工具菜单现在只剩：设置 / 补齐缺失的主题文件夹 / 检索外部论文库… / 状态概况。

### 顺带修掉
- `zian-audit.py` 里"缺测试文件"原本打印 `(共用)`（看起来像通过但计数算失败），
  于是出现过"75/76 通过却找不到哪个 ✗"；现在统一显示 ✗。

## 2026-09-28: Zotero 插件 v0.13.0 —— 横栏按钮（AI 总结 / 主题趋势）+ 右侧面板改版

按使用反馈做的一轮界面调整。所有 AI 产出仍然只在插件里点一下、走 **cbc**（你的额度），
**没有 API key、不发 HTTP 请求**。详见 `zotero-plugin-zian/ARCHITECTURE.md` §0.5.6/§0.5.7。

### 新增：论文区上方横栏的两个按钮（论文列表那一栏，与「新建条目」同一行）
- **AI 总结**（带下拉，默认就是"只补没总结的"）：
  - 总结「未总结的」（当前主题区域）
  - 全部重新总结（当前主题区域）
  - 总结选中的条目
  - 停止当前的批量任务
  - **作用域 = 你当前打开的那个主题文件夹（含子文件夹）**；没选中具体文件夹时退回整个 ZIAN-Papers。
  - 后台并行跑（默认 4，偏好 `extensions.zian.batchParallel`，上限 10），每篇跑完立即写库；
    **横栏上有进度条**（已完成/总数、成功/失败），可随时停，已完成的保留。
- **主题趋势**：点一下在**横栏正下方**展开一块视图（论文列表自动让出空间），
  左侧是主题清单（含论文数、有没有报告），右侧是该主题的**数据集统计 + 调研报告**；
  视图里还有「生成/重写调研报告（agent）」与「重算数据集统计」（后者纯本地聚合，0 次模型调用）。
- 工具菜单里原来那两个一次性/重复入口（AI 总结批量、停止批量）已撤掉——同一个功能不留两份入口。

### 右侧面板改版
- **加题录**：标题 / 作者 / 年份·来源 / 引用数 / 主题（你指出作者没显示）。
- **去掉 AI 总结正文**（已经记在子笔记里，不再重复占版面）。
- **去掉主题卡片整块**（主题改为横栏按钮里的趋势视图；面板上只保留"主题"这一行）。
- **撤掉我们加在 Zotero 原生信息栏里的三行**：信息区恢复 Zotero 原样，编辑统一在面板里做
  （顺带解决那三行"点开有延迟"的问题）。
- **字段改成逐条展示 + 点一下就改**：普遍现象、方法/方案按条目列出，
  点某条即变输入框（Enter 保存 / Esc 取消 / 失焦保存），每条可 × 删除，组下方「＋ 添加一条」；
  方法·方案是两个输入格（方法 / 方案），存成 JSON 数组（不再用冒号拼串，那个做法会丢信息）。

### 修掉
- **侧栏竖栏图标旁多出一段文字**：`zian-pane-sidenav` 写成了普通 Fluent 消息，而 Zotero 的竖栏按钮
  走 `dataset.l10nId`，普通消息被当成元素文本塞进按钮。改成 `.tooltiptext` 属性写法（与 Zotero 自己的
  `sidenav-*` 一致），并加测试锁住这个写法。

### 测试
- 新增 `ui_test.js`（29 项）：按钮/进度条插在横栏何处、主题视图插在横栏下方、
  **批量作用域**（选中 DPO 含子树 / 选中叶子 / 选中根 / 未选中 / 选中作用域外）、
  「只补未总结的」过滤、「总结选中的条目」过滤、进度条数值、卸载清理。
- `edit_test.js` 重写 0~7 节（面板契约、条目解析兼容、保存语义、题录含作者、点条目→输入框→保存→删除→添加）。
- 全量：store_test 84、decouple_test 73、agent_test 88、ui_test 29、edit_test/extract_test/
  note_md_test/trends_test 全过，`zian-audit.py` 77/77。

## 2026-09-28: Zotero 插件 v0.12.0 —— AI 总结 / 趋势分析按钮（走你自己的 cbc，不花 API 钱）

解耦（v0.11.0）之后补上按钮：所有 AI 产出都在插件里点一下就能做，全部走 **cbc**（你自己的额度），
**插件代码里没有 API key、也不发任何 HTTP 请求**。详见 `zotero-plugin-zian/ARCHITECTURE.md` §0.5.6。

### 新增按钮
- **右侧面板 · AI 总结区：「生成 AI 总结」** —— 八点总结 + 结构化抽取一次产出，
  写进插件自有库并自动更新子笔记。不阻塞界面，状态栏实时显示"已 N 秒"。
- **主题趋势窗口：「生成调研报告（agent）」** —— 素材是该主题下所有做过精读的论文，
  生成完直接落库并刷新窗口；另有「重算结构化统计」是**纯本地聚合，0 次模型调用**。
- **工具菜单：「AI 总结（补齐缺失，后台并行）」** —— 批量补齐，默认并行 4（上限 10），
  **可随时用「ZIAN：停止批量总结」停下**，已完成的都已落库。确认框里如实给出预计耗时。

### 实现要点（都实测过）
- 长素材怎么喂给 cbc：命令行提示超过约 2190 字符就失败，所以**素材写进临时文件当系统提示词**
  （`--system-prompt-file`），命令行只留一句短话；另加 `--tools ""` / `--max-turns 1` /
  `--no-session-persistence`（禁工具、只跑一轮、不写你的会话历史）。
- 输出格式用显式分隔标记 `<<<EXTRACT>>> … <<<END>>>` 区分正文与 JSON；
  抽取段坏了只丢统计、总结照存；八点不全/正文过短/思考过程泄漏则重试一次，两次不行**不写库**。
- **AI 不会覆盖你手打的核心问题**：只在它为空时才填（`general_phenomena`/`method_solutions_json`
  属于 AI 原值，照常刷新；人工层仍是 `manual_*`）。
- 素材优先级：Zotero 里的 PDF 附件全文 → 后端 `cache/pdf_text` 缓存（159 篇，不碰网络）→ 摘要，
  并在 `meta.source` 里如实记录用了哪一种。

### 顺带修掉的真 bug
- **`search.xhtml` 根本不是合法 XML**（script 段里有裸 `&&`、还有 `checked` 这种没写值的布尔属性）
  → 那个「检索外部论文库」窗口很可能一直打不开，且日志里没有任何线索。已改成 CDATA + 合法属性。
- 「重算结构化统计」不需要模型：数据本来就在库里的抽取结果里，本机聚合即可（老脚本要花一次调用）。
- `zian-audit.py` 新增两项核对：**窗口文件的 XML 合法性**、插件自有库的表与数据。

### 测试
- 新增 `agent_test.js`（89 项）：提示词契约、输出解析（含围栏/兜底/坏 JSON/思考泄漏）、
  cbc 调用参数与临时文件生命周期、写库字段边界、批量并行与停止、sha1 与 Python 一致。
- 全量：`store_test` 84、`decouple_test` 72、`agent_test` 89、`edit_test`/`extract_test`/`note_md_test`/`trends_test` 全过，
  `zian-audit.py` 67/67。

## 2026-09-28: Zotero 插件解耦（v0.11.0）—— 插件拥有自己的库，不再写 ZIAN 的 arxiv.db

一句话：**ZIAN 的字段（总结 / 人工修订 / 主题 / 主题调研报告）现在存在插件自己的库里**，
`arxiv.db` 退化为**只读论文池**。围绕"写回外部库"长出来的一整套机制（outbox、Python 执行器、
三道写入闸门、Notifier 观察者、文件夹→主题映射表、常驻执行器脚本）**全部删除**。
完整说明见 `zotero-plugin-zian/ARCHITECTURE.md` 的 §0.5。

### 用户可见的变化
- **改字段即刻生效，不再有"闸门没开 / 执行器没跑 → 改了没反应"**：
  面板与 Info 栏的编辑直接写插件自有库（首次编辑前自动备份）。
- **主题就是文件夹路径**：`DPO/免参考与margin` → 主题 `DPO·免参考与margin`；
  目录名（有子文件夹的那种，如 `DPO`）不再被当成主题。拖动论文换文件夹后，
  下次打开该论文即为新主题（不再需要"同步主题"这个动作，菜单项已删除）。
- **趋势窗口**改为读插件自有库（报告经「ZIAN：导入主题调研报告」从旧库搬一次）。
- **工具菜单调整**：新增「从论文池导入全部条目」「导入主题调研报告」；
  删除「拖动时自动同步主题」「同步主题到 ZIAN（先预览）」。
- **设置窗口**：新增 Python 解释器 / AI 通道（cbc）/ 脚本目录三项；去掉"拖动时自动同步主题"。

### 数据与安全
- 自有库位置：`<Zotero 数据目录>\zian\zian-store.sqlite`（3 张表：zian_papers / zian_themes / zian_meta）。
- **插件不再往 arxiv.db 写任何东西**（只有 SELECT）——源码级检查 + 测试双重保证。
- 导入是"**只补空字段**"：库里已有的非空值不会被论文池里的旧值覆盖（agent/用户写的内容安全）。
- 删条目只影响 Zotero 与自有库，**论文池一行都不动**。
- 新增离线测试：`store_test.js`（84 项，真 SQL）、`decouple_test.js`（62 项，含结构性防回归）。
- `write_smoke.js` / `zian-apply.py` / `start-executor.ps1` / `zian-static.ps1` / `finalize-config.ps1`
  随机制一起删除（它们测的/做的都是已删除的行为）。

## 2026-09-27: Zotero 插件补齐 Phase 2–6（字段编辑 / AI 总结生产端 / 结构化统计 / 主题趋势 / 外部检索入库）

对 `zotero-plugin-zian/` 做的完整说明见该目录的 `ARCHITECTURE.md`。用户可见的变化如下。

### 新增能力
- **右侧面板与 Zotero 原生 Info 栏都能编辑 ZIAN 字段**：核心问题 / 普遍现象 / 方法·方案。
  在 Zotero 里改完即写回 ZIAN 库（走写入闸门 + 参数化 UPDATE，只增改、绝不删论文）。
  人工修订列还提供「还原为 AI 值」。
- **结构化统计**（实验模型 / 对比方法 / 评估指标 / 数据集）：显示在右侧面板、**也写进论文笔记**。
- **工具菜单新增「ZIAN：检索外部论文库…」**：先查本地 ZIAN 的 16.8 万篇（零网络、无限流），
  命中不足才去查 arXiv；勾选后可导入并**自动建到 Zotero 对应主题文件夹**下。
- **主题趋势窗口**（工具菜单 → 主题趋势分析）现在同时展示：
  该主题的聚合结构化统计 + 调研报告长文；只有统计没有报告的主题也会列出来。

### 面板简化
- 移除右侧面板的「刷新 / 写入·更新笔记 / 同步主题到 ZIAN」三个按钮——
  它们都只是重复自动行为（打开论文自动取数并写笔记、拖动自动同步主题），
  删掉不损失任何能力。保留「待同步：N 篇」提示（闸门挡住自动同步时必须让用户知道）。
- 需要全量核对主题时用工具菜单里的「同步主题到 ZIAN（先预览）」。

### 内容生产脚本（新增，需手动运行；展示层只读 ZIAN 库）
| 脚本 | 作用 |
|---|---|
| `zotero-plugin-zian/zian-summarize.py` | 八点结构总结 + 结构化字段抽取（单篇 / 按主题 / 全量，断点续跑） |
| `zotero-plugin-zian/zian-theme-stats.py` | 按主题聚合模型/方法/指标/数据集 → `theme_stats` |
| `zotero-plugin-zian/zian-theme-analysis.py` | 主题调研报告 → `theme_analysis` |
| `zotero-plugin-zian/zian-arxiv.py` | 外部检索（本地优先）+ 导入 |

### 修复
- **写笔记失败报 `key is not valid`**：根因是此前用 `uuid4().hex[:8]` 生成条目 key，
  而 Zotero 的合法字符集排除了 `0` 和 `1`（十六进制含这两个字符，实测 66% 命中非法）。
  已改为合法字符集生成，并提供 `zian-fix-keys.py` 修复既有非法 key。
- **AI 总结被 `max_tokens` 截断**：`deepseek-v4-flash` 是推理模型，预算先被思考过程占用，
  `max_tokens=8192` 会让正文写到一半断掉（库里真的留下过 5 篇半截 summary，已全部重跑修好）。
  两处默认值提到 16384，并给校验加了"末两节不能为空 / 结尾必须完整"两条判断。
- 「补齐缺失的主题文件夹」菜单项此前会因为 `say()` 递归调用自身而栈溢出，已修。
- 面板容器不再把"未找到宿主区块时的兜底"当成就绪状态缓存（此前会永久掩盖挂载问题）。

## 2026-09-26: 支持「先建好空主题/目录，再往里放论文」（预建主题 + 后端注册表 + CLI）

### 需求与背景
- 用户诉求：`先建好空主题/目录，再往里放论文`。
- 目录（文件夹/分组）本来就能预建；但**主题不能为空**——主题列表完全由论文的 `theme` 字段推导
  （`theme_service.get_all_themes()`），所以"还没有论文的主题"在系统里不存在，
  必须先把论文挂上主题、主题才会出现，与"先把目录搭好"的使用习惯相反。

### 改动
- 后端（`app/services/theme_service.py`）：
  - 新增**空主题注册表** `backend/db/custom_libraries/theme_registry.json`（与既有的
    `theme_groups.json` / `theme_keywords.json` 同目录、同风格，纯文件、无数据库迁移）：
    `_load_registry/_save_registry/list_registered_themes/is_theme_registered/register_theme/unregister_theme`。
    读取容错（支持裸列表 / `{themes:[...]}` / `{names:[...]}`，文件损坏不影响主流程）。
  - `get_all_themes()` 把登记的主题并入结果（`paper_count=0`），于是空主题自动出现在主题列表、
    文件夹树（未分组或所在文件夹）与「更改主题」弹窗里。
  - `register_theme()`：校验主题名（非空、不含分隔符 `|`）、拒绝与"已有论文使用的主题"或"已登记主题"重名。
  - `rename_theme()`：允许重命名**没有论文的空主题**（此前直接报"不存在或已无关联论文"）；
    同时补齐两个既有缺口——重命名时同步分组归属（此前只改论文标签，文件夹里会残留旧名、主题掉回未分组）
    并在改名冲突检查里加入注册表。
  - `delete_theme()`：删除空主题时一并清理登记项与分组归属（避免同名主题日后"复活"在旧文件夹里）；
    对**完全不存在**的主题改为明确失败（此前返回 `success=true, affected_papers=0`，与"删除空主题成功"无法区分）。
  - `assign_theme_to_group()`：移入文件夹时校验主题与目标文件夹确实存在（移出仍不校验），
    防止拼错的名字被写进分组文件变成"永不显示却占位"的幽灵名。
- 后端（`app/api/v1/themes.py`）：新增 `POST /api/v1/themes`（预建空主题，支持可选 `keywords`）；
  重命名/删除的返回文案区分"有没有论文要改"；`PUT /{theme}/group` 增加 `ASSIGN_THEME_FAILED` 错误返回。
- 前端：
  - `themes.html`：左侧目录标题栏拆成 **＋ 主题** 与 **＋ 文件夹** 两个入口；文件夹右键菜单新增
    「🏷️ 在此新建主题（空主题）」；空主题卡片用 🏷️ 图标 + 灰色 0 + "空主题 · 还没有论文：可在主题详情页把论文放进来"提示；
    删除空主题时的确认文案与结果提示按空主题/有论文分别措辞。
  - `theme_detail.html`：「更改主题」弹窗里新建的自定义主题名，保存时**同时登记为正式主题**
    （`registerNewThemes()`，失败只记警告、不影响本次主题设置），因此不会再"用完即消失"；
    弹窗内说明文案同步更新。
  - `api-client.js`：新增 `themes.create(name, keywords?)`。
- CLI（`scripts/zian.py`）：新增 `themes create <名字...> [--path 文件夹] [--create] [--ensure] [--dry-run]`，
  可"建空主题 + 放进（必要时自动新建的）文件夹"一次完成；抽出 `resolve_folder_for_assignment()` 供
  `themes assign` 复用；`themes assign` 遇到不存在的主题名改为**报错并提示改用 `themes create`**
  （此前仅告警后照写，会留下幽灵名）。
- 文档：README 的主题接口与 CLI 两节、`CHANGELOG` 同步更新。

### 验证
- 后端 pytest：`test_api_themes.py` 新增 `TestEmptyThemeRegistry` 6 项（新建空主题并出现在列表/paper_count=0、
  重名与含 `|` 名字被拒、空主题可重命名再删除、空主题进入 folders.ungrouped 且可移入文件夹并随删除清理、
  未知主题移入文件夹被拒），并按新语义更新"删除不存在主题"用例；**全量 240 项通过**。
- 真机端到端（真实 24 主题 / 8 文件夹数据，ZZTEST 前缀测试数据，`finally` 必定清理）：建空主题 → 出现在
  未分组 → 建空文件夹并移入 → 重命名（分组归属跟随）→ 放一篇真实论文（paper_count 变 1、主题页列出该论文）→
  移出论文后空主题**仍在**（预建的意义）→ 删除（登记项与文件夹归属一并清理）；23/23 检查通过。
  结束后核对：论文主题已还原、主题数 24、文件夹数 8、无 ZZTEST 残留、注册表为空。
- 浏览器验证（无头 Chrome + CDP）：主题管理页两个新建入口存在且接线正确（桩验证 prompt→create 调用与提示）、
  空主题卡片呈现与提示文案、文件夹右键菜单含「在此新建主题」；主题详情页「更改主题」弹窗里空主题以
  0 徽标出现在未分组且可勾选，勾选后确认提交的值正确；输入全新主题名确认时 `api.themes.create` 被调用
  （登记路径生效）——页面交互全部用桩替换 `api.papers.updateTheme`/`api.themes.create` 并拦截 `fetch`，
  服务器端核对测试主题并未被创建（无真实写入）。
- CLI 真机验证：`themes create` 预演/真实创建/自动建文件夹/重复创建退出码 4/`--ensure` 退出码 0/`--json` 输出，
  以及 `themes assign` 对未知主题报错并给出指引；测试用的主题与文件夹已全部删除。
- ⚠️ 过程记录（已清理）：一版端到端脚本误把测试用的重名目标写成真实库中不存在的 `Transformer`，
  导致后端**真的**创建了一个空主题 `Transformer`（注册表 128B）。发现后立即通过
  `DELETE /api/v1/themes/Transformer` 注销并核对：主题数回到 24、无 0 篇主题、注册表为空；
  随后修正脚本改用真实存在的主题名做重名用例并重跑（23/23）。

## 2026-09-26: 「新增自定义主题」输入框：未回车的输入不再丢失，并明确它会新建主题

### 问题与背景
- 用户反馈"新增自定义主题 是没用吗"。排查结论：功能本身是有效的，而且它是**凭空新建一个主题的唯一入口**
  ——本项目没有独立主题表，主题完全由论文的 `theme` 字段推导（`theme_service.get_all_themes()` 直接
  `SELECT theme FROM papers WHERE theme != ''` 后按 `|` 拆分统计），主题管理页的空状态文案也写着
  "请先在论文列表中为论文添加主题标签"。
- 但确实存在一个真实的坑：**必须按回车**才会把输入的名字变成勾选项；
  输入名字后直接点「确认更改」会被静默丢弃（`confirmChangePaperTheme` 只读勾选框），
  这很容易让人以为该输入框没用。
- 另一个隐患：主题名若含分隔符 `|`，写入后会把一个名字拆成两个主题。

### 改动
- `backend/static/theme_detail.html`：
  - `confirmChangePaperTheme()` 在收集勾选**之前**先采纳输入框里"已输入但未回车"的名字
    （`addCustomThemeTag(pending, true)`），名字非法时提示并中止本次提交、弹窗保持打开，输入内容保留。
  - `addCustomThemeTag()` 拒绝含分隔符 `|` 的名字（提示 `|` 用于分隔同一篇论文的多个主题），
    并把返回值改为布尔，便于调用方判断是否被接受；补充注释说明"主题由论文承载"。
  - 保存成功后，若本次提交包含此前不存在的主题名，toast 明确追加
    「已新建主题：X，可在「主题管理」页把它拖进文件夹」，让"新建成功"可见。
  - 弹窗内说明文案改写：输入后回车会加入列表并自动勾选、直接点「确认更改」同样生效；
    保存后该主题会立刻出现在「主题管理」的**未分组**里，若之后没有任何论文再用它则会自动消失。
- `README.md`：主题接口一节补充"主题由论文承载（没有论文即不存在）"与自定义主题输入的说明。

### 验证
- 无头 Chrome + CDP 交互验证（桩替换 `api.papers.updateTheme` + 拦截 `PATCH .../papers/*/theme`，
  真实写入不可能发生；运行后核对主题论文数仍为 28、服务端无 ZZTEST 主题）：
  - 输入后回车：加入列表并自动勾选、输入框清空、出现在「未归类 / 自定义」区；
  - **输入后不回车的名字也生效**：提交值为 `原主题|新名字`，toast 出现「已新建主题」提示；
  - 含 `|` 的名字：0 次请求、弹窗保持打开、给出 warning、输入内容保留；
  - 输入的名字与已有主题同名：复用已有勾选项，不产生重复条目；
  - 回归：「移除所有主题」仍提交空串；新增说明文字后弹窗仍完整落在视口内且「确认更改」可点击。
- 端到端验证「新建的主题是不是真的存在」（临时主题名带 `ZZTEST` 前缀，`finally` 中必定还原）：
  给一篇真实论文写入 `原主题|ZZTEST自定义主题验证` 后，`GET /api/v1/themes` 立刻多出该主题且
  `paper_count=1`、它出现在 `GET /api/v1/themes/groups` 的 `ungrouped` 中、其主题页能列出该论文；
  还原论文主题后该主题随即消失。验证后已核对：论文 `2602.06422` 主题仍为 `GRPO·场景应用`、
  论文总数/主题数（24）/该主题论文数（28）均与验证前一致、库中无任何 `ZZTEST` 残留。

## 2026-09-26: 论文卡片支持直接设置主题（内联「本主题」勾选框 + 「主题」弹窗 + 可撤销移出）

### 需求与背景
- 此前要把一篇论文移出当前主题，必须点开卡片（总结/详情弹窗）→ 再点弹窗里的「更改主题」→
  在树里取消勾选 → 确认；入口太深。用户诉求是**直接对卡片设置主题**：
  "不希望某篇论文留在这个主题页下时，只要取消勾选该主题即可"。
- 方案确认（用户选定）：卡片上加「本主题」勾选框 + 一个「🔄 主题」按钮（打开文件夹树弹窗做完整多主题编辑）；
  取消勾选后卡片**立即**从列表移除，并给出**可撤销**的提示。

### 改动
- `backend/static/theme_detail.html`：
  - 卡片顶部徽章行右侧新增内联主题控件（放在徽章行而不是底部作者行，避免挤占作者名宽度）：
    - `☑ 本主题`：勾选态 = 该论文是否属于当前主题。取消勾选即调
      `PATCH /api/v1/papers/{id}/theme` 把**当前主题**从 `theme` 字段中移除（**其他主题保留**），
      成功则把该论文从本页列表移除并弹出带「撤销」的提示；再次勾选则把当前主题加回。
      接口失败或网络异常时自动恢复勾选、卡片保留，并提示失败原因（不会静默丢失）。
    - `🔄 主题`：直接打开文件夹树弹窗（复用上一条改动），无需先进总结/详情弹窗。
  - 抽出 `updatePaperThemeField(paper, newTheme)`，统一"调接口 → 同步本地对象 → 判断是否仍属于当前主题 →
    是否从列表移除"，卡片勾选框与弹窗「确认更改」共用（此前这段逻辑只存在于 `confirmChangePaperTheme`）。
  - 抽出 `openThemeChangeModalForPaper(paper)`，卡片按钮 / 论文详情弹窗 / 总结弹窗三个入口共用同一实现。
  - 「撤销」按移除前的下标把论文插回 `allPapers` 原位（而非追加到末尾）后重建列表。
- `backend/static/dialog.js`：`toast(message, type, opts)` 新增**向后兼容**的可选操作按钮
  （`actionText` / `onAction` / `duration`，带按钮时默认 8 秒后消失；点击按钮先执行 `onAction` 再关闭）。
  不传 `opts` 时行为与旧版完全一致，全站现有调用方无需改动。
- `README.md`：主题接口一节补充卡片内联主题设置与可撤销移出的说明。

### 验证
- 无头 Chrome + CDP 真机验证。**写入双保险**：验证期间用桩替换 `api.papers.updateTheme`，
  并额外拦截 `window.fetch` 上所有 `PATCH .../papers/*/theme` 请求（记录并短路），
  使 UI 交互不可能产生真实写入；每次运行结束再从页面外部核对主题论文数未变（均为 28）。
  - 卡片控件：`☑ 本主题` 与 `🔄 主题` 均在顶部徽章行内、与徽章/标题无重叠、卡片无横向溢出；
    1024/768/390px 视口下控件换行但仍在卡片内且可见（作者名宽度保持原 `max-w-[60%]` 未回退）。
  - 取消勾选：恰好触发 1 次更新且新值为"去掉当前主题后的其余主题"（单主题论文为 `""`），
    卡片从列表移除、弹出带「撤销」的提示、**不会**误开总结/详情弹窗（内联控件已 `stopPropagation`）。
  - 撤销：第 2 次更新的值等于原主题，论文回到**原下标**、列表长度与主题字段完全复原。
  - 失败路径：接口返回 `success:false`、以及抛异常两种情况下，勾选自动恢复、卡片保留、给出错误提示。
  - 相关回归：批量选择勾选框（原包裹 `span` 已移除）仍能正确计数并启用批量按钮；
    卡片正文点击仍打开总结/详情弹窗；卡片「🔄 主题」按钮直达主题树弹窗（24 个叶子、当前主题已预选）；
    弹窗内「确认更改」提交的组合与勾选一致并关闭弹窗。
- ⚠️ 过程记录（已还原）：早期一版布局探针在**重渲染后使用游离节点**点击卡片上的「本主题」文字，
  意外触发了一次真实接口调用，把论文 `2603.28718`（Stepwise Credit Assignment for GRPO on
  Flow-Matching Models）的主题清空。发现后以 `ORDER BY year DESC, id` 的确定性列表顺序定位到该篇
  （原 28 篇 → 27 篇 → 复位后 28 篇、且回到原下标 3），已通过接口恢复为 `GRPO·场景应用` 并用
  论文详情与主题论文数双重核对一致；后续所有交互验证改为"活节点 + 桩 + fetch 拦截"。

## 2026-09-26: 主题详情页「更改主题」弹窗改为按文件夹树分层选择

### 需求与背景
- 主题详情页的「🔄 更改主题」弹窗此前调用 `GET /api/v1/themes` 把全部主题摊成一个扁平
  checkbox 列表，没有任何文件夹结构（本机已 24 个主题，随使用还会继续增长），
  与主题管理页的文件夹树（分组）完全脱节，难以定位要改到哪个主题。
- 需求确认（用户选定方案）：**按文件夹树分层展示，选择范围仍是全部主题**，
  可跨文件夹勾选；当前主题所在文件夹默认展开并高亮；再加搜索框便于主题变多时定位。

### 改动
- `backend/static/theme_detail.html`：
  - 弹窗新增搜索框（按主题名或文件夹名过滤，命中分支自动展开），树形区域高度改为
    `max-h-72` 内部滚动（原先 `space-y-2 max-h-64` 仅够平铺列表），弹窗宽度 `max-w-md` → `max-w-lg`。
  - 数据源改为 `GET /api/v1/themes`（主题名/论文数）+ `GET /api/v1/themes/groups`（分组树）并行加载，
    用 `Promise.allSettled` 容错：**分组接口失败时自动退化为扁平列表**（并给出提示），
    而不是整个"换主题"功能不可用。
  - 渲染：递归渲染无限层级文件夹（展开/收起、按图层缩进、文件夹显示含子文件夹的主题数、
    主题叶子显示论文数），"未分组"作为独立节点；主题名被删除/改名而当前论文仍在用时，
    归入「未归类 / 自定义」区（也可在此用输入框临时新增自定义主题）。
  - 默认展开并高亮（青色）该论文当前主题所在文件夹及其全部上级；当前主题叶子打「当前」标记。
  - 勾选状态改为以 `themeChangeSelected` 集合为唯一数据源（DOM 只作渲染结果），
    容器上的事件代理 + 重绘前保存滚动位置，保证搜索/展开收起/新增自定义主题触发整体重绘时，
    用户已勾选的内容与滚动位置都不丢。
  - 「取消全选」清空勾选但保留自定义主题条目；「移除所有主题」语义不变。
- `README.md`：主题接口一节补充说明该弹窗复用同一棵分组树及其交互约定。

### 验证
- 无头 Chrome + CDP 真机验证（真实 24 主题 / 8 文件夹 / 9 未分组主题数据，全程只读，未改动任何论文主题）：
  - 树形展示：24 个主题叶子全部可选、9 个文件夹节点（含"未分组"）、真实多级嵌套（深度 2）、
    无横向溢出、弹窗内树内部滚动（339px 内容 / 288px 可视）且底部「确认更改」按钮可点击；
  - 当前定位：论文主题 `GRPO·场景应用` 时，勾选预置正确、`.tct-now`「当前」标记 1 个、
    `GRPO` 文件夹高亮（背景色与普通文件夹不同）且与上级 `大模型对齐与后训练` 共 2 个文件夹默认展开；
  - 搜索"GRPO"：仅剩 5 个 GRPO 主题与 2 个相关文件夹，命中分支自动展开，勾选状态保留；
  - 状态保持：搜索期间新勾选一个主题，清空搜索后仍在勾选列表；展开/收起生效；
    自定义主题回车后出现在「未归类 / 自定义」且自动勾选；「取消全选」后勾选清零但自定义条目保留；
  - 边界：当前主题属于"未分组"时该节点高亮展开；当前主题名已不存在时以「自定义」标记保留勾选（不会静默丢失）；
    多主题 `A|B` 时两个主题都勾选、两个文件夹都高亮；**模拟分组接口失败**时退化为 24 个主题的扁平列表
    （提示"文件夹分组加载失败"），无重复条目；
  - 上一版修复保持有效：弹窗 `z-index: 60`，从总结弹窗打开时仍在最上层可见；
  - 修复过程中发现并修掉两个自测暴露的缺陷：无搜索关键词时根文件夹被整体丢弃（只渲染出 9 个未分组主题）、
    分组接口失败时扁平列表与「未归类」区重复渲染同名主题（48 条 / 同一主题出现两次）；
    页面无 JS 异常（CDP 无 exception）。
- 测试用假主题名一律带 `ZZTEST` 前缀且只存在于浏览器内（未写入后端）；截图与临时验证脚本已删除。

## 2026-09-26: 修复主题详情页「更改主题」弹窗被论文详情/总结弹窗遮挡

### 问题与背景
- 主题详情页（`theme_detail.html`）点开论文卡片后，在「论文详情」或「论文总结」弹窗里点
  「🔄 更改主题」，更改主题窗口会被压在下面——用户只能看到原来的弹窗，必须先把总结弹窗
  关掉才能看到更改主题窗口；而两个弹窗此时都处于打开状态，层级完全错乱。
- 根因：本页 5 个弹窗都只带 Tailwind 的 `z-50`，层叠顺序完全由 HTML 书写顺序决定，
  而 `#theme-change-modal` 在 DOM 中排在 `#paper-detail-modal` / `#summary-modal` **之前**，
  同位阶下被后写的弹窗盖住。

### 改动
- `backend/static/theme_detail.html`：在样式表中显式声明弹窗层级（使用 ID 选择器，
  特异性高于 Tailwind 的 `z-50` 工具类，因此不再依赖 HTML 书写顺序）：
  论文详情/总结弹窗 `z-index: 50`，更改主题弹窗 `60`，确认类弹窗（批量总结确认、
  覆盖发布确认）`70`。嵌套打开的弹窗因此始终叠在打开它的弹窗之上。

### 验证
- 无头 Chrome + CDP 在真实主题数据上验证（未调用任何写接口，真实论文主题未被改动）：
  - 论文详情弹窗 →「更改主题」：卡片区域最上层元素属于更改主题弹窗，未被详情弹窗遮挡；
  - 总结弹窗 →「更改主题」：同上，且「确认更改」按钮中心点可直接命中（可点击）；
  - 对照组——把层级临时压回 `50` 复现修复前行为：两次探针都报告被上层弹窗遮挡，
    证明探针有效、修复确实生效；
  - 点遮罩空白处或点「取消」只关闭更改主题弹窗，总结弹窗保持打开并回到上层。

## 2026-09-26: 新增文件夹树命令行工具 zian（供外部 agent 建目录、归位主题）

### 需求与背景
- 主题界面的文件夹树（主题分组）此前只能在页面上手工点击操作。外部 agent 推送论文时
  想顺手把「论文所属方向」的目录建出来，就得多发若干次 HTTP 请求，还要自己记住
  `group_xxx` 这种分组 ID（`parent_id` 是 ID 而非名字，建子文件夹必须先查树）。
- 这次把该能力封装成命令行工具，agent 用**路径**（`父/子/孙`）表达层级即可。

### 改动
- 新增 `scripts/zian.py`：纯标准库（urllib/json/argparse）实现的 HTTP 客户端，
  直接调既有接口，与前端文件夹操作共用同一服务层，无后端代码改动、也无需重启后端。
  - `folders create`：`--path "父/子/孙"` 逐层 ensure（中间层自动补齐），
    或 `--name` + `--parent-path`；同名已存在时默认幂等成功（`--no-ensure` 时退出码 4）；
    `--dry-run` 只打印将新建的层级。
  - `folders list`：默认目录树，`--flat` 输出「路径 / 分组ID / 主题数」，`--with-themes` 展开主题名。
  - `folders rename`：默认拒绝与同级重名（退出码 4），`--ensure` 才允许重名并给出提示。
  - `folders delete`：默认要求 `--yes` 才真正删除，`--dry-run` 先展示将被删除的整棵子树；
    删除后组内主题回到「未分组」（主题与论文本身不受影响）。
  - `themes list`：列出主题及其所在文件夹（`--ungrouped` / `--grouped` 过滤）。
  - `themes assign` / `themes unassign`：按路径把主题移入/移出文件夹，支持多主题一次提交，
    目标文件夹不存在时可 `--create` 自动创建。
  - `status`：连通性检查与目录规模汇总。
  - 全局参数 `--json`（机器可读输出，放命令前后都生效）、`--base-url`、`--timeout`；
    后端地址默认自动探测 `127.0.0.1:8765` 与 `.env` 的 `APP_PORT` 中实际可连通者，
    可用环境变量 `ZIAN_API_BASE` 覆盖（跨机器调用指向部署机）。
  - 退出码约定：`0` 成功 / `1` 业务与接口错误 / `2` 用法错误 / `3` 连不上后端 / `4` 已存在。
- 新增 `scripts/zian.cmd`：Windows 包装脚本（纯 ASCII，避免 cmd.exe 解析 UTF-8 中文乱码），
  按 `ZIAN_PYTHON` → conda 环境 `zian-papers` → `python` → `py -3` 顺序挑选解释器。
- README 增加「主题界面文件夹树的命令行工具」小节，并在主题接口处链接过去。

### 验证
- 真机（后端 8765 + 真实分组配置）逐条验证：路径建三层子文件夹、重复建幂等、
  `--no-ensure` 退出码 4、`--name/--parent-path` 组合、目录树与 `--flat` 输出、
  主题移入/移出（含目标文件夹不存在时的报错文案）、删除预演与 `--yes` 真删、
  重命名冲突拦截（退出码 4）、`--json` 放前放后一致、连不上后端退出码 3。
- 测试全程使用 `ZZTEST` 前缀目录，测完已删除；期间误删的原有 `agent` 分组与
  `agent/记忆治理` 及其主题归位已按原始分组 ID 回写恢复，最终目录树与测试前一致
  （6 个文件夹 / 24 个主题 / 9 个未分组）。

## 2026-09-26: 会议论文库页面支持直接导入数据库文件（严格格式检查 + 自动备份）

### 需求与背景
- 每个论文库对应一个独立 SQLite 文件：预设会议库在 `backend/db/<库名>.db`
  （arxiv/iclr/neurips/icml/aaai/cvpr/iccv/eccv/colm/acl），自定义库在
  `backend/db/custom_libraries/<lib_id>.db`。
- 此前要把外部导出的 `.db` 交给某个会议，只能手工把文件拷进 `backend/db/` 再重启后端；
  既没有格式校验，放错结构（缺列、非 SQLite）时表现为「库是空的」或接口报错，难以定位。
- 现在在会议论文集页选中任一会议/论文库后，可直接上传 `.db` 文件导入：
  **格式完全正确才导入，不正确则逐条给出错误提示，且不会改动任何现有数据**。

### 改动
- 新增 `app/services/library_db_service.py`：
  - `resolve_library_target()`：lib_id → 真实数据库文件路径，白名单字符校验防路径遍历，
    区分预设会议库（读 `DatabaseConfig` 的 `<lib_id>_path`，支持 `DB_*_PATH` 覆盖）与自定义库；
  - `validate_database_file()`：**严格**格式检查——SQLite 文件头、papers 表存在且为普通表、
    papers 列与 `INIT_SQL` 派生的期望列（35 列）逐项比对（类型按 SQLite 类型亲和性比较，
    `VARCHAR(64)`/`TEXT`、`INT`/`INTEGER`、`DATETIME`/`TIMESTAMP` 等价写法视为一致）、
    `id` 必须为主键、`title` 必须 NOT NULL、id/title 不允许为空、`PRAGMA quick_check` 完整性；
    额外列、缺 FTS 索引、空库等作为警告返回；检查过程只读，绝不静默补列；
  - arxiv 专属加固：arxiv 库同时承载全局知识库（`general_phenomena`、`problem_solutions`、
    `theme_analysis`），缺这三张表一律判为不合格，避免导入 papers-only 文件把全局知识清空；
  - `commit_import()`：仅在检查全通过后执行「WAL checkpoint → 备份原文件到 `db/backups/`
    → 清理旧 `-wal`/`-shm` → 原子替换 → 重建引擎并补齐索引/FTS」，备份按库保留最近 10 份。
- 新增 `app/api/v1/library_db.py` 与路由注册（前缀 `/library-db`）：
  `GET /{lib_id}/info`（含数据库绝对路径、当前条数、备份目录）、
  `POST /{lib_id}/validate`（只校验不落盘）、`POST /{lib_id}/import`（校验通过才导入）。
  校验失败返回 `success=false` + 完整报告（errors/warnings/stats），前端据此逐条展示。
- `app/core/database.py`：新增 `LIBRARY_ID_PATTERN`、`library_db_path()`、
  `detach_library()`（checkpoint + dispose + 注销）、`reload_library()`（按 id 重建引擎并补齐迁移与 FTS）、
  `library_has_fts()`。
- `app/services/library_service.py`：新增 `invalidate_engine()` 与 `refresh_paper_count()`；
  修复 `create_library()` 未释放临时引擎连接池的问题——Windows 上残留句柄会锁住新建库文件，
  导致紧随其后的「删除库」或「导入覆盖」直接失败（`WinError 32`）。
- 前端 `static/conferences.html`：选中具体会议/论文库时显示「📥 导入数据库」按钮，
  弹窗内展示目标库名称、类型、**数据库文件绝对路径**、当前状态、导入方式（覆盖替换 + 自动备份）
  与格式要求；提供「🔍 仅校验格式」和「✅ 校验并导入」两个动作，校验结果以
  绿色通过摘要 / 红色错误清单 / 黄色警告清单 / 检查详情明细呈现；导入成功后自动刷新标签、
  年份胶囊与论文列表。
- 前端 `static/api-client.js`：新增 `api.libraryDb.{getInfo,validate,importFile}`，
  以 `FormData` 上传（显式清空 headers 让浏览器自带 multipart 边界）；各页面引用版本号
  同步提升到 `v=20260926-1` 以避开浏览器缓存。

### 效果
- 新增 `backend/tests/test_library_db_import.py`（30 个用例）覆盖路径解析与遍历防护、
  非 SQLite/空文件/缺表/缺列/类型不符/空标题/arxiv 缺全局表等拒绝场景，以及
  覆盖导入后的备份、引擎重建、FTS 补齐、自定义库计数刷新与四个 HTTP 端点的行为。
- 回归验证：`pytest tests` 全绿 —— `234 passed`。
- 真机 HTTP 验证（后端 8765，真实 DB 目录）：合法文件 `validate`/`import` 均通过且
  3 篇论文可被列表接口读出、原文件自动备份；非法文件被拒绝且 `iclr.db` 未被创建、
  无残留 `.upload-*` 临时文件、`arxiv.db` 未被改动（校验路径完全只读）；
  未知库 404、路径遍历 id 404。测试用的 ZZTEST 自定义库与备份已全部清理。

## 2026-09-14: Hugging Face Daily Papers 固定走 hf-mirror 镜像

### 问题
- 实测本机访问官方 `huggingface.co` 为**确定性不可达**（连接超时，连续 3 次均在
  12.0~12.1 秒失败，无随机波动），而 `hf-mirror.com` 约 400ms 即可正常返回。
- 原实现是「先请求官方、失败后再切镜像」，意味着**每次生成日报都要先白等一个
  20 秒超时窗口**才拿到实际可用的镜像数据；健康检查页同样每次白等约 12 秒。

### 改动
- `daily_briefing_service._fetch_huggingface_papers()`：数据源顺序调整为
  **镜像优先**（`hf-mirror.com` → `huggingface.co`），官方降级为镜像失败时的兜底，
  保证栏目不会整体空白。
- `data_source_health_service._probe_huggingface()`：同步改为镜像优先探测，
  仅当镜像不可达时才回退探测官方，用于如实区分「镜像单点故障」与「HF 整体不可达」；
  失败原因文案相应改为「镜像与官方源均不可达」。
- 修正 `huggingface_daily_papers` 的 `usage` 说明与 `endpoint` 兜底值，与新行为一致。

### 效果
- 实测日报抓取：**815ms 返回 50 篇论文**（此前需先耗掉 20 秒超时）；
  健康探测：**1.6 秒**返回 `online`，`endpoint_used=hf-mirror.com（镜像）`。
- 回归验证：`pytest tests` 改动前后均为 `10 failed, 194 passed, 13 errors`，
  失败项全是 `test_library_*` 的 Windows 临时 SQLite 文件占用（WinError 32），
  与本次改动无关、属改动前既存问题；本次改动**未引入任何新失败**。

## 2026-09-14: arXiv 抓取限流退避与主题间节流

### 问题
- 每日主题抓取（`daily_crawl`）与数据源健康检测同为整点 cron，00:00 撞车叠加请求；
  更根本的是 16 个主题 × 6 个年份连续请求 arXiv，瞬时限流（HTTP 429）被直接触发。
- 原有退避过短：`search_papers` 为 10/20s、`_fetch_with_retry` 为 5/10/20s，
  远小于 arXiv 的实际限流窗口，重试全部落在窗口内 → 三次重试全失败、整批放弃。
- 实测 2026-09-14 00:00 那一轮 16 个主题几乎全部失败，白跑 23 分钟无新论文入库。

### 改动
- `config.ArxivConfig` 新增可调参数：`retry_backoff_base`（默认 20s）、
  `retry_backoff_max`（默认 180s）、`max_retries`（默认 3）、`theme_interval`（默认 10s）。
- `arxiv_service` 新增 `_parse_retry_after()` 与 `_compute_backoff()`：
  429 时**优先尊重服务端 `Retry-After`**（与 `vector_search_service` 的处理方式一致），
  否则按 429/其他错误分别指数退避并封顶；HTTP-date 形式的 Retry-After 忽略并回退。
- `_fetch_batch_core` 的 429 分支解析并透传 `retry_after` 到异常 details，
  供上层重试逻辑使用。
- `search_papers` 与 `_fetch_with_retry` 统一改用上述共享退避逻辑，
  `max_retries` 改为读配置而非硬编码。
- `crawl_scheduler`：主题之间、以及同一主题的年份之间均按 `theme_interval` 留出间隔；
  主题遍历改为 `sorted()` 保证稳定顺序；单个主题全部年份均无数据时按错误级别记录，
  不再静默当作成功。

## 2026-09-03: 失败内容同步撤销全局发布条目；problem_solutions 增加论文关联列

### 目标语义
- 失败的东西不能进入任何页面；一旦旧内容被覆写/清掉（论文提取失败、重新总结失败、手动重提取失败），此前**已发布到全局“实验现象 / 问题—解决方案”页的自动条目必须同步撤销**，不留历史残留。

### 改动
- `problem_solutions` 增加与 `general_phenomena` 对齐的 `paper_ids / paper_titles` 列（启动迁移 + 存量数据回填 84 行）：问题—解决方案从此按论文 ID 显式归属，可精确移除/摘除；同时保留 solutions JSON 中按论文 ID 为 key 的结构作为行内容，两边一致维护（发布、手动发布、合并、创建均写入）。
- 抽取 `_remove_paper_global_records` 为精确按论文移除（现象表按 paper_ids 列、方案表按 paper_ids 列 + solutions 键），新增 `auto_only` 开关与公开方法 `remove_paper_contributions`：
  - 失败清理用 `auto_only=True`：只撤销该论文的 **auto（自动提取）** 全局条目，**manual（手动编辑）条目保留**；
  - force 重新发布仍用 `auto_only=False` 清场。
- 三处失败路径接入同步撤销：
  - 后端 `/summarize` 提取失败分支；
  - 后端 `/extraction/extract-paper` 失败分支；
  - 前端“重新总结失败写失败标记”后（主题详情页 `markThemePaperSummaryFailed`、会议论文集页 `updateCardFailedStatus`）调用新增接口 `POST /extraction/paper/{paper_id}/unpublish`（幂等）。
- 论文关联查询（`get_by_paper_id`、`check_published`）改以 `paper_ids` 列为主、旧 JSON 键兜底。

---

## 2026-09-03: 修复总结内容被截断 & 统一“失败不留旧内容”语义

### 总结内容被截断（不完整）
- 数据核实：库里已存在结尾停在章节/要点中间的总结——生成结果达到“最大 Token”输出上限即被截断保存；同时自定义/Anthropic Provider 的 HTTP 读超时仅 60 秒，超长总结生成稍慢就报“The read operation timed out”。
- 修复：
  - 论文总结「最大 Token」默认 8192 → **16384**，允许范围 128–32768 → **128–131072**（会议论文集页与主题详情页设置面板同步；后端 `SummaryOptions`、总结融合 `SummaryRefineRequest` 校验上限与 `paper_summarizer` 默认值一并放宽）；
  - 自定义 / Anthropic Provider 的 HTTP 超时 60s → **300s**，避免长输出读取中途超时；
  - 注意：若所选模型/API 的输出上限低于请求值，接口会拒绝该请求，此时请按模型文档调小「最大 Token」。
- 已被截断的历史总结需要调大「最大 Token」后重新总结才会补全。

### “失败”状态一律不留旧内容（最终语义）
- 语义：点击「重新总结 / 重新提取 / 重试」即表示不再需要旧内容。任何失败（重新总结失败、总结成功后的自动提取失败、手动「🔄 重新提取并同步」失败）都会：
  - 总结失败时以 `[SUMMARY_FAILED]` 标记覆盖旧总结；
  - **清除旧的自动提取内容**（metadata / 核心问题 / 实验现象 / 问题—解决手段 置为 `[]`/空），`extraction_status=failed` 并记录失败原因；手动编辑内容（`manual_*`）保留；
  - 数据库与页面内存同步更新，刷新后依旧只看到失败状态与原因，不再残留上一次成功的历史内容。
- 修复落点：
  - 后端 `/summarize`：总结成功后自动提取失败时，清空旧提取字段（此前只置 `failed` 状态、旧内容原样保留，造成“红牌失败却仍显示旧内容”）；
  - 会议论文集页 `updateCardFailedStatus` 与主题详情页失败落库逻辑：由仅写失败标记升级为一次性写入“失败标记 + 清空提取字段”；
  - 批量总结 `onSuccess` 会同步后端返回的最新提取状态与内容（失败时内容为空）；手动“重新提取并同步”失败同样清空旧内容；
  - 对既有“失败但残留旧内容”的记录执行了一次性数据清理。

---

## 2026-09-03: 修复主题详情页批量重新总结失败状态不落库（详情回退显示旧总结）

### 问题
- 主题详情页（theme_detail.html）批量「重新总结选中」或单篇「重新总结」失败时，`[SUMMARY_FAILED]` 失败标记只写入本次会话内存，从未持久化到数据库；后端 `/summarize` 失败时本身也不改动旧总结。
- 论文详情弹窗每次打开都会重新拉取服务器数据并用其合并本地对象，因此点击“❌ 总结失败”卡片看到的不是失败详情，而是数据库里“之前的总结内容”；刷新页面后失败卡片还会退回绿色“已总结”。会议论文集页则会通过 `updateCardFailedStatus` 把失败标记落库，两页行为不一致。

### 修复
- 主题详情页批量总结引擎 `onFailure` 与单篇「重新总结」失败分支，现在会把“❌ 总结失败 + 原因”标记经 `PATCH /papers/{id}/summary` 持久化到数据库（强制重新总结失败时标记覆盖旧总结），与会议论文集页行为一致；刷新 / 重新进入详情后失败状态与原因仍可见。
- 点击“❌ 总结失败”卡片主体改为直接打开总结弹窗展示失败详情与“重新总结”入口（原先落到不展示任何总结状态的原文摘要弹窗）。
- 打开总结弹窗时若本地已是失败标记、而服务器仍返回旧总结（例如落库尚未生效），不再用服务器旧内容覆盖本地失败状态。
- 单篇「重新总结」失败时，仍处于打开状态的总结弹窗会立即切换为失败详情展示（原先残留旧总结内容）。

---

## 2026-09-02: 论文全文总结、批量选择重新总结、嵌套主题目录与日报模型下拉

### 论文总结改为基于 PDF 全文（会议论文集 / 主题详情 / 一键总结均生效）
- 后端 `/api/v1/papers/{id}/summarize` 默认先下载论文 PDF（arXiv 摘要页链接自动归一化为 PDF 直链），使用 `pypdf` 抽取全文文本后再调用 LLM，不再只依据标题 + 摘要生成总结。
- 新增 `backend/app/services/pdf_fulltext.py`：带超时与大小上限的流式下载、参考文献/致谢章节截断、空白折叠，抽取文本按 PDF URL 哈希缓存到 `backend/cache/pdf_text/`，重复总结直接复用缓存。
- PDF 缺失/下载失败/扫描版等场景**不再静默降级为摘要总结**：全文模式下后端直接返回总结失败（`success=false`，`code=PDF_NOT_AVAILABLE` / `PDF_FETCH_FAILED`），失败原因写入该论文“总结失败”详情，本次不调用 LLM、不覆盖已有总结；响应成功时附 `content_source=full_text`。超长正文改为“前 75% + 后 25%”截断，保留引言/方法与结论。
- 总结设置面板新增「总结依据」下拉：`PDF 全文（下载后总结）`（默认）/ `仅标题 + 摘要`，通过请求字段 `use_full_text` 控制；内置总结提示词同步说明“正文可能为 PDF 全文抽取文本”。
- `requirements.txt` 新增 `pypdf>=4.0.0`；单测请求显式 `use_full_text: false`，避免测试环境触发真实 PDF 下载。

### 批量重新总结改为“先进入选择模式再执行”（会议论文集页）
- 论文卡片勾选框不再常驻：点击「📋 批量重新总结」后才进入选择模式并显示勾选框，提供「☑️ 全选（全部页）」（分页拉取当前筛选条件下全部论文并勾选）与「✖ 取消」（清空勾选并恢复点击前状态）。
- 「🔄 重新总结选中」在勾选后可用，强制覆盖所选论文（跨页/跨库）；完成后自动退出选择模式并刷新卡片。
- 「🤖 一键总结」保持原语义（只处理未总结/失败论文）；「批量重新总结」按勾选强制覆盖；共用 Worker 池并发逻辑与进度条/取消。
- 主题详情页与会议论文集页交互一致（先进入选择模式再勾选执行）；两页均支持「总结依据」切换。

### 主题目录支持嵌套子文件夹 + 右键菜单关闭修复（themes.html）
- 主题分组新增 `parent_id` 字段：文件夹右键菜单新增「📁 新建子文件夹」，可无限层级；创建子文件夹后自动展开父目录；文件夹删除时级联删除其子文件夹（主题自动移入未分组）。
- 树渲染改为递归：子文件夹按层级缩进显示，点击文件夹会展示其直接主题及所有后代文件夹内主题；“移动到分组”菜单按层级缩进列出所有文件夹。
- 修复右键菜单点击菜单外区域/滚动/窗口缩放/Esc 时不消失的问题（绑定全局关闭事件）。

### arXiv API 连接失败修复（WinError 10054 连接被重置）
- 根因：`.env` 中 `ARXIV_BASE_URL` 使用了明文 `http://export.arxiv.org`，部分网络会对该明文连接直接 RST；日志表现为 `<urlopen error [WinError 10054] 远程主机强迫关闭了一个现有的连接>`。
- `arxiv_service.py` 统一批量获取逻辑：请求按候选地址依次重试（用户配置地址 → 同地址 https 变体 → https://export.arxiv.org/api/query → https://arxiv.org/api/query），429 限流时不打备用节点；错误日志与异常附带具体尝试过的 URL，便于继续排查。
- 新增 `ARXIV_PROXY` 显式代理支持（`ArxivConfig.proxy`，`.env` 中配置如 `http://127.0.0.1:7890`），配置后所有 arXiv 请求固定走该代理；实测本机网络即使 https 直连仍被重置（WinError 10054），开启代理软件并填写 `ARXIV_PROXY` 后即可连通（已用本地 mock arXiv 服务端到端验证：HTTP 200、正确解析论文条目）。
- `.env` / `.env.example` 将 `ARXIV_BASE_URL` 改为 `https://export.arxiv.org/api/query`，并补充 `ARXIV_PROXY` 注释说明。

### 系统配置：AI 每日情报总结模型下拉简化
- 「AI 每日情报总结设置」的总结模型下拉只列出所选 API 配置档案“可选模型列表”中填写的模型（不再提供“默认模型 / 自定义”等选项）；档案未配置模型时给出提示文案。

### 同日补充调整（按用户反馈）
- **批量总结执行引擎抽为共享模块**：新增 `backend/static/batch-summarize.js`，会议论文集页与主题详情页共用同一套实现（并发 Worker 池、进度条、取消、force 语义、失败标记、并发数读写与 localStorage 记忆）；主题详情页的批量总结从“串行 + 300ms”升级为与会议页相同的默认并发 10 执行，并补齐「批量并发数」设置项，两页并发设置互通。
- **批量重新总结入口精简**：会议论文集页不再单独占一整行，改为在「🤖 一键总结」旁边新增一个「📋 批量重新总结」按钮；点击后卡片出现勾选框，按钮就地变为「✖ 取消」，并仅在旁边多出「☑️ 全选（全部页）」「🔄 重新总结选中」两个按钮；再次点击“✖ 取消”瞬间恢复点击前状态。
- **移除「🔄 全部重新总结」**：会议论文集页与主题详情页均删除该按钮及其逻辑（用户不需要该入口；强制覆盖全部论文请改用“批量重新总结 → 全选”）。
- **主题详情页与会议论文集页批量总结交互保持一致**：主题详情页同样改为“一键总结 + 批量重新总结”按钮布局，勾选框仅在进入选择模式后出现，取消为纯前端重绘、无加载闪烁。
- **修复“取消后页面闪一下加载中”**：原实现取消时会触发一次整页网络刷新（出现加载占位）；现改为纯前端内存重绘（合并已更新的总结/主题后直接渲染当前页），无网络请求、无闪烁。
- **主题卡片新标签页打开**：themes.html 点击主题卡片或右键“查看详情”改为 `window.open(..., '_blank')` 在新标签页打开 `theme_detail.html`，当前主题列表页保持不变。
- **文件夹行内「＋」按钮**：每个文件夹（含子文件夹）右侧新增 `＋` 小按钮，点击即“在此文件夹下新建子文件夹”（与右键菜单一致）；修复此前自测中“新建子文件夹跑到同级”的根因 —— 旧后端进程未加载 `parent_id` 支持，重启后端后生效。

---

## 2026-08-26: 论文总结后自动提取、AI 对话与调用可观测性

### 统一论文智能处理流程
- 实际重新总结成功后，后端会使用本次选定的 API 档案和模型自动执行结构化提取，保存元数据、核心问题、实验现象和问题—解决手段，并随后尝试同步至全局知识库；缓存命中不触发该流程。
- `papers` 持久化最近成功总结的 API 档案、供应商和模型名称；历史论文手动重新提取、论文 AI 对话和对话融合总结按“请求显式配置 → 已保存总结配置”选择模型，未找到时明确提示用户配置，避免静默回退到环境变量默认模型。
- 提取任务持久化 `pending`、`completed`、`failed` 及错误信息；“processing”是页面请求期间的临时展示。重新总结接口在实际执行提取时同步返回提取结果。论文提取字段写回与全局知识库发布不是原子事务。

### 交互与用量观测
- 会议论文集与主题详情的论文弹窗统一为“AI 总结 / 提取结果 / AI 对话”三个标签；支持查看、编辑并同步提取结果，围绕论文多轮问答，以及将最近 AI 回复融入并保存总结。
- LLM 用量记录新增场景维度；用量概览按场景汇总并展示当日统计、近期调用与模型汇总，区分论文总结、自动/手动提取、论文对话和对话融合总结。该统计是运行观测缓存，Token 可能为估算值，业务快照缓存与 Provider Token 缓存分开理解。

### 文档与验证
- 更新 `README.md`、`docs/页面功能说明书.md` 和 `docs/系统技术架构与迁移部署手册.md`，说明端到端流程、接口、状态语义、迁移验收和故障检查。
- `backend/tests/test_summary_extraction_flow.py` 覆盖重新总结使用所选模型自动提取、基础提取结果写回，以及缺少已保存总结模型时的手动重提取提示；不覆盖缓存命中、全局发布失败、真实 Provider、跨库迁移和用量文件并发等边界。

---


## 2026-08-24: 跨平台迁移与部署能力补充

### 可移植性与持久化
- `backend/app/config.py` 新增 `ZIAN_RUNTIME_SETTINGS_PATH`，可将系统配置页保存的 API 档案、LLM 设置和提示词从代码目录解耦到独立持久化位置
- Docker Compose 新增 `runtime/` → `/app/runtime` 挂载，并为容器设置 `ZIAN_DB_DIR=/app/db`、`ZIAN_RUNTIME_SETTINGS_PATH=/app/runtime/runtime_settings.json`，容器重建后保留业务数据库和页面运行时配置
- `.env.example` 补充数据目录、运行时配置路径及 LLM 环境变量说明，包含 Windows、Linux/macOS 的路径示例
- `.gitignore` 显式忽略 `runtime/`、`runtime_settings.json` 及 SQLite 备份文件，防止 API Key 和业务数据意外提交

### 文档
- 新增 `docs/系统技术架构与迁移部署手册.md`，说明当前架构、数据/API 配置解耦边界、最小与完整打包范围、首次部署顺序、Docker、macOS、Linux、Windows 部署、备份恢复、升级回滚及验收清单
- `README.md` 的环境配置和 Docker 部署章节补充持久化目录、健康检查与迁移手册入口

### 测试
- `backend/tests/test_config.py` 新增运行时配置路径环境变量覆盖测试

---

## 2026-08-24: 新增全量页面功能说明书

### 文档沉淀
- 新增 `docs/页面功能说明书.md`，覆盖当前 8 个用户页面：仪表盘、会议论文集、主题管理、主题详情、论文检索、实验现象、问题解决和系统配置
- 每个页面均记录访问路径、职责、URL 参数、功能触发控件、操作结果、关联 API、异常/后台状态和页面跳转关系
- 补充公共组件说明（API 客户端、统一弹窗、状态持久化、Markdown/KaTeX 渲染、主题样式）、全局失败处理约定、页面间参数传递和 API 归属对照
- 系统配置部分明确三类定时任务均在加载时通过 `GET /api/v1/scheduler/all` 回填配置，保存时分别调用对应的 POST 调度接口

### 涉及文件
- `docs/页面功能说明书.md` — 新增页面功能与使用说明

---

## 2026-08-22: 大规模系统测试框架建立与修复（191 个测试用例）

### 新增测试框架
- **conftest.py 全局测试夹具**：新建 `backend/tests/conftest.py`，包含会话级临时数据库、自动回滚会话、FastAPI TestClient、样本论文数据、服务实例等完整 fixture 体系
- **autouse `ensure_test_db` 夹具**：解决 `TestClient` 退出时触发 FastAPI lifespan `close_all()` 导致后续测试引擎丢失的问题，在每个测试开始前自动检查并重新初始化测试引擎
- **自动化执行脚本**：新建 `scripts/run_system_tests.sh`，支持 nohup 后台运行、日志时间戳、HTML 覆盖率报告、结果分析摘要

### 测试文件清单（10 个文件，191 个用例）

| 模块 | 测试文件 | 用例数 | 说明 |
|------|---------|--------|------|
| 配置管理 | `test_config.py` | 20 | AppConfig/DatabaseConfig/ArxivConfig/SchedulerConfig 字段验证、边界值、LLM 配置属性 |
| 数据库 | `test_database.py` | 18 | 多引擎管理、FTS5 虚拟表与同步触发器、会话 commit/rollback、库元数据 |
| 异常处理 | `test_exceptions.py` | 20 | 自定义异常类体系、错误码、HTTP 状态码映射、异常处理器、继承关系 |
| 主题标签 | `test_theme_tags.py` | 24 | 多主题分隔符编解码、去重保序、SQL 辅助函数、增删改查 |
| 论文服务 | `test_paper_service.py` | 20 | 搜索（RRF/FTS5 查询构建）、CRUD、统计、按主题检索 |
| 自定义库服务 | `test_library_service.py` | 20 | 库 CRUD、引擎管理、论文增删改查、分页 |
| API 健康检查 | `test_api_health.py` | 11 | 健康检查、文档重定向、OpenAPI schema、CORS、Gzip、异常处理 |
| 论文 API | `test_api_papers.py` | 18 | 搜索/详情/更新/统计/总结状态 HTTP 集成 |
| 自定义库 API | `test_api_libraries.py` | 13 | 库管理/论文管理 HTTP 集成 |
| 主题 API | `test_api_themes.py` | 7 | 主题列表/论文/统计/关联图/重命名 HTTP 集成 |

### 关键修复
- **数据库引擎丢失**：`TestClient` 退出时触发 `lifespan` 的 `shutdown` 事件，调用 `db_manager.close_all()` 清空所有引擎，导致后续测试报 `AttributeError: 'NoneType' object has no attribute 'connect'`
  - 修复：在 `conftest.py` 中添加 `@pytest.fixture(autouse=True) def ensure_test_db()`，每个测试运行前检查 `db_manager.engines` 和 `db_manager._initialized`，若为空则重新调用 `_setup_test_database()` 恢复引擎
- **AppConfig 实例化失败**：`AppConfig` 使用 Pydantic Settings `alias` 映射环境变量，直接通过字段名赋值（如 `AppConfig(llm_provider="openai")`）会触发 `ValidationError`
  - 修复：改用字典解包方式传入 alias 键名：`AppConfig(**{"LLM_PROVIDER": "openai", ...})`
- **API 状态码预期错误**：`test_rename_theme_invalid_name` 预期 HTTP 400，但 Pydantic 验证失败实际返回 422
  - 修复：根据 FastAPI/Pydantic 实际行为修正预期状态码为 422

### 涉及文件
- `backend/tests/conftest.py` — 全局测试夹具（新建）
- `backend/tests/test_config.py` — 配置管理测试（新建）
- `backend/tests/test_database.py` — 数据库管理测试（新建）
- `backend/tests/test_exceptions.py` — 异常处理测试（新建）
- `backend/tests/test_theme_tags.py` — 主题标签工具测试（新建）
- `backend/tests/test_paper_service.py` — 论文服务测试（新建）
- `backend/tests/test_library_service.py` — 自定义库服务测试（新建）
- `backend/tests/test_api_health.py` — API 健康检查测试（新建）
- `backend/tests/test_api_papers.py` — 论文 API 集成测试（新建）
- `backend/tests/test_api_libraries.py` — 自定义库 API 集成测试（新建）
- `backend/tests/test_api_themes.py` — 主题 API 集成测试（新建）
- `scripts/run_system_tests.sh` — 自动化测试执行脚本（新建）
- `README.md` — 更新"运行测试"章节，添加测试覆盖范围明细表

### 试跑验证
- 通过: **191/191**（100%）
- 耗时: 6.23s
- 总覆盖率: 42%（核心模块 `theme_tags.py` 100%、`exceptions.py` 99%、`models/theme.py` 100%、`models/library.py` 100%、`main.py` 95%）
- 日志: `logs/system_test_20260822_132605.log`
- HTML 覆盖率报告: `backend/htmlcov/index.html`

---

## 2026-08-16: 系统配置按钮逐项测试（Item 26 / 第7节）

### 修复
- **测试请求体格式修正**：对齐后端 Pydantic 模型，修复 6 处不匹配：
  - `crawl-schedule` POST: `{hour, minute}` — 旧测试错误发送 `{hour, enabled}`
  - `daily-briefing-schedule` POST: `{hour, minute}` — 旧测试错误发送 `{hour, enabled}`
  - `data-source-check-schedule` POST: `{interval_hours}` — 旧测试错误包含 `enabled`
  - `api-profiles` POST: `models: List[str]` — 旧测试错误使用 `model: str`
  - `prompts/paper-summary` PUT: `{content}` — 旧测试错误使用 `{prompt}`
  - `prompts/paper-summary` GET: 响应字段为 `content` — 旧测试错误读取 `prompt`
- **TestClient 生命周期修正**：改用 `with TestClient(app) as client` 上下文管理器模式，确保 FastAPI lifespan 事件被触发（`init_scheduler()` 等启动逻辑在 lifespan 中执行）

### 测试覆盖（17 个用例）
- **Tab 1 数据采集**（7 项）: T7.1.1 爬虫定时设置 / T7.1.2 不同小时 / T7.1.3 设置+GET验证 / T7.1.4 数据源状态刷新 / T7.1.5 后台任务列表 / T7.1.7 日报定时 / T7.1.8 检测定时
- **Tab 2 API 配置**（4 项）: T7.2.1 创建API档案 / T7.2.3 Provider列表 / T7.2.5 LLM用量 / T7.2.7 提示词保存恢复
- **Tab 3 系统监控**（4 项）: T7.3.1 系统状态(CPU/内存) / T7.3.4 日志列表 / T7.3.5 日志级别过滤 / T7.3.6 CSS语法
- **Tab 4 用户设置**（2 项）: T7.4.1 保存偏好 / T7.4.2 读取验证持久化

### 涉及文件
- `tests/test_system_config.py` — 重写测试脚本，修正全部请求格式
- `scripts/test_system_config.sh` — 执行入口脚本

### 试跑验证
- 通过: 17/17
- 日志：`logs/test_system_config_20260816_002910.log`

## 2026-08-15: 数据库结构确认与查看面板（Item 25 / 第2.7节）

### 新功能
- **`print_schema()` 方法**：`DatabaseManager` 新增方法，返回所有数据库的完整结构信息（表、列、索引、触发器），并在日志中输出摘要
- **`GET /api/v1/system/db-schema` 增强**：API 端点改为调用 `print_schema()`，返回结构包含索引和触发器信息（之前只返回表和列）
- **前端数据库结构查看面板**：系统配置页面 → 系统监控标签 → 新增"数据库结构"面板，展示所有数据库的表结构（列名/类型/非空/主键）、记录数、索引列表、触发器列表
- **`DATABASE_SCHEMA.md` 文档**：新建完整数据库结构文档，记录所有表 DDL、索引、触发器、自定义库差异

### 涉及文件
- `backend/app/core/database.py` — 新增 `print_schema()` 方法
- `backend/app/api/v1/system.py` — `get_db_schema` 端点改为调用 `print_schema()`
- `backend/static/config.html` — 新增数据库结构查看面板 + `loadDbSchema()` 方法
- `docs/DATABASE_SCHEMA.md` — 新建结构文档
- `tests/test_db_schema.py` — 新增测试脚本（6 个用例）
- `scripts/test_db_schema.sh` — 执行入口脚本

### 试跑验证
- T2.7.1 API 返回 1 个数据库（arxiv: 8 表, 11 索引, 3 触发器）✓
- T2.7.2 papers 表基础字段完整 ✓
- T2.7.3 FTS5 虚拟表 + 同步触发器（papers_fts_ai/ad/au）✓
- T2.7.4 索引完整（idx_papers_year/theme/title）✓
- T2.7.5 代码 DDL 与实际结构对比一致 ✓
- 通过: 6/6
- 日志：`logs/test_db_schema_20260815_231756.log`

## 2026-08-15: 自定义库编辑功能测试与预设库保护（Item 24 / 第2.1节）

### 新功能
- **预设库 403 保护**：PUT `/api/v1/custom-libraries/{lib_id}` 和 DELETE 端点增加校验——如果 `lib_id` 为预设会议库（arxiv/cvpr 等），返回 HTTP 403 而非 404，明确区分"不允许修改"和"不存在"
- **`is_custom` 字段**：`LibraryService.get_libraries()` 返回的自定义库标记 `is_custom: True`；`DatabaseManager.get_libraries()` 返回的预设库标记 `is_custom: False`，前端据此控制右键菜单和编辑按钮显示

### 涉及文件
- `backend/app/api/v1/custom_libraries.py` — `update_library`、`delete_library` 增加预设库 403 保护
- `backend/app/services/library_service.py` — `get_libraries()` 增加 `is_custom: True`
- `backend/app/core/database.py` — `get_libraries()` 增加 `is_custom: False`
- `tests/test_custom_lib_edit.py` — 新增端到端测试脚本（14 个用例）
- `scripts/test_custom_lib_edit.sh` — 执行入口脚本

### 试跑验证
- T2.1.1 重命名自定义库 ✓ | T2.1.2 编辑论文标题 ✓ | T2.1.3 编辑PDF链接 ✓
- T2.1.4 编辑论文年份 ✓ | T2.1.5 编辑主题标签 ✓ | T2.1.6 取消编辑不变 ✓
- T2.1.7 编辑后持久化 ✓ | T2.2.1 预设库重命名403 ✓ | T2.2.2 预设库删除403 ✓
- T2.2.3 自定义库API重命名 ✓ | T2.2.4 is_custom字段 ✓ | API编辑论文 ✓
- 通过: 14/14
- 日志：`logs/test_custom_lib_edit_20260815_231237.log`

## 2026-08-15: 年份选择功能动态化与 2025 论文验证（Item 23）

### 新功能
- **前端年份列表动态化**：`conferences.html` 的 `renderConferences()` 新增从后端 `GET /api/v1/papers/libraries` 获取实际可用年份，与硬编码年份合并去重后更新 `CONF_CONFIG`，确保新增年份（如 2027）自动出现在年份选择器中
- **新增 API 客户端方法**：`api.papers.getLibraries()` 调用后端获取所有论文库及其可用年份

### 验证结果
- arxiv 数据库已有 2025 年论文 257 篇，2026 年 64487 篇
- 后端 `get_libraries()` 正确返回 `years=[2026, 2025, 2024, 2023, 2022, 2021, 2020]`
- `GET /api/v1/papers/search?conference=arxiv&year=2025` 正确返回 2025 年论文
- 年份过滤逻辑（`WHERE year = :year`）验证通过，返回论文年份均为 2025
- 前端 `CONF_CONFIG.arxiv.years` 已包含 2025 和 2026

### 涉及文件
- `backend/static/api-client.js` — 新增 `papers.getLibraries()`
- `backend/static/conferences.html` — `renderConferences()` 新增动态年份更新逻辑
- `tests/test_year_filter.py` — 新增年份筛选测试脚本

## 2026-08-15: 主题关联分析接入真实数据（Item 22）

### 新功能
- **主题关联图数据 API**：新增 `GET /api/v1/themes/relationships` 端点，基于论文 theme 字段的真实共现数据计算主题间关联度
- **后端共现统计算法**：`theme_service.py` 新增 `get_theme_relationships()` 方法，扫描所有论文的 theme 字段（`|` 分隔多值），统计两两主题共现次数，归一化为 0-1 关联强度
- **前端关系图接入真实数据**：`themes.html` 的 `initThemeRelationChart()` 从 `Math.random()` 随机数据改为调用后端 API，节点大小与论文数成正比，边宽度与关联强度成正比

### 设计要点
- 共现统计使用 `itertools.combinations` 保证有序对，避免重复计数
- 边按共现次数降序排列，限制最多返回 200 条避免图过于密集
- 有边时过滤孤立节点减少视觉噪声；无边时保留所有节点展示主题分布
- 前端 tooltip 展示节点论文数、边的共现次数和关联强度百分比
- 加载中/无数据/错误状态均有对应 UI 提示

### 涉及文件
- `backend/app/models/theme.py` — 新增 `ThemeRelationshipNode`、`ThemeRelationshipLink`、`ThemeRelationshipGraph` 模型
- `backend/app/services/theme_service.py` — 新增 `get_theme_relationships()` 方法
- `backend/app/api/v1/themes.py` — 新增 `GET /themes/relationships` 端点
- `backend/static/api-client.js` — 新增 `api.themes.getRelationships()`
- `backend/static/themes.html` — `initThemeRelationChart()` 改为 async + 真实 API 调用
- `tests/test_theme_relationships.py` — 新增测试脚本

### 试跑验证
- Service 层：返回 5 个节点（5 个主题），0 条边（当前数据库每篇论文只有一个主题，无共现）
- API 层：HTTP 200，success=True，返回合法的 nodes/links 结构
- 日志：`tests/test_theme_relationships.py` 输出

## 2026-08-15: 仪表盘逻辑梳理和改动（Item 21）

### 新功能
- **仪表盘统计缓存（TTL 5 分钟）**：`dashboard_service.py` 新增内存缓存，避免每次打开页面都全表扫描；在论文保存、总结更新、主题变更时自动清除缓存
- **仪表盘热门主题排序依据说明**：前端在主题预览区域添加排序依据提示文字

### Bug 修复
- `theme_service.py:117`：`current_year = 2024` 硬编码改为 `datetime.now().year`，修复"近期"论文计算年份不随时间滚动的问题
- `daily_briefing_service.py`：Hacker News 200 条 story 详情从串行改为并发（20 线程 `ThreadPoolExecutor`），大幅减少日报生成中 HN 抓取耗时

### 涉及文件
- `backend/app/services/dashboard_service.py` — 新增 `_CACHE_TTL_SECONDS`、`overview(use_cache)` 缓存逻辑、`invalidate_cache()` 方法
- `backend/app/services/theme_service.py` — `current_year` 改为动态获取
- `backend/app/services/daily_briefing_service.py` — `_fetch_hacker_news` 并发化，新增 `_fetch_hn_stories_concurrent`
- `backend/app/services/arxiv_service.py` — `save_papers` 后调用 `DashboardService.invalidate_cache()`
- `backend/app/services/paper_service.py` — `update_paper_summary`/`update_paper_theme` 后调用 `DashboardService.invalidate_cache()`
- `backend/static/index.html` — 热门主题预览区域添加排序依据说明

### 试跑验证
- `GET /api/v1/dashboard/overview` 第一次 4.9ms → 第二次 1.8ms（缓存命中）
- `theme_service.get_theme_statistics('deep learning')` 正常返回
- 日志：`/tmp/zian_dashboard_test.log`

## 2026-08-13: 现象/解决方案与论文检索结合（Item 20）

### 新功能
- **论文检索结果增加提取标签**：搜索结果卡片异步加载关联的现象和解决方案标签（🔬 N 个相关现象 / 💡 N 个解决方案），点击跳转到对应页面并自动筛选
- **新增后端端点 `GET /api/v1/extraction/by-paper/{paper_id}`**：返回论文关联的所有实验现象和问题-解决方案
- **现象/解决方案页面支持 `highlight_paper` URL 参数**：从论文检索页跳转后自动筛选关联记录

### Bug 修复
- `solutions.html`：`marked.setOptions` 的 `sanitize` 从 `false` 改为 `true`，修复 XSS 风险
- `solutions.html` / `phenomena.html`：`highlightKeywords()` 增加正则特殊字符转义，修复正则注入风险
- `phenomena.html`：搜索改为后端过滤（`getPhenomena(search)`），不再全量拉取后前端过滤
- `api-client.js`：`getPhenomena()` 方法增加可选 `search` 参数，支持后端搜索

### 涉及文件
- `backend/app/models/extraction.py` — 新增 `PaperExtractionSummary`、`PaperPhenomenonBrief`、`PaperSolutionBrief` 模型
- `backend/app/services/extraction_service.py` — 新增 `get_by_paper_id()` 方法
- `backend/app/api/v1/extraction.py` — 新增 `GET /by-paper/{paper_id}` 端点
- `backend/static/api-client.js` — 新增 `getByPaperId()`，更新 `getPhenomena()` 支持搜索
- `backend/static/search.html` — 搜索结果卡片增加提取标签
- `backend/static/phenomena.html` — 修复正则注入、搜索改后端过滤、支持 highlight_paper
- `backend/static/solutions.html` — 修复 XSS 和正则注入、支持 highlight_paper

### 试跑验证
- `GET /extraction/by-paper/test123` → 返回空结果（正常）
- `GET /extraction/phenomena?search=test` → 后端过滤正常
- 日志：`logs/test_extraction_api_*.log`

## 2026-08-12: 一键总结并发重构（Worker 池模式）

### 性能优化
- `doBatchSummarize` 从串行 `await` 循环重构为 **Worker 池并发调度**模式
  - 多个 worker 共享游标 `nextIndex`，每个 worker 串行处理自己取到的论文，worker 之间并行执行
  - 相比"一次性起 N 个 Promise.all"，worker 池能保证任意时刻同时在途的请求数恒定为 concurrency，处理快的 worker 自动取下一篇
- 并发数默认 **10**，可在会议页面「总结设置」面板的「批量并发数」输入框中调整（范围 1–20）
- 并发数通过 `localStorage` 持久化（key: `zian_summary_concurrency`），页面刷新后自动恢复
- 并发数自动限制为不超过待处理论文总数，避免空转

### 取消逻辑
- 取消按钮在并发模式下能正确中止所有 worker
- 每个 worker 循环顶部检查 `isCancelled` 标志，已发出的在途请求完成后即停止取下一篇
- 取消后进度条显示已完成数量和成功/失败统计

### 缓存绕过
- 对「总结失败」的论文重试时自动设置 `force: true`
- 绕过后端「已有总结直接返回缓存」分支，确保真正重新调用 LLM

### 状态同步
- `processOnePaper` 成功后同步更新 `window.papersData[paper.id].summary`、`window.paperSummaries`、`window.paperFailed`
- 避免翻页/重渲染时卡片回退为旧的失败状态
- 实时更新卡片总结徽章与主题标签

### 试跑脚本
- 新增 `scripts/test_batch_summarize.py`：模拟前端 Worker 池逻辑，支持 `--concurrency`/`--size`/`--conference`/`--force` 参数，带 `tqdm` 进度条，日志写入 `logs/`
- 新增 `scripts/run_batch_summarize_test.sh`：nohup 后台执行入口，自动创建日志目录并输出 PID
- 试跑验证：2 篇论文并发总结（缓存模式 0s / force 模式 67s+120s），并发逻辑正常

---

## 2026-08-11: 修复会议论文集一键总结失败状态不刷新 & 增强自定义论文库编辑

### 问题修复
- 修复"一键总结"点击后显示成功，但失败论文卡片仍显示"❌ 总结失败"的问题
- 新增 `isFailedSummaryText` 辅助函数，在循环内按论文状态动态设置 `force: true`
- 同步全局状态到 `regenerateSummary`、`saveSummary`、`updateCardFailedStatus`

### 功能增强
- 自定义论文库支持编辑论文详情
- 非自定义库的会议名称不可编辑，仅自定义库显示"✏️ 编辑"按钮
- 所有共享 JS 版本号统一升级至 `?v=20260811-1`

---

## 2026-08-09: 全面修复前后端 API 调用与补全后端接口

### 后端新增
- 新增 `custom_libraries` 模块（模型/服务/路由）
- 补齐 `extraction` 模块的现象/方案 CRUD 与合并接口
- `api-client.js` 大幅扩充

### 前端修复
- 所有直接 `fetch` 调用统一替换为 `api-client.js` 封装方法
- `apiRequest` 改进错误处理
