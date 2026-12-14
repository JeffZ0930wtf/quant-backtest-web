# Execution Policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking. The coordinator has already selected A/B/C parallel implementation; do not restart routing or request the same approval.

**Goal:** Implement explicit strategy timing, configurable simulated execution and one event/ledger engine, restoring demonstrated AMV/B1 timing while preserving historical records.

**Architecture:** Strategies submit intent through a phase-aware SDK. A pure execution model proposes fills and the sole engine owns lifecycle, account mutations and final daily snapshots. Providers prepare declared inputs; existing history captures the full simulation contract.

**Tech Stack:** Existing Python/FastAPI/pandas/numpy/pytest and plain JavaScript/Node tests. No new external service or dependency.

## Recorded implementation status (2026-12-09)

A final core suite: 99 passed plus compile; engine/runtime/logs/pytest-a-core-regression-20261208T163133.279963Z.log. B1 final strategy suite: 41 passed. Provider completion by C: 47 passed after 17 effective RED cases; C integration regression: 66 passed, with real-engine two-hop replay evidence also retained. Root-read B logs: AMV full suite 15 passed (163022.884841Z), B1 full suite 41 passed (163037.504913Z), followed by 2 focused daily-ledger/held-only volume-block passes (163259.937746Z). C final smoke: 46/46 and related Python regression: 114 passed. Final combined-tree counts are recorded by root; do not add overlapping lane counts.

Checked steps below have source-review or focused-suite evidence. A checked step is not a claim that every combination has a separate test. Unchecked original procedural/coverage steps need evidence reconciliation at the final combined gate, not automatic duplicate implementation. Root's same-candidate full regression, browser acceptance and release gates remain separate. Actual release status is read from the corresponding release.json and verification.json.

## Global Constraints

- Work only in C:/Users/developer/.codex/worktrees/qbw-execution-policy-20261208/qbw.
- Baseline 9a3376a; root owns tag baseline/pre-execution-policy-2026-12-08, commits and release.
- Follow docs/architecture/execution-policy.md as the shared public interface contract; it supersedes conflicting fixed-next-open decisions in the previous architecture.
- One engine loop and Account ledger. No strategy-key dispatch in engine/model; no strategy file I/O, historical loop, account mutation or synthetic fill/NAV.
- No changes to production files/history/data; tests use root-approved isolated data and QBW_TEST_TMP. Workers do not start production services or deploy.
- No unowned edits. A alone owns shared DTO/SDK files, including data.py/results_models.py; B/C request shared changes through A/coordinator.
- Preserve existing ordinary history and unrelated frontend functions. No independent configuration/version product.
- Preserve legacy on_bar -> close, omitted timing -> next_open and omitted TIF -> GTC. Current two strategies explicitly declare timing and DAY per intent; document any source-verified persistent-exit GTC exception in the strategy, never in engine reason handling.
- User confirmed AMV uses highest actually observed held close, current-close triggering and same-close sales. No peak-basis question or high-reference branch remains. Do not seed the peak with a next-open fill price.
- Current execution is a labeled daily approximation; no tick/orderbook/queue simulator.

## Ownership and dependencies

| Owner | Exclusive files | Depends on |
| --- | --- | --- |
| A | app/backtest/{engine,orders,context,strategy,account,costs,data,results_models}.py; new app/backtest/execution_model.py; tests/test_single_engine_{contract,time,orders,books,costs}.py and new tests/test_execution_policy.py | Contract; root-isolated test environment |
| B | strategies/amv_v5_portfolio_a27767.py; strategies/b1-gate-v5.py; tests/test_migrated_{amv_portfolio,b1_gate}.py. Initially built the provider subset later transferred to C | A public types/signatures; confirmed close-only peak semantics |
| C | Provider completion ownership: app/market/strategy_inputs.py; app/market/input_providers/{__init__,registry,builtin}.py; tests/test_strategy_inputs.py; tests/test_input_provider_registry.py. Integration ownership: app/backtest/{adapters,execution,replay,commands,results,runs}.py as needed; app/strategy_runtime/{loader,snapshots}.py; app/api/routes integration; app/web/static/app.js and relevant existing UI files; tests/test_single_engine_integration.py, tests/test_strategy_runtime.py and relevant existing API/replay/Node tests | A policy serializer/view schema and B requirements/provider provenance |
| Root | Test isolation, baseline/release artifacts, final acceptance/commit/deploy | All gates |
| Planner | docs/architecture/execution-policy.md; this plan; supersession cleanup in docs/architecture/single-backtest-engine.md and README architecture links; .work/astra-final-review.md | Architecture questions/review only |

