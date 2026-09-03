"""
FastAPI 应用入口
"""
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse

from app.config import settings, BASE_DIR
from app.core.database import db_manager, init_arxiv_database, init_database
from app.exceptions import register_exception_handlers
from app.logging_config import get_logger, setup_logging

logger = get_logger(__name__)

# 静态文件目录
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """应用生命周期管理"""
    # 启动时执行
    logger.info(f"Starting {settings.app_name} v{settings.app_version}")

    # 初始化数据库
    db_manager.initialize()

    # 为所有自动发现的论文库初始化统一表结构与 FTS5 索引。
    # arXiv 库额外承载主题分析等全局表，故单独执行全局初始化。
    for library_id, engine in db_manager.engines.items():
        if library_id != "arxiv":
            init_database(engine)
    arxiv_engine = db_manager.get_engine("arxiv")
    if arxiv_engine:
        init_arxiv_database(arxiv_engine)

    # 初始化调度器
    from app.services.crawl_scheduler import init_scheduler
    init_scheduler()

    logger.info("Application startup complete")

    yield

    # 关闭时执行
    logger.info("Shutting down application...")
    db_manager.close_all()
    logger.info("Application shutdown complete")


def create_app() -> FastAPI:
    """创建 FastAPI 应用实例"""
    # 设置日志
    setup_logging()

    # 创建应用
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="学术论文动态分析平台 API",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # 注册异常处理器
    register_exception_handlers(app)

    # 添加中间件
    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_allow_methods,
        allow_headers=settings.cors_allow_headers,
    )

    # Gzip 压缩
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # 注册 API 路由
    from app.api.v1 import router as v1_router
    app.include_router(v1_router, prefix="/api")

    # API 健康检查（放在静态文件之前）
    @app.get("/api/health")
    async def health_check():
        """健康检查"""
        return {"status": "healthy", "version": settings.app_version}

    # /docs 和 /redoc 重定向到实际文档路径（/api/docs），方便开发者通过标准路径访问
    @app.get("/docs", include_in_schema=False)
    async def redirect_docs():
        return RedirectResponse(url="/api/docs")

    @app.get("/redoc", include_in_schema=False)
    async def redirect_redoc():
        return RedirectResponse(url="/api/redoc")

    @app.get("/openapi.json", include_in_schema=False)
    async def redirect_openapi():
        return RedirectResponse(url="/api/openapi.json")

    # 静态文件服务 - 挂载到根路径（会提供 index.html 作为默认页面）
    if STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
        logger.info(f"Static files served from {STATIC_DIR}")
    else:
        logger.warning("Static directory not found, skipping static files mount")

    return app


# 应用实例
app = create_app()


# 启动服务器（用于直接运行）
def start_server():
    """启动服务器"""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    start_server()
