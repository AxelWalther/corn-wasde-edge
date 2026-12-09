"""Archive Kalshi price history for the contracts this project prices: corn yield / production.

Why: Kalshi's corn-yield contracts started in 2026, so the market check (Part C) needs prices recorded
at the time, season by season. This archive only ever GROWS: each run merges new rows into the stored
files (deduplicated); nothing already saved is overwritten, even if the exchange later drops history.

Kalshi (public market-data API, no account needed), per contract: market metadata (rules, strike,
result), daily candles (price, yes bid/ask, volume, open interest), every trade, and an order-book
snapshot per run (depth cannot be recovered later). Series: the fixed list below plus any new series
whose title is about corn yield or production (e.g. a new state ladder). Settled contracts older than
Kalshi's cutoff (~2 months) move to /historical/ endpoints and are archived from there.
Scope was cut on 9 Dec 2026 to the thesis: other commodities and Polymarket are no longer archived
(files saved before then stay where they are).

Run:  python -m src.archive_markets          (rerun weekly; daily in report weeks)
      python -m src.archive_markets --log    (unattended: output + traceback to data/raw/markets/_logs/)
Stores data/raw/markets/kalshi/... (gitignored) and data/interim/market_archive_index.csv
"""
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from src.db import INTERIM, ROOT

OUT = ROOT / "data" / "raw" / "markets"
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = ["KXSDCORNYIELD", "KXWICORNYIELD", "KXNECORNYIELD", "KXINCORNYIELD", "KXIACORN", "KXUSCORNYIELD"]
DISCOVER = re.compile(r"\bcorn\b.*\b(yield|production)\b|\b(yield|production)\b.*\bcorn\b", re.I)

NOW = int(time.time())
STAMP = datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- http --------------------------------------------------------------------------------------
def _get(url: str, params: dict | None = None, tries: int = 6):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=60)
        except (requests.ConnectionError, requests.Timeout):
            time.sleep(2 * (i + 1)); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 * (i + 1)); continue
        if r.status_code == 404:
            return None
        r.raise_for_status()
        time.sleep(0.12)                      # stay well under the public rate limit
        return r.json()
    raise RuntimeError(f"giving up on {url}")


def _paged(url: str, key: str, params: dict) -> list:
    out, cursor = [], None
    while True:
        p = {**params, **({"cursor": cursor} if cursor else {})}
        j = _get(url, p) or {}
        out += j.get(key, []) or []
        cursor = j.get("cursor")
        if not cursor:
            return out


