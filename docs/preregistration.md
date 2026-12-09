# Pre-registrations and results

Every rule below was committed to this repository **before** the run it governs; the commit history
proves the dates. The text is kept as written on those dates (only the section headings were relabelled
A1/A2/B/C on 9 Dec 2026 and the sections reordered); each part ends with its result. Summary and
discussion: [../README.md](../README.md) and [report.md](report.md).

- [Part A1 (third study): pre-season state yield, 15 Jun – 1 Aug](#part-a1-third-study-pre-season-probability-of-the-nass-final-state-yield-pre-registered-7-dec-2026)
- [Part A2 (second study): state yield after each USDA report](#part-a2-second-study-probability-of-the-nass-final-state-yield-pre-registered-6-dec-2026)
- [Part B (first study): US yield revisions and the December corn trade](#part-b-first-study-us-yield-revisions-and-the-december-corn-trade)
- [Part C: market check against Kalshi](#part-c-market-check-against-kalshi)

## Part A1 (third study): pre-season probability of the NASS final state yield (pre-registered 7 Dec 2026)
**Why:** Kalshi's state-yield markets trade for months before USDA's first state forecast (August);
the second study only starts then. Question: from mid-June to early August, what is the distribution
of a state's final yield? Code: `src/preseason.py`; one-time runner: `src/preseason_test.py`.

- **Rows:** season × state × horizon; the 14 weather states (~90% of US corn, include the 5 Kalshi states);
  horizons = cutoff dates 15 Jun, 1 Jul, 15 Jul, 1 Aug (data public strictly before the cutoff).
- **Target:** e = final state yield − state trend (linear on finals 1980..y−1).
- **Features (first study's point-in-time pipeline at each cutoff):** condition (%G/E, condition index,
  change since the previous horizon), 50%-planted date, % silking, drought index (these five centred by
  the state × horizon mean of the *training* seasons), weather anomalies vs earlier seasons (heat above
  30 °C and growing degree days since 1 May, rain since 1 Jun, heat and rain last 30 days, root-zone soil
  moisture 14 days), horizon dummies.
- **Frozen model:** `ridge + state spread`: pooled Ridge (standardised, λ by inner leave-one-season-out);
  normal spread = RMS of out-of-sample errors (leave-one-season-out inside the training seasons) by
  state × horizon, shrunk toward the horizon RMS (K = 4).
- **Benchmark:** `trend + pooled spread` (the free forecast before August).
- **Chosen on 2000–2011 among 7 candidates** (means: trend, bias, condition-only OLS, ridge; spreads:
  pooled, state). 1 Aug: CRPS 6.33 vs 8.27 (−23.4%), season-clustered t = −3.91, better in 11/12
  seasons, 80% coverage 0.80; 1 Jul −7.6% (t −2.06); 15 Jun −2.3% (t −0.89, no real gain). Kalshi
  states, all horizons: −11.6% (t −2.06). Ridge vs condition-only: lower at every horizon (1 Aug −3.6%)
  but not significant (t −0.55): kept for the heat and planting information, tested as a secondary.
  Ridge learned: heat above 30 °C −1.8 and −1.7 bu per sd (season, last 30 days), late planting −1.4,
  condition +1.4/+1.6, soil moisture +0.7, silking progress +0.9 (λ ≈ 400).
- **Test protocol:** 2012–2025 once, each season from seasons 2000..y−1 only (expanding window).
- **Pre-registered rules (1 Aug horizon, all 14 states):**
  - **Q1:** mean CRPS at least 10% below the benchmark.
  - **Q2:** paired CRPS difference significant: season-clustered t < −2.
  - **Q3:** 80% interval covers between 70% and 90% of finals.
- **Secondary (reported, not pass/fail):** 15 Jun, 1 Jul, 15 Jul; the five Kalshi states; ridge vs the
  condition-only model by horizon; coverage by horizon.
- **Limitation:** finals are Quick Stats' latest values (Kalshi settles on the first-published January
  figure); condition ratings exist from 2000 only, so the early training seasons are centred on few years.

### Result of the third study's one-time test (run 9 Dec 2026 on commit e11f074; `results/preseason_results.json`)
**All three rules pass.** 1 Aug, 14 states × 14 seasons = 196 forecasts.
- **Q1 ✓** CRPS 6.19 vs trend 9.47 (−34.6%).
- **Q2 ✓** season-clustered t = −2.78, better in 13 of 14 seasons.
- **Q3 ✓** 80% interval covers 84.7% (50%: 54%, 90%: 90%).
- **By horizon vs trend:** 15 Jun −0.7% (t −0.18, no gain), 1 Jul −10.7% (t −1.58), 15 Jul −23.7%
  (t −2.22), 1 Aug −34.6%. The information arrives with the crop: nothing in mid-June, most by August.
- **Five Kalshi states, 1 Aug:** −32.6% (t −2.17, 12/14); all horizons −15.8% (t −1.93).
- **Ridge vs condition-only:** no significant difference at any horizon (1 Aug −5.7%, t −1.12; 1 Jul
  +2.3% worse). The gain comes from the crop-condition ratings; heat and planting add little on top.
- **Coverage of the 80% interval by horizon:** 0.82 / 0.84 / 0.86 / 0.85: slightly too wide, the
  opposite of the second study.

## Part A2 (second study): probability of the NASS final state yield (pre-registered 6 Dec 2026)
**Why:** Kalshi's liquid corn contracts settle on NASS *final* state yields (South Dakota, Wisconsin,
Nebraska ladders; Iowa production), not on the monthly revisions of the first study. Question: after
USDA's report m (Aug–Nov), what is the distribution of a state's final yield? Code: `src/state_final.py`;
one-time runner: `src/state_final_test.py`.

- **Rows:** season × state × horizon, 33 states with Aug–Nov forecasts. Target e = final − USDA's latest
  state forecast. CV always holds out whole seasons.
- **Information at horizon m (public at report m):** state forecast vs state trend (finals 1980..y−1),
  last state revision, revision since August, USDA's national revision and national gap to trend, horizon
  dummies.
- **Frozen model:** `ridge + state spread`: pooled Ridge on those features (standardised, λ by inner
  leave-one-season-out) for the mean; normal spread = RMS of out-of-sample errors (leave-one-season-out
  inside the training seasons) by state × horizon, shrunk toward the horizon RMS (K = 4).
- **Benchmark:** `no change + pooled spread`: mean = USDA's latest state forecast, spread = RMS of past
  remaining revisions by horizon (what anyone gets from USDA's number for free).
- **Chosen on 2000–2011 among 6 candidates** (means: no change, bias, ridge; spreads: pooled, state).
  November horizon: CRPS 3.069 vs 3.220 (−4.7%), season-clustered t = −3.42, better in 9/12 seasons;
  80% interval coverage 0.80. Gains are at the Oct/Nov horizons only; Aug/Sep: no candidate beats the
  benchmark. Ridge learned mean reversion (forecast above trend → final lower, −0.08 bu per bu) and
  momentum (last state revision +0.12, national revision +0.16), heavily shrunk (λ ≈ 400).
- **Test protocol:** 2012–2025 once, each season forecast from seasons < y only (expanding window).
- **Pre-registered rules (November horizon, all states):**
  - **R1:** mean CRPS of the frozen model at least 3% below the benchmark.
  - **R2:** paired CRPS difference significant: season-clustered t < −2.
  - **R3:** calibration: 80% interval covers between 70% and 90% of finals.
- **Secondary (reported, not pass/fail):** every horizon; the five Kalshi states; coverage and Brier for
  "final above USDA's latest number".
- **Limitation:** finals are Quick Stats' latest values; Kalshi settles on the first-published January
  figure (later revisions are rare and small).

**Result of the one-time test (run 6 Dec 2026 on commit 232b661; `results/state_final_results.json`):
all three rules pass.** November horizon: CRPS 3.861 vs 4.012 (−3.8%, R1), season-clustered t = −2.58
(R2), better in 11/14 seasons; 80% interval coverage 0.778 (R3). October: −3.2%, t = −2.34; August and
September: no gain. Weaknesses: tails too thin (50% interval covers 0.44, 90% covers 0.85); on the five
Kalshi states alone −3.0%, t = −0.76 (n = 70, not significant). Live paper comparison with Kalshi quotes:
`src/live_state.py` (no orders), to be scored against the January 2027 Annual Summary.

## Part B (first study): US yield revisions and the December corn trade

**Question:** Before each monthly USDA Crop Production / WASDE report (Aug–Nov), can a weekly
corn yield nowcast built from crop condition and weather predict whether USDA will raise or cut
its US corn yield estimate, and is that tradable in December corn futures?

- **Target:** USDA revision to national corn yield, r_{y,m} = Y_{y,m} − Y_{y,m−1} (bu/acre), 2000–2025.
- **Benchmarks:** "no change", and a crop-condition-only baseline.
- **Validation:** tune on 2000–2011, test once on 2012–2025, expanding window by whole season.
- **Pre-registered success rules:** nowcast beats trend MAE by ≥10%; revision direction hit rate
  > 55% and above the condition baseline; mean trade P&L > 0 after costs (with bootstrap interval).

### Evaluation definitions (fixed 5 Dec 2026, before any model was run on 2012–2025)
- **Condition baseline** = `B_delta`: OLS of the revision on the change in US % good+excellent since
  USDA's previous number (chosen because it was the *stronger* condition baseline on 2000–2011).
- **MAE** is on USDA's number at each report (identical to the revision error once the previous
  number is known). Reported against the trend (the rule above) **and** against "no change".
- **Hit rate:** sign(predicted revision) = sign(actual revision). Reports with an actual revision of 0
  are excluded; a predicted 0 counts as a miss.
- **Test protocol:** 2012–2025 run once, each season refit on all earlier seasons (expanding window).
- **Trade rule:** 1 December contract, long if a cut is predicted, short if a raise, flat if 0; entry
  at the settle before the report, exit at the report-day settle. No tuned thresholds or sizing.

### Frozen model (5 Dec 2026, amended 6 Dec 2026; code: `src/final_model.py`; runner: `src/final_test.py`)
Chosen on 2000–2011 only. All candidates were statistically tied there (paired differences
|t| < 1.2), so the choice is fixed now instead of being tuned further on the same 48 reports.
- **Model:** national **Ridge** on 25 features (condition levels and changes since USDA's previous
  number, drought, weather anomalies vs earlier seasons only, crop stage, USDA's previous number vs
  trend, month dummies). Standardised inside a Pipeline; λ by leave-one-season-out CV within each
  refit. Surface pressure dropped (Lasso kept it in 0/12 folds).
- **Amendment (6 Dec 2026, no 2012–2025 result seen):** the model was first frozen as a Lasso
  (train MAE 2.51). Completing the 1991–1999 weather used for the normals, a planned data fix, moved
  the Lasso to MAE 2.84 / hit 62% (worse than no change, 2.79): its selected feature set jumped in two
  CV folds. Ridge, which shrinks instead of selecting, moved only from 2.62 to 2.68 (hit 66%; condition
  baseline 2.66 / 68%). Ridge was frozen for stability.
- **November:** predicted revision = 0 (no change), so no November trade. Every model was worse than
  no change in November on 2000–2011.
- **Hit-rate rule** is evaluated on **Aug–Oct reports** for all models compared (frozen model and
  `B_delta` alike), because the frozen model deliberately makes no November call.
- **Costs:** 1.0 ¢/bu round trip = $50 per contract (fees + ~3 ticks of report-day slippage).
- **Bootstrap:** 95% interval of mean P&L per trade, resampling whole seasons (10,000 draws).
- **Prices:** December-contract settles (Bloomberg). If unavailable, the Yahoo front-month proxy is used
  and labelled as such (Sep reports untradable).
- **Secondary (not a pre-registered rule):** state-level condition baseline, reported for context.

### Secondary analysis vs the analyst consensus (pre-registered 6 Dec 2026, before the test)
Markets react to USDA's surprise against what analysts expect, not against USDA's previous number.
If an analyst survey average yield C (Bloomberg, else Reuters; one source; published before the
report) is available, the test run also reports, on the test reports that have C
(`src/final_test.py: consensus_analysis`):
- **S1 accuracy:** MAE of the frozen model vs MAE of C against USDA's number; paired difference with a
  season-clustered t-statistic.
- **S2 direction (Aug–Oct):** hit rate of the frozen model vs the consensus-implied direction,
  sign(C − USDA's previous number).
- **S3 price check:** correlation of the report-day December move with USDA's surprise (Y − C).
  Expected negative; if not, the price or consensus data are suspect.
- **S4 surprise trade (Aug–Oct):** long 1 contract if the model's yield is below C, short if above;
  same costs and season bootstrap as the main trade. Fewer than 20 trades = descriptive only.

These are reported whatever they show. They are not pass/fail rules, and the frozen model does not
change.

### Secondary analysis S5 with options (pre-registered 6 Dec 2026, before the test)
Options on the December future show what the market already prices: implied volatility gives the
expected size of the report-day move, the 25-delta risk reversal (call vol − put vol) which way the
market leans. Options data inform the **trade**, not the yield forecast: no options variable enters
the frozen model. If implied vols are available (Bloomberg `IVyy` sheets), the test run also reports,
on test reports with data (`src/final_test.py: options_analysis`):
- **S5a expected vs realised move:** expected |move| from the at-the-money implied vol at the entry
  close (known before the report) = F × IV × √(1/252) × √(2/π), vs the realised |move|; and the vol
  crush (entry IV − report-day IV).
- **S5b model trade by expected move:** frozen-model mean P&L in the half of its trades with the smaller
  expected move vs the larger half (split at the median).
- **S5c skew (Aug–Oct):** hit rate of the skew-implied direction (risk reversal > 0 → cut expected)
  against USDA's revision, next to the frozen model's; frozen-model P&L when it agrees vs disagrees
  with the skew.
- **S5d short-straddle benchmark:** sell an at-the-money Dec straddle at the entry close, buy it back at
  the report-day close; valued with Black-76 from the implied vols (approximate: model prices, no
  smile), cost 2 ¢/bu round trip; mean P&L, season-bootstrap 95% interval, worst trade.

Same status as S1–S4: reported whatever they show, not pass/fail, fewer than 20 observations =
descriptive only, and nothing here changes the frozen model or its trade rule.

### Secondary analysis S6: probability forecast (pre-registered 6 Dec 2026, before the test)
`src/prob_forecast.py` puts a normal distribution around the frozen model's forecast of USDA's number:
spread = the model's leave-one-season-out errors on earlier seasons only, by month, shrunk toward the
pooled error (K = 4). Needed for threshold markets ("will USDA print below k?") and sizing. The test run
reports, on all test reports: coverage of the 50/80/90% intervals, PIT mean and sd, CRPS of the model
distribution vs a "no change" distribution (previous number, spread of past revisions), and the Brier
score for "USDA cuts" vs the same benchmark. Development check (2005–2011, 28 reports): coverage
50/82/96%, CRPS 1.66 vs 1.91, Brier 0.212 vs 0.251. Not pass/fail; the frozen model does not change.

### Result of the first study's one-time test (run 9 Dec 2026 on commit e57da8b; `results/final_test_results.json`)
**Two of three rules pass; the trade fails.** 54 reports 2012–2025, Bloomberg December settles.
- **Rule 1 ✓** MAE 2.14 vs trend 7.89 bu/ac (−73%). Against the real benchmarks the gain is small;
  it is concentrated in August (3.54 vs 4.79 for no change, 4.27 for the condition baseline).
- **Rule 2 ✓** direction hit rate (Aug–Oct) 62.5% vs condition baseline 55.0%.
- **Rule 3 ✗** 40 trades, mean −$65 per trade after costs, season-bootstrap 95% CI [−$283, +$121],
  45% winners (August +$71, September −$176, October −$96; 2012 alone −$3,112).
- **S1–S4 (consensus):** not run; no historical analyst survey could be sourced.
- **S5 (options):** report-day moves 8.6 ¢ vs 5.5 ¢ implied; vol crush 2.1 points; short straddle −$10
  (CI −$52 to +$36). Trades that agreed with the risk-reversal lean lost $159 on average (16), those that
  disagreed −$4 (22): what the model knows is largely priced.
- **S6 (probabilities):** CRPS 1.58 vs no change 1.78; Brier (cut) 0.233 vs 0.250; coverage 56/89/96%.
- The first attempt crashed in S5 before writing or printing anything; label-only fix in e57da8b.
  The full trades file holds Bloomberg prices and stays local; `results/final_test_trades_public.csv`
  has the same rows without them.

## Part C: market check against Kalshi

### January 2027 scoring rule for the live paper comparison (pre-registered 7 Dec 2026, before settlement)
**What is scored:** the 27 Kalshi contracts in the 6 Dec 2026 snapshot
(`data/interim/live_kalshi_2026_2026-12-06.csv`, frozen by SHA-256 `fad8e225…f7fb7f1f`; not re-run, not
edited): South Dakota 12 strikes, Wisconsin 9, Nebraska 5, Iowa production 1. Model = frozen
`ridge + state spread` fitted on 2000–2025; market = the mid quote (bid + ask)/2 at the snapshot.
Outcome = Kalshi's own settlement (yes/no), which follows NASS's first-published Annual Summary figure.
Runner: `python -m src.score_live_jan2027 --run-once` (once, after all contracts settle; writes
`results/live_jan2027_score.json`; refuses if the snapshot hash changed).

- **J1 (accuracy):** Brier score of the model below the market's, on the 15 *informative* contracts
  (market mid between 0.05 and 0.95 at the snapshot; deep in/out-of-the-money strikes say nothing).
- **J2 (breadth):** model's Brier lower in at least 3 of the 4 groups (SD, WI, NE, IA), same 15 contracts.
- **J3 (money):** paper P&L of the 14 signals in the snapshot (edge > 2¢ after fee; 1 contract each,
  bought at the 6 Dec ask or sold at the bid, taker fee, held to settlement) above zero.
- **Secondary (reported, not pass/fail):** Brier and log loss on all 27 contracts; P&L by group.
- **Decision:** all three pass → build the confirm-each-order tool, **in paper mode only**, for the 2027
  season. Real money requires, in addition, a pass of the 2027 replay (rules to be pre-registered before
  the 2027 August report) and the platform terms/Swiss rules checked by the owner. Any rule fails → no
  trading tool; keep archiving prices and revisit after the 2027 season.
- **Honest limit:** the 27 contracts depend on only 4 outcomes (one final yield per state, Iowa production),
  and strikes of one state move together. This is a go/no-go gate against an obvious failure, not
  evidence of an edge; no significance test is possible with n = 4.

### Replay rule for 2026 and 2027 (pre-registered 7 Dec 2026, before either season's contracts settle)
**Question:** at each USDA report, would the frozen state model have beaten Kalshi's prices?
Runner: `src/replay_2027.py` (`--dry-run` for code tests; `--run-once --season 2026|2027` once per season,
after its contracts settle; writes `results/replay_<season>.json`). PAPER ONLY. The rules below apply to
each season separately and are identical for both.

- **2026 (scored ~12 Jan 2027):** Sep, Oct, Nov 2026 reports (Aug had no Kalshi prices). Inputs frozen on
  7 Dec 2026 in `data/interim/replay_2026_inputs.csv` (77 contract-dates; SHA-256 `99ec9ef2…ea61ec2c`),
  scored from that file only. Seen before freezing: the 6–7 Dec quotes and the dry-run summary (counts,
  mean |model − market|); **no outcome is known** (NASS finals come out ~12 Jan 2027). The 2026 result
  counts toward the January decision together with J1–J3; it is not a substitute for the 2027 replay.
- **2027 (scored Jan 2028):** as below.

- **Reports (2027):** the Aug, Sep, Oct and Nov 2027 Crop Production reports (dates from
  `data/interim/wasde_release_dates.csv`; refresh `src.ingest_wasde` after each report; July 2027 WASDE must
  be ingested for the Aug horizon).
- **Model:** frozen `ridge + state spread`, fitted once on finals 2000..season−1; USDA's state forecasts up to
  each report (same features as training, `live_state.build_rows`). No changes to the model.
- **Contracts:** every archived Kalshi contract of KXSDCORNYIELD, KXWICORNYIELD, KXNECORNYIELD, KXIACORN
  settling in January of season+1 that has a daily candle on the price day.
- **Market price:** closing yes bid/ask of the daily candle of the **calendar day after** each report (the
  first full day that reflects it), from the weekly archive. A contract is *valid* if ask − bid ≤ 10¢ and
  *informative* if also mid between 0.05 and 0.95.
- **Paper trades:** valid contracts with edge > 2¢ after the taker fee: 1 contract at the closing ask (buy
  YES) or bid (sell YES), held to settlement; outcome = Kalshi's settlement.
- **P1:** Brier score of the model below the market mid, informative contracts, all horizons pooled.
- **P2:** total paper P&L > 0 (95% bootstrap interval by series reported, not part of the rule).
- **P3:** P1 also holds at the November horizon alone (the horizon where the model was shown to work).
- **Decision:** real money is considered only if P1–P3 pass in 2027 **and** the January 2027 rules J1–J3 passed
  **and** the owner has checked the platform terms and Swiss rules. Otherwise paper only.
- **Honest limit:** one season, 4 outcomes; positions on the same state share one outcome. Two seasons
  (2026 snapshot + 2027 replay) are still a small sample.
- **Code test (7 Dec 2026, no real outcomes used):** 2026 dry run: Sep/Oct/Nov 23/27/27 contracts, 16/20/18
  informative; Nov probabilities equal the live snapshot's exactly (max difference 0.0). Aug 2026 had no
  Kalshi prices (markets listed 18–19 Aug).

### Pre-season window 2027: A1 vs Kalshi (pre-registered 9 Dec 2026, before any 2027 contract is listed)
**Question:** before USDA's first state forecast (August 2027 Crop Production), would the frozen A1 model
have beaten Kalshi's prices? Covers the gap left by the 2027 replay above, which starts at the August
report. Same definitions as that replay wherever possible. PAPER ONLY.

- **Dates (cutoffs):** 15 Jun, 1 Jul, 15 Jul, 1 Aug 2027 (`HORIZONS` in `src/preseason.py`). Features use
  data public strictly before each cutoff, as in A1's test.
- **Model:** frozen A1 `ridge + state spread` (`FROZEN` in `src/preseason.py`, chosen 7 Dec 2026), fitted
  once on finals 2000–2026 (after the January 2027 Annual Summary). No changes to features, penalty grid,
  spread or shrinkage. P(final > strike) from the normal distribution, as in A2's live comparison.
- **Contracts:** every archived Kalshi contract settling on the 2027 NASS final for a state in A1's 14
  states (today: KXSDCORNYIELD, KXWICORNYIELD, KXNECORNYIELD, KXINCORNYIELD; any new state corn-yield
  series for one of the 14 states found by the archiver counts too). Iowa production (KXIACORN) from
  1 Jul only, with acres = Iowa harvested area in the June 2027 Acreage report (yield-only uncertainty,
  as in `src/live_state.py`). Contracts on states outside the 14, and on the US yield, are excluded.
- **Market price:** closing yes bid/ask of the daily candle covering **the cutoff date** (US Eastern),
  from the weekly archive (`quote()` in `src/replay_2027.py`). Valid if ask − bid ≤ 10¢; informative if
  also mid between 0.05 and 0.95.
- **Paper trades:** valid contracts with edge > 2¢ after the taker fee (`fee()`/`edges()` in
  `src/live_state.py`): 1 contract at the closing ask (buy YES) or bid (sell YES), held to settlement;
  outcome = Kalshi's settlement.
- **Pass/fail rules (15 Jul and 1 Aug pooled, the two cutoffs where A1's test showed a significant edge):**
  - **M1:** Brier score of the model below the market mid's on informative contracts.
  - **M2:** total paper P&L > 0 (95% bootstrap interval by series reported, not part of the rule).
  - **M3:** M1 also holds at 1 Aug alone (A1's strongest cutoff).
- **Reported, not pass/fail:** 15 Jun and 1 Jul (A1 showed no significant edge there); log loss; results by
  state; how many contracts were listed at each cutoff.
- **Listing condition:** in 2026 Kalshi listed these contracts only on 18–19 Aug. If fewer than 10
  informative contracts exist across 15 Jul and 1 Aug 2027, M1–M3 are **not scored** (descriptive table
  only, no conclusion either way) and the rules carry over unchanged to the next season with listings.
- **Code:** a runner implementing exactly these rules is written and dry-run tested (code only, no
  outcomes) before 15 Jun 2027; `--run-once` after the 2027 contracts settle (Jan 2028, with the 2027
  replay); writes `results/preseason_window_2027.json`.
- **Decision:** July positions with real money are considered only if M1–M3 pass **and** the conditions
  for real money above (J1–J3, 2027 P1–P3, terms and Swiss rules checked, each order confirmed) hold.
  Otherwise paper only.
- **Honest limit:** one season gives one outcome per state, and all strikes and cutoffs of a state share
  it; this is a go/no-go gate, not proof of an edge.
