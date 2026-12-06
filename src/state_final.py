"""Second study: probability forecast of the NASS FINAL state corn yield (what Kalshi's state
yield markets settle on), from USDA's latest state forecast.

Question  After USDA's Crop Production report m (Aug-Nov), what is the distribution of the state's
          final yield F (published in the January Crop Production Annual)?
Target    e = F - Y_m, the remaining revision; Y_m = USDA's latest state forecast (public at report m).
Rows      one per (season, state, horizon m); ~34 states with Aug-Nov forecasts. All states of a
          season share one weather year, so every CV split holds out WHOLE seasons.

Information set at horizon m (all public at report m; nothing later):
  dev_trend   Y_m - state trend (linear on the state's finals 1980..y-1)
  rev_last    Y_m - USDA's previous state forecast (Aug: 0, no earlier state number)
  rev_cum     Y_m - the August state forecast (Aug: 0)
  us_rev_last USDA's national revision at report m (Aug: vs the July WASDE)
  us_dev      USDA's national number - national trend
  m_Sep, m_Oct, m_Nov  horizon dummies

Candidate means       no_change (e_hat = 0) | bias (mean e by horizon) | ridge (pooled panel, the
                      features above, standardised, lambda by inner leave-one-season-out)
Candidate spreads     pooled (RMS error by horizon) | state (RMS by state x horizon, shrunk toward the
                      horizon RMS with K = 4 pseudo-seasons)
The spread always comes from OUT-OF-SAMPLE errors inside the training seasons (leave-one-season-
out there), never from the season being forecast.
Benchmark             no_change mean + pooled spread (what a trader gets for free from USDA's number).
Score                 CRPS (bu; the probabilistic MAE), interval coverage, Brier for "final above
                      USDA's latest number".

Run:  python -m src.state_final           (development: leave-one-season-out on 2000-2011 only)
"""
import warnings

import duckdb
import numpy as np
import pandas as pd
from scipy.stats import norm

from src.db import INTERIM
from src.models import ALPHAS
from src.nowcast import TRAIN, assert_train, trend_for
from sklearn.linear_model import Ridge
from sklearn.model_selection import GridSearchCV, LeaveOneGroupOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

HORIZONS = ["Aug", "Sep", "Oct", "Nov"]
FEATURES = ["dev_trend", "rev_last", "rev_cum", "us_rev_last", "us_dev", "m_Sep", "m_Oct", "m_Nov"]
K_SHRINK = 4
KALSHI_STATES = ["NEBRASKA", "SOUTH DAKOTA", "WISCONSIN", "IOWA", "INDIANA"]
PERIOD = {"YEAR - AUG FORECAST": "Aug", "YEAR - SEP FORECAST": "Sep", "YEAR - OCT FORECAST": "Oct",
          "YEAR - NOV FORECAST": "Nov", "YEAR": "final"}


# ---- data --------------------------------------------------------------------------------------
def _state_trends(fin: pd.DataFrame, years) -> pd.DataFrame:
    rows = []
    for st, f in fin.groupby("state"):
        for y in years:
            past = f[(f["year"] >= 1980) & (f["year"] < y)]
            if len(past) >= 10:
                b, a = np.polyfit(past["year"], past["yield_bu"], 1)
                rows.append({"state": st, "year": y, "trend_s": a + b * y})
    return pd.DataFrame(rows)


