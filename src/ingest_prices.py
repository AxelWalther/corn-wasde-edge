"""Corn futures prices (Yahoo via yfinance) and CFTC Commitments of Traders.

Run on your laptop:  python -m src.ingest_prices

Caveat: ZC=F is the continuous FRONT month. Around the Aug report the front month is Sep,
not Dec, and the series jumps at each roll. For report-day returns (close before -> close on
report day) a roll inside that 1-day window is the only problem: flag and drop those days.
"""
from pathlib import Path

import pandas as pd
import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "interim"

# CFTC Socrata datasets. Legacy goes back to 1986 (non-commercial = speculators);
# Disaggregated (managed money) starts June 2006. Corn CBOT code = 002602.
COT_LEGACY = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
COT_DISAGG = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
CORN_CODE = "002602"


def download_futures() -> pd.DataFrame:
    import yfinance as yf

    px = yf.download("ZC=F", start="2000-01-01", end="2026-01-01", auto_adjust=False, progress=False)
    if isinstance(px.columns, pd.MultiIndex):
        px.columns = px.columns.get_level_values(0)
    px = px.reset_index().rename(columns=str.lower)[["date", "open", "high", "low", "close", "volume"]]
    px["ret"] = px["close"].pct_change()  # cents/bu series; check jumps at rolls before using
    return px


def download_cot(url: str = COT_LEGACY) -> pd.DataFrame:
    params = {"cftc_contract_market_code": CORN_CODE, "$limit": 50000,
              "$order": "report_date_as_yyyy_mm_dd"}
    r = requests.get(url, params=params, timeout=120)
    r.raise_for_status()
    df = pd.DataFrame(r.json())
    df["report_date"] = pd.to_datetime(df["report_date_as_yyyy_mm_dd"])
    num = [c for c in df.columns if "positions" in c or c.startswith("open_interest")]
    df[num] = df[num].apply(pd.to_numeric, errors="coerce")
    return df


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    fut = download_futures()
    fut.to_csv(OUT / "corn_futures_front.csv", index=False)
    print(f"futures: {len(fut):,} days, {fut['date'].min():%Y-%m-%d} to {fut['date'].max():%Y-%m-%d}")
    for name, url in [("legacy", COT_LEGACY), ("disagg", COT_DISAGG)]:
        cot = download_cot(url)
        cot.to_csv(OUT / f"cot_corn_{name}.csv", index=False)
        print(f"COT {name}: {len(cot):,} weeks from {cot['report_date'].min():%Y-%m-%d}")