A first publishes importable contract types/method signatures and the serializer shape, then notifies B/C. B may work on provider registry and failing strategy fixtures immediately; C may work on loader/template and history compatibility fixtures immediately. Do not duplicate shared types to unblock imports. Each owner reports changed files, tests, failures and semantic differences; root controls commits.

## Task A1: SDK, policy and lifecycle contracts

**Files:** A shared files above; tests/test_execution_policy.py; tests/test_single_engine_contract.py.
**Consumes:** Architecture sections Public SDK contract and Public policy.
**Produces:** ExecutionTiming/TimeInForce/OrderStatus, EventTime, OrderView/FillView, new callbacks, command return IDs, policy serialization/deserialization.

- [x] Add failing tests for an old on_bar-only strategy, a new on_open-only strategy, one on_close callback (no duplicate on_bar), deterministic IDs and detached order views.
- [x] Add policy roundtrip tests covering every field; unknown model/version, nonzero exact-model slippage and invalid timing fail explicitly. Check default cost price slippage is zero.
- [x] Run python -m pytest tests/test_execution_policy.py tests/test_single_engine_contract.py -q; confirm intended failures.
- [x] Implement the shared contracts; preserve BacktestEngine.run and existing constructor compatibility. Announce exact imports/signatures to B/C before deeper work.
- [x] Re-run focused tests. Expected: SDK/type/serialization tests pass; behavior tests may remain explicitly red until A2/A3.

## Task A2: One phase-aware loop and pure fill evaluation

**Files:** app/backtest/engine.py, execution_model.py, context.py, strategy.py, account.py; tests/test_single_engine_time.py, tests/test_single_engine_orders.py.
**Consumes:** A1 public contracts.
**Produces:** Four timing modes, visibility, iterative callback queue, raw marking separate from final daily snapshots.

- [x] Write synthetic bars with open=10, high=99, low=1, close=20 and following open=30/close=40. Assert same_open=10, same_close=20, next_open=30, next_close=40; ordinary open callbacks must not read 99/1/20.
- [x] Assert open fill sees prior completed data; close fill sees current completed data; context equity/price follow the published raw mark, not slipped price or final-date price.
- [x] Assert fees from closing fills affect that day's sole snapshot/NAV. Appending a future bar does not change earlier observations with fixed scope end and terminal policy.
- [x] Assert buy/sell return an ID before any submitted/accepted/on_order notification; notifications drain after the submitting strategy callback returns. on_fill/on_order may enqueue orders without recursive account mutation; a fill's on_order/on_fill pair completes before the next batch. A callback cycle fails explicitly.
- [ ] Run python -m pytest tests/test_single_engine_time.py tests/test_single_engine_orders.py -q and verify meaningful red cases.
- [x] Implement ordered phase drains, pure model call, common ledger application, raw market visibility and end-of-close snapshot. Keep common stop logic independent of AMV.
- [x] Re-run the same tests. Expected: timing, visibility and event ordering pass.

## Task A3: Environment, order outcomes, books and terminal

**Files:** A engine/model/account/policy/cost files; tests/test_execution_policy.py, tests/test_single_engine_{orders,books,costs}.py.
**Consumes:** A2 event processing.
**Produces:** Runtime status transitions, DAY/GTC, cash resize/reject, T0/T1, missing-data policies, mark/liquidate and target execution.

