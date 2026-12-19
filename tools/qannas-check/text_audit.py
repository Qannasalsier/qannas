#!/usr/bin/env python3
"""text-audit v2: forbidden wording / tax phrasing. Read-only.

New: Arabic normalization (diacritics/tatweel/Arabic-Indic digits) so variants
cannot slip through, line-number locations, wider forbidden list.
"""
from __future__ import annotations
import argparse, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from common import Report, default_base, site_file

FORBIDDEN = ["رسوم استيراد", "رسوم الاستيراد", "رسوم جمركية", "جمارك",
             "عابرة للحدود", "عبر الحدود", "اقتراحات بحث", "اقتراحات البحث",
             "قبل الضريبة والشحن", "قبل الضريبة · قبل الشحن", "سعر قبل الضريبة",
             "عدد المتاجر", "مسح بياناتي", "احذف بياناتي", "لشاهدة"]
WARN_PHRASES = ["أفلييت"]
ALLOWED_TAX = ["شامل الضريبة · قبل الشحن", "غير شامل الضريبة · قبل الشحن"]
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

def normalize(s: str) -> str:
    s = s.translate(_DIGITS)
    s = re.sub(r"[ً-ٰٟـ]", "", s)  # diacritics + tatweel
    return s

def strip_comments(html: str) -> str:
    # Blank comments but keep newlines so line numbers stay true.
    blank = lambda m: "\n" * m.group(0).count("\n")
    html = re.sub(r"<!--.*?-->", blank, html, flags=re.S)
    html = re.sub(r"/\*.*?\*/", blank, html, flags=re.S)
    return html

def _line(text: str, pos: int) -> str:
    return f"سطر {text.count(chr(10), 0, pos) + 1}"

def audit_text(html: str) -> Report:
    r = Report("text-audit")
    text = normalize(strip_comments(html))
    counts = {}
    for phrase in FORBIDDEN:
        hits = [m.start() for m in re.finditer(re.escape(normalize(phrase)), text)]
        if hits:
            counts[phrase] = len(hits)
            r.add("fail", "forbidden-phrase", f"مصطلح ممنوع ظاهر: {phrase}",
                  f"{len(hits)} مرة", _line(text, hits[0]))
    r.metrics["forbidden_counts"] = counts
    for m in re.finditer(r"مقارنة\s*[#№]?\s*\d+", text):
        r.add("fail", "comparison-numbering", "ترقيم مقارنات ظاهر", m.group(0), _line(text, m.start()))
    for m in re.finditer(r"\d+\s*متجر(?:ا)?\b", text):
        r.add("warn", "store-count", "ذكر عدد متاجر محتمل", m.group(0), _line(text, m.start()))
    present = [p for p in ALLOWED_TAX if normalize(p) in text]
    r.metrics["tax_phrases_present"] = present
    if len(present) < 2:
        r.add("fail", "tax-phrasing", "صيغتا الضريبة البسيطتان غير مكتملتين", present)
    for phrase in WARN_PHRASES:
        n = text.count(normalize(phrase))
        if n:
            r.add("warn", "wording", f"صياغة غير رسمية: {phrase} (الأفضل: تسويق بالعمولة)", f"{n} مرة")
    if "بحثك الأخير على هذا الجهاز" not in text and "عمليات بحثك الأخيرة على هذا الجهاز" not in text:
        r.add("warn", "search-history-label", "عنوان سجل البحث الخاص غير موجود")
    r.metrics["chars"] = len(text)
    r.metrics["lines"] = text.count("\n") + 1
    return r

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("index", nargs="?", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = audit_text(Path(a.index or site_file(default_base(), "index.html")).read_text(encoding="utf-8"))
    r.print(a.json)
    return 0 if r.ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
