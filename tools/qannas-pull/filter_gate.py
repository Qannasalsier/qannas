#!/usr/bin/env python3
"""بوابة دقة: قبول / مراجعة / رفض بأسباب صريحة لكل منتج مسحوب.

قواعد صارمة (رفض): سعر مفقود/صفري، رابط غير HTTPS، سعر مستخدم
جديد، تعارض موديل/لون/إصدار مع مرجع، سعر خارج نطاق مرجعه، تكرار
تام، إكسسوار في فئة جهاز. قواعد لينة (مراجعة): صورة مفقودة، بائع
ضعيف/مجهول، خصم عميق، مبيعات قليلة، شحن/ضريبة/عملة غير مؤكدة،
سعر شاذ عن وسيط فئته، حزمة/OEM/نسخة منطقة، بيانات قديمة.
كل عيب يفلت لاحقًا يتحول لحالة تدريب في TRAINING.md واختبار مزروع.
"""
from __future__ import annotations
import re, statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from model_index import conflicts, normalize, distinctive_model_tokens, core_words
try:
    from identity_audit import audit_display
except Exception:
    audit_display = None

ACCESSORY = re.compile(r"\b(case|cover|stand|holder|mount|cable|adapter|charger|"
  r"replacement|spare|ear ?pads?|keycaps?|skin|sticker|bag|sleeve|dock)\b|"
  r"غطاء|حامل|كيبل|شاحن|قطعة غيار|وسادات|حقيبة", re.I)
MAIN_CATEGORIES = {"headsets","keyboards","mice","monitors","controllers",
  "consoles","chairs","سماعات","كيبورد","ماوس","شاشات","يد تحكم","أجهزة","كراسي"}
BUNDLE = re.compile(r"\b(bundle|combo|oem|refurbished|renewed|open ?box|"
  r"japan version|chinese version|region)\b|حزمة|مجدد|مستعمل", re.I)
NEW_USER = re.compile(r"new.?user|welcome (deal|price)|first.?order|"
  r"مستخدم جديد|أول طلب", re.I)
CROSS_BORDER = {"microless","cazasouq","aliexpress"}
KNOWN_TAX = {"amazon":True,"la3eb":True,"kanaa":True,"extra":True,
  "infiniarc":True,"feeh":True,"noon":True,"microless":False,
  "cazasouq":False,"aliexpress":False}

def _price(item):
    for k in ("price_sar","price"):
        try:
            v = float(item.get(k))
            if v > 0: return v
        except (TypeError, ValueError): pass
    return None

