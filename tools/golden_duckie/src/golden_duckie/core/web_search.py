"""DeepSeek-backed web search and page fetch.

The DeepSeek Search/Fetch API client, its wire dataclasses, request validation
and Markdown rendering live here together. HTTP transport is the shared pooled
client from :mod:`golden_duckie.core.http`; Markdown is built through
:class:`golden_duckie.core.markdown.MarkdownBuilder`; errors reuse the common
:class:`golden_duckie.core.errors` hierarchy.
"""

import asyncio
import ipaddress
import json
import logging
import os
import random
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC
from datetime import date as Date
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta
from email.utils import parsedate_to_datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, NewType
from urllib.parse import urlparse

import httpx
from pydantic import SecretStr

from golden_duckie.core.errors import (
    ConfigError,
    InvalidInputError,
    SourcePayloadError,
    UpstreamError,
)
from golden_duckie.core.http import http_state
from golden_duckie.core.markdown import MarkdownBuilder

log = logging.getLogger(__name__)

AUTH_CANDIDATES = (
    Path.home() / ".pi/agent/auth.json",
    Path.home() / ".config/deepseek/auth.json",
)
"""JSON files checked, in order, when no API key is configured."""

_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
_DEEPSEEK_TIMEOUT_SECONDS = 60.0
_DEEPSEEK_CONNECT_TIMEOUT_SECONDS = 10.0
_DEEPSEEK_OPERATION_TIMEOUT_SECONDS = 120.0
_DEEPSEEK_DEFAULT_FETCH_CHARS = 8192
_DEEPSEEK_MAX_TOTAL_CONTENT_CHARS = 40_000
_DEEPSEEK_API_KEY_ENV = "DEEPSEEK_API_KEY"
_DEEPSEEK_AUTH_JSON_ENV = "DEEPSEEK_AUTH_JSON"

_SEARCH_PATH = "/v1/tools/search"
_FETCH_PATH = "/v1/tools/fetch"

_RETRYABLE_STATUS = frozenset([408, 429])
_MAX_NUM_ATTEMPTS = 3
_RETRY_CAP_SECONDS = 10.0
_PRICE_PER_SUCCESSFUL_REQUEST_USD = 7.5e-4

_MIN_FETCH_CHARS = 500
_MAX_FETCH_CHARS = 200_000

_MAX_QUERY_CHARS = 128
_MAX_ORIGINAL_QUESTION_CHARS = 128
_MAX_RESULT_CONTENT_CHARS = 4000

_ERROR_HINTS = {
    400: "Invalid request body or parameters.",
    401: "Missing or invalid API key.",
    402: "Insufficient account balance; please top up.",
    403: "Fetch was rejected by the provider's safety policy.",
    404: "No usable page content at this URL, or the content type is unsupported.",
    408: "Request body read timed out.",
    413: "Request body too large.",
    429: "Account-level QPS limit exceeded; retry after a short delay.",
    500: "DeepSeek server error.",
    504: "Upstream fetch timed out.",
}


class Recency(StrEnum):
    """Publication-time window accepted by the DeepSeek search tool."""

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked search result."""

    title: str | None
    url: str | None
    snippet: str | None
    summary: str | None
    site_name: str | None
    date: Date | None
    authority: float | None
    rerank_score: float | None
    content: str | None = None
    content_truncated: bool = False
    content_omitted: bool = False


# Top-level MCP response dataclasses intentionally omit ``slots=True``: the
# MCP SDK inspects class attributes when deriving output schemas and would
# treat ``slots`` member descriptors as field defaults.
@dataclass(frozen=True)
class SearchResponse:
    """Answer of one ``web_search_pages`` call."""

    query: str
    num_results_requested: int
    num_results: int
    hits: list[SearchHit]
    markdown: str
    dropped: list[str] = field(default_factory=list)
    original_question: str | None = None
    original_question_truncated: bool = False
    discarded: int = 0
    estimated_cost_usd: float = 0.0


@dataclass(frozen=True)
class FetchResponse:
    """Answer of one ``web_fetch_page`` call."""

    url: str
    title: str
    content: str
    content_chars: int
    content_truncated: bool
    markdown: str
    max_num_chars: int
    clamped: bool = False


Query = NewType("Query", str)
"""A trimmed, non-empty search query accepted by the client."""

FetchUrl = NewType("FetchUrl", str)
"""An absolute HTTP/HTTPS URL that passed local safety checks."""

_RECENCY_DAYS: dict[Recency, int] = {
    Recency.DAY: 1,
    Recency.WEEK: 7,
    Recency.MONTH: 30,
    Recency.YEAR: 365,
}


def _clean_domains(values: Iterable[str] | None) -> list[str]:
    if values is None:
        return []
    return [
        entry
        for raw in values
        for entry in [raw.strip()]
        if entry and not re.search(r'[\s"]', entry)
    ]


def _validate_original_question(value: str | None) -> tuple[str | None, bool]:
    """Trim and cap the provider's ``ori_question`` field at 128 characters."""
    if value is None:
        return None, False
    text = value.strip()
    if not text:
        return None, False
    if len(text) > _MAX_ORIGINAL_QUESTION_CHARS:
        return text[:_MAX_ORIGINAL_QUESTION_CHARS], True
    return text, False


