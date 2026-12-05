"""Build data/corn.duckdb from the tidy CSVs in data/interim/.

Every table has `available_date`: the calendar day by whose END the data was public. The
point-in-time rule for report (y, m) is then ONE filter, applied the same way everywhere:

    available_date < report_date        (strict: anything released on report day is excluded,
                                         even if it came out before the report: conservative)

Release rules used (the Crop Production report is out at 8:30 ET until 2012, noon ET since):
  condition, progress  NASS Crop Progress, Monday 4 pm ET for the week ending Sunday; Tuesday when
                       Monday is a federal holiday (Labor Day, Columbus Day, Veterans Day).
                       So it is never usable on its own release day.
  weather              day d is complete at the end of day d -> available d, so a report uses
                       weather up to and including the day before ("up to the day before").
  drought              map valid Tuesday, released Thursday -> map_date + 2.
  cot                  positions as of Tuesday, released Friday 3:30 pm ET (Monday if Friday is a
                       holiday) -> next business day on/after Friday.
  acreage, july_wasde  their release dates (late June / July: always before Aug).
  state_yield          monthly forecast -> that month's report_date; final 'YEAR' value ->
                       31 Jan of the next year (Annual Crop Production is ~10-12 Jan; conservative).
  futures_front        the session's close -> its own date (end of day).

Run:  python -m src.db        (rebuilds the file from scratch; takes seconds)
"""
from pathlib import Path

import duckdb
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

