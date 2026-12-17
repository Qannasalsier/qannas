#!/usr/bin/env python3
"""ميكروليس السعودية (saudi.microless.com): منتجات مختارة عبر JSON-LD بالريال.
robots مفتوح تقريبًا، لا sitemap معلنة. العناوين تحمل أرقام موديلات
دقيقة (ممتازة للمطابقة). الشحن من الإمارات 2-5 أيام ورسوم/جمارك
تُحسب عند الدفع — يُعرض السعر مع تنبيه."""
from .base import collect_selected

STORE = "microless"


def collect(entries, fetcher=None):
    clean = [e for e in entries if "?" not in e["url"]]
    items, report = collect_selected(STORE, clean, fetcher)
    for it in items:
        it["price_note"] = "SAR; delivery/import fees calculated at checkout"
    return items, report
