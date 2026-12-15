"""Bloomberg / FT / Economist 공개 RSS 수집."""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser
import requests

KST = ZoneInfo("Asia/Seoul")
UA = {"User-Agent": "Mozilla/5.0 (compatible; daily-finance-briefing/1.0)"}
TAG_RE = re.compile(r"<[^>]+>")
SKIP_RE = re.compile(r"^FirstFT|newsletter|^Podcast|^Video:", re.I)


@dataclass
class Article:
    id: str
    source: str          # BBG / FT / ECO
    source_name: str
    section: str
    title: str
    deck: str            # RSS 리드 문장
    url: str
    published: str       # ISO, KST
    # AI 요약 결과 (없으면 빈 값)
    ko_title: str = ""
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    importance: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def time_kst(self) -> str:
        return self.published[11:16]

    @property
    def date_kst(self) -> str:
        return self.published[5:10].replace("-", "/")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub("", text or ""))).strip()


def _canonical(url: str) -> str:
    return url.split("?")[0].rstrip("/")


def fetch_source(src: dict, now: datetime) -> tuple[list[Article], list[str]]:
    cutoff = now - timedelta(hours=src.get("lookback_hours", 30))
    seen: dict[str, Article] = {}
    errors: list[str] = []

    for feed in src["feeds"]:
        try:
            resp = requests.get(feed["url"], headers=UA, timeout=20)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{src['code']} {feed['section']}: {str(exc)[:80]}")
            continue

        for e in parsed.entries:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            if not ts or not e.get("link"):
                continue
            pub = datetime(*ts[:6], tzinfo=timezone.utc)
            if pub < cutoff or pub > now + timedelta(hours=1):
                continue
            key = _canonical(e.link)
            title = _clean(e.get("title", ""))
            if not title or key in seen or SKIP_RE.search(title):
                continue                      # 피드 간 중복 / 뉴스레터 묶음 제외
            seen[key] = Article(
                id=f"{src['code']}-{hashlib.md5(key.encode()).hexdigest()[:6]}",
                source=src["code"],
                source_name=src["name"],
                section=feed["section"],
                title=title,
                deck=_clean(e.get("summary", ""))[:400],
                url=key if src["code"] != "FT" else e.link.split("?")[0],
                published=pub.astimezone(KST).isoformat(timespec="minutes"),
            )

    items = sorted(seen.values(), key=lambda a: a.published, reverse=True)
    return items[: src.get("pool_items", 30)], errors


def fetch_news(config: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out: dict = {"sources": [], "errors": []}
    for src in config["sources"]:
        items, errors = fetch_source(src, now)
        out["sources"].append({"code": src["code"], "name": src["name"], "articles": items})
        out["errors"].extend(errors)
    return out


def all_articles(news: dict) -> list[Article]:
    return [a for s in news["sources"] for a in s["articles"]]


def select(news: dict, config: dict) -> None:
    """매체별 표시 기사 확정. AI 중요도가 있으면 중요도순, 없으면 최신순으로 max_items개."""
    limits = {s["code"]: s.get("max_items", 10) for s in config["sources"]}
    for s in news["sources"]:
        arts = s["articles"]
        if any(a.importance for a in arts):
            arts = sorted(arts, key=lambda a: (a.importance, a.published), reverse=True)
            arts = [a for a in arts if a.importance > 0]
        s["articles"] = sorted(arts[: limits[s["code"]]], key=lambda a: a.published, reverse=True)
