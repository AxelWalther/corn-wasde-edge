# From crop and weather data to calibrated probabilities for USDA's corn yield numbers

*corn-wasde-edge: project report (9 Dec 2026). All three forecasting studies have been tested once on
2012–2025 under pre-registered rules. The market check against Kalshi is logged on paper and is scored in
January 2027 and January 2028.*

## Summary

**Thesis.** Public crop-condition and weather data can be turned into *calibrated probabilities* for the
corn yield numbers USDA publishes, and those probabilities can be tested against the markets that trade on
them: December corn futures and Kalshi's state-yield contracts.

Every result below was produced the same way. Each data point carries the date it became public. Models
were developed on 2000–2011 only. The model, its benchmark and the pass/fail rules were written down and
committed before the 2012–2025 test set was touched, and each test was run once.

| Part | Question | Benchmark | Test result (2012–2025) |
|---|---|---|---|
| **A1** State forecast, June–August | Distribution of each state's final yield before USDA's first state forecast | State trend yield | **Pass, 3/3 rules.** 1 Aug: CRPS 34.6% lower, t = −2.78, 13/14 seasons |
| **A2** State forecast, after each USDA report | Distribution of each state's final yield, Aug–Nov | USDA's latest state number | **Pass, 3/3 rules.** After Nov: 3.8% lower, t = −2.58, 11/14 seasons |
| **B1** National revision | USDA's next US yield number, Aug–Nov | Trend, "no change", condition baseline | **Pass, 2/2 rules.** Direction 62.5% vs 55%; gain over "no change" only in August |
| **B2** Futures trade | December corn, close before report to report-day close | Zero after costs | **Fail.** −$65 per trade, 95% CI [−$283, +$121], 40 trades |
| **C** Market check | Do the state probabilities beat Kalshi's prices? | Kalshi mid quote | **Pending.** Live log scored ~12 Jan 2027; 2027 season scored Jan 2028 |

**What it adds up to.**
1. **The forecasts work and are honestly calibrated.** From mid-July, crop ratings and weather beat the
   trend yield by a wide margin; after USDA starts reporting, a small but significant margin remains over
   USDA's own number late in the season.
2. **An edge on the data is not an edge in the futures.** The national model calls USDA's direction better
   than the baselines, but December corn already prices what public crop ratings say: trades that agreed
   with the options market's lean lost the most.
3. **So the right market is one that settles on USDA's number itself.** Kalshi's state ladders do. Whether
   the probabilities beat Kalshi's prices is still open: that is Part C, scored only after settlement.

## 1. Data

| Source | What | Point-in-time rule |
|---|---|---|
| USDA NASS track record | US yield forecasts Aug–Nov, as first published | report date |
| NASS Quick Stats | State yield forecasts Aug–Nov and final state yields | report date |
| WASDE (ESMIS) | July US corn yield projection, 2000–2025 (prior for August) | release date |
| NASS Crop Progress | Weekly condition (very poor…excellent) and crop stages, 46 states | Monday 4 pm ET; Tuesday after federal holidays |
| Open-Meteo (ERA5) | Daily weather at 2 points in each of 14 states (~90% of US acres) | end of each day |
| US Drought Monitor | Weekly % area in drought, by state | Thursday release |
| NASS Acreage (June) | State harvested-acre weights, as first published | late June |
| NASS release calendar | Report dates, from the date printed in each report | — |
| Prices | December corn settles and implied vols (Bloomberg); Yahoo front month as a labelled proxy | end of day |
| Kalshi | State-yield contract quotes and daily candles, archived weekly since Dec 2026 | timestamp |

Some data problems the pipeline catches, each of which would otherwise leak or corrupt results:
- The ESMIS listing dates the September 2005 report a day late; the date printed in the report
  itself is used.
- Shutdown and suspension notices (9/11, 2013, 2025) sit in the report listings next to real reports.
- Crop Progress is released the day after Columbus Day or Veterans Day when Monday is a holiday;
  on one 2004 report day that week's ratings were *not* yet public.
- NASS leaves a condition category blank when it is 0% (Texas 2011), and grain and silage harvest
  progress share a label.
