"""Report-day trade backtest: position at the close before the report, out at the report-day close.

Trade (pre-registered): long 1 December corn contract if a cut is predicted (r_hat < 0), short if
a raise (r_hat > 0), flat if r_hat = 0. P&L per contract = position x price move (c/bu) x $50,
minus a round-trip cost.

Price legs, in order of preference:
  bloomberg  Dec contract settles (data/interim/dec_corn_report_trades.csv, src.ingest_bloomberg)
  yahoo      PROXY from front-month ZC=F closes: Oct/Nov = Dec contract (exact contract, close not
             settle); Aug = Sep contract (tracks Dec closely); Sep reports EXCLUDED (expiring
             Sep contract, fake roll jumps).

Uncertainty: season block bootstrap: resample whole seasons with replacement (reports in a
season share one crop and one weather year, so they are not independent draws).
Run:  python -m src.backtest        (development check on TRAIN seasons only)
"""
import numpy as np
import pandas as pd

from src.db import INTERIM

COST_C = 1.0          # c/bu round trip = $50/contract: ~$5 fees + ~3 ticks slippage on report days
USD_PER_CENT = 50     # 5,000 bu x $0.01


def legs_bloomberg() -> pd.DataFrame | None:
    f = INTERIM / "dec_corn_report_trades.csv"
    if not f.exists():
        return None
    t = pd.read_csv(f)
    t["contract"], t["price_source"] = "Dec", "bloomberg settle"
    return t[["year", "month", "entry_settle", "exit_settle", "move_c", "contract", "price_source"]]


def legs_yahoo() -> pd.DataFrame:
    cal = pd.read_csv(INTERIM / "release_calendar.csv", parse_dates=["report_date", "entry_date"])
    px = pd.read_csv(INTERIM / "corn_futures_front.csv", parse_dates=["date"]).set_index("date")["close"]
    t = cal[["year", "month", "report_date", "entry_date"]].copy()
    t["entry_settle"], t["exit_settle"] = t["entry_date"].map(px), t["report_date"].map(px)
    t["move_c"] = t["exit_settle"] - t["entry_settle"]
    t["contract"] = t["month"].map({"Aug": "Sep (proxy)", "Sep": None, "Oct": "Dec", "Nov": "Dec"})
    t.loc[t["contract"].isna(), "move_c"] = np.nan          # Sep reports: not tradable on ZC=F
    t["price_source"] = "yahoo close"
    return t[["year", "month", "entry_settle", "exit_settle", "move_c", "contract", "price_source"]]


def load_legs() -> pd.DataFrame:
    b = legs_bloomberg()
    return b if b is not None else legs_yahoo()


def trades(preds: pd.DataFrame, legs: pd.DataFrame, cost_c: float = COST_C) -> pd.DataFrame:
    """One row per report with a priced leg; flat reports are kept with P&L 0 and no cost."""
    t = preds.merge(legs, on=["year", "month"], how="left")
    t = t[t["move_c"].notna()].copy()
    t["position"] = -np.sign(t["r_hat"]) + 0.0            # cut -> long, raise -> short (+0.0: no -0)
    t["pnl_c"] = t["position"] * t["move_c"] - cost_c * (t["position"] != 0)
    t["pnl_usd"] = USD_PER_CENT * t["pnl_c"]
    return t


def season_bootstrap(t: pd.DataFrame, n: int = 10_000, seed: int = 0) -> tuple[float, float]:
    """95% percentile interval of the mean P&L per trade, resampling whole seasons."""
    taken = t[t["position"] != 0]
    by_season = [g["pnl_usd"].to_numpy() for _, g in taken.groupby("year")]
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(n):
        pick = rng.integers(0, len(by_season), len(by_season))
        x = np.concatenate([by_season[i] for i in pick])
        means.append(x.mean())
    return tuple(np.percentile(means, [2.5, 97.5]))


def summary(t: pd.DataFrame) -> dict:
    taken = t[t["position"] != 0]
    lo, hi = season_bootstrap(t)
    cum = taken["pnl_usd"].cumsum()
    return {"trades": len(taken), "flat": int((t["position"] == 0).sum()),
            "win_rate": round((taken["pnl_usd"] > 0).mean(), 3),
            "mean_usd": round(taken["pnl_usd"].mean(), 1), "ci95_low": round(lo, 1),
            "ci95_high": round(hi, 1), "total_usd": round(taken["pnl_usd"].sum(), 0),
            "max_drawdown_usd": round((cum - cum.cummax()).min(), 0),
            "price_source": t["price_source"].iloc[0] if len(t) else None}


if __name__ == "__main__":
    from src.final_model import expanding_predictions, load_national
    from src.nowcast import TRAIN, assert_train

    d = assert_train(load_national(TRAIN))
    preds = assert_train(expanding_predictions(d, TRAIN))
    legs = load_legs()
    t = assert_train(trades(preds, legs))
    print(f"DEVELOPMENT CHECK, train seasons {preds['year'].min()}-{preds['year'].max()} "
          f"(frozen model, expanding refits from {TRAIN[0]}); legs: {t['price_source'].iloc[0]}")
    print({k: v for k, v in summary(t).items()})
    print(t.groupby("month").agg(trades=("position", lambda s: int((s != 0).sum())),
                                 mean_usd=("pnl_usd", "mean")).round(1).to_string())
