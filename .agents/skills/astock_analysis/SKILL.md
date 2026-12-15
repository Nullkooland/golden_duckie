---
name: astock-analysis
version: "3.3.0"
description: "Single-stock A-share analysis: technical indicators/charts over local K-line data, plus valuation (terminal value / implied expectations / verification checks / scenarios / cyclical normalized earnings), arithmetic evaluation, NOPAT/ROIC/WACC and sensitivity, A-share/HK equity beta and rolling history, A/H snapshot, market-implied ERP, 7-metric quality screen, earnings-season report review and forecast consensus cross-validation"
dependencies:
  skills: ["polars-talib"]
  mcps:
    - astock_data
    - astock_analysis
---

# Single-Stock Analysis

读 `astock_data` 落盘的本地 Parquet，算指标、信号与区间统计，画可交互的 K 线 / VOL / MACD 图（共用时间轴，缩放平移联动，纵轴各自独立）；并提供单股基本面与资本回报分析工具（终值/隐含预期、NOPAT/ROIC/WACC 与敏感性、A 股 Beta 与滚动稳定性、A/H 快照、市场隐含 ERP、去劣质量快筛、财报季审阅、研报一致预期交叉验证）。技术面工具只读本地 Parquet；基本面/质量/审阅/资本回报工具按需通过数据层只读拉取财务、分红、行情与一致预期数据。图页从 unpkg 加载图表引擎，打开时需要联网。

## 强制规则（MUST）

- **不手算**任何基于原始数据的指标或算术：MA/EMA、MACD、RSI、ATR、BOLL、ADX/±DI、KDJ、MFI、WILLR、ROC、OBV、SuperTrend、量比、区间高低点、回撤、区间收益、价位距离、相对强弱。
- 换周期、换复权、换回看窗口同样走工具，不用对话里的收盘价口算替代。
- `astock_data` 只提供原始数据，**不得作为指标来源**。
- 工具报错（未同步、根数不足、区间为空）时先 `market_sync_kline` 或用 `market_list_local_data` 检查数据再重试，**不允许退化到手算**。
- 结论必须引用工具返回的数值；工具确实缺某项计算时，先在 `tools/golden_duckie/` 实现算法、再在 `scripts/server.py` 注册工具，然后调用。

## 工具路由

| 需求 | 工具 |
| --- | --- |
| 一次拿到指标快照 + 规则信号 + 中文报告 | `stock_analyze_indicators` |
| 任意区间的收益、高低点及日期、振幅、最大回撤/反弹、均量均额、涨跌根数 | `stock_get_window_stats` |
| 现价（或指定价）到一组价位/均线/前高的距离，含 ATR 倍数与最近上下方 | `stock_get_level_distance` |
| 2–8 个标的的相对强弱、超额收益、强弱差 | `market_compare_performance` |
| K 线图（K 线 + BOLL-M 上中下轨 + VOL + MACD 三面板联动） | `market_render_kline_chart` |
| 终值 PE（Gordon 永续模型，带 r−g、g/ROIC、永续增速护栏） | `stock_compute_terminal_value` |
| 隐含预期反推（现价对应永续增速 / 退出 PE / EPS CAGR） | `stock_compute_implied_expectations` |
| 单股市值验算（价格 × 股本 vs 报告市值） | `stock_verify_market_cap` |
| 单股估值指标（PE/PB/ROE/P-FCF/股息率） | `stock_verify_valuation_ratios` |
| 多源交叉验证（中位数、偏差分级、容差） | `stock_cross_validate_field` |
| 三情景估值（乐观/中性/悲观，EPS×(1+g)^years×退出 PE） | `stock_compute_scenario_valuation` |
| 周期股正常化盈利、正常化 PE/股息率与利润情景敏感性 | `stock_compute_normalized_earnings` |
| 精确算式（仅数字与 + - * /） | `eval_arithmetic_expr` |
| 去劣质量快筛（7 条淘汰指标 + 3 条豁免，A 股年报口径，TTL 快照缓存） | `stock_screen_quality` / `stock_screen_quality_batch` |
| NOPAT / ROIC / WACC（TTM 核心 EBIT、平均投入资本、CAPM WACC） | `stock_compute_roic_wacc` |
| ROIC / WACC 敏感性矩阵（Beta / ERP / Rf / 债务成本情景，压力测试） | `stock_compute_capital_return_sensitivity` |
| A股 Beta（自动频率/窗口、HAC 标准误、Huber 检验、收缩） | `stock_estimate_equity_beta` |
| Beta 滚动历史与稳定性（日/周/月窗口、符号翻转、R²/SE/t、日周差） | `stock_get_beta_history` |
| A/H 双重上市分析（汇率调整溢价 + 股本/市值拆分） | `stock_get_ah_share_snapshot` |
| 市场隐含 ERP 参考（沪深300盈利收益率 − 10Y国债） | `market_compute_implied_erp` |
| 东财研报一致预期聚合（同窗口过滤、按机构取最新、分财年统计） | `stock_aggregate_research_forecasts` |
| 同花顺 F10 一致预期 vs 东财研报聚合 vs 本地实际财务同口径交叉验证 | `stock_compare_consensus_forecasts` |
| 财报审阅（数据勾稽 + 纪律检查 + 异动提示 + 趋势，支持指定期/批量） | `stock_review_financial_report` / `stock_review_financial_reports_batch` |

