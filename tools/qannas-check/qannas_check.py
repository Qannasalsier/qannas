#!/usr/bin/env python3
"""qannas-check: unified pre-send gate. Read-only; never publishes or edits data."""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_file
from text_audit import audit_text
from sync_verify import audit_sync

SECRET_PATTERNS = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private-key"),
    (r"\bghp_[A-Za-z0-9]{20,}", "github-token"),
    (r"\bAKIA[0-9A-Z]{16}\b", "aws-key"),
    (r"(?i)(app[_-]?secret|api[_-]?key|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]", "secret-assignment"),
    (r"\bsk-[A-Za-z0-9_-]{20,}", "api-key-sk"),
    (r"\bxox[baprs]-[A-Za-z0-9-]{10,}", "slack-token"),
    (r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.", "jwt"),
    (r"(?i)bearer\s+[A-Za-z0-9._-]{24,}", "bearer-token"),
]
ALLOWED_STORAGE_KEYS = {"qannas:favorites:v1", "qannas:recent-searches:v1",
                        "qannas:theme:v1", "qannas:search-history:v1",
                        "qannas:recent-searches-off:v1", "qannas:ticker-paused:v1"}

def audit_data(base: Path, expect_products=None, expect_matches=None) -> Report:
    r = Report("qannas-check")
    index = site_file(base, "index.html").read_text(encoding="utf-8")
    data = json.loads(site_file(base, "products.json").read_text(encoding="utf-8"))
    products = data.get("products", [])
    matches = data.get("matches_v2", [])
    r.metrics.update(products=len(products), matches=len(matches), updated_at=data.get("updated_at"),
                     stores=dict(Counter(p.get("store") for p in products)))
    if expect_products is not None and len(products) != expect_products:
        r.add("fail", "product-count", "عدد المنتجات تغيّر عن المتوقع", f"{len(products)} != {expect_products}")
    if expect_matches is not None and len(matches) != expect_matches:
        r.add("fail", "match-count", "عدد المقارنات تغيّر عن المتوقع", f"{len(matches)} != {expect_matches}")
    if "mitgo-verification" not in index:
        r.add("fail", "mitgo-missing", "وسم mitgo-verification مفقود")
    bad_url = [p for p in products if not str(p.get("url", "")).startswith("https://")]
    if bad_url:
        r.add("fail", "non-https-url", "روابط شراء غير HTTPS", len(bad_url))
    bad_price = [p for p in products if not isinstance(p.get("price_sar"), (int, float)) or p["price_sar"] <= 0]
    if bad_price:
        r.add("fail", "bad-price", "أسعار غير صالحة", len(bad_price))
    bad_tax = [p for p in products if not isinstance(p.get("tax_included"), bool)]
    if bad_tax:
        r.add("warn", "tax-flag-missing", "منتجات بلا حالة ضريبة مؤكدة", len(bad_tax))
    amazon = [p for p in products if p.get("store") == "amazon"]
    untagged = [p for p in amazon if "tag=qannasalsier-21" not in str(p.get("url", ""))]
    r.metrics["amazon_products"] = len(amazon)
    if untagged:
        r.add("warn", "amazon-tag", "روابط أمازون بلا معرف قنّاص", len(untagged))
    dup_urls = [u for u, c in Counter(p.get("url") for p in products).items() if c > 1]
    if dup_urls:
        r.add("warn", "duplicate-urls", "روابط منتجات مكررة", len(dup_urls))
    # document / privacy / security surface
    for needle, code, msg in [
        ('lang="ar"', "lang-missing", "لغة الصفحة ليست ar"),
        ('dir="rtl"', "dir-missing", "اتجاه الصفحة ليس rtl"),
        ("Content-Security-Policy", "csp-missing", "سياسة أمان المحتوى مفقودة"),
        ("referrer", "referrer-missing", "سياسة الإحالة مفقودة"),
        ("og:image", "og-image-missing", "صورة مشاركة مفقودة"),
        ("rel=\"icon\"", "favicon-missing", "أيقونة موقع مفقودة"),
    ]:
        if needle not in index:
            r.add("warn", code, msg)
    if "sessionStorage" in index:
        r.add("warn", "session-storage", "استخدام sessionStorage في الصفحة")
    if "document.cookie" in index:
        r.add("fail", "cookies", "استخدام كوكيز في الصفحة")
    keys = set(re.findall(r"qannas:[a-z-]+:v\d+", index))
    r.metrics["storage_keys"] = sorted(keys)
    unknown = keys - ALLOWED_STORAGE_KEYS
    if unknown:
        r.add("warn", "unknown-storage-key", "مفاتيح تخزين محلي غير معروفة", sorted(unknown))
    ext_scripts = sorted(set(re.findall(r'<script[^>]+src="https://([^"/]+)', index)))
    r.metrics["external_script_hosts"] = ext_scripts
    if ext_scripts:
        r.add("warn", "external-scripts", "سكربتات خارجية في الصفحة", ext_scripts)
    for pattern, code in SECRET_PATTERNS:
        if re.search(pattern, index):
            r.add("fail", code, "نمط سر محتمل داخل index.html")
    return r

def run_existing_tests(base: Path) -> Report:
    r = Report("existing-tests")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    files = sorted((base / "automation/tests").glob("test_*.py"))
    def run_one(f):
        proc = subprocess.run([sys.executable, str(f)], capture_output=True,
                              text=True, env=env, timeout=300)
        return f, proc
    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for f, proc in ex.map(run_one, files):
            results[f.name] = proc.returncode
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
                r.add("fail", "existing-tests", f"اختبار حالي فشل: {f.name}", " | ".join(tail))
    r.metrics["files"] = results
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=default_base())
    ap.add_argument("--expect-products", type=int, default=1023)
    ap.add_argument("--expect-matches", type=int, default=191)
    ap.add_argument("--live"); ap.add_argument("--preview")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--visual", action="store_true", help="also run visual-measure")
    ap.add_argument("--all-tools", action="store_true",
                    help="also run data-guard, daily-health, link-audit, review-queue")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    base = Path(a.base)
    _t0 = time.time()
    report = audit_data(base, a.expect_products, a.expect_matches)
    report.merge(audit_text(site_file(base, "index.html").read_text(encoding="utf-8")))
    report.merge(audit_sync(base, a.live, a.preview))
    if not a.skip_tests:
        report.merge(run_existing_tests(base))
    if a.visual:
        from visual_measure import measure
        report.merge(measure(base))
    if a.all_tools:
        from data_guard import audit_data_guard
        from daily_health import audit_daily
        from link_audit import audit_links
        from review_queue import build_queue, candidates_from_report
        data = json.loads(site_file(base, "products.json").read_text(encoding="utf-8"))
        report.merge(audit_data_guard(data))
        report_data = json.loads((base / "collector/report.json").read_text(encoding="utf-8"))
        report.merge(audit_daily(report_data))
        report.merge(audit_links(data["products"],
                                 site_file(base, "index.html").read_text(encoding="utf-8")))
        queue_report, _ = build_queue(candidates_from_report(report_data), data["products"])
        report.merge(queue_report)
    report.metrics["gate_duration_s"] = round(time.time() - _t0, 2)
    report.print(a.json)
    return 0 if report.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
