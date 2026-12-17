#!/usr/bin/env python3
"""Targeted model search to raise confirmed Amazon.sa <-> La3eb matches.
No AI at runtime. Amazon: 5s delay, stop at first block. La3eb: 4s delay."""
import json, re, time, urllib.parse
from collections import Counter
from pathlib import Path
import collector as C

OUT = Path(__file__).parent
AMAZON_DELAY = 5.0
LA3EB_DELAY = 4.0
MAX_AMAZON_SEARCHES = 40
MAX_LA3EB_SEARCHES = 160

def evaluate(l, a):
    """Same strict rules as collector.match(); returns (ok, score, reason)."""
    lb, lt = C.brand_of(l["title"]), set(C.tokens(l["title"])) - C.STOP
    if C.brand_of(a["title"]) != lb:
        return False, 0, "brand_mismatch"
    at = set(C.tokens(a["title"])) - C.STOP
    for pat, name in ((r'(\d+)\s*hz', "hz_conflict"), (r'(\d+)\s*(?:inch|")', "size_conflict")):
        lv = set(re.findall(pat, l["title"].lower())); av = set(re.findall(pat, a["title"].lower()))
        if lv and av and not (lv & av):
            return False, 0, name
    lnums = set(re.findall(r'(\d{1,3})', " ".join(lt)))
    anums = set(re.findall(r'(\d{1,3})', " ".join(at)))
    if lnums and anums and not (lnums & anums):
        return False, 0, "model_number_conflict"
    for v in ("lite", "minus", "ultra"):
        if (v in lt) != (v in at):
            return False, 0, "variant_conflict"
    shared = lt & at
    model_shared = [w for w in shared if re.search(r'[a-z]', w) and any(c.isdigit() for c in w)
                    and not w.endswith(("hz", "ms", "dpi")) and len(w) >= 3]
    name_shared = [w for w in shared if len(w) >= 5 and w.isalpha()]
    if not model_shared and len(name_shared) < 2:
        return False, 0, "no_shared_model_or_name"
    if max(l["price"], a["price"]) / max(1, min(l["price"], a["price"])) > 2.2:
        return False, 0, "price_ratio_over_2.2"
    score = len(shared) / max(1, min(len(lt), len(at)))
    if score < 0.65:
        return False, score, "score_below_0.65"
    return True, score, "ok"

def query_of(title):
    """Brand + distinctive tokens (model codes first), max 5 words."""
    b = C.brand_of(title)
    toks = [w for w in C.tokens(title) if w not in C.STOP and w != b]
    # short consumer model codes only (g203, k552); drop manufacturer SKUs (rz04, r3m1, ss61606)
    model = [w for w in toks if re.fullmatch(r'[a-z]{1,3}\d{2,4}[a-z]?', w)
             and not w.endswith(("hz", "ms", "dpi"))]
    names = [w for w in toks if len(w) >= 4 and w.isalpha()]
    nums = [w for w in toks if w.isdigit() and len(w) <= 2]
    parts = [b] + names[:3] + model[:1] + nums[:1]
    return " ".join(dict.fromkeys(parts))

def distinctive(title):
    toks = [w for w in C.tokens(title) if w not in C.STOP]
    return any(any(c.isdigit() for c in w) and re.search(r'[a-z]', w) and len(w) >= 3
               and not w.endswith(("hz", "ms", "dpi")) for w in toks) or \
           len([w for w in toks if len(w) >= 5 and w.isalpha()]) >= 2

