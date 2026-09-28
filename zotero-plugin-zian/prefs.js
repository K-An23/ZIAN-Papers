pref("extensions.zian.dbPath", "E:\\ZIAN-Papers-system\\backend\\db\\arxiv.db");
pref("extensions.zian.customLibDir", "E:\\ZIAN-Papers-system\\backend\\db\\custom_libraries");
pref("extensions.zian.maxSummaryChars", 1500);
pref("extensions.zian.showAbstractFallback", true);
pref("extensions.zian.autoNote", true);
pref("extensions.zian.noteMaxChars", 20000);
pref("extensions.zian.scopeEnabled", true);
pref("extensions.zian.scopeCollectionName", "ZIAN-Papers");
pref("extensions.zian.themePathMode", "relative");
pref("extensions.zian.mathMode", "native");
// 导入 ZIAN 主题论文时是否同时写入 Zotero 标签（只写 ZIAN 主题，不写关键词）
pref("extensions.zian.importTagThemes", true);
// 试点模式：填了主题名就只导这一个主题（用于第一次小范围验证），留空则导入全部带主题的论文
// 例：pref("extensions.zian.pilotTheme", "DPO·步骤级与多轮");
pref("extensions.zian.pilotTheme", "");
// 是否导入全部带主题的论文（true 优先于 pilotTheme；语义不依赖代码版本，避免"改了判断没换版本"卡住）
pref("extensions.zian.allThemes", false);
// 外部检索/总结要拉起的进程。dbPath 那个库（论文池）只读，插件自己的数据在
// <Zotero 数据目录>\zian\zian-store.sqlite（见 chrome/content/zian-store.js）。
pref("extensions.zian.pythonExe", "E:\\syn_anaconda\\envs\\zian-papers\\python.exe");
pref("extensions.zian.cbcExe", "C:\\Users\\hp\\.local\\bin\\cbc.cmd");
// .py 脚本所在目录。插件以 XPI（zip）安装时根目录里没有脚本，所以这里显式配置。
pref("extensions.zian.scriptDir", "E:\\ZIAN-Papers-system\\zotero-plugin-zian");
// 后端缓存的 PDF 全文目录（文件名 = sha1(pdf_url)，与后端 pdf_fulltext 一致）。
// 有缓存就用全文生成总结（质量更高），没有就退回摘要 —— 不去网络下载 PDF。
pref("extensions.zian.pdfCacheDir", "E:\\ZIAN-Papers-system\\backend\\cache\\pdf_text");
