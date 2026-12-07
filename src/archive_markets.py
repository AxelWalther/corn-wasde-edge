"""Archive prediction-market price history for the contracts this project can price.

Why: Kalshi's corn-yield contracts started in 2026, so a profitability test needs market prices
collected season by season. This archive only ever GROWS: each run merges new rows into the stored
files (deduplicated); nothing already saved is overwritten, even if the exchange later drops history.

Kalshi (public market-data API, no account needed):
  full tier    yield/production/drought series: market metadata (rules, strike, result), daily
               candles (price, yes bid/ask, volume, open interest), every trade, and an order-book
               snapshot per run (depth cannot be recovered later, so it starts today).
  price tier   corn/soy/wheat PRICE contracts (listed Apr-May 2026): metadata + daily candles only.
  Discovery    besides the fixed list, any series whose title matches an agriculture keyword.
  Settled contracts older than Kalshi's cutoff (/historical/cutoff, ~2 months) move to /historical/
  endpoints: those are archived from there (metadata, candles; hourly for the short-lived price
  contracts; trades for the full tier).
Polymarket: drought / crop events (e.g. weekly "Percent of Corn in drought"): metadata and the
  full price history of each outcome token from the CLOB prices-history endpoint, and every public
  fill (Data API v2 /trades, taker side; trader profile fields dropped) in <event>/trades.csv.

Run:  python -m src.archive_markets          (rerun weekly; daily in report weeks)
      python -m src.archive_markets --log    (unattended: output + traceback to data/raw/markets/_logs/)
Stores data/raw/markets/{kalshi,polymarket}/... (gitignored) and data/interim/market_archive_index.csv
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
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"

FULL = ["KXSDCORNYIELD", "KXWICORNYIELD", "KXNECORNYIELD", "KXIACORN", "KXUSCORNYIELD", "KXINCORNYIELD",
        "KXKSWHEAT", "KXMSCOTTON", "KXWASDESTATCORN", "KXDROUGHTLEVEL", "KXBRAZILGRAIN", "KXFLGRAPEFRUIT"]
PRICE = ["KXCORND", "KXCORNW", "KXCORNMON", "KXSOYBEAND", "KXSOYBEANW", "KXSOYBEANMON",
         "KXWHEATD", "KXWHEATW", "KXWHEATMON"]
DISCOVER = re.compile(r"\b(corn|soybeans?|wheat|crop|drought|wasde|cotton|sorghum|grain|harvest|usda|"
                      r"ethanol|cattle on feed)\b", re.I)
DISCOVER_NOT = re.compile(r"corner|cornell|cornwall|cornyn|lecornu|treasury|stablecoin", re.I)
POLY_QUERIES = ["Percent of Corn in drought", "Percent of Soybeans in drought", "Percent of Winter Wheat in drought",
                "drought", "corn yield", "USDA corn", "crop"]
POLY_KEEP = re.compile(r"\b(corn|soybeans?|wheat|drought|crop|usda|harvest|grain)\b", re.I)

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
def kalshi_series() -> dict[str, str]:
    """{series_ticker: tier}: the fixed lists plus agriculture series found by keyword."""
    tiers = {s: "full" for s in FULL} | {s: "price" for s in PRICE}
    allser = (_get(f"{KALSHI}/series") or {}).get("series", [])
    for s in allser:
        text = f"{s.get('title', '')} {s.get('ticker', '')}"
        if (s.get("category") in ("Economics", "Commodities", "Climate and Weather")
                and DISCOVER.search(text) and not DISCOVER_NOT.search(text) and s["ticker"] not in tiers):
            tiers[s["ticker"]] = "full"
    return tiers


def _flat(rows: list[dict]) -> pd.DataFrame:
    return pd.json_normalize(rows, sep="_") if rows else pd.DataFrame()


def archive_kalshi_market(series: str, m: dict, tier: str, historical: bool = False) -> dict:
    t = m["ticker"]
    d = OUT / "kalshi" / series / t
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({**m, "archived_at": STAMP, "historical": historical}, indent=1))

    start = int(pd.Timestamp(m["open_time"]).timestamp())
    end = min(NOW, int(pd.Timestamp(m.get("close_time") or STAMP).timestamp()) + 86400)
    url = (f"{KALSHI}/historical/markets/{t}/candlesticks" if historical
           else f"{KALSHI}/series/{series}/markets/{t}/candlesticks")
    period, name = (60, "candles_1h.csv") if tier == "price" else (1440, "candles_1d.csv")
    c = _get(url, {"start_ts": start, "end_ts": end, "period_interval": period}) or {}
    n_c = merge_csv(d / name, _flat(c.get("candlesticks", [])), ["end_period_ts"])

    n_t = 0
    if tier == "full":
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
    tiers = kalshi_series()
    print(f"Kalshi: {len(tiers)} series ({sum(v == 'full' for v in tiers.values())} full, "
          f"{sum(v == 'price' for v in tiers.values())} price)")
    for s, tier in tiers.items():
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
                rows.append(archive_kalshi_market(s, m, tier, historical=h))
            except Exception as e:                       # one bad market must not stop the archive
                rows.append({"venue": "kalshi", "series": s, "ticker": m.get("ticker"), "error": str(e)[:200]})
        print(f"  {s:18} {tier:5} {len(live):4} live, {len(hist):4} historical markets", flush=True)
    return rows


# ---- Polymarket --------------------------------------------------------------------------------
def poly_events() -> list[dict]:
    seen = {}
    for q in POLY_QUERIES:
        for status in ("active", "closed"):
            j = _get(f"{GAMMA}/public-search", {"q": q, "limit_per_type": 50, "events_status": status}) or {}
            for e in j.get("events") or []:
                title = e.get("title", "").lower()
                if POLY_KEEP.search(title) and not any(w in title for w in ("corner", "nascar", "race")):
                    seen[e["id"]] = e
    return list(seen.values())


def poly_history(token: str, start: str | None, end: str | None) -> pd.DataFrame:
    """Hourly price history of one outcome token. Closed markets return nothing for interval=max,
    so ask for the market's own date range explicitly, in 30-day chunks."""
    if not start:
        h = _get(f"{CLOB}/prices-history", {"market": token, "interval": "max", "fidelity": 60}) or {}
        return pd.DataFrame(h.get("history", []))
    s = int(pd.Timestamp(start).timestamp())
    e = min(NOW, int(pd.Timestamp(end).timestamp()) + 3 * 86400) if end else NOW
    parts = []
    while s < e:
        for days in (30, 7, 1):                  # some closed markets reject long ranges (HTTP 400)
            chunk_end = min(e, s + days * 86400)
            try:
                h = _get(f"{CLOB}/prices-history",
                         {"market": token, "startTs": s, "endTs": chunk_end, "fidelity": 60}) or {}
                parts.append(pd.DataFrame(h.get("history", [])))
                break
            except requests.HTTPError:
                continue                         # try a shorter range; skip this chunk if all fail
        s = chunk_end
    parts = [x for x in parts if len(x)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


TRADE_COLS = ["timestamp", "condition_id", "token_id", "outcome", "outcome_index", "side", "price", "size",
              "proxy_wallet", "transaction_hash", "slug"]   # profile fields (name, bio, avatar) dropped


def poly_trades(event_id) -> pd.DataFrame:
    """Every public fill of an event's markets (Data API v2, no login). taker_only=true counts each
    fill once (from the taker's side), so volumes are not doubled."""
    out, cursor = [], None
    while True:
        p = {"event_id": event_id, "limit": 1000, "taker_only": "true", **({"cursor": cursor} if cursor else {})}
        j = _get(f"{DATA}/v2/trades", p) or {}
        out += j.get("data") or []
        cursor = (j.get("pagination") or {}).get("next_cursor")
        if not cursor:
            break
    df = pd.DataFrame(out)
    return df[[c for c in TRADE_COLS if c in df]] if len(df) else df


def archive_polymarket() -> list[dict]:
    rows = []
    evs = poly_events()
    print(f"Polymarket: {len(evs)} matching events")
    for e in evs:
        try:
            full = _get(f"{GAMMA}/events/{e['id']}") or e
        except Exception as ex:                          # network drop: log it, go on with the next event
            rows.append({"venue": "polymarket", "series": str(e.get("slug") or e["id"]), "ticker": "event",
                         "error": str(ex)[:200]})
            continue
        slug = full.get("slug") or str(e["id"])
        d = OUT / "polymarket" / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "event.json").write_text(json.dumps({**full, "archived_at": STAMP}, indent=1))
        for m in full.get("markets", []) or []:
            tokens = json.loads(m.get("clobTokenIds") or "[]")
            outcomes = json.loads(m.get("outcomes") or "[]")
            for tok, out in zip(tokens, outcomes):
                try:
                    hist = poly_history(tok, m.get("startDate") or full.get("startDate") or m.get("createdAt"),
                                        m.get("endDate") or full.get("endDate"))
                except Exception as ex:                  # one bad market must not stop the archive
                    rows.append({"venue": "polymarket", "series": slug, "ticker": f"{m.get('id')}:{out}",
                                 "error": str(ex)[:200]})
                    continue
                n = merge_csv(d / f"{m.get('id')}_{out}.csv".replace("/", "-"), hist, ["t"])
                rows.append({"venue": "polymarket", "series": slug, "ticker": f"{m.get('id')}:{out}",
                             "status": "closed" if m.get("closed") else "open", "result": m.get("outcomePrices"),
                             "open": (m.get("startDate") or "")[:10], "close": (m.get("endDate") or "")[:10],
                             "new_candles": n, "new_trades": 0, "volume": m.get("volume")})
        try:                                             # fills of the whole event, one file
            n_t = merge_csv(d / "trades.csv", poly_trades(full.get("id") or e["id"]), TRADE_COLS)
            if rows and rows[-1].get("series") == slug:
                rows[-1]["new_trades"] = n_t             # counted once per event in the summary
        except Exception as ex:
            rows.append({"venue": "polymarket", "series": slug, "ticker": "trades", "error": str(ex)[:200]})
    return rows


