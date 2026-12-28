# Forecasting US corn harvests, and testing the forecasts against markets

**Turning public crop and weather data into calibrated probabilities for USDA's corn yield numbers,
tested against futures and prediction markets.**

> **Why it matters:** every January the US Department of Agriculture (USDA) publishes each state's final
> corn yield. Grain prices move on USDA's numbers, and prediction-market contracts pay out on them.
>
> **What I built:** a model that forecasts each state's final yield months ahead, as a probability, using
> only data that was public at the time.
>
> **What I found:** by 1 August its forecast error is 35% smaller than the standard trend forecast's, and it
> was better in 13 of 14 test years. A second model predicted USDA's own revisions well, yet trading that
> view in corn futures lost money: the market already knew.
>
> **What's next:** a live test against a prediction market's prices, with rules fixed in advance, scored in
> January 2027.

## Background in four facts
- **USDA's numbers:** USDA forecasts each state's corn yield every month from August to November and
  publishes the final figure in January.
- **The unit:** yield is measured in bushels per acre (bu/ac); the US average is about 180 (a bushel of
  corn weighs about 25 kg).
- **Kalshi:** a US-regulated prediction market. A contract such as "South Dakota's final yield above 150"
  pays $1 if it happens and nothing otherwise, so its price reads as the market's probability.
- **Futures:** contracts on the price of corn itself; December corn is the benchmark for the US harvest.

```mermaid
flowchart LR
    subgraph A2["After-report forecast (A2)<br/>Aug to Nov"]
        D2["After each USDA report:<br/>USDA's state forecast<br/>and its recent revisions"] --> M2["Model starts from<br/>USDA's own number"]
    end
    subgraph A1["Early-season forecast (A1)<br/>mid-June to 1 Aug"]
        D1["Before USDA's first state forecast:<br/>crop ratings · planting · silking<br/>weather · drought"] --> M1["Model starts from<br/>the state's trend yield"]
    end
    M1 --> F["Forecast of the<br/>state's final yield:<br/>best guess<br/>± typical error"]
    M2 --> F
    subgraph C["Prediction-market test (C)<br/>Kalshi"]
        Q["Probability the final<br/>ends above each<br/>Kalshi threshold"] --> T{"Probability<br/>− price − fee<br/>above 2¢?"}
        T -- yes --> X["Paper trade:<br/>1 contract,<br/>held until January"]
        T -- no --> N["No trade"]
    end
    F --> Q
    B["Futures test (B), separate study:<br/>forecast USDA's national<br/>revision, trade corn<br/>futures on report day"] -.->|"lost money,<br/>priced in"| Q
```

**How it was tested:** every model was built on 2000–2011 data only. The model, the free forecast it had to
beat and the pass/fail rules were published in this repository *before* a single run on 2012–2025, and
each year was forecast only from earlier years and data public at the time.

## Results

| Part | What was tested | Compared with | Result (2012–2025, run once) |
|---|---|---|---|
| **Early-season forecast (A1)** | each state's final yield, mid-June to 1 August | the state's trend yield | ✔ forecast error 35% smaller by 1 August; better in 13 of 14 years |
| **After-report forecast (A2)** | the same, after each USDA report (August–November) | USDA's own latest number | ✔ error about 4% smaller after November; better in 11 of 14 years |
| **Futures test (B): forecast** | the direction of USDA's next US yield revision | simple baselines | ✔ right 62.5% of the time vs 55% |
| **Futures test (B): trade** | trading December corn futures on report day | breaking even after costs | ✘ lost $65 per trade over 40 trades |
| **Prediction-market test (C)** | do the state probabilities beat Kalshi's prices? | Kalshi's price | pending: scored ~12 January 2027 and January 2028 |

✔ = passed every rule fixed in advance; ✘ = failed one. Failures are reported, not tuned away.

**In one line:** the forecasts work and their probabilities are honest, but futures already price public
crop data, so the test that matters is against contracts that pay on USDA's number itself (Part C).

<details>
<summary><b>Technical results and the pre-registered pass rules</b></summary>

| Part | Question | Benchmark (the free forecast) | Test 2012–2025, run once (CRPS −34.6% = forecast error 35% lower) |
|---|---|---|---|
| **A1** State yield, 15 Jun–1 Aug | Distribution of each state's final yield before USDA's first state forecast | State trend | **Pass 3/3:** 1 Aug CRPS −34.6%, t −2.78, 13/14 seasons |
| **A2** State yield, Aug–Nov | Same, after each USDA report | USDA's latest number | **Pass 3/3:** after Nov −3.8%, t −2.58, 11/14 seasons |
| **B1** US yield revision | USDA's next national number | Trend, no change, condition baseline | **Pass 2/2:** direction 62.5% vs 55%; real gain only in August |
| **B2** December corn trade | Long/short on report day | Zero after costs | **Fail:** −$65/trade, CI [−$283, +$121] |
| **C** Market check | Do the state probabilities beat Kalshi's prices? | Kalshi mid | **Pending:** scored ~12 Jan 2027 and Jan 2028 |

