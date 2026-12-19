#!/usr/bin/env python3
"""فهرس موديلات سريع + سمات هوية موحدة.

إصلاح 2026-12-19 (تدقيق منع خاطئ): قاموس لون واحد عربي/إنجليزي، تطبيع
موديل (شرطات/التصاق/نقحرة)، سمات variant صريحة (MHz/Cat/طول/وات/DDR/
لاحقة) حتى لا يمر Cat6×Cat7 أو 3200×3600، ورموز منصة/مواصفة لا تُعد موديلًا.
"""
from __future__ import annotations
import re, unicodedata
from collections import defaultdict

COLORS = {
 "black":"black","white":"white","red":"red","blue":"blue","green":"green",
 "pink":"pink","purple":"purple","silver":"silver","gold":"gold",
 "gray":"gray","grey":"gray","yellow":"yellow","orange":"orange",
 "teal":"teal","cyan":"cyan","beige":"beige","brown":"brown","cream":"cream",
 "ivory":"cream","navy":"navy","maroon":"maroon","olive":"olive",
 "transparent":"transparent","clear":"transparent","multicolor":"multicolor",
 "carbon":"carbon","rose":"rose","turquoise":"teal","lavender":"purple",
 "lilac":"purple","violet":"purple","magenta":"pink","mint":"mint",
 "coral":"coral","bronze":"bronze","copper":"copper","charcoal":"gray",
 "graphite":"gray","sand":"beige","khaki":"olive","aqua":"teal",
 "midnight":"midnight","starlight":"starlight","moonlight":"starlight",
 "glacier":"white","frost":"white","snow":"white","pearl":"white",
 "crimson":"red","burgundy":"maroon","champagne":"gold","titanium":"gray",
 "volt":"yellow","lime":"green","indigo":"navy","jet":"black","matte":"matte",
 # عربي بكل الصيغ الشائعة (بعد تطبيع الهمزة/التاء في normalize)
 "اسود":"black","ابيض":"white","احمر":"red","ازرق":"blue","اخضر":"green",
 "وردي":"pink","ورديه":"pink","بنفسجي":"purple","فضي":"silver","فضيه":"silver",
 "ذهبي":"gold","رمادي":"gray","رماديه":"gray","اصفر":"yellow","برتقالي":"orange",
 "بني":"brown","كريمي":"cream","كحلي":"navy","عنابي":"maroon","زيتي":"olive",
 "شفاف":"transparent","كربوني":"carbon","فيروزي":"teal","خزامي":"purple",
 "نعناعي":"mint","مرجاني":"coral","برونزي":"bronze","نحاسي":"copper",
 "زرقا":"blue","حمرا":"red","خضرا":"green","صفرا":"yellow","بيضا":"white","سودا":"black",
 "زرقاء":"blue","حمراء":"red","خضراء":"green","صفراء":"yellow","بيضاء":"white","سوداء":"black",
 "فحمي":"gray","جرافيتي":"gray","رملي":"beige","عسكري":"olive"}
# كلمات تظليل: زيادتها على لون أساسي ليست لونًا ثانيًا
SHADE_WORDS = {"carbon","coral","midnight","matte","jet","starlight","pure","true"}
BRANDS = {"razer","logitech","sony","microsoft","nintendo","hyperx","steelseries",
 "corsair","asus","msi","samsung","lg","dell","hp","lenovo","apple","jbl","bose",
 "soundcore","anker","redragon","keychron","xbox","playstation","gigabyte","aoc",
 "benq","acer","xiaomi","ugreen","astro","gameon","xpg","adata","koorui","atk",
 "attackshark","nubwo","devo","datazone","colorful","turtlebeach","liANli".lower(),
 "cooler","twisted","zowie","glorious","endgame","pulsar","lamzu","vaxee"}

def normalize(text):
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    t = t.replace("\\u0026", " and ").replace("&amp;", " and ")
    t = t.replace("ـ", "")
    t = re.sub(r"[أإآ]", "ا", t).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"[^0-9a-z\u0600-\u06FF]+", " ", t).strip()

def tokens(text):
    return normalize(text).split()

_FEATURE_COLOR = re.compile(
    r"\b(?:red|blue|brown|black|white|yellow|green|silver|purple|orange|pink|gray|grey|cream)"
    r"\s+(?:switch(?:es)?|led|voice|keycaps?)\b")
