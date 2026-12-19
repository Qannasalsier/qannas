import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from text_audit import audit_text
from sync_verify import audit_sync
from qannas_check import audit_data
from visual_measure import evaluate

GOOD_HTML = """<html><head><meta name="mitgo-verification" content="x"></head><body>
شامل الضريبة · قبل الشحن / غير شامل الضريبة · قبل الشحن
بحثك الأخير على هذا الجهاز</body></html>"""

def make_base(tmp, index=GOOD_HTML, products=None, matches=1):
    base = Path(tmp)
    (base / "deploy/upload").mkdir(parents=True)
    data = {"products": products if products is not None else
            [{"store": "amazon", "url": "https://www.amazon.sa/dp/X?tag=qannasalsier-21",
              "price_sar": 100, "tax_included": True}],
            "matches_v2": [{}] * matches, "updated_at": "2026-12-19"}
    for rel in ["deploy/index.html", "deploy/qannas-preview.html", "deploy/upload/index.html"]:
        (base / rel).write_text(index, encoding="utf-8")
    for rel in ["deploy/products.json", "deploy/upload/products.json"]:
        (base / rel).write_text(json.dumps(data), encoding="utf-8")
    return base

class TextAudit(unittest.TestCase):
    def test_good_passes(self):
        self.assertTrue(audit_text(GOOD_HTML).ok)
    def test_planted_forbidden_caught(self):
        bad = GOOD_HTML + " رسوم استيراد وجمارك ومقارنة 8 وعروض عابرة للحدود"
        r = audit_text(bad)
        self.assertFalse(r.ok)
        codes = {f.code for f in r.findings}
        self.assertIn("forbidden-phrase", codes)
        self.assertIn("comparison-numbering", codes)
    def test_comment_not_flagged(self):
        self.assertTrue(audit_text(GOOD_HTML + "<!-- مقارنة 641 -->").ok)
    def test_missing_tax_phrase_caught(self):
        self.assertFalse(audit_text("<html>بحثك الأخير على هذا الجهاز</html>").ok)

class SyncVerify(unittest.TestCase):
    def test_identical_copies_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(audit_sync(make_base(tmp)).ok)
    def test_one_char_drift_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = make_base(tmp)
            p = base / "deploy/upload/index.html"
            p.write_text(p.read_text(encoding="utf-8") + "x", encoding="utf-8")
            r = audit_sync(base)
            self.assertFalse(r.ok)
            self.assertIn("copy-drift", {f.code for f in r.findings})
    def test_missing_copy_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = make_base(tmp)
            (base / "deploy/qannas-preview.html").unlink()
            self.assertFalse(audit_sync(base).ok)

class QannasCheck(unittest.TestCase):
    def test_good_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(audit_data(make_base(tmp), 1, 1).ok)
    def test_shrunk_catalog_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(audit_data(make_base(tmp), 1023, 191).ok)
    def test_planted_secret_and_bad_url_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = make_base(tmp, index=GOOD_HTML + "<script>api_key=" + "'" + "x"*16 + "'",
                             products=[{"store": "x", "url": "http://bad", "price_sar": -1,
                                        "tax_included": True}])
            r = audit_data(base, 1, 1)
            codes = {f.code for f in r.findings}
            self.assertIn("secret-assignment", codes)
            self.assertIn("non-https-url", codes)
            self.assertIn("bad-price", codes)

class VisualEvaluate(unittest.TestCase):
    def base_result(self, **kw):
        m = dict(vw=390, theme="light", overflowX=0, cards=10, cardHmin=414, cardHmax=414,
                 priceCenterDev=0.5, sealVisible=False, searchW=300,
                 drawer={"needsScroll": False})
        m.update(kw)
        return m
    def test_good_passes(self):
        self.assertTrue(evaluate([self.base_result()]).ok)
    def test_planted_visual_defects_caught(self):
        r = evaluate([self.base_result(overflowX=40, priceCenterDev=25,
                                       sealVisible=True, searchW=80)])
        codes = {f.code for f in r.findings}
        self.assertTrue({"overflow-x", "price-off-center", "seal-on-mobile",
                         "search-cramped"} <= codes)

if __name__ == "__main__":
    unittest.main()