参数、约束与返回字段见 MCP schema。

## 口径与限制

- `stock_get_window_stats` 的收益是「首根收盘 → 末根收盘」；最大回撤/反弹也是收盘口径，不是盘中极值。
- 指标为 TA-Lib 口径。门槛：`stock_analyze_indicators` ≥60 根；`stock_get_window_stats` / `market_compare_performance` 区间内 ≥2 根；`stock_get_level_distance` 的 ATR14 需 ≥15 根（不足时 `atr14: null`）。
- 图表的 MACD 在完整历史上算完再截窗口（无预热空值）；MA 只对当前窗口计算，窗口起始处有预热空值。
- 跨 `adjust` 比较没有意义；分钟线上游历史有限，长周期分析用日线。
- `stock_get_window_stats` 的 `bars` 与 `start`/`end` 二选一（同时给会报错）。
- 布林带宽：`snapshot.bb_width` = 当日带宽，`bb_width_rank` = 当前带宽在过去 `long_window` 根里的分位（小数比率，≤`0.2` 视为压缩/Squeeze、≥`0.8` 视为张开，信号会自己标注），`bb_width_avg` 为同期均值；三者一起看就能判断“收窄”是真压缩还是仅日均波动小。
- 现货序列（`122.XAU`、`157.*` 长江现货）成交量 0、`high = low = close`：MA/MACD/RSI 可参考，ATR/ADX/布林带宽/量比不可靠，图会自动隐藏 VOL 面板。
- 场外基金不在本 skill 体系内（东财只给最新一根净值），历史用 `astock_data.market_get_fund_nav`。
- 盘中要最新价：用 `astock_data.market_get_quote` 取现价传 `stock_get_level_distance.price`；否则用本地最后一根收盘。
- 百分比字段统一为小数比率（如 `0.1234` 表示 12.34%），展示由 presenter 格式化为 `%`；金额单位为元，成交量单位为手。
- 报告头按请求的 `adjust` 显示；期货/现货（`102/112/113/114/118/122/123/142/157`）标为「不复权（期货/现货无复权）」，港股个股按实际请求的前/后/不复权显示；跨市场指数（`2/100/124/251`）标为「不复权（指数无复权）」。

## 调用规范（模型侧）

1. **先 `market_sync_kline` 再分析**，且**周期是分开存的**：日线有数据不等于周线有数据。第一次跑 `--period weekly` 之前也要 `market_sync_kline(period="weekly")`，否则只会得到 `no local data for ... (weekly, forward)`。
2. **所有标的写 secid**。`market_compare_performance(["1.000300", ...])`；`0.000001` 是平安银行，`1.000001` 才是上证。裸 6 位码、`sh/sz/bj` 前缀和中文别名都不再接受，先用 `astock_data.market_search_instrument` 换 secid。
3. **MCP 错误是返回值，不是异常**。工具失败时返回 `isError: true` + `content[0].text`，脚本里 `try/catch` 拿不到；先看 `ok`，再读 `markdown`。
4. **一次 `stock_analyze_indicators` 拿全快照**（MA/MACD/RSI/ATR/BOLL/ADX/KDJ/MFI/WILLR/SuperTrend/量比/250 日分位），不要为了省一次调用去手算。
5. **期货/现货先核对合约**：`market_get_quote("113.alm")` 与本地 `113.alm` K 线在换月日可能不是同一个合约（12-04 沪铝：`2701` 20,950 / `2702` 20,525）。期货的 `prev_close` 是昨结算，与 K 线 `close` 差几十元正常；**差到几百元才是换月**，别把月差当成趋势信号。
6. **报告中写明 provenance**：指标对应哪一天、用哪个周期的哪段窗口、`source` 是什么（`sge` / `tencent` / `sina` / `east_money`）。用 `bars=20` 和 `start/end` 算出的区间不是同一个东西，写清楚。
7. **个股/期货回撤与止损用收盘价**；盘中价只能通过 `stock_get_level_distance(price=...)` 做“距离”参考。

