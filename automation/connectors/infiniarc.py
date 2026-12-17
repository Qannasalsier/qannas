#!/usr/bin/env python3
"""إنفيني آرك (الرياض): منتجات مختارة عبر JSON-LD بالريال.
robots يسمح بصفحات المنتجات ويمنع البحث/الفلاتر؛ sitemap معلنة
(نحو 554 رابطًا إنجليزيًا). لا نستخدم بحث الموقع ولا باراميترات."""
from .base import collect_selected

STORE = "infiniarc"
SITEMAP = "https://www.infiniarc.com/sitemap.xml"


def collect(entries, fetcher=None):
    clean = [e for e in entries if "?" not in e["url"]]
    return collect_selected(STORE, clean, fetcher)
