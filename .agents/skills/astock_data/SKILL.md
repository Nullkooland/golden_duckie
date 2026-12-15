---
name: astock-data
version: "5.0.0"
description: Fetch A-share stock, index, OTC-fund NAV, spot gold, base-metal, crude-oil and live-hog price data through the astock_data MCP server
dependencies:
  skills: []
  mcps:
    - astock_data
---

# AStock Data Skill

A 股（沪深京）、指数、场外基金净值、黄金/有色现货、原油期货、生猪日度价格的行情、K 线、资金流、财务与事件数据，外加本地 Parquet 缓存。数据源以东财公开接口为主，按品种回退同花顺 / 腾讯 / 新浪 / 中证指数 / 国证指数 / 中债 / Yahoo Finance / 天天基金 / 集思录 / 搜猪网 / 世铝网（长江现货），**无需 API Key**。

> **先解析标识符**：除 `market_search_instrument` 外，所有工具只接受精确的 `secid` 或枚举值。中文名、别名、拼音、行业词（“铜价”“有色金属”）先用 `market_search_instrument` 换成 `secid`；数据层不再接受裸 6 位码、`sh/sz/bj` 前缀或中文名。工具返回里的顶层标识统一为 `secid`；展示代码使用明确命名的 `symbol_code` / `stock_code` / `board_code`，后续调用一律以 `secid` 为准。
>
> **只取数不算数**：本 skill 返回原始数据；任何指标与算术（MA/MACD/RSI/ATR/区间收益/回撤/价位距离/相对强弱/权重）交给 `astock_analysis` 与 `portfolio_analysis`。

## 调用规范（模型侧，写脚本时最容易踩的）

| 场景 | 规则 |
| --- | --- |
| 标识符 | 全工作区统一写 `secid`。中文名/拼音/板块名先过 `market_search_instrument`。例：`1.000300` 沪深300、`1.000001` 上证、`2.930955` 红利低波100、`0.000001` 平安银行。裸 `000001` / `000300` / `sh000001` 这类输入一律拒绝，避免指数与个股撞码 |
| 场外基金 | 报价必须带 `150.`（`150.000961`），净值历史只用 `market_get_fund_nav` |
| 错误形态 | MCP 失败**不抛异常**，而是返回 `isError: true` + `content[0].text`；成功时看 `ok`。脚本里 `try/catch` 抓不到它，要显式判断 |
| 批量取数 | 同一 host 的请求会熔断（`retry in Ns`）。**先发一个探活请求，失败就整批换源或等 N 秒**，不要同时冒出 5 个东财请求把冷却窗口越推越长 |
| 多品种一次拿 | 用 `market_get_snapshot`，不要循环调 `market_get_quote` |
| 只有日线的品种 | 新浪期货只有日线；长江现货历史只有东财；这两类要周/月线或分钟线时先确认 upstream 能不能给 |
| 盘中口径 | `market_get_quote` 是最新价，`market_get_kline` 最后一根在盘中是**未收盘 bar**；估值/触发判断用收盘价，报告中要写清 `as_of` 与 `source` |
| sync 后核对 | 看 `fetched` 与 `requested`、`first_timestamp` 是否后移、`note` 的内容；不回满就要在东财恢复后补一次全量 |
| 列表分页 | 所有列表工具用对应的 `max_num_*` 参数限行，返回 `has_more`（可能还有更多）与对应的 `num_*_total`（源给出时）；`has_more=true` 时增大上限参数或用 `offset` 翻页，别当完整列表。`market_load_kline` 默认只回最近 200 根，存储分页信息在 `metadata.num_rows_total` / `metadata.offset` 中，`offset` 从最新一根往前跳过 |
| 现货序列 | `157.*` / `118.SHAU` 的 `high=low=close`、量为 0，**不能**算 ATR/ADX/量比 |

工具的参数、取值范围、返回字段都在 MCP schema 里（`inputSchema` / `outputSchema`），本文件只讲**什么时候用哪个工具**，以及 schema 装不下的口径。