def load_panel(years) -> pd.DataFrame:
    """One row per (season, state, horizon) with target e and features. Callers guard the years."""
    f = pd.read_csv(INTERIM / "nass_yield_forecasts.csv")
    f = f[f["year"].isin(years) & (f["state"] != "OTHER STATES")]
    f["h"] = f["period"].map(PERIOD)
    w = f.pivot_table(index=["year", "state"], columns="h", values="yield_bu").reset_index()
    w = w.dropna(subset=["Aug", "final"])
    fin = pd.read_csv(INTERIM / "state_final_yield.csv")
    w = w.merge(_state_trends(fin, years), on=["state", "year"])

    from src.db import DB
    con = duckdb.connect(str(DB), read_only=True)
    tgt = con.execute("SELECT year, month, yield_bu, prev_yield_bu FROM target").df()
    con.close()
    finals = pd.read_csv(INTERIM / "us_final_yield.csv")
    tgt["us_rev_last"] = tgt["yield_bu"] - tgt["prev_yield_bu"]
    tgt["us_dev"] = tgt["yield_bu"] - tgt["year"].map({y: trend_for(y, finals) for y in tgt["year"].unique()})

    rows = []
    for _, r in w.iterrows():
        prev, seen = None, []
        for h in HORIZONS:
            if pd.isna(r.get(h)):          # e.g. no October report (2013, 2025): skip that horizon
                continue
            y_m = r[h]
            rows.append({"year": int(r["year"]), "state": r["state"], "h": h, "y_m": y_m, "final": r["final"],
                         "e": r["final"] - y_m, "dev_trend": y_m - r["trend_s"],
                         "rev_last": 0.0 if prev is None else y_m - prev, "rev_cum": y_m - r["Aug"]})
            prev = y_m
    p = pd.DataFrame(rows).merge(tgt[["year", "month", "us_rev_last", "us_dev"]]
                                 .rename(columns={"month": "h"}), on=["year", "h"], how="left")
    for m in ["Sep", "Oct", "Nov"]:
        p[f"m_{m}"] = (p["h"] == m).astype(float)
    return p.sort_values(["year", "state", "h"]).reset_index(drop=True)


# ---- mean models -------------------------------------------------------------------------------
def fit_mean(train: pd.DataFrame, kind: str):
    if kind == "no_change":
        return lambda X: np.zeros(len(X))
    if kind == "bias":
        mu = train.groupby("h")["e"].mean()
        return lambda X: X["h"].map(mu).fillna(0.0).to_numpy()
    pipe = Pipeline([("scale", StandardScaler()), ("model", Ridge())])
    s = GridSearchCV(pipe, {"model__alpha": ALPHAS["ridge"]}, cv=LeaveOneGroupOut(),
                     scoring="neg_mean_squared_error")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        s.fit(train[FEATURES], train["e"], groups=train["year"])
    return lambda X: s.predict(X[FEATURES])


