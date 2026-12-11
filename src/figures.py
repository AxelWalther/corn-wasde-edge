"""README figures, drawn from committed results only (no Bloomberg price levels).

  docs/fig/edge_through_season.png   CRPS gain of the state forecast over the free benchmark, by date
  docs/fig/futures_trade_pnl.png     cumulative P&L of the Part B December corn trade, by report

Run:  python -m src.figures
"""
import json

import matplotlib.pyplot as plt
import pandas as pd

from src.db import ROOT

RES, FIG = ROOT / "results", ROOT / "docs" / "fig"
BLUE, BLUE_LIGHT = "#257de0", "#9dc8f7"         # categorical slot 1 and its light step
INK, INK_2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK_2,
                     "xtick.color": INK_2, "ytick.color": INK_2, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.spines.left": False, "figure.dpi": 150})


def season_edge() -> pd.DataFrame:
    """One row per forecast date: % CRPS gain over the free benchmark, t-stat, stage."""
    a1 = json.loads((RES / "preseason_results.json").read_text())["secondary"]["by_horizon_vs_trend"]
    a2 = json.loads((RES / "state_final_results.json").read_text())["secondary"]["by_horizon"]
    rows = [{"label": lab, "gain": -a1[h]["pct"], "t": a1[h]["t"], "stage": "A1"}
            for h, lab in [("Jun15", "15 Jun"), ("Jul1", "1 Jul"), ("Jul15", "15 Jul"), ("Aug1", "1 Aug")]]
    rows += [{"label": f"after\n{m}", "gain": 100 * a2[m]["improvement"], "t": a2[m]["t_clustered"],
              "stage": "A2"} for m in ["Aug", "Sep", "Oct", "Nov"]]
    return pd.DataFrame(rows)


def fig_edge(d: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True, gridspec_kw={"wspace": 0.08})
    titles = {"A1": "Early-season forecast (A1), before USDA's first\nstate forecast: compared with the trend yield",
              "A2": "After-report forecast (A2), Aug to Nov:\ncompared with USDA's own latest number"}
    for ax, (stage, g) in zip(axes, d.groupby("stage")):
        sig = g["t"] < -2
        ax.bar(g["label"], g["gain"], width=0.6, color=[BLUE if s else BLUE_LIGHT for s in sig], zorder=2)
        for x, (v, s) in enumerate(zip(g["gain"], sig)):
            ax.text(x, v + (1 if v >= 0 else -1), f"{v:+.1f}%", ha="center", va="bottom" if v >= 0 else "top",
                    fontsize=9, color=INK if s else INK_2, fontweight="bold" if s else "normal")
        ax.axhline(0, color=INK_2, lw=0.8, zorder=3)
        ax.set_title(titles[stage], fontsize=10, color=INK, loc="left")
        ax.grid(axis="y", color=GRID, lw=0.8, zorder=0)
        ax.tick_params(length=0)
    axes[0].set_ylabel("Forecast error reduction vs the\nfree benchmark (%, higher = better)")
    axes[0].set_ylim(-5, 40)
    fig.text(0.01, -0.07, "Out-of-sample test 2012–2025, each season forecast only from earlier seasons.\n"
             "Dark bars: consistent across seasons (season-clustered t < −2); light: not. Error = CRPS.",
             fontsize=8, color=INK_2)
    fig.savefig(FIG / "edge_through_season.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def fig_pnl() -> None:
    t = pd.read_csv(RES / "final_test_trades_public.csv")
    t = t[t["position"] != 0].sort_values("report_date").reset_index(drop=True)
    t["cum"] = t["pnl_usd"].cumsum()
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot(range(1, len(t) + 1), t["cum"], color=BLUE, lw=2, marker="o", ms=4, zorder=3)
    ax.axhline(0, color=INK_2, lw=0.8)
    ax.grid(axis="y", color=GRID, lw=0.8, zorder=0)
    ax.tick_params(length=0)
    years = t.groupby("year").head(1)
    years = years[years["year"] % 2 == 0]                # every other year: no label collisions
    ax.set_xticks(years.index + 1, years["year"].astype(str), fontsize=8)
    ax.yaxis.set_major_formatter(lambda v, _: f"−${-v:,.0f}" if v < 0 else f"${v:,.0f}")
    ax.set_xlim(0, len(t) + 7)
    end = t["cum"].iloc[-1]
    ax.annotate(f"{len(t)} trades\ntotal −${-end:,.0f}", (len(t), end), xytext=(10, 0),
                textcoords="offset points", ha="left", va="center", fontsize=9, color=INK)
    i12 = t.index[t["year"] == 2012].max()
    ax.annotate("2012 drought: USDA's cuts called right,\nbut already in the price",
                (i12 + 1, t["cum"].iloc[i12]), xytext=(4.5, -500), textcoords="data",
                fontsize=8, color=INK_2, va="center",
                arrowprops={"arrowstyle": "-", "color": INK_2, "lw": 0.8})
    ax.set_ylabel("Cumulative profit / loss, $ per contract")
    ax.set_title("Right about USDA, wrong about the market: December corn on report day "
                 "(Aug–Oct, 2012–2025)", fontsize=10, color=INK, loc="left")
    fig.text(0.01, -0.07, "1 contract: buy if the model expects USDA to cut, sell if it expects a raise; in at the close the day "
             "before the report,\nout at report-day close, after 1 ¢/bu costs. Same forecasts called USDA's direction 62.5% "
             "of the time.", fontsize=8, color=INK_2)
    fig.savefig(FIG / "futures_trade_pnl.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    d = season_edge()
    print(d.to_string(index=False))
    fig_edge(d)
    fig_pnl()
    print(f"saved to {FIG}")
