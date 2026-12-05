# corn-wasde-edge: guide for Claude Code

## The project
Predict USDA's monthly revision to the US national corn yield, r_{y,m} = Y_{y,m} − Y_{y,m−1}
(bu/acre), at each Crop Production/WASDE report Aug–Nov, 2000–2025. Use a weekly
state-level yield nowcast (crop condition + weather). Decision: a trader goes long/short/flat
December corn (CBOT ZC) at the close the day before the report, and exits at the report-day close.
Expect a cut → long; expect a raise → short.
Full design: https://claude.ai/artifact/WKLMHJ7TTnGPk66PgfvgZd

## Hard rules (do not break)
- **Point-in-time:** a forecast for report (y, m) uses only data published before that report.
  NASS condition = Monday release; Drought Monitor = Thursday release of the Tuesday map;
  weather up to the day before; USDA's previous estimate as first published.
- **Split:** tune/develop on 2000–2011 only. The 2012–2025 test set is used ONCE at the end,
  refitting each season on all earlier seasons (expanding window). Never print or plot test-set
  results during development.
- **CV by whole season:** never split weeks or reports of the same year across train and validation.
- **Trend** is fitted on past seasons only. **Acre weights** come from the June Acreage report, not final acres.
- **Pre-registered success rules** (README): nowcast MAE ≥10% better than trend; revision
  direction hit rate >55% and above the crop-condition baseline; mean trade P&L >0 after costs,
  with a bootstrap interval.
- **Models in order** (each must beat the previous one to stay): trend → trend + condition (OLS)
  → Ridge/Lasso (standardise inside a Pipeline, λ by inner CV) → LightGBM only if time remains.
  Surface pressure is a test feature: keep it only if Lasso keeps it.

## Working style (the owner is a 2nd-year econ student heading to quant/commodity trading)
- He knows OLS, Ridge, Lasso, time-series CV and baselines. He has not seen trees/boosting, SHAP or
  Diebold-Mariano: flag new methods and link them to ERM/loss/regularisation.
- Write the code, then explain each key choice in 2–4 sentences, so he can defend it in an interview.
- Add 1–2 lines of genuine commodity-desk context where it fits.
- Small, readable functions; cache raw downloads in data/raw/ (gitignored); tidy outputs in data/interim/.
- Never commit .env (holds NASS_API_KEY).

## Status (5 Dec 2026)
- Done: target parsed (src/ingest_nass.py: 76 Sep–Nov revisions; Oct 2013/2025 missing → Nov vs Sep).
  Momentum check (2000–2011): the next revision has the same sign ~15/23 times.
- Downloaders RUN OK on the laptop (5 Dec 2026, .venv, Python 3.12). Outputs in data/interim/:
  nass_condition 85,209 rows (46 states + US); nass_progress 50,282; nass_yield_forecasts 4,600
  (US Aug–Nov matches the track record 102/102); corn_futures_front 6,370 days (from 17 Jul 2000);
  cot_corn_legacy 1,509 wks; cot_corn_disagg 1,069 wks; drought_monitor 13,570 (10 states × 1,357
  maps); weather_daily 55,640 (10 states × 26 yrs × 214 days, no nulls).
  Fix: ingest_weather retries connection resets/5xx; drought skipped on rerun unless --force-drought.
- Drought Monitor cleanup for features: rename column `None` → pct_no_drought; D0–D4 are cumulative;
  available_date = MapDate (Tuesday) + 2 days (Thursday release).
- TODO July WASDE corn yield 2000–2025 (needed for the August event r = Aug − July WASDE):
  WASDE text files are on ESMIS, listing at
  https://esmis.nal.usda.gov/publication/world-agricultural-supply-and-demand-estimates?page=N
  (~71 pages, ~10 releases each), files named wasde07YY.txt. In recent files the US corn row is the
  3rd "Yield per Harvested Acre" line (values ~150–190), and the last number is the July projection
  (e.g. 2026: "179.3 186.5 183.0* 183.0*" → 183.0). Older formats may differ: verify a few years by hand.
- TODO release calendar: exact Crop Production release date for each (year, month).
- Next: DuckDB tables, features (GDD, killing degree days >30°C, VPD, precip vs normal, %G/E and its
  change, silking stage), Baseline A/B, Ridge, national aggregation.
