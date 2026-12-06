"""LIVE paper comparison: frozen state final-yield model (src/state_final.py) vs Kalshi prices.

PAPER ONLY: logs model probabilities next to market quotes; places no orders.

  1. Download the current season's USDA state + national yield forecasts from Quick Stats
     (and Iowa harvested area, for the Iowa production contract).
  2. Build the latest-horizon feature rows exactly like load_panel (checked by check_builder()).
  3. Fit the frozen model on ALL past seasons (2000..season-1): ridge mean + state spread from
     leave-one-season-out errors.
  4. P(final > k) for every threshold of the Kalshi state contracts; compare with bid/ask.
     Edge after Kalshi's taker fee (about 7% x p x (1-p) per contract, rounded up to the cent).

Run:  python -m src.live_state [--season 2026] [--refresh]
Writes data/interim/live_kalshi_<season>_<date>.csv (gitignored).
"""
import json
import math
import sys
import time
import warnings
from datetime import date

import numpy as np
import pandas as pd
import requests

from src.db import INTERIM
from src.ingest_nass import RAW, _qs_get
from src.nowcast import trend_for
from src.state_final import FROZEN, FEATURES, HORIZONS, _state_trends, fit_mean, load_panel, loso_errors, spread

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
YIELD_SERIES = {"KXSDCORNYIELD": "SOUTH DAKOTA", "KXWICORNYIELD": "WISCONSIN", "KXNECORNYIELD": "NEBRASKA"}
PERIOD = {"YEAR - AUG FORECAST": "Aug", "YEAR - SEP FORECAST": "Sep", "YEAR - OCT FORECAST": "Oct",
          "YEAR - NOV FORECAST": "Nov", "YEAR - JUL FORECAST": "Jul"}


# ---- data for the live season -------------------------------------------------------------------
def _cached(name: str, params: dict, refresh: bool) -> pd.DataFrame:
    f = RAW / "nass" / f"{name}.json"
    if refresh or not f.exists():
        f.write_text(json.dumps(_qs_get(params)))
        time.sleep(0.5)
    df = pd.DataFrame(json.loads(f.read_text()))
    if df.empty:
        return df
    df = df[df["prodn_practice_desc"] == "ALL PRODUCTION PRACTICES"]
    df["value"] = pd.to_numeric(df["Value"].str.replace(",", ""), errors="coerce")
    return df


