# golden_duckie

The data plane for this workspace, as one installable package. **It has no MCP
dependency**: nothing here imports `mcp`, declares tools or knows about JSON-RPC.

| Module | What it does |
| --- | --- |
| `core` | Validated settings, typed errors, shared httpx transport, parsing/formatting/rounding/serialization, shared datatypes, DeepSeek web search/fetch |
| `astock_data` | A-share / index / fund / spot-gold / base-metal / crude-oil / hog quotes, K-lines, capital flows, fundamentals, corporate events, treasury yields, local Parquet store. EastMoney is primary, with per-instrument fallbacks to Tencent / Sina / Tonghuashun / CSI / CNI / ChinaBond / Yahoo / SGE / 天天基金 / 集思录 / 搜猪网 / 世铝网 |
| `astock_analysis` | TA-Lib indicator snapshots, signals, window statistics, level distance, relative strength, interactive charts, single-stock valuation and verification checks, NOPAT/ROIC/WACC and sensitivity, A-share/HK equity beta and rolling history, A/H snapshot, market-implied ERP, quality screen, earnings-season report review, same-window forecast consensus cross-validation, and deterministic arithmetic evaluation |
| `portfolio` | Portfolio value and weights, MA deviation, glide path, rebalance, cash-flow split, trigger checks, migration tranches, warn-only document audit, market reconciliation, append-only Parquet ledger. The ledger is retained but deferred until 2027-01-01; `research/portfolio/my_portfolio.md` is the source of truth before then |
| `cli` | Offline analysis/chart commands plus `portfolio-audit-document`, ledger and reconciliation subcommands |

## Install

```bash
# the data plane (no MCP dependency)
.venv/bin/python -m pip install --editable tools/golden_duckie

# the MCP protocol layer, only needed to run the servers
.venv/bin/python -m pip install 'mcp>=2.4,<3'
```

## Run

```bash
# what the MCP clients launch
.venv/bin/python .agents/skills/astock_data/scripts/server.py
```

The offline report CLIs are subcommands of the installed entry point (both
spellings work):

```bash
python -m golden_duckie --help
golden-duckie analysis-indicators 1.601899 --period daily
golden-duckie analysis-window-stats 1.601899 --bars 60
golden-duckie analysis-level-distance 1.601899 --levels 18.5,20,22.4
golden-duckie analysis-compare-performance 1.000300 1.601899 --bars 120
golden-duckie analysis-render-chart 1.601899 --out data/charts/1.601899.html
golden-duckie portfolio-audit-document research/portfolio/my_portfolio.md
golden-duckie portfolio-check-market-observations --doc research/portfolio/my_portfolio.md --as-of 2026-12-16
golden-duckie ledger-verify-integrity
golden-duckie ledger-get-snapshot --as-of 2026-12-16
golden-duckie ledger-check-document --doc research/portfolio/my_portfolio.md
golden-duckie ledger-get-report --json
golden-duckie ledger-build-baseline --as-of 2026-12-31
```

The ledger subcommands and MCP tools exist in code, but per workspace policy
they stay disabled until 2027-01-01. Before then `research/portfolio/my_portfolio.md`
is the sole source of truth, and `portfolio-audit-document` / `portfolio-check-market-observations` are the active
document checks.

## Layout

