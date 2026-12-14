# Execution policy and event lifecycle

Status: approved implementation direction, 2026-12-08. Baseline: 9a3376a, tag baseline/pre-execution-policy-2026-12-08. This contract supersedes the fixed-next-open, intrabar-AMV-stop and mark-only decisions in single-backtest-engine.md. It does not replace unrelated product boundaries. This is the implemented execution contract; actual deployed version and release acceptance are determined by the corresponding release.json and verification.json, as described in docs/operations/deployment.md. This document is not a deployment status record.

## Boundaries and ownership

- Strategy: point-in-time signals, order intent, execution timing, position/risk conditions, ordered books and portfolio targets. It does not declare or select the execution environment. It never loads market files, runs a historical loop, changes account balances or supplies a completed fill.
- Simulation model: immutable order/market/account views plus declared rules produce price, executable quantity, fee and wait/reject reasons. No account mutation, strategy key or AMV/B1 threshold is permitted here.
- One BacktestEngine: advances market phases, queues commands/events, invokes the model, applies ledger transactions, dispatches lifecycle callbacks and records final equity. Account remains the only cash/position ledger.
- Common stop orders remain a public simulation capability. The two current strategies must not express a close condition as an intrabar stop.

A exclusively owns app/backtest/{engine,orders,context,strategy,account,costs,data,results_models}.py and new execution_model.py; engine/unit tests. B owns the two root strategy sources and strategy tests. B initially built app/market/strategy_inputs.py, app/market/input_providers/ and their input/provider tests; root explicitly transferred that complete provider subset to C for strict date normalization and asset-selection completion. C owns that provider subset plus adapters, execution/replay/snapshots/loader/API/web and integration tests. Root owns baseline, test isolation, commits, release and deployment. This planner owns this file, docs/plans/2026-12-08-execution-policy.md, the supersession cleanup in docs/architecture/single-backtest-engine.md and the README architecture links. Shared public types are changed by A, following notification to B/C; no worker edits another owner's files.

## Public SDK contract (A)

Keep the BacktestEngine.run(strategy, data, scope, *, initial_cash=..., execution_policy=None) signature. A complete explicit `ExecutionPolicy` is required; a missing policy fails clearly. Prepare/run resolves the global environment or a saved complete historical policy, applies allowed run overrides, combines it with `strategy.books()`, and passes that policy to the engine. The engine never loads global settings or calls strategy environment methods. Keep existing DataRequirements and EngineData constructor fields and existing context read APIs.

New public literal values:
- ExecutionTiming: same_open, same_close, next_open, next_close.
- TimeInForce: DAY, GTC.
- OrderStatus: submitted, accepted, partially_filled, filled, canceled, rejected, expired.
- MarketPhase: start, open, intrabar, close, finish.

DecisionStrategy adds on_open(ctx), on_close(ctx), on_order(ctx, order). The default on_close calls self.on_bar(ctx) exactly once. The default on_bar becomes a no-op; old subclasses overriding it continue to run at close, while new on_open-only subclasses are valid. The engine dispatches on_close, not on_close plus on_bar. on_start/on_fill/on_finish remain. New current strategies explicitly declare timing and tif=DAY for every intent; legacy omitted timing remains next_open and legacy omitted TIF remains GTC. DAY lasts through the first eligible session, not necessarily the submission session. A later-session action must be newly justified by strategy conditions, not an old blocked signal. Any GTC exception requires a documented persistent-exit decision and explicit strategy cancellation semantics; the engine never infers this from a reason string.

DecisionStrategy also provides `books() -> tuple[BookSpec, ...]` with a default main book and an optional read-only `select_candidates(ctx)` hook. The engine does not call the candidate hook automatically; strategies call it at their decision point. `None` means candidate selection is not enabled; an empty list means no candidates this time. Neither value liquidates positions. Strategy sources must not declare `execution_policy`, `execution_param_keys`, or cost/environment fields. The active strategies' exact decision priorities, timing, and parameter units are described in [strategy authoring](strategy-authoring.md) and each source module's header.