def _fit_query(
    query: str,
    *,
    allowed_domains: Iterable[str] = (),
    blocked_domains: Iterable[str] = (),
    lang: str | None = None,
    recency: Recency | None = None,
) -> tuple[str, list[str]]:
    """Fit a query and its filters into DeepSeek's 128-character limit.

    Filters are explicit constraints and are kept; trailing query words are
    removed first, and the removal is reported in the returned ``dropped`` list.
    """
    dropped: list[str] = []
    filters: list[str] = []
    allowed = list(allowed_domains)
    blocked = list(blocked_domains)
    if allowed:
        filters.append(" OR ".join(f"site:{domain}" for domain in allowed))
    for domain in blocked:
        filters.append(f"-site:{domain}")
    if lang is not None and lang != "":
        filters.append(f"lang:{lang.strip()}")
    if recency is not None:
        days = _RECENCY_DAYS[recency]
        cutoff = (DateTime.now(UTC) - TimeDelta(days=days)).strftime("%Y-%m-%d")
        filters.append(f"after:{cutoff}")

    raw = query.strip()
    untouched = " ".join([raw, *filters]).strip()
    if len(untouched) <= _MAX_QUERY_CHARS:
        return untouched, dropped

    filter_text = " ".join(filters)
    filter_cost = len(filter_text) + 1 if filter_text else 0
    available = _MAX_QUERY_CHARS - filter_cost
    if available < 1:
        names = [
            "allowed_domains" if allowed else "",
            "blocked_domains" if blocked else "",
            "lang" if lang is not None and lang != "" else "",
            "recency" if recency is not None else "",
        ]
        names = [name for name in names if name]
        named = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]
        raise InvalidInputError(
            f"The {named} {'filters need' if len(names) > 1 else 'filter needs'} "
            f"{filter_cost} characters of the {_MAX_QUERY_CHARS}-character query limit, "
            "leaving no room for the search text. Shorten the filter values or remove a filter."
        )

    words = re.findall(r'"[^"]*"|\S+', raw) or [raw]
    quotes_were_balanced = raw.count('"') % 2 == 0
    if raw != " ".join(words):
        dropped.append("query whitespace normalised")

    words_before = " ".join(words)
    while len(words) > 1 and len(" ".join(words)) > available:
        words = words[:-1]

    dangling_operator = re.compile(r"^(?:-|-[A-Za-z]+:|[A-Za-z]+:)$")
    while len(words) > 1 and (
        dangling_operator.match(words[-1])
        or (quotes_were_balanced and " ".join(words).count('"') % 2 == 1)
    ):
        words = words[:-1]
    if " ".join(words) != words_before and "trailing query words" not in dropped:
        dropped.append("trailing query words")

    final_query = " ".join([word for word in [" ".join(words), *filters] if word])
    if len(final_query) > _MAX_QUERY_CHARS:
        cut = "".join(list(" ".join(words))[:available]).strip()
        changed = True
        while changed:
            changed = False
            stripped = re.sub(r"[-:]+$", "", cut).rstrip()
            if stripped != cut:
                cut = stripped
                changed = True
            if quotes_were_balanced and cut.count('"') % 2 == 1:
                balanced = list(cut)
                last_quote = len(balanced) - 1 - balanced[::-1].index('"')
                balanced.pop(last_quote)
                next_cut = "".join(balanced).rstrip()
                if next_cut != cut:
                    cut = next_cut
                    changed = True
        if cut == "" and not filters:
            raise InvalidInputError(
                "The query has no searchable text within the 128-character limit — it consists "
                "only of operators or punctuation. Add search terms."
            )
        final_query = " ".join([word for word in [cut, *filters] if word])
        if "query tail" not in dropped:
            dropped.append("query tail")
    return final_query, dropped


