"""Load the Bloomberg export (see src/bloomberg_template.py): Dec corn daily history + analyst consensus.

Run:  python -m src.ingest_bloomberg [path/to/export.xlsx]

Outputs (data/interim/, gitignored; Bloomberg data is never committed):
  dec_corn_daily.csv          contract_year, date, settle, px_last, volume, open_int, price_source
  dec_corn_report_trades.csv  per Crop Production report: Dec settle at entry and exit, return
  consensus_yield.csv         analyst survey per report, if the Consensus sheet was filled
"""
import sys
from pathlib import Path

import pandas as pd

from src.bloomberg_template import FIELDS, OUT_DIR, YEARS, sheet_name

ROOT = Path(__file__).resolve().parents[1]
EXPORT = OUT_DIR / "bbg_dec_corn_export.xlsx"
INTERIM = ROOT / "data" / "interim"
COLS = ["date", "settle", "px_last", "volume", "open_int"]  # same order as FIELDS after the date


def _to_date(s: pd.Series) -> pd.Series:
    """Excel may hand back real dates or serial numbers (days since 1899-12-30)."""
    num = pd.to_numeric(s, errors="coerce")
    as_serial = pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce")
    as_text = pd.to_datetime(s.where(num.isna()), errors="coerce")
    return as_serial.fillna(as_text).dt.normalize()


def read_contract(sheets: dict, year: int) -> tuple[pd.DataFrame, str]:
    """One CZyy sheet -> tidy rows. Returns (frame, problem); problem is '' when fine."""
    name = sheet_name(year)
    if name not in sheets:
        return pd.DataFrame(), "sheet missing"
    raw = sheets[name].iloc[1:, :len(COLS)].copy()  # row 0 holds our headers
    if raw.dropna(how="all").empty:
        return pd.DataFrame(), "empty: not refreshed, or saved without Paste Values?"
    raw.columns = COLS[:raw.shape[1]]
    first = str(raw.iloc[0, 0])
    if first.startswith(("#N/A", "=BDH", "#NAME")):  # not refreshed, bad ticker, or formulas only
        return pd.DataFrame(), f"no data ({first[:40]})"
    df = raw.dropna(how="all").copy()
    df["date"] = _to_date(df["date"])
    for c in COLS[1:]:
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    df = df.dropna(subset=["date"])
    df.insert(0, "contract_year", year)
    return df, ""


