"""网页搜索与快照抓取：把网页正文沉淀为可入库的知识空间内容。

设计取舍（本地零外部依赖优先）：
1. `local` 提供者从**本地网页快照空间**（`space_type == "web_snapshot"`）检索已抓取的网页；
2. `duckduckgo` 提供者使用 DuckDuckGo HTML 端点做真实联网搜索（无 API Key），
   再用 httpx 抓取页面并做正文提取（`html.parser` 标准库实现）；
3. `auto`（默认）：先试联网搜索，失败或结果为空则回退本地快照空间。
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx

from app_server.config import Settings
from app_server.core.spaces.engine import SpaceEngine
from app_server.core.text import sanitize_text

_DDG_HTML = "https://html.duckduckgo.com/html/"
_UA = "Mozilla/5.0 (compatible; AICodingL4Research/0.1)"
_BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}
_SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "nav", "footer", "form"}




def _validate_public_url(url: str) -> None:
    """SSRF 防护：拒绝私网/环回/保留地址与非 http(s) 协议。"""
    import ipaddress, socket
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"仅允许 http/https 协议: {parsed.scheme}")
    import os
    host = (parsed.hostname or "").lower()
    allowed = {h.strip().lower() for h in os.environ.get("AICODING_SSRF_ALLOWED_HOSTS", "").split(",") if h.strip()}
    if host in allowed:
        return
    if not host or host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or parsed.username or parsed.password:
        raise ValueError(f"禁止访问本地主机: {host}")
    blocked = (
        ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("127.0.0.0/8"),
        ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"), ipaddress.ip_network("100.64.0.0/10"),
        ipaddress.ip_network("::1/128"), ipaddress.ip_network("fc00::/7"), ipaddress.ip_network("fe80::/10"),
    )
    def check(ip_str: str) -> None:
        ip = ipaddress.ip_address(ip_str)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or any(ip in n for n in blocked):
            raise ValueError(f"SSRF 防护拒绝访问私网/保留地址: {host} -> {ip}")
    try:
        ipaddress.ip_address(host.strip("[]"))
        check(host.strip("[]"))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError as exc:
        raise ValueError(f"DNS 解析失败: {host}") from exc
    for info in infos:
        check(info[4][0])


class _TextExtractor(HTMLParser):
    """标准库 HTML 正文提取：丢弃脚本/样式/导航，块级标签换行。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self._title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in _BLOCK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in _BLOCK_TAGS and self._skip_depth == 0:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        self._parts.append(data)

    @property
    def title(self) -> str:
        return " ".join("".join(self._title_parts).split())

    @property
    def text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def extract_text_from_html(raw_html: str) -> tuple[str, str]:
    """返回 (标题, 正文文本)。"""
    parser = _TextExtractor()
    try:
        parser.feed(sanitize_text(raw_html))
        parser.close()
    except Exception:  # noqa: BLE001 - 畸形 HTML 降级为纯文本清洗
        text = re.sub(r"<[^>]+>", " ", sanitize_text(raw_html))
        return "", html.unescape(re.sub(r"\s+", " ", text)).strip()
    return sanitize_text(parser.title), sanitize_text(parser.text)


@dataclass
class WebSearchHit:
    """一条搜索/抓取命中的网页。"""

    url: str
    title: str
    snippet: str = ""
    content: str = ""
    provider: str = "local"


@dataclass
class WebSearchResult:
    hits: list[WebSearchHit] = field(default_factory=list)
    provider: str = "local"
    errors: list[str] = field(default_factory=list)


