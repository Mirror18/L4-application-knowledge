"""下层服务客户端集合：统一创建与释放 L1/L2/L3 客户端与 LLM 实现。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app_server.clients.l1_gateway import L1GatewayClient, LLMClient
from app_server.clients.l2_agent import L2AgentClient
from app_server.clients.l3_workflow import L3WorkflowClient
from app_server.clients.mock_llm import MockLLMClient
from app_server.config import Settings


@dataclass
class ServiceClients:
    """L4 依赖的下层客户端集合。"""

    llm: LLMClient
    l1: L1GatewayClient | None = None
    l2: L2AgentClient | None = None
    l3: L3WorkflowClient | None = None
    settings: Settings | None = None
    _extra_closables: list[Any] = field(default_factory=list)

    async def aclose(self) -> None:
        for client in (self.llm, self.l1, self.l2, self.l3, *self._extra_closables):
            if client is None:
                continue
            aclose = getattr(client, "aclose", None)
            if aclose is not None:
                await aclose()


def create_clients(
    settings: Settings,
    *,
    transports: dict[str, Any] | None = None,
    llm: LLMClient | None = None,
) -> ServiceClients:
    """按配置创建客户端集合（测试可注入 httpx transport 或自定义 LLM）。"""
    transports = transports or {}
    l1: L1GatewayClient | None = None
    if llm is None:
        if settings.llm_mode == "mock":
            llm = MockLLMClient()
        else:
            l1 = L1GatewayClient(settings, transport=transports.get("l1"))
            llm = l1
    l2 = L2AgentClient(settings, transport=transports.get("l2"))
    l3 = L3WorkflowClient(settings, transport=transports.get("l3"))
    return ServiceClients(llm=llm, l1=l1, l2=l2, l3=l3, settings=settings)
