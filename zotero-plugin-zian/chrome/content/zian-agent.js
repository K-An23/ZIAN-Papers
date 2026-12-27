/*
 * ZIAN-Papers for Zotero —— AI 产出通道（cbc CLI）
 *
 * ============================ 这个文件在做什么 ============================
 *
 * 项目的硬约束（用户反复强调，出于**成本**考虑）：
 *   **总结与趋势分析由用户自己的 agent 通道产出，不调用任何付费 API。**
 * 这里的 agent 通道就是 `cbc`（CodeBuddy Code CLI，走用户自己的额度）。
 * 因此本文件里**不会出现任何 API key、也不会发 HTTP 请求**，
 * 只做一件事：把素材与格式要求交给 `cbc -p`，把它吐出来的文本写进自有库。
 *
 * ============================ 为什么这么传提示 ============================
 *
 * 实测（`.probe-omni/probe-cbc-*.py`）：
 *   · `cbc -p "提示"` 走命令行时，提示超过约 2190 字符就报 "The command line is too long."
 *   · 把提示从 **stdin** 喂进去可行（3605 字符实测通过），但插件侧拿 stdout 用的是
 *     `Zotero.Utilities.Internal.subprocess()`，它**不支持 stdin 管道** —— 要用 stdin
 *     就得自己 Subprocess.call 手写管道，而那条路径在 Zotero 外面无法验证。
 *   · `--system-prompt-file <文件>` + 短命令行提示**实测完全可行**：
 *     八个小标题齐全、EXTRACT JSON 可解析、无思考过程泄漏。
 * 所以最终方案：**素材与格式要求写进临时文件当系统提示词，命令行只留一句短话。**
 *
 * 另外两个参数是实测加的：
 *   · `--tools ""`     → 禁掉全部工具，避免它去读文件/跑命令（纯文本单发）
 *   · `--max-turns 1`  → 只允许一轮，杜绝"先探索再回答"
 *   · `--no-session-persistence` → 不把这上千次调用写进用户的会话历史
 *
 * ============================ 输出格式的约定 ============================
 *
 * 总结：八个固定小节（`## 1. 问题与场景定义` … `## 8. 评估指标与关键发现`，
 *   与 `prompts/zian_summary_prompt.txt` 和 skill 里的格式**逐字一致**，
 *   这样新老总结在库里长得一样），后接一段机器可读的抽取结果：
 *
 *       ## 8. ……
 *       <<<EXTRACT>>>
 *       {"core_question":"…","general_phenomena":"…","method_solutions":[…],"metadata":[…]}
 *       <<<END>>>
 *
 *   抽取那一段用**显式分隔标记**而不是"让它输出 JSON"：markdown 与 JSON 混在一起时，
 *   靠 fenced code block 判断边界很容易被模型写歪；标记法是二值的，好验证。
 *   抽取段坏了不算整体失败 —— 总结照样保存，只是没有结构化统计（历史教训：
 *   老流水线里 `extract` 为空时会静默降级，所以这里显式记 `extract_empty`）。
 */

/** 八个固定小节的标题（必须与库中已有总结、prompts/ 与 skill 里的逐字一致） */
const ZIAN_AGENT_SECTIONS = [
	"## 1. 问题与场景定义",
	"## 2. 已有工作的缺陷与不足",
	"## 3. 论文的创新点",
	"## 4. 核心方法与关键技术",
	"## 5. 实验数据集与预处理",
	"## 6. 目标实验模型",
	"## 7. 对比方法及其适配调整",
	"## 8. 评估指标与关键发现",
];

/** 素材最多塞多少字符（超出就截断并如实标注）。系统提示词太长对模型是负担。 */
const ZIAN_AGENT_MATERIAL_CAP = 60000;
/** 主题报告的素材上限（一篇报告要覆盖整个主题，所以放宽） */
const ZIAN_AGENT_THEME_CAP = 160000;
/** 单篇总结超时：实测一次调用从 12 秒到 205 秒都有，给足余量 */
const ZIAN_AGENT_TIMEOUT = 20 * 60 * 1000;
/** 主题报告超时 */
const ZIAN_AGENT_THEME_TIMEOUT = 45 * 60 * 1000;

/**
 * 默认模型。实测（2026-09-29，本机）：
 *   · cbc **不指定 `--model`** 时用的是 `hy4-preview-f`（从 `--output-format json` 的
 *     `providerData.model` 里读出来的），默认推理强度 CLI **不暴露**，
 *     实测其思考量与 `--effort minimal` 同档但方差极大（同一题三次 147/580/177 thinking tokens）；
 *   · `--model deepseek-v4.1-flash` 实测**快约 3 倍**（api 2.9s vs 8.4~11.4s）、
 *     思考量少一个量级（reasoning_tokens 57 vs 147~580），且它理会 `--effort`（max → 109）。
 * 所以插件默认用它；设置里可以改回别的模型。
 */
const ZIAN_AGENT_DEFAULT_MODEL = "deepseek-v4.1-flash";

/*
 * 【本次改动：默认提示词按"详细版"重写（v0.23.5）】
 *
 * 用户：「backend/prompts/paper_summary_prompt.txt 和 zian 系统的生成主题报告部分所使用的
 * prompt 会更详细一点，请你根据原来的提示词中的详细要求，修改一下目前我们的默认提示词
 * （其中的格式要求可以保留），尽可能做到细致而有用可靠」。
 *
 * 所以这里是把三份历史提示词的"详细要求"合并进现行默认，**格式协议一个字没动**：
 *   · 后端那张长版（backend/prompts/paper_summary_prompt.txt）：八个维度各带 3 条引导问题
 *     + 输出模板 + 注意事项（学术化中文、不得省略标题、每节字数、不许中途截断）；
 *   · 已退役 skill 的 eight_point.md：每节的写作指导（第 5 节列全数据集与预处理、
 *     第 7 节列全基线与其适配改动、第 8 节必须写完整当防截断判据）+ 抽取的保守规则
 *     （只抽原文明确出现的名字、同名去重、理论/综述类给空数组是正确的）；
 *   · 现行版本自己独有的：`## N. 标题` 逐字八节 + `<<<EXTRACT>>>` 机器可读抽取协议
 *     （结构化统计靠它，绝不能丢）。
 * 镜像文件 prompts/runtime-summary-prompt.txt 与 runtime-theme-prompt.txt 已同步，
 * agent_test 第 10 节锁住"镜像 = 常量"，另有断言钉住"每节都有写作指导"「EXTRACT 协议还在」。
 */
