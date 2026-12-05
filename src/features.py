"""Point-in-time features per (report, state) and national (US), from data/corn.duckdb.

One row per Crop Production report x state (14 weather states) + one US row per report.
Guarantee: features_for_report() first drops every input row with available_date >= report_date,
then computes everything from what is left. truncation_test() re-runs reports on tables cut at the
report date and checks the result is identical (it would not be if anything leaked).

Two kinds of feature, because the target is a REVISION (new information since USDA's last number):
  level   state of the crop at the cutoff        e.g. ge (% good+excellent), kdd_season
  new     what changed since the previous cutoff e.g. d_ge, kdd_new  (previous cutoff = previous
          report date; for Aug the July WASDE date, the number Aug is revised from)

Weather (daily, season day 0 = 1 Apr):
  gdd  growing degree days, base 10 C, Tmax capped at 30 C, Tmin floored at 10 C (the 86/50 F rule)
  kdd  'killing' degree days = sum of max(Tmax - 30 C, 0): heat above 30 C hurts yield sharply,
       most of all around silking (Schlenker & Roberts 2009). Tmax-based approximation.
  *_anom = value - normal, normal = mean of the SAME calendar window in all EARLIER seasons
       (1991 onwards): a point-in-time normal, like the trend.
Run:  python -m src.db && python -m src.features
"""
import warnings

import duckdb
import numpy as np
import pandas as pd

from src.db import DB, INTERIM
from src.ingest_weather import POINTS

STATES = list(POINTS)                      # 14 weather states
US = "US TOTAL"
FIRST_YEAR = 2000                          # features start here; earlier weather = normals only
SEASON_DAYS = 214                          # 1 Apr .. 31 Oct
CI_WEIGHTS = {"VERY POOR": 1, "POOR": 2, "FAIR": 3, "GOOD": 4, "EXCELLENT": 5}
WEATHER_VARS = {"tmax": "temperature_2m_max", "tmin": "temperature_2m_min",
                "prcp": "precipitation_sum", "vpd": "vapour_pressure_deficit_max",
                "sm_rz": "soil_moisture_7_to_28cm_mean", "sp": "surface_pressure_mean"}
# nanmean over zero earlier seasons -> NaN normal (expected for the first season): no warning.
warnings.filterwarnings("ignore", message="Mean of empty slice")
TABLES = ["calendar", "july_wasde", "condition", "progress", "weather_daily", "drought", "acreage"]


def load_tables(db_path=DB) -> dict[str, pd.DataFrame]:
    con = duckdb.connect(str(db_path), read_only=True)
    t = {name: con.execute(f"SELECT * FROM {name}").df() for name in TABLES}
    con.close()
    return t


def report_cutoffs(t: dict) -> pd.DataFrame:
    """Each report with its cutoff (= report_date) and the previous cutoff in the season."""
    cal = t["calendar"].sort_values("report_date").copy()
    cal["prev_cutoff"] = cal.groupby("year")["report_date"].shift()
    jul = t["july_wasde"].set_index("year")["release_date"]
    aug = cal["month"] == "Aug"
    cal.loc[aug, "prev_cutoff"] = cal.loc[aug, "year"].map(jul)
    return cal[["year", "month", "report_date", "prev_cutoff"]].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Weather: [state, year, season-day] cubes with cumulative sums -> any window in O(1)