## 一致预期交叉验证口径

- `stock_aggregate_research_forecasts(secid, as_of=null, lookback_months=6)`：只保留东财研报发布日期落在 `[as_of - lookback_months, as_of]` 内的报告；同一机构同一财年只保留最新一篇（按发布时间）；输出机构数、EPS 均值/中位数/最小/最大与最新报告日。`as_of` 为空时使用北京当日。
- `stock_compare_consensus_forecasts(secid, lookback_months=null)`：先读取同花顺 F10 页面自身解析出的 `as_of`（“截至YYYY-MM-DD，N个月以内”）与 `lookback_months`（缺省 6），再用同一截点/窗口聚合东财研报，确保两边同口径；本地财务摘要按公告日不晚于截点做时点过滤（取最新报告与最新年报）。
- 输出同花顺 vs 东财逐财年 EPS 均值/中位数/区间/机构数、相对差、按现价算的前瞻 PE，并附警告（东财样本少于 3 家、均值偏离 >10%、东财报告被 limit 截断、价格日期与截点不一致、本地财务不存在截点前数据等）。
- 该工具只做预测口径与时点对齐的交叉验证，不构成买卖建议；价格 as_of 与一致预期截点不一致时结果会明确告警。

## NOPAT / ROIC / WACC 口径

`stock_compute_roic_wacc(secid, periods=20, beta=null, equity_risk_premium=null, risk_free=null, cost_of_debt=null, beta_weighting="equal", ewma_half_life=63, beta_shrinkage="auto", industry_prior_beta=null, prior_variance=0.25, beta_profile="standard")` 取 `stock_get_financial_report` 的 F10 全量三表、`stock_get_balance_detail`、行情与国债收益率（并可读取本地 K 线估计 beta）：

