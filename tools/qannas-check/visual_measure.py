#!/usr/bin/env python3
"""visual-measure: rendered measurements via headless Chrome. Read-only.

Serves deploy/ from a local in-memory-modified copy (measurement script injected
in memory only; files on disk are never touched), then reads measurements that
the injected script writes into the DOM. External images/fonts may be blocked
in some environments; layout boxes are still measured.
"""
from __future__ import annotations
import argparse, html as html_mod, json, re, shutil, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_dir, site_file

MEASURE_JS = r"""
<script>
(function(){
  var tries=0;
  function visible(el){if(!el)return false;var r=el.getBoundingClientRect(),s=getComputedStyle(el);
    return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden';}
  function box(el){if(!el)return null;var r=el.getBoundingClientRect();
    return {w:Math.round(r.width*10)/10,h:Math.round(r.height*10)/10,
            cx:Math.round((r.left+r.width/2)*10)/10,top:Math.round(r.top)};}
  function measure(){
    var cards=[].slice.call(document.querySelectorAll('.card')).filter(visible);
    var heights=cards.map(function(c){return c.getBoundingClientRect().height;});
    var widths=cards.map(function(c){return c.getBoundingClientRect().width;});
    var priceDev=null;
    var offer=document.querySelector('.duel .side.win'), price=offer&&offer.querySelector('.price');
    if(visible(offer)&&visible(price)){
      priceDev=Math.round(Math.abs(price.getBoundingClientRect().left+price.getBoundingClientRect().width/2
        -(offer.getBoundingClientRect().left+offer.getBoundingClientRect().width/2))*10)/10;}
    var seal=document.querySelector('.mast-seal, .mast-seal-user');
    var search=[].slice.call(document.querySelectorAll('input')).filter(visible)
      .sort(function(a,b){return b.getBoundingClientRect().width-a.getBoundingClientRect().width;})[0];
    var drawer=document.querySelector('.drawer');
    var drawerInfo=null;
    var menuBtn=document.querySelector('.menu-btn');
    if(menuBtn&&drawer){menuBtn.click();
      drawerInfo={scrollH:drawer.scrollHeight,clientH:drawer.clientHeight,
                  needsScroll:drawer.scrollHeight>drawer.clientHeight+2};}
    var offenders=[].slice.call(document.querySelectorAll('body *')).filter(function(el){
      var r=el.getBoundingClientRect();return visible(el)&&r.right>innerWidth+2&&r.width<innerWidth*2;})
      .slice(0,5).map(function(el){return el.tagName+'.'+(el.className||'').toString().split(' ')[0];});
    var touch=['.menu-btn','.fav-btn','.theme-btn'].map(function(sel){
      var el=document.querySelector(sel);return visible(el)?Math.round(Math.min(
        el.getBoundingClientRect().width,el.getBoundingClientRect().height)):null;});
    var out={vw:innerWidth,vh:innerHeight,theme:document.documentElement.dataset.theme,
      scrollW:document.documentElement.scrollWidth,
      overflowX:document.documentElement.scrollWidth-innerWidth,
      masthead:box(document.querySelector('.masthead')),
      lead:box(document.querySelector('.lead-carousel, .lead')),
      cards:cards.length,
      cardHmin:heights.length?Math.round(Math.min.apply(null,heights)):null,
      cardHmax:heights.length?Math.round(Math.max.apply(null,heights)):null,
      cardWmin:widths.length?Math.round(Math.min.apply(null,widths)):null,
      cardWmax:widths.length?Math.round(Math.max.apply(null,widths)):null,
      priceCenterDev:priceDev,
      sealVisible:visible(seal),seal:box(seal),
      searchW:search?Math.round(search.getBoundingClientRect().width):null,
      searchH:search?Math.round(search.getBoundingClientRect().height):null,
      searchFont:search?parseFloat(getComputedStyle(search).fontSize):null,
      touchMin:touch,overflowOffenders:offenders,
      drawer:drawerInfo};
    var pre=document.createElement('pre');pre.id='qannas-measure';
    pre.textContent=JSON.stringify(out);document.body.appendChild(pre);
  }
  (function wait(){
    if(document.querySelector('.card')||++tries>80){setTimeout(measure,300);}
    else setTimeout(wait,100);
  })();
})();
</script>
"""

def find_chrome():
    import glob as glob_mod, os
    if os.environ.get("QANNAS_CHROME"):
        return os.environ["QANNAS_CHROME"]
    puppeteer = sorted(glob_mod.glob(str(Path.home() /
        ".cache/puppeteer/chrome-headless-shell/*/chrome-headless-shell-linux64/chrome-headless-shell")))
    if puppeteer:
        return puppeteer[-1]
    for cand in ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
                 "/opt/meta-chromium/chrome"]:
        p = shutil.which(cand) if "/" not in cand else (cand if Path(cand).exists() else None)
        if p:
            return p
    return None

def make_handler(index_html):
  class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            body = index_html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()
  return Handler