# لون ميزة عربي: «سويتش احمر»/«مفتاح أحمر»/«إضاءة زرقاء» ليس لون جسم.
# «مفاتيح» مستثناة عمدًا: «لوحة مفاتيح سوداء» لون جسم حقيقي.
_AR_COLOR_WORD = (r"(?:ال)?(?:اسود|ابيض|احمر|ازرق|اخضر|وردي|ورديه|بنفسجي|فضي|فضيه|"
                  r"ذهبي|رمادي|رماديه|اصفر|برتقالي|بني|كريمي|كحلي|عنابي|زيتي|شفاف|"
                  r"كربوني|فيروزي|خزامي|نعناعي|مرجاني|برونزي|نحاسي|فحمي|"
                  r"زرقا|حمرا|خضرا|صفرا|بيضا|سودا|زرقاء|حمراء|خضراء|صفراء|بيضاء|سوداء)")
# اتجاه واحد فقط (ميزة ثم لونها): العكس يبتلع لون الجسم في «ابيض سويتش احمر»
_AR_FEATURE_COLOR = re.compile(
    r"(?:سويتش(?:ات)?|مفتاح|اضاءه|اضاءات|اناره|ليد)\s+" + _AR_COLOR_WORD + r"\b")
def colors_of(text):
    """ألوان جسم المنتج فقط من قاموس واحد: Red Switch/Blue LED/Pure Copper/
    Carbon Fiber/Blue Light/True Black/سويتش احمر/إضاءة زرقاء ليست لون جسم.
    Carbon Black=black. «ال» التعريف تُجرّد (الأسود=اسود)."""
    t = " " + normalize(text) + " "
    t = _FEATURE_COLOR.sub(" ", t)
    t = _AR_FEATURE_COLOR.sub(" ", t)
    t = re.sub(r"\bblue\s+vo\s*ce\b", " ", t)
    t = re.sub(r"\b(?:pure\s+copper|carbon\s+fiber|blue\s+light|true\s+black)\b", " ", t)
    t = re.sub(r"\bcarbon\s+black\b", " black ", t)
    t = re.sub(r"\bcoral\s+green\b", " green ", t)
    t = re.sub(r"\bmidnight\s+black\b", " black ", t)
    t = re.sub(r"\bstarlight\s+blue\b", " blue ", t)
    t = re.sub(r"\brose\s+gold\b", " rose ", t)
    out = set()
    for w in t.split():
        w2 = w[2:] if w.startswith("ال") and len(w) > 3 else w
        if w in COLORS: out.add(COLORS[w])
        elif w2 in COLORS: out.add(COLORS[w2])
    return out

def model_tokens(text):
    out = []
    for t in tokens(text):
        if any(c.isdigit() for c in t) and any(c.isalpha() for c in t) and len(t) >= 2:
            out.append(t)
    return out

SPEC_TOKEN = re.compile(
    r"^\d+(?:\.\d+)?(?:hz|ms|ghz|mhz|dpi|gb|tb|mb|mm|cm|inch|in|w|v|mah|fps|k|p|g|m|h)$")
PLATFORM_TOKEN = re.compile(
    r"^(?:am[45]|lga\d+|ddr[345]|z\d{3}|b\d{3}m?|h\d{3}m?|x\d{3}|a\d{3}m|"
    r"paw\d+|wifi[67]e?|bt\d|hdr\d+|u0026|cat[5-8]a?|pcie\d|usb\d|dp\d|hdmi\d*|"
    r"\d+x\d+gb|2x\d+gb|4x\d+gb)$")
_AR_MODEL = {"جي":"g","اي":"a","في":"v","اكس":"x","اس":"s","كي":"k","ام":"m"}
def _canon_token(t):
    t = re.sub(r"^جي(?=\d)", "g", t)
    return t

