"""
API V1 路由
"""
from fastapi import APIRouter

from app.api.v1 import (
    arxiv,
    custom_libraries,
    daily_briefing,
    dashboard,
    data_sources,
    extraction,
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
router.include_router(daily_briefing.router, prefix="/daily-briefing", tags=["daily-briefing"])
router.include_router(data_sources.router, prefix="/data-sources", tags=["data-sources"])
router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])
router.include_router(scheduler.router, prefix="/scheduler", tags=["scheduler"])
router.include_router(system.router, prefix="/system", tags=["system"])
router.include_router(custom_libraries.router, prefix="/custom-libraries", tags=["custom-libraries"])
