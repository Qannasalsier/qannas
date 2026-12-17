#!/usr/bin/env python3
"""Automated gaming-product collector: Amazon.sa + La3eb. No AI at runtime.
Rate-limited (2.5s between requests), browser UA, stops a store on block."""
import re, html, json, time, statistics, urllib.request, urllib.parse, urllib.error, subprocess, sys
from collections import defaultdict, Counter
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
DELAY = 4.0
CATEGORIES = ["gaming headset", "gaming keyboard", "gaming mouse",
              "gaming monitor", "gaming chair", "controller"]
AMAZON_PAGES = 2
OUT = Path(__file__).parent

def fetch(url):
    """curl-based fetch (urllib gets truncated by La3eb); retries 503/429 with backoff."""
    last = None
    for attempt in range(3):
        p = subprocess.run(["curl","-sL","--compressed","-A",UA,"-H","Accept-Language: en-US,en;q=0.9",
                            "--max-time","40","-w","\n__STATUS__%{http_code}",url],
                           capture_output=True, text=True)
        body, _, status = p.stdout.rpartition("\n__STATUS__")
        code = int(status) if status.strip().isdigit() else 0
        if code in (503, 429) and attempt < 2:
            time.sleep(15 * (attempt + 1)); last = code; continue
        if code == 0:
            raise RuntimeError(f"curl failed rc={p.returncode} {p.stderr[:120]}")
        return code, body
    raise RuntimeError(f"HTTP {last} after retries")

# ---------- Amazon ----------
def parse_amazon(h, category):
    items = []
    for body in re.split(r'data-component-type="s-search-result"', h)[1:]:
        alt = re.search(r'class="s-image"[^>]*alt="([^"]{10,300})"', body)
        price = re.search(r'a-price-whole">([\d,]+)', body)
        if not alt or not price:
            continue
        asin_m = re.search(r'/dp/([A-Z0-9]{10})', body) or re.search(r'data-asin="([A-Z0-9]{10})"', body)
        frac = re.search(r'a-price-fraction">(\d+)', body)
        rating = re.search(r'([\d.]+) out of 5 stars', body)
        reviews = re.search(r'aria-label="([\d,]+) ratings?"', body) or \
                  re.search(r'class="a-size-base s-underline-text"[^>]*>([\d,]+)<', body)
        img = re.search(r'class="s-image" src="([^"]+)"', body)
        asin = asin_m.group(1) if asin_m else None
        items.append(dict(store="amazon", category=category,
            title=html.unescape(alt.group(1)).strip(),
            price=float(price.group(1).replace(",", "") + "." + (frac.group(1) if frac else "0")),
            rating=float(rating.group(1)) if rating else None,
            reviews=int(reviews.group(1).replace(",", "")) if reviews else None,
            asin=asin,
            url=f"https://www.amazon.sa/dp/{asin}" if asin else None,
            image=img.group(1) if img else None))
    return items

def collect_amazon(report):
    all_items, seen = [], set()
    for cat in CATEGORIES:
        for page in range(1, AMAZON_PAGES + 1):
            url = f"https://www.amazon.sa/s?k={urllib.parse.quote_plus(cat)}&page={page}"
            try:
                status, h = fetch(url)
            except Exception as e:
                report["errors"].append(f"amazon {cat} p{page}: {e}"); break
            if status != 200 or "Enter the characters you see below" in h:
                report["errors"].append(f"amazon blocked status={status} {cat} p{page}"); return all_items
            items = parse_amazon(h, cat)
            report["requests"] += 1
            new = 0
            for it in items:
                key = it["asin"] or it["title"]
                if key not in seen:
                    seen.add(key); all_items.append(it); new += 1
            print(f"amazon {cat} p{page}: {len(items)} parsed, {new} new", flush=True)
            if not items:
                report["errors"].append(f"amazon empty/blocked page {cat} p{page} - stopping amazon")
                return all_items
            time.sleep(DELAY)
    return all_items

