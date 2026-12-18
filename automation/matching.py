#!/usr/bin/env python3
"""مطابقة صارمة متعددة المتاجر لقنّاص.

القواعد: نفس الفئة والعلامة + رمز موديل مشترك أو كلمتا اسم مميزتان،
درجة تشابه >= 0.65، ورفض تعارض رقم الموديل وHz والحجم واللون الصريح
وكلمات الإصدار (lite/ultra/mini/pro/max/plus/elite/edge) ونسبة سعر > 2.2.
اللون غير المذكور في أحد الطرفين ليس تعارضًا، بل حالة غير مؤكدة.
سعر كازا سوق يصل بالريال كما يعرضه المتجر؛ تحويل BHD هنا مسار سقوط
احتياطي فقط عند تعذر API كازا سوق، مع إفصاح تحويل في الواجهة.
"""
import re
from collections import defaultdict

BHD_TO_SAR = 9.97
AMAZON_TAG = "qannasalsier-21"

STOP = set(
    "gaming headset headphones keyboard mouse monitor chair controller wireless wired "
    "for pc ps4 ps5 xbox series with and the of in rgb black white edition "
    "saudi arabia price buy online store official new".split()
)
BRANDS = [
    "razer", "logitech", "hyperx", "steelseries", "corsair", "asus", "msi",
    "samsung", "lg", "dell", "hp", "sony", "microsoft", "nintendo", "redragon",
    "jbl", "astro", "benq", "aoc", "viewsonic", "secretlab", "dxracer", "anda",
    "andaseat", "cougar", "keychron", "glorious", "xtrfy", "zowie", "turtle",
    "plantronics", "lenovo", "gameon", "datazone", "gigabyte", "acer", "aula",
    "epomaker", "akko", "pulsar", "finalmouse", "fantech", "havit", "sandberg",
    "devo", "moza", "thrustmaster", "gamesir", "8bitdo", "powera", "nacon",
    "elgato", "rode", "shure", "sennheiser", "beyerdynamic", "akg", "jabra",
    "poly", "gravastar", "sades", "spear", "patriot", "inzone", "alienware",
    "omen", "legion", "predator", "audeze", "navodesk", "epicarma", "cybeart",
    "gamertek", "playseat", "lexip", "xtrike", "threesixnine", "cooler",
    "dunevoyager", "ugreen", "soundcore", "anker", "twisted", "sharx",
    "xiaomi", "promate", "yamaha",
]
VERSION_WORDS = ("lite", "ultra", "mini", "minus", "pro", "elite", "edge", "omni", "plus")
COLORS_EN = {
    "black", "white", "blue", "red", "green", "yellow", "purple", "pink",
    "orange", "grey", "gray", "silver", "gold", "brown", "turquoise",
    "amethyst", "beige", "cream", "lavender", "aqua", "mint", "coral",
    "indigo", "pearl", "lilac", "magenta", "violet", "teal", "navy", "olive",
    "burgundy", "bronze", "copper", "cobalt", "camouflage", "transparent",
}
COLORS_AR = {
    "أبيض": "white", "ابيض": "white", "أسود": "black", "اسود": "black",
    "أزرق": "blue", "ازرق": "blue", "أحمر": "red", "احمر": "red",
    "أخضر": "green", "اخضر": "green", "أصفر": "yellow", "اصفر": "yellow",
    "بنفسجي": "purple", "وردي": "pink", "برتقالي": "orange",
    "رمادي": "grey", "فضي": "silver", "ذهبي": "gold", "بني": "brown",
    "فيروزي": "turquoise",
}