StrategyContext adds:
- event_time: immutable EventTime(trade_date: str, phase: str, sequence: int, timestamp: datetime | None = None), defined by A in data.py. timestamp is a timezone-aware observed event timestamp when available; daily synthetic phases use None, not fabricated exchange times.
- phase remains public but now means market phase, including inside lifecycle callbacks; fill/order events carry their own event_time. trade_date remains the trading-session label. as_of remains the latest completed visible daily-bar date, not the execution timestamp.
- price(asset) -> float | None: current visible raw market mark. At open this is a valid current open or the documented carried mark, never today's high/low/close.
- orders(*, active_only=True, book_id=None) -> tuple[OrderView, ...].
- buy(asset, *, weight=None, quantity=None, book_id="main", reason="signal", timing="next_open", tif="GTC") -> str.
- sell(asset, *, fraction=1.0, quantity=None, book_id="main", reason="signal", timing="next_open", tif="GTC") -> str.
- target_weights(weights, *, book_id="main", reason="target", timing="next_open", tif="GTC") -> str.
- cancel_order(order_id: str) -> None. Existing cancel(asset, *, book_id="main") remains a convenience command and produces cancellation events.
- stop(asset, price, *, book_id="main", quantity=None, tif="GTC") -> str | None. A positive trigger declares an ordinary sell stop; None cancels that asset/book's armed stop. It does not mean close-confirmed strategy risk.
- normalize_quantity(quantity, *, available_quantity=None, below_minimum="skip", allow_full_exit=True) -> float. It applies this run's lot rules to a decision target only; it does not check cash, sellability or liquidity and does not submit an order.

The string returned by an order command is a deterministic run-local order_id assigned before return. submitted/accepted/on_order notifications are queued until the current strategy callback returns, so the strategy can register that ID before any lifecycle notification. target_weights returns a parent order_id; generated child orders refer to parent_order_id. Parent and children share lifecycle records; strategies can follow the parent without guessing generated asset quantities. New target commands cancel the prior outstanding target and pending market orders in that book, with events; omitted assets have zero target. Ordinary target rebalancing does not cancel a standing stop protecting an existing position. That stop remains until the position is flat or the strategy explicitly cancels it with stop(None)/cancel_order; target replacement alone is not stop cancellation. Validate each weight and sum(weights) <= 1. Preserve legacy last-intent-wins only for the same callback, asset, book, side, effective timing and TIF; cancel the replaced order with status_reason=replaced and a lifecycle event. Omitted timing/TIF still resolve to next_open/GTC, preserving the legacy default. Different timing or TIF denotes an independent intent and must survive; distinct callbacks/batches do not implicitly replace each other.

OrderView includes order_id, parent_order_id, asset (None for a target parent), book_id, side, order_type (market/stop/target), status, timing, tif, requested_quantity, filled_quantity, remaining_quantity (numeric for asset orders; None for target parents), reason, status_reason, submitted_at and updated_at. Target records additionally contain their immutable weights. FillView retains existing fields and adds order_id, parent_order_id and event_time. Views are detached/immutable and never expose Account.

A may implement additional private helpers without freezing their names across workers. Re-export SDK view/policy types from app.backtest.strategy. Invalid declarations (negative/NaN quantities, impossible timing, unknown policy/model) fail clearly; execution outcomes (cash shortage, unavailable shares, missing liquidity) use order lifecycle results rather than swallowed exceptions.

## Timing, visibility and deterministic sequencing

| Timing | First eligible phase |
| --- | --- |
| same_open | current session open, submitted from start or open (including an open fill callback); invalid after open |
| same_close | current session close, submitted from start/open/intrabar/close |
| next_open | next session open after a normal callback; from on_start, the first requested session open |
| next_close | next session close after a normal callback; from on_start, the first requested session close |

GTC retries an unavailable order at its selected phase on later sessions, never at the opposite phase. DAY expires after the close of its first eligible global session, including when that asset has no bar; a next_open order submitted at close does not expire before its first eligible open. Never silently convert an invalid same_open request into next_open.

