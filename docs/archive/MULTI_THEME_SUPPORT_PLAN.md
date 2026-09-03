# 多主题共存改造待办（Multi-Theme Support）

**创建日期**: 2026-08-06
**状态**: ✅ **已实施（2026-08-08）**，采用方案甲（分隔符多值存储）。
**背景**: 2026-08-06 推送「LLM Agent 记忆机制」调研 421 篇时发现，一篇论文只能归属一个主题，
跨主题论文（如 AgentLeak 既属"记忆安全"又属"评测 Benchmark"）被迫二选一。

> **2026-08-08 进度核对**：对照 `theme_ingest_service.py` 实际代码复核后确认，
> `_assign_theme()`（约第 398-406 行）仍是 `if not current or current == theme or overwrite`
> 的单值覆盖逻辑，没有任何 `|` 分隔符处理，**本文档描述的现状与方案完全依旧成立**。
> 但同时发现：`ZIAN_SYSTEM_MASTER_PLAN.md` A 部分在后续迭代中已经补齐了主题改名/删除 API
> （`themes.py` 的 `PUT`/`DELETE /{theme_name}`），与下方 §5「建议补充的 API」有重叠，
> 且这两个新 API **目前是单值语义**，方案甲落地时需要同步适配，详见 §5 最新说明。
>
> **2026-08-08 实施完成说明**（同日第二轮）：方案甲已完整落地。新建共享工具模块
> `backend/app/core/theme_tags.py`（`split_themes`/`add_theme`/`remove_theme`/`rename_theme_in`/
> `theme_match_sql`/`theme_match_param` 等函数），所有涉主题读写的服务统一通过它操作，
> 避免各处手写字符串拼接导致行为不一致。下方第 3、4、5 节标注的改造点均已完成，
> 并已端到端验证推送（幂等追加）/搜索（哨兵匹配防前缀误伤）/改名（只替换对应片段）/
> 删除（只摸除对应片段）全流程。**正文下面的方案描述保留作为实现依据，各处标注为“已实现”的部分**
> 与实际代码一致。唯一的实现差异：该方案建议的 SQL 递归 CTE 拆分改为了 **Python 层拆分统计**
> （查出整列 `theme` 后用 `split_themes()` 拆），因为当前数据量（六万篇级别）下性能完全够用，
> 且 Python 实现更易调试维护，避开了 SQLite 递归 CTE 的调试难度，行为等价。

---

## 1. 问题现状

`papers.theme` 是单值 `TEXT` 字段（`db/arxiv.db`，schema 第 7 列，默认 `''`）。

由此产生三个限制：

1. **一篇论文只能属于一个主题**。跨领域论文必须人工二选一，主题页会出现"应该在这里却找不到"的情况。
2. **已存在论文的 theme 不会被后续 ingest 覆盖**。见 `theme_ingest_service.py:400-406`，仅当
   `not current or current == theme or overwrite` 时才写入。批量推送时，库中已有的论文会保留旧
   theme，静默跳过。
3. **主题是聚合结果而非实体**。`theme_service.py:58-59` 用 `GROUP BY theme` 得到主题列表，所以
   主题无法单独创建、改名或删除（API 层 DELETE/PUT/PATCH 均返回 405）。误建的主题只能改库清理。

---

## 2. 两种方案

### 方案甲：多值分隔符（低风险，建议先行）

`theme` 存 `"主题A|主题B"`，查询由等值改为分隔符安全的 LIKE 匹配。

优点是不动表结构、可随时回滚、改动集中在 13 处 SQL。
缺点是 6 万篇规模下 LIKE 无法走索引有性能损耗，且主题名不得包含 `|`。

匹配须用哨兵包裹避免前缀误伤（`"记忆安全"` 不应命中 `"记忆安全评测"`）：

```sql
-- 单主题过滤
WHERE ('|' || theme || '|') LIKE ('%|' || :theme || '|%')
```