- **EBIT**：报告口径 = `营业利润 + 财务费用`；核心口径再从 TTM 中剔除投资收益、公允价值变动、其他收益、资产处置收益（字段缺失时退回报告口径并在 warnings 标注）。
- **NOPAT** = `EBIT_TTM × (1 − 实际税率)`；实际税率 = `所得税 / 利润总额`（TTM），异常（<0、>30%）回退法定 25%。
- **投入资本** = `总权益 + 有息负债 − 货币资金`，ROIC TTM 用期初期末平均投入资本；另给最新年报 ROIC 与近 5 年正常化 ROIC（至少 3 个年报）。
- **WACC** = `E/(D+E) × Re + D/(D+E) × Rd × (1−t)`；`Re = Rf + β × ERP`；默认 Rf 取中国 10Y 国债（东财失败时自动回退中债官方，`source="china_bond"`；该源无 2Y 期限），ERP 缺省使用内置常量 0.051（即 5.1%，附带内置 `as_of=2026-12-31` 写入 warning；不再通过配置覆盖）；`equity_risk_premium` / `risk_free` / `cost_of_debt` 入参均为小数比率，beta 缺省调用 `stock_estimate_equity_beta`（AUTO 频率/窗口，默认大中盘日频 252 日对 `1.000300`，默认 Blume adjusted beta；可传 `beta_weighting="ewma"`、`ewma_half_life` 与 `industry_prior_beta`；也可显式传入），债务成本默认最新年报 `利息费用 / 平均有息负债`，缺失时退回 `Rf + 1.5%` 并告警。A+H 公司按 `RPT_F10_EH_EQUITY` 的 `TOTAL_A_SHARES` 作为 A 股股本、`H_FREE_SHARE` 作为 H 股股本，并按 A 股价与 H 股价 × HKD/CNY 汇率合成股权市值；HKD/CNY 主源为东财 `120.HKDCNYC` 日线，失败时回退新浪 `fx_shkdcny`，再失败则回退 Yahoo `HKDCNY=X` 现汇（warning 标注 source）；全部失败时回退行情 `total_market_cap` 并告警。
- **金融企业**（`CompanyType.FINANCIAL`）标准 ROIC/WACC 不适用，返回 `not_applicable`；周期股可参考 `roic_normalized`。
- **数据口径提示**：东财 `stock_get_financial_indicators` 的 `ROIC` 是东财自身口径（实测中国移动 2026Q3 约 7.48%、2025 年报约 9.20%），与 TTM 计算值可能有差异，仅作交叉核对。
- **A/H 工具**：`stock_get_ah_share_snapshot(secid)` 从股票文档 frontmatter 解析 `hk_secid`（`116.xxxxx`）与 `A+H` tag，并发取 A 股/H 股报价、HKD/CNY 汇率与 A/H 股本结构；输出 `raw_price_ratio`、`h_price_cny`、按汇率调整的 `a_h_premium`（A 相对 H 溢价，小数比率）、A/H 股本与各自/合计人民币市值；H 股报价可能缺 PE/PB。所有字段仅作参考，不进入组合估值与触发判断。
- **H 股 Beta**：`stock_estimate_equity_beta` 对 `116.*` 港股的默认基准为 `100.HSI`（恒指）；A 股默认 `1.000300`。对比 A/H beta 时应分别用各自市场基准，不得混用。

## 市场隐含 ERP 参考口径

`market_compute_implied_erp(index_code="000300", start_date=null, end_date=null)`：

- **公式**：`盈利收益率 = 1 / PE_TTM`；`隐含 ERP = 盈利收益率 − 中国 10Y 国债收益率`；各字段均为小数比率。
- 数据：中证指数官方日线 `peg` 字段作为滚动 PE_TTM；中国 10Y 取 `market_get_treasury_yield_history`（东财主源/中债回退）。
- 配置基线：`Settings.china_erp`（默认 0.051，即 5.1%，带 `AS_OF`/`SOURCE`）仍是 WACC 折现率输入；`market_compute_implied_erp` 只返回市场隐含代理与相对基线的差 `spread_vs_configured`，不自动替换配置值。
- `start_date` 非空时返回按日历史序列（`history`），否则只返回最新观测。\n\n## A股 Beta 估计口径

`stock_estimate_equity_beta(secid, benchmark_secid=1.000300|100.HSI, frequency=null, window=null, weighting="equal", ewma_half_life=63, shrinkage_method="auto", industry_prior_beta=null, prior_variance=0.25, profile="standard")` 读取本地日线（需先 `market_sync_kline`；未传基准时 A 股默认 `1.000300`，港股 `116.*` 默认 `100.HSI`）：