Per daily session:
1. Release prior-session locked shares according to settlement. Publish valid current opens as raw marks. History/series/features/selections still stop at the previous completed session.
2. Execute resting open orders, then dispatch on_open, then settle newly queued open commands. Every drain batch uses a frozen pre-batch market/account valuation for target sizing, sells before buys, then stable submission sequence. Commands produced by callbacks form later batches; they do not jump ahead of earlier resting orders.
3. Process ordinary armed intrabar stops under the declared OHLC stop assumption. Start/open-created stops can be active during this bar; close/intrabar-created stops start next session, preventing retroactive use of a bar path already traversed. An intrabar fill callback still sees only completed prior bars, its fill and the current raw mark.
4. Publish completed closes and current daily data, update raw marks, then settle resting close orders. Dispatch on_close once and settle newly queued same_close commands.
5. Expire DAY orders. At the last session perform terminal handling below. Only after all closing fills/fees, emit one final daily equity point and account snapshot.

Order command submission never recursively applies ledger changes. The engine emits submitted/accepted notifications before a fill; on_order observes the committed order state. After each ledger fill, emit on_order for its updated state and then on_fill; process commands generated by either callback only after that notification pair. Queue draining is iterative with a documented per-phase command/event cap that raises an explicit cycle error, not a hidden truncation. on_finish and end-of-run finalization notifications are read-only.

All context reads, feature/selection cutoffs, account marks and equity must agree with the market phase. Separate raw marking from final snapshot emission. Close fill callbacks see current completed bars; open fill callbacks cannot. Appending future bars must not change an earlier prefix when end date and terminal behavior are held fixed.

Same-open decisions that observe open and then fill at that open, and same-close decisions that observe close then fill at that close, are explicit daily execution approximations. No claim of order-auction realism or true intraday path is made.

## Public policy and pure matching contract (A)

Extend immutable ExecutionPolicy with:
- model_id="daily_ohlc_exact", model_version=1.
- insufficient_cash="resize" | "reject" (default resize).
- settlement="T0" | "T1" (default T0, a declared research assumption).
- missing_bar="wait" | "reject" (default wait); invalid/nonpositive selected phase price follows this rule.
- zero_volume="block" | "ignore" (default block).
- missing_volume="allow" | "block" (default allow).
- terminal="mark" | "liquidate" (default mark).
Retain cost, fee_schedule and books. Books come from the current strategy's ordered `books()` declaration, checked against a supplied saved policy. Timing/TIF are order attributes, not hidden strategy-key rules. The environment excludes books and strategy metadata.

TradeCost contains commission_bps, fixed_fee, min_commission, stamp_duty_bps, slippage_bps, lot_size and allow_fractional. `fixed_fee` is currency per actual fill, defaults to 0 at the library level for old constructors, and is explicitly set to 5 by the current factory environment. A nonzero transaction fee is `fixed_fee + max(abs(amount) * applicable_rate / 10000, min_commission)`; zero amount is free. `min_commission` remains a separate floor on the proportional part. daily_ohlc_exact requires zero slippage and rejects a nonzero slippage configuration with an actionable error. Market fills equal the chosen open/close; fees are separate money movements. Ordinary stop fills use gap open or trigger under their declared daily OHLC rule, also without price slippage. Keep fee schedule precedence and minimum-fee semantics explicit.

The matching implementation takes immutable order, phase market and available-account views. It may compute executable quantity and fees; it returns a proposed fill/wait/reject outcome without calling Account. Only the engine validates/applies it. Target resolution, model result and cash constraints use the same phase valuation. No second hand-coded execution path for terminal sales.

Cash resize: round requested quantity to allowed lots, then reduce to affordable quantity including fees. A positive short fill emits partially_filled then cancels the cash-unfunded remainder with a reason; zero affordable quantity rejects. Cash reject: reject the whole order if its rounded requested quantity is unaffordable. The strategy receives terminal state in both cases. Lots rounded to zero also reject. Do not keep an invisible desired remainder.

For sales, available settled quantity bounds fills. A nonzero locked remainder remains active until settlement or TIF expiry; no sell of locked stock. Full liquidation may sell an allowed odd-lot remainder; ordinary partial-sale lot rules remain explicit. T1 means new shares cannot be sold in the same session, and become eligible on the next engine session; no real exchange calendar service is added. Existing shares and newly purchased shares must be tracked separately enough to enforce this rule.