```text
src/golden_duckie/
├── core/            settings, errors, shared httpx transport (get_json/get_text/fail_fast),
│                    parsing, formatting, rounding, serialization, datatypes,
│                    response view builder (views.py), DeepSeek web search/fetch
│                    (web_search.py), PDF excerpt extraction (pdf.py)
├── astock_data/
│   ├── sources/     one package or module per provider:
│   │                east_money/, tencent/, ths/, sina/, yahoo/, china_bond.py,
│   │                soozhu.py, csi.py, cni.py, sge.py, cnal.py, jsl.py,
│   │                cninfo.py, shengyishe.py
│   ├── kline.py     K-line facade and fallback chain
│   ├── quote.py     instrument quote fallback chain + HKD/CNY FX rate
│   ├── market_snapshot.py  market snapshot aggregation
│   ├── oil.py       oil quote aggregation
│   ├── metal.py     metal spot quote aggregation
│   ├── instrument_catalog.py  static snapshot / metal / oil registries and search
│   ├── treasury.py  CN treasury aggregation: TTL cache + EastMoney → ChinaBond fallback
│   ├── fund.py      fund aggregation: OTC NAV (TTL storage + 天天基金) + ETF premium/discount
│   ├── market.py    market-wide aggregation: index constituents/PE,
│   │                board constituents, capital flows and limit-up pool
│   ├── hog.py       live-hog spot aggregation
│   ├── commodity.py commodity benchmark price aggregation
│   ├── dividend.py  dividend implementation status helper
│   ├── identifiers.py  secid syntax validation/canonicalization
│   ├── contracts.py    KlinePayload / QuotePayload boundary types only
│   ├── presenters/     data-result Markdown presenters (fund/treasury/announcements)
│   │                   + wire response views
│   ├── analysis_inputs.py  analysis-ready data fetch/preparation
│   ├── stock_docs.py   research-document metadata lookup
│   ├── fallback.py     ordered async fallback runner
│   ├── instruments.py  fuzzy instrument search
│   ├── stock/       per-stock aggregation entry points
│   │   ├── financials.py        get_report / get_balance_detail / get_indicators /
│   │   │                        get_company_profile / get_equity_structure
│   │   ├── events.py            get_events / get_announcements (dividend/holder/unlock/CNINFO)
│   │   ├── fund_flow.py         get_fund_flow
│   │   └── research_reports.py  get_reports / get_consensus_forecast
│   ├── storage/     local persistence by data format (management APIs)
│   │   ├── kline.py      Parquet K-line: list_dataset_stats / load_frame / store_bars
│   │   ├── fund.py      Parquet fund NAV: list_series / load_points / store_points
│   │   ├── treasury.py   Parquet curve/history: list_datasets / load_curve / load_history / store_curve / store_history
│   │   ├── commodity.py  Parquet commodity benchmark series
│   │   └── stock/        per-stock history storage + list_data(secid)
│   │       ├── models.py            StockDataset / StockDataEntry
│   │       ├── financials.py        NDJSON snapshots + meta: report/balance/indicators
│   │       ├── events.py            Parquet event tables
│   │       ├── fund_flow.py         Parquet daily stock fund flow
│   │       ├── research_reports.py  flattened Parquet reports + EPS/PE forecasts
│   │       ├── announcements.py     CNINFO announcements + cached PDF paths
│   │       ├── segment_revenue.py   main-business revenue/cost/margin rows
│   │       └── hk_valuation.py      Hong Kong F10 valuation snapshot
│   ├── models/      data models split by domain
│   └── limits.py
├── astock_analysis/ pure calculations only: analyze.py, arithmetic.py, metrics.py,
│                    quality.py, financial_review.py, stock_valuation.py,
│                    normalized_earnings.py, capital_return.py,
│                    capital_sensitivity.py, beta.py, market_erp.py,
│                    consensus_validation.py, models/, presenters/
├── workflows/       orchestration: technical.py, screening.py, valuation.py,
│                    capital.py, market.py, consensus.py, cyclical.py,
│                    announcements.py, visualize.py,
│                    assets/chart.css + assets/chart_page.html
├── portfolio/       calc.py, audit.py, baseline.py, document.py, documents.py,
│                    market_fetch.py, ledger/ (backup, codec, common, reports,
│                    store, verify, writes), reconcile/, models/, presenters/
└── cli.py           golden-duckie analysis-*|portfolio-*|ledger-*
Ledger design notes live in [`docs/portfolio_ledger.md`](docs/portfolio_ledger.md).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GOLDEN_DUCKIE_DATA_DIR` | `<workspace>/data` | Parquet store root |
| `GOLDEN_DUCKIE_LOG_LEVEL` | `INFO` | stderr log level |
| `GOLDEN_DUCKIE_LOG_FORMAT` | `text` | stderr log format: `text` or single-line `json` |
| `GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS` | `120` | overall deadline for one workflow/tool operation |
| `JSL_COOKIE` | – | 集思录 cookie for the full ETF premium list (read by the JSL source) |
| `DEEPSEEK_API_KEY` | – | DeepSeek API key (read by `core.web_search`) |
| `DEEPSEEK_AUTH_JSON` | – | DeepSeek auth JSON path (read by `core.web_search`) |

