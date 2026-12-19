#!/usr/bin/env python3
"""قياس قبل/بعد فعلي: خادم محلي يحاكي 8 متاجر بكمية كبيرة،
ثم سحب حقيقي جاف صغير من متاجر مختارة (اختياري --real).
المحاكاة بفاصل مصغر متناسب؛ النسبة هي ما ينتقل للواقع لأن
التوازي بين المتاجر لا يغير فاصل المتجر الواحد."""
from __future__ import annotations
import argparse, json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from engine import Checkpoint, HttpFetcher, Job, PullEngine, profile_table
from filter_gate import FilterGate
from model_index import ModelIndex

def make_server(store, latency=0.04):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            time.sleep(latency)
            n = self.path.rsplit("/", 1)[-1]
            etag = f'"{store}-{n}-v1"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304); self.send_header("ETag", etag); self.end_headers(); return
            body = ('<html><script type="application/ld+json">'
                    + json.dumps({"@type": "Product", "name": f"Razer Viper V3 Pro {store} {n}",
                                  "sku": f"{store}-{n}", "image": "https://img.example/x.png",
                                  "offers": {"price": 499, "priceCurrency": "SAR",
                                             "availability": "https://schema.org/InStock"}})
                    + "</script></html>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("ETag", etag)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

def synthetic(stores=8, per_store=75, delay=0.02, latency=0.04):
    servers, jobs = [], []
    for s in range(stores):
        srv = make_server(f"store{s}", latency); servers.append(srv)
        port = srv.server_address[1]
        for i in range(per_store):
            jobs.append(Job(f"store{s}", f"http://127.0.0.1:{port}/p/{i}",
                            "mice", meta={"in_comparison": i < 10,
                                          "stale_hours": i}))
    fetcher = HttpFetcher(allow_http=True)
    seq = PullEngine(fetcher, min_delay=delay).run(jobs, parallel=False)
    cache = {}
    par_engine = PullEngine(fetcher, min_delay=delay, cache=cache)
    par = par_engine.run(jobs, parallel=True)
    again = PullEngine(fetcher, min_delay=delay, cache=cache,
                       checkpoint=Checkpoint()).run(jobs, parallel=True)  # ETag 304
    for srv in servers: srv.shutdown()
    t0 = time.monotonic()
    items_https = [dict(i, url=i["url"].replace("http://127.0.0.1", "https://store.example"))
                   for i in par["items"]]
    gate = FilterGate(items_https).judge_many(items_https)
    index = ModelIndex(par["items"])
    hits = index.lookup({"title": "Razer Viper V3 Pro", "sku": "store0-1"})
    pipeline_s = round(time.monotonic() - t0, 3)
    return {"jobs": len(jobs), "stores": stores, "per_store": per_store,
            "sequential_s": seq["wall_s"], "parallel_s": par["wall_s"],
            "speedup": round(seq["wall_s"] / par["wall_s"], 2),
            "parallel_items": len(par["items"]),
            "items_per_min_parallel": par["items_per_min"],
            "etag_second_run_s": again["wall_s"],
            "etag_unchanged": sum(p.unchanged for p in again["profiles"]),
            "filter_counts": gate["counts"], "index_size": len(index),
            "index_lookup_hits": len(hits), "filter_index_s": pipeline_s,
            "profiles": profile_table(par)}

def real_dry_run(per_store=3):
    """سحب حقيقي جاف: روابط مختارة قليلة لكل متجر، متوازٍ بينها،
    فاصل 3 ثوانٍ داخلها، بلا كتابة. زمن التسلسلي تقدير من مجموع
    أزمنة المتاجر نفسها حتى لا نضرب المتاجر مرتين للمقارنة."""
    base = Path(__file__).resolve().parents[2]
    selected = json.loads((base / "automation/selected_products.json").read_text())
    jobs = []
    for store in ("extra", "cazasouq", "infiniarc", "feeh", "kanaa", "microless"):
        for e in selected.get(store, [])[:per_store]:
            jobs.append(Job(store, e["url"], e.get("category")))
    result = PullEngine(min_delay=3.0).run(jobs, parallel=True)
    gate = FilterGate(result["items"]).judge_many(result["items"])
    return {"jobs": len(jobs), "wall_s": result["wall_s"],
            "sequential_estimate_s": result["sequential_estimate_s"],
            "speedup": result["speedup"], "items": len(result["items"]),
            "errors": result["errors"][:10], "filter_counts": gate["counts"],
            "profiles": profile_table(result)}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    report = {"synthetic": synthetic()}
    if a.real: report["real_dry_run"] = real_dry_run()
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(text)
    if a.out: Path(a.out).write_text(text, encoding="utf-8")