The daily volume<=0 test is a whole-session no-liquidity proxy known from the completed daily dataset; it is an explicit simulation assumption, not data exposed to opening strategy decisions. Missing volume behavior is explicit. No partial-volume, order-book, queue, price-limit, market-impact or tick model is required now.

Implement serialize_execution_policy(policy: ExecutionPolicy) -> dict[str, Any] and deserialize_execution_policy(data: Mapping[str, Any]) -> ExecutionPolicy in orders.py. Schema version is 2. The serialized object has schema_version, model_id, model_version, cost, fee_schedule, books, terminal, insufficient_cash, settlement, missing_bar, zero_volume, missing_volume, sdk_defaults and assumptions. `cost` includes the new `fixed_fee`; a schema-v2 history with the former six cost fields reads with `fixed_fee=0`, while new serialization always includes it. `sdk_defaults` is fixed metadata `{timing: next_open, tif: GTC, on_bar: close}`; it is not an alternate runtime setting. Serialization includes every policy/cost/book/fee field and deterministic assumptions (same-bar simulation, volume proxy, stop OHLC rule, no intraday execution support). Engine result metadata and C's snapshot path call the same serializer. result.to_dict()['payload']['execution_policy'] remains the sole stable result policy key and contains schema 2 output; do not add a top-level StrategyResult.execution_policy or dual-write policy fields. Keep the existing snapshot policy envelope {value, hash}: the separate run request_snapshot.policy.value must be deeply equal to result.payload.execution_policy. Do not replace that snapshot envelope. Strictly reject unknown policy fields/model versions on new runs; old history display does not require deserialization.

## Strategy semantics (B)

Do not preserve the immediately preceding migration's forced-next-open behavior where it erased a demonstrated original timing rule. Preserve thresholds, ranking, random seed, indicator formulas and stage logic except explicitly authorized corrections. The archived sources are read-only semantic evidence; never import or execute their loops.

### 0AMV

- Preserve active identity, sleeve proportions, default `peak_stop=0.03` and existing signal thresholds. All fee rules now come from the common engine environment.
- Current AMV strategy prices use the shared warehouse provider, including the requested adjustment mode and latest available dates. The precomputed AMV signal remains a separate declared series. Historical reference CSVs are retained for explicit reference-provider use and old run evidence, but do not bound current AMV runs.
- Close-based entry uses same_close, as original amv.py:344-349. A fresh entry signal after an exit in the same session may schedule next_open as in the reference; do not accidentally re-enter at that same close. Track actual lifecycle events, not an assumed successful sale.
- AMV one-day drop and two-day dive exits use same_close (original amv.py:331-341). Moving-average exit uses next_open (342-343). Explicitly encode each intent; no global next_open override.
- User's peak stop is close-confirmed and must create a same_close sale, never ctx.stop. A daily low breach with close above the threshold must not trigger it.
- User confirmed the peak and trigger use closing prices: use the highest actually observed close while the sleeve is held, compare the current close, and sell at same_close under the daily approximation. There is no pending peak choice and no high-based peak option to implement.
- Maintain a strategy-owned highest-held-close per sleeve, separate from generic PositionView.peak. Initialize from the first completed close actually observed while held; for same_close entry, its raw fill price equals that close and can initialize it immediately. A next_open fill must not become an implicit peak floor: wait for the first held close. Include each held session's completed close before comparing the close drawdown, and reset when flat. Never use an earlier unheld close, an open, or a high as a hidden reference. Tests must cover open entry above its first close and same-close entry after a high spike.
- none: retain independent sleeve BookSpecs and allow capital proportions to drift; no periodic cross-book transfers.
- daily: use one main BookSpec and submit one complete portfolio target at each close. Active sleeves target their declared normalized allocation; an inactive sleeve has zero target and its allocation remains cash. A stop does not get undone merely by a rebalance. Re-entry requires the strategy entry condition. A pending MA exit is excluded from close rebalance without accidentally advancing that scheduled exit; skip that session's whole rebalance if necessary to preserve the prior decision's next-open timing. Real target-rebalancing trades and fees use the public account path; old cost-free NAV blending is intentionally not reproduced.

### B1

