#!/usr/bin/env python3
"""أداة توفر قنّاص: متاح/نافد/طلب مسبق/غير مؤكد — بالأدلة فقط.

طلب محمد 2026-12-19: «التوفر غير مؤكد» يظهر رغم أن المنتج متاح في
المتجر. السبب الجذري الذي وُجد: أمازون ولاعب جُمعا من صفحات بحث لم
يستخرج محلّلها التوفر أصلًا، بينما صفحات المنتج تحمل أدلة واضحة.

القواعد:
- لا تخمين: «متاح» يحتاج دليلًا من صفحة المتجر نفسها.
- الأدلة مرتبة: JSON-LD offers.availability، بيانات مخزون مضمّنة
  للمنتج نفسه (Magento stock_status/is_preorder بمطابقة url_key)،
  meta/microdata، نص توفر ظاهر، زر شراء مفعّل/معطّل.
- تعارض الأدلة أو اختلاف توفر الـvariants بلا خيار مختار = غير مؤكد.
- كل نتيجة تحمل الدليل ووقت الفحص ونمط المصدر.
"""
from __future__ import annotations
import html as html_mod, json, re
from datetime import datetime, timezone
from urllib.parse import urlparse, unquote

STATUSES = ("in_stock", "out_of_stock", "preorder", "unknown")

_SCHEMA = {
    "instock": "in_stock", "in_stock": "in_stock", "in stock": "in_stock",
    "available": "in_stock", "limitedavailability": "in_stock",
    "outofstock": "out_of_stock", "out_of_stock": "out_of_stock",
    "out of stock": "out_of_stock", "soldout": "out_of_stock",
    "sold out": "out_of_stock", "discontinued": "out_of_stock",
    "preorder": "preorder", "pre_order": "preorder", "pre-order": "preorder",
    "presale": "preorder",
}

def normalize_status(value):
    s = str(value or "").strip().lower()
    s = s.rstrip("/").split("/")[-1]
    return _SCHEMA.get(s) or _SCHEMA.get(s.replace(" ", "").replace("_", "")) \
        or _SCHEMA.get(re.sub(r"[^a-z]", "", s))

def _jsonld_products(text):
    out = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                         text, re.S | re.I):
        try:
            data = json.loads(html_mod.unescape(m.group(1)).strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            n = stack.pop()
            if isinstance(n, dict):
                t = n.get("@type")
                if t == "Product" or (isinstance(t, list) and "Product" in t):
                    out.append(n)
                stack.extend(n.values())
            elif isinstance(n, list):
                stack.extend(n)
    return out

def _offers(product):
    o = product.get("offers") or []
    if isinstance(o, dict):
        o = [o]
    return [x for x in o if isinstance(x, dict)] if isinstance(o, list) else []

def _slug(url):
    path = unquote(urlparse(str(url or "")).path).rstrip("/")
    return path.split("/")[-1] if path else ""

def _embedded_stock(text, url):
    """Magento مضمّن: stock_status/is_preorder للمنتج صاحب url_key نفسه
    فقط، لا لمنتجات ذات صلة في الصفحة نفسها."""
    slug = _slug(url)
    if not slug:
        return []
    out = []
    for m in re.finditer(r'url_key\\?":\\?"' + re.escape(slug) + r'\\?"', text):
        window = text[m.start():m.start() + 900]
        sm = re.search(r'stock_status\\?":\\?"([A-Z_]+)\\?"', window)
        pm = re.search(r'is_preorder\\?":(true|false)', window)
        if sm:
            status = normalize_status(sm.group(1))
            if pm and pm.group(1) == "true" and status == "in_stock":
                status = "preorder"
            out.append({"source": "embedded-stock-status", "status": status,
                        "detail": f"stock_status={sm.group(1)}"
                                  + (", is_preorder=true" if pm and pm.group(1) == "true" else "")})
    return out

def _meta_microdata(text):
    out = []
    for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](?:product:availability|og:availability|availability)["\'][^>]+content=["\']([^"\']*)["\']', text, re.I):
        st = normalize_status(m.group(1))
        if st:
            out.append({"source": "meta-availability", "status": st, "detail": m.group(1)})
    for m in re.finditer(r'itemprop=["\']availability["\'][^>]*(?:href|content)=["\']([^"\']*)["\']', text, re.I):
        st = normalize_status(m.group(1))
        if st:
            out.append({"source": "microdata-availability", "status": st, "detail": m.group(1)})
    return out

