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
from src.final_model import NO_CHANGE_MONTHS, expanding_predictions, load_national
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
    improve = 1 - m.loc["frozen_lasso", "mae"] / m.loc["A_trend", "mae"]
    return {
        "1_mae_vs_trend": {"improvement": round(float(improve), 3), "pass": bool(improve >= 0.10)},
        "2_hit_rate": {"frozen": dir_hits["frozen_lasso"], "B_delta": dir_hits["B_delta"],
                       "pass": bool(dir_hits["frozen_lasso"] > 0.55
                                    and dir_hits["frozen_lasso"] > dir_hits["B_delta"])},
        "3_trade_pnl": {**pnl, "pass": bool(pnl["mean_usd"] > 0)},
    }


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
    t = trades(preds[preds["model"] == "frozen_lasso"], legs)
    pnl = summary(t)
    pnl = {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in pnl.items()}

    RESULTS.mkdir(exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    res = {"run_at": datetime.now().isoformat(timespec="seconds"), "git_commit": commit,
           "price_source": pnl["price_source"], "no_change_months": sorted(NO_CHANGE_MONTHS),
           "rules": preregistered_rules(s_all, dir_hits, pnl),
           "hit_rate_aug_oct": dir_hits, "scores": s.to_dict(orient="records")}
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
