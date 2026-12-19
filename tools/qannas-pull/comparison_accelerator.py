#!/usr/bin/env python3
"""مسرّع زيادة مقارنات قنّاص — مرشحون أكثر، أسرع، بلا إعادة فحص.

المشكلة في الطريق القديم (comparison_tools.find_candidates):
- ModelIndex.lookup يقتطع عند 5 مرشحين لكل منتج، فتضيع أزواج صحيحة.
- لا يرى GTIN المدفون داخل SKU (كازا سوق SKU = EAN، لاعب GK-<EAN>)،
  ولا MPN بترقيم مختلف (RZ04-0324… × RZ040324…)، ولا منتجات بلا رمز
  موديل في العنوان (DualSense/Kraken — اسم مميز فقط).
- pair_gate يعيد استخراج كل شيء لكل زوج (0.59ms/زوج × 1.77M زوج
  عبر المتاجر ≈ 1047 ثانية مسحًا كاملًا على كتالوج 2075).

هذه الأداة:
1. تستخرج خصائص كل منتج مرة واحدة وتبني فهارس مقلوبة:
   GTIN(مطبّع 14) / MPN / SKU(مطبّع بلا ترقيم) / ASIN / EAN مدفون في
   SKU أو MPN / رموز موديل (عنوان + SKU) / كلمات اسم نادرة.
2. تولّد الأزواج من الدلاء فقط (لا مسح O(n²))، وتمرّرها على مصفاة
   رخيصة هي مرآة دقيقة لقواعد الرفض الصلبة في pair_gate محسوبة من
   الخصائص الجاهزة — ما ترفضه المصفاة يرفضه pair_gate حتمًا
   (مُتحقق في الاختبارات)، فلا يُستدعى pair_gate إلا للناجين،
   ويبقى هو الحكم النهائي بلا أي تعديل عليه.
3. ترتّب بقائمة مراجعة قصيرة: قبول أولًا ثم مراجعة، بنقاط مفسّرة
   (قوة الدليل + التوفير + الفئة + التوفر) مع تفصيل النقاط.
4. ذاكرة JSON: قرارات بشرية (قبول/رفض/رُوجع) وبصمات منتجات وذاكرة
   نتائج pair_gate — الزوج غير المتغير لا يُعاد فحصه؛ تغيّر عنوان/
   سعر/توفر أي طرف يفتحه من جديد.
5. تحقق اختياري بجلب صفحات متوازٍ مهذب (--verify N): توازٍ محدود،
   طلب واحد لكل نطاق في اللحظة، فاصل أدنى بين طلبات النطاق، وتوقف
   فوري عن النطاق عند 403/429 بلا إعادة محاولة، ثم identity_audit.

لا تعدّل بيانات الموقع ولا pair_gate؛ المخرجات JSON/Markdown فقط.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from comparison_tools import ACCESSORY, BUNDLE_REGION, canonical_brand, fingerprint, pair_gate, price_of
from identity_audit import audit_page, colors_of
from model_index import core_words, distinctive_model_tokens, extract_attrs, normalize

# كلمات اسم شائعة لا تميّز منتجًا حتى لو قلّ تكرارها نسبيًا
NAME_STOP = {
    "rgb", "usb", "wifi", "wireless", "wired", "gaming", "mechanical",
    "switch", "switches", "keyboard", "mouse", "headset", "monitor",
    "controller", "chair", "cable", "adapter", "charger", "black",
    "white", "edition", "series", "pro", "max", "ultra", "plus",
    "mini", "lite", "rgbw", "led", "ips", "fhd", "qhd", "uhd",
}
# رموز تقنية عامة ليست موديل منتج (جيل ذاكرة/مقبس/منصة)
MODEL_STOP = {"ddr3", "ddr4", "ddr5", "am4", "am5", "lga1700", "lga1851",
              "pcie", "nvme", "sata", "hdmi", "usbc", "typec"}
CATEGORY_WEIGHT = {
    "controller": 20, "gaming headset": 20, "gaming mouse": 20,
    "gaming keyboard": 20, "gaming monitor": 20, "pc parts": 14,
    "gaming chair": 10, "accessories": 4, "cables": 2,
}
EVIDENCE_WEIGHT = {"gtin": 120, "mpn": 90, "ean_embedded": 85, "sku": 80,
                   "asin": 70, "model": 0, "sku_model": 0, "name": 0}  # model/name بالندرة

_BRAND_AR = {"لوجيتك": "logitech", "لوجتيك": "logitech", "ريزر": "razer",
             "سوني": "sony", "هايبراكس": "hyperx", "هايبر اكس": "hyperx",
             "ستيلسيريز": "steelseries", "ستيل سيريس": "steelseries",
             "ديل": "dell", "اسوس": "asus", "سامسونج": "samsung",
             "شاومي": "xiaomi", "جيميون": "gameon", "ساوندكور": "soundcore",
             "سوندكور": "soundcore"}
_KNOWN_BRANDS = {"logitech", "razer", "sony", "microsoft", "nintendo", "hyperx",
                 "steelseries", "corsair", "asus", "msi", "samsung", "lg", "dell",
                 "jbl", "soundcore", "anker", "redragon", "keychron", "astro",
                 "gigabyte", "aoc", "benq", "koorui", "acer", "xiaomi", "ugreen"}


def _brand_of(p):
    """مرآة brand_of داخل pair_gate حرفيًا (للمصفاة فقط)."""
    raw = normalize(p.get("brand") or "")
    if raw in _BRAND_AR:
        return _BRAND_AR[raw]
    if raw:
        return raw.split()[0]
    title = normalize(p.get("title") or "")
    for ar, en in _BRAND_AR.items():
        if ar in title:
            return en
    hit = [w for w in title.split() if w in _KNOWN_BRANDS]
    return hit[0] if hit else None


def _alnum(v):
    return re.sub(r"[^0-9a-z]", "", str(v or "").lower())


def _gtin14(v):
    d = re.sub(r"\D", "", str(v or ""))
    return d.zfill(14) if 8 <= len(d) <= 14 else None


def _embedded_eans(p):
    out = set()
    for k in ("sku", "mpn", "gtin"):
        for run in re.findall(r"\d{12,13}", str(p.get(k) or "")):
            out.add(run.zfill(14))
    return out


def product_hash(p):
    """بصمة كل ما يؤثر في حكم pair_gate — تغيّرها يعيد فتح الزوج."""
    subset = {k: p.get(k) for k in
              ("store", "url", "title", "brand", "gtin", "mpn", "asin",
               "price_sar", "price", "availability", "category")}
    raw = json.dumps(subset, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def pair_id(a, b):
    ka = f"{a.get('store')}|{a.get('url')}"
    kb = f"{b.get('store')}|{b.get('url')}"
    return hashlib.sha256("|".join(sorted((ka, kb))).encode()).hexdigest()[:20]


_SPEC_FAMILIES = (
    ("cat", r"\bcat\s?(\d)\b"), ("mhz", r"\b(\d{3,5})\s?mhz\b"),
    ("ghz", r"\b(\d(?:\.\d+)?)\s?ghz\b"), ("dpi", r"\b(\d{3,6})\s?dpi\b"),
    ("cl", r"\bcl\s?(\d{2})\b"), ("wifi", r"\bwi\s?fi\s?(\d)\b"),
    ("usb", r"\busb\s?(\d(?:\.\d)?)\b"),
    ("bluetooth", r"\bbluetooth\s?(\d(?:\.\d)?)\b"),
    ("watt", r"\b(\d{3,4})\s?w\b"), ("length_m", r"\b(\d+(?:\.\d+)?)\s?m\b"),
    ("pcie", r"\bpcie\s?(?:gen\s?)?(\d)\b"),
    ("cores", r"\b(\d{1,2})[ -]?cores?\b"),
    ("threads", r"\b(\d{1,2})[ -]?threads?\b"),
)


def _spec_signature(title_norm):
    """مواصفات رقمية قد تميّز variant (Cat6×Cat7، 3200×3600MHz).
    pair_gate لا يراها؛ المسرّع يعلّمها ويُنزل الأولوية ولا يرفض."""
    return {label: set(re.findall(pat, title_norm))
            for label, pat in _SPEC_FAMILIES}


_PLATFORM_TOKEN = re.compile(
    r"^(?:[abhxz]\d{3}[a-z]?|(?:rtx|gtx|rx)\d{3,4}(?:ti|super)?|"
    r"lga\d+|am\d|ddr\d)$")


def spec_flags(a, b):
    flags = []
    for label, va in a.specs.items():
        vb = b.specs.get(label) or set()
        if va and vb and not (va & vb):
            flags.append(f"مواصفة مختلفة {label}: {sorted(va)} × {sorted(vb)}")
    # لاحقة إصدار بعد موديل مشترك في طرف واحد (A50 × A50 X)
    for m in a.models & b.models:
        pat = rf"\b{re.escape(m)}\s+(x|xl|ultra|ti|super)\b"
        if bool(re.search(pat, a.title_norm)) != bool(re.search(pat, b.title_norm)):
            flags.append(f"لاحقة إصدار محتملة بعد {m} في طرف واحد")
    return flags


class Features:
    """خصائص منتج محسوبة مرة واحدة (بدل إعادة الاستخراج لكل زوج)."""
    __slots__ = ("i", "p", "store", "url", "title", "price", "category",
                 "gtin14", "mpn_norm", "sku_norm", "asin", "eans", "models",
                 "sku_models", "core", "colors", "attrs", "brand", "bundle",
                 "accessory", "raw_ids", "arabic", "hash", "in_match",
                 "models_raw", "specs", "title_norm", "brand_words")

    def __init__(self, i, p):
        self.i, self.p = i, p
        self.store, self.url = p.get("store"), p.get("url")
        self.title = str(p.get("title") or "")
        self.price = price_of(p)
        self.category = str(p.get("category") or "").strip().lower()
        self.gtin14 = _gtin14(p.get("gtin"))
        self.mpn_norm = _alnum(p.get("mpn")) or None
        self.sku_norm = _alnum(p.get("sku")) or None
        self.asin = _alnum(p.get("asin")) or None
        self.eans = _embedded_eans(p)
        self.models_raw = set(distinctive_model_tokens(self.title))
        self.models = {t for t in self.models_raw
                       if t not in MODEL_STOP and not t.startswith("u00")}
        self.title_norm = normalize(self.title)
        self.specs = _spec_signature(self.title_norm)
        sku_text = re.sub(r"[^0-9A-Za-z]+", " ", str(p.get("sku") or ""))
        self.sku_models = {t for t in distinctive_model_tokens(sku_text)
                           if t not in MODEL_STOP} - self.models
        self.core = core_words(self.title)
        self.colors = colors_of(self.title)
        self.attrs = extract_attrs(self.title)
        self.brand = canonical_brand(p)
        self.brand_words = set(normalize(p.get("brand") or "").split())
        self.bundle = bool(BUNDLE_REGION.search(self.title))
        tt = self.title.strip()
        self.accessory = bool(self.category not in ("cables", "accessories", "pc parts")
            and ACCESSORY.search(tt) and (
            ACCESSORY.match(tt) or re.search(r"\bfor\b[^,]{0,40}$", tt, re.I)))
        self.raw_ids = {k: str(p.get(k) or "").strip().lower()
                        for k in ("gtin", "mpn", "asin")}
        self.arabic = bool(re.search(r"[\u0600-\u06FF]", self.title))
        self.hash = product_hash(p)
        self.in_match = False


def prefilter_reject(a: Features, b: Features):
    """سبب رفض صلب أو None. كل قاعدة هنا مرآة لقاعدة hard في pair_gate،
    فالرفض هنا ⇒ رفض هناك؛ العكس غير لازم (pair_gate يحكم على الناجين)."""
    if a.store == b.store:
        return "نفس المتجر"
    if a.url and a.url == b.url:
        return "نفس الرابط"
    if a.bundle != b.bundle:
        return "حزمة/OEM/مجدد/نسخة منطقة في طرف واحد"
    if a.accessory or b.accessory:
        return "إكسسوار/قطعة غيار في مقارنة جهاز"
    # conflicts() من الخصائص الجاهزة
    aa, ab = a.attrs, b.attrs
    for key, label in (("capacity", "سعة"), ("hz", "تردد"), ("inch", "حجم شاشة"),
                       ("mhz", "سرعة"), ("cat", "فئة كيبل"), ("ddr", "DDR"),
                       ("watt", "وات"), ("length", "طول")):
        if aa[key] and ab[key] and not (aa[key] & ab[key]):
            return f"تعارض {label}"
    if aa["modes"] and ab["modes"] and not (aa["modes"] & ab["modes"]):
        return "تعارض اتصال"
    if a.colors and b.colors and not (a.colors & b.colors):
        return "تعارض لون"
    if a.category and b.category and a.category != b.category and \
            {a.category, b.category} != {"cables", "accessories"}:
        return "فئة مختلفة"
    for pat, label in ((r"v\d+", "إصدار V"), (r"gen\d+", "جيل"), (r"mk\d+", "Mk")):
        va = {v for v in aa["version"] if re.fullmatch(pat, v)}
        vb = {v for v in ab["version"] if re.fullmatch(pat, v)}
        if va and vb and va != vb:
            return f"تعارض {label}"
    # موديل العنوان كما يراه pair_gate (بلا استثناء MODEL_STOP)
    ma, mb = a.models_raw, b.models_raw
    if ma and mb and not (ma & mb):
        return "لا موديل مشترك"
    if a.brand and b.brand and a.brand != b.brand:
        return "تعارض ماركة"
    shared_id = any(a.raw_ids[k] and a.raw_ids[k] == b.raw_ids[k]
                    for k in ("gtin", "mpn", "asin"))
    if a.core and b.core and not (a.core & b.core) and \
            a.arabic == b.arabic and not shared_id and not (ma & mb):
        return "اسم منتج مختلف"
    if a.price is None or b.price is None:
        return "سعر مفقود/صفري"
    for f in (a, b):
        if not str(f.url or "").lower().startswith("https://"):
            return "رابط غير HTTPS"
    return None


class Memory:
    """قرارات + بصمات + ذاكرة نتائج pair_gate في ملف JSON واحد."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.decisions = {}
        self.gate_cache = {}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.decisions = data.get("decisions") or {}
                self.gate_cache = data.get("gate_cache") or {}
            except Exception:
                pass  # ذاكرة تالفة لا توقف العمل؛ تبدأ فارغة

    def decision_for(self, a: Features, b: Features):
        d = self.decisions.get(pair_id(a.p, b.p))
        if d and d.get("hash_a") in (a.hash, b.hash) and \
                d.get("hash_b") in (a.hash, b.hash):
            return d
        return None  # تغيّر أحد الطرفين ⇒ القرار منتهٍ ويُعاد الفحص

    def record_decision(self, a, b, decision, note=""):
        fa, fb = (a, b) if isinstance(a, Features) else (None, None)
        pa, pb = (a.p, b.p) if fa else (a, b)
        self.decisions[pair_id(pa, pb)] = {
            "decision": decision, "note": note,
            "a": f"{pa.get('store')}|{pa.get('url')}",
            "b": f"{pb.get('store')}|{pb.get('url')}",
            "hash_a": fa.hash if fa else product_hash(pa),
            "hash_b": fb.hash if fb else product_hash(pb),
            "fingerprint_a": fingerprint(pa)["hash"],
            "fingerprint_b": fingerprint(pb)["hash"],
            "decided_at": datetime.now(timezone.utc).isoformat()}

    def cached_gate(self, a: Features, b: Features):
        return self.gate_cache.get("|".join(sorted((a.hash, b.hash))))

    def store_gate(self, a: Features, b: Features, gate):
        self.gate_cache["|".join(sorted((a.hash, b.hash)))] = gate

    def save(self, cap=30000):
        if not self.path:
            return
        if len(self.gate_cache) > cap:  # تقليم الأقدم إدخالًا
            for k in list(self.gate_cache)[:len(self.gate_cache) - cap]:
                del self.gate_cache[k]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(
            {"version": 1, "decisions": self.decisions,
             "gate_cache": self.gate_cache}, ensure_ascii=False),
            encoding="utf-8")
        tmp.replace(self.path)


