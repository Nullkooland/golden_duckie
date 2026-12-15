---
name: portfolio-analysis
version: "2.0.0"
description: Portfolio arithmetic for the CNY portfolio — weights, MA deviations, glide paths, rebalance, cash-flow splits, trigger checks, migration tranches and document audit
dependencies:
  mcps:
    - astock_data
    - portfolio_analysis
---

# Portfolio Analysis

组合算术：**只计算，不取数**。价格、净值、份额由 `astock_data` 或基金 App 提供，本 skill 负责市值、权重、偏离、路径与拆分。

## 强制规则（MUST）

- **禁止手算**：市值、成本、收益、收益率、权重、合计、均线偏离、滑行路径、再平衡差额、现金流拆分、移仓批次金额、触发判断，一律走本 skill 的工具。
- 不得用心算结果写文档；工具报错时补参数或先 `market_sync_kline`，**不退化到手算**。
- 金额一律人民币；美元标的价格只作参考，不进入估值。
- 右侧触发（③/④）、闸门、止损/红线与均线偏离用**收盘价 / 单位净值**，不用盘中价；左侧 ①/② 预设限价/条件单可按预设价盘中成交，成交后按实际成交价记录，不据此重判右侧/闸门。
- **文档审计只告警不改写**：`portfolio_audit_document` 检查元信息、表格列数、合计行、持仓/黄金/基金算术与触发距离一致性；先人工复核原句，真实错误才改，确认误报不要为迎合规则改写。审计不替代人工判断，也不自动改 `my_portfolio.md`。
- **账本系统暂缓（2027-01-01 前）**：目前以 `my_portfolio.md` 为唯一事实来源，不启用 `research/portfolio/ledger/`，不调用 `ledger_append_transactions` / `ledger_append_snapshot` / `ledger_verify_integrity` / `ledger_check_document`。相关工具与代码保留，**2027-01-01 正式上线**后再以 `my_portfolio.md` 最近收盘建立期初 baseline 并开始记账；规则阈值仍不搬进账本。
- **对账边界**：当前可用 `portfolio_check_market_observations` / CLI `portfolio-check-market-observations` 做文档与外部行情对账（缺少历史源的字段报 `MARKET_UNVERIFIED`）。**App/券商余额无法自动访问，必须每月完整版更新时由用户人工核对**：总资产、各持仓份额/成本、应急金/弹药库/在途、当月成交/分红/划转，并在 `my_portfolio.md` 的更新记录写明核对日期与结果；2027-01-01 前发现差异直接修订文档，不上账本。
- **闸门（商品/宏观暂停线）必须能双向翻转**：禁用（任一触发）与恢复（须同时满足）都要写出来，只写一半的阈值无法执行。阈值按设定时的价带定，**每季度随完整版复核一次**；一旦基线价格走到阈值另一侧（如沪铝从 21,000 跌到 19,190，而阈值还写着 20,800），规则会退化成永久禁买/永久禁卖，必须按当前价带重设并写清禁用/恢复条件，不得在盘前临时放宽。**禁止反向闸门**：不得设置与核心判断相反、需先卖其他资产才能解锁的组合级闸门（如“黄金<25% 才准买黄金股”），相关性只用统一上限（黄金+黄金股 ≤45%）管理。

## 工具路由

| 需求 | 工具 |
|---|---|
| 组合估值：逐仓市值/成本/收益/权重、分类合计、总资产 | `portfolio_calculate_value` |
| 指数收盘 vs 均线偏离（读本地 Parquet，不联网） | `market_get_ma_deviation` |
| 增量稀释 / 资产结构滑行路径（静态价格） | `portfolio_get_glide_path` |
| 再平衡：偏离多少、该买该卖多少 | `portfolio_get_rebalance_plan`（`targets` 是 `[{name, target_weight}]` 列表，权重为小数比率且合计 1） |
| 月结余分配到各用途（一个"补足"桶） | `portfolio_get_cashflow_plan` |
| 价格触发检查 | `portfolio_check_triggers` |
| 分批移仓：每批每只卖多少、还剩多少 | `portfolio_get_migration_plan` |
| 组合文档确定性审计（只告警不改写） | `portfolio_audit_document` |
| 账本：追加交易事实（2027-01-01 起启用） | `ledger_append_transactions` |
| 账本：追加估值快照（2027-01-01 起启用） | `ledger_append_snapshot` |
| 账本：读最新/指定日期的账本快照 | `ledger_get_snapshot` |
| 账本：校验 schema/重复/更正链/重放 | `ledger_verify_integrity` |
| 账本：文档 ↔ 账本快照对账（2027-01-01 起启用） | `ledger_check_document` |
| 文档 ↔ 外部行情观测对账 | `portfolio_check_market_observations` |
| 从文档建立账本基线（opening+已实现+首快照，2027-01-01 起） | `ledger_build_baseline` |
| 账本历史报告（XIRR/权重漂移/已实现拆分） | `ledger_get_report` |
| 账本备份 | `ledger_backup_files` |
| 记录人工 App/券商核对（ok/diff） | `ledger_record_manual_reconciliation` |

