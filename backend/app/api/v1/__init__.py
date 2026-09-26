"""
API V1 路由
"""
from fastapi import APIRouter

from app.api.v1 import (
    agent_summary,
    arxiv,
    custom_libraries,
    dashboard,
    data_sources,
    extraction,
    library_db,
    papers,
    scheduler,
    settings,
    system,
    themes,
)

router = APIRouter(prefix="/v1")

# 注册子路由
router.include_router(papers.router, prefix="/papers", tags=["papers"])
router.include_router(themes.router, prefix="/themes", tags=["themes"])
router.include_router(arxiv.router, prefix="/arxiv", tags=["arxiv"])
router.include_router(extraction.router, prefix="/extraction", tags=["extraction"])
router.include_router(settings.router, prefix="/settings", tags=["settings"])
# 桌面 agent 总结（只读）：抓取与 AI 总结已移交桌面端 agent，见 docs/DEPRECATED_MODULES.md
router.include_router(agent_summary.router, prefix="/agent-summary", tags=["agent-summary"])
router.include_router(data_sources.router, prefix="/data-sources", tags=["data-sources"])
router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])
router.include_router(scheduler.router, prefix="/scheduler", tags=["scheduler"])
router.include_router(system.router, prefix="/system", tags=["system"])
router.include_router(custom_libraries.router, prefix="/custom-libraries", tags=["custom-libraries"])
# 会议论文库数据库文件导入：页面直接上传 .db，做严格格式检查后覆盖导入
router.include_router(library_db.router, prefix="/library-db", tags=["library-db"])

# ── 已断开接入的旧日报路由 ──────────────────────────────────────────────
# daily_briefing 依赖后端抓取外部源（HN/量子位/GitHub/HF）+ 调用 LLM 生成日报，
# 该职责已整体移交桌面端 agent，故不再挂载。模块文件保留供学习，详见
# docs/DEPRECATED_MODULES.md。如需临时恢复，取消下面一行注释即可。
# router.include_router(daily_briefing.router, prefix="/daily-briefing", tags=["daily-briefing"])