## 工具路由

| 想做什么 | 用什么 |
| --- | --- |
| 中文名 / 拼音 / “铜价”这类模糊词 → `secid` | `market_search_instrument`（唯一接受模糊输入的工具） |
| 某只股票、指数、现货、基金的最新价 | `market_get_quote` |
| 一次拿组合周更面板（A股/港股/美股指数、金银铜铝、汇率、美债、红利低波、生猪、布伦特原油） | `market_get_snapshot` |
| 看几根历史的行记录 / 列数组 | `market_get_kline(shape="rows")`（默认）/ `market_get_kline(shape="columns")` |
| 要把历史交给指标、图表或脚本 | `market_sync_kline` 落盘，再 `market_load_kline`（`shape="rows"` 或 `"columns"`，默认最近 200 根）/ `astock_analysis` |
| 已缓存了哪些数据集、覆盖到哪天 | `market_list_local_data` |
| 铜 / 铝 / 锌 / 铅 / 镍 / 锡现货 | `market_get_metal_price` |
| 氧化铝期货主连（替代口径） | `market_get_quote("113.aom")` / `market_get_kline("113.aom")`（新浪期货 AO0，可同步本地后算区间统计） |
| 上海金 / 积存金估值（官方收盘） | `market_get_kline("118.SHAU")` 最新日线，`source=sge` 即官方结算价 |
| 上海原油 / 布伦特 / WTI | `market_get_oil_price`（`history_days>0` 附新浪期货连续日线 `history`：INE 有官方结算价，Brent/WTI 无官方结算价时 `settlement` 以收盘价代替并标 `settlement_is_close`） |
| 商品现货基准价（硫磺/尿素/磷铵/煤炭/生猪/玉米豆粕/铜铝锌/烯烃等） | `market_get_commodity_price`（生意社 100ppi 基准价日度序列，约 92 天，含新增锗；磷矿石/复合肥/氧化铝不在该源；返回 1/5/20 日涨跌幅与窗口高低） |
| 场外基金净值历史 | `market_get_fund_nav`（**不要**用 `market_get_kline`） |
| ETF / QDII 折溢价 | `market_get_etf_premium_discount` |
| 生猪链现货：出栏均价 / 三元仔猪 / 后备二元母猪 / 猪肉零售 / 玉米·豆粕（饲料成本） / 生猪主连 | `market_get_hog_price`（玉米/豆粕在搜猪网不足 60 点时回退生意社基准价并换算元/kg；`lean_futures` 为大商所生猪主连元/吨） |
| 今日主力资金排行 / 板块资金 | `market_get_fund_flow(scope="market" | "sector")`：market 用`market_segment` 枚举（all/sh/sz/cyb/kcb/bj，是市场范围不是指数 secid）、sector 用 `kind`（industry/concept） |
| 个股资金流历史 | `stock_get_fund_flow(secid, days)` |
| 全部财务数据（业绩报表 + F10 全量三表） | `stock_get_financial_report`（一次返回 summary / income / balance / cashflow 四段；利润表含研发、税金及附加、投资收益、公允价值变动、其他收益、减值、营业外收支、少数股东损益、利息费用/收入；资产负债表含流动资产/负债、合同资产/负债、金融资产、CIP、商誉、递延税、使用权资产；现金流量表含资本开支、已付税/利息/股利，年报行含折旧摊销与营运资本变动；东财失败时自动回退新浪，结果 `source="sina"`，缺扣非/公告日/部分折旧摊销字段） |
| 详细资产负债表（算 ROIC / 净债务 / 股本稀释用） | `stock_get_balance_detail`（短长借款、应付债券、一年内到期非流动负债、租赁负债、有息负债合计、净债务、货币资金、归母/少数股东权益、股本、库存股，以及流动资产/负债、合同项目、金融资产、CIP、无形资产、商誉、递延税、使用权资产；银行/保险自动回退到各自报表模板；东财失败时回退新浪 `source="sina"`） |
| 东财主要财务指标（ROIC / 税率 / 股本 / R&D） | `stock_get_financial_indicators`（ROIC、ROICTZ、TAXRATE、PER_EBIT、RDEXPEND、TOTAL_SHARE、ROEJQ、XSMLL、XSJLL、INTSTCOVRATE、FCFF_FORWARD/BACK；银行另有 `net_interest_spread`/`net_interest_margin`/`non_performing_loan_ratio`/`loan_provision_ratio`/`provision_coverage_ratio`/`cet1_ratio`/`tier1_capital_ratio`/`capital_adequacy_ratio`/`overdue_loans`/`non_performing_loan_balance`/`gross_loans`/`total_deposits`；关注类与零售不良接口不提供；东财 ROIC 为自身口径，需与 TTM 计算值交叉核对） |
| 分产品/行业/地区主营构成 | `stock_get_segment_revenue`（东财 `RPT_F10_FN_MAINOP`：报告期、营收、成本、毛利率、收入占比；无产销量） |
| 公告证据检索（搜索→巨潮→PDF） | `stock_search_announcement_evidence(secid, query, start_date/end_date, metric_keyword)`：代码固化流程，先用 `core.web_search` 找精确公告标题/日期，再回填巨潮核验，缓存并解析匹配 PDF，按 `metric_keyword` 返回 `pdf.excerpt`；web 搜索失败/无结果回退巨潮直接检索 |
| 巨潮公告检索 + PDF 解析 | `stock_get_announcements`（标题/分类/日期/详情链接/PDF 链接；`keyword` 做公告列表筛选，`pdf_keyword` 用于 PDF 摘要定位指标/条款；默认 `parse_pdf=true` 对最新 `max_num_pdfs` 条下载并缓存 PDF 到 `data/stock/<secid>/announcements/<季度>/<标题>.pdf`，用 `pdf_oxide` 提取 `pdf.status=ok` 下的 `pdf.num_pages`/`pdf.excerpt`，失败为 `pdf.status=error` 并填 `pdf.error`；不知道准确标题时先用 `web_search_pages` 按公司+日期+关键词搜出精确公告标题，再回填巨潮检索） |
| 公司简介 / 行业分类（东财 EM2016 / 证监会行业 / 上市日期） | `stock_get_profile` |
| 机构一致预期（同花顺 F10：EPS / 净利润分年度均值、区间、机构数） | `stock_get_consensus_forecast`（EPS 单位元/股，净利润换算为人民币元；均值即前瞻财年一致预期；返回 `as_of` 页面截点与 `lookback_months` 回看窗口，如“截至2026-12-25，6个月以内”；无 EPS 表时返回 `coverage_status="no_coverage"`、`count=0`，缺失值为 null） |
| 宽基指数成分股（如沪深300） | `market_get_index_constituents`（`index_code` 为 6 位指数代码，默认 000300；最新记录名单，非时点历史成员） |
| 中国国债收益率曲线（`r` 的无风险锚） | `market_get_treasury_yield`（2/5/10/30Y + 10Y-2Y，均为小数比率，如 0.01515 表示 1.515%；带回日期；东财失败时回退中债官方 `source="china_bond"`，该源无 2Y 期限所以 `y2`/利差为空） |
| 中国 10Y 国债历史序列 | `market_get_treasury_yield_history`（按 `start_date` 限定起点，返回 `source`/区间/观测数/points；东财主源最多 `max_num_pages` 页，失败回退中债官方历史） |

