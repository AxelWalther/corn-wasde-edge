"""THE FROZEN MODEL (spec fixed 5 Dec 2026, before any 2012-2025 run). Do not edit after the test.

  Revision model  national Lasso on FROZEN_FEATURES; Pipeline(median impute, standardise, Lasso);
                  lambda chosen on the grid ALPHAS['lasso'] by leave-one-season-out CV on the
                  training seasons of each refit (squared loss).
  November        r_hat = 0 (no change): every model was worse than no change on 2000-2011.
  Refit           expanding window: the forecast for season y is fitted on all seasons < y.
  Trade           long 1 Dec contract if r_hat < 0 (cut), short if r_hat > 0, flat if 0.

The same functions serve the development check (train seasons) and the one-time test.
"""
import duckdb
import numpy as np
import pandas as pd

from src.db import DB
from src.models import CONTEXT, LEVEL, NEW, design, make_search

FROZEN_FEATURES = NEW + LEVEL + CONTEXT          # surface pressure dropped (Lasso kept it 0/12)
NO_CHANGE_MONTHS = {"Nov"}
MIN_TRAIN_SEASONS = 4                            # the first refits need some history


def load_national(years: range) -> pd.DataFrame:
    """Target + US features for the given seasons (no train guard: callers decide)."""
    con = duckdb.connect(str(DB), read_only=True)
    tgt = con.execute("SELECT year, month, month_num, report_date, yield_bu, prev_yield_bu, r "
                      "FROM target WHERE year BETWEEN ? AND ?", [years[0], years[-1]]).df()
    feats = con.execute("SELECT * FROM features_us WHERE year BETWEEN ? AND ?",
                        [years[0], years[-1]]).df()
    con.close()
    d = tgt.merge(feats.drop(columns=["report_date", "state"]), on=["year", "month"])
    return design(d.sort_values(["year", "month_num"]).reset_index(drop=True))


def fit(train: pd.DataFrame):
    """Frozen model fitted on `train` (lambda by inner leave-one-season-out)."""
    return make_search("lasso").fit(train[FROZEN_FEATURES], train["r"], groups=train["year"])


def predict(model, rows: pd.DataFrame) -> np.ndarray:
    r_hat = model.predict(rows[FROZEN_FEATURES])
    return np.where(rows["month"].isin(NO_CHANGE_MONTHS), 0.0, r_hat)


def expanding_predictions(d: pd.DataFrame, years: range) -> pd.DataFrame:
    """For each season y in `years`: fit on seasons < y present in d, predict season y."""
    out = []
    for y in years:
        tr, te = d[d["year"] < y], d[d["year"] == y]
        if tr["year"].nunique() < MIN_TRAIN_SEASONS or te.empty:
            continue
        m = fit(tr)
        out.append(te[["year", "month", "month_num", "report_date", "yield_bu", "prev_yield_bu", "r"]]
                   .assign(r_hat=predict(m, te), alpha=m.best_params_["model__alpha"]))
    p = pd.concat(out, ignore_index=True)
    p["y_hat"] = p["prev_yield_bu"] + p["r_hat"]
    p["model"] = "frozen_lasso"
    return p
