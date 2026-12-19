#!/usr/bin/env python3
"""منظومة مقارنة قنّاص — نفس مستوى أدوات السحب.

فهرس هوية (GTIN/SKU/MPN/موديل+ماركة+لون+إصدار)، مرشحون سريعون من
الكتالوج كله، بوابة قبول/مراجعة/رفض بتعارض لون/إصدار/سعة/تردد/اتصال/
حزمة/منطقة، إعادة حساب أرخص/توفير مع ضريبة وشحن معلنين، كشف مقارنات
مكررة/منقلبة الأرخص/عروض قديمة أو مخالفة لمنتجها في الكتالوج.

قاعدة: لا مقارنة تُضاف إلا مؤكدة بأدلة (معرّف مشترك أو موديل مميز +
ماركة + لون/إصدار متطابقان صراحة + بلا أي تعارض). الغياب ليس تطابقًا
في اللون والإصدار عند الإضافة الجديدة.
"""
from __future__ import annotations
import hashlib, re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from identity_audit import colors_of
from model_index import (ModelIndex, conflicts, core_words, distinctive_model_tokens,
                         extract_attrs, normalize, tokens)

BUNDLE_REGION = re.compile(
    r"\b(bundle|combo|oem|refurbished|renewed|open ?box|japan(?:ese)? version|"
    r"chinese version|china version|region|imported|global version)\b|"
    r"حزمة|طقم|كومبو|مجدد|مستعمل|نسخة يابانية|نسخة صينية|مستورد", re.I)
ACCESSORY = re.compile(r"\b(case|cover|holder|mount|cable|adapter|charger|"
    r"replacement|spare|ear ?pads?|skin|sticker|bag|sleeve)\b|"
    r"غطاء|حامل|كيبل|شاحن|قطعة غيار", re.I)

def price_of(p):
    for k in ("price_sar", "price"):
        try:
            v = float(p.get(k))
            if v > 0: return v
        except (TypeError, ValueError): pass
    return None

def delivered_cost(p):
    """تكلفة نهائية معلنة فقط: سعر + شحن معروف. ضريبة غير شاملة بلا مبلغ
    معلوم = غير قابلة للحساب النهائي (تُعلن ولا تُخترع)."""
    price = price_of(p)
    if price is None: return None, ["سعر مفقود"]
    notes, total = [], price
    ship = p.get("shipping_sar")
    if ship is not None:
        try: total += float(ship)
        except (TypeError, ValueError): notes.append("شحن غير رقمي")
    elif p.get("store") in ("microless", "cazasouq", "aliexpress"):
        notes.append("شحن غير مؤكد — التكلفة قبل الشحن")
    if p.get("tax_included") is False:
        notes.append("غير شامل الضريبة — التكلفة قبل الضريبة")
    elif p.get("tax_included") is None:
        notes.append("شمول ضريبة غير مؤكد")
    return round(total, 2), notes

def fingerprint(p):
    """بصمة هوية: معرّفات أولًا ثم موديل+لون+إصدار+سعة+اتصال."""
    ids = [str(p.get(k)).strip().lower() for k in ("gtin", "mpn", "asin") if p.get(k)]
    a = extract_attrs(p.get("title", ""))
    core = "|".join([
        ",".join(sorted(distinctive_model_tokens(p.get("title", "")))),
        ",".join(sorted(colors_of(p.get("title", "")))),
        ",".join(sorted(a["version"])), ",".join(sorted(a["capacity"])),
        ",".join(sorted(a["hz"])), a["wired"] or ""])
    return {"ids": ids, "core": core,
            "hash": hashlib.sha256(("|".join(ids) + "#" + core).encode()).hexdigest()[:16]}


BRAND_ALIASES = {
 "لوجيتك":"logitech","لوجتيك":"logitech","ريزر":"razer","سوني":"sony",
 "هايبراكس":"hyperx","هايبر اكس":"hyperx","ستيلسيريز":"steelseries",
 "ستيل سيريس":"steelseries","ديل":"dell","دييل":"dell","اسوس":"asus",
 "سامسونج":"samsung","شاومي":"xiaomi","جيميون":"gameon","جيم اون":"gameon",
 "ساوندكور":"soundcore","سوندكور":"soundcore","ال جي":"lg","جي بي ال":"jbl",
 "اي او سي":"aoc","يوجرين":"ugreen","ريدراجون":"redragon","جيجابايت":"gigabyte",
 "كلرفل":"colorful","تويستد مايندز":"twistedminds","اكس بي جي":"xpg",
 "ايه اس يو اس":"asus","ام اس اي":"msi","كورسير":"corsair","انكر":"anker",
 "تيرتل بيتش":"turtlebeach","ليان لي":"lianli","كولر ماستر":"coolermaster",
 "اتاك شارك":"attackshark","كيكرون":"keychron","بينكيو":"benq","ايسر":"acer",
}
SUBBRAND = {"xpg":"adata","astro":"logitech","soundcore":"anker","rog":"asus",
            "aorus":"gigabyte","alienware":"dell","tuf":"asus","prime":"asus"}
