#!/usr/bin/env python3
"""link-audit v2: offline link/image/coupon checks; optional spaced online sample.

New: malformed/duplicate URLs, wrong Amazon tag value, coupon near-expiry,
deterministic spread sample online (not just first items). Stops a store on
403/429, no workaround. Read-only.
"""
from __future__ import annotations
import argparse, json, re, sys, time, urllib.request, urllib.error
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_file

def audit_links(products: list, index_html: str, today: date | None = None) -> Report:
    r = Report("link-audit")
    today = today or date.today()
    r.metrics["products"] = len(products)
    non_https, malformed = [], []
    for p in products:
        u = str(p.get("url", ""))
        if not u.startswith("https://"):
            non_https.append(p)
        elif not urlparse(u).netloc or " " in u:
            malformed.append(p)
    if non_https: r.add("fail", "non-https", "روابط شراء غير HTTPS", len(non_https))
    if malformed: r.add("fail", "malformed-url", "روابط شراء مشوهة", len(malformed))
    dup = [u for u, c in Counter(p.get("url") for p in products).items() if c > 1]
    if dup: r.add("warn", "duplicate-urls", "روابط منتجات مكررة", len(dup))
    bad_img = [p for p in products if p.get("image") and not str(p["image"]).startswith("https://")]
    no_img = [p for p in products if not p.get("image")]
    if bad_img: r.add("warn", "image-non-https", "صور غير HTTPS", len(bad_img))
    if no_img: r.add("warn", "image-missing", "منتجات بلا صورة", len(no_img))
    r.metrics["image_hosts"] = dict(Counter(
        urlparse(str(p.get("image", ""))).netloc for p in products if p.get("image")).most_common(8))
    amazon = [p for p in products if p.get("store") == "amazon"]
    untagged, wrong_tag = [], []
    for p in amazon:
        tags = parse_qs(urlparse(str(p.get("url", ""))).query).get("tag", [])
        if not tags: untagged.append(p)
        elif "qannasalsier-21" not in tags: wrong_tag.append(p)
    if untagged: r.add("warn", "amazon-tag", "روابط أمازون بلا معرف قنّاص", len(untagged))
    if wrong_tag: r.add("fail", "amazon-wrong-tag", "روابط أمازون بمعرف غير قنّاص", len(wrong_tag))
    r.metrics["hosts"] = dict(Counter(urlparse(str(p.get("url", ""))).netloc
                                      for p in products).most_common())
    coupons = []
    for m in re.finditer(r"code\s*:\s*['\"]([A-Z0-9]{3,})['\"].{0,300}?(\d{4}-\d{2}-\d{2})",
                         index_html, re.S):
        code, expiry = m.group(1), date.fromisoformat(m.group(2))
        days = (expiry - today).days
        coupons.append({"code": code, "expiry": str(expiry), "days_left": days,
                        "expired": days < 0})
        if days < 0:
            r.add("fail", "coupon-expired", f"كود منتهٍ ما زال في الصفحة: {code}", str(expiry))
        elif days <= 14:
            r.add("warn", "coupon-expiring", f"كود يقترب انتهاؤه: {code}", f"{days} يوم")
    r.metrics["coupons"] = coupons
    if "عمولة" not in index_html:
        r.add("warn", "disclosure-missing", "إفصاح العمولة غير ظاهر في الصفحة")
    return r

def _spread(items: list, n: int) -> list:
    if len(items) <= n: return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]

def online_sample(products: list, per_store=2, delay=3.0) -> Report:
    r = Report("link-audit-online")
    by_store: dict[str, list] = {}
    for p in products:
        by_store.setdefault(p.get("store"), []).append(p)
    checked = []
    for store, items in by_store.items():
        for p in _spread(items, per_store):
            url = p.get("url")
            try:
                req = urllib.request.Request(url, method="HEAD",
                                             headers={"User-Agent": "qannas-link-audit/2.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    checked.append({"store": store, "status": resp.status})
            except urllib.error.HTTPError as e:
                checked.append({"store": store, "status": e.code})
                if e.code in (403, 429):
                    r.add("warn", "store-blocked", f"{store} حجب الفحص ({e.code}) — توقفنا عنه")
                    break
                r.add("warn", "link-http-error", f"رابط {store} رد {e.code}", url)
            except Exception as e:
                r.add("warn", "link-error", f"تعذر فحص رابط {store}", e)
            time.sleep(delay)
    r.metrics["checked"] = checked
    r.metrics["status_counts"] = dict(Counter(str(c["status"]) for c in checked))
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=default_base())
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--per-store", type=int, default=2)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    base = Path(a.base)
    products = json.loads(site_file(base, "products.json").read_text(encoding="utf-8"))["products"]
    r = audit_links(products, site_file(base, "index.html").read_text(encoding="utf-8"))
    if a.online:
        r.merge(online_sample(products, a.per_store))
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
