"""
论文总结服务

使用可插拔的 LLM 客户端生成结构化论文总结
"""
import asyncio
import re
from typing import Any, Optional

from app.config import LLMConfig, get_runtime_paper_summary_prompt, settings
from app.logging_config import get_logger
from app.services.llm_providers import get_llm_client, LLMNotConfiguredError
from app.services.llm_providers.factory import create_llm_client

logger = get_logger(__name__)

# Markdown 标题 -> 字段名的映射
SECTION_FIELD_MAP = [
    ("问题与场景定义", "problem_definition"),
    ("已有工作的缺陷与不足", "prior_work_limitations"),
    ("论文的创新点", "innovations"),
    ("核心方法与关键技术", "method"),
    ("实验数据集与预处理", "datasets_preprocessing"),
    ("目标实验模型", "target_model"),
    ("对比方法及其适配调整", "baselines_adaptation"),
    ("评估指标与关键发现", "metrics_findings"),
]

# 匹配 Markdown 标题的正则
_HEADING_PATTERN = re.compile(r"^#{1,3}\s*\d+[.、]\s*(.+?)\s*$", re.MULTILINE)

# 最大上下文长度（字符数）
MAX_CONTEXT_CHARS = 60_000

# 超长正文截断策略：前 75% + 后 25%（保住引言/方法与结论部分），
# 避免纯头截断在中间丢内容、也避免纯尾截断丢掉开篇。
_TRUNCATE_HEAD_RATIO = 0.75


def _truncate_content(content: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """把超长正文截到 max_chars：取开头一段 + 结尾一段，中间省略。"""
    if len(content) <= max_chars:
        return content
    head_len = int(max_chars * _TRUNCATE_HEAD_RATIO)
    tail_len = max_chars - head_len
    logger.warning(
        f"论文正文过长，从 {len(content)} 字符截断到 {max_chars} 字符"
        f"（保留开头 {head_len} 与结尾 {tail_len}）"
    )
    return (
        content[:head_len]
        + "\n\n[中间内容过长已省略]\n\n"
        + content[-tail_len:]
    )


def _load_prompt(
    filename: str = "paper_summary_prompt.txt", override: Optional[str] = None
) -> str:
    """加载提示词模板"""
    prompt_path = settings.base_dir / "prompts" / filename
    if not prompt_path.exists():
        raise FileNotFoundError(f"提示词模板文件不存在: {prompt_path}")
    return override or get_runtime_paper_summary_prompt() or prompt_path.read_text(encoding="utf-8")


def _build_paper_context(title: str, abstract: str, content: Optional[str] = None) -> str:
    """
    构建论文上下文

    Args:
        title: 论文标题
        abstract: 论文摘要
        content: 论文全文（可选）

    Returns:
        格式化的上下文文本
    """
    parts = [f"论文标题: {title}", f"\n论文摘要:\n{abstract}"]

    if content:
        parts.append(f"\n论文正文:\n{content}")

    context = "\n".join(parts)

    # 截断过长的上下文
    if len(context) > MAX_CONTEXT_CHARS and content:
        # 正文通常是超长部分：完整保留标题与摘要，只对正文做头尾截断
        prefix = f"论文标题: {title}\n\n论文摘要:\n{abstract}\n\n论文正文:\n"
        budget = MAX_CONTEXT_CHARS - len(prefix)
        if budget > 0:
            context = prefix + _truncate_content(content, budget)
    elif len(context) > MAX_CONTEXT_CHARS:
        logger.warning(f"论文内容过长，从 {len(context)} 截断到 {MAX_CONTEXT_CHARS} 字符")
        context = context[:MAX_CONTEXT_CHARS]

    return context


def _parse_sections(raw_response: str) -> dict[str, str]:
    """
    解析 LLM 返回的 Markdown 格式内容

    Args:
        raw_response: LLM 返回的原始文本

    Returns:
        解析后的各个字段字典
    """
    matches = list(_HEADING_PATTERN.finditer(raw_response))
    result = {field: "" for _, field in SECTION_FIELD_MAP}

    if not matches:
        logger.warning("LLM 返回内容中未找到 Markdown 标题，尝试整体作为 method 字段")
        result["method"] = raw_response.strip()
        return result

    for idx, match in enumerate(matches):
        heading_text = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_response)
        body = raw_response[start:end].strip()

        # 匹配对应的字段
        matched_field = None
        for keyword, field in SECTION_FIELD_MAP:
            if keyword in heading_text:
                matched_field = field
                break

        if matched_field:
            result[matched_field] = body
        else:
            logger.warning(f"未能识别的标题: {heading_text}")

    return result