def distinctive_model_tokens(text):
    """رموز موديل مميزة بصيغ بديلة: WH-1000XM5 وWH1000XM5 يشتركان،
    وجي 502 = G502. المواصفة/المنصة (200hz/ddr5/am5/10m/b850m) ليست موديلًا."""
    raw = tokens(text)
    # نقحرة: جي 502 -> g502
    joined_ar = []
    i = 0
    while i < len(raw):
        if raw[i] in _AR_MODEL and i + 1 < len(raw) and raw[i+1].isdigit():
            joined_ar.append(_AR_MODEL[raw[i]] + raw[i+1]); i += 2
        else:
            joined_ar.append(raw[i]); i += 1
    out = set()
    seq = joined_ar
    for idx, t in enumerate(seq):
        t = _canon_token(t.strip("،,."))
        if not (any(c.isdigit() for c in t) and any(c.isalpha() for c in t)):
            continue
        if re.fullmatch(r"(v|gen|mk|rev)\d+", t): continue
        if SPEC_TOKEN.match(t) or PLATFORM_TOKEN.match(t):
            # لاحقة لوحة/موديل بعد رمز منصة تميّز المنتج: B850M-PLUS × B850M-E
            if idx + 1 < len(seq) and (len(seq[idx+1]) == 1 or
               seq[idx+1] in ("plus","pro","max","wifi","elite","ultra","a","f","e","k","d","r")):
                out.add(t + seq[idx+1])
            continue
        if re.fullmatch(r"\d+x\d+", t): continue
        if t in ("ps4","ps5","xbox360","2nd","3rd","5k2k","4k","8k","1080p","1440p"): continue
        if len(t) >= 3 or re.fullmatch(r"[a-z]\d", t): out.add(t)  # R5/X3 موديلات قصيرة
        # صيغة ملتصقة مع جار قصير: wh+1000xm5, rtx+4070, 27gs60qc+b
        if idx > 0 and len(seq[idx-1]) <= 3 and seq[idx-1].isalpha():
            out.add(seq[idx-1] + t)
        if idx + 1 < len(seq) and len(seq[idx+1]) == 1 and seq[idx+1].isalpha():
            out.add(t + seq[idx+1])
        # فصل ملتصق: wh1000xm5 -> 1000xm5
        m = re.fullmatch(r"([a-z]{1,3})(\d.*)", t)
        if m and len(m.group(2)) >= 3: out.add(m.group(2))
    return sorted(out)

