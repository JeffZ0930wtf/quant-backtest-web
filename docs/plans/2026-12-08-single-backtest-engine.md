# Single Backtest Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. The user has explicitly selected Astra–Luna parallel implementation; use independent A/B/C ownership and scoped review gates, not another approval round.

**Goal:** Deliver one genuine backtest engine, two editable root strategies, expression-only screening, data-only scheduling, and a simpler history-centered UI, then validate and deploy with rollback.

**Architecture:** Build the single event loop/accounting system from UnifiedBacktest; all active strategies are DecisionStrategy callbacks. Keep HTTP/persistence orchestration separate from calculation, remove legacy calculation dispatch, and preserve old results as readable history. The exact cross-owner interfaces are frozen in docs/architecture/single-backtest-engine.md.

**Tech Stack:** Python 3.12, existing FastAPI/pandas/numpy/DuckDB/Parquet, plain JavaScript, existing local file stores and remote isolated staging; no new service.

## Global Constraints

- Exactly one active backtest event loop and one accounting/execution implementation; strategies only make decisions and may optionally screen stocks.
- Active migrated strategies are amv_v5_portfolio_a27767 (AMV v5 多指数组合 副本) and b1-gate-v5 (B1闸门v5); all other existing strategies are archived.
- Every active strategy's actual editable decision source lives under root strategies/; app/strategy is removed after integration, not replaced by wrappers calling archived engines.
- Default decisions use completed close data and execute at the next eligible open; terminal positions are marked to market without forced liquidation.
- Factor screening UI, execution APIs and dead implementations are removed; expression screening and required B1 candidate/feature preparation remain.
- Daily signal computation is disabled and its UI hidden; signal code/history/ledger are preserved; weekday 18:30 data maintenance remains.
- No independent saved-configuration or task UI; each execution automatically captures a source/parameter/input/policy snapshot and appears in unified history.
- Python 3.12, current FastAPI/pandas/numpy/plain-JavaScript stack; no new external service or infrastructure dependency.
- Preserve existing history bytes and readable result envelopes; retired execution APIs may return HTTP 410 with a clear reason, but may never reactivate an archived engine.
- Tests and browser verification use isolated staging; no production downloads, research runs, edits or deployment by component workers.

---

## Execution order and ownership

Root coordinates the already-created feature/single-engine-20261208 worktree and the isolated remote environment. A, B and C use the same worktree but exclusive files; no one reverts another lane. Astra writes the two design/plan files and reviews task outputs only. Root scopes staging/commits; workers do not stage the whole tree. The design ownership list is authoritative, including exact A/B modules. A test_single_engine*.py ownership explicitly excludes tests/test_single_engine_integration.py, owned by C. C owns all necessary integration edits outside that list. New ownership conflicts are resolved in chat before editing; this is coordination, not another user approval.

Parallel wave 1: root freezes source/runtime/old-output evidence; A writes shared DTO/SDK and core tests; B inventories and archives original sources and writes strategy-intent fixtures; C captures HTTP/UI contracts and starts the minimum loader/catalog/history UI. A publishes the DTO files first without waiting for its whole engine, allowing B/C tests to import the frozen surface.

Parallel wave 2: A completes engine behavior, B migrates both decisions and input preparation, C connects runtime/API/UI and removes retired feature paths. B never deletes old app/strategy or rewrites other lanes' imports. C performs that removal only after A result DTOs and B pure input helpers exist and original files have been archived.

Joint gate: A engine + B two strategies + C real HTTP execution run together. Only after this gate may C retire old calculation paths and root freeze the full candidate for browser and deployment testing. No unfinished migrated strategy may silently fall back to old code.

## Task 0 — baseline, source inventory and publication boundary (root)

