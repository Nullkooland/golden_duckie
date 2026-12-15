# AGENTS.md

## 投资分析

### 文档格式

> 适用于所有 `markdown` 文档。

- 日期：yyyy-mm-dd, 不能省略年份，比如 2027-01-01。
- 百分比：统一用 % 后缀，比如 20%, 不要用中文（比如多少个百分点）或 pct。
- 金额：如无特别说明，都以人民币计价。千分位用 , 分隔。不需要精确到个位的大金额根据情况表示为万/亿/万亿，数字部分还是用阿拉伯数字，数字和中文金额单位之间有空格，比如 45.3 万， 120.0 亿，4 万亿等。
- 代码：所有标识符、代码、证券代码用 `` 包裹，比如 `market_get_kline`, `118.SHAU`, `0.000807` 等。

### 研究与文档纪律

- **事实与观点分开**：`【事实】`（有来源与日期）、`【估计】`（注明假设）、`【假设】`（未验证）、`【判断】`（分析结论）。没有证据就写“待验证/数据不足”，不编造。
- **个股必须维护论文卡**：持仓与观察池个股在 `research/stocks/<行业>/<公司>.md` 的 H1 之后保留 `## 投资论文卡`（模板与规则见 `.agents/skills/astock_thesis/`）。论文卡只记录“为什么买/看、是否失效”，**不重复也不覆盖** `research/portfolio/my_portfolio.md` 的触发价、额度与权重带。
- **镜子测试**：5 句话写不完整 = 论文不合格，不建仓；无论文卡的持仓标“待建论文”，不替用户补理由。
- **漂移只认证据**：股价涨跌只改估值锚点；只有财报/公告/经营数据等新证据能改变假设状态（🟢/🟡/🔴/⚫）。红线触发优先于“便宜/跌多了”。
- **文档数字必须可复算**：单股估值/分析用 `astock_analysis` 的 `stock_compute_terminal_value` / `stock_compute_implied_expectations` / `stock_screen_quality` / `stock_review_financial_report` / `stock_verify_market_cap` / `stock_verify_valuation_ratios` / `stock_cross_validate_field` / `stock_compute_scenario_valuation` / `stock_compute_normalized_earnings`；更新 `my_portfolio.md` 后运行 `portfolio_audit_document`（只告警不改写），人工确认后修正真实错误，不盲目迎合误报。
- **个股正文不重复短期行情**：`my_portfolio.md` 的个股正文只保留观察、触发、操作/闸门、止损/红线；逻辑、估值、财务数据与历史分析放在对应 `research/stocks/<行业>/<公司>.md` 研究文档。未标日期的现价/均线/PE/PB/技术指标以表格和观察表为准；历史数据必须注明日期（历史，YYYY-MM-DD）。
- **账本系统暂缓上线（2027-01-01 前）**：目前一切交易、持仓、估值、现金与历史记录以 `research/portfolio/my_portfolio.md` 为唯一事实来源；不启用 `research/portfolio/ledger/`，不调用账本写入/校验工具（`ledger_append_transactions` / `ledger_append_snapshot` / `ledger_verify_integrity` / `ledger_check_document`），不把规则阈值搬进账本。**2027-01-01 起正式上线**，届时以最近收盘 `my_portfolio.md` 建立期初 baseline 后才开始记录交易。

## 工具开发

### 重构原则

- **不保留向后兼容**：重构时直接改路径、名称、签名和类型，并同步迁移所有存量测试、文档、数据、提示词与配置；不要留兼容别名、兼容分支或旧字段。

### 命名格式

- 如无特殊说明，所有文件、变量、函数命名使用 `snake_case` 格式，常量用 `UPPER_CASE` 格式。
- 所有函数使用 `<verb>` 或 `<verb>_<noun>` 形式，尽量 self-explained。
- 对外 MCP API 工具名和内部业务库公开 API 函数名均必须符合 `<domain>_<verb>_<noun>`（如 `stock_get_consensus_forecast`、`market_get_kline`、`portfolio_check_triggers`、`stock_compute_terminal_value`），不得省略 `<domain>`；跨资产的行情/工具用 `market`，单股工具用 `stock`，投资组合、账本分别用 `portfolio` / `ledger`，独立 server 用自身域名（如 `polars`、`web`）；唯一例外是 `eval_arithmetic_expr`。
- 内部 API 若加上模块命名空间已能 self-explained，则省略冗余 `<domain>`，例如 `ledger.append_transactions`，而不是 `ledger.ledger_append_transactions`；
- 仅在本模块内部使用的 helper 函数、类型、常量等必须以 `_` 开头表示 private scope。
- 计数变量统一使用 `num_<noun>`（`<noun>` 必须是复数形式）加可选 `_<modifier>` 后缀（如 `num_pages`、`num_rows`、`num_rows_added`、`num_items_succeeded`），不要使用 `count`、`added`、`pages` 等含糊名称；表示数量阈值时加上 `min/max_` 前缀（如 `max_num_pdfs`、`max_num_chars`、`min_num_institutions`）。
- 同一 model 中若同时有实例容器和对应计数，二者必须使用同一个复数名词：容器用 `<noun>`，计数用 `num_<noun>`（如 `hits` ↔ `num_hits`、`points` ↔ `num_points`、`rows` ↔ `num_rows`）。