个股历史数据域聚合层在 `astock_data/stock/`（`financials.py` / `events.py` / `research_reports.py`），存储层保留在 `astock_data/storage/stock/`，缺省数据路径 `<data>/stock/<secid>/`（`financials.py` NDJSON 快照 + meta sidecar：单文件存最大 40 期，按 `periods` 用 Polars `scan_ndjson` 截取时间窗口；`events.py` Parquet 事件表、`research_reports.py` 扁平化研报 Parquet）；`list_data(secid)` 聚合同一股票的全部索引条目。报表工具共用默认 TTL 21600 秒缓存（0 关闭读写），时效性校验在聚合层 `astock_data.stock.financials` / `stock/events.py` / `stock/research_reports.py` 内部，MCP server 只调用默认接口 `stock_get_financial_report` / `stock_get_balance_detail` / `stock_get_financial_indicators` / `stock_get_events` / `get_reports`，不关心数据来自 storage 还是 sources。`stock_get_events` 事件聚合层保留历史列表（分红不再在财务快照中重复存一份，质量快筛通过事件聚合接口取分红），从源拉取后按事件键增量回写 storage；storage 只保留 `updated_at` 作为缓存更新时间，不记录最初建立/抓取时间。

另外两类日频历史也已经落 storage：`market_get_fund_nav` 经聚合层 `astock_data.fund` 使用 `storage/fund.py`（`<data>/fund_nav/<secid>.parquet`，缓存完整净值历史）；ETF 折溢价 `market_get_etf_premium_discount` 也在 `astock_data.fund` 聚合；`stock_get_fund_flow` 经 `stock/fund_flow.py` 使用 `storage/stock/fund_flow.py`（`<data>/stock/<secid>/fund_flow.parquet`，并入 `list_data(secid)` 统一索引）。两者默认增量 upsert，聚合层按 TTL 决定回源或复用，并保留区间 `overwrite=True` 管理接口。
| 分红 / 解禁 / 股东户数 | `stock_get_events(kind="dividend" | "restricted_release" | "num_shareholders")`（分红 `DividendRecord.status`/`is_implemented` 区分已实施与已通过未实施；股东户数 datacenter 最新期 >270 天回退东财 F10 股东研究） |
| 个股研报 | `stock_get_research_report`（`days` 限最近 N 天，0=全部） |
| 涨停池 / 板块成分股 | `market_get_limit_up_pool` / `market_get_board_stocks` |
| 上游源健康度 / failover 告警 / 冷却状态 | `market_get_source_health`（各 host 失败数、`cooling_down`、`retry_in_seconds` 与最近 fallback 事件） |