## Design notes

**One HTTP client per process.** The server lifespan creates a single
`httpx.AsyncClient` and publishes it through `core.http`; throttling and host
cooldown are per host, so a slow EastMoney call no longer delays a Tencent
fallback. The hog adapter is the exception: soozhu.com rejects httpx's TLS
fingerprint, so it uses `curl_cffi` with a browser profile.

**Sources are adapters; orchestration is separate.** `astock_data/sources/`
contains one file per provider and nothing else: each file fetches that
provider's payload and maps it onto `KlinePayload` from
`astock_data/contracts.py`.
Fallback order and per-source `supports` guards live in `astock_data/kline.py`,
`quote.py`, `market_snapshot.py`, `oil.py` and `metal.py`.
`core/http.py` is the shared transport and source-agnostic `get_json` /
`get_text` / `post_json` / `fail_fast` helper.

**Fallbacks share one contract.** Every K-line adapter returns the same
`KlinePayload` (`bars` as typed `KlineBar` records) and every quote adapter returns
the same `QuotePayload`, so the chains need no per-source handling downstream:

- K-lines: SGE (for `118.SHAU` daily) → Sina → EastMoney → Tencent → Tonghuashun → CSI official → CNI official → Sina futures → Yahoo
- Financial statements: EastMoney F10 → Sina open finance; CN treasury yield: EastMoney legacy → ChinaBond official
- Quotes: EastMoney → Tencent → Sina → Sina futures → Yahoo
- Spot metals: EastMoney push2 → 世铝网 (cnal); crude oil: EastMoney → Tencent → Yahoo
- OTC fund NAV (`fund`), ETF premium/discount (`jsl`) and live hog (`hog`) use their own single-source adapters

The Yahoo adapter talks to the same public chart endpoint as `yfinance`
(`/v8/finance/chart/{symbol}`) with the shared `httpx` client: no `yfinance`,
`pandas` or crumb/session dependency. It is last in every chain because some
networks (notably mainland China and datacenter IPs) get HTTP 403/429 from
Yahoo; a five-minute process-level breaker skips it after such a failure.

**Errors are typed for the caller.** Everything expected derives from
`GoldenDuckieError` (plus the plain `ValueError` / `FileNotFoundError` Python
idioms), so a server can map one type to `ToolError` and let real bugs surface.

**Bounds are shared, not duplicated.** Limits live in
`astock_data/limits.py`; the server declares them with
`Annotated[..., Field(le=...)]` and the source layer re-checks the same constant,
so the advertised schema and the runtime guard cannot drift.

**HTTP state is injected by the caller.** `core.http.open_http_state()` is an
async context manager; the servers enter it in their lifespan. Throttling and
host cooldown are per host and belong to that state, so fallback sources stay
independent.

## Development

Everything is configured inside this directory, so the workspace root stays
free of Python project files:

```bash
cd tools/golden_duckie
../../.venv/bin/python -m pytest     # unit tests, all offline (MockTransport for HTTP)
ruff check --fix . && ruff format .  # lint (incl. ANN/PYI) + format
ty check --python ../../.venv/bin/python  # strict type check for src + tests
```

`pyproject.toml` enables Ruff `ANN`/`PYI` and the strict `ty` rules
(`missing-type-argument`, `unsound-return`, `dynamic-function-decorator-return`).
Domain values use shared types from `core/types.py` (`MarketType`, `Period`,
`Adjust`, `FiscalQuarter`, `SecID`) and enums in the layer `models.py` files,
so raw strings only appear at parse/serialization boundaries. `SecID` is a
value object of the EastMoney numeric `MarketType` plus provider symbol;
adapters read `.market`/`.code` directly, while MCP/JSON boundaries serialize
it back to the canonical `<market>.<code>` string.

The servers under `.agents/skills` use `.agents/.ruff.toml` and
`.agents/ty.toml`. There is no `.agents/requirements-servers.txt` in this
workspace; install `mcp` directly as shown above. Run their gates from each
skill so relative imports resolve:

```bash
cd .agents
ruff check --fix skills && ruff format skills
for d in skills/*/scripts; do (cd "$d" && ty check --python ../../../../.venv/bin/python .); done
```
