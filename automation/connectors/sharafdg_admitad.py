#!/usr/bin/env python3
"""شرف دي جي السعودية عبر Admitad (رسمي، نفس حساب نون).
الموقع نفسه يرد 403 على الطلبات الآلية فلا نقرأه مباشرة؛ الطريق
المشروع هو برنامج Admitad (عمولة حتى 0.84% حسب صفحة البرنامج)
وطلب Product Feed منه. المفاتيح من متغيرات البيئة فقط:
  ADMITAD_SHARAFDG_FEED_URL
بدون المتغير يرجع تقرير "غير مهيأ" دون أي طلب شبكة."""
import os
import urllib.request

from .base import USER_AGENT
from .noon_admitad import parse_feed

STORE = "sharafdg"


def collect(fetcher=None):
    feed_url = os.environ.get("ADMITAD_SHARAFDG_FEED_URL", "").strip()
    if not feed_url:
        return [], {"store": STORE, "requests": 0, "items": 0,
                    "errors": ["ADMITAD_SHARAFDG_FEED_URL not set — connector idle"]}
    req = urllib.request.Request(feed_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        items = parse_feed(resp.read())
    for it in items:
        it["store"] = STORE
    return items, {"store": STORE, "requests": 1, "items": len(items), "errors": []}
