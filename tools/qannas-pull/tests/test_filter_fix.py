#!/usr/bin/env python3
"""تدريب 2026-12-19: منع خاطئ وقبول خاطئ معًا (أمثلة حقيقية من التدقيق)."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comparison_tools import pair_gate

def prod(store, title, price=300, url=None, **kw):
    d = {"store": store, "title": title, "price": price, "price_sar": price,
         "currency": "SAR", "url": url or f"https://{store}.example/1",
         "availability": "in_stock", "tax_included": True, "image": "https://i/x.png"}
    d.update(kw); return d

class FalseBlockFixed(unittest.TestCase):
    def test_motherboard_no_color_accepted(self):
        a = prod("cazasouq", "ASUS TUF Gaming B850M-PLUS WIFI Motherboard", 1030, category="pc parts")
        b = prod("kanaa", "ASUS TUF Gaming B850M-PLUS WIFI Motherboard", 1199, category="pc parts")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_store_name_brand_ignored(self):
        a = prod("amazon", "Gigabyte MO27Q2A Monitor True Black", 1500, category="gaming monitor")
        b = prod("infiniarc", "Gigabyte MO27Q2A Monitor True Black", 1550,
                 category="gaming monitor", brand="InfiniArc")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_arabic_color_and_model(self):
        a = prod("extra", "لوجيتك جي733 سماعة لاسلكية اسود", 679, category="gaming headset")
        b = prod("kanaa", "Logitech G733 LIGHTSPEED Wireless Headset Black", 600, category="gaming headset")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_word_model_name_path(self):
        a = prod("extra", "SteelSeries Arctis Nova Pro Wireless Headset Black", 900, category="gaming headset")
        b = prod("kanaa", "SteelSeries Arctis Nova Pro Wireless Gaming Headset Black", 950, category="gaming headset")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_price_ratio_not_hard_reject(self):
        a = prod("amazon", "Logitech G502 Hero Wired Gaming Mouse Black", 124, category="gaming mouse")
        b = prod("cazasouq", "Logitech G502 Hero Wired Gaming Mouse Black", 290, category="gaming mouse")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_hyphen_model_joined(self):
        a = prod("extra", "Sony WH-1000XM5 Wireless Headphones Black", 1200, category="gaming headset")
        b = prod("kanaa", "Sony WH1000XM5 Wireless Headphones Black", 1250, category="gaming headset")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_cable_in_cables_category_not_accessory(self):
        a = prod("feeh", "UGREEN HDMI Cable 1m Black", 40, category="cables")
        b = prod("kanaa", "UGREEN HDMI Cable 1m Black", 45, category="cables")
        self.assertEqual(pair_gate(a, b)["verdict"], "قبول")
    def test_tri_mode_not_wired_conflict(self):
        a = prod("extra", "Attack Shark X11 BT 2.4G Wireless Wired Gaming Mouse Black", 150, category="gaming mouse")
        b = prod("kanaa", "Attack Shark X11 Wireless Gaming Mouse Black", 160, category="gaming mouse")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_out_of_stock_identity_accept_publish_deferred(self):
        a = prod("extra", "Logitech G502 Hero Wired Mouse Black", 200, category="gaming mouse")
        b = prod("feeh", "Logitech G502 Hero Wired Mouse Black", 210,
                 category="gaming mouse", availability="out_of_stock")
        g = pair_gate(a, b)
        self.assertEqual(g["verdict"], "قبول"); self.assertFalse(g["publishable"])

class FalseAcceptBlocked(unittest.TestCase):
    def test_cat6_vs_cat7_rejected(self):
        a = prod("feeh", "UGREEN Ethernet Cable CAT 6 Pure Copper 10m Black", 75, category="cables")
        b = prod("kanaa", "UGREEN 10m Black Braided Pure Copper Cat 7 Ethernet Cable", 59, category="cables")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_ram_mhz_rejected(self):
        a = prod("cazasouq", "XPG Spectrix D35G DDR4 16GB (2x8GB) 3600MHz Black", 550, category="pc parts")
        b = prod("feeh", "ADATA XPG Spectrix D35G DDR4 16GB (2x8GB) 3200MHz Black", 782, category="pc parts")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_motherboard_suffix_rejected(self):
        a = prod("cazasouq", "ASUS TUF Gaming B850M-PLUS WIFI Motherboard", 1030, category="pc parts")
        b = prod("kanaa", "ASUS TUF Gaming B850M-E WIFI Motherboard", 900, category="pc parts")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_arabic_white_vs_black_rejected(self):
        a = prod("extra", "لوجيتك جي305 اكس ماوس ابيض", 200, category="gaming mouse")
        b = prod("kanaa", "Logitech G305 X Gaming Mouse Black", 210, category="gaming mouse")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_watt_rejected(self):
        a = prod("extra", "Corsair RMx 750W Power Supply", 500, category="pc parts")
        b = prod("kanaa", "Corsair RMx 850W Power Supply", 600, category="pc parts")
        self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
    def test_length_cm_m_equal(self):
        a = prod("feeh", "UGREEN USB-C Cable 150cm Black", 40, category="cables")
        b = prod("kanaa", "UGREEN USB-C Cable 1.5m Black", 45, category="cables")
        self.assertNotEqual(pair_gate(a, b)["verdict"], "رفض")

if __name__ == "__main__":
    unittest.main()