## 数据源与回退

- K 线底层顺序 **SGE（上海金日线）→ 同花顺 → 新浪 → 东财 → 腾讯 → 中证指数 → 国证指数 → 新浪期货 → Yahoo Finance**，但受 supports 过滤：同花顺/新浪/东财/腾讯主要覆盖沪深标的，中证指数/国证指数只提供官方指数不复权日线；个股复权和不复权日线跳过新浪（新浪只有不复权且约 1023 根上限），由同花顺 → 东财 → 腾讯先接管完整历史；报价 **同花顺 → 腾讯 → 东财 → 新浪 → 新浪期货（`nf_`/`hf_`）→ Yahoo**；长江有色现货 **东财 push2 → 世铝网（有色宝长江）**。返回的 `source` 标明实际来源。Yahoo 在大陆被屏蔽，始终只作为末位回退。
- **同花顺主源**（`source="ths"`）：覆盖沪深个股/ETF/指数日周月线与分钟线，带真实成交额，单请求可取长历史；复权口径与腾讯同为等差；指数仅支持不复权。`supports_kline` 排除北交所、`980*` 国证代码等不支持的标的；复权线出现 ≤0 价格会直接报错并自动回退，不静默交付坏数据；K 线缺少的 `name` 会从本地存储/标的目录/同花顺报价补齐，缺少的换手率写 `None`（不再用 `0.0` 冒充）。
- **中证/国证官方指数日线回退**（`source="csi"` / `"cni"`）：中证覆盖上证/中证系列（含 `2.*` 中证指数），国证覆盖 399/980 系列；仅日线不复权，独立于行情镜像站，是 Beta 基准指数数据缺失时的备用源。
- **财务三表独立回退**：东财 F10 主源失败时自动切新浪财报接口（`source="sina"`），提供三表与资产负债表；新浪不发布扣非净利润、公告日、部分季度折旧摊销与营运资本变动，这些字段为 `None`，做严格 NOPAT/ROIC 时须标注口径缺口。
- **中债收益率官方回退**：东财国债曲线失败时自动切中债官网（`source="chinabond"`），提供 5Y/10Y/30Y 与历史 10Y（`source="china_bond"`）；中债曲线无 2Y，故 `y2` 与 10Y-2Y 利差为空。
- 报价链新增 **新浪期货**：`113.aum` / `113.cum` / `113.alm` / `114.lhm` / `142.scm` / `122.XAU` / `102.CL00Y` / `112.B00Y` 在同花顺、腾讯、A 股新浪和 Yahoo 都没有映射，过去东财一挂就整条断掉；现在退到 `hq.sinajs.cn` 的 `nf_*` / `hf_*`（`source="sina"`）。油价链也接入新浪期货后，东财不可用时仍可补上海原油。
- 个股前/后复权的日周月线跳过新浪（新浪只有不复权数据），避免把不复权价格写进复权数据集；个股不复权日线同样跳过新浪，因新浪日线约 1023 根上限会导致早期历史缺失，改由同花顺/东财/腾讯提供全历史；腾讯 `adjust=none` 使用 `appstock/app/kline/kline`（绕开 `fqkline/get` 的 WAF 501），复权仍用 `fqkline/get`；腾讯复权线出现 ≤0 价格也会报错回退。
- 东财在请求过快时**直接断开连接**。服务端已串行化请求、最小间隔 1.5s；板块/行情列表 clist 主源 push2 断连时会自动回退 push2delay。有回退的接口（报价 / K 线 / 面板 / 油价 / 有色现货）**主源只试一次就换源**，不会在主源上耗掉退避时间；无回退的接口（基金净值、集思录）重试 3 次（2s/6s）。看到 `...failed after 3 attempts` 或 `failed after 1 attempt` 都是被限流或主源不可用，**等一分钟再试**，不要连着重试。
- `118.SHAU`（上海金）的**日线**以 **SGE 官方数据优先**（`source="sge"`），SGE 不可用才退同花顺（不支持）→ 新浪 → 东财 → 腾讯（Yahoo 没有上海金，不会接这一段）；SGE 没有分钟线，5/15/30/60min 走同花顺 → 新浪 → 东财。
- 面板 push2 不可用时回退 **腾讯行情 + 东财数据中心（美债 10Y）+ 新浪期货（期货/现货）+ Yahoo Finance**，`missing` 列出仍缺的品种；油价回退 **腾讯 → 新浪期货 → Yahoo**。
- `market_get_metal_price` 在 push2 不可用时抓 **世铝网「X月X日有色宝长江基本金属行情」**（同一批长江均价 + 涨跌）。此时 `source="cnal"`，`as_of` 是文章发布时间（通常 10:20 前后，不是收盘），`note` 会说明；`price` 为日均价、`low/high` 为报价区间、`prev_close = price − change`。**这是当日表，没有历史**，`market_get_kline("157.*")` 仍然只有东财一家。
- Yahoo Finance 只覆盖已有标的里它有的代码：A 股/指数、恒生（`^HSI`）与恒生科技（`HSTECH.HK`）、道指/标普/纳指/费半、美元指数、美债 10Y（`^TNX`）、红利低波100（`930955.SS`）、布伦特/WTI。它没有长江有色现货、沪金/沪铜/沪铝/生猪主连、上海金、场外基金净值；现货黄金也不映射（`XAUUSD=X` 已下架，`GC=F` 是期货，口径不同），人民币中间价不映射（`CNY=X` 是即期汇率，不是中间价）。
- 回退仍不覆盖：**长江现货的历史 K 线**（只有 push2his）、**期货分钟线与周/月线**（新浪期货只有日线）、人民币中间价；财务三表的新浪回退不提供扣非/公告日/完整季度 D&A，中债回退不提供 2Y 期限。
- SGE 与东财的黄金收盘**不同源**：SGE 是交易所官方结算价（与银行挂牌价同源），东财 `118.SHAU` 是最后一笔成交，通常差 `0.1–0.5` 元/克（11-27：784.00 vs 784.26）。所以 `118.SHAU` 日线默认给官方价——**引用估值时看 `source`**：`sge` 可信，`east_money` / `tencent` 是回退口径。触发价另用沪金主连（`113.aum`），两者不要混。
- 腾讯 K 线没有成交额与换手率：`estimated_amount=true` 表示成交额按「成交量 × 均价」估算，引用时标注口径；同花顺/腾讯/新浪等不提供换手率的 K 线源把 `turnover_rate` 写为 `None`（不要当 0 参与均值）。

