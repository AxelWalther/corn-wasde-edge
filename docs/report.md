# Can crop and weather data predict USDA's corn yield revisions, and can you trade them?

*corn-wasde-edge: project report. Status: first study tested once on 2012–2025 (9 Dec 2026, Bloomberg
December settles); second study (section 11) tested and logged live; third study (section 12)
tested 9 Dec 2026, all rules pass.*

## Summary

Every month from August to November, USDA's Crop Production report revises its estimate of the US
corn yield, and December corn futures move on the news. This project asks whether a nowcast built
only from public crop-condition and weather data, available *before* each report, can predict the
**direction and size of USDA's revision**, and whether that prediction makes money trading
December corn on report day.

The design is built to avoid look-ahead bias: every data point carries the date it became public,
models are developed on 2000–2011 only, and the evaluation rules and the final model were fixed in
writing before the 2012–2025 test set was touched.

**Development findings (2000–2011, 48 reports):**
- USDA's previous number is a hard benchmark. A model that predicts the yield *level* from scratch
  (trend, or trend + condition) is far worse than "USDA won't change" (MAE 4.2–6.1 vs 2.8 bu/ac).
- What predicts a revision is what changed *since USDA's last number*. A one-variable model on the
  change in the share of the crop rated good/excellent called the direction right 32 of 47 times
  (68%) and is the only simple model to beat "no change" on error.
- Ridge, Lasso and a 14-state panel model did not beat that one-variable baseline by a
  statistically meaningful margin. With 12 seasons, simple wins.
- A correct call on USDA's direction can still lose money: in 2005 the model called both the
  August cut and the October raise right and lost on both, because the market expected larger moves.

**Test results (2012–2025, 54 reports, run once): the forecast works, the trade does not.** Two of
the three pre-registered rules pass. The model called the direction of USDA's revision right 62.5%
of the time (Aug–Oct), above the condition baseline's 55%, and its probability forecast of USDA's
number beat "no change" by 11% on CRPS. But one December corn contract traded on its call from the
close before the report to the report-day close lost $65 per trade on average (40 trades, 95% interval
−$283 to +$121). Being right about USDA is not the same as being right about the market: when the
model agreed with the lean of the options market, its trades lost the most, because the move was
already priced.

**Second study: final state yields (section 11), tested.** Kalshi's liquid corn contracts settle on
the NASS *final* state yield, not on the monthly revisions. A second model, pre-registered and frozen
on 2000–2011, gives the probability distribution of each state's final yield after each USDA report.
On the one-time 2012–2025 test it passed all three of its rules: after the November report it beat
"USDA's number is final" by 3.8% on CRPS (season-clustered t = −2.58, better in 11 of 14 seasons),
with 78% coverage of its 80% intervals. Its tails are too thin, and it was logged on paper against
live Kalshi prices in December 2026.

**Third study: before USDA's first state forecast (section 12), tested.** From crop ratings and
weather at 1 August, a frozen model beat the state trend yield by 34.6% on CRPS (t = −2.78, 13 of 14
seasons, 85% coverage of 80% intervals), passing all three rules. No gain in mid-June; the edge builds
through July. Almost all of it comes from the crop-condition ratings.

## 1. The question and why it matters

