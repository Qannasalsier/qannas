#!/usr/bin/env python3
"""محرك سحب قنّاص السريع والمهذب.

المبدأ: التوازي بين متاجر مختلفة فقط. داخل المتجر الواحد طلب واحد
في كل مرة وبفاصل زمني أدنى (3 ثوانٍ افتراضيًا)، وإيقاف فوري عند
403/429/CAPTCHA بلا إعادة محاولة وبلا التفاف. لا كتابة في بيانات
حية هنا أبدًا: النتائج ترجع في الذاكرة، ونقطة الاستئناف والكاش
ملفات اختيارية يحددها المستدعي.
"""
from __future__ import annotations
import gzip, hashlib, json, re, sys, threading, time
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "automation"))
try:
    from connectors.base import parse_jsonld_product, CAPTCHA_MARKERS, USER_AGENT
except Exception:  # نسخة مستقلة عند غياب automation
    parse_jsonld_product = None
    CAPTCHA_MARKERS = ("captcha", "are you a robot", "verify you are human")
    USER_AGENT = "QannasPriceBot/1.0 (+https://qannasalsier.com/about)"

STOP_STATUSES = {403, 429}
MIN_DELAY = 3.0

class BlockedError(RuntimeError):
    pass

@dataclass
class Job:
    store: str
    url: str
    category: str | None = None
    priority: float = 0.0
    meta: dict = field(default_factory=dict)

def score_job(job: Job, now=None) -> float:
    """أولوية ذكية: مقارنات وصيدات أولًا، ثم الأقدم تحديثًا."""
    m, s = job.meta, float(job.priority)
    if m.get("in_comparison"): s += 50
    if m.get("is_deal"): s += 30
    if m.get("price_watch"): s += 20
    stale = m.get("stale_hours")
    if stale is None and m.get("fetched_at"):
        try:
            dt = datetime.fromisoformat(str(m["fetched_at"]).replace("Z", "+00:00"))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            stale = ((now or datetime.now(timezone.utc)) - dt).total_seconds() / 3600
        except Exception:
            stale = None
    if stale: s += min(float(stale), 72) / 3.0   # حتى +24
    if m.get("never_fetched"): s += 15
    return round(s, 2)

def prioritize(jobs):
    for j in jobs: j.priority = score_job(j)
    return sorted(jobs, key=lambda j: -j.priority)

class DomainLimiter:
    """فاصل أدنى بين طلبات النطاق نفسه، مهما تعددت الخيوط."""
    def __init__(self, min_delay=MIN_DELAY):
        self.min_delay = max(0.0, float(min_delay))
        self._lock = threading.Lock(); self._last = {}
    def wait(self, url):
        host = urlparse(url).netloc.lower()
        with self._lock:
            now = time.monotonic()
            due = self._last.get(host, 0.0) + self.min_delay
            start = max(now, due)
            self._last[host] = start
        delay = start - time.monotonic()
        if delay > 0: time.sleep(delay)
        return host

class HttpFetcher:
    """جلب HTTPS فقط، ضغط gzip، طلبات مشروطة ETag/Last-Modified."""
    def __init__(self, timeout=40, max_bytes=25 * 1024 * 1024, allow_http=False):
        self.timeout, self.max_bytes, self.allow_http = timeout, max_bytes, allow_http
    def fetch(self, url, cache_entry=None):
        if not url.lower().startswith("https://") and not (
                self.allow_http and url.lower().startswith("http://127.0.0.1")):
            raise ValueError(f"refusing non-https URL: {url[:80]}")
        hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip",
                "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/json,application/xml;q=0.9,*/*;q=0.8"}
        if cache_entry:
            if cache_entry.get("etag"): hdrs["If-None-Match"] = cache_entry["etag"]
            if cache_entry.get("last_modified"): hdrs["If-Modified-Since"] = cache_entry["last_modified"]
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status, headers = resp.status, dict(resp.headers)
                raw = resp.read(self.max_bytes + 1)
                final = resp.geturl() or ""
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return 304, dict(e.headers or {}), b""
            if e.code in STOP_STATUSES:
                raise BlockedError(f"HTTP {e.code} from {url} — stopping this store") from e
            raise
        if status in STOP_STATUSES:
            raise BlockedError(f"HTTP {status} from {url} — stopping this store")
        headers["X-Final-Url"] = final
        if final and not final.lower().startswith("https://") and not self.allow_http:
            raise ValueError(f"redirect to non-https refused: {final[:80]}")
        if len(raw) > self.max_bytes:
            raise ValueError(f"response larger than {self.max_bytes} bytes refused")
        if headers.get("Content-Encoding", "").lower() == "gzip" and raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        low = raw[:20000].decode("utf-8", "replace").lower()
        if any(m.lower() in low for m in CAPTCHA_MARKERS):
            raise BlockedError(f"CAPTCHA/robot check at {url} — stopping this store")
        return status, headers, raw

