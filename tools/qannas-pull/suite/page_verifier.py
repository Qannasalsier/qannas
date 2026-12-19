#!/usr/bin/env python3
"""محقق صفحات متوازٍ مهذب — مهمة واحدة: جلب صفحة المتجر وتدقيق هويتها.

قواعد ثابتة لا تُخترق:
- طلب واحد فقط لكل نطاق في اللحظة الواحدة (قفل لكل نطاق).
- فاصل ≥3 ثوانٍ بين بدايات الطلبات داخل النطاق نفسه (يُفرض، لا يُخفَّض).
- توقف فوري عن النطاق كله عند 403/429/CAPTCHA، بلا إعادة محاولة وبلا التفاف؛
  بقية النطاقات تكمل عاديًا.
- التوازي بين النطاقات المختلفة فقط، وبحد أقصى صغير.

التدقيق نفسه من identity_audit الموجود (audit_page) — هذه الأداة تجلب
بأدب وتسلّم، لا تعيد اختراع حكم الهوية. وضع dry-run لا يلمس الشبكة،
وfetcher قابل للحقن للاختبار دون شبكة.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from identity_audit import audit_page  # noqa: E402

MIN_INTERVAL_FLOOR = 3.0
STOP_STATUSES = {403, 429}
CAPTCHA_MARKERS = (
    "are you a robot", "verify you are human", "verify you're human",
    "g-recaptcha", "h-captcha", "hcaptcha", "cf-challenge",
    "attention required", "checking your browser",
    "تحقق أنك إنسان", "تحقق انك انسان", "أثبت أنك لست روبوت",
)


def _is_captcha(body) -> bool:
    if not body:
        return False
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) \
        else str(body)
    low = text.lower()
    return any(m in low for m in CAPTCHA_MARKERS)


def _normalize_fetch_result(raw, url) -> dict:
    """يقبل من fetcher المحقون: dict أو (status, body, final_url) أو (status, body)."""
    if isinstance(raw, dict):
        return {"status": raw.get("status"), "body": raw.get("body") or b"",
                "final_url": raw.get("final_url") or url}
    if isinstance(raw, (tuple, list)):
        status = raw[0] if len(raw) > 0 else None
        body = raw[1] if len(raw) > 1 else b""
        final = raw[2] if len(raw) > 2 else url
        return {"status": status, "body": body or b"", "final_url": final or url}
    return {"status": None, "body": b"", "final_url": url,
            "error": f"fetcher رجع نوعًا غير مفهوم: {type(raw).__name__}"}


class PolitePageVerifier:
    """fetcher(url) -> dict|tuple. clock/sleep قابلان للحقن لاختبار الفاصل
    دون انتظار حقيقي. dry_run=True يعني صفر طلبات شبكة."""

    def __init__(self, fetcher=None, min_interval=MIN_INTERVAL_FLOOR,
                 max_workers=4, timeout=15, dry_run=False,
                 clock=time.monotonic, sleep=time.sleep,
                 user_agent="QannasPageVerifier/1.0"):
        # الأرضية 3 ثوانٍ قاعدة ثابتة: طلب أصغر يُرفع إليها ولا يُحترم
        self.min_interval = max(MIN_INTERVAL_FLOOR, float(min_interval))
        self.max_workers = max(1, min(int(max_workers), 8))
        self.timeout = timeout
        self.dry_run = dry_run
        self.clock, self.sleep = clock, sleep
        self.user_agent = user_agent
        self.fetcher = fetcher or self._urllib_fetch
        self.blocked_hosts: dict = {}   # host -> سبب التوقف
        self.fetch_log: list = []       # {url, host, started_at, status}
        self._locks: dict = {}
        self._last_start: dict = {}
        self._guard = threading.Lock()
        self._stats = {"fetched": 0, "skipped_blocked": 0, "dry_run": 0,
                       "errors": 0}

    # ---------- جلب افتراضي: طلب واحد، بلا إعادة ----------
    def _urllib_fetch(self, url):
        req = urllib.request.Request(url, headers={
            "User-Agent": self.user_agent,
            "Accept-Language": "ar,en;q=0.8"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return {"status": r.status, "body": r.read(2_000_000),
                        "final_url": r.geturl()}
        except urllib.error.HTTPError as e:
            return {"status": e.code, "body": b"", "final_url": url}

    def _host_lock(self, host):
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())

    # ---------- قلب الأدب ----------
    def fetch(self, url: str) -> dict:
        host = urlparse(url).netloc.lower()
        if self.dry_run:
            with self._guard:
                self._stats["dry_run"] += 1
            return {"url": url, "host": host, "status": None, "body": b"",
                    "final_url": url, "dry_run": True,
                    "reason_ar": "وضع جاف: لم يُطلب شيء من الشبكة"}
        with self._host_lock(host):  # طلب واحد لكل نطاق في اللحظة
            with self._guard:
                blocked_reason = self.blocked_hosts.get(host)
            if blocked_reason:
                with self._guard:
                    self._stats["skipped_blocked"] += 1
                return {"url": url, "host": host, "status": None, "body": b"",
                        "final_url": url, "blocked_host": True,
                        "reason_ar": f"النطاق متوقف ({blocked_reason}) — لا طلب جديد"}
            last = self._last_start.get(host)
            if last is not None:
                wait = self.min_interval - (self.clock() - last)
                if wait > 0:
                    self.sleep(wait)
            started = self.clock()
            self._last_start[host] = started
            try:
                raw = self.fetcher(url)
            except Exception as e:  # خطأ شبكة: يُسجَّل ولا يُعاد أبدًا
                with self._guard:
                    self._stats["errors"] += 1
                    self.fetch_log.append({"url": url, "host": host,
                                           "started_at": started,
                                           "status": None})
                return {"url": url, "host": host, "status": None, "body": b"",
                        "final_url": url, "error": type(e).__name__,
                        "reason_ar": "خطأ جلب — سُجّل بلا إعادة محاولة"}
            page = _normalize_fetch_result(raw, url)
            status = page["status"]
            captcha = _is_captcha(page["body"])
            stop_reason = None
            if status in STOP_STATUSES:
                stop_reason = f"رجع {status}"
            elif captcha:
                stop_reason = "CAPTCHA/فحص روبوت"
            with self._guard:
                self._stats["fetched"] += 1
                self.fetch_log.append({"url": url, "host": host,
                                       "started_at": started, "status": status})
                if stop_reason:
                    self.blocked_hosts[host] = stop_reason
            return {"url": url, "host": host, "status": status,
                    "body": page["body"], "final_url": page["final_url"],
                    "captcha": captcha,
                    "blocked_host": bool(stop_reason),
                    "reason_ar": (f"توقف النطاق فورًا: {stop_reason}" if stop_reason
                                  else "جُلبت الصفحة")}

    # ---------- تحقق منتج/زوج ----------
    def verify_product(self, displayed: dict) -> dict:
        url = displayed.get("url") or ""
        page = self.fetch(url)
        base = {"store": displayed.get("store"), "url": url,
                "status": page["status"], "host": page["host"]}
        if page.get("dry_run"):
            return {**base, "verdict": "غير متحقق", "dry_run": True,
                    "hard": [], "soft": [], "reason_ar": page["reason_ar"]}
        if page.get("blocked_host") or page.get("error") or page["status"] != 200:
            return {**base, "verdict": "غير متحقق",
                    "blocked_host": bool(page.get("blocked_host")),
                    "hard": [], "soft": [],
                    "reason_ar": page.get("reason_ar") or
                                 f"الصفحة رجعت {page['status']}"}
        audit = audit_page(displayed, page["body"], url,
                           page["final_url"], page["status"])
        return {**base, "verdict": audit["verdict"], "hard": audit["hard"],
                "soft": audit["soft"], "evidence": audit["evidence"],
                "reason_ar": ("الصفحة تطابق المعروض" if audit["verdict"] == "مطابق"
                              else "الصفحة لا تثبت المعروض — محجوز")}

    def verify_candidate(self, candidate: dict) -> dict:
        checks = [self.verify_product(candidate[s]) for s in ("a", "b")]
        verdicts = [c["verdict"] for c in checks]
        if any(v == "محجوز" for v in verdicts):
            overall = "محجوز"
        elif all(v == "مطابق" for v in verdicts):
            overall = "مطابق"
        else:
            overall = "غير متحقق"
        return {"pair_id": candidate.get("pair_id"), "verdict": overall,
                "checks": checks}

    def verify_candidates(self, candidates, limit=None) -> dict:
        """توازٍ بين النطاقات؛ داخل النطاق تسلسل مهذب بالقفل والفاصل."""
        items = list(candidates)[:limit] if limit else list(candidates)
        if not items:
            return {"results": [], "stats": self.stats()}
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            results = list(ex.map(self.verify_candidate, items))
        return {"results": results, "stats": self.stats()}

    def stats(self) -> dict:
        with self._guard:
            return {**self._stats,
                    "blocked_hosts": dict(self.blocked_hosts),
                    "min_interval_s": self.min_interval}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="محقق صفحات مهذب (جاف افتراضيًا؛ الشبكة بـ --live فقط)")
    ap.add_argument("--input", required=True, help="JSON مرشحين (queue/candidates)")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--live", action="store_true",
                    help="طلبات شبكة حقيقية مهذبة؛ بدونها dry-run")
    ap.add_argument("--output", help="ملف نتائج JSON")
    args = ap.parse_args(argv)

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    candidates = data if isinstance(data, list) else (
        data.get("queue") or data.get("all_candidates")
        or data.get("candidates") or [])
    verifier = PolitePageVerifier(dry_run=not args.live)
    out = verifier.verify_candidates(candidates, limit=args.limit)
    summary = {"dry_run": not args.live, "checked": len(out["results"]),
               "verdicts": {}, "stats": out["stats"]}
    for r in out["results"]:
        summary["verdicts"][r["verdict"]] = summary["verdicts"].get(r["verdict"], 0) + 1
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.output:
        Path(args.output).write_text(
            json.dumps(out, ensure_ascii=False, indent=1, default=str),
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
