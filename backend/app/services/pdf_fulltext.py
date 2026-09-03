"""
PDF 全文获取与文本抽取

论文总结默认会先下载 PDF、抽取全文文本后再调用 LLM（见 papers.py 的
``/papers/{id}/summarize`` 与 :func:`summarize_paper`），避免只依据标题与摘要
生成总结。抽取结果按 PDF URL 哈希缓存到 ``cache/pdf_text/`` 目录，
重复总结同一篇论文时直接复用，无需反复下载与解析。

依赖：``pypdf``（见 requirements.txt）。未安装时抛出带安装指引的 ValueError，
调用方会降级为“仅标题+摘要”总结并在返回中携带说明。
"""
from __future__ import annotations

import hashlib
import io
import re
import time
from typing import Tuple

import httpx

from app.config import CACHE_DIR
from app.logging_config import get_logger

logger = get_logger(__name__)

PDF_CACHE_DIR = CACHE_DIR / "pdf_text"
PDF_DOWNLOAD_TIMEOUT = httpx.Timeout(30.0, connect=8.0)  # 秒；连接快速失败避免拖垮批量流程
PDF_MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024  # 80MB 上限，避免异常大文件拖垮内存
PDF_MIN_TEXT_CHARS = 200  # 抽取文本低于该阈值视为失败（大概率是扫描版/图片型 PDF）
PDF_RETRY_FAILURE_TTL = 3600  # 秒：下载失败的 URL 在 1 小时内不再重试（批量重新总结时避免反复超时）
_HEADERS = {"User-Agent": "ZIAN-Papers-Summarizer/2.0"}

try:  # pragma: no cover - 仅在未安装依赖时进入 except 分支
    from pypdf import PdfReader as _PdfReader
except Exception:  # pragma: no cover
    _PdfReader = None

# 参考文献/附录等结尾章节，通常没有可总结的正文信息，抽取后截掉以节省上下文
_REFERENCE_HEADING = re.compile(r"(?im)^\s*(?:references|bibliography)\s*$")
_WHITESPACE_RUN = re.compile(r"[ \t]+")
_NEWLINE_RUN = re.compile(r"\n{3,}")