# ---------- La3eb ----------
def parse_la3eb(h, category):
    h = h.replace('\\"', '"')
    names = []
    for m in re.finditer(r'"name":"([^"]{15,220})"', h):
        t = html.unescape(m.group(1))
        if re.search(r'[\u0600-\u06FF]', t):  # city names contain Arabic
            continue
        if t.startswith(("La3eb", "Search")) or "|" not in t and not re.search(
                r'Gaming|Headset|Keyboard|Mouse|Monitor|Chair|Controller', t, re.I):
            continue
        names.append((m.start(), t))
    urls = [(m.start(), m.group(1)) for m in re.finditer(r'"url_key":"([^"]+)"', h)]
    out = []
    for m in re.finditer(r'"price_range":\{"minimum_price":\{"regular_price":\{"value":([\d.]+).*?"final_price":\{"value":([\d.]+)', h):
        prev = [n for n in names if n[0] < m.start()]
        if not prev:
            continue
        title = prev[-1][1]
        prev_url = [u for u in urls if u[0] < m.start()]
        model = title.rsplit("|", 1)[-1].strip() if "|" in title else None
        out.append(dict(store="la3eb", category=category, title=title,
            price=float(m.group(2)), rating=None, reviews=None,
            model=model if model and re.search(r'\d', model) else None,
            url=f"https://la3eb.com/en-sa/{prev_url[-1][1]}" if prev_url else None,
            image=None))
    seen = {}
    for it in out:
        seen.setdefault(it["title"], it)
    return list(seen.values())

def collect_la3eb(report):
    all_items, seen = [], set()
    for cat in CATEGORIES:
        for page in (1, 2, 3, 4):
            url = f"https://la3eb.com/en-sa/search?q={urllib.parse.quote_plus(cat)}" + (f"&page={page}" if page > 1 else "")
            try:
                status, h = fetch(url)
            except Exception as e:
                report["errors"].append(f"la3eb {cat} p{page}: {e}"); break
            if status != 200:
                report["errors"].append(f"la3eb blocked status={status} {cat} p{page}"); return all_items
            items = parse_la3eb(h, cat)
            report["requests"] += 1
            new = 0
            for it in items:
                if it["title"] not in seen:
                    seen.add(it["title"]); all_items.append(it); new += 1
            print(f"la3eb {cat} p{page}: {len(items)} parsed, {new} new", flush=True)
            if new == 0:
                break
            time.sleep(DELAY)
    return all_items

# ---------- Trust filters + matching ----------
STOP = set("gaming headset keyboard mouse monitor chair controller wireless wired for pc ps4 ps5 xbox "
           "series with and the of in rgb black white pro".split())
BRANDS = ["razer","logitech","hyperx","steelseries","corsair","asus","msi","samsung","lg","dell","hp",
          "sony","microsoft","nintendo","redragon","jbl","astro","benq","aoc","viewsonic","secretlab",
          "dxracer","anda","cougar","keychron","glorious","xtrfy","zowie","turtle","plantronics","lenovo"]

def tokens(title):
    t = re.sub(r'[^a-z0-9 ]', ' ', title.lower())
    return [w for w in t.split() if len(w) > 1 or w.isalnum()]

def brand_of(title):
    toks = tokens(title)
    for b in BRANDS:
        if b in toks:
            return b
    return toks[0] if toks else ""

def model_key(title):
    b = brand_of(title)
    mt = [w for w in tokens(title) if w not in STOP and w != b and (any(c.isdigit() for c in w) or len(w) >= 4)]
    return b + " " + " ".join(mt[:3])

def apply_filters(items, report):
    kept, excluded = [], Counter()
    # rating filter (amazon)
    stage = []
    for it in items:
        if it["store"] == "amazon":
            if it["rating"] is None:
                excluded["amazon_no_rating"] += 1; continue
            if it["rating"] < 3.8:
                excluded["amazon_rating_below_3.8"] += 1; continue
        stage.append(it)
    # outlier price vs median of same model group (per store)
    groups = defaultdict(list)
    for it in stage:
        groups[(it["store"], model_key(it["title"]))].append(it["price"])
    medians = {k: statistics.median(v) for k, v in groups.items() if len(v) >= 3}
    for it in stage:
        med = medians.get((it["store"], model_key(it["title"])))
        if med and it["price"] < 0.4 * med:
            excluded["price_outlier_below_40pct_median"] += 1; continue
        kept.append(it)
    report["excluded"] = dict(excluded)
    return kept

