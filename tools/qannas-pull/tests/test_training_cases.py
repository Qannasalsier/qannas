#!/usr/bin/env python3
"""حالات تدريب مزروعة جديدة (2026-12-19) — توسيع بلا تكرار للحالات القائمة.

اتجاهان: منع خاطئ (نفس المنتج يجب ألا يُرفض/يُحجز) وقبول خاطئ
(منتج/variant مختلف يجب أن يُرفض أو يُحجز مراجعة، لا قبول).

13 حالة كانت معلّمة expectedFailure (عيوب حقيقية اكتُشفت أثناء كتابة
هذا الملف) أُصلحت كلها في الأدوات بتاريخ 2026-12-19 وأُزيلت العلامات
دون تخفيف أي توقع؛ التعليقات عند كل حالة توثّق العيب الأصلي.
"""
import itertools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comparison_accelerator import Features, accelerate, prefilter_reject, spec_flags
from comparison_tools import pair_gate

_counter = itertools.count(1)


def prod(store, title, price=300, **kw):
    d = {"store": store, "title": title, "price": price, "price_sar": price,
         "currency": "SAR",
         "url": f"https://{store}.example/p{next(_counter)}",
         "availability": "in_stock", "tax_included": True,
         "image": "https://i/x.png"}
    d.update(kw)
    return d


class GateCase(unittest.TestCase):
    def assertVerdict(self, a, b, expected):
        g = pair_gate(a, b)
        self.assertEqual(
            g["verdict"], expected,
            f"{a['title']} × {b['title']} -> {g['verdict']} "
            f"hard={g['hard']} soft={g['soft']}")
        return g


# ---------------------------------------------------------------- منع خاطئ
class FalseBlockArabic(GateCase):
    """عربي × إنجليزي: ماركة ولون وموديل منقحر."""

    def test_ar_brand_color_model_hero(self):
        self.assertVerdict(
            prod("extra", "لوجيتك جي502 هيرو ماوس قيمنق اسود", 199,
                 category="gaming mouse"),
            prod("kanaa", "Logitech G502 Hero Gaming Mouse Black", 215,
                 category="gaming mouse"), "قبول")

    def test_ar_brand_en_model_white(self):
        self.assertVerdict(
            prod("extra", "لوجيتك G304 ماوس لاسلكي ابيض", 149,
                 category="gaming mouse"),
            prod("feeh", "Logitech G304 Wireless Mouse White", 159,
                 category="gaming mouse"), "قبول")

    def test_ar_brand_sony_model(self):
        self.assertVerdict(
            prod("extra", "سوني WH1000XM5 سماعة لاسلكية اسود", 1199,
                 category="gaming headset"),
            prod("kanaa", "Sony WH-1000XM5 Wireless Headphones Black", 1249,
                 category="gaming headset"), "قبول")

    def test_ar_suffix_x_and_color(self):
        # اكس = X لاحقة variant، لا غيابها
        self.assertVerdict(
            prod("extra", "لوجيتك جي305 اكس ماوس لاسلكي ابيض", 199,
                 category="gaming mouse"),
            prod("kanaa", "Logitech G305 X Wireless Mouse White", 209,
                 category="gaming mouse"), "قبول")

    def test_ar_brand_and_word_name(self):
        self.assertVerdict(
            prod("extra", "ستيلسيريز اركتيس نوفا برو سماعة لاسلكية اسود", 899,
                 category="gaming headset"),
            prod("kanaa", "SteelSeries Arctis Nova Pro Wireless Headset Black",
                 949, category="gaming headset"), "قبول")

    def test_ar_pink(self):
        self.assertVerdict(
            prod("extra", "لوجيتك G733 سماعة لاسلكية وردي", 549,
                 category="gaming headset"),
            prod("kanaa", "Logitech G733 Wireless Headset Pink", 529,
                 category="gaming headset"), "قبول")

    def test_ar_definite_article_color(self):
        # عيب: colors_of في identity_audit لا تجرّد «ال» (model_index يجرّدها)،
        # فـ«الأسود» لا يُقرأ لونًا ويُحجز الزوج مراجعة بدل قبول.
        self.assertVerdict(
            prod("extra", "ريدراجون K630 كيبورد سلكي الأسود", 179,
                 category="gaming keyboard"),
            prod("kanaa", "Redragon K630 Wired Keyboard Black", 189,
                 category="gaming keyboard"), "قبول")


