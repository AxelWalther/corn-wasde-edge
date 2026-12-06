"""THE ONE-TIME TEST on 2012-2025. Run once, after the spec is frozen and committed.

  python -m src.final_test --run-once            (needs Dec-contract prices from Bloomberg)
  python -m src.final_test --run-once --allow-proxy   (Yahoo proxy legs; Sep reports untradable)

Guards: refuses without --run-once; refuses if results already exist (it is a one-shot test,
re-running after looking would turn the test set into a development set); records the git commit
it ran on. Every model is refitted each season on all EARLIER seasons (expanding window).
"""
import json
import subprocess
import sys
from datetime import datetime

import numpy as np
import pandas as pd

from src.backtest import legs_bloomberg, legs_yahoo, summary, trades
from src.db import INTERIM, ROOT
from src.final_model import MODEL_NAME, NO_CHANGE_MONTHS, expanding_predictions, load_national
from src.nowcast import hit, scores, trend_for

ALL = range(2000, 2026)
TEST = range(2012, 2026)
RESULTS = ROOT / "results"
OUT = RESULTS / "final_test_results.json"
DIRECTION_MONTHS = ["Aug", "Sep", "Oct"]   # Nov: frozen model makes no call (see README)


def baseline_predictions(d: pd.DataFrame) -> pd.DataFrame:
    """no_change, A_trend and B_delta, each fitted on seasons < y (expanding), for TEST seasons."""
    finals = pd.read_csv(INTERIM / "us_final_yield.csv")
    out = []
    for y in TEST:
        tr, te = d[d["year"] < y], d[d["year"] == y]
        b, a = np.polyfit(tr["d_ge"], tr["r"], 1)
        base = te[["year", "month", "month_num", "report_date", "yield_bu", "prev_yield_bu", "r"]]
        out.append(base.assign(model="no_change", r_hat=0.0))
        out.append(base.assign(model="A_trend", r_hat=trend_for(y, finals) - te["prev_yield_bu"]))
        out.append(base.assign(model="B_delta", r_hat=a + b * te["d_ge"]))
    p = pd.concat(out, ignore_index=True)
    p["y_hat"] = p["prev_yield_bu"] + p["r_hat"]
    return p


def preregistered_rules(s_all: pd.DataFrame, dir_hits: dict, pnl: dict) -> dict:
    m = s_all.set_index("model")
    improve = 1 - m.loc[MODEL_NAME, "mae"] / m.loc["A_trend", "mae"]
    return {
        "1_mae_vs_trend": {"improvement": round(float(improve), 3), "pass": bool(improve >= 0.10)},
        "2_hit_rate": {"frozen": dir_hits[MODEL_NAME], "B_delta": dir_hits["B_delta"],
                       "pass": bool(dir_hits[MODEL_NAME] > 0.55
                                    and dir_hits[MODEL_NAME] > dir_hits["B_delta"])},
        "3_trade_pnl": {**pnl, "pass": bool(pnl["mean_usd"] > 0)},
    }


