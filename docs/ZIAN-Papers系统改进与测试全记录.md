# ZIAN-Papers 系统改进与测试全记录（外部 skill 调研部分）

> 本文档整理自 2026-08-06 至 2026-08-09 的会话内容，涵盖外部 skill 调研、X 抓取可行性实测、引用数查询方案、论文自动复现按钮可行性验证四个主题。内容按用户要求保留原始表述，未做精炼压缩。

---

## 主题一：morning-briefing skill 打分规则拆解

先说一个重要发现：这个 skill 在本机跑不了。它依赖 `/app/skills/catclaw-search/scripts/catclaw_search.py`，这是 CatClaw 云端环境的路径，本机没有，全盘搜索也找不到。所以它不能直接拿来用。

但它的价值不在于能不能跑，而在于它的设计思路——尤其是打分规则，这部分可以直接抄进 ZIAN 系统。

它的打分表是这样的（这正是 ZIAN 系统里完全缺失的东西）：

```text
多个引擎同时返回（每多一个 +1）        +1 ~ +4
发布时间在今日/近 12h 内                  +3
发布时间在近 24h 内                       +1
来源权威（官方博客/TechCrunch/36氪/InfoQ） +3
来源媒体（虎嗅/少数派/OSChina/The Verge）  +2
标题含具体版本/数字/公司名（信息密度高）    +1
无发布时间/明显陈旧                       -2
```

去重规则：同 URL 去重，标题相似度大于 80% 保留分高的那条。

这里有个很值得借鉴的思路：「多个引擎同时返回就加分」。这是一种交叉验证——如果一条新闻被多个独立信源同时报道，说明它确实重要。ZIAN 系统接了多路 RSS 之后，完全可以用同样的逻辑：同一事件被 IT之家、Hacker News、官方博客同时提到，就该排前面。这比单纯看单一信源的热度更可靠。

另外它把「置信度」显式展示给用户（置信度 9/10，算法是总分除以最高可能分），这个交互设计也不错，让用户知道哪条更可信。

不过它有两个明显短板，不要照抄：

一是它压根没有真正抓 X。看板块二的实现，它是用百度、Google、夸克去搜"推特 X 今日热帖 热议话题"这类关键词——搜的是中文媒体对推特热点的二手转述，不是推特原始内容。这跟那份学城报告用 Chrome 登录态直读时间线完全是两回事，质量差很远。所以如果想要真推特数据，这个 skill 帮不上忙，还是得走 all-net-search-read 或 x-twitter-scraper 那条路。

二是它的搜索词写死了年份（"AI 人工智能 最新 今日 2026"），明年就得改，这是个维护隐患。

落地结果：打分规则写进了 `AI_DAILY_BRIEFING_DIAGNOSIS_AND_PLAN.md` 第二节（去重打分那部分）。除了照搬 morning-briefing 的原始加分表，重点提炼了三条原方案里没有的设计：

- **多信源交叉验证加分**——同一事件被多个独立信源同时报道就加权。接入多路 RSS 之后这条直接适用，能有效压制"某个源自己刷起来但业内并不关心"的伪热点，比单看某一个源的热度数字可靠。
- **标题信息密度加分**——含版本号、参数量、公司名的标题信息量更大。
- **缺失时间戳扣分**——这类多半是聚合页而非具体新闻。

这些整合成了 `compute_score_v2` 的代码，可以直接用。

落地建议：把它的打分表和去重规则搬进 AI_DAILY_BRIEFING_DIAGNOSIS_AND_PLAN.md 的改造方案里，特别是「多引擎交叉验证加分」这条；**但数据获取方式不要学它，直接抓 Hugging Face Papers、GitHub Trending、官方 RSS 拿一手数据，比它搜二手转述质量高得多**。

实现前提（特别标注）：交叉验证加分依赖去重阶段保留"被几个源命中"的计数，所以去重时不能简单丢弃重复项，得累加 `source_hit_count`。这个细节不注意的话后面会返工。

---

## 主题二：X 抓取可行性与网络连通性实测

### all-net-search-read 与 x-twitter-scraper 的验证结论

