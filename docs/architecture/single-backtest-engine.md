# Single backtest engine

Status: consolidation and product boundaries from the initial single-engine migration (baseline 4f173b46c24abf233afa9d4473892e526b9991cf). Updated 2026-12-09 to remove superseded execution rules. The authoritative current SDK, timing, matching, stop, terminal, provider and policy contract is [Execution policy and event lifecycle](execution-policy.md). This document does not separately freeze those interfaces or assert deployment completion.

## Global Constraints

- Exactly one active backtest event loop and one accounting/execution implementation; strategies only make decisions and may optionally screen stocks.
- Active migrated strategies are `0AMV_multidx` (活跃市值多指数组合) and `b1-gate-v5` (B1 闸门 v5); the deleted Git AMV key `amv_v5_portfolio_a27767` remains retired and is not remapped.
- Strategies declare ordered books and decision behavior only. Prepare resolves one full engine environment before execution; the low-level engine requires that explicit policy and never reads global defaults or calls a strategy environment method.
- Every active strategy's actual editable decision source lives under root strategies/; app/strategy is removed after integration, not replaced by wrappers calling archived engines.
- Execution timing and terminal handling follow the current execution-policy contract; the strategy, pure simulation model and sole engine/account have separate responsibilities.
- Factor screening UI, execution APIs and dead implementations are removed; expression screening and required B1 candidate/feature preparation remain.
- Daily signal computation is disabled and its UI hidden; signal code/history/ledger are preserved; weekday 18:30 data maintenance remains.
- No independent saved-configuration or task UI; each execution automatically captures a source/parameter/input/policy snapshot and appears in unified history.
- Python 3.12, current FastAPI/pandas/numpy/plain-JavaScript stack; no new external service or infrastructure dependency.
- Preserve existing history bytes and readable result envelopes; retired execution APIs may return HTTP 410 with a clear reason, but may never reactivate an archived engine.
- Tests and browser verification use isolated staging; no production downloads, research runs, edits or deployment by component workers.

## Current execution contract

Use [Execution policy and event lifecycle](execution-policy.md) for the public SDK, four order timings, phase visibility, lifecycle callbacks, common matching model, settlement, terminal behavior, strategy timing and close-based AMV peak stops. The former fixed-next-open, mark-only and intrabar-AMV-stop statements are superseded and have been removed here.

Current file ownership, implementation dependencies and test gates are in the [execution-policy implementation plan](../plans/2026-12-08-execution-policy.md). The editable AMV/B1 sources and any other valid DecisionStrategy use the same engine. No archived calculation loop is a compatibility path.

The current strategy decisions, thresholds, timing/TIF choices and units are documented in [strategy authoring](strategy-authoring.md) and at the top of each editable strategy source. New strategy drafts come from `GET /strategies/template/source?key=<valid-key>`; this endpoint returns a draft and does not add it to the active strategy directory.

## Integration and product boundaries

C implements only the minimum loader, catalog and source-snapshot/history infrastructure, not a renamed copy of the old configuration/version product. C loads a root strategy, instantiates it with params, calls B.prepare_engine_data(strategy.requirements(),scope,settings), then A.BacktestEngine.run exactly once. BacktestExecutionService retains task/failure/result persistence but cannot dispatch calculation to old engines. Loader validates one DecisionStrategy per public source file; actual code is editable, no PresetStrategy/base wrapper. app/strategy_runtime contains infrastructure only. Source/result/input/policy fingerprints are automatic run snapshots; history can restore inputs or rerun with clearly reported drift. Old records remain readable even when not executable; archived strategies return retired reasons rather than silently mapping to a different strategy.

C removes independent configuration/version/task panels, retains one history view with running/failed/succeeded status and result links, and preserves chart/market/data/settings/expression-screen functionality. Factor execution routes, retired strategy runs, and signal computation/binding writes return 410. Existing result/detail/history reads keep their envelope. Signal historical reads and ledger bytes remain; no signal worker or compute import is reached by startup, daily maintenance, CLI or scheduling. Weekday 18:30 job only invokes existing data update, including AMV input refresh; it never computes a trading signal.

Root strategies publication must change: the two active sources enter the source baseline, while .qbw snapshots and user-edited bytes remain protected. Release verifies current deployed source hashes and refuses an unreviewed edit instead of overwriting it. Do not keep a second active copy under app or copy default templates over edits. Archive original strategies/tests/research references and retired signal computation as inert files outside active discovery; no automatic archive fallback.

## Acceptance and result comparison

Single-engine proof: every live strategy/API/CLI/replay path calls the same engine once; old run/run_backtest/nested-sleeve engines are unreachable; active imports do not reference app/strategy or archived calculation modules. Use trace assertions and retired-path rejection, not merely an HTTP golden that can still call legacy AMV.

Engine tests cover visible-date cutoffs (including screen/equity), append-future-data prefix invariance, current-only feature/series views, order batches/partial fills/cash constraints, missing-data retention, stop gaps, books conservation, fee schedules, integer/fractional lots, terminal marking and open-vs-closed PnL. Prefix checks exclude explicit terminal-finalization effects or hold the requested end date fixed.

Strategy migration compares (a) signal/ranking intent on identical point-in-time inputs, then (b) orders/fills/accounting under the new common policy. Exact equality is required where semantics did not change; intended differences must be attributed to event timing, gap execution, fees/quantity, cash allocation, terminal handling or a demonstrated old defect. Do not loosen tolerances to disguise a rule regression. Baseline outputs and source hashes are retained; no blanket promise of bitwise old NAV equality.

Browser acceptance: two active strategies with real source editing, AMV .8 parameter retained, B1 v5 defaults, both run through one engine, expression screen to strategy workflow, one history reopen/reuse/compare, old records view, factor/signal/config/task independent UI absent, chart/data/settings still functional, scheduler data-only, reload/navigation and console clean. Final validation/deployment/rollback are root-owned and same-commit.