def colors_of(title):
    """ألوان صريحة في العنوان/الرابط، مع تجاهل True Black (مواصفة شاشة)."""
    text = re.sub(r"true\s+black", " ", (title or "").lower())
    # «Blue Switches» نوع سويتش لوحة مفاتيح، ليس لون المنتج
    text = re.sub(r"\b\w+\s+switch(?:es)?\b", " switch ", text)
    # «Blue VO!CE» تقنية مايك لوجيتك، ليست لون السماعة
    text = re.sub(r"blue\s+vo\W*ce", " voice ", text)
    found = set(tokens(text)) & COLORS_EN
    # اختصارات لون صريحة في عناوين HyperX وغيرها: «Cloud Earbuds III BK»
    if "bk" in tokens(text):
        found.add("black")
    if "wh" in tokens(text):
        found.add("white")
    for ar, en in COLORS_AR.items():
        if ar in text:
            found.add(en)
    if "grey" in found or "gray" in found:
        found.discard("gray")
        found.add("grey")
    return found


def tokens(title):
    t = re.sub(r"[^a-z0-9 ]", " ", (title or "").lower())
    return [w for w in t.split() if len(w) > 1 or w.isalnum()]


URL_BOILERPLATE = {"https", "http", "www", "com", "sa", "ar", "en", "p", "c",
                   "shop", "product", "products", "dp", "ref", "extra", "la3eb",
                   "thekanaa", "kanaa", "feeh", "infiniarc", "amazon",
                   "microless", "cazasouq", "electronic", "games", "accessories",
                   "computer", "computers", "pc", "html"}


def effective_title(product):
    """العنوان + كلمات رابط المنتج (عناوين إكسترا عربية والرابط إنجليزي).

    تُحذف كلمات بنية الرابط (https/www/extra/com/أكواد MP) حتى لا تُقرأ
    علامةً («steelseries ≠ https») ولا تخفض تشابه العنوان العربي.
    """
    slug = re.sub(r"[^a-z0-9 ]", " ", (product.get("url") or "").lower())
    words = [w for w in slug.split()
             if w not in URL_BOILERPLATE and not re.fullmatch(r"mp\d+", w)
             and not re.fullmatch(r"\d{6,}", w)]
    return f"{product.get('title') or ''} {' '.join(words)}"


def brand_of(product):
    b = (product.get("brand") or "").strip().lower()
    if b:
        bt = tokens(b)
        for brand in BRANDS:
            if brand in bt:
                return brand
    toks = tokens(effective_title(product))
    # Logitech Astro A10/A20...: العلامة Astro لا Logitech الأم
    if "astro" in toks and any(t in toks for t in ("a10","a20","a30","a40","a50","a50x")):
        return "astro"
    # «Game On» عند كانا هي GameOn نفسها، لا علامة اسمها game
    if any(toks[i:i + 2] == ["game", "on"] for i in range(len(toks) - 1)):
        return "gameon"
    for brand in BRANDS:
        if brand in toks:
            return brand
    # علامة مقسومة في الرابط («steel-series» = SteelSeries، «hyper-x»)
    pairs = {toks[i] + toks[i + 1] for i in range(len(toks) - 1)}
    for brand in BRANDS:
        if brand in pairs:
            return brand
    # عناوين فيه تبدأ بالفئة («Gaming Keyboard DuneVoyager…») فلا تأخذها علامة
    rest = [t for t in toks if t not in STOP]
    return rest[0] if rest else ""


def price_sar(product):
    price = product.get("price")
    if price is None:
        return None
    cur = (product.get("currency") or "SAR").upper()
    if cur == "SAR":
        return float(price)
    if cur == "BHD":
        return round(float(price) * BHD_TO_SAR, 2)
    return None


def amazon_affiliate_url(url):
    if not url or "amazon." not in url:
        return url
    if "tag=" in url:
        return re.sub(r"tag=[^&]+", f"tag={AMAZON_TAG}", url)
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}tag={AMAZON_TAG}"