def main(kalshi: bool = True, poly: bool = True) -> None:
    rows = []
    for venue, run, wanted in (("kalshi", archive_kalshi, kalshi), ("polymarket", archive_polymarket, poly)):
        if not wanted:
            continue
        try:                                             # one venue down must not cost the other one
            rows += run()
        except Exception as e:
            print(f"{venue}: FAILED ({str(e)[:200]})")
            rows.append({"venue": venue, "series": "-", "ticker": "-", "error": str(e)[:200]})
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


def run_logged(**kw) -> None:
    """--log: write all output (and any traceback) to data/raw/markets/_logs/, for unattended runs
    (the scheduled task starts pythonw.exe directly: no console, no shell in between)."""
    import sys
    import traceback
    logs = OUT / "_logs"
    logs.mkdir(parents=True, exist_ok=True)
    f = open(logs / f"archive_{datetime.now():%Y-%m-%d_%H%M}.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f
    try:
        main(**kw)
        print("exit: ok")
    except BaseException:
        traceback.print_exc()
        print("exit: FAILED")
        raise
    finally:
        f.close()


if __name__ == "__main__":
    import sys
    kw = dict(kalshi="--polymarket-only" not in sys.argv, poly="--kalshi-only" not in sys.argv)
    run_logged(**kw) if "--log" in sys.argv else main(**kw)
