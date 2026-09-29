pref("extensions.zian.dbPath", "E:\\ZIAN-Papers-system\\backend\\db\\arxiv.db");
pref("extensions.zian.customLibDir", "E:\\ZIAN-Papers-system\\backend\\db\\custom_libraries");
// 笔记长度上限（面板不再渲染总结正文，所以没有"面板截断"那一档了）
pref("extensions.zian.noteMaxChars", 20000);
// 打开论文时自动把总结/主题写成子笔记（内容没变则不重写）
pref("extensions.zian.autoNote", true);
pref("extensions.zian.scopeEnabled", true);
pref("extensions.zian.scopeCollectionName", "ZIAN-Papers");
pref("extensions.zian.themePathMode", "relative");
pref("extensions.zian.mathMode", "native");
// 批量 AI 总结的并行数（走 cbc 时同时跑几个进程；上限 10，太高会一起排队/撞限流反而更慢）
pref("extensions.zian.batchParallel", 4);
// AI 系统提示词：留空 = 用代码里的内置默认（设置窗口里可以「填入内置默认」再改）。
// 改这里等同于在「ZIAN：设置 → AI 提示词」里改（同一批 pref）。
pref("extensions.zian.summaryPrompt", "");
pref("extensions.zian.themePrompt", "");
// 保留每次调用发给 cbc 的完整提示词文件（含论文全文，默认关；排查时才开）
pref("extensions.zian.keepPrompt", false);
// AI 模型与推理强度。实测（2026-09-29）：cbc 不指定 --model 时用 hy4-preview-f，
// 而 deepseek-v4.1-flash 快约 3 倍、思考少一个量级；effort 留空 = 用 cbc 自己的默认。
pref("extensions.zian.cbcModel", "deepseek-v4.1-flash");
pref("extensions.zian.cbcEffort", "");
// 一次性开关：onceProbeModel=true 时启动后用当前设置真跑一次最小调用（花 1 次额度），
// 把"实际用的模型 + 思考 token 数"写进诊断。设置窗口里也有同名按钮。
// 外部检索/总结要拉起的进程。dbPath 那个库（论文池）只读，插件自己的数据在
// <Zotero 数据目录>\zian\zian-store.sqlite（见 chrome/content/zian-store.js）。
pref("extensions.zian.pythonExe", "E:\\syn_anaconda\\envs\\zian-papers\\python.exe");
pref("extensions.zian.cbcExe", "C:\\Users\\hp\\.local\\bin\\cbc.cmd");
// .py 脚本所在目录。插件以 XPI（zip）安装时根目录里没有脚本，所以这里显式配置。
pref("extensions.zian.scriptDir", "E:\\ZIAN-Papers-system\\zotero-plugin-zian");
// 「推送清单」路径（WorkBuddy 的文献调研结果 → Zotero 的投递点）。
// 协议见 E:\DRZIAN\docs\zian-push-migration\DECISION_推送改投Zotero_2026-09-29.md：
// 对方写这个 JSON（临时文件 + 原子替换），插件每 60 秒比对 mtime，有新内容就自动落库
// （建条目 / 建主题文件夹 / 写自有库），并写同目录的 zian-intake-result.json 作回执。
// 留空 = 用插件数据目录下的 zian/zian-intake.json（见 zian-intake.js 的 manifestPath）。
pref("extensions.zian.intakePath", "D:\\zotero_data\\zian\\zian-intake.json");
// 后端缓存的 PDF 全文目录（文件名 = sha1(pdf_url)，与后端 pdf_fulltext 一致）。
// 有缓存就用全文生成总结（质量更高），没有就退回摘要 —— 不去网络下载 PDF。
pref("extensions.zian.pdfCacheDir", "E:\\ZIAN-Papers-system\\backend\\cache\\pdf_text");
