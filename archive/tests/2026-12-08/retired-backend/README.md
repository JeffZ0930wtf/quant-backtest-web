# Retired backend tests (2026-12-08)

Files under `archive/tests/2026-12-08/retired-backend/tests/*.py.txt` are exact pre-migration test bytes, verified against their Git blob IDs. They are inert history, not pytest modules. The root `pytest.ini` sets `testpaths = tests`, so the default test command does not recursively collect archived test sources.

| Archived test group | Replacement assertions |
| --- | --- |
| `test_amv_*`, `test_b1_*`, `test_golden_amv_api.py` | `tests/test_migrated_amv_portfolio.py`, `tests/test_migrated_b1_gate.py`, `tests/test_single_engine_integration.py` cover the retained real source files, actual fills, and exactly one `BacktestEngine.run`. Old per-engine NAV/close-fill goldens are retired because event timing and terminal marking changed. |
| `test_backtest_engine.py`, `test_backtest_portfolio.py`, `test_backtest_unified.py` | A's `tests/test_single_engine*.py` covers engine timing, books, costs, stops, positions, and terminal mark; C's `tests/test_single_engine_integration.py` covers public dispatch and persistence. |
| `test_strategy_runner.py`, `test_strategy_saved.py`, `test_strategy_configurations.py`, `test_strategy_source_snapshots.py`, `test_consolidation_api.py` | `tests/test_strategy_runtime.py` covers active-source catalog, source CRUD, validation, safe snapshots, old configuration reads, and retired writes; `tests/test_single_engine_integration.py` covers API/CLI dispatch. |
| `test_backtest_execution_service.py` legacy copy | Replaced at the same active path by `tests/test_backtest_execution_service.py`, retaining task linkage, persist-false, failure-boundary, task-write, and serialization assertions without old configuration dependencies. |
| `test_backtest_replay_compare.py` | `tests/test_backtest_compare.py` covers comparison/history envelopes; `tests/test_single_engine_integration.py` covers current-snapshot permission gating and byte-stable legacy history with HTTP 410 replay. |
| `test_signal_configuration.py`, `test_walkforward_and_signals.py` | `tests/test_single_engine_retirements.py` checks history/ledger byte preservation, 410 write rejection, and the data-only scheduler. The old signal and walk-forward calculation product is retired. |
| `test_factor_*`, `test_screener_*`, `test_portfolio_*`, `test_screen_execution_integration.py`, `test_screen_strategy_*` | `tests/test_screen.py` preserves expression behavior; `tests/test_single_engine_retirements.py` checks factor 410, old screen-result reads, and legacy portfolio module removal. The old factor/portfolio execution APIs are retired. |
| `test_trade_analysis.py` legacy copy | Replaced at the same active path by `tests/test_trade_analysis.py`; current assertions distinguish fill rows, completed position lifecycles, and open holdings using the single-engine accounting model. |

The full original-to-archive path, byte count, SHA-256, and Git blob hash are in `manifest.json`.

| Archived or superseded test module | Replacement assertions |
| --- | --- |
| `test_backtest_run_api.py` | The active file keeps the missing-history 404 check; `tests/test_single_engine_integration.py` covers current API persistence and replay, and `tests/test_single_engine_retirements.py` covers retired/unknown names. |
| `test_backtest_run_cli.py` | The active file keeps `backtest list/show`; `tests/test_single_engine_cli.py` proves current source CLI dispatch calls the shared engine once and persists its result. |
| `test_portfolio_backtest_api.py`, `test_portfolio_strategies_api.py` | `tests/test_single_engine_retirements.py` verifies the old portfolio execution and registry endpoints return 410. |
| `test_strategy_entrypoints.py` | `tests/test_single_engine_cli.py` verifies active B1 source dispatch through CLI and the legacy HTTP alias; retirement tests distinguish unknown 404 from retired-name 410. |
| Factor cases in `test_screen_plans.py` | Expression plan storage/run cases stay active; `tests/test_single_engine_retirements.py` verifies factor plan writes/runs return 410 while historical records remain readable. |
| Research-path/report cases in `test_script_entrypoints.py` | Tests requiring `research/amv` are retired with that standalone research tree; remaining data, scheduler, serve, wrapper, and B1 input tests stay active. |
