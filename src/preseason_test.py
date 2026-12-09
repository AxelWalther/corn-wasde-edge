"""ONE-TIME test of the third study (pre-season state yield forecast), pre-registered in the README
("Third study"). Each test season 2012-2025 is forecast from seasons 2000..y-1 only (expanding window):
the frozen ridge + state spread, the benchmark trend + pooled spread, and (secondary) cond + state.

    python -m src.preseason_test --run-once     # once; ~30-60 min; writes results/preseason_results.json
    python -m src.preseason_test --dry-run      # code test on TRAIN seasons only (2008-2011), no file

Refuses to run twice (results file exists). Rules (primary horizon 1 Aug, all 14 states):
  Q1 CRPS at least 10% below the benchmark | Q2 season-clustered t < -2 | Q3 cov80 in [0.70, 0.90]
"""
import json
import subprocess
import sys
import warnings

import pandas as pd

from src.db import ROOT
from src.nowcast import TRAIN
from src.preseason import (BENCHMARK, FROZEN, FROZEN_NAME, HORIZONS, PRIMARY_H, forecast_many, load_panel,
                           paired)
from src.state_final import KALSHI_STATES, crps_normal

OUT = ROOT / "results" / "preseason_results.json"
PRED = ROOT / "results" / "preseason_predictions.csv"
TEST = list(range(2012, 2026))
MODELS = [FROZEN, ("trend", "pooled"), ("cond", "state")]


def run(seasons: list[int]) -> pd.DataFrame:
    panel = load_panel(range(2000, max(seasons) + 1))
    out = []
    for y in seasons:
        tr, te = panel[panel["year"] < y], panel[panel["year"] == y]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out += forecast_many(tr, te, MODELS)
        print(f"  season {y}: trained on {tr['year'].min()}-{tr['year'].max()}", flush=True)
    p = pd.concat(out, ignore_index=True)
    p["crps"] = crps_normal(p["final"], p["mean"], p["sigma"])
    z = (p["final"] - p["mean"]) / p["sigma"]
    p["cov50"], p["cov80"], p["cov90"] = (z.abs() <= 0.6745), (z.abs() <= 1.2816), (z.abs() <= 1.6449)
    return p


def evaluate(p: pd.DataFrame) -> dict:
    prim = p[p["h"] == PRIMARY_H]
    r = paired(prim, FROZEN_NAME, BENCHMARK)
    f = prim[prim["model"] == FROZEN_NAME]
    res = {"primary_horizon": PRIMARY_H, "n_rows": len(f), "seasons": sorted(p["year"].unique().tolist()),
           "crps_frozen": f["crps"].mean(), "crps_benchmark": prim[prim["model"] == BENCHMARK]["crps"].mean(),
           **{f"paired_{k}": v for k, v in r.items()},
           "cov50": f["cov50"].mean(), "cov80": f["cov80"].mean(), "cov90": f["cov90"].mean()}
    res["Q1_pass"] = bool(r["pct"] <= -10)
    res["Q2_pass"] = bool(r["t"] < -2)
    res["Q3_pass"] = bool(0.70 <= res["cov80"] <= 0.90)
    res["all_pass"] = res["Q1_pass"] and res["Q2_pass"] and res["Q3_pass"]
    res["secondary"] = {
        "by_horizon_vs_trend": {h: paired(p[p["h"] == h], FROZEN_NAME, BENCHMARK) for h in HORIZONS},
        "kalshi_states_all_h": paired(p[p["state"].isin(KALSHI_STATES)], FROZEN_NAME, BENCHMARK),
        "kalshi_states_primary": paired(prim[prim["state"].isin(KALSHI_STATES)], FROZEN_NAME, BENCHMARK),
        "vs_cond_by_horizon": {h: paired(p[p["h"] == h], FROZEN_NAME, "cond+state") for h in HORIZONS},
        "cov80_by_horizon": p[p["model"] == FROZEN_NAME].groupby("h")["cov80"].mean().to_dict(),
    }
    return res


def main() -> None:
    a = sys.argv
    if "--dry-run" in a:
        seasons = [y for y in TRAIN if y >= 2008]            # code test inside the training period only
        res = evaluate(run(seasons))
        print(json.dumps({k: v for k, v in res.items() if k != "secondary"}, indent=1, default=float))
        print("DRY RUN on training seasons: not a result, nothing written.")
        return
    if "--run-once" not in a:
        sys.exit("pass --run-once (the one-time 2012-2025 test) or --dry-run (training seasons)")
    if OUT.exists():
        sys.exit(f"{OUT} exists: the one-time test has already been run")
    p = run(TEST)
    res = evaluate(p)
    res["commit"] = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    OUT.parent.mkdir(exist_ok=True)
    p.to_csv(PRED, index=False)
    OUT.write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "secondary"}, indent=1, default=float))


if __name__ == "__main__":
    main()