验证完成，答案很明确：这两个 skill 在当前网络下都抓不到 X。

**x-twitter-scraper 实测跑了，结果是 `错误: timed out`。** 进一步定位了失败点：它的第一步是向 `api.twitter.com/1.1/guest/activate.json` 申请 guest token，单独 curl 这个端点，15 秒超时返回 000，而同一时刻 github.com 返回 200。是网络层不通，不是脚本有问题。

顺带说，过程中还遇到两个小坑：脚本用了 `dict | None` 语法需要 Python 3.10+，而系统默认 python3 是 3.9，会直接报 TypeError；另外需要装 httpx。最后借了 ZIAN 项目的 venv（Python 3.12 + httpx）才跑起来，但仍然卡在网络。

**all-net-search-read 更没戏，因为它的 Twitter 能力就是包了一层 x-twitter-scraper。** 它的降级策略写得很清楚：第一步调用同一个 x_scraper.py，失败后第二步降级成"用网页搜索 `site:twitter.com {关键词}`"——也就是退回到搜二手转述，跟 morning-briefing 一个路子，拿不到推特原始内容。

值得注意的是，两个 skill 的文档都主动承认了这个前提。x-twitter-scraper 的 Gotchas 第一条就写着「沙箱必须走代理，沙箱直连 x.com 可能超时，使用前设置 X_PROXY」；all-net-search-read 也标注「x_scraper.py 需要在 X 被阻断的环境中设置 HTTP_PROXY」。它们本来就是设计给有代理的环境用的，作者很清楚直连不通。

所以现在几条路的实际情况是这样：

| 方案 | 成本 | 数据质量 | 前置条件 |
|------|------|----------|----------|
| x-twitter-scraper（guest token 抓公开数据） | 零成本、无需账号 | 公开数据，timeline 最多约 20 条不能翻页，search 命令在 guest token 下基本失效（文档明说需要登录 cookie） | 必须有能访问 X 的代理 |
| 学城报告的 Chrome 登录态方案 | 需要本机有已登录 X 的浏览器 | 能拿到更完整的「正在关注」时间线 | 同样要解决网络 |
| 降级成网页搜索 | 无 | 中文媒体二手转述，信息质量和时效都差一档 | 无 |

结论是：**网络可达性是绕不过去的前置条件，不解决它，装什么 skill 都没用。** 但好消息是，之前说的「每月 100 美元 API 费」确实不必要——x-twitter-scraper 用的 guest token 是免费的，只要有代理就能跑，成本只剩代理本身。

### 本机与远程服务器的网络连通性实测

**本机 Mac 的情况**：x.com 和 api.twitter.com 都是 000 超时，而 github.com 和 arxiv.org 正常 200。同时本机没有任何代理——环境变量没有、macOS 系统代理没设、常见的本地代理端口（7890、1087、8118、3128、8080）全部无响应。所以 x-twitter-scraper 在本机跑不起来，实测过确实是 `错误: timed out`。

顺带发现一个意外情况：**huggingface.co 现在也不通了**（之前测的时候还是 200）。这个要留意，因为日报方案里论文精选那一路是依赖 Hugging Face Daily Papers 的，如果这不是临时波动，那一路也会受影响。

**远程服务器的情况**：三台 codelab 服务器里两台能 SSH 连上，但它们的外网访问更差——x.com、api.twitter.com、连 github.com 都是 000，只有内网的 pip.sankuai.com 能通 200。服务器上也没配任何代理环境变量，试探了几个常见的公司代理地址（sankuai-proxy.vip.sankuai.com:80、proxy.sankuai.com:3128、10.32.0.1:3128）全部不可达。

有个细节值得说：项目里 hfd-download 和 airgap-benchmark-fetch 这两个 skill 都提到服务器要配 http_proxy 才能下载 HuggingFace 模型，但写的都是 `<PROXY_HOST>:<PROXY_PORT>` 这种占位符。这说明代理地址是需要另外申请或从别处获取的，不是默认就有。这条线索也许值得顺着查——如果之前在那台服务器上成功下载过 HuggingFace 模型，那当时用的代理地址就是可用的出口，把它填进 X_PROXY 就能让 x-twitter-scraper 跑起来。

