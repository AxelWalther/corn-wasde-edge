"""June Acreage report: corn acres by state, AS FIRST PUBLISHED (end of June), 2000-2025.

Why: state yield nowcasts are aggregated to a national yield with acre weights. The rule is
that the weights come from the June Acreage report, the last acreage number public before the
August report. Final acres (revised a year or more later) would leak information: e.g. a drought
year raises abandonment, which shows up in final harvested acres but was unknown in August.

Source: ESMIS 'acreage' listing -> one .txt per June release (same crawler as WASDE).
Run:  python -m src.ingest_acreage
"""
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.ingest_wasde import ROOT, _get, crawl_listing

RAW = ROOT / "data" / "raw" / "acreage"
INTERIM = ROOT / "data" / "interim"
YEARS = range(2000, 2026)

ABBR = {
    "AL": "ALABAMA", "AK": "ALASKA", "AZ": "ARIZONA", "AR": "ARKANSAS", "CA": "CALIFORNIA",
    "CO": "COLORADO", "CT": "CONNECTICUT", "DE": "DELAWARE", "FL": "FLORIDA", "GA": "GEORGIA",
    "HI": "HAWAII", "ID": "IDAHO", "IL": "ILLINOIS", "IN": "INDIANA", "IA": "IOWA", "KS": "KANSAS",
    "KY": "KENTUCKY", "LA": "LOUISIANA", "ME": "MAINE", "MD": "MARYLAND", "MA": "MASSACHUSETTS",
    "MI": "MICHIGAN", "MN": "MINNESOTA", "MS": "MISSISSIPPI", "MO": "MISSOURI", "MT": "MONTANA",
    "NE": "NEBRASKA", "NV": "NEVADA", "NH": "NEW HAMPSHIRE", "NJ": "NEW JERSEY", "NM": "NEW MEXICO",
    "NY": "NEW YORK", "NC": "NORTH CAROLINA", "ND": "NORTH DAKOTA", "OH": "OHIO", "OK": "OKLAHOMA",
    "OR": "OREGON", "PA": "PENNSYLVANIA", "RI": "RHODE ISLAND", "SC": "SOUTH CAROLINA",
    "SD": "SOUTH DAKOTA", "TN": "TENNESSEE", "TX": "TEXAS", "UT": "UTAH", "VT": "VERMONT",
    "VA": "VIRGINIA", "WA": "WASHINGTON", "WV": "WEST VIRGINIA", "WI": "WISCONSIN", "WY": "WYOMING",
    "US": "US TOTAL", "UNITED STATES": "US TOTAL",
}
HEADER_RE = re.compile(r"Corn\b.*Planted.*Harvested\s+for\s+Grain", re.I)
TOC_RE = re.compile(r"\.{4,}\s*\d+\s*$")           # table-of-contents line: dots + page number
US_RE = re.compile(r"^\s*(US|United States)[\s.]*:")
TOKEN_RE = re.compile(r"\(NA\)|\d[\d,]*")


def june_reports(years: range = YEARS) -> pd.DataFrame:
    """One .txt per year: [year, release_date, file, path] (cached in RAW/files/)."""
    rel = crawl_listing("acreage", RAW / "pages")
    j = rel[(rel["release_date"].dt.month == 6) & rel["release_date"].dt.year.isin(years)
            & rel["file"].str.lower().str.endswith(".txt")].copy()
    j["year"] = j["release_date"].dt.year
    if j["year"].duplicated().any():
        raise ValueError("more than one June Acreage txt in a year: check the listing")
    out = RAW / "files"
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for row in j.itertuples():
        f = out / f"acreage_{row.year}.txt"
        if not f.exists():
            f.write_bytes(_get(row.file_url).content)
            time.sleep(0.3)
        paths.append(f)
    return j.assign(path=paths)[["year", "release_date", "file", "path"]].reset_index(drop=True)