def _validate_localization(value: str | None) -> str | None:
    """Normalise the optional localization hint to an IPv4/IPv6 address.

    DeepSeek uses this field to bias results towards the searcher's region.
    It is an IP address, not a locale: ``"zh-CN"`` is rejected locally so an
    invalid value never reaches (and is never billed against) the API.
    """
    if value is None:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        raise InvalidInputError(
            f"localization must be an IPv4 or IPv6 address (e.g. 203.0.113.7), got {candidate!r}."
        ) from None


def validate_query(query: str) -> Query:
    """Trim and bounds-check a search query (length is handled by :func:`_fit_query`)."""
    text = query.strip()
    if not text:
        raise InvalidInputError("query must not be empty or all whitespace.")
    return Query(text)


def _normalize_host(hostname: str) -> str:
    return re.sub(r"^\[|\]$", "", hostname).rstrip(".").lower()


def _embedded_ipv4(host: str) -> str | None:
    match = re.match(r"^(?:64:ff9b::|::ffff:|::)(.+)$", host)
    if not match:
        return None
    tail = match.group(1)
    if not isinstance(tail, str):
        return None
    if "." in tail:
        return tail
    groups = tail.split(":")
    if len(groups) != 2:
        return None
    try:
        high_group = int(groups[0], 16)
        low_group = int(groups[1], 16)
    except ValueError:
        return None
    octets = [high_group >> 8, high_group & 0xFF, low_group >> 8, low_group & 0xFF]
    return ".".join(str(part) for part in octets)


