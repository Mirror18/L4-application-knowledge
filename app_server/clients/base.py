"""HTTP 客户端基类：超时、指数退避重试、错误映射与 X-Trace-Id 透传。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx


class ClientError(Exception):
    """L4 调用下层服务错误的基类。"""


class GatewayUnavailableError(ClientError):
    """下层服务不可达 / 超时 / 重试耗尽。"""


class RemoteServiceError(ClientError):
    """下层服务返回的业务错误（4xx 或重试耗尽的 5xx）。"""

    def __init__(self, message: str, *, status_code: int | None = None,
                 body: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class BaseHTTPClient:
    """带重试与 Trace 透传的异步 HTTP 客户端基类。"""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 60.0,
        max_retries: int = 3,
        backoff_seconds: float = 0.2,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.backoff_seconds = backoff_seconds
        self._transport = transport
        self._client = client
        self._owns_client = client is None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                transport=self._transport,
                follow_redirects=True,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    @staticmethod
    def trace_headers(
        trace_id: str | None,
        extra: dict[str, str] | None = None,
        parent_span_id: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if trace_id:
            headers["X-Trace-Id"] = trace_id
        if parent_span_id:
            headers["X-Parent-Span-Id"] = parent_span_id
        if extra:
            headers.update(extra)
        return headers

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        timeout: float | None = None,
        retry: bool | None = None,
    ) -> httpx.Response:
        """发送请求并处理重试。

        默认只对幂等请求（GET / HEAD / OPTIONS）重试：这类请求在网络错误、超时、
        429 与 5xx 时按指数退避重试至多 ``max_retries`` 次；POST 等非幂等请求默认不
        自动重试（对话会重复计费、建任务会重复建单），如需重试显式传 ``retry=True``。
        其余 4xx 直接抛 ``RemoteServiceError``，不重试。
        """
        url = path if path.startswith(("http://", "https://")) else f"{self.base_url}{path}"
        hdrs = self.trace_headers(trace_id, headers, parent_span_id)
        client = self._get_client()
        if retry is None:
            retry = method.upper() in {"GET", "HEAD", "OPTIONS"}
        attempts = self.max_retries + 1 if retry else 1
        last_error: Exception | None = None
        last_response: httpx.Response | None = None

        for attempt in range(attempts):
            try:
                response = await client.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    headers=hdrs,
                    timeout=timeout or self.timeout,
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_error = exc
                last_response = None
            else:
                if response.status_code >= 400:
                    body_excerpt = response.text[:500]
                    if response.status_code >= 500 or response.status_code == 429:
                        last_error = RemoteServiceError(
                            f"{method} {url} 返回 {response.status_code}: {body_excerpt}",
                            status_code=response.status_code,
                            body=body_excerpt,
                        )
                        last_response = response
                    else:
                        raise RemoteServiceError(
                            f"{method} {url} 返回 {response.status_code}: {body_excerpt}",
                            status_code=response.status_code,
                            body=body_excerpt,
                        )
                else:
                    return response

            if attempt < attempts - 1:
                delay = min(self.backoff_seconds * (2 ** attempt), 5.0)
                if delay > 0:
                    await asyncio.sleep(delay)

        detail = (
            f"调用 {method} {url} 失败（重试 {self.max_retries} 次后仍不可用）: {last_error}"
        )
        if isinstance(last_error, RemoteServiceError):
            raise RemoteServiceError(
                detail, status_code=last_error.status_code, body=last_error.body
            ) from last_error
        raise GatewayUnavailableError(detail) from last_error

    @staticmethod
    def elapsed_ms(start: float) -> int:
        return int((time.perf_counter() - start) * 1000)
