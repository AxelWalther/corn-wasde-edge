# corn-wasde-edge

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

## Status
- [x] Step 1: target data found (NASS Crop Production Historical Track Records)
- [x] Step 2: ingestion (NASS condition, weather, prices, COT) into DuckDB (Dec-contract prices pending)
- [ ] Step 3: features + nowcast (features and baselines done; Ridge/Lasso next)
- [ ] Step 4: signal + backtest
- [ ] Step 5–6: MCP server + agent pre-report note
- [ ] Step 7: results write-up

## Setup
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # add your NASS Quick Stats key
```

## Data
`data/raw/nass_corn_yield_track_record_2000_2025.txt`: USDA NASS, Crop Production Historical
Track Records (Apr 2026), US corn grain yield forecasts by month. No October report in 2013 or 2025.