def extract_attrs(title):
    t = " " + normalize(title) + " "
    colors = colors_of(title)
    # سعة قانونية: طقم 2x16GB = 32، 1TB=1000GB تقاربًا، بلا MB/s/cache
    cap = set()
    for n, size in re.findall(r"\b(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:gb|tb)\b", t):
        cap.add(f"{int(n)*float(size):g}gb")
    t_nokit = re.sub(r"\b\d+\s*[x×]\s*\d+(?:\.\d+)?\s*(?:gb|tb)\b", " ", t)
    for v, u in re.findall(r"\b(\d+(?:\.\d+)?)\s*(gb|tb)\b(?!\s*/\s*s)", t_nokit):
        cap.add(f"{float(v)*1000:g}gb" if u == "tb" else f"{float(v):g}gb")
    hz = set(re.findall(r"\b(\d{2,3})\s*(?:hz|هرتز)\b", t))
    inch = set()
    for v in re.findall(r"\b(\d{2}(?:\.\d)?)\s*(?:inch|in|بوصه)\b", t) + \
             re.findall(r'(\d{2}(?:\.\d)?)\s*(?:"|″)', str(title or "")):
        f = float(v)
        inch.add(str(int(round(f))) if abs(f - round(f)) <= 0.6 else v)
    # إصدار: حذف سياقات مزايا قبل الالتقاط
    tv = re.sub(r"\b(?:pro[-\s]?g|pro[-\s]?grade|max\s+(?:speed|sensitivity|dpi)|"
                r"se\s+sensor|mini\s+led|mini\s+pc)\b", " ", t)
    version = {re.sub(r"\s+", "", v) for v in
               re.findall(r"\b(v\d+|gen\s?\d+|pro|max|plus|mini|lite|se|ultra|elite)\b", tv)}
    for n in re.findall(r"\b(\d)(?:st|nd|rd|th)\s+(?:gen|generation)\b", t):
        version.add(f"gen{n}")
    for n in re.findall(r"\bgeneration\s?(\d)\b", t):
        version.add(f"gen{n}")
    _roman = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5}
    for n in re.findall(r"\bmk\s*(iv|i{1,3}|v|\d+)\b", t):
        version.add(f"mk{_roman.get(n, n)}")
    # أوضاع اتصال كمجموعة
    modes = set()
    if re.search(r"\b(?:tri|3|dual)[-\s]?mode\b", t): modes |= {"wired", "wireless"}
    if re.search(r"\b(wireless|bluetooth|لاسلكي|لاسلكيه|بلوتوث)\b", t): modes.add("wireless")
    if re.search(r"\b(wired|سلكي|سلكيه)\b", t): modes.add("wired")
    wired = None
    if modes == {"wireless"}: wired = "wireless"
    elif modes == {"wired"}: wired = "wired"
    elif modes: wired = "multi"
    # سمات variant صريحة
    mhz = set(re.findall(r"\b(\d{3,5})\s*mhz\b", t))
    # Cat6A ≠ Cat6: حرف a ملتصق بالرقم جزء من الفئة («Cat6 Adapter» ليست 6a)
    cat = set(re.findall(r"\bcat\s?([5-8]a?)\b", t))
    # جيل WiFi: WiFi6/Wi-Fi 6E/WiFi 7 و802.11ax/be/ac/n مرادفاتها
    wifi_gen = set(re.findall(r"\bwi\s?fi\s?([4567]e?)\b", t))
    _dot11 = {"ax": "6", "be": "7", "ac": "5", "n": "4"}
    wifi_gen |= {_dot11[m] for m in re.findall(r"\b802\s+11\s?(ax|be|ac|n)\b", t)}
    # إصدارات HDMI/USB من النص الخام: normalize يفكك 2.1 إلى «2 1»
    raw_low = " " + str(title or "").lower() + " "
    hdmi_ver = set(re.findall(r"\bhdmi\s*-?\s*(\d\.\d)\b", raw_low))
    usb_ver, usb_gen = set(), set()
    for ver, gen in re.findall(r"\busb(?:-?c)?\s*-?\s*(\d\.\d)(?:\s*gen\s*(\d))?\b", raw_low):
        usb_ver.add(ver)
        if gen: usb_gen.add(gen)
    # سرعة نقل معلنة (USB-C 10Gbps × 20Gbps variant مختلف)
    gbps = set(re.findall(r"\b(\d+(?:\.\d+)?)\s*gbps\b", raw_low))
    # تخطيط لوحة مفاتيح: TKL/tenkeyless/80% × Full Size/100% × نسب مئوية
    layout = set()
    if re.search(r"\b(?:tkl|tenkeyless)\b|بدون لوحه ارقام", t): layout.add("tkl")
    if re.search(r"\bfull[-\s]?size\b|حجم كامل|كامل الحجم", t): layout.add("full")
    if re.search(r"keyboard|كيبورد|لوحه مفاتيح", t):
        for pct in re.findall(r"\b(60|65|75|80|96|100)\s*%", raw_low):
            layout.add("tkl" if pct == "80" else "full" if pct == "100"
                       else f"pct{pct}")
    ddr = set(re.findall(r"\bddr([345])\b", t)) | set(re.findall(r"\bd([45])\b", t))
    chipset = set(re.findall(r"\b([abhxz]\d{3}m?)\b", t))
    series = {w for w in ("prime","tuf","rog","strix","aorus","eagle","stealth",
                          "ud","proart","creator","aero","vision","gaming")
              if re.search(rf"\b{w}\b", t)}
    wifi = bool(re.search(r"\bwi\s?fi\b|واي فاي", t))
    csm = bool(re.search(r"\bcsm\b", t))
    model_letter = set(re.findall(r"\bmodel\s+([a-z])\b", t))
    watt = set(re.findall(r"\b(\d{2,4})\s*w\b", t))
    length = set()
    raw_t = " " + str(title or "").lower() + " "
    for v, u in re.findall(r"\b(\d+(?:\.\d+)?)\s*(cm|meter|metre|ft|feet|m)\b", raw_t):
        f = float(v)
        length.add(f"{f/100:g}" if u == "cm" else f"{f*0.3048:.2g}" if u in ("ft","feet") else f"{f:g}")
    suffix = set()
    for w in ("hero","lightspeed","superlight","edge","tkl","ti","super","xt","x","core"):
        if re.search(rf"\b{w}\b", t): suffix.add(w)
    if re.search(r"\bاكس\b", t): suffix.add("x")
    if re.search(r"\bهيرو\b", t): suffix.add("hero")
    return {"colors": colors, "capacity": cap, "hz": hz, "inch": inch,
            "version": version, "wired": wired, "modes": modes,
            "mhz": mhz, "cat": cat, "ddr": ddr, "watt": watt,
            "wifi_gen": wifi_gen, "hdmi_ver": hdmi_ver, "usb_ver": usb_ver,
            "usb_gen": usb_gen, "gbps": gbps, "layout": layout,
            "chipset": chipset, "series": series, "wifi": wifi, "csm": csm,
            "model_letter": model_letter,
            "length": length, "suffix": suffix,
            "models": set(distinctive_model_tokens(title)),
            "brands": {w for w in tokens(title) if w in BRANDS}}

