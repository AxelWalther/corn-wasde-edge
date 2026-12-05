"""NASS data: USDA monthly corn yield forecasts (the target) and, later, weekly crop condition.

Run:  python -m src.ingest_nass              (parse target, momentum check)
      python -m src.ingest_nass --download   (Quick Stats pulls, needs NASS_API_KEY)
"""
import json
import os
import time
from pathlib import Path

import pandas as pd
import requests

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
TRACK_RECORD = RAW / "nass_corn_yield_track_record_2000_2025.txt"
MONTHS = ["Aug", "Sep", "Oct", "Nov"]


def parse_track_record(path: Path = TRACK_RECORD) -> pd.DataFrame:
    """Fixed-width USDA table -> long table [year, month, yield_bu].

    Layout: year in chars 0-4, ':' at char 10, then 10-char columns:
    Jul 1 (11-21, blank since 1982), Aug 1 (21-31), Sep 1 (31-41), Oct 1 (41-51), Nov 1 (51-61).
    """
    colspecs = [(0, 4), (21, 31), (31, 41), (41, 51), (51, 61)]
    wide = pd.read_fwf(path, colspecs=colspecs, names=["year"] + MONTHS, comment="#")
    long = wide.melt(id_vars="year", var_name="month", value_name="yield_bu")
    long["month"] = pd.Categorical(long["month"], categories=MONTHS, ordered=True)
    return long.sort_values(["year", "month"]).reset_index(drop=True)


def add_revisions(df: pd.DataFrame) -> pd.DataFrame:
    """r = this report's yield minus USDA's previous published yield in the same season.

    Missing reports (Oct 2013, Oct 2025: shutdowns) are dropped BEFORE the diff, so Nov is
    compared with Sep, which is what a trader saw. Aug r stays NaN until July WASDE is added.
    """
    out = df.dropna(subset=["yield_bu"]).copy()
    out["prev_month"] = out.groupby("year")["month"].shift()
    out["r"] = out.groupby("year")["yield_bu"].diff()
    return out.reset_index(drop=True)


def momentum_table(df: pd.DataFrame, years: range) -> pd.DataFrame:
    """Does the sign of one revision predict the sign of the next one (same season)?"""
    d = df[df["year"].isin(years) & df["r"].notna()].copy()
    d["sign"] = d["r"].apply(lambda x: "cut" if x < 0 else ("raise" if x > 0 else "zero"))
    d["next_sign"] = d.groupby("year")["sign"].shift(-1)
    return pd.crosstab(d["sign"], d["next_sign"], margins=True)




# ---------------------------------------------------------------------------
# Quick Stats API (needs NASS_API_KEY in .env). Runs on your laptop.
# ---------------------------------------------------------------------------
QS_URL = "https://quickstats.nass.usda.gov/api/api_GET/"
YEARS = range(2000, 2026)


def _qs_get(params: dict) -> list[dict]:
    from dotenv import load_dotenv

    load_dotenv()
    key = os.environ["NASS_API_KEY"]
    resp = requests.get(QS_URL, params={"key": key, "format": "JSON", **params}, timeout=120)
    if resp.status_code == 400 and "no data" in resp.text.lower():
        return []
    resp.raise_for_status()
    return resp.json()["data"]


def _download(name: str, base: dict, force: bool = False) -> pd.DataFrame:
    """One API call per year (the API caps a call at 50,000 rows); raw JSON cached in data/raw/nass/."""
    out_dir = RAW / "nass"
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for y in YEARS:
        f = out_dir / f"{name}_{y}.json"
        if force or not f.exists():
            rows = _qs_get({**base, "year": y})
            f.write_text(json.dumps(rows))
            time.sleep(0.5)
        frames.append(pd.DataFrame(json.loads(f.read_text())))
    df = pd.concat(frames, ignore_index=True)
    df["value"] = pd.to_numeric(df["Value"].str.replace(",", ""), errors="coerce")
    return df


def download_condition() -> pd.DataFrame:
    """Weekly corn condition (% very poor ... excellent), states + US, 2000-2025.

    Output columns: year, week_ending, state, category, pct.
    """
    keep = ["year", "week_ending", "state_name", "unit_desc", "value", "agg_level_desc"]
    df = pd.concat(
        [
            _download(f"condition_{lvl.lower()}", {
                "source_desc": "SURVEY", "commodity_desc": "CORN",
                "statisticcat_desc": "CONDITION", "agg_level_desc": lvl,
            })[keep]
            for lvl in ["STATE", "NATIONAL"]
        ],
        ignore_index=True,
    )
    df["state"] = df["state_name"].where(df["agg_level_desc"] == "STATE", "US TOTAL")
    df["category"] = df["unit_desc"].str.replace("PCT ", "", regex=False)
    df["week_ending"] = pd.to_datetime(df["week_ending"])
    return df.rename(columns={"value": "pct"})[["year", "week_ending", "state", "category", "pct"]]


