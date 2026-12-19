"""v2 planted-defect tests: every improvement must catch its defect."""
import sys, unittest
from datetime import date, datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from common import Report
from text_audit import audit_text, normalize
from sync_verify import first_diff
from data_guard import audit_data_guard
from daily_health import audit_daily
from link_audit import audit_links, _spread
from review_queue import build_queue, queue_markdown
from visual_measure import evaluate

NOW = datetime.now(timezone.utc).isoformat()
GOOD = ("شامل الضريبة · قبل الشحن / غير شامل الضريبة · قبل الشحن\n"
        "بحثك الأخير على هذا الجهاز")
def prod(url, price=100, store="amazon", cat="mouse", tax=True, title="X100"):
    return {"store": store, "category": cat, "title": title, "url": url,
            "price_sar": price, "tax_included": tax, "image": "https://i/x.jpg",
            "currency": "SAR"}

class CommonV2(unittest.TestCase):
    def test_dedupe_and_counts(self):
        a, b = Report("a"), Report("b")
        b.add("warn", "x", "تحذير"); a.merge(b); a.merge(b)
        self.assertEqual(a.counts["warn"], 1)
        self.assertIn("counts", a.to_dict())

class TextV2(unittest.TestCase):
    def test_diacritic_and_arabic_digit_variants_caught(self):
        bad = GOOD + "\nجمــارك ومقارنة ٨ ومسح بياناتي"
        codes = {f.code for f in audit_text(bad).findings}
        self.assertIn("forbidden-phrase", codes)
        self.assertIn("comparison-numbering", codes)
    def test_line_location(self):
        r = audit_text(GOOD + "\n\nجمارك")
        locs = [f.location for f in r.findings if f.code == "forbidden-phrase"]
        self.assertTrue(any("سطر" in x for x in locs))
    def test_normalize_digits(self):
        self.assertEqual(normalize("٨"), "8")

class SyncV2(unittest.TestCase):
    def test_first_diff(self):
        self.assertEqual(first_diff(b"abc", b"abd"), 2)
        self.assertIsNone(first_diff(b"abc", b"abc"))

class DataGuardV2(unittest.TestCase):
    def test_match_integrity_caught(self):
        cur = {"products": [prod("https://a/1")], "updated_at": NOW,
               "matches_v2": [{"name": "m", "cheaper_store": "amazon", "saving_sar": 999,
                               "offers": [
                                   {"store": "amazon", "price_sar": 100, "url": "https://a/1"},
                                   {"store": "extra", "price_sar": 150, "url": "http://bad"}]}]}
        codes = {f.code for f in audit_data_guard(cur).findings}
        self.assertTrue({"saving-mismatch", "offer-non-https"} <= codes)
    def test_missing_title_fails_and_coverage(self):
        cur = {"products": [prod("https://a/1", title="")], "matches_v2": [], "updated_at": NOW}
        r = audit_data_guard(cur)
        self.assertIn("missing-title", {f.code for f in r.findings})
        self.assertIn("field_coverage_pct", r.metrics)

class DailyV2(unittest.TestCase):
    def test_idle_ok_is_info_not_warn(self):
        data = {"daily": {"updated_at": NOW, "total_products": 1023,
                          "confirmed_matches": 191, "stores": {}}}
        r = audit_daily(data)
        idle = [f for f in r.findings if f.code == "store-absent"
                and ("noon" in f.message or "sharafdg" in f.message)]
        self.assertTrue(idle and all(f.level == "info" for f in idle))
    def test_total_mismatch(self):
        data = {"daily": {"updated_at": NOW, "total_products": 5,
                          "confirmed_matches": 191, "stores": {}}}
        self.assertIn("total-mismatch", {f.code for f in audit_daily(data).findings})

class LinkV2(unittest.TestCase):
    def test_wrong_tag_and_expiring_coupon(self):
        html = "عمولة code:'QRS01', expiry:'2026-12-25'"
        products = [prod("https://www.amazon.sa/dp/X?tag=someone-21")]
        codes = {f.code for f in audit_links(products, html, today=date(2026, 12, 19)).findings}
        self.assertTrue({"amazon-wrong-tag", "coupon-expiring"} <= codes)
    def test_spread_sample(self):
        self.assertEqual(_spread(list(range(10)), 3), [0, 3, 6])

class ReviewV2(unittest.TestCase):
    def test_accessory_and_deep_discount_blockers(self):
        cand = [{"title": "Headset Stand Holder X100", "url": "https://x/1", "price": 10,
                 "discount_pct": 90, "sales_30d": 5,
                 "color_confirmed": True, "general_price_confirmed": True, "shipping_sar": 5}]
        r, queue = build_queue(cand, [{"title": "X100 Headset"}])
        joined = " ".join(queue[0]["blockers"])
        self.assertIn("إكسسوار", joined); self.assertIn("خصم عميق", joined)
        self.assertIn("blockers_by_type", r.metrics)
        self.assertIn("|", queue_markdown(queue))

class VisualV2(unittest.TestCase):
    def test_new_thresholds(self):
        m = dict(vw=390, theme="light", overflowX=0, cards=10, cardHmin=400, cardHmax=400,
                 cardWmin=170, cardWmax=190, priceCenterDev=0, sealVisible=False,
                 searchW=300, searchFont=14, touchMin=[30, 44],
                 masthead={"h": 700}, lead={"h": 400}, drawer={"needsScroll": False})
        codes = {f.code for f in evaluate([m]).findings}
        self.assertTrue({"search-font-small", "touch-target-small",
                         "masthead-tall", "card-width-variance"} <= codes)

if __name__ == "__main__":
    unittest.main()

class RepoLayout(unittest.TestCase):
    def test_site_file_repo_root(self):
        import tempfile
        from pathlib import Path as _P
        from common import site_file, site_dir
        with tempfile.TemporaryDirectory() as tmp:
            base = _P(tmp)
            (base / "index.html").write_text("x", encoding="utf-8")
            self.assertEqual(site_file(base, "index.html"), base / "index.html")
            self.assertEqual(site_dir(base), base)
            (base / "deploy").mkdir()
            (base / "deploy/index.html").write_text("y", encoding="utf-8")
            self.assertEqual(site_file(base, "index.html"), base / "deploy/index.html")
