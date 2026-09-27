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
// 写 ZIAN 库的总开关。默认 false：写权威源数据必须用户显式打开。
// 打开后仍有三道闸门：ZIAN 后端在跑就拒绝、本会话首次写入前自动备份、写前必须预览确认。
pref("extensions.zian.writeEnabled", false);
