#!/usr/bin/env python3
"""جرير السعودية: منتجات مختارة فقط عبر JSON-LD، مع طلب إذن/شراكة بالتوازي
(شروط جرير صارمة بخصوص النسخ/الاستغلال دون إذن كتابي)."""
from .base import collect_selected

STORE = "jarir"


def collect(entries, fetcher=None):
    return collect_selected(STORE, entries, fetcher)