## 单位与口径（schema 不表达的部分）

- 价格单位：A 股 元；场外基金 元/份；指数 点；沪金/上海金 元/克、XAU 美元/盎司；有色 元/吨；上海原油 元/桶、布伦特/WTI 美元/桶；人民币中间价 元；美债收益率（小数比率）；生猪 元/公斤（仔猪/母猪 元/头）。
- 百分比字段统一为小数比率（ratio）：`0.0062` 表示 0.62%，展示时由 presenter 乘 100 加 `%`；不要再按百分数点理解或乘 100。
- 成交量：`volume_lots`（报价）与 `volume`（K 线）对 A 股是手（1 手 = 100 股）；现货与场外基金恒为 0。
- 金额字段单位是元，同时附 `*_text` 的 亿/万 展示值；引用写 `*_text`，计算用数值字段。
- 财务是**年初至今累计**口径（Q3 = 前三季度），`period` 形如 `2026Q3`；三表金额单位为元，比率字段为小数比率。F10 现金流量表的折旧摊销/营运资本补充项通常只在年报行有值，季度行可能为空。
- 现货 K 线 `high = low = close`、成交量为 0；这类序列的 ATR、ADX、布林带宽、量比没有意义。
- 期货主连（`142.scm`、`113.aum`、`114.lhm`、`113.alm`、`113.cum`）换月处有跳空，长周期收益分析要留意。**换月日「实时报价」与「本地 K 线」可能不是同一合约**：新浪的 `nf_AL0` 已经切到新主力，而它的日线序列还停在上一个合约，两者差的就是月差（12-04 沪铝：`2701` 20,950 / `2702` 20,525，月差 425）。
- 期货的 `prev_close` 是**昨结算**，与本地 K 线的 `close` 天然有几十元差异（12-03 沪铝 2701：结算 21,250 / 收盘 21,175）；**差到几百元（接近月差）才是换月**。做触发判断前先对一下这两个数，别把月差当成趋势。