def parse_product(body: bytes, job: Job):
    text = body.decode("utf-8", "replace")
    if parse_jsonld_product:
        item = parse_jsonld_product(text, job.url, job.store, job.category)
        if item: return item
    # احتياط: JSON مباشر (API/Feed) بشكل منتج واحد
    try:
        data = json.loads(text)
        if isinstance(data, dict) and data.get("title") and data.get("price") is not None:
            data.setdefault("store", job.store); data.setdefault("url", job.url)
            data.setdefault("category", job.category)
            data.setdefault("source_method", "json-api")
            data.setdefault("fetched_at", datetime.now(timezone.utc).isoformat())
            return data
    except Exception:
        pass
    return None

@dataclass
class StoreProfile:
    store: str; jobs: int = 0; requests: int = 0; items: int = 0
    unchanged: int = 0; errors: int = 0; blocked: bool = False
    seconds: float = 0.0; bytes: int = 0
    @property
    def items_per_min(self):
        return round(self.items / self.seconds * 60, 1) if self.seconds else 0.0

class Checkpoint:
    """سجل JSONL: كل رابط منجز يُكتب فورًا، والاستئناف يتخطاه."""
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.done = {}
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(line); self.done[r["url"]] = r
                except Exception: continue
    def record(self, url, item, unchanged=False):
        rec = {"url": url, "item": item, "unchanged": unchanged,
               "at": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            self.done[url] = rec
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

class PullEngine:
    def __init__(self, fetcher=None, min_delay=MIN_DELAY, cache=None,
                 checkpoint=None, parser=parse_product):
        self.fetcher = fetcher or HttpFetcher()
        self.limiter = DomainLimiter(min_delay)
        self.cache = cache if cache is not None else {}
        self.checkpoint = checkpoint or Checkpoint()
        self.parser = parser
        self._cache_lock = threading.Lock()

    def _pull_store(self, store, jobs):
        prof = StoreProfile(store=store, jobs=len(jobs))
        items, errors, t0 = [], [], time.monotonic()
        for job in jobs:  # داخل المتجر: تسلسلي دائمًا
            if job.url in self.checkpoint.done:
                rec = self.checkpoint.done[job.url]
                if rec.get("item"): items.append(rec["item"]); prof.items += 1
                prof.unchanged += 1
                continue
            self.limiter.wait(job.url)
            prof.requests += 1
            try:
                with self._cache_lock:
                    entry = dict(self.cache.get(job.url) or {})
                status, headers, body = self.fetcher.fetch(job.url, entry or None)
            except BlockedError as e:
                errors.append(str(e)); prof.errors += 1; prof.blocked = True
                break  # إيقاف فوري لهذا المتجر فقط
            except Exception as e:
                errors.append(f"{job.url}: {e}"); prof.errors += 1
                continue
            prof.bytes += len(body)
            if status == 304 and entry.get("item"):
                items.append(entry["item"]); prof.items += 1; prof.unchanged += 1
                self.checkpoint.record(job.url, entry["item"], unchanged=True)
                continue
            digest = hashlib.sha256(body).hexdigest()
            if entry.get("hash") == digest and entry.get("item"):
                items.append(entry["item"]); prof.items += 1; prof.unchanged += 1
                self.checkpoint.record(job.url, entry["item"], unchanged=True)
                continue
            item = self.parser(body, job)
            if not item:
                errors.append(f"{job.url}: no product price found"); prof.errors += 1
                continue
            items.append(item); prof.items += 1
            with self._cache_lock:
                self.cache[job.url] = {
                    "etag": headers.get("ETag") or headers.get("Etag"),
                    "last_modified": headers.get("Last-Modified"),
                    "hash": digest, "item": item}
            self.checkpoint.record(job.url, item)
        prof.seconds = round(time.monotonic() - t0, 3)
        return items, errors, prof

    def run(self, jobs, parallel=True):
        """parallel: خيط لكل متجر. sequential: متجرًا بعد متجر (للمقارنة)."""
        jobs = prioritize(list(jobs))
        by_store = {}
        for j in jobs: by_store.setdefault(j.store, []).append(j)
        t0 = time.monotonic()
        if parallel and len(by_store) > 1:
            with ThreadPoolExecutor(max_workers=len(by_store)) as ex:
                results = list(ex.map(lambda kv: self._pull_store(*kv), by_store.items()))
        else:
            results = [self._pull_store(s, js) for s, js in by_store.items()]
        wall = round(time.monotonic() - t0, 3)
        items = [i for r in results for i in r[0]]
        errors = [e for r in results for e in r[1]]
        profiles = [r[2] for r in results]
        seq_estimate = round(sum(p.seconds for p in profiles), 3)
        return {"items": items, "errors": errors, "profiles": profiles,
                "wall_s": wall, "sequential_estimate_s": seq_estimate,
                "speedup": round(seq_estimate / wall, 2) if wall else None,
                "items_per_min": round(len(items) / wall * 60, 1) if wall else 0}

def profile_table(result):
    rows = []
    for p in sorted(result["profiles"], key=lambda x: -x.seconds):
        rows.append({**asdict(p), "items_per_min": p.items_per_min})
    return rows
