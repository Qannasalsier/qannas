#!/usr/bin/env python3
"""اكتشاف مصادر رسمية أسرع لكل متجر: Feed/API/Sitemap.

طلبات قليلة مهذبة (مرشح واحد كل مرة، فاصل النطاق، إيقاف عند
403/429). لا التفاف ولا تخمين مسارات إدارة. النتيجة تقرير فقط:
لا يفعّل أي مصدر في السحب اليومي دون قرار محمد ومراجعة شروط المتجر.
"""
from __future__ import annotations
import json, re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from engine import BlockedError, DomainLimiter, HttpFetcher

CANDIDATES = [
    ("sitemap", "/sitemap.xml"),
    ("shopify-products", "/products.json?limit=1"),
    ("woo-store-api", "/wp-json/wc/store/v1/products?per_page=1"),
    ("magento-graphql-hint", "/graphql"),
    ("robots", "/robots.txt"),
]

def classify(kind, status, headers, body: bytes):
    text = body[:200000].decode("utf-8", "replace")
    ctype = (headers.get("Content-Type") or "").lower()
    if status != 200: return None
    if kind == "sitemap" and ("<urlset" in text or "<sitemapindex" in text):
        n = text.count("<loc>")
        return {"kind": kind, "detail": f"{n} رابط في العينة", "speed": "عالية: قائمة روابط دفعة واحدة"}
    if kind == "shopify-products":
        try:
            d = json.loads(text)
            if isinstance(d.get("products"), list):
                return {"kind": kind, "detail": "Shopify products.json يعمل",
                        "speed": "عالية جدًا: منتجات JSON بالجملة"}
        except Exception: pass
    if kind == "woo-store-api":
        try:
            d = json.loads(text)
            if isinstance(d, list) and d and "prices" in d[0]:
                return {"kind": kind, "detail": "WooCommerce Store API يعمل",
                        "speed": "عالية جدًا: منتجات JSON بالجملة"}
        except Exception: pass
    if kind == "robots":
        maps = re.findall(r"(?im)^sitemap:\s*(\S+)", text)
        if maps:
            return {"kind": "robots-sitemaps", "detail": "; ".join(maps[:3]),
                    "speed": "عالية: خرائط موقع معلنة رسميًا"}
    if kind == "magento-graphql-hint" and "graphql" in text.lower():
        return {"kind": kind, "detail": "نقطة GraphQL تستجيب (تحتاج مراجعة شروط)",
                "speed": "محتملة عالية"}
    return None

def discover_store(store, homepage, fetcher=None, limiter=None):
    fetcher = fetcher or HttpFetcher()
    limiter = limiter or DomainLimiter()
    found, errors = [], []
    base = homepage.rstrip("/") + "/"
    for kind, path in CANDIDATES:
        url = urljoin(base, path.lstrip("/"))
        limiter.wait(url)
        try:
            status, headers, body = fetcher.fetch(url)
        except BlockedError as e:
            errors.append(str(e)); break
        except Exception as e:
            errors.append(f"{kind}: {e}"); continue
        hit = classify(kind, status, headers, body)
        if hit:
            hit.update({"store": store, "url": url}); found.append(hit)
    return {"store": store, "homepage": homepage, "found": found, "errors": errors}

def discover_all(stores: dict, fetcher=None, min_delay=3.0):
    """stores: {store: homepage}. متوازٍ بين المتاجر، مهذب داخلها."""
    limiter = DomainLimiter(min_delay)
    with ThreadPoolExecutor(max_workers=max(1, len(stores))) as ex:
        return list(ex.map(lambda kv: discover_store(kv[0], kv[1], fetcher, limiter),
                           stores.items()))
