"""Ridge and Lasso for the national revision, on TRAIN seasons (2000-2011) only.

Target: r = USDA's revision at report (y, m). 48 reports from 12 seasons, ~25 features, so
regularisation is not optional: OLS on 25 features with 48 rows would fit noise.

  Ridge  min_b  sum (r - Xb)^2 + lambda * sum b_j^2   shrinks all coefficients toward 0
  Lasso  min_b  sum (r - Xb)^2 / (2n) + lambda * sum |b_j|   sets some exactly to 0 (selection)

Both are empirical-risk minimisation with squared loss plus a penalty; lambda trades bias for
variance. Features are standardised INSIDE a Pipeline (so the penalty treats them equally and the
scaler never sees the held-out season), and lambda is chosen by an INNER leave-one-season-out CV
on the training folds only: nested CV, so the reported score is not tuned on its own test data.

Run:  python -m src.models
"""
import warnings

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Lasso, Ridge
from sklearn.model_selection import GridSearchCV, LeaveOneGroupOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.db import INTERIM
from src.nowcast import assert_train, load_train, scores, trend_for

warnings.filterwarnings("ignore", category=ConvergenceWarning)

# What is NEW since USDA's previous number (the revision should mostly react to this) ...
NEW = ["d_ge", "d_ci", "d_dsci", "kdd_new_anom", "gdd_new_anom", "prcp_new_anom"]
# ... and the state of the crop at the cutoff (USDA may still be catching up with it).
LEVEL = ["ge", "ci", "pct_d2", "dsci", "kdd_season_anom", "gdd_season_anom", "prcp_season_anom",
         "vpd_season_anom", "kdd_30d_anom", "prcp_30d_anom", "sm_rz_14d_anom", "kdd_silk_anom",
         "dented_pct", "mature_pct", "cond_age_days"]
TEST_FEATURES = ["sp_30d_anom"]           # surface pressure: kept only if Lasso keeps it
CONTEXT = ["prev_dev", "m_Sep", "m_Oct", "m_Nov"]
FEATURES = NEW + LEVEL + TEST_FEATURES + CONTEXT

ALPHAS = {"ridge": np.logspace(-2, 4, 40), "lasso": np.logspace(-3, 1, 40)}


def design(df: pd.DataFrame) -> pd.DataFrame:
    """Add context features. prev_dev = USDA's previous number minus the past-only trend: how far
    USDA already is from 'normal'. With ge, a linear model can learn 'condition says higher than
    USDA does -> raise'."""
    finals = pd.read_csv(INTERIM / "us_final_yield.csv")
    d = df.copy()
    d["prev_dev"] = d["prev_yield_bu"] - d["year"].map({y: trend_for(y, finals) for y in d["year"].unique()})
    for m in ["Sep", "Oct", "Nov"]:
        d[f"m_{m}"] = (d["month"] == m).astype(float)
    return d


def make_search(kind: str) -> GridSearchCV:
    model = Ridge() if kind == "ridge" else Lasso(max_iter=50_000)
    pipe = Pipeline([("impute", SimpleImputer(strategy="median")),   # safety net for test-time gaps
                     ("scale", StandardScaler()), ("model", model)])
    # Inner CV: leave one season out among the training seasons; squared loss (same as the fit).
    return GridSearchCV(pipe, {"model__alpha": ALPHAS[kind]}, cv=LeaveOneGroupOut(),
                        scoring="neg_mean_squared_error")


def nested_loso(d: pd.DataFrame, kind: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Outer leave-one-season-out. Returns predictions and per-fold coefficients + chosen alpha."""
    preds, coefs = [], []
    for held in d["year"].unique():
        tr, te = d[d["year"] != held], d[d["year"] == held]
        s = make_search(kind).fit(tr[FEATURES], tr["r"], groups=tr["year"])
        te = te[["year", "month", "month_num", "yield_bu", "prev_yield_bu", "r"]].copy()
        te["r_hat"] = s.predict(d.loc[te.index, FEATURES])
        te["y_hat"] = te["prev_yield_bu"] + te["r_hat"]
        te["model"] = kind
        preds.append(te)
        b = s.best_estimator_.named_steps["model"].coef_
        coefs.append(pd.Series(b, index=FEATURES).rename(held))
        coefs[-1]["alpha"] = s.best_params_["model__alpha"]
    return pd.concat(preds, ignore_index=True), pd.DataFrame(coefs)


def b_delta_preds(d: pd.DataFrame) -> pd.DataFrame:
    """B_delta (the pre-registered condition baseline) and no_change, same folds, for the table."""
    out = []
    for held in d["year"].unique():
        tr, te = d[d["year"] != held], d[d["year"] == held]
        b, a = np.polyfit(tr["d_ge"], tr["r"], 1)
        base = te[["year", "month", "month_num", "yield_bu", "prev_yield_bu", "r"]]
        out.append(base.assign(model="B_delta", r_hat=a + b * te["d_ge"]))
        out.append(base.assign(model="no_change", r_hat=0.0))
    p = pd.concat(out, ignore_index=True)
    p["y_hat"] = p["prev_yield_bu"] + p["r_hat"]
    return p


def selection_table(coef_lasso: pd.DataFrame, coef_ridge: pd.DataFrame) -> pd.DataFrame:
    """Per feature: how often Lasso kept it across the 12 outer folds, and mean standardised coefs."""
    l, r = coef_lasso[FEATURES], coef_ridge[FEATURES]
    t = pd.DataFrame({"lasso_kept": (l.abs() > 1e-8).sum(), "lasso_mean_coef": l.mean(),
                      "ridge_mean_coef": r.mean()})
    t["group"] = ["new" if f in NEW else "level" if f in LEVEL else
                  "test" if f in TEST_FEATURES else "context" for f in FEATURES]
    return t.sort_values(["lasso_kept", "ridge_mean_coef"], ascending=False).round(3)


if __name__ == "__main__":
    d = assert_train(design(load_train()))
    p_ridge, c_ridge = nested_loso(d, "ridge")
    p_lasso, c_lasso = nested_loso(d, "lasso")
    preds = assert_train(pd.concat([b_delta_preds(d), p_ridge, p_lasso], ignore_index=True))
    preds.to_csv(INTERIM / "model_preds_train.csv", index=False)

    s = scores(preds)
    print("TRAIN 2000-2011, nested leave-one-season-out (MAE bu/ac; hit rate excl. r=0)")
    print(s.to_string(index=False))
    print("\nchosen alpha per outer fold: ridge", np.round(c_ridge["alpha"].to_numpy(), 2),
          "\n                              lasso", np.round(c_lasso["alpha"].to_numpy(), 3))
    print("\nFeatures (standardised coefficients; Lasso kept = folds out of 12):")
    print(selection_table(c_lasso, c_ridge).to_string())
