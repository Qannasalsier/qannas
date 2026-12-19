#!/usr/bin/env python3
"""sync-verify v2: copy drift. Read-only, never syncs.

New: sha256+size, first-diff offset, automation-copy drift, capped remote fetch.
"""
from __future__ import annotations
import argparse, hashlib, json, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_file

def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def first_diff(a: bytes, b: bytes):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i
    return min(len(a), len(b)) if len(a) != len(b) else None

def audit_sync(base: Path, live_url: str | None = None, preview_url: str | None = None) -> Report:
    r = Report("sync-verify")
    if (base / "deploy").is_dir():
        groups = {
            "index": ["deploy/index.html", "deploy/qannas-preview.html", "deploy/upload/index.html"],
            "products": ["deploy/products.json", "deploy/upload/products.json"],
        }
    else:  # repository-root layout: single copies, nothing to drift
        groups = {"index": ["index.html"], "products": ["products.json"]}
    for name, rels in groups.items():
        info, bodies = {}, {}
        for rel in rels:
            p = base / rel
            if not p.exists():
                r.add("fail", "missing-copy", f"نسخة مفقودة: {rel}")
                continue
            bodies[rel] = p.read_bytes()
            info[rel] = {"sha256": sha(bodies[rel])[:16], "bytes": len(bodies[rel]),
                         "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()}
        r.metrics[name] = info
        if len({v["sha256"] for v in info.values()}) > 1:
            ref = rels[0]
            diffs = {rel: first_diff(bodies[ref], bodies[rel]) for rel in bodies if rel != ref}
            r.add("fail", "copy-drift", f"انحراف نسخ {name}", f"أول اختلاف بايت: {diffs}")
    # automation copy inside upload/ is known to lag: warn with specifics.
    auto, up = base / "automation", base / "deploy/upload/automation"
    if auto.is_dir() and up.is_dir():
        a_files = {str(p.relative_to(auto)) for p in auto.rglob("*.py")}
        u_files = {str(p.relative_to(up)) for p in up.rglob("*.py")}
        changed = sorted(f for f in a_files & u_files
                         if sha((auto / f).read_bytes()) != sha((up / f).read_bytes()))
        r.metrics["automation_copy"] = {"source_py": len(a_files), "upload_py": len(u_files),
                                        "missing_in_upload": len(a_files - u_files),
                                        "changed": changed}
        if a_files != u_files or changed:
            r.add("warn", "automation-copy-drift",
                  "نسخة automation داخل upload ناقصة/مختلفة عن الأصل",
                  f"مفقود {len(a_files - u_files)}، مختلف {changed}")
    root_products = base / "products.json"
    if (base / "deploy").is_dir() and root_products.exists():
        try:
            n = len(json.loads(root_products.read_text(encoding="utf-8")).get("products", []))
            live_n = len(json.loads(site_file(base, "products.json").read_text(encoding="utf-8")).get("products", []))
            r.metrics["root_products_count"] = n
            if n != live_n:
                r.add("warn", "stale-root-products",
                      "products.json في الجذر قديم ولا يقرأه الموقع", f"{n} مقابل {live_n}")
        except Exception as e:
            r.add("warn", "root-products-unreadable", "تعذر قراءة products.json الجذر", e)
    local_body = site_file(base, "index.html").read_bytes() if site_file(base, "index.html").exists() else b""
    for label, url in (("live", live_url), ("preview", preview_url)):
        if not url:
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "qannas-sync-verify/2.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read(2_000_000)
                ctype = resp.headers.get_content_type()
            match = sha(body) == sha(local_body)
            r.metrics[label] = {"url": url, "sha256": sha(body)[:16], "bytes": len(body),
                                "content_type": ctype, "matches_local": match}
            if not match:
                r.add("warn", f"{label}-differs",
                      f"{'الحي' if label=='live' else 'المعاينة'} لا يطابق ملف العمل (قد يكون كاش أو نشر أقدم)",
                      f"أول اختلاف بايت: {first_diff(local_body, body)}")
        except Exception as e:
            r.add("warn", f"{label}-fetch-failed", f"تعذر جلب {label}", e)
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=default_base())
    ap.add_argument("--live"); ap.add_argument("--preview")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = audit_sync(Path(a.base), a.live, a.preview)
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
