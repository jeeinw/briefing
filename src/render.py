"""HTML 렌더링 (Jinja2) + 요약 텍스트 생성."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from fetch import Quote

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
# 히트 스트립 색 농도가 최대가 되는 변화폭
HEAT_SCALE = {"index": 3.0, "fx": 1.0, "commodity": 3.0, "crypto": 6.0, "rate": 10.0}


# ---------- 포맷터 ----------
def fmt_num(v: float | None, decimals: int = 2) -> str:
    return "–" if v is None else f"{v:,.{decimals}f}"


def fmt_chg(v: float | None, kind: str = "index") -> str:
    if v is None:
        return "–"
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    if kind == "rate":
        return f"{sign}{abs(v):.1f}bp"
    return f"{sign}{abs(v):.2f}%"


def fmt_signed(v: float | None, decimals: int = 2) -> str:
    if v is None:
        return ""
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return f"{sign}{abs(v):,.{decimals}f}"


def direction(v: float | None) -> str:
    if v is None:
        return "na"
    return "up" if v > 0 else ("down" if v < 0 else "flat")


def heat(q: Quote) -> int:
    """히트 스트립 색 농도 (0~100)."""
    if q.chg is None:
        return 0
    scale = HEAT_SCALE.get(q.kind, 3.0)
    return int(min(abs(q.chg) / scale, 1.0) * 70) + 8


def sparkline(values: list[float], width: int = 120, height: int = 28) -> str:
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    step = width / (len(values) - 1)
    pts = " ".join(
        f"{i * step:.1f},{height - 2 - (v - lo) / span * (height - 4):.1f}" for i, v in enumerate(values)
    )
    last_x = (len(values) - 1) * step
    last_y = height - 2 - (values[-1] - lo) / span * (height - 4)
    return (
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
        f'<polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="1.4" '
        f'stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="2.2" fill="currentColor"/></svg>'
    )


def korean_date(d: date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일 {WEEKDAYS[d.weekday()]}요일"


# ---------- 요약 텍스트 ----------
def headline_items(sections: list[dict]) -> list[Quote]:
    return [q for s in sections for q in s["quotes"] if q.headline and q.close is not None]


def summary_text(sections: list[dict], run_date: date, url: str | None = None, ai: dict | None = None) -> str:
    lines = [f"[전일 시장 요약] {korean_date(run_date)}"]
    if ai:
        lines.append(f"\n{ai.get('headline', '')}")
    lines.append("")
    for q in headline_items(sections):
        arrow = {"up": "▲", "down": "▼"}.get(direction(q.chg), "–")
        lines.append(f"{q.name} {fmt_num(q.close, q.decimals)}{q.unit} {arrow} {fmt_chg(q.chg, q.kind)}")
    if ai:
        lines.append("")
        for w in ai.get("wrap", []):
            lines.append(f"• {w['title']}: {w['body']}")
    if url:
        lines.append("")
        lines.append(url)
    return "\n".join(lines)


# ---------- 렌더링 ----------
def _env(template_dir: Path) -> Environment:
    env = Environment(loader=FileSystemLoader(template_dir), autoescape=select_autoescape(["html", "j2"]))
    env.filters.update(num=fmt_num, chg=fmt_chg, signed=fmt_signed, dir=direction, heat=heat)
    env.globals.update(sparkline=sparkline)
    return env


def _bell_days(bell: dict | None) -> list[tuple[str, list]]:
    if not bell:
        return []
    days: dict[str, list] = {}
    for h in bell["heads"]:
        days.setdefault(h.day, []).append(h)
    out = []
    for d, items in days.items():
        dd = date.fromisoformat(d)
        out.append((f"{dd.month}/{dd.day} ({WEEKDAYS[dd.weekday()]})", items))
    return out


def render_brief(template_dir: Path, *, sections, movers, run_date: date, generated_at: str,
                 requested_date: str | None, root: str, news: dict | None = None, ai: dict | None = None,
                 up_color: str = "terminal", bell: dict | None = None, ai_errors: list | None = None) -> str:
    quotes = [q for s in sections for q in s["quotes"]]
    news = news or {"sources": [], "errors": []}
    articles = [a for src in news["sources"] for a in src["articles"]]
    tags = sorted({t for a in articles for t in a.tags})
    shown_ids = {a.id for a in articles}
    panels: dict[str, list[dict]] = {}
    for sec in sections:
        panels.setdefault(sec.get("panel", sec["title"]), []).append(sec)
    wrap = []
    for w in (ai or {}).get("wrap", []):
        wrap.append({**w, "article_ids": [i for i in w.get("article_ids", []) if i in shown_ids]})
    base_dates = sorted({q.base_date for q in quotes if q.base_date})
    return _env(template_dir).get_template("brief.html.j2").render(
        sections=sections,
        movers=movers,
        strip=[q for q in quotes if q.close is not None],
        headline=headline_items(sections),
        title_date=korean_date(run_date),
        run_date=run_date.isoformat(),
        base_date_range=(base_dates[0], base_dates[-1]) if base_dates else None,
        failed=[q for q in quotes if q.error],
        stale=[q for q in quotes if q.stale],
        generated_at=generated_at,
        requested_date=requested_date,
        root=root,
        panels=list(panels.items()),
        news=news,
        ai=ai,
        wrap=wrap,
        tags=tags,
        article_count=len(articles),
        up_color=up_color,
        weekday=WEEKDAYS[run_date.weekday()],
        bell=bell,
        ai_errors=ai_errors or [],
        bell_days=_bell_days(bell),
        bell_cats=sorted({h.category for h in (bell or {}).get("heads", [])},
                         key=lambda c: (c == "기타", c)),
    )


def render_archive(template_dir: Path, data_dir: Path) -> str:
    entries = []
    for f in sorted(data_dir.glob("*.json"), reverse=True):
        payload = json.loads(f.read_text(encoding="utf-8"))
        d = date.fromisoformat(f.stem)
        entries.append({
            "date": f.stem,
            "label": korean_date(d),
            "weekday": WEEKDAYS[d.weekday()],
            "month": f"{d.year}년 {d.month}월",
            "headline": payload.get("headline", [])[:6],
            "ai_headline": (payload.get("ai") or {}).get("headline", ""),
        })
    months: dict[str, list[dict]] = {}
    for e in entries:
        months.setdefault(e["month"], []).append(e)
    return _env(template_dir).get_template("archive.html.j2").render(entries=entries, months=list(months.items()))
