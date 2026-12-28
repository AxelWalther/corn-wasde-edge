# v2: from a forecasting model to a paper-trading system on Kalshi (plan, 28 Dec 2026; not started)

## Context
- **What v1 is:** A1 (early-season) and A2 (after-report) passed their one-time tests.
- **What v1 can't do:** it only prices Kalshi on fixed dates, uses a normal distribution whose tails are
  thin, trades 1 contract, and has no engine.
- **The goal:** Axel wants the project to *implement* a strategy, not only forecast.
- **What earlier discussion settled (28 Dec):**
  - Futures directional trading stays dropped (Part B).
  - Kalshi spreads are tight: median 1¢ and p90 3–4¢ on thresholds priced 10–90¢. South Dakota alone has
    traded about 633k contracts (~$280k).
  - Historical data for development is complete. Kalshi history is one season from 18 Aug 2026.
  - News is used as a safety switch, not as a model input.

**Decisions (asked 28 Dec):**
- The daily engine runs on **GitHub Actions**, which also gives a public, timestamped paper record.
- The news switch is a **Claude API daily digest**.

**Intended outcome:**
- A v2 model and a daily paper-trading engine, developed Jan–May 2027 and pre-registered before 1 Jun 2027.
- Run forward through the 2027 season next to frozen v1, and scored once in Jan 2028.

## Hard constraints (from CLAUDE.md, unchanged)
- **Frozen files are untouched:** v1 files and everything the Part C runners import (`state_final`,
  `live_state`, `preseason`, `features`, `replay_2027`, `score_live_jan2027`) are not edited, moved
  or renamed.
- **v2 lives in new files only.** It *imports* v1 functions read-only.
- **2012–2025 is spent:**
  - v2 is developed on 2000–2011 with leave-one-season-out CV, then tested **forward only** (2027).
  - The final fit for 2027 uses all seasons up to 2026.
  - No v2 result on 2012–2025 is computed or shown.
- **Point-in-time:** `available_date < cutoff` everywhere; a truncation test covers the new daily
  features.
- **Paper only:** no orders and no Kalshi account calls. Public market-data API only.
- **Start date:** work starts after the January 2027 scoring (~12–15 Jan), so the J/P runs happen on a
  repo with no v2 code in their import path.

## Phase 0: checks before building (late Jan 2027)
1. **Kalshi API terms:**
   - Can quotes be stored in a public repo?
   - If not: the public log holds only our probabilities and decisions plus a hash of the quote used, and
     raw market data goes to a private store (a separate private repo or Actions artifacts).
2. **Kalshi fee schedule:** current taker and maker fee formulas, written into `src/v2/costs.py`.
3. **Satellite source:** NOAA STAR Vegetation Health Index, weekly by US state since 1982, free, no
   login. Check that a cropland-weighted series exists. Fallback: MODIS NDVI via NASA AppEEARS (free
   Earthdata account).
4. **Weather lag:** Open-Meteo archive (ERA5) runs ~5 days late. Fill the gap from Open-Meteo's
   forecast API `past_days`, flagged as `source=recent`.
5. **Claude API:** read the claude-api skill. Model `claude-haiku-5-5` for the digest, with structured
   JSON output. Estimate cost per season.

## Phase 1: data plumbing (Feb 2027)
New ingest modules, each writing `available_date`; tables added through a new `src/v2/db_v2.py` that
loads into `data/corn.duckdb` without changing `src/db.py`:
- `src/v2/ingest_vhi.py`:
  - weekly vegetation index by state, 2000–2027;
  - `available_date` = week end + publication lag, measured in Phase 0 (conservative: +7 days).
- `src/v2/ingest_live.py`:
  - current-season NASS condition/progress (reuse the query shapes in `src/ingest_nass.py`:
    `download_condition`, `download_progress`, `download_yield_forecasts`);
  - Open-Meteo daily, including the recent-days fill;
  - Drought Monitor.
  - Dry-run on the 2026 season to prove it works end to end.

## Phase 2: v2 model (Feb–Mar 2027, development on 2000–2011 only)
`src/v2/model.py` and `src/v2/dist.py`. Each component is kept only if it passes its pre-stated
development check.

| Component | Design | Reuse | Development check (2000–2011, LOSO by season) |
|---|---|---|---|
| **Daily early-season model** | Rows at every NASS Monday cutoff from 1 Jun to the August report; v1 A1 features + `days_to_aug` + interactions of `ge`/`kdd` with `days_to_aug` + vegetation index anomaly; Ridge, λ by inner LOSO | `features.weather_features`, `condition_snapshot`, `progress_snapshot`, `drought_snapshot`; `preseason.plant50`, `preseason.centre` (imported, not edited) | At v1's 4 dates, CRPS no worse than v1 A1 (paired t > −2 against v2 worse); vegetation index kept only if it lowers CRPS |
| **After-report, between reports** | v1 A2 mean (`state_final.fit_mean`); spread shrinks with harvest progress: σ_t = σ_m·(1 − b·harvested%), b fitted on development errors; adds a Dec–Jan horizon (after November) | `state_final.load_panel`, `fit_mean`, `loso_errors`, `spread` | Coverage of the 80% interval within 75–85% across harvest stages |
| **Fat tails** | Student-t with df chosen on standardized LOSO errors (log score); scale matched to the RMS; `prob_above` with the t CDF (keeping the +0.5 whole-bushel rule); CRPS numeric | `state_final.prob_above` logic | Tail coverage (5%/95%) closer to nominal than the normal; CRPS not worse |
| **State correlation** | Correlation of standardized LOSO errors across states within a season, shrunk toward one common correlation (Ledoit–Wolf style) | — | Used for risk only; report the shrinkage intensity |
| **Market blend** | p = σ(w·logit p_model + (1−w)·logit p_mid); **w = 0.5 fixed** (only one Kalshi season exists); sensitivity to w reported, not optimized | — | Computed on the 2026 archive as a description only, not used to pick w |