def _conflict(a_title, b_title, a_toks, b_toks):
    for pat in (r"(\d+(?:\.\d+)?)\s*hz",
                r"(\d+(?:\.\d+)?)\s*(?:inch|\"|″|بوصة)"):
        av = set(re.findall(pat, a_title.lower()))
        bv = set(re.findall(pat, b_title.lower()))
        if av and bv and not (av & bv):
            return True
    a_nums = set(re.findall(r"\d{1,3}", " ".join(a_toks)))
    b_nums = set(re.findall(r"\d{1,3}", " ".join(b_toks)))
    if a_nums and b_nums and not (a_nums & b_nums):
        return True
    # سلكي مقابل لاسلكي = منتج مختلف إن ذُكرا صراحة في الطرفين
    a_wire = "wireless" if "wireless" in a_toks else "wired" if "wired" in a_toks else None
    b_wire = "wireless" if "wireless" in b_toks else "wired" if "wired" in b_toks else None
    if a_wire and b_wire and a_wire != b_wire:
        return True
    # لون صريح مختلف في الطرفين = نسخة مختلفة، لا تُعرض كـ«نفس المنتج»
    a_colors, b_colors = colors_of(a_title), colors_of(b_title)
    if a_colors and b_colors and not (a_colors & b_colors):
        return True
    for v in VERSION_WORDS:
        if (v in a_toks) != (v in b_toks):
            return True
    return False


def pair_score(a, b):
    """يرجع درجة المطابقة أو None عند الرفض."""
    if a.get("store") == b.get("store"):
        return None
    if "out_of_stock" in (a.get("availability"), b.get("availability")):
        return None
    if a.get("category") != b.get("category"):
        return None
    if brand_of(a) != brand_of(b) or not brand_of(a):
        return None
    pa, pb = price_sar(a), price_sar(b)
    if not pa or not pb or pa <= 0 or pb <= 0:
        return None
    if max(pa, pb) / min(pa, pb) > 2.2:
        return None
    def norm(raw):
        # «Astro Bot Ltd Ed | PlayStation 5» = «astro-bot-limited-edition-ps5»
        # (ps5 في STOP فتُستعاد من الخام قبل الحذف)
        toks = {{"ltd": "limited"}.get(t, t) for t in raw - STOP} - {"ed"}
        toks |= {f"ps{n}" for n in ("4", "5")
                 if f"ps{n}" in raw or ("playstation" in raw and n in raw)}
        return toks
    at = norm(set(tokens(a.get("title", ""))))
    bt = norm(set(tokens(b.get("title", ""))))
    # عنوان عربي (إكسترا): كلمات الرابط الإنجليزية تكمل العنوان (الموديل/اللون فيها)
    if re.search(r"[\u0600-\u06FF]", a.get("title", "")):
        at = norm(set(tokens(effective_title(a))))
    if re.search(r"[\u0600-\u06FF]", b.get("title", "")):
        bt = norm(set(tokens(effective_title(b))))
    if _conflict(effective_title(a), effective_title(b), at, bt):
        return None
    shared = at & bt
    model_shared = [
        w for w in shared
        if re.search(r"[a-z]", w) and any(c.isdigit() for c in w)
        and not w.endswith(("hz", "ms", "dpi")) and len(w) >= 3
    ]
    # SKU/MPN متطابق يقوّي المطابقة
    sku_a = re.sub(r"[^a-z0-9]", "", str(a.get("sku") or a.get("model") or "").lower())
    sku_b = re.sub(r"[^a-z0-9]", "", str(b.get("sku") or b.get("model") or "").lower())
    if sku_a and sku_b and sku_a == sku_b and len(sku_a) >= 5:
        model_shared.append(sku_a)
    # اسم البراند وحده ليس دليلًا مميزًا (SteelSeries+Arctis ربطت
    # GameBuds بـ Nova 5 سابقًا عند غياب رمز موديل مشترك)
    name_shared = [w for w in shared if len(w) >= 4 and w.isalpha()
                   and w != brand_of(a)]
    numeric_shared = [w for w in shared if w.isdigit()]
    distinctive = shared - {brand_of(a)}
    if not model_shared and len(name_shared) < 2 and not (
            name_shared and numeric_shared) and len(distinctive) < 3:
        return None
    score = len(shared) / max(1, min(len(at), len(bt)))
    return score if score >= 0.65 else None


