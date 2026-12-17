#!/usr/bin/env python3
"""تشغيل أتمتة أسعار قنّاص اليومية.

الاستخدام:
  python3 run_daily.py            # تجربة جافة: يجمع ويطبع، لا يكتب شيئًا
  python3 run_daily.py --write    # يدمج النتائج في collector/products.json

الدمج آمن: يحافظ على منتجات أمازون/لاعب والمطابقات الحالية، ويحدّث
منتجات المتاجر الجديدة بمفتاح (store, url) دون تكرار. عند فشل كل
المصادر لا يُلمس products.json.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from connectors import (aliexpress_api, cazasouq, extra, feeh, infiniarc,
                        jarir, kanaa, microless, noon_admitad, sharafdg_admitad)

HERE = Path(__file__).parent
PRODUCTS_JSON = HERE.parent / "collector" / "products.json"
SELECTED = HERE / "selected_products.json"


def collect_all():
    selected = json.loads(SELECTED.read_text(encoding="utf-8"))
    results = []
    for module, key in ((extra, "extra"), (jarir, "jarir"), (cazasouq, "cazasouq"),
                        (infiniarc, "infiniarc"), (feeh, "feeh"),
                        (kanaa, "kanaa"), (microless, "microless")):
        results.append(module.collect(selected.get(key, [])))
    results.append(noon_admitad.collect())
    results.append(sharafdg_admitad.collect())
    results.append(aliexpress_api.collect())
    return results


def merge(new_items):
    data = json.loads(PRODUCTS_JSON.read_text(encoding="utf-8"))
    products = data.get("products", [])
    index = {(p.get("store"), p.get("url")): i for i, p in enumerate(products)}
    added = updated = 0
    for it in new_items:
        key = (it["store"], it["url"])
        if key in index:
            products[index[key]].update(it)
            updated += 1
        else:
            index[key] = len(products)
            products.append(it)
            added += 1
    data["products"] = products
    PRODUCTS_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    return added, updated, len(products)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="دمج النتائج في products.json")
    args = ap.parse_args()

    all_items, reports = [], []
    for items, report in collect_all():
        all_items.extend(items)
        reports.append(report)
        print(f"[{report['store']}] requests={report['requests']} "
              f"items={report['items']} errors={report['errors']}")
        for it in items:
            print(f"  {it['store']}: {it['price']} {it.get('currency')} "
                  f"{it.get('availability')} — {it['title'][:80]}")

    if not args.write:
        print(f"\nDry run: {len(all_items)} items, nothing written. Use --write to merge.")
        return 0
    if not all_items:
        print("\nNo items collected — products.json left untouched.")
        return 1
    added, updated, total = merge(all_items)
    print(f"\nMerged: +{added} new, {updated} updated, total products={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