def _state_name(label: str) -> str:
    """'NV 2/ 3/' or 'New Hampshire 2/ ' or 'Iowa ......' -> 'NEVADA' / 'NEW HAMPSHIRE' / 'IOWA'."""
    clean = re.sub(r"\d+/", "", label).replace(".", " ")
    clean = re.sub(r"\s+", " ", clean).strip().upper()
    return ABBR.get(clean, clean)


def parse_corn_table(path: Path) -> pd.DataFrame:
    """Corn 'Area Planted ... and Harvested for Grain' by state -> current-year acres (1,000 ac).

    Columns in every year: planted (last yr, this yr), harvested for grain (last yr, this yr).
    Small states have planted only (harvest 'not estimated'), so each number is assigned to the
    column whose right edge (taken from the US total row) is nearest, not by its order.
    """
    lines = path.read_text(encoding="latin-1").splitlines()
    head = next(i for i, ln in enumerate(lines) if HEADER_RE.search(ln) and not TOC_RE.search(ln))
    us = next(i for i in range(head, head + 150) if US_RE.match(lines[i]))
    anchors = np.array([m.end() for m in TOKEN_RE.finditer(lines[us], lines[us].index(":"))])
    if len(anchors) != 4:
        raise ValueError(f"{path.name}: expected 4 numbers on the US row, got {len(anchors)}")

    rows = []
    for ln in lines[head + 1:us + 1]:
        if ":" not in ln:
            continue
        label, colon = ln.split(":", 1)[0], ln.index(":")
        if not re.search(r"[A-Za-z]", label) or label.strip().lower() == "state":
            continue
        vals = [np.nan] * 4
        for m in TOKEN_RE.finditer(ln, colon):
            col = int(np.argmin(np.abs(anchors - m.end())))
            vals[col] = np.nan if m.group() == "(NA)" else float(m.group().replace(",", ""))
        if all(np.isnan(v) for v in vals):
            continue
        rows.append({"state": _state_name(label), "planted_k": vals[1], "harvested_k": vals[3]})
    return pd.DataFrame(rows)


def build_weights(reports: pd.DataFrame) -> pd.DataFrame:
    """All years -> [year, release_date, state, planted_k, harvested_k, share_harvested].

    share_harvested = state's forecast grain-harvested acres / US total, both from the same
    June report: the weight for aggregating state yields (bu/ac) into the national yield.
    """
    frames = []
    for r in reports.itertuples():
        t = parse_corn_table(r.path)
        t.insert(0, "year", r.year)
        t.insert(1, "release_date", r.release_date.date())
        frames.append(t)
    df = pd.concat(frames, ignore_index=True)
    us = df[df["state"] == "US TOTAL"].set_index("year")["harvested_k"]
    df["share_harvested"] = df["harvested_k"] / df["year"].map(us)
    return df


def check(df: pd.DataFrame) -> pd.DataFrame:
    """Per year: states parsed, and do the states add up to the US row (both columns)?"""
    st = df[df["state"] != "US TOTAL"]
    us = df[df["state"] == "US TOTAL"].set_index("year")
    out = st.groupby("year").agg(n_states=("state", "nunique"),
                                 planted_sum=("planted_k", "sum"), harvested_sum=("harvested_k", "sum"))
    out["planted_us"] = us["planted_k"]
    out["harvested_us"] = us["harvested_k"]
    out["planted_gap_pct"] = 100 * (out["planted_sum"] / out["planted_us"] - 1)
    out["harvested_gap_pct"] = 100 * (out["harvested_sum"] / out["harvested_us"] - 1)
    unknown = sorted(set(st["state"]) - set(ABBR.values()))
    if unknown:
        print("unrecognised state labels:", unknown)
    return out.round(3)


if __name__ == "__main__":
    w = build_weights(june_reports())
    INTERIM.mkdir(exist_ok=True)
    w.to_csv(INTERIM / "june_acreage_corn.csv", index=False)
    print(check(w).to_string())
    print(f"\n{len(w)} rows, {w['year'].nunique()} years")