def _is_private_ipv4(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(part < 0 or part > 255 for part in octets):
        return False
    first_octet, second_octet = octets[0], octets[1]
    return (
        first_octet == 0
        or first_octet == 10
        or first_octet == 127
        or (first_octet == 100 and 64 <= second_octet <= 127)
        or (first_octet == 169 and second_octet == 254)
        or (first_octet == 172 and 16 <= second_octet <= 31)
        or (first_octet == 192 and second_octet == 168)
        or (first_octet == 198 and second_octet in (18, 19))
    )


def _is_private_host(hostname: str) -> bool:
    host = _normalize_host(hostname)
    candidate = _embedded_ipv4(host) or host
    if candidate == "localhost" or candidate.endswith(".localhost"):
        return True
    if ":" not in candidate and "." in candidate:
        return _is_private_ipv4(candidate)
    if ":" in candidate:
        if candidate in ("::", "::1"):
            return True
        if re.match(r"^f[cd][0-9a-f]{0,2}::?", candidate):
            return True
        if re.match(r"^fe[89ab][0-9a-f]?::?", candidate):
            return True
    return False


def validate_url(url: str) -> FetchUrl:
    """Bounds-check an absolute HTTP/HTTPS URL without credentials."""
    candidate = url.strip()
    if not candidate:
        raise InvalidInputError("url must not be empty.")
    if len(candidate) > 8192:
        raise InvalidInputError("url must be at most 8192 characters.")
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise InvalidInputError("url must be an absolute HTTP/HTTPS URL with a host.")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidInputError("url must not contain a username or password.")
    hostname = parsed.hostname
    if hostname is None or hostname == "":
        raise InvalidInputError("url must be an absolute HTTP/HTTPS URL with a host.")
    if _is_private_host(hostname):
        raise InvalidInputError("url must not target a local or private address.")
    return FetchUrl(candidate)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_date(value: object) -> Date | None:
    text = _text(value)
    if text is None or text == "":
        return None
    try:
        return Date.fromisoformat(text[:10])
    except ValueError:
        return None


def clean_markdown(markdown: str) -> str:
    """Normalize fetched markdown through the shared Mistune renderer."""
    return MarkdownBuilder().extend_markdown(markdown).render()


def render_markdown(
    query: str,
    hits: list[SearchHit],
    *,
    need_content: bool = False,
    original_question: str | None = None,
    original_question_truncated: bool = False,
    dropped: list[str] | None = None,
    discarded: int = 0,
) -> str:
    builder = MarkdownBuilder().paragraph(f"**{len(hits)} 条结果** · 查询：{query}")
    if original_question is not None and original_question != "":
        suffix = "（已截断至 128 字符）" if original_question_truncated else ""
        builder.paragraph(f"原始问题：{original_question}{suffix}")
    if dropped is not None and len(dropped) > 0:
        builder.paragraph("已裁剪以适应 128 字符限制：" + "；".join(dropped))
    if discarded:
        builder.paragraph(f"已丢弃 {discarded} 条无有效 http(s) URL 的结果")
    if not hits:
        builder.paragraph("没有返回结果。可以尝试更宽泛的查询、去掉过滤条件，或换用其他搜索工具。")
        return builder.render()

    items: list[str] = []
    for hit in hits:
        title = hit.title or hit.url or "(无标题)"
        meta = " · ".join(
            part
            for part in (
                hit.site_name,
                hit.date.isoformat() if hit.date else None,
                (
                    "authority unknown"
                    if hit.authority is not None and hit.authority < 0
                    else f"authority {hit.authority:g}/4"
                    if hit.authority is not None
                    else None
                ),
                (
                    f"score {hit.rerank_score:.2f}"
                    + (" (high quality)" if hit.rerank_score >= 1.5 else "")
                    if hit.rerank_score is not None
                    else None
                ),
            )
            if part is not None and part != ""
        )
        item_lines = [f"[{title}]({hit.url})"]
        if meta:
            item_lines.append(meta)
        content = (
            hit.content if need_content and hit.content is not None and hit.content != "" else ""
        )
        body = content or hit.summary or hit.snippet
        if body is not None and body != "":
            if len(body) > _MAX_RESULT_CONTENT_CHARS:
                item_lines.append(body[:_MAX_RESULT_CONTENT_CHARS])
                item_lines.append(f"… content truncated ({len(body)} chars total)")
            else:
                item_lines.append(body)
        items.append("\n".join(item_lines))
    return builder.ordered(items).render()


class DeepSeekClient:
    """Search and fetch endpoints of one DeepSeek account."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client
        self._api_key: SecretStr | None = None
        self._key_lock = asyncio.Lock()

    # -- auth -----------------------------------------------------------
    async def api_key(self) -> SecretStr:
        """Resolve the API key once, without blocking the event loop.

        Authorization-file reads run in a worker thread and are guarded by an
        async lock so concurrent first calls resolve the same cached secret.
        """
        if self._api_key is not None:
            return self._api_key
        configured = os.environ.get(_DEEPSEEK_API_KEY_ENV, "").strip()
        if configured:
            self._api_key = SecretStr(configured)
            return self._api_key
        async with self._key_lock:
            if self._cached_api_key() is None:
                self._api_key = await asyncio.to_thread(self._read_api_key_file)
            cached = self._cached_api_key()
            if cached is None:
                raise ConfigError("DeepSeek API key is not configured.")
            return cached

    def _cached_api_key(self) -> SecretStr | None:
        return self._api_key

    def _read_api_key_file(self) -> SecretStr:
        candidates: list[Path] = []
        configured_path = os.environ.get(_DEEPSEEK_AUTH_JSON_ENV, "").strip()
        if configured_path:
            candidates.append(Path(configured_path).expanduser())
        candidates.extend(AUTH_CANDIDATES)

        for path in candidates:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except OSError, ValueError:
                continue
            entry = payload.get("deepseek") if isinstance(payload, dict) else None
            if not isinstance(entry, dict):
                continue
            for key_name in ("key", "api_key", "apiKey"):
                value: object = entry.get(key_name)
                if isinstance(value, str):
                    normalized = value.strip()
                    if normalized:
                        log.info("using DeepSeek API key from %s", path)
                        return SecretStr(normalized)

        raise ConfigError(
            "DeepSeek API key not found. Set DEEPSEEK_API_KEY, or point "
            'DEEPSEEK_AUTH_JSON at a JSON file containing {"deepseek": {"key": "..."}}.'
        )

    # -- transport ------------------------------------------------------
    def _http_client(self) -> httpx.AsyncClient:
        return self._client if self._client is not None else http_state().client

    async def post(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST a JSON body, retrying 408/429/5xx with Retry-After support."""
        api_key = await self.api_key()
        headers = {
            "Authorization": f"Bearer {api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }
        timeout = httpx.Timeout(
            _DEEPSEEK_TIMEOUT_SECONDS,
            connect=_DEEPSEEK_CONNECT_TIMEOUT_SECONDS,
        )
        url = f"{_DEEPSEEK_BASE_URL}{endpoint}"
        last_error = "unknown error"
        client = self._http_client()

        try:
            async with asyncio.timeout(_DEEPSEEK_OPERATION_TIMEOUT_SECONDS):
                for attempt in range(1, _MAX_NUM_ATTEMPTS + 1):
                    retry_after: str | None = None
                    try:
                        response = await client.post(
                            url, json=payload, headers=headers, timeout=timeout
                        )
                    except httpx.TimeoutException:
                        last_error = f"timed out after {timeout.read:g}s"
                    except httpx.HTTPError as exc:
                        if not isinstance(
                            exc,
                            (
                                httpx.NetworkError,
                                httpx.RemoteProtocolError,
                                httpx.ProxyError,
                            ),
                        ):
                            raise SourcePayloadError(
                                f"DeepSeek {endpoint} request failed: {type(exc).__name__}: {exc}"
                            ) from exc
                        last_error = f"{type(exc).__name__}: {exc}"
                    else:
                        raw_retry_after: object = response.headers.get("Retry-After")
                        retry_after = str(raw_retry_after) if raw_retry_after is not None else None
                        if response.status_code == 200:
                            try:
                                body = response.json()
                            except ValueError as exc:
                                raise SourcePayloadError(
                                    f"DeepSeek {endpoint} returned non-JSON content."
                                ) from exc
                            if not isinstance(body, dict):
                                raise SourcePayloadError(
                                    f"DeepSeek {endpoint} returned an unexpected payload."
                                )
                            return body

                        retryable = (
                            response.status_code in _RETRYABLE_STATUS
                            or 500 <= response.status_code < 600
                        )
                        if not retryable:
                            raise UpstreamError(self._failure(endpoint, response))
                        last_error = self._failure(endpoint, response)

                    if attempt < _MAX_NUM_ATTEMPTS:
                        delay = self._retry_delay(retry_after, attempt)
                        log.warning(
                            "%s failed (%s), retry %d/%d in %.1fs",
                            endpoint,
                            last_error,
                            attempt,
                            _MAX_NUM_ATTEMPTS - 1,
                            delay,
                        )
                        await asyncio.sleep(delay)
        except TimeoutError as exc:
            raise UpstreamError(
                f"DeepSeek {endpoint} exceeded the "
                f"{_DEEPSEEK_OPERATION_TIMEOUT_SECONDS:g}s deadline."
            ) from exc

        raise UpstreamError(
            f"DeepSeek {endpoint} failed after {_MAX_NUM_ATTEMPTS} attempts: {last_error}"
        )

    @staticmethod
    def _retry_delay(retry_after: str | None, attempt: int) -> float:
        """Honour Retry-After seconds or HTTP date, otherwise linear + jitter."""
        if retry_after is not None and retry_after != "":
            text = retry_after.strip()
            try:
                return min(max(float(text), 0.0), _RETRY_CAP_SECONDS)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(text)
                except TypeError, ValueError:
                    retry_at = None
                if retry_at is not None:
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=UTC)
                    seconds = (retry_at - DateTime.now(UTC)).total_seconds()
                    return min(max(seconds, 0.0), _RETRY_CAP_SECONDS)
        return float(attempt) + random.uniform(0.0, 0.5)

    def _failure(self, endpoint: str, response: httpx.Response) -> str:
        detail = self._detail(response)
        hint = _ERROR_HINTS.get(response.status_code, "Unexpected DeepSeek API error.")
        return f"DeepSeek {endpoint} failed with HTTP {response.status_code}: {detail} ({hint})"

    @staticmethod
    def _detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            text = response.text.strip()
            return text[:500] if text else response.reason_phrase
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            message = error.get("message") or error.get("code") or ""
            return str(message)[:500]
        return json.dumps(payload, ensure_ascii=False)[:500]

    # -- search ---------------------------------------------------------
    async def search(
        self,
        query: Query,
        max_num_results: int,
        *,
        need_content: bool = False,
        original_question: str | None = None,
        localization: str | None = None,
        allowed_domains: Iterable[str] | None = None,
        blocked_domains: Iterable[str] | None = None,
        lang: str | None = None,
        recency: Recency | None = None,
    ) -> SearchResponse:
        original_question, original_question_truncated = _validate_original_question(
            original_question
        )
        final_query, dropped = _fit_query(
            query,
            allowed_domains=_clean_domains(allowed_domains),
            blocked_domains=_clean_domains(blocked_domains),
            lang=lang,
            recency=recency,
        )
        payload: dict[str, Any] = {
            "query": final_query,
            "count": max_num_results,
            "need_content": need_content,
        }
        if original_question is not None and original_question != "":
            payload["ori_question"] = original_question
        normalized_localization = _validate_localization(localization)
        if normalized_localization is not None and normalized_localization != "":
            payload["localization"] = normalized_localization

        body = await self.post(_SEARCH_PATH, payload)
        raw_results = body.get("results")
        hits, discarded = self._normalize(raw_results)
        num_raw_results = len(raw_results) if isinstance(raw_results, list) else 0
        markdown = render_markdown(
            final_query,
            hits,
            need_content=need_content,
            original_question=original_question,
            original_question_truncated=original_question_truncated,
            dropped=dropped,
            discarded=discarded,
        )
        return SearchResponse(
            query=final_query,
            num_results_requested=max_num_results,
            num_results=len(hits),
            hits=hits,
            markdown=markdown,
            dropped=dropped,
            original_question=original_question,
            original_question_truncated=original_question_truncated,
            discarded=discarded,
            estimated_cost_usd=(_PRICE_PER_SUCCESSFUL_REQUEST_USD if num_raw_results > 0 else 0.0),
        )

    def _normalize(self, raw_results: object) -> tuple[list[SearchHit], int]:
        if not isinstance(raw_results, list):
            return [], 0

        hits: list[SearchHit] = []
        discarded = 0
        remaining = _DEEPSEEK_MAX_TOTAL_CONTENT_CHARS
        for entry in raw_results:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("url"), str)
                or not re.match(r"^https?://", entry["url"], re.IGNORECASE)
            ):
                discarded += 1
                continue
            budget = max(0, min(_DEEPSEEK_DEFAULT_FETCH_CHARS, remaining))
            raw_content = entry.get("content")
            content: str | None = None
            truncated = False
            omitted = False
            if isinstance(raw_content, str) and raw_content:
                if budget == 0:
                    omitted = True
                elif len(raw_content) <= budget:
                    content = raw_content
                else:
                    content = raw_content[:budget]
                    truncated = True
                if content is not None and content != "":
                    remaining -= len(content)
            hits.append(
                SearchHit(
                    title=_text(entry.get("title")),
                    url=_text(entry.get("url")),
                    snippet=_text(entry.get("snippet")),
                    summary=_text(entry.get("summary")),
                    site_name=_text(entry.get("site_name")),
                    date=_parse_date(entry.get("date")),
                    authority=_number(entry.get("authority")),
                    rerank_score=_number(entry.get("rerank_score")),
                    content=content,
                    content_truncated=truncated,
                    content_omitted=omitted,
                )
            )
        return hits, discarded

    # -- fetch ----------------------------------------------------------
    async def fetch(self, url: FetchUrl, max_num_chars: int | None = None) -> FetchResponse:
        normalized_url = str(url)
        body = await self.post(_FETCH_PATH, {"url": normalized_url})
        raw_content = body.get("content")
        content = clean_markdown(raw_content).strip() if isinstance(raw_content, str) else ""
        if not content:
            raise UpstreamError(f"DeepSeek Fetch returned no usable content for {normalized_url}")

        total = len(content)
        if max_num_chars is None:
            limit = _DEEPSEEK_DEFAULT_FETCH_CHARS
            clamped = False
        else:
            requested = int(max_num_chars)
            limit = min(_MAX_FETCH_CHARS, max(_MIN_FETCH_CHARS, requested))
            clamped = limit != requested
        truncated = total > limit
        kept = content[:limit]
        title = _text(body.get("title")) or ""

        header = f"DeepSeek fetch · {total} chars"
        if truncated:
            header += f" (truncated to {limit})"
        if clamped:
            header += f" (max_num_chars clamped to {limit})"
        head = [header]
        if title:
            head.append(f"title: {title}")
        head.append(normalized_url)
        markdown = "\n".join(head) + "\n\n" + kept

        return FetchResponse(
            url=normalized_url,
            title=title,
            content=kept,
            content_chars=total,
            content_truncated=truncated,
            markdown=markdown,
            max_num_chars=limit,
            clamped=clamped,
        )


_cached_client: DeepSeekClient | None = None


def get_client() -> DeepSeekClient:
    """Return the process-wide DeepSeek client."""
    global _cached_client
    if _cached_client is None:
        _cached_client = DeepSeekClient()
    return _cached_client


__all__ = [
    "AUTH_CANDIDATES",
    "DeepSeekClient",
    "FetchResponse",
    "FetchUrl",
    "Query",
    "Recency",
    "SearchHit",
    "SearchResponse",
    "clean_markdown",
    "get_client",
    "render_markdown",
    "validate_query",
    "validate_url",
]
