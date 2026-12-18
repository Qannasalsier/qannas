#!/usr/bin/env python3
"""علي إكسبريس Affiliate API (رسمي عبر Open Platform).

المفاتيح من متغيرات البيئة فقط — لا مفاتيح حقيقية في الكود أبدًا:
  ALIEXPRESS_APP_KEY       مفتاح التطبيق بعد موافقة المطوّر
  ALIEXPRESS_APP_SECRET    سر التطبيق
  ALIEXPRESS_TRACKING_ID   معرف التتبع من Portals (مثال: boursatalsafqa)
بدونها يرجع تقرير "غير مهيأ" دون أي طلب شبكة.

الطلبات موقعة HMAC-SHA256 بحسب توثيق AliExpress Open Platform،
والوجهة السعودية (ship_to_country=SA) والعملة USD لعدم دعم SAR.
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

# فئات قيمنق مقصودة فقط. الحد الأدنى بالدولار قبل أي تحويل،
# ويُرسل للواجهة بالسنتات كما توثق AliExpress.
CATEGORIES = {
    "gaming headset": {"keywords": "gaming headset microphone", "min_price_usd": 15,
                       "required": ("headset", "headphones", "سماعة", "سماعات")},
    "gaming keyboard": {"keywords": "mechanical gaming keyboard", "min_price_usd": 20,
                        "required": ("keyboard", "كيبورد", "لوحة مفاتيح")},
    "gaming mouse": {"keywords": "gaming mouse", "min_price_usd": 10,
                     "required": ("mouse", "ماوس", "فأرة")},
    "controller": {"keywords": "wireless game controller", "min_price_usd": 15,
                   "required": ("controller", "gamepad", "يد تحكم", "وحدة تحكم")},
    "gaming monitor": {"keywords": "gaming monitor 144hz", "min_price_usd": 80,
                       "required": ("monitor", "شاشة")},
    "gaming chair": {"keywords": "gaming chair", "min_price_usd": 80,
                     "required": ("chair", "كرسي")},
}

# ملحق لا منتج حقيقي، حتى لو ذكر اسم المنتج الأساسي في العنوان.
ACCESSORY_TERMS = (
    "holder", "stand", "hanger", "strap", "lanyard", "cable", "cord",
    "adapter", "splitter", "converter", "replacement", "spare part", "repair part",
    "ear pad", "ear pads", "ear cushion", "cover", "case", "skin", "sticker",
    "keycap", "keycaps", "switch tester", "mouse pad", "mousepad", "desk mat",
    "charging dock", "charger", "battery", "screw", "mount", "bracket", "sleeve",
    "حامل", "حزام", "كابل", "محول", "مقسم", "قطع غيار", "بديل",
    "وسائد الأذن", "أغطية", "غطاء", "حافظة", "ملصق", "قاعدة شحن", "شاحن",
    "بطارية", "برغي", "رف عرض", "دعامة",
)
NEW_USER_TERMS = ("new user", "new-user", "first order", "welcome deal",
                  "مستخدم جديد", "للمستخدمين الجدد", "أول طلب")
MIN_EVALUATE_RATE = 95.0   # نسبة تقييم البائع/المنتج كما ترجعها الواجهة
MIN_SALES_30D = 50         # مبيعات آخر 30 يومًا (lastest_volume)
MAX_TRUSTED_DISCOUNT_PCT = 70.0  # أعمق من ذلك غالبًا سعر مستخدم جديد/عرض غير عام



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


def _number(value):
    try:
        return float(str(value).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def filter_reasons(item):
    """أسباب رفض صارمة؛ قائمة فارغة تعني منتجًا حقيقيًا موثوقًا للمعاينة.

    القبول هنا لا يعني دخول مقارنة: المقارنة تبقى يدوية/مطابقة موديل صارمة،
    وسعر الخصم العميق أو الموسوم للمستخدم الجديد لا يُعرض كسعر عام.
    """
    reasons = []
    category = item.get("category")
    spec = CATEGORIES.get(category or "")
    title = (item.get("title") or "").lower()
    if not spec:
        reasons.append("unknown_category")
    else:
        if item.get("price") is None or item["price"] < spec["min_price_usd"]:
            reasons.append("below_category_price_floor")
        if not any(term in title for term in spec["required"]):
            reasons.append("missing_product_noun")
    if any(term in title for term in ACCESSORY_TERMS):
        reasons.append("accessory_or_spare_part")
    rating = _number(item.get("rating"))
    if rating is None or rating < MIN_EVALUATE_RATE:
        reasons.append("rating_missing_or_below_95")
    sales = _number(item.get("sales_30d"))
    if sales is None or sales < MIN_SALES_30D:
        reasons.append("sales_30d_missing_or_below_50")
    if not (item.get("shop_id") and item.get("shop_name")):
        reasons.append("seller_unidentified")
    original = _number(item.get("original_price"))
    discount = _number(item.get("discount_pct"))
    if discount is None and original and item.get("price") is not None and original > 0:
        discount = max(0.0, (1 - item["price"] / original) * 100)
    promo_text = str(item.get("promo_info") or "").lower()
    if any(term in title or term in promo_text for term in NEW_USER_TERMS):
        reasons.append("new_user_price_not_general")
    elif discount is not None and discount > MAX_TRUSTED_DISCOUNT_PCT:
        reasons.append("deep_discount_suspected_new_user_price")
    if not item.get("url") or not item.get("image") or not item.get("sku"):
        reasons.append("missing_link_image_or_sku")
    return reasons


def parse_products(payload, category=None):
    """يستخرج المنتجات من رد aliexpress.affiliate.product.query ويعلّم فلترتها."""
    items = []
    try:
        products = (payload["aliexpress_affiliate_product_query_response"]
                    ["resp_result"]["result"]["products"]["product"])
    except (KeyError, TypeError):
        return items
    for p in products or []:
        price = _number(p.get("target_sale_price") or p.get("sale_price"))
        if price is None:
            continue
        original = _number(p.get("target_original_price") or p.get("original_price"))
        discount = _number(p.get("discount"))
        if discount is None and original and original > 0:
            discount = round(max(0.0, (1 - price / original) * 100), 1)
        item = {
            "store": STORE, "category": category,
            "title": (p.get("product_title") or "").strip(),
            "price": price,
            "currency": p.get("target_sale_price_currency") or "USD",
            "original_price": original,
            "discount_pct": discount,
            "url": p.get("promotion_link") or p.get("product_detail_url"),
            "image": p.get("product_main_image_url"),
            "sku": str(p.get("product_id")) if p.get("product_id") else None,
            "availability": None,
            "rating": p.get("evaluate_rate"),
            "reviews": None,
            "sales_30d": _number(p.get("lastest_volume")),
            "shop_id": str(p.get("shop_id")) if p.get("shop_id") else None,
            "shop_name": p.get("shop_name"),
            "shop_url": p.get("shop_url"),
            "promo_info": p.get("promo_code_info") or p.get("promotion_info"),
            "price_basis": "general_price_unverified",
            "comparison_eligible": False,  # لا مقارنة إلا بمطابقة موديل صارمة ومراجعة
            "source_method": "aliexpress-affiliate-api",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        item["filter_reasons"] = filter_reasons(item)
        item["filter_passed"] = not item["filter_reasons"]
        items.append(item)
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


def collect(categories=None, fetcher=None):
    app_key = os.environ.get("ALIEXPRESS_APP_KEY", "").strip()
    secret = os.environ.get("ALIEXPRESS_APP_SECRET", "").strip()
    tracking_id = os.environ.get("ALIEXPRESS_TRACKING_ID", "").strip()
    if not (app_key and secret and tracking_id):
        return [], {"store": STORE, "requests": 0, "items": 0,
                    "errors": ["ALIEXPRESS_APP_KEY/SECRET/TRACKING_ID not set — connector idle"]}
    selected = [c for c in (categories or CATEGORIES) if c in CATEGORIES]
    raw_items, errors, diagnostics = [], [], []
    for category in selected:
        spec = CATEGORIES[category]
        try:
            payload = _call("aliexpress.affiliate.product.query", {
                "keywords": spec["keywords"],
                "tracking_id": tracking_id,
                "ship_to_country": "SA",
                "target_currency": "USD",  # SAR غير مدعومة في قائمة عملات الواجهة
                "target_language": "EN",   # عناوين إنجليزية لمطابقة الموديل والفلترة
                "page_size": 50,
                "sort": "LAST_VOLUME_DESC",
                "min_sale_price": int(spec["min_price_usd"] * 100),  # بالسنتات
            }, app_key, secret)
            diagnostics.append({"category": category, "keywords": spec["keywords"],
                                **response_diagnostic(payload)})
            raw_items.extend(parse_products(payload, category=category))
        except Exception as e:
            errors.append(f"{category}: {e}")
    # إزالة التكرار ثم إبقاء الناجح فقط؛ المرفوض يُلخص بأسبابه في التقرير.
    seen, unique = set(), []
    for item in raw_items:
        key = item.get("sku") or item.get("url")
        if key not in seen:
            seen.add(key); unique.append(item)
    accepted = [it for it in unique if it["filter_passed"]]
    rejected_reasons = {}
    for item in unique:
        for reason in item["filter_reasons"]:
            rejected_reasons[reason] = rejected_reasons.get(reason, 0) + 1
    return accepted, {
        "store": STORE, "requests": len(selected), "items": len(accepted),
        "errors": errors, "diagnostics": diagnostics,
        "filter": {"raw": len(unique), "accepted": len(accepted),
                   "rejected": len(unique) - len(accepted),
                   "rejected_reasons": rejected_reasons,
                   "categories": selected,
                   "min_evaluate_rate": MIN_EVALUATE_RATE,
                   "min_sales_30d": MIN_SALES_30D},
    }