class WebSearcher:
    """网页搜索与快照抓取器。"""

    def __init__(
        self,
        space_engine: SpaceEngine,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.space_engine = space_engine
        self.settings = settings
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.settings.web_fetch_timeout_seconds,
            transport=self._transport,
            follow_redirects=True,
            headers={"User-Agent": _UA},
        )

    # ------------------------------------------------------------------ 本地快照

    async def search_local(
        self,
        query: str,
        *,
        space_ids: list[str] | None = None,
        top_k: int = 4,
    ) -> list[WebSearchHit]:
        """从本地 web_snapshot 空间检索已抓取网页。"""
        spaces = await self.space_engine.list_spaces()
        web_ids = [
            s.id for s in spaces
            if s.space_type == "web_snapshot" and (not space_ids or s.id in space_ids)
        ]
        if not web_ids:
            return []
        chunks = await self.space_engine.search(web_ids, query, top_k=top_k)
        hits: list[WebSearchHit] = []
        seen: set[str] = set()
        for chunk in chunks:
            if chunk.uri in seen:
                continue
            seen.add(chunk.uri)
            hits.append(
                WebSearchHit(
                    url=chunk.uri,
                    title=chunk.title,
                    snippet=chunk.content[:300],
                    content=chunk.content,
                    provider="local",
                )
            )
        return hits

    # ------------------------------------------------------------------ 联网搜索

    async def search_duckduckgo(self, query: str, *, max_results: int = 4) -> list[WebSearchHit]:
        """使用 DuckDuckGo HTML 端点做无 Key 搜索，返回结果链接与摘要。"""
        url = f"{_DDG_HTML}?q={quote_plus(query)}"
        async with self._client() as client:
            response = await client.get(url)
        if response.status_code >= 400:
            raise RuntimeError(f"DuckDuckGo 返回 {response.status_code}")
        return parse_duckduckgo_html(response.text, max_results=max_results)

    async def fetch_page(self, url: str) -> WebSearchHit:
        """抓取单个网页并提取正文（限制最大字节数与最大字符数）。"""
        _validate_public_url(url)
        async with self._client() as client:
            response = await client.get(url)
        response.raise_for_status()
        raw = sanitize_text(response.text)[: self.settings.web_fetch_max_bytes]
        title, text = extract_text_from_html(raw)
        text = text[: self.settings.web_fetch_max_chars]
        if not title:
            title = urlparse(url).netloc or url
        return WebSearchHit(url=url, title=title, snippet=text[:300], content=text, provider="duckduckgo")

    # ------------------------------------------------------------------ 统一入口

    async def search(
        self,
        query: str,
        *,
        space_ids: list[str] | None = None,
        top_k: int = 4,
        fetch_pages: bool = True,
    ) -> WebSearchResult:
        """按 `search_provider` 配置执行检索（auto 先联网后本地）。"""
        provider = self.settings.search_provider
        errors: list[str] = []

        if provider in {"auto", "duckduckgo"}:
            try:
                hits = await self.search_duckduckgo(query, max_results=top_k)
                if fetch_pages:
                    enriched: list[WebSearchHit] = []
                    for hit in hits:
                        try:
                            page = await self.fetch_page(hit.url)
                            page.snippet = hit.snippet or page.snippet
                            page.title = page.title or hit.title
                            enriched.append(page)
                        except Exception as exc:  # noqa: BLE001 - 单页失败保留搜索摘要
                            hit.snippet = hit.snippet
                            hit.content = hit.snippet
                            errors.append(f"fetch {hit.url}: {exc}")
                            enriched.append(hit)
                    hits = enriched
                if hits:
                    return WebSearchResult(hits=hits, provider="duckduckgo", errors=errors)
            except Exception as exc:  # noqa: BLE001 - 联网失败回退本地
                errors.append(f"duckduckgo: {exc}")

        if provider in {"auto", "local"} or errors:
            local_hits = await self.search_local(query, space_ids=space_ids, top_k=top_k)
            return WebSearchResult(hits=local_hits, provider="local", errors=errors)

        return WebSearchResult(hits=[], provider=provider, errors=errors)


def _decode_ddg_url(href: str) -> str:
    """解出 DuckDuckGo 跳转链接中的真实 URL。"""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


def parse_duckduckgo_html(page: str, *, max_results: int = 4) -> list[WebSearchHit]:
    """解析 DuckDuckGo HTML 结果页，抽取结果链接、标题与摘要。"""
    hits: list[WebSearchHit] = []
    pattern = re.compile(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        re.S,
    )
    snippet_pattern = re.compile(
        r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>', re.S
    )
    snippets = [
        re.sub(r"<[^>]+>", "", html.unescape(match.group(1))).strip()
        for match in snippet_pattern.finditer(page)
    ]
    for idx, match in enumerate(pattern.finditer(page)):
        if len(hits) >= max_results:
            break
        url = _decode_ddg_url(match.group(1))
        if not url.startswith(("http://", "https://")):
            continue
        title = re.sub(r"<[^>]+>", "", html.unescape(match.group(2))).strip()
        hits.append(
            WebSearchHit(
                url=url,
                title=title or url,
                snippet=snippets[idx] if idx < len(snippets) else "",
                provider="duckduckgo",
            )
        )
    return hits


__all__ = [
    "WebSearchHit",
    "WebSearchResult",
    "WebSearcher",
    "extract_text_from_html",
    "parse_duckduckgo_html",
]