- [x] Test DAY next-open order submitted at D close survives until D+1 close but expires there if its asset is missing; GTC retries only at its declared phase.
- [x] Test cash rejection versus positive resize and terminal remainder cancellation, zero-lot rejection, explicit cancellation, target-parent/child states, invalid weight sum and explicit replaced events for same-callback/asset/book/side/effective-timing/TIF deduplication. Prove different timing/TIF preserves independent orders for the same asset and same timing/TIF retains legacy last-intent-wins.
- [x] Test newly bought T1 shares cannot sell same session while old shares can; next session release works; fractional/T0 AMV policy remains valid.
- [ ] Test missing bar/invalid selected price, zero volume and missing volume policies independently, without exposing whole-day volume to open strategy reads.
- [ ] Test shared-book rebalance: pre-close values 70/30, target 50/50, unchanged raw prices. Verify actual sells/buys, cash conservation and fees; no forged transfers or NAV blending. A standing stop survives an ordinary target reduction/replacement until flat or explicitly canceled.
- [x] Test mark emits no terminal trade; liquidate charges common fees and changes final NAV; missing current close, blocked volume and T1 leave residual positions and explicit unfilled outcome.
- [x] Run python -m pytest tests/test_execution_policy.py tests/test_single_engine_orders.py tests/test_single_engine_books.py tests/test_single_engine_costs.py -q; verify intended failures then implement.
- [x] Re-run focused checks. Expected: all A tests pass. Request architecture review before changing any frozen cross-worker interface.

## Task B1: Registered inputs and non-destructive time validation (B built; C completed)

**Files (transferred to C for completion):** app/market/strategy_inputs.py; new app/market/input_providers/{__init__,registry,builtin}.py; tests/test_strategy_inputs.py; tests/test_input_provider_registry.py.
**Consumes:** A DataRequirements/EngineData; existing warehouse/reference helpers.
**Produces:** InputProviderRegistry, ProviderContext/Result and prepare_engine_data(..., registry=None). ProviderContext fixes name/requirements/scope/settings/bars/features/read_context; the preparer injects the shared connection. ProviderResult explicitly returns provider_id and provider_version (str). register(kind, name, provider) is unchanged; resolve(kind, name) may remain an internal preparer helper.

- [x] Write a toy series/selection provider test registered under a new name; run a generic custom strategy through prepared data without editing engine/preparation dispatch branches.
- [x] Test unknown/duplicate providers and wrong provider result shapes fail explicitly; providers return their explicit id and string version without function-name inference. Verify detailed provider_runs preserve per-invocation identities/exclusions and existing top-level input_identities/excluded_assets aggregates remain available.
- [x] Retain tests for scope/warmup, reference asset files, QFQ once, B1 fallback, auxiliary features and one connection reused. Add a custom ETF selection that survives generic preparation; ambiguous codes across asset types must require explicit asset identity.
- [x] Test compact intraday strings/integers such as 20240102153000 and timestamp suffixes reject rather than truncating to 20240102, across every provider kind. Test minute scope and intraday timestamp inputs reject clearly; mixed supported daily date forms stay valid; duplicate daily bars reject instead of last-row wins. A owns the single normalize_daily_date helper in data.py; the preparer must call it rather than maintain a second parser. Include pandas nanoseconds, fractional-second strings and supported YYYY/MM/DD daily forms; B/C do not edit data.py/engine.py.
- [x] Run python -m pytest tests/test_strategy_inputs.py tests/test_input_provider_registry.py -q; implement registry routing around existing preparation helpers; re-run to pass.

## Task B2: Restore strategy timing and lifecycle state

**Files:** strategies/amv_v5_portfolio_a27767.py; strategies/b1-gate-v5.py; tests/test_migrated_amv_portfolio.py; tests/test_migrated_b1_gate.py.
**Consumes:** A command IDs, four timing modes, target/status callbacks; B1 prepared inputs.
**Produces:** Two source-level decision strategies, both using the sole engine and explicit public timing.