ROOT = Path(__file__).resolve().parents[1]
INTERIM = ROOT / "data" / "interim"
DB = ROOT / "data" / "corn.duckdb"
FED_BDAY = CustomBusinessDay(calendar=USFederalHolidayCalendar())
MONTH_NUM = {"Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11}


def _read(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(INTERIM / f"{name}.csv", **kw)


def next_fed_business_day(dates: pd.Series, on_or_after: bool = False) -> pd.Series:
    """First US federal business day after (or on/after) each date."""
    d = pd.to_datetime(dates)
    if on_or_after:
        d = d - pd.Timedelta(days=1)
    uniq = pd.Series(d.unique())
    lookup = dict(zip(uniq, [x + FED_BDAY for x in uniq]))  # offset per unique date (fast)
    return d.map(lookup)


# ---------------------------------------------------------------------------
# One builder per table: tidy frame with an available_date column
# ---------------------------------------------------------------------------
def calendar() -> pd.DataFrame:
    c = _read("release_calendar", parse_dates=["report_date", "entry_date", "wasde_date"])
    c["month_num"] = c["month"].map(MONTH_NUM)
    return c[["year", "month", "month_num", "report_date", "entry_date", "wasde_date", "note"]]


def target(cal: pd.DataFrame) -> pd.DataFrame:
    """r = this report's US yield - USDA's previous published US yield (same season).

    Aug: previous = July WASDE (a projection). Sep-Nov: previous Crop Production forecast, which
    after a cancelled October (2013, 2025) is September. Yields as first published (track record).
    """
    from src.ingest_nass import parse_track_record

    tr = parse_track_record().dropna(subset=["yield_bu"])
    tr["month"] = tr["month"].astype(str)
    t = cal[["year", "month", "month_num", "report_date"]].merge(tr, on=["year", "month"], how="left")
    jul = _read("wasde_july_corn_yield")[["year", "july_wasde_yield"]]
    t = t.sort_values(["year", "month_num"])
    t["prev_yield_bu"] = t.groupby("year")["yield_bu"].shift()
    t["prev_source"] = t.groupby("year")["month"].shift()
    aug = t["month"] == "Aug"
    t.loc[aug, "prev_yield_bu"] = t.loc[aug, "year"].map(jul.set_index("year")["july_wasde_yield"])
    t.loc[aug, "prev_source"] = "Jul WASDE"
    t["r"] = (t["yield_bu"] - t["prev_yield_bu"]).round(1)
    t["available_date"] = t["report_date"]
    return t[["year", "month", "month_num", "report_date", "yield_bu", "prev_yield_bu",
              "prev_source", "r", "available_date"]]


def condition() -> pd.DataFrame:
    c = _read("nass_condition", parse_dates=["week_ending"])
    c["available_date"] = next_fed_business_day(c["week_ending"])
    return c


def progress() -> pd.DataFrame:
    p = _read("nass_progress", parse_dates=["week_ending"])
    p["available_date"] = next_fed_business_day(p["week_ending"])
    return p


def weather() -> pd.DataFrame:
    w = _read("weather_daily", parse_dates=["date"])
    w["available_date"] = w["date"]
    return w


def drought() -> pd.DataFrame:
    d = _read("drought_monitor")
    d["map_date"] = pd.to_datetime(d["MapDate"].astype(str), format="%Y%m%d")
    d = d.rename(columns={"None": "pct_none", "D0": "pct_d0", "D1": "pct_d1", "D2": "pct_d2",
                          "D3": "pct_d3", "D4": "pct_d4", "DSCI": "dsci"})
    d["available_date"] = d["map_date"] + pd.Timedelta(days=2)
    # pct_dK = % of area in drought class K OR WORSE (cumulative): pct_d0 = 100 - pct_none.
    return d[["state", "map_date", "pct_none", "pct_d0", "pct_d1", "pct_d2", "pct_d3", "pct_d4",
              "dsci", "available_date"]]


def acreage() -> pd.DataFrame:
    a = _read("june_acreage_corn", parse_dates=["release_date"])
    a["available_date"] = a["release_date"]
    return a


def july_wasde() -> pd.DataFrame:
    j = _read("wasde_july_corn_yield", parse_dates=["release_date"])
    j["available_date"] = j["release_date"]
    return j[["year", "release_date", "july_wasde_yield", "source_file", "available_date"]]


def state_yield(cal: pd.DataFrame) -> pd.DataFrame:
    """Quick Stats state + US yields: monthly forecasts and the final ('YEAR') estimate.

    Caveat: Quick Stats keeps the LATEST revision of the final value; the monthly forecasts are
    never revised. Finals are only used as training targets for past seasons.
    """
    y = _read("nass_yield_forecasts")
    y["month"] = y["period"].str.extract(r"(AUG|SEP|OCT|NOV)")[0].str.title()
    y["kind"] = y["month"].notna().map({True: "forecast", False: "final"})
    y = y.merge(cal[["year", "month", "report_date"]], on=["year", "month"], how="left")
    final = y["kind"] == "final"
    y.loc[final, "available_date"] = pd.to_datetime((y.loc[final, "year"] + 1).astype(str) + "-01-31")
    y.loc[~final, "available_date"] = y.loc[~final, "report_date"]
    # A forecast month with no report in the calendar (none expected) would get NaT: caught in checks.
    return y[["year", "state", "kind", "month", "yield_bu", "available_date"]]


def cot() -> pd.DataFrame:
    """Weekly positioning: legacy (speculators = non-commercials, from 1998) + managed money
    (disaggregated, from mid-2006). Net long in contracts and as % of open interest."""
    leg = _read("cot_corn_legacy", parse_dates=["report_date"])
    leg = leg[["report_date", "open_interest_all", "noncomm_positions_long_all",
               "noncomm_positions_short_all"]]
    dis = _read("cot_corn_disagg", parse_dates=["report_date"])
    dis = dis[["report_date", "m_money_positions_long_all", "m_money_positions_short_all"]]
    c = leg.merge(dis, on="report_date", how="left")
    c["noncomm_net"] = c["noncomm_positions_long_all"] - c["noncomm_positions_short_all"]
    c["mm_net"] = c["m_money_positions_long_all"] - c["m_money_positions_short_all"]
    c["noncomm_net_pct_oi"] = 100 * c["noncomm_net"] / c["open_interest_all"]
    c["mm_net_pct_oi"] = 100 * c["mm_net"] / c["open_interest_all"]
    friday = c["report_date"] + pd.to_timedelta((4 - c["report_date"].dt.day_of_week) % 7, unit="D")
    c["available_date"] = next_fed_business_day(friday, on_or_after=True)
    return c


def futures_front() -> pd.DataFrame:
    f = _read("corn_futures_front", parse_dates=["date"])
    f["available_date"] = f["date"]
    return f


def pit(con: duckdb.DuckDBPyConnection, table: str, year: int, month: str) -> pd.DataFrame:
    """Point-in-time view: rows of `table` public before report (year, month). Use this, not
    raw table reads, when building features for a report."""
    return con.execute(
        f"""SELECT t.* FROM {table} t, calendar c
            WHERE c.year = ? AND c.month = ? AND t.available_date < c.report_date""",
        [year, month]).df()


# ---------------------------------------------------------------------------
def build(db_path: Path = DB) -> dict[str, int]:
    cal = calendar()
    tables = {
        "calendar": cal, "target": target(cal), "july_wasde": july_wasde(),
        "condition": condition(), "progress": progress(), "weather_daily": weather(),
        "drought": drought(), "acreage": acreage(), "state_yield": state_yield(cal),
        "cot": cot(), "futures_front": futures_front(),
    }
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    for name, df in tables.items():
        con.register("df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
        con.unregister("df")
    con.close()
    return {k: len(v) for k, v in tables.items()}


def checks(db_path: Path = DB) -> list[str]:
    """Integrity checks; returns problems (empty = clean)."""
    con = duckdb.connect(str(db_path), read_only=True)
    issues = []
    for t in ["target", "july_wasde", "condition", "progress", "weather_daily", "drought",
              "acreage", "state_yield", "cot", "futures_front"]:
        n = con.execute(f"SELECT count(*) FROM {t} WHERE available_date IS NULL").fetchone()[0]
        if n:
            issues.append(f"{t}: {n} rows without available_date")
    keys = {"condition": "week_ending, state, category", "progress": "week_ending, state, stage",
            "weather_daily": "state, date", "drought": "state, map_date", "acreage": "year, state",
            "state_yield": "year, state, kind, month", "target": "year, month"}
    for t, k in keys.items():
        n = con.execute(f"SELECT count(*) - count(DISTINCT ({k})) FROM {t}").fetchone()[0]
        if n:
            issues.append(f"{t}: {n} duplicate keys on ({k})")
    n_r = con.execute("SELECT count(*) FROM target WHERE r IS NULL").fetchone()[0]
    if n_r:
        issues.append(f"target: {n_r} reports without a revision")
    # Same-day releases must be unusable: no Crop Progress release can fall on a Sunday/holiday.
    n_sun = con.execute("SELECT count(*) FROM condition WHERE dayofweek(available_date) IN (0, 6)").fetchone()[0]
    if n_sun:
        issues.append(f"condition: {n_sun} rows available on a weekend")
    con.close()
    return issues


if __name__ == "__main__":
    counts = build()
    for k, v in counts.items():
        print(f"{k:14s} {v:>8,}")
    for msg in checks() or ["checks: clean"]:
        print("-", msg)