async def summarize_paper(
    title: str,
    abstract: str,
    content: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 16384,
    llm_config: Optional[LLMConfig] = None,
    system_prompt: Optional[str] = None,
    usage_scenario: str = "论文总结",
) -> dict[str, Any]:
    """
    生成论文总结

    Args:
        title: 论文标题
        abstract: 论文摘要
        content: 论文全文（可选，如果有 PDF 解析内容）
        temperature: 采样温度
        max_tokens: 最大生成 token 数

    Returns:
        包含各字段总结的字典
    """
    try:
        # 加载提示词模板
        prompt_template = _load_prompt(override=system_prompt)

        # 构建上下文
        paper_context = _build_paper_context(title, abstract, content)

        # 构建消息
        messages = [
            {"role": "system", "content": prompt_template},
            {"role": "user", "content": paper_context},
        ]

        # 调用当前总结任务所选的模型；未指定时保持旧的全局配置行为。
        client = (
            create_llm_client(llm_config.provider, config=llm_config)
            if llm_config else get_llm_client()
        )
        # LLM 调用是同步 HTTP 请求，放到线程池中执行避免阻塞事件循环
        loop = asyncio.get_running_loop()
        raw_response = await loop.run_in_executor(
            None,
            lambda: client.chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                usage_scenario=usage_scenario,
            ),
        )

        # 解析结果
        sections = _parse_sections(raw_response)
        sections["raw_response"] = raw_response

        return {
            "success": True,
            "data": sections,
        }

    except LLMNotConfiguredError as e:
        logger.error(f"LLM 未配置: {e}")
        return {
            "success": False,
            "error": "LLM_NOT_CONFIGURED",
            "message": str(e),
        }
    except Exception as e:
        logger.error(f"生成论文总结失败: {e}")
        return {
            "success": False,
            "error": "SUMMARY_FAILED",
            "message": str(e),
        }


async def chat_about_paper(
    title: str,
    abstract: str,
    summary: Optional[str],
    message: str,
    history: list[dict[str, str]],
    temperature: float = 0.3,
    max_tokens: int = 2048,
    llm_config: Optional[LLMConfig] = None,
    usage_scenario: str = "论文 AI 对话",
) -> dict[str, Any]:
    """
    基于论文标题/摘要/已有总结，与用户进行多轮问答。

    Args:
        title: 论文标题
        abstract: 论文摘要
        summary: 论文已有总结（可为空）
        message: 本轮用户提问
        history: 此前的对话历史（OpenAI 消息格式，不含本轮提问）
        temperature: 采样温度
        max_tokens: 最大生成 token 数
        llm_config: 指定的 LLM 配置（为空则使用全局默认）

    Returns:
        {"success": True, "data": {"reply": str}} 或 {"success": False, "error", "message"}
    """
    try:
        paper_context_parts = [f"论文标题: {title}"]
        if abstract:
            paper_context_parts.append(f"论文摘要:\n{abstract}")
        if summary and summary.strip() and not summary.startswith("[SUMMARY_FAILED]"):
            paper_context_parts.append(f"已有总结:\n{summary}")
        paper_context = "\n\n".join(paper_context_parts)
        if len(paper_context) > MAX_CONTEXT_CHARS:
            paper_context = paper_context[:MAX_CONTEXT_CHARS]

        system_prompt = (
            "你是一位学术论文助手，正在与用户讨论下面这篇论文。请基于论文的标题、摘要与已有总结，"
            "准确、简明地回答用户的问题；如信息不足以确定答案，请明确说明并给出合理推测，不要编造不存在的实验数据。"
            "使用中文回答，可使用 Markdown 格式（如需要）。\n\n"
            f"{paper_context}"
        )

        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": message})

        client = (
            create_llm_client(llm_config.provider, config=llm_config)
            if llm_config else get_llm_client()
        )
        # LLM 调用是同步 HTTP 请求，放到线程池中执行避免阻塞事件循环
        loop = asyncio.get_running_loop()
        reply = await loop.run_in_executor(
            None,
            lambda: client.chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                usage_scenario=usage_scenario,
            ),
        )

        return {"success": True, "data": {"reply": reply}}

    except LLMNotConfiguredError as e:
        logger.error(f"LLM 未配置: {e}")
        return {"success": False, "error": "LLM_NOT_CONFIGURED", "message": str(e)}
    except Exception as e:
        logger.error(f"论文对话失败: {e}")
        return {"success": False, "error": "CHAT_FAILED", "message": str(e)}


