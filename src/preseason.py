"""Third study: PRE-SEASON probability forecast of the NASS final state corn yield, before USDA's
first state forecast (the August Crop Production report).

Why       Kalshi's state-yield markets (e.g. Indiana 2027 > 205 bu) trade for months before August,
          when no USDA state number exists. The second study (src/state_final.py) starts in August;
          this one covers mid-June to early August with the first study's crop/weather features.
Target    e = F - T: final state yield minus the state's linear trend (finals 1980..y-1).
Rows      season x state x horizon; 14 weather states (cover ~90% of US corn, include the 5 Kalshi
          states). Horizons (cutoff dates, data public strictly before them): 15 Jun, 1 Jul, 15 Jul, 1 Aug.
Features  (src/features.py at each cutoff, point-in-time; nothing published on/after the cutoff)
  condition   ge (% good+excellent), ci (1-5 index), d_ge (change since the previous horizon)
  progress    plant50_day (50%-planted date), silking_pct
  drought     dsci (Drought Severity and Coverage Index)
  weather     *_anom vs the mean of EARLIER seasons (1991+): gdd/kdd season, prcp season, kdd/prcp 30 days,
              root-zone soil moisture 14 days
  STATE_CENTRED columns are centred by the state x horizon mean of the TRAINING seasons only (ratings
  and planting dates differ by state); no condition history before 2000 is needed.
Candidates  trend (e_hat = 0) | bias (mean e by horizon) | cond (OLS on centred ge + horizon dummies:
            the crop-condition baseline) | ridge (all features, standardised, lambda by inner LOSO)
            x spread pooled | state (RMS of leave-one-season-out errors, state x horizon, shrunk K = 4)
Benchmark   trend + pooled spread: what anyone gets from the yield trend alone.
Score       CRPS (bu), interval coverage; paired season-clustered t-test vs the benchmark.

Run:  python -m src.preseason --build      (features for all seasons -> data/interim/preseason_features.csv)
      python -m src.preseason              (development: leave-one-season-out on 2000-2011 ONLY)
"""
import sys
import warnings

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.model_selection import GridSearchCV, LeaveOneGroupOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.db import INTERIM
from src.features import FIRST_YEAR, STATES, features_for_report, load_tables, season_day
from src.models import ALPHAS
from src.nowcast import TRAIN, assert_train
from src.state_final import K_SHRINK, KALSHI_STATES, _state_trends, crps_normal

HORIZONS = {"Jun15": "06-15", "Jul1": "07-01", "Jul15": "07-15", "Aug1": "08-01"}
PREV = {"Jun15": "06-01", "Jul1": "06-15", "Jul15": "07-01", "Aug1": "07-15"}   # for the d_ features
STATE_CENTRED = ["ge", "ci", "plant50_day", "silking_pct", "dsci"]
WEATHER = ["gdd_season_anom", "kdd_season_anom", "prcp_season_anom", "kdd_30d_anom", "prcp_30d_anom",
           "sm_rz_14d_anom"]
DUMMIES = ["h_Jul1", "h_Jul15", "h_Aug1"]
RIDGE_X = [c + "_c" for c in STATE_CENTRED] + ["d_ge"] + WEATHER + DUMMIES
COND_X = ["ge_c"] + DUMMIES
OUT = INTERIM / "preseason_features.csv"


# ---- features ------------------------------------------------------------------------------------
def plant50(prog: pd.DataFrame, year: int, cutoff) -> dict:
    """{state: season day when 50% was planted}, interpolated between weekly reports, public data only."""
    p = prog[(prog["year"] == year) & (prog["stage"] == "PLANTED") & (prog["available_date"] < cutoff)]
    out = {}
    for st, g in p.groupby("state"):
        g = g.sort_values("week_ending")
        hit = g[g["pct"] >= 50]
        if not len(hit):
            continue
        k = g.index.get_loc(hit.index[0])
        d1, p1 = hit["week_ending"].iloc[0], hit["pct"].iloc[0]
        if k > 0:
            d0, p0 = g["week_ending"].iloc[k - 1], g["pct"].iloc[k - 1]
            d1 = d0 + (d1 - d0) * (50 - p0) / max(p1 - p0, 1e-9)
        out[st] = season_day(d1, year)
    return out


