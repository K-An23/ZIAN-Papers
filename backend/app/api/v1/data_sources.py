"""数据源状态 API：读取本地缓存的真实连通性探测结果。

探测本身由后台定时任务每 4 小时执行一次（见 app.services.crawl_scheduler），
本接口默认只读缓存，避免每次打开页面都触发一次真实网络探测；
传入 force=true 可立即触发一次真实探测并刷新缓存（对应前端"重新检测"按钮）。
"""
import asyncio
from typing import Any, Dict

from fastapi import APIRouter, Query

from app.models.common import APIResponse
from app.services.data_source_health_service import get_data_source_status

router = APIRouter()


@router.get("/status", response_model=APIResponse[Dict[str, Any]])
async def get_data_sources_status(
    force: bool = Query(default=False, description="是否立即重新探测并刷新缓存"),
):
    """获取数据源状态：默认读取最近一次定时检测的缓存结果。

    force=True 时会触发真实网络探测（内部虽用线程池并发多个源，但当前请求
    所在协程会同步 .result() 等待完成，耗时 8-10 秒），放到 run_in_executor
    中执行，避免阻塞事件循环。
    """
    if force:
        loop = asyncio.get_running_loop()
        payload = await loop.run_in_executor(None, get_data_source_status, force)
    else:
        payload = get_data_source_status(force=force)
    sources = payload.get("sources", [])
    offline_count = sum(1 for item in sources if item["status"] == "offline")
    if offline_count == 0:
        message = f"所有数据源连接正常（检测时间：{payload.get('checked_at', '未知')}）"
    else:
        message = f"{offline_count} 个数据源当前不可达（检测时间：{payload.get('checked_at', '未知')}）"
    return APIResponse(data=payload, message=message)