- The Yahoo front-month series is the expiring September contract around September reports, with
  1–6 lot trades and a fake price jump when it rolls into December (+4.6% vs +0.5% in December itself).

## 2. Method (common to all parts)

**Point-in-time by construction.** Every table in the DuckDB database has an `available_date`, and
features for a forecast use only rows with `available_date < cutoff`. A leak test recomputes features on
tables truncated at each cutoff and checks they are identical (0 mismatches). Weather "normals" and trend
yields are computed from *earlier* seasons only.

**Split.** Development on 2000–2011; test on 2012–2025, run once, each season refitted on all earlier
seasons (expanding window). Cross-validation always holds out whole seasons, because all forecasts of one
season share one crop and one weather year. Twelve development seasons is the real sample size, whatever
the number of rows.

**Models.** Each model must beat the simpler one before it: trend or USDA's number → condition-only OLS →
Ridge (standardised inside a pipeline, penalty chosen by inner leave-one-season-out CV). Ridge rather than
Lasso because Lasso's feature selection proved fragile (section 4).

**Probabilities.** A normal distribution around the forecast. Its spread is the model's *out-of-sample*
error on earlier seasons (by state and horizon where relevant), shrunk toward the pooled error (K = 4) so
that a state with few seasons does not get an extreme spread.

**Scoring.** CRPS, the probabilistic version of mean absolute error (it rewards a distribution that is
both centred and sharp), plus interval coverage (do 80% intervals contain 80% of outcomes?) and the Brier
score for yes/no events. Model vs benchmark is a paired test on the per-season mean loss difference
(season-clustered t, in the spirit of Diebold–Mariano).

**Pre-registration.** Model, benchmark and rules are committed to the public repository before each test;
the one-time runners refuse to run twice and record the commit they ran on.

## Part A. The season-long state forecast

### 3. Why state final yields

The contracts that actually trade on corn yields are Kalshi's state ladders: "Will South Dakota's 2026
final corn yield be above 150 bu/ac?", settled on the first NASS Crop Production Annual Summary, with
15k–90k contracts per threshold and 1¢ spreads (December 2026). They trade from spring to January. No
exchange lists the monthly August–November revisions of Part B. A contract that pays on USDA's number
also removes Part B's problem: being right about USDA is what pays.

The forecast has two stages, because the free benchmark changes in August:
- **A1, before USDA speaks (15 Jun, 1 Jul, 15 Jul, 1 Aug):** the only free forecast is the state trend.
- **A2, after each USDA report (Aug–Nov):** USDA's latest state forecast already contains most of the
  information; the model only learns what is systematic in what is left.

### 4. Design

| | A1: before August | A2: after each USDA report |
|---|---|---|
| Rows | season × 14 states × 4 cutoffs | season × 33 states × 4 reports |
| Target | final − state trend | final − USDA's latest state forecast |
| Inputs | % good/excellent, condition index and their change, 50%-planted date, % silking, drought index, weather anomalies (heat above 30 °C, degree days, rain, soil moisture) | state forecast vs trend, last state revision, revision since August, national revision, national gap to trend |
| Mean | Ridge, pooled panel | Ridge, pooled panel |
| Spread | out-of-sample error by state × cutoff, shrunk | out-of-sample error by state × month, shrunk |
| Benchmark | trend + one spread per cutoff | USDA's number + one spread per month |
| Frozen | 7 Dec 2026, chosen among 7 candidates | 6 Dec 2026, chosen among 6 candidates |