所以现在的状态是：x-twitter-scraper 这个工具本身没问题（免费、无需 X 账号、用官方 guest token），代码也能正常执行，唯一缺的就是一个能出外网的代理。只要拿到代理地址，配上 `export X_PROXY=http://地址:端口` 就能直接用，成本为零，不需要那每月 100 美元的 API。

后续可确认的线索：一是公司内网是否存在可用的 HTTP 代理出口（如果有，配上 X_PROXY 环境变量这个 skill 就能直接用）；二是在学城检索公司代理的申请方式；三是回忆之前在 codelab 服务器上下载 HuggingFace 模型时用的是什么代理——当时用的代理地址就是可用的出口，直接填进 X_PROXY 就能让 x-twitter-scraper 跑起来。

落地结果：X 抓取的调研结论写进了 `KOL_TWITTER_SOURCING_PLAN.md` 新增的第零节。这节其实是在修正那份文档原来的结论——之前说"必须每月 100 美元买 API"，现在证明是错的。里面记录了 Dr.Pie 的真实做法（Chrome 插件借用登录态）、三个 skill 的实测结果、以及两台环境的代理连通性数据。

README 里记了两个实操坑：x_scraper.py 用了 `dict | None` 语法需要 Python 3.10+，而系统默认 python3 是 3.9 会直接报 TypeError，可以用 ZIAN 项目的 venv（3.12 且已装 httpx）；另外 all-net-search-read 虽然 Twitter 部分不可用，但它的微信公众号、小红书、B站能力没受网络限制影响，以后想扩国内信源可以复用。

---

## 主题三：引用数查询方案（Semantic Scholar / OpenAlex）

查完了，而且有个重要的结论修正——之前说的"必须申请 API Key，否则要跑几十小时"是错的。

技能广场确实有对口的现成实现：**ai-talent-graph**（943 次下载）内置了独立的 `semantic_scholar.py` 和 `openalex_api.py`，正是引用数查询的模块。装下来读了源码，但发现它的限流处理有缺陷不能照抄：它只做了固定 1 秒间隔，没有 429 重试，而且遇到异常直接 `return []` 静默吞掉。实测过 S2 无 Key 时 1 秒间隔照样会被限流——照抄的话会出现"大批论文查不到但你完全不知道"的情况。

关键修正来自这个实测：给 S2 加了指数退避重试（429 就等 2 的 i 次方秒再试），结果 ResNet 重试 1 次就成功、BERT 直接 0 次成功。说明 **429 是可恢复的瞬时限流，不是硬性配额**。所以小批量查询根本不需要申请 API Key，退避重试就够了，只有批量刷全库时申请 Key 才更划算。

arXiv 和非 arXiv 两条路都验证通了：

- **arXiv 论文**直接走 `GET /paper/arXiv:{id}`（记得剥掉 v4 这种版本后缀），库里 6 万多篇全适用。
- **非 arXiv 论文**走 search/match 标题精确匹配，用 ResNet 和 AlexNet 测，都准确命中了正刊版（CVPR 235637 次、Communications of the ACM 130624 次），而不是低引用的预印本版，而且顺带回填了 DOI，可以写回库里当以后查询的稳定关联键。matchScore 分别是 150 和 161，可以用来过滤误匹配。

还纠正了 **OpenAlex** 的用法：原来说它可以作 arXiv 兜底，实测发现不行——`works/doi:10.48550/arXiv.1706.03762` 直接 404，按 filter 查也是 0 条。但它有个明显优势：带 mailto 进 polite pool 后，连续请求间隔只有 100ms 全程没有限流，比 S2 快两个数量级。所以定位是**只用于非 arXiv 论文的标题兜底，不要拿来查 arXiv**。

最终方案是 S2 三级降级：**arXiv ID → DOI → search/match**，全部包一层指数退避，失败返回 None 不写脏数据。完整代码骨架写进了 `CITATION_COUNT_PLAN.md` 新增的第零节。