def canonical_brand(p):
    """ماركة قانونية: تجاهل اسم المتجر في حقل brand، مرادفات عربية،
    ماركة فرعية = أمها، والعنوان يرجح عند تعارض الحقل."""
    store = normalize(p.get("store") or "").replace(" ", "")
    raw = normalize(p.get("brand") or "")
    raw_nospace = raw.replace(" ", "")
    cand = None
    if raw and raw_nospace != store and raw_nospace not in ("infiniarc",):
        cand = BRAND_ALIASES.get(raw) or raw_nospace
    title = normalize(p.get("title") or "")
    # حتمي بين العمليات: الأسبق ظهورًا في العنوان يفوز، ثم الأطول، ثم أبجديًا.
    # (قبلًا hit[0] من set فتذبذب الاختيار مع hash randomization.)
    # مرادف عربي ككلمة/عبارة كاملة فقط («موديل» ليست «ديل»)
    padded = f" {title} "
    ar_hits = [(padded.find(f" {ar} "), -len(ar), en)
               for ar, en in BRAND_ALIASES.items() if f" {ar} " in padded]
    title_brand = min(ar_hits)[2] if ar_hits else None
    if not title_brand:
        known = ("logitech","razer","sony","microsoft","nintendo","hyperx",
                 "steelseries","corsair","asus","msi","samsung","lg","dell",
                 "jbl","soundcore","anker","redragon","keychron","astro",
                 "gigabyte","aoc","benq","koorui","acer","xiaomi","ugreen",
                 "gameon","xpg","adata","atk","devo","datazone","colorful",
                 "turtlebeach","lianli","coolermaster","twistedminds","zowie",
                 "glorious","pulsar","attackshark","nubwo","hp","lenovo","apple")
        nospace = title.replace(" ", "")
        head = nospace[:40]
        hit = []
        for w in known:
            if len(w) <= 3:  # lg/hp/msi: كلمة كاملة فقط، لا داخل كلمة أخرى
                m = re.search(rf"\b{w}\b", title)
                if m and len(title[:m.start()].replace(" ", "")) < 40:
                    hit.append((len(title[:m.start()].replace(" ", "")), -len(w), w))
            elif w in head:
                hit.append((head.find(w), -len(w), w))
        title_brand = min(hit)[2] if hit else None
    b = title_brand or cand
    if b: b = SUBBRAND.get(b, b)
    return b

def _norm_id(v):
    return re.sub(r"[^0-9a-z]", "", str(v or "").lower()).lstrip("0") or None

_GENERIC_ID = {"unknown", "default", "standard", "black", "white", "gaming",
               "product", "item", "none", "null", "na", "oem", "original"}
def decisive_id_keys(p):
    """مفاتيح معرّف حاسمة من sku/mpn/gtin (عبر الحقول): EAN مدفون في SKU
    (GK-<EAN>)، ومعرّف مصنّع طويل مميز (حروف+أرقام، ≥7، ≥4 رموز مختلفة).
    SKU عام/قصير/رقمي داخلي للمتجر ليس دليل هوية."""
    keys = set()
    for k in ("sku", "mpn", "gtin"):
        raw = str(p.get(k) or "")
        for run in re.findall(r"\d{12,14}", raw):
            keys.add("ean:" + (run.lstrip("0") or run))
        norm = _norm_id(raw)
        if (norm and len(norm) >= 7 and len(set(norm)) >= 4
                and any(c.isdigit() for c in norm)
                and any(c.isalpha() for c in norm)
                and norm not in _GENERIC_ID
                and not re.fullmatch(r"(?:sku|item|prod|product|ref)\d+", norm)):
            keys.add("id:" + norm)
    return keys

