#!/usr/bin/env python3
"""متجر فيه FEEH (السعودية): منتجات مختارة عبر JSON-LD بالريال.
robots يسمح بصفحات المنتجات؛ sitemap معلنة (نحو 922 رابطًا إنجليزيًا).
ضمان محلي وشحن داخل المملكة حسب الموقع."""
from .base import collect_selected

STORE = "feeh"
SITEMAP = "https://www.feeh.sa/sitemap.xml"


def collect(entries, fetcher=None):
    clean = [e for e in entries if "?" not in e["url"]]
    return collect_selected(STORE, clean, fetcher)
