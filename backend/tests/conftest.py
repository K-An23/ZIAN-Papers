"""
pytest 全局 fixtures：临时数据库、TestClient、mock 服务
"""
import os
import shutil
import tempfile
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

# ── 在导入 app 之前设置环境变量，使所有模块使用临时路径 ──
_TMP_DIR = Path(tempfile.mkdtemp(prefix="zian_test_"))
os.environ["ZIAN_DB_DIR"] = str(_TMP_DIR / "db")

# 必须在设置环境变量之后导入 app 模块
from app.config import settings  # noqa: E402
from app.core.database import (  # noqa: E402
    DatabaseManager,
    db_manager,
    init_arxiv_database,
    init_database,
)
from app.main import app  # noqa: E402


# ──────────────────────────── 数据库 fixtures ────────────────────────────


@pytest.fixture(scope="session")
def tmp_db_dir() -> Path:
    """会话级临时数据库目录"""
    yield _TMP_DIR
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _setup_test_database() -> DatabaseManager:
    """初始化测试数据库引擎，返回 db_manager 实例。

    此函数可在 lifespan 干扰后重新建立测试引擎。
    """
    db_manager.close_all()

    # 指向临时路径
    arxiv_path = _TMP_DIR / "db" / "arxiv.db"
    arxiv_path.parent.mkdir(parents=True, exist_ok=True)

    engine = db_manager._create_engine("arxiv", arxiv_path)
    init_arxiv_database(engine)

    # 创建第二个测试库
    iclr_path = _TMP_DIR / "db" / "iclr.db"
    iclr_engine = db_manager._create_engine("iclr", iclr_path)
    init_database(iclr_engine)

    db_manager._initialized = True
    return db_manager


@pytest.fixture(scope="session")
def test_db_manager(tmp_db_dir: Path) -> DatabaseManager:
    """创建一个全新的 DatabaseManager，初始化临时 arxiv 库"""
    _setup_test_database()
    yield db_manager
    db_manager.close_all()


@pytest.fixture(autouse=True)
def ensure_test_db():
    """自动 fixture：确保每个测试运行前 db_manager 都有正确的测试引擎。

    因为 TestClient 的 lifespan 会在退出时调用 close_all()，
    所以下一个测试需要在运行前重新初始化引擎。
    """
    if not db_manager.engines or not db_manager._initialized:
        _setup_test_database()
    yield


@pytest.fixture
def db_session(test_db_manager: DatabaseManager):
    """获取 arxiv 库的会话（每个测试自动回滚）"""
    from app.core.database import DatabaseSession

    with DatabaseSession("arxiv") as session:
        yield session
        session.rollback()


@pytest.fixture
def arxiv_engine(test_db_manager: DatabaseManager) -> Engine:
    """获取 arxiv 引擎"""
    return test_db_manager.get_engine("arxiv")


# ──────────────────────────── 测试数据 fixtures ────────────────────────────


@pytest.fixture
def sample_papers() -> list:
    """样本论文数据"""
    return [
        {
            "id": "test_001",
            "title": "Attention Is All You Need",
            "authors": "Vaswani et al.",
            "abstract": "The dominant sequence transduction models are based on complex recurrent or convolutional neural networks.",
            "pdf_url": "https://arxiv.org/abs/1706.03762",
            "year": 2017,
            "conference": "NeurIPS",
            "keywords": "transformer, attention, neural network",
            "summary": "提出了 Transformer 架构，完全基于注意力机制。",
            "theme": "注意力机制|Transformer",
        },
        {
            "id": "test_002",
            "title": "BERT: Pre-training of Deep Bidirectional Transformers",
            "authors": "Devlin et al.",
            "abstract": "We introduce a new language representation model called BERT.",
            "pdf_url": "https://arxiv.org/abs/1810.04805",
            "year": 2019,
            "conference": "NAACL",
            "keywords": "bert, pre-training, language model",
            "summary": "",
            "theme": "预训练|语言模型",
        },
        {
            "id": "test_003",
            "title": "GPT-4 Technical Report",
            "authors": "OpenAI",
            "abstract": "GPT-4 is a large multimodal model that accepts text and images.",
            "pdf_url": "https://arxiv.org/abs/2303.08774",
            "year": 2023,
            "conference": "arXiv",
            "keywords": "gpt, large language model, multimodal",
            "summary": "GPT-4 是一个大型多模态模型。",
            "theme": "大语言模型|多模态",
        },
    ]


@pytest.fixture
def populated_db(test_db_manager: DatabaseManager, sample_papers: list):
    """在 arxiv 库中插入样本论文"""
    engine = test_db_manager.get_engine("arxiv")
    assert engine is not None, "arxiv engine not found; ensure test_db_manager fixture ran"
    with engine.connect() as conn:
        for paper in sample_papers:
            conn.execute(
                text("""
                    INSERT OR REPLACE INTO papers
                    (id, title, authors, abstract, pdf_url, year, conference, keywords, summary, theme)
                    VALUES (:id, :title, :authors, :abstract, :pdf_url, :year, :conference, :keywords, :summary, :theme)
                """),
                paper,
            )
        conn.commit()
    yield test_db_manager
    # 清理
    with engine.connect() as conn:
        conn.execute(text("DELETE FROM papers WHERE id LIKE 'test_%'"))
        conn.commit()


# ──────────────────────────── FastAPI TestClient ────────────────────────────


@pytest.fixture
def client(test_db_manager: DatabaseManager) -> Generator[TestClient, None, None]:
    """FastAPI 测试客户端

    注意：TestClient 进入时会触发 lifespan startup（db_manager.initialize()），
    退出时会触发 lifespan shutdown（db_manager.close_all()）。
    这意味着每次 client fixture 退出后，db_manager 的引擎都会被清空。
    后续测试通过 ensure_test_db autouse fixture 自动恢复。
    """
    with TestClient(app) as c:
        yield c


# ──────────────────────────── 服务实例 fixtures ────────────────────────────


@pytest.fixture
def paper_service(test_db_manager: DatabaseManager):
    """PaperService 实例（使用测试数据库）"""
    from app.services.paper_service import PaperService
    return PaperService()


@pytest.fixture
def library_service(tmp_db_dir: Path):
    """LibraryService 实例（使用临时目录）"""
    from app.services.library_service import LibraryService
    return LibraryService()