The 2026 Kalshi archive (after the January scoring) is used **only** to:
- measure spreads and depth;
- check convergence: whether mid moves toward the model between updates;
- size the entry threshold.

These are descriptive and stated in the pre-registration.

## Phase 3: the paper-trading engine (Apr–May 2027)
`src/v2/engine.py`, plus `costs.py`, `risk.py`, `news.py` and `ledger.py`.

**Each day:**
1. Ingest.
2. Fair values for every listed corn contract.
3. News flags.
4. Rule-based decisions.
5. Simulated fills.
6. Ledger update.
7. Commit the log.

**Rules (draft, finalised in the pre-registration):**
- **Entry:**
  - Only on update days: the day after the NASS Monday release, and the day after USDA reports.
  - Edge = p_blend − ask − fee > **5¢**, or the mirror for NO.
  - No entry in a state flagged by the news switch, until the next update.
- **Sizing:**
  - ¼-Kelly on a **$1,000 paper bankroll**.
  - Caps: ≤ 5% per contract, worst-case loss ≤ 15% per state, ≤ 40% total.
  - Book check: 95% loss from 10k joint draws using the correlation matrix ≤ 25% of bankroll.
- **Add:** at most 1 add per contract, only at a later update day with edge still > 5¢.
- **Exit:**
  - Take profit when bid − fee ≥ p_blend.
  - Exit when an update makes the edge < 0.
  - Otherwise hold to settlement.
- **Fills:**
  - Taker only, at the displayed best price, up to displayed size, from the order book the engine
    itself fetches at decision time.
  - Fee from `costs.py`.
  - No fills assumed beyond the displayed depth.
- **Ledger:** decisions, fills, positions and mark-to-mid P&L, daily.
  - Also a **hold-to-settlement shadow book** on the same entries, for the comparison.

**News switch (`news.py`):**
- Sources: free feeds only (USDA releases, NWS/SPC storm reports, ag newswire RSS).
- `claude-haiku-5-5` returns JSON `{state: {flag: bool, event, source_url}}`.
- Prompt and model version fixed in the pre-registration.
- Every digest is logged with a timestamp. API failure → no flag, and the failure is logged.

**GitHub Actions (`.github/workflows/paper_engine.yml`):**
- Daily cron at ~23:30 UTC, after NASS's 16:00 ET Monday release.
- Secrets: `NASS_API_KEY`, `ANTHROPIC_API_KEY`.
- Commits the day's ledger and digest to `paper/2027/` (public: probabilities, decisions, P&L).
- Raw quotes are handled as Phase 0 decides.
- **Also moves the weekly Kalshi archiver to Actions** (daily during the season), which fixes the missed
  laptop runs.

## Phase 4: pre-registration and freeze (by 1 Jun 2027)
Append a section "v2 forward test 2027" to `docs/preregistration.md` containing:
- the model spec and development results;
- engine rules and caps;
- the blend weight;
- the news prompt and model;
- fee formula and fill rules;
- the frozen parameter file hash.

**Rules, scored once in Jan 2028 by `src/v2/score_2027.py --run-once`:**
- **V1:** v2 probabilities beat Kalshi's mid (Brier) on informative contract-days at entry dates.
- **V2:** v2's Brier is below v1's on the same contract-days.
- **V3:** engine P&L after fees > 0, and reported against the hold-to-settlement shadow book.
- **Not scored** if fewer than 30 informative contract-days or fewer than 10 entries.
- Real money still requires J1–J3, P1–P3 and V1–V3, plus your terms/Swiss check and per-order
  confirmation.

The M1–M3 runner (already pending) is unchanged, and v1 keeps running its pre-registered schedule.

## Docs
- **CLAUDE.md:** add v2 to the parts table and pending dates.
- **README / report:** a short "v2: trading system (forward test 2027)" section once pre-registered.
  No results until Jan 2028.

## Verification
- **Unit tests** (`tests/test_v2.py`):
  - t-distribution `prob_above` and CRPS against numeric integration;
  - Kelly sizing and caps;
  - fee formula against Kalshi's published examples;
  - fill simulation on a hand-made order book;
  - ledger P&L for a settled contract.
- **Point-in-time:** a truncation test for the daily features (pattern of `features.truncation_test`):
  0 mismatches.
- **Frozen files:** `git diff` shows no change to frozen files; SHA checks in the Part C runners still
  pass.
- **End-to-end dry-run:** replay the engine on Aug–Dec 2026 from the archive, labelled "code test, not
  evidence".
- **Live dry-run:** one week on Actions in May 2027 before freeze: data arrives, the ledger commits, the
  digest returns JSON.
- **Security:** leak scan on every commit; secrets only in GitHub Actions secrets.
