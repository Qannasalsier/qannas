#!/usr/bin/env python3
"""عيوب مزروعة لكل أداة: كل قاعدة لها حالة تثبتها."""
import json, sys, tempfile, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import (BlockedError, Checkpoint, DomainLimiter, Job, PullEngine,
                    prioritize, score_job)
from filter_gate import FilterGate
from model_index import ModelIndex, conflicts
from discovery import classify, discover_store

def page(title="Razer Viper V3 Pro Black", price=499, sku="RZ-1"):
    return ('<script type="application/ld+json">' + json.dumps(
        {"@type": "Product", "name": title, "sku": sku,
         "image": "https://img.example/x.png",
         "offers": {"price": price, "priceCurrency": "SAR",
                    "availability": "https://schema.org/InStock"}}) + "</script>").encode()

class FakeFetcher:
    def __init__(self, routes): self.routes, self.calls = routes, []
    def fetch(self, url, cache_entry=None):
        self.calls.append(url)
        r = self.routes[url]
        if isinstance(r, Exception): raise r
        status, headers, body = r
        if cache_entry and cache_entry.get("etag") and \
                headers.get("ETag") == cache_entry["etag"]:
            return 304, headers, b""
        return status, headers, body

class EngineTests(unittest.TestCase):
    def jobs(self, n=3):
        return [Job(f"s{i%2}", f"https://s{i%2}.example/p{i}", "mice") for i in range(n)]
    def test_parallel_stores_and_items(self):
        routes = {j.url: (200, {"ETag": '"e"'}, page()) for j in self.jobs(6)}
        r = PullEngine(FakeFetcher(routes), min_delay=0).run(self.jobs(6))
        self.assertEqual(len(r["items"]), 6)
        self.assertEqual(len(r["profiles"]), 2)
    def test_blocked_stops_only_that_store(self):
        jobs = self.jobs(4)
        routes = {j.url: (200, {}, page()) for j in jobs}
        routes[jobs[0].url] = BlockedError("HTTP 403 — stopping")
        r = PullEngine(FakeFetcher(routes), min_delay=0).run(jobs)
        blocked = [p for p in r["profiles"] if p.blocked]
        self.assertEqual(len(blocked), 1)
        self.assertTrue(any(p.items == 2 for p in r["profiles"]))
    def test_etag_unchanged_second_run(self):
        jobs = self.jobs(2)
        routes = {j.url: (200, {"ETag": '"v1"'}, page()) for j in jobs}
        eng = PullEngine(FakeFetcher(routes), min_delay=0, cache={})
        eng.run(jobs); r2 = eng.run(jobs)
        self.assertEqual(sum(p.unchanged for p in r2["profiles"]), 2)
    def test_hash_unchanged_without_etag(self):
        jobs = self.jobs(1)
        routes = {jobs[0].url: (200, {}, page())}
        eng = PullEngine(FakeFetcher(routes), min_delay=0, cache={})
        eng.run(jobs); r2 = eng.run(jobs)
        self.assertEqual(r2["profiles"][0].unchanged, 1)
    def test_checkpoint_resume_skips_done(self):
        with tempfile.TemporaryDirectory() as d:
            cp_path = Path(d) / "cp.jsonl"
            jobs = self.jobs(2)
            routes = {j.url: (200, {}, page()) for j in jobs}
            PullEngine(FakeFetcher(routes), min_delay=0,
                       checkpoint=Checkpoint(cp_path)).run(jobs[:1])
            f2 = FakeFetcher(routes)
            r = PullEngine(f2, min_delay=0, checkpoint=Checkpoint(cp_path)).run(jobs)
            self.assertEqual(len(r["items"]), 2)
            self.assertEqual(len(f2.calls), 1)  # المنجز لم يُطلب ثانية
    def test_domain_limiter_spaces_same_domain(self):
        lim = DomainLimiter(0.15); t0 = time.monotonic()
        lim.wait("https://a.example/1"); lim.wait("https://a.example/2")
        self.assertGreaterEqual(time.monotonic() - t0, 0.14)
        t0 = time.monotonic(); lim.wait("https://b.example/1")
        self.assertLess(time.monotonic() - t0, 0.05)  # نطاق آخر لا ينتظر
    def test_priority_comparison_first(self):
        a = Job("s", "https://s.example/a", meta={"stale_hours": 1})
        b = Job("s", "https://s.example/b", meta={"in_comparison": True})
        self.assertIs(prioritize([a, b])[0], b)
        self.assertGreater(score_job(b), score_job(a))