# ---------------------------------------------------------------------------
def weather_cubes(w: pd.DataFrame) -> tuple[dict, list, list]:
    w = w[w["state"].isin(STATES)].copy()
    w["year"] = w["date"].dt.year
    w["s"] = (w["date"] - pd.to_datetime(w["year"].astype(str) + "-04-01")).dt.days
    w["gdd"] = ((w[WEATHER_VARS["tmax"]].clip(upper=30) + w[WEATHER_VARS["tmin"]].clip(lower=10)) / 2
                - 10).clip(lower=0)
    w["kdd"] = (w[WEATHER_VARS["tmax"]] - 30).clip(lower=0)
    for short, col in WEATHER_VARS.items():
        w[short] = w[col]
    years = sorted(w["year"].unique())
    st_i = {s: i for i, s in enumerate(STATES)}
    yr_i = {y: i for i, y in enumerate(years)}
    cubes = {}
    for v in ["gdd", "kdd", "prcp", "vpd", "sm_rz", "sp"]:
        a = np.full((len(STATES), len(years), SEASON_DAYS), np.nan)
        a[w["state"].map(st_i), w["year"].map(yr_i), w["s"]] = w[v]
        # cum[..., k] = sum of days < k. A NaN (a day not yet public) poisons only LATER sums.
        cubes[v] = np.concatenate([np.zeros(a.shape[:2] + (1,)), np.cumsum(a, axis=2)], axis=2)
    return cubes, STATES, years


def _win(cum: np.ndarray, s0: int, s1: int, how: str) -> np.ndarray:
    """Window [s0, s1) over the last axis, for every leading index. NaN if empty."""
    s0, s1 = max(0, s0), min(SEASON_DAYS, s1)
    if s1 <= s0:
        return np.full(cum.shape[:-1], np.nan)
    tot = cum[..., s1] - cum[..., s0]
    return tot / (s1 - s0) if how == "mean" else tot


def season_day(date: pd.Timestamp, year: int) -> int:
    return int((pd.Timestamp(date) - pd.Timestamp(f"{year}-04-01")).days)


def weather_features(cubes: dict, years: list, year: int, cut: int, prev: int,
                     silk50: dict) -> pd.DataFrame:
    """Per state: levels to the cutoff, new since the previous cutoff, anomalies vs earlier years.

    cut / prev are season-day indices; weather days < cut are public (day before report included).
    """
    yi = years.index(year)
    windows = {  # name: (variable, start day, end day, sum|mean)
        "gdd_season": ("gdd", season_day(f"{year}-05-01", year), cut, "sum"),
        "kdd_season": ("kdd", season_day(f"{year}-05-01", year), cut, "sum"),
        "prcp_season": ("prcp", season_day(f"{year}-06-01", year), cut, "sum"),
        "vpd_season": ("vpd", season_day(f"{year}-07-01", year), cut, "mean"),
        "kdd_30d": ("kdd", cut - 30, cut, "sum"),
        "prcp_30d": ("prcp", cut - 30, cut, "sum"),
        "sm_rz_14d": ("sm_rz", cut - 14, cut, "mean"),
        "sp_30d": ("sp", cut - 30, cut, "mean"),          # test feature: keep only if Lasso keeps it
        "kdd_new": ("kdd", prev, cut, "sum"),
        "gdd_new": ("gdd", prev, cut, "sum"),
        "prcp_new": ("prcp", prev, cut, "sum"),
    }
    out = pd.DataFrame({"state": STATES})
    for name, (v, s0, s1, how) in windows.items():
        vals = _win(cubes[v], s0, s1, how)                 # [state, year]
        out[name] = vals[:, yi]
        out[name + "_anom"] = vals[:, yi] - np.nanmean(vals[:, :yi], axis=1)  # earlier years only
    # Heat around pollination: +-14 days of the state's 50%-silked date, clipped at the cutoff.
    kdd_silk, kdd_silk_anom = [], []
    for i, st in enumerate(STATES):
        s = silk50.get(st)
        if s is None or np.isnan(s) or s >= cut:
            kdd_silk.append(np.nan); kdd_silk_anom.append(np.nan); continue
        vals = _win(cubes["kdd"][i], int(s) - 14, min(int(s) + 14, cut), "sum")
        kdd_silk.append(vals[yi]); kdd_silk_anom.append(vals[yi] - np.nanmean(vals[:yi]))
    out["kdd_silk"], out["kdd_silk_anom"] = kdd_silk, kdd_silk_anom
    return out


