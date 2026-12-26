"""Deep Research Profile 入口。"""

from app_server.apps.research.crawler import (
    WebSearchHit,
    WebSearchResult,
    WebSearcher,
    extract_text_from_html,
    parse_duckduckgo_html,
)
from app_server.apps.research.planner import SubQueryPlanner
from app_server.apps.research.profile import ResearchProfile
from app_server.apps.research.synthesizer import ReportSynthesizer

__all__ = [
    "ResearchProfile",
    "SubQueryPlanner",
    "ReportSynthesizer",
    "WebSearcher",
    "WebSearchHit",
    "WebSearchResult",
    "extract_text_from_html",
    "parse_duckduckgo_html",
]