class FalseBlockFeatureColor(GateCase):
    """لون ميزة (سويتش/LED/ألياف) لا يتعارض مع لون الجسم."""

    def test_red_switch_white_body(self):
        self.assertVerdict(
            prod("feeh", "Redragon K630 Wired Keyboard White Red Switch", 169,
                 category="gaming keyboard"),
            prod("kanaa", "Redragon K630 Wired Keyboard White", 179,
                 category="gaming keyboard"), "قبول")

    def test_carbon_fiber_white_body(self):
        self.assertVerdict(
            prod("amazon",
                 "HyperX Pulsefire Haste 2 Wireless Mouse Carbon Fiber White",
                 249, category="gaming mouse"),
            prod("kanaa", "HyperX Pulsefire Haste 2 Wireless Mouse White", 259,
                 category="gaming mouse"), "قبول")

    def test_blue_led_white_body(self):
        self.assertVerdict(
            prod("feeh", "Keychron K8 Wired Keyboard White Blue LED", 299,
                 category="gaming keyboard"),
            prod("kanaa", "Keychron K8 Wired Keyboard White", 309,
                 category="gaming keyboard"), "قبول")

    def test_black_switch_white_body(self):
        self.assertVerdict(
            prod("feeh", "Keychron K8 Wired Keyboard White Black Switch", 299,
                 category="gaming keyboard"),
            prod("kanaa", "Keychron K8 Wired Keyboard White", 309,
                 category="gaming keyboard"), "قبول")

    def test_brown_switch_black_body(self):
        self.assertVerdict(
            prod("feeh", "Keychron K8 Wired Keyboard Black Brown Switch", 299,
                 category="gaming keyboard"),
            prod("kanaa", "Keychron K8 Wired Keyboard Black", 309,
                 category="gaming keyboard"), "قبول")

    def test_midnight_shade_black(self):
        self.assertVerdict(
            prod("extra", "Logitech G502 Hero Wired Mouse Midnight Black", 199,
                 category="gaming mouse"),
            prod("kanaa", "Logitech G502 Hero Wired Mouse Black", 209,
                 category="gaming mouse"), "قبول")

    def test_ar_red_switch_feature(self):
        # عيب: تجريد لون الميزة إنجليزي فقط؛ «سويتش احمر» يُقرأ لون جسم ثانٍ
        # فيُحجز الزوج مراجعة بدل قبول.
        self.assertVerdict(
            prod("feeh", "ريدراجون K630 كيبورد سلكي ابيض سويتش احمر", 169,
                 category="gaming keyboard"),
            prod("kanaa", "Redragon K630 Wired Keyboard White", 179,
                 category="gaming keyboard"), "قبول")