def conflicts(a_title, b_title):
    """تعارضات صريحة بين عنوانين؛ الغياب ليس تعارضًا."""
    a, b, out = extract_attrs(a_title), extract_attrs(b_title), []
    for key, label in (("capacity","سعة"),("hz","تردد"),("inch","حجم شاشة"),
                       ("mhz","سرعة MHz"),("cat","فئة كيبل"),("ddr","جيل DDR"),
                       ("watt","وات"),("length","طول"),("wifi_gen","جيل WiFi"),
                       ("hdmi_ver","إصدار HDMI"),("usb_ver","إصدار USB"),
                       ("usb_gen","جيل USB"),("gbps","سرعة نقل Gbps"),
                       ("layout","تخطيط لوحة")):
        if a[key] and b[key] and not (a[key] & b[key]):
            out.append(f"تعارض {label}: {sorted(a[key])} مقابل {sorted(b[key])}")
    # لون: تقاطع أو تظليل زائد ليس تعارضًا
    ca, cb = a["colors"], b["colors"]
    if ca and cb and not (ca & cb):
        out.append(f"تعارض لون: {sorted(ca)} مقابل {sorted(cb)}")
    # إصدار: تعارض فقط داخل نفس العائلة
    def vfam(vs, pat): return {v for v in vs if re.fullmatch(pat, v)}
    for pat, label in ((r"v\d+","إصدار V"),(r"gen\d+","جيل"),(r"mk\d+","Mk")):
        va, vb = vfam(a["version"], pat), vfam(b["version"], pat)
        if va and vb and va != vb:
            out.append(f"تعارض {label}: {sorted(va)} مقابل {sorted(vb)}")
    if a["chipset"] and b["chipset"] and not (a["chipset"] & b["chipset"]):
        out.append(f"تعارض شريحة: {sorted(a['chipset'])} مقابل {sorted(b['chipset'])}")
    sa = a["series"] - {"gaming"}; sb = b["series"] - {"gaming"}
    if sa and sb and not (sa & sb):
        out.append(f"تعارض سلسلة: {sorted(sa)} مقابل {sorted(sb)}")
    if a["model_letter"] and b["model_letter"] and a["model_letter"] != b["model_letter"]:
        out.append(f"تعارض حرف موديل: {sorted(a['model_letter'])} مقابل {sorted(b['model_letter'])}")
    # لاحقة حرف لوحة: B760M-A × B760M-R / H610M-K × H610M-D
    import re as _re
    def _mb(toks):
        out={}
        for t in toks:
            m=_re.fullmatch(r"([abhxz]\d{3}m?)([a-z])",t)
            if m: out[m.group(1)]=m.group(2)
        return out
    ma_,mb_=_mb(a.get("models") or []),_mb(b.get("models") or [])
    for k in ma_.keys() & mb_.keys():
        if ma_[k]!=mb_[k]:
            out.append(f"تعارض لاحقة لوحة {k}-{ma_[k]} × {k}-{mb_[k]}")
    suf_a = a["suffix"] & {"hero","x","superlight","edge","ti","super","xt","core"}
    suf_b = b["suffix"] & {"hero","x","superlight","edge","ti","super","xt","core"}
    if suf_a and suf_b and not (suf_a & suf_b):
        out.append(f"تعارض لاحقة variant: {sorted(suf_a)} مقابل {sorted(suf_b)}")
    if a["modes"] and b["modes"] and not (a["modes"] & b["modes"]):
        out.append(f"تعارض اتصال: {sorted(a['modes'])} مقابل {sorted(b['modes'])}")
    return out

