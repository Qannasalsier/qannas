#!/usr/bin/env python3
"""نون عبر Admitad Product Feed (رسمي).

المفاتيح من متغيرات البيئة فقط:
  ADMITAD_NOON_FEED_URL  رابط الـFeed الخاص بحساب الناشر بعد قبول البرنامج
                         (يحتوي عادة على رمز وصول، فلا يُحفظ في الكود أبدًا)
يدعم صيغ Admitad الشائعة: YML/XML وCSV. بدون المتغير يرجع تقرير
"غير مهيأ" دون أي طلب شبكة.
"""
import csv
import io
import os
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from .base import USER_AGENT, fetch_bytes_https

STORE = "noon"


def _item(title, price, currency, url, image=None, category=None, sku=None):
    try:
        price = float(str(price).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if not title or not url:
        return None
    return {"store": STORE, "category": category, "title": str(title).strip(),
            "price": price, "currency": currency or "SAR", "url": url,
            "image": image, "sku": sku, "availability": None,
            "rating": None, "reviews": None, "source_method": "admitad-feed",
            "fetched_at": datetime.now(timezone.utc).isoformat()}


def parse_feed(body):
    """يحلل YML/XML أو CSV ويرجع قائمة منتجات بصيغة قنّاص الموحدة."""
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    items = []
    if text.lstrip().startswith("<"):
        if "<!ENTITY" in text.upper():
            raise ValueError("XML feed with ENTITY declarations refused")
        root = ET.fromstring(text)
        for offer in root.iter("offer"):
            def val(tag):
                el = offer.find(tag)
                return el.text.strip() if el is not None and el.text else None
            it = _item(val("name"), val("price"), val("currencyId"),
                       val("url"), val("picture"), val("categoryId"),
                       offer.get("id"))
            if it:
                items.append(it)
    else:
        for row in csv.DictReader(io.StringIO(text)):
            low = {k.lower(): v for k, v in row.items() if k}
            it = _item(low.get("name") or low.get("title"),
                       low.get("price"), low.get("currency"),
                       low.get("url") or low.get("link"),
                       low.get("picture") or low.get("image"),
                       low.get("category"), low.get("id") or low.get("sku"))
            if it:
                items.append(it)
    return items


def collect(fetcher=None):
    feed_url = os.environ.get("ADMITAD_NOON_FEED_URL", "").strip()
    if not feed_url:
        return [], {"store": STORE, "requests": 0, "items": 0,
                    "errors": ["ADMITAD_NOON_FEED_URL not set — connector idle"]}
    _, raw = fetch_bytes_https(feed_url, headers={"User-Agent": USER_AGENT}, timeout=60)
    items = parse_feed(raw)
    return items, {"store": STORE, "requests": 1, "items": len(items), "errors": []}
