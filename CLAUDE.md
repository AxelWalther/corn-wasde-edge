# corn-wasde-edge: guide for Claude Code

## The project (one thesis)
Turn public crop/weather data into calibrated probabilities for USDA's corn yield numbers, tested against
futures and prediction markets. Summary: README.md. Write-up: docs/report.md. Pre-registrations, word for
word: docs/preregistration.md. The day-by-day history up to 9 Dec 2026 is in git (old CLAUDE.md versions).

| Part | What | Code | Status |
|---|---|---|---|
| A1 | State final yield distribution before USDA (15 Jun, 1 Jul, 15 Jul, 1 Aug), 14 states | preseason, preseason_test | TESTED 9 Dec 2026 (e11f074): all 3 rules pass; 1 Aug CRPS −34.6% vs trend, t −2.78 |
| A2 | State final yield distribution after each USDA report (Aug–Nov), 33 states | state_final, state_final_test, live_state | TESTED 6 Dec 2026 (232b661): all 3 rules pass; Nov −3.8% vs USDA, t −2.58; tails thin |
| B | US revision forecast + Dec corn report-day trade | nowcast, models, final_model, prob_forecast, backtest, final_test | TESTED 9 Dec 2026 (e57da8b): rules 1–2 pass, trade rule 3 fails (−$65/trade) |
| C | Model vs Kalshi prices | archive_markets, score_live_jan2027, replay_2027 | PENDING: score ~12 Jan 2027; 2027 replay Jan 2028 |

Model family (A1, A2): pooled Ridge (StandardScaler in a Pipeline, λ by inner leave-one-season-out) for
the mean; normal spread = out-of-sample errors by state × horizon shrunk to the horizon RMS (K = 4).
Scoring: CRPS, interval coverage, Brier; model vs benchmark = season-clustered paired t.

## Hard rules (do not break)
- **Point-in-time:** every DuckDB table has `available_date`; a forecast uses `available_date < cutoff`
  only (db.pit). NASS condition = Monday release (Tuesday after federal holidays); Drought Monitor =
  Thursday; weather through the day before; USDA's numbers as first published.
- **Split:** develop on 2000–2011 only; test 2012–2025 once, expanding window. CV holds out whole seasons.
- **Pre-register before any test:** model, benchmark and rules committed to the repo first.
- **One-time runners run once.** They need `--run-once`, refuse if results exist, record the commit.
  Never print or look at 2012–2025 results outside them. Never edit a frozen model or frozen input
  between registration and scoring (including file moves/renames of the Part C runners and what they import).
- Frozen inputs (SHA-256 checked): data/interim/live_kalshi_2026_2026-12-06.csv,
  data/interim/replay_2026_inputs.csv.

## What would be traded (Part C)
Kalshi only: state yield ladders (KXSDCORNYIELD, KXWICORNYIELD, KXNECORNYIELD, KXINCORNYIELD from 2027);
Iowa production (KXIACORN) secondary (acreage risk not modelled); KXUSCORNYIELD and Dec corn futures not
traded. Windows: 15 Jul–1 Aug (A1; rules M1–M3 registered 9 Dec 2026) and the day after the
Oct/Nov reports (A2). Size: 1 contract per signal (edge > 2¢ after fee). PAPER ONLY until J1–J3 (Jan 2027)
and P1–P3 (Jan 2028) pass and the owner has checked terms/Swiss rules; real orders confirmed one by one.

## Pending dates
- ~11–15 Jan 2027 (report week): run the archiver daily (last order books before markets close); once
  more after settlement.
- ~12 Jan 2027, once Kalshi shows the SD/WI/NE/IA contracts settled (the runner refuses before):
  `python -m src.score_live_jan2027 --run-once` and `python -m src.replay_2027 --season 2026 --run-once`;
  commit results; add to report Part C.
- After the Jan 2027 scoring, then before 15 Jun 2027: active-exit rule, a secondary paper rule for 2027
  (owner request, 28 Dec 2026). Hold-to-settlement stays primary; J/P/M rules are unchanged.
  - **Development, on the 2026 daily archive:** check whether Kalshi's mid converges to the model's
    probability between update dates, and size the entry threshold from observed bid–ask spreads.
  - **Draft rule:**
    - Enter only on model-update days, at edge > 5¢ (probability − ask − fee).
    - Add at most 1 contract, at the next model update, if the edge is still > 5¢.
    - Cap: 3 contracts per state per season, across strikes.
    - Exit early when bid − fee ≥ p_model; exit if an update puts the edge below 0; otherwise hold
      to settlement.
  - **Pre-register** in docs/preregistration.md before 15 Jun 2027; score in Jan 2028 vs
    hold-to-settlement on the same signals.
- Before 15 Jun 2027: write + dry-run the M1–M3 runner (pre-season window, docs/preregistration.md);
  watch whether Kalshi lists 2027 contracts before August. July 2027: `src.ingest_wasde`
  (August horizon of the replay).
- Jan 2028: `python -m src.replay_2027 --season 2027 --run-once`, the M1–M3 runner `--run-once`, and
  the active-exit rule's scoring.
- Weekly: archiver task "corn-wasde-edge market archiver" (Mon 19:00, `pythonw -m src.archive_markets --log`;
  logs in data/raw/markets/_logs/, last line "exit: ok"). Since 9 Dec 2026 it archives Kalshi corn
  yield/production series only (fixed list + discovery by title).

## Out of scope (owner decision, Dec 2026)
Other crops, drought markets, Polymarket, Kalshi vs options, trading tools beyond the paper-mode gate.

## Working style (the owner is a 2nd-year econ student heading to quant/commodity trading)
- Knows OLS, Ridge, Lasso, time-series CV, baselines. Flag new methods and link them to loss/regularisation.
- Write the code, then explain each key choice in 2–4 sentences, interview-ready. Add 1–2 lines of
  commodity-desk context where it fits.
- Small, readable functions; raw downloads cached in data/raw/ (gitignored); tidy outputs in data/interim/.

## Security (public repo)
- Never commit .env (NASS_API_KEY) or read it into chat.
- Bloomberg data is licensed: data/bloomberg/* gitignored except the empty template;
  results/final_test_trades.csv (prices) gitignored, only final_test_trades_public.csv is committed.
- Scan staged diffs for keys, tokens, personal paths and price data before every commit. Push only when
  the owner asks.