const ZIAN_AGENT_SUMMARY_SYS = `你是一篇学术论文的精读助手。下面给你一篇论文的素材（题录信息 + PDF 抽取的正文），
请严格依据原文信息生成结构化的审阅笔记。

【硬性要求】
1. 只输出下面 8 个小节，不要输出任何开场白、思考过程、解释或结尾总结。
2. 八个小节标题必须**逐字**使用（含 \`## \` 前缀、编号与中文标题），顺序不能变，一个都不能少；
   不要用别的标题层级，也不要自创小节 —— 解析与校验按这八行字面匹配。
3. 每节用紧凑的中文条目式陈述，直接给结论、事实与数字；禁止出现「我们需要…」「用户要求…」
   「让我…」这类过程性文字。
4. 不得引入原文未提及的观点或推断；原文没写的就写「原文未明确说明」，不要臆测、不要补全。
5. 关键公式用 LaTeX：行内 \`$...$\`，块级 \`$$...$$\`，符号与原文一致，并简要说明符号含义。
6. 篇幅：每节 200~400 字，第 4 节可到 800 字，总计约 1800~3200 字；宁写具体事实与数字，
   也不要写「具有重要意义」「取得了良好效果」这类空话。
7. 第 8 节必须写完整：它是判断整篇是否被截断的依据，空着或停在半句上都算不合格。
8. **排版**（笔记渲染器只认"行首标记"，写错了整段会挤成一大块文字）：
   - 并列 / 枚举的每一条**必须独立成行**，行首用 \`- \` 或 \`1. \` 标记；**不要**在同一段里
     用「（1）…（2）…（3）…」连写 —— 那样渲染出来就是一整段（用户明确反馈过这个问题）。
     需要编号就用 \`1. \`、\`2. \` 这样逐行写。
   - 小节标题下面、段落之间空一行；不要用连续空格做对齐。
   - 公式：行内 \`$...$\` 不得跨行、\`$\` 必须成对（漏写一个会让后面整段文字被当成公式）；
     块级 \`$$...$$\` 单独占行、前后各空一行，不要写在句子中间。
   - 公式里的花括号 \`{}\` 必须配平、\`\\left\` 与 \`\\right\` 成对、\`\\begin{}\` 与 \`\\end{}\` 数量一致；
     写不完整就用文字描述，**不要留半个公式**（半截公式在笔记里会渲染成红色报错）。
   - 同一段里不要混用「行内公式 + 中文解释 + 行内公式」的长串写法，宁可拆成两句。

【八个小节标题（逐字照抄，顺序不变）】
${ZIAN_AGENT_SECTIONS.join("\n")}

【每节要写什么（这是写作指导，不要把指导文字抄进正文）】
第 1 节：论文设定的应用场景（如视觉问答、图像生成、模型鲁棒性评估），以及该场景下要解决的
        核心问题；该问题在实际应用中的重要性；技术难点在哪里。一两句话讲清，不要铺陈背景。
第 2 节：引用原文（引言 / Related Work）指出的前人方法关键局限，要具体到**机制**
        （如「依赖强监督对齐信号」「无法处理分布外泛化」），并说明这些缺陷如何影响实际效果；
        不要写「效果不够好」这种空话。
第 3 节：新思想 / 新机制 / 新框架，以及与已有方法的**本质区别**（相比谁、本质差在哪），
        突出原创性贡献。
第 4 节：方法的设计动机与完整流程；关键技术组件有哪些、各组件之间如何协同工作；
        有损失函数 / 注意力机制 / 优化目标等关键公式时，用 LaTeX 准确给出并说明符号含义。
第 5 节：列出**所有**数据集名称（COCO、VQA v2、ImageNet…），逐个说明其规模与来源、
        在本论文中的**具体用途**（为什么用它）、所采用的**预处理步骤**
        （如「调整为 224×224，用 CLIP ViT-L/14 提特征」）；若各数据集用途相同可以合并说明。
第 6 节：验证方法有效性的**主干模型架构**（如「基于 LLaMA-2-7B 的视觉语言适配器」
        「ResNet-50 作图像编码器」）；若是自建模型，说明关键组件与参数规模。
第 7 节：列出**所有**基线 / 对比方法，以及为公平比较所做的**适配性修改**
        （如「统一使用相同视觉编码器」「在目标数据集上微调相同轮数」）。
第 8 节：采用的评估指标（Acc@1、BLEU-4、ROUGE-L、ASR…）；有**实验数据或原文论述支撑**的
        关键发现（如「低资源场景下提升显著」「消融证明语义桥接模块贡献最大」）；
        消融实验验证了哪些设计选择。**这一节必须写完整。**

【八节之后：机器可读的抽取结果】
八节写完后，另起一行输出 \`<<<EXTRACT>>>\`，然后**只输出一行 JSON**（不要代码块围栏、
不要换行缩进），最后再输出一行 \`<<<END>>>\`。JSON 结构：
{"core_question":"一句话核心问题","general_phenomena":"普遍现象 2-4 条，用 \\n 分隔","method_solutions":[{"method":"方法名","solution":"对应方案"}],"metadata":[{"type":"experimental_model","name":"模型名"},{"type":"baseline_method","name":"对比方法名"},{"type":"evaluation_metric","name":"指标名"},{"type":"dataset","name":"数据集名"}]}
抽取规则：
- type 只能是 experimental_model / baseline_method / evaluation_metric / dataset 四者之一。
- 每条只放**实体名**（模型名、数据集名、指标名、方法名），不要带解释、不要带结论。
- 只抽**原文明确出现的名字**，不要推断、不要补全、不要翻译；同一个名字只算一次
  （大小写不同算重复）。
- 素材里没有的不要编；理论类 / 综述类论文确实可能没有这些实体，这时 metadata 给空数组
  是**正确**的，不是失败。

【素材】
`;

/*
 * 主题调研报告的默认提示词（详细版，v0.23.5）。
 * 详细要求来自已退役 skill 的 prompts/theme_report.md（六节、每节的具体写法、
 * 计数必须引用、口径差异要说明、代表性论文速查），格式仍是中文序号 `## 一、…` 小节 ——
 * parseReport 只做宽松校验（≥600 字符 / 有 markdown 小标题 / 不像被截断 / 无思考过程），
 * 所以第六节是可选的，不会因为材料少而判失败。
 */
const ZIAN_AGENT_THEME_SYS = `你是学术领域的调研分析助手。下面给你某个研究主题下的一组论文的结构化精读笔记（八点总结），
以及该主题的结构化统计（实验模型 / 对比方法 / 评估指标 / 数据集的出现次数）。

素材是**唯一依据**：不得引入外部知识，不得编造论文标题、作者、数字或结论。
材料不足以支撑某个小节时，直接写「现有材料不足，无法判断」—— 这比编造有价值。

用 Markdown 输出。每节标题必须带中文序号（\`## 一、\` 这种形式），按下面顺序写。

## 一、主题概览
这个主题在研究什么问题、为什么值得研究。3~5 句，直接给判断，不要铺陈背景。
若材料覆盖的论文数与全主题论文数差距很大，**在这里说明口径差异**
（例如「全主题 83 篇，本报告的逐篇笔记仅覆盖其中 18 篇」）。

## 二、技术路线分类
把材料里的论文按**方法思路**归成 2~4 类（不是按年份、不是按数据集）。每类写：
- **核心思想**：一句话
- **代表论文**：用 \`arXiv:xxxx.xxxxx\` 标注（必须来自材料）
- **类内共性**：这类都关注什么
- **类内差异**：类内几篇的关键分歧（逐篇一两句，要具体到机制）
只有 1 篇的类别也要写，并注明「该类在材料中只有一篇」。

## 三、演化脉络
按年份梳理方法 / 关注点的变化，写成「X 年偏重……，Y 年转向……」的形式，每句带代表论文。
材料年份跨度小（如只有 2 年）或年份缺失时**必须直说不足**，不要编出「长期趋势」；
可以写「材料只覆盖 A–B 两个年份，只能看出有限的转向，不足以判断更长期演化」。

## 四、方法与评测的收敛情况
**必须引用具体计数**（来自结构化统计），分四段写：
- **实验模型**：哪些主干模型被反复使用（写「X 出现 N 篇」），是不是领域事实标准
- **数据集**：同上
- **评估指标**：同上；指标变化往往意味着任务定义在变
- **对比方法**：谁最常被当作 baseline —— 这说明**大家主要在跟谁比**，是热点信号
某类计数为 0（材料中无记录）就如实写「材料中无记录」，**不要**从逐篇笔记里零散提到的名字
去凑计数（那会让读者误以为是统计结果）；若要提零散提及，必须明确标注
「以下来自单篇笔记的提及，不是全主题计数」。

## 五、公开问题与可做方向
从材料的「已有工作缺陷」与「关键发现」里归纳 3~5 条还没解决的问题。每条写成：
1. **问题标题**
   依据：arXiv:xxx 指出……；arXiv:yyy 的消融显示……
依据必须指向材料里的具体论文，不能是泛泛的领域常识。

## 六、代表性论文速查（材料 ≥5 篇时写；少于 5 篇可省略）
3~5 篇最值得读的（按材料里的信息选，说明选择理由），每篇一行：
\`arXiv:xxxx.xxxxx 标题 —— 一句话理由\`

【写作要求】
- **具体、可核对**：出现数字就给出处（哪个 arXiv id 的哪一节）。
- 避免空话：「具有重要意义」「取得了良好效果」「值得深入研究」一律不要。
- 中文为主；专有名词（模型名、数据集名、方法名）保留英文原文。
- 公式用 LaTeX（行内 \`$...$\`）：\`$\` 成对、不跨行、花括号配平，不要留半个公式。
- **排版**：并列 / 枚举的每一条独立成行，行首用 \`- \` 或 \`1. \`；
  不要在一段里用「（1）…（2）…」连写（那样会渲染成一整段）。
- 不要输出思考过程，开头直接是 \`## 一、主题概览\`。
- 长度一般 3000~8000 字符；材料少的主题可以更短，但不要为凑字数重复。

【素材】
`;