# ---- storage: merge, never overwrite -----------------------------------------------------------
def merge_csv(path: Path, new: pd.DataFrame, key: list[str]) -> int:
    """Append new rows to path, dropping duplicates on key. Returns rows added."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if new is None or new.empty:
        return 0
    old = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame()
    new = new.astype(str)
    both = pd.concat([old, new], ignore_index=True).drop_duplicates(subset=key, keep="last")
    both.to_csv(path, index=False)
    return len(both) - len(old)


def append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")


# ---- Kalshi ------------------------------------------------------------------------------------
def kalshi_series() -> list[str]:
    """The fixed list plus any corn yield/production series Kalshi lists later."""
    found = list(SERIES)
    try:
        listing = (_get(f"{KALSHI}/series") or {}).get("series", [])
    except Exception as e:                               # discovery is optional: keep the fixed list
        print(f"series discovery skipped ({str(e)[:120]})")
        listing = []
    for x in listing:
        if DISCOVER.search(f"{x.get('title', '')}") and x["ticker"] not in found:
            found.append(x["ticker"])
    return found


def _flat(rows: list[dict]) -> pd.DataFrame:
    return pd.json_normalize(rows, sep="_") if rows else pd.DataFrame()


def archive_kalshi_market(series: str, m: dict, historical: bool = False) -> dict:
    t = m["ticker"]
    d = OUT / "kalshi" / series / t
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({**m, "archived_at": STAMP, "historical": historical}, indent=1))

    start = int(pd.Timestamp(m["open_time"]).timestamp())
    end = min(NOW, int(pd.Timestamp(m.get("close_time") or STAMP).timestamp()) + 86400)
    url = (f"{KALSHI}/historical/markets/{t}/candlesticks" if historical
           else f"{KALSHI}/series/{series}/markets/{t}/candlesticks")
    c = _get(url, {"start_ts": start, "end_ts": end, "period_interval": 1440}) or {}
    n_c = merge_csv(d / "candles_1d.csv", _flat(c.get("candlesticks", [])), ["end_period_ts"])

    turl = f"{KALSHI}/historical/trades" if historical else f"{KALSHI}/markets/trades"
    tr = _paged(turl, "trades", {"ticker": t, "limit": 1000})
    n_t = merge_csv(d / "trades.csv", _flat(tr), ["trade_id"])
    if not historical and m.get("status") in ("active", "open"):
        ob = _get(f"{KALSHI}/markets/{t}/orderbook") or {}
        append_jsonl(d / "orderbook_snapshots.jsonl", {"ts": STAMP, **ob})
    return {"venue": "kalshi" + ("_historical" if historical else ""), "series": series, "ticker": t,
            "status": m.get("status"),
            "result": m.get("result"), "open": m.get("open_time", "")[:10], "close": (m.get("close_time") or "")[:10],
            "new_candles": n_c, "new_trades": n_t, "volume": m.get("volume_fp")}


def archive_kalshi() -> list[dict]:
    rows = []
    series = kalshi_series()
    print(f"Kalshi: {len(series)} corn yield/production series")
    for s in series:
        try:
            live = _paged(f"{KALSHI}/markets", "markets", {"series_ticker": s, "limit": 1000})
            hist = _paged(f"{KALSHI}/historical/markets", "markets", {"series_ticker": s, "limit": 1000})
        except Exception as e:                           # network drop: log it, go on with the next series
            rows.append({"venue": "kalshi", "series": s, "ticker": "listing", "error": str(e)[:200]})
            continue
        if not live and not hist:
            continue
        for m, h in [(m, False) for m in live] + [(m, True) for m in hist]:
            try:
                rows.append(archive_kalshi_market(s, m, historical=h))
            except Exception as e:                       # one bad market must not stop the archive
                rows.append({"venue": "kalshi", "series": s, "ticker": m.get("ticker"), "error": str(e)[:200]})
        print(f"  {s:18} {len(live):4} live, {len(hist):4} historical markets", flush=True)
    return rows


def main() -> None:
    try:
        rows = archive_kalshi()
    except Exception as e:                               # e.g. series listing unreachable: log it
        print(f"kalshi: FAILED ({str(e)[:200]})")
        rows = [{"venue": "kalshi", "series": "-", "ticker": "-", "error": str(e)[:200]}]
    if not rows:
        return
    idx = pd.DataFrame(rows)
    idx["archived_at"] = STAMP
    path = INTERIM / "market_archive_index.csv"
    merge_csv(path, idx, ["venue", "ticker", "archived_at"])
    ok = idx[idx.get("error", pd.Series(dtype=str)).isna()] if "error" in idx else idx
    print(f"\n{len(idx)} contracts this run; errors: {int(idx['error'].notna().sum()) if 'error' in idx else 0}")
    if len(ok) and "new_candles" in ok:
        print(ok.groupby(["venue", "series"]).agg(contracts=("ticker", "count"), new_candles=("new_candles", "sum"),
                                                  new_trades=("new_trades", "sum")).to_string())
    print(f"stored under {OUT}; index {path}")


def run_logged() -> None:
    """--log: write all output (and any traceback) to data/raw/markets/_logs/, for unattended runs
    (the scheduled task starts pythonw.exe directly: no console, no shell in between)."""
    import sys
    import traceback
    logs = OUT / "_logs"
    logs.mkdir(parents=True, exist_ok=True)
    f = open(logs / f"archive_{datetime.now():%Y-%m-%d_%H%M}.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f
    try:
        main()
        print("exit: ok")
    except BaseException:
        traceback.print_exc()
        print("exit: FAILED")
        raise
    finally:
        f.close()


if __name__ == "__main__":
    import sys
    run_logged() if "--log" in sys.argv else main()
