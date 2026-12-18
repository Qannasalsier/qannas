#!/usr/bin/env python3
"""علي إكسبريس Affiliate API (رسمي عبر Open Platform).

المفاتيح من متغيرات البيئة فقط — لا مفاتيح حقيقية في الكود أبدًا:
  ALIEXPRESS_APP_KEY       مفتاح التطبيق بعد موافقة المطوّر
  ALIEXPRESS_APP_SECRET    سر التطبيق
  ALIEXPRESS_TRACKING_ID   معرف التتبع من Portals (مثال: boursatalsafqa)
بدونها يرجع تقرير "غير مهيأ" دون أي طلب شبكة.

الطلبات موقعة HMAC-SHA256 بحسب توثيق AliExpress Open Platform،
والوجهة السعودية (ship_to_country=SA، عملة SAR) لجلب سعر الشحن للسعودية.
"""
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .base import USER_AGENT, fetch_bytes_https

STORE = "aliexpress"
GATEWAY = "https://api-sg.aliexpress.com/sync"


def _sign(params, secret):
    base = "".join(f"{k}{params[k]}" for k in sorted(params))
    return hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest().upper()


def build_request(method, business_params, app_key, secret):
    """يبني باراميترات طلب موقع (قابل للاختبار دون شبكة)."""
    params = {
        "method": method,
        "app_key": app_key,
        "sign_method": "sha256",
        "timestamp": str(int(time.time() * 1000)),
        "format": "json",
        "v": "2.0",
        **{k: str(v) for k, v in business_params.items()},
    }
    params["sign"] = _sign(params, secret)
    return params


def _call(method, business_params, app_key, secret):
    params = build_request(method, business_params, app_key, secret)
    data = urllib.parse.urlencode(params).encode()
    _, raw = fetch_bytes_https(GATEWAY, headers={"User-Agent": USER_AGENT},
                               timeout=60, data=data)
    return json.loads(raw.decode("utf-8", "replace"))


def parse_products(payload):
    """يستخرج المنتجات من رد aliexpress.affiliate.product.query."""
    items = []
    try:
        products = (payload["aliexpress_affiliate_product_query_response"]
                    ["resp_result"]["result"]["products"]["product"])
    except (KeyError, TypeError):
        return items
    for p in products or []:
        price = p.get("target_sale_price") or p.get("sale_price")
        try:
            price = float(str(price).replace(",", ""))
        except (TypeError, ValueError):
            continue
        items.append({
            "store": STORE, "category": None,
            "title": p.get("product_title", "").strip(),
            "price": price,
            "currency": p.get("target_sale_price_currency") or "SAR",
            "url": p.get("promotion_link") or p.get("product_detail_url"),
            "image": p.get("product_main_image_url"),
            "sku": str(p.get("product_id")) if p.get("product_id") else None,
            "availability": None,
            "rating": p.get("evaluate_rate"),
            "reviews": None,
            "source_method": "aliexpress-affiliate-api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        })
    return items


def response_diagnostic(payload):
    """رمز ورسالة الرد فقط، بلا أسرار أو محتوى منتجات."""
    if not isinstance(payload, dict):
        return {"resp_code": None, "resp_msg": "non-object response"}
    err = payload.get("error_response") or {}
    body = payload.get("aliexpress_affiliate_product_query_response") or {}
    result = body.get("resp_result") or {}
    return {
        "resp_code": result.get("resp_code", err.get("code")),
        "resp_msg": str(result.get("resp_msg") or err.get("msg") or err.get("sub_msg") or "")[:200],
        "request_id": body.get("request_id") or err.get("request_id"),
    }


def collect(keywords=("gaming headset",), fetcher=None):
    app_key = os.environ.get("ALIEXPRESS_APP_KEY", "").strip()
    secret = os.environ.get("ALIEXPRESS_APP_SECRET", "").strip()
    tracking_id = os.environ.get("ALIEXPRESS_TRACKING_ID", "").strip()
    if not (app_key and secret and tracking_id):
        return [], {"store": STORE, "requests": 0, "items": 0,
                    "errors": ["ALIEXPRESS_APP_KEY/SECRET/TRACKING_ID not set — connector idle"]}
    items, errors, diagnostics = [], [], []
    for kw in keywords:
        try:
            payload = _call("aliexpress.affiliate.product.query", {
                "keywords": kw,
                "tracking_id": tracking_id,
                "ship_to_country": "SA",
                "target_currency": "USD",  # SAR غير مدعومة في قائمة عملات الواجهة
                "target_language": "AR",
                "page_size": 50,
                "sort": "SALE_PRICE_ASC",
            }, app_key, secret)
            diagnostics.append({"keywords": kw, **response_diagnostic(payload)})
            items.extend(parse_products(payload))
        except Exception as e:
            errors.append(f"{kw}: {e}")
    return items, {"store": STORE, "requests": len(keywords),
                   "items": len(items), "errors": errors, "diagnostics": diagnostics}