## 本地 Parquet

```bash
data/kline/adjust=forward/period=daily/1.601899.parquet
```

- 一个数据集一个文件，文件名用 `secid`；文件内不再冗余保存 `code` 列，加载行直接携带 `secid`。
- 按 `timestamp` upsert：重复同步只覆盖重叠 bar，**不会删除更早的历史**。
- 日/周/月线 `timestamp` 是 `Date`，分钟线是 naive `Datetime`（北京时间 UTC+8）；`adjust`/`period` 分目录，前复权与不复权互不覆盖。
- 所有 Parquet 时间列统一为 naive 北京时间（`pl.Date` / `pl.Datetime`，不带 timezone）；非北京时间数据源在 `sources/` 转换为北京时间后再返回，聚合与存储层不再处理时区。枚举/分类列（`ledger.type/status`、评级、分红进度、解禁类型、source/category/bucket 等）使用 `pl.Enum` 或 `pl.Categorical`，自由文本才使用 String。
- 起点统一 2020-01-01：新标的 `market_sync_kline(secid, limit=2000)`，日常增量 60–250 根；增量后 `market_list_local_data.first_timestamp` 不应后移。
- 东财不可达时新浪只回最近约 1023 根，`fetched` 可能小于 `requested`。`note` 会区分：新数据集的首根就是源的最早一根（上市日/基日，不是被截断）、已有更早历史（增量更新、没有丢数据），还是确实需要等东财恢复补全。
- 回退源可能返回**历史残留序列**（例如新浪的 `sh000922` 停在 2019 年）。`market_sync_kline` 会在落盘前检查：`period=daily` 且 `source` 不是东财/SGE 时，若最后一根早于今天 30 天以上，直接报 `stale daily series` 并拒绝写入，不再把陈年数据混进 `adjust=forward/`。
- 前复权因子会重算：分红送转后（或每月一次）用 2000 根全量重拉，否则增量边界会出现因子断层。
- 数据根目录默认 `<工作区>/data`，`GOLDEN_DUCKIE_DATA_DIR` 可覆盖。
- 需要 SQL 时用 DuckDB 直读同一批 parquet，不必迁移。