class FilterTests(unittest.TestCase):
    def base(self, **kw):
        d = {"title": "Razer Viper V3 Pro Black", "price": 499, "currency": "SAR",
             "store": "kanaa", "category": "mice", "image": "https://i/x.png",
             "url": "https://kanaa.example/p1", "sku": "RZ-1", "tax_included": True}
        d.update(kw); return d
    def verdict(self, item, **kw):
        return FilterGate(**kw).judge(item)
    def test_clean_accepted(self):
        self.assertEqual(self.verdict(self.base())["verdict"], "قبول")
    def test_hard_rejects(self):
        cases = [self.base(price=0), self.base(url="http://x.example/p"),
                 self.base(price_basis="new user price"),
                 self.base(title="Mouse Case Cover for Viper"),
                 self.base(title="")]
        for c in cases:
            self.assertEqual(self.verdict(c)["verdict"], "رفض", c)
    def test_reference_conflicts_rejected(self):
        ref = self.base()
        for title in ("Razer Viper V3 Pro White", "Razer DeathAdder V3 Black"):
            r = FilterGate(reference=ref).judge(self.base(title=title, url="https://k.example/p2"))
            self.assertEqual(r["verdict"], "رفض", title)
        r = FilterGate(reference=ref).judge(self.base(price=1500, url="https://k.example/p3"))
        self.assertEqual(r["verdict"], "رفض")  # نسبة سعر
    def test_soft_reviews(self):
        cases = [self.base(image=None), self.base(rating=3.1),
                 self.base(discount_pct=85), self.base(sales_30d=5),
                 self.base(currency=None), self.base(title="Razer Viper V3 Pro Bundle"),
                 self.base(store="aliexpress", tax_included=True, shipping_sar=None)]
        for c in cases:
            self.assertEqual(self.verdict(c)["verdict"], "مراجعة", c)
    def test_duplicate_and_outlier(self):
        cat = [self.base(url="https://k.example/dup")] * 2 + \
              [self.base(price=500, url=f"https://k.example/{i}") for i in range(10)]
        gate = FilterGate(cat)
        self.assertEqual(gate.judge(self.base(url="https://k.example/dup"))["verdict"], "رفض")
        self.assertEqual(gate.judge(self.base(price=9000, url="https://k.example/z"))["verdict"], "مراجعة")

class IndexDiscoveryTests(unittest.TestCase):
    def test_index_lookup_and_conflict(self):
        cat = [{"title": "Sony DualSense Controller White", "store": "a",
                "url": "https://a.example/1", "sku": "DS-1"},
               {"title": "Logitech G502 Hero Black", "store": "b",
                "url": "https://b.example/2", "gtin": "123"}]
        idx = ModelIndex(cat)
        hits = idx.lookup({"title": "Sony DualSense Controller Black", "sku": "DS-1"})
        self.assertTrue(hits and hits[0]["conflicts"])
        self.assertTrue(idx.lookup({"title": "Mouse", "gtin": "123"}))
    def test_conflicts_absent_not_conflict(self):
        self.assertEqual(conflicts("Razer Viper V3", "Razer Viper V3 Black"), [])
    def test_discovery_classify(self):
        self.assertIsNotNone(classify("sitemap", 200, {}, b"<urlset><loc>x</loc></urlset>"))
        self.assertIsNotNone(classify("shopify-products", 200, {}, b'{"products":[]}'))
        self.assertIsNotNone(classify("robots", 200, {}, b"Sitemap: https://x.example/s.xml"))
        self.assertIsNone(classify("sitemap", 404, {}, b"nope"))
    def test_discovery_stops_on_block(self):
        class F:
            def fetch(self, url, cache_entry=None):
                raise BlockedError("HTTP 429 — stopping")
        r = discover_store("x", "https://x.example", F(), DomainLimiter(0))
        self.assertEqual(len(r["errors"]), 1)  # توقف فورًا لا يكمل المرشحين

if __name__ == "__main__":
    unittest.main()
