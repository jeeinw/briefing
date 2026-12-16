"""Daily finance briefing entrypoint.

python src/main.py                         # 오늘(KST) 실행일 기준, 전 거래일 요약
python src/main.py --target-date 2026-09-25 # 특정 실행일로 재현/백필
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from fetch import fetch_movers, fetch_sections, krx_lookup
from news import all_articles, fetch_news, select
from notify import send_telegram
from render import direction, fmt_chg, render_archive, render_brief, summary_text
from research import classify, load_cache, research, save_cache
from summarize import apply, summarize
from thebell import fetch_thebell
from valuation import build_card

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-date", default=None, help="YYYY-MM-DD. 이 날짜를 실행일로 간주(당일 제외)")
    parser.add_argument("--site-dir", default="site")
    parser.add_argument("--config", default="config/instruments.yaml")
    parser.add_argument("--news-config", default="config/news.yaml")
    parser.add_argument("--no-news", action="store_true", help="뉴스/AI 요약 생략")
    parser.add_argument("--notify", action="store_true", help="텔레그램 알림 전송")
    args = parser.parse_args()

    now = datetime.now(KST)
    run_date = date.fromisoformat(args.target_date) if args.target_date else now.date()
    config = yaml.safe_load((ROOT / args.config).read_text(encoding="utf-8"))

    sections = fetch_sections(config, run_date)

    # KRX 스냅샷은 과거 날짜 재현이 불가능하므로 수동 백필 시에는 제외
    mv_cfg = config.get("movers", {})
    movers = None
    if mv_cfg.get("enabled") and not args.target_date:
        movers = fetch_movers(run_date, mv_cfg.get("universe", 200), mv_cfg.get("top", 5))

    site = ROOT / args.site_dir
    for sub in ("briefs", "data", "data/ai"):
        (site / sub).mkdir(parents=True, exist_ok=True)
    tpl = ROOT / "templates"
    stamp = run_date.isoformat()

    # 뉴스 + AI 요약. RSS는 과거 시점 재현이 안 되므로 수동 백필 시 생략
    news, ai = None, None
    if not args.no_news and not args.target_date:
        news_cfg = yaml.safe_load((ROOT / args.news_config).read_text(encoding="utf-8"))
        news = fetch_news(news_cfg)
        pool = all_articles(news)
        ai = summarize(sections, pool, news_cfg.get("ai", {}), site / "data" / "ai" / f"{stamp}.json")
        apply(ai, pool)
        select(news, news_cfg)
        print(f"News: {len(pool)} fetched, {len(all_articles(news))} shown, AI={'on' if ai else 'off'}")

    # 더벨 3일 헤드라인 + 딜 리서치/밸류에이션 카드 (과거 재현 불가라 백필 시 생략)
    bell = None
    if not args.no_news and not args.target_date:
        news_cfg = yaml.safe_load((ROOT / args.news_config).read_text(encoding="utf-8"))
        tb_cfg = {**news_cfg.get("ai", {}), **news_cfg.get("thebell", {})}
        if tb_cfg.get("enabled", True):
            heads, tb_err = fetch_thebell(run_date, int(tb_cfg.get("days", 3)))
            cache_path = site / "data" / "thebell" / "cache.json"
            cache = load_cache(cache_path)
            classify(heads, tb_cfg, cache)
            n_new = research(heads, tb_cfg, cache)
            save_cache(cache_path, cache, {h.id for h in heads})
            lookup = krx_lookup(run_date)
            cards = []
            max_cards = int(tb_cfg.get("max_cards", 16))
            for h in heads:                      # heads는 최신순
                if h.research and len(cards) < max_cards:
                    try:
                        h.card = build_card(h, h.research, lookup)
                        cards.append(h.card)
                    except Exception as exc:  # noqa: BLE001
                        print(f"card failed {h.id}: {exc}")
            bell = {"heads": heads, "cards": cards, "errors": tb_err, "days": int(tb_cfg.get("days", 3)),
                    "classified": any(h.ko_summary for h in heads)}
            print(f"thebell: {len(heads)} headlines, {sum(h.deal for h in heads)} deals, "
                  f"{n_new} new research, {len(cards)} cards")

    import research as _rs
    import summarize as _sm
    ai_errors = list(dict.fromkeys(([_sm.LAST_ERROR] if _sm.LAST_ERROR else []) + _rs.ERRORS))

    common = dict(sections=sections, movers=movers, run_date=run_date, news=news, ai=ai, bell=bell,
                  ai_errors=ai_errors,
                  up_color=config.get("display", {}).get("colors", "terminal"),
                  generated_at=now.strftime("%Y-%m-%d %H:%M"), requested_date=args.target_date)

    # 1) 날짜별 페이지 + 원천 데이터(JSON)
    (site / "briefs" / f"{stamp}.html").write_text(render_brief(tpl, root="../", **common), encoding="utf-8")
    payload = {
        "run_date": stamp,
        "generated_at": common["generated_at"],
        "headline": [
            {"name": q.name, "chg_text": fmt_chg(q.chg, q.kind), "dir": direction(q.chg)}
            for s in sections for q in s["quotes"] if q.headline and q.close is not None
        ],
        "sections": [{"title": s["title"], "quotes": [q.to_dict() for q in s["quotes"]]} for s in sections],
        "movers": movers,
        "ai": ai,
        "ai_errors": ai_errors,
        "thebell": None if bell is None else {
            "headlines": [h.to_dict() for h in bell["heads"]], "cards": bell["cards"], "errors": bell["errors"]},
        "news": None if news is None else [
            {"code": src["code"], "articles": [a.to_dict() for a in src["articles"]]} for src in news["sources"]
        ],
    }
    (site / "data" / f"{stamp}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    # 2) 최신본(index.html)은 가장 최근 날짜일 때만 갱신 (과거 백필이 최신을 덮지 않도록)
    latest = max(p.stem for p in (site / "data").glob("*.json"))
    if stamp == latest:
        (site / "index.html").write_text(render_brief(tpl, root="", **common), encoding="utf-8")

    # 3) 아카이브
    (site / "archive.html").write_text(render_archive(tpl, site / "data"), encoding="utf-8")
    (site / ".nojekyll").touch()

    failed = [q.name for s in sections for q in s["quotes"] if q.error]
    print(f"Generated {stamp}. failed={failed or 'none'}")

    if args.notify:
        send_telegram(summary_text(sections, run_date, os.getenv("PAGES_URL"), ai))

    # 전 종목 실패면 워크플로를 실패 처리해 알림을 받도록
    total = sum(len(s["quotes"]) for s in sections)
    if len(failed) == total:
        raise SystemExit("All instruments failed")


if __name__ == "__main__":
    main()
