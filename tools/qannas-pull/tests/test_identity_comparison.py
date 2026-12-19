#!/usr/bin/env python3
"""عيوب مزروعة: أحمر يفتح أزرق، سعر مختلف، منتج آخر، مقارنات منقلبة."""
import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from identity_audit import audit_page, extract_evidence
from comparison_tools import audit_existing, find_candidates, pair_gate, recompute
from filter_gate import FilterGate

def page(name="Sony DualSense Controller Red", price=269, sku="DS-RED",
         image="https://img.example/dualsense-red.png", offers=None, extra=""):
    off = offers or {"price": price, "priceCurrency": "SAR",
                     "availability": "https://schema.org/InStock"}
    return (f'<html><head><title>{name}</title>'
            f'<meta property="og:title" content="{name}">'
            f'<meta property="og:image" content="{image}">'
            f'<link rel="canonical" href="https://store.example/p/12345">'
            '<script type="application/ld+json">' + json.dumps(
                {"@type": "Product", "name": name, "sku": sku, "image": image,
                 "offers": off}) + f'</script></head><body>{extra}</body></html>')

DISPLAYED = {"title": "Sony DualSense Controller Red", "price": 269,
             "price_sar": 269, "currency": "SAR", "availability": "in_stock",
             "sku": "DS-RED", "image": "https://img.example/dualsense-red.png",
             "url": "https://store.example/p/12345", "store": "extra"}

class IdentityTests(unittest.TestCase):
    def audit(self, body, displayed=None, final=None):
        return audit_page(displayed or DISPLAYED, body, DISPLAYED["url"],
                          final or DISPLAYED["url"])
    def test_exact_match_passes(self):
        self.assertEqual(self.audit(page())["verdict"], "مطابق")
    def test_red_opens_blue_held(self):
        r = self.audit(page(name="Sony DualSense Controller Blue", sku="DS-BLUE",
                            image="https://img.example/dualsense-blue.png"))
        self.assertEqual(r["verdict"], "محجوز")
        self.assertTrue(any("لون" in h for h in r["hard"]))
    def test_price_mismatch_held(self):
        r = self.audit(page(price=349))
        self.assertEqual(r["verdict"], "محجوز")
        self.assertTrue(any("سعر" in h for h in r["hard"]))
    def test_other_product_held(self):
        r = self.audit(page(name="Microsoft Xbox Controller Black", sku="XB-1",
                            image="https://img.example/xbox-black.png"))
        self.assertEqual(r["verdict"], "محجوز")
    def test_variant_price_range_held(self):
        r = self.audit(page(offers={"@type": "AggregateOffer", "lowPrice": 269,
                                    "highPrice": 349, "priceCurrency": "SAR"}))
        self.assertEqual(r["verdict"], "محجوز")
    def test_multiple_variant_prices_held(self):
        r = self.audit(page(offers=[{"price": 269, "priceCurrency": "SAR"},
                                    {"price": 349, "priceCurrency": "SAR"}]))
        self.assertEqual(r["verdict"], "محجوز")
    def test_redirect_other_product_held(self):
        r = self.audit(page(), final="https://store.example/p/99999")
        self.assertEqual(r["verdict"], "محجوز")
    def test_availability_and_currency_held(self):
        r = self.audit(page(offers={"price": 269, "priceCurrency": "USD",
                                    "availability": "https://schema.org/OutOfStock"}))
        self.assertEqual(r["verdict"], "محجوز")
        self.assertGreaterEqual(len(r["hard"]), 2)
    def test_selected_variant_color_evidence(self):
        extra = ('<input type="radio" checked data-value-name="Red" '
                 'data-attribute-name="Color">')
        body = page(name="Sony DualSense Controller", extra=extra)
        self.assertEqual(self.audit(body)["verdict"], "مطابق")
        extra_blue = extra.replace("Red", "Blue")
        r = self.audit(page(name="Sony DualSense Controller", extra=extra_blue))
        self.assertEqual(r["verdict"], "محجوز")
    def test_filter_gate_blocks_identity_mismatch(self):
        item = dict(DISPLAYED, category="controllers", tax_included=True)
        ev = extract_evidence(page(name="Sony DualSense Controller Blue", sku="DS-BLUE",
                                   image="https://img.example/dualsense-blue.png"),
                              DISPLAYED["url"], DISPLAYED["url"])
        r = FilterGate().judge(item, page_evidence=ev, displayed=DISPLAYED)
        self.assertEqual(r["verdict"], "رفض")

def prod(store, title, price, url, **kw):
    d = {"store": store, "title": title, "price": price, "price_sar": price,
         "currency": "SAR", "url": url, "availability": "in_stock",
         "tax_included": True, "image": "https://i/x.png"}
    d.update(kw); return d

