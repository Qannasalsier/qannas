#!/usr/bin/env python3
"""مسرّع المقارنات: فهرس معرّفات/موديل، مصفاة مرآة، ذاكرة، جلب مهذب."""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comparison_accelerator import (Features, Memory, PoliteFetcher,
                                    accelerate, prefilter_reject,
                                    render_markdown, spec_flags,
                                    verify_queue)
from comparison_tools import pair_gate


def prod(store, title, price, url, **kw):
    d = {"store": store, "title": title, "price": price, "price_sar": price,
         "currency": "SAR", "url": url, "availability": "in_stock",
         "category": "gaming headset", "tax_included": True}
    d.update(kw)
    return d


class AcceleratorTests(unittest.TestCase):
    def test_embedded_ean_in_sku_generates_pair(self):
        ps = [prod("cazasouq", "Logitech G733 Wireless Headset Blue", 490,
                   "https://c.example/1", sku="5099206127333"),
              prod("la3eb", "Logitech G733 Wireless Headset Blue", 450,
                   "https://l.example/2", sku="GK-5099206127333"),
              prod("kanaa", "Razer Kraken V3 Headset Black", 300,
                   "https://k.example/3", sku="RZ-1")]
        r = accelerate(ps, [], top=10)
        self.assertEqual(r["candidates_total"], 1)
        c = r["queue"][0]
        self.assertIn("ean_embedded:05099206127333", c["evidence_index"])
        self.assertGreater(c["score_parts"]["identity"], 80)

    def test_mpn_punctuation_normalized(self):
        ps = [prod("infiniarc", "Razer DeathAdder V3 Mouse Black", 250,
                   "https://i.example/1", mpn="RZ01-04640100-R3G1"),
              prod("feeh", "Razer DeathAdder V3 Mouse Black", 270,
                   "https://f.example/2", sku="RZ0104640100R3G1")]
        r = accelerate(ps, [], top=10)
        self.assertEqual(r["candidates_total"], 1)
        kinds = {e.split(":")[0] for e in r["queue"][0]["evidence_index"]}
        self.assertTrue(kinds & {"mpn", "sku", "sku_model", "model"})

    def test_named_product_without_model_token_found_by_name(self):
        ps = [prod("amazon", "Sony DualSense Wireless Controller White", 269,
                   "https://a.example/1", category="controller"),
              prod("extra", "Sony DualSense Wireless Controller White", 279,
                   "https://e.example/2", category="controller"),
              prod("kanaa", "Microsoft Xbox Controller Black", 249,
                   "https://k.example/3", category="controller")]
        r = accelerate(ps, [], top=10)
        pairs = {(c["a"]["store"], c["b"]["store"]) for c in r["all_candidates"]}
        self.assertIn(("amazon", "extra"), pairs)

    def test_prefilter_reject_implies_pair_gate_reject(self):
        titles = [
            "Logitech G733 Wireless Headset Blue", "Logitech G733 Wired Headset Red",
            "Razer Kraken V3 Black", "Sony DualSense Controller White",
            "ASUS ROG Strix X870-F Gaming WiFi Motherboard",
            "ASUS Prime X870-P Motherboard", "UGREEN Cat 7 Cable 10m Black",
            "Samsung 990 Pro 2TB SSD", "Samsung 980 Pro 1TB SSD",
            "سماعة لوجيتك جي733 لاسلكية زرقاء", "HP Omen 27 inch 165Hz Monitor",
            "Dell 24 inch 240Hz Monitor", "Keychron K8 Pro Keyboard White",
        ]
        stores = ["amazon", "extra", "kanaa", "feeh"]
        ps = [prod(stores[i % 4], t, 100 + 37 * i, f"https://s{i}.example/{i}",
                   brand=["Logitech", "Razer", "Sony", "ASUS"][i % 4])
              for i, t in enumerate(titles)]
        random.seed(7)
        checked = 0
        for _ in range(400):
            a, b = random.sample(ps, 2)
            fa, fb = Features(0, a), Features(1, b)
            if prefilter_reject(fa, fb):
                checked += 1
                self.assertEqual(pair_gate(a, b)["verdict"], "رفض",
                                 f"{a['title']} × {b['title']}")
        self.assertGreater(checked, 50)

    def test_spec_mismatch_flagged_and_demoted(self):
        a = prod("kanaa", "UGREEN 10m Black Braided Cat 7 Ethernet Cable", 59,
                 "https://k.example/1", category="cables", brand="UGREEN")
        b = prod("feeh", "Ethernet Cable UGREEN CAT 6 Pure Copper 10m Black", 75,
                 "https://f.example/2", category="cables", brand="UGREEN")
        flags = spec_flags(Features(0, a), Features(1, b))
        self.assertTrue(any("cat" in f for f in flags))
        r = accelerate([a, b], [], top=10)
        if r["queue"]:  # حتى لو قبلته البوابة، العلم ظاهر والنقاط منزّلة
            self.assertTrue(r["queue"][0]["flags"])
            self.assertLess(r["queue"][0]["score"], 600)

    def test_existing_match_pair_excluded(self):
        ps = [prod("amazon", "Logitech G203 Mouse White", 90, "https://a.example/1"),
              prod("extra", "Logitech G203 Mouse White", 95, "https://e.example/2")]
        matches = [{"name": "G203", "offers": [
            {"store": "amazon", "url": "https://a.example/1"},
            {"store": "extra", "url": "https://e.example/2"}]}]
        r = accelerate(ps, matches, top=10)
        self.assertEqual(r["candidates_total"], 0)
        self.assertEqual(r["stats"].get("already_matched"), 1)

    def test_memory_decision_skip_and_reopen_on_change(self):
        ps = [prod("amazon", "Logitech G203 Mouse White", 90, "https://a.example/1"),
              prod("extra", "Logitech G203 Mouse White", 95, "https://e.example/2")]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "memory.json"
            mem = Memory(path)
            r1 = accelerate(ps, [], memory=mem, top=10)
            self.assertEqual(r1["stats"].get("gate_calls"), 1)
            mem.record_decision(ps[0], ps[1], "رفض", "لون غير مؤكد")
            mem.save()
            mem2 = Memory(path)
            r2 = accelerate(ps, [], memory=mem2, top=10)
            self.assertEqual(r2["candidates_total"], 0)
            self.assertEqual(r2["stats"].get("skipped_decided"), 1)
            changed = [dict(ps[0], price=80, price_sar=80), ps[1]]
            r3 = accelerate(changed, [], memory=mem2, top=10)
            self.assertEqual(r3["candidates_total"], 1)  # تغيّر السعر ⇒ إعادة فحص

    def test_gate_cache_warm_run(self):
        ps = [prod("amazon", "Logitech G203 Mouse White", 90, "https://a.example/1"),
              prod("extra", "Logitech G203 Mouse White", 95, "https://e.example/2")]
        mem = Memory()
        accelerate(ps, [], memory=mem, top=10)
        r = accelerate(ps, [], memory=mem, top=10)
        self.assertEqual(r["stats"].get("gate_cache_hits"), 1)
        self.assertNotIn("gate_calls", r["stats"])

    def test_accepted_before_review_and_markdown(self):
        ps = [prod("amazon", "Logitech G203 Wired Mouse White", 90,
                   "https://a.example/1", brand="Logitech"),
              prod("extra", "Logitech G203 Wired Mouse White", 95,
                   "https://e.example/2", brand="Logitech"),
              prod("kanaa", "Razer Viper V3 Mouse", 400, "https://k.example/3"),
              prod("feeh", "Razer Viper V3 Mouse White", 420, "https://f.example/4")]
        r = accelerate(ps, [], top=10)
        verdicts = [c["verdict"] for c in r["queue"]]
        if "قبول" in verdicts and "مراجعة" in verdicts:
            self.assertLess(verdicts.index("قبول"), verdicts.index("مراجعة"))
        md = render_markdown(r)
        self.assertIn("https://a.example/1", md)
        json.dumps(r["queue"], ensure_ascii=False)  # قابل للتسلسل

    def test_polite_fetcher_stops_host_on_429(self):
        calls = []

        def transport(url, timeout, headers):
            calls.append(url)
            if "blocked.example" in url:
                return 429, b"", url
            return 200, b"<html></html>", url

        fetcher = PoliteFetcher(min_interval=0, transport=transport)
        out = fetcher.fetch_many(["https://blocked.example/1",
                                  "https://blocked.example/2",
                                  "https://ok.example/3"])
        self.assertIn("blocked.example", fetcher.blocked_hosts)
        self.assertEqual(out["https://ok.example/3"]["status"], 200)
        # طلب واحد فقط للنطاق المحجوب رغم رابطين
        self.assertEqual(sum("blocked" in u for u in calls), 1)

    def test_verify_queue_holds_identity_mismatch(self):
        ps = [prod("amazon", "Sony DualSense Controller Red", 269,
                   "https://a.example/1", category="controller", sku="DS-RED",
                   image="https://img.example/red.png"),
              prod("extra", "Sony DualSense Controller Red", 279,
                   "https://e.example/2", category="controller", sku="DS-RED",
                   image="https://img.example/red.png")]

        def page(name, price):
            return ("<html><head><title>" + name + "</title>"
                    f'<meta property="og:title" content="{name}">'
                    '<meta property="og:image" content="https://img.example/red.png">'
                    '<script type="application/ld+json">' + json.dumps(
                        {"@type": "Product", "name": name, "sku": "DS-RED",
                         "image": "https://img.example/red.png",
                         "offers": {"price": price, "priceCurrency": "SAR",
                                    "availability": "https://schema.org/InStock"}})
                    + "</script></head></html>").encode()

        def transport(url, timeout, headers):
            if "a.example" in url:
                return 200, page("Sony DualSense Controller Blue", 269), url
            return 200, page("Sony DualSense Controller Red", 279), url

        r = accelerate(ps, [], top=10)
        self.assertEqual(r["candidates_total"], 1)
        verify_queue(r, {p["url"]: p for p in ps}, limit=1,
                     fetcher=PoliteFetcher(min_interval=0, transport=transport))
        self.assertEqual(len(r["held_after_verify"]), 1)
        self.assertEqual(r["queue"], [])


if __name__ == "__main__":
    unittest.main()
