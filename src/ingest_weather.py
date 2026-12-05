"""Open-Meteo historical (ERA5) daily weather for corn-belt points, Apr-Oct 2000-2025.

Run on your laptop:  python -m src.ingest_weather   (Drought Monitor first, then Open-Meteo)
Raw JSON is cached per (point, year), so a rerun resumes after a rate-limit stop.

Points: 2 rough corn-area points per state for the top-14 corn states (~90% of US harvested
acres; approximate, from where corn is concentrated). Refinement later: weight by NASS county
production.
"""
import io
import json
import time
from pathlib import Path

import pandas as pd
import requests

URL = "https://archive-api.open-meteo.com/v1/archive"
RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "weather"
# 1991-1999 are pre-sample years used ONLY to build point-in-time weather normals (a season's
# "normal" = mean of earlier seasons, so 2000 needs history too). Features start in 2000.
YEARS = range(1991, 2026)

# Verified names (test call 5 Dec 2026). Pressure is a test feature only: keep it if Lasso keeps it.
DAILY = [
    "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
    "relative_humidity_2m_mean", "vapour_pressure_deficit_max",
    "soil_moisture_0_to_7cm_mean", "soil_moisture_7_to_28cm_mean",
    "et0_fao_evapotranspiration", "surface_pressure_mean",
]

POINTS = {  # state: [(lat, lon), ...]
    "IOWA": [(42.6, -93.6), (41.3, -94.8)],
    "ILLINOIS": [(40.6, -89.2), (41.5, -88.6)],
    "NEBRASKA": [(41.0, -97.5), (40.6, -99.0)],
    "MINNESOTA": [(44.3, -94.5), (43.8, -93.0)],
    "INDIANA": [(40.5, -86.3), (39.6, -86.9)],
    "SOUTH DAKOTA": [(43.8, -97.5), (44.8, -98.3)],
    "KANSAS": [(39.0, -97.5), (37.8, -100.5)],
    "OHIO": [(40.5, -83.5), (41.0, -84.2)],
    "WISCONSIN": [(43.0, -89.5), (44.0, -90.5)],
    "MISSOURI": [(39.6, -93.0), (39.3, -91.3)],
    # Added 5 Dec 2026: next 4 by June-Acreage share (10 states alone covered only 77-83%).
    "NORTH DAKOTA": [(46.9, -97.2), (46.3, -98.0)],   # Red River Valley, SE ND
    "MICHIGAN": [(42.3, -85.2), (43.3, -83.5)],       # south-central MI, Saginaw/Thumb
    "TEXAS": [(36.0, -102.0), (31.0, -97.3)],         # Panhandle (irrigated), Blacklands
    "KENTUCKY": [(37.6, -87.4), (36.9, -87.5)],       # western KY (Green River, Pennyrile)
}


