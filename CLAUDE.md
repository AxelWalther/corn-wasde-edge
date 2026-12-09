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
- Done: July WASDE US corn yield 2000–2025 (src/ingest_wasde.py -> data/interim/wasde_july_corn_yield.csv,
  26/26 years, matched line saved per year). Crawls ESMIS listing (folder ids not guessable).
  .txt where published; 2011–2016 only .xls (read with calamine); 2013 uses the ORIG file (as first
  published, not R1). Parser: first upper-case CORN block -> yield row -> last number (= July).
  Train Aug revisions (2000–2011): mean +0.1, mean |r| 4.7 bu, 5 cuts / 7 raises.
  By-product: data/interim/wasde_release_dates.csv (all WASDE dates since 1973).
- Done: release calendar (src/release_calendar.py -> data/interim/release_calendar.csv): 102 Crop
  Production reports Aug–Nov 2000–2025 (Oct 2013/2025 cancelled), all on the WASDE day and on a
  trading day. report_date = date PRINTED in each report (ESMIS listing wrong for Sep 2005);
  notices (2013 shutdown, 2018 link page, 9/11 suspension) filtered out. entry_date = previous
  session (from Yahoo ZC=F). `note` column flags special cases.
- Price data caveat: ZC=F is the front month: = Dec for Oct/Nov reports, Sep contract (close proxy)
  for Aug, thin expiring Sep contract for Sep reports (fake roll jump in 2008/2025). Dec prices:
  Bloomberg workbook ready (src/bloomberg_template.py -> data/bloomberg/; loader src/ingest_bloomberg.py,
  tested on a fake export; export not yet pulled). Databento (from 2010, settlement) is the fallback.
  Bloomberg data is gitignored (licence). Preferred trade rule: no tuned parameters (1 lot, sign of
  predicted revision) so pre-2010 prices are not needed for the pre-registered test.
- Done: June Acreage weights (src/ingest_acreage.py -> data/interim/june_acreage_corn.csv): 48 states +
  US, 2000–2025, as first published; states sum exactly to the US row every year.
  share_harvested = state grain-harvested acres / US (aggregation weight). The 10 weather states
  cover 77–83% of US harvested acres -> weather + drought extended to 14 states (added ND, MI,
  TX, KY; ~90%). Rest of US (~10%) = one block in the aggregation.
- Done: DuckDB (src/db.py -> data/corn.duckdb, rebuilt from data/interim/ in seconds). Tables:
  calendar, target (102 revisions; Aug vs July WASDE), july_wasde, condition, progress,
  weather_daily, drought, acreage, state_yield, cot, futures_front. EVERY table has available_date;
  point-in-time = `available_date < report_date` (strict); use db.pit(con, table, year, month).
  Crop Progress = next federal business day after week end (Tuesday after Columbus/Veterans/Labor
  Day). Shutdown weeks (Oct 2013, Oct–mid-Nov 2025) are absent in Quick Stats, not backfilled:
  Nov 2025 report's last condition week = 28 Sep. Fixed: progress stage HARVESTED mixed grain and
  silage -> SILAGE_HARVESTED split out. Weather available_date = the day itself (public at end of
  day), so a report uses weather through the day before.
- Done: features v1 (src/features.py -> features_state 1,428 rows = 102 reports × 14 states;
  features_us 102 rows; also as DuckDB tables). Levels at cutoff + "new since previous cutoff"
  (Aug: since July WASDE). Condition ge/ci/d_ge/d_ci/cond_age_days; progress silking/dented/
  mature pct + silk50_day; drought pct_d2/dsci/d_dsci; weather gdd/kdd(>30°C)/prcp/vpd/soil
  moisture/surface pressure (test) + kdd_silk (±14 d around 50% silking); *_anom vs mean of
  EARLIER seasons only (1991+). US row: NASS US condition/progress + acre-weighted weather/drought.
  truncation_test(): recompute on tables cut at report date -> 0 mismatches.
- OPEN: 1991–1999 weather (normals only) incomplete: 96 files missing (WI partly; MO, ND, MI, TX, KY
  none) after Open-Meteo rate limit. Rerun `python -m src.ingest_weather` later, then src.db and
  src.features. Until then those 5 states have no 2000 anomalies. `--offline` builds from cache.
- Done: baselines (src/nowcast.py; train 2000–2011, leave-one-season-out). MAE / hit rate:
  no_change 2.79 / –; A_trend 6.12 / 49%; B_cond 4.18 / 55%; B_delta (r ~ Δ%G/E) 2.66 / 68%
  (32/47, p≈0.01). Real bar = no_change and B_delta; Nov ≈ unpredictable (no_change MAE 1.45).
  Trend uses US finals 1980..y-1 (data/interim/us_final_yield.csv, latest-revised values).
  README now fixes evaluation definitions (B_delta = condition baseline, hit-rate rules, trade rule).