Restore effective timing parameters amv_exit_timing ("open"/"close", default close) and amv_crash_same_day (default false); do not restore retired file paths or unrelated disabled features. Read original b1_gate.py with i/j dates, not parameter names alone:
- New B1 entry and re-add: decision D close -> D close (844-952).
- Ordinary stock stop confirmation, volume-drop, holding expiry, yellow/white-line and shadow-stage exits: condition confirmed D close -> D close (737-842). Preserve the two-consecutive-close stop confirmation. Full individual exits supersede same-session partial trims; a requested cancellation does not count as a fill.
- AMV fast-line trim: D close -> D close (631-661).
- Normal AMV gate liquidation: signal D close -> D+1 open or D+1 close according to amv_exit_timing (690-730).
- AMV trim-mode average reduction: signal D close -> D+1 close (663-688). In the current source, trim mode still submits a full AMV exit when the current AMV daily change reaches `amv_stop`; otherwise it halves the position only when below the `amv_trim_ma` average.
- Explicit amv_crash_same_day: preserve the legacy predicate if flag and exits[i], so every AMV exit reason (including an MA break, not only a one-day crash) can trigger D close -> D close when enabled. Default false must not activate the override (608-629). Source/parameter descriptions and enabled/disabled MA-break plus sharp-drop fixtures must state and preserve this broad compatibility meaning.
Preserve existing source eligibility/priority logic. Candidate selection remains sorted by descending B1 score and ascending code; `white` is the double EMA line and a confirmed white trim may re-add only while the code remains in the raw same-day B1 list. B must produce a test-backed mapping for every active reason and note any legacy ambiguity to the coordinator instead of inventing timing.

Use order IDs and lifecycle state to maintain pending entries/exits. Submitted/accepted live entries and partially filled active entry intents occupy a slot; rejection, cancellation and expiry release it. A position continues to occupy its slot until filled sales actually remove it. Keep observation-driven indicators/counters separate from execution-driven state. Apply shadow-stage advancement, below_white reset and rearm changes only after the associated fill confirms them; a rejected/canceled/expired unfilled order must not claim a completed trim. Failed or partially completed actions are reconciled by strategy-owned order state, never B1 fields passed into the engine. Both strategies use the same SDK/model/ledger; their strategy source does not embed a historical or default environment.

## Terminal handling (A/C)

mark preserves final holdings and marks them using current valid close or documented carried value. It does not create a trade. liquidate attempts final-close sales through the common model, fees, settlement and liquidity constraints. It cannot sell at a stale carried mark when the current close/bar is missing, cannot bypass T1 and cannot manufacture a closed position when blocked.

Before terminal liquidation, expire remaining ordinary intents with end_of_backtest reason; create distinct engine-originated terminal intents with reason terminal_liquidation. Terminal events are read-only to prevent a new strategy position after final liquidation. After the attempted terminal fills, report residual positions/unfilled liquidation status and take the final snapshot. End-of-run order outcomes remain observable under mark as well. Keep mark as the SDK/current strategies' default; terminal liquidation is an explicit run policy, not restored synthetic legacy end-of-data trades.

## Providers and future event-time boundary (A/B)

A keeps DataRequirements field names but permits registered provider names rather than a closed AMV/B1 whitelist. Core engine validates data shapes, dates and declared asset scope; it does not route by a strategy/provider name.

B introduces app/market/input_providers/registry.py with:
- InputProviderRegistry.register(kind, name, provider), duplicate registration rejects.
- kind is bars/series/feature/selection.
- provider(context: ProviderContext) -> ProviderResult.
- ProviderContext has fixed attributes name, requirements, scope, settings, bars, features and read_context. bars/features are read-only prepared inputs; the preparer injects its shared connection through read_context for reuse.
- ProviderResult includes value, provider_id, provider_version, input_identities and excluded_assets. Each provider explicitly returns its own id and version; provider_version is always str, and neither identity field is inferred from a function name. bars value is dict[str, DataFrame], series is Series, feature/selection is DataFrame. Reject type/required-column mismatches.
- prepare_engine_data(requirements, scope, settings, *, registry=None) remains the entry point; None uses the built-in registry. Existing warehouse, AMV, B1 and feature routines are registered adapters. Strategies only declare names.
The registry may expose resolve(kind, name) as an internal preparer lookup; register(kind, name, provider) is unchanged. Provenance records detailed provider_runs with each invocation's declared provider_id/provider_version and input identities/exclusions, while preserving the existing top-level input_identities and excluded_assets aggregates. Preserve local universe scoping, warmup, one-time adjustment, input isolation and connection reuse. Unknown declared providers fail clearly.