def build_indexes(feats, max_bucket=60, name_max_df=25):
    """فهارس مقلوبة + تكرار المستندات لوزن الندرة."""
    n = len(feats)
    df_model, df_name = Counter(), Counter()
    for f in feats:
        for t in f.models | f.sku_models:
            df_model[t] += 1
        for w in f.core:
            df_name[w] += 1
    indexes = {k: defaultdict(list) for k in
               ("gtin", "mpn", "sku", "asin", "ean_embedded", "model",
                "sku_model", "name")}
    for f in feats:
        if f.gtin14:
            indexes["gtin"][f.gtin14].append(f.i)
            indexes["ean_embedded"][f.gtin14].append(f.i)  # GTIN × EAN مدفون
        # MPN عند متجر قد يكون SKU عند آخر: مطابقة عبر الحقول
        for v in {f.mpn_norm, f.sku_norm} - {None}:
            if len(v) >= 5:
                indexes["mpn"][v].append(f.i)
                indexes["sku"][v].append(f.i)
        if f.asin:
            indexes["asin"][f.asin].append(f.i)
        for e in f.eans:
            indexes["ean_embedded"][e].append(f.i)
        for t in f.models:
            if df_model[t] <= max_bucket:
                indexes["model"][t].append(f.i)
        for t in f.sku_models:
            if df_model[t] <= max_bucket:
                indexes["sku_model"][t].append(f.i)
        for w in f.core:
            if len(w) >= 5 and w not in NAME_STOP and df_name[w] <= name_max_df:
                indexes["name"][w].append(f.i)
    return indexes, df_model, df_name, n