USDA's monthly yield estimate is one of the main scheduled price events in grains. The revision
r = Y(this report) − Y(USDA's previous number) is in bushels per acre; for August the previous
number is the July WASDE projection, which is largely trend-based. Revisions are largest in August
(mean absolute 4.7 bu/ac on 2000–2011), when the first survey-based estimate replaces the projection.

The trade is deliberately simple: hold one December corn contract from the close before the report
to the report-day close. Long if the model expects a cut (bullish), short if it expects a raise.

## 2. Data

| Source | What | Point-in-time rule |
|---|---|---|
| USDA NASS track record | US yield forecasts Aug–Nov, as first published (the target) | report date |
| WASDE (ESMIS) | July US corn yield projection, 2000–2025 (prior for August) | release date |
| NASS Crop Progress | Weekly condition (very poor…excellent) and crop stages, 46 states | Monday 4 pm ET; Tuesday after federal holidays |
| Open-Meteo (ERA5) | Daily weather at 2 points in each of 14 states (~90% of US acres) | end of each day |
| US Drought Monitor | Weekly % area in drought, by state | Thursday release |
| NASS Acreage (June) | State harvested-acre weights, as first published | late June |
| NASS release calendar | Report dates, from the date printed in each report | — |
| Prices | December corn settles (Bloomberg); Yahoo front month as a labelled proxy | end of day |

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

## 3. Design

**Point-in-time by construction.** Every table in the DuckDB database has an `available_date`, and
features for a report use only rows with `available_date < report_date`. A leak test recomputes
features on tables truncated at each report date and checks they are identical (0 mismatches).
Weather "normals" are averages of *earlier* seasons only (1991 onwards), like the trend.

**Split.** Development on 2000–2011; test on 2012–2025, run once, each season refitted on all earlier
seasons (expanding window). Cross-validation always holds out whole seasons, because the four
reports of a season share one crop and one weather year.

**Pre-registration.** Success rules (README), fixed before any model was run:
1. Nowcast MAE at least 10% better than trend.
2. Direction hit rate above 55% and above the condition baseline (Aug–Oct reports).
3. Mean trade P&L above zero after costs (1 ¢/bu round trip = $50/contract), with a season-bootstrap
   95% interval.

## 4. Features

Per report and state, and acre-weighted to the US:
- **Condition:** % good+excellent, a 1–5 condition index, and their change since USDA's previous number.
- **Crop stage:** % silking, dented and mature; the date the state reached 50% silked.
- **Weather:** growing degree days, "killing" degree days above 30 °C, rainfall, vapour-pressure
  deficit and soil moisture over the season, the last 30/14 days and since the previous report, each
  also as an anomaly vs earlier seasons; heat in a ±14-day window around each state's silking date.
- **Drought:** % of area in severe drought or worse, and the Drought Severity and Coverage Index.
- **Context:** how far USDA's previous number sits above trend; month dummies.

## 5. Development results (2000–2011, leave-one-season-out)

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
1. **Model the change, not the level.** Once USDA's previous number is known, the error on USDA's
   level and on the revision are the same thing. Level models throw away the information already
   in USDA's number. The condition-change slope is about 0.3 bu/ac per rating point (season-clustered
   se 0.12).
2. **Twelve seasons is the real sample size.** Paired tests of the loss differences between models
   (season-clustered, in the spirit of Diebold–Mariano) put every candidate within noise of the
   simple baseline (|t| < 1.2). Moving to 672 state-level rows did not help: the states of one season
   share the same weather year.
3. **Lasso's feature selection was fragile.** Filling in five states' weather normals, a planned data
   fix, moved the Lasso from MAE 2.51 to 2.84, because its selected feature set changed in two folds.
   Ridge moved from 2.62 to 2.68. The frozen model was switched to Ridge before any test result was
   seen, with the reason recorded in the README.
4. **One season can make a coefficient.** Rainfall got a negative coefficient (wetter → cuts), but only
   given the condition rating, and almost entirely because of 2010 (−0.69 → −0.08 without it): a wet
   year with good ratings, warm nights and disappointing yields. It was kept rather than removed by
   hand.
5. **November is unpredictable from this data.** Revisions are small and come from harvest results;
   every model was worse than "no change", so the frozen model makes no November call.

## 6. Frozen model

National Ridge regression on 25 features, standardised inside a pipeline, with the penalty chosen
by leave-one-season-out CV within each refit; November = no change. Code: `src/final_model.py`.
The test runner (`src/final_test.py`) refuses to run twice and records the git commit it ran on.

## 7. Test results (2012–2025)

