# Retired frontend tests

These files preserve the exact bytes of frontend tests that exercised the removed configuration, generic task, factor, and signal panels. They are stored as `.cjs.txt` archives so pytest and Node's normal test discovery do not collect them.

| Archived file | SHA-256 | Replacement behavior test |
| --- | --- | --- |
| `tests/test_history_projection.cjs.txt` | `CE745E306DF5825A29B589C24442BD327DC6985A463F8FDAFE38CCF956715341` | `tests/test_backtest_history_rehydration.cjs` — request snapshot reuse, legacy history message, localized status badges |
| `tests/test_consolidation_runtime.cjs.txt` | `59D0361D5B2F3733DCD0784C23F5F49A22419962ECAE8728C89FF00A54DC7B5C` | `tests/test_consolidation_runtime.cjs` — expression plan persistence, screen task history, reopening a result and sending candidates to backtest |
| `tests/test_strategy_revision_editor.cjs.txt` | `98DF52F6D89443D174F3C2CAB882EB20D9268047F8DD8F0618ED655BDC82FA11` | `tests/test_strategy_source_editor.cjs` — unified editable `DecisionStrategy` source list, create/validate/run, requirements-based universe, duplicate-key protection |
| `tests/test_task_result_rehydration.cjs.txt` | `691BAADB14DD58C38DC782938714566518092A10AF70CB57986F7B3AA9843F26` | `tests/test_maintenance_replay_boundary.cjs` — data maintenance progress/result refresh and explicit backend 410 replay boundary |

The replacement scripts call the real frontend functions or mount the real browser module with controlled API responses. The single-engine result behavior remains covered separately by `tests/test_single_engine_results.cjs`.