def generate_pairs(feats, indexes):
    """أزواج مرشحة من الدلاء مع أدلة كل زوج. لا مسح شامل."""
    pair_evidence = defaultdict(set)  # (i,j) -> {(kind,key)}
    for kind, idx in indexes.items():
        for key, members in idx.items():
            members = sorted(set(members))
            if len(members) < 2 or len(members) > 200:
                continue
            for x in range(len(members)):
                for y in range(x + 1, len(members)):
                    i, j = members[x], members[y]
                    if feats[i].store == feats[j].store:
                        continue
                    pair_evidence[(i, j) if i < j else (j, i)].add((kind, key))
    return pair_evidence


def _priority(a, b, gate, evidence, df_model, df_name, n):
    parts = {}
    parts["verdict"] = 1000 if gate["verdict"] == "قبول" else 0
    kinds = {k for k, _ in evidence}
    ident = sum(EVIDENCE_WEIGHT[k] for k in kinds)
    def _model_pts(t):
        pts = min(40.0, math.log(max(n, 2) / max(df_model[t], 1)) * 9)
        # رمز منصة/شريحة (x870/rtx4070) مشترك بين منتجات مختلفة كثيرة
        return min(pts, 6.0) if _PLATFORM_TOKEN.match(t) else pts
    model_pts = sum(_model_pts(t) for k, t in evidence
                    if k in ("model", "sku_model"))
    name_pts = sum(min(18.0, math.log(max(n, 2) / max(df_name[w], 1)) * 5)
                   for k, w in evidence if k == "name"
                   and w not in a.brand_words and w not in b.brand_words)
    parts["identity"] = round(ident + min(model_pts, 80) + min(name_pts, 36), 1)
    if a.brand and a.brand == b.brand:
        parts["brand"] = 15
    if a.colors and a.colors == b.colors:
        parts["color"] = 20
    lo, hi = min(a.price, b.price), max(a.price, b.price)
    saving, pct = hi - lo, (hi - lo) / hi * 100 if hi else 0
    # توفير كبير بدليل ضعيف غالبًا منتجان مختلفان: يُوزن بقوة الدليل
    strength = max(0.25, min(1.0, parts["identity"] / 90))
    parts["saving"] = round((min(60, saving / 10) + min(40, pct)) * strength, 1)
    flags = spec_flags(a, b)
    if flags:
        parts["spec_mismatch"] = -900 if gate["verdict"] == "قبول" else -120 * len(flags)
    if hi / lo > 1.8:
        parts["price_suspicion"] = -30
    parts["category"] = CATEGORY_WEIGHT.get(a.category, 8)
    if a.category and b.category and a.category != b.category:
        parts["category_mismatch"] = -10
    av = [str(f.p.get("availability") or "").lower() for f in (a, b)]
    if all(v == "in_stock" for v in av):
        parts["availability"] = 15
    elif any(v in ("out_of_stock", "outofstock") for v in av):
        parts["availability"] = -25
    if a.p.get("tax_included") is True and b.p.get("tax_included") is True:
        parts["tax"] = 5
    if a.in_match != b.in_match:
        parts["extends_existing"] = 10
    parts["soft_penalty"] = -18 * len(gate.get("soft") or [])
    return (round(sum(parts.values()), 1), parts, round(saving, 2),
            round(pct, 1), flags)


