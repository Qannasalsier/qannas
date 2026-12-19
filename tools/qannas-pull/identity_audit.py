#!/usr/bin/env python3
"""فحص هوية العرض: ما يعرضه قنّاص مقابل ما تفتحه صفحة المتجر فعلًا.

القاعدة (طلب محمد 2026-12-19): الخلل لا يكون من موقعنا أبدًا. زائر يضغط
يد تحكم حمراء بـ269 يجب أن يلقى نفس المنتج واللون والسعر، لا أزرق ولا
منتجًا آخر. أي تعارض أو غموض variant = حجز (لا يُنشر) حتى يزول الغموض.

الأدلة من الصفحة نفسها: JSON-LD Product (كل العقد والعروض)، og/title/h1،
canonical، الرابط النهائي بعد التحويل، خيارات variant المختارة فعليًا
(radio checked / option selected ببيانات attribute)، وصورة og/JSON-LD.
"""
from __future__ import annotations
import html as html_mod, json, re
from urllib.parse import urlparse, unquote
from model_index import (COLORS, conflicts, extract_attrs, normalize, tokens,
                         distinctive_model_tokens)
from model_index import colors_of as _model_colors_of

EXTRA_COLORS = {
 "teal":"teal","cyan":"cyan","beige":"beige","brown":"brown","بني":"brown",
 "cream":"cream","ivory":"cream","كريمي":"cream","navy":"navy","كحلي":"navy",
 "maroon":"maroon","عنابي":"maroon","olive":"olive","زيتي":"olive",
 "transparent":"transparent","شفاف":"transparent","multicolor":"multicolor",
 "carbon":"carbon","كربوني":"carbon","rose":"rose","وردي":"pink",
 "turquoise":"teal","فيروزي":"teal","lavender":"purple","خزامي":"purple",
 "mint":"mint","نعناعي":"mint","coral":"coral","مرجاني":"coral",
 "bronze":"bronze","برونزي":"bronze","copper":"copper","نحاسي":"copper",
 "charcoal":"gray","فحمي":"gray","graphite":"gray","جرافيتي":"gray",
 "sand":"beige","رملي":"beige","khaki":"olive","عسكري":"olive",
 "white":"white","black":"black","red":"red","blue":"blue","green":"green",
 "yellow":"yellow","orange":"orange","purple":"purple","pink":"pink",
 "silver":"silver","gold":"gold","gray":"gray","grey":"gray",
 "أسود":"black","أبيض":"white","أحمر":"red","أزرق":"blue","أخضر":"green",
 "أصفر":"yellow","برتقالي":"orange","بنفسجي":"purple","فضي":"silver",
 "ذهبي":"gold","رمادي":"gray"}
ALL_COLORS = dict(COLORS); ALL_COLORS.update(EXTRA_COLORS)

def colors_of(text):
    """ألوان جسم المنتج فقط — نفس دالة model_index حرفيًا (قاموس واحد،
    تجريد «ال» التعريف، وألوان مزايا إنجليزية/عربية مجرّدة). EXTRA_COLORS
    أعلاه كلها موجودة في COLORS بنفس القيم (مُتحقق)، فلا نسخة ثانية تنحرف."""
    return _model_colors_of(text)

def _meta(text, key):
    for pat in (rf'<meta[^>]+(?:property|name)=["\']{re.escape(key)}["\'][^>]+content=["\']([^"\']*)["\']',
                rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(key)}["\']'):
        m = re.search(pat, text, re.I)
        if m: return html_mod.unescape(m.group(1)).strip()
    return None

def _jsonld_nodes(text):
    nodes = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                         text, re.S | re.I):
        raw = html_mod.unescape(m.group(1)).strip()
        try: data = json.loads(raw)
        except Exception: continue
        stack = [data]
        while stack:
            n = stack.pop()
            if isinstance(n, dict):
                nodes.append(n); stack.extend(n.values())
            elif isinstance(n, list):
                stack.extend(n)
    return nodes

def _offers(node):
    o = node.get("offers") or []
    if isinstance(o, dict): o = [o]
    out = []
    for x in o if isinstance(o, list) else []:
        if not isinstance(x, dict): continue
        def f(v):
            try: return float(str(v).replace(",", ""))
            except Exception: return None
        out.append({"price": f(x.get("price")), "low": f(x.get("lowPrice")),
                    "high": f(x.get("highPrice")),
                    "currency": x.get("priceCurrency"),
                    "availability": str(x.get("availability") or ""),
                    "url": x.get("url"), "sku": x.get("sku"),
                    "type": x.get("@type")})
    return out

