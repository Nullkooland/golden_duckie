# 组合历史账本（Portfolio Ledger）最小实现

> 状态：**暂缓上线**。2027-01-01 前账本系统不启用，一切以 `research/portfolio/my_portfolio.md` 为准；**2027-01-01 正式上线**后才开始记录交易。
> 定位：个人投资用的**只追加事实账本**，不做完整会计系统。

## 1. 边界

- **Parquet 账本只存客观事实与计算快照**：交易流水、现金/申赎/分红/转账、定期估值快照。
- **规则仍在 `research/portfolio/my_portfolio.md`**：触发价、额度、权重带、执行卡、判断与估计不进账本。
- **不建**：订单表、复式记账、税费系统、债券计息引擎、FIFO/多批次成本引擎。
- 费用可有可无：`fee` 字段可空/默认 0；小额佣金不单独建模。
- 成本采用**加权平均/App 成本**口径，快照直接记录 `cost`。

## 2. 文件布局

```text
research/portfolio/ledger/
├── manifest.json        # schema_version / 行数 / sha256 / 最新日期（工具生成）
├── transactions.parquet # 事实流水（append-only）
├── snapshots.parquet    # 定期估值快照（append-only）
├── reconciliations.parquet # 每月人工 App/券商核对留痕（ok/diff）
└── backups/             # backup_files 生成的时间戳备份（可选，默认在账本外指定）
```

- `data/` 仍被 `.gitignore` 忽略，账本只存本地。
- 写入通过工具：读已有文件 → 追加 → 校验 → 临时文件原子替换 → 重写 manifest。
- 禁止直接手改 Parquet。

## 3. `transactions.parquet`

| 字段 | 类型 | 说明 |
|---|---|---|
| `txn_id` | String | 由字段规范化哈希生成，重复提交会被拒绝 |
| `date` | Date | 交易/事项归属日 |
| `type` | String | `buy` / `sell` / `subscribe` / `redeem` / `dividend` / `deposit` / `withdraw` / `transfer` / `opening` / `fee` / `realized_pnl` |
| `category` | String | 宽基 / 主题 / 个股 / 黄金 / 债券 / 现金（可扩展） |
| `bucket` | String nullable | 现金归属，如 应急金 / 弹药库；桶间划转用带正负 `amount` 的 `transfer` 行 |
| `instrument_id` | String nullable | secid 或标的代码 |
| `name` | String | 标的名称 |
| `quantity` | Float64 nullable | 份额/股数/克数（写入时保留 4 位小数） |
| `price` | Float64 nullable | 成交价/净值/成本单价（写入时保留 4 位小数） |
| `amount` | Float64 nullable | 带符号人民币现金变动：买入/申购为负，卖出/分红/存入为正（保留 2 位小数） |
| `total_cost` | Float64 nullable | `opening` 或总成本（避免份额×单价舍入差，保留 2 位小数） |
| `realized_pnl` | Float64 nullable | 单笔卖出/赎回已实现盈亏；期初用 `type=realized_pnl` 的 `amount` 记累计已实现（保留 2 位小数） |
| `fee` | Float64 | 可选，默认 0（保留 2 位小数） |
| `source` | String | `app_confirm` / `doc_backfill` / `manual` 等 |
| `recorded_at` | Datetime(ms, UTC) | 系统写入时间 |
| `note` | String | 备注：成交/确认日差异、在途、含税、破例等 |
| `supersedes_id` | String nullable | 更正哪条旧事实；旧行保留，不覆盖 |

约定：

- 只追加；更正用新行 + `supersedes_id`。
- `opening` 作为历史基线；无法从旧文档恢复的历史不伪造。
- `amount` 只表示现金流；持仓成本用 `total_cost` 或 `quantity × price` 记录在快照中。

## 4. `snapshots.parquet`

