#!/usr/bin/env python3
"""اختبارات غير شبكية: تحليل JSON-LD وFeed نون وتوقيع علي إكسبريس."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from connectors import aliexpress_api, cazasouq, noon_admitad
from connectors.base import fetch_bytes_https, parse_jsonld_product
from matching import amazon_affiliate_url, build_matches, pair_score

HTML = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Test Headset",
 "sku":"ABC-1","brand":{"@type":"Brand","name":"Test"},
 "offers":{"@type":"Offer","price":"199.00","priceCurrency":"SAR",
 "availability":"https://schema.org/InStock"}}
</script></head></html>"""

YML = """<?xml version="1.0"?><yml_catalog><shop><offers>
<offer id="42"><name>Noon Item</name><price>149.5</price>
<currencyId>SAR</currencyId><url>https://www.noon.com/saudi-en/x</url>
<picture>https://f.nooncdn.com/x.jpg</picture></offer>
</offers></shop></yml_catalog>"""


def test_jsonld():
    it = parse_jsonld_product(HTML, "https://example.com/p", "extra", "gaming headset")
    assert it and it["price"] == 199.0 and it["currency"] == "SAR"
    assert it["availability"] == "in_stock" and it["sku"] == "ABC-1"


def test_noon_feed():
    items = noon_admitad.parse_feed(YML)
    assert len(items) == 1 and items[0]["price"] == 149.5
    assert items[0]["store"] == "noon"


def test_aliexpress_signing_and_idle():
    params = aliexpress_api.build_request(
        "aliexpress.affiliate.product.query", {"keywords": "x"}, "key", "secret")
    assert params["sign"] and len(params["sign"]) == 64
    items, report = aliexpress_api.collect()
    assert items == [] and "not set" in report["errors"][0]


def _ali_payload(rows):
    return {"aliexpress_affiliate_product_query_response": {"resp_result": {
        "resp_code": 200, "resp_msg": "Call succeeds",
        "result": {"products": {"product": rows}}}}}


def _ali_row(**over):
    row = {"product_id": 1, "product_title": "Logitech G435 Wireless Gaming Headset",
           "target_sale_price": "39.99", "target_original_price": "59.99",
           "target_sale_price_currency": "USD", "evaluate_rate": "97.5%",
           "lastest_volume": 320, "shop_id": 123, "shop_name": "Trusted Store",
           "promotion_link": "https://s.click.aliexpress.com/e/x",
           "product_main_image_url": "https://img/x.jpg"}
    row.update(over); return row


def test_aliexpress_filter():
    good = aliexpress_api.parse_products(_ali_payload([_ali_row()]), "gaming headset")[0]
    assert good["filter_passed"] and good["comparison_eligible"] is False
    # عينة التشغيل الحقيقي: حامل وحزام وكابل رخيصة كلها مرفوضة
    sample = [
        _ali_row(product_id=2, product_title="Adjustable hand strap cable for game controller",
                 target_sale_price="0.12", evaluate_rate="95.1%", lastest_volume=None),
        _ali_row(product_id=3, product_title="Universal gaming headset holder wall hook",
                 target_sale_price="0.71", evaluate_rate=None, lastest_volume=None),
        _ali_row(product_id=4, product_title="3.5mm audio splitter cable for gaming headset",
                 target_sale_price="0.35", evaluate_rate=None, lastest_volume=None),
        _ali_row(product_id=5, product_title="100pcs disposable headset ear pads cover",
                 target_sale_price="0.78", evaluate_rate=None, lastest_volume=None),
    ]
    rejected = aliexpress_api.parse_products(_ali_payload(sample), "gaming headset")
    assert all(not it["filter_passed"] for it in rejected)
    assert all("accessory_or_spare_part" in it["filter_reasons"] for it in rejected)
    assert all("below_category_price_floor" in it["filter_reasons"] for it in rejected)
    # ملحق غالٍ لا يمر، وسعر مستخدم جديد/خصم عميق لا يُعرض كسعر عام
    pricey_accessory = aliexpress_api.parse_products(
        _ali_payload([_ali_row(product_title="Premium gaming headset stand")]), "gaming headset")[0]
    assert "accessory_or_spare_part" in pricey_accessory["filter_reasons"]
    new_user = aliexpress_api.parse_products(
        _ali_payload([_ali_row(target_sale_price="9.99", target_original_price="99.99")]),
        "gaming headset")[0]
    assert "deep_discount_suspected_new_user_price" in new_user["filter_reasons"]
    weak_seller = aliexpress_api.parse_products(
        _ali_payload([_ali_row(evaluate_rate="90%", lastest_volume=3, shop_name=None)]),
        "gaming headset")[0]
    assert "rating_missing_or_below_95" in weak_seller["filter_reasons"]
    assert "sales_30d_missing_or_below_50" in weak_seller["filter_reasons"]
    assert "seller_unidentified" in weak_seller["filter_reasons"]