Run once on 9 Dec 2026 (commit e57da8b; `results/final_test_results.json`), each season refitted on
all earlier seasons, December corn settles from Bloomberg for every report (102/102 priced; a Yahoo
cross-check on 50 Oct/Nov report days agrees to a median 0.0 ¢). The first attempt crashed in the
options side-analysis before writing or printing anything; the label-only fix is commit e57da8b.

| Rule | Result | Pass? |
|---|---|---|
| 1. MAE ≥10% better than trend | 2.14 vs 7.89 bu/ac (−73%) | ✓ |
| 2. Hit rate >55% and above condition baseline (Aug–Oct) | 62.5% vs 55.0% | ✓ |
| 3. Mean trade P&L > 0 after costs (95% CI) | −$65 per trade, CI [−$283, +$121], 40 trades, 45% winners | ✗ |

Rule 1 is an easy bar: the trend is a poor forecast of monthly revisions. Against the real benchmarks
the gain is small:

| MAE (bu/ac) | All | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|
| No change | 2.29 | 4.79 | 1.73 | 0.78 | 1.64 |
| Condition baseline | 2.17 | 4.27 | 1.77 | 1.18 | 1.33 |
| **Frozen Ridge** | **2.14** | **3.54** | 1.98 | 1.28 | 1.64 (no call) |
| Trend | 7.89 | 7.23 | 7.57 | 8.84 | 8.04 |

The model earns its keep in August, when USDA replaces the July trend-based projection with the first
survey: there it beats "no change" by 26%. In September and October USDA's previous number is very
hard to beat. The trades follow the same pattern: August +$71 per trade (14 trades), September
−$176 (14), October −$96 (12). One season dominates the total: 2012 (the drought) lost $3,112 of the
−$2,612 total, because the model called USDA's cuts correctly while the market had already priced them.
That is reported, not removed: the rule was fixed in advance.

## 8. Trading: what a correct forecast is worth

On 2004–2011 (development check, Yahoo proxy prices, 16 trades) the frozen model averaged +$23
per trade, with a 95% interval of −$281 to +$318: no evidence either way, as expected from 16
trades. The trade-by-trade detail is more instructive. In August 2005 the model correctly expected a
cut (USDA cut 5.8 bu/ac), and December corn *fell* 7¢: the market had priced a bigger cut. Prices
react to USDA's surprise against the analyst consensus, not against USDA's previous number.

A secondary analysis against the analyst survey consensus was pre-registered before the test
(README), but no historical survey series could be sourced on the terminal, so it did not run.

**The test confirmed it (secondary analyses, not pass/fail):**
- **The market's lean is the hurdle.** The 25-delta risk reversal (whether calls or puts are dearer
  the day before the report) called USDA's direction only 52.6% of the time, the model 63.2%. But
  when the model *agreed* with that lean its trades lost $159 on average (16 trades); when it disagreed
  they were flat (−$4, 22 trades). A forecast that agrees with the market is already in the price.
- **Report risk is priced about right.** Report-day moves averaged 8.6 ¢ against 5.5 ¢ implied by the
  day-before at-the-money vol, and implied vol fell 2.1 points after the report (the vol crush). But
  selling a straddle into each report averaged −$10 (CI −$52 to +$36): the option market charges a
  fair premium for the event.
- **The probabilities are useful (S6).** As a distribution of USDA's printed number, the model beat
  "no change" on CRPS (1.58 vs 1.78) and Brier for a cut (0.233 vs 0.250); its 80% intervals covered
  89%, i.e. slightly too wide. That is what a market settling on USDA's number would need.

The lesson, which a desk would recognise: an information edge on the data is not a trading edge in
the futures that already aggregate that data. It points to markets that settle *on* the numbers
(section 11) rather than on prices.

## 9. Limitations

- **Small sample:** 12 development seasons and 14 test seasons; reports within a season are correlated.
- **Final yields** used for the trend are Quick Stats' latest revisions, not first-published values
  (revisions are typically under 1 bu/ac).
