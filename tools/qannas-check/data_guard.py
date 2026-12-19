#!/usr/bin/env python3
"""data-guard v2: catalog/match integrity. Read-only.

New: field coverage, match-offer integrity (saving/cheaper recomputed),
baseline added/removed + per-store deltas, outlier examples.
"""
from __future__ import annotations
import argparse, json, statistics, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, age_hours, default_base, is_number, site_file

def load(p): return json.loads(Path(p).read_text(encoding="utf-8"))

def audit_data_guard(current: dict, baseline: dict | None = None, max_age_hours=48) -> Report:
    r = Report("data-guard")
    products, matches = current.get("products", []), current.get("matches_v2", [])
    r.metrics.update(products=len(products), matches=len(matches),
                     updated_at=current.get("updated_at"),
                     stores=dict(Counter(p.get("store") for p in products)),
                     categories=dict(Counter(p.get("category") for p in products)))
    # field coverage + required fields
    fields = ["store", "category", "title", "url", "image", "price_sar", "tax_included", "rating"]
    r.metrics["field_coverage_pct"] = {
        f: round(100 * sum(1 for p in products if p.get(f) not in (None, "")) / max(len(products), 1), 1)
        for f in fields}
    for f in ["store", "category", "title", "url"]:
        missing = sum(1 for p in products if not p.get(f))
        if missing:
            r.add("fail", f"missing-{f}", f"منتجات بلا {f}", missing)
    bad_price = [p for p in products if not is_number(p.get("price_sar")) or p["price_sar"] <= 0]
    if bad_price:
        r.add("fail", "bad-price", "أسعار غير صالحة", len(bad_price))
    non_sar = [p for p in products if p.get("currency") not in (None, "SAR")]
    if non_sar:
        r.add("warn", "non-sar-currency", "منتجات بعملة غير الريال في الكتالوج", len(non_sar))
    # match integrity: recompute saving + cheaper store
    thin = dup_store = saving_bad = cheaper_bad = offer_bad_url = 0
    for m in matches:
        offers = m.get("offers") or []
        if len(offers) < 2:
            thin += 1; continue
        if len({o.get("store") for o in offers}) < len(offers):
            dup_store += 1
        prices = sorted(o["price_sar"] for o in offers if is_number(o.get("price_sar")))
        if len(prices) >= 2 and is_number(m.get("saving_sar")):
            if abs((prices[-1] - prices[0]) - m["saving_sar"]) > 1.0:
                saving_bad += 1
        cheapest = min(offers, key=lambda o: o.get("price_sar", 1e18), default=None)
        if cheapest and m.get("cheaper_store") and cheapest.get("store") != m["cheaper_store"]:
            cheaper_bad += 1
        offer_bad_url += sum(1 for o in offers if not str(o.get("url", "")).startswith("https://"))
    r.metrics["match_integrity"] = {"thin": thin, "dup_store": dup_store,
                                    "saving_mismatch": saving_bad, "cheaper_mismatch": cheaper_bad,
                                    "bad_offer_urls": offer_bad_url}
    if thin: r.add("fail", "match-thin", "مقارنات بأقل من عرضين", thin)
    if saving_bad: r.add("warn", "saving-mismatch", "توفير مقارنة لا يطابق عروضها", saving_bad)
    if cheaper_bad: r.add("warn", "cheaper-mismatch", "أرخص متجر مسجل لا يطابق العروض", cheaper_bad)
    if dup_store: r.add("warn", "match-dup-store", "مقارنات فيها متجر مكرر", dup_store)
    if offer_bad_url: r.add("fail", "offer-non-https", "عروض مقارنة بروابط غير HTTPS", offer_bad_url)
    if baseline is not None:
        bp, bm = baseline.get("products", []), baseline.get("matches_v2", [])
        if len(products) < len(bp):
            r.add("fail", "catalog-shrink", "الكتالوج تقلّص عن الأساس", f"{len(bp)} -> {len(products)}")
        if len(matches) < len(bm):
            r.add("fail", "matches-drop", "المقارنات نقصت عن الأساس", f"{len(bm)} -> {len(matches)}")
        old_urls = {p.get("url") for p in bp}; new_urls = {p.get("url") for p in products}
        r.metrics["baseline_delta"] = {"added": len(new_urls - old_urls),
                                       "removed": len(old_urls - new_urls)}
        old = {p.get("url"): p for p in bp}
        jumps = []
        for p in products:
            o = old.get(p.get("url"))
            if o and is_number(o.get("price_sar")) and is_number(p.get("price_sar")) and o["price_sar"]:
                ratio = p["price_sar"] / o["price_sar"]
                if ratio > 1.4 or ratio < 0.6:
                    jumps.append((p.get("store"), round(ratio, 2), str(p.get("title"))[:60]))
        r.metrics["price_jumps"] = jumps[:20]
        if jumps:
            r.add("warn", "price-jumps", "قفزات سعر >40% عن الأساس", len(jumps))
    age = age_hours(current.get("updated_at"))
    if age is None:
        r.add("warn", "no-updated-at", "لا تاريخ تحديث صالح")
    else:
        r.metrics["age_hours"] = round(age, 1)
        if age > max_age_hours:
            r.add("warn", "stale-data", "البيانات أقدم من الحد", f"{age:.0f} ساعة")
    by_store_tax = defaultdict(set)
    for p in products:
        by_store_tax[p.get("store")].add(p.get("tax_included"))
    mixed = {s: sorted(str(x) for x in v) for s, v in by_store_tax.items() if len(v) > 1}
    if mixed:
        r.add("warn", "mixed-tax-flag", "حالة ضريبة مختلطة داخل متجر", mixed)
    dup = [u for u, c in Counter(p.get("url") for p in products).items() if c > 1]
    if dup:
        r.add("warn", "duplicate-urls", "روابط مكررة", len(dup))
    by_cat = defaultdict(list)
    for p in products:
        if is_number(p.get("price_sar")):
            by_cat[p.get("category")].append(p["price_sar"])
    medians = {c: statistics.median(v) for c, v in by_cat.items() if len(v) >= 10}
    outliers = []
    for p in products:
        med = medians.get(p.get("category"))
        if med and is_number(p.get("price_sar")) and (p["price_sar"] < med / 6 or p["price_sar"] > med * 6):
            outliers.append((p.get("store"), p["price_sar"], round(med), str(p.get("title"))[:50]))
    r.metrics["median_outliers"] = len(outliers)
    r.metrics["outlier_examples"] = outliers[:10]
    if outliers:
        r.add("warn", "price-outliers", "أسعار بعيدة جدًا عن وسيط فئتها", len(outliers))
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--current", default=None)
    ap.add_argument("--baseline")
    ap.add_argument("--max-age-hours", type=float, default=48)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = audit_data_guard(load(a.current or site_file(default_base(), "products.json")), load(a.baseline) if a.baseline else None, a.max_age_hours)
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
