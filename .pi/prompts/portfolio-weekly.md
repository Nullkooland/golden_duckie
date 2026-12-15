---
description: 完整版组合更新：取价、重算、按文档检查触发、更新 my_portfolio.md
---

执行**完整版**更新（每月第一个周五，或 `my_portfolio.md` 中定义的触发条件），写入 `research/portfolio/my_portfolio.md`。

所有阈值、触发价、权重带、额度、日期与纪律**以 `research/portfolio/my_portfolio.md` 为准**，本文件不重复，只描述取数、检查与更新流程。日常周五的轻量版不跑本命令。

> **工具名写法**：下文写成 `astock_data.market_get_quote` 的形式，意思是 `astock_data` 这个 MCP server 的 `market_get_quote` 工具（pi 的 codemode 里用 `tools.mcp__astock_data__get_market_quote({...})`，`api("astock_data")` 或 `describeNamespace("mcp__astock_data")` 可查看全部工具与说明）。

步骤：

1. **读取文档**：读 `research/portfolio/my_portfolio.md`（持仓数量/份额/成本、上一期市场收盘、规则表、观察表、执行卡）与 `research/portfolio/context.md`（当前状态与决策日志）。所有检查项从文档现读，不凭记忆套数值。

2. **取数**（报价 / K 线自动回退源；整条调用仍失败时按服务端提示等待重试）：
   - **个股**：对文档持仓表与观察表中的个股用 `astock_data.market_get_quote` 取现价。
   - **黄金估值**：用 `astock_data.market_get_kline` 取文档指定的估值标的（只取最新日线）；**必须核对返回的 `source`**，非官方口径要在报告里注明。
   - **指数均线**：先 `astock_data.market_sync_kline` 更新文档指定的指数，再用 `portfolio_analysis.market_get_ma_deviation` 取均线偏离。**同步失败不跳过**：照常用现有 Parquet 出数，但要在报告注明数据截至日（`astock_data.market_list_local_data` 的 `last_date`）以及 `market_sync_kline` 返回的 `note`。
   - **基金**：用 `astock_data.market_get_fund_nav` 取文档持有基金的单位净值；取不到就用上一期净值并注明“未更新净值”。定投金额一律取 App 实际扣款，不用基准推算。
   - **市场面板**：`astock_data.market_get_snapshot()` 一次取回（可按 `categories=[...]` 只看部分）；缺失项看返回的 `missing` / `note`，再用 `market_get_quote` 单独补。
   - **A 股隐含 ERP**：用 `astock_analysis.market_compute_implied_erp(index_code="000300")` 取沪深 300 PE(TTM)、盈利收益率、中国 10Y、隐含 ERP、配置基线 ERP 与差值；记录截至日和 `cn10y_source`。该值仅作市场温度计与估值敏感性交叉校验，**不改变定投、触发价、权重带、闸门与再平衡，也不进入本周操作建议**。
   - **专题数据**：布伦特等原油用 `market_get_oil_price`；猪价与饲料用 `market_get_hog_price`（`series` 见文档需要）；资金流用 `market_get_fund_flow`（`scope="market"|"sector"`）与 `stock_get_fund_flow`；个股财务/公告/研报用 `stock_get_financial_report` / `stock_get_events` / `stock_get_research_report`。
   - **周涨跌**：用“上期收盘 → 本期收盘”计算，不能只抄当日涨跌。

3. **更新 ### 市场状况**：必须重拉本期收盘，不得沿用上一期表格；按文档要求写周涨跌与基本面主线。美元标的标“仅参考”；接口断连时用财经媒体收盘稿并注明“截至 X 日”。另在市场状况追加一行：**A 股隐含 ERP（参考）** = `market_compute_implied_erp` 的 `implied_erp`（截至日、PE TTM、10Y、配置基线差），只记录、不触发任何动作。

4. **重算**：用 `portfolio_analysis.portfolio_calculate_value` 汇总市值、成本、收益、收益率与各类资产占比，不要手算。