class ModelIndex:
    def __init__(self, products=()):
        self.products = list(products)
        self.by_model, self.by_gtin, self.by_sku = defaultdict(list), defaultdict(list), defaultdict(list)
        for i, p in enumerate(self.products):
            for m in set(distinctive_model_tokens(p.get("title", ""))):
                self.by_model[m].append(i)
            for key, idx in (("gtin", self.by_gtin), ("sku", self.by_sku), ("mpn", self.by_sku), ("asin", self.by_sku)):
                if p.get(key): idx[str(p[key]).strip().lower()].append(i)
    def __len__(self): return len(self.products)
    def lookup(self, item, limit=10):
        scores = defaultdict(float); why = defaultdict(list)
        for key, idx, w in (("gtin", self.by_gtin, 100), ("sku", self.by_sku, 90),
                            ("mpn", self.by_sku, 90), ("asin", self.by_sku, 90)):
            if item.get(key):
                for i in idx.get(str(item[key]).strip().lower(), []):
                    scores[i] += w; why[i].append(key.upper())
        for m in set(distinctive_model_tokens(item.get("title", ""))):
            hits = self.by_model.get(m, [])
            if 0 < len(hits) <= 60:
                for i in hits:
                    scores[i] += 25; why[i].append("موديل " + m)
        out = []
        for i, s in sorted(scores.items(), key=lambda kv: -kv[1]):
            p = self.products[i]
            if p.get("url") == item.get("url") and p.get("store") == item.get("store"):
                continue
            out.append({"product": p, "score": s, "why": why[i],
                        "conflicts": conflicts(item.get("title",""), p.get("title",""))})
            if len(out) >= limit: break
        return out

GENERIC = {"gaming","wireless","wired","controller","mouse","keyboard","headset",
 "headphones","monitor","chair","pro","max","ultra","plus","mini","lite","se",
 "edition","series","new","for","with","and","the","black","white","red","blue",
 "rgb","led","backlit","mechanical","optical","ergonomic","ultralight","lightweight",
 "atx","itx","case","full","size","argb","rog","tuf","prime","mesh","tempered","glass",
 "mid","tower","prebuilt","modular","lian","asus","logitech","glorious","corsair",
 "سماعه","ماوس","فاره","كيبورد","شاشه","كرسي","لاسلكي","لاسلكيه","سلكي","سلكيه",
 "قيمنق","العاب","يد","تحكم","لوحه","مفاتيح","بلوتوث","اصدار","جديد"}
_TRANSLATE = {"سماعه":"headset","فاره":"mouse","ماوس":"mouse","كيبورد":"keyboard",
 "شاشه":"monitor","كرسي":"chair","دول":"dualsense","سينس":"dualsense",
 "اركتيس":"arctis","كراكن":"kraken","هيرو":"hero","لايت":"light","سبيد":"speed",
 "نوفا":"nova","هيتون":"hitune","بلايستيشن":"playstation",
 # ماركات عربية -> إنجليزية حتى تُستبعد من كلمات الاسم كالماركة الإنجليزية
 "سوني":"sony","لوجيتك":"logitech","لوجتيك":"logitech","ريزر":"razer",
 "ريدراجون":"redragon","كيكرون":"keychron","اسوس":"asus","سامسونج":"samsung",
 "يوجرين":"ugreen","هايبراكس":"hyperx","ستيلسيريز":"steelseries",
 "كورسير":"corsair","انكر":"anker","شاومي":"xiaomi","ديل":"dell",
 "ايسر":"acer","بينكيو":"benq","جيجابايت":"gigabyte","ساوندكور":"soundcore",
 "سوندكور":"soundcore","جيميون":"gameon","كلرفل":"colorful"}
def core_words(text):
    text = re.sub(r"\bdual\s+sense\b", "dualsense", normalize(text))
    text = re.sub(r"\bblack\s+shark\b", "blackshark", text)
    text = re.sub(r"\bdeath\s+adder\b", "deathadder", text)
    words = {_TRANSLATE.get(w, w) for w in text.split()}
    return {w for w in words if len(w) >= 3 and w not in GENERIC
            and w not in BRANDS and w not in COLORS
            and not re.fullmatch(r"(v|gen|mk|rev)\d+", w)
            and not any(c.isdigit() for c in w)}
