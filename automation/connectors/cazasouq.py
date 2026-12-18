#!/usr/bin/env python3
"""كازا سوق: سعر العرض بالريال السعودي كما يعرضه الموقع نفسه.

تغيير العملة في كازا سوق إعداد عرض بالمتصفح (localStorage:
display_currency=SAR)، وصفحة المنتج وJSON-LD تبقى بالدينار البحريني
شاملة ضريبة البحرين. لذلك نقرأ API العام الذي يستخدمه الموقع:
سعر المنتج الخام (قبل ضريبة البحرين) × سعر صرف SAR المعتمد عند
كازا سوق نفسه من جدول currencies، وهي معادلة عرض الموقع حرفيًا.
السعر الناتج لا يشمل الشحن ولا الضريبة السعودية/الجمارك عند الدفع.
عند تعذر API نرجع لقراءة JSON-LD بالدينار مع بقاء إفصاح التحويل
في الواجهة بحسب عملة كل عرض، دون أي التفاف على حجب.
"""
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote

from .base import BlockedError, PoliteFetcher, collect_selected

STORE = "cazasouq"
API = "https://api.cazasouq.com/rest/v1"
NOTE_SAR = "SAR display price as shown by Cazasouq; shipping and Saudi VAT/customs calculated at checkout"
NOTE_BHD = "BHD; shipping and Saudi VAT/customs calculated at checkout"
SELECT = ("name_en,slug,price,discount_price,discount_starts_at,"
          "discount_ends_at,stock_quantity,reserved_quantity,"
          "stock_unlimited,preorder_enabled,sku,vat_enabled,is_active,"
          "is_archived,rating_avg,rating_count,brands(name_en),"
          "product_images(url,is_primary,sort_order)")


def _slug(url):
    m = re.search(r"/product/([^/?#]+)", url or "")
    return m.group(1) if m else None


def _anon_key(html_text):
    m = re.search(
        r'<meta[^>]+name=["\']cazasouq-supabase-anon-key["\'][^>]+content=["\']([^"\']+)["\']',
        html_text, re.I)
    if not m:
        m = re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']cazasouq-supabase-anon-key["\']',
            html_text, re.I)
    return m.group(1) if m else None


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def effective_price_bhd(row, now=None):
    """السعر الفعّال كما في كود الموقع: الخصم داخل نافذته فقط."""
    now = now or datetime.now(timezone.utc)
    price = float(row["price"])
    disc = row.get("discount_price")
    if disc is not None and float(disc) < price:
        starts, ends = _parse_dt(row.get("discount_starts_at")), _parse_dt(row.get("discount_ends_at"))
        if (starts is None or starts <= now) and (ends is None or now <= ends):
            return float(disc)
    return price


def row_to_item(row, entry, sar_rate, bhd_rate, sar_places):
    eff = effective_price_bhd(row)
    price_sar = round(eff * sar_rate / bhd_rate, sar_places)
    stock = (row.get("stock_quantity") or 0) - (row.get("reserved_quantity") or 0)
    available = bool(row.get("stock_unlimited") or stock > 0
                     or row.get("preorder_enabled"))
    images = sorted(row.get("product_images") or [],
                    key=lambda im: (not im.get("is_primary"),
                                    im.get("sort_order") or 0))
    brand = (row.get("brands") or {}).get("name_en")
    return {
        "store": STORE,
        "category": entry.get("category"),
        "title": (row.get("name_en") or "").strip(),
        "brand": brand,
        "price": price_sar,
        "currency": "SAR",
        "price_sar": price_sar,
        "price_bhd_ex_vat": eff,
        "exchange_rate": sar_rate / bhd_rate,
        "availability": "in_stock" if available else "out_of_stock",
        "sku": row.get("sku"),
        "gtin": None,
        "url": entry["url"],
        "image": images[0].get("url") if images else None,
        "rating": row.get("rating_avg") or None,
        "reviews": row.get("rating_count") or None,
        "source_method": "cazasouq-public-api+display-currency",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "price_note": NOTE_SAR,
    }


def _collect_api(entries, fetcher):
    by_slug = {}
    for e in entries:
        slug = _slug(e["url"])
        if slug:
            by_slug[slug] = e
    if not by_slug:
        raise ValueError("no product slugs in selected entries")
    _, page = fetcher.fetch(entries[0]["url"])
    key = _anon_key(page)
    if not key:
        raise ValueError("anon key meta not found on product page")
    headers = {"apikey": key, "Accept": "application/json"}
    _, body = fetcher.fetch(
        f"{API}/currencies?select=*&is_enabled=eq.true&order=sort_order.asc",
        headers=headers)
    currencies = {c["code"]: c for c in json.loads(body)}
    sar, bhd = currencies.get("SAR"), currencies.get("BHD")
    if not sar or not bhd:
        raise ValueError("SAR/BHD currency rows missing")
    sar_rate = float(sar["exchange_rate"])
    bhd_rate = float(bhd["exchange_rate"])
    sar_places = int(sar.get("decimal_places", 2))
    slugs = list(by_slug)
    items, errors = [], []
    for i in range(0, len(slugs), 22):
        chunk = slugs[i:i + 22]
        query = quote(",".join(chunk), safe=",")
        _, body = fetcher.fetch(
            f"{API}/products?select={quote(SELECT, safe=',()')}"
            f"&slug=in.({query})&is_active=eq.true&is_archived=eq.false&limit=100",
            headers=headers)
        rows = {r["slug"]: r for r in json.loads(body)}
        for slug in chunk:
            row = rows.get(slug)
            if row is None:
                errors.append(f"{by_slug[slug]['url']}: not returned by Cazasouq API")
                continue
            items.append(row_to_item(row, by_slug[slug],
                                     sar_rate, bhd_rate, sar_places))
    return items, errors


def collect(entries, fetcher=None):
    fetcher = fetcher or PoliteFetcher()
    try:
        items, errors = _collect_api(entries, fetcher)
        if items:
            return items, {"store": STORE, "requests": fetcher.requests,
                           "items": len(items), "errors": errors}
        errors.append("Cazasouq API returned no items; falling back to JSON-LD BHD")
    except BlockedError:
        raise
    except Exception as e:  # سقوط آمن لمسار JSON-LD بالدينار
        errors = [f"Cazasouq SAR API failed ({e}); falling back to JSON-LD BHD"]
    items, report = collect_selected(STORE, entries, fetcher)
    for it in items:
        it["price_note"] = NOTE_BHD
    report["errors"] = errors + report["errors"]
    return items, report