def match(amazon, la3eb):
    matches = []
    for l in la3eb:
        lb, lt = brand_of(l["title"]), set(tokens(l["title"])) - STOP
        best, best_score = None, 0
        for a in amazon:
            if brand_of(a["title"]) != lb:
                continue
            at = set(tokens(a["title"])) - STOP
            conflict = False
            for pat in (r'(\d+)\s*hz', r'(\d+)\s*(?:inch|")'):
                lv = set(re.findall(pat, l["title"].lower())); av = set(re.findall(pat, a["title"].lower()))
                if lv and av and not (lv & av):
                    conflict = True
            if conflict:
                continue
            lnums = set(re.findall(r'(\d{1,3})', " ".join(lt)))
            anums = set(re.findall(r'(\d{1,3})', " ".join(at)))
            if lnums and anums and not (lnums & anums):
                continue  # model numbers differ (Nova 3 vs Nova 7)
            for v in ("lite", "minus", "ultra"):
                if (v in lt) != (v in at):
                    conflict = True
            if conflict:
                continue
            shared = lt & at
            model_shared = [w for w in shared if re.search(r'[a-z]', w) and any(c.isdigit() for c in w)
                            and not w.endswith(("hz", "ms", "dpi")) and len(w) >= 3]
            name_shared = [w for w in shared if len(w) >= 5 and w.isalpha()]
            if not model_shared and len(name_shared) < 2:
                continue  # need a shared model code (g203) or >=2 distinctive name words
            if max(l["price"], a["price"]) / max(1, min(l["price"], a["price"])) > 2.2:
                continue  # price ratio too large: likely different product
            score = len(shared) / max(1, min(len(lt), len(at)))
            if score > best_score:
                best, best_score = a, score
        if best and best_score >= 0.65:
            matches.append(dict(product=l["title"], category=l["category"],
                la3eb_price=l["price"], amazon_price=best["price"],
                amazon_title=best["title"], amazon_rating=best["rating"],
                score=round(best_score, 2),
                cheaper="la3eb" if l["price"] < best["price"] else "amazon"))
    return matches

def main():
    report = dict(requests=0, errors=[])
    amazon = collect_amazon(report)
    la3eb = collect_la3eb(report)
    report["raw"] = dict(amazon=len(amazon), la3eb=len(la3eb), total=len(amazon) + len(la3eb))
    report["raw_by_category"] = dict(Counter((i["store"], i["category"]) for i in amazon + la3eb))
    report["raw_by_category"] = {f"{k[0]}|{k[1]}": v for k, v in report["raw_by_category"].items()}
    kept = apply_filters(amazon + la3eb, report)
    ka = [i for i in kept if i["store"] == "amazon"]
    kl = [i for i in kept if i["store"] == "la3eb"]
    report["after_filters"] = dict(amazon=len(ka), la3eb=len(kl), total=len(kept))
    matches = match(ka, kl)
    report["matches"] = len(matches)
    report["match_examples"] = sorted(matches, key=lambda m: -m["score"])[:15]
    if report["raw"]["total"] == 0:
        print("EMPTY RUN - keeping previous products.json"); return
    (OUT / "products.json").write_text(json.dumps(
        dict(products=kept, matches=matches, report=report), ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("requests","raw","after_filters","excluded","matches","errors")}, ensure_ascii=False, indent=1))
    for m in report["match_examples"][:10]:
        print(f"MATCH {m['score']} la3eb={m['la3eb_price']} amazon={m['amazon_price']} {m['product'][:90]}")

if __name__ == "__main__":
    main()