- **频率/窗口**：`frequency` 复用 K 线 `Period`（显式传 `daily`/`weekly`/`monthly`）；省略或传 null 时自动选择：默认大中盘日频 252 日；若日线不足 253 根、近 252 日零收益占比 ≥5% 或近 60 日中位成交额 <1 亿，则改用周频 52 周；周频不足再退月频 36 期。日频 120 日作为时变监控窗口可显式传入。
- **计算**：重采样、收益、回归、HAC、Huber、收缩等数值逻辑均用 Polars 表达式完成；Beta 点估计用 `polars_talib.beta`（TA-Lib BETA）对**对齐后的价格序列**计算，参数顺序必须是 `基准价格在前、个股价格在后`，内部自动算简单收益；不要传收益率，不要反序。
- **稳健推断**：对最后窗口收益计算 Newey-West HAC 标准误与 t 统计量；Huber 稳健 Beta 作为敏感性检验，不替代主 OLS Beta。
- **EWMA 加权**：`weighting="ewma"` 按 `exp(-ln2 × age / ewma_half_life)` 对窗口内观测加权（归一化和为 1），加权 OLS 斜率作为 raw beta、加权 HAC 与加权 R²，Huber 权重叠加在 EWMA 基础权重上；默认半衰期 63 根，`ewma_half_life` 必须为正。长期投资口径可直接用 `profile="long_term"` 一键预设：强制日频 252 窗口 + EWMA（默认半衰期 63）+ 行业先验贝叶斯收缩（未传 `industry_prior_beta` 时按既有规则回退 Blume 并告警）；用于风险预算/长期对冲比率/年度监控，不用于截面收益预测。
- **收缩**：默认 Blume（0.67×raw + 0.33×1）；若传入 `industry_prior_beta` 则用行业先验贝叶斯压缩，权重由 `1/(1 + se²/prior_variance)` 计算，缺失行业先验时回退 Blume 并告警。行业先验可用 `astock_data.market_get_board_stocks` 取行业板块 peers，再由 peers 的历史收益计算中位/均值 Blume-adjusted beta 作为参考；小样本 peers 仅作对照，不能当全行业先验。
- **诊断**：输出零收益占比、涨跌停/极端收益占比（|收益|≥9.5%）、缺失交易日占比、R²、观测区间；零收益/极端值占比 ≥5% 时告警。`stock_compute_roic_wacc` 默认调用该估计器并取 `adjusted_beta`。
- **滚动历史**：`stock_get_beta_history(secid, benchmark_secid=null, daily_windows=null, weekly_window=52, monthly_window=null, tail_points=250)` 从本地日线重采样并计算滚动 Beta（日频默认 120/252、周频 52、可选月频）。每个序列输出最新/最小/最大/均值/标准差、正负点数、符号翻转次数、滚动 R² 区间、最新 HAC SE/t 统计量与尾段点数（结构化序列默认保留最近 250 点，`tail_points` 可调）；另给日频最长窗口与周频最新 Beta 的差值。只作风险监控与稳定性检查，不构成交易触发。
- **敏感性矩阵**：`stock_compute_capital_return_sensitivity` 复用 `stock_compute_roic_wacc` 的输入（财务快照缓存、行情、A+H 股本/汇率、Rf、beta），逐项变化 Beta（±0.1/±0.2，负值归 0）、ERP（默认 5.1/5.5/6.0%）、Rf（±25/50bp）、债务成本（±50/100bp，仅有息负债>0 时），每行给出股权成本、WACC 及相对 TTM/最新年报/5 年正常化 ROIC 的利差。金融企业返回 `not_applicable`；仅为估值压力测试/背景校验，不构成触发价或仓位依据。

## 去劣质量快筛口径

`stock_screen_quality(secid, thin_margin_model=false)` 取 `astock_data` 的 40 期财务摘要（10 个年报）+ 24 期详细资产负债表（5 年股本，含银行/保险回退）+ 分红事件（缓存/回退由 `astock_data.stock` 数据层内部处理，默认 TTL 6 小时），按 `quality-screen` 口径跑 7 条硬指标。`stock_screen_quality_batch(secids, thin_margin_model=false, max_concurrency=4)` 批量执行并按股票隔离失败，返回逐只 item 与汇总 markdown。**公司类型 = 股票文档 `research/stocks/**/<公司>.md` 的 frontmatter `tags` + 目录映射到 `CompanyType`（周期/科技/金融/消费/公用事业/新能源/通信，目前覆盖股票池标的）**：`tags` 含 `银行`/`保险`/`证券` 判为 `金融`，含 `周期` 判为 `周期`，其余按标签与目录归类（`半导体/科技`→科技、`家电/食品`→消费、`水电`→公用事业、`新能源`→新能源、`通信`→通信）。周期类型自动用 5 年中周期 ROE 口径；金融类型自动把毛利/利息覆盖等标不适用。`stock_review_financial_report` / 批量审阅同样按该类型套用报表特殊策略。