def accelerate(products, existing_matches=(), memory=None, top=50,
               skip_decided=True):
    """الخط الكامل. يرجع dict فيه إحصاءات وأزمنة وقائمة مراجعة مرتبة."""
    t0 = time.perf_counter()
    feats = [Features(i, p) for i, p in enumerate(products)]
    existing_pairs, matched_keys = set(), set()
    for m in existing_matches or ():
        urls = [(o.get("store"), o.get("url")) for o in m.get("offers", [])]
        matched_keys.update(urls)
        for x in range(len(urls)):
            for y in range(x + 1, len(urls)):
                existing_pairs.add(tuple(sorted((urls[x], urls[y]))))
    for f in feats:
        f.in_match = (f.store, f.url) in matched_keys
    t_feat = time.perf_counter()

    indexes, df_model, df_name, n = build_indexes(feats)
    pair_evidence = generate_pairs(feats, indexes)
    t_gen = time.perf_counter()

    stats = Counter()
    reject_reasons = Counter()
    candidates = []
    for (i, j), evidence in pair_evidence.items():
        a, b = feats[i], feats[j]
        key = tuple(sorted(((a.store, a.url), (b.store, b.url))))
        if key in existing_pairs:
            stats["already_matched"] += 1
            continue
        if memory is not None and skip_decided and memory.decision_for(a, b):
            stats["skipped_decided"] += 1
            continue
        reason = prefilter_reject(a, b)
        if reason:
            stats["prefilter_rejected"] += 1
            reject_reasons[reason] += 1
            continue
        gate = memory.cached_gate(a, b) if memory is not None else None
        if gate is not None:
            stats["gate_cache_hits"] += 1
        else:
            gate = pair_gate(a.p, b.p, require_explicit=True)
            stats["gate_calls"] += 1
            if memory is not None:
                memory.store_gate(a, b, gate)
        if gate["verdict"] == "رفض":
            stats["gate_rejected"] += 1
            continue
        score, parts, saving, pct, flags = _priority(
            a, b, gate, evidence, df_model, df_name, n)
        candidates.append({
            "pair_id": pair_id(a.p, b.p), "score": score, "flags": flags,
            "score_parts": parts, "verdict": gate["verdict"],
            "saving_sar": saving, "saving_pct": pct,
            "category": a.category or b.category,
            "evidence_index": sorted(f"{k}:{v}" for k, v in evidence),
            "gate_evidence": gate.get("evidence") or [],
            "gate_soft": gate.get("soft") or [],
            "a": {"store": a.store, "title": a.title, "price_sar": a.price,
                  "url": a.url, "category": a.category,
                  "availability": a.p.get("availability")},
            "b": {"store": b.store, "title": b.title, "price_sar": b.price,
                  "url": b.url, "category": b.category,
                  "availability": b.p.get("availability")},
            "_i": i, "_j": j})
    t_gate = time.perf_counter()
    candidates.sort(key=lambda c: -c["score"])

    # عناقيد القبول: منتج واحد قد يطابق 3 متاجر دفعة واحدة
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for c in candidates:
        if c["verdict"] == "قبول":
            parent[find(c["_i"])] = find(c["_j"])
    clusters = defaultdict(list)
    for x in list(parent):
        clusters[find(x)].append(x)
    cluster_list = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        cluster_list.append([{"store": feats[m].store, "title": feats[m].title,
                              "price_sar": feats[m].price, "url": feats[m].url}
                             for m in sorted(members)])
    for c in candidates:
        c.pop("_i"), c.pop("_j")

    counts = Counter(c["verdict"] for c in candidates)
    # قائمة قصيرة متنوعة: منتج واحد لا يبتلع القائمة بأزواج variants كثيرة
    queue, appearances = [], Counter()
    if top:
        for c in candidates:
            keys = [(c["a"]["store"], c["a"]["url"]),
                    (c["b"]["store"], c["b"]["url"])]
            if all(appearances[k] < 2 for k in keys):
                queue.append(c)
                appearances.update(keys)
            if len(queue) >= top:
                break
        if len(queue) < top:  # إكمال من الباقي بترتيبه
            chosen = {id(c) for c in queue}
            queue += [c for c in candidates if id(c) not in chosen][:top - len(queue)]
    else:
        queue = candidates
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "products": n, "existing_matches": len(existing_matches or ()),
        "counts": dict(counts), "candidates_total": len(candidates),
        "stats": dict(stats), "prefilter_reject_reasons": dict(reject_reasons),
        "index_sizes": {k: len(v) for k, v in indexes.items()},
        "pairs_generated": len(pair_evidence),
        "timings_s": {"features": round(t_feat - t0, 3),
                      "index_and_generate": round(t_gen - t_feat, 3),
                      "prefilter_and_gate": round(t_gate - t_gen, 3),
                      "total": round(t_gate - t0, 3)},
        "clusters_accepted": cluster_list,
        "queue": queue,
        "all_candidates": candidates,
    }