5. **检查策略触发条件**：逐项对照 `my_portfolio.md` 中的规则表、观察表与执行卡，阈值、日期、额度、口径全部查文档，本文不重复：
   - 黄金：权重带与复审点（按文档）。
   - 定投：指数均线偏离与档位（按文档），以 App 实际扣款为准。
   - 主题基金：移仓执行卡与加速条款（按文档）。
   - 现金流：定投、弹药库与额度上限（按文档）。
   - 个股：现价与成本、各批触发价、闸门与止损（按文档）；需要距离/指标时用 `portfolio_analysis` / `astock_analysis` 的对应工具，不手算。
   - 商品与宏观：猪价、饲料、铝/铜、布伦特等按文档对应闸门核对。
   - **论文卡复核**：读持仓/观察个股的 ## 投资论文卡（规则见 `.agents/skills/astock_thesis/`）。有新财报/公告时先用 `astock_analysis.stock_review_financial_report`（数据勾稽 + 纪律检查 + 异动提示，按 `.agents/skills/astock_thesis/`「财报季审阅」流程）再用 `stock_get_events` 核对核心假设与红线，按 🟢/🟡/🔴/⚫ 记录变化与证据；无新证据写“无变化”；**红线触发优先于价格/便宜**；无卡持仓写“待建论文”，不编造买入理由。论文卡不改变 `my_portfolio.md` 的触发价与额度。
   - 记录哪些已触发、未触发、因数据缺失无法判断；事实/估计/判断标注清楚（【事实】【估计】【假设】【判断】）。

6. **更新 `research/portfolio/my_portfolio.md`**：
   - 重写 ### 市场状况 的表格、周涨跌与基本面总结。
   - 重写 ### 本周操作建议：按文档要求的分类与条目上限，每条带数量或触发价；上期未触发的按文档规则顺延。
   - 更新 `metadata.update_date`、持仓表、资产配置表、各品种表格与观察表。
   - 在 ## 更新记录 追加一行（日期、总资产、总收益、收益率、本周已执行的操作）。
   - 写完后运行 `portfolio_analysis.portfolio_audit_document(path="research/portfolio/my_portfolio.md")`（或 `python -m golden_duckie portfolio-audit-document ...`）；它只告警不改写，逐条人工确认：真实算术/表格错误必须修正，确认是误报的不要为迎合规则改写。
   - **精简正文规则**：`my_portfolio.md` 个股正文只保留观察、触发、操作/闸门、止损/红线；个股逻辑、估值、财务数据、历史技术分析写进对应的 `research/stocks/<行业>/<公司>.md` 研究文档。未标日期的现价、均线、PE/PB、RSI 等技术/行情数字只放在股票表与每周观察表。
   - **账本系统暂缓**：2027-01-01 前账本系统不启用，**不要调用任何账本工具**（`ledger_append_transactions` / `ledger_append_snapshot` / `ledger_verify_integrity` / `ledger_check_document`），也不要生成 `research/portfolio/ledger/` 数据。所有交易、申赎、分红、现金、持仓、估值与历史记录一律直接更新 `my_portfolio.md`。
   - **对账（仅文档）**：文档内部审计用 `portfolio_audit_document`；如需外部行情核对可用 `portfolio_check_market_observations` / CLI `portfolio-check-market-observations --as-of`（不改写文档）。**每月完整版由用户人工核对 App/券商**：总资产、各持仓份额/成本、应急金/弹药库/在途、当月成交/分红/划转，并在 更新记录 写明核对日期与结果。

7. **汇报**：只讲本周变化、触发的条件、需要做什么，保持简短。

纪律以 `my_portfolio.md` 为准（右侧 ③/④、闸门与止损/红线只认收盘价；左侧 ①/② 按预设限价/条件单可盘中成交；不随手改触发价、清单之外不交易、不手算等）。不要修改持仓数量/成本，除非用户明确说本周有买卖。