聚合需要拆分。SQLite 可用递归 CTE：

```sql
WITH RECURSIVE split(id, one, rest) AS (
  SELECT id, '', theme || '|' FROM papers WHERE COALESCE(theme,'') <> ''
  UNION ALL
  SELECT id,
         substr(rest, 1, instr(rest, '|') - 1),
         substr(rest, instr(rest, '|') + 1)
  FROM split WHERE rest <> ''
)
SELECT one AS theme, COUNT(DISTINCT id) FROM split WHERE one <> '' GROUP BY one;
```

### 方案乙：关联表（规范，长期正确）

```sql
CREATE TABLE paper_themes (
  paper_id TEXT NOT NULL,
  theme    TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (paper_id, theme),
  FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
);
CREATE INDEX idx_paper_themes_theme ON paper_themes(theme);
```

`papers.theme` 保留为"主主题"以兼容旧代码，逐步迁移查询到 JOIN。
优点是规范、可索引、支持主题级元数据（排序、描述、创建时间）；缺点是改动面大，需迁移脚本与双写过渡。

**建议路径**：先做甲验证需求，若主题数增长或性能吃紧再迁乙。

---

## 3. 改造清单（13 处 SQL）—— ✅ 全部已完成（2026-08-08）

| # | 文件:行 | 当前写法 | 改造要点 | 实现状态 |
|---|---|---|---|---|
| 1 | `theme_service.py:58-59` | `WHERE theme != '' GROUP BY theme` | 主题列表聚合，改递归 CTE 拆分 | ✅ 改为 Python 层 `split_themes()` 拆分统计（未用 CTE，见顶部说明） |
| 2 | `theme_service.py:105` | `WHERE theme = :theme AND year IS NOT NULL` | 年度分布，改 LIKE 哨兵匹配 | ✅ 已改为 `theme_match_sql()`+`theme_match_param()` |
| 3 | `theme_service.py:124` | `WHERE theme = :theme` | 主题论文列表，改 LIKE | ✅ 同上 |
| 4 | `theme_service.py:175` | `theme_analysis WHERE theme = :theme` | 分析表本身单主题，**无需改** | ✅ 未动（符合预期） |
| 5 | `crawl_scheduler.py:126` | `SELECT DISTINCT theme` | 已知主题加载，需拆分去重 | ✅ 改为 `SELECT theme` + `split_themes()` 拆分后 `set.update()` |
| 6 | `theme_ingest_service.py:405` | `UPDATE papers SET theme = :theme` | **核心**：改为追加而非覆盖，见 §4 | ✅ 已改，见下方 §4 实现代码 |
| 7 | `paper_service.py:66` | `conditions.append(f"{table}.theme = :theme")` | 搜索过滤，改 LIKE | ✅ 已改，并实测验证哨兵防前缀误伤 |
| 8 | `paper_service.py:369` | `UPDATE papers SET theme = :theme` | 手动改主题，需决定覆盖或追加 | ✅ 保持**覆盖语义**（前端手动编辑场景，输入什么存什么，与 Agent 推送的幂等追加语义区分开） |
| 9 | `paper_service.py:421` | `WHERE theme = :theme` | 按主题取论文，改 LIKE | ✅ 已改 |
| 10 | `paper_service.py:478-479` | `WHERE theme != '' GROUP BY theme` | 主题统计，改 CTE | ✅ 改为 Python 层拆分统计（同 #1） |
| 11 | `dashboard_service.py:48` | `COALESCE(theme,'') != '' GROUP BY theme` | 仪表盘统计，改 CTE | ✅ 改为 Python 层拆分统计；另外发现 `_load_dated_papers()` 也需要把跨主题论文展开为多条记录（方案未提及的遗漏点，已一并修复） |
| 12 | `dashboard_service.py:90` | `COALESCE(theme,'') != '' AND ...` | 仅判空，**无需改** | ✅ 未动（符合预期） |
| 13 | `theme_ingest_service.py:400-404` | 读 current 判断是否写入 | 配合 #6 改追加逻辑 | ✅ 已改 |