**Files:** .work/baseline-user-strategies/** (existing production copies); .work/single-engine-baseline.json; .work/stage-environment.json; .gitignore; existing release tooling and scoped manifests. B reads these inputs but does not edit them.

**Known baseline:** main 4f173b46c24abf233afa9d4473892e526b9991cf; server snapshot under /home/qbw-user/private/backups/qbw/single-engine-20261208/before; root has verified 421 source files. AMV active user key amv_v5_portfolio_a27767 has cost_bps=.8. Other production user files b1_hold and my_strategy are archive inputs. Retained B1 is builtin b1-gate-v5; frontend label is B1 闸门 v5.

- [ ] Record exact source hashes, production strategy sources/expanded parameters, environment/fixture identities, startup arguments and runtime protections. Never include secrets in Git or public reports.
- [ ] Capture original per-strategy decisions/trades/NAV on fixed local fixtures before replacing the original modules; root supplies execution in isolated baseline. Keep old output/source hashes so a later code migration cannot rewrite its own reference.
- [ ] Inventory old HTTP and UI contracts; identify intentional 410 cases separately from unchanged reads and core pages. Existing golden tests prove baseline behavior, not the new single-engine property.
- [ ] Establish source publication rules for exactly strategies/amv_v5_portfolio_a27767.py and strategies/b1-gate-v5.py. Unknown user files and .qbw runtime snapshots remain protected. Release must detect post-baseline edits and preserve them; do not overwrite or recreate templates.
- [ ] Root exposes QBW_PYTHON for the actual Python 3.12 environment in each isolated stage and records it in .work/stage-environment.json. All pytest commands below run from that stage's project root with scheduler disabled and provider requests blocked/mocked.

**Gate:** baseline bytes and references exist; two retained identities/params are unambiguous; stage cannot write production data/results/strategies. No business worker needs SSH production access.

## Task A1 — the only engine, bounded data and SDK

**Files:** A creates app/backtest/{strategy,data,context,results_models,orders,account}.py; replaces engine.py; reduces unified.py to an optional name-only re-export; modifies costs.py/metrics.py only as necessary. Tests: tests/test_single_engine_time.py, tests/test_single_engine_contract.py. No app/strategy deletion in this task.

**Consumes/produces:** exactly the dataclasses, callbacks and run signature in the design. A copies StrategyResult, EquityPoint, TradeRecord and PerformanceMetrics output shapes into results_models.py without carrying BaseStrategy/SignalStrategy. B/C use these new imports. Optional book attribution and policy details are additive result payload fields, not renamed legacy keys.

- [ ] Write RED tests: one run creates one event sequence; on_start sees only warmup before first open; on_bar sees the completed current bar; on_fill cannot inspect that day's still-unknown high/low/close; on_finish cannot submit trades.
- [ ] Write RED tests: future screen/selection as_of is rejected; series/features/history/equity never expose dates after cutoff; mutating returned data/views cannot change engine state.
- [ ] Run `"$QBW_PYTHON" -m pytest tests/test_single_engine_time.py tests/test_single_engine_contract.py -q`; record actual failures.
- [ ] Publish DTO/SDK modules with the frozen signatures; implement the deterministic date loop and scoped context, then automatic engine result construction. Never call a strategy run/run_backtest or accept its completed result.
- [ ] Run the focused tests green. Check prefix invariance by appending future data while holding requested end date fixed, and by comparing pre-finalization prefixes across different end dates.
- [ ] Report code hashes, exact logs and behavior; Astra reviews scoped diff, root makes a scoped commit. Do not claim HTTP integration complete yet.

## Task A2 — account, order, fee and multi-book execution

**Files:** same A ownership; tests/test_single_engine_orders.py, tests/test_single_engine_books.py, tests/test_single_engine_costs.py.

**Interfaces:** Context order methods/PositionView/FillView/ExecutionPolicy are as frozen. The implementation can share one accounting class across books; never run another engine for a book. Market-order scheduling is next eligible open; stop rules armed from a close apply later. Engine owns completed-trade and unrealized-PnL reporting.

- [ ] Write failing examples for target reduction to a positive lower weight, whole-book rebalance with sells funding buys, insufficient cash, partial sale, full close, zero/missing prices and missing-bar pending retention.
- [ ] Write failing examples for sell-stop gaps below trigger, ordinary trigger crossing, stop activation timing, daily-bar ambiguity, current-only marking and end-of-window open positions without synthetic EOD sale.
- [ ] Write failing examples for two books holding the same asset independently, sum of book cash/positions equaling total equity, no borrowing between fixed sleeves, integer/fractional quantities, static .8 bps costs and dated buy/sell-rate policy.
- [ ] Run those three test modules red, implement the minimum common behavior, then run A's five named engine test modules green (time, contract, orders, books, costs), explicitly excluding C's test_single_engine_integration.py until the joint gate.
- [ ] Explain monetary rounding, event ordering and position availability in assertions. Do not copy legacy accidental max(stop,open), future-equity lookup or end liquidation to satisfy an old number.
- [ ] Astra reviews; root commits A files only. Deliver the same result type and complete event/fill/book diagnostics for B's integration comparisons.

## Task B1 — truthful strategy archives and pure data preparation

**Files:** archive/strategies/2026-12-08/**; app/market/strategy_inputs.py; app/screener/b1_panel.py if needed; tests/test_strategy_inputs.py. Archive manifest describes original paths, SHA256, retained/retired state and runtime discovery exclusion. No automatic file creation in strategies/ by list/read calls.

**Consumes:** A.DataRequirements/EngineData, settings, MarketScope, root baseline copies. **Produces:** `prepare_engine_data(requirements,scope,settings)->EngineData`, a local read/normalization/preparation adapter without simulation, provider downloads or result writes.

- [ ] Copy original app/strategy and portfolio strategy sources plus the three original user files into the archive, including the retained strategy originals for differential comparison. Verify bytes against baseline; do not import this archive in active code.
- [ ] Write RED local-fixture tests for explicit reference sleeves, portable AMV/calendar declarations, warehouse stock universe, pre-start warmup, missing required data, B1 selection dates and current-only auxiliary feature rows.
- [ ] Prepare OHLCV, AMV Series, daily_basic/ST features and B1 candidates as declared. Reuse B1 panel math where required, but do not retain the generic factor-screen framework as a hidden dependency. Preserve raw/input units and record input identities; no production data conversion.
- [ ] Keep large all_a preparation bounded to the actual local/declaration universe and interval plus warmup; prepare once and reuse. Return a screener restricted to these inputs, not an unrelated reread of future/alternate files.
- [ ] Run `"$QBW_PYTHON" -m pytest tests/test_strategy_inputs.py -q` red then green; report hashes/logs and any dataset limitations honestly.

## Task B2 — two genuine editable decision strategies

**Files:** strategies/amv_v5_portfolio_a27767.py; strategies/b1-gate-v5.py; tests/test_migrated_amv_portfolio.py; tests/test_migrated_b1_gate.py. Only these root files are active initially. They contain actual decision rules, not imports of old strategy loops. Small shared numeric helpers belong to the pure preparation module only when they genuinely prepare inputs, not hide decisions or accounting.

**Consumes:** A SDK/engine and B preparation. **Produces:** one DecisionStrategy class in each source, production keys/labels/default parameters, policy declaration and deterministic callbacks. The complete original B1 v5 parameter expansion is the comparison baseline, including candle-shadow, weekly/mv/seed options that are actually enabled in v5; only parameters with a supported effect survive in the new editable defaults.

- [ ] Write intent-level RED fixtures for AMV thresholds/two-day exits/stops and per-sleeve allocation; assert .8 cost and 70/20/10 weights. Write B1 gate/candidate/ranking/exit-state fixtures against captured inputs, including deterministic seed and partial exits.
- [ ] Implement decision callbacks and immutable declarations. Replace every legacy cash/position/PnL write with an engine command or context view. Never build an equity curve, manufacture TradeRecords, call run_amv_backtest/run_b1_gate_backtest, instantiate another engine, or blend finished sleeve NAVs.
- [ ] Remove dead execution controls from new defaults and UI: amv_exit_timing=close cannot remain a pretend option; map close-derived decisions to next_open and retire any same-day switch with no remaining meaning. Record old value -> fixed policy, including absolute AMV/calendar paths -> data declarations. Retired arguments are explicitly rejected or translated with a clear policy warning, never silently ignored.
- [ ] Use fixed books for production AMV rebalance=none. If editable daily rebalance is supported, submit shared-book target weights at the next open; make its changed timing and actual transaction fees explicit. Reject unsupported parameter values rather than silently ignoring them.
- [ ] Move B1 candle-shadow flags, reentry counters and gate state into strategy-local decision state; position quantity/cost/peak/holding dates remain engine facts. Daily close-derived exits execute next open. Active stops use A's timing and fill rules.
- [ ] Run `"$QBW_PYTHON" -m pytest tests/test_strategy_inputs.py tests/test_migrated_amv_portfolio.py tests/test_migrated_b1_gate.py -q` red/green; actual engine integration is mandatory, not only mocked callbacks.
- [ ] Produce a migration matrix: preserved intent; changed timing; cost/quantity treatment; account/book funding; terminal marking; old defects. Every material NAV/trade difference has an attributed example, not a blanket tolerance.
- [ ] Astra reviews B scope; root commits. Do not declare completion while any selected strategy uses a legacy engine or omitted enabled rule.

## Task C1 — minimum strategy runtime and one execution path

**Files:** app/strategy_runtime/{__init__,loader,catalog,snapshots}.py; app/backtest/{execution,adapters,commands,replay,provenance,results,runs,analysis}.py; app/api/routes/{backtest_execution,legacy_strategy_api,strategy_library,strategy_configurations,run_history,portfolio_execution_api,portfolio_rule_api}.py; app/cli.py; tests/test_strategy_runtime.py, tests/test_single_engine_integration.py; necessary existing tests in these areas.

**Interfaces:** public POST /backtest/run retains strategy name/source/params/universe/date/cash/adjust and persist behavior; selected old name aliases resolve to the two canonical keys. A persisted reply retains backtest_id plus existing result fields, optionally task_id. Source CRUD reads/writes the actual root source. Catalog may keep a compatibility projection for existing callers but has no builtin/read-only versus user/editable distinction for active sources. Save/validate must not run a complete backtest. Public snapshots contain code hash/reference and input/policy hashes, not secrets; full frozen source is a separate local artifact.

- [ ] Write RED tests that both real selected sources traverse loader -> prepare_engine_data -> exactly one BacktestEngine.run -> existing result persistence. Force old engines/complete-result strategy methods to fail if called.
- [ ] Implement the minimal loader/catalog/snapshot store rather than copying the old configuration/version product. Preserve hyphenated b1-gate-v5 key via file loading. Archived/unknown strategies cannot be silently substituted.
- [ ] Retain public result envelopes, failure status, persist=False no persistent-result behavior and linked history references. Automatic run snapshots capture source and its required input/helper/engine identities, params, scope, capital, policy and data provenance. Historical config records may be read but no longer gate ordinary execution.
- [ ] Update replay/compare to read old results and honestly distinguish old-engine history from rerunnable current snapshots. A historical old-engine replay must not activate archived code or be mislabeled exact; default to clear 410 retired semantics, with an explicit current-engine derived rerun only when safely mappable.
- [ ] Keep old /strategy/run as a thin selected-strategy compatibility adapter if needed; retired factor/portfolio/generic-old strategy execution is 410. A same-shaped route never chooses a second engine. CLI also delegates the same service and remains local-data only.
- [ ] Run `"$QBW_PYTHON" -m pytest tests/test_strategy_runtime.py tests/test_single_engine_integration.py -q`; validate actual old result fixture reads and an end-to-end editable source change -> run -> history -> restore/rerun.
- [ ] Once B archive and A/B code exist, C alone rewrites remaining imports and removes app/strategy and legacy portfolio execution modules. Move genuinely used pure helpers to their owned destinations; do not leave active aliases exporting old engines.

## Task C2 — expression-only screening, data-only schedule and simple UI

**Files:** app/web/{index.html,static/app.js,static/consolidation.js,static/styles.css} as present; app/api/routes/{factor_screening,expression_screening,screen_plans,signals,settings,tasks,amv}.py; app/screener/{workflow,requests,plans,jobs,engine,models,rules}.py as required; app/factors/** retirement; app/signals/**; archive/signals/2026-12-08/**; app/main.py; integration tests and Node UI behavior tests. C leaves B's b1_panel.py alone. Existing chart indicator calculation stays even if generic factor wrappers retire.

- [ ] Write RED tests for factor execute/preview/plan mutation rejection with 410, expression plans/screen jobs still working, and old screen result reads. Saved factor histories remain records, not active fallback executors.
- [ ] Remove factor UI/API/dead imports; retain expression screener, B1 panel and shared chart indicator math. Mark old factor plans retired, preserving historical bytes rather than deleting user records.
- [ ] Write RED tests proving scheduler creates only the weekday 18:30 data-update job, settings toggle still works, and neither startup, scheduled job, maintenance nor CLI computes a daily signal. Retain signal history/ledger read tests and byte-preservation assertions.
- [ ] Archive inactive signal computation source, retain minimal read/history code and return 410 for signal computation/binding writes. Keep AMV data refresh as data maintenance. Preserve child-process receipt/task association and default CLI stdout/exit semantics.
- [ ] Remove standalone fixed-configuration/version/task/signal UI controls; show active source editor and run form plus one history panel with progress/errors/results/reuse. Do not add a new version-management product under another name.
- [ ] Add Node behavior tests for real two-strategy selection, canonical parameter reset, actual-source edits, expression selection handoff, unified history reopen, URL/hash navigation and late async result suppression. Keep single/multiple selection correctness from the accepted baseline.
- [ ] Run existing relevant Node behavior scripts and `node --check app/web/static/app.js`, `node --check app/web/static/consolidation.js`; run focused Python feature-retirement/scheduler/history tests. Report intentional old test retirements with replacement assertions, never delete a failing test simply to make the suite green.
- [ ] Astra reviews C scope; root commits only C paths. Browser acceptance is still a separate real-page gate.

## Task 4 — joint architecture and behavior gate (root + Astra review)

- [ ] Freeze one candidate commit after A/B/C scoped reviews; upload exact bytes to a new isolated stage using the recorded environment and fixtures. Verify local/remote source hashes and actual stdout before accepting previous workers' reports.
- [ ] Run `"$QBW_PYTHON" -m pytest -q` on the candidate's active test set. Archive intentionally retired engine/factor/signal-computation tests as inert .py.txt files (original paths and hashes in the archive manifest), outside pytest discovery, with a mapping explaining the new execution/410/read-history coverage. No old test count is a completion criterion.
- [ ] Run full relevant Node scripts and syntax checks against that same source commit; execute HTTP contracts for old-readable history and new two-strategy execution, expression screening, data maintenance and scheduler settings.
- [ ] Assert active application discovery/imports cannot execute archive modules, old run_backtest/BaseStrategy.run, other active engines or nested sleeve backtests. Use real engine traces and ordinary request paths; grep alone is insufficient.
- [ ] Compare captured strategy intents and new engine financial traces; approve documented semantic changes explicitly in the final report. Verify future-prefix independence and terminal mark behavior on representative AMV/B1 fixtures.
- [ ] Perform browser checks on isolated stage: market/chart rendering; both actual source editors; AMV .8 and B1 full v5 parameters; save -> real run -> history -> reopen/reuse/compare; expression screen handoff; old historical result reads; data/settings/scheduler; retired controls absent; navigation/reload stable; console clean. No production data sync for browser tests.
- [ ] Clear all Critical/Important findings; do not compensate for a failed unique-engine requirement with an adapter or an old baseline engine.

## Task 5 — release, rollback and final evidence (root)

- [ ] Build a source-only after archive/manifest from the final reviewed commit, including the exact two active strategy sources and reviewed inert archive. Runtime histories, .qbw, data, secrets and unknown user files remain outside that replacement set.
- [ ] Update the existing release helper's allowlist narrowly for those two source paths; reject unknown strategy paths and modified current source hashes. Test this boundary and preserve existing protected files/modes. No new deployment framework.
- [ ] Rehearse forward, reverse and interruption recovery on the same final package; verify old history readers, runtime bytes/modes and user-edit refusal. Record before/after hashes and how the original three user strategy files restore during rollback.
- [ ] Root performs the approved production source switch only after same-commit gates, graceful stop, no running writer and current-source verification. Restart with existing environment/arguments, confirm healthy data-only scheduler and selected strategies, and run non-mutating smoke/read checks.
- [ ] If health/source/old-reader verification fails, restore original source and strategy bytes via the verified rollback while retaining runtime history. Do not erase new run records to simulate rollback success; old readers must remain safe.
- [ ] Write final changed-behavior and deployment evidence: source commit/tag, tested manifests/environment, engine unification proof, two strategy identities, attributed result changes, intentional retirements, browser evidence and rollback path. User approval already covers implementation/deployment; no additional partial approval stops.

## Plan self-review / requirement coverage

1 -> A1/A2/C1 plus joint single-engine trace; 2 -> root baseline/B archives/B2/C discovery; 3 -> A SDK/B real sources/C runtime/root publication; 4 -> C2 with B auxiliary inputs preserved; 5 -> C2 data-only scheduler and signal history; 6 -> C1 automatic snapshots/C2 one history UI; 7 -> root baseline, joint same-commit tests/browser and release/rollback rehearsal.

The only shared seam is the frozen design API. A owns result DTO relocation; B owns pure input/strategy rules; C owns all global import changes and old-module retirement; root owns Git publication boundary and release. No lane may quietly implement a missing behavior in another engine. Routine private helper naming and test-fixture layout are left to the implementation owners.
