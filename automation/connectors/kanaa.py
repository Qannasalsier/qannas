#!/usr/bin/env python3
"""متجر كانا (السعودية): منتجات مختارة عبر JSON-LD بالريال.
robots يمنع البحث فقط؛ خرائط منتجات معلنة (أكثر من 21 ألف منتج).
نقرأ صفحات مختارة فقط، لا زحف كتالوج."""
from .base import collect_selected

STORE = "kanaa"
SITEMAP_INDEX = "https://thekanaa.com/en-sa/sitemap.xml"


def collect(entries, fetcher=None):
    clean = [e for e in entries if "?" not in e["url"] and "/search" not in e["url"]]
    return collect_selected(STORE, clean, fetcher)