class FalseBlockIdentifiers(GateCase):
    """معرّفات بترقيم مختلف تحسم غياب اللون."""

    def test_mpn_punctuation_no_color(self):
        self.assertVerdict(
            prod("amazon", "Logitech G Pro X Superlight Wireless Mouse White",
                 449, category="gaming mouse", mpn="910-005880"),
            prod("kanaa", "Logitech G Pro X Superlight Wireless Mouse", 469,
                 category="gaming mouse", mpn="910.005880"), "قبول")

    def test_mpn_case_and_hyphen_no_color(self):
        self.assertVerdict(
            prod("infiniarc", "Razer DeathAdder V3 Wired Mouse Black", 249,
                 category="gaming mouse", mpn="RZ01-04640100"),
            prod("feeh", "Razer DeathAdder V3 Wired Mouse", 259,
                 category="gaming mouse", mpn="rz0104640100"), "قبول")

    def test_gtin_leading_zero_no_color(self):
        self.assertVerdict(
            prod("cazasouq", "Logitech G733 Wireless Headset Blue", 490,
                 category="gaming headset", gtin="05099206127333"),
            prod("la3eb", "Logitech G733 Wireless Headset", 450,
                 category="gaming headset", gtin="5099206127333"), "قبول")

    def test_gtin_buried_in_sku_no_color(self):
        # عيب: pair_gate لا ينظر في sku إطلاقًا، فـGTIN المدفون فيه
        # (GK-<EAN> عند لاعب) لا يحسم غياب اللون ويُحجز الزوج مراجعة،
        # رغم أن المسرّع يولّد الزوج بهذا الدليل نفسه.
        self.assertVerdict(
            prod("cazasouq", "Logitech G733 Wireless Headset Blue", 490,
                 category="gaming headset", gtin="5099206127333"),
            prod("la3eb", "Logitech G733 Wireless Headset", 450,
                 category="gaming headset", sku="GK-5099206127333"), "قبول")

    def test_decisive_sku_no_color(self):
        # عيب: SKU مصنّع متطابق حرفيًا في الطرفين لا يُعد دليل هوية
        # في pair_gate، فيُحجز غياب اللون مراجعة.
        self.assertVerdict(
            prod("extra", "Sony DualSense Wireless Controller White", 269,
                 category="controller", sku="CFI-ZCT1W"),
            prod("kanaa", "Sony DualSense Wireless Controller", 279,
                 category="controller", sku="CFI-ZCT1W"), "قبول")


class FalseBlockNameEquivalencePrice(GateCase):
    def test_dualsense_edge_word_path(self):
        self.assertVerdict(
            prod("amazon", "Sony DualSense Edge Wireless Controller White",
                 749, category="controller"),
            prod("extra", "Sony DualSense Edge Wireless Controller White",
                 769, category="controller"), "قبول")

    def test_dualsense_split_word(self):
        # عيب: مسار الاسم الكلمي يشترط كلمتين مميزتين مشتركتين، وDualSense
        # كلمة واحدة مميزة؛ ماركة+اسم+لون+اتصال+فئة متطابقة ومع ذلك
        # «أدلة هوية غير كافية» ومراجعة بدل قبول.
        self.assertVerdict(
            prod("amazon", "Sony Dual Sense Wireless Controller White", 269,
                 category="controller"),
            prod("extra", "Sony DualSense Wireless Controller White", 279,
                 category="controller"), "قبول")

    def test_dualsense_arabic_not_rejected(self):
        # الاسم العربي المنقحر لا يُرفض؛ يُحجز مراجعة على الأقل
        # (نفس جذر حالة Dual Sense أعلاه إن قُبل لاحقًا).
        g = pair_gate(
            prod("extra", "سوني يد تحكم دول سينس لاسلكية ابيض", 269,
                 category="controller"),
            prod("kanaa", "Sony DualSense Wireless Controller White", 279,
                 category="controller"))
        self.assertIn(g["verdict"], ("قبول", "مراجعة"))

    def test_grey_gray_spelling(self):
        self.assertVerdict(
            prod("extra", "Logitech M650 Wireless Mouse Gray", 139,
                 category="gaming mouse"),
            prod("kanaa", "Logitech M650 Wireless Mouse Grey", 145,
                 category="gaming mouse"), "قبول")

    def test_length_feet_cm_equal(self):
        self.assertVerdict(
            prod("feeh", "UGREEN USB-C Cable 6ft Black", 49, category="cables"),
            prod("kanaa", "UGREEN USB-C Cable 180cm Black", 52,
                 category="cables"), "قبول")

    def test_capacity_1000gb_equals_1tb(self):
        self.assertVerdict(
            prod("cazasouq", "Samsung 990 Pro MZ-V9P1T0 1000GB SSD Black",
                 399, category="pc parts"),
            prod("kanaa", "Samsung 990 Pro MZ-V9P1T0 1TB SSD Black", 419,
                 category="pc parts"), "قبول")

    def test_ram_kit_notation_equal(self):
        self.assertVerdict(
            prod("cazasouq",
                 "G.Skill Trident Z5 RGB DDR5 32GB (2x16GB) 6000MHz Black",
                 549, category="pc parts", brand="G.Skill"),
            prod("feeh", "G.Skill Trident Z5 RGB DDR5 2x16GB 6000MHz Black",
                 569, category="pc parts", brand="G.Skill"), "قبول")

    def test_price_ratio_above_2_2_review_not_reject(self):
        # نسبة 2.68: مراجعة تدقيق سعر/variant، لا رفض هوية ولا قبول أعمى
        g = self.assertVerdict(
            prod("amazon", "Razer DeathAdder V3 Wired Mouse Black", 149,
                 category="gaming mouse"),
            prod("cazasouq", "Razer DeathAdder V3 Wired Mouse Black", 399,
                 category="gaming mouse"), "مراجعة")
        self.assertTrue(any("سعر" in s for s in g["soft"]))


