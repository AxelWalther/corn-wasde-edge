"""One-time scoring of the 6 Dec 2026 paper comparison (model vs Kalshi), pre-registered in the README
("January 2027 scoring rule"). Run once, after every contract below has settled (Kalshi settles on
NASS's Crop Production Annual Summary, ~12 Jan 2027):

    python -m src.score_live_jan2027 --run-once

Refuses if results/live_jan2027_score.json exists, or if the snapshot file changed since it was frozen
(SHA-256 below) - so neither the forecasts nor the rule can be adjusted after the outcome is known.
"""
import hashlib
import json
import subprocess
import sys

import numpy as np
import pandas as pd
import requests

from src.db import INTERIM, ROOT
from src.live_state import fee

SNAPSHOT = INTERIM / "live_kalshi_2026_2026-12-06.csv"
SNAPSHOT_SHA256 = "fad8e22570e7f6d1deac8b34d14ab10e2289c563e9b78a98aa4123f5f7fb7f1f"
OUT = ROOT / "results" / "live_jan2027_score.json"
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
GROUP = {"KXSDCORNYIELD": "SD", "KXWICORNYIELD": "WI", "KXNECORNYIELD": "NE", "KXIACORN": "IA"}


def settled_outcome(ticker: str) -> int:
    """1 if the contract settled YES, 0 if NO (Kalshi's own result: what would have paid)."""
    for url in (f"{KALSHI}/markets/{ticker}", f"{KALSHI}/historical/markets/{ticker}"):
        r = requests.get(url, timeout=60)
        if r.status_code == 200:
            res = (r.json().get("market") or {}).get("result")
            if res in ("yes", "no"):
                return int(res == "yes")
    raise RuntimeError(f"{ticker} not settled yet: run after the Annual Summary")


def paper_pnl(row) -> float:
    """1 contract at the 6 Dec quote, taker fee, held to settlement ($ per contract)."""
    if row.signal == "BUY YES":
        return row.y - row.ask - fee(row.ask)
    if row.signal == "BUY NO":
        return row.bid - row.y - fee(row.bid)
    return 0.0


def score(d: pd.DataFrame) -> dict:
    d = d.assign(mid=(d.bid + d.ask) / 2, group=d.series.map(GROUP))
    d["bs_model"] = (d.p_model - d.y) ** 2
    d["bs_market"] = (d.mid - d.y) ** 2
    d["pnl"] = d.apply(paper_pnl, axis=1)
    inf = d[(d.mid >= 0.05) & (d.mid <= 0.95)]
    by_group = inf.groupby("group")[["bs_model", "bs_market"]].mean()
    sig = d[d.signal != "-"]
    eps = 1e-3
    ll = lambda p: float(-np.mean(d.y * np.log(p.clip(eps, 1 - eps)) + (1 - d.y) * np.log((1 - p).clip(eps, 1 - eps))))
    res = {
        "n_contracts": len(d), "n_informative": len(inf), "n_signals": len(sig),
        "J1_brier_model": inf.bs_model.mean(), "J1_brier_market": inf.bs_market.mean(),
        "J1_pass": bool(inf.bs_model.mean() < inf.bs_market.mean()),
        "J2_groups_model_better": int((by_group.bs_model < by_group.bs_market).sum()),
        "J2_pass": bool((by_group.bs_model < by_group.bs_market).sum() >= 3),
        "J3_paper_pnl_per_contract_sum": sig.pnl.sum(), "J3_pass": bool(sig.pnl.sum() > 0),
        "by_group": by_group.round(4).to_dict(orient="index"),
        "secondary": {"brier_all_model": d.bs_model.mean(), "brier_all_market": d.bs_market.mean(),
                      "logloss_all_model": ll(d.p_model), "logloss_all_market": ll(d.mid),
                      "pnl_by_group": sig.groupby("group").pnl.sum().round(4).to_dict()},
        "contracts": d[["ticker", "strike", "bid", "ask", "p_model", "signal", "y", "pnl"]].to_dict(orient="records"),
    }
    res["decision_all_pass"] = res["J1_pass"] and res["J2_pass"] and res["J3_pass"]
    return res


def main() -> None:
    if "--run-once" not in sys.argv:
        sys.exit("one-time scoring: pass --run-once (only after all contracts have settled)")
    if OUT.exists():
        sys.exit(f"{OUT} exists: already scored")
    if hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest() != SNAPSHOT_SHA256:
        sys.exit("snapshot changed since it was frozen on 7 Dec 2026: refusing to score")
    d = pd.read_csv(SNAPSHOT)
    d["y"] = [settled_outcome(t) for t in d.ticker]
    res = score(d)
    res["commit"] = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k not in ("contracts", "by_group")}, indent=1, default=float))


if __name__ == "__main__":
    main()
