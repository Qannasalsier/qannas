#!/usr/bin/env python3
"""ذاكرة قرارات مستقلة لأزواج المقارنات — مهمة واحدة: التذكّر والتخطي.

تسجّل قرارًا بشريًا (قبول/رفض/مراجعة بشرية) مع بصمة ولقطة كل طرف
(العنوان/السعر/التوفر). عند إعادة الفحص: إن لم يتغير شيء يُتخطى الزوج،
وإن تغيّر عنوان أو سعر أو توفر يُعاد فتحه للمراجعة من جديد، لأن القرار
القديم اتُّخذ على بيانات لم تعد قائمة.

لا تولّد مرشحين ولا تحكم على الهوية ولا تجلب صفحات؛ تلك مهام غيرها.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = {
    "قبول": "قبول", "accept": "قبول", "accepted": "قبول",
    "رفض": "رفض", "reject": "رفض", "rejected": "رفض",
    "مراجعة": "مراجعة بشرية", "مراجعة بشرية": "مراجعة بشرية",
    "review": "مراجعة بشرية", "human_review": "مراجعة بشرية",
}
TRACKED_FIELDS = ("title", "price", "availability")
FIELD_AR = {"title": "العنوان", "price": "السعر", "availability": "التوفر"}


def _norm_title(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _norm_price(p: dict):
    for k in ("price_sar", "price"):
        try:
            v = float(p.get(k))
        except (TypeError, ValueError):
            continue
        if v > 0:
            return round(v, 2)
    return None


def _norm_availability(v) -> str:
    s = str(v or "").strip().lower().replace(" ", "_")
    if "instock" in s or s in ("in_stock", "available", "متوفر"):
        return "in_stock"
    if "outofstock" in s or s in ("out_of_stock", "soldout", "sold_out", "غير_متوفر"):
        return "out_of_stock"
    if "preorder" in s or s == "pre_order":
        return "preorder"
    return s


def side_key(p: dict) -> str:
    return f"{p.get('store') or ''}|{p.get('url') or ''}"


def pair_id(a: dict, b: dict) -> str:
    """نفس اشتقاق المسرّع (store|url مرتبًا) حتى تتطابق المعرّفات بين الأدوات."""
    raw = "|".join(sorted((side_key(a), side_key(b))))
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def snapshot(p: dict) -> dict:
    """لقطة الحقول التي يُبطل تغيّرها القرار، مع بصمتها."""
    snap = {
        "key": side_key(p),
        "title": _norm_title(p.get("title")),
        "price": _norm_price(p),
        "availability": _norm_availability(p.get("availability")),
    }
    raw = json.dumps(snap, ensure_ascii=False, sort_keys=True)
    snap["fingerprint"] = hashlib.sha256(raw.encode()).hexdigest()[:20]
    return snap


def pair_fingerprint(a: dict, b: dict) -> str:
    fps = sorted((snapshot(a)["fingerprint"], snapshot(b)["fingerprint"]))
    return hashlib.sha256("|".join(fps).encode()).hexdigest()[:20]


def _changed_fields(old: dict, new: dict) -> list:
    out = []
    for f in TRACKED_FIELDS:
        ov, nv = old.get(f), new.get(f)
        if f == "price":
            if (ov is None) != (nv is None) or (
                    ov is not None and nv is not None and abs(ov - nv) > 0.01):
                out.append(f)
        elif ov != nv:
            out.append(f)
    return out


class DecisionMemory:
    """قرارات محفوظة في JSON واحد (اختياري) + عدّادات تخطٍّ للتشغيل الحالي."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.decisions: dict = {}
        self.corrupt_file = False
        self._checks = {"checked": 0, "skipped": 0, "reopened": 0, "new": 0}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.decisions = data.get("decisions") or {}
            except Exception:
                self.corrupt_file = True  # ذاكرة تالفة لا توقف العمل؛ تبدأ فارغة

    # ---------- تسجيل ----------
    def record(self, a: dict, b: dict, decision: str, note: str = "",
               reviewer: str = "") -> dict:
        dec = DECISIONS.get(str(decision).strip().lower())
        if dec is None:
            raise ValueError(f"قرار غير معروف: {decision!r} "
                             f"(المسموح: قبول/رفض/مراجعة بشرية)")
        pid = pair_id(a, b)
        entry = {
            "pair_id": pid,
            "decision": dec,
            "note": note,
            "reviewer": reviewer,
            "pair_fingerprint": pair_fingerprint(a, b),
            "sides": sorted((snapshot(a), snapshot(b)), key=lambda s: s["key"]),
            "decided_at": datetime.now(timezone.utc).isoformat(),
        }
        self.decisions[pid] = entry
        return entry

    def record_candidate(self, candidate: dict, decision: str, **kw) -> dict:
        return self.record(candidate["a"], candidate["b"], decision, **kw)

    # ---------- فحص ----------
    def check(self, a: dict, b: dict, count: bool = True) -> dict:
        """{status: تخطي|أعيد فتحه|جديد, decision, changed:[...], reason_ar}"""
        pid = pair_id(a, b)
        entry = self.decisions.get(pid)
        if count:
            self._checks["checked"] += 1
        if entry is None:
            if count:
                self._checks["new"] += 1
            return {"pair_id": pid, "status": "جديد", "decision": None,
                    "changed": [], "reason_ar": "لا قرار سابق لهذا الزوج"}
        old_by_key = {s["key"]: s for s in entry.get("sides") or []}
        changed = []
        for p in (a, b):
            new = snapshot(p)
            old = old_by_key.get(new["key"])
            if old is None:
                changed.append({"side": new["key"], "fields": ["identity"],
                                "reason_ar": "طرف غير موجود في القرار السابق"})
                continue
            fields = _changed_fields(old, new)
            if fields:
                changed.append({
                    "side": new["key"], "fields": fields,
                    "old": {f: old.get(f) for f in fields},
                    "new": {f: new.get(f) for f in fields},
                    "reason_ar": "تغيّر " + " و".join(
                        FIELD_AR.get(f, f) for f in fields)})
        if changed:
            if count:
                self._checks["reopened"] += 1
            return {"pair_id": pid, "status": "أعيد فتحه",
                    "decision": entry.get("decision"), "changed": changed,
                    "reason_ar": "؛ ".join(c["reason_ar"] for c in changed) +
                                 " — القرار السابق لم يعد صالحًا"}
        if count:
            self._checks["skipped"] += 1
        return {"pair_id": pid, "status": "تخطي",
                "decision": entry.get("decision"), "changed": [],
                "reason_ar": f"قرار سابق ({entry.get('decision')}) والبيانات لم تتغير"}

    def check_candidate(self, candidate: dict, **kw) -> dict:
        return self.check(candidate["a"], candidate["b"], **kw)

    def filter_candidates(self, candidates) -> dict:
        """يقسم المرشحين: يُتخطى (قرار ثابت) / يحتاج نظرًا (جديد أو أعيد فتحه)."""
        skipped, todo = [], []
        for c in candidates:
            r = self.check_candidate(c)
            (skipped if r["status"] == "تخطي" else todo).append(
                {**c, "memory": r})
        return {"skipped": skipped, "todo": todo, "stats": self.stats()}

    # ---------- إحصائيات وحفظ ----------
    def stats(self) -> dict:
        by_decision: dict = {}
        for e in self.decisions.values():
            by_decision[e.get("decision")] = by_decision.get(e.get("decision"), 0) + 1
        checked = self._checks["checked"]
        return {
            "stored_decisions": len(self.decisions),
            "by_decision": by_decision,
            **self._checks,
            "skip_rate": round(self._checks["skipped"] / checked, 4) if checked else 0.0,
        }

    def save(self, path=None) -> None:
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("لا مسار لحفظ الذاكرة")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(
            {"version": 1, "decisions": self.decisions},
            ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(target)  # كتابة ذرية: لا ملف نصف مكتوب عند الانقطاع
        self.path = target


def _candidates_from(data):
    if isinstance(data, list):
        return data
    for k in ("queue", "all_candidates", "candidates"):
        if isinstance(data.get(k), list):
            return data[k]
    return []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ذاكرة قرارات أزواج المقارنات")
    ap.add_argument("--memory", required=True, help="ملف ذاكرة JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats", help="إحصائيات القرارات المخزنة")
    f = sub.add_parser("filter", help="تقسيم مرشحين JSON إلى متخطى/يحتاج نظرًا")
    f.add_argument("--input", required=True)
    f.add_argument("--output", help="ملف مخرجات (افتراضي: stdout ملخص فقط)")
    args = ap.parse_args(argv)

    mem = DecisionMemory(args.memory)
    if args.cmd == "stats":
        print(json.dumps(mem.stats(), ensure_ascii=False, indent=1))
        return 0
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = mem.filter_candidates(_candidates_from(data))
    print(json.dumps(result["stats"], ensure_ascii=False, indent=1))
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