_VISIBLE = [
    ("preorder", r"(?:\bpre[\s-]?order\b|طلب\s*مسبق|حجز\s*مسبق|احجز\s*مسبق)"),
    ("out_of_stock", r"(?:out\s+of\s+stock|sold\s+out|currently\s+unavailable|"
                     r"غير\s+متوفر|نفدت\s+الكمية|نافد|انتهت\s+الكمية|"
                     r"notify\s+me\s+when|أعلمني\s+عند\s+التوفر|نبهني\s+عند\s+التوفر)"),
    ("in_stock", r"(?:in\s+stock|only\s+\d+\s+left|متوفر\s+الآن|متاح\s+الآن|"
                 r"في\s+المخزون|تبقى\s+\d+|بقي\s+\d+\s+فقط)"),
]

def _visible_text(text):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S | re.I)
    body = html_mod.unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", body)

def _visible_evidence(text):
    body = _visible_text(text)
    out = []
    for status, pat in _VISIBLE:
        m = re.search(pat, body, re.I)
        if m:
            out.append({"source": "visible-text", "status": status,
                        "detail": body[max(0, m.start() - 30):m.end() + 30].strip()})
    return out

_BUY = r"(?:add\s+to\s+cart|buy\s+now|أضف\s+(?:إلى|الى)\s+السلة|اشترِ?\s+الآن|اطلب\s+الآن)"

def _buy_button_evidence(text):
    out = []
    for m in re.finditer(r"<(button|a)\b([^>]*)>(.*?)</\1>", text, re.S | re.I):
        attrs, inner = m.group(2), re.sub(r"<[^>]+>", " ", m.group(3))
        inner = html_mod.unescape(re.sub(r"\s+", " ", inner)).strip()
        if not re.search(_BUY, inner, re.I):
            continue
        disabled = bool(re.search(r"\bdisabled\b|aria-disabled=[\"']true", attrs, re.I))
        out.append({"source": "buy-button",
                    "status": "out_of_stock" if disabled else "in_stock",
                    "detail": inner[:60] + (" (disabled)" if disabled else " (enabled)")})
    return out

def extract_availability(body, url, checked_at=None):
    """يرجع {status, confidence, evidence, pattern, checked_at}.
    confidence: high (بيانات منظمة) / medium (نص أو زر) / none."""
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body or "")
    checked_at = checked_at or datetime.now(timezone.utc).isoformat()
    structured, medium = [], []

    for product in _jsonld_products(text):
        for offer in _offers(product):
            st = normalize_status(offer.get("availability"))
            if st:
                structured.append({"source": "json-ld", "status": st,
                                   "detail": str(offer.get("availability"))})
            level = offer.get("inventoryLevel")
            if isinstance(level, dict):
                level = level.get("value")
            try:
                if level is not None and float(level) <= 0:
                    structured.append({"source": "json-ld-inventory",
                                       "status": "out_of_stock",
                                       "detail": f"inventoryLevel={level}"})
            except (TypeError, ValueError):
                pass
    structured += _embedded_stock(text, url)
    structured += _meta_microdata(text)
    medium += _visible_evidence(text)
    medium += _buy_button_evidence(text)

    def decide(evidence, confidence):
        statuses = {e["status"] for e in evidence if e["status"]}
        # طلب مسبق مفعّل الزر ليس تعارضًا مع in_stock من الزر وحده
        if statuses == {"preorder", "in_stock"} and \
                all(e["status"] != "in_stock" or e["source"] == "buy-button" for e in evidence):
            statuses = {"preorder"}
        if len(statuses) == 1:
            status = statuses.pop()
            pattern = "+".join(sorted({e["source"] for e in evidence
                                        if e["status"] == status}))
            return {"status": status, "confidence": confidence,
                    "evidence": evidence, "pattern": pattern,
                    "checked_at": checked_at}
        return None

    # بيانات منظمة أولًا؛ تعارضها (variants مختلفة) = غير مؤكد،
    # ولا يُحسم بزر شراء عام.
    if structured:
        got = decide(structured, "high")
        if got:
            return got
        return {"status": "unknown", "confidence": "none",
                "evidence": structured + medium,
                "pattern": "conflicting-structured-evidence",
                "checked_at": checked_at}
    if medium:
        got = decide(medium, "medium")
        if got:
            return got
        return {"status": "unknown", "confidence": "none",
                "evidence": medium, "pattern": "conflicting-visible-evidence",
                "checked_at": checked_at}
    return {"status": "unknown", "confidence": "none", "evidence": [],
            "pattern": "no-availability-evidence", "checked_at": checked_at}