| 字段 | 类型 | 说明 |
|---|---|---|
| `snapshot_id` | String | 唯一快照 ID，重复拒绝 |
| `as_of` | Date | 估值日 |
| `category` | String | 资产类别 |
| `bucket` | String nullable | 现金桶 |
| `instrument_id` | String nullable | 标的代码 |
| `name` | String | 标的名称 |
| `quantity` | Float64 nullable | 数量（4 位小数） |
| `price` | Float64 nullable | 估值价/净值（4 位小数） |
| `market_value` | Float64 | 市值；有数量×价格时自动计算并校验（2 位小数） |
| `cost` | Float64 | 成本；未给时默认等于市值（现金，2 位小数） |
| `weight` | Float64 | 自动计算，小数比率，合计 1（6 位小数） |
| `price_date` | Date nullable | 价格/净值日期（基金 T+1 与 `as_of` 可不同） |
| `price_source` | String | sge / fund_nav / tencent / doc 等 |
| `document_hash` | String nullable | 对应 `my_portfolio.md` 的 sha256 |
| `recorded_at` | Datetime(ms, UTC) | 写入时间 |

- 快照行冻结当时估值，不做原地修改。
- 组合总市值/总成本/收益/收益率由快照行汇总得到，不另存汇总表。

## 4.1 `reconciliations.parquet`（人工 App/券商核对留痕）

| 字段 | 类型 | 说明 |
|---|---|---|
| `reconciliation_id` | String | 由日期/来源/状态/备注哈希生成，重复提交拒绝 |
| `as_of` | Date | 被核对的组合日期 |
| `source` | String | `manual` / `app` / `broker` 等 |
| `status` | String | `ok` / `diff` |
| `note` | String | 核对说明或差异明细 |
| `recorded_at` | Datetime(ms, UTC) | 记录时间 |

## 4.2 账本历史报告

`get_history_report` / `ledger-get-report` 输出：
- 快照时间序列：总市值/总成本/账面收益/收益率；
- 已实现基线 + 基线后分红 → 已实现合计；
- 未实现盈亏（最新快照）；
- XIRR（基于 `deposit`/`withdraw` 现金流与快照市值）；
- 首末快照权重漂移 top 列表。

## 5. 工具接口

模块：`golden_duckie.portfolio.ledger`

- `ledger.append_transactions(items)`：校验并只追加交易事实（含 `realized_pnl` 期初基线）。
- `ledger.append_snapshot(snapshot_id, as_of, positions, document_hash)`：计算市值/权重并只追加快照。
- `ledger.get_snapshot(as_of)`：按日期读取并汇总（含累计已实现盈亏）。
- `ledger.verify_integrity()`：校验 schema、重复 ID、更正链、快照算术、manifest 哈希、事件重放、人工核对记录。
- `ledger.get_history_report(start, end)`：历史序列、已实现/未实现拆分、XIRR、权重漂移。
- `ledger.backup_files(out_dir)`：复制 manifest + 所有 Parquet 到时间戳备份目录。
- `ledger.record_manual_reconciliation(as_of, status, note, source)`：记录人工 App/券商核对状态。
- `baseline.build_from_document(markdown, as_of, snapshot_id)`：从 `my_portfolio.md` 解析 opening + 已实现基线 + 首张快照（2027-01-01 上线用）。

MCP（`portfolio_analysis`，2027-01-01 起使用）：

- `ledger_append_transactions`
- `ledger_append_snapshot`
- `ledger_get_snapshot`
- `ledger_verify_integrity`
- `ledger_build_baseline`
- `ledger_get_report`
- `ledger_backup_files`
- `ledger_record_manual_reconciliation`
- `ledger_check_document`
- `portfolio_check_market_observations`

CLI：

```bash
golden-duckie ledger-verify-integrity
golden-duckie ledger-get-snapshot --as-of 2026-12-31
golden-duckie ledger-append-transactions --file transactions.json
golden-duckie ledger-append-snapshot --file snapshot.json
golden-duckie ledger-get-report --from 2027-01-01 --to 2027-12-31 --json
golden-duckie ledger-backup-files --out research/portfolio/backups
golden-duckie ledger-build-baseline --as-of 2026-12-31
golden-duckie ledger-record-manual-reconciliation --as-of 2026-12-31 --status ok --note "App 核对一致"
```

## 6. 场景覆盖

| 场景 | 记录方式 |
|---|---|
| 0. 每月工资结余 | `deposit` + `transfer`（分到弹药库/应急金）+ `subscribe` |
| 1. 周五定投确认 | `subscribe`（日期为确认日，净值放 `price`，金额放 `amount`，备注订单日） |
| 2. 买卖股票/基金/黄金/债券 | `buy`/`sell`/`subscribe`/`redeem`；债券基金按基金处理 |
| 3. 分红 | `dividend`，记净到账 `amount`；再投资/含税写 `note` 或同时记份额 |
| 4. 临时收入支出 | `deposit`/`withdraw` + `note`；大额调配用 `transfer` |
| 5. 移仓/赎回 | `redeem`，确认日/净值/金额；在途写备注 |
| 6. 仓位评估与再平衡 | 定期 `snapshots` 出权重/市值；规则仍在文档 |
| 7. 新增债券等标的 | 直接扩展 `category`/`instrument_id`；真买单债再补条款 |