def main():
    data = json.loads((OUT / "products.json").read_text(encoding="utf-8"))
    products, matches, report = data["products"], data["matches"], data["report"]
    matched_titles = {m["product"] for m in matches}
    matched_amazon = {m["amazon_title"] for m in matches}
    la3eb = [p for p in products if p["store"] == "la3eb" and p["title"] not in matched_titles]
    amazon = [p for p in products if p["store"] == "amazon" and p["title"] not in matched_amazon]
    # prioritize la3eb items with explicit model, then distinctive names
    la3eb.sort(key=lambda p: (0 if p.get("model") else 1, 0 if distinctive(p["title"]) else 1))
    amazon.sort(key=lambda p: 0 if distinctive(p["title"]) else 1)

    stats = Counter(); reasons = Counter(); new_matches = []
    seen_queries = set()

    # --- Direction 1: La3eb -> search Amazon ---
    blocked = False
    for item in la3eb:
        if stats["amazon_searches"] >= MAX_AMAZON_SEARCHES or blocked:
            break
        if not distinctive(item["title"]):
            stats["la3eb_skipped_not_distinctive"] += 1; continue
        q = query_of(item["title"])
        if q in seen_queries:
            stats["duplicate_queries_skipped"] += 1; continue
        seen_queries.add(q)
        url = f"https://www.amazon.sa/s?k={urllib.parse.quote_plus(q)}"
        try:
            status, h = C.fetch(url)
        except Exception as e:
            stats["amazon_errors"] += 1; print(f"amazon ERR {q}: {e}", flush=True); blocked = True; break
        if status != 200 or "Enter the characters you see below" in h:
            stats["amazon_blocked_at_search"] = stats["amazon_searches"] + 1
            print(f"amazon BLOCKED status={status} after {stats['amazon_searches']} searches", flush=True)
            blocked = True; break
        cands = C.parse_amazon(h, item["category"])
        stats["amazon_searches"] += 1
        if not cands:
            stats["amazon_empty_pages"] += 1
            print(f"amazon EMPTY (likely block) after {stats['amazon_searches']} searches q={q}", flush=True)
            blocked = True; break
        best = None
        for a in cands:
            if a["rating"] is None or a["rating"] < 3.8:
                reasons["amazon_rating_below_3.8_or_none"] += 1; continue
            ok, score, reason = evaluate(item, a)
            if ok:
                if not best or score > best[1]:
                    best = (a, score)
            else:
                reasons[reason] += 1
        if best:
            a, score = best
            new_matches.append(dict(product=item["title"], category=item["category"],
                la3eb_price=item["price"], amazon_price=a["price"], amazon_title=a["title"],
                amazon_rating=a["rating"], score=round(score, 2),
                cheaper="la3eb" if item["price"] < a["price"] else "amazon",
                source="targeted_la3eb_to_amazon", query=q))
            matched_titles.add(item["title"]); matched_amazon.add(a["title"])
            if a["asin"] and not any(p.get("asin") == a["asin"] for p in products):
                products.append(a); stats["amazon_products_added"] += 1
            print(f"MATCH A {score:.2f} la3eb={item['price']} amazon={a['price']} {item['title'][:80]}", flush=True)
        else:
            stats["amazon_searches_no_match"] += 1
        time.sleep(AMAZON_DELAY)
    stats["amazon_blocked"] = int(blocked)

    # --- Direction 2: Amazon -> search La3eb ---
    seen_queries.clear()
    for item in amazon:
        if stats["la3eb_searches"] >= MAX_LA3EB_SEARCHES:
            break
        if item["title"] in matched_amazon:
            continue
        if not distinctive(item["title"]):
            stats["amazon_skipped_not_distinctive"] += 1; continue
        q = query_of(item["title"])
        if q in seen_queries:
            stats["duplicate_queries_skipped"] += 1; continue
        seen_queries.add(q)
        url = f"https://la3eb.com/en-sa/search?q={urllib.parse.quote_plus(q)}"
        try:
            status, h = C.fetch(url)
        except Exception as e:
            stats["la3eb_errors"] += 1; print(f"la3eb ERR {q}: {e}", flush=True); continue
        if status != 200:
            stats["la3eb_blocked"] += 1; print(f"la3eb BLOCKED status={status}", flush=True); break
        cands = C.parse_la3eb(h, item["category"])
        stats["la3eb_searches"] += 1
        best = None
        for l in cands:
            if l["title"] in matched_titles:
                continue
            ok, score, reason = evaluate(l, item)
            if ok:
                if not best or score > best[1]:
                    best = (l, score)
            else:
                reasons[reason] += 1
        if best:
            l, score = best
            new_matches.append(dict(product=l["title"], category=l["category"],
                la3eb_price=l["price"], amazon_price=item["price"], amazon_title=item["title"],
                amazon_rating=item["rating"], score=round(score, 2),
                cheaper="la3eb" if l["price"] < item["price"] else "amazon",
                source="targeted_amazon_to_la3eb", query=q))
            matched_titles.add(l["title"]); matched_amazon.add(item["title"])
            if not any(p["store"] == "la3eb" and p["title"] == l["title"] for p in products):
                products.append(l); stats["la3eb_products_added"] += 1
            print(f"MATCH L {score:.2f} la3eb={l['price']} amazon={item['price']} {l['title'][:80]}", flush=True)
        else:
            stats["la3eb_searches_no_match"] += 1
        time.sleep(LA3EB_DELAY)

    matches.extend(new_matches)
    run = dict(stats=stats, rejection_reasons=dict(reasons.most_common()),
               new_matches=len(new_matches))
    report.setdefault("targeted_runs", []).append(run)
    report["targeted"] = dict(stats)
    report["targeted_rejection_reasons"] = dict(reasons.most_common())
    report["matches"] = len(matches)
    report["match_examples"] = sorted(matches, key=lambda m: -m["score"])[:20]
    ka = [p for p in products if p["store"] == "amazon"]
    kl = [p for p in products if p["store"] == "la3eb"]
    report["after_filters"] = dict(amazon=len(ka), la3eb=len(kl), total=len(products))
    (OUT / "products.json").write_text(json.dumps(
        dict(products=products, matches=matches, report=report), ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(dict(stats=stats, reasons=reasons.most_common(),
        new_matches=len(new_matches), total_matches=len(matches)), ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