def season_forecasts(season: int, refresh: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    base = {"source_desc": "SURVEY", "commodity_desc": "CORN", "statisticcat_desc": "YIELD",
            "util_practice_desc": "GRAIN", "unit_desc": "BU / ACRE", "year": season}
    st = _cached(f"live_yield_state_{season}", {**base, "agg_level_desc": "STATE"}, refresh)
    us = _cached(f"live_yield_us_{season}", {**base, "agg_level_desc": "NATIONAL"}, refresh)
    st["h"], us["h"] = st["reference_period_desc"].map(PERIOD), us["reference_period_desc"].map(PERIOD)
    st = st.dropna(subset=["h"]).pivot_table(index="state_name", columns="h", values="value")
    us = us.dropna(subset=["h"]).set_index("h")["value"]
    return st, us


def iowa_area(season: int, refresh: bool = False) -> pd.Series:
    a = _cached(f"live_area_ia_{season}", {"source_desc": "SURVEY", "commodity_desc": "CORN",
                "statisticcat_desc": "AREA HARVESTED", "util_practice_desc": "GRAIN", "unit_desc": "ACRES",
                "agg_level_desc": "STATE", "state_alpha": "IA", "year": season}, refresh)
    return a.set_index("reference_period_desc")["value"] if len(a) else pd.Series(dtype=float)


# ---- features (must match load_panel) ----------------------------------------------------------
def build_rows(season: int, st: pd.DataFrame, us: pd.Series, us_prev_aug: float | None) -> pd.DataFrame:
    """Latest-horizon rows for `season`, same definitions as load_panel."""
    have = [h for h in HORIZONS if h in st.columns and st[h].notna().any()]
    h = have[-1]
    prev_h = have[-2] if len(have) > 1 else None
    trends = _state_trends(pd.read_csv(INTERIM / "state_final_yield.csv"), [season]).set_index("state")["trend_s"]
    finals = pd.read_csv(INTERIM / "us_final_yield.csv")
    us_prev = us.get(prev_h) if prev_h else us_prev_aug
    rows = []
    for state, r in st.iterrows():
        if pd.isna(r.get(h)) or state not in trends.index or pd.isna(r.get("Aug")):
            continue
        rows.append({"year": season, "state": state, "h": h, "y_m": r[h],
                     "dev_trend": r[h] - trends[state],
                     "rev_last": 0.0 if prev_h is None else r[h] - r[prev_h],
                     "rev_cum": r[h] - r["Aug"],
                     "us_rev_last": us[h] - us_prev if us_prev is not None else np.nan,
                     "us_dev": us[h] - trend_for(season, finals)})
    out = pd.DataFrame(rows)
    for m in ["Sep", "Oct", "Nov"]:
        out[f"m_{m}"] = float(h == m)
    return out


def check_builder(year: int = 2011) -> float:
    """Rebuild `year`'s Nov rows with build_rows from the archived data and compare with load_panel."""
    f = pd.read_csv(INTERIM / "nass_yield_forecasts.csv")
    f = f[(f["year"] == year) & (f["state"] != "OTHER STATES")]
    f["h"] = f["period"].map({**PERIOD, "YEAR": None})
    st = f[f["state"] != "US TOTAL"].dropna(subset=["h"]).pivot_table(index="state", columns="h", values="yield_bu")
    us = f[f["state"] == "US TOTAL"].dropna(subset=["h"]).set_index("h")["yield_bu"]
    mine = build_rows(year, st, us, None).set_index("state")
    ref = load_panel(range(2000, year + 1))
    ref = ref[(ref["year"] == year) & (ref["h"] == "Nov")].set_index("state")
    common = mine.index.intersection(ref.index)
    return float((mine.loc[common, FEATURES] - ref.loc[common, FEATURES]).abs().max().max())


# ---- Kalshi ------------------------------------------------------------------------------------
def kalshi_markets(series: str) -> pd.DataFrame:
    ms = requests.get(f"{KALSHI}/markets", params={"series_ticker": series, "status": "open", "limit": 200},
                      timeout=60).json()["markets"]
    f = lambda m, k: float(m.get(k) or "nan")
    return pd.DataFrame([{"series": series, "ticker": m["ticker"], "strike": f(m, "floor_strike"),
                          "bid": f(m, "yes_bid_dollars"), "ask": f(m, "yes_ask_dollars"),
                          "last": f(m, "last_price_dollars"), "volume": f(m, "volume_fp")} for m in ms])


def fee(p: float) -> float:
    return math.ceil(0.07 * p * (1 - p) * 100) / 100 if 0 < p < 1 else 0.0


def edges(t: pd.DataFrame) -> pd.DataFrame:
    t["edge_buy_yes"] = t["p_model"] - t["ask"] - t["ask"].map(fee)
    t["edge_buy_no"] = t["bid"] - t["p_model"] - t["bid"].map(fee)
    t["signal"] = np.select([t["edge_buy_yes"] > 0.02, t["edge_buy_no"] > 0.02], ["BUY YES", "BUY NO"], "-")
    return t


def main(season: int, refresh: bool) -> None:
    gap = check_builder()
    print(f"feature builder vs load_panel (2011 Nov rows): max abs diff {gap:.2e}")
    assert gap < 1e-9, "live features do not match the training features"

    st, us = season_forecasts(season, refresh)
    rows = build_rows(season, st, us, None)
    h = rows["h"].iloc[0]
    print(f"season {season}: latest USDA horizon {h}; US {h} = {us[h]}; {len(rows)} states")

    train = load_panel(range(2000, season))
    mk, sk = FROZEN
    print(f"fitting frozen {mk}+{sk} on {train['year'].min()}-{train['year'].max()} "
          f"({train['year'].nunique()} seasons; spread by leave-one-season-out: takes a few minutes)")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mu = fit_mean(train, mk)(rows)
        sig = spread(loso_errors(train, mk), sk)
    rows["mean"] = rows["y_m"] + mu
    rows["sigma"] = [sig.get((s, h), sig[("__pooled__", h)]) for s in rows["state"]]

    from scipy.stats import norm
    out = []
    for series, state in YIELD_SERIES.items():
        r = rows[rows["state"] == state]
        if r.empty:
            continue
        r = r.iloc[0]
        k = kalshi_markets(series).sort_values("strike")
        k["state"], k["usda_latest"], k["model_mean"], k["model_sigma"] = state, r["y_m"], r["mean"], r["sigma"]
        k["p_model"] = 1 - norm.cdf((k["strike"] + 0.5 - r["mean"]) / r["sigma"])   # finals: whole bu
        out.append(k)

    area = iowa_area(season, refresh)
    ia = rows[rows["state"] == "IOWA"]
    a_key = next((p for p in ["YEAR - NOV FORECAST", "YEAR - OCT FORECAST", "YEAR - SEP FORECAST",
                              "YEAR - AUG FORECAST", "YEAR - JUN ACREAGE", "YEAR"] if p in area.index), None)
    if len(ia) and a_key:
        r, acres = ia.iloc[0], float(area[a_key])
        k = kalshi_markets("KXIACORN")
        k["state"], k["usda_latest"] = "IOWA (production, bn bu)", r["y_m"] * acres / 1e9
        k["model_mean"], k["model_sigma"] = r["mean"] * acres / 1e9, r["sigma"] * acres / 1e9
        # yield-only uncertainty, acres held at USDA's latest harvested-area forecast
        k["p_model"] = 1 - norm.cdf((k["strike"] * 1e9 / acres - r["mean"]) / r["sigma"])
        k["note"] = f"acres fixed at {a_key} {acres:,.0f}"
        out.append(k)

    t = edges(pd.concat(out, ignore_index=True))
    path = INTERIM / f"live_kalshi_{season}_{date.today():%Y-%m-%d}.csv"
    t.to_csv(path, index=False)
    cols = ["state", "strike", "bid", "ask", "p_model", "edge_buy_yes", "edge_buy_no", "signal", "volume"]
    pd.set_option("display.width", 200)
    for s, g in t.groupby("state", sort=False):
        print(f"\n{s}: USDA latest {g['usda_latest'].iloc[0]:.3f} | model mean {g['model_mean'].iloc[0]:.3f}, "
              f"sd {g['model_sigma'].iloc[0]:.3f}")
        print(g[cols[1:]].round(3).to_string(index=False))
    print(f"\nsaved {path}  (PAPER ONLY; signal = edge > 2c after fee)")


if __name__ == "__main__":
    a = sys.argv
    season = int(a[a.index("--season") + 1]) if "--season" in a else date.today().year
    main(season, "--refresh" in a)
