"""WASDE (USDA World Agricultural Supply and Demand Estimates): July US corn yield projection.

Why: the August event's revision is r = Aug Crop Production yield - July WASDE yield, because
July WASDE is USDA's last published number before August (it is a trend/weather projection,
not a survey). Source: ESMIS listing pages -> per-release files (txt/pdf/xls/xml).

Run:  python -m src.ingest_wasde
"""
import re
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "wasde"
BASE = "https://esmis.nal.usda.gov"
LISTING = BASE + "/publication/{slug}?page={page}"
WASDE_SLUG = "world-agricultural-supply-and-demand-estimates"
HEADERS = {"User-Agent": "Mozilla/5.0 (research script)"}

ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S)
DATE_RE = re.compile(r'<time datetime="(\d{4}-\d{2}-\d{2})')
FILE_RE = re.compile(r'href="(/sites/default/release-files/[^"]+)"')


def _get(url: str, tries: int = 5) -> requests.Response:
    for attempt in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=120)
            if r.status_code < 500:
                r.raise_for_status()
                return r
        except (requests.ConnectionError, requests.Timeout):
            pass
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed after {tries} tries: {url}")


def crawl_listing(slug: str = WASDE_SLUG, pages: Path = RAW / "pages",
                  max_pages: int = 120) -> pd.DataFrame:
    """All releases of one ESMIS publication -> [release_date, file_url, file].

    Listing pages are cached in `pages`; delete the cache to pick up newer releases.
    """
    pages.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in range(max_pages):
        f = pages / f"page_{p:03d}.html"
        if not f.exists():
            f.write_text(_get(LISTING.format(slug=slug, page=p)).text, encoding="utf-8")
            time.sleep(0.5)
        found = 0
        for tr in ROW_RE.findall(f.read_text(encoding="utf-8")):
            d = DATE_RE.search(tr)
            files = FILE_RE.findall(tr)
            if d and files:
                found += 1
                rows += [{"release_date": d.group(1), "file_url": BASE + u} for u in files]
        if found == 0:  # past the last page
            f.unlink()
            break
    df = pd.DataFrame(rows).drop_duplicates()
    df["release_date"] = pd.to_datetime(df["release_date"])
    df["file"] = df["file_url"].str.rsplit("/", n=1).str[-1]
    return df.sort_values("release_date").reset_index(drop=True)


def pick_july_files(rel: pd.DataFrame, years: range = range(2000, 2026)) -> pd.DataFrame:
    """One file per July release: .txt if published, else .xls (2011-2016 have no .txt).

    Point-in-time: when a release was later corrected (2013: ORIG / R1 / unprefixed),
    take the ORIG file, i.e. the number traders saw on report day. Side files such as
    '..._China_rice_revision' are dropped. The stray 2 Jul 2008 .doc is not a WASDE release.
    """
    j = rel[(rel["release_date"].dt.month == 7) & rel["release_date"].dt.year.isin(years)].copy()
    j = j[~j["file"].str.contains("revision", case=False)]
    j["ext"] = j["file"].str.rsplit(".", n=1).str[-1].str.lower()
    j = j[j["ext"].isin(["txt", "xls"])]
    j["year"] = j["release_date"].dt.year
    j["rank"] = (j["ext"] != "txt").astype(int) * 10 + j["file"].str.startswith("R1").astype(int) * 5 \
        - j["file"].str.startswith("ORIG").astype(int)
    j = j.sort_values(["year", "rank"]).groupby("year").head(1)
    return j[["year", "release_date", "file", "ext", "file_url"]].reset_index(drop=True)


def download_july(picks: pd.DataFrame) -> pd.DataFrame:
    """Cache each chosen file as RAW/july/wasde07_<year>.<ext>."""
    out = RAW / "july"
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for row in picks.itertuples():
        f = out / f"wasde07_{row.year}.{row.ext}"
        if not f.exists():
            f.write_bytes(_get(row.file_url).content)
            time.sleep(0.5)
        paths.append(f)
    return picks.assign(path=paths)


NUM_RE = re.compile(r"\d{2,3}\.\d")  # yields like 137.0 / 177.5


def _lines(path: Path) -> list[str]:
    """Text lines of a WASDE file. For .xls, each sheet row becomes one space-joined line,
    so .txt and .xls go through the same parser."""
    if path.suffix == ".txt":
        return path.read_text(encoding="latin-1").splitlines()
    lines = []
    for df in pd.read_excel(path, sheet_name=None, header=None, engine="calamine").values():
        lines += [" ".join(str(v) for v in row if pd.notna(v)) for row in df.itertuples(index=False)]
    return lines


def parse_us_corn_yield(lines: list[str]) -> tuple[float, str]:
    """July US corn yield = last number on the yield row of the FIRST 'CORN' block.

    The first CORN block is the U.S. Feed Grains and Corn table (world tables come later).
    Old txt splits the label: 'Yield per harvested : Bushels' then 'acre : 134.4 ... 137.0 *'.
    Columns are: two past seasons, June projection, July projection -> take the last.
    Returns (yield, matched line) so every value can be eyeballed.
    """
    # Header = upper-case CORN starting the line (narrative text says 'Corn ...').
    headers = [i for i, ln in enumerate(lines) if re.match(r"\s*CORN(\s|:|$)", ln)]
    for start in headers:
        for ln in lines[start + 1:start + 12]:
            label = ln.strip().lower()
            if label.startswith(("yield per", "acre")):
                nums = NUM_RE.findall(ln)
                if len(nums) >= 2:
                    return float(nums[-1]), ln.strip()
    raise ValueError(f"no corn yield row after any of {len(headers)} CORN headers")


def july_yields(picks: pd.DataFrame) -> pd.DataFrame:
    out = []
    for row in picks.itertuples():
        y, line = parse_us_corn_yield(_lines(row.path))
        out.append({"year": row.year, "release_date": row.release_date.date(),
                    "july_wasde_yield": y, "source_file": row.file, "matched_line": line})
    return pd.DataFrame(out)


if __name__ == "__main__":
    rel = crawl_listing()
    interim = ROOT / "data" / "interim"
    interim.mkdir(exist_ok=True)
    # By-product for the release-calendar TODO: every WASDE release date on ESMIS.
    rel.drop_duplicates("release_date")[["release_date"]].to_csv(interim / "wasde_release_dates.csv", index=False)
    jul = july_yields(download_july(pick_july_files(rel)))
    jul.to_csv(interim / "wasde_july_corn_yield.csv", index=False)
    print(jul[["year", "release_date", "july_wasde_yield", "source_file"]].to_string(index=False))
    print(f"\n{len(jul)} years, {jul['july_wasde_yield'].isna().sum()} missing")