var ZIANAgent = {
	SECTIONS: ZIAN_AGENT_SECTIONS,

	/**
	 * 模型与推理强度的命令行参数（**唯一来源**：正式调用与"测当前设置"都走这里，避免两处走样）。
	 * 留空 = 不传该参数（用 cbc 自己的默认）。
	 *
	 * ⚠️ 取值必须走 `prefRaw` 而不是 `pref`（2026-09-29 修的 bug）：
	 * 设置里「不指定（用 cbc 自己的默认）」就是把 pref 写成**空串**，而 `zian.pref()`
	 * 把空串一律当"没设"→ 返回默认模型 deepseek-v4.1-flash，
	 * 于是"不指定"在真机上等于"用默认模型"，用户在设置里怎么选都没用。
	 * `prefRaw` 只把 undefined/null 当"没设"，空串原样返回。
	 */
	prefForArgs(zian, key, fallback) {
		try {
			if (zian && typeof zian.prefRaw === "function") {
				return zian.prefRaw(key, fallback);
			}
		}
		catch (e) {}
		// 兜底（旧宿主 / 桩件没实现 prefRaw）：只能退回 pref 的语义
		try {
			return zian.pref(key, fallback);
		}
		catch (e) {
			return fallback;
		}
	},

	cbcModelArgs(zian) {
		const out = [];
		try {
			const model = String(this.prefForArgs(zian, "cbcModel", ZIAN_AGENT_DEFAULT_MODEL) || "").trim();
			if (model) {
				out.push("--model", model);
			}
			const effort = String(this.prefForArgs(zian, "cbcEffort", "") || "").trim();
			if (effort) {
				out.push("--effort", effort);
			}
		}
		catch (e) {}
		return out;
	},

	/** 从参数里读回模型/强度（日志与设置窗口都要用，避免各写一遍） */
	modelInArgs(args) {
		const i = (args || []).indexOf("--model");
		return (i >= 0 && args[i + 1]) ? String(args[i + 1]) : "";
	},
	effortInArgs(args) {
		const i = (args || []).indexOf("--effort");
		return (i >= 0 && args[i + 1]) ? String(args[i + 1]) : "";
	},
	get DEFAULT_MODEL() {
		return ZIAN_AGENT_DEFAULT_MODEL;
	},

	/** 内置的两条系统提示词也暴露出来：设置窗口要能"填入内置默认"，测试也要能比对 */
	get SUMMARY_SYS() {
		return ZIAN_AGENT_SUMMARY_SYS;
	},
	get THEME_SYS() {
		return ZIAN_AGENT_THEME_SYS;
	},

	/**
	 * 实际使用的系统提示词：**设置里填了就用它，留空回落到内置默认**。
	 *
	 * 偏好键：`extensions.zian.summaryPrompt`（单篇八点总结）/ `extensions.zian.themePrompt`（主题报告）。
	 * 返回 {text, source}，source 会写进诊断 —— 用户改了提示词没生效时，一眼能看出用的是哪一份。
	 */
	systemPromptFor(zian, kind) {
		const isTheme = (kind === "theme");
		const prefKey = isTheme ? "themePrompt" : "summaryPrompt";
		let custom = "";
		try {
			custom = String(zian.pref(prefKey, "") || "");
		}
		catch (e) {
			custom = "";
		}
		const builtin = isTheme ? ZIAN_AGENT_THEME_SYS : ZIAN_AGENT_SUMMARY_SYS;
		if (custom.trim()) {
			return { text: custom, source: "自定义（设置里的 " + prefKey + "）", custom: true, prefKey: prefKey };
		}
		return { text: builtin, source: "内置默认", custom: false, prefKey: prefKey };
	},

	/* ------------------------------------------------------------ 输出解析 */

	/**
	 * 解析八点总结 + EXTRACT 尾巴。
	 *
	 * 返回 {summary, extract, problems}：
	 *   · problems 是**人话的问题清单**，调用方据此决定"重试一次"还是"如实报错"
	 *   · extract 为 null 表示抽取段缺失/坏了 —— **这不影响 summary 保存**
	 *     （只有"八点不全"或"正文为空"才算失败）
	 */
	parseSummary(text) {
		const out = { summary: "", extract: null, problems: [] };
		let raw = String(text == null ? "" : text);
		if (!raw.trim()) {
			out.problems.push("输出为空");
			return out;
		}

		/*
		 * ⚠️ 顺序很要紧：**先抽 EXTRACT，再剥外层围栏**。
		 * 反过来的话，如果模型把整篇都包在 ``` 里、同时又用 ```json 围栏放 JSON，
		 * "剥掉结尾的 ```" 会把 JSON 的收尾围栏一起吃掉 → 抽取段永远解析不出来。
		 * （实测踩过：测试里 fenced 用例就这样静默降级成"没有抽取段"。）
		 */

		// 抽取段：<<<EXTRACT>>> … <<<END>>>（缺失时退一步：试试 ```json 代码块）
		let extractRaw = null;
		const m = /<<<EXTRACT>>>([\s\S]*?)(?:<<<END>>>|$)/.exec(raw);
		if (m) {
			extractRaw = m[1];
			raw = raw.slice(0, m.index);
		}
		else {
			const f = /```(?:json)?\s*(\{[\s\S]*?\})\s*```/.exec(raw);
			if (f && /"metadata"|"core_question"/.test(f[1])) {
				extractRaw = f[1];
				raw = raw.replace(f[0], "");
				out.problems.push("没有 <<<EXTRACT>>> 标记，用 JSON 代码块兜底解析");
			}
			else {
				out.problems.push("没有抽取段（结构化统计会缺失）");
			}
		}
		// 剥掉"整体被围栏包住"的那层（**必须在抽完 EXTRACT 之后做**，见上面的注释）
		raw = this.stripFenceLines(raw);
		out.summary = raw.trim();

		// 八点是否齐全
		const missing = ZIAN_AGENT_SECTIONS.filter((h) => out.summary.indexOf(h) < 0);
		if (missing.length) {
			out.problems.push("缺少小节：" + missing.join("、"));
		}
		if (out.summary.length < 400) {
			out.problems.push("正文过短（" + out.summary.length + " 字符）");
		}
		/*
		 * 思考过程泄漏（历史事故：22735 字符思考过程被当正文写进库）。
		 *
		 * ⚠️ 判据是**位置**，不是关键词。
		 * 协议要求正文以 `## 1. …` 开头，所以「第一个小节标题之前还有任何正文」
		 * 就等于有开场白／思考过程 —— 这既覆盖了当年那笔事故，也不会被正文内容干扰。
		 *
		 * 旧实现是五个词的黑名单（"我们需要" / "用户要求" / "让我来" / "we need to" /
		 * "先分析一下"），查正文前 400 字符。**2026-10-14 实测误杀**：
		 * IFC 那篇（条目 10208）第 1 节如实引用论文自己的例子
		 * 「用户要求"总结 Project X 的近期邮件…"」，该词落在前 400 字符内，
		 * 于是一篇八节齐全、格式完全合规的总结被判失败，两次重试同样失败。
		 * 根因是「用户要求」在中文里是**正常搭配**，不是过程性叙述的特征词；
		 * 而它同时又出现在系统提示词的禁用词举例里，等于提示词自己把词喂给了模型。
		 */
		const headIdx = out.summary.indexOf(ZIAN_AGENT_SECTIONS[0]);
		if (headIdx > 0) {
			out.problems.push("开头疑似思考过程（八节标题之前还有 " + headIdx + " 字符正文）");
		}

		if (extractRaw) {
			let txt = extractRaw.trim().replace(/^```(?:json)?/, "").replace(/```$/, "").trim();
			try {
				const d = JSON.parse(txt);
				if (d && typeof d === "object") {
					out.extract = this.normalizeExtract(d);
				}
				else {
					out.problems.push("抽取段不是 JSON 对象");
				}
			}
			catch (e) {
				out.problems.push("抽取段 JSON 解析失败：" + String((e && e.message) || e).slice(0, 80));
			}
		}
		return out;
	},

	/**
	 * 归一化抽取结果。
	 *
	 * 为什么必须归一化而不是原样存：模型经常给单条对象（不是数组）、给未知 type、
	 * 给空的 name、或者把"现象"写成数组。面板与统计都按固定形状读，
	 * 这里统一成 {core_question, general_phenomena, method_solutions[], metadata[]}。
	 */
	normalizeExtract(d) {
		const arr = (v) => (Array.isArray(v) ? v : (v === undefined || v === null ? [] : [v]));
		const KINDS = ["experimental_model", "baseline_method", "evaluation_metric", "dataset"];
		const metadata = [];
		const seen = new Set();
		for (const it of arr(d.metadata)) {
			if (!it || typeof it !== "object") {
				continue;
			}
			const type = String(it.type || "").trim();
			const name = String(it.name || it.value || "").trim();
			if (KINDS.indexOf(type) < 0 || !name) {
				continue;
			}
			const key = type + "\u0000" + name.toLowerCase();
			if (seen.has(key)) {
				continue;
			}
			seen.add(key);
			metadata.push({ type: type, name: name });
		}
		const methods = [];
		for (const it of arr(d.method_solutions)) {
			if (it && typeof it === "object") {
				const method = String(it.method || it.name || "").trim();
				const solution = String(it.solution || it.value || "").trim();
				if (method || solution) {
					methods.push({ method: method, solution: solution });
				}
			}
			else if (String(it || "").trim()) {
				methods.push({ method: "", solution: String(it).trim() });
			}
		}
		return {
			core_question: String(d.core_question || "").trim(),
			general_phenomena: Array.isArray(d.general_phenomena)
				? d.general_phenomena.map((x) => String(x)).join("\n")
				: String(d.general_phenomena || "").trim(),
			method_solutions: methods,
			metadata: metadata,
		};
	},

	/**
	 * 去掉"整体被 markdown 围栏包住"的那两行围栏。
	 *
	 * 规则：**开头若有独立成行的围栏行（` ``` ` / ` ```markdown `），去掉它；
	 * 结尾若有独立成行的围栏行，也去掉它。** 各去一次，且**只在抽取段抽完之后调用**。
	 *
	 * 四种实际会出现的输出形状都能对：
	 *   1. 有 <<<EXTRACT>>> 标记、没包围栏            → 什么都不动
	 *   2. 有标记、整段被 ```markdown 包住            → 去掉开头那行（结尾那行已被标记段吃掉）
	 *   3. 没标记、JSON 放在 ```json 围栏里           → 围栏块已被抽走，再去掉开头那行
	 *   4. 整段被包住 + JSON 又用围栏（两者叠加）      → 同上
	 * 早期版本用的是"必须首尾成对才剥"，第 3/4 种形状下会把 JSON 的收尾围栏一起吃掉，
	 * 于是抽取段静默变 null（实测被测试抓住）。
	 */
	stripFenceLines(raw) {
		let t = String(raw == null ? "" : raw);
		t = t.replace(/^\s*```[a-zA-Z0-9_+-]{0,12}\s*\r?\n/, "");
		t = t.replace(/\r?\n\s*```[a-zA-Z0-9_+-]{0,12}\s*$/, "");
		return t;
	},

	/** 解析主题调研报告（宽松：长度 / 无思考泄漏 / 不像是被截断） */
	parseReport(text) {
		const out = { report: "", problems: [] };
		out.report = this.stripFenceLines(String(text == null ? "" : text)).trim();
		if (out.report.length < 600) {
			out.problems.push("报告过短（" + out.report.length + " 字符）");
		}
		const head = out.report.slice(0, 400);
		for (const bad of ["我们需要", "用户要求", "让我来", "we need to"]) {
			if (head.indexOf(bad) >= 0) {
				out.problems.push("开头疑似思考过程（含「" + bad + "」）");
				break;
			}
		}
		if (!/^#{1,3}\s/m.test(out.report)) {
			out.problems.push("没有 markdown 小标题（不像调研报告）");
		}
		if (/[，,、]$/.test(out.report.slice(-30).trim())) {
			out.problems.push("结尾像被截断");
		}
		return out;
	},

	/* ------------------------------------------------------------ 素材 */

	/**
	 * 组装一篇论文的素材。
	 *
	 * 优先级：Zotero 里挂着的 PDF 全文 > 后端 pdf_text 缓存（按 PDF URL 的 sha1 命名，
	 * 与后端 `pdf_fulltext` 一致）> 摘要。**如实回报用了哪一种**（写进 meta.source），
	 * 因为"基于全文"和"只有摘要"的总结可信度不同，面板上要能看出来。
	 */
	/**
	 * 组装单篇素材。
	 *
	 * 全文获取链（2026-09-28 按用户要求改）：
	 *   ① 条目下**已经有 PDF** → 直接用它抽出来的全文（没索引过就先让 Zotero 索引一次）
	 *   ② 没有 PDF → 用 `pdf_url`（或由 arXiv id 拼出的 `https://arxiv.org/pdf/<id>`）**下载 PDF，
	 *      把它挂到该条目下**（存进 Zotero storage，用户在论文下就能看到这个 PDF），再抽全文
	 *   ③ 还拿不到 → 退回后端的本地全文缓存（仍是全文，只是没挂 PDF）
	 *   ④ 都没有 → **判失败**，如实说明原因
	 *
	 * ⚠️ **不再退回摘要**（用户原话：「素材不应该流转到摘要，如果找不到对应 pdf，应该先根据对应的
	 * pdf 链接下载 pdf，然后将下载好的 pdf 挂在 zotero 相应位置……再取对应的 Pdf 全文再总结」）。
	 * 所以"有摘要没 PDF"的论文现在会**明确报错**，而不是悄悄用摘要写一份可信度不同的总结。
	 * 下载好的 PDF 不删（挂到条目下那份是永久保留的；只清掉下载用的临时副本，且先核对过
	 * 附件文件确实已经在别处）。
	 */
	async paperMaterial(zian, item, paper) {
		const bits = [];
		const p = paper || {};
		bits.push("标题：" + (p.title || (item && item.getField ? item.getField("title") : "") || "(未知)"));
		if (p.authors) {
			bits.push("作者：" + this.shortAuthors(p.authors));
		}
		if (p.year) {
			bits.push("年份：" + p.year);
		}
		if (p.venue) {
			bits.push("来源：" + p.venue);
		}
		if (p.id) {
			bits.push("arXiv：" + p.id);
		}
		if (p.keywords) {
			bits.push("关键词：" + String(p.keywords).replace(/^\[|\]$/g, "").replace(/"/g, ""));
		}

		let full = "";
		let source = "none";
		const notes = [];

		// ① 条目下已有 PDF
		try {
			full = await this.zoteroFullText(item) || "";
			if (full) {
				source = "full_text";
			}
		}
		catch (e) {}

		// ② 下载 PDF → 挂到条目下 → 抽全文
		if (!full) {
			const got = await this.ensurePdfAndText(zian, item, p);
			if (got.text) {
				full = got.text;
				source = "downloaded";
			}
			else {
				notes.push(got.reason || "下载全文失败");
			}
			if (got.note) {
				notes.push(got.note);
			}
		}

		// ③ 后端本地全文缓存（仍是全文；只是这次没能把 PDF 挂到条目下）
		if (!full && p.pdfUrl) {
			try {
				const t = await this.cachedPdfText(zian, p.pdfUrl);
				if (t) {
					full = t;
					source = "full_text_cache";
					notes.push("用了后端缓存的全文（PDF 没能下载/挂载）");
				}
			}
			catch (e) {}
		}

		if (!full || full.trim().length <= 500) {
			// ④ 不回退摘要：如实报失败，让用户知道这篇缺 PDF
			const why = notes.length ? notes.join("；") : "条目下没有 PDF";
			return {
				text: "", source: "none", chars: 0,
				reason: "没有可用的 PDF 全文（" + why + "）。"
					+ "可以先把 PDF 挂到该条目下再总结 —— 按你的要求，这里不会退回用摘要。",
			};
		}

		bits.push("\n正文（从 PDF 抽取，可能有噪声）：\n" + full.trim());
		let text = bits.join("\n");
		if (text.length > ZIAN_AGENT_MATERIAL_CAP) {
			text = text.slice(0, ZIAN_AGENT_MATERIAL_CAP)
				+ "\n\n（素材已按 " + ZIAN_AGENT_MATERIAL_CAP + " 字符截断）";
		}
		return { text: text, source: source, chars: text.length, notes: notes };
	},

	/* ------------------------------------------------------------------ PDF 获取 */

	firstPromptFile: null,
	/** 提示词文件是否保留（pref extensions.zian.keepPrompt，默认关） */
	keepPrompt(zian) {
		try {
			return zian.pref("keepPrompt", false) === true;
		}
		catch (e) {
			return false;
		}
	},

	/** 下载间隔：arXiv 的限流是全局的，4 个 worker 同时下会一起被挡（串行 + 间隔） */
	pdfMinGapMs: 3000,

	/** 由库里存的 pdf_url 或 arXiv id 推出可下载的 PDF 地址 */
	pdfUrlFor(paper) {
		const direct = String((paper && paper.pdfUrl) || "").trim();
		if (/^https?:\/\/\S+$/i.test(direct)) {
			return direct;
		}
		const id = String((paper && paper.id) || "").trim();
		if (!id || id.indexOf("agent-") === 0) {
			return "";
		}
		// 新式 2501.17161v2 / 老式 cs/9901001、math.GT/0309136
		if (/^\d{4}\.\d{4,5}(v\d+)?$/.test(id) || /^[a-z\-]+(\.[A-Z]{2})?\/\d{7}(v\d+)?$/i.test(id)) {
			return "https://arxiv.org/pdf/" + id;
		}
		return "";
	},

	/** 下载串行化 + 最小间隔（见 pdfMinGapMs） */
	async withPdfGate(fn) {
		const prev = this._pdfGate || Promise.resolve();
		let release;
		this._pdfGate = new Promise((r) => { release = r; });
		await prev.catch(() => {});
		try {
			const gap = (this.pdfMinGapMs || 0) - (Date.now() - (this._pdfLastAt || 0));
			if (gap > 0) {
				await this.delay(gap);
			}
			this._pdfLastAt = Date.now();
			return await fn();
		}
		finally {
			release();
		}
	},

	delay(ms) {
		try {
			if (Zotero.Promise && typeof Zotero.Promise.delay === "function") {
				return Zotero.Promise.delay(ms);
			}
		}
		catch (e) {}
		return new Promise((resolve) => setTimeout(resolve, ms));
	},

	/** 条目下第一个 PDF 附件（没有就 null） */
	pdfAttachmentOf(item) {
		try {
			for (const id of (item && item.getAttachments ? item.getAttachments() : [])) {
				const att = Zotero.Items.get(id);
				if (att && att.isPDFAttachment && att.isPDFAttachment()) {
					return att;
				}
			}
		}
		catch (e) {}
		return null;
	},

	/**
	 * 确保条目下有一份 PDF 并拿到全文。
	 * 返回 {text, source, url, attachmentID, note, reason}
	 */
	async ensurePdfAndText(zian, item, paper) {
		if (!item || !item.id) {
			return { text: "", reason: "条目没有可用的 id" };
		}
		// ⚠️ **已经有 PDF 就绝不再下载第二份**。
		// 为什么必须在这里再判一次（不能只靠上层"取不到文字才来"）：抽不到文字的原因
		// 可能正是"这份 PDF 是扫描件/坏了"，那时若无脑下载，**每跑一次批量就会给条目多挂一份 PDF**。
		// 2026-09-28 用户实测踩到：3 篇各挂了 2 份（15:16 一份、15:17 又一份，就是因为
		// 取文字的接口当时是坏的 → 上层以为没有 PDF）。
		const existing = this.pdfAttachmentOf(item);
		if (existing) {
			const got = await this.pdfTextOf(existing);
			return {
				text: got.text || "",
				source: got.text ? "full_text" : "none",
				attachmentID: existing.id,
				existing: true,
				reason: got.text ? "" : ("条目下已有 PDF（附件 #" + existing.id + "）但抽不出文字（"
					+ (got.error || "未知原因") + "）—— 按规矩不会再下载第二份，"
					+ "请手动替换该 PDF，或删掉它再重跑"),
			};
		}
		const url = this.pdfUrlFor(paper);
		if (!url) {
			return { text: "", reason: "库里没有 pdf_url，也不是可识别的 arXiv id" };
		}
		// 下载到插件自己的目录（这一份只是中转；正式那份会进 Zotero storage）
		const dir = zian.dataPath("pdf");   // 不放 C 盘 profile：见 zian.dataPath
		try {
			await IOUtils.makeDirectory(dir, { ignoreExisting: true, createAncestors: true });
		}
		catch (e) {
			return { text: "", url: url, reason: "建下载目录失败：" + this.emsg(e) };
		}
		const tmp = zian.joinPath(dir, String(item.key || "item") + "-" + Date.now()
			+ "-" + (this._seq = (this._seq || 0) + 1) + ".pdf");

		try {
			await this.withPdfGate(() => Zotero.Attachments.downloadFile(url, tmp,
				{ enforceFileType: true }));
		}
		catch (e) {
			return { text: "", url: url,
				reason: "下载 PDF 失败（" + url + "）：" + this.emsg(e) };
		}
		zian.d("[agent] 已下载 PDF：" + url + " → " + tmp);

		// 挂到该论文条目下（importFromFile 会复制进 Zotero storage；用户要求 PDF 留在论文下）
		let att = null;
		try {
			att = await Zotero.Attachments.importFromFile({
				libraryID: item.libraryID,
				parentItemID: item.id,
				file: tmp,
				contentType: "application/pdf",
			});
		}
		catch (e) {
			return { text: "", url: url,
				reason: "PDF 已下载但挂到 Zotero 失败（文件留在 " + tmp + "）：" + this.emsg(e) };
		}
		if (!att || !att.id) {
			return { text: "", url: url, reason: "挂载 PDF 没有返回附件（文件留在 " + tmp + "）" };
		}
		zian.d("[agent] PDF 已挂到条目 " + item.key + " 下（附件 #" + att.id + "）");

		// 抽全文：直接用 PDF worker（Zotero 自己索引时用的同一条路）
		const got = await this.pdfTextOf(att);
		const text = got.text || "";
		let note = "";
		if (text) {
			// 只删下载用的临时副本；先确认附件那份文件确实在别处（防御性检查，绝不误删）
			try {
				const attPath = att.getFilePathAsync ? await att.getFilePathAsync() : null;
				if (attPath && String(attPath) !== String(tmp)) {
					await IOUtils.remove(tmp);
				}
				else {
					note = "临时副本与附件是同一个文件，已保留：" + tmp;
				}
			}
			catch (e) {
				note = "临时副本未删（" + this.emsg(e) + "）：" + tmp;
			}
		}
		else {
			// 如实报真正的原因（别再一律说"扫描件"——第一次就是这么误报的）
			note = "PDF 已挂在条目下，但没能抽出文字（" + (got.error || "未知原因")
				+ "）；下载副本留在 " + tmp;
		}
		return { text: text, source: text ? "downloaded" : "none",
			url: url, attachmentID: att.id, note: note };
	},

	/**
	 * 启动时把"我依赖的 Zotero API 到底在不在"记进诊断文件。
	 *
	 * 为什么值得占一行：2026-09-28 的翻车就是因为依赖了一个**不存在的方法**
	 * （Zotero.Fulltext.getItemContent），而它在 try/catch 里静默失败、测试又用桩把它实现了，
	 * 结果真机上所有 PDF 都被误报成"扫描件"。自检一行就能在启动日志里当场看见。
	 */
	apiSelfCheck(zian) {
		const has = (obj, path) => {
			try {
				const parts = path.split(".");
				let cur = Zotero;
				for (const p of parts) {
					cur = cur && cur[p];
				}
				return typeof cur === "function" ? "有" : "**没有**";
			}
			catch (e) {
				return "**取不到**";
			}
		};
		const list = [
			"PDFWorker.getFullText", "Attachments.downloadFile", "Attachments.importFromFile",
			"Items.get", "Fulltext.indexItems",
		];
		const parts = list.map((p) => p + "=" + has(Zotero, p));
		// Fulltext.getItemContent 是**已知不存在**的（就是它把上一版坑了）：出现才算异常
		parts.push("Fulltext.getItemContent=" + has(Zotero, "Fulltext.getItemContent") + "(预期'没有')");
		zian.d("[agent] Zotero API 自检：" + parts.join("，"));
		return parts.join("，");
	},

	emsg(e) {
		return (e && e.message) ? String(e.message) : String(e);
	},

	shortAuthors(raw) {
		try {
			const list = JSON.parse(raw);
			if (Array.isArray(list)) {
				return list.slice(0, 8).join("、") + (list.length > 8 ? " 等 " + list.length + " 人" : "");
			}
		}
		catch (e) {}
		return String(raw).slice(0, 200);
	},

	/**
	 * 取某个 PDF 附件的全文。
	 *
	 * ⚠️⚠️ 2026-09-28 的真实事故（用户实际踩到，报"可能是扫描件"）：
	 * 这里原来调的是 `Zotero.Fulltext.getItemContent(att.id)`，而
	 * **Zotero 10 根本没有这个方法**（`Zotero.Fulltext` 的公开 API 只有
	 * indexItems / canSearchContent / findTextInItems / getPages / setItemContent 等，
	 * 没有 getItemContent —— 见 omni.ja 的 xpcom/fulltext.js）。于是每次调用都抛
	 * TypeError，被 try/catch 吞掉 → 所有"下载成功"的论文都被误判成"抽不出文字（可能是扫描件）"。
	 * 更糟的是**当时的测试用桩实现了这个不存在的方法**，所以测试全绿而真机全挂。
	 * 教训：桩件只能实现**已经核对过真实存在**的 API。
	 *
	 * 现在用 Zotero 自己索引时用的那条路：
	 *   `Zotero.PDFWorker.getFullText(itemID, maxPages)` → `{text, extractedPages, totalPages}`
	 * （manager.js 的 pdf.getFulltext，本地解析 PDF，不联网）
	 */
	async pdfTextOf(att) {
		if (!att || !att.id) {
			return { text: "", error: "没有可用的 PDF 附件" };
		}
		try {
			if (!Zotero.PDFWorker || typeof Zotero.PDFWorker.getFullText !== "function") {
				return { text: "", error: "Zotero.PDFWorker.getFullText 不可用（Zotero 版本不支持）" };
			}
			const r = await Zotero.PDFWorker.getFullText(att.id, null);
			const text = (r && r.text) ? String(r.text) : "";
			if (!text.trim()) {
				return { text: "", error: "PDF 里没有文字层（抽到 "
					+ ((r && r.extractedPages) || 0) + "/" + ((r && r.totalPages) || "?")
					+ " 页）—— 可能是扫描件" };
			}
			return { text: text, pages: (r && r.totalPages) || 0,
				extractedPages: (r && r.extractedPages) || 0 };
		}
		catch (e) {
			return { text: "", error: "抽全文失败：" + this.emsg(e) };
		}
	},

	/** Zotero 自己抽的 PDF 全文（条目下挂了 PDF 附件时） */
	async zoteroFullText(item) {
		const att = this.pdfAttachmentOf(item);
		if (!att) {
			return "";
		}
		const r = await this.pdfTextOf(att);
		return r.text || "";
	},

	/**
	 * 读后端缓存的 PDF 全文：`<backend>/cache/pdf_text/<sha1(pdf_url)>.txt`。
	 *
	 * 为什么值得接：1054 篇里有 159 篇缓存了全文，而且**不用碰网络**（arXiv 有硬限流）。
	 * sha1 用 nsICryptoHash（XPCOM 里一定有），不用 Web Crypto —— 插件的代码跑在
	 * bootstrap 沙箱里，`crypto.subtle` 不保证可用。
	 */
	async cachedPdfText(zian, pdfUrl) {
		const dir = zian.pref("pdfCacheDir", "E:\\ZIAN-Papers-system\\backend\\cache\\pdf_text");
		const key = this.sha1(pdfUrl);
		if (!key) {
			return "";
		}
		const path = zian.joinPath(dir, key + ".txt");
		try {
			if (!(await zian.fileExists(path))) {
				return "";
			}
			return await IOUtils.readUTF8(path);
		}
		catch (e) {
			return "";
		}
	},

	sha1(text) {
		try {
			const hash = Cc["@mozilla.org/security/hash;1"].createInstance(Ci.nsICryptoHash);
			hash.init(hash.SHA1);
			// 必须传 UTF-8 字节：中文标题/URL 直接传字符串会按 Latin-1 处理，哈希就错了
			let bytes;
			try {
				bytes = new TextEncoder().encode(String(text));
			}
			catch (e) {
				const s = unescape(encodeURIComponent(String(text)));
				bytes = new Uint8Array(s.length);
				for (let i = 0; i < s.length; i++) {
					bytes[i] = s.charCodeAt(i) & 0xff;
				}
			}
			hash.update(bytes, bytes.length);
			const bin = hash.finish(false);
			let hex = "";
			for (let i = 0; i < bin.length; i++) {
				hex += ("0" + bin.charCodeAt(i).toString(16)).slice(-2);
			}
			return hex;
		}
		catch (e) {
			return "";
		}
	},

	/**
	 * 组装一个主题的素材：该主题下所有有八点总结的论文（标题 + id + 年份 + 总结）
	 * 加上结构化统计。总长度上限 ZIAN_AGENT_THEME_CAP。
	 */
	async themeMaterial(zian, theme) {
		const rows = await zian.store.papersByTheme(theme);
		const withSummary = rows.filter((r) => r.summary && r.summary.length > 200);
		const stats = await this.themeStats(zian, theme, rows);
		const head = [
			"主题：" + theme,
			"论文数（本主题，含多主题）：" + rows.length,
			"其中做过八点精读：" + withSummary.length,
			"年份分布：" + this.yearSpread(withSummary),
			"",
			"【结构化统计】",
			stats.md,
			"",
			"【论文精读材料】",
		].join("\n");

		const parts = [head];
		let used = head.length;
		let included = 0;
		let skipped = 0;
		for (const r of withSummary) {
			const block = "\n===== " + (r.title || "(无标题)")
				+ "（arXiv:" + (r.id || "?") + "，" + (r.year || "?") + "）=====\n"
				+ r.summary.trim() + "\n";
			if (used + block.length > ZIAN_AGENT_THEME_CAP) {
				skipped++;
				continue;
			}
			parts.push(block);
			used += block.length;
			included++;
		}
		if (skipped) {
			parts.push("\n（另有 " + skipped + " 篇因素材长度上限未纳入）");
		}
		return { text: parts.join("\n"), count: included, total: rows.length, chars: used, stats: stats };
	},

	yearSpread(rows) {
		const m = new Map();
		for (const r of rows) {
			const y = String(r.year || "").slice(0, 4) || "(未知)";
			m.set(y, (m.get(y) || 0) + 1);
		}
		return Array.from(m.entries()).sort().map(([y, n]) => y + " 年 " + n + " 篇").join(" / ")
			|| "(无年份信息)";
	},

	/**
	 * 主题的结构化统计（**纯本地聚合，不调用任何模型**）。
	 *
	 * 这就是老的 `zian-theme-stats.py` 做的事，现在放在插件里：
	 * 数据本来就在自有库的 extraction_json 里，一次遍历就能算出来，
	 * 没有任何理由为此花一次模型调用。
	 */
	async themeStats(zian, theme, rowsIn) {
		const rows = rowsIn || await zian.store.papersByTheme(theme);
		const kinds = [
			["experimental_model", "实验模型"],
			["baseline_method", "对比方法"],
			["evaluation_metric", "评估指标"],
			["dataset", "数据集"],
		];
		const counts = {};
		for (const [t] of kinds) {
			counts[t] = new Map();
		}
		let withExtract = 0;
		let withSummary = 0;
		for (const r of rows) {
			if (r.summary && r.summary.length > 200) {
				withSummary++;
			}
			let d = null;
			try {
				d = r.extractionData ? JSON.parse(r.extractionData) : null;
			}
			catch (e) {
				d = null;
			}
			const md = d && d.extract && Array.isArray(d.extract.metadata) ? d.extract.metadata : [];
			if (md.length) {
				withExtract++;
			}
			const seen = new Set();
			for (const it of md) {
				const t = it && it.type;
				const n = it && String(it.name || "").trim();
				if (!t || !n || !counts[t]) {
					continue;
				}
				const key = n.toLowerCase();
				if (seen.has(t + key)) {
					continue;
				}
				seen.add(t + key);
				const rec = counts[t].get(n) || { name: n, n: 0 };
				rec.n++;
				counts[t].set(n, rec);
			}
		}
		const lines = [];
		lines.push("论文数（本主题）：" + rows.length + "，其中有八点精读 " + withSummary
			+ " 篇、有结构化抽取 " + withExtract + " 篇");
		lines.push("年份分布：" + this.yearSpread(rows.filter((r) => r.summary && r.summary.length > 200)));
		for (const [t, label] of kinds) {
			const arr = Array.from(counts[t].values()).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
			if (!arr.length) {
				lines.push("\n### " + label + "（0 个不同项）\n- 暂无数据（该主题下还没有抽取结果）");
				continue;
			}
			lines.push("\n### " + label + "（" + arr.length + " 个不同项）");
			for (const it of arr.slice(0, 20)) {
				lines.push("- " + it.name + " — " + it.n + " 篇");
			}
			if (arr.length > 20) {
				lines.push("- …另有 " + (arr.length - 20) + " 个未列出");
			}
		}
		return { md: lines.join("\n"), counts: counts, papers: rows.length,
			withSummary: withSummary, withExtract: withExtract };
	},

	/* ------------------------------------------------------------ 执行 */

	/** 进度提示的小工具：每 5 秒报一次"已 N 秒"，调用方只要给一个写状态的函数 */
	startTicker(onProgress, label) {
		const t0 = Date.now();
		const say = (s) => {
			try {
				if (typeof onProgress === "function") {
					onProgress(s);
				}
			}
			catch (e) {}
		};
		say(label + "…");
		const id = setInterval(() => {
			say(label + "，已 " + Math.round((Date.now() - t0) / 1000) + " 秒…");
		}, 5000);
		return {
			stop() {
				clearInterval(id);
				return Math.round((Date.now() - t0) / 1000);
			},
			say: say,
		};
	},

	/**
	 * 跑一次 cbc：素材与要求写进临时文件当系统提示词，命令行只留一句短话。
	 *
	 * 返回 {ok, text, secs, error}。**不抛异常**（调用方是 UI，不该被异常打断）。
	 */
	async runCbc(zian, opts) {
		const o = opts || {};
		const cbc = zian.cbcExe();
		if (!(await zian.fileExists(cbc))) {
			return { ok: false, error: "找不到 cbc：" + cbc + "（可在设置里改「AI 通道」）" };
		}
		const dir = zian.dataPath("tmp");   // 提示词临时文件也放数据目录（D 盘）
		let sysFile = null;
		try {
			await IOUtils.makeDirectory(dir, { ignoreExisting: true, createAncestors: true });
		}
		catch (e) {
			return { ok: false, error: "建临时目录失败：" + ((e && e.message) ? e.message : e) };
		}
		sysFile = zian.joinPath(dir, (o.tag || "prompt") + "-" + Date.now()
			+ "-" + (this._seq = (this._seq || 0) + 1) + ".txt");
		try {
			await IOUtils.writeUTF8(sysFile, String(o.system || ""));
		}
		catch (e) {
			return { ok: false, error: "写提示词文件失败：" + ((e && e.message) ? e.message : e) };
		}

		// .cmd 必须经 cmd.exe 启动（CreateProcess 不能直接执行 .cmd）
		const comspec = (() => {
			try {
				const e = Services.env.get("COMSPEC");
				if (e) {
					return e;
				}
			}
			catch (err) {}
			return "C:\\Windows\\System32\\cmd.exe";
		})();
		const args = [
			"/c", cbc,
			"-p",
			// 禁掉全部工具（纯文本单发）。
			// 用 `--tools=` 而不是 `--tools ""`：空字符串是一个**空 argv 元素**，
			// 而 Gecko 的 Subprocess 在 Windows 上拼命令行时对空参数的处理没保证
			// （历史上"cbc 秒退、输出为空"就有它一份嫌疑）。`--tools=` 实测同样能解析。
			"--tools=",
			"--max-turns", "1",               // 只允许一轮，杜绝"先探索再答"
			"--no-session-persistence",       // 不把这上千次调用写进用户会话历史
			"--output-format", "text",
		];
		// 模型与推理强度可在设置里改（v0.22.2）。留空 = 不传该参数（用 cbc 自己的默认）。
		for (const extra of this.cbcModelArgs(zian)) {
			args.push(extra);
		}
		args.push("--system-prompt-file", sysFile);
		args.push(String(o.user || "按系统提示词的要求输出。"));
		this.lastArgs = args.slice();
		const t0 = Date.now();
		const keep = this.keepPrompt(zian);
		zian.d("[agent] 调用 cbc：" + cbc + " tag=" + (o.tag || "-")
			+ " 提示 " + String(o.system || "").length + " 字符"
			+ "，提示词文件 " + sysFile + (keep ? "（keepPrompt 开着，跑完保留）" : "（用完即删）"));
		const r = await zian.runProcess(comspec, args, o.timeoutMs || ZIAN_AGENT_TIMEOUT);
		const secs = Math.round((Date.now() - t0) / 1000);
		// 临时文件里含论文全文，默认用完就删（失败也删）。
		// 想看"这一次到底喂了什么"，把 pref extensions.zian.keepPrompt 设成 true —— 文件会留下，
		// 路径就在上面那行诊断里（默认关：文件里有整篇论文的正文）。
		if (keep) {
			zian.d("[agent] 提示词文件已保留（keepPrompt=开）：" + sysFile);
		}
		else {
			try {
				await IOUtils.remove(sysFile);
			}
			catch (e) {}
		}
		if (r.code !== 0 || !String(r.out || "").trim()) {
			// 失败时把**全部线索**写进诊断：真实退出码 + stderr + 命令行参数。
			// 之前这里只有一句"退出码 0，输出为空"（那个 0 还是硬编码的假值），
			// 用户和我都没法判断为什么失败 —— 见 zian.js runProcess 的注释。
			const errText = String(r.err || "").trim();
			const why = "cbc 退出码 " + r.code
				+ (errText ? "，stderr：" + errText.slice(0, 400)
					: "，stdout 与 stderr 都是空的");
			zian.d("[agent] cbc 调用失败（" + secs + "s）：" + why);
			zian.d("[agent] 失败时的命令行：cmd.exe " + args.slice(1).map((a) => {
				const s = String(a);
				return s.length > 60 ? (s.slice(0, 40) + "…<" + s.length + "字符>") : JSON.stringify(s);
			}).join(" "));
			return { ok: false, error: why, secs: secs };
		}
		zian.d("[agent] cbc 返回 " + String(r.out).length + " 字符，耗时 " + secs + "s"
			+ "（模型 " + (this.modelInArgs(args) || "cbc 默认") + "，推理强度 "
			+ (this.effortInArgs(args) || "cbc 默认") + "）");
		return { ok: true, text: String(r.out), secs: secs };
	},

	/**
	 * 给一篇论文生成八点总结 + 抽取，写进自有库。
	 *
	 * 返回 {ok, summary, extract, problems, secs, source}；失败时给的是人话原因。
	 * **重试一次**：格式不合规（缺小节等）时带着"上次缺什么"再要一次 ——
	 * 实测模型偶尔会漏一个小节，直接判失败对用户太苛刻。
	 */
	async summarizePaper(zian, item, opts) {
		const o = opts || {};
		const itemKey = item && item.key ? String(item.key) : null;
		if (!itemKey) {
			return { ok: false, error: "条目还没有 key" };
		}
		const paper = o.paper || await zian.store.getPaper(itemKey);
		const mat = await this.paperMaterial(zian, item, paper);
		if (!mat.text) {
			return { ok: false, error: mat.reason || "没有可用素材" };
		}
		const ticker = this.startTicker(o.onProgress, "已提交给 cbc");
		let lastProblems = [];
		try {
			const sys = this.systemPromptFor(zian, "summary");
			zian.d("[agent] 单篇总结用" + sys.source + "的系统提示词（" + sys.text.length + " 字符）");
			for (let attempt = 1; attempt <= 2; attempt++) {
				const user = attempt === 1
					? "按系统提示词的要求，为素材里这篇论文输出八点总结与 EXTRACT JSON。"
					: ("上次输出不合要求：" + lastProblems.join("；")
						+ "。请严格按系统提示词的格式**重新输出一遍完整内容**，"
						+ "八个 `## N. 标题` 一个都不能少，末尾的 <<<EXTRACT>>> JSON 也要有。");
				const r = await this.runCbc(zian, {
					system: sys.text + mat.text,
					user: user,
					tag: "summary",
					timeoutMs: o.timeoutMs || ZIAN_AGENT_TIMEOUT,
				});
				if (!r.ok) {
					return { ok: false, error: r.error, secs: r.secs, source: mat.source };
				}
				const parsed = this.parseSummary(r.text);
				lastProblems = parsed.problems;
				const fatal = parsed.problems.filter((p) =>
					p.indexOf("缺少小节") === 0 || p.indexOf("输出为空") === 0
					|| p.indexOf("正文过短") === 0 || p.indexOf("思考过程") > 0);
				if (!fatal.length) {
					const secs = ticker.stop();
					const meta = {
						model: "cbc(agent)",
						at: new Date().toISOString(),
						source: mat.source,
						problems: parsed.problems,
					};
					const extraction = parsed.extract
						? JSON.stringify({ extract: parsed.extract, meta: meta })
						: "";
					/*
					 * 只写 **AI 拥有的字段**：
					 *   · summary / extraction_data / provider / model / at —— 本来就是 AI 产物
					 *   · general_phenomena / method_solutions_json —— AI 原值，
					 *     人工层的覆盖在 manual_phenomena / manual_solutions，所以刷新它们是安全的
					 *   · core_question —— **只在为空时才填**：它是面板上可直接编辑的字段，
					 *     用户可能手打过。重新生成总结属于"刷新 AI 产物"，
					 *     不该把用户输入冲掉（宁可让这个字段旧一点，也不能静默销毁用户数据）。
					 */
					const aiCore = (parsed.extract && parsed.extract.core_question)
						? parsed.extract.core_question : "";
					const keepCore = String((paper && paper.coreQuestion) || "").trim();
					await zian.store.upsertPaper(itemKey, {
						summary: parsed.summary,
						extractionData: extraction,
						summaryProvider: "cbc",
						summaryModel: meta.model,
						summaryAt: meta.at,
						generalPhenomena: parsed.extract ? parsed.extract.general_phenomena : paper.generalPhenomena,
						methodSolutionsJson: (parsed.extract && parsed.extract.method_solutions.length)
							? JSON.stringify(parsed.extract.method_solutions) : paper.methodSolutionsJson,
						coreQuestion: keepCore ? keepCore : aiCore,
					});
					if (keepCore && aiCore && keepCore !== aiCore) {
						zian.d("[agent] 核心问题已有用户输入，本次 AI 抽取值未覆盖（保留「"
							+ keepCore.slice(0, 20) + "…」）");
					}
					zian.d("[agent] 总结已写入自有库 " + itemKey + "：正文 "
						+ parsed.summary.length + " 字符，抽取 "
						+ (parsed.extract ? (parsed.extract.metadata.length + " 条元数据") : "无")
						+ "，第 " + attempt + " 次尝试，素材来源 " + mat.source);
					// 书目字段（标题 / arXiv / 作者 / 年份…）以**条目自身**为准补空：
					// 只写 AI 字段这一步不知道标题，手拖进来的 PDF 条目会缺标题与 arXiv 号
					//（实测那 2 篇就是），所以这里回手把条目自己的书目信息补进去。
					try {
						await zian.fillBibFromItem(item, null);
					}
					catch (e) {
						zian.d("[agent] 书目补空失败（不影响总结）：" + ((e && e.message) ? e.message : e));
					}
					return {
						ok: true, summary: parsed.summary, extract: parsed.extract,
						problems: parsed.problems, secs: secs, source: mat.source,
						attempt: attempt,
					};
				}
				zian.d("[agent] 第 " + attempt + " 次输出不合要求：" + fatal.join("；"));
			}
			ticker.stop();
			// 自定义提示词最常见的坑：把八个小节标题删了/改了 → 每次都被"缺小节"拦下。
			// 这里直接把原因指出来，别让用户对着"缺小节"猜。
			const customHint = (sys.custom && lastProblems.some((p) => p.indexOf("缺少小节") === 0))
				? "；提示：你在设置里自定义了总结提示词，但校验要求八个小节标题**逐字出现**"
					+ "（## 1. 问题与场景定义 … ## 8. 评估指标与关键发现），"
					+ "请补齐它们，或在设置里点「清空」回到内置默认"
				: "";
			return {
				ok: false,
				error: "cbc 两次输出都不合格式：" + lastProblems.join("；")
					+ "（没有写库，避免把半截内容存进库）" + customHint,
				problems: lastProblems, source: mat.source,
			};
		}
		finally {
			ticker.stop();
		}
	},

	/**
	 * 生成一个主题的调研报告，写进自有库的主题表。
	 */
	async generateThemeReport(zian, theme, opts) {
		const o = opts || {};
		if (!theme) {
			return { ok: false, error: "没有指定主题" };
		}
		const mat = await this.themeMaterial(zian, theme);
		if (!mat.count) {
			return {
				ok: false,
				error: "该主题下还没有做过八点精读的论文（0/" + mat.total
					+ "），先给论文生成总结再写报告 —— 否则模型只能凭空编。",
			};
		}
		const ticker = this.startTicker(o.onProgress, "已提交给 cbc");
		const sys = this.systemPromptFor(zian, "theme");
		zian.d("[agent] 主题报告用" + sys.source + "的系统提示词（" + sys.text.length + " 字符）");
		try {
			const r = await this.runCbc(zian, {
				system: sys.text + mat.text,
				user: "按系统提示词的要求，为这个主题写一份调研报告（覆盖材料里的 "
					+ mat.count + " 篇论文）。",
				tag: "theme",
				timeoutMs: o.timeoutMs || ZIAN_AGENT_THEME_TIMEOUT,
			});
			if (!r.ok) {
				return { ok: false, error: r.error, secs: r.secs };
			}
			const parsed = this.parseReport(r.text);
			const fatal = parsed.problems.filter((p) => p.indexOf("过短") > 0
				|| p.indexOf("思考过程") > 0 || p.indexOf("不像调研报告") > 0);
			if (fatal.length) {
				ticker.stop();
				return { ok: false, error: "cbc 输出不合要求：" + fatal.join("；") + "（没有写库）",
					problems: parsed.problems };
			}
			const secs = ticker.stop();
			await zian.store.upsertTheme(theme, {
				analysis: parsed.report,
				analysisModel: "cbc(agent)",
				analysisAt: new Date().toISOString(),
				paperCount: mat.count,
				source: "cbc",
			});
			zian.d("[agent] 主题报告已写入自有库 " + theme + "：" + parsed.report.length
				+ " 字符（覆盖 " + mat.count + "/" + mat.total + " 篇），耗时 " + secs + "s");
			return { ok: true, report: parsed.report, secs: secs, papers: mat.count,
				problems: parsed.problems };
		}
		finally {
			ticker.stop();
		}
	},

	/**
	 * 只重算结构化统计（**不调模型**）：把本地聚合结果写进主题表。
	 */
	async refreshThemeStats(zian, theme) {
		if (!theme) {
			return { ok: false, error: "没有指定主题" };
		}
		const stats = await this.themeStats(zian, theme);
		await zian.store.upsertTheme(theme, {
			stats: stats.md,
			statsAt: new Date().toISOString(),
			paperCount: stats.withSummary,
			source: "local",
		});
		zian.d("[agent] 主题统计已重算（本地聚合，0 次模型调用）：" + theme
			+ "，论文 " + stats.papers + "，有精读 " + stats.withSummary
			+ "，有抽取 " + stats.withExtract);
		return { ok: true, stats: stats };
	},

	/* ------------------------------------------------------------ 批量 */

	/**
	 * 批量生成总结（**并行跑 cbc**，用户明确要求可以并行 10 个）。
	 *
	 * 设计要点（都是踩过的教训）：
	 *   1. **每个进程独立**：cbc 之间没有共享状态，所以并行是安全的；
	 *      但并行数要可配（默认 4）—— 并行太高会一起撞限流，反而更慢。
	 *   2. **可中断**：`ctl.stop = true` 之后不再派新任务，已在跑的那几个跑完即止。
	 *      批量可能跑几小时（实测单篇约 200 秒），没开关是不可接受的。
	 *   3. **逐篇落库**：不攒到最后一次性写。中断/崩溃时已完成的部分就是已完成。
	 *   4. **进度落到 diag**：没有专门窗口，进度写进 zian-diag.json 的
	 *      `[agent] 批量 N/总` 行，用户随时能看。
	 */
	async batchSummarize(zian, items, opts) {
		const o = opts || {};
		const parallel = Math.max(1, Math.min(10, parseInt(o.parallel, 10) || 4));
		const ctl = o.ctl || { stop: false };
		const list = (items || []).slice();
		const t0 = Date.now();
		const res = { total: list.length, done: 0, ok: 0, failed: 0, stopped: false,
			failures: [], secs: 0 };
		if (!list.length) {
			res.secs = 0;
			return res;
		}
		zian.d("[agent] 批量总结开始：共 " + list.length + " 篇，并行 " + parallel
			+ "，单篇超时 " + Math.round(ZIAN_AGENT_TIMEOUT / 60000) + " 分钟");
		let idx = 0;
		const worker = async () => {
			while (!ctl.stop) {
				const i = idx++;
				if (i >= list.length) {
					return;
				}
				const item = list[i];
				let r = null;
				try {
					// 每篇都重新读一次库行（前一篇可能刚被别的 worker 写过）
					r = await this.summarizePaper(zian, item, { onProgress: null });
					if (r && r.ok) {
						res.ok++;
					}
					else {
						res.failed++;
						res.failures.push({ key: item.key, error: (r && r.error) || "未知" });
					}
				}
				catch (e) {
					r = null;
					res.failed++;
					res.failures.push({ key: item.key, error: String((e && e.message) ? e.message : e) });
				}
				res.done++;
				/*
				 * 逐篇回调给调用方（现在用于**立刻刷新这一篇的 Zotero 笔记**）。
				 *
				 * 为什么要回调而不是让 agent 自己去写笔记：写笔记是 ZIAN（zian.js）的职责，
				 * agent 只管"素材 → 模型 → 落库"。分层保持住，测试各自也更好写。
				 *
				 * 为什么必须做这件事：笔记原来只在"在面板里点开这篇论文"时才写，
				 * 批量跑完不刷新 → 库里是新的全文总结、笔记还是旧的（2026-10-02 实测：
				 * 被插件重做过全文总结的 54 篇，笔记 54/54 全是旧的），用户看笔记就会
				 * 以为"模型只读了摘要"。失败也回调（由调用方决定要不要动笔记）。
				 */
				if (o.onItemDone) {
					try {
						await o.onItemDone(item, r);
					}
					catch (e) {
						zian.d("[agent] onItemDone 回调失败 " + (item && item.key) + ": "
							+ ((e && e.message) ? e.message : e));
					}
				}
				if (res.done % 5 === 0 || res.done === list.length) {
					zian.d("[agent] 批量进度 " + res.done + "/" + list.length
						+ "（成功 " + res.ok + "，失败 " + res.failed + "，已 "
						+ Math.round((Date.now() - t0) / 1000) + " 秒）");
					try {
						zian.flushDiag();
					}
					catch (e) {}
				}
				if (o.onProgress) {
					try {
						o.onProgress(res, item);
					}
					catch (e) {}
				}
			}
		};
		const workers = [];
		for (let k = 0; k < Math.min(parallel, list.length); k++) {
			workers.push(worker());
		}
		await Promise.all(workers);
		res.stopped = !!ctl.stop;
		res.secs = Math.round((Date.now() - t0) / 1000);
		zian.d("[agent] 批量总结结束：" + res.done + "/" + list.length + "，成功 " + res.ok
			+ "，失败 " + res.failed + (res.stopped ? "（被用户停止）" : "")
			+ "，耗时 " + res.secs + " 秒");
		try {
			zian.flushDiag();
		}
		catch (e) {}
		return res;
	},

	/**
	 * 作用域内"还没有八点总结"的条目（批量任务的默认范围）。
	 *
	 * 只依赖 Zotero 侧（条目 + 文件夹），不查库：自有库里有没有总结由
	 * summarizePaper 自己判断（每次都会重读库行），这里只负责"给一批候选"。
	 */
};