def consensus_analysis(p: pd.DataFrame, legs: pd.DataFrame, cons: pd.DataFrame) -> dict:
    """SECONDARY analyses vs the analyst consensus C (pre-registered in README, not pass/fail).

    S1 accuracy   MAE of the frozen model vs MAE of C, on the same reports; paired difference with a
                  season-clustered t-stat.
    S2 direction  Aug-Oct hit rate of the frozen model vs the consensus-implied direction
                  sign(C - USDA's previous number).
    S3 prices     correlation of the report-day Dec move with USDA's surprise (Y - C): should be
                  NEGATIVE (a bigger crop than expected is bearish). Validates the price data.
    S4 trade      long if the model is BELOW the consensus (USDA likely to surprise low), short if
                  above; Aug-Oct only; same costs and season bootstrap as the main trade.
    """
    import statsmodels.api as sm

    d = p.merge(cons[["year", "month", "survey_avg_bu"]], on=["year", "month"])
    if d.empty:
        return {"n_reports_with_consensus": 0}
    d["ae_model"] = (d["y_hat"] - d["yield_bu"]).abs()
    d["ae_cons"] = (d["survey_avg_bu"] - d["yield_bu"]).abs()
    diff = d["ae_model"] - d["ae_cons"]
    s1 = {"mae_model": round(float(d["ae_model"].mean()), 3), "mae_consensus": round(float(d["ae_cons"].mean()), 3),
          "n": len(d)}
    if d["year"].nunique() > 1:
        fit = sm.OLS(diff, np.ones(len(d))).fit(cov_type="cluster", cov_kwds={"groups": d["year"]})
        s1["t_clustered"] = round(float(fit.tvalues.iloc[0]), 2)
    dm = d[d["month"].isin(DIRECTION_MONTHS)]
    s2 = {"hit_model": round(float(hit(dm["r"], dm["r_hat"]).mean()), 3),
          "hit_consensus": round(float(hit(dm["r"], dm["survey_avg_bu"] - dm["prev_yield_bu"]).mean()), 3),
          "n": len(dm)}
    dl = d.merge(legs, on=["year", "month"], how="left")
    ok = dl["move_c"].notna()
    s3 = {"corr_move_vs_surprise": round(float(dl.loc[ok, "move_c"].corr(
        dl.loc[ok, "yield_bu"] - dl.loc[ok, "survey_avg_bu"])), 3), "n": int(ok.sum())}
    sp = dm.assign(r_hat=dm["y_hat"] - dm["survey_avg_bu"])     # trade sign vs consensus, not USDA
    t4 = trades(sp, legs)
    s4 = {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v)
          for k, v in summary(t4).items()} if (t4["position"] != 0).any() else {"trades": 0}
    s4["descriptive_only"] = bool(s4.get("trades", 0) < 20)
    return {"n_reports_with_consensus": len(d), "S1_accuracy": s1, "S2_direction": s2,
            "S3_price_vs_surprise": s3, "S4_trade_vs_consensus": s4}


def main(allow_proxy: bool) -> None:
    if OUT.exists():
        sys.exit(f"{OUT} exists: the one-time test has already been run. Not running again.")
    legs = legs_bloomberg()
    if legs is None and not allow_proxy:
        sys.exit("No Dec-contract prices (run src.ingest_bloomberg first) and no --allow-proxy.")
    legs = legs if legs is not None else legs_yahoo()

    d = load_national(ALL)
    preds = pd.concat([expanding_predictions(d, TEST), baseline_predictions(d)], ignore_index=True)
    s = scores(preds)
    s_all = s[s["month"] == "All"]
    dm = preds[preds["month"].isin(DIRECTION_MONTHS)]
    dir_hits = {k: round(float(hit(g["r"], g["r_hat"]).mean()), 3) for k, g in dm.groupby("model")}
    t = trades(preds[preds["model"] == MODEL_NAME], legs)
    pnl = summary(t)
    pnl = {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in pnl.items()}

    RESULTS.mkdir(exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    res = {"run_at": datetime.now().isoformat(timespec="seconds"), "git_commit": commit,
           "price_source": pnl["price_source"], "no_change_months": sorted(NO_CHANGE_MONTHS),
           "rules": preregistered_rules(s_all, dir_hits, pnl),
           "hit_rate_aug_oct": dir_hits, "scores": s.to_dict(orient="records")}
    cons_file = INTERIM / "consensus_yield.csv"
    if cons_file.exists():
        res["secondary_consensus"] = consensus_analysis(
            preds[preds["model"] == MODEL_NAME], legs, pd.read_csv(cons_file))
    OUT.write_text(json.dumps(res, indent=2, default=str))
    preds.to_csv(RESULTS / "final_test_predictions.csv", index=False)
    t.to_csv(RESULTS / "final_test_trades.csv", index=False)
    print(json.dumps(res["rules"], indent=2))
    print(s_all.to_string(index=False))


if __name__ == "__main__":
    if "--run-once" not in sys.argv:
        sys.exit("This is the one-time test on 2012-2025. Re-run with --run-once when the spec is "
                 "frozen and committed.")
    main(allow_proxy="--allow-proxy" in sys.argv)