# --------------------------------------------------------------- قبول خاطئ
# جدول حالات رفض/حجز صريحة؛ يُعاد استخدامه في اختبار مرآة المصفاة.
FALSE_ACCEPT = [
    # لاحقة لوحة/نسخة
    ("b760m_plus_vs_e",
     prod("cazasouq", "ASUS TUF Gaming B760M-PLUS WIFI Motherboard", 749,
          category="pc parts"),
     prod("kanaa", "ASUS TUF Gaming B760M-E WIFI Motherboard", 649,
          category="pc parts"), "رفض"),
    ("b760m_plus_one_side",
     prod("cazasouq", "ASUS TUF Gaming B760M WIFI Motherboard", 699,
          category="pc parts"),
     prod("kanaa", "ASUS TUF Gaming B760M-PLUS WIFI Motherboard", 749,
          category="pc parts"), "رفض"),
    ("hero_vs_x",
     prod("extra", "Logitech G502 Hero Wired Mouse Black", 199,
          category="gaming mouse"),
     prod("kanaa", "Logitech G502 X Wired Mouse Black", 249,
          category="gaming mouse"), "رفض"),
    ("hero_vs_plain_held",
     prod("extra", "Logitech G502 Hero Wired Mouse Black", 199,
          category="gaming mouse"),
     prod("kanaa", "Logitech G502 Wired Mouse Black", 179,
          category="gaming mouse"), "مراجعة"),
    ("superlight_vs_plain_held",
     prod("amazon", "Logitech G Pro X Superlight Wireless Mouse White", 449,
          category="gaming mouse"),
     prod("kanaa", "Logitech G Pro X Wireless Mouse White", 399,
          category="gaming mouse"), "مراجعة"),
    ("rtx4070_ti_vs_super",
     prod("cazasouq", "MSI GeForce RTX 4070 Ti Graphics Card", 3199,
          category="pc parts"),
     prod("kanaa", "MSI GeForce RTX 4070 Super Graphics Card", 2699,
          category="pc parts"), "رفض"),
    ("rtx4070_ti_vs_plain_held",
     prod("cazasouq", "MSI GeForce RTX 4070 Ti Graphics Card", 3199,
          category="pc parts"),
     prod("kanaa", "MSI GeForce RTX 4070 Graphics Card", 2499,
          category="pc parts"), "مراجعة"),
    # إصدار/جيل/فئة
    ("v2_vs_v3",
     prod("extra", "Razer DeathAdder V2 Wired Mouse Black", 179,
          category="gaming mouse"),
     prod("kanaa", "Razer DeathAdder V3 Wired Mouse Black", 249,
          category="gaming mouse"), "رفض"),
    ("gen4_vs_gen5",
     prod("extra", "Astro A50 Wireless Headset Gen 4 Black", 999,
          category="gaming headset"),
     prod("kanaa", "Astro A50 Wireless Headset Gen 5 Black", 1199,
          category="gaming headset"), "رفض"),
    ("pro_vs_max",
     prod("feeh", "Keychron K8 Pro Wireless Keyboard White", 349,
          category="gaming keyboard"),
     prod("kanaa", "Keychron K8 Max Wireless Keyboard White", 399,
          category="gaming keyboard"), "رفض"),
    ("pcie_gen4_vs_gen5",
     prod("cazasouq", "Samsung 990 Pro 1TB PCIe Gen4 SSD Black", 399,
          category="pc parts"),
     prod("kanaa", "Samsung 990 Pro 1TB PCIe Gen5 SSD Black", 549,
          category="pc parts"), "رفض"),
    # سعة/ذاكرة
    ("ssd_1tb_vs_2tb",
     prod("cazasouq", "WD Black SN850X 1TB SSD", 449, category="pc parts",
          brand="WD"),
     prod("kanaa", "WD Black SN850X 2TB SSD", 799, category="pc parts",
          brand="WD"), "رفض"),
    ("ram_16gb_vs_32gb",
     prod("cazasouq", "Corsair Vengeance DDR5 16GB (2x8GB) 6000MHz Black",
          279, category="pc parts"),
     prod("feeh", "Corsair Vengeance DDR5 32GB (2x16GB) 6000MHz Black",
          449, category="pc parts"), "رفض"),
    ("ddr4_vs_ddr5_same_mhz",
     prod("cazasouq", "Kingston Fury Beast 16GB DDR4 3200MHz Black", 199,
          category="pc parts", brand="Kingston"),
     prod("feeh", "Kingston Fury Beast 16GB DDR5 3200MHz Black", 249,
          category="pc parts", brand="Kingston"), "رفض"),
    ("mhz_6000_vs_5600",
     prod("cazasouq", "Corsair Vengeance DDR5 32GB (2x16GB) 6000MHz Black",
          449, category="pc parts"),
     prod("feeh", "Corsair Vengeance DDR5 32GB (2x16GB) 5600MHz Black",
          419, category="pc parts"), "رفض"),
    ("cl30_vs_cl36",
     prod("cazasouq",
          "Corsair Vengeance DDR5 32GB (2x16GB) 6000MHz CL30 Black", 449,
          category="pc parts"),
     prod("feeh", "Corsair Vengeance DDR5 32GB (2x16GB) 6000MHz CL36 Black",
          429, category="pc parts"), "رفض"),
    # وات/طول/فئة كيبل
    ("watt_650_vs_750",
     prod("extra", "Corsair RM Series 650W Power Supply", 399,
          category="pc parts"),
     prod("kanaa", "Corsair RM Series 750W Power Supply", 449,
          category="pc parts"), "رفض"),
    ("cable_1m_vs_2m",
     prod("feeh", "UGREEN USB-C Cable 1m Black", 39, category="cables"),
     prod("kanaa", "UGREEN USB-C Cable 2m Black", 49, category="cables"),
     "رفض"),
    ("cat6_vs_cat7_5m",
     prod("feeh", "UGREEN Cat6 Ethernet Cable 5m Black", 45,
          category="cables"),
     prod("kanaa", "UGREEN Cat7 Ethernet Cable 5m Black", 55,
          category="cables"), "رفض"),
    ("cat8_vs_cat7",
     prod("feeh", "UGREEN Cat8 Ethernet Cable 5m Black", 75,
          category="cables"),
     prod("kanaa", "UGREEN Cat7 Ethernet Cable 5m Black", 55,
          category="cables"), "رفض"),
    # شاشة
    ("hz_165_vs_240",
     prod("extra", "Samsung Odyssey G5 27 inch 165Hz Monitor", 1099,
          category="gaming monitor"),
     prod("kanaa", "Samsung Odyssey G5 27 inch 240Hz Monitor", 1399,
          category="gaming monitor"), "رفض"),
    ("inch_27_vs_32",
     prod("extra", "Samsung Odyssey G5 27 inch 165Hz Monitor", 1099,
          category="gaming monitor"),
     prod("kanaa", "Samsung Odyssey G5 32 inch 165Hz Monitor", 1299,
          category="gaming monitor"), "رفض"),
    # لون جسم متعارض (مع لون ميزة مشترك لا يخفيه)
    ("ar_black_vs_en_white",
     prod("extra", "لوجيتك G304 ماوس لاسلكي اسود", 149,
          category="gaming mouse"),
     prod("kanaa", "Logitech G304 Wireless Mouse White", 159,
          category="gaming mouse"), "رفض"),
    ("white_vs_black_same_red_switch",
     prod("feeh", "Redragon K630 Wired Keyboard White Red Switch", 169,
          category="gaming keyboard"),
     prod("kanaa", "Redragon K630 Wired Keyboard Black Red Switch", 169,
          category="gaming keyboard"), "رفض"),
    ("two_tone_vs_single_held",
     prod("extra", "Logitech G304 Wireless Mouse White Black", 149,
          category="gaming mouse"),
     prod("kanaa", "Logitech G304 Wireless Mouse Black", 159,
          category="gaming mouse"), "مراجعة"),
    # اتصال/حزمة/نسخة منطقة
    ("wired_vs_wireless",
     prod("extra", "Razer Viper V3 Wireless Mouse Black", 449,
          category="gaming mouse"),
     prod("kanaa", "Razer Viper V3 Wired Mouse Black", 399,
          category="gaming mouse"), "رفض"),
    ("bundle_one_side",
     prod("extra", "Microsoft Xbox Wireless Controller White", 219,
          category="controller"),
     prod("kanaa", "Microsoft Xbox Wireless Controller White Bundle", 299,
          category="controller"), "رفض"),
    ("japan_version_ar_one_side",
     prod("extra", "Sony DualSense Wireless Controller White", 269,
          category="controller"),
     prod("kanaa", "Sony DualSense Wireless Controller White نسخة يابانية",
          299, category="controller"), "رفض"),
    # WiFi في طرف واحد: حجز لا قبول
    ("wifi_one_side_held",
     prod("cazasouq", "ASUS Prime B760M-A Motherboard", 549,
          category="pc parts"),
     prod("kanaa", "ASUS Prime B760M-A WIFI Motherboard", 649,
          category="pc parts"), "مراجعة"),
    # معرّف مختلف رغم تطابق العنوان: حجز لا قبول
    ("mpn_different_held",
     prod("amazon", "Logitech G Pro X Superlight Wireless Mouse White", 449,
          category="gaming mouse", mpn="910-005880"),
     prod("kanaa", "Logitech G Pro X Superlight Wireless Mouse White", 469,
          category="gaming mouse", mpn="910-005881"), "مراجعة"),
    ("gtin_different_held",
     prod("cazasouq", "Logitech G733 Wireless Headset Blue", 490,
          category="gaming headset", gtin="5099206127333"),
     prod("la3eb", "Logitech G733 Wireless Headset Blue", 450,
          category="gaming headset", gtin="5099206127340"), "مراجعة"),
    # كفاءة مزود: يُرفض (حاليًا بسبب قراءة Gold/Bronze لونًا — حكم صحيح
    # لسبب جانبي؛ إن جُرّدت ألوان الكفاءة لزم قاعدة كفاءة صريحة)
    ("psu_80plus_gold_vs_bronze",
     prod("extra", "Corsair RM Series 750W 80 Plus Gold Power Supply", 449,
          category="pc parts"),
     prod("kanaa", "Corsair RM Series 750W 80 Plus Bronze Power Supply", 399,
          category="pc parts"), "رفض"),
]


