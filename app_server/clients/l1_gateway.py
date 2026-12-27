"""L1 模型网关客户端：OpenAI 兼容 `/chat/completions` 与 `/models`。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app_server.clients.base import BaseHTTPClient
from app_server.config import Settings


@dataclass
class LLMResult:
    """一次模型调用的结果与用量。"""

    content: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMClient(Protocol):
    """LLM 客户端协议：真实 L1 客户端与 Mock 客户端共同实现。"""

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> LLMResult: ...

    async def aclose(self) -> None: ...


class L1GatewayClient(BaseHTTPClient):
    """L1 模型网关（:8100）客户端：OpenAI 兼容协议 + 计费折算。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: Any = None,
        client: Any = None,
    ) -> None:
        super().__init__(
            settings.gateway_url,
            timeout=settings.request_timeout_seconds,
            max_retries=settings.max_retries,
            backoff_seconds=settings.retry_backoff_seconds,
            transport=transport,
            client=client,
        )
        self.settings = settings

    def _auth_headers(self, trace_id: str | None) -> dict[str, str]:
        headers = self.trace_headers(trace_id)
        if self.settings.gateway_key:
            headers["Authorization"] = f"Bearer {self.settings.gateway_key}"
        return headers

    def _cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        cost = (
            prompt_tokens * self.settings.price_input_per_1m_usd
            + completion_tokens * self.settings.price_output_per_1m_usd
        ) / 1_000_000
        return round(cost, 8)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "model": model or self.settings.default_model,
            "messages": messages,
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        started = time.perf_counter()
        response = await self.request(
            "POST",
            "/chat/completions",
            json=payload,
            headers=self._auth_headers(trace_id),
            trace_id=trace_id,
            parent_span_id=parent_span_id,
        )
        latency_ms = self.elapsed_ms(started)
        data = response.json()
        choices = data.get("choices") or []
        content = ""
        if choices:
            content = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        # 成本以 L1 网关回传的 X-Cost-Usd 为准（避免 L4 重复维护一份单价表）；
        # 仅在网关未回传（如旧版/第三方兼容网关）时回退本地折算。
        cost_usd = self._cost(prompt_tokens, completion_tokens)
        header_cost = response.headers.get("x-cost-usd")
        if header_cost is not None:
            try:
                cost_usd = round(float(header_cost), 8)
            except ValueError:
                pass
        return LLMResult(
            content=content,
            model=str(data.get("model") or payload["model"]),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            raw=data,
        )

    async def models(self, *, trace_id: str | None = None) -> list[str]:
        response = await self.request(
            "GET",
            "/models",
            headers=self._auth_headers(trace_id),
            trace_id=trace_id,
        )
        data = response.json()
        return [str(item.get("id")) for item in data.get("data") or [] if item.get("id")]
