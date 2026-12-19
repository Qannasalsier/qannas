#!/usr/bin/env python3
"""daily-health v2: one summary of the daily price run. Read-only.

New: expected-idle stores are info not noise, AliExpress diagnostic surfaced,
totals cross-checked, per-store status table in metrics.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, age_hours, default_base

EXPECTED = ["extra", "cazasouq", "infiniarc", "feeh", "kanaa", "microless",
            "aliexpress", "noon", "sharafdg"]
IDLE_OK = {"noon", "sharafdg"}  # بانتظار قبول/فيد — غيابهما متوقع حاليًا

def audit_daily(report_data: dict, max_age_hours=36,
                expect_products=1023, expect_matches=191) -> Report:
    r = Report("daily-health")
    daily = report_data.get("daily") or {}
    if not daily:
        r.add("fail", "no-daily", "لا قسم daily في تقرير التشغيل")
        return r
    stores = daily.get("stores") or {}
    table = {}
    for s in EXPECTED:
        info = stores.get(s) or {}
        items, errors = info.get("items"), info.get("errors") or []
        status = ("غائب" if s not in stores else "صفر" if not items
                  else "أخطاء جزئية" if errors else "سليم")
        table[s] = {"items": items, "errors": len(errors), "status": status}
    r.metrics.update(updated_at=daily.get("updated_at"),
                     total_products=daily.get("total_products"),
                     confirmed_matches=daily.get("confirmed_matches"), stores=table,
                     healthy_stores=sum(1 for v in table.values() if v["status"] == "سليم"))
    age = age_hours(daily.get("updated_at"))
    if age is None:
        r.add("warn", "no-run-time", "لا وقت تشغيل صالح")
    else:
        r.metrics["age_hours"] = round(age, 1)
        if age > max_age_hours:
            r.add("warn", "stale-run", "آخر تشغيل يومي قديم", f"{age:.0f} ساعة")
    if expect_products and daily.get("total_products") not in (None, expect_products):
        r.add("warn", "total-mismatch", "إجمالي منتجات التشغيل لا يطابق المتوقع",
              f"{daily.get('total_products')} != {expect_products}")
    if expect_matches and daily.get("confirmed_matches") not in (None, expect_matches):
        r.add("warn", "matches-mismatch", "مقارنات التشغيل لا تطابق المتوقع",
              f"{daily.get('confirmed_matches')} != {expect_matches}")
    for store in EXPECTED:
        info = stores.get(store)
        if info is None:
            level = "info" if store in IDLE_OK else "warn"
            r.add(level, "store-absent", f"متجر غائب من التشغيل: {store}",
                  "خامل متوقع بانتظار قبول" if store in IDLE_OK else "")
        elif not info.get("items"):
            diag = info.get("diagnostic") or {}
            detail = "; ".join((info.get("errors") or [])[:2])
            if diag:
                detail = f"رمز {diag.get('code')}: {diag.get('message')}"
            r.add("warn", "store-zero", f"متجر رجع صفر منتجات: {store}", detail)
        elif info.get("errors"):
            r.add("warn", "store-errors", f"أخطاء جزئية في {store}",
                  "; ".join(str(e)[:80] for e in info["errors"][:2]))
    preview = daily.get("aliexpress_preview") or {}
    if preview:
        r.metrics["aliexpress_preview"] = {k: preview.get(k) for k in
            ("raw", "accepted", "rejected", "merged", "sample_size") if k in preview}
        acc, sample = preview.get("accepted"), preview.get("sample_size") or len(preview.get("sample") or [])
        if acc and sample and acc > sample:
            r.add("info", "preview-sample-only",
                  "قائمة علي إكسبريس المقبولة أكبر من العينة المحفوظة",
                  f"مقبول {acc}، عينة {sample}")
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = audit_daily(json.loads(Path(a.report or Path(default_base()) / "collector/report.json").read_text(encoding="utf-8")))
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