def _fetch(lat: float, lon: float, year: int) -> dict:
    params = {
        "latitude": lat, "longitude": lon,
        "start_date": f"{year}-04-01", "end_date": f"{year}-10-31",
        "daily": ",".join(DAILY), "timezone": "America/Chicago",
    }
    for attempt in range(6):
        try:
            r = requests.get(URL, params=params, timeout=120)
        except (requests.ConnectionError, requests.Timeout) as e:  # resets, dropped TLS handshakes
            wait = 10 * (attempt + 1)
            print(f"  {type(e).__name__} at ({lat}, {lon}) {year}, retry in {wait}s")
            time.sleep(wait)
            continue
        if r.status_code == 429:  # free tier: per-minute / per-hour limits
            wait = 60 * (attempt + 1)
            print(f"  rate limited, sleeping {wait}s")
            time.sleep(wait)
            continue
        if r.status_code >= 500:  # transient server error
            time.sleep(10 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("Still failing after 6 tries; rerun later (cached files are kept).")


def download_all(offline: bool = False) -> pd.DataFrame:
    """Fetch missing (point, year) files, then build the state daily table.

    offline=True: no requests, build from the cache only (e.g. while rate limited). Missing
    files are skipped and counted; only pre-sample normal years should ever be missing.
    """
    RAW.mkdir(parents=True, exist_ok=True)
    frames, missing = [], []
    for state, pts in POINTS.items():
        for i, (lat, lon) in enumerate(pts):
            for y in YEARS:
                f = RAW / f"{state.replace(' ', '_')}_{i}_{y}.json"
                if not f.exists() and offline:
                    missing.append(f.name)
                    continue
                if not f.exists():
                    f.write_text(json.dumps(_fetch(lat, lon, y)))
                    time.sleep(1.0)
                d = pd.DataFrame(json.loads(f.read_text())["daily"])
                d["state"], d["point"] = state, i
                frames.append(d)
        print(f"{state} done")
    df = pd.concat(frames, ignore_index=True).rename(columns={"time": "date"})
    df["date"] = pd.to_datetime(df["date"])
    # A state-year with only some of its points cached would average a different set of points
    # than other years: drop it (only happens offline).
    df["year"] = df["date"].dt.year
    n_pts = df.groupby(["state", "year"])["point"].transform("nunique")
    df = df[n_pts == df["state"].map(lambda s: len(POINTS[s]))].drop(columns="year")
    # State daily value = mean over its points
    daily = df.drop(columns="point").groupby(["state", "date"], as_index=False).mean()
    out = RAW.parents[1] / "interim"
    out.mkdir(exist_ok=True)
    daily.to_csv(out / "weather_daily.csv", index=False)
    print(f"weather_daily: {len(daily):,} rows"
          + (f" ({len(missing)} cached files missing: run again without --offline later)" if missing else ""))
    return daily




# ---------------------------------------------------------------------------
# US Drought Monitor (weekly, Tuesday valid date, released Thursday). Starts Jan 2000.
# Point-in-time: a map dated Tuesday t is public on Thursday t+2.
# ---------------------------------------------------------------------------
USDM = "https://usdmdataservices.unl.edu/api/StateStatistics/"
FIPS = {"IOWA": "19", "ILLINOIS": "17", "NEBRASKA": "31", "MINNESOTA": "27", "INDIANA": "18",
        "SOUTH DAKOTA": "46", "KANSAS": "20", "OHIO": "39", "WISCONSIN": "55", "MISSOURI": "29",
        "NORTH DAKOTA": "38", "MICHIGAN": "26", "TEXAS": "48", "KENTUCKY": "21"}


def download_drought() -> pd.DataFrame:
    """Per state and week: % area in D0..D4 (cumulative) and DSCI (0-500 severity index)."""
    frames = []
    for state, fips in FIPS.items():
        q = f"aoi={fips}&startdate=1/1/2000&enddate=12/31/2025&statisticsType=1"
        pct = pd.read_csv(io.StringIO(requests.get(
            USDM + "GetDroughtSeverityStatisticsByAreaPercent?" + q, timeout=120).text))
        dsci = pd.read_csv(io.StringIO(requests.get(USDM + "GetDSCI?" + q, timeout=120).text))
        pct.columns = [c.strip() for c in pct.columns]
        dsci.columns = [c.strip() for c in dsci.columns]
        m = pct.merge(dsci, on=[c for c in pct.columns if c in dsci.columns], how="left")
        m["state"] = state
        frames.append(m)
        time.sleep(0.5)
    df = pd.concat(frames, ignore_index=True)
    out = RAW.parents[1] / "interim"
    out.mkdir(exist_ok=True)
    df.to_csv(out / "drought_monitor.csv", index=False)
    print(f"drought: {len(df):,} rows; columns: {list(df.columns)}")
    return df


if __name__ == "__main__":
    import sys

    offline = "--offline" in sys.argv   # build from cache only, no requests (rate limited)
    if not offline and ("--force-drought" in sys.argv
                        or not (RAW.parents[1] / "interim" / "drought_monitor.csv").exists()):
        download_drought()   # fast (~20 calls); skipped on reruns once the csv exists
    download_all(offline=offline)   # slow (Open-Meteo)
