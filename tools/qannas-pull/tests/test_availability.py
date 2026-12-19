#!/usr/bin/env python3
"""عيوب مزروعة لأداة التوفر: لا «متاح» بلا دليل، ولا حسم عند تعارض."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from availability import extract_availability, normalize_status

URL = "https://la3eb.com/en-sa/red-controller"

def page(inner):
    return f"<html><body>{inner}</body></html>"

def jsonld(avail, price=269):
    return ('<script type="application/ld+json">{"@type":"Product","name":"Red Controller",'
            f'"offers":{{"@type":"Offer","price":{price},"priceCurrency":"SAR",'
            f'"availability":"https://schema.org/{avail}"}}}}</script>')

class AvailabilityTests(unittest.TestCase):
    def test_jsonld_in_stock(self):
        r = extract_availability(page(jsonld("InStock")), URL)
        self.assertEqual((r["status"], r["confidence"]), ("in_stock", "high"))

    def test_jsonld_out_of_stock(self):
        r = extract_availability(page(jsonld("OutOfStock")), URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_jsonld_preorder(self):
        r = extract_availability(page(jsonld("PreOrder")), URL)
        self.assertEqual(r["status"], "preorder")

    def test_variant_conflict_unknown(self):
        html = page(jsonld("InStock") + jsonld("OutOfStock"))
        r = extract_availability(html, URL)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["pattern"], "conflicting-structured-evidence")

    def test_no_evidence_unknown_not_guessed(self):
        r = extract_availability(page("<h1>Red Controller</h1><p>269 SAR</p>"), URL)
        self.assertEqual((r["status"], r["confidence"]), ("unknown", "none"))

    def test_embedded_magento_matching_slug(self):
        html = page(r'{\"url_key\":\"red-controller\",\"stock_status\":\"IN_STOCK\",\"is_preorder\":false}')
        r = extract_availability(html, URL)
        self.assertEqual(r["status"], "in_stock")

    def test_embedded_related_product_ignored(self):
        # منتج ذو صلة متاح لا يثبت توفر منتجنا
        html = page(r'{\"url_key\":\"blue-controller\",\"stock_status\":\"IN_STOCK\",\"is_preorder\":false}')
        r = extract_availability(html, URL)
        self.assertEqual(r["status"], "unknown")

    def test_embedded_preorder(self):
        html = page(r'{\"url_key\":\"red-controller\",\"stock_status\":\"IN_STOCK\",\"is_preorder\":true}')
        r = extract_availability(html, URL)
        self.assertEqual(r["status"], "preorder")

    def test_arabic_out_of_stock_text(self):
        r = extract_availability(page("<p>غير متوفر حاليًا</p>"), URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_arabic_in_stock_text(self):
        r = extract_availability(page("<p>متوفر الآن في المخزون</p>"), URL)
        self.assertEqual(r["status"], "in_stock")

    def test_enabled_buy_button_medium(self):
        r = extract_availability(page("<button>Add to Cart</button>"), URL)
        self.assertEqual((r["status"], r["confidence"]), ("in_stock", "medium"))

    def test_disabled_buy_button_out(self):
        r = extract_availability(page("<button disabled>Add to Cart</button>"), URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_notify_me_out(self):
        r = extract_availability(page("<p>Notify me when available</p>"), URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_only_left_in_stock(self):
        r = extract_availability(page("<p>Only 2 left in stock</p>"), URL)
        self.assertEqual(r["status"], "in_stock")

    def test_structured_beats_buy_button(self):
        # JSON-LD نافد + زر عام مفعّل (variant آخر) = نافد، لا متاح
        r = extract_availability(page(jsonld("OutOfStock") + "<button>Add to Cart</button>"), URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_meta_availability(self):
        r = extract_availability(page('<meta property="product:availability" content="in stock">'), URL)
        self.assertEqual(r["status"], "in_stock")

    def test_inventory_zero_out(self):
        html = page('<script type="application/ld+json">{"@type":"Product","offers":'
                    '{"price":269,"inventoryLevel":{"value":0}}}</script>')
        r = extract_availability(html, URL)
        self.assertEqual(r["status"], "out_of_stock")

    def test_normalize_variants(self):
        self.assertEqual(normalize_status("https://schema.org/InStock"), "in_stock")
        self.assertEqual(normalize_status("OUT_OF_STOCK"), "out_of_stock")
        self.assertIsNone(normalize_status("whatever"))

if __name__ == "__main__":
    unittest.main()