### Python 编程规范

- 请参考 `dev-modern-python` SKILL.

### LSP 工具

在本工作区对任何 Python 代码（包括 `tools/golden_duckie/`、`.agents/skills/*/scripts/` 等）进行阅读、编写、修改或重构时，必须通过 `@ian-pascoe/pi-lsp` 插件的 `lsp_*` 工具获取 lint 与语义/类型信息，不要只靠模型猜测或只跑测试。服务器在 `~/.pi/agent/settings.json` 的 `lsp.servers` 中配置：`ruff`（`ruff server`）与 `ty`（`ty server`）同时处理 `.py` / `.pyi`；本工作区通过 codemode 调用（`tools.lsp_*`）。

- **代码审阅 / 修改前**：调用 `lsp_diagnostics({ file_path })`（不要传 `server_id`，让 ruff 和 ty 都运行），把结果作为 lint 与类型检查依据。结果按 `server_id` 分组，可能同时返回 `ruff` 与 `ty` 两份诊断。
- **语义导航**：`lsp_hover`、`lsp_goto_definition`、`lsp_find_references`、`lsp_document_symbols`（`depth` 默认 1 只看顶层与成员，`depth: "all"` 看全树）、`lsp_workspace_symbols`（需 `query` 与 `file_path`）。行列均为 1-based，列要落在标识符 token 上。
- **修改后**：`edit` / `write` 成功后插件会自动把**新增**诊断追加到工具结果（带基线对比，如 `1 new; unchanged: 1 error, 1 warning`）；先看这段输出，需要完整列表或确认清零时再调用 `lsp_diagnostics({ file_path })`。
- **自动修复（ruff）**：`lsp_code_actions`、`lsp_rename`、`lsp_format_*` 只生成预览（返回 `preview_id`），不改文件；用 `lsp_apply({ preview_id })` 才落地。ruff 一键修复：`lsp_code_actions({ file_path, range, only_kinds: ["source.fixAll.ruff"] })` → `lsp_apply`；整理 import 用 `only_kinds: ["source.organizeImports.ruff"]`。若返回的 action `summary` 为 `No changes`（`mutation_manifest` 为空）则无需 `lsp_apply`。`range` 形如 `{ start: { line: 1, character: 1 }, end: { line: N, character: 1 } }`。文件被其他改动修改后旧预览会失效（`file changed`），需重新获取。
- **编写/重构时**：用 ty 的语义信息检查类型（含 `dataclass` 字段、联合类型、`Enum`、可空性等），不要用 `# type: ignore` 掩盖问题；需要命令行复核时可用 `ty check tools/golden_duckie` 与 `ruff check` / `ruff format --check`，但以 `pi-lsp` 的诊断/修复为准。
- **并发**：每个服务器诊断请求并发上限默认 2（`maxConcurrentDiagnostics`），多个诊断调用并发时可能排队，顺序调用通常更快。
- **完成标准**：相关文件 `lsp_diagnostics` 无错误或警告（ruff 与 ty 均为空），且现有测试（`tools/golden_duckie` 下 `pytest`）仍通过。

## 上下文管理

本工作区启用了上下文压缩记忆类插件，各提供一个只读恢复工具，按证据类型选用：

- **`context_tree_query`**：只用于取回被压缩（prune）剔除的原始工具输出。仅接受压缩摘要中给出的 `t1`/`t2` 等短引用；不要凭猜测构造引用。
- **`recall`**：只用于回查 `pi-observational-memory` 观察/反思（12 位十六进制 id）的原始来源条目。仅接受记忆摘要中出现的 id；不要把它当语义搜索或浏览会话记录的工具。
- **两者 ID 空间不通用**：不要把 `t1` 传给 `recall`，也不要把记忆 id 传给 `context_tree_query`；上下文中没有对应引用/id 时，不要调用这两个工具去试探。
- **先定位再回查**：需要精确硬数据（交易价格、财务数字、日期、公告口径等）时，先用摘要定位线索，再用对应工具取回原文核对；摘要中的概述数字不能直接当证据引用。
- **配合使用**：OM 记忆给出结论或线索时，用 `recall` 查其原始来源；若原始来源是更早轮次已被压缩的工具输出，再用 `context_tree_query` 按该轮摘要中的 `tN` 取回完整输出。
- **只读历史**：两者都只返回会话中已记录的内容，不会重新拉取行情或读取最新文件；需要最新数据时使用对应的数据/文件工具。