def test_noon_idle_without_env():
    items, report = noon_admitad.collect()
    assert items == [] and "not set" in report["errors"][0]


def test_matching_strict():
    a = {"store": "amazon", "category": "gaming headset", "price": 198,
         "title": "SteelSeries Arctis Nova 1 Multi-System Gaming Headset",
         "url": "https://www.amazon.sa/dp/X"}
    b = {"store": "la3eb", "category": "gaming headset", "price": 309,
         "title": "SteelSeries Arctis Nova 1 Gaming Headset | Wired | Black",
         "url": "https://la3eb.com/en-sa/x"}
    assert pair_score(a, b)
    pro = dict(b, title="SteelSeries Arctis Nova Pro Gaming Headset")
    assert pair_score(a, pro) is None  # Nova 1 != Nova Pro
    matches = build_matches([a, b])
    assert len(matches) == 1 and matches[0]["cheaper_store"] == "amazon"
    assert "tag=qannasalsier-21" in matches[0]["offers"][0]["url"]
    assert amazon_affiliate_url("https://www.amazon.sa/dp/X?tag=old-21").endswith("tag=qannasalsier-21")


def test_cazasouq_sar_display_price():
    row = {"name_en": "Astro A50", "slug": "astro-a50", "price": 119.0,
           "discount_price": None, "stock_quantity": 0,
           "reserved_quantity": 0, "stock_unlimited": False,
           "preorder_enabled": False, "sku": "X1",
           "brands": {"name_en": "Astro"},
           "product_images": [{"url": "https://img/x.webp",
                               "is_primary": True, "sort_order": 0}]}
    it = cazasouq.row_to_item(row, {"url": "https://www.cazasouq.com/product/astro-a50",
                                    "category": "gaming headset"}, 10.0, 1.0, 2)
    assert it["price"] == 1190.0 and it["currency"] == "SAR"
    assert it["availability"] == "out_of_stock"


def test_security_guards():
    # روابط غير مشفرة تُرفض قبل أي طلب شبكة
    for bad in ("http://example.com/feed", "file:///etc/passwd", "javascript:alert(1)"):
        try:
            fetch_bytes_https(bad)
            raise AssertionError(f"accepted {bad}")
        except ValueError:
            pass
    # ملف أسعار فيه تعريفات كيانات (هجوم تضخيم) يُرفض
    evil = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "xxxxxxxxxx">]>'
            '<yml_catalog><shop><offers></offers></shop></yml_catalog>')
    try:
        noon_admitad.parse_feed(evil)
        raise AssertionError("accepted ENTITY feed")
    except ValueError:
        pass


if __name__ == "__main__":
    test_jsonld(); test_noon_feed()
    test_aliexpress_signing_and_idle(); test_aliexpress_filter(); test_noon_idle_without_env(); test_matching_strict(); test_cazasouq_sar_display_price(); test_security_guards()
    print("all offline tests passed")