# ---------------------------------------------------------------------------
# Condition, progress, drought
# ---------------------------------------------------------------------------
def condition_snapshot(cond: pd.DataFrame, year: int, cutoff) -> pd.DataFrame:
    """Latest public week of the season before `cutoff`: ge = %G+E, ci = 1-5 condition index."""
    c = cond[(cond["year"] == year) & (cond["available_date"] < cutoff)]
    if c.empty:
        return pd.DataFrame(columns=["state", "ge", "ci", "cond_week"])
    last = c.groupby("state")["week_ending"].transform("max")
    c = c[c["week_ending"] == last]
    # NASS leaves a category blank when it is 0% (e.g. no EXCELLENT in TX 2011; complete weeks
    # always sum to 100), so blank = 0, else G+E and the index turn NaN.
    wide = (c.pivot_table(index=["state", "week_ending"], columns="category", values="pct")
            .fillna(0).reset_index())
    wide["ge"] = wide.get("GOOD", 0) + wide.get("EXCELLENT", 0)
    wide["ci"] = sum(wide.get(k, 0) * w for k, w in CI_WEIGHTS.items()) / 100
    return wide.rename(columns={"week_ending": "cond_week"})[["state", "ge", "ci", "cond_week"]]


def progress_snapshot(prog: pd.DataFrame, year: int, cutoff) -> tuple[pd.DataFrame, dict]:
    """Latest % silking / dented / mature, and the 50%-silked date (season day) by interpolation."""
    p = prog[(prog["year"] == year) & (prog["available_date"] < cutoff)]
    rows, silk50 = [], {}
    for st, g in p.groupby("state"):
        row = {"state": st}
        for stage in ["SILKING", "DENTED", "MATURE"]:
            s = g[g["stage"] == stage].sort_values("week_ending")
            # NASS starts publishing a stage only once it begins: before that it is 0%, not unknown.
            row[f"{stage.lower()}_pct"] = s["pct"].iloc[-1] if len(s) else 0.0
        s = g[g["stage"] == "SILKING"].sort_values("week_ending")
        hit = s[s["pct"] >= 50]
        if len(hit):
            k = s.index.get_loc(hit.index[0])
            d1, p1 = hit["week_ending"].iloc[0], hit["pct"].iloc[0]
            if k > 0:
                d0, p0 = s["week_ending"].iloc[k - 1], s["pct"].iloc[k - 1]
                d1 = d0 + (d1 - d0) * (50 - p0) / max(p1 - p0, 1e-9)
            silk50[st] = season_day(d1, year)
        row["silk50_day"] = silk50.get(st, np.nan)
        rows.append(row)
    return pd.DataFrame(rows), silk50


def drought_snapshot(dr: pd.DataFrame, cutoff) -> pd.DataFrame:
    d = dr[dr["available_date"] < cutoff]
    d = d[d["map_date"] == d.groupby("state")["map_date"].transform("max")]
    return d[["state", "pct_d2", "dsci"]]