def _cache_dir() -> None:
    """确保 PDF 文本缓存目录存在（幂等，多进程并发创建安全）。"""
    PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _normalize_text(text: str) -> str:
    """折叠多余空白，减少送入 LLM 的无效字符。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WHITESPACE_RUN.sub(" ", text)
    text = _NEWLINE_RUN.sub("\n\n", text)
    return text.strip()


def _strip_references(text: str) -> str:
    """截断结尾的 References / Bibliography 章节（保留正文部分）。"""
    matches = list(_REFERENCE_HEADING.finditer(text))
    if not matches:
        return text
    cut = matches[-1].start()
    head = text[:cut].rstrip()
    return head if head.strip() else text


def _extract_pdf_text(data: bytes) -> str:
    """使用 pypdf 抽取 PDF 各页文本。"""
    if _PdfReader is None:
        raise ValueError(
            "缺少 PDF 解析依赖 pypdf，请在后端执行 `pip install pypdf` 后重试"
        )
    try:
        reader = _PdfReader(io.BytesIO(data))
    except Exception as exc:  # 加密/损坏等解析错误
        raise ValueError(f"PDF 解析失败：{exc}") from exc
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:  # pragma: no cover - 无法解密时继续尝试逐页抽取
            pass
    pages = []
    for page in getattr(reader, "pages", []) or []:
        try:
            page_text = page.extract_text() or ""
        except Exception:  # 单页失败不阻塞整篇
            page_text = ""
        pages.append(page_text)
    return "\n".join(pages)


def _normalize_pdf_url(url: str) -> str:
    """归一化 PDF 链接：arXiv abs 页面转成 pdf 直链，便于直接下载。"""
    url = url.strip()
    if "arxiv.org/abs/" in url:
        # https://arxiv.org/abs/1706.03762 -> https://arxiv.org/pdf/1706.03762
        url = url.split("?", 1)[0]
        url = url.replace("/abs/", "/pdf/", 1)
        if not url.lower().endswith(".pdf"):
            url += ".pdf"
    return url


def _download_pdf(pdf_url: str) -> bytes:
    """下载 PDF 二进制内容（流式读取，带大小上限与超时）。"""
    data = bytearray()
    with httpx.Client(
        timeout=PDF_DOWNLOAD_TIMEOUT, follow_redirects=True, headers=_HEADERS
    ) as client:
        with client.stream("GET", pdf_url) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > PDF_MAX_DOWNLOAD_BYTES:
                    raise ValueError(
                        f"PDF 超过 {PDF_MAX_DOWNLOAD_BYTES // (1024 * 1024)}MB 大小限制"
                    )
    if not data.startswith(b"%PDF"):
        raise ValueError("下载内容不是有效的 PDF 文件")
    return bytes(data)


def fetch_pdf_text(pdf_url: str) -> Tuple[str, str]:
    """下载 PDF 并抽取全文文本。

    Args:
        pdf_url: 论文的 PDF 链接（允许为空字符串，此时抛出 ValueError）

    Returns:
        (text, source) —— source 恒为 ``"full_text"``；
        任何失败（无链接 / 下载失败 / 非 PDF / 解析失败 / 文本过少）都会抛出
        ValueError，由调用方捕获后降级为“仅标题+摘要”总结。

    Raises:
        ValueError: 见上。
    """
    if not pdf_url or not pdf_url.strip():
        raise ValueError("论文没有 PDF 链接")
    pdf_url = _normalize_pdf_url(pdf_url)

    cache_key = hashlib.sha1(pdf_url.encode("utf-8")).hexdigest()
    cache_path = PDF_CACHE_DIR / f"{cache_key}.txt"
    fail_path = PDF_CACHE_DIR / f"{cache_key}.fail"
    _cache_dir()

    if cache_path.exists():
        try:
            cached = cache_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:  # pragma: no cover - 缓存文件被并发删除等极端情况
            cached = ""
        if len(cached.strip()) >= PDF_MIN_TEXT_CHARS:
            logger.info("命中 PDF 全文缓存：{}", pdf_url[:100])
            return cached, "full_text"

    # 失败标记缓存：同一 PDF 下载/解析失败后短时间内不重试，
    # 避免“全部重新总结/一键总结”批量流程反复等同一个不可达链接超时。
    if fail_path.exists():
        try:
            failed_at = fail_path.stat().st_mtime
        except OSError:  # pragma: no cover
            failed_at = 0
        if time.time() - failed_at < PDF_RETRY_FAILURE_TTL:
            raise ValueError(
                "PDF 全文获取失败（该链接近期下载失败，1 小时内不再重试），本次改用标题+摘要总结"
            )

    logger.info("开始下载并解析 PDF：{}", pdf_url)
    try:
        data = _download_pdf(pdf_url)
        raw_text = _extract_pdf_text(data)
        text = _strip_references(_normalize_text(raw_text))
        if len(text) < PDF_MIN_TEXT_CHARS:
            raise ValueError(
                "PDF 中未抽取到足够的文本（可能为扫描版或纯图片 PDF），无法进行全文总结"
            )
    except Exception as exc:
        # 记录失败标记（尽力而为，不影响主流程异常向上传递）
        try:
            fail_path.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        except OSError:  # pragma: no cover
            pass
        # 统一转成带中文说明的异常，便于前端原样展示失败原因
        raise ValueError(f"PDF 全文获取失败：{exc}") from exc

    # 下载成功：清除失败标记并缓存抽取文本
    try:
        if fail_path.exists():
            fail_path.unlink()
    except OSError:  # pragma: no cover
        pass
    try:
        cache_path.write_text(text, encoding="utf-8")
    except OSError:  # pragma: no cover - 缓存目录不可写不影响主流程
        logger.warning("写入 PDF 全文缓存失败：{}", cache_path)

    return text, "full_text"