class FalseAcceptTable(GateCase):
    def test_false_accept_cases(self):
        for name, a, b, expected in FALSE_ACCEPT:
            with self.subTest(case=name):
                self.assertVerdict(a, b, expected)


class FalseAcceptDiscoveredDefects(GateCase):
    """قبول خاطئ فعلي اليوم: كل حالة variant مختلف يمر قبولًا."""

    def test_cat6a_vs_cat6(self):
        # عيب: cat regex يلتقط 6 من Cat6A فيتساوى مع Cat6، ولا علم
        # مواصفة في المسرّع أيضًا (نفس النمط)؛ كيبلان مختلفان يُقبلان.
        self.assertVerdict(
            prod("feeh", "UGREEN Cat6A Ethernet Cable 5m Black", 65,
                 category="cables"),
            prod("kanaa", "UGREEN Cat6 Ethernet Cable 5m Black", 45,
                 category="cables"), "رفض")

    def test_mk2_vs_mk3(self):
        # عيب: استخراج الإصدار يعرف mk2 فقط (mk ii|2) ولا يعرف mk3،
        # فلا تعارض إصدار ويُقبل Mk2 × Mk3.
        self.assertVerdict(
            prod("feeh", "Keychron K8 Mk2 Wired Keyboard White", 299,
                 category="gaming keyboard"),
            prod("kanaa", "Keychron K8 Mk3 Wired Keyboard White", 329,
                 category="gaming keyboard"), "رفض")

    def test_2nd_gen_vs_3rd_gen(self):
        # عيب: gen2 تُستخرج من 2nd gen ولا مقابل لـ3rd gen.
        self.assertVerdict(
            prod("extra", "HyperX Cloud Alpha Wireless Headset 2nd Gen Black",
                 399, category="gaming headset"),
            prod("kanaa", "HyperX Cloud Alpha Wireless Headset 3rd Gen Black",
                 449, category="gaming headset"), "رفض")

    def test_wifi6_vs_wifi7_motherboard(self):
        # عيب: البوابة ترى WiFi قيمة منطقية فقط؛ WiFi6 × WiFi7 لوحتان
        # مختلفتان تُقبلان (المسرّع يعلّم المواصفة لكن الحكم قبول).
        self.assertVerdict(
            prod("cazasouq", "ASUS TUF Gaming B760M-PLUS WIFI6 Motherboard",
                 749, category="pc parts"),
            prod("kanaa", "ASUS TUF Gaming B760M-PLUS WIFI7 Motherboard",
                 849, category="pc parts"), "رفض")

    def test_hdmi_2_0_vs_2_1_cable(self):
        # عيب: إصدار HDMI غير مستخرج في البوابة ولا في أعلام المسرّع.
        self.assertVerdict(
            prod("feeh", "UGREEN HDMI 2.0 Cable 2m Black", 45,
                 category="cables"),
            prod("kanaa", "UGREEN HDMI 2.1 Cable 2m Black", 65,
                 category="cables"), "رفض")

    def test_usb_2_0_vs_3_0_cable(self):
        # عيب: إصدار USB غير مستخرج في البوابة (المسرّع يعلّمه فقط).
        self.assertVerdict(
            prod("feeh", "UGREEN USB 2.0 Cable 1m Black", 25,
                 category="cables"),
            prod("kanaa", "UGREEN USB 3.0 Cable 1m Black", 35,
                 category="cables"), "رفض")

    def test_tkl_vs_full_size_keyboard(self):
        # عيب: تخطيط الكيبورد (TKL × Full Size) غير مستخرج.
        self.assertVerdict(
            prod("feeh", "Keychron K8 TKL Wired Keyboard White", 299,
                 category="gaming keyboard"),
            prod("kanaa", "Keychron K8 Full Size Wired Keyboard White", 329,
                 category="gaming keyboard"), "رفض")


