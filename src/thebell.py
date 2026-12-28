"""더벨(thebell) 최근 N일 헤드라인 수집.

더벨 robots.txt는 검색엔진 외 모든 자동 수집을 막고 있다(User-agent: * Disallow: /).
그래서 더벨 사이트에는 직접 접속하지 않고, 더벨이 색인을 허용한 Google 뉴스 RSS에서
제목·시각·링크만 받는다. 기사 본문(유료)은 읽지 않는다.

- 날짜별 쿼리(하루 최대 100건 제한 회피) + 딜 키워드 쿼리로 누락 보완
- 머니투데이에 전재되는 무료 [더벨] 단신도 함께 수집
"""

from __future__ import annotations

import hashlib
import html
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser
import requests

KST = ZoneInfo("Asia/Seoul")
UA = {"User-Agent": "Mozilla/5.0 (compatible; daily-finance-briefing/1.0)"}
GNEWS = "https://news.google.com/rss/search"

DEAL_KEYWORDS = ["M&A", "인수", "매각", "유상증자", "투자유치", "PEF", "지분", "CB", "IPO", "밸류", "엑시트", "블록딜"]

# 키 없이 돌 때 쓰는 간이 분류 (AI 분류가 있으면 덮어씀)
RULES: list[tuple[str, re.Pattern]] = [
    ("M&A", re.compile(r"인수|매각|M&A|경영권|합병|우협|우선협상|SPA|딜 ?클로징|바이아웃")),
    ("신주발행", re.compile(r"유상증자|신주|제3자배정|RCPS|상환전환|증자")),
    ("메자닌", re.compile(r"\bCB\b|\bBW\b|\bEB\b|전환사채|신주인수권|교환사채|메자닌")),
    ("DCM·크레딧", re.compile(r"회사채|공모채|외화채|신용등급|\bCP\b|전단채|ABS|\bPF\b|여전채|크레딧|Korean Paper")),
    ("지분투자", re.compile(r"\d+억 ?(원 )?(규모 )?(추가 )?(투자|조달)|투자 ?(본계약|유치)|\bPE\b.*투자|투자유치|시리즈 ?[A-F]|프리IPO|Pre-?IPO|지분 ?투자|소수지분|블록딜|지분 ?매입|지분 ?취득")),
    ("IPO", re.compile(r"IPO|상장|공모주|수요예측|예비심사|예심|코스닥 ?입성")),
    ("PE·VC", re.compile(r"PEF|사모펀드|\bGP\b|\bLP\b|블라인드펀드|펀드레이징|\bVC\b|벤처캐피탈|엑시트|CVC|드라이파우더")),
    ("인사·지배구조", re.compile(r"대표이사|선임|내정|인사|사외이사|이사회|지배구조|승계")),
]
DEAL_CATS = {"M&A", "신주발행", "메자닌", "지분투자", "IPO", "PE·VC"}


@dataclass
class Headline:
    id: str
    title: str
    url: str
    published: str          # ISO KST
    outlet: str             # 더벨 / thebell Free / 머니투데이(전재)
    free: bool
    column: str = ""        # [thebell note] 같은 말머리
    category: str = "기타"
    deal: bool = False
    # AI가 채우는 값
    ko_summary: str = ""
    research: dict | None = None
    card: dict | None = None
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def day(self) -> str:
        return self.published[:10]

    @property
    def hhmm(self) -> str:
        return self.published[11:16]


COLUMN_RE = re.compile(r"^\s*\[(thebell[^\]]*|더벨)\]\s*", re.I)
SUFFIX_RE = re.compile(r"(^|\s+)-\s+(더벨|thebell Free|thebell\.co\.kr|머니투데이|네이버 프리미엄콘텐츠)\s*$")
JUNK_RE = re.compile(r"^[A-Za-z &]{0,20}$|^주요 ?공시|^지난주 주요|^더벨$")   # 섹션 페이지·공시 목록 등


def _clean_title(raw: str) -> tuple[str, str]:
    t = SUFFIX_RE.sub("", html.unescape(raw)).strip()
    col = ""
    m = COLUMN_RE.match(t)
    if m:
        col = m.group(1)
        t = t[m.end():].strip()
    if col.lower() == "더벨":
        col = ""
    return t, col


def _norm(t: str) -> str:
    return re.sub(r"[\s\W_]+", "", t).lower()


def classify_rule(title: str) -> str:
    for cat, pat in RULES:
        if pat.search(title):
            return cat
    return "기타"


def _query(q: str) -> list:
    for attempt in range(3):
        r = requests.get(GNEWS, params={"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}, headers=UA, timeout=20)
        if r.status_code == 429 and attempt < 2:
            time.sleep(8 * (attempt + 1))
            continue
        r.raise_for_status()
        time.sleep(1.5)            # 구글 뉴스 연속 요청 제한 회피
        return feedparser.parse(r.content).entries
    return []


def fetch_thebell(run_date: date, days: int = 3) -> tuple[list[Headline], list[str]]:
    """run_date 이전 days일(+당일 새벽분) 더벨 헤드라인."""
    start = run_date - timedelta(days=days)
    queries: list[tuple[str, str]] = []
    d = start
    while d <= run_date:
        queries.append(("bell", f"site:thebell.co.kr after:{d - timedelta(days=1)} before:{d + timedelta(days=1)}"))
        d += timedelta(days=1)
    for kw in DEAL_KEYWORDS:
        queries.append(("bell", f"site:thebell.co.kr {kw} when:{days + 1}d"))
    queries.append(("mt", f'"[더벨]" when:{days + 1}d'))

    cutoff = datetime.combine(start, datetime.min.time(), KST)
    seen: dict[str, Headline] = {}
    errors: list[str] = []

    for kind, q in queries:
        try:
            entries = _query(q)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{q[:40]}: {str(exc)[:60]}")
            continue
        for e in entries:
            src = (e.get("source") or {}).get("title", "")
            if kind == "mt" and "머니투데이" not in src:
                continue
            ts = e.get("published_parsed")
            if not ts:
                continue
            pub = datetime(*ts[:6], tzinfo=timezone.utc).astimezone(KST)
            if pub < cutoff:
                continue
            title, col = _clean_title(e.title)
            key = _norm(title)
            if not key or key in seen or JUNK_RE.search(title) or len(title) < 8:
                continue
            outlet = "머니투데이(전재)" if kind == "mt" else ("thebell Free" if "Free" in src else "더벨")
            seen[key] = Headline(
                id="TB-" + hashlib.md5(key.encode()).hexdigest()[:8],
                title=title,
                url=e.link,
                published=pub.isoformat(timespec="minutes"),
                outlet=outlet,
                free=outlet != "더벨",
                column=col,
                category=classify_rule(title),
            )

    items = sorted(seen.values(), key=lambda h: h.published, reverse=True)
    for h in items:
        h.deal = h.category in DEAL_CATS and not h.column  # 칼럼/노트는 딜 리서치 대상에서 제외
    return items, errors
