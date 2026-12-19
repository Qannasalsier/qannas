#!/usr/bin/env python3
"""لوحة قياس — مهمة واحدة: تحويل نتائج تشغيل إلى HTML عربي RTL + JSON.

تقرأ مخرجات المسرّع (ومعه اختياريًا تقرير audit_guard وإحصائيات ذاكرة
القرارات ومحقق الصفحات) وتلخّص: أعداد، زمن، توزيع أسباب الرفض/الخطر،
أعلى المرشحين. بلا مكتبات خارجية وبلا شبكة وبلا أي تعديل على المدخلات.
"""
from __future__ import annotations

import argparse
import html
import json
from collections import Counter
from pathlib import Path


def _top_candidates(run: dict, limit=10) -> list:
    queue = run.get("queue") or run.get("all_candidates") \
        or run.get("candidates") or []
    out = []
    for c in sorted(queue, key=lambda x: -(x.get("score") or 0))[:limit]:
        a, b = c.get("a") or {}, c.get("b") or {}
        out.append({
            "pair_id": c.get("pair_id"), "score": c.get("score"),
            "verdict": c.get("verdict"),
            "saving_sar": c.get("saving_sar"), "saving_pct": c.get("saving_pct"),
            "flags": c.get("flags") or [],
            "a": {"store": a.get("store"), "title": a.get("title"),
                  "price_sar": a.get("price_sar", a.get("price")),
                  "url": a.get("url")},
            "b": {"store": b.get("store"), "title": b.get("title"),
                  "price_sar": b.get("price_sar", b.get("price")),
                  "url": b.get("url")},
        })
    return out


def build_summary(run: dict, audit: dict = None, memory_stats: dict = None,
                  verify_stats: dict = None) -> dict:
    """يلخّص تشغيلًا واحدًا في قاموس قابل للحفظ JSON والعرض HTML."""
    audit = audit if audit is not None else run.get("audit_guard")
    memory_stats = memory_stats if memory_stats is not None \
        else run.get("memory_stats")
    verify_stats = verify_stats if verify_stats is not None \
        else run.get("verify_stats")
    counts = run.get("counts") or {}
    queue = run.get("queue") or run.get("all_candidates") \
        or run.get("candidates") or []
    if not counts and queue:
        counts = dict(Counter(c.get("verdict") for c in queue))
    timings = run.get("timings_s") or {}
    summary = {
        "generated_at": run.get("generated_at"),
        "products": run.get("products"),
        "existing_matches": run.get("existing_matches"),
        "candidates_total": run.get("candidates_total", len(queue)),
        "counts": counts,
        "pairs_generated": run.get("pairs_generated"),
        "timings_s": timings,
        "total_seconds": timings.get("total"),
        "stats": run.get("stats") or {},
        "reject_reasons": run.get("prefilter_reject_reasons") or {},
        "top_candidates": _top_candidates(run),
    }
    if audit:
        summary["audit_guard"] = {
            k: audit.get(k) for k in
            ("total", "clean", "suspicious", "suspicious_accepted",
             "by_code", "by_reason")}
    if memory_stats:
        summary["memory_stats"] = memory_stats
    if verify_stats:
        summary["verify_stats"] = verify_stats
    return summary


def _esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _bars(distribution: dict) -> str:
    if not distribution:
        return "<p class='muted'>لا بيانات</p>"
    top = max(distribution.values()) or 1
    rows = []
    for label, value in sorted(distribution.items(), key=lambda kv: -kv[1]):
        pct = round(100 * value / top, 1)
        rows.append(
            f"<div class='bar-row'><span class='bar-label'>{_esc(label)}</span>"
            f"<span class='bar-track'><span class='bar-fill' "
            f"style='width:{pct}%'></span></span>"
            f"<span class='bar-value'>{_esc(value)}</span></div>")
    return "\n".join(rows)