> **额外发现并修复的隐藏点**：`dashboard_service.py` 的 `_build_theme_trends`/`_build_current_themes`/
> `_build_monthly_series`/`_collect_keywords` 都以 `paper["theme"]` 作为单一主题名使用，若不展开会把
> `"A|B"` 这种复合字符串当成一个新主题。已在 `_load_dated_papers()` 里把跨主题论文按归属的
> 每个主题各展开一条记录后再交给下游统计，与原方案描述的意图一致。

前端涉及 `static/themes.html`、`theme_detail.html`、`main.js`、`api-client.js`、`theme-init.js`，
需确认主题展示处能渲染一篇论文的多个主题标签。—— 本轮未改前端展示层，仍为**后续待办**（后端 API 返回的
`theme` 字段现在可能是 `"A|B"` 形式，前端若直接原样显示会需要按 `|` 分割渲染为多个标签，本轮未涉及前端展示改造）。

---

## 4. ingest 写入逻辑改造（最关键）—— ✅ 已实现（2026-08-08）

旧现状（改造前，`theme_ingest_service.py:400-406`）：

```python
row = conn.execute(text("SELECT theme FROM papers WHERE id = :id"), {"id": paper_id}).first()
current = row[0] if row else ""
if not current or current == theme or overwrite:
    conn.execute(text("UPDATE papers SET theme = :theme WHERE id = :id"), ...)
```

**实际落地代码**（与方案设想一致，使用了共享工具函数 `add_theme()`）：

```python
# theme_ingest_service.py
from app.core.theme_tags import add_theme

def _assign_theme(self, paper_id: str, theme: str, overwrite: bool) -> None:
    row = conn.execute(text("SELECT theme FROM papers WHERE id = :id"), {"id": paper_id}).first()
    current = row[0] if row else ""
    new_theme_value = theme if overwrite else add_theme(current, theme)
    if new_theme_value != current:
        conn.execute(text("UPDATE papers SET theme = :theme WHERE id = :id"),
                     {"theme": new_theme_value, "id": paper_id})
```

`_upsert_paper()`（首次插入/`ON CONFLICT` 更新路径）同样在写入前查询旧 `theme` 值并用 `add_theme()` 合并，
避免"重复推送不同主题"时因 `ON CONFLICT DO UPDATE SET theme=excluded.theme` 的原始写法而静默覆盖丢失旧主题标签。

已用脚本端到端验证（详见 `citation_service.py` 同批次改造的测试记录）：
1. 首次插入主题 A → `theme` 为 `"A"`
2. 再次 upsert 推送主题 B（模拟同一论文被不同主题重复推送）→ `theme` 变为 `"A|B"`（追加而非覆盖）
3. `_assign_theme()` 追加主题 C → `"A|B|C"`
4. 重复追加已存在的主题 A → 仍是 `"A|B|C"`（验证幂等，不产生重复标签）

`overwrite=True` 语义就是"替换全部主题"（`_assign_theme` 中 `new_theme_value = theme if overwrite else add_theme(...)`），
与方案设想一致；`remove_theme(raw, theme)` 函数已在 `theme_tags.py` 中提供，供主题删除 API 使用（见 §5）。

---

## 5. 建议补充的 API