def loso_errors(train: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Out-of-sample errors of a mean model, leave-one-season-out WITHIN `train`."""
    out = []
    for held in train["year"].unique():
        tr, te = train[train["year"] != held], train[train["year"] == held]
        out.append(te[["year", "state", "h"]].assign(err=te["e"].to_numpy() - fit_mean(tr, kind)(te)))
    return pd.concat(out, ignore_index=True)


def spread(err: pd.DataFrame, kind: str, k: float = K_SHRINK) -> dict:
    """{(state, h): sigma} with a '__pooled__' fallback per horizon."""
    pooled = err.groupby("h")["err"].apply(lambda x: float(np.sqrt(np.mean(x ** 2)))).to_dict()
    out = {("__pooled__", h): s for h, s in pooled.items()}
    if kind == "state":
        for (st, h), g in err.groupby(["state", "h"]):
            n = len(g)
            out[(st, h)] = float(np.sqrt((n * np.mean(g["err"] ** 2) + k * pooled[h] ** 2) / (n + k)))
    return out


def forecast_many(train: pd.DataFrame, test: pd.DataFrame, candidates) -> list[pd.DataFrame]:
    """Predictive N(mean, sigma) of the final yield for `test`, using `train` only, for each
    (mean_kind, spread_kind). Each mean model is fitted, and its errors computed, once."""
    out, cache = [], {}
    for mk, sk in candidates:
        if mk not in cache:
            cache[mk] = (fit_mean(train, mk)(test), loso_errors(train, mk))
        mu, err = cache[mk]
        sig = spread(err, sk)
        s = [sig.get((st, h), sig[("__pooled__", h)]) for st, h in zip(test["state"], test["h"])]
        out.append(test[["year", "state", "h", "y_m", "final", "e"]].assign(
            mean=test["y_m"].to_numpy() + mu, sigma=s, model=f"{mk}+{sk}"))
    return out


def forecast(train: pd.DataFrame, test: pd.DataFrame, mean_kind: str, spread_kind: str) -> pd.DataFrame:
    return forecast_many(train, test, [(mean_kind, spread_kind)])[0]


# ---- scores ------------------------------------------------------------------------------------
def crps_normal(y, mean, sigma):
    z = (np.asarray(y) - mean) / sigma
    return sigma * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / np.sqrt(np.pi))


def prob_above(k, mean, sigma, half=0.5):
    """P(published final > k). State finals are printed in whole bushels (half = 0.5)."""
    return 1 - norm.cdf((np.asarray(k) + half - mean) / sigma)


def score(p: pd.DataFrame) -> pd.Series:
    z = (p["final"] - p["mean"]) / p["sigma"]
    up = (p["final"] > p["y_m"]).astype(float)
    return pd.Series({
        "n": len(p), "crps": crps_normal(p["final"], p["mean"], p["sigma"]).mean(),
        "mae": (p["final"] - p["mean"]).abs().mean(),
        "cov50": (z.abs() <= norm.ppf(0.75)).mean(), "cov80": (z.abs() <= norm.ppf(0.90)).mean(),
        "cov90": (z.abs() <= norm.ppf(0.95)).mean(),
        "brier_up": np.mean((prob_above(p["y_m"], p["mean"], p["sigma"]) - up) ** 2),
    })


# ---- FROZEN SPEC (6 Dec 2026, chosen on 2000-2011 only; see README "Second study") ---------------
FROZEN = ("ridge", "state")          # Nov dev: CRPS 3.069 vs 3.220, clustered t -3.42, 9/12 seasons
BENCHMARK = ("no_change", "pooled")

CANDIDATES = [("no_change", "pooled"), ("no_change", "state"), ("bias", "pooled"), ("bias", "state"),
              ("ridge", "pooled"), ("ridge", "state")]


def develop() -> pd.DataFrame:
    d = assert_train(load_panel(TRAIN))
    out = []
    for held in TRAIN:
        tr, te = d[d["year"] != held], d[d["year"] == held]
        out += forecast_many(tr, te, CANDIDATES)
        print(f"  held out {held}", flush=True)
    return pd.concat(out, ignore_index=True)


if __name__ == "__main__":
    d = assert_train(load_panel(TRAIN))
    print(f"DEVELOPMENT, train seasons {TRAIN[0]}-{TRAIN[-1]}: {len(d)} rows, {d['state'].nunique()} states")
    print(d.groupby("h")["e"].agg(["count", "mean", lambda x: np.sqrt(np.mean(x ** 2))])
          .rename(columns={"<lambda_0>": "rms"}).loc[HORIZONS].round(2).to_string())
    p = develop()
    p.to_csv(INTERIM / "state_final_dev_predictions.csv", index=False)
    pd.set_option("display.width", 200)
    print("\nALL HORIZONS\n", p.groupby("model").apply(score, include_groups=False).round(3).to_string())
    print("\nNOV HORIZON (primary)\n", p[p["h"] == "Nov"].groupby("model").apply(score, include_groups=False).round(3).to_string())
    print("\nCRPS by horizon\n", p.groupby(["model", "h"]).apply(lambda g: crps_normal(g["final"], g["mean"], g["sigma"]).mean(),
                                                                include_groups=False).unstack()[HORIZONS].round(3).to_string())
    k = p[p["state"].isin(KALSHI_STATES) & (p["h"] == "Nov")]
    print("\nNOV, KALSHI STATES\n", k.groupby("model").apply(score, include_groups=False).round(3).to_string())
