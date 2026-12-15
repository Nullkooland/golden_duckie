"""golden_duckie - market data, technical analysis and portfolio maths.

Layout
------
``golden_duckie.core``
    Settings, error types, shared HTTP transport, parsing and datatype
    helpers.
``golden_duckie.astock_data``
    A-share / index / fund / gold / base-metal / crude-oil / hog data sources
    plus the local Parquet store.
``golden_duckie.astock_analysis``
    Indicators, window statistics and interactive chart rendering from the
    local store.
``golden_duckie.portfolio``
    Portfolio arithmetic: valuation, weights, MA deviation, glide paths,
    rebalance, cash-flow splits, trigger checks and migration tranches.
``golden_duckie.cli``
    Offline report/chart commands (``golden-duckie ...``).

This package is the data plane only: it has no MCP dependency and knows nothing
about the protocol. The MCP servers live in ``.agents/skills/*/scripts/server.py``;
the ``polars`` server is standalone, while ``web_search`` wraps
``golden_duckie.core.web_search``.
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
