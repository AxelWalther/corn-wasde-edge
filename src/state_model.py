"""State-level revision model, aggregated to the national revision. TRAIN seasons only.

Why: 12 seasons x 4 reports = 48 national rows is very little. Each report also revises 14 state
yields, so modelling states gives 672 rows (14 x 48) that share one set of coefficients (pooled).
The rows are NOT independent (all states of a season share the weather year), so CV still holds
out whole SEASONS, and the national score is what counts.

State prior P (USDA's previous number for the state, public before the report):
  Sep-Nov  USDA's previous state forecast in the same season.
  Aug      no state July number exists, so P = state trend + national gap, where the gap makes the
           acre-weighted states add up to the July WASDE:  sum_s w_s P_s = July WASDE.
State revision r_s = Y_s - P_s. National: r_hat_US = sum_s w_s r_hat_s, w = June-Acreage shares.

Run:  python -m src.state_model
"""
import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import Lasso, Ridge

from src.db import DB, INTERIM
from src.ingest_weather import POINTS
from src.models import ALPHAS, LEVEL, NEW
from src.nowcast import TRAIN, assert_train, scores
from sklearn.impute import SimpleImputer
from sklearn.model_selection import GridSearchCV, LeaveOneGroupOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

STATES = list(POINTS)
FEATURES = NEW + LEVEL + ["prior_dev", "m_Sep", "m_Oct", "m_Nov"]   # surface pressure dropped
MONTH_ORDER = {"Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11}


def state_trends(years) -> pd.DataFrame:
    """Linear trend of each state's final yield on 1980..y-1, evaluated at y (past seasons only)."""
    fin = pd.read_csv(INTERIM / "state_final_yield.csv")
    rows = []
    for st in STATES:
        f = fin[fin["state"] == st]
        for y in years:
            past = f[(f["year"] >= 1980) & (f["year"] < y)]
            b, a = np.polyfit(past["year"], past["yield_bu"], 1)
            rows.append({"state": st, "year": y, "trend_s": a + b * y})
    return pd.DataFrame(rows)


def load_state_panel() -> pd.DataFrame:
    """One row per (season, report, state) for TRAIN seasons: target r_s, prior, weight, features."""
    con = duckdb.connect(str(DB), read_only=True)
    q = lambda sql: con.execute(sql, [TRAIN[0], TRAIN[-1]]).df()
    fc = q("SELECT year, state, month, yield_bu FROM state_yield "
           "WHERE kind = 'forecast' AND year BETWEEN ? AND ?")
    feats = q("SELECT * FROM features_state WHERE year BETWEEN ? AND ?")
    jul = q("SELECT year, july_wasde_yield FROM july_wasde WHERE year BETWEEN ? AND ?")
    con.close()

    fc = fc[fc["state"].isin(STATES)].copy()
    fc["month_num"] = fc["month"].map(MONTH_ORDER)
    fc = fc.sort_values(["state", "year", "month_num"])
    fc["prior"] = fc.groupby(["state", "year"])["yield_bu"].shift()   # previous published month

    d = fc.merge(feats, on=["year", "month", "state"], how="inner")
    d = d.merge(state_trends(TRAIN), on=["state", "year"])
    d["w"] = d["share_harvested"]
    w_norm = d["w"] / d.groupby(["year", "month"])["w"].transform("sum")
    # Aug prior: state trend shifted by the national gap so the states add up to the July WASDE.
    gap = (d.assign(wt=w_norm * d["trend_s"]).groupby(["year", "month"])["wt"].sum()
           .rename("wtrend").reset_index().merge(jul, on="year"))
    gap["gap"] = gap["july_wasde_yield"] - gap["wtrend"]
    d = d.merge(gap[["year", "month", "gap"]], on=["year", "month"], how="left")
    aug = d["month"] == "Aug"
    d.loc[aug, "prior"] = d.loc[aug, "trend_s"] + d.loc[aug, "gap"]
    d["r_s"] = d["yield_bu"] - d["prior"]
    d["prior_dev"] = d["prior"] - d["trend_s"]
    for m in ["Sep", "Oct", "Nov"]:
        d[f"m_{m}"] = (d["month"] == m).astype(float)
    return assert_train(d.reset_index(drop=True))


def national_target() -> pd.DataFrame:
    con = duckdb.connect(str(DB), read_only=True)
    t = con.execute("SELECT year, month, month_num, yield_bu, prev_yield_bu, r FROM target "
                    "WHERE year BETWEEN ? AND ?", [TRAIN[0], TRAIN[-1]]).df()
    con.close()
    return assert_train(t)


def aggregate(d: pd.DataFrame, col: str) -> pd.Series:
    """National revision implied by state revisions: sum_s w_s r_s (rest of US: no revision)."""
    return d.assign(_x=d["w"] * d[col]).groupby(["year", "month"])["_x"].sum()


def search(kind: str) -> GridSearchCV:
    model = Ridge() if kind == "ridge" else Lasso(max_iter=50_000)
    pipe = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler()),
                     ("model", model)])
    return GridSearchCV(pipe, {"model__alpha": ALPHAS[kind]}, cv=LeaveOneGroupOut(),
                        scoring="neg_mean_squared_error")


