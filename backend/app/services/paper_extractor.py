"""
论文结构化提取服务

使用可插拔的 LLM 客户端，从论文标题/摘要/总结中提取结构化信息：
实验模型、对比方法、评估指标、数据集、核心问题、实验现象、问题-解决方案。
"""
import asyncio
import json
import re
from typing import Any, Optional

from app.logging_config import get_logger
from app.services.llm_providers import get_llm_client, LLMNotConfiguredError
from app.services.llm_providers.factory import create_llm_client
from app.config import LLMConfig

logger = get_logger(__name__)

# metadata 项允许的分类，用于主题页统计图表聚合
METADATA_TYPES = ("experimental_model", "baseline_method", "evaluation_metric", "dataset")

_EXTRACTION_SYSTEM_PROMPT = """你是一位专业的学术论文信息抽取专家。请仔细阅读给定的论文标题、摘要（及总结，如有），
从中抽取结构化信息，严格以 JSON 对象输出，不要包含任何 Markdown 代码块标记或额外说明文字。

JSON 结构如下：
{
  "metadata": [
    {"type": "experimental_model", "name": "论文提出或使用的实验模型名称"},
    {"type": "baseline_method", "name": "对比的基线方法名称"},
    {"type": "evaluation_metric", "name": "评估指标名称"},
    {"type": "dataset", "name": "使用的数据集名称"}
  ],
  "core_question": "论文试图解决的核心问题（1-3句话中文描述）",
  "general_phenomena": ["观察到的实验现象1", "观察到的实验现象2"],
  "method_solutions": {"遇到的问题1": "对应的解决手段1", "遇到的问题2": "对应的解决手段2"}
}

要求：
1. metadata 数组中 type 字段只能是 experimental_model / baseline_method / evaluation_metric / dataset 四种之一；
   同一类别可以有多条，如果论文未明确提及某一类别，可以不输出该类别的条目。
2. 所有内容使用中文（专有名词、模型名、数据集名可保留英文原名）。
3. 如果信息不足以判断，对应字段可以返回空数组或空字符串，不要编造。
4. 严格输出合法 JSON，不要输出任何 JSON 之外的文字。"""


def _build_context(title: str, summary: str, abstract: str = "") -> str:
    parts = [f"论文标题: {title}"]
    if abstract:
        parts.append(f"\n论文摘要:\n{abstract}")
    if summary:
        parts.append(f"\n论文总结:\n{summary}")
    context = "\n".join(parts)
    max_chars = 30_000
    if len(context) > max_chars:
        context = context[:max_chars]
    return context


def _extract_json(raw_response: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象（兼容包裹在 ```json ... ``` 中的情况）。"""
    text = raw_response.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        # 兜底：截取第一个 { 到最后一个 } 之间的内容
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _normalize_result(parsed: dict[str, Any]) -> dict[str, Any]:
    """校验并归一化解析结果，过滤非法字段。"""
    metadata_raw = parsed.get("metadata") or []
    metadata: list[dict[str, str]] = []
    if isinstance(metadata_raw, list):
        for item in metadata_raw:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type", "")).strip()
            name = str(item.get("name", "")).strip()
            if item_type in METADATA_TYPES and name:
                metadata.append({"type": item_type, "name": name})

    core_question = str(parsed.get("core_question") or "").strip()

    phenomena_raw = parsed.get("general_phenomena") or []
    general_phenomena = [str(x).strip() for x in phenomena_raw if str(x).strip()] if isinstance(phenomena_raw, list) else []

    solutions_raw = parsed.get("method_solutions") or {}
    method_solutions = (
        {str(k): str(v) for k, v in solutions_raw.items() if str(k).strip() and str(v).strip()}
        if isinstance(solutions_raw, dict)
        else {}
    )

    return {
        "metadata": metadata,
        "core_question": core_question,
        "general_phenomena": general_phenomena,
        "method_solutions": method_solutions,
    }


async def extract_paper_content(
    title: str,
    summary: str = "",
    abstract: str = "",
    temperature: float = 0.2,
    max_tokens: int = 4096,
    llm_config: Optional[LLMConfig] = None,
    usage_scenario: str = "论文结构化提取",
) -> dict[str, Any]:
    """
    对单篇论文进行结构化信息提取。

    Returns:
        {"success": bool, "data": {...} | None, "raw_response": str, "message": str}
    """
    try:
        context = _build_context(title, summary, abstract)
        messages = [
            {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": context},
        ]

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

        try:
            parsed = _extract_json(raw_response)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.error(f"论文提取结果解析失败: {exc}; raw={raw_response[:500]}")
            return {
                "success": False,
                "error": "PARSE_FAILED",
                "message": f"模型输出无法解析为 JSON: {exc}",
                "raw_response": raw_response,
            }

        normalized = _normalize_result(parsed)
        return {
            "success": True,
            "data": normalized,
            "raw_response": raw_response,
        }

    except LLMNotConfiguredError as e:
        logger.error(f"LLM 未配置: {e}")
        return {"success": False, "error": "LLM_NOT_CONFIGURED", "message": str(e), "raw_response": ""}
    except Exception as e:
        logger.error(f"论文提取失败: {e}")
        return {"success": False, "error": "EXTRACTION_FAILED", "message": str(e), "raw_response": ""}
