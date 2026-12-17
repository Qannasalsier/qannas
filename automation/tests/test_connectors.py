#!/usr/bin/env python3
"""اختبارات غير شبكية: تحليل JSON-LD وFeed نون وتوقيع علي إكسبريس."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from connectors import aliexpress_api, noon_admitad
from connectors.base import parse_jsonld_product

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


def test_noon_idle_without_env():
    items, report = noon_admitad.collect()
    assert items == [] and "not set" in report["errors"][0]


if __name__ == "__main__":
    test_jsonld(); test_noon_feed()
    test_aliexpress_signing_and_idle(); test_noon_idle_without_env()
    print("all offline tests passed")
