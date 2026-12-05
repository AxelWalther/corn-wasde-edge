"""Release calendar: the Crop Production report date for each (year, month), Aug-Nov 2000-2025,
plus the trade dates.

Why it matters: every point-in-time cut-off in the project keys on this date. A feature is
usable for report (y, m) only if it was published BEFORE report_date. The trade goes in at the
close of entry_date (the last CBOT session before the report) and comes out at the close of
report_date.

Source: ESMIS listing for the Crop Production publication (same crawler as WASDE).
Run:  python -m src.release_calendar
"""
import re
import time
from pathlib import Path

import pandas as pd

from src.ingest_wasde import ROOT, WASDE_SLUG, _get, crawl_listing

CROP_SLUG = "crop-production"
CROP_PAGES = ROOT / "data" / "raw" / "crop_production" / "pages"
WASDE_PAGES = ROOT / "data" / "raw" / "wasde" / "pages"
INTERIM = ROOT / "data" / "interim"
MONTHS = {8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov"}

# Hand-checked special cases (kept in the output so they stay visible downstream).
NOTES = {
    (2001, "Sep"): "Postponed from 12 Sep after 9/11; Yahoo shows only 1-6 lot prints on 11-12 Sep "
                   "and no 13 Sep row: verify the entry price from another source.",
    (2005, "Sep"): "ESMIS listing says 13 Sep; report text says released 12 Sep (used).",
    (2013, "Nov"): "Oct 2013 cancelled (shutdown): Nov revision is vs Sep.",
    (2018, "Aug"): "A link notice was posted on 9 Aug; the report itself is 10 Aug.",
    (2025, "Nov"): "Oct 2025 cancelled (shutdown): Nov revision is vs Sep.",
}


def release_dates(slug: str, pages: Path, years: range) -> pd.DataFrame:
    """One row per release date in Aug-Nov of `years`: [year, month_num, release_date, files]."""
    rel = crawl_listing(slug, pages)
    rel = rel[rel["release_date"].dt.year.isin(years) & rel["release_date"].dt.month.isin(MONTHS)]
    out = (rel.groupby("release_date")["file"].apply(lambda s: " ".join(sorted(s)))
           .reset_index(name="files"))
    txt = rel[rel["file"].str.lower().str.endswith(".txt")].groupby("release_date")["file_url"].first()
    out["txt_url"] = out["release_date"].map(txt)
    out["year"] = out["release_date"].dt.year
    out["month_num"] = out["release_date"].dt.month
    return out


RELEASED_RE = re.compile(
    r"Released\s+(January|February|March|April|May|June|July|August|September|October|November|"
    r"December)\s+(\d{1,2}),\s*(\d{4})", re.I)


def internal_release_date(file_url: str) -> pd.Timestamp:
    """Date printed in the report itself ('Released September 12, 2005, by NASS ...').

    The ESMIS listing date is wrong at least once (Sep 2005: listed 13th, released 12th),
    so the printed date is the authority. Report text cached in data/raw/crop_production/files/.
    """
    f = CROP_PAGES.parent / "files" / file_url.rsplit("/", 1)[-1]
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_bytes(_get(file_url).content)
        time.sleep(0.3)
    m = RELEASED_RE.search(f.read_text(encoding="latin-1"))
    if not m:
        return pd.NaT
    return pd.to_datetime(f"{m.group(1)} {m.group(2)} {m.group(3)}", format="%B %d %Y")


def trading_days() -> pd.Series:
    """CBOT corn session dates, taken from the downloaded front-month futures series."""
    px = pd.read_csv(INTERIM / "corn_futures_front.csv", parse_dates=["date"])
    return pd.Series(sorted(px["date"].dt.normalize().unique()))


def build_calendar(years: range = range(2000, 2026)) -> pd.DataFrame:
    crop = release_dates(CROP_SLUG, CROP_PAGES, years)
    # The listing also holds notices (2013 shutdown/sequestration, a 2018 'Special_Report' with
    # links). They are txt-only or named 'Special'; a real report always ships a pdf.
    real = crop["files"].str.contains(r"\.pdf") & ~crop["files"].str.contains("special", case=False)
    crop = crop[real].copy()
    if crop.duplicated(["year", "month_num"]).any():
        raise ValueError("more than one real Crop Production report in a month: check the listing")
    crop["listing_date"] = crop["release_date"]
    crop["printed_date"] = crop["txt_url"].map(internal_release_date)
    crop["release_date"] = crop["printed_date"].fillna(crop["listing_date"])

    wasde = release_dates(WASDE_SLUG, WASDE_PAGES, years)
    # Same notice filter (e.g. 11 Sep 2001 '_news.txt' suspension notice; the 14 Sep 2009
    # txt-only rice correction). If a month still has two, the first is the as-published one.
    wasde = wasde[wasde["files"].str.contains(r"\.pdf") & ~wasde["files"].str.contains("_news")]
    wasde = wasde.sort_values("release_date").drop_duplicates(["year", "month_num"])
    cal = crop.merge(wasde[["year", "month_num", "release_date"]], on=["year", "month_num"],
                     how="left", suffixes=("", "_wasde"))

    days = trading_days()
    cal["report_is_trading_day"] = cal["release_date"].isin(days)
    # Last session strictly before the report: the trade enters at that close.
    idx = days.searchsorted(cal["release_date"], side="left") - 1
    cal["entry_date"] = [days.iloc[i] if i >= 0 else pd.NaT for i in idx]

    cal["month"] = cal["month_num"].map(MONTHS)
    cal = cal.rename(columns={"release_date": "report_date", "release_date_wasde": "wasde_date",
                              "files": "crop_files"})
    cal["same_day_as_wasde"] = cal["report_date"] == cal["wasde_date"]
    cal["weekday"] = cal["report_date"].dt.day_name()
    cal["date_source"] = cal["printed_date"].notna().map({True: "printed", False: "listing"})
    cal["note"] = [NOTES.get((y, m), "") for y, m in zip(cal["year"], cal["month"])]
    cols = ["year", "month", "report_date", "weekday", "entry_date", "report_is_trading_day",
            "wasde_date", "same_day_as_wasde", "listing_date", "date_source", "note", "crop_files"]
    return cal[cols].sort_values("report_date").reset_index(drop=True)


if __name__ == "__main__":
    cal = build_calendar()
    INTERIM.mkdir(exist_ok=True)
    cal.to_csv(INTERIM / "release_calendar.csv", index=False)
    full = pd.MultiIndex.from_product([range(2000, 2026), MONTHS.values()], names=["year", "month"])
    missing = full.difference(pd.MultiIndex.from_frame(cal[["year", "month"]]))
    print(f"{len(cal)} reports; missing (year, month): {list(missing)}")
    print("not same day as WASDE:", int((~cal["same_day_as_wasde"]).sum()),
          "| report not a trading day:", int((~cal["report_is_trading_day"]).sum()))
    print("weekdays:", cal["weekday"].value_counts().to_dict())
    print("date source:", cal["date_source"].value_counts().to_dict())
    fixed = cal[cal["report_date"] != cal["listing_date"]]
    print("printed date differs from ESMIS listing:\n",
          fixed[["year", "month", "listing_date", "report_date"]].to_string(index=False))
