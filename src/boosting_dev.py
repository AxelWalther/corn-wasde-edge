"""Development comparison (2000-2011 ONLY): gradient-boosted trees vs the frozen A1 Ridge.

Question: does a boosted-tree mean beat Ridge for the pre-season state yield (Part A1)? Everything else
is identical to A1's development (src/preseason.py): same panel and centred features, same normal spread
from out-of-sample errors shrunk by state (K = 4), same leave-one-season-out evaluation and CRPS.

Boosting = many shallow regression trees fitted one after another, each to the errors of the sum so far,
minimising squared error (scikit-learn's HistGradientBoostingRegressor, the LightGBM algorithm).
Regularisation: tree depth, leaf size, learning rate and number of trees, chosen by inner
leave-one-season-out CV (the same role as Ridge's lambda).

This is a DEVELOPMENT result only: the 2012-2025 test set is not touched (it has already been used once).
The frozen model does not change. If boosting won here, the only valid test would be future seasons,
pre-registered first.

Run:  python -m src.boosting_dev          (~20-40 min; writes data/interim/boosting_dev_predictions.csv)
"""
import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GridSearchCV, LeaveOneGroupOut

from src.db import INTERIM
from src.nowcast import TRAIN, assert_train
from src.preseason import (HORIZONS, RIDGE_X, centre, crps_normal, fit_mean, load_panel, paired, spread)

GRID = {"max_depth": [2, 3], "min_samples_leaf": [20, 40], "learning_rate": [0.05],
        "max_iter": [100, 300]}
MODELS = ["trend", "cond", "ridge", "boost"]


def fit_boost(train: pd.DataFrame):
    """Boosted-tree mean on the same centred features as Ridge; settings by inner leave-one-season-out."""
    tr, _ = centre(train, train.iloc[:0])
    s = GridSearchCV(HistGradientBoostingRegressor(random_state=0, early_stopping=False), GRID,
                     cv=LeaveOneGroupOut(), scoring="neg_mean_squared_error")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        s.fit(tr[RIDGE_X], tr["e"], groups=tr["year"])
    fit_boost.last = s
    return lambda X: s.predict(centre(train, X)[1][RIDGE_X])


def fitter(kind: str):
    return fit_boost if kind == "boost" else (lambda tr: fit_mean(tr, kind))


def loso_errors(train: pd.DataFrame, kind: str) -> pd.DataFrame:
    out = []
    for held in train["year"].unique():
        tr, te = train[train["year"] != held], train[train["year"] == held]
        out.append(te[["year", "state", "h"]].assign(err=te["e"].to_numpy() - fitter(kind)(tr)(te)))
    return pd.concat(out, ignore_index=True)


def develop() -> pd.DataFrame:
    d = assert_train(load_panel(TRAIN))
    out = []
    for held in TRAIN:
        tr, te = d[d["year"] != held], d[d["year"] == held]
        for kind in MODELS:
            mu = fitter(kind)(tr)(te)
            sk = "pooled" if kind == "trend" else "state"
            sig = spread(loso_errors(tr, kind), sk)
            s = [sig.get((st, h), sig[("__pooled__", h)]) for st, h in zip(te["state"], te["h"])]
            out.append(te[["year", "state", "h", "trend_s", "final", "e"]].assign(
                mean=te["trend_s"].to_numpy() + mu, sigma=s, model=f"{kind}+{sk}"))
        print(f"  held out {held}", flush=True)
    p = pd.concat(out, ignore_index=True)
    p["crps"] = crps_normal(p["final"], p["mean"], p["sigma"])
    return p


def report(p: pd.DataFrame) -> None:
    pd.set_option("display.width", 200)
    z = (p["final"] - p["mean"]) / p["sigma"]
    p = p.assign(cov80=(z.abs() <= 1.2816).astype(float))
    print("\nCRPS by horizon (bu; lower is better), development 2000-2011, leave-one-season-out:")
    print(p.pivot_table(index="model", columns="h", values="crps", aggfunc="mean")[list(HORIZONS)].round(3))
    print("\n80% interval coverage:")
    print(p.pivot_table(index="model", columns="h", values="cov80", aggfunc="mean")[list(HORIZONS)].round(2))
    rows = []
    for h in HORIZONS:
        q = p[p["h"] == h]
        for m, b in [("boost+state", "ridge+state"), ("boost+state", "trend+pooled"), ("ridge+state", "trend+pooled")]:
            r = paired(q, m, b)
            rows.append({"h": h, "model": m, "vs": b, **{k: round(v, 3) if isinstance(v, float) else v
                                                         for k, v in r.items()}})
    print("\nPaired CRPS (negative = first model better; t clustered by season):")
    print(pd.DataFrame(rows).to_string(index=False))

    a = p[p["h"] == "Aug1"]
    print("\n1 Aug, CRPS by season (boosting vs Ridge vs trend):")
    print(a.pivot_table(index="year", columns="model", values="crps")[["boost+state", "ridge+state", "trend+pooled"]]
          .round(2).to_string())
    worst = a[a["model"] == "trend+pooled"].nsmallest(10, "e")[["year", "state", "e"]]
    pred = a.pivot_table(index=["year", "state"], columns="model", values="mean").reset_index()
    w = worst.merge(pred, on=["year", "state"])
    w["boost_e_hat"] = w["boost+state"] - (w["trend+pooled"])
    w["ridge_e_hat"] = w["ridge+state"] - (w["trend+pooled"])
    print("\n1 Aug, the 10 worst shortfalls vs trend (bu): actual vs predicted shortfall")
    print(w[["year", "state", "e", "ridge_e_hat", "boost_e_hat"]].round(1).to_string(index=False))


if __name__ == "__main__":
    p = develop()
    p.to_csv(INTERIM / "boosting_dev_predictions.csv", index=False)       # TRAIN seasons only
    report(p)
    d = assert_train(load_panel(TRAIN))
    fit_boost(d)
    print(f"\nBoosting settings chosen on all 2000-2011: {fit_boost.last.best_params_}")
