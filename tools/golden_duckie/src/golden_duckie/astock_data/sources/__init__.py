"""One package or module per upstream data provider.

Each source only fetches its provider's payload and maps fields onto the shared
types (``KlinePayload`` and ``QuotePayload`` in
:mod:`golden_duckie.astock_data.contracts`). Source selection, retries and
cross-source aggregation live outside this package.

Current providers:

====================  ==================================================
``east_money``         东方财富 quotes, K-lines, fund flows, financials, OTC NAV
``tencent``            腾讯行情 quotes and K-lines
``ths``                同花顺 K-line, quotes, F10 forecasts and dividends
``csi``                中证指数官方 index daily bars and rolling PE
``cni``                国证指数官方 index daily bars
``china_bond``         中债国债收益率曲线
``sina``               新浪 quotes, intraday K-lines and futures daily bars
``yahoo``              Yahoo Finance chart API
``sge``                上海黄金交易所 daily history
``cnal``               世铝网（有色宝长江）daily 长江现货 table
``jsl``                集思录 ETF premium/discount
``soozhu``             搜猪网 live-hog prices
``cninfo``             巨潮资讯 announcement search
``shengyishe``         生意社 commodity benchmark price series
====================  ==================================================
"""