Common selection preparation maps against the declared scope asset set, not only STOCK. B1's builtin keeps its own stock-specific eligibility. If a code matches multiple declared asset identities, require an explicit asset identity rather than choosing a stock silently; retain a minimal custom ETF selection fixture.

Current supported simulation input is daily only. Reject scope.frequency != daily and non-midnight intraday records in daily bar/series/feature/selection inputs instead of truncating them or keeping a last bar per day. Use the single normalize_daily_date(value) helper in app/backtest/data.py from both engine and input preparer. Accept documented date-only/normalized-midnight legacy daily forms, including YYYY/MM/DD; reject compact timestamps, fractional-second intraday strings and nonzero pandas nanoseconds before any conversion that loses precision. Reject duplicate daily bar keys rather than silently replacing rows; multiasset feature/selection rows remain valid. Event timestamps and trading dates are separate schema concepts; future intraday adapters must supply true event time and select an appropriate model, without a second account/engine. No real intraday feed is required in this change.

## History and product integration (C)

Use the one policy serializer in request snapshots and results; include timing/TIF defaults plus strategy source/parameters, exact model id/version, environment rules, provider identities and daily assumptions. Orders/fills carry event phase/timestamps in result metadata without breaking old readable envelopes. Existing historical records/sources/results are immutable.

Old records without schema version 2 remain readable. Do not silently replay them under changed timing/environment and call that exact reproduction. Reuse the current replay drift/error mechanism to explain unsupported or changed semantics; do not create a configuration-version product or a second old engine.

Loader accepts on_bar compatibility and new on_open/on_close forms. New-source template demonstrates explicit on_open/on_close intent timing and daily model assumptions. Validate timing/policy API inputs and preserve unrelated frontend/API behavior. Only root performs final browser acceptance and deployment.

## Run settings and submission snapshots

The unified run settings are resolved by one parser shared by `POST /backtest/prepare`, synchronous execution and background submission. Prepare returns the canonical strategy key, all effective strategy parameters, resolved assets and complete schema-v2 execution policy. It may load and instantiate the declared strategy to evaluate `requirements()` and `books()`, but it does not read market data, run the engine or create a task, result or source snapshot.

Without a saved complete `execution_policy`, prepare reads the single engine environment, applies the permitted `engine_overrides`, then combines it with `strategy.books()`. The tracked example is `config/engine_environment.example.json`; the runtime `config/engine_environment.json` is local configuration. The factory environment is T1, 100-share lots, no fractional shares, fixed fee 5, commission 0.8 bps, no minimum/stamp/slippage and an empty fee schedule; other policy fields use their documented common defaults. Overrides accept only environment fields, including `cost.fixed_fee`; books, strategy metadata, model identity, SDK defaults, assumptions and slippage cannot be overridden. With a full saved policy, prepare does not consult the global default and verifies its books still match the current strategy. Full policy and overrides remain mutually exclusive.

Fee schedule rows provide total buy and sell rates from their effective date, replacing the corresponding base commission and stamp duty rates for that side. Before the first effective date, the engine uses the base rates. `min_commission` applies in either case. An empty schedule explicitly clears the schedule.

The normalized request stores the full policy under `request.execution_policy`; the same canonical value is stored at `request_snapshot.policy.value`. The result continues to expose the policy at `result.payload.execution_policy`. These three values must be equal. Background submission first checks the original request fingerprint for idempotency, then resolves and freezes the complete request and strategy source identity. It persists the snapshot before submitting work to the executor. The public snapshot stores source hash and reference, never raw source code. A stale `expected_source_hash` returns HTTP 409 with `strategy_source_changed` and does not enqueue the run. A complete historical schema-v2 policy is the environment authority for replay; legacy cost fields missing only the new `fixed_fee` are read as zero without changing the source artifact or old policy hash.