# ---------------------------------------------------------------------------
def features_for_report(t: dict, rep: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(state rows, US row) for one report, from data public before rep.report_date ONLY."""
    cutoff, prev = rep["report_date"], rep["prev_cutoff"]
    vis = {k: (v[v["available_date"] < cutoff] if "available_date" in v else v) for k, v in t.items()}
    y = rep["year"]

    cond_now, cond_prev = condition_snapshot(vis["condition"], y, cutoff), \
        condition_snapshot(vis["condition"], y, prev)
    cond = cond_now.merge(cond_prev[["state", "ge", "ci"]], on="state", how="left", suffixes=("", "_prev"))
    cond["d_ge"] = cond["ge"] - cond["ge_prev"]
    cond["d_ci"] = cond["ci"] - cond["ci_prev"]
    cond["cond_age_days"] = (cutoff - cond["cond_week"]).dt.days   # staleness (shutdowns!)
    cond = cond.drop(columns=["ge_prev", "ci_prev"])

    prog, silk50 = progress_snapshot(vis["progress"], y, cutoff)
    dr_now, dr_prev = drought_snapshot(vis["drought"], cutoff), drought_snapshot(vis["drought"], prev)
    dr = dr_now.merge(dr_prev.rename(columns={"pct_d2": "_d2", "dsci": "_dsci"}), on="state", how="left")
    dr["d_dsci"] = dr["dsci"] - dr["_dsci"]
    dr = dr.drop(columns=["_d2", "_dsci"])

    cubes, _, years = weather_cubes(vis["weather_daily"])
    wx = weather_features(cubes, years, y, season_day(cutoff, y), season_day(prev, y), silk50)

    acre = vis["acreage"][vis["acreage"]["year"] == y][["state", "share_harvested"]]
    st = (pd.DataFrame({"state": STATES}).merge(cond, on="state", how="left")
          .merge(prog, on="state", how="left").merge(dr, on="state", how="left")
          .merge(wx, on="state", how="left").merge(acre, on="state", how="left"))

    # US row: NASS's own US condition/progress; weather & drought = acre-weighted mean of the 14.
    us = {"state": US, "share_harvested": 1.0}
    for df in (cond, prog):
        r = df[df["state"] == US]
        if len(r):
            us.update(r.iloc[0].drop("state").to_dict())
    w = st["share_harvested"] / st["share_harvested"].sum()
    for col in list(dr.columns.drop("state")) + list(wx.columns.drop("state")):
        ok = st[col].notna()
        us[col] = float((st.loc[ok, col] * w[ok]).sum() / w[ok].sum()) if ok.any() else np.nan
    us["weather_acre_coverage"] = float(st["share_harvested"].sum())

    keys = {"year": y, "month": rep["month"], "report_date": cutoff}
    st = st.assign(**keys)
    us_df = pd.DataFrame([us]).assign(**keys)
    return st, us_df


def build_features(t: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    reps = report_cutoffs(t)
    reps = reps[reps["year"] >= FIRST_YEAR]
    parts = [features_for_report(t, r) for _, r in reps.iterrows()]
    st = pd.concat([p[0] for p in parts], ignore_index=True)
    us = pd.concat([p[1] for p in parts], ignore_index=True)
    lead = ["year", "month", "report_date", "state"]
    return st[lead + [c for c in st if c not in lead]], us[lead + [c for c in us if c not in lead]]


def truncation_test(t: dict, n: int = 12, seed: int = 0) -> int:
    """Leak test: for random reports, cut every table at the report date and recompute. Any
    difference means a feature used data from on/after the report date. Returns #mismatches."""
    reps = report_cutoffs(t)
    reps = reps[reps["year"] >= FIRST_YEAR].sample(n, random_state=seed)
    bad = 0
    for _, r in reps.iterrows():
        cut = {k: (v[v["available_date"] < r["report_date"]] if "available_date" in v else v)
               for k, v in t.items()}
        a, b = features_for_report(t, r), features_for_report(cut, r)
        for x, z in zip(a, b):
            if not x.reset_index(drop=True).equals(z.reset_index(drop=True)):
                bad += 1
                print(f"  LEAK? {r['year']} {r['month']}")
    return bad


if __name__ == "__main__":
    tables = load_tables()
    st, us = build_features(tables)
    st.to_csv(INTERIM / "features_state.csv", index=False)
    us.to_csv(INTERIM / "features_us.csv", index=False)
    con = duckdb.connect(str(DB))
    for name, df in [("features_state", st), ("features_us", us)]:
        con.register("df", df)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM df")
        con.unregister("df")
    con.close()
    print(f"features_state: {st.shape}, features_us: {us.shape}")
    print("truncation test mismatches:", truncation_test(tables))
