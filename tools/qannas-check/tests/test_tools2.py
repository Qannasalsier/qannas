import sys, unittest
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from data_guard import audit_data_guard
from daily_health import audit_daily
from link_audit import audit_links
from review_queue import build_queue

NOW = datetime.now(timezone.utc).isoformat()
def prod(url, price=100, store="amazon", cat="mouse", tax=True):
    return {"store": store, "category": cat, "title": "X100 mouse", "url": url,
            "price_sar": price, "tax_included": tax, "image": "https://i/x.jpg"}

class DataGuard(unittest.TestCase):
    def test_shrink_and_jump_caught(self):
        base = {"products": [prod("https://a/1"), prod("https://a/2")],
                "matches_v2": [{}], "updated_at": NOW}
        cur = {"products": [prod("https://a/1", price=300)], "matches_v2": [],
               "updated_at": NOW}
        r = audit_data_guard(cur, base)
        codes = {f.code for f in r.findings}
        self.assertTrue({"catalog-shrink", "matches-drop"} <= codes)
        self.assertFalse(r.ok)
    def test_stale_caught(self):
        old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
        r = audit_data_guard({"products": [prod("https://a/1")], "matches_v2": [],
                              "updated_at": old})
        self.assertIn("stale-data", {f.code for f in r.findings})

class DailyHealth(unittest.TestCase):
    def test_zero_and_absent_caught(self):
        data = {"daily": {"updated_at": NOW, "total_products": 10, "confirmed_matches": 1,
                          "stores": {"extra": {"items": 0, "errors": ["403"]}}}}
        r = audit_daily(data)
        codes = {f.code for f in r.findings}
        self.assertIn("store-zero", codes)
        self.assertIn("store-absent", codes)
    def test_missing_daily_fails(self):
        self.assertFalse(audit_daily({}).ok)

class LinkAudit(unittest.TestCase):
    def test_expired_coupon_and_untagged_caught(self):
        html = "عمولة code:'QRS01', expiry:'2020-01-01'"
        products = [prod("https://www.amazon.sa/dp/X"), prod("http://bad")]
        r = audit_links(products, html, today=date(2026, 12, 19))
        codes = {f.code for f in r.findings}
        self.assertIn("coupon-expired", codes)
        self.assertIn("amazon-tag", codes)
        self.assertIn("non-https", codes)

class ReviewQueue(unittest.TestCase):
    def test_blockers_and_dedupe(self):
        cand = [{"title": "ATTACK SHARK L80PRO headset", "url": "https://x/1", "price": 37},
                {"title": "ATTACK SHARK L80PRO headset", "url": "https://x/1", "price": 37}]
        catalog = [{"title": "Attack Shark L80PRO Wireless Headset"}]
        r, queue = build_queue(cand, catalog)
        self.assertEqual(len(queue), 1)
        self.assertFalse(queue[0]["eligible_for_comparison"])
        self.assertTrue(queue[0]["catalog_candidates"])
        self.assertEqual(r.metrics["duplicates"], 1)
    def test_confirmed_candidate_eligible(self):
        cand = [{"title": "NUBWO G06 headset", "url": "https://x/2", "price": 44,
                 "color_confirmed": True, "general_price_confirmed": True,
                 "shipping_sar": 20, "rating": 98}]
        r, queue = build_queue(cand, [{"title": "Nubwo G06 Gaming Headset"}])
        self.assertTrue(queue[0]["eligible_for_comparison"])

if __name__ == "__main__":
    unittest.main()