**What the Ridge learned (development).** Before August: heat above 30 °C −1.8 and −1.7 bu per standard
deviation (season, last 30 days), late planting −1.4, condition +1.4 to +1.6, soil moisture +0.7. After
USDA reports: *mean reversion* (a state forecast far above trend tends to come down, −0.08 bu per bu) and
*momentum* (USDA's last state revision +0.12 and the national revision +0.16 tend to continue). Both
heavily shrunk (λ ≈ 400).

**Boosted trees, tried and rejected (development only, `src/boosting_dev.py`).** Gradient boosting fits
hundreds of small decision trees in sequence, each to the errors left by the others, and can find
thresholds and interactions (heat that only hurts at pollination) that a linear model cannot. Tested
against the A1 Ridge with everything else identical (features, spread, leave-one-season-out on 2000–2011,
tree settings tuned by inner cross-validation), it was worse at every date: 15 June +4.6% CRPS, 1 July
+7.6%, 15 July +9.3%, 1 August +12.7% (t = +5.0; Ridge better in 11 of 12 seasons), and worse than the
condition-only regression. The cross-validation chose the weakest trees on offer. The reason shows in the
worst shortfalls: Texas 2011 finished 42 bu below trend; Ridge predicted −28, boosting −10. A tree cannot
predict beyond the outcomes in its training data, while a linear model extends its slope when heat and
ratings are extreme. With thousands of county-level rows boosting may well win; with 12 seasons of state
data it does not. The 2012–2025 test set was not used for this comparison.

### 5. Test results (2012–2025, run once)

Each stage had three rules: a minimum CRPS gain (A1: 10% at 1 Aug; A2: 3% after November), a
season-clustered t below −2, and 80% intervals covering 70–90% of finals. Both stages passed all three.

| Cutoff | Benchmark | CRPS gain | t | Seasons better | 80% coverage |
|---|---|---|---|---|---|
| 15 June | trend | 0.7% | −0.18 | 7/14 | 82% |
| 1 July | trend | 10.7% | −1.58 | 11/14 | 84% |
| 15 July | trend | 23.7% | −2.22 | 12/14 | 86% |
| **1 August (A1 rules)** | trend | **34.6%** | **−2.78** | **13/14** | **85%** |
| After August report | USDA's number | −0.6% (worse) | +0.35 | — | — |
| After September report | USDA's number | 1.4% | −1.56 | — | — |
| After October report | USDA's number | 3.2% | −2.34 | — | — |
| **After November report (A2 rules)** | USDA's number | **3.8%** | **−2.58** | **11/14** | **78%** |

A1 ran on 9 Dec 2026 at commit e11f074 (`results/preseason_results.json`); A2 on 6 Dec 2026 at
commit 232b661 (`results/state_final_results.json`).

**On the five states Kalshi lists:** A1 at 1 August −32.6% (t = −2.17, 12/14 seasons); A2 after November
−3.0% (t = −0.76, 70 observations, not significant).

### 6. What Part A shows

- **The information arrives with the crop.** In mid-June the model knows nothing the trend does not. By
  mid-July it is clearly better, and by 1 August it removes about a third of the trend's error. Once USDA
  publishes in August, its number absorbs almost all of it; a significant margin over USDA reappears only
  from October, from mean reversion and momentum in USDA's own revisions.
- **The gain before August is mostly the crop ratings.** The full Ridge was not significantly better than
  a model on condition ratings alone at any cutoff (1 August −5.7%, t = −1.12). The exception is the
  extreme year: in 2012 the heat variables cut the error from 16.0 (condition only) to 13.2, against 30.9
  for the trend, which is when they matter most to a trader. The 1 August test gain is larger than in
  development (23%) partly because of 2012; without 2012 it is still 27.7%. 2019 is the one season where
  the trend did slightly better.
- **Calibration differs by stage.** Before August the intervals are slightly too wide (80% intervals cover
  82–86%). After USDA reports they are too narrow in the tails (50% intervals cover 44%, 90% cover 85%).
  A fatter-tailed spread for A2 is the obvious fix, but it would be a new model needing its own test.

## Part B. National revisions and the December corn trade

### 7. The question

USDA's monthly yield estimate is one of the main scheduled price events in grains. The revision
r = Y(this report) − Y(USDA's previous number) is in bushels per acre; for August the previous number is
the July WASDE projection, which is largely trend-based. Revisions are largest in August (mean absolute
4.7 bu/ac on 2000–2011), when the first survey-based estimate replaces the projection.

The trade is deliberately simple: hold one December corn contract from the close before the report to the
report-day close. Long if the model expects a cut (bullish), short if it expects a raise. No tuned
thresholds or sizing.

**Features** (per report and state, acre-weighted to the US): % good+excellent, a 1–5 condition index
and their change since USDA's previous number; % silking, dented and mature and the 50%-silked date;
degree days, heat above 30 °C, rain, vapour-pressure deficit and soil moisture over the season, the last
30/14 days and since the previous report, as anomalies vs earlier seasons; heat around silking; drought
area and severity index; USDA's previous number vs trend.

**Pre-registered rules:** (1) MAE at least 10% better than trend; (2) direction hit rate above 55% and
above the condition baseline (Aug–Oct); (3) mean trade P&L above zero after costs (1 ¢/bu round trip =
$50/contract), with a season-bootstrap 95% interval.

### 8. Development (2000–2011, leave-one-season-out)

| Model | MAE (bu/ac) | Direction hit rate |
|---|---|---|
| No change | 2.79 | — |
| Trend | 6.12 | 49% |
| Trend + % good/excellent (OLS) | 4.18 | 55% |
| **Change in % good/excellent since USDA's last number (OLS)** | **2.66** | **68%** (32/47) |
| Ridge, 25 features (nested CV) | 2.68 | 66% |
| Lasso, 25 features (nested CV) | 2.84 | 62% |
| Condition-change model, 14 states aggregated | 2.56 | 68% |

What I learned:
1. **Model the change, not the level.** Once USDA's previous number is known, the error on USDA's level
   and on the revision are the same thing. Level models throw away the information already in USDA's
   number. The condition-change slope is about 0.3 bu/ac per rating point (season-clustered se 0.12).
2. **Twelve seasons is the real sample size.** Paired tests put every candidate within noise of the
   simple baseline (|t| < 1.2). Moving to 672 state-level rows did not help: the states of one season
   share the same weather year.
3. **Lasso's feature selection was fragile.** Filling in five states' weather normals, a planned data
   fix, moved the Lasso from MAE 2.51 to 2.84, because its selected features changed in two folds. Ridge
   moved from 2.62 to 2.68. The frozen model was switched to Ridge before any test result was seen, with
   the reason recorded in the README.
4. **One season can make a coefficient.** Rainfall got a negative coefficient (wetter → cuts), but only
   given the condition rating, and almost entirely because of 2010 (−0.69 → −0.08 without it): a wet year
   with good ratings, warm nights and disappointing yields. It was kept rather than removed by hand.
5. **November is unpredictable from this data.** Revisions are small and come from harvest results;
   every model was worse than "no change", so the frozen model makes no November call.

**Frozen model:** national Ridge on 25 features, November = no change (`src/final_model.py`).

### 9. Test results (2012–2025)

Run once on 9 Dec 2026 (commit e57da8b; `results/final_test_results.json`), December corn settles from
Bloomberg for every report (102/102 priced; a Yahoo cross-check on 50 Oct/Nov report days agrees to a
median 0.0 ¢). The first attempt crashed in the options side-analysis before writing or printing
anything; the label-only fix is commit e57da8b.

| Rule | Result | Pass? |
|---|---|---|
| 1. MAE ≥10% better than trend | 2.14 vs 7.89 bu/ac (−73%) | ✓ |
| 2. Hit rate >55% and above condition baseline (Aug–Oct) | 62.5% vs 55.0% | ✓ |
| 3. Mean trade P&L > 0 after costs (95% CI) | −$65 per trade, CI [−$283, +$121], 40 trades, 45% winners | ✗ |

Rule 1 is an easy bar: the trend is a poor forecast of monthly revisions. Against the real benchmarks the
gain is small:

| MAE (bu/ac) | All | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|
| No change | 2.29 | 4.79 | 1.73 | 0.78 | 1.64 |
| Condition baseline | 2.17 | 4.27 | 1.77 | 1.18 | 1.33 |
| **Frozen Ridge** | **2.14** | **3.54** | 1.98 | 1.28 | 1.64 (no call) |
| Trend | 7.89 | 7.23 | 7.57 | 8.84 | 8.04 |

The model earns its keep in August, when USDA replaces the July trend-based projection with the first
survey: there it beats "no change" by 26%. In September and October USDA's previous number is very hard
to beat. The trades follow the same pattern: August +$71 per trade (14 trades), September −$176 (14),
October −$96 (12). One season dominates: 2012 (the drought) lost $3,112 of the −$2,612 total, because the
model called USDA's cuts correctly while the market had already priced them. That is reported, not
removed: the rule was fixed in advance.

**As probabilities (pre-registered secondary analysis):** as a distribution of USDA's printed number, the
model beat "no change" on CRPS (1.58 vs 1.78) and on the Brier score for a cut (0.233 vs 0.250); its 80%
intervals covered 89%, slightly too wide. That is what a market settling on USDA's number would need.

### 10. Why a correct forecast loses money

The development check already hinted at it: in August 2005 the model correctly expected a cut (USDA cut
5.8 bu/ac), and December corn *fell* 7¢, because the market had priced a bigger cut. Prices react to
USDA's surprise against what traders expected, not against USDA's previous number. A comparison against
the analyst survey consensus was pre-registered, but no historical survey series could be sourced, so it
did not run. The options market stood in for the market's expectation (secondary analyses, not
pass/fail):
- **The market's lean is the hurdle.** The 25-delta risk reversal (whether calls or puts are dearer the
  day before the report) called USDA's direction only 52.6% of the time, the model 63.2%. But when the
  model *agreed* with that lean its trades lost $159 on average (16 trades); when it disagreed they were
  flat (−$4, 22 trades). A forecast that agrees with the market is already in the price.
