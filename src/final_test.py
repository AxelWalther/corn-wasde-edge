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

from src.backtest import USD_PER_CENT, legs_bloomberg, legs_yahoo, season_bootstrap, summary, trades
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


def dec_option_expiry(year: int) -> pd.Timestamp:
    """CBOT Dec corn options: last Friday at least 2 business days before the last business day of
    November (weekends only; exchange holidays ignored: at most a day off)."""
    bdays = pd.bdate_range(f"{year}-11-01", f"{year}-11-30")
    limit = bdays[-1] - pd.offsets.BDay(2)
    return limit - pd.offsets.Week(weekday=4) if limit.weekday() != 4 else limit


def black76_straddle(f, k, vol, t):
    """ATM-strike straddle value (c/bu), Black-76 with zero rates; vol in decimals, t in years."""
    from scipy.stats import norm
    f, k, vol, t = map(np.asarray, (f, k, vol, t))
    sd = vol * np.sqrt(t)
    d1 = (np.log(f / k) + 0.5 * sd ** 2) / sd
    d2 = d1 - sd
    call = f * norm.cdf(d1) - k * norm.cdf(d2)
    put = k * norm.cdf(-d2) - f * norm.cdf(-d1)
    return call + put


STRADDLE_COST_C = 2.0   # c/bu round trip for 2 options (wider spreads than futures): S5d


def options_analysis(p: pd.DataFrame, legs: pd.DataFrame) -> dict:
    """SECONDARY analysis S5 with options on the Dec future (pre-registered in README, not pass/fail).

    S5a expected vs realised move: expected |move| from the ENTRY ATM implied vol (known before the
        report) = F x IV x sqrt(1/252) x sqrt(2/pi), vs realised |move|; and the vol crush
        (entry IV - report-day IV, known only after).
    S5b model trade by expected move: frozen-model P&L in the reports with the smaller vs larger
        expected move (split at the median over those trades).
    S5c skew: does the 25-delta risk reversal at entry (calls richer = market leans to a cut) call
        USDA's direction (Aug-Oct)? Frozen-model P&L when it agrees vs disagrees with the skew.
    S5d short-straddle benchmark: sell an ATM Dec straddle at entry, buy it back at the report-day
        close, valued with Black-76 from the implied vols (APPROXIMATE: model prices, no smile,
        the quoted vol may come from a nearer serial option), 2 c/bu cost.
    """
    if "iv_atm_entry" not in legs or legs["iv_atm_entry"].notna().sum() == 0:
        return {"n_reports_with_iv": 0}
    cal = pd.read_csv(INTERIM / "release_calendar.csv", parse_dates=["report_date", "entry_date"])
    L = legs.drop(columns=["report_date", "entry_date"], errors="ignore").merge(
        cal[["year", "month", "report_date", "entry_date"]], on=["year", "month"])
    L = L[L["year"].isin(p["year"].unique()) & L["move_c"].notna() & L["iv_atm_entry"].notna()].copy()
    L["exp_move_c"] = L["entry_settle"] * L["iv_atm_entry"] / 100 * np.sqrt(1 / 252) * np.sqrt(2 / np.pi)
    L["abs_move_c"] = L["move_c"].abs()
    s5a = {"n": len(L), "mean_expected_move_c": round(float(L["exp_move_c"].mean()), 2),
           "mean_realised_move_c": round(float(L["abs_move_c"].mean()), 2),
           "share_realised_above_expected": round(float((L["abs_move_c"] > L["exp_move_c"]).mean()), 3)}
    crush = L["iv_atm_entry"] - L["iv_atm_exit"]
    if crush.notna().any():
        s5a["mean_vol_crush_pts"] = round(float(crush.mean()), 2)

    # the raw trades file has no label columns: add them as backtest.legs_bloomberg() does (labels only)
    lab = legs.assign(contract=legs.get("contract", "Dec"), price_source=legs.get("price_source", "bloomberg settle"))
    t = trades(p, lab[["year", "month", "entry_settle", "exit_settle", "move_c", "contract",
                       "price_source"]])
    t = t[t["position"] != 0].merge(L[["year", "month", "exp_move_c", "rr25_entry"]], on=["year", "month"])
    s5b = {}
    if len(t):
        small = t["exp_move_c"] <= t["exp_move_c"].median()
        s5b = {"small_expected_move": {"n": int(small.sum()), "mean_usd": round(float(t.loc[small, "pnl_usd"].mean()), 1)},
               "large_expected_move": {"n": int((~small).sum()), "mean_usd": round(float(t.loc[~small, "pnl_usd"].mean()), 1)}}

    d = p[p["month"].isin(DIRECTION_MONTHS)].merge(L[["year", "month", "rr25_entry"]], on=["year", "month"])
    d = d[d["rr25_entry"].notna()]
    s5c = {"n": len(d)}
    if len(d):
        s5c["hit_skew_vs_usda"] = round(float(hit(d["r"], -d["rr25_entry"]).mean()), 3)   # rr>0 -> cut
        s5c["hit_model_vs_usda"] = round(float(hit(d["r"], d["r_hat"]).mean()), 3)
        tc = t[t["rr25_entry"].notna()]
        agree = np.sign(-tc["rr25_entry"]) == np.sign(tc["r_hat"])
        s5c["model_pnl_agrees_with_skew"] = {"n": int(agree.sum()), "mean_usd": round(float(tc.loc[agree, "pnl_usd"].mean()), 1) if agree.any() else None}
        s5c["model_pnl_disagrees_with_skew"] = {"n": int((~agree).sum()), "mean_usd": round(float(tc.loc[~agree, "pnl_usd"].mean()), 1) if (~agree).any() else None}

    S = L[L["iv_atm_exit"].notna()].copy()
    s5d = {"n": len(S)}
    if len(S):
        exp = S["year"].map(dec_option_expiry)
        t_in = (exp - S["entry_date"]).dt.days / 365
        t_out = (exp - S["report_date"]).dt.days / 365
        v_in = black76_straddle(S["entry_settle"], S["entry_settle"], S["iv_atm_entry"] / 100, t_in)
        v_out = black76_straddle(S["exit_settle"], S["entry_settle"], S["iv_atm_exit"] / 100, t_out)
        S["pnl_usd"] = USD_PER_CENT * (v_in - v_out - STRADDLE_COST_C)
        S["position"] = 1.0
        lo, hi = season_bootstrap(S)
        s5d.update({"mean_usd": round(float(S["pnl_usd"].mean()), 1), "ci95_low": round(lo, 1),
                    "ci95_high": round(hi, 1), "win_rate": round(float((S["pnl_usd"] > 0).mean()), 3),
                    "worst_usd": round(float(S["pnl_usd"].min()), 0)})
    return {"n_reports_with_iv": len(L), "S5a_expected_vs_realised": s5a,
            "S5b_model_trade_by_expected_move": s5b, "S5c_skew": s5c, "S5d_short_straddle": s5d}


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
    from src.prob_forecast import evaluate, predictive          # S6 (README): secondary, not pass/fail
    res["secondary_probability"] = evaluate(predictive(d, TEST))
    legs_file = INTERIM / "dec_corn_report_trades.csv"
    if legs_file.exists():
        res["secondary_options"] = options_analysis(
            preds[preds["model"] == MODEL_NAME], pd.read_csv(legs_file))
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
