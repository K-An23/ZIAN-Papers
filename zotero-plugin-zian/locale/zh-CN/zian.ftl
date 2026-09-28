# ZIAN-Papers 插件界面文案（简体中文）

# 侧栏区块标题：Zotero 把这个消息当**普通文本**塞进区块标题，所以这样写是对的
zian-pane-header = ZIAN-Papers

# ⚠️ 右侧竖栏那个图标的名字**必须写成 .tooltiptext 属性**
# （Zotero 自己的都没有例外：`sidenav-info =` 换行缩进 `.tooltiptext = { pane-info }`）。
# 写成普通消息（原先的 `zian-pane-sidenav = ZIAN-Papers：AI 总结与主题详情`）时，
# Fluent 会把文字当作元素文本 → 图标旁边就多出一段字；
# 其他图标的名称只在鼠标悬停时出现，正因为它们写对了属性。实测症状正是"倒数第二个图标旁边有字"。
zian-pane-sidenav =
    .tooltiptext = ZIAN-Papers

# 注：原有三条 zian-info-*（Info 栏原生可编辑行的标签）随那三行一起删除了：
# 用户要求"信息部分按 Zotero 原样、只在下面的面板里改"。