- [x] Translate each active reason into a test assertion of decision day / execution day / phase using the architecture's reference mapping. Check archived B1 i/j indices, especially normal AMV liquidation next_close versus the optional same-close override. Preserve amv_crash_same_day's actual predicate if flag and exits[i]: default false; enabling covers every AMV exit reason. Add MA-break and sharp-drop fixtures with the flag enabled/disabled, and state the broad legacy meaning in source/parameter descriptions.
- [x] Replace tests asserting the superseded blanket-next-open migration with per-rule expectations; retain unchanged thresholds, rankings, seed, indicator/stage behavior and fee fixtures.
- [x] Add a blocked DAY intent fixture whose condition recovers on a later session: no stale B1/AMV entry, reduction or rebalance may fill from the earlier signal. For next_open/next_close, DAY remains valid through the first eligible session, then expires.
- [x] Add a B1 rejection/zero-lot fixture while the gate stays open: terminal failure releases pending-entry slot and later eligible candidates can enter. Verify cancellation, expiry and partial-fill events keep state consistent; exits occupy slots until filled.
- [x] Add AMV low-breach/close-recovery fixture that does not stop. Add a close breach fixture that sells at actual close with fee separate.
- [x] Add a high=120, close=110 fixture whose highest held close is 110: 4% peak stop must not trigger from the high. Verify a later close below 105.6 triggers at that close. For next_open entry at 120 followed by first held close 110, initialize peak at 110 rather than an open-price floor; same_close entry cannot inherit earlier unheld highs/closes.
- [x] Restore none/daily. none preserves independent sleeve books; daily uses shared main-book target intents and actual fills/fees. Verify stopped sleeves remain inactive without a new entry condition, missing bars do not invent rebalance fills, and scheduled next-open MA exits are not advanced by a close rebalance.
- [x] Restore effective B1 timing parameters and validate their values; preserve other retired/unsupported parameters' clear errors. AMV cost_bps remains .8.
- [x] Run python -m pytest tests/test_migrated_amv_portfolio.py tests/test_migrated_b1_gate.py -q; implement through SDK only and re-run to pass.
- [ ] Report the old-to-new behavior table, confirmed close-only peak observations and intentional differences (daily rebalance costs, real terminal attempts, fixed account/state bugs). Do not claim old NAV equality.

## Task C1: Shared policy snapshots, replay and public integration

**Files:** C adapters/execution/replay/commands/results/runs; app/strategy_runtime/loader.py and snapshots.py; API integration; tests/test_single_engine_integration.py and relevant existing API/replay/runtime tests.
**Consumes:** A serialize_execution_policy/deserialize_execution_policy and event views; B provider provenance.
**Produces:** Consistent policy snapshots/results and validated current-engine runs while old history remains readable.

- [x] Add an integration fixture asserting request_snapshot.policy.value is deeply equal to result.to_dict()['payload']['execution_policy'], using the unique schema 2 serializer with model version, assumptions, environment and order timing metadata. Preserve that sole result policy key: no top-level StrategyResult.execution_policy and no dual-write.
- [x] Verify API/CLI/source/replay each invokes the same BacktestEngine exactly once; use a new custom strategy in addition to AMV/B1.
- [x] Test legacy source on_bar and omitted timing still mean close decision/next_open fill. Validate new callback-only strategies.
- [x] Test old history read without rewrite, unsupported old policy replay produces explicit drift/nonexact reason, and new policy roundtrip replay does not drop fields.
- [x] Run python -m pytest tests/test_single_engine_integration.py tests/test_strategy_runtime.py -q plus the touched existing replay/API tests. Confirm intended failures, implement, and re-run to pass.
- [x] Coordinate any needed result DTO field additions with A. Do not duplicate policy dictionaries or add an old-engine fallback.

## Task C2: Explicit template and unchanged product flows

**Files:** app/web/static/app.js and only required existing UI files; relevant existing Node/API tests.
**Consumes:** A/B validated timing/policy contracts and C1 history metadata.
**Produces:** A clear new strategy template, readable execution assumptions and preserved existing product workflows.

