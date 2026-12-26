"""Multi-Space RAG Profile 入口。"""

from app_server.apps.rag.profile import RagProfile, SYSTEM_PROMPT
from app_server.apps.rag.router import RoutedSpace, route_spaces

__all__ = ["RagProfile", "SYSTEM_PROMPT", "route_spaces", "RoutedSpace"]