def build_matches(products):
    """يجمّع المنتجات المطابقة عبر المتاجر (union-find على حواف صارمة)."""
    n = len(products)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    by_brand_cat = defaultdict(list)
    for i, p in enumerate(products):
        if price_sar(p):
            by_brand_cat[(brand_of(p), p.get("category"))].append(i)

    edge_scores = {}
    for idxs in by_brand_cat.values():
        for ii in range(len(idxs)):
            for jj in range(ii + 1, len(idxs)):
                i, j = idxs[ii], idxs[jj]
                s = pair_score(products[i], products[j])
                if s:
                    union(i, j)
                    edge_scores[(i, j)] = s

    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)

    matches = []
    for idxs in groups.values():
        stores = {products[i].get("store") for i in idxs}
        if len(stores) < 2:
            continue
        # أرخص عرض لكل متجر داخل المجموعة
        best_by_store = {}
        for i in idxs:
            p = products[i]
            cur = best_by_store.get(p["store"])
            if cur is None or price_sar(p) < price_sar(products[cur]):
                best_by_store[p["store"]] = i
        offers_idx = sorted(best_by_store.values(), key=lambda i: price_sar(products[i]))
        # تنقية التسلسل: احذف العرض الأكثر تعارضًا صريحًا (لون/حجم/Hz/
        # رقم موديل) مع بقية العروض حتى لا يبقى تعارض داخل المواجهة
        while len(offers_idx) >= 2:
            conflicts = {i: 0 for i in offers_idx}
            for a_pos, i in enumerate(offers_idx):
                for j in offers_idx[a_pos + 1:]:
                    a, b = products[i], products[j]
                    if _conflict(effective_title(a), effective_title(b),
                                 set(tokens(effective_title(a))),
                                 set(tokens(effective_title(b)))):
                        conflicts[i] += 1
                        conflicts[j] += 1
            worst = max(conflicts.values())
            if not worst:
                break
            if len(offers_idx) == 2:
                offers_idx = []
                break
            drop = max((i for i in offers_idx if conflicts[i] == worst),
                       key=lambda i: price_sar(products[i]))
            offers_idx.remove(drop)
        if len({products[i]["store"] for i in offers_idx}) < 2:
            continue
        prices = [price_sar(products[i]) for i in offers_idx]
        if max(prices) / min(prices) > 2.2:
            continue
        offers = []
        for i in offers_idx:
            p = products[i]
            offers.append({
                "store": p["store"],
                "title": p.get("title"),
                "price": p.get("price"),
                "currency": (p.get("currency") or "SAR").upper(),
                "price_sar": price_sar(p),
                "url": amazon_affiliate_url(p.get("url")) if p["store"] == "amazon" else p.get("url"),
                "image": p.get("image"),
                "rating": p.get("rating"),
                "reviews": p.get("reviews"),
                "availability": p.get("availability"),
                "price_note": p.get("price_note"),
                "tax_included": p.get("tax_included"),
            })
        cheapest, priciest = offers[0], offers[-1]
        scores = [s for (i, j), s in edge_scores.items()
                  if i in idxs and j in idxs]
        # اسم العرض: أقصر عنوان بين العروض
        name = min((o["title"] or "" for o in offers), key=len)
        matches.append({
            "name": name,
            "category": products[offers_idx[0]].get("category"),
            "offers": offers,
            "stores": [o["store"] for o in offers],
            "cheaper_store": cheapest["store"],
            "saving_sar": round(priciest["price_sar"] - cheapest["price_sar"], 2),
            "saving_pct": round((priciest["price_sar"] - cheapest["price_sar"])
                                 / priciest["price_sar"] * 100) if priciest["price_sar"] else 0,
            "score": round(max(scores), 2) if scores else None,
        })
    matches.sort(key=lambda m: -m["saving_sar"])
    return matches
