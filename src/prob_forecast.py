"""Probability forecast of USDA's number: a predictive distribution around the frozen model.

Point forecasts say "USDA will print 172.4"; markets with thresholds (Kalshi: "below 181.2?") and
position sizing need "P(USDA prints below k) = 0.73". The frozen model (src/final_model.py) is not
changed: this module only puts a distribution around its point forecast.

  Mean      y_hat = USDA's previous number + frozen-model r_hat (fitted on seasons < y).
  Spread    sigma_m from the model's OUT-OF-SAMPLE errors on earlier seasons only: leave-one-
            season-out within seasons < y, root mean squared error by report month, shrunk toward
            the pooled RMSE:  sigma_m^2 = (n_m s_m^2 + K s_pool^2) / (n_m + K).
            Shrinkage because a month has only one error per season (same idea as Ridge: trade a
            little bias for much less variance).
  Shape     normal. Checked on 2000-2011 by interval coverage and PIT (below), not assumed blindly.
  Rounding  USDA prints one decimal, so P(print < k) = P(Y < k - 0.05) and
            P(print = k) = P(k - 0.05 <= Y < k + 0.05).

Scores (development, TRAIN seasons only): CRPS, the probabilistic analogue of MAE (it equals MAE
for a point forecast), and the Brier score for "USDA cuts". Both are compared with a "no change"
distribution N(previous number, sigma of past revisions), the same benchmark as the README.

Scope: Aug-Nov Crop Production reports. The Kalshi contract seen on 6 Dec 2026 resolves on the
JANUARY final (vs the October number): this model makes no call after October (Nov = no change),
so it has no information for that contract beyond the no-change spread.
Run:  python -m src.prob_forecast       (development check on train seasons)
"""
import warnings

import numpy as np
import pandas as pd
from scipy.stats import norm

from src.final_model import MIN_TRAIN_SEASONS, NO_CHANGE_MONTHS, fit, predict

K_SHRINK = 4           # pseudo-seasons of pooled RMSE added to each month's RMSE
MIN_RESID_SEASONS = 5  # seasons < y needed before a spread is estimated (LOSO inside them)
ROUND_HALF = 0.05      # USDA prints yields to 0.1 bu


def loso_residuals(past: pd.DataFrame) -> pd.DataFrame:
    """Out-of-sample errors of the frozen model, leave-one-season-out within `past` only."""
    out = []
    for held in past["year"].unique():
        tr, te = past[past["year"] != held], past[past["year"] == held]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m = fit(tr)
        out.append(te[["year", "month"]].assign(resid=te["r"].to_numpy() - predict(m, te)))
    return pd.concat(out, ignore_index=True)


def shrunk_sigma(resid: pd.DataFrame, k: float = K_SHRINK) -> dict[str, float]:
    """Per-month RMSE shrunk toward the pooled RMSE."""
    pooled = float(np.mean(resid["resid"] ** 2))
    out = {}
    for m, g in resid.groupby("month"):
        n = len(g)
        out[m] = float(np.sqrt((n * np.mean(g["resid"] ** 2) + k * pooled) / (n + k)))
    return out


def predictive(d: pd.DataFrame, years: range) -> pd.DataFrame:
    """For each season y: mean and sigma of USDA's number at each report, using seasons < y only.

    Also returns the 'no change' benchmark distribution: mean = previous number, sigma = shrunk
    RMS of past revisions by month."""
    out = []
    for y in years:
        past, now = d[d["year"] < y], d[d["year"] == y]
        if past["year"].nunique() < max(MIN_RESID_SEASONS, MIN_TRAIN_SEASONS + 1) or now.empty:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m = fit(past)
        sig = shrunk_sigma(loso_residuals(past))
        sig_nc = shrunk_sigma(past[["year", "month"]].assign(resid=past["r"]))
        rows = now[["year", "month", "month_num", "report_date", "yield_bu", "prev_yield_bu", "r"]].copy()
        rows["mean"] = rows["prev_yield_bu"] + predict(m, now)
        rows["sigma"] = rows["month"].map(sig)
        rows["sigma_nc"] = rows["month"].map(sig_nc)
        out.append(rows)
    return pd.concat(out, ignore_index=True)


# ---- probabilities for a printed USDA number (one decimal) -------------------------------------
def prob_below(k: float, mean, sigma):
    """P(USDA prints a number strictly below k)."""
    return norm.cdf((k - ROUND_HALF - np.asarray(mean)) / np.asarray(sigma))


def prob_above(k: float, mean, sigma):
    """P(USDA prints a number strictly above k)."""
    return 1 - norm.cdf((k + ROUND_HALF - np.asarray(mean)) / np.asarray(sigma))


def prob_exactly(k: float, mean, sigma):
    return 1 - prob_below(k, mean, sigma) - prob_above(k, mean, sigma)


# ---- scores ------------------------------------------------------------------------------------
def crps_normal(y, mean, sigma):
    """Continuous ranked probability score of N(mean, sigma) at outcome y (bu; lower = better)."""
    z = (np.asarray(y) - mean) / sigma
    return sigma * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / np.sqrt(np.pi))


def evaluate(p: pd.DataFrame) -> dict:
    """Calibration and scores of the model distribution vs the no-change distribution."""
    z = (p["yield_bu"] - p["mean"]) / p["sigma"]
    pit = norm.cdf(z)
    cover = {f"{int(c * 100)}%": round(float((np.abs(z) <= norm.ppf(0.5 + c / 2)).mean()), 3)
             for c in (0.5, 0.8, 0.9)}
    cut = (p["yield_bu"] < p["prev_yield_bu"]).astype(float)          # USDA cut (printed lower)
    p_cut = prob_below(p["prev_yield_bu"], p["mean"], p["sigma"])
    p_cut_nc = prob_below(p["prev_yield_bu"], p["prev_yield_bu"], p["sigma_nc"])
    return {
        "n": len(p),
        "interval_coverage": cover,                                   # should match the labels
        "pit_mean": round(float(pit.mean()), 3),                      # 0.5 = unbiased
        "pit_sd": round(float(pit.std()), 3),                         # 0.289 = uniform
        "crps_model": round(float(crps_normal(p["yield_bu"], p["mean"], p["sigma"]).mean()), 3),
        "crps_no_change": round(float(crps_normal(p["yield_bu"], p["prev_yield_bu"], p["sigma_nc"]).mean()), 3),
        "brier_cut_model": round(float(np.mean((p_cut - cut) ** 2)), 3),
        "brier_cut_no_change": round(float(np.mean((p_cut_nc - cut) ** 2)), 3),
    }


if __name__ == "__main__":
    from src.final_model import load_national
    from src.nowcast import TRAIN, assert_train

    d = assert_train(load_national(TRAIN))
    p = assert_train(predictive(d, TRAIN))
    print(f"DEVELOPMENT CHECK, train seasons {p['year'].min()}-{p['year'].max()}: "
          f"{len(p)} reports (spread needs >= {MIN_RESID_SEASONS} earlier seasons)")
    print(evaluate(p))
    print(p.groupby("month").agg(sigma=("sigma", "mean"), sigma_no_change=("sigma_nc", "mean"))
          .round(2).loc[[m for m in ["Aug", "Sep", "Oct", "Nov"] if m in p["month"].unique()]].to_string())
    print("no-call months:", sorted(NO_CHANGE_MONTHS))