# ------------------------------------------------------------------ المسرّع
class AcceleratorTraining(GateCase):
    def test_arabic_pair_generated_and_accepted(self):
        ps = [prod("extra", "لوجيتك جي733 سماعة لاسلكية اسود", 679,
                   category="gaming headset"),
              prod("kanaa", "Logitech G733 LIGHTSPEED Wireless Headset Black",
                   600, category="gaming headset"),
              prod("feeh", "Razer Kraken V3 Headset Black", 300,
                   category="gaming headset")]
        r = accelerate(ps, [], top=10)
        pairs = {(c["a"]["store"], c["b"]["store"]): c["verdict"]
                 for c in r["all_candidates"]}
        self.assertEqual(pairs.get(("extra", "kanaa")), "قبول")

    def test_prefilter_mirror_on_false_accept_table(self):
        # مرآة المصفاة: ما ترفضه المصفاة يجب أن يرفضه pair_gate حتمًا
        checked = 0
        for name, a, b, _ in FALSE_ACCEPT:
            if prefilter_reject(Features(0, a), Features(1, b)):
                checked += 1
                with self.subTest(case=name):
                    self.assertEqual(pair_gate(a, b)["verdict"], "رفض")
        self.assertGreater(checked, 10)

    def test_prefilter_mirror_mpn_punctuation(self):
        # عيب: المصفاة تقارن المعرّفات خامًا (raw_ids) بينما pair_gate
        # يطبّع الترقيم؛ MPN بترقيم مختلف + اسمان منفصلان => المصفاة
        # ترفض «اسم منتج مختلف» والبوابة تحجز مراجعة، فتنكسر المرآة.
        a = prod("amazon", "HyperX Cloud Alpha Wireless Headset Black", 399,
                 category="gaming headset", mpn="4P5D4AA")
        b = prod("kanaa", "HyperX Casque Audio Sans Fil Black", 419,
                 category="gaming headset", mpn="4P5D-4AA")
        pre = prefilter_reject(Features(0, a), Features(1, b))
        self.assertTrue(pre is None or pair_gate(a, b)["verdict"] == "رفض",
                        f"prefilter={pre} gate={pair_gate(a, b)['verdict']}")

    def test_buried_gtin_pair_generated_and_accepted(self):
        # الاكتشاف يعمل (زوج مولّد بدليل EAN مدفون) والبوابة تحسم غياب
        # اللون بالمعرّف نفسه فالحكم قبول — إصلاح عيب
        # test_gtin_buried_in_sku_no_color بتاريخ 2026-12-19
        ps = [prod("cazasouq", "Logitech G733 Wireless Headset Blue", 490,
                   category="gaming headset", gtin="5099206127333"),
              prod("la3eb", "Logitech G733 Wireless Headset", 450,
                   category="gaming headset", sku="GK-5099206127333")]
        r = accelerate(ps, [], top=10)
        self.assertEqual(r["candidates_total"], 1)
        self.assertEqual(r["queue"][0]["verdict"], "قبول")

    def test_spec_flags_mark_wifi_and_usb_variants(self):
        # الأعلام موجودة لهذين (تُنزّل الأولوية) رغم قبول البوابة الخاطئ
        a = prod("cazasouq", "ASUS TUF Gaming B760M-PLUS WIFI6 Motherboard",
                 749, category="pc parts")
        b = prod("kanaa", "ASUS TUF Gaming B760M-PLUS WIFI7 Motherboard",
                 849, category="pc parts")
        self.assertTrue(any("wifi" in f
                            for f in spec_flags(Features(0, a), Features(1, b))))
        a = prod("feeh", "UGREEN USB 2.0 Cable 1m Black", 25, category="cables")
        b = prod("kanaa", "UGREEN USB 3.0 Cable 1m Black", 35, category="cables")
        self.assertTrue(any("usb" in f
                            for f in spec_flags(Features(0, a), Features(1, b))))


if __name__ == "__main__":
    unittest.main()
