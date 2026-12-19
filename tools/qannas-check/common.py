"""Shared report types for Qannas read-only check tools (v2).

Improvements: finding location, dedupe on merge, counts + generated_at in
JSON, grouped Arabic summary, shared datetime/number helpers.
"""
from __future__ import annotations
import json, time
from pathlib import Path
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

LEVEL_AR = {"fail": "خطأ", "warn": "تحذير", "info": "معلومة"}

def parse_dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None

def age_hours(value, now=None):
    dt = parse_dt(value)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - dt).total_seconds() / 3600

def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

@dataclass
class Finding:
    tool: str
    level: str  # fail | warn | info
    code: str
    message: str
    detail: str = ""
    location: str = ""

@dataclass
class Report:
    tool: str
    findings: list[Finding] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    _started: float = field(default_factory=time.time, repr=False)
    def add(self, level, code, message, detail="", location=""):
        self.findings.append(Finding(self.tool, level, code, message, str(detail), str(location)))
    @property
    def ok(self):
        return not any(f.level == "fail" for f in self.findings)
    @property
    def counts(self):
        c = {"fail": 0, "warn": 0, "info": 0}
        for f in self.findings:
            c[f.level] = c.get(f.level, 0) + 1
        return c
    def merge(self, other: "Report"):
        seen = {(f.tool, f.level, f.code, f.message, f.detail, f.location) for f in self.findings}
        for f in other.findings:
            key = (f.tool, f.level, f.code, f.message, f.detail, f.location)
            if key not in seen:
                self.findings.append(f); seen.add(key)
        self.metrics[other.tool] = other.metrics
    def to_dict(self):
        return {"tool": self.tool, "ok": self.ok, "counts": self.counts,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "duration_s": round(time.time() - self._started, 3),
                "metrics": self.metrics,
                "findings": [asdict(f) for f in self.findings]}
    def summary_ar(self, show_info=False):
        c = self.counts
        lines = [f"{'ناجح' if self.ok else 'فاشل'}: {self.tool} — أخطاء {c['fail']}، "
                 f"تحذيرات {c['warn']}، معلومات {c['info']}"]
        order = {"fail": 0, "warn": 1, "info": 2}
        shown = [f for f in self.findings if show_info or f.level != "info"]
        for f in sorted(shown, key=lambda x: order.get(x.level, 3)):
            loc = f" @ {f.location}" if f.location else ""
            det = f" ({f.detail[:240]})" if f.detail else ""
            lines.append(f"- [{LEVEL_AR.get(f.level, f.level)}/{f.tool}] {f.message}{det}{loc}")
        return "\n".join(lines)
    def print(self, as_json=False):
        print(json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str)
              if as_json else self.summary_ar())


def default_base() -> str:
    """Workspace layout when present, otherwise repository root."""
    return "workspace/price-site" if Path("workspace/price-site/deploy").is_dir() else "."

def site_file(base, name: str) -> Path:
    """index.html/products.json in workspace (deploy/) or repo-root layout."""
    base = Path(base)
    cand = base / "deploy" / name
    return cand if cand.exists() else base / name

def site_dir(base) -> Path:
    base = Path(base)
    cand = base / "deploy"
    return cand if cand.is_dir() else base
