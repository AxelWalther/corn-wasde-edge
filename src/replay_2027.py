"""Replay of the frozen state final-yield model against Kalshi prices at each USDA report of a season.
Pre-registered in the README ("2027 replay rule"). PAPER ONLY: no orders.

For each Crop Production report (Aug-Nov) of the season:
  1. model: USDA's state forecasts up to that report -> feature rows (src/live_state.build_rows, the same
     definitions as training) -> frozen ridge + state spread fitted on seasons 2000..season-1
     -> P(final > strike) for every Kalshi contract open that day;
  2. market: the archived DAILY candle of the calendar day after the report (closing yes bid / ask, from
     data/raw/markets/kalshi/<series>/<ticker>/candles_1d.csv): the first full day that reflects the report;
  3. paper trade: edge > 2c after the taker fee -> 1 contract at the closing ask (buy YES) or bid (sell YES),
     held to settlement.

    python -m src.replay_2027 --season 2026 --dry-run   # code test: counts and gaps, NO outcomes, no file
    python -m src.replay_2027 --season 2026 --freeze    # done 7 Dec 2026: inputs fixed before settlement
    python -m src.replay_2027 --season 2026 --run-once  # once, after settlement (~12 Jan 2027)
    python -m src.replay_2027 --run-once                # 2027 season, once, after settlement (Jan 2028)

Run-once refuses if results/replay_<season>.json exists, if any contract is unsettled, or (2026) if the
frozen inputs file changed (SHA-256 in FROZEN_INPUTS).
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import warnings

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.db import INTERIM, ROOT
from src.live_state import YIELD_SERIES, build_rows, edges, fee, iowa_area, season_forecasts
from src.score_live_jan2027 import settled_outcome
from src.state_final import FROZEN, HORIZONS, fit_mean, load_panel, loso_errors, spread

ARCHIVE = ROOT / "data" / "raw" / "markets" / "kalshi"
# Seasons whose inputs (prices + model probabilities) were frozen before settlement: scored from this file.
FROZEN_INPUTS = {2026: (INTERIM / "replay_2026_inputs.csv",
                         "99ec9ef2c3952e900d6631e8cc74a2a1eeff2f560bdd498bb97ac904ea61ec2c")}
SERIES = {**YIELD_SERIES, "KXIACORN": "IOWA"}
MAX_SPREAD = 0.10                      # wider closing bid-ask = no real market that day: excluded
MONTH = {8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov"}


def report_dates(season: int) -> dict[str, pd.Timestamp]:
    """Crop Production dates Aug-Nov (same day as WASDE), from data/interim/wasde_release_dates.csv."""
    d = pd.to_datetime(pd.read_csv(INTERIM / "wasde_release_dates.csv")["release_date"])
    d = d[(d.dt.year == season) & d.dt.month.isin(MONTH)]
    return {MONTH[x.month]: x for x in d}


def contracts(season: int) -> pd.DataFrame:
    """Archived contracts of the season (settling in January of season+1)."""
    rows = []
    for series, state in SERIES.items():
        for f in glob.glob(str(ARCHIVE / series / "*" / "meta.json")):
            m = json.load(open(f, encoding="utf-8"))
            if (m.get("close_time") or "")[:4] == str(season + 1) and m.get("strike_type") == "greater":
                rows.append({"series": series, "state": state, "ticker": m["ticker"],
                             "strike": float(m["floor_strike"]), "dir": os.path.dirname(f)})
    return pd.DataFrame(rows)


def quote(contract_dir: str, day: pd.Timestamp) -> tuple[float, float]:
    """Closing yes bid/ask of the daily candle covering `day` (US Eastern), NaN if none."""
    try:
        c = pd.read_csv(os.path.join(contract_dir, "candles_1d.csv"))
    except FileNotFoundError:
        return np.nan, np.nan
    end = pd.to_datetime(c["end_period_ts"].astype(int), unit="s", utc=True).dt.tz_convert("America/New_York")
    c = c[(end - pd.Timedelta(seconds=1)).dt.date == day.date()]
    if c.empty:
        return np.nan, np.nan
    return float(c["yes_bid_close_dollars"].iloc[0]), float(c["yes_ask_close_dollars"].iloc[0])


def model(season: int):
    """Frozen model fitted once on 2000..season-1: returns (mean predictor, spread dict)."""
    train = load_panel(range(2000, season))
    mk, sk = FROZEN
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return fit_mean(train, mk), spread(loso_errors(train, mk), sk)


def replay(season: int) -> pd.DataFrame:
    st, us = season_forecasts(season)
    area = iowa_area(season)
    dates, ks = report_dates(season), contracts(season)
    print(f"season {season}: reports {', '.join(f'{h} {d:%d %b}' for h, d in dates.items())}; "
          f"{len(ks)} archived contracts; fitting frozen model (a few minutes)")
    jul = pd.read_csv(INTERIM / "wasde_july_corn_yield.csv").set_index("year")["july_wasde_yield"]
    july = float(jul[season]) if season in jul.index else None   # Aug "previous" US number (as load_panel)
    mean_fn, sig = model(season)
    out = []
    for i, h in enumerate(HORIZONS):
        if h not in dates or h not in st.columns:
            continue
        if h == "Aug" and july is None:
            print("  Aug skipped: July WASDE for this season not ingested (run src.ingest_wasde)")
            continue
        rows = build_rows(season, st[HORIZONS[: i + 1]], us[HORIZONS[: i + 1]], july).set_index("state")
        rows["mean"] = rows["y_m"] + mean_fn(rows.reset_index())
        rows["sigma"] = [sig.get((s, h), sig[("__pooled__", h)]) for s in rows.index]
        day = dates[h] + pd.Timedelta(days=1)
        acres = area.get(f"YEAR - {h.upper()} FORECAST", area.get("YEAR - JUN ACREAGE", np.nan))
        for k in ks.itertuples():
            if k.state not in rows.index:
                continue
            bid, ask = quote(k.dir, day)
            if np.isnan(bid) or np.isnan(ask):
                continue                                  # contract not listed yet that day
            r = rows.loc[k.state]
            if k.series == "KXIACORN":                    # production: yield threshold = strike / acres
                p = 1 - norm.cdf((k.strike * 1e9 / acres - r["mean"]) / r["sigma"])
            else:                                         # finals are whole bushels: final > k  <=>  >= k+1
                p = 1 - norm.cdf((k.strike + 0.5 - r["mean"]) / r["sigma"])
            out.append({"h": h, "report": dates[h].date(), "price_day": day.date(), "series": k.series,
                        "ticker": k.ticker, "strike": k.strike, "bid": bid, "ask": ask, "p_model": p,
                        "model_mean": r["mean"], "model_sigma": r["sigma"]})
    t = edges(pd.DataFrame(out))
    t["mid"] = (t.bid + t.ask) / 2
    t["valid"] = (t.ask - t.bid) <= MAX_SPREAD
    t["informative"] = t.valid & t.mid.between(0.05, 0.95)
    return t


def pnl(row) -> float:
    if row.signal == "BUY YES":
        return row.y - row.ask - fee(row.ask)
    if row.signal == "BUY NO":
        return row.bid - row.y - fee(row.bid)
    return 0.0


def score(t: pd.DataFrame, season: int, n_boot: int = 10000, seed: int = 0) -> dict:
    t = t.assign(bs_model=(t.p_model - t.y) ** 2, bs_market=(t.mid - t.y) ** 2)
    t["pnl"] = t.apply(pnl, axis=1)
    inf, nov, trades = t[t.informative], t[t.informative & (t.h == "Nov")], t[t.valid & (t.signal != "-")]
    # bootstrap over states (positions within a state share one outcome)
    g = trades.groupby("series").pnl.sum()
    rng = np.random.default_rng(seed)
    boot = [g.sample(len(g), replace=True, random_state=rng.integers(1 << 31)).sum() for _ in range(n_boot)] if len(g) else [0]
    res = {"season": season, "n_rows": len(t), "n_informative": len(inf), "n_trades": len(trades),
           "P1_brier_model": inf.bs_model.mean(), "P1_brier_market": inf.bs_market.mean(),
           "P1_pass": bool(inf.bs_model.mean() < inf.bs_market.mean()),
           "P2_pnl_sum": trades.pnl.sum(), "P2_ci95_by_state": list(np.percentile(boot, [2.5, 97.5])),
           "P2_pass": bool(trades.pnl.sum() > 0),
           "P3_nov_brier_model": nov.bs_model.mean(), "P3_nov_brier_market": nov.bs_market.mean(),
           "P3_pass": bool(nov.bs_model.mean() < nov.bs_market.mean()),
           "by_horizon": inf.groupby("h")[["bs_model", "bs_market"]].mean().round(4).to_dict(orient="index"),
           "pnl_by_series": g.round(4).to_dict()}
    res["all_pass"] = res["P1_pass"] and res["P2_pass"] and res["P3_pass"]
    return res


def frozen_inputs(season: int) -> pd.DataFrame:
    """Load the frozen replay table of a season; refuse if it changed since it was frozen."""
    path, sha = FROZEN_INPUTS[season]
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        sys.exit(f"{path.name} changed since it was frozen: refusing to score")
    return pd.read_csv(path)


def main() -> None:
    a = sys.argv
    season = int(a[a.index("--season") + 1]) if "--season" in a else 2027
    if "--freeze" in a:                                  # one-time: fix the inputs before outcomes exist
        path = INTERIM / f"replay_{season}_inputs.csv"
        if path.exists():
            sys.exit(f"{path} exists: already frozen")
        replay(season).to_csv(path, index=False)
        print(f"froze {path}\nsha256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
        return
    if "--dry-run" in a:
        t = replay(season)
        t["gap"] = (t.p_model - t.mid).abs().where(t.informative)
        t["is_signal"] = t.valid & (t.signal != "-")
        summ = t.groupby(["h", "report", "price_day"]).agg(
            contracts=("ticker", "count"), valid=("valid", "sum"), informative=("informative", "sum"),
            signals=("is_signal", "sum"), mean_abs_gap=("gap", "mean"))
        print(summ.round(3).to_string())
        print("\nDRY RUN: no outcomes used, nothing written.")
        return
    if "--run-once" not in a or season not in (2026, 2027):
        sys.exit("pass --dry-run (any season) or --run-once --season 2026|2027 (after settlement)")
    out = ROOT / "results" / f"replay_{season}.json"
    if out.exists():
        sys.exit(f"{out} exists: already scored")
    t = frozen_inputs(season) if season in FROZEN_INPUTS else replay(season)
    t["y"] = [settled_outcome(x) for x in t.ticker]
    res = score(t, season)
    res["commit"] = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
