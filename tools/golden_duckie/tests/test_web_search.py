"""Unit tests for the DeepSeek web search validation/render helpers."""

import pytest

from golden_duckie.core.web_search import (
    SearchHit,
    _fit_query,
    _validate_localization,
    clean_markdown,
    render_markdown,
    validate_query,
    validate_url,
)


def test_validate_query_rejects_blank_and_trims() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        validate_query("   ")
    assert str(validate_query("  hello world  ")) == "hello world"


def test_fit_query_keeps_filters_and_drops_trailing_words() -> None:
    long_query = " ".join(f"term{index}" for index in range(40))
    fitted, dropped = _fit_query(long_query, allowed_domains=["example.com"], lang="zh")
    assert "site:example.com" in fitted
    assert "lang:zh" in fitted
    assert len(fitted) <= 128
    assert "trailing query words" in dropped or "query tail" in dropped


def test_fit_query_rejects_impossible_filter_budget() -> None:
    with pytest.raises(ValueError, match="128-character"):
        _fit_query("x", allowed_domains=["a" * 140])


def test_fit_query_truncates_long_single_word() -> None:
    fitted, dropped = _fit_query("x" * 200)
    assert len(fitted) <= 128
    assert "query tail" in dropped


def test_validate_localization_requires_ip_address() -> None:
    assert _validate_localization(None) is None
    assert _validate_localization(" 203.0.113.7 ") == "203.0.113.7"
    with pytest.raises(ValueError, match="IPv4 or IPv6"):
        _validate_localization("zh-CN")


def test_validate_url_rejects_unsafe_or_invalid_urls() -> None:
    for url in (
        "",
        "ftp://example.com/file",
        "https://user:pass@example.com/",
        "http://localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://[::1]/",
        "http://[fc00::1]/",
    ):
        with pytest.raises(ValueError):
            validate_url(url)
    assert str(validate_url("https://example.com/path")) == "https://example.com/path"


def test_render_markdown_handles_empty_and_truncated_results() -> None:
    empty = render_markdown("test", [])
    assert "没有返回结果" in empty
    hit = SearchHit(
        title="Example",
        url="https://example.com",
        snippet="short",
        summary="summary",
        site_name="Example",
        date=None,
        authority=3,
        rerank_score=1.8,
        content="x" * 4001,
    )
    rendered = render_markdown("test", [hit], need_content=True)
    assert "Example" in rendered
    assert "authority 3/4" in rendered
    assert "content truncated" in rendered
    assert "**Example**" in clean_markdown("**Example**")


def test_client_retry_delay_uses_retry_after_and_jitter(monkeypatch: pytest.MonkeyPatch) -> None:
    from golden_duckie.core import web_search

    assert web_search.DeepSeekClient._retry_delay("2.5", 1) == 2.5
    assert web_search.DeepSeekClient._retry_delay("999", 1) == 10.0
    monkeypatch.setattr(web_search.random, "uniform", lambda _a, _b: 0.25)
    assert web_search.DeepSeekClient._retry_delay(None, 1) == 1.25