def build(years=range(FIRST_YEAR, 2026)) -> pd.DataFrame:
    t = load_tables()
    rows = []
    for y in years:
        for h, md in HORIZONS.items():
            rep = pd.Series({"year": y, "month": h, "report_date": pd.Timestamp(f"{y}-{md}"),
                             "prev_cutoff": pd.Timestamp(f"{y}-{PREV[h]}")})
            st, _ = features_for_report(t, rep)
            p50 = plant50(t["progress"], y, rep["report_date"])
            st["plant50_day"] = st["state"].map(p50)
            rows.append(st.rename(columns={"month": "h"}))
        print(f"  features {y}", flush=True)
    f = pd.concat(rows, ignore_index=True)
    keep = ["year", "h", "report_date", "state", "ge", "ci", "d_ge", "plant50_day", "silking_pct", "dsci"] + WEATHER
    return f[keep]


def load_panel(years) -> pd.DataFrame:
    """Features + target for `years` (callers guard the years: development passes TRAIN only)."""
    f = pd.read_csv(OUT)
    f = f[f["year"].isin(years) & f["state"].isin(STATES)]
    fin = pd.read_csv(INTERIM / "state_final_yield.csv")
    f = f.merge(fin.rename(columns={"yield_bu": "final"}), on=["year", "state"])
    f = f.merge(_state_trends(fin, years), on=["state", "year"])
    f["e"] = f["final"] - f["trend_s"]
    for d in DUMMIES:
        f[d] = (f["h"] == d[2:]).astype(float)
    return f.sort_values(["year", "state", "h"]).reset_index(drop=True)