## 7. 后续按需扩展（暂不做）

- 订单计划表 / 定投与移仓批次关联；
- 分红含税拆分、股票股利/红利再投资专用字段；
- 债券条款、应计利息与到期兑付；
- 分类/再平衡计划快照与执行关联；
- 审计结果历史表、行情快照表（目前审计所需行情仍按需从 `astock_data` 取）。

## 9. 对账机制

### 自动对账 1：账本自校验
`golden-duckie ledger-verify-integrity` / `ledger_verify_integrity`：schema、重复 ID、更正链、快照算术、manifest 哈希、事件重放。

### 自动对账 2：文档 ↔ 账本
`golden-duckie ledger-check-document` / `ledger_check_document`：

- 先比较文档 `data_as_of` 与账本快照 `as_of`，日期不一致直接 `DATE_MISMATCH`，不做数字对比；
- 日期一致时比较：
  - 资产配置表：应急金 / 弹药库 / 在途 / 债券 / 黄金 / 基金 / 股票 / 合计；
  - 黄金表的克数、现价、总市值、总成本；
  - 基金汇总的总市值/总成本，基金明细的份额、净值、市值、成本。
- 只看文档能结构化解析的表格；正文判断与估计不参与。

### 自动对账 3：文档 ↔ 外部行情
`golden-duckie portfolio-check-market-observations --as-of YYYY-MM-DD`（或 `portfolio_check_market_observations` 传入观测列表）：

- 解析文档的「市场状况」「股票」「基金」表；
- 用 `astock_data` 日线/基金净值（或外部提供的 `MarketObservation` 列表）对比数值、涨跌幅、日期；
- 支持日线/净值的指数、个股、基金、SGE 金价、期货主连、Brent、美元指数等；
- 长江现货、美债 10Y 等没有历史日线源的字段输出 `MARKET_UNVERIFIED` 警告，不静默跳过；
- 文档为午间/盘中数据时，数值差异降级为警告并注明口径；
- 依赖历史日线，不能对盘中实时做「收盘级」核对。

### 人工对账：App / 券商 ↔ 账本（无法自动化）
个人账户没有可用的稳定 API/凭证，**每月完整版更新时由用户人工核对**：

1. 打开券商 App / 基金 App / 银行与黄金账户；
2. 核对总资产、每个持仓的份额/克数与成本，与文档 + 最新账本快照比较；
3. 核对现金：应急金、个股弹药库、在途赎回款分别与 App 账户余额一致；
4. 核对本月成交/申赎/分红/划转到账记录与 `transactions.parquet` 一致；
5. 发现差异：
   - 未确认/在途：先写备注，不伪造确认记录；
   - 漏记交易：用 `ledger_append_transactions` 补录（标 `source`）；
   - 数字错误：修正文档并重新生成快照；
6. 核对完成后，在下一次账本更新记录中写明核对日期与结果（如“App 核对一致”）。



## 10. 上线计划（2027-01-01）

- 2027-01-01 前：不启用 `research/portfolio/ledger/`，不写入任何交易/快照；以 `my_portfolio.md` 为唯一事实来源。
- 2027-01-01 启用：
  1. 运行 `golden-duckie ledger-build-baseline --as-of 2026-12-31`：从 `my_portfolio.md` 自动解析 opening 事实、累计已实现盈亏基线与首张快照；
  2. 运行 `golden-duckie ledger-verify-integrity` 与 `golden-duckie ledger-check-document`；
  3. 从 2027 年第一笔真实交易开始记录 `transactions`；
  4. 每次完整版/收盘更新后追加快照、运行 `ledger-verify-integrity` / `ledger-check-document` / `portfolio-check-market-observations`；
  5. 每月完整版由用户人工核对 App/券商（见 §9），并用 `ledger-record-manual-reconciliation` 留痕；
  6. 定期 `ledger-backup-files --out research/portfolio/backups` 备份。