def _selected_variants(text):
    """خيارات مختارة فعليًا في HTML: radio checked ببيانات attribute،
    وoption selected داخل select منتج (لا مدينة/لغة/عملة)."""
    out = []
    for m in re.finditer(r'<input[^>]+type=["\']radio["\'][^>]*>', text, re.I):
        tag = m.group(0)
        if not re.search(r'\bchecked\b', tag, re.I): continue
        name = re.search(r'data-value-name=["\']([^"\']*)["\']', tag, re.I)
        attr = re.search(r'data-attribute-name=["\']([^"\']*)["\']', tag, re.I)
        if name:  # variant منتج حقيقي (Odoo وأمثاله)
            out.append({"attribute": attr.group(1) if attr else None,
                        "value": html_mod.unescape(name.group(1))})
    for m in re.finditer(r'<select([^>]*)>(.*?)</select>', text, re.S | re.I):
        attrs, body = m.group(1), m.group(2)
        if re.search(r'name=["\'](?:city|country|language|currency|store)["\']', attrs, re.I):
            continue
        opts = re.findall(r'<option([^>]*)>([^<]*)</option>', body, re.I)
        if len(opts) < 2: continue
        sel = [html_mod.unescape(t).strip() for a, t in opts if re.search(r'\bselected\b', a, re.I)]
        out.append({"attribute": "select", "value": sel[0] if sel else None,
                    "options": [html_mod.unescape(t).strip() for _, t in opts],
                    "ambiguous": not sel})
    return out

def extract_evidence(body, requested_url, final_url=None, status=200):
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
    products = []
    for n in _jsonld_nodes(text):
        t = n.get("@type")
        if t == "Product" or (isinstance(t, list) and "Product" in t):
            brand = n.get("brand")
            if isinstance(brand, dict): brand = brand.get("name")
            img = n.get("image")
            if isinstance(img, list): img = img[0] if img else None
            if isinstance(img, dict): img = img.get("url")
            products.append({
                "name": html_mod.unescape(str(n.get("name") or "")).strip(),
                "brand": brand, "sku": n.get("sku"), "mpn": n.get("mpn"),
                "gtin": n.get("gtin13") or n.get("gtin") or n.get("gtin12") or n.get("gtin14") or n.get("gtin8"),
                "color": n.get("color"), "image": img, "url": n.get("url"),
                "offers": _offers(n),
                "has_variant": bool(n.get("hasVariant") or n.get("isVariantOf"))})
    title = re.search(r'<title[^>]*>(.*?)</title>', text, re.S | re.I)
    h1 = re.search(r'<h1[^>]*>(.*?)</h1>', text, re.S | re.I)
    canon = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']*)["\']', text, re.I) or \
            re.search(r'<link[^>]+href=["\']([^"\']*)["\'][^>]+rel=["\']canonical["\']', text, re.I)
    return {
        "requested_url": requested_url, "final_url": final_url or requested_url,
        "status": status,
        "canonical": html_mod.unescape(canon.group(1)) if canon else None,
        "title": html_mod.unescape(re.sub(r'<[^>]+>', ' ', title.group(1))).strip() if title else None,
        "h1": html_mod.unescape(re.sub(r'<[^>]+>', ' ', h1.group(1))).strip() if h1 else None,
        "og_title": _meta(text, "og:title"), "og_image": _meta(text, "og:image"),
        "og_price": _meta(text, "product:price:amount") or _meta(text, "og:price:amount"),
        "og_currency": _meta(text, "product:price:currency") or _meta(text, "og:price:currency"),
        "products": products, "selected_variants": _selected_variants(text)}

def _avail(v):
    s = str(v or "").lower()
    if "instock" in s or s == "in_stock": return "in_stock"
    if "outofstock" in s or s == "out_of_stock" or "soldout" in s: return "out_of_stock"
    if "preorder" in s: return "preorder"
    return None

def _price(item):
    for k in ("price_sar", "price"):
        try:
            v = float(item.get(k))
            if v > 0: return v
        except (TypeError, ValueError): pass
    return None

def _img_key(url):
    if not url: return None
    p = unquote(urlparse(str(url)).path).lower()
    base = p.rstrip("/").split("/")[-1]
    base = re.sub(r'\.(png|jpe?g|webp|gif|avif)$', '', base)
    base = re.sub(r'(_|-)?\d{2,4}x\d{2,4}$', '', base)
    base = re.sub(r'\._[^.]*_$', '', base)  # أمازون _AC_UL320_ معدّل عرض لا هوية
    return base or p

def _url_id(url):
    """معرّف منتج من الرابط: أطول رقم/رمز في المسار (extra /p/100437781)."""
    path = unquote(urlparse(str(url or "")).path)
    nums = re.findall(r'\d{5,}', path)
    return nums[-1] if nums else None