| # | 指标 | 排除条件 | 口径 |
| --- | --- | --- | --- |
| 1 | 10 年平均 ROE（周期股：5 年中周期平均） | < 8% | 非周期：近 10 个年报加权平均 ROE 均值（至少 3 期）；周期股（tags 含“周期”）：近 5 年平均 ROE（中周期口径） |
| 2 | 5 年累计自由现金流 | < 0 | 最近 5 个 FY：经营现金流 − 资本开支（至少 3 期） |
| 3 | 利息覆盖（EBIT/利息） | < 2 倍 | 最近 FY：EBIT≈利润总额+财务费用，除财务费用（代理利息）；银行/保险/证券为不适用 |
| 4 | 长期毛利率 | < 15% | 近 5 个 FY 均值；银行/保险/证券无毛利率口径为不适用 |
| 5 | 经营现金流 / 净利润 | < 0.7 | 近 5 个 FY 合计 OCF ÷ 合计净利 |
| 6 | 长期净利率 | < 5% | 近 5 个 FY 净利/营收均值 |
| 7 | 5 年经济股本膨胀 | > 20% | 最新 FY vs 5 年前 FY 股本，**先用分红事件（`stock_get_events(kind="dividend")` 的 `bonus_per_10` 送股、`transfer_per_10` 转增）累计复权因子剔除送转/转增**；同时用 `归母权益/BPS` 交叉校验，两口径不一致判数据不足需人工复核。如比亚迪 2025 年「10 送 8 转 12」、牧原 2021 年「10 转 4」、中远海控 2021 年「10 转 3」不计入稀释；江苏银行 2023 年可转债转股 35.8 亿股是真实稀释 |

三条豁免：**A 战略投入期**（上市不足 10 年 + 毛利率 >30% + 近 2 年经营现金流 >0，豁免 #1）；**B 主动低利润率**（毛利率 >30% + 近 2 年净利率均值 ≥5% 或连续 3 年上升，豁免 #6）；**C 高周转薄利**（近 5 年均 ROE >12% + OCF/NI >1.0 + 模型定性确认为会员制/平台/薄利多销，豁免 #4 和 #6；`thin_margin_model=true` 必须由人工确认后传入）。原 `ROE>20%` 改为近 5 年均 >12%，以适配薄利高周转的制造/零售类型（如比亚迪近 5 年均 ROE 16.2%）。

口径边界：数据不足或口径不一致的指标记为 `insufficient`（不当作通过、也不当作排除），结论会标“有数据缺口待复核”；**权益法/投资收益主导型（最新年报净利 > 营收，如川投能源）的 FCF 与 OCF/NI 失败也降为 `insufficient` 人工复核**，不直接排除；本工具只做去劣快筛，**不替用户判断是否买入**，也不改 `my_portfolio.md` 阈值。

## 财报审阅口径（财报季）

`stock_review_financial_report(secid, periods=8, period=null)` 取 `stock_get_financial_report` 最新报告期（YTD 累计，与业绩报表同口径）；`period` 用 `FiscalQuarter(year, quarter)` 结构指定审阅某一期（如 `FiscalQuarter(year=2025, quarter=4)` 审 2025 年报；`periods` 仍是拉取期数）；`stock_review_financial_reports_batch(secids=[...], periods=8, period=null, max_concurrency=4)` 有界并发批量执行，并按股票隔离失败，返回 `total` / `succeeded` / `failed` / `items` 与汇总 markdown（与 quality batch 一致）。输出四块：

- **数据勾稽**：业绩报表 vs 利润表的营收 / 归母净利是否一致（相对偏差 >0.1% 判 fail）；毛利率用 `(营收 − 营业成本) / 营收` 重算 vs 业绩报表 `gross_margin`（差 >0.5% 判 fail）；同比字段 vs 用上年同期自算（差 >1pp 判 fail）；资产负债表恒等式（差 >0.5% 判 fail）；资产负债率重算 vs 字段（差 >0.5pp 判 fail）；每股经营现金流×股本 vs 现金流表（≤5% 通过，5–10% 提示，>10% fail）。任一 fail 时**先回源核实**，核实前不在卡片引用该数字。
- **纪律检查**：经营现金流/归母净利（≥0.7 通过，0.4–0.7 提示，<0.4 未通过；银行/保险/证券不适用）；非经常性损益占比（≤20% 通过，20%–40% 提示，>40% 重点提示）；收现比 `销售收现/营收`（≥0.9 通过，<0.9 提示）；应收/存货增速 vs 营收增速（快 10pp 以上提示）；毛利率同比变化（±5pp 以上提示）；资产负债率 >70% 或流动比率 <100% 提示。
- **异动提示**：净利增长但经营现金流下滑、归母与扣非同比背离 ≥20pp、营收下滑但净利大增、资本开支同比 ≥50%（info，不计警告）。