class FilterGate:
    def __init__(self, catalog=(), reference=None):
        self.catalog = list(catalog)
        self.reference = reference  # منتج مرجعي للمقارنة (اختياري)
        self.seen_urls, self.seen_titles = Counter(), Counter()
        for p in self.catalog:
            if p.get("url"): self.seen_urls[(p.get("store"), p["url"])] += 1
        by_cat = defaultdict(list)
        for p in self.catalog:
            v = _price(p)
            if v and p.get("category"): by_cat[p["category"]].append(v)
        self.median = {c: statistics.median(v) for c, v in by_cat.items() if len(v) >= 8}

    def judge(self, item, reference=None, page_evidence=None, displayed=None):
        ref = reference or self.reference
        hard, soft, score = [], [], 100
        title = str(item.get("title") or "").strip()
        price = _price(item)
        if len(title) < 8: hard.append("عنوان مفقود/قصير جدًا")
        if price is None: hard.append("سعر مفقود أو صفري")
        url = str(item.get("url") or "")
        if not url.lower().startswith("https://"): hard.append("رابط غير HTTPS أو مفقود")
        basis = " ".join(str(item.get(k) or "") for k in
                         ("price_basis","price_note","title","badge"))
        if item.get("new_user_price") or NEW_USER.search(basis):
            hard.append("سعر مستخدم جديد/أول طلب — لا يعرض كسعر عام")
        cat = str(item.get("category") or "")
        if ACCESSORY.search(title) and cat in MAIN_CATEGORIES:
            hard.append("إكسسوار/قطعة غيار في فئة جهاز رئيسي")
        if self.seen_urls.get((item.get("store"), url), 0) > 1:
            hard.append("رابط مكرر في الكتالوج")
        if ref:
            for c in conflicts(title, ref.get("title","")):
                hard.append(c)
            rp = _price(ref)
            if price and rp:
                ratio = price / rp
                if ratio > 2.2 or ratio < 0.4:
                    hard.append(f"سعر خارج نطاق المرجع (نسبة {ratio:.2f})")
            rm, im = set(distinctive_model_tokens(ref.get("title",""))), set(distinctive_model_tokens(title))
            if rm and im and not (rm & im):
                hard.append("لا رمز موديل مشترك مع المرجع")
            rc, ic = core_words(ref.get("title","")), core_words(title)
            if rc and ic and not (rc & ic):
                hard.append(f"اسم منتج مختلف عن المرجع ({sorted(ic)} مقابل {sorted(rc)})")
        # هوية العرض: ما سيعرضه قنّاص × ما تفتحه صفحة المتجر فعلًا.
        # تعارض لون/سعر/منتج أو غموض variant = رفض/حجز، لا قبول.
        if page_evidence is not None and audit_display is not None:
            ia = audit_display(displayed or item, page_evidence)
            for h in ia["hard"]: hard.append("هوية عرض: " + h)
            for x in ia["soft"]: soft.append("هوية عرض: " + x); score -= 10
        # لينة
        if not item.get("image"): soft.append("صورة مفقودة"); score -= 10
        rating = item.get("rating")
        if rating is not None:
            try:
                if float(rating) < 3.8: soft.append(f"تقييم بائع ضعيف ({rating})"); score -= 25
            except (TypeError, ValueError): soft.append("تقييم غير رقمي"); score -= 10
        elif item.get("store") in ("amazon","aliexpress"):
            soft.append("تقييم بائع مجهول"); score -= 10
        disc = item.get("discount_pct")
        try:
            if disc is not None and float(disc) > 70:
                soft.append(f"خصم عميق مشبوه ({disc}%)"); score -= 20
        except (TypeError, ValueError): pass
        sales = item.get("sales_30d", item.get("sales"))
        try:
            if sales is not None and float(sales) < 50:
                soft.append(f"مبيعات قليلة ({sales})"); score -= 10
        except (TypeError, ValueError): pass
        cur = str(item.get("currency") or "").upper()
        if not cur: soft.append("عملة غير مؤكدة"); score -= 15
        elif cur not in ("SAR","USD"): soft.append(f"عملة غير متوقعة ({cur})"); score -= 15
        store = item.get("store")
        if store in CROSS_BORDER and item.get("tax_included") is not False:
            soft.append("ضريبة متجر عابر للحدود غير مؤكدة كغير شاملة"); score -= 10
        if store in KNOWN_TAX and item.get("tax_included") is not None \
                and item["tax_included"] != KNOWN_TAX[store]:
            soft.append("شمول ضريبة يخالف المدقق لهذا المتجر"); score -= 15
        if item.get("shipping_sar") is None and store in CROSS_BORDER:
            soft.append("شحن غير مؤكد"); score -= 10
        if BUNDLE.search(title): soft.append("حزمة/OEM/مجدد/نسخة منطقة"); score -= 20
        med = self.median.get(cat)
        if med and price and (price > med * 4 or price < med / 4):
            soft.append(f"سعر شاذ عن وسيط فئته (وسيط {med:.0f})"); score -= 20
        fetched = item.get("fetched_at")
        if fetched:
            try:
                dt = datetime.fromisoformat(str(fetched).replace("Z","+00:00"))
                if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - dt).total_seconds() / 3600
                if age > 72: soft.append(f"بيانات قديمة ({age:.0f} ساعة)"); score -= 15
            except Exception:
                soft.append("تاريخ جلب غير صالح"); score -= 10
        if not (item.get("gtin") or item.get("sku") or item.get("mpn") or item.get("asin")):
            soft.append("بلا معرّف موديل (GTIN/SKU)"); score -= 5
        if hard: verdict = "رفض"
        elif soft or score < 90: verdict = "مراجعة"
        else: verdict = "قبول"
        return {"verdict": verdict, "score": max(score, 0),
                "hard": hard, "soft": soft, "item": item}

    def judge_many(self, items, references=None):
        refs = references or {}
        out = [self.judge(it, refs.get(it.get("url"))) for it in items]
        counts = Counter(r["verdict"] for r in out)
        reasons = Counter(r for x in out for r in x["hard"] + x["soft"])
        return {"results": out, "counts": dict(counts),
                "top_reasons": reasons.most_common(15),
                "accepted": [r["item"] for r in out if r["verdict"] == "قبول"],
                "review": [r for r in out if r["verdict"] == "مراجعة"],
                "rejected": [r for r in out if r["verdict"] == "رفض"]}
