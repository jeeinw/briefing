"""FinanceDataReader 기반 데이터 수집 + 지표 계산."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from functools import lru_cache

import FinanceDataReader as fdr
import pandas as pd

STALE_DAYS = 7          # 기준일이 실행일보다 이만큼 넘게 오래되면 '지연' 표시 (추석/설 연휴 고려)
LOOKBACK_DAYS = 400     # YTD, 1M 계산용 조회 기간
SPARK_POINTS = 60       # 스파크라인에 쓰는 최근 거래일 수


@dataclass
class Quote:
    name: str
    kind: str
    decimals: int
    unit: str = ""
    headline: bool = False
    symbol: str | None = None
    base_date: str | None = None
    close: float | None = None
    prev_close: float | None = None
    chg: float | None = None          # 1D 변화 (rate는 bp, 그 외는 %)
    chg_abs: float | None = None      # 1D 절대 변화
    w1: float | None = None
    m1: float | None = None
    ytd: float | None = None
    spark: list[float] = field(default_factory=list)
    stale: bool = False
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _to_series(df: pd.DataFrame) -> pd.Series:
    col = "Close" if "Close" in df.columns else df.columns[0]   # FRED는 단일 컬럼
    ser = pd.to_numeric(df[col], errors="coerce").dropna()
    idx = pd.to_datetime(ser.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    ser.index = idx.normalize()
    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    return ser


def load_series(symbols: list[str], run_date: date) -> tuple[str | None, pd.Series | None, str | None]:
    """심볼 후보를 모두 조회해 기준일이 가장 최신인 소스를 채택 (같으면 앞 순서 우선).

    FDR 소스별로 갱신이 멈추는 경우가 있어(예: KS11 기본 소스) 후보 간 신선도를 비교한다.
    """
    start = (run_date - timedelta(days=LOOKBACK_DAYS)).isoformat()
    end = run_date.isoformat()
    best: tuple[str, pd.Series] | None = None
    last_err: str | None = None

    for sym in symbols:
        try:
            ser = _to_series(fdr.DataReader(sym, start, end))
            ser = ser[ser.index.date < run_date]      # 실행일 당일 제외 → '전일' 기준
            if ser.empty:
                last_err = f"{sym}: no data"
                continue
            if best is None or ser.index[-1] > best[1].index[-1]:
                best = (sym, ser)
        except Exception as exc:  # noqa: BLE001
            last_err = f"{sym}: {str(exc)[:80]}"

    if best is None:
        return None, None, last_err or "no data"
    return best[0], best[1], None


def _asof(ser: pd.Series, when: pd.Timestamp) -> float | None:
    sub = ser[ser.index <= when]
    return float(sub.iloc[-1]) if len(sub) else None


def _change(kind: str, now: float | None, then: float | None) -> float | None:
    if now is None or then is None or then == 0:
        return None
    if kind == "rate":
        return (now - then) * 100          # bp
    return (now / then - 1) * 100          # %


def build_quote(item: dict, run_date: date) -> Quote:
    q = Quote(
        name=item["name"],
        kind=item.get("kind", "index"),
        decimals=int(item.get("decimals", 2)),
        unit=item.get("unit", ""),
        headline=bool(item.get("headline", False)),
    )
    sym, ser, err = load_series(item["symbols"], run_date)
    if ser is None or len(ser) < 2:
        q.error = err or "not-enough-data"
        return q

    ser = ser * float(item.get("multiplier", 1))
    last_ts = ser.index[-1]

    q.symbol = sym
    q.base_date = last_ts.strftime("%Y-%m-%d")
    q.close = float(ser.iloc[-1])
    q.prev_close = float(ser.iloc[-2])
    q.chg = _change(q.kind, q.close, q.prev_close)
    q.chg_abs = q.close - q.prev_close
    q.w1 = _change(q.kind, q.close, _asof(ser, last_ts - pd.Timedelta(days=7)))
    q.m1 = _change(q.kind, q.close, _asof(ser, last_ts - pd.Timedelta(days=30)))
    prev_year = ser[ser.index.year < last_ts.year]
    q.ytd = _change(q.kind, q.close, float(prev_year.iloc[-1])) if len(prev_year) else None
    q.spark = [round(float(v), 6) for v in ser.tail(SPARK_POINTS).tolist()]
    q.stale = (run_date - last_ts.date()).days > STALE_DAYS
    return q


def fetch_sections(config: dict, run_date: date) -> list[dict]:
    sections = []
    for sec in config["sections"]:
        quotes = [build_quote(item, run_date) for item in sec["items"]]
        sections.append({"title": sec["title"], "panel": sec.get("panel", sec["title"]), "quotes": quotes})
    return sections


KRX_CACHE_URL = "https://raw.githubusercontent.com/FinanceData/fdr_krx_data_cache/refs/heads/master/data/listing/krx/{d}.csv"


@lru_cache(maxsize=4)
def _krx_snapshot(run_date: date) -> tuple[pd.DataFrame, str]:
    """실행일 직전 거래일의 KRX 전종목 스냅샷.

    fdr.StockListing('KRX')는 장중에 '오늘' 파일을 찾다가 404가 나므로,
    FDR이 쓰는 같은 캐시 저장소에서 실행일 이전 날짜를 역순으로 직접 조회한다.
    """
    last_err = ""
    for back in range(1, 11):
        d = (run_date - timedelta(days=back)).isoformat()
        try:
            df = pd.read_csv(KRX_CACHE_URL.format(d=d), dtype={"Code": str, "MarketId": str})
            if len(df):
                return df, d
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)[:80]
    try:  # 마지막 수단: FDR 기본 경로
        return fdr.StockListing("KRX"), "latest"
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(last_err or str(exc)[:80]) from exc


def fetch_movers(run_date: date, universe: int = 200, top: int = 5) -> dict | None:
    """직전 거래일 KRX 스냅샷에서 시총 상위 N개 중 등락 상위/하위 + 시장 폭."""
    try:
        df, base = _krx_snapshot(run_date)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:120]}

    df = df.copy()
    df = df[df["Market"].isin(["KOSPI", "KOSDAQ", "KOSDAQ GLOBAL"])].copy()
    df["ChagesRatio"] = pd.to_numeric(df["ChagesRatio"], errors="coerce")
    df["Marcap"] = pd.to_numeric(df["Marcap"], errors="coerce")
    df = df.dropna(subset=["ChagesRatio", "Marcap"])

    def breadth(market_names: list[str]) -> dict:
        m = df[df["Market"].isin(market_names)]
        return {
            "up": int((m["ChagesRatio"] > 0).sum()),
            "down": int((m["ChagesRatio"] < 0).sum()),
            "flat": int((m["ChagesRatio"] == 0).sum()),
        }

    big = df.nlargest(universe, "Marcap")

    def rows(frame: pd.DataFrame) -> list[dict]:
        return [
            {
                "name": r.Name,
                "market": "코스피" if r.Market == "KOSPI" else "코스닥",
                "close": float(r.Close),
                "chg": float(r.ChagesRatio),
                "marcap_tn": float(r.Marcap) / 1e12,   # 조원
            }
            for r in frame.itertuples()
        ]

    return {
        "universe": universe,
        "base_date": base,
        "gainers": rows(big.nlargest(top, "ChagesRatio")),
        "losers": rows(big.nsmallest(top, "ChagesRatio")),
        "breadth": {"코스피": breadth(["KOSPI"]), "코스닥": breadth(["KOSDAQ", "KOSDAQ GLOBAL"])},
    }


def krx_lookup(run_date: date):
    """상장사 조회 함수 반환: (ticker, name) -> 시가총액/종가. 스냅샷을 못 받으면 항상 None."""
    try:
        df, base = _krx_snapshot(run_date)
    except Exception:  # noqa: BLE001
        return lambda ticker, name: None
    df = df.copy()
    df["Code"] = df["Code"].astype(str).str.zfill(6)
    by_code = {r.Code: r for r in df.itertuples()}
    by_name = {str(r.Name).replace(" ", ""): r for r in df.itertuples()}

    def lookup(ticker: str | None, name: str | None) -> dict | None:
        r = None
        if ticker and str(ticker).strip().zfill(6) in by_code:
            r = by_code[str(ticker).strip().zfill(6)]
        elif name:
            key = name.replace("(주)", "").replace("㈜", "").replace("주식회사", "").replace(" ", "")
            r = by_name.get(key)
        if r is None:
            return None
        return {"ticker": r.Code, "name": r.Name, "close": float(r.Close),
                "market_cap_eok": float(r.Marcap) / 1e8, "base_date": base}

    return lookup