附加输出：**近 5 期趋势表**（营收同比/归母同比/毛利率/ROE/OCF÷净利）与**追踪记录草稿**（仅供追加，不自动改文档）。规则：本工具只输出“可复算 + 提示”，不自动改论文卡结论；季度 YTD 有季节性，单季波动先确认同期可比；银行/保险/证券无毛利率/收现比口径一律标不适用；权益法/投资收益主导型（最新年报净利 > 营收，如川投能源）的 OCF/净利与收现比也标不适用、人工复核；净利 ≤ 0 时 OCF/净利、扣非占比标不适用。

## 终值 / 隐含预期默认假设（CNY，2026-12 定，半年复核）

依据：CN 10Y 国债 1.515%（2026-12-21，`market_get_treasury_yield`）；Damodaran 2026-01 China ERP 5.14%（mature ERP + CRP 0.91%）；PwC/ESMA 要求永续增速不高于长期通胀/名义 GDP 预期；Grabowski–Cornell：成熟公司有机增长 ≈ 通胀 + 约 1% 实际增长；IBES 长期预测均值 14.7% vs 实际 9.1%（约 1.5–2 倍乐观偏差，Woolridge 20 年样本 15.1% vs 9.4%）。

| 参数 | 默认 | 允许区间 | 规则 |
| --- | --- | --- | --- |
| 折现率 `r` | **8%** | 6.5%–9.5% | = CN10Y + China ERP 5.1% + 个股风险 1–2pp；离散风险不塞进 r（单列情景）；引用时带日期 |
| 永续增速 `g` | **1.5%** | 0–2% | 硬上限 2%（高于 2% 的增长放显式期，不放终值） |
| 显式期 `N` | **5 年** | 3–5 年 | 足够收敛到稳态，不过度拉长 |
| 显式增速 `explicit_growth` | 一致预期 × 0.6 | cap 15% | `stock_get_research_report` 2026E→2028E EPS 两年 CAGR 中位数（样本 ≥5 家）× 0.6；不足 5 家用 5 年历史 EPS CAGR × 0.6 |
| 公平退出 PE `exit_pe` | 合理区间中枢对应 PE；无则当前 PE | 不高于近 3 年上沿 | **不假设估值扩张** |
| EPS 口径 | 最近完整年报 EPS | — | 注明“2025 年报 EPS”，不混用 TTM |

**安全边际判定**（用 `stock_compute_implied_expectations`，不需要 ROIC）：`隐含退出 PE = 现价 / (EPS × (1+g)^N)`；折价 = 1 − 隐含退出 PE / 公平退出 PE：

- **≥ 20%** → 有安全边际（可进入触发价/闸门流程）
- **10%–20%** → 合理，等触发价
- **< 10%** → 偏贵 / 已充分定价

可选交叉核对：传 `exit_pe` 反推隐含 EPS 年化增速，若 ≤ 0.8 × 保守 `explicit_growth` 则支持低估。周期/亏损标的走经营变量口径（见 `astock_thesis` 纪律 14），不看此表。所有参数写进卡片标【估计】。

**折现率 `r` 与 WACC 是两套口径**：`stock_compute_terminal_value` / `stock_compute_implied_expectations` 的 `discount_rate` 是调用方显式传入的估值假设（按上表默认 8%，允许 6.5%–9.5%），不会自动读取 WACC。`stock_compute_roic_wacc` 的 WACC 是基于当前 Beta、无风险利率和 ERP 的时点 CAPM 快照，用于 ROIC−WACC 利差与敏感性分析；不要把它的 `wacc` 直接当作终值折现率，尤其在 Beta 的 R² 很低、Beta 接近 0 或为负时，否则会让 `r−g` 过窄、终值 PE 失真。

## 正常化盈利口径（周期股）

`stock_compute_normalized_earnings(secid, lookback_years=5, payout_ratio=null, profit_scenarios=null)` 取 `stock_get_financial_report` 的年报三表、分红事件与当前行情，回答“周期股当期低 PE / 高股息是不是周期高点盈利造成的”：

