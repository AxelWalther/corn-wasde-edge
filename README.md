# corn-wasde-edge

**Turning public crop and weather data into calibrated probabilities for USDA's corn yield numbers,
tested against futures and prediction markets.**

Every model here was developed on 2000–2011. Each model, its benchmark and its pass/fail rules were
committed to this repository *before* a single run on 2012–2025, with each season forecast only from
earlier seasons and data public at the time.

| Part | Question | Benchmark | Test 2012–2025 (run once) |
|---|---|---|---|
| **A1** State yield, 15 Jun–1 Aug | Distribution of each state's final yield before USDA's first state forecast | State trend | **Pass 3/3:** 1 Aug CRPS −34.6%, t −2.78, 13/14 seasons |
| **A2** State yield, Aug–Nov | Same, after each USDA report | USDA's latest number | **Pass 3/3:** after Nov −3.8%, t −2.58, 11/14 seasons |
| **B1** US yield revision | USDA's next national number | Trend, no change, condition baseline | **Pass 2/2:** direction 62.5% vs 55%; real gain only in August |
| **B2** December corn trade | Long/short on report day | Zero after costs | **Fail:** −$65/trade, CI [−$283, +$121] |
| **C** Market check | Do the state probabilities beat Kalshi's prices? | Kalshi mid | **Pending:** scored ~12 Jan 2027 and Jan 2028 |

**In one line:** the forecasts work and are calibrated, but futures already price public crop data, so
the test that matters is against contracts that settle on USDA's number itself (Part C).

![CRPS gain of the state forecast through the season](docs/fig/edge_through_season.png)

![Cumulative P&L of the December corn report-day trade](docs/fig/futures_trade_pnl.png)

- **One-page summary (PDF):** [docs/one_pager.pdf](docs/one_pager.pdf)
- **Write-up:** [docs/report.md](docs/report.md)
- **Pre-registrations, word for word, with each result:** [docs/preregistration.md](docs/preregistration.md)
- **Results files:** `results/` (one-time runs; each records the commit it ran on)

## One model, two stages of the season

All of Part A is one model family: a Ridge regression for the centre of the distribution and, for its
width, the model's own out-of-sample errors on earlier seasons, by state and horizon, shrunk toward the
average. **A1** uses crop ratings, planting and silking progress, drought and weather before USDA speaks;
**A2** uses USDA's state forecasts and their revisions after it does. Part B applies the same discipline
to the national revision and the futures market, and is a finished (negative) result: it is why the
project points at Kalshi rather than futures.

## What the model looks at

Inputs of the pre-season model (A1), each as it was known before the forecast date. Weather is measured
as the gap to the average of *earlier* seasons, so a value says "hotter / wetter than usual". The learned
effect is the Ridge coefficient fitted on 2000–2011, in bu/ac of final yield per one standard deviation of
the input (Ridge shrinks them all, so read signs and relative sizes, not exact magnitudes).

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

The crop ratings carry most of the signal; heat and planting date refine it, and matter most in extreme
years (2012). The national model (Part B) also uses vapour-pressure deficit (how dry the air is) and heat
in the two weeks around each state's silking date.

**Models tried (development, 2000–2011):** trend → condition-only regression → Ridge (kept). Lasso's
variable choice was unstable. Gradient-boosted trees (`src/boosting_dev.py`) were worse than Ridge at
every date (1 August: 12.7% higher CRPS, t = +5.0, Ridge better in 11 of 12 seasons): trees cannot
predict beyond the worst outcome in their training data, and 11 seasons contain few droughts.

## What would be traded

| Contract (Kalshi, settles on NASS's January Annual Summary) | Model | Status |
|---|---|---|
| State yield ladders: South Dakota, Wisconsin, Nebraska; Indiana from 2027 | A1 / A2 directly | **Core** |
| Iowa production | A2 yield × USDA's acreage (acreage risk not modelled) | Secondary |
| US yield vs USDA's October number | not tested (would need state forecasts aggregated) | Not traded |
| December corn futures and options | Part B: trade failed, straddles ≈ 0 | Not traded |

- **When:** 15 July–1 August (A1: 24–35% better than trend, before USDA's first state forecast) and the
  day after the October and November reports (A2: 3–4% better than USDA). Not in June (no edge) and not
  after the August or September reports (USDA's number is as good).
- **Size:** 1 contract per signal (edge above 2¢ after Kalshi's fee), held to settlement, under the
  pre-registered rules. Each contract pays $1, so this is a test of the model, not a position.
- **Real money:** not before 2028, and only if the January 2027 rules (J1–J3) and the 2027 replay rules
  (P1–P3) pass, the platform terms and Swiss rules have been checked, and each order is confirmed by hand.
  The July window has its own rules (M1–M3, pre-registered 9 Dec 2026; scored only if Kalshi lists
  the contracts before August, which it did not in 2026).

## Code map (`src/`)

| Part | Files |
|---|---|
| Data pipeline (point-in-time, DuckDB) | `ingest_nass`, `ingest_wasde`, `release_calendar`, `ingest_acreage`, `ingest_weather`, `ingest_prices`, `db`, `features` |
| A1 | `preseason` (development), `preseason_test` (one-time test) |
| A2 | `state_final` (development), `state_final_test` (one-time test), `live_state` (live Kalshi comparison) |
| B | `nowcast`, `models`, `state_model` (development), `final_model`, `prob_forecast`, `backtest`, `final_test` (one-time test), `bloomberg_template`, `ingest_bloomberg` |
| C | `archive_markets` (weekly Kalshi archive), `score_live_jan2027`, `replay_2027` |

The one-time runners (`*_test`, `final_test`, `score_live_jan2027`, `replay_2027`) need `--run-once`,
refuse to run if their results exist, and record the git commit. Frozen inputs are checked by SHA-256.

## Status
- [x] Data pipeline with `available_date` on every table and a truncation leak test (0 mismatches)
- [x] Part B: developed, frozen, tested once (9 Dec 2026): forecast rules pass, trade rule fails
- [x] Part A2: developed, frozen, tested once (6 Dec 2026): all rules pass; live paper log vs Kalshi
- [x] Part A1: developed, frozen, tested once (9 Dec 2026): all rules pass
- [x] Write-up ([docs/report.md](docs/report.md))
- [ ] Part C: score the live snapshot and the 2026 replay (~12 Jan 2027); 2027 replay (Jan 2028)
- Out of scope, to keep one question: other crops, drought markets, other venues, automated trading.

## Setup
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # add your NASS Quick Stats key
```
Commands to rebuild everything are at the end of [docs/report.md](docs/report.md#reproduce).

## Data
`data/raw/nass_corn_yield_track_record_2000_2025.txt`: USDA NASS, Crop Production Historical
Track Records (Apr 2026), US corn grain yield forecasts by month. No October report in 2013 or 2025.
Everything else is downloaded by the `ingest_*` scripts into `data/` (gitignored). Bloomberg prices are
licensed and never committed; `results/final_test_trades_public.csv` carries the trades without prices.
