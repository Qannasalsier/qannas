#!/usr/bin/env python3
"""اختبارات أدوات suite الشقيقة — بلا شبكة إطلاقًا (fetcher وهمي وساعة وهمية)."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "suite"))
sys.path.insert(0, str(ROOT))

from decision_memory import DecisionMemory, pair_fingerprint  # noqa: E402
from page_verifier import PolitePageVerifier  # noqa: E402
from audit_guard import audit_candidate, audit_candidates  # noqa: E402
from dashboard import build_summary, render_html, write_dashboard  # noqa: E402


def prod(store, title, price, url, **kw):
    d = {"store": store, "title": title, "price": price, "price_sar": price,
         "currency": "SAR", "url": url, "availability": "in_stock"}
    d.update(kw)
    return d


A = prod("extra", "Sony DualSense Controller Red Wireless", 269,
         "https://extra.example/p/1")
B = prod("kanaa", "Sony DualSense Wireless Controller Red", 299,
         "https://kanaa.example/p/2")


class DecisionMemoryTests(unittest.TestCase):
    def test_unchanged_pair_is_skipped(self):
        mem = DecisionMemory()
        mem.record(A, B, "قبول", note="نفس المنتج")
        r = mem.check(dict(A), dict(B))
        self.assertEqual(r["status"], "تخطي")
        self.assertEqual(r["decision"], "قبول")
        # ترتيب الطرفين لا يغيّر البصمة ولا القرار
        self.assertEqual(mem.check(dict(B), dict(A))["status"], "تخطي")
        self.assertEqual(pair_fingerprint(A, B), pair_fingerprint(B, A))

    def test_price_change_reopens(self):
        mem = DecisionMemory()
        mem.record(A, B, "رفض")
        r = mem.check(dict(A, price=249, price_sar=249), dict(B))
        self.assertEqual(r["status"], "أعيد فتحه")
        self.assertIn("price", r["changed"][0]["fields"])
        self.assertIn("السعر", r["reason_ar"])

    def test_title_and_availability_change_reopen(self):
        mem = DecisionMemory()
        mem.record(A, B, "مراجعة بشرية")
        r = mem.check(dict(A, title="Sony DualSense Controller Blue Wireless"),
                      dict(B))
        self.assertEqual(r["status"], "أعيد فتحه")
        self.assertIn("title", r["changed"][0]["fields"])
        r2 = mem.check(dict(A), dict(B, availability="out_of_stock"))
        self.assertEqual(r2["status"], "أعيد فتحه")
        self.assertIn("availability", r2["changed"][0]["fields"])

    def test_new_pair_and_stats_and_filter(self):
        mem = DecisionMemory()
        mem.record(A, B, "قبول")
        c = {"a": A, "b": B}
        changed = {"a": dict(A, price_sar=199, price=199), "b": B}
        fresh = {"a": prod("feeh", "X Red", 10, "https://feeh.example/9"),
                 "b": prod("kanaa", "X Red", 12, "https://kanaa.example/9")}
        out = mem.filter_candidates([c, changed, fresh])
        self.assertEqual(len(out["skipped"]), 1)
        self.assertEqual(len(out["todo"]), 2)
        stats = out["stats"]
        self.assertEqual(stats["checked"], 3)
        self.assertEqual(stats["skipped"], 1)
        self.assertEqual(stats["reopened"], 1)
        self.assertEqual(stats["new"], 1)
        self.assertAlmostEqual(stats["skip_rate"], 1 / 3, places=3)
        self.assertEqual(stats["by_decision"], {"قبول": 1})

    def test_persistence_roundtrip_and_bad_decision(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "memory.json"
            mem = DecisionMemory(path)
            mem.record(A, B, "accept")
            mem.save()
            again = DecisionMemory(path)
            self.assertEqual(again.check(A, B)["status"], "تخطي")
            self.assertEqual(again.stats()["stored_decisions"], 1)
        with self.assertRaises(ValueError):
            DecisionMemory().record(A, B, "ربما")


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def product_page(name="Sony DualSense Controller Red Wireless", price=269):
    return ("<html><head><title>" + name + "</title>"
            f'<meta property="og:title" content="{name}">'
            '<script type="application/ld+json">' + json.dumps(
                {"@type": "Product", "name": name, "sku": "DS-RED",
                 "offers": {"price": price, "priceCurrency": "SAR",
                            "availability": "https://schema.org/InStock"}})
            + "</script></head><body></body></html>").encode()


class PageVerifierTests(unittest.TestCase):
    def test_interval_at_least_3s_inside_host(self):
        clock = FakeClock()
        calls = []

        def fetcher(url):
            calls.append(url)
            return {"status": 200, "body": product_page(), "final_url": url}

        v = PolitePageVerifier(fetcher=fetcher, min_interval=0.1,
                               clock=clock.time, sleep=clock.sleep)
        self.assertEqual(v.min_interval, 3.0)  # الأرضية تُفرض ولا تُخفَّض
        v.fetch("https://extra.example/p/1")
        v.fetch("https://extra.example/p/2")
        v.fetch("https://kanaa.example/p/3")  # نطاق آخر: لا انتظار إضافي
        self.assertEqual(clock.sleeps, [3.0])
        starts = [e["started_at"] for e in v.fetch_log
                  if e["host"] == "extra.example"]
        self.assertGreaterEqual(starts[1] - starts[0], 3.0)
        self.assertEqual(len(calls), 3)

    def test_429_stops_host_immediately_no_retry_other_host_continues(self):
        clock = FakeClock()
        calls = []

        def fetcher(url):
            calls.append(url)
            if "extra.example" in url:
                return {"status": 429, "body": b"", "final_url": url}
            return {"status": 200, "body": product_page(), "final_url": url}

        v = PolitePageVerifier(fetcher=fetcher, clock=clock.time,
                               sleep=clock.sleep)
        first = v.fetch("https://extra.example/p/1")
        second = v.fetch("https://extra.example/p/2")
        other = v.fetch("https://kanaa.example/p/3")
        self.assertTrue(first["blocked_host"])
        self.assertTrue(second["blocked_host"])
        self.assertIsNone(second["status"])
        self.assertEqual(other["status"], 200)
        # طلب واحد فقط للنطاق المحجوب: لا إعادة ولا طلب ثانٍ
        self.assertEqual([u for u in calls if "extra.example" in u],
                         ["https://extra.example/p/1"])
        self.assertEqual(v.stats()["skipped_blocked"], 1)
        self.assertIn("extra.example", v.stats()["blocked_hosts"])

    def test_403_and_captcha_stop_host(self):
        clock = FakeClock()
        pages = {
            "https://a.example/1": {"status": 403, "body": b"",
                                    "final_url": "https://a.example/1"},
            "https://b.example/1": {
                "status": 200,
                "body": b"<html>Please verify you are human</html>",
                "final_url": "https://b.example/1"},
        }
        calls = []

        def fetcher(url):
            calls.append(url)
            return pages[url]

        v = PolitePageVerifier(fetcher=fetcher, clock=clock.time,
                               sleep=clock.sleep)
        self.assertTrue(v.fetch("https://a.example/1")["blocked_host"])
        self.assertTrue(v.fetch("https://b.example/1")["blocked_host"])
        v.fetch("https://a.example/2")
        v.fetch("https://b.example/2")
        self.assertEqual(len(calls), 2)  # لا طلبات بعد التوقف

    def test_dry_run_never_calls_fetcher(self):
        def fetcher(url):
            raise AssertionError("dry-run لمس الشبكة")

        v = PolitePageVerifier(fetcher=fetcher, dry_run=True)
        r = v.verify_candidate({"pair_id": "x", "a": A, "b": B})
        self.assertEqual(r["verdict"], "غير متحقق")
        self.assertTrue(all(c.get("dry_run") for c in r["checks"]))
        self.assertEqual(v.stats()["fetched"], 0)

    def test_verify_uses_identity_audit(self):
        clock = FakeClock()

        def fetcher(url):
            body = product_page() if "extra" in url else product_page(
                name="Sony DualSense Controller Blue Wireless")
            return {"status": 200, "body": body, "final_url": url}

        v = PolitePageVerifier(fetcher=fetcher, clock=clock.time,
                               sleep=clock.sleep)
        r = v.verify_candidate({"pair_id": "x", "a": A, "b": B})
        self.assertEqual(r["checks"][0]["verdict"], "مطابق")
        self.assertEqual(r["checks"][1]["verdict"], "محجوز")  # أحمر يفتح أزرق
        self.assertEqual(r["verdict"], "محجوز")

    def test_one_request_per_host_at_a_time_in_parallel(self):
        clock = FakeClock()
        lock = threading.Lock()
        active, peak = {}, {}

        def fetcher(url):
            host = url.split("/")[2]
            with lock:
                active[host] = active.get(host, 0) + 1
                peak[host] = max(peak.get(host, 0), active[host])
            time.sleep(0.05)
            with lock:
                active[host] -= 1
            return {"status": 200, "body": product_page(), "final_url": url}

        v = PolitePageVerifier(fetcher=fetcher, max_workers=4,
                               clock=clock.time, sleep=clock.sleep)
        candidates = [
            {"pair_id": str(i),
             "a": prod("extra", A["title"], 269, f"https://extra.example/{i}"),
             "b": prod("kanaa", B["title"], 299, f"https://kanaa.example/{i}")}
            for i in range(4)]
        out = v.verify_candidates(candidates)
        self.assertEqual(len(out["results"]), 4)
        self.assertTrue(all(p == 1 for p in peak.values()), peak)


def candidate(a, b, verdict="مراجعة", score=100, **kw):
    c = {"pair_id": "p1", "verdict": verdict, "score": score, "a": a, "b": b}
    c.update(kw)
    return c


class AuditGuardTests(unittest.TestCase):
    def test_cat6_vs_cat7_flagged_even_when_accepted(self):
        c = candidate(
            prod("kanaa", "UGREEN 10m Black Braided Pure Copper Cat 7 Ethernet Cable",
                 59, "https://kanaa.example/cat7"),
            prod("feeh", "Ethernet Cable UGREEN CAT 6 U/UTP Pure Copper 10m Black",
                 75, "https://feeh.example/cat6"),
            verdict="قبول", flags=["مواصفة مختلفة cat: ['7'] × ['6']"])
        r = audit_candidate(c)
        self.assertEqual(r["classification"], "مشبوه")
        codes = {f["code"] for f in r["flags"]}
        self.assertIn("title_conflict", codes)
        self.assertIn("accepted_despite_flag", codes)
        self.assertTrue(any("كيبل" in x or "Cat" in x for x in r["reasons_ar"]))

    def test_ram_mhz_conflict_flagged(self):
        c = candidate(
            prod("cazasouq", "XPG Spectrix D35G DDR4 16GB 3600MHz Black RAM",
                 550, "https://c.example/ram"),
            prod("feeh", "ADATA XPG Spectrix D35G DDR4 16GB 3200MHz Black RAM",
                 700, "https://f.example/ram"),
            verdict="قبول")
        r = audit_candidate(c)
        self.assertEqual(r["classification"], "مشبوه")
        self.assertTrue(any("MHz" in x for x in r["reasons_ar"]))

    def test_color_conflict_flagged(self):
        c = candidate(A, prod("kanaa", "Sony DualSense Controller Blue Wireless",
                              289, "https://kanaa.example/blue"),
                      gate_evidence=["موديل مشترك dualsense"])
        r = audit_candidate(c)
        self.assertEqual(r["classification"], "مشبوه")
        self.assertTrue(any("لون" in x for x in r["reasons_ar"]))

    def test_capacity_ddr_watt_length_suffix_conflicts(self):
        cases = [
            ("Samsung 990 Pro 1TB SSD Black", "Samsung 990 Pro 2TB SSD Black"),
            ("Kingston Fury 16GB DDR4 3200MHz Black", "Kingston Fury 16GB DDR5 3200MHz Black"),
            ("Corsair RM750 750W Power Supply Black", "Corsair RM850 850W Power Supply Black"),
            ("UGREEN HDMI Cable 2m Black", "UGREEN HDMI Cable 5m Black"),
            ("Astro A50 Wireless Headset Black", "Astro A50 X Wireless Headset Black"),
        ]
        for ta, tb in cases:
            c = candidate(prod("extra", ta, 400, "https://e.example/1"),
                          prod("kanaa", tb, 430, "https://k.example/2"),
                          gate_evidence=["موديل مشترك"])
            r = audit_candidate(c)
            self.assertEqual(r["classification"], "مشبوه", (ta, tb, r["reasons_ar"]))

    def test_price_anomaly_and_missing_evidence(self):
        c = candidate(prod("extra", "Generic Wireless Headset Black", 100,
                           "https://e.example/1"),
                      prod("kanaa", "Generic Wireless Headset Black", 450,
                           "https://k.example/2"))
        r = audit_candidate(c)
        codes = {f["code"] for f in r["flags"]}
        self.assertIn("price_anomaly_severe", codes)
        self.assertIn("no_identity_evidence", codes)
        self.assertEqual(r["classification"], "مشبوه")

    def test_healthy_candidate_not_flagged(self):
        c = candidate(
            prod("extra", "Sony DualSense Controller Red Wireless", 269,
                 "https://extra.example/p/1", gtin="711719541237"),
            prod("kanaa", "Sony DualSense Wireless Controller Red", 299,
                 "https://kanaa.example/p/2", gtin="711719541237"),
            verdict="قبول", score=500)
        r = audit_candidate(c)
        self.assertEqual(r["classification"], "سليم", r["reasons_ar"])
        self.assertEqual(r["flags"], [])

    def test_brand_plus_shared_name_is_identity_evidence(self):
        # لا رمز موديل رقمي، لكن ماركة + اسم مميز مشترك = دليل، لا غياب دليل
        c = candidate(
            prod("extra", "Sony Playstation Pulse Elite Wireless Headset Midnight Black",
                 549, "https://e.example/pulse"),
            prod("kanaa", "PS5 Pulse Elite Headset - Midnight Black",
                 579, "https://k.example/pulse"),
            gate_evidence=["ماركة متطابقة sony",
                           "اسم مشترك ['elite', 'midnight', 'pulse']"])
        r = audit_candidate(c)
        self.assertNotIn("no_identity_evidence",
                         {f["code"] for f in r["flags"]}, r["reasons_ar"])

    def test_audit_candidates_summary_and_order(self):
        healthy = candidate(
            prod("extra", "Sony DualSense Controller Red Wireless", 269,
                 "https://extra.example/p/1", gtin="711719541237"),
            prod("kanaa", "Sony DualSense Wireless Controller Red", 299,
                 "https://kanaa.example/p/2", gtin="711719541237"),
            verdict="قبول", score=500)
        risky = candidate(
            prod("kanaa", "UGREEN 10m Black Cat 7 Cable", 59,
                 "https://kanaa.example/cat7"),
            prod("feeh", "UGREEN 10m Black Cat 6 Cable", 75,
                 "https://feeh.example/cat6"),
            verdict="قبول", score=900)
        report = audit_candidates({"queue": [healthy, risky]})
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["clean"], 1)
        self.assertEqual(report["suspicious"], 1)
        self.assertEqual(report["suspicious_accepted"], 1)
        self.assertEqual(report["results"][0]["classification"], "مشبوه")


RUN = {
    "generated_at": "2026-12-19T10:00:00+00:00",
    "products": 2078, "existing_matches": 222, "candidates_total": 2,
    "counts": {"قبول": 1, "مراجعة": 1}, "pairs_generated": 9000,
    "timings_s": {"features": 0.4, "total": 1.4},
    "stats": {"gate_calls": 2},
    "prefilter_reject_reasons": {"تعارض لون": 838, "تعارض ماركة": 1700},
    "queue": [
        {"pair_id": "p1", "score": 500, "verdict": "قبول", "saving_sar": 30,
         "saving_pct": 10, "flags": [],
         "a": {"store": "extra", "title": "DualSense <Red>", "price_sar": 269,
               "url": "https://extra.example/1"},
         "b": {"store": "kanaa", "title": "DualSense Red", "price_sar": 299,
               "url": "https://kanaa.example/2"}},
    ],
}
AUDIT = {"total": 2, "clean": 1, "suspicious": 1, "suspicious_accepted": 1,
         "by_code": {"title_conflict": 1},
         "by_reason": {"تعارض فئة كيبل": 1}}


class DashboardTests(unittest.TestCase):
    def test_summary_and_html_rtl_escaped(self):
        summary = build_summary(RUN, audit=AUDIT,
                                memory_stats={"skipped": 5, "checked": 7})
        self.assertEqual(summary["products"], 2078)
        self.assertEqual(summary["total_seconds"], 1.4)
        self.assertEqual(summary["audit_guard"]["suspicious_accepted"], 1)
        page = render_html(summary)
        self.assertIn('dir="rtl"', page)
        self.assertIn('lang="ar"', page)
        self.assertIn("تعارض ماركة", page)
        self.assertIn("DualSense &lt;Red&gt;", page)  # تهريب HTML
        self.assertNotIn("DualSense <Red>", page)
        self.assertNotIn("http://", page.replace("https://extra", ""))

    def test_write_dashboard_creates_html_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            out = write_dashboard(RUN, Path(td) / "dash", audit=AUDIT)
            html_path, json_path = Path(out["html"]), Path(out["json"])
            self.assertTrue(html_path.exists())
            self.assertTrue(json_path.exists())
            saved = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["candidates_total"], 2)
            self.assertEqual(saved["top_candidates"][0]["pair_id"], "p1")
            self.assertIn("لوحة قياس", html_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
