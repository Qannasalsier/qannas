#!/usr/bin/env python3
"""قاعدة موصّلات قنّاص: قراءة محدودة ومحترمة فقط.

قواعد ثابتة:
- User-Agent صادق يعرّف بالموقع وصفحة التعريف.
- طلب واحد كل 3 ثوانٍ على الأقل لكل تشغيل (تزامن 1).
- إيقاف فوري عند 403/429 أو صفحة CAPTCHA — بلا إعادة محاولة وبلا التفاف.
- منتجات مختارة مسبقًا فقط (selected_products.json)، لا زحف كتالوج.
"""
import html as html_mod
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

USER_AGENT = "QannasPriceBot/1.0 (+https://qannasalsier.com/about)"
MIN_DELAY_SECONDS = 3.0
STOP_STATUSES = {403, 429}
CAPTCHA_MARKERS = ("captcha", "are you a robot", "verify you are human",
                   "Enter the characters you see below")
MAX_RESPONSE_BYTES = 25 * 1024 * 1024  # سقف حجم الرد: حماية من ردود ضخمة تستنزف الذاكرة


def fetch_bytes_https(url, headers=None, timeout=40, data=None,
                      max_bytes=MAX_RESPONSE_BYTES):
    """جلب آمن: https فقط (قبل التحويل وبعده) وحجم رد محدود.

    يرجع (status, body_bytes). أي رابط غير مشفر أو رد أكبر من السقف يُرفض.
    """
    if not str(url or "").lower().startswith("https://"):
        raise ValueError(f"refusing non-https URL: {str(url)[:80]}")
    req = urllib.request.Request(url, headers=headers or {}, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl() or ""
        if not final_url.lower().startswith("https://"):
            raise ValueError(f"redirect to non-https URL refused: {final_url[:80]}")
        body = resp.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError(f"response larger than {max_bytes} bytes refused: {url[:80]}")
        return resp.status, body


class BlockedError(RuntimeError):
    """المتجر طلب التوقف (403/429/CAPTCHA). لا نعيد المحاولة."""


class PoliteFetcher:
    def __init__(self, delay=MIN_DELAY_SECONDS):
        self.delay = max(delay, MIN_DELAY_SECONDS)
        self._last_request_at = 0.0
        self.requests = 0

    def fetch(self, url, headers=None):
        wait = self.delay - (time.monotonic() - self._last_request_at)
        if self._last_request_at and wait > 0:
            time.sleep(wait)
        hdrs = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        if headers:
            hdrs.update(headers)
        self._last_request_at = time.monotonic()
        self.requests += 1
        try:
            status, raw = fetch_bytes_https(url, headers=hdrs, timeout=40)
            body = raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in STOP_STATUSES:
                raise BlockedError(f"HTTP {e.code} from {url} — stopping this store") from e
            raise
        if status in STOP_STATUSES:
            raise BlockedError(f"HTTP {status} from {url} — stopping this store")
        low = body[:20000].lower()
        if any(m.lower() in low for m in CAPTCHA_MARKERS):
            raise BlockedError(f"CAPTCHA/robot check at {url} — stopping this store")
        return status, body


def _iter_jsonld(html_text):
    for m in re.finditer(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            html_text, re.S | re.I):
        raw = html_mod.unescape(m.group(1)).strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                yield node
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)


def parse_jsonld_product(html_text, url, store, category=None):
    """يستخرج منتجًا من JSON-LD Product.offers. يرجع None إن لم يوجد سعر."""
    for node in _iter_jsonld(html_text):
        if node.get("@type") != "Product":
            continue
        offers = node.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        price = offers.get("price") or offers.get("lowPrice")
        if price is None:
            continue
        try:
            price = float(str(price).replace(",", ""))
        except ValueError:
            continue
        availability = str(offers.get("availability", ""))
        image = node.get("image")
        if isinstance(image, list):
            image = image[0] if image else None
        brand = node.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")
        return {
            "store": store,
            "category": category,
            "title": html_mod.unescape(str(node.get("name", ""))).strip(),
            "brand": brand,
            "price": price,
            "currency": offers.get("priceCurrency"),
            "availability": ("in_stock" if "InStock" in availability
                             else "out_of_stock" if "OutOfStock" in availability
                             else availability or None),
            # MPN حقل مستقل إضافة لاحتياط SKU القديم (لا كسر للتوافق)
            "sku": node.get("sku") or node.get("mpn"),
            "mpn": node.get("mpn"),
            "gtin": (node.get("gtin13") or node.get("gtin")
                     or node.get("gtin12") or node.get("gtin14")
                     or node.get("gtin8")),
            "url": url,
            "image": image,
            "rating": None,
            "reviews": None,
            "source_method": "json-ld",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
    return None


def sitemap_urls(xml_text):
    return [html_mod.unescape(u) for u in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml_text)]


def collect_selected(store, entries, fetcher=None):
    """يقرأ صفحات منتجات مختارة فقط. entries: [{url, category}]."""
    fetcher = fetcher or PoliteFetcher()
    items, errors = [], []
    for entry in entries:
        url = entry["url"]
        try:
            _, body = fetcher.fetch(url)
        except BlockedError as e:
            errors.append(str(e))
            break  # إيقاف فوري لهذا المتجر
        except Exception as e:  # خطأ شبكة/صفحة واحدة لا يوقف الباقي
            errors.append(f"{url}: {e}")
            continue
        item = parse_jsonld_product(body, url, store, entry.get("category"))
        if item:
            items.append(item)
        else:
            errors.append(f"{url}: no JSON-LD product price found")
    return items, {"store": store, "requests": fetcher.requests,
                   "items": len(items), "errors": errors}