def render_html(summary: dict) -> str:
    counts = summary.get("counts") or {}
    cards = [
        ("منتج", summary.get("products")),
        ("مقارنة قائمة", summary.get("existing_matches")),
        ("مرشح", summary.get("candidates_total")),
        ("قبول", counts.get("قبول", 0)),
        ("مراجعة", counts.get("مراجعة", 0)),
        ("زمن التشغيل (ث)", summary.get("total_seconds")),
    ]
    audit = summary.get("audit_guard")
    if audit:
        cards += [("سليم عند المدقق", audit.get("clean")),
                  ("مشبوه عند المدقق", audit.get("suspicious")),
                  ("مشبوه وحكمه قبول", audit.get("suspicious_accepted"))]
    cards_html = "\n".join(
        f"<div class='card'><div class='num'>{_esc(v if v is not None else '—')}</div>"
        f"<div class='lbl'>{_esc(k)}</div></div>" for k, v in cards)

    cand_rows = []
    for i, c in enumerate(summary.get("top_candidates") or [], 1):
        flags = "؛ ".join(c.get("flags") or [])
        cand_rows.append(
            "<tr>"
            f"<td>{i}</td><td>{_esc(c.get('verdict'))}</td>"
            f"<td>{_esc(c.get('score'))}</td>"
            f"<td>{_esc(c['a'].get('store'))}: {_esc(c['a'].get('title'))} "
            f"({_esc(c['a'].get('price_sar'))} ر.س)</td>"
            f"<td>{_esc(c['b'].get('store'))}: {_esc(c['b'].get('title'))} "
            f"({_esc(c['b'].get('price_sar'))} ر.س)</td>"
            f"<td>{_esc(c.get('saving_sar'))}</td>"
            f"<td class='flag'>{_esc(flags)}</td></tr>")
    cand_html = "\n".join(cand_rows) or \
        "<tr><td colspan='7' class='muted'>لا مرشحين</td></tr>"

    extra_sections = ""
    if audit and audit.get("by_reason"):
        extra_sections += ("<h2>توزيع علامات خطر المدقق</h2>"
                           + _bars(audit["by_reason"]))
    for title, key in (("ذاكرة القرارات", "memory_stats"),
                       ("محقق الصفحات", "verify_stats")):
        if summary.get(key):
            extra_sections += (
                f"<h2>{title}</h2><pre dir='ltr'>"
                f"{_esc(json.dumps(summary[key], ensure_ascii=False, indent=1))}</pre>")

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>لوحة قياس قنّاص — تشغيل المقارنات</title>
<style>
body{{font-family:system-ui,'Segoe UI',Tahoma,sans-serif;margin:24px;
background:#faf7f0;color:#1d1a14;line-height:1.6}}
h1{{font-size:22px}} h2{{font-size:17px;margin-top:28px}}
.muted{{color:#8a8171}} .flag{{color:#b3261e}}
.cards{{display:flex;flex-wrap:wrap;gap:12px}}
.card{{background:#fff;border:1px solid #e5ddcb;border-radius:12px;
padding:14px 20px;min-width:110px;text-align:center}}
.num{{font-size:26px;font-weight:700}} .lbl{{color:#8a8171;font-size:13px}}
.bar-row{{display:flex;align-items:center;gap:10px;margin:4px 0}}
.bar-label{{min-width:220px}} .bar-value{{min-width:48px;font-weight:600}}
.bar-track{{flex:1;background:#eee5d2;border-radius:6px;height:14px}}
.bar-fill{{display:block;height:100%;background:#c98a1b;border-radius:6px}}
table{{border-collapse:collapse;width:100%;background:#fff}}
th,td{{border:1px solid #e5ddcb;padding:8px;text-align:right;
vertical-align:top;font-size:14px}}
pre{{background:#fff;border:1px solid #e5ddcb;border-radius:8px;
padding:12px;overflow:auto;text-align:left}}
</style>
</head>
<body>
<h1>لوحة قياس قنّاص — تشغيل المقارنات</h1>
<p class="muted">وقت التشغيل: {_esc(summary.get('generated_at') or 'غير مذكور')}</p>
<div class="cards">
{cards_html}
</div>
<h2>توزيع أسباب رفض المصفاة</h2>
{_bars(summary.get('reject_reasons') or {})}
{extra_sections}
<h2>أعلى المرشحين</h2>
<table>
<thead><tr><th>#</th><th>الحكم</th><th>النقاط</th><th>الطرف الأول</th>
<th>الطرف الثاني</th><th>التوفير (ر.س)</th><th>أعلام</th></tr></thead>
<tbody>
{cand_html}
</tbody>
</table>
<p class="muted">لوحة قراءة فقط: لا تنشر ولا تعدّل بيانات الموقع؛
الاعتماد النهائي للمراجعة البشرية.</p>
</body>
</html>
"""


def write_dashboard(run: dict, out_dir, audit: dict = None,
                    memory_stats: dict = None, verify_stats: dict = None) -> dict:
    """يكتب dashboard.html + dashboard.json ويرجع المسارين والملخص."""
    summary = build_summary(run, audit=audit, memory_stats=memory_stats,
                            verify_stats=verify_stats)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html_path, json_path = out / "dashboard.html", out / "dashboard.json"
    html_path.write_text(render_html(summary), encoding="utf-8")
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    return {"html": str(html_path), "json": str(json_path), "summary": summary}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="لوحة قياس تشغيل المقارنات")
    ap.add_argument("--input", required=True, help="JSON تشغيل المسرّع")
    ap.add_argument("--audit", help="JSON تقرير audit_guard (اختياري)")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)

    run = json.loads(Path(args.input).read_text(encoding="utf-8"))
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8")) \
        if args.audit else None
    result = write_dashboard(run, args.out_dir, audit=audit)
    print(json.dumps({"html": result["html"], "json": result["json"],
                      "candidates_total": result["summary"]["candidates_total"]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
