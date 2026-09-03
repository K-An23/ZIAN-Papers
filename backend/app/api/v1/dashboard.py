"""仪表盘真实统计 API。"""
import asyncio
from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.models.common import APIResponse
from app.services.dashboard_service import DashboardService, get_dashboard_service

router = APIRouter()


@router.get("/overview", response_model=APIResponse[Dict[str, Any]])
async def get_dashboard_overview(
    service: DashboardService = Depends(get_dashboard_service),
):
    """返回跨论文库聚合的主题、趋势、词频和真实洞察。

    未命中缓存时会遍历所有 SQLite 引擎做全表扫描（论文量大时可能耗时数秒），
    放到线程池执行避免阻塞事件循环。
    """
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, service.overview)
    return APIResponse(data=data)