def measure_one(chrome, base: Path, width: int, theme: str, height=900):
    raw = site_file(base, "index.html").read_text(encoding="utf-8")
    early = f"<script>try{{localStorage.setItem('qannas:theme:v1','{theme}')}}catch(e){{}}</script>"
    # Block external images/fonts in-memory: layout boxes still measure, runs get much faster.
    block = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self' data: blob: "
             "'unsafe-inline' 'unsafe-eval'; img-src data: blob:; font-src data:\">")
    modified = raw.replace("<head>", "<head>" + block + early, 1)
    modified = modified.replace("</body>", MEASURE_JS + "</body>", 1)
    handler_cls = make_handler(modified)
    handler = lambda *a, **k: handler_cls(*a, directory=str(site_dir(base)), **k)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        proc = subprocess.run(
            [chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
             f"--window-size={width},{height}", "--virtual-time-budget=8000",
             "--dump-dom", f"http://127.0.0.1:{port}/"],
            capture_output=True, text=True, timeout=90)
    finally:
        server.shutdown()
    m = re.search(r'id="qannas-measure">(.*?)</pre>', proc.stdout, re.S)
    if not m:
        raise RuntimeError(f"no measurement in DOM ({width}/{theme}): {proc.stderr[-300:]}")
    return json.loads(html_mod.unescape(m.group(1)))

def evaluate(results: list[dict]) -> Report:
    r = Report("visual-measure")
    r.metrics["results"] = results
    for m in results:
        tag = f"{m['vw']}px/{m['theme']}"
        if m["overflowX"] > 1:
            r.add("fail", "overflow-x", f"تجاوز أفقي عند {tag}", f"{m['overflowX']}px")
        if not m["cards"]:
            r.add("fail", "no-cards", f"لا كروت ظاهرة عند {tag}")
        elif m["cardHmax"] - m["cardHmin"] > 2:
            r.add("warn", "card-height-variance", f"تفاوت ارتفاع كروت عند {tag}",
                  f"{m['cardHmin']}–{m['cardHmax']}")
        if m["priceCenterDev"] is not None and m["priceCenterDev"] > 2:
            r.add("fail", "price-off-center", f"السعر غير متمركز عند {tag}", f"{m['priceCenterDev']}px")
        if m["vw"] <= 720 and m["sealVisible"]:
            r.add("fail", "seal-on-mobile", f"ختم الترويسة ظاهر على الجوال {tag}")
        if m["vw"] >= 1024 and not m["sealVisible"]:
            r.add("warn", "seal-hidden-desktop", f"ختم الترويسة غير ظاهر على سطح المكتب {tag}")
        if m.get("drawer") and m["drawer"]["needsScroll"]:
            r.add("warn", "drawer-scroll", f"القائمة تحتاج سحبًا عند {tag}", m["drawer"])
        if m.get("searchW") is not None and m["searchW"] < 140:
            r.add("fail", "search-cramped", f"حقل البحث مخنوق عند {tag}", f"{m['searchW']}px")
        if m.get("searchFont") is not None and m["searchFont"] < 16:
            r.add("warn", "search-font-small", f"خط البحث أقل من 16 عند {tag} (تكبير iOS)", m["searchFont"])
        if m.get("touchMin"):
            small=[t for t in m["touchMin"] if t is not None and t < 40]
            if small:
                r.add("warn", "touch-target-small", f"أهداف لمس صغيرة عند {tag}", small)
        if m.get("masthead") and m["vw"] <= 720 and m["masthead"]["h"] > 560:
            r.add("warn", "masthead-tall", f"ترويسة جوال طويلة عند {tag}", m["masthead"]["h"])
        if m.get("lead") and m["vw"] >= 1024 and m["lead"]["h"] > 560:
            r.add("warn", "lead-tall", f"صيدات اليوم طويلة سطح مكتب عند {tag}", m["lead"]["h"])
        if m.get("cardWmin") is not None and m["cardWmax"] - m["cardWmin"] > 2:
            r.add("warn", "card-width-variance", f"تفاوت عرض كروت عند {tag}",
                  f"{m['cardWmin']}–{m['cardWmax']}")
    if results:
        r.metrics["summary"] = {
            "runs": len(results),
            "min_search_w": min((m["searchW"] for m in results if m.get("searchW")), default=None),
            "max_overflow_x": max(m["overflowX"] for m in results),
            "max_price_dev": max((m["priceCenterDev"] or 0) for m in results)}
    return r

def measure(base: Path, widths=(320, 360, 390, 430, 768, 1440), themes=("light", "dark")) -> Report:
    chrome = find_chrome()
    if not chrome:
        r = Report("visual-measure")
        r.add("fail", "no-chrome", "لا متصفح Chrome متاح للقياس البصري")
        return r
    jobs = [(w, t) for t in themes for w in widths]
    def run(job):
        w, t = job
        try:
            return measure_one(chrome, base, w, t), None
        except Exception:
            return measure_one(chrome, base, w, t), None  # one retry
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for job, fut in zip(jobs, [ex.submit(run, j) for j in jobs]):
            try:
                res, _ = fut.result(); results.append(res)
            except Exception as e:
                errors.append(f"{job[0]}/{job[1]}: {e}")
    results.sort(key=lambda m: (m["theme"], m["vw"]))
    r = evaluate(results)
    for e in errors:
        r.add("fail", "measure-error", "فشل قياس", e)
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=default_base())
    ap.add_argument("--widths", default="320,360,390,430,768,1440")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = measure(Path(a.base), tuple(int(x) for x in a.widths.split(",")))
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