def nested_state(d: pd.DataFrame, kind: str) -> tuple[pd.Series, pd.DataFrame]:
    """Outer leave-one-season-out over the pooled state panel. Returns state-level r_hat
    (aligned to d) and per-fold coefficients."""
    r_hat, coefs = pd.Series(np.nan, index=d.index), []
    for held in d["year"].unique():
        tr, te = d[d["year"] != held], d[d["year"] == held]
        if kind == "B_delta_state":                      # pooled OLS r_s ~ d_ge_s
            ok = tr["d_ge"].notna()
            b, a = np.polyfit(tr.loc[ok, "d_ge"], tr.loc[ok, "r_s"], 1)
            r_hat[te.index] = (a + b * te["d_ge"]).fillna(0.0)
            continue
        s = search(kind).fit(tr[FEATURES], tr["r_s"], groups=tr["year"])
        r_hat[te.index] = s.predict(te[FEATURES])
        c = pd.Series(s.best_estimator_.named_steps["model"].coef_, index=FEATURES).rename(held)
        c["alpha"] = s.best_params_["model__alpha"]
        coefs.append(c)
    return r_hat, pd.DataFrame(coefs)


if __name__ == "__main__":
    d = load_state_panel()
    nat = national_target().set_index(["year", "month"])
    print(f"state panel: {len(d)} rows ({d['state'].nunique()} states, {d['year'].nunique()} seasons)")

    # Identity check: do ACTUAL state revisions aggregate to the actual national revision?
    agg_true = aggregate(d, "r_s")
    chk = nat.join(agg_true.rename("agg"))
    print(f"aggregation check: corr(sum w*r_s, r_US) = {chk['agg'].corr(chk['r']):.3f}, "
          f"MAE of identity = {(chk['agg'] - chk['r']).abs().mean():.2f} bu "
          f"(weights cover {d.groupby(['year', 'month'])['w'].sum().mean():.0%} of US acres)")

    preds, coef_tabs = [], {}
    for kind in ["B_delta_state", "ridge", "lasso"]:
        d[f"rhat_{kind}"], coef_tabs[kind] = nested_state(d, kind)
        p = nat.join(aggregate(d, f"rhat_{kind}").rename("r_hat")).reset_index()
        p["y_hat"] = p["prev_yield_bu"] + p["r_hat"]
        p["model"] = f"state_{kind}" if not kind.startswith("B_") else kind
        preds.append(p)
    nat_prev = pd.read_csv(INTERIM / "model_preds_train.csv")      # national models, same folds
    allp = assert_train(pd.concat(preds + [nat_prev], ignore_index=True))
    allp.to_csv(INTERIM / "state_model_preds_train.csv", index=False)

    print("\nTRAIN 2000-2011, national score (MAE bu/ac; hit rate excl. r=0)")
    s = scores(allp)
    print(s[s["month"] == "All"].to_string(index=False))
    print(s[s["month"] != "All"].pivot_table(index="model", columns="month", values="mae",
                                             observed=True).round(2).to_string())

    for kind in ["ridge", "lasso"]:
        st_mae = (d[f"rhat_{kind}"] - d["r_s"]).abs().mean()
        print(f"state-level MAE {kind}: {st_mae:.2f} (no change: {d['r_s'].abs().mean():.2f})")
    cl = coef_tabs["lasso"]
    sel = pd.DataFrame({"kept": (cl[FEATURES].abs() > 1e-8).sum(), "mean_coef": cl[FEATURES].mean()})
    print("\nstate Lasso: chosen alpha", np.round(cl["alpha"].to_numpy(), 3))
    print(sel.sort_values(["kept", "mean_coef"], ascending=False).round(3).to_string())
