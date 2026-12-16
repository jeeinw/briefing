"""딜 리서치 결과 → 밸류에이션 카드 (결정론적 계산).

AI는 출처에 나온 숫자만 넘기고, 모든 계산은 여기서 한다. 카드의 각 숫자에는
'공시/보도(stated)', '계산(calc)', '추정(est)' 구분과 계산식을 같이 남긴다.
금액 단위는 억원.
"""

from __future__ import annotations

from statistics import median
from typing import Callable

Lookup = Callable[[str | None, str | None], dict | None]   # (ticker, name) -> {market_cap_eok, close, base_date, name, ticker}


def fmt_eok(v: float | None) -> str:
    if v is None:
        return "–"
    sign = "−" if v < 0 else ""
    v = abs(v)
    if v >= 10000:
        jo = v / 10000
        return f"{sign}{jo:,.2f}조" if jo < 10 else f"{sign}{jo:,.1f}조"
    return f"{sign}{v:,.0f}억"


def fmt_x(v: float | None) -> str:
    return "–" if v is None else f"{v:,.1f}x"


def fmt_pct(v: float | None, signed: bool = True) -> str:
    if v is None:
        return "–"
    return f"{v:+.1f}%" if signed else f"{v:.1f}%"


def _pos(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _div(a, b) -> float | None:
    return a / b if a is not None and b not in (None, 0) else None


def build_card(h, r: dict, lookup: Lookup) -> dict:
    """h: Headline, r: research dict."""
    metrics: list[dict] = []
    warnings: list[str] = []

    def add(label, value, kind, formula=""):
        metrics.append({"label": label, "value": value, "kind": kind, "formula": formula})

    tgt = r.get("target") or {}
    sv = r.get("stated_valuation") or {}
    fin = r.get("financials") or {}
    deal_type = r.get("deal_type", "기타")
    consideration = r.get("consideration")
    primary = consideration == "신주" or deal_type in ("신주발행(유상증자)", "투자유치(VC/PE)")
    mezz = deal_type == "메자닌(CB/BW/EB)" or consideration == "사채"

    amt = _pos(r.get("amount_eok"))
    stake = _pos(r.get("stake_pct"))
    if stake and stake > 100:
        warnings.append(f"지분율 {stake}%는 비정상 값이라 계산에서 제외")
        stake = None
    pps = _pos(r.get("price_per_share_krw"))

    if amt:
        add("거래금액", fmt_eok(amt), "stated")
    if stake:
        add("거래 지분율", fmt_pct(stake, signed=False), "stated")

    # ---- 상장 여부 / 시가총액
    listed = lookup(tgt.get("ticker"), tgt.get("name")) if (tgt.get("listed") is not False) else None
    mcap = listed["market_cap_eok"] if listed else None

    # ---- 100% 지분가치
    equity = pre = post = None
    eq_kind, eq_formula = "", ""
    if _pos(sv.get("equity_100_eok")):
        equity, eq_kind, eq_formula = float(sv["equity_100_eok"]), "stated", "보도/공시 기재"
    if _pos(sv.get("post_money_eok")):
        post = float(sv["post_money_eok"])
    if _pos(sv.get("pre_money_eok")):
        pre = float(sv["pre_money_eok"])

    if not mezz and equity is None and amt and stake:
        equity = amt / (stake / 100)
        eq_kind = "calc"
        eq_formula = f"{fmt_eok(amt)} ÷ {stake:g}%"
    if primary and not mezz:
        # 금액÷지분율로 계산한 값만 post-money로 본다. 보도된 '밸류'는 pre/post 구분이 없어 그대로 둔다
        if post is None and equity is not None and eq_kind == "calc":
            post = equity
        if post is not None and pre is None and amt:
            pre = post - amt
        if equity is None and post is not None:
            equity, eq_kind, eq_formula = post, "stated", "Post-money 기재"

    if equity is not None and (not primary or post is None):
        add("100% 지분가치" if not primary else "기업가치(보도)", fmt_eok(equity), eq_kind, eq_formula)
    if primary and post is not None:
        add("Post-money", fmt_eok(post), "stated" if _pos(sv.get("post_money_eok")) else "calc",
            "" if _pos(sv.get("post_money_eok")) else eq_formula)
    if primary and pre is not None:
        add("Pre-money", fmt_eok(pre), "stated" if _pos(sv.get("pre_money_eok")) else "calc",
            "" if _pos(sv.get("pre_money_eok")) else f"Post {fmt_eok(post)} − 투자금 {fmt_eok(amt)}")

    # 멀티플 기준 지분가치: 신주면 투자 전(pre) 가치가 기존 실적과 대응
    base_eq = pre if primary and pre is not None else equity

    # ---- EV, 멀티플
    nd = _num(fin.get("net_debt_eok"))
    ev = _pos(sv.get("ev_eok"))
    if ev is None and base_eq is not None and nd is not None:
        ev = base_eq + nd
        add("EV", fmt_eok(ev), "calc", f"지분가치 {fmt_eok(base_eq)} + 순차입금 {fmt_eok(nd)}")
    elif ev:
        add("EV", fmt_eok(ev), "stated")

    rev, ebitda = _pos(fin.get("revenue_eok")), _num(fin.get("ebitda_eok"))
    op, ni, be = _num(fin.get("op_income_eok")), _num(fin.get("net_income_eok")), _pos(fin.get("book_equity_eok"))
    yr = fin.get("year") or ""
    mult = {
        "EV/EBITDA": _div(ev, ebitda) if ebitda and ebitda > 0 else None,
        "EV/EBIT": _div(ev, op) if op and op > 0 else None,
        "EV/Sales": _div(ev, rev),
        "P/S": _div(base_eq, rev) if ev is None else None,
        "PER": _div(base_eq, ni) if ni and ni > 0 else None,
        "PBR": _div(base_eq, be),
    }
    if ni is not None and ni <= 0 and base_eq:
        warnings.append(f"{yr} 순손실이라 PER 산출 불가")
    multiples = [{"label": k, "value": fmt_x(v), "raw": v} for k, v in mult.items() if v is not None]
    for m in multiples:
        if m["raw"] > 200:
            warnings.append(f"{m['label']} {m['value']}: 실적 대비 가치가 매우 높음 (성장주이거나 입력값 확인 필요)")

    # ---- 상장사: 시가총액 대비
    market = None
    if listed:
        market = {"name": listed["name"], "ticker": listed["ticker"], "base_date": listed["base_date"],
                  "market_cap": fmt_eok(mcap), "close": f"{listed['close']:,.0f}원"}
        if mezz and amt and mcap:
            dil = amt / (mcap + amt) * 100
            market["dilution"] = fmt_pct(dil, signed=False)
            add("최대 희석률(전액 전환 가정)", fmt_pct(dil, signed=False), "est",
                f"{fmt_eok(amt)} ÷ (시총 {fmt_eok(mcap)} + {fmt_eok(amt)})")
        if equity is not None and mcap and not mezz:
            prem = (equity / mcap - 1) * 100
            market["premium"] = fmt_pct(prem)
            add("시총 대비 프리미엄", fmt_pct(prem), "calc", f"딜 지분가치 {fmt_eok(equity)} ÷ 시총 {fmt_eok(mcap)} − 1")
            if abs(prem) > 300:
                warnings.append("딜 가치와 현재 시가총액 차이가 매우 큼 — 계약 이후 주가 급변, 경영권 프리미엄, "
                                "또는 거래 대상이 자회사·사업부일 가능성 확인")
        if pps and listed.get("close"):
            p = (pps / listed["close"] - 1) * 100
            market["price_premium"] = fmt_pct(p)
            add("거래단가 vs 현재가", fmt_pct(p), "calc", f"{pps:,.0f}원 ÷ {listed['close']:,.0f}원 − 1")

    # ---- 비상장: 현재가치 추정
    current = None
    if not listed and not mezz:
        ests: list[tuple[str, float]] = []
        if equity is not None:
            ests.append(("이번 거래가", post if primary and post else equity))
        peers = [p for p in (r.get("peers") or []) if isinstance(p, dict)]
        med: dict[str, float | None] = {}
        for k in ("ev_ebitda", "per", "psr", "pbr"):
            vals_k = [v for v in (_pos(p.get(k)) for p in peers) if v]
            med[k] = median(vals_k) if vals_k else None
        if med["ev_ebitda"] and ebitda and ebitda > 0 and nd is not None:
            ests.append((f"피어 EV/EBITDA {med['ev_ebitda']:.1f}x", med["ev_ebitda"] * ebitda - nd))
        if med["per"] and ni and ni > 0:
            ests.append((f"피어 PER {med['per']:.1f}x", med["per"] * ni))
        if med["psr"] and rev:
            ests.append((f"피어 PSR {med['psr']:.1f}x", med["psr"] * rev - (nd or 0)))
        if med["pbr"] and be:
            ests.append((f"피어 PBR {med['pbr']:.1f}x", med["pbr"] * be))
        ests = [(k, v) for k, v in ests if v > 0]
        if ests:
            vals = [v for _, v in ests]
            current = {
                "low": fmt_eok(min(vals)), "mid": fmt_eok(median(vals)), "high": fmt_eok(max(vals)),
                "methods": [{"label": k, "value": fmt_eok(v)} for k, v in ests],
                "note": "이번 거래가만 있어 장부가(거래가) 기준" if len(ests) == 1 else
                        "이번 거래가와 피어 멀티플 적용값의 범위 (중간값=중앙값)",
            }
        prior = r.get("prior_round") or {}
        prior_post = _pos(prior.get("post_money_eok"))
        if prior_post and (post or equity):
            now = post if primary and post else equity
            step = now / prior_post
            add("직전 라운드 대비", f"{step:.2f}배", "calc",
                f"{fmt_eok(now)} ÷ 직전 {fmt_eok(prior_post)}" + (f" ({prior.get('date')})" if prior.get("date") else ""))

    if not metrics and not multiples:
        warnings.append("공개 자료에서 금액·지분율을 찾지 못해 밸류에이션 계산 불가")

    return {
        "id": h.id,
        "headline": h.title,
        "url": h.url,
        "published": h.published,
        "category": h.category,
        "deal_type": deal_type,
        "status": r.get("status", "불명"),
        "target": tgt.get("name", ""),
        "industry": tgt.get("industry") or "",
        "listed": bool(listed),
        "buyer": r.get("buyer") or "",
        "seller": r.get("seller") or "",
        "summary": r.get("summary", ""),
        "key_points": r.get("key_points") or [],
        "metrics": metrics,
        "multiples": multiples,
        "fin_year": yr,
        "financials": [{"label": k, "value": fmt_eok(v)} for k, v in
                       (("매출", rev), ("EBITDA", ebitda), ("영업이익", op), ("순이익", ni), ("순차입금", nd)) if v is not None],
        "market": market,
        "current": current,
        "notes": r.get("notes") or [],
        "warnings": warnings,
        "sources": [s for s in (r.get("sources") or []) if isinstance(s, dict) and s.get("url")][:6],
        "confidence": r.get("confidence", "낮음"),
        "headline_value": next((m["value"] for m in metrics if m["label"] in ("100% 지분가치", "Post-money", "기업가치(보도)")), None)
                          or (fmt_eok(amt) if amt else None),
        "headline_label": next((m["label"] for m in metrics if m["label"] in ("100% 지분가치", "Post-money", "기업가치(보도)")), None)
                          or ("거래금액" if amt else ""),
    }