**How each part was judged (rules fixed before the test; full text in
[docs/preregistration.md](docs/preregistration.md)):**
- **A1 and A2, the same three tests:** (1) the probability-forecast error (CRPS) is at least 10% (A1, at
  1 August) or 3% (A2, after November) below the benchmark's; (2) the gain is consistent across seasons, not
  one lucky year (season-clustered t below −2); (3) the ranges are honest: the 80% interval contains the
  actual final yield in 70–90% of cases.
- **B:** (1) error at least 10% below trend; (2) USDA's direction called right more than 55% of the time
  and more often than a condition-only model; (3) average trade profit above zero after costs.
- **C (pending):** (1) the model's probabilities beat Kalshi's prices (Brier score, the squared error of a
  probability); (2) the paper trades make money; (3) test (1) also holds at the strongest date on its own.
  Real money only if all pass.

</details>

![Forecast error reduction of the state forecast through the season](docs/fig/edge_through_season.png)

![Cumulative profit and loss of the December corn report-day trade](docs/fig/futures_trade_pnl.png)

- **One-page summary (PDF):** [docs/one_pager.pdf](docs/one_pager.pdf)
- **Write-up:** [docs/report.md](docs/report.md)
- **Pre-registrations, word for word, with each result:** [docs/preregistration.md](docs/preregistration.md)
- **Results files:** `results/` (one-time runs; each records the commit it ran on)

## From data to a trade: one real example

South Dakota, 6 December 2026, after USDA's November report (from the frozen paper-trading snapshot):

1. **USDA's latest number:** 153.0 bu/ac.
2. **Model best guess (after-report forecast, A2):** 154.3, USDA's number nudged up by the momentum and
   mean-reversion effects (below).
3. **Typical error:** 5.35 bu, so the 80% range for the final yield is about 147.5 to 161.2.
4. **Contract "South Dakota final yield above 150":** USDA prints whole bushels, so it pays if the final is
   151 or more. The model's probability: P(final > 150.5) = **76%**.
5. **Market:** Kalshi's ask is **63¢** for a contract that pays $1, plus a 2¢ fee.
6. **Edge:** 76 − 63 − 2 = **11¢** > 2¢, so the rule says paper-buy 1 contract at 63¢. It pays $1 if USDA's
   January final is above 150, otherwise nothing; scored around 12 January 2027 with the 13 other signals.

The honest caveat: by December the market has seen a month of harvest results that the model has not, so
an 11¢ gap may be the market knowing more, not the model being right. That is exactly what the
pre-registered January scoring checks.

## When we trade

On a few fixed dates in the season, never daily. Each position is one contract held until January (no
day-trading).

| Date (typical) | What happens | Paper test (pre-registered) | Real money, if all gates pass |
|---|---|---|---|
| 15 June, 1 July | Early-season forecast vs Kalshi closing price that day | recorded, not part of pass/fail | no (no proven edge) |
| 15 July, 1 August | Early-season forecast vs Kalshi closing price that day | yes, if edge > 2¢ | yes |
| USDA's August and September reports (~12 Aug, ~11 Sep) | After-report forecast vs Kalshi closing price the day after the report | yes, if edge > 2¢ | no (USDA's number is as good as the model) |
| USDA's October and November reports (~9 Oct, ~10 Nov) | same | yes, if edge > 2¢ | yes |
| ~12 January | USDA's Annual Summary: each contract pays $1 or nothing | settlement and scoring | settlement |

- **Why not every day:** the inputs only change weekly (crop ratings) or monthly (USDA), and fixing the dates
  in advance stops anyone from picking the best-looking moment after the fact.
- **Why the day after a USDA report:** it is the first full trading day in which the market has absorbed
  the report, so the comparison is fair to the market.
- **Futures test (B), for contrast:** one trade per report, in at the close the day before, out at the
  close of report day.
- 2026 USDA report dates, for reference: 11 September, 9 October, 10 November.

## What would be traded