入参字段、取值范围与返回结构见 MCP schema。

## 计算口径

1. **市值 = 数量 × 价格**：股票用股数 × 收盘价；场外基金用份额 × 单位净值；黄金用克数 × 元/克。
2. **成本**：`total_cost` 优先（场外基金在 App 里看到的是总成本）；未给时才用 `数量 × cost_per_unit`。
3. **收益率 = 收益 / 成本**；成本为 0 时返回 `null`。
4. **权重 = 市值 / 总市值（含现金）**。
5. 金额保留 **2 位**小数，单价/净值 **4 位**；内部权重/收益率/偏离等百分比字段均为 0–1 小数比率，展示时保留 **2 位**百分比（如 `0.1234` 显示为 `12.34%`）。
6. 份额按 2 位小数存储时，`份额 × 净值` 与手工市值可能有 **≤0.01 元** 舍入差，属正常。
7. 滑行路径假设**价格静态**、每月按 `monthly` 追加：一次性调仓（如现金并入宽基）要先反映到起始 `value` 里，否则路径偏低。

## 与 astock_data 的分工

| 环节 | 负责方 |
|---|---|
| 股票收盘、指数日线、商品、基金净值 | `astock_data`（`market_get_quote` / `market_sync_kline` / `market_get_fund_nav`） |
| 积存金 / 上海金估值价（SGE 官方收盘） | `astock_data.market_get_kline("118.SHAU")` 最新日线，核对 `source=sge` |
| 黄金触发价（`755 / 816 / 841`） | 沪金主连 `113.aum`（`market_get_quote` 或 `market_get_kline`），**不用于估值** |
| 持仓估值、权重、均线偏离、路径与拆分 | `portfolio_analysis` |

`market_get_ma_deviation` 读的是 `astock_data.market_sync_kline` 落的 Parquet，**先 sync 再算**；`secids` 只接受显式 secid（如 `1.000300` / `1.000001` / `0.399006` / `2.930955` / `100.HSI`），不支持别名。

### 调用规范（模型侧）

1. **指数写 secid**：`1.000300` 沪深300、`1.000001` 上证、`0.399006` 创业板指、`2.930955` 红利低波100、`100.HSI` 恒生。`0.000001` 是平安银行，`1.000001` 才是上证；裸码和别名都不接受。
2. **MCP 错误是返回值**：失败时 `isError: true` + `content[0].text`，不是异常；先看 `ok`。
3. **右侧触发判断用收盘价**（`portfolio_check_triggers` 的 `value`），盘中价只能作为“距阀值多少”的参考；左侧 ①/② 条件单盘中成交按实际成交价记录，不得用盘中价触发右侧/闸门。
4. **商品触发线要区分口径**：长江现货 vs 沪铝主力、SGE 上海金 vs 沪金主连、Brent vs 上海原油，不同口径不可混用；工具返回的 `source` / `as_of` / `note` 要一起读（例如 `source="cnal"` 时 `as_of` 是文章发布时间，不是收盘）。
5. **阈值失效先修规则，不要绕过去**：阈值落到现价另一侧时（永久禁买/禁卖），先把闸门按当前价带重设并写进文档，再谈执行；不允许因为“差一点”而临时放宽触发条件。

## 典型调用

```json
portfolio_calculate_value(
  positions=[
    {"name":"黄金积存金","kind":"gold","quantity":217.5,"price":755.40,"cost_per_unit":917.33},
    {"name":"沪深300","kind":"fund","quantity":68038.97,"price":1.4221,"total_cost":112387.31},
    {"name":"红利低波","kind":"fund","quantity":17236.69,"price":1.7023,"total_cost":28854.61}
  ],
  cash=30747.26
)
```

```json
portfolio_get_glide_path(
  current=[
    {"name":"黄金","value":164299.50},
    {"name":"基金","value":240044.09,"monthly":20000},
    {"name":"股票","value":0,"monthly":3000},
    {"name":"现金","value":30747.26}
  ],
  months=[0,12,24,30]
)
```

```json
market_get_ma_deviation(secids=["1.000300","1.000001"], window=500, tail=2)
```

```json
portfolio_get_rebalance_plan(
  current=[{"name":"黄金","value":164299.50},{"name":"基金","value":240044.09}],
  targets=[{"name":"黄金","target_weight":0.4},{"name":"基金","target_weight":0.6}],
  band=0.05
)
```

## 前置条件

- 算术在 `tools/golden_duckie/`（editable 安装，只有 `polars` 等数据依赖，无 `mcp`）；MCP 层在 `scripts/server.py`：

  ```bash
  .venv/bin/python -m pip install --editable tools/golden_duckie
  .venv/bin/python -m pip install -r .agents/requirements-servers.txt
  .venv/bin/python .agents/skills/portfolio_analysis/scripts/server.py
  ```

- 数据根目录默认 `<工作区>/data`（`GOLDEN_DUCKIE_DATA_DIR` 可覆盖）。