- **Report risk is priced about right.** Report-day moves averaged 8.6 ¢ against 5.5 ¢ implied by the
  day-before at-the-money vol, and implied vol fell 2.1 points after the report. But selling a straddle
  into each report averaged −$10 (CI −$52 to +$36): the option market charges a fair premium for the event.

The lesson, which a desk would recognise: an information edge on the data is not a trading edge in the
futures that already aggregate that data. It points to markets that settle *on* the numbers, which is
Part A's target and Part C's test.

## Part C. The market check against Kalshi

### 11. Live paper comparison (6 Dec 2026, no orders)

Refitted on 2000–2025 and fed USDA's November 2026 state forecasts, the A2 model disagreed with Kalshi
by 10–14 points on a few thresholds: South Dakota above 150 bu (model 76%, market 62¢), Wisconsin above
184 (42% vs 53.5¢), Iowa production above 2.772 bn bu (61% vs 71.5¢). These are not trade signals as they
stand: the market has seen a month of harvest results the model has not, the model's thin tails inflate
apparent edges far from USDA's number, and the evidence on these particular states is weak. The snapshot
is frozen by SHA-256.

**One signal, end to end (South Dakota above 150).** USDA's November state forecast was 153.0 bu/ac. The
A2 model moved its best guess to 154.3 (momentum and mean reversion in USDA's revisions) with a typical
error of 5.35 bu, so its 80% range for the final was about 147.5–161.2. USDA prints whole bushels, so "above 150"
means 151 or more: P(final > 150.5) = 76%. Kalshi's ask was 63¢ with a 2¢ fee, an edge of 11¢, above the
2¢ threshold, so the rule paper-bought one contract at 63¢. It pays $1 if the January final is above 150.
This is one of the 14 signals J3 scores.

### 12. Pre-registered scoring (written before any contract settled)

- **January 2027, the live snapshot (J1–J3):** model Brier score below the market mid on the 15
  informative contracts (J1); lower in at least 3 of 4 groups (J2); paper P&L of the 14 signals above zero
  (J3). All pass → a confirm-each-order tool in paper mode only.
- **2026 replay (scored with J1–J3) and 2027 replay (scored January 2028), P1–P3:** at each USDA report,
  model vs the next day's Kalshi closing mid on all archived contracts. Model Brier below the market's on
  informative contracts (P1), paper P&L above zero (P2), and P1 at the November horizon alone (P3).
- **Real money** is considered only if J1–J3 and the 2027 P1–P3 pass and the platform terms and Swiss
  rules have been checked; every order is then confirmed individually.
- **Honest limit:** a season has only four outcomes (one final yield per Kalshi state and Iowa
  production), and strikes of one state move together. These are go/no-go gates against obvious failure,
  not proof of an edge.

The archive behind these tests (`src/archive_markets.py`) saves Kalshi quotes, daily candles and trades
of the corn yield and production contracts every week, so the 2027 replay can be scored from prices
recorded at the time, not reconstructed afterwards.

### 13. What would be traded, when, and how much

| Contract (Kalshi, settles on NASS's January Annual Summary) | Model | Status |
|---|---|---|
| State yield ladders: South Dakota, Wisconsin, Nebraska; Indiana from 2027 | A1 / A2 directly | Core |
| Iowa production | A2 yield × USDA's acreage (acreage risk not modelled) | Secondary |
| US yield vs USDA's October number | not tested | Not traded |
| December corn futures and options | Part B: trade failed, straddles ≈ 0 | Not traded |

The timing follows the test results. The edge over the free forecast is largest in the second half of
July, before USDA's first state forecast (A1: 24–35% better than trend), and smaller but real after the
October and November reports (A2: 3–4% better than USDA). There is nothing to trade in June, or after
the August and September reports. The registered size is one contract per signal (edge above 2¢ after
fees), held to settlement: at $1 per contract that is a test of the model, not a position. A real-money
size would be a separate decision, written down before use: a fixed season budget, a cap per state
(strikes on one state share a single outcome), and a fraction of the Kelly size because four outcomes a
season give a noisy estimate of the edge. The July window has its own pre-registered rules (M1–M3, 9 Dec 2026):
model Brier below the market's on 15 July and 1 August pooled, paper P&L above zero, and the Brier
result also at 1 August alone. In 2026 Kalshi listed the contracts only in mid-August; if that repeats,
the July rules are not scored and carry over to the next season.

## 14. Limitations

- **Small samples:** 12 development and 14 test seasons; all forecasts of a season are correlated.
- **Finals** are Quick Stats' latest revisions; Kalshi settles on the first-published January figure
  (later revisions are rare and small). The same applies to the trend.
- **Weather** is ERA5 reanalysis at two hand-picked points per state, standing in for the station data a
  desk would see in real time.
- **Condition ratings** exist from 2000 only, so early training seasons are centred on few years.
- **Acre weights** are June values; USDA updates harvested acres during the season, which also moves the
  national yield (the state-to-national aggregation reproduces USDA's revision with correlation 0.95).
- **Prices:** Bloomberg December settles (51 of 6,314 days used the last price where the settle was
  blank). Report-day slippage is assumed at 1 ¢/bu round trip; the settle-to-settle trade ignores intraday
  timing (USDA publishes at noon ET, so a desk could act within the same session).
- **No analyst consensus:** the futures market's expectation is proxied only through options.
- **Normal spreads:** too thin in the tails after USDA reports (A2), slightly too wide before (A1).

## 15. What I would do next

- Score Part C in January 2027 and January 2028 exactly as registered; nothing changes before then.
- A2: a fat-tailed (Student-t) spread, pre-registered and tested on live seasons only.
- A1: night temperatures in grain fill (the 2010 lesson) and county-level weights.
- Part B: the analyst consensus as benchmark and input, since predicting the *surprise* is what pays.

Deliberately out of scope: other crops, drought markets, other venues and automated trading. The project
stays on one question: calibrated probabilities for USDA's corn yield numbers, tested against markets.

## Reproduce

```bash
pip install -r requirements.txt          # pinned versions; NASS_API_KEY in .env
python -m src.ingest_nass --download && python -m src.ingest_wasde && python -m src.release_calendar
python -m src.ingest_acreage && python -m src.ingest_weather && python -m src.ingest_prices
python -m src.db && python -m src.features
# Part B
python -m src.nowcast && python -m src.models && python -m src.state_model && python -m src.backtest
python -m src.final_test --run-once      # one-time test (already run)
# Part A
python -m src.preseason                  # A1: development on 2000-2011
python -m src.preseason_test --run-once  # A1: one-time test (already run)
python -m src.state_final                # A2: development on 2000-2011
python -m src.state_final_test --run-once   # A2: one-time test (already run)
# Part C
python -m src.live_state --season 2026   # paper comparison with live Kalshi quotes
python -m src.archive_markets            # weekly Kalshi corn-yield archive
python -m src.score_live_jan2027 --run-once        # after settlement, ~12 Jan 2027
python -m src.replay_2027 --season 2026 --run-once # same day
python -m src.figures                    # README / one-pager charts from results/
```