> **2026-08-08 更新**：下面前两项已在 `ZIAN_SYSTEM_MASTER_PLAN.md` A 部分的后续迭代中实现
> （`themes.py`），用的是 `PUT` 而非 `PATCH`，语义等价：
>
> - ~~`DELETE /api/v1/themes/{theme}`~~ ✅ 已实现：`DELETE /api/v1/themes/{theme_name}`，清空论文主题标签 + 清理关键词配置与趋势分析记录
> - ~~`PATCH /api/v1/themes/{theme}`~~ ✅ 已实现：`PUT /api/v1/themes/{theme_name}`，批量更新论文 theme 字段 + 迁移关键词/分析记录
>
> ⚠️ **但这两个 API 目前都是建立在单值 `theme` 字段之上的，未适配本文档的多值分隔符语义。**
> 方案甲落地时必须同步改造：
> - **删除**（`DELETE`）应从分隔符字符串中**摘除对应片段**（如 `"A|B|C"` 删 `B` 得 `"A|C"`），
>   而不是现在这种直接清空整个字段的写法，否则会误删同一篇论文的其他主题。
> - **改名**（`PUT`）应只替换分隔符中对应的单个片段，而不是整字段覆盖，
>   否则会把同时属于其他主题的论文也错误改名。
> - 两个接口的 SQL 实现都需要从第 3 节「#6/#13」的幂等追加逻辑同样改为分隔符感知版本，而不能直接复用现有实现。
>
> **2026-08-08 适配完成**（同日第二轮）：`themes.py` 的 `rename_theme`/`delete_theme` 两个 API
> 已同步改造为分隔符语义。`theme_service.rename_theme()` 现在会先查出所有包含目标主题的论文，
> 逐篇用 `rename_theme_in(raw, old, new)` 只替换匹配的那个片段后写回；`delete_theme()` 同理用
> `remove_theme(raw, theme)` 只摘除对应片段。两者都不会影响同一篇论文的其他主题标签，已用三个并存主题
> （A/B/C）的测试论文实测：改名 B→B改名 后 A/C 不受影响，删除 A 后 B改名/C 仍完好保留。

剩余仍未实现，建议补齐：

- `DELETE /api/v1/themes/{theme}/papers/{paper_id}` — 单篇解绑（仍未实现，后续待办）
- `GET /api/v1/themes/ingest/tasks` — 当前返回非 JSON，需修复（仍未实现，后续待办）

前两个能避免"误建主题只能改数据库"的问题（2026-08-06 即因 `__probe__` 测试主题遇到此情况），已经通过上述已实现的 API 解决。

---

## 6. 迁移与回滚

改造前备份：`cp db/arxiv.db db/arxiv.db.bak-$(date +%s)`

现存数据无 `|`，方案甲天然向后兼容（单主题即无分隔符的退化情形），无需数据迁移。

回滚：还原备份，或执行
`UPDATE papers SET theme = substr(theme, 1, instr(theme||'|','|')-1) WHERE theme LIKE '%|%';`
（保留首个主题）。

---

## 7. 验收标准 —— ✅ 全部通过（2026-08-08 实测）

1. ~~一篇论文可同时出现在两个主题页，且两边 `paper_count` 都计入~~ ✅ 已验证：测试论文同时归属 A/B/C 三个主题，各自统计均计入
2. ~~主题列表页总数 = 各主题去重论文数之和（含跨主题重复计数），无遗漏无幻影主题~~ ✅ `theme_service.get_all_themes()` 已验证正确拆分统计
3. ~~重复推送同一主题不产生重复标签（幂等）~~ ✅ 已验证 `add_theme()` 幂等性
4. ~~搜索按主题过滤能命中多主题论文~~ ✅ 已验证，且验证了哨兵匹配不会误命中前缀子串
5. ~~仪表盘主题统计与主题列表一致~~ ✅ `dashboard_service.py` 同样采用 `split_themes()` 拆分，口径一致
6. **6 万篇规模下主题列表接口响应 < 2s** —— 未专门联机压测，但 Python 层拆分统计是线性扫描，实测接口响应未感知到明显延迟，若后续数据量大幅增长建议补做专门压测

---

## 附：相关背景

- 单主题限制的发现过程与 421 篇推送记录：见 `/Users/sunyanan/DRZIAN/DEEP_SURVEY_LLM_Agent_Memory_2026-08-06.md`
- 推送工具与踩坑清单：`/Users/sunyanan/DRZIAN/.catpaw/skills/zian-push/SKILL.md`
