#!/usr/bin/env python3
"""eXtra السعودية: منتجات مختارة من sitemap + JSON-LD.
robots يمنع البحث والباراميترات؛ صفحات المنتجات النظيفة مسموحة.
لا نستخدم بحث الموقع ولا روابط بباراميترات."""
from .base import PoliteFetcher, collect_selected, sitemap_urls

STORE = "extra"
SITEMAP_INDEX = "https://www.extra.com/ar-sa/sitemap.xml"


def discover_product_sitemaps(fetcher=None, limit=3):
    """يرجع روابط خرائط منتجات من فهرس sitemap (لاكتشاف روابط مختارة يدويًا)."""
    fetcher = fetcher or PoliteFetcher()
    _, body = fetcher.fetch(SITEMAP_INDEX)
    return [u for u in sitemap_urls(body) if "/sitemap/Product-" in u][:limit]


def collect(entries, fetcher=None):
    clean = [e for e in entries if "?" not in e["url"] and "search" not in e["url"]]
    return collect_selected(STORE, clean, fetcher)
