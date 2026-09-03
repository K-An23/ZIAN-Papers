"""
Pydantic 模型模块
"""
from app.models.common import (
    APIResponse,
    ErrorDetail,
    ListResponse,
    PageParams,
    Pagination,
)
from app.models.extraction import (
    ExtractionResult,
    PaperExtraction,
    Phenomenon,
    ProblemSolution,
    ThemeAnalysis,
)
from app.models.paper import (
    Paper,
    PaperCreate,
    PaperListItem,
    PaperSearchParams,
    PaperUpdate,
)
from app.models.theme import (
    Theme,
    ThemeCreate,
    ThemeStatistics,
    ThemeUpdate,
    ThemeWithKeywords,
)

__all__ = [
    # Common
    "APIResponse",
    "ErrorDetail",
    "ListResponse",
    "PageParams",
    "Pagination",
    # Paper
    "Paper",
    "PaperCreate",
    "PaperListItem",
    "PaperSearchParams",
    "PaperUpdate",
    # Theme
    "Theme",
    "ThemeCreate",
    "ThemeStatistics",
    "ThemeUpdate",
    "ThemeWithKeywords",
    # Extraction
    "ExtractionResult",
    "PaperExtraction",
    "Phenomenon",
    "ProblemSolution",
    "ThemeAnalysis",
]