def load_export(path: Path = EXPORT) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All contracts -> (daily, coverage report)."""
    sheets = pd.read_excel(path, sheet_name=None, header=None, engine="calamine")
    frames, report = [], []
    for y in YEARS:
        df, problem = read_contract(sheets, y)
        if len(df):
            frames.append(df)
        report.append({"contract_year": y, "rows": len(df), "problem": problem,
                       "first": df["date"].min() if len(df) else pd.NaT,
                       "last": df["date"].max() if len(df) else pd.NaT})
    daily = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["contract_year"] + COLS)
    # Settlement is the official close; fall back to last trade only where settle is missing.
    daily["price_source"] = daily["settle"].notna().map({True: "settle", False: "px_last"})
    daily["settle"] = daily["settle"].fillna(daily["px_last"])
    return daily, pd.DataFrame(report)


def validate(daily: pd.DataFrame) -> list[str]:
    """Sanity checks; returns human-readable problems (empty list = clean)."""
    issues = []
    if daily.empty:
        return ["no data at all"]
    if daily.duplicated(["contract_year", "date"]).any():
        issues.append(f"{daily.duplicated(['contract_year', 'date']).sum()} duplicate (contract, date) rows")
    wrong_year = daily[daily["date"].dt.year != daily["contract_year"]]
    if len(wrong_year):
        issues.append(f"{len(wrong_year)} rows dated outside their contract year")
    bad = daily[(daily["settle"] < 100) | (daily["settle"] > 1000)]  # cents/bu; corn 2000-2025 ~ 180-830
    if len(bad):
        issues.append(f"{len(bad)} settles outside 100-1000 c/bu (units? bad rows?)")
    d = daily.sort_values(["contract_year", "date"])
    jumps = d.groupby("contract_year")["settle"].pct_change().abs()
    # Corn's daily limit is usually <10% of price (only expanded limits at ~2000 prices exceed
    # 12%), so a bigger move is most likely a bad row: listed for a manual look.
    big = d[jumps > 0.12]
    if len(big):
        rows = ", ".join(f"{r.contract_year}:{r.date:%Y-%m-%d}" for r in big.head(10).itertuples())
        issues.append(f"{len(big)} day-on-day moves above 12%: {rows}")
    n_last = int((daily["price_source"] == "px_last").sum())
    if n_last:
        issues.append(f"{n_last} rows use PX_LAST because PX_SETTLE was blank")
    return issues


def cross_check_yahoo(daily: pd.DataFrame) -> pd.DataFrame:
    """Oct/Nov report days: Yahoo ZC=F is the Dec contract then, so prices should nearly agree."""
    cal = pd.read_csv(INTERIM / "release_calendar.csv", parse_dates=["report_date"])
    yahoo = pd.read_csv(INTERIM / "corn_futures_front.csv", parse_dates=["date"]).set_index("date")["close"]
    on = cal[cal["month"].isin(["Oct", "Nov"])][["year", "report_date"]]
    m = on.merge(daily, left_on=["year", "report_date"], right_on=["contract_year", "date"])
    m["yahoo_close"] = m["report_date"].map(yahoo)
    m["diff_c"] = m["settle"] - m["yahoo_close"]
    return m[["year", "report_date", "settle", "yahoo_close", "diff_c"]]


def report_trades(daily: pd.DataFrame) -> pd.DataFrame:
    """Dec settle at entry (last session before the report) and at the report-day close.

    Same year's Dec contract for every Aug-Nov report. Return in % and in cents/bu
    (1 c/bu = $50 per 5,000-bu contract). No signal here: this is the market leg only.
    """
    cal = pd.read_csv(INTERIM / "release_calendar.csv", parse_dates=["report_date", "entry_date"])
    px = daily.set_index(["contract_year", "date"])["settle"]
    t = cal[["year", "month", "report_date", "entry_date", "note"]].copy()
    t["entry_settle"] = [px.get((y, d)) for y, d in zip(t["year"], t["entry_date"])]
    t["exit_settle"] = [px.get((y, d)) for y, d in zip(t["year"], t["report_date"])]
    t["move_c"] = t["exit_settle"] - t["entry_settle"]
    t["ret_pct"] = 100 * t["move_c"] / t["entry_settle"]
    t["usd_per_contract"] = 50 * t["move_c"]
    return t


def load_consensus(path: Path = EXPORT) -> pd.DataFrame:
    """Filled Consensus rows + the consensus-implied revision r_cons = survey avg - USDA's previous
    number. Rows whose survey_date is not before the report date are dropped (point-in-time)."""
    sheets = pd.read_excel(path, sheet_name=None, engine="calamine")
    c = sheets.get("Consensus")
    if c is None or "survey_avg_bu" not in c:
        return pd.DataFrame()
    c = c.dropna(subset=["survey_avg_bu"]).copy()
    if c.empty:
        return c
    c["survey_avg_bu"] = pd.to_numeric(c["survey_avg_bu"], errors="coerce")
    tgt = pd.read_csv(INTERIM / "release_calendar.csv", parse_dates=["report_date"])
    c = c.merge(tgt[["year", "month", "report_date"]], on=["year", "month"], how="left")
    if "survey_date" in c:
        c["survey_date"] = _to_date(c["survey_date"])
        late = c["survey_date"].notna() & (c["survey_date"] >= c["report_date"])
        if late.any():
            print(f"dropping {int(late.sum())} consensus rows dated on/after the report")
        c = c[~late]
    return c


def main(path: Path = EXPORT) -> None:
    daily, cover = load_export(path)
    print(cover.to_string(index=False))
    for msg in validate(daily) or ["validation: clean"]:
        print("-", msg)
    INTERIM.mkdir(exist_ok=True)
    daily.to_csv(INTERIM / "dec_corn_daily.csv", index=False)

    xc = cross_check_yahoo(daily)
    if len(xc):
        print(f"\nYahoo cross-check on {len(xc)} Oct/Nov report days: median |diff| "
              f"{xc['diff_c'].abs().median():.2f} c, max {xc['diff_c'].abs().max():.2f} c")

    trades = report_trades(daily)
    trades.to_csv(INTERIM / "dec_corn_report_trades.csv", index=False)
    have = trades["ret_pct"].notna()
    print(f"report trades priced: {int(have.sum())}/{len(trades)}"
          + (f"; missing: {list(zip(trades.loc[~have, 'year'], trades.loc[~have, 'month']))}" if (~have).any() else ""))

    con = load_consensus(path)
    if len(con):
        con.to_csv(INTERIM / "consensus_yield.csv", index=False)
    print(f"consensus rows filled: {len(con)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else EXPORT)