class ComparisonTests(unittest.TestCase):
    def test_confirmed_pair_accepted(self):
        a = prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1", gtin="111")
        b = prod("kanaa", "Sony DualSense Wireless Controller Red", 299, "https://k.example/2", gtin="111")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_color_version_capacity_conflicts_rejected(self):
        base = prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1")
        for title in ("Sony DualSense Controller Blue Wireless",
                      "Sony DualSense Controller Red Wired",
                      "Sony DualSense Controller Red Wireless Bundle"):
            other = prod("kanaa", title, 279, "https://k.example/2")
            self.assertEqual(pair_gate(base, other)["verdict"], "رفض", title)
        a = prod("extra", "Samsung 990 Pro 1TB SSD", 400, "https://e.example/3")
        b = prod("kanaa", "Samsung 990 Pro 2TB SSD", 700, "https://k.example/4")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
        a = prod("extra", "LG UltraGear 27GP850 165Hz Monitor", 1200, "https://e.example/5")
        b = prod("kanaa", "LG UltraGear 27GP850 144Hz Monitor", 1100, "https://k.example/6")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_one_sided_color_review_unless_decisive_id(self):
        # بلا معرّف: مراجعة. GTIN مشترك يرمز للvariant فيحسم اللون (تدقيق 2026-12-19)
        a = prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1")
        b = prod("kanaa", "Sony DualSense Controller Wireless", 299, "https://k.example/2")
        self.assertEqual(pair_gate(a, b)["verdict"], "مراجعة")
        a2 = prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1", gtin="111")
        b2 = prod("kanaa", "Sony DualSense Controller Wireless", 299, "https://k.example/2", gtin="111")
        self.assertEqual(pair_gate(a2, b2)["verdict"], "قبول")
    def test_recompute_cheaper_saving_tax_shipping(self):
        m = {"offers": [prod("extra", "X Red", 269, "https://e.example/1"),
                        prod("microless", "X Red", 240, "https://m.example/2",
                             tax_included=False, shipping_sar=30)]}
        rc = recompute(m)
        self.assertEqual(rc["cheaper_store"], "extra")  # 269 < 240+30
        self.assertEqual(rc["saving_sar"], 1)
        self.assertTrue(any("ضريبة" in n for r in rc["rows"] for n in r["notes"]))
    def test_audit_existing_flipped_duplicate_stale_offer(self):
        a = prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1")
        b = prod("kanaa", "Sony DualSense Controller Red Wireless", 299, "https://k.example/2")
        m = {"name": "DualSense Red", "offers": [dict(a, price=250, price_sar=250), b],
             "cheaper_store": "kanaa", "saving_sar": 999}
        r = audit_existing([m, dict(m)], [a, b])
        issues = " ".join(x["issue"] for x in r["issues"])
        self.assertIn("منقلب", issues); self.assertIn("مكررة", issues)
        self.assertIn("يخالف منتجه", issues)
    def test_candidates_exclude_existing_and_conflicts(self):
        products = [
            prod("extra", "Sony DualSense Controller Red Wireless", 269, "https://e.example/1", gtin="111"),
            prod("kanaa", "Sony DualSense Controller Red Wireless", 299, "https://k.example/2", gtin="111"),
            prod("feeh", "Sony DualSense Controller Blue Wireless", 289, "https://f.example/3", gtin="222")]
        r = find_candidates(products, [])
        accepted = [c for c in r["candidates"] if c["gate"]["verdict"] == "قبول"]
        self.assertEqual(len(accepted), 1)
        existing = [{"offers": [products[0], products[1]]}]
        r2 = find_candidates(products, existing)
        self.assertFalse([c for c in r2["candidates"] if c["gate"]["verdict"] == "قبول"])

if __name__ == "__main__":
    unittest.main()

class Training20261219Tests(unittest.TestCase):
    def test_spec_tokens_are_not_a_model(self):
        a = prod("amazon", "KOORUI G2721P 27 Inch QHD 200Hz 1ms Monitor", 550, "https://a.example/1", brand="KOORUI")
        b = prod("infiniarc", "LG UltraGear 27G610A-B QHD 27 Inch 200Hz 1ms Monitor", 829, "https://i.example/2", brand="LG")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_blue_voice_and_red_switch_not_body_color(self):
        a = prod("amazon", "Logitech G733 LIGHTSPEED Wireless Headset Blue VO!CE Black", 425, "https://a.example/1")
        b = prod("extra", "Logitech G733 LIGHTSPEED Wireless Headset Black", 679, "https://e.example/2")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_carbon_black_subset_ok(self):
        a = prod("kanaa", "Microsoft Xbox Wireless Controller Carbon Black", 219, "https://k.example/1")
        b = prod("extra", "Microsoft Xbox Wireless Controller Black", 239, "https://e.example/2")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_selected_body_color_must_be_stated(self):
        extra = ('<input type="radio" checked data-value-name="White" '
                 'data-attribute-name="Color">'
                 '<input type="radio" checked data-value-name="Red Switch" '
                 'data-attribute-name="Switch Type">')
        body = page(name="Redragon K630 Dragonborn RGB Wired Red Switch", sku="K630",
                    image="https://img.example/k630.png", extra=extra)
        displayed = {"title": "Redragon K630 Dragonborn RGB Wired Red Switch",
                     "price": 269, "price_sar": 269, "currency": "SAR",
                     "availability": "in_stock", "sku": "K630",
                     "image": "https://img.example/k630.png",
                     "url": "https://store.example/p/12345", "store": "feeh"}
        r = audit_page(displayed, body, displayed["url"], displayed["url"])
        self.assertEqual(r["verdict"], "محجوز")