def pair_gate(a, b, require_explicit=True, existing=False):
    """بوابة زوج مقارنة. قبول = مؤكد بأدلة؛ مراجعة = مرشح ناقص إثبات؛
    رفض = تعارض صريح. require_explicit للإضافة الجديدة."""
    hard, soft, evidence, publish_soft = [], [], [], []
    if a.get("store") == b.get("store"):
        hard.append("نفس المتجر")
    if a.get("url") and a.get("url") == b.get("url"):
        hard.append("نفس الرابط")
    bundle_a, bundle_b = bool(BUNDLE_REGION.search(str(a.get("title","")))), bool(BUNDLE_REGION.search(str(b.get("title",""))))
    if bundle_a != bundle_b:
        hard.append("حزمة/OEM/مجدد/نسخة منطقة في طرف واحد")
    # فئة مختلفة = منتج مختلف (عدا كيابل/إكسسوارات متقاربة)
    ca_cat, cb_cat = a.get("category"), b.get("category")
    if ca_cat and cb_cat and ca_cat != cb_cat and {ca_cat, cb_cat} != {"cables", "accessories"}:
        hard.append(f"فئة مختلفة: {ca_cat} مقابل {cb_cat}")
    for p_ in (a, b):
        # كيبل/حامل في فئته هو المنتج نفسه لا ملحق؛ الرفض لملحق جهاز فقط
        if p_.get("category") in ("cables", "accessories", "pc parts"):
            continue
        tt = str(p_.get("title", "")).strip()
        if ACCESSORY.search(tt) and (ACCESSORY.match(tt) or
           re.search(r"\bfor\b[^,]{0,40}$", tt, re.I)):
            hard.append("إكسسوار/قطعة غيار في مقارنة جهاز")
    for c in conflicts(a.get("title", ""), b.get("title", "")):
        hard.append(c)
    ca = colors_of(str(a.get("title", "")) + " " + str(a.get("color") or ""))
    cb = colors_of(str(b.get("title", "")) + " " + str(b.get("color") or ""))
    color_soft = None
    if ca and cb and not (ca & cb):
        hard.append(f"تعارض لون: {sorted(ca)} مقابل {sorted(cb)}")
    elif ca and cb:
        evidence.append(f"لون متطابق {sorted(ca & cb)}")
        extra = (ca ^ cb) - {"carbon", "matte", "midnight", "starlight"}
        if extra:
            color_soft = f"لون ثانٍ في طرف واحد {sorted(extra)} — يحتاج تأكيد"
    elif require_explicit and (ca or cb):
        color_soft = f"لون مذكور في طرف واحد فقط ({sorted(ca)} × {sorted(cb)}) — غير مؤكد"
    elif require_explicit and not ca and not cb:
        color_soft = "لون غير مذكور في الطرفين — لا تأكيد لون للإضافة"
    aa, ab = extract_attrs(a.get("title", "")), extract_attrs(b.get("title", ""))
    for key, label in (("capacity", "سعة"), ("hz", "تردد"), ("inch", "حجم")):
        if aa[key] and ab[key] and aa[key] != ab[key]:
            hard.append(f"تعارض {label}: {sorted(aa[key])} مقابل {sorted(ab[key])}")
        elif aa[key] and ab[key]:
            evidence.append(f"{label} متطابق {sorted(aa[key])}")
    def vfam(vs, pat): return {v for v in vs if re.fullmatch(pat, v)}
    for pat, label in ((r"v\d+", "إصدار V"), (r"gen\d+", "جيل"),
                       (r"pro|max|plus|mini|lite|se", "فئة")):
        va, vb = vfam(aa["version"], pat), vfam(ab["version"], pat)
        if va and vb and va != vb:
            hard.append(f"تعارض {label}: {sorted(va)} مقابل {sorted(vb)}")
        elif va and vb:
            evidence.append(f"{label} متطابق {sorted(va)}")
    if aa["modes"] and ab["modes"] and not (aa["modes"] & ab["modes"]):
        hard.append(f"تعارض اتصال: {sorted(aa['modes'])} مقابل {sorted(ab['modes'])}")
    elif aa["modes"] and ab["modes"]:
        evidence.append(f"اتصال متطابق {sorted(aa['modes'] & ab['modes'])}")
    elif require_explicit and (aa["modes"] or ab["modes"]):
        soft.append("اتصال مذكور في طرف واحد فقط — غير مؤكد")
    # أدلة هوية
    shared_id = None
    for k in ("gtin", "mpn", "model", "asin"):
        va, vb = _norm_id(a.get(k)), _norm_id(b.get(k))
        if va and vb and va == vb:
            shared_id = f"{k.upper()} مشترك {va}"; evidence.append(shared_id)
        elif va and vb and va != vb and k in ("gtin", "mpn", "model"):
            soft.append(f"{k.upper()} مختلف بعد التطبيع: {va} مقابل {vb} — نسخة إقليمية؟")
    # معرّف حاسم عبر sku/mpn/gtin (EAN مدفون/SKU مصنّع مميز): يحسم غياب
    # اللون ويكفي دليل هوية، لكنه لا يلغي أي تعارض صريح أو soft آخر.
    decisive_id = decisive_id_keys(a) & decisive_id_keys(b)
    if decisive_id and not shared_id:
        evidence.append(f"معرّف حاسم مشترك {sorted(decisive_id)}")
    ma = set(distinctive_model_tokens(a.get("title", "")))
    mb = set(distinctive_model_tokens(b.get("title", "")))
    shared_model = ma & mb
    if shared_model: evidence.append(f"موديل مشترك {sorted(shared_model)}")
    elif ma and mb: hard.append(f"لا موديل مشترك: {sorted(ma)} مقابل {sorted(mb)}")
    ba, bb = canonical_brand(a), canonical_brand(b)
    if ba and bb and ba != bb:
        hard.append(f"تعارض ماركة: {ba} مقابل {bb}")
    elif ba and bb:
        evidence.append(f"ماركة متطابقة {ba}")
    elif require_explicit:
        soft.append("ماركة غير مثبتة في حقل الطرفين")
    wa, wb = core_words(a.get("title", "")), core_words(b.get("title", ""))
    arabic = lambda t: bool(re.search(r"[\u0600-\u06FF]", str(t)))
    if wa and wb and not (wa & wb) and arabic(a.get("title")) != arabic(b.get("title")) \
            and not (shared_model and ba and ba == bb):
        soft.append("اسم عربي × إنجليزي — لا تعارض اسم بلا دليل موديل/ماركة")
    elif wa and wb and not (wa & wb) and not shared_id and not decisive_id \
            and not shared_model:
        hard.append(f"اسم منتج مختلف: {sorted(wa)} مقابل {sorted(wb)}")
    elif wa and wb and not (wa & wb) and not (shared_model and ba and ba == bb):
        soft.append("اسم بلغة/صياغة مختلفة — الاعتماد على الموديل/المعرّف")
    elif wa & wb:
        evidence.append(f"اسم مشترك {sorted(wa & wb)}")
    pa, pb = price_of(a), price_of(b)
    if pa is None or pb is None:
        hard.append("سعر مفقود/صفري")
    else:
        ratio = max(pa, pb) / min(pa, pb)
        if ratio > 2.2:
            soft.append(f"فرق سعر كبير (نسبة {ratio:.2f}) — تدقيق سعر/variant لا رفض هوية")
        elif ratio > 1.8: soft.append(f"فرق سعر كبير (نسبة {ratio:.2f}) يحتاج تدقيق variant")
    for p in (a, b):
        if not str(p.get("url") or "").lower().startswith("https://"):
            hard.append("رابط غير HTTPS")
        if str(p.get("availability") or "").lower() in ("out_of_stock", "outofstock"):
            publish_soft.append(f"عرض {p.get('store')} غير متوفر")
    # لاحقة variant في طرف واحد (G502 X × G502، A50 X × A50 Gen5) = مراجعة
    suf_a = aa["suffix"] & {"hero","x","superlight","edge","ti","super","xt","core"}
    suf_b = ab["suffix"] & {"hero","x","superlight","edge","ti","super","xt","core"}
    if bool(suf_a) != bool(suf_b):
        soft.append(f"لاحقة variant في طرف واحد {sorted(suf_a)} × {sorted(suf_b)}")
    if aa["wifi"] != ab["wifi"] and a.get("category") == "pc parts":
        soft.append("WiFi مذكور في طرف واحد — نسخة لوحة مختلفة؟")
    for w in ("icue", "challenger", "elite", "ultra"):
        wa_ = bool(re.search(rf"\b{w}\b", normalize(a.get("title") or "")))
        wb_ = bool(re.search(rf"\b{w}\b", normalize(b.get("title") or "")))
        if wa_ != wb_:
            soft.append(f"كلمة نسخة {w} في طرف واحد")
    if aa["csm"] != ab["csm"]:
        soft.append("CSM في طرف واحد — نسخة مختلفة؟")
    # لون غائب يُحسم بمعرّف مصنّع مشترك (يرمز للvariant) أو فئة بلا
    # variant لون عمليًا (قطع داخلية) مع موديل+ماركة متطابقين
    if color_soft:
        # فقط لوحات أم (لا variant لون)؛ رام/كيس/مراوح لها ألوان حقيقية
        pc_no_color = (a.get("category") == b.get("category") == "pc parts"
                       and shared_model and ba and ba == bb
                       and all(re.search(r"motherboard|mainboard|لوحه", normalize(p.get("title") or ""))
                               for p in (a, b)))
        if shared_id or pc_no_color or (decisive_id and not (ca and cb)):
            evidence.append("غياب اللون محسوم بمعرّف/فئة بلا variant لون")
        else:
            soft.append(color_soft)
    if shared_id:
        soft = [x for x in soft if not x.startswith(("اتصال مذكور", "ماركة غير", "اسم عربي"))]
    # مسار اسم كلمي: ماركة+فئة+اسمان مميزان مشتركان (Arctis Nova, DualSense Edge)
    word_path = bool(ba and ba == bb and len(wa & wb) >= 2
                     and a.get("category") == b.get("category"))
    # اسم واحد قوي (DualSense/Dual Sense/دول سينس بعد التطبيع): ماركة+لون
    # متطابق تمامًا+فئة متطابقة+لا فرق إصدار/لاحقة/اتصال/اسم إضافي.
    strong_single = bool(
        ba and ba == bb and a.get("category")
        and a.get("category") == b.get("category")
        and wa == wb and len(wa) == 1 and len(next(iter(wa))) >= 7
        and ca and ca == cb
        and aa["version"] == ab["version"] and aa["suffix"] == ab["suffix"]
        and aa["modes"] == ab["modes"])
    if strong_single:
        evidence.append(f"اسم مميز واحد قوي {sorted(wa)} مع ماركة/لون/فئة")
    if hard: verdict = "رفض"
    elif soft or not (shared_id or decisive_id or shared_model
                      or word_path or strong_single):
        if not soft: soft.append("أدلة هوية غير كافية للتأكيد")
        verdict = "مراجعة"
    else: verdict = "قبول"
    # إزالة تكرار الأسباب مع حفظ الترتيب
    hard = list(dict.fromkeys(hard)); soft = list(dict.fromkeys(soft))
    return {"verdict": verdict, "hard": hard, "soft": soft,
            "publish_soft": publish_soft, "publishable": not publish_soft,
            "evidence": evidence,
            "fingerprint_a": fingerprint(a)["hash"], "fingerprint_b": fingerprint(b)["hash"]}