def audit_display(displayed, evidence):
    """displayed: ما يعرضه قنّاص. evidence: extract_evidence لصفحة المتجر.
    يرجع {verdict: مطابق/محجوز, hard:[], soft:[], evidence_summary}"""
    hard, soft = [], []
    if evidence.get("status") not in (200, None):
        hard.append(f"صفحة المتجر رجعت {evidence.get('status')}")
    products = evidence.get("products") or []
    if not products:
        hard.append("لا دليل منتج JSON-LD في صفحة المتجر — هوية غير قابلة للإثبات")
    # رابط نهائي/تحويل لمنتج آخر
    req_id, fin_id = _url_id(evidence.get("requested_url")), _url_id(evidence.get("final_url"))
    if req_id and fin_id and req_id != fin_id:
        hard.append(f"الرابط يحوّل لمنتج آخر ({req_id} ← {fin_id})")
    if urlparse(str(evidence.get("final_url") or "")).netloc.lower() != \
       urlparse(str(evidence.get("requested_url") or "")).netloc.lower():
        hard.append("الرابط يحوّل لنطاق مختلف")
    # نصوص الهوية الموثوقة
    sel = evidence.get("selected_variants") or []
    sel_text = " ".join(str(s.get("value") or "") for s in sel)
    id_texts = [evidence.get("og_title"), evidence.get("title"), evidence.get("h1"),
                evidence.get("canonical"), evidence.get("final_url"), sel_text]
    for p in products:
        id_texts += [p.get("name"), p.get("color"), p.get("sku"), p.get("mpn"),
                     p.get("gtin"), p.get("image"), p.get("url")]
    id_text = " ".join(str(x or "") for x in id_texts)
    d_title = str(displayed.get("title") or "")
    # تعارض صريح عنوان معروض × اسم JSON-LD/og
    for src_name, src in (("JSON-LD", products[0].get("name") if products else None),
                          ("og:title", evidence.get("og_title"))):
        if src:
            for c in conflicts(d_title, src):
                hard.append(f"{c} (معروض × {src_name})")
    # لون معروض يجب أن يثبت في الصفحة، وإلا غموض variant
    d_colors = colors_of(d_title + " " + str(displayed.get("color") or ""))
    e_colors = colors_of(id_text)
    if d_colors and not (d_colors & e_colors):
        hard.append(f"لون معروض {sorted(d_colors)} غير مثبت في صفحة المتجر "
                    f"(الصفحة: {sorted(e_colors) or 'بلا لون'}) — غموض variant")
    elif d_colors and e_colors and not d_colors <= e_colors:
        hard.append(f"لون معروض {sorted(d_colors)} لا يطابق صفحة المتجر {sorted(e_colors)}")
    # خيار اللون المختار فعليًا حجة أقوى من اسم صورة أو عنوان عام
    sel_color_values = [str(s.get("value") or "") for s in sel
                        if str(s.get("attribute") or "").lower() == "color"]
    sel_colors = colors_of(" ".join(sel_color_values))
    if d_colors and sel_colors and not d_colors <= sel_colors:
        hard.append(f"لون معروض {sorted(d_colors)} × خيار مختار في المتجر {sorted(sel_colors)}")
    if sel_colors and not sel_colors <= d_colors and not (
            displayed.get("category") == "pc parts" and
            re.search(r"motherboard|mainboard", normalize(d_title))):
        hard.append(f"لون الجسم المختار في المتجر {sorted(sel_colors)} غير مذكور في العرض — الزائر لا يعرف أي لون سيفتح")
    # سعة/تردد/اتصال معروضة بلا إثبات
    da, ea = extract_attrs(d_title), extract_attrs(id_text)
    for key, label in (("capacity", "سعة"), ("hz", "تردد")):
        if da[key] and ea[key] and not (da[key] & ea[key]):
            hard.append(f"تعارض {label}: معروض {sorted(da[key])} × صفحة {sorted(ea[key])}")
        elif da[key] and not ea[key]:
            soft.append(f"{label} معروضة {sorted(da[key])} غير مذكورة في أدلة الصفحة")
    if da["wired"] and ea["wired"] and da["wired"] != ea["wired"]:
        hard.append(f"تعارض اتصال: معروض {da['wired']} × صفحة {ea['wired']}")
    # موديل معروض يجب أن يظهر في أدلة الصفحة
    d_models = set(distinctive_model_tokens(d_title))
    e_norm = normalize(id_text).replace(" ", "")
    missing = [m for m in d_models if m.replace("-", "") not in e_norm.replace("-", "")]
    if d_models and len(missing) == len(d_models):
        hard.append(f"رموز موديل معروضة {sorted(d_models)} غائبة عن صفحة المتجر — منتج آخر؟")
    elif missing:
        soft.append(f"بعض رموز الموديل غير مثبتة في الصفحة: {sorted(missing)}")
    # معرّفات
    for key in ("sku", "mpn", "gtin"):
        dv = str(displayed.get(key) or "").strip().lower()
        evs = {str(p.get(key) or "").strip().lower() for p in products if p.get(key)}
        if dv and evs and dv not in evs:
            hard.append(f"{key.upper()} معروض {dv} × صفحة {sorted(evs)}")
    # سعر/عملة/توفر: عرض واحد واضح أو غموض
    offers = [o for p in products for o in p.get("offers", [])]
    prices = sorted({o["price"] for o in offers if o.get("price")})
    ranges = [(o["low"], o["high"]) for o in offers if o.get("low") and o.get("high") and o["low"] != o["high"]]
    d_price, d_cur = _price(displayed), str(displayed.get("currency") or "").upper()
    if ranges:
        hard.append(f"سعر صفحة المتجر نطاق variant {ranges} — لا سعر واحد مؤكد للمعروض")
    if not prices and not evidence.get("og_price"):
        hard.append("لا سعر في أدلة صفحة المتجر")
    elif d_price is not None and prices:
        if not any(abs(d_price - p) <= 0.01 for p in prices):
            curs0 = {str(o.get("currency") or "").upper() for o in offers if o.get("currency")}
            # كازا سوق: JSON-LD بالدينار البحريني والمعروض محوّل للريال (~9.95)
            converted = curs0 == {"BHD"} and any(8.8 <= d_price / p <= 9.4 for p in prices if p)
            if converted:
                soft.append("سعر الصفحة BHD والمعروض SAR محوّل بنسبة معقولة")
            elif d_cur in ("SAR", "") or displayed.get("price") == d_price:
                hard.append(f"سعر معروض {d_price} × سعر صفحة المتجر {prices}")
        elif len(prices) > 1:
            hard.append(f"صفحة المتجر فيها أسعار variant متعددة {prices} — أيّها للمعروض غير مؤكد")
    curs = {str(o.get("currency") or "").upper() for o in offers if o.get("currency")}
    if d_cur and curs and d_cur not in curs and not (d_cur == "SAR" and curs == {"BHD"}):
        hard.append(f"عملة معروضة {d_cur} × صفحة {sorted(curs)}")
    d_av = _avail(displayed.get("availability"))
    e_avs = {_avail(o.get("availability")) for o in offers} - {None}
    if d_av and e_avs and d_av not in e_avs:
        hard.append(f"توفر معروض {d_av} × صفحة {sorted(e_avs)}")
    # صورة
    d_img, e_imgs = _img_key(displayed.get("image")), \
        {_img_key(p.get("image")) for p in products if p.get("image")} | \
        ({_img_key(evidence.get("og_image"))} if evidence.get("og_image") else set())
    if d_img and e_imgs and d_img not in e_imgs:
        # اختلاف اسم ملف كامل = صورة variant/منتج آخر محتملة
        if not any(d_img[:12] and d_img[:12] in (e or "") for e in e_imgs):
            soft.append(f"اسم ملف صورة مختلف ({d_img}) × صفحة {sorted(e_imgs)} — لا يحجز وحده")
    elif not displayed.get("image"):
        soft.append("بلا صورة معروضة")
    # غموض variant بنيوي
    names = {normalize(p.get("name")) for p in products if p.get("name")}
    skus = {str(p.get("sku")) for p in products if p.get("sku")}
    if len(names) > 1 or len(skus) > 1:
        hard.append(f"صفحة المتجر تعلن منتجات/variants متعددة (أسماء {len(names)}، SKU {len(skus)})")
    if any(p.get("has_variant") for p in products) and not sel:
        soft.append("منتج له variants بلا خيار مختار مثبت في HTML")
    for s in sel:
        if s.get("ambiguous"):
            hard.append(f"قائمة variant بلا اختيار محدد: {s.get('options')}")
    verdict = "محجوز" if hard else "مطابق"
    return {"verdict": verdict, "hard": hard, "soft": soft,
            "evidence": {"final_url": evidence.get("final_url"),
                         "canonical": evidence.get("canonical"),
                         "og_title": evidence.get("og_title"),
                         "jsonld_name": products[0].get("name") if products else None,
                         "prices": prices, "currencies": sorted(curs),
                         "availability": sorted(e_avs),
                         "selected_variants": sel,
                         "colors_page": sorted(e_colors), "colors_displayed": sorted(d_colors)}}

def audit_page(displayed, body, requested_url, final_url=None, status=200):
    return audit_display(displayed, extract_evidence(body, requested_url, final_url, status))