def download_progress() -> pd.DataFrame:
    """Weekly crop progress (% planted, silking, dough, dented, mature, harvested), states + US."""
    keep = ["year", "week_ending", "state_name", "short_desc", "value", "agg_level_desc"]
    df = pd.concat(
        [
            _download(f"progress_{lvl.lower()}", {
                "source_desc": "SURVEY", "commodity_desc": "CORN",
                "statisticcat_desc": "PROGRESS", "agg_level_desc": lvl,
            })[keep]
            for lvl in ["STATE", "NATIONAL"]
        ],
        ignore_index=True,
    )
    df["state"] = df["state_name"].where(df["agg_level_desc"] == "STATE", "US TOTAL")
    df["stage"] = df["short_desc"].str.extract(r"PCT (\w+)")[0]
    # Grain and silage harvest share the word HARVESTED: keep them apart (silage is not our crop).
    df.loc[df["short_desc"].str.startswith("CORN, SILAGE"), "stage"] = "SILAGE_HARVESTED"
    df["week_ending"] = pd.to_datetime(df["week_ending"])
    return df.rename(columns={"value": "pct"})[["year", "week_ending", "state", "stage", "pct"]]


def download_yield_forecasts() -> pd.DataFrame:
    """Monthly corn-for-grain yield forecasts by state + US (Aug-Nov FORECAST) and final (YEAR).

    Use: state-level targets, and a cross-check of the national track record above.
    """
    df = _download("yield", {
        "source_desc": "SURVEY", "commodity_desc": "CORN", "statisticcat_desc": "YIELD",
        "util_practice_desc": "GRAIN", "unit_desc": "BU / ACRE",
        "agg_level_desc": "STATE",
    })
    us = _download("yield_us", {
        "source_desc": "SURVEY", "commodity_desc": "CORN", "statisticcat_desc": "YIELD",
        "util_practice_desc": "GRAIN", "unit_desc": "BU / ACRE",
        "agg_level_desc": "NATIONAL",
    })
    df = pd.concat([df, us], ignore_index=True)
    df["state"] = df["state_name"].where(df["agg_level_desc"] == "STATE", "US TOTAL")
    df = df[df["prodn_practice_desc"] == "ALL PRODUCTION PRACTICES"]
    return df.rename(columns={"value": "yield_bu", "reference_period_desc": "period"})[
        ["year", "state", "period", "yield_bu"]
    ]


def download_final_yield(level: str = "NATIONAL", first: int = 1980, last: int = 2025) -> pd.DataFrame:
    """Corn-for-grain final yield ('YEAR') by state or US, for past-only trends. Pre-2000 years are
    needed so early seasons' trends use PAST seasons only. One call per level, cached."""
    f = RAW / "nass" / f"yield_{level.lower()}_final_{first}_{last}.json"
    if level == "NATIONAL" and not f.exists():  # earlier cache name
        old = RAW / "nass" / f"yield_us_final_{first}_{last}.json"
        f = old if old.exists() else f
    if not f.exists():
        rows = _qs_get({"source_desc": "SURVEY", "commodity_desc": "CORN", "statisticcat_desc": "YIELD",
                        "util_practice_desc": "GRAIN", "unit_desc": "BU / ACRE",
                        "agg_level_desc": level, "reference_period_desc": "YEAR",
                        "year__GE": first, "year__LE": last})
        f.write_text(json.dumps(rows))
    df = pd.DataFrame(json.loads(f.read_text()))
    df = df[df["prodn_practice_desc"] == "ALL PRODUCTION PRACTICES"]
    df["yield_bu"] = pd.to_numeric(df["Value"].str.replace(",", ""), errors="coerce")
    df["state"] = df["state_name"].where(df["agg_level_desc"] == "STATE", "US TOTAL")
    return (df[["year", "state", "yield_bu"]].astype({"year": int})
            .sort_values(["state", "year"]).reset_index(drop=True))


def download_us_final_yield(first: int = 1980, last: int = 2025) -> pd.DataFrame:
    return download_final_yield("NATIONAL", first, last)[["year", "yield_bu"]]


def download_all() -> None:
    out = RAW.parent / "interim"
    out.mkdir(exist_ok=True)
    for name, fn in [("condition", download_condition), ("progress", download_progress),
                     ("yield_forecasts", download_yield_forecasts)]:
        df = fn()
        df.to_csv(out / f"nass_{name}.csv", index=False)
        print(f"{name}: {len(df):,} rows, years {df['year'].min()}-{df['year'].max()}")


if __name__ == "__main__":
    import sys

    if "--download" in sys.argv:
        download_all()
    else:
        rev = add_revisions(parse_track_record())
        print(rev.head(8).to_string(index=False))
        print("\nNon-missing revisions (Sep-Nov):", rev["r"].notna().sum())
        print("\nMomentum, TRAIN years 2000-2011 only (rows = this revision, cols = next one):")
        print(momentum_table(rev, range(2000, 2012)))