def recompute(match):
    """إعادة حساب أرخص/توفير من عروض المقارنة بتكلفة معلنة."""
    rows = []
    for o in match.get("offers", []):
        total, notes = delivered_cost(o)
        rows.append({"store": o.get("store"), "price_sar": price_of(o),
                     "delivered": total, "notes": notes})
    priced = [r for r in rows if r["delivered"] is not None]
    if len(priced) < 2:
        return {"ok": False, "rows": rows, "cheaper_store": None,
                "saving_sar": None, "saving_pct": None}
    priced.sort(key=lambda r: r["delivered"])
    saving = round(priced[-1]["delivered"] - priced[0]["delivered"], 2)
    return {"ok": True, "rows": rows, "cheaper_store": priced[0]["store"],
            "saving_sar": saving,
            "saving_pct": round(saving / priced[-1]["delivered"] * 100) if priced[-1]["delivered"] else 0}

def audit_existing(matches, products, stale_hours=24*14):
    """تدقيق مقارنات قائمة: تعارض عروض، أرخص منقلب، توفير خاطئ، مكررة،
    عرض مخالف لمنتجه في الكتالوج أو قديم."""
    by_key = {(p.get("store"), p.get("url")): p for p in products}
    seen_groups, issues = {}, []
    now = datetime.now(timezone.utc)
    for i, m in enumerate(matches):
        offers = m.get("offers", [])
        key = tuple(sorted((o.get("store"), o.get("url")) for o in offers))
        if key in seen_groups:
            issues.append({"match": m.get("name"), "level": "hard",
                           "issue": f"مقارنة مكررة تمامًا مع #{seen_groups[key]}"})
        seen_groups[key] = i
        stores = [o.get("store") for o in offers]
        if len(stores) != len(set(stores)):
            issues.append({"match": m.get("name"), "level": "hard",
                           "issue": "متجر مكرر داخل المقارنة"})
        for x in range(len(offers)):
            for y in range(x + 1, len(offers)):
                g = pair_gate(offers[x], offers[y], require_explicit=False, existing=True)
                for h in g["hard"]:
                    issues.append({"match": m.get("name"), "level": "hard", "issue": h})
        rc = recompute(m)
        if rc["ok"]:
            if m.get("cheaper_store") and m["cheaper_store"] != rc["cheaper_store"]:
                issues.append({"match": m.get("name"), "level": "hard",
                               "issue": f"أرخص منقلب: معلن {m['cheaper_store']} × محسوب {rc['cheaper_store']}"})
            if m.get("saving_sar") is not None and abs(float(m["saving_sar"]) - rc["saving_sar"]) > 0.01:
                issues.append({"match": m.get("name"), "level": "hard",
                               "issue": f"توفير خاطئ: معلن {m['saving_sar']} × محسوب {rc['saving_sar']}"})
        for o in offers:
            p = by_key.get((o.get("store"), o.get("url")))
            if not p:
                issues.append({"match": m.get("name"), "level": "soft",
                               "issue": f"عرض {o.get('store')} غير موجود في الكتالوج"})
                continue
            if price_of(o) is not None and price_of(p) is not None and \
               abs(price_of(o) - price_of(p)) > 0.01:
                issues.append({"match": m.get("name"), "level": "hard",
                               "issue": f"سعر عرض {o.get('store')} {price_of(o)} يخالف منتجه {price_of(p)}"})
            if colors_of(o.get("title", "")) and colors_of(p.get("title", "")) and \
               colors_of(o.get("title", "")) != colors_of(p.get("title", "")):
                issues.append({"match": m.get("name"), "level": "hard",
                               "issue": f"لون عرض {o.get('store')} يخالف منتجه في الكتالوج"})
            fetched = p.get("fetched_at")
            if fetched:
                try:
                    dt = datetime.fromisoformat(str(fetched).replace("Z", "+00:00"))
                    if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                    age = (now - dt).total_seconds() / 3600
                    if age > stale_hours:
                        issues.append({"match": m.get("name"), "level": "soft",
                                       "issue": f"عرض {o.get('store')} قديم ({age/24:.0f} يوم)"})
                except Exception:
                    pass
    counts = Counter(x["level"] for x in issues)
    return {"matches": len(matches), "issues": issues,
            "hard": counts.get("hard", 0), "soft": counts.get("soft", 0)}