| Contract (Kalshi, settles on NASS's January Annual Summary) | Model | Status |
|---|---|---|
| State yield ladders: South Dakota, Wisconsin, Nebraska; Indiana from 2027 | A1 / A2 directly | **Core** |
| Iowa production | A2 yield × USDA's acreage (acreage risk not modelled) | Secondary |
| US yield vs USDA's October number | not tested (would need state forecasts aggregated) | Not traded |
| December corn futures and options | Part B: trade failed, straddles ≈ 0 | Not traded |

- **When:** see the timeline above. The real-money windows follow the test results: 15 July–1 August
  (early season: 24–35% better than trend) and after the October and November reports (after-report:
  3–4% better than USDA).
- **Size:** 1 contract per signal (edge above 2¢ after Kalshi's fee), held to settlement, under the
  pre-registered rules. Each contract pays $1, so this is a test of the model, not a position.
- **Real money:** not before 2028, and only if the January 2027 rules (J1–J3) and the 2027 replay rules
  (P1–P3) pass, the platform terms and Swiss rules have been checked, and each order is confirmed by hand.
  The July window has its own rules (M1–M3, pre-registered 9 Dec 2026; scored only if Kalshi lists
  the contracts before August, which it did not in 2026).

## Part B: the futures study

Part B is the project's first study, and it is why the rest exists. Before each monthly USDA report
(August to November), a model forecast whether USDA would **raise or cut** its estimate of the US corn
yield. The trade: buy one December corn futures contract at the close the day before the report if a cut
was expected (less corn, higher price), sell one if a raise was expected, and close the position at the
end of report day. Tested once on 2012–2025: the direction was right 62.5% of the time, better than the
simple baselines, but the trade **lost $65 per trade** over 40 trades. Futures had already priced the same
public crop information, so being right about USDA was not enough. Hence Part A targets contracts that pay
on USDA's number itself, where being right is what pays.

## How the model works

Part A uses one recipe, fitted as two separate models because the information changes in August:
- **Best guess (expected final yield):** a Ridge regression (a linear regression that shrinks its
  coefficients to avoid overfitting) predicts how far the final yield will land from a starting point
  (early season: the state's trend yield; after a report: USDA's latest state forecast).
- **Typical error (the uncertainty):** how far off that guess has been on earlier seasons it did not see,
  by state and date, pulled toward the average so a state with few seasons does not get an extreme value.
- Together they give a bell-shaped (normal) distribution for the final yield, and from it the probability
  of ending above any threshold. Example: best guess 154.3 bu/ac, typical error 5.35 bu, so the final
  lands between 147.5 and 161.2 in 80% of cases.

**What drives it:** before August, the crop-condition ratings carry most of the signal, and heat and
planting date refine it, mattering most in extreme years such as the 2012 drought. After August, the model
starts from USDA's number and only corrects two habits in USDA's revisions: forecasts far above trend tend
to come down, and revisions tend to continue in the same direction.

<details>
<summary><b>Inputs and learned effects, early-season forecast (A1)</b></summary>

Each input is taken as it was known before the forecast date. Weather is measured as the gap to the
average of *earlier* seasons, so a value says "hotter / wetter than usual". The learned effect is the
Ridge coefficient fitted on 2000–2011, in bu/ac of final yield per one standard deviation of the input
(Ridge shrinks them all, so read signs and relative sizes, not exact magnitudes).

| Input | Source | Why it matters for corn | Learned effect |
|---|---|---|---|
| Crop condition: % rated good/excellent and a 1–5 condition index | USDA Crop Progress (weekly) | farmers' and agronomists' field-by-field read of the crop | +1.4 and +1.6 |
| Heat: days above 30 °C, since 1 May and in the last 30 days | ERA5 reanalysis (Open-Meteo) | heat stress cuts kernels, worst around pollination | −1.8 and −1.7 |
| Planting date (day the state is 50% planted) | USDA Crop Progress | late planting shortens the season and pushes pollination into hotter weeks | −1.4 |
| Silking progress (% of the crop pollinating) | USDA Crop Progress | a crop ahead of schedule has passed its riskiest stage | +0.9 |
| Root-zone soil moisture, last 14 days | ERA5 reanalysis | water the roots can reach in the weeks that decide yield | +0.7 |
| Growing degree days since 1 May | ERA5 reanalysis | accumulated warmth; beyond a point it means heat, not growth | −0.9 |
| Rainfall, since 1 June and last 30 days | ERA5 reanalysis | water supply; mostly already reflected in ratings and soil moisture | −0.2 and +0.3 |
| Weekly change in % good/excellent | USDA Crop Progress | whether the crop is improving or deteriorating | +0.3 |
| Drought severity index | US Drought Monitor | area and intensity of drought in the state | −0.1 |

The national model (Part B) also uses vapour-pressure deficit (how dry the air is) and heat in the two
weeks around each state's silking date.

</details>

<details>
<summary><b>Inputs and learned effects, after-report forecast (A2)</b></summary>

Once USDA publishes a state forecast, it already contains most of the information, so A2 starts from
USDA's number and only learns what is systematic in USDA's own revisions.

| Input (all public at the report) | What it captures | Learned effect |
|---|---|---|
| USDA's state forecast minus the state's trend | **mean reversion**: forecasts far above trend tend to come down | −0.08 bu per bu |
| USDA's last revision for the state | **momentum**: revisions tend to continue | +0.12 |
| USDA's revision to the national yield | momentum at the national level | +0.16 |
| USDA's state revision since August; US yield vs its trend | slower-moving context | +0.02; +0.05 bu per bu |
| Report month | how much revision is still to come | shifts by month |

(Raw units: bu/ac of final yield per bu/ac of the input; Ridge fitted on 2000–2011, λ ≈ 400.)

</details>

<details>
<summary><b>Models tried</b></summary>

Development, 2000–2011: trend → condition-only regression → Ridge (kept). Lasso's variable choice was
unstable. Gradient-boosted trees (`src/boosting_dev.py`) were worse than Ridge at every date (1 August:
12.7% higher CRPS, t = +5.0, Ridge better in 11 of 12 seasons): trees cannot predict beyond the worst
outcome in their training data, and 11 seasons contain few droughts.

</details>

## Terms used
- **Bushels per acre (bu/ac):** the unit of corn yield; the US average is about 180.
- **Benchmark:** the free forecast anyone has without a model (the trend yield, or USDA's own number).
- **Out-of-sample:** tested on years the model never saw while it was being built.
- **Pre-registered:** the model and the rules were committed publicly before the test was run, so they
  could not be adjusted after seeing the answer.
- **Calibrated:** the stated probabilities are honest; 80% ranges contain the outcome about 80% of the time.
- **CRPS:** the error of a probability forecast; the equivalent of mean absolute error for a whole
  distribution. It rewards a forecast that is both centred on the outcome and appropriately narrow.
- **Season-clustered t:** tests whether the gain holds across seasons rather than coming from one year;
  below −2 means consistent.
- **Kalshi:** a US-regulated prediction market; its contracts pay $1 if an event happens, else nothing.
- **Futures:** exchange-traded contracts on the future price of corn.
- **Paper trade:** a trade recorded as if placed, with no money at risk.
- **Edge:** the model's probability minus the price paid and the fee, in cents per $1 contract.

<details>
<summary><b>For developers: code map, status, setup, data</b></summary>

### Code map (`src/`)

| Part | Files |
|---|---|
| Data pipeline (point-in-time, DuckDB) | `ingest_nass`, `ingest_wasde`, `release_calendar`, `ingest_acreage`, `ingest_weather`, `ingest_prices`, `db`, `features` |
| A1 | `preseason` (development), `preseason_test` (one-time test), `boosting_dev` (boosted-tree comparison) |
| A2 | `state_final` (development), `state_final_test` (one-time test), `live_state` (live Kalshi comparison) |
| B | `nowcast`, `models`, `state_model` (development), `final_model`, `prob_forecast`, `backtest`, `final_test` (one-time test), `bloomberg_template`, `ingest_bloomberg` |
| C | `archive_markets` (weekly Kalshi archive), `score_live_jan2027`, `replay_2027` |
| Figures | `figures` (README and one-pager charts, from `results/` only) |

The one-time runners (`*_test`, `final_test`, `score_live_jan2027`, `replay_2027`) need `--run-once`,
refuse to run if their results exist, and record the git commit. Frozen inputs are checked by SHA-256.

### Status
- [x] Data pipeline with `available_date` on every table and a truncation leak test (0 mismatches)
- [x] Part B: developed, frozen, tested once (9 Dec 2026): forecast rules pass, trade rule fails
- [x] Part A2: developed, frozen, tested once (6 Dec 2026): all rules pass; live paper log vs Kalshi
- [x] Part A1: developed, frozen, tested once (9 Dec 2026): all rules pass
- [x] Write-up ([docs/report.md](docs/report.md))
- [ ] Part C: score the live snapshot and the 2026 replay (~12 Jan 2027); 2027 replay (Jan 2028)
- Out of scope, to keep one question: other crops, drought markets, other venues, automated trading.

### Setup
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # add your NASS Quick Stats key
```
Commands to rebuild everything are at the end of [docs/report.md](docs/report.md#reproduce).

### Data
`data/raw/nass_corn_yield_track_record_2000_2025.txt`: USDA NASS, Crop Production Historical
Track Records (Apr 2026), US corn grain yield forecasts by month. No October report in 2013 or 2025.
Everything else is downloaded by the `ingest_*` scripts into `data/` (gitignored). Bloomberg prices are
licensed and never committed; `results/final_test_trades_public.csv` carries the trades without prices.

### Licence
Code: MIT ([LICENSE](LICENSE)). Third-party data keeps its own terms (USDA, ERA5/Open-Meteo, Drought
Monitor, Kalshi); Bloomberg data is not included.

</details>