- **Weather** is ERA5 reanalysis at two hand-picked points per state, standing in for the station data
  a desk would see in real time.
- **Acre weights** are June values; USDA updates harvested acres during the season, which also moves
  the national yield (the state-to-national aggregation reproduces USDA's revision with correlation
  0.95).
- **Prices:** Bloomberg December settles (51 of 6,314 days used the last price where the settle was
  blank). Report-day slippage is assumed at 1 ¢/bu round trip; the settle-to-settle trade ignores
  intraday timing (USDA publishes at noon ET, so a desk could act within the same session).
- **No analyst consensus:** the market's expectation is proxied only through options (risk reversal).

## 10. What I would do next

- Use the analyst consensus as the benchmark and as an input: predicting the *surprise* is what pays.
- Night temperature during grain fill (the 2010 lesson), county-level production weights.
- Run the frozen model live through the 2027 season.
- State study: a fat-tailed (Student-t) spread to fix the thin tails, tested on live seasons only.

## 11. Second study: probability of the final state yield

**Why a second study.** The contracts that actually trade on corn yields are Kalshi's state ladders:
"Will South Dakota's 2026 final corn yield be above 150 bu/ac?", settled on the first NASS Crop
Production Annual Summary, with 15k–90k contracts per threshold and 1¢ spreads (December 2026). No
exchange lists the August–November revisions the first study forecasts. A contract that pays on
USDA's number itself also removes the problem of section 8: being right about USDA is what pays.

**Design.** Same discipline as the first study, written down before any test (README, "Second study").
- **Rows:** season × state × report month, 33 states, 1,572 development rows.
- **Target:** the remaining revision, final − USDA's latest state forecast. USDA's number already
  contains most of the information; the model only learns what is systematic in what is left.
- **Information:** only numbers public at the report: the state forecast vs its trend, the state's last
  revision and its revision since August, the national revision and the national gap to trend.