- **正常化盈利**：最近 `lookback_years` 个年报（默认 5，至少 3 个完整年报；不足 3 期返回 `status=insufficient`）归母净利润的算术平均，并给出中位数、最小/最大。窗口内产能扩张、成本结构变化仍需人工调整，历史均值只是起点，不是预测。
- **PE 三口径**：`latest_annual_pe`（总市值 ÷ 最新年报归母净利）、`ttm_pe`（总市值 ÷ TTM 归母净利，TTM = 最新累计 + 上年年报 − 上年同期累计）、`normalized_pe`（总市值 ÷ 正常化盈利），另给中位数 PE。**低 PE 陷阱**：`normalized_pe ≥ 1.5 × ttm_pe` 时 `low_pe_trap=true` 并在 warnings 说明“低 PE 来自周期高点盈利”；TTM 利润仅为正常化 0.6 倍以下时提示周期低位。
- **分红与股息率三口径**：分红事件按 `report_date` 归属到财年并汇总同财年中期/季度/年度分红，用于历史分红率（窗口合计 `Σ每股分红 ÷ ΣEPS`，缺年度时按可用年度提示）；近 12 个月股息率按除权/登记日落在 `[as_of−365天, as_of]` 的已实施分红汇总，不按财年归属；`payout_ratio` 缺省沿用历史合计分红率（可显式传 0.5 等假设），据此算 `normalized_dividend_per_share` / `normalized_dividend_yield`。**高股息率陷阱**：当前股息率 ≥ 1.5 × 正常化股息率时 `high_dividend_yield_trap=true`。
- **现金与资本开支**：逐年给出经营现金流、现金流量表资本开支、`OCF − capex`、自由现金流和 `OCF/归母净利`；窗口累计 FCF、正常化 FCF 与 FCF 收益率。**资本开支含扩张性投入，报表无法拆分维持性/扩张性资本开支，FCF 为保守简化口径**（维护性 capex 另行核实）。累计 FCF 为负或 OCF/净利 < 0.7 会告警。
- **情景敏感性表**：默认包含最新年报、TTM、历史最低、历史中位、正常化均值、历史最高，可用 `profit_scenarios` 传入自定义年度归母净利润（单位：元，如 `[1000000000, 2000000000, ...]`）；每行给出假定利润对应的 EPS、PE、每股分红（按采用分红率）和股息率。
- **素质与口径**：`industry` 来自股票文档 frontmatter tags，tags 含 `周期` 判为周期股；非周期/未知类型会在 warnings 提示。`shares` 由 `market_cap / price` 推导并与资产负债表股本交叉校验（偏差 >5% 告警）。结果仅用于研究分析，不修改组合文档。

## 前置条件

1. 数据：先 `astock_data.market_sync_kline`（或 `market_list_local_data` 确认已有缓存）。
2. 环境：数据层在 `tools/golden_duckie/`（editable 安装，含 `polars`、`polars_talib`、`wrchart`）；MCP 层在 `scripts/server.py`：

```bash
.venv/bin/python -m pip install --editable tools/golden_duckie
.venv/bin/python -m pip install -r .agents/requirements-servers.txt
.venv/bin/python .agents/skills/astock_analysis/scripts/server.py
```

1. 数据根目录默认 `<工作区>/data`（`GOLDEN_DUCKIE_DATA_DIR` 可覆盖）；

## CLI

离线报告与成图走统一入口（不经过 MCP）：

```bash
.venv/bin/python -m golden_duckie analyze 1.601899
.venv/bin/python -m golden_duckie analyze 1.601899 --period weekly --json
.venv/bin/python -m golden_duckie analyze 1.601899 --tail 500 --out 有色/紫金矿业-tech.md
.venv/bin/python -m golden_duckie chart 1.601899 --tail 250 --light
.venv/bin/python -m golden_duckie chart 1.601899 --no-volume --out research/stocks/有色/紫金矿业-daily.html
.venv/bin/python -m golden_duckie window 1.601899 --start 2026-09-29 --end 2026-11-03
.venv/bin/python -m golden_duckie window 1.601899 --bars 20 --json
.venv/bin/python -m golden_duckie level 1.601168 --levels 29.56,30.22,32.13
.venv/bin/python -m golden_duckie compare 1.601899 1.601168 --bars 20
```

`golden-duckie` 与 `.agents/skills/astock_analysis/scripts/server.py` 是同一实现的另外两个入口。