- [x] Update the currently empty on_bar template to demonstrate explicit decision phase and order timing, with the daily approximation stated in ordinary strategy/run information.
- [x] Show effective model/policy/phase data in existing history/detail views, tolerating old missing fields. Do not introduce configuration/version panels.
- [x] Add focused UI contract tests for template timing and backward-compatible history display.
- [x] Run node --check app/web/static/app.js and touched tests including node --test tests/test_single_engine_results.cjs. Expected: syntax and relevant UI assertions pass.
- [x] Report any full-browser checks deferred to root; do not start a production app.

## Root integration and release gates

- [ ] Verify B implements the confirmed highest-held-close basis, close-only trigger and same-close execution, including no implicit next-open entry-price floor.
- [ ] Establish isolated test settings/data/temp paths before launching workers' tests; use QBW_TEST_TMP under the worktree and no live history/data directory.
- [ ] Merge interface requests through A, then run the combined focused suite:
  python -m pytest tests/test_execution_policy.py tests/test_single_engine_contract.py tests/test_single_engine_time.py tests/test_single_engine_orders.py tests/test_single_engine_books.py tests/test_single_engine_costs.py tests/test_migrated_amv_portfolio.py tests/test_migrated_b1_gate.py tests/test_strategy_inputs.py tests/test_input_provider_registry.py tests/test_single_engine_integration.py tests/test_strategy_runtime.py -q
- [ ] Run the repository's remaining appropriate regression checks once integration is stable. Investigate failures; do not weaken expected financial outcomes to preserve superseded semantics.
- [ ] Prove no active engine/model branch references AMV/B1 strategy identity and neither strategy imports archived calculators/engine/account internals. Execute a third custom strategy using both open and close events.
- [ ] Check current-source/policy/provider hashes and ordinary snapshots are consistent; existing historical files remain byte-identical.
- [ ] Browser acceptance in isolated staging: edit/run both strategies; explicit timing/model assumptions; normal history reopen/reuse; old record display; unrelated chart/data/settings/expression-screen workflows; no console/runtime failures.
- [ ] Architecture review covers phase information leakage, model purity, common ledger, target/cash conservation, lifecycle state and strategy rule mapping. Review meaningful synthetic fixtures, not only passing counts.
- [ ] Root alone commits/reviews/releases the same tested tree and deploys under existing user authorization. This plan does not itself assert implementation completion.

## Review checklist for this plan

- [x] Every approved group maps to A/B/C work and an explicit test gate.
- [x] A owns all shared types; cross-worker interfaces are specified once in the architecture contract.
- [x] Four timing modes preserve demonstrated B1 next-close behavior and legacy defaults.
- [x] Daily targets use a real shared ledger; no generic cross-book transfer subsystem is required.
- [x] The user-confirmed highest-held-close rule replaces the prior pending choice and any high-basis implementation requirement.
- [x] No production run, historical rewrite or complete exchange simulator is included.

## Final boundary review follow-ups (2026-12-09)

These gates supplement the planned tests. Checked items have reviewed source fixes and lane evidence; the final same-candidate root gate remains open.

- [x] A: GTC explicit quantities retry only the unfilled executable remainder; a 150-share request at 100-share lots cannot fill 100 twice. Partial T1 sales cannot exceed the original intent.
- [x] A: target expansion with one priced and one missing asset cannot mark the parent complete after only the priced child fills. Retry/expiry must account for the whole target.
- [x] A: a protective stop that sells a position flat has one terminal outcome, never canceled followed by filled for that same order.
- [x] A/B: preserve simultaneous B1 same-close fast trim and next-close AMV trim as separate intents; verify same timing/TIF replacement separately.
- [x] B: none-mode AMV can re-enter on a fresh signal after a peak stop; simultaneous MA break cannot delay a close-triggered peak sale; same-session exit/re-entry follows the archived timing rule.
- [x] Provider owner: shared strict daily normalization and declared-asset selection must reject compact/nanosecond intraday inputs without dropping a custom ETF selection.
- [ ] Root: rerun the completed engine/strategy/provider gates and real snapshot/result policy equality plus two-hop replay against the final candidate. Earlier lane passes do not validate later edits.