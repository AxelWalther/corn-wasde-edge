"""ONE-TIME TEST of the second study (state final yield) on 2012-2025. Run once, after the spec is
frozen and committed:   python -m src.state_final_test --run-once      (~30-60 min)

Guards: refuses without --run-once; refuses if results exist; records the git commit. Each test
season y is forecast from seasons < y only (expanding window): mean model fitted on them, spread
from leave-one-season-out errors inside them. Independent of Bloomberg (no prices involved).
Pre-registered rules: README "Second study".
"""
import json
import subprocess
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import statsmodels.api as sm

from src.db import ROOT
from src.state_final import (BENCHMARK, FROZEN, HORIZONS, KALSHI_STATES, crps_normal, forecast_many,
                             load_panel, score)

ALL, TEST = range(2000, 2026), range(2012, 2026)
RESULTS = ROOT / "results"
OUT = RESULTS / "state_final_results.json"
NAME, BENCH = "+".join(FROZEN), "+".join(BENCHMARK)


def expanding(d: pd.DataFrame) -> pd.DataFrame:
    out = []
    for y in TEST:
        tr, te = d[d["year"] < y], d[d["year"] == y]
        if len(te):
            out += forecast_many(tr, te, [FROZEN, BENCHMARK])
            print(f"  season {y} done", flush=True)
    return pd.concat(out, ignore_index=True)


def paired(p: pd.DataFrame) -> dict:
    """CRPS difference frozen - benchmark, season-clustered t, seasons where frozen is better."""
    p = p.assign(crps=crps_normal(p["final"], p["mean"], p["sigma"]))
    w = p.pivot_table(index=["year", "state", "h"], columns="model", values="crps").reset_index()
    diff = w[NAME] - w[BENCH]
    fit = sm.OLS(diff, np.ones(len(diff))).fit(cov_type="cluster", cov_kwds={"groups": w["year"]})
    by = w.groupby("year")[[NAME, BENCH]].mean()
    return {"crps_frozen": round(float(w[NAME].mean()), 3), "crps_benchmark": round(float(w[BENCH].mean()), 3),
            "improvement": round(float(1 - w[NAME].mean() / w[BENCH].mean()), 3),
            "t_clustered": round(float(fit.tvalues.iloc[0]), 2),
            "seasons_better": f"{int((by[NAME] < by[BENCH]).sum())}/{len(by)}", "n": int(len(w))}


def main() -> None:
    if OUT.exists():
        sys.exit(f"{OUT} exists: the one-time test has already been run. Not running again.")
    p = expanding(load_panel(ALL))
    nov = p[p["h"] == "Nov"]
    prim = paired(nov)
    cov80 = float(score(nov[nov["model"] == NAME])["cov80"])
    rules = {
        "R1_crps_improvement_ge_3pct": {**prim, "pass": bool(prim["improvement"] >= 0.03)},
        "R2_significant_t_below_minus2": {"t": prim["t_clustered"], "pass": bool(prim["t_clustered"] < -2)},
        "R3_cov80_in_70_90": {"cov80": round(cov80, 3), "pass": bool(0.70 <= cov80 <= 0.90)},
    }
    secondary = {
        "by_horizon": {h: paired(p[p["h"] == h]) for h in HORIZONS if (p["h"] == h).any()},
        "kalshi_states_nov": paired(nov[nov["state"].isin(KALSHI_STATES)]),
        "scores_by_model_horizon": p.groupby(["model", "h"]).apply(score, include_groups=False)
                                    .round(3).reset_index().to_dict(orient="records"),
    }
    RESULTS.mkdir(exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    res = {"run_at": datetime.now().isoformat(timespec="seconds"), "git_commit": commit,
           "frozen": NAME, "benchmark": BENCH, "rules": rules, "secondary": secondary}
    OUT.write_text(json.dumps(res, indent=2, default=str))
    p.to_csv(RESULTS / "state_final_predictions.csv", index=False)
    print(json.dumps(rules, indent=2))


if __name__ == "__main__":
    if "--run-once" not in sys.argv:
        sys.exit("One-time test of the state final-yield study on 2012-2025. Re-run with --run-once "
                 "when the spec is frozen and committed.")
    main()
