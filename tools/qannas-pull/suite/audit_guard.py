#!/usr/bin/env python3
"""مدقق منع/قبول خاطئ — مهمة واحدة: صيد المرشح المشبوه قبل أن يصل إنسانًا.

يقرأ قائمة مرشحين JSON (بصيغة المسرّع: queue/all_candidates/candidates
أو قائمة مباشرة) ويعلّم علامات الخطر: تعارض لون/سعة/لاحقة/Cat/MHz/DDR/
وات/طول وغيرها، سعر شاذ، غياب دليل هوية. يصنّف كل مرشح سليم/مشبوه
مع سبب عربي. لا يولّد مرشحين ولا يجلب صفحات ولا يغيّر أي حكم؛
يعلّم فقط — والقرار للإنسان.

أخطر نمط يصيده: مرشح حكمه «قبول» رغم علم مواصفة مختلف (Cat6×Cat7،
3200×3600MHz) — قبول خاطئ محتمل يجب أن يُحجز لا أن يُرتب أولًا.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model_index import (conflicts, core_words, distinctive_model_tokens,  # noqa: E402
                         extract_attrs)

# سمات variant: حضورها في طرف وغيابها في الآخر غموض، لا براءة
ONE_SIDED_SPECS = (
    ("cat", "فئة كيبل Cat"), ("mhz", "سرعة MHz"), ("ddr", "جيل DDR"),
    ("capacity", "سعة"), ("watt", "وات"), ("length", "طول"),
    ("hz", "تردد شاشة"), ("inch", "حجم شاشة"),
)
SUFFIX_WORDS = ("x", "xl", "ultra", "ti", "super", "pro", "max", "plus",
                "mini", "lite", "se", "elite", "hero", "superlight")
PRICE_RATIO_FLAG = 1.8     # فوقها السعر شاذ يستحق نظرة
PRICE_RATIO_SEVERE = 3.0   # فوقها غالبًا منتجان مختلفان أو خطأ سعر
ID_KEYS = ("gtin", "mpn", "sku", "asin", "ean")


def _price(p: dict):
    for k in ("price_sar", "price"):
        try:
            v = float(p.get(k))
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v
    return None


def _flag(flags, code, reason_ar, severity="عالية"):
    flags.append({"code": code, "reason_ar": reason_ar, "severity": severity})


def _identity_evidence(c: dict, a: dict, b: dict):
    """(دليل قوي؟, وصف) — معرّف مشترك أو موديل مشترك أو دليل بوابة صريح."""
    for k in ID_KEYS:
        va, vb = str(a.get(k) or "").strip().lower(), str(b.get(k) or "").strip().lower()
        if va and va == vb:
            return True, f"{k.upper()} مشترك"
    ma = set(distinctive_model_tokens(a.get("title", "")))
    mb = set(distinctive_model_tokens(b.get("title", "")))
    if ma & mb:
        return True, f"موديل مشترك {sorted(ma & mb)}"
    gate = " ".join(c.get("gate_evidence") or [])
    if re.search(r"موديل مشترك|GTIN|MPN|SKU|ASIN|EAN", gate):
        return True, "دليل هوية من البوابة"
    # ماركة متطابقة + كلمتا اسم مميزتان مشتركتان دليل هوية حقيقي
    # (Pulse Elite / DualSense Volcanic) وإن غاب رمز موديل رقمي
    shared_core = core_words(a.get("title", "")) & core_words(b.get("title", ""))
    brands_a = extract_attrs(a.get("title", ""))["brands"]
    brands_b = extract_attrs(b.get("title", ""))["brands"]
    if len(shared_core) >= 2 and (brands_a & brands_b
                                   or "ماركة متطابقة" in gate):
        return True, f"ماركة + اسم مشترك {sorted(shared_core)}"
    index_ev = c.get("evidence_index") or []
    strong_index = [e for e in index_ev
                    if re.match(r"(gtin|mpn|sku|asin|ean|model|sku_model):", str(e))]
    if strong_index:
        return True, f"دليل فهرس {strong_index}"
    return False, ""


def audit_candidate(c: dict) -> dict:
    a, b = c.get("a") or {}, c.get("b") or {}
    ta, tb = str(a.get("title") or ""), str(b.get("title") or "")
    flags: list = []

    if a.get("store") and a.get("store") == b.get("store"):
        _flag(flags, "same_store", "الطرفان من المتجر نفسه — ليست مقارنة")
    if a.get("url") and a.get("url") == b.get("url"):
        _flag(flags, "same_url", "الطرفان نفس الرابط")

    # 1) تعارضات صريحة بين العنوانين (لون/سعة/Cat/MHz/DDR/وات/طول/لاحقة...)
    for reason in conflicts(ta, tb):
        _flag(flags, "title_conflict", reason)

    aa, ab = extract_attrs(ta), extract_attrs(tb)

    # 2) مواصفة حاسمة في طرف واحد فقط: الطرف الآخر قد يكون variant آخر
    for key, label in ONE_SIDED_SPECS:
        if bool(aa[key]) != bool(ab[key]):
            present = sorted(aa[key] or ab[key])
            _flag(flags, f"one_sided_{key}",
                  f"{label} مذكورة في طرف واحد فقط {present} — الطرف الآخر غير مؤكد",
                  severity="متوسطة")

    # لون في طرف واحد: لا تأكيد أن الآخر نفس اللون
    if bool(aa["colors"]) != bool(ab["colors"]):
        _flag(flags, "one_sided_color",
              f"لون مذكور في طرف واحد فقط {sorted(aa['colors'] or ab['colors'])} "
              f"— لون الطرف الآخر غير مؤكد", severity="متوسطة")

    # 3) لاحقة إصدار بعد موديل مشترك في طرف واحد (A50 × A50 X)
    shared_models = set(distinctive_model_tokens(ta)) & set(distinctive_model_tokens(tb))
    for m in sorted(shared_models):
        pat = rf"\b{re.escape(m)}\s+({'|'.join(SUFFIX_WORDS)})\b"
        in_a = bool(re.search(pat, ta.lower()))
        in_b = bool(re.search(pat, tb.lower()))
        if in_a != in_b:
            _flag(flags, "one_sided_suffix",
                  f"لاحقة إصدار بعد الموديل {m} في طرف واحد فقط — قد يكون إصدارًا آخر")

    # ماركة متعارضة صريحة
    if aa["brands"] and ab["brands"] and not (aa["brands"] & ab["brands"]):
        _flag(flags, "brand_conflict",
              f"تعارض ماركة: {sorted(aa['brands'])} مقابل {sorted(ab['brands'])}")

    # 4) سعر شاذ
    pa, pb = _price(a), _price(b)
    if pa is None or pb is None:
        _flag(flags, "missing_price", "سعر مفقود أو صفري في أحد الطرفين")
    else:
        ratio = max(pa, pb) / min(pa, pb)
        if ratio >= PRICE_RATIO_SEVERE:
            _flag(flags, "price_anomaly_severe",
                  f"نسبة سعر شاذة جدًا ×{ratio:.2f} ({pa:g} مقابل {pb:g} ر.س) "
                  f"— غالبًا منتجان مختلفان أو خطأ سعر")
        elif ratio >= PRICE_RATIO_FLAG:
            _flag(flags, "price_anomaly",
                  f"نسبة سعر شاذة ×{ratio:.2f} ({pa:g} مقابل {pb:g} ر.س) "
                  f"— تحتاج تأكيدًا قبل الاعتماد", severity="متوسطة")

    # 5) غياب دليل هوية
    has_evidence, evidence_desc = _identity_evidence(c, a, b)
    if not has_evidence:
        _flag(flags, "no_identity_evidence",
              "لا دليل هوية: لا معرّف مشترك ولا موديل مشترك — التشابه اسمي فقط")

    # 6) النمط الأخطر: قبول رغم علم/تعارض مواصفة
    verdict = c.get("verdict")
    spec_flags = c.get("flags") or []
    if verdict == "قبول" and (spec_flags or flags):
        detail = "؛ ".join(spec_flags) if spec_flags else flags[0]["reason_ar"]
        _flag(flags, "accepted_despite_flag",
              f"حكم «قبول» رغم علامة خطر ({detail}) — قبول خاطئ محتمل، يُحجز")

    classification = "مشبوه" if flags else "سليم"
    return {
        "pair_id": c.get("pair_id"),
        "verdict": verdict,
        "score": c.get("score"),
        "classification": classification,
        "flags": flags,
        "reasons_ar": [f["reason_ar"] for f in flags],
        "identity_evidence": evidence_desc or None,
        "a": {"store": a.get("store"), "title": ta, "price_sar": pa,
              "url": a.get("url")},
        "b": {"store": b.get("store"), "title": tb, "price_sar": pb,
              "url": b.get("url")},
    }


def candidates_from(data) -> list:
    if isinstance(data, list):
        return data
    for k in ("all_candidates", "queue", "candidates"):
        if isinstance(data.get(k), list) and data[k]:
            return data[k]
    return []


def audit_candidates(data) -> dict:
    candidates = candidates_from(data)
    results = [audit_candidate(c) for c in candidates]
    # المشبوه أولًا، وداخله الأعلى نقاطًا أولًا (الأخطر لأنه سيُعرض أولًا)
    results.sort(key=lambda r: (r["classification"] != "مشبوه",
                                -(r["score"] or 0)))
    by_code = Counter(f["code"] for r in results for f in r["flags"])
    by_reason = Counter(f["reason_ar"].split(":")[0].split("—")[0].strip()
                        for r in results for f in r["flags"])
    suspicious_accepted = [r for r in results
                           if r["classification"] == "مشبوه"
                           and r["verdict"] == "قبول"]
    return {
        "total": len(results),
        "clean": sum(1 for r in results if r["classification"] == "سليم"),
        "suspicious": sum(1 for r in results if r["classification"] == "مشبوه"),
        "suspicious_accepted": len(suspicious_accepted),
        "by_code": dict(by_code.most_common()),
        "by_reason": dict(by_reason.most_common()),
        "results": results,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="مدقق قبول/منع خاطئ للمرشحين")
    ap.add_argument("--input", required=True, help="JSON مرشحين من المسرّع")
    ap.add_argument("--output", help="ملف تقرير JSON كامل")
    ap.add_argument("--strict", action="store_true",
                    help="خروج 2 إن وُجد مشبوه حكمه قبول")
    args = ap.parse_args(argv)

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = audit_candidates(data)
    print(json.dumps({k: report[k] for k in
                      ("total", "clean", "suspicious", "suspicious_accepted",
                       "by_code")}, ensure_ascii=False, indent=1))
    for r in report["results"][:10]:
        if r["classification"] == "مشبوه":
            print(f"⚠ [{r['verdict']}] {r['a']['title'][:60]} × "
                  f"{r['b']['title'][:60]}")
            for reason in r["reasons_ar"]:
                print(f"   - {reason}")
    if args.output:
        Path(args.output).write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.strict and report["suspicious_accepted"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
