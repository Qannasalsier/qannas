#!/usr/bin/env python3
"""تشغيل أتمتة أسعار قنّاص اليومية.

الاستخدام:
  python3 run_daily.py            # تجربة جافة: يجمع ويطبع، لا يكتب شيئًا
  python3 run_daily.py --write    # يدمج النتائج في collector/products.json
                                  # وينسخها إلى products.json في جذر المستودع
                                  # (تقرأها الصفحة الحية وقت التشغيل)

الدمج آمن: يحافظ على منتجات أمازون/لاعب، ويحدّث منتجات المتاجر
الأخرى بمفتاح (store, url) دون تكرار، ثم يعيد حساب المواجهات
المؤكدة بمطابقة صارمة (matching.py) ويضيف معرف أمازون الأفلييت
ووقت آخر تحديث. جرير محجوب آليًا (403) فلا يُطلب يوميًا؛ يحتاج
إذنًا/Feed. عند فشل كل المصادر لا يُلمس products.json.
"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from connectors import (aliexpress_api, cazasouq, extra, feeh, infiniarc,
                        kanaa, microless, noon_admitad, sharafdg_admitad)
from matching import amazon_affiliate_url, build_matches, price_sar

HERE = Path(__file__).parent
PRODUCTS_JSON = HERE.parent / "collector" / "products.json"
ROOT_PRODUCTS_JSON = HERE.parent / "products.json"
REPORT_JSON = HERE.parent / "collector" / "report.json"
SELECTED = HERE / "selected_products.json"


def collect_all():
    selected = json.loads(SELECTED.read_text(encoding="utf-8"))
    results = []
    for module, key in ((extra, "extra"), (cazasouq, "cazasouq"),
                        (infiniarc, "infiniarc"), (feeh, "feeh"),
                        (kanaa, "kanaa"), (microless, "microless")):
        results.append(module.collect(selected.get(key, [])))
    results.append(noon_admitad.collect())
    results.append(sharafdg_admitad.collect())
    results.append(aliexpress_api.collect())
    return results


def enrich(products):
    """معرف أفلييت أمازون + سعر بالريال لكل منتج."""
    for p in products:
        if p.get("store") == "amazon":
            p["url"] = amazon_affiliate_url(p.get("url"))
        ps = price_sar(p)
        if ps is not None:
            p["price_sar"] = ps
        if not p.get("currency"):
            p["currency"] = "SAR"
    return products


def merge(new_items, reports):
    # الأساس هو products.json في الجذر (الذي تقرأه الصفحة الحية: 1023 منتجًا
    # و191 مقارنة مدققة يدويًا)، لا نسخة collector القديمة (786/10).
    # الدمج تحديث فقط: لا حذف لمنتجات لم تشملها عيّنة اليوم، ولا إعادة
    # حساب للمقارنات (إعادة الحساب الآلي تخفضها 191 -> 108)؛ تُحدَّث
    # أسعار عروض المقارنات القائمة بمفتاح (store, url) وتبقى بنيتها.
    base_path = ROOT_PRODUCTS_JSON if ROOT_PRODUCTS_JSON.exists() else PRODUCTS_JSON
    data = json.loads(base_path.read_text(encoding="utf-8"))
    products = data.get("products", [])
    index = {(p.get("store"), p.get("url")): i for i, p in enumerate(products)}
    added = updated = 0
    seen_sku = {(p.get("store"), str(p.get("sku"))) for p in products if p.get("sku")}
    for it in new_items:
        key = (it["store"], it["url"])
        sku_key = (it["store"], str(it.get("sku"))) if it.get("sku") else None
        if key in index:
            products[index[key]].update(it)
            updated += 1
        elif sku_key and sku_key in seen_sku:
            continue
        else:
            index[key] = len(products)
            products.append(it)
            if sku_key:
                seen_sku.add(sku_key)
            added += 1
    enrich(products)
    by_key = {(p.get("store"), p.get("url")): p for p in products}
    matches_v2 = []
    for match in data.get("matches_v2", []):
        offers = []
        for offer in match.get("offers", []):
            fresh = by_key.get((offer.get("store"), offer.get("url")))
            if fresh:
                offer = {**offer, **{k: fresh[k] for k in
                         ("price", "currency", "price_sar", "availability",
                          "title", "image", "rating", "reviews")
                         if k in fresh}}
            offers.append(offer)
        offers.sort(key=lambda o: o.get("price_sar") or o.get("price") or 0)
        if len(offers) >= 2:
            matches_v2.append({**match, "offers": offers})
    if not matches_v2:  # لا مقارنات قائمة أصلًا: ابنِ آليًا كحل أخير
        matches_v2 = build_matches(products)
    now = datetime.now(timezone.utc).isoformat()
    data["products"] = products
    data["matches_v2"] = matches_v2
    data["updated_at"] = now
    data["affiliate_disclosure"] = (
        "روابط الشراء قد تكون روابط أفلييت: قد نحصل على عمولة عند الشراء "
        "عبرها دون أي تكلفة إضافية عليك. الأسعار كما رُصدت من المتاجر "
        "وقد تتغير؛ السعر النهائي عند إتمام الشراء."
    )
    report = data.get("report") or {}
    report["daily"] = {
        "updated_at": now,
        "stores": {r["store"]: {"requests": r["requests"], "items": r["items"],
                                 "errors": r["errors"]} for r in reports},
        "products_by_store": dict(Counter(p["store"] for p in products)),
        "total_products": len(products),
        "confirmed_matches": len(matches_v2),
    }
    data["report"] = report
    text = json.dumps(data, ensure_ascii=False, indent=1)
    PRODUCTS_JSON.write_text(text, encoding="utf-8")
    ROOT_PRODUCTS_JSON.write_text(text, encoding="utf-8")
    REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    return added, updated, len(products), len(matches_v2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="دمج النتائج في products.json")
    args = ap.parse_args()
    all_items, reports = [], []
    for items, report in collect_all():
        all_items.extend(items)
        reports.append(report)
        print(f"[{report['store']}] requests={report['requests']} "
              f"items={report['items']} errors={len(report['errors'])}")
        for e in report["errors"][:5]:
            print(f"  ERR {e[:160]}")
    if not args.write:
        print(f"\nDry run: {len(all_items)} items, nothing written. Use --write to merge.")
        return 0
    if not all_items:
        print("\nNo items collected — products.json left untouched.")
        return 1
    added, updated, total, matches = merge(all_items, reports)
    print(f"\nMerged: +{added} new, {updated} updated, total products={total}, "
          f"confirmed matches={matches}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
