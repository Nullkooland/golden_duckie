"""Local storage management modules grouped by stored data format.

Each submodule exposes ``list_*`` (index metadata), ``load_*`` (range data,
default full range) and ``store_*`` (incremental upsert by default; overwrite
range supported explicitly). Stock-specific storage lives in
``astock_data.storage.stock`` under this storage package. Agents should
not modify local storage unless the user explicitly asks to rewrite stored
history; normal aggregation calls update storage automatically inside the data
layer.
"""