async def refine_summary_with_chat(
    title: str,
    current_summary: Optional[str],
    history: list[dict[str, str]],
    temperature: float = 0.3,
    max_tokens: int = 16384,
    llm_config: Optional[LLMConfig] = None,
    usage_scenario: str = "AI 对话融合总结",
) -> dict[str, Any]:
    """
    将一段对话问答中的有效信息智能融合进论文总结，生成更新后的总结全文。

    Args:
        title: 论文标题
        current_summary: 当前总结（可为空）
        history: 需要融入的对话历史（OpenAI 消息格式，含 user/assistant 轮次）
        temperature: 采样温度
        max_tokens: 最大生成 token 数
        llm_config: 指定的 LLM 配置

    Returns:
        {"success": True, "data": {"summary": str}} 或 {"success": False, "error", "message"}
    """
    try:
        conversation_lines = []
        for msg in history:
            role_label = "用户" if msg.get("role") == "user" else "助手"
            conversation_lines.append(f"{role_label}: {msg.get('content', '')}")
        conversation_text = "\n".join(conversation_lines)

        has_summary = bool(current_summary and current_summary.strip() and not current_summary.startswith("[SUMMARY_FAILED]"))
        current_summary_text = current_summary if has_summary else "（暂无总结）"

        system_prompt = (
            "你是一位学术论文总结编辑。你会收到一篇论文的标题、当前总结（可能为空），"
            "以及用户与 AI 助手关于这篇论文的一段问答对话。"
            "请将该对话中确认无误、有价值的信息自然地融入总结全文，保持原总结的 Markdown 结构与写作风格；"
            "如原总结为空，请基于对话内容合理组织出一份结构清晰的总结。"
            "不要简单地在末尾追加对话记录，而要将信息融合改写进相应章节。"
            "直接输出融合后的完整总结全文（Markdown），不要输出额外的说明文字。"
        )
        user_content = (
            f"论文标题: {title}\n\n"
            f"当前总结:\n{current_summary_text}\n\n"
            f"对话记录:\n{conversation_text}"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        client = (
            create_llm_client(llm_config.provider, config=llm_config)
            if llm_config else get_llm_client()
        )
        # LLM 调用是同步 HTTP 请求，放到线程池中执行避免阻塞事件循环
        loop = asyncio.get_running_loop()
        new_summary = await loop.run_in_executor(
            None,
            lambda: client.chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                usage_scenario=usage_scenario,
            ),
        )

        return {"success": True, "data": {"summary": new_summary}}

    except LLMNotConfiguredError as e:
        logger.error(f"LLM 未配置: {e}")
        return {"success": False, "error": "LLM_NOT_CONFIGURED", "message": str(e)}
    except Exception as e:
        logger.error(f"总结融合失败: {e}")
        return {"success": False, "error": "REFINE_FAILED", "message": str(e)}


async def quick_summarize(
    title: str,
    abstract: str,
    max_length: int = 500,
) -> dict[str, Any]:
    """
    快速总结（基于标题和摘要）

    Args:
        title: 论文标题
        abstract: 论文摘要
        max_length: 总结最大长度

    Returns:
        简短总结
    """
    try:
        messages = [
            {
                "role": "system",
                "content": f"你是一位学术论文专家。请用 {max_length} 字以内的中文，简明扼要地总结这篇论文的核心贡献。",
            },
            {
                "role": "user",
                "content": f"标题: {title}\n\n摘要: {abstract}",
            },
        ]

        client = get_llm_client()
        # LLM 调用是同步 HTTP 请求，放到线程池中执行避免阻塞事件循环
        loop = asyncio.get_running_loop()
        summary = await loop.run_in_executor(
            None,
            lambda: client.chat(
                messages=messages,
                temperature=0.3,
                max_tokens=1024,
            ),
        )

        return {
            "success": True,
            "data": {"summary": summary},
        }

    except Exception as e:
        logger.error(f"快速总结失败: {e}")
        return {
            "success": False,
            "error": "QUICK_SUMMARY_FAILED",
            "message": str(e),
        }