- Done: national Ridge/Lasso (src/models.py; nested LOSO, scaler in Pipeline, λ by inner LOSO,
  squared loss). Train MAE / hit: Lasso 2.51 / 66% (31/47), Ridge 2.62 / 64%, B_delta 2.66 / 68%.
  Paired loss-diff vs B_delta not significant (Lasso t=-0.72). Lasso keeps d_ci, kdd_season_anom,
  kdd_30d_anom, prcp_season_anom (sign NEGATIVE: suspicious), prev_dev; surface pressure 0/12
  folds -> dropped. Nov: every model worse than no_change.
- Rainfall sign: negative only conditional on %G/E (wet years: ratings overstate yield); driven by
  2010 (coef -0.69 -> -0.08 without it). Kept, not removed by hand. Idea: night Tmin in grain fill.
- State-level model (src/state_model.py): no better than national (12 seasons is the real sample);
  state B_delta 2.56 / 68% slightly better than national B_delta. Secondary result only.
- SPEC FROZEN (README "Frozen model"; src/final_model.py): national Lasso, Nov = no change,
  hit rate on Aug–Oct, cost 1 ¢/bu round trip. src/backtest.py (season block bootstrap) and
  src/final_test.py (one-time runner: needs --run-once, refuses if results/ exists, records commit;
  dry-run tested on train seasons). Train dev check (2004–2011, Yahoo proxy): 16 trades, mean +$91,
  CI [-268, +462]. Correct revision calls can still lose (2005 Aug/Oct): market trades vs consensus.
- 6 Dec 2026: 1991–1999 weather complete (980 files, weather_daily 104,860 rows). With full normals the
  Lasso fell to 2.84 / 62% on train (selection jumped in 2 folds); Ridge 2.68 / 66%. FROZEN MODEL
  SWITCHED TO RIDGE (README amendment; src/final_model.py MODEL_NAME = frozen_ridge). No test result
  seen. Dev backtest (Ridge, 2004–2011, Yahoo proxy): 16 trades, mean +$23, CI [-281, +318].
- 6 Dec 2026: consensus analysis pre-registered (README; final_test.consensus_analysis S1–S4, runs in
  the same one-shot test if data/interim/consensus_yield.csv exists). Template Consensus sheet has
  survey_date (loader drops surveys dated on/after the report). requirements.txt pinned.
  GitHub remote: github.com/AxelWalther/corn-wasde-edge (PUBLIC): never commit data/keys.
- 6 Dec 2026: options pre-registered as S5 (README; final_test.options_analysis, runs if
  dec_corn_report_trades.csv has implied vols). Template has IVyy sheets (ATM call/put IV, 25-delta
  call/put IV; read BY POSITION; verify field names with FLDS on the terminal). Options inform the
  trade only, never the frozen model. Dry-run on fake train-year data OK.
- 6 Dec 2026: probability forecast (src/prob_forecast.py): normal around frozen y_hat, sigma = LOSO
  errors on seasons < y by month, shrunk to pooled (K=4); P(print < k) with 0.05 rounding. Train
  (2005-2011, 28 reports): coverage 50/82/96%, CRPS 1.66 vs no-change 1.91, Brier(cut) 0.212 vs 0.251.
  Pre-registered as S6 in the one-time test (adds ~10 min to the run).
- Kalshi/Polymarket (checked 6 Dec 2026; the first attempt timed out, later both reachable, so it was
  NOT a block). Kalshi public API: https://api.elections.kalshi.com/trade-api/v2 (/series, /events,
  /markets; prices are *_dollars strings, volume_fp/open_interest_fp; strike_type/floor_strike/cap_strike).
  Corn: KXUSCORNYIELD (January WASDE vs October number 181.2, thin), state final yields KXNECORNYIELD,
  KXSDCORNYIELD, KXWICORNYIELD (ladders, 15-90k contracts each, 1c spreads), KXIACORN (production YoY),
  KXINCORNYIELD (2027). Daily/weekly corn PRICE contracts ended May 2026. No Aug-Oct WASDE markets.
  Polymarket: weekly Drought Monitor markets ("Percent of Corn in drought", "D4 by state"), small.
  Eligibility from Switzerland not checked: read each platform's terms before trading.