## 已知限制（跨工具的）

- push2 系列（`market_get_quote` / `market_get_kline` / `market_get_snapshot` / `market_get_metal_price`）共用一个出口，东财限流时会一起失败；`market_get_metal_price` 会退世铝网，报价会退腾讯/新浪，但 **`market_get_kline("157.*")`（长江现货历史）没有第二源**；`market_get_fund_nav` 走 `fund.eastmoney.com`，通常仍可用。
- 报错信息现在会列出**每个源各自的失败原因**（`east_money: ...; tencent: ...`），不是只抛主源的那一条；看到 `is cooling down after recent failures; retry in Ns` 表示该 host 已熔断，等 N 秒或换源，不要在同一 host 上连发。
- `2.*` 中证指数现在优先可走中证指数官方日线回退（`source="csi"`，仅不复权日线）；若官方也不可用，仍建议改用等价的 `1.510880` 等 ETF 做基准（ETF 不含分红，口径差异要注明）。
- `116.*` 港股报价已补腾讯回退（`hk00941`）；K 线仍是东财优先，腾讯只在 `adjust=none` 时可用：请求 `forward/backward` 但腾讯没有 `qfqday/hfqday` 时会报错，不会静默把不复权数据写进复权目录。
- 非 A 股报告头按品种显示：港股个股按请求的 `adjust`；期货/现货（`102/112/113/114/118/122/123/142/157`）标为「不复权（期货/现货无复权）」；跨市场指数（`2/100/124/251`）标为「不复权（指数无复权）」；不再把非 `0./1.` 标的一刀切成「不复权」。
- 板块 secid `90.BKxxxx` 只能给 `market_get_board_stocks`；板块名先 `market_search_instrument` 翻译。
- 场外基金统一用 `150.xxxxxx`；历史只用 `market_get_fund_nav`，不要用 `market_get_kline`。`000961` 同时是深市股票/中证上游指数/场外基金，必须写 `0.000961` / `1.000961` / `150.000961` 区分。
- `stock_get_events(kind="num_shareholders")` 对部分 secid（如 `1.601899`）上游为空，返回 `count: 0` 和 `note`，这不是抓取失败。
- 分红、解禁、股东户数只含已披露记录；财报以最新公告为准。
- 集思录游客只能看前 20 条，设 `JSL_COOKIE` 才能查全量。
- Yahoo 自 2021 年起不向中国大陆提供服务：直连返回 **HTTP 403**（页面会明说），共享 VPN 出口常见 **HTTP 429**。它只是末位回退，主源正常时不会被调用；连续失败后进程内熔断 5 分钟，避免每次回退都重复等一遍。Yahoo 的复权来自 `adjclose`（分红再投资口径），与东财前复权的数值不完全一致，且没有成交额（A 股按「成交量 × 均价」估算，`estimated_amount=true`）。
- 本地缓存不会后台自动更新；要最新数据就重新 `market_sync_kline` 或调用 `market_get_kline` 自动检查新鲜度并更新（按日期 upsert，不会重复）。