ai-talent-graph 也复制到了 `.catpaw/skills/`，README 里标注了哪些能借鉴、哪些是坑。

有一点要提醒：matchScore 阈值暂定 80，但实测正确匹配的得分在 150-161，样本太少不好定。建议实际跑 20-50 篇看看分布再调，不然可能误杀正确结果或者放进错误匹配。

---

## 主题四：论文卡片"自动复现"按钮可行性验证

> 用户提出：在 ZIAN 系统的论文卡片上设置一个按钮，点击后要求 agent 对目标论文进行自动复现——agent 通过对应的 skill 进行复现，在系统里点击按钮后自动把任务下发到对应的 agent，对应 agent 自动产生对应的会话。询问能否实现，比如后期使用 codex 或 catdesk 等 agent 工具，或者其他手段，比如部署一个 ACP。

**能做到，完整链路已跑通验证。**

没有停留在理论推演，而是实际造了一个任务测试：用 `catdesk automation create` 创建任务 → 等待触发 → 观察到 runStatus 从 idle 变成 running 再到 completed → 确认自动生成了新会话 `5f56515c...`，标题就是 agent 的执行回复，status: success，工作目录正确指向 DRZIAN。全程无人干预。测试任务已清理干净。

**关键机制是 catdesk automation。** CatDesk CLI 里没有直接的"新建会话并发消息"命令，但 `automation create` 恰好实现了等价效果——它接受 `--prompt`（要执行的任务）和 `--project-path`（工作目录），到点自动开一个新会话执行。这正是"系统下发任务、agent 自动产生会话"所需的能力。

后端可以直接调用它，也验证过了：`shutil.which('catdesk')` 能找到，用 subprocess 调用 `/Users/sunyanan/.catdesk/bin/catdesk` 正常返回版本号。所以在 papers.py 里加个接口，点击按钮后拼一条命令执行就行，大致是这样：

```python
subprocess.run([
    "/Users/sunyanan/.catdesk/bin/catdesk", "automation", "create",
    "--name", f"复现-{paper_title[:20]}",
    "--prompt", f"使用 paper-to-plan skill 复现论文《{title}》，arXiv ID {arxiv_id}，代码仓库 {repo_url}。产出 Plan 目录后继续执行 plan-to-experiment。",
    "--rrule", f"RRULE:FREQ=WEEKLY;BYDAY=...;BYHOUR={h};BYMINUTE={m}",  # 设为几分钟后
    "--project-path", "/Users/sunyanan/DRZIAN",
], capture_output=True)
```

复现工具链也是齐的：paper-to-plan、plan-to-experiment、run-experiment、autosota-replicate 都在 DRZIAN 里，而且 paper-to-plan 本身就是命令行接口（`--paper-dir --original-code --pdf --out`），天然适合自动化拼参数。

但有几个现实约束得知道：

- **最大的问题是 automation 本质是定时任务，不是即时触发。** 它只支持 RRULE 周期规则，没有"立刻执行一次"的选项。变通办法是把时间设成几分钟后，但这样会留下一个周期性任务需要事后清理，否则下周同一时间还会再跑一次。工程上要么执行完自动删除，要么建一个"复现队列"任务每 N 分钟检查一次数据库里的待复现请求——后者更干净，更推荐。
- **CatDesk 必须处于运行状态**，它是桌面应用，关掉就不会触发。如果希望服务端无人值守，这条路不合适。
- **RRULE 不支持秒级和分钟级频率**（FREQ=SECONDLY/MINUTELY 会被拒绝），所以轮询式队列最快只能做到每小时一次，除非用 BYMINUTE 列多个时间点变相提高频率。

关于提到的其他方案：Codex 和 ACP 没有实际验证过，不好下判断。但从架构上说，如果目标是"服务端无人值守、随时可触发"，那自建一个常驻的任务执行服务（监听数据库里的复现请求，调用 Claude Code 或 Codex 的 CLI/API）会比依赖桌面客户端更可靠。CatDesk 这条路的优势是现在就能用、零额外部署，适合先做原型验证价值。

建议先做"队列 + 定时消费"的版本，避免一次性任务残留的问题。
