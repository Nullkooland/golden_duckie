"""Unit tests for the standalone polars_mcp catalog and guide helpers."""

import pytest
from polars_mcp.catalog import browse_api, get_docstring, search_api
from polars_mcp.errors import InvalidInputError, NotFoundError
from polars_mcp.guides import load_guide
from polars_mcp.models import ResponseFormat


def test_search_rejects_blank_query_and_bad_filters() -> None:
    with pytest.raises(InvalidInputError, match="blank"):
        search_api("   ")
    with pytest.raises(InvalidInputError, match="unknown class_filter"):
        search_api("filter", class_filter="Nope")
    with pytest.raises(InvalidInputError, match="unknown namespace_filter"):
        search_api("contains", namespace_filter="nope")
    with pytest.raises(InvalidInputError, match="limit must be between"):
        search_api("filter", limit=0)


def test_search_empty_result_and_json_format() -> None:
    response = search_api(
        "definitely-not-a-polars-symbol-xyz",
        response_format=ResponseFormat.JSON,
        max_num_chars=200,
    )
    assert response.num_results == 0
    assert response.hits == []
    assert "No results" in response.markdown
    assert response.truncated is False


def test_browse_rejects_unknown_categories_and_namespaces() -> None:
    with pytest.raises(InvalidInputError, match="category must not be blank"):
        browse_api("  ")
    with pytest.raises(InvalidInputError, match="Unknown category"):
        browse_api("NotAClass")
    with pytest.raises(InvalidInputError, match="Unknown class"):
        browse_api("Nope.str")
    with pytest.raises(InvalidInputError, match="Namespace"):
        browse_api("Expr.not_a_namespace")
    with pytest.raises(InvalidInputError, match="limit must be between"):
        browse_api("functions", limit=0)


def test_get_docstring_rejects_missing_and_handles_prefix_forms() -> None:
    with pytest.raises(InvalidInputError, match="name must not be blank"):
        get_docstring("  ")
    with pytest.raises(NotFoundError, match="not found"):
        get_docstring("definitely_not_a_polars_api")
    resolved = get_docstring("pl.col")
    assert resolved.name == "col"
    assert resolved.full_name.startswith("polars.")


def test_guide_errors_are_typed() -> None:
    with pytest.raises(InvalidInputError, match="guide must not be blank"):
        load_guide("  ")
    with pytest.raises(InvalidInputError, match="Unknown guide"):
        load_guide("no-such-guide")