# ---- models --------------------------------------------------------------------------------------
def centre(train: pd.DataFrame, test: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Centre STATE_CENTRED columns by the state x horizon mean of `train` (fallback: horizon mean);
    remaining gaps (e.g. silking not started) -> 0 = 'average'."""
    out = []
    for df in (train, test):
        df = df.copy()
        for c in STATE_CENTRED:
            m = train.groupby(["state", "h"])[c].mean()
            mh = train.groupby("h")[c].mean()
            ref = [m.get((s, h), mh.get(h, np.nan)) for s, h in zip(df["state"], df["h"])]
            df[c + "_c"] = df[c] - np.asarray(ref, dtype=float)
        df[RIDGE_X] = df[RIDGE_X].fillna(0.0)
        out.append(df)
    return out[0], out[1]


def fit_mean(train: pd.DataFrame, kind: str):
    """Returns predict(test) -> e_hat. Centring is refitted on `train` inside, so no test info leaks."""
    if kind == "trend":
        return lambda X: np.zeros(len(X))
    if kind == "bias":
        mu = train.groupby("h")["e"].mean()
        return lambda X: X["h"].map(mu).fillna(0.0).to_numpy()
    tr, _ = centre(train, train.iloc[:0])
    if kind == "cond":
        m = LinearRegression().fit(tr[COND_X], tr["e"])
        return lambda X: m.predict(centre(train, X)[1][COND_X])
    pipe = Pipeline([("scale", StandardScaler()), ("model", Ridge())])
    s = GridSearchCV(pipe, {"model__alpha": ALPHAS["ridge"]}, cv=LeaveOneGroupOut(),
                     scoring="neg_mean_squared_error")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        s.fit(tr[RIDGE_X], tr["e"], groups=tr["year"])
    fit_mean.last = s                                     # for inspecting coefficients in development
    return lambda X: s.predict(centre(train, X)[1][RIDGE_X])


def loso_errors(train: pd.DataFrame, kind: str) -> pd.DataFrame:
    out = []
    for held in train["year"].unique():
        tr, te = train[train["year"] != held], train[train["year"] == held]
        out.append(te[["year", "state", "h"]].assign(err=te["e"].to_numpy() - fit_mean(tr, kind)(te)))
    return pd.concat(out, ignore_index=True)


def spread(err: pd.DataFrame, kind: str, k: float = K_SHRINK) -> dict:
    pooled = err.groupby("h")["err"].apply(lambda x: float(np.sqrt(np.mean(x ** 2)))).to_dict()
    out = {("__pooled__", h): s for h, s in pooled.items()}
    if kind == "state":
        for (st, h), g in err.groupby(["state", "h"]):
            n = len(g)
            out[(st, h)] = float(np.sqrt((n * np.mean(g["err"] ** 2) + k * pooled[h] ** 2) / (n + k)))
    return out


def forecast_many(train: pd.DataFrame, test: pd.DataFrame, candidates) -> list[pd.DataFrame]:
    out, cache = [], {}
    for mk, sk in candidates:
        if mk not in cache:
            cache[mk] = (fit_mean(train, mk)(test), loso_errors(train, mk))
        mu, err = cache[mk]
        sig = spread(err, sk)
        s = [sig.get((st, h), sig[("__pooled__", h)]) for st, h in zip(test["state"], test["h"])]
        out.append(test[["year", "state", "h", "trend_s", "final", "e"]].assign(
            mean=test["trend_s"].to_numpy() + mu, sigma=s, model=f"{mk}+{sk}"))
    return out


# ---- FROZEN SPEC (7 Dec 2026, chosen on 2000-2011 only; see README "Third study") -----------------
# Aug1 dev: CRPS 6.328 vs 8.266 (-23.4%), clustered t -3.91, 11/12 seasons; cov80 0.80.
# vs cond+state: lower at every horizon (Aug1 -3.6%) but not significant (t -0.55): secondary comparison.
FROZEN = ("ridge", "state")
FROZEN_NAME = "ridge+state"
PRIMARY_H = "Aug1"

# ---- development ---------------------------------------------------------------------------------
CANDIDATES =[("trend", "pooled"), ("trend", "state"), ("bias", "pooled"), ("cond", "pooled"),
              ("cond", "state"), ("ridge", "pooled"), ("ridge", "state")]
BENCHMARK = "trend+pooled"


def paired(p: pd.DataFrame, model: str, bench: str = BENCHMARK) -> dict:
    """Mean CRPS difference model - benchmark, t-stat clustered by season (n = seasons)."""
    a = p[p["model"] == model].set_index(["year", "state", "h"])["crps"]
    b = p[p["model"] == bench].set_index(["year", "state", "h"])["crps"]
    d = (a - b).dropna()
    by = d.groupby(level="year").mean()
    t = by.mean() / (by.std(ddof=1) / np.sqrt(len(by))) if len(by) > 1 else np.nan
    return {"diff": d.mean(), "pct": 100 * d.mean() / b.loc[d.index].mean(), "t": t,
            "seasons_better": int((by < 0).sum()), "n_seasons": len(by)}


def develop() -> pd.DataFrame:
    d = assert_train(load_panel(TRAIN))
    out = []
    for held in TRAIN:
        tr, te = d[d["year"] != held], d[d["year"] == held]
        out += forecast_many(tr, te, CANDIDATES)
        print(f"  held out {held}", flush=True)
    p = pd.concat(out, ignore_index=True)
    p["crps"] = crps_normal(p["final"], p["mean"], p["sigma"])
    return p


def report(p: pd.DataFrame) -> None:
    z = (p["final"] - p["mean"]) / p["sigma"]
    p = p.assign(cov80=(z.abs() <= 1.2816).astype(float), cov50=(z.abs() <= 0.6745).astype(float))
    pd.set_option("display.width", 200)
    print("\nCRPS by horizon (bu; lower is better), development 2000-2011, leave-one-season-out:")
    print(p.pivot_table(index="model", columns="h", values="crps", aggfunc="mean")[list(HORIZONS)].round(3))
    print("\n80% interval coverage by horizon:")
    print(p.pivot_table(index="model", columns="h", values="cov80", aggfunc="mean")[list(HORIZONS)].round(2))
    rows = []
    for m in p["model"].unique():
        if m == BENCHMARK:
            continue
        for h in HORIZONS:
            r = paired(p[p["h"] == h], m)
            rows.append({"model": m, "h": h, **{k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()}})
        r = paired(p[p["state"].isin(KALSHI_STATES)], m)
        rows.append({"model": m, "h": "all, Kalshi states", **{k: round(v, 3) if isinstance(v, float) else v
                                                               for k, v in r.items()}})
    print("\nPaired CRPS vs trend+pooled (negative = better; t clustered by season):")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    if "--build" in sys.argv:
        f = build()
        f.to_csv(OUT, index=False)
        print(f"saved {OUT}: {f.shape}; missing share by column:\n{f.isna().mean().round(2).to_string()}")
    else:
        p = develop()
        p.to_csv(INTERIM / "preseason_dev_predictions.csv", index=False)   # TRAIN seasons only
        report(p)
        print("\nLadder check, ridge+state vs cond+state (negative = ridge better):")
        for h in HORIZONS:
            print(f"  {h:6}", {k: round(v, 3) if isinstance(v, float) else v
                               for k, v in paired(p[p['h'] == h], "ridge+state", "cond+state").items()})
        d = assert_train(load_panel(TRAIN))
        fit_mean(d, "ridge")
        s = fit_mean.last
        coef = pd.Series(s.best_estimator_["model"].coef_, index=RIDGE_X).sort_values()
        print(f"\nRidge on all 2000-2011 (standardised coefficients, bu per 1 sd; alpha {s.best_params_['model__alpha']}):")
        print(coef.round(2).to_string())