- **Model:** Ridge on the pooled panel for the mean; for the spread, the model's *out-of-sample* errors
  inside the training seasons, by state and month, shrunk toward the month average (South Dakota's
  final moves far more than Iowa's). Benchmark: USDA's latest number with one average spread per month.
- **Score:** CRPS, the probabilistic version of mean absolute error, plus interval coverage.

**Development (2000–2011).** Six candidates (three means × two spreads); the frozen one won at the
November horizon: CRPS 3.07 vs 3.22, season-clustered t = −3.4, better in 9 of 12 seasons. Ridge
learned two effects, heavily shrunk: *mean reversion* (a state forecast far above trend tends to come
down: −0.08 bu per bu) and *momentum* (USDA's last state revision, +0.12, and national revision, +0.16,
tend to continue). Nothing beat the benchmark after the August or September reports: early-season
uncertainty is the weather year, shared by all states.

**One-time test (2012–2025, expanding window, run once on 6 Dec 2026).**

| Rule (after the November report, all states) | Result | Pass? |
|---|---|---|
| R1. CRPS at least 3% below the benchmark | 3.861 vs 4.012 (−3.8%) | Yes |
| R2. Season-clustered t below −2 | −2.58, better in 11 of 14 seasons | Yes |
| R3. 80% interval covers 70–90% of finals | 77.8% | Yes |

| Horizon | CRPS gain vs benchmark | t (season-clustered) |
|---|---|---|
| After August report | −0.6% (worse) | +0.35 |
| After September report | +1.4% | −1.56 |
| After October report | +3.2% | −2.34 |
| After November report | +3.8% | −2.58 |

Two weaknesses: the intervals are too narrow in the tails (the 50% interval covered 44% of finals, the
90% interval 85%), and on the five states Kalshi lists, taken alone, the gain is not significant
(−3.0%, t = −0.76, 70 observations).

**Live paper comparison (6 Dec 2026, no orders).** Refitted on 2000–2025 and fed USDA's November 2026
state forecasts, the model disagreed with the market by 10–14 points on a few thresholds: South Dakota
above 150 bu (model 76%, market 62¢), Wisconsin above 184 (42% vs 53.5¢), Iowa production above
2.772 bn bu (61% vs 71.5¢). These are not trade signals as they stand: the market has seen a month of
harvest results the model has not, the model's thin tails inflate apparent edges far from USDA's
number, and the evidence for these particular states is weak. The log is scored against the January
2027 Annual Summary.

**What it shows.** A pre-registered probabilistic model can beat USDA's own number on the quantity
that a liquid market settles on, by a small but significant margin, late in the season. Whether that
margin survives the market's extra information is the question the live log answers.

## 12. Third study: the state yield before USDA's first forecast

**Why.** Kalshi's state ladders trade from spring, but USDA's first state forecast comes only in
August, where the second study starts. Before that, the free forecast is the state's trend yield.
Question: from mid-June to early August, can public crop and weather data give a better probability
distribution of each state's final yield?

**Design** (README, "Third study", frozen 7 Dec 2026 on 2000–2011). Rows: season × 14 states × four
cutoff dates (15 Jun, 1 Jul, 15 Jul, 1 Aug), with only data public before each cutoff. Target: final
yield minus trend. Mean: Ridge on condition ratings, planting date, silking, drought and weather
anomalies (heat above 30 °C, degree days, rain, soil moisture). Spread: out-of-sample errors by state
and horizon, shrunk. Benchmark: trend with one spread per horizon.

**One-time test (2012–2025, expanding window, run once on 9 Dec 2026).**

| Rule (1 Aug, all 14 states) | Result | Pass? |
|---|---|---|
| Q1. CRPS at least 10% below trend | 6.19 vs 9.47 (−34.6%) | Yes |
| Q2. Season-clustered t below −2 | −2.78, better in 13 of 14 seasons | Yes |
| Q3. 80% interval covers 70–90% of finals | 84.7% | Yes |

| Cutoff | CRPS gain vs trend | t (season-clustered) | 80% coverage |
|---|---|---|---|
| 15 June | 0.7% | −0.18 | 82% |
| 1 July | 10.7% | −1.58 | 84% |
| 15 July | 23.7% | −2.22 | 86% |
| 1 August | 34.6% | −2.78 | 85% |

On the five states Kalshi lists, the 1 August gain is 32.6% (t = −2.17). The test gain is larger than
in development (23%) partly because of the 2012 drought (CRPS 13.2 vs trend 30.9); without 2012 it
is still 27.7%. 2019 is the one season where trend did slightly better.

**What it shows.** The information arrives with the crop: in mid-June the model knows nothing trend
does not; by mid-July it is clearly better; by 1 August it removes about a third of trend's error. The
gain comes from the crop-condition ratings: the full Ridge was not significantly better than a model
on condition alone at any cutoff, so the heat and planting variables are a small refinement, not the
source. The exception is the extreme year: in 2012 the heat variables cut the error from 16.0
(condition only) to 13.2, which is when they matter most for a trader. Unlike the second study, the intervals are slightly too wide rather than too narrow.

**For trading.** This gives a tested prior for Kalshi's state ladders in July, before USDA speaks. It
says nothing yet about Kalshi's prices, which already reflect the same public crop ratings; the 2027
replay is the test of that.

## Reproduce

```bash
pip install -r requirements.txt          # pinned versions; NASS_API_KEY in .env
python -m src.ingest_nass --download && python -m src.ingest_wasde && python -m src.release_calendar
python -m src.ingest_acreage && python -m src.ingest_weather && python -m src.ingest_prices
python -m src.db && python -m src.features
python -m src.nowcast && python -m src.models && python -m src.state_model && python -m src.backtest
python -m src.final_test --run-once      # one time only
python -m src.state_final                # second study: development on 2000-2011
python -m src.state_final_test --run-once   # second study: one-time test (already run)
python -m src.live_state --season 2026   # paper comparison with live Kalshi quotes
```