# ---------- جلب مهذب اختياري للتحقق ----------
class PoliteFetcher:
    """توازٍ محدود + طلب واحد/نطاق + فاصل أدنى + توقف النطاق عند 403/429.

    transport(url, timeout, headers) -> (status, body_bytes, final_url)
    قابل للحقن في الاختبارات؛ الافتراضي urllib بلا إعادة محاولة."""

    def __init__(self, max_workers=4, min_interval=1.0, timeout=15,
                 transport=None, user_agent="QannasComparisonCheck/1.0"):
        self.max_workers = max(1, min(max_workers, 4))
        self.min_interval, self.timeout = min_interval, timeout
        self.transport = transport or self._urllib
        self.user_agent = user_agent
        self.blocked_hosts = set()
        self._locks, self._last = {}, {}
        self._guard = threading.Lock()
        self.fetched, self.skipped_blocked = 0, 0

    def _urllib(self, url, timeout, headers):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read(2_000_000), r.geturl()
        except urllib.error.HTTPError as e:
            return e.code, b"", url

    def fetch_one(self, url):
        host = urlparse(url).netloc.lower()
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:  # طلب واحد لكل نطاق في اللحظة
            if host in self.blocked_hosts:
                self.skipped_blocked += 1
                return {"url": url, "status": None, "blocked_host": True}
            wait = self.min_interval - (time.monotonic() - self._last.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()
            try:
                status, body, final = self.transport(
                    url, self.timeout, {"User-Agent": self.user_agent,
                                        "Accept-Language": "ar,en;q=0.8"})
            except Exception as e:  # خطأ شبكة: يُسجّل ولا يُعاد
                return {"url": url, "status": None, "error": type(e).__name__}
            self.fetched += 1
            if status in (403, 429):
                self.blocked_hosts.add(host)  # توقف فوري عن النطاق
            return {"url": url, "status": status, "body": body,
                    "final_url": final, "blocked_host": status in (403, 429)}

    def fetch_many(self, urls):
        uniq = list(dict.fromkeys(urls))
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            results = list(ex.map(self.fetch_one, uniq))
        return {r["url"]: r for r in results}


def verify_queue(result, products_by_url, limit=10, fetcher=None):
    """يتحقق من أعلى limit مرشحًا بجلب صفحتي كل زوج وidentity_audit.
    محجوز في أي طرف ⇒ يخرج من القائمة إلى held_after_verify."""
    fetcher = fetcher or PoliteFetcher()
    queue = result["queue"][:limit]
    urls = [c[s]["url"] for c in queue for s in ("a", "b")]
    pages = fetcher.fetch_many(urls)
    held, kept = [], []
    for c in queue:
        checks = []
        for side in ("a", "b"):
            url = c[side]["url"]
            page = pages.get(url) or {}
            displayed = products_by_url.get(url) or c[side]
            if page.get("status") == 200 and page.get("body"):
                audit = audit_page(displayed, page["body"], url,
                                   page.get("final_url"), 200)
                checks.append({"store": c[side]["store"], "status": 200,
                               "verdict": audit["verdict"],
                               "hard": audit["hard"][:5]})
            else:
                checks.append({"store": c[side]["store"],
                               "status": page.get("status"),
                               "verdict": "غير متحقق",
                               "blocked_host": bool(page.get("blocked_host"))})
        c["verify"] = checks
        if any(ch["verdict"] == "محجوز" for ch in checks):
            held.append(c)
        else:
            if all(ch["verdict"] == "مطابق" for ch in checks):
                c["score"] = round(c["score"] + 200, 1)
                c["verified"] = True
            kept.append(c)
    result["queue"] = kept + result["queue"][limit:]
    result["queue"].sort(key=lambda c: -c["score"])
    result["held_after_verify"] = held
    result["verify_stats"] = {"fetched": fetcher.fetched,
                              "skipped_blocked_host": fetcher.skipped_blocked,
                              "blocked_hosts": sorted(fetcher.blocked_hosts)}
    return result


# ---------- مخرجات ----------
def render_markdown(result, limit=50):
    lines = [f"# قائمة مراجعة مقارنات قنّاص — {result['products']} منتجًا",
             "",
             f"مرشحون: {result['candidates_total']} "
             f"({result['counts']}) · أزواج مولّدة بالفهرس: "
             f"{result['pairs_generated']} · زمن: {result['timings_s']['total']}s",
             ""]
    for rank, c in enumerate(result["queue"][:limit], 1):
        lines += [
            f"## {rank}. [{c['verdict']}] نقاط {c['score']} · "
            f"توفير {c['saving_sar']} ر.س ({c['saving_pct']}%) · {c['category']}",
            f"- **{c['a']['store']}** {c['a']['price_sar']} ر.س — "
            f"[{c['a']['title'][:110]}]({c['a']['url']})",
            f"- **{c['b']['store']}** {c['b']['price_sar']} ر.س — "
            f"[{c['b']['title'][:110]}]({c['b']['url']})",
            f"- دليل الفهرس: {', '.join(c['evidence_index'])}",
        ]
        if c["gate_evidence"]:
            lines.append(f"- دليل البوابة: {'؛ '.join(c['gate_evidence'])}")
        if c.get("flags"):
            lines.append(f"- ⚠ أعلام مواصفات: {'؛ '.join(c['flags'])}")
        if c["gate_soft"]:
            lines.append(f"- يحتاج تأكيد: {'؛ '.join(c['gate_soft'])}")
        if c.get("verify"):
            lines.append(f"- تحقق الصفحات: {c['verify']}")
        lines.append("")
    return "\n".join(lines)


def benchmark(products, existing_matches, sample=300):
    """قبل/بعد بنفس البيانات: قديم (فهرس+pair_gate مقتطع) ومسح كامل
    مقدّر بالعينة، مقابل المسرّع باردًا ثم دافئًا بذاكرة النتائج."""
    import random
    from comparison_tools import find_candidates
    t = time.perf_counter()
    old = find_candidates(products, existing_matches, limit_per_product=5)
    old_s = time.perf_counter() - t
    cross = [(i, j) for i in range(len(products))
              for j in range(i + 1, len(products))
              if products[i].get("store") != products[j].get("store")]
    random.seed(1)
    pairs = random.sample(cross, min(sample, len(cross)))
    t = time.perf_counter()
    for i, j in pairs:
        pair_gate(products[i], products[j])
    per_pair = (time.perf_counter() - t) / len(pairs)
    mem = Memory()
    cold = accelerate(products, existing_matches, memory=mem, top=0)
    warm = accelerate(products, existing_matches, memory=mem, top=0)
    return {
        "products": len(products), "cross_store_pairs": len(cross),
        "old_find_candidates_limit5": {
            "seconds": round(old_s, 3), "pairs_checked": old["pairs_checked"],
            "counts": old["counts"]},
        "naive_full_scan_estimate": {
            "pair_gate_ms_per_pair": round(per_pair * 1000, 3),
            "estimated_seconds": round(per_pair * len(cross))},
        "accelerator_cold": {"seconds": cold["timings_s"]["total"],
                             "timings_s": cold["timings_s"],
                             "pairs_generated": cold["pairs_generated"],
                             "stats": cold["stats"], "counts": cold["counts"],
                             "candidates_total": cold["candidates_total"]},
        "accelerator_warm_memory": {"seconds": warm["timings_s"]["total"],
                                    "stats": warm["stats"],
                                    "counts": warm["counts"]},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="مسرّع مقارنات قنّاص")
    ap.add_argument("--products", required=True, help="مسار products.json")
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--out-json")
    ap.add_argument("--out-md")
    ap.add_argument("--memory", help="ملف ذاكرة القرارات/البصمات JSON")
    ap.add_argument("--verify", type=int, default=0,
                    help="تحقق بجلب صفحات أعلى N مرشحًا (مهذب، توقف 403/429)")
    ap.add_argument("--benchmark", action="store_true")
    args = ap.parse_args(argv)
    data = json.loads(Path(args.products).read_text(encoding="utf-8"))
    products = data.get("products", data) if isinstance(data, dict) else data
    matches = data.get("matches") or [] if isinstance(data, dict) else []
    if args.benchmark:
        print(json.dumps(benchmark(products, matches),
                         ensure_ascii=False, indent=1))
        return 0
    memory = Memory(args.memory) if args.memory else None
    result = accelerate(products, matches, memory=memory, top=args.top)
    if args.verify:
        by_url = {p.get("url"): p for p in products}
        verify_queue(result, by_url, limit=args.verify)
    if memory is not None:
        memory.save()
    out = {k: v for k, v in result.items() if k != "all_candidates"}
    if args.out_json:
        Path(args.out_json).write_text(
            json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.out_md:
        Path(args.out_md).write_text(render_markdown(result, args.top),
                                     encoding="utf-8")
    print(json.dumps({k: out[k] for k in
                      ("products", "counts", "candidates_total",
                       "pairs_generated", "stats", "timings_s")},
                     ensure_ascii=False, indent=1))
    for c in result["queue"][:10]:
        print(f"{c['score']:>8} [{c['verdict']}] {c['a']['store']} "
              f"{c['a']['price_sar']} × {c['b']['store']} {c['b']['price_sar']} "
              f"| {c['a']['title'][:60]} || {c['b']['title'][:60]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
