"""NASS data: USDA monthly corn yield forecasts (the target) and, later, weekly crop condition.

Run:  python -m src.ingest_nass
"""
from pathlib import Path

import pandas as pd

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


if __name__ == "__main__":
    rev = add_revisions(parse_track_record())
    print(rev.head(8).to_string(index=False))
    print("\nNon-missing revisions (Sep-Nov):", rev["r"].notna().sum())
    print("\nMomentum, TRAIN years 2000-2011 only (rows = this revision, cols = next one):")
    print(momentum_table(rev, range(2000, 2012)))
