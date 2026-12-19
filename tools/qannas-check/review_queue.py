#!/usr/bin/env python3
"""review-queue v2: candidate review list with explicit blockers. Read-only.

Never approves/merges. New: accessory/deep-discount/low-sales blockers,
match scoring, queue sorted by fewest blockers, blocker metrics, --md output.
"""
from __future__ import annotations
import argparse, json, re, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_file, is_number

MODEL_TOKEN = re.compile(r"\b[A-Za-z]{1,4}[- ]?\d{2,}[A-Za-z0-9-]*\b")
ACCESSORY = re.compile(r"(?i)\b(stand|holder|strap|cable|adapter|splitter|replacement|"
                       r"ear ?pads?|cushion|cover|case only|charger|dock|mount)\b")

def model_tokens(title: str) -> set[str]:
    return {t.upper().replace(" ", "").replace("-", "") for t in MODEL_TOKEN.findall(title or "")}

def build_queue(candidates: list, catalog: list) -> tuple[Report, list]:
    r = Report("review-queue")
    seen, queue, dupes = set(), [], 0
    catalog_tokens = [(p, model_tokens(p.get("title", ""))) for p in catalog]
    for c in candidates:
        key = c.get("url") or c.get("id") or (str(c.get("title", "")).lower(), c.get("price"))
        if key in seen:
            dupes += 1; continue
        seen.add(key)
        blockers = []
        if not c.get("color_confirmed"): blockers.append("اللون غير مؤكد")
        if not c.get("general_price_confirmed"):
            blockers.append("السعر غير موثق كسعر عام (احتمال سعر مستخدم جديد)")
        if c.get("shipping_sar") is None: blockers.append("الشحن مجهول")
        if is_number(c.get("rating")) and c["rating"] < 95: blockers.append("تقييم بائع ضعيف")
        if is_number(c.get("sales_30d")) and c["sales_30d"] < 50: blockers.append("مبيعات قليلة")
        if is_number(c.get("discount_pct")) and c["discount_pct"] > 70:
            blockers.append("خصم عميق مشبوه بسعر غير عام")
        if ACCESSORY.search(c.get("title") or ""): blockers.append("يبدو إكسسوارًا لا منتجًا أساسيًا")
        if not c.get("url"): blockers.append("لا رابط منتج")
        toks = model_tokens(c.get("title", ""))
        scored = sorted(((len(toks & pt), p.get("title")) for p, pt in catalog_tokens
                         if toks and toks & pt), reverse=True)
        matches = [t for _, t in scored[:3]]
        queue.append({"title": c.get("title"), "store": c.get("store", "aliexpress"),
                      "price": c.get("price"), "url": c.get("url"),
                      "catalog_candidates": matches,
                      "match_score": scored[0][0] if scored else 0,
                      "blockers": blockers,
                      "eligible_for_comparison": not blockers and bool(matches)})
    queue.sort(key=lambda q: (len(q["blockers"]), -q["match_score"]))
    r.metrics.update(candidates=len(candidates), queued=len(queue), duplicates=dupes,
                     eligible=sum(1 for q in queue if q["eligible_for_comparison"]),
                     blocked=sum(1 for q in queue if q["blockers"]),
                     blockers_by_type=dict(Counter(b for q in queue for b in q["blockers"])))
    if dupes:
        r.add("warn", "duplicate-candidates", "مرشحون مكررون أزيلوا من القائمة", dupes)
    return r, queue

def candidates_from_report(report_data: dict) -> list:
    preview = (report_data.get("daily") or {}).get("aliexpress_preview") or {}
    sample = preview.get("accepted_items") or preview.get("items") or preview.get("sample") or []
    out = []
    for s in sample:
        out.append({"title": s.get("title"), "store": s.get("store", "aliexpress"),
                    "url": s.get("url") or s.get("promotion_link"),
                    "price": s.get("price") or s.get("sale_price"),
                    "rating": s.get("evaluate_rate") or s.get("rating"),
                    "sales_30d": s.get("lastest_volume") or s.get("sales_30d"),
                    "discount_pct": s.get("discount_pct") or s.get("discount"),
                    "color_confirmed": bool(s.get("color_confirmed")),
                    "general_price_confirmed": bool(s.get("general_price_confirmed")),
                    "shipping_sar": s.get("shipping_sar")})
    return out

def queue_markdown(queue: list) -> str:
    lines = ["| المرشح | السعر | مرشح كتالوج | العوائق |", "|---|---|---|---|"]
    for q in queue:
        lines.append(f"| {q['title']} | {q['price']} | "
                     f"{(q['catalog_candidates'] or ['—'])[0]} | "
                     f"{'؛ '.join(q['blockers']) or 'لا شيء'} |")
    return "\n".join(lines)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=default_base())
    ap.add_argument("--candidates")
    ap.add_argument("--md", action="store_true", help="markdown table output")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    base = Path(a.base)
    catalog = json.loads(site_file(base, "products.json").read_text(encoding="utf-8"))["products"]
    if a.candidates:
        candidates = json.loads(Path(a.candidates).read_text(encoding="utf-8"))
    else:
        candidates = candidates_from_report(
            json.loads((base / "collector/report.json").read_text(encoding="utf-8")))
    r, queue = build_queue(candidates, catalog)
    if a.json:
        print(json.dumps({"report": r.to_dict(), "queue": queue}, ensure_ascii=False, indent=2))
    elif a.md:
        r.print(); print(queue_markdown(queue))
    else:
        r.print()
        for q in queue:
            print(f"- {q['title']} | عوائق: {'؛ '.join(q['blockers']) or 'لا شيء'}")
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