def find_candidates(products, existing_matches, limit_per_product=5):
    """مرشحون سريعون بالفهرس ثم بوابة صارمة. يستبعد أزواجًا في مقارنة
    قائمة أصلًا. يرجع قبول/مراجعة مرتبين بالأدلة."""
    index = ModelIndex(products)
    existing_pairs = set()
    for m in existing_matches:
        urls = [(o.get("store"), o.get("url")) for o in m.get("offers", [])]
        for x in range(len(urls)):
            for y in range(x + 1, len(urls)):
                existing_pairs.add(tuple(sorted((urls[x], urls[y]))))
    seen, out = set(), []
    for p in products:
        for hit in index.lookup(p, limit=limit_per_product):
            q = hit["product"]
            pair = tuple(sorted(((p.get("store"), p.get("url")), (q.get("store"), q.get("url")))))
            if pair in seen or pair in existing_pairs: continue
            seen.add(pair)
            g = pair_gate(p, q, require_explicit=True)
            if g["verdict"] == "رفض": continue
            out.append({"a": {"store": p.get("store"), "title": p.get("title"),
                              "price_sar": price_of(p), "url": p.get("url")},
                        "b": {"store": q.get("store"), "title": q.get("title"),
                              "price_sar": price_of(q), "url": q.get("url")},
                        "gate": g, "index_score": hit["score"], "why": hit["why"]})
    out.sort(key=lambda x: (x["gate"]["verdict"] != "قبول", -len(x["gate"]["evidence"]),
                            -x["index_score"]))
    counts = Counter(x["gate"]["verdict"] for x in out)
    return {"candidates": out, "counts": dict(counts), "pairs_checked": len(seen)}