- 6 Dec 2026: SECOND STUDY frozen (README "Second study"): NASS final state yield distribution after
  report m (src/state_final.py; runner src/state_final_test.py, ~30-60 min, needs --run-once, writes
  results/state_final_results.json). Frozen ridge+state spread vs no_change+pooled. Train Nov: CRPS
  3.069 vs 3.220, t -3.42, 9/12 seasons. Rules R1 >=3% CRPS gain, R2 t<-2, R3 cov80 in [0.70,0.90].
  ONE-TIME TEST RUN 6 Dec 2026 (commit 232b661, results/state_final_results.json): ALL 3 RULES PASS.
  Nov: CRPS 3.861 vs 4.012 (-3.8%), t -2.58, 11/14 seasons; cov80 0.778 (but cov50 0.44, cov90 0.85:
  intervals somewhat too narrow, tails thin). Oct t -2.34; Aug/Sep no gain. Kalshi 5 states alone: -3.0%,
  t -0.76 (n=70, not significant).
- Live paper comparison (src/live_state.py; data/interim/live_kalshi_2026_<date>.csv): model fitted
  on 2000-2025 vs Kalshi quotes 6 Dec 2026. Biggest gaps: SD >150 model 0.76 vs 0.62; WI >184 0.42 vs
  0.535; Iowa production >2.772 0.61 vs 0.715. PAPER ONLY; score after the Jan 2027 Annual Summary.
- 7 Dec 2026: market archiver (src/archive_markets.py, commit 2d5a559) -> data/raw/markets/ (gitignored).
  Runs weekly via Windows Task Scheduler task "corn-wasde-edge market archiver" (Mon 19:00, catches up
  if the laptop was off): pythonw.exe -m src.archive_markets --log (logs incl. traceback in
  data/raw/markets/_logs/, last line "exit: ok"/"exit: FAILED"; the earlier PowerShell wrapper died silently).
- 7 Dec 2026: project moved into the owner's OneDrive project folder (OneDrive backs up data/). The Python
  env lives OUTSIDE OneDrive (no .venv in the repo; exact path in local memory, not here).
- 7 Dec 2026: January 2027 scoring rule pre-registered (README; J1 Brier vs market mid on 15 informative
  contracts, J2 >=3/4 groups, J3 paper P&L of 14 signals >0; all pass -> paper-mode order tool only).
  Runner src/score_live_jan2027.py --run-once after settlement; snapshot frozen by SHA-256. Dry-run OK.
- 7 Dec 2026: 2027 replay rule pre-registered (README; P1 Brier vs next-day close mid, P2 P&L>0, P3 Nov
  alone). src/replay_2027.py (--dry-run any season; --run-once 2027 after Jan 2028 settlement). 2026
  dry-run: Nov p_model == live snapshot (0.0 diff). Needs July 2027 WASDE ingested for the Aug horizon.
  2026 replay also pre-registered: inputs frozen (data/interim/replay_2026_inputs.csv, SHA-256 in
  FROZEN_INPUTS); score ~12 Jan 2027 with `--season 2026 --run-once` (same day as score_live_jan2027).
- 7 Dec 2026: THIRD STUDY frozen (README "Third study"): pre-season final state yield, horizons 15 Jun /
  1 Jul / 15 Jul / 1 Aug, 14 states (src/preseason.py; features data/interim/preseason_features.csv;
  runner src/preseason_test.py --run-once, ~30-60 min, writes results/preseason_results.json). Frozen
  ridge+state vs trend+pooled. Train 1 Aug: CRPS 6.33 vs 8.27 (-23%), t -3.91, 11/12; vs cond-only not
  significant (t -0.55). Rules Q1 >=10% CRPS gain at 1 Aug, Q2 t<-2, Q3 cov80 in [0.70,0.90].
  ONE-TIME TEST RUN 9 Dec 2026 (commit e11f074, results/preseason_results.json): ALL 3 RULES PASS.
  1 Aug CRPS 6.19 vs 9.47 (-34.6%), t -2.78, 13/14; cov80 0.85. 15 Jun no gain, 1 Jul -10.7% (t -1.58),
  15 Jul -23.7% (t -2.22). Kalshi 5 states 1 Aug -32.6% (t -2.17). Ridge vs cond-only: not significant.
- 9 Dec 2026: Bloomberg Dec settles + implied vols imported (data/bloomberg/ gitignored; no consensus
  found). FIRST STUDY ONE-TIME TEST RUN (commit e57da8b, results/final_test_results.json): rule 1 PASS
  (MAE 2.14 vs trend 7.89; vs no change 2.29), rule 2 PASS (hit 62.5% vs 55%), rule 3 FAIL (40 trades,
  mean -$65, CI [-283, +121]). S6 CRPS 1.58 vs 1.78. S5: moves bigger than implied; model edge mostly
  priced (trades agreeing with skew -$159). results/final_test_trades.csv has prices -> gitignored;
  commit only final_test_trades_public.csv. (GDD, killing degree days >30°C, VPD, precip vs normal, %G/E and its
  change, silking stage), Baseline A/B, Ridge, national aggregation.