## 环境

```bash
.venv/bin/python -m pip install --editable tools/golden_duckie
```

`.venv/bin/python .agents/skills/astock_data/scripts/server.py`（已在 `.pi/mcp.json` 注册）。
`market_get_hog_price` 用 `curl_cffi`（浏览器指纹）访问搜猪网——该站按 TLS 指纹拦截 Python httpx；它不走共享 httpx 客户端，也不需要系统装 `curl`。结果缓存 10 分钟。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `GOLDEN_DUCKIE_DATA_DIR` | `<工作区>/data` | Parquet 根目录 |
| `GOLDEN_DUCKIE_OPERATION_TIMEOUT_SECONDS` | `120` | 单个 workflow/MCP 工具调用的总超时 |
| `GOLDEN_DUCKIE_LOG_LEVEL` | `INFO` | stderr 日志级别 |
| `GOLDEN_DUCKIE_LOG_FORMAT` | `text` | stderr 日志格式：`text` 或单行 `json` |
| `JSL_COOKIE` | 空 | 集思录 Cookie（由 JSL 模块直接读取），查完整 ETF/QDII 列表 |

行情主机、请求超时/间隔/冷却、快照 TTL、PDF/MCP 长度限制等均为数据层模块内常量，不再通过环境变量配置。

实现位置：数据层在 `tools/golden_duckie/src/golden_duckie/astock_data/`。`sources/` 按上游数据源划分（east_money/、tencent/、ths/、sina/、yahoo/、soozhu.py、china_bond.py、csi.py、cni.py、sge.py、cnal.py、jsl.py），只负责取数和字段映射；K 线契约/解析/多源回退在 `kline.py`，K 线 Parquet storage 在 `storage/kline.py`；`fund.py` / `treasury.py` 与 `stock/` 下的 `financials.py` / `events.py` / `fund_flow.py` / `research_reports.py` 通过 `storage/` 选择存储或源、更新存储并返回默认 `get_*` 接口；`storage/kline.py`、`storage/fund.py`、`storage/treasury.py`（Parquet）与 `storage/stock/`（`financials.py` NDJSON 快照 + meta sidecar、`events.py` / `fund_flow.py` / `research_reports.py` Parquet）提供各自的 `list_*` / `load_*` / `store_*` 管理接口，`storage/stock/list_data(secid)` 提供个股统一索引。MCP 面在 `.agents/skills/astock_data/scripts/server.py`；加工具时先在数据层实现并测试，再在 server.py 注册。**storage 管理接口（以及显式 `market_sync_kline` / `market_load_kline` / `market_list_local_data` 管理工具）除非用户明确要求补历史或重写数据，否则 agent 不应主动调用修改 storage；常规取数只用 `get_*` 自动缓存/更新。**

## 典型流程

1. **周更**：`market_get_snapshot()` 取面板 → `market_sync_kline("1.000300")` 更新均线数据 → `portfolio_analysis.market_get_ma_deviation` → `portfolio_get_rebalance_plan`。
2. **个股体检**：`market_search_instrument` → `market_get_quote` + `stock_get_fund_flow` → `stock_get_financial_report` → `stock_get_events`（`kind="dividend"` / `"num_shareholders"` / `"restricted_release"`）+ `stock_get_research_report`。
3. **技术面**：`market_sync_kline` → `astock_analysis.stock_analyze_indicators` / `market_render_kline_chart`。
4. **商品**：`market_get_metal_price` / `market_get_oil_price` / `market_get_hog_price` 看现货；要历史与指标则 `market_get_kline` → `market_sync_kline` → `stock_analyze_indicators`。
5. **板块**：`market_search_instrument("有色金属")` → `BK0478` → `market_get_board_stocks("BK0478")`；情绪看 `market_get_limit_up_pool`。
