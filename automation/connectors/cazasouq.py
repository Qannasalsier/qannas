#!/usr/bin/env python3
"""كازا سوق (البحرين): منتجات مختارة عبر JSON-LD.
السعر بالدينار البحريني؛ الشحن والضريبة عند الدفع — يُعرض تقديريًا بشفافية."""
from .base import collect_selected

STORE = "cazasouq"


def collect(entries, fetcher=None):
    items, report = collect_selected(STORE, entries, fetcher)
    for it in items:
        it["price_note"] = "BHD; shipping and Saudi VAT/customs calculated at checkout"
    return items, report
