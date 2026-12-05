"""National yield nowcast baselines, evaluated on the TRAIN years (2000-2011) only.

Each model predicts USDA's number at report (y, m), Y_hat; the implied revision is
r_hat = Y_hat - Y_prev (Y_prev = USDA's previous published number, public before the report).

  no_change  Y_hat = Y_prev                          (r_hat = 0: the README benchmark)
  A_trend    Y_hat = trend_y                         linear trend of US final yield on 1980..y-1
  B_cond     Y_hat = trend_y + a + b * ge            OLS of (Y - trend) on US % good+excellent
  B_delta    r_hat = a + b * d_ge                    OLS of the revision on the CHANGE in G+E
                                                     since USDA's previous number

CV: leave-one-SEASON-out on 2000-2011 (all reports of a season are held out together). The trend
is never cross-validated: it is fitted on earlier seasons only, by construction.
Run:  python -m src.nowcast
"""
import duckdb
import numpy as np
import pandas as pd

from src.db import DB, INTERIM

TRAIN = range(2000, 2012)
TREND_START = 1980
MONTHS = ["Aug", "Sep", "Oct", "Nov"]


def assert_train(df: pd.DataFrame) -> pd.DataFrame:
    """Guard: development code must never see test seasons (2012+)."""
    if df["year"].max() > TRAIN[-1]:
        raise RuntimeError("test-set seasons in a development table")
    return df


def load_train() -> pd.DataFrame:
    """Target + US features for train seasons: one row per report."""
    con = duckdb.connect(str(DB), read_only=True)
    tgt = con.execute("SELECT year, month, month_num, yield_bu, prev_yield_bu, r FROM target "
                      "WHERE year BETWEEN ? AND ?", [TRAIN[0], TRAIN[-1]]).df()
    feats = con.execute("SELECT * FROM features_us WHERE year BETWEEN ? AND ?",
                        [TRAIN[0], TRAIN[-1]]).df()
    con.close()
    df = tgt.merge(feats.drop(columns=["report_date", "state"]), on=["year", "month"])
    return assert_train(df.sort_values(["year", "month_num"]).reset_index(drop=True))


def trend_for(year: int, finals: pd.DataFrame) -> float:
    """Linear trend of US final yield on seasons TREND_START..year-1, evaluated at `year`.

    Past finals are public by 31 Jan of the next year, so all are known before any Aug report.
    (Quick Stats keeps the latest revision of each final; revisions are < ~1 bu.)
    """
    past = finals[(finals["year"] >= TREND_START) & (finals["year"] < year)]
    b, a = np.polyfit(past["year"], past["yield_bu"], 1)
    return a + b * year


def _ols(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    b, a = np.polyfit(x, y, 1)
    return a, b


def predict_loso(df: pd.DataFrame) -> pd.DataFrame:
    """Leave-one-season-out predictions for all baselines -> long [year, month, model, y_hat, r_hat]."""
    finals = pd.read_csv(INTERIM / "us_final_yield.csv")
    df = df.copy()
    df["trend"] = df["year"].map({y: trend_for(y, finals) for y in df["year"].unique()})
    df["dev"] = df["yield_bu"] - df["trend"]
    out = []
    for held in df["year"].unique():
        tr, te = df[df["year"] != held], df[df["year"] == held].copy()
        a_b, b_b = _ols(tr["ge"].to_numpy(), tr["dev"].to_numpy())
        ok = tr["d_ge"].notna()
        a_d, b_d = _ols(tr.loc[ok, "d_ge"].to_numpy(), tr.loc[ok, "r"].to_numpy())
        preds = {
            "no_change": te["prev_yield_bu"],
            "A_trend": te["trend"],
            "B_cond": te["trend"] + a_b + b_b * te["ge"],
            "B_delta": te["prev_yield_bu"] + a_d + b_d * te["d_ge"],
        }
        for name, y_hat in preds.items():
            out.append(te[["year", "month", "month_num", "yield_bu", "prev_yield_bu", "r"]]
                       .assign(model=name, y_hat=y_hat.to_numpy()))
    p = pd.concat(out, ignore_index=True)
    p["r_hat"] = p["y_hat"] - p["prev_yield_bu"]
    return assert_train(p)


def hit(r: pd.Series, r_hat: pd.Series) -> pd.Series:
    """Direction hit: sign(r_hat) == sign(r). Reports with r == 0 are excluded (NaN);
    a predicted 0 (no_change) counts as a miss: it never calls a direction."""
    h = (np.sign(r_hat) == np.sign(r)) & (r_hat != 0)
    return h.astype(float).where(r != 0)


def scores(p: pd.DataFrame) -> pd.DataFrame:
    # One MAE: r_hat - r = (Y_hat - prev) - (Y - prev) = Y_hat - Y, so the error on USDA's number
    # and on the revision are identical once the previous number is known.
    p = p.assign(abs_err=(p["y_hat"] - p["yield_bu"]).abs(), hit=hit(p["r"], p["r_hat"]))
    agg = dict(n=("r", "size"), mae=("abs_err", "mean"), n_dir=("hit", "count"),
               hit_rate=("hit", "mean"))
    allm = p.groupby("model").agg(**agg).assign(month="All")
    bym = p.groupby(["model", "month"]).agg(**agg).reset_index().set_index("model")
    s = pd.concat([allm, bym]).reset_index()
    s["month"] = pd.Categorical(s["month"], ["All"] + MONTHS, ordered=True)
    return s.sort_values(["month", "model"]).round(3)


if __name__ == "__main__":
    train = load_train()
    preds = predict_loso(train)
    preds.to_csv(INTERIM / "baseline_preds_train.csv", index=False)
    s = scores(preds)
    print("TRAIN 2000-2011, leave-one-season-out (yield & revision MAE in bu/ac; hit rate excl. r=0)")
    print(s.to_string(index=False))
    a = s[(s["month"] == "All")].set_index("model")
    print(f"\nB_cond vs A_trend MAE improvement: "
          f"{100 * (1 - a.loc['B_cond', 'mae'] / a.loc['A_trend', 'mae']):.1f}%  "
          f"(pre-registered bar for the final nowcast: >= 10%)")
    from scipy.stats import binomtest
    for m in ["A_trend", "B_cond", "B_delta"]:
        k, n = int(round(a.loc[m, "hit_rate"] * a.loc[m, "n_dir"])), int(a.loc[m, "n_dir"])
        print(f"{m}: {k}/{n} directions right, one-sided binomial p vs 50% = "
              f"{binomtest(k, n, 0.5, alternative='greater').pvalue:.3f}")
