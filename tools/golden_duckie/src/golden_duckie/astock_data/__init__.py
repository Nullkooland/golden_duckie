"""A-share, index, fund, gold, base-metal, crude-oil and hog market data.

``sources`` holds one adapter per upstream provider. The modules next to it are
the data plane: ``kline`` / ``quote`` / ``market`` / ``oil`` / ``metal`` /
``fund`` / ``market`` / ``treasury`` / ``stock`` order those adapters,
``storage`` persists local series/snapshots, ``models`` holds the dataclasses
every tool returns and ``instruments`` validates explicit EastMoney secids and
provides fuzzy instrument search (no bare-code guessing).
"""
