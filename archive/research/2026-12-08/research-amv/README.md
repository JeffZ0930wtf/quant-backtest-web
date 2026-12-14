# AMV research archive

This directory keeps the AMV research scripts and reports together. The scripts
stay flat because the historical experiments import one another by sibling
module name (`backtest`, `backtest2`, `lever3`, and similar). Their filenames
preserve the original experiment sequence; numeric suffixes and `dbg`/`diag`
names identify distinct historical versions and are not claims about the
current production strategy.

## File groups

| Group | Files | Purpose |
| --- | --- | --- |
| Backtest core and comparison | `backtest.py`, `backtest2.py`, `backtest3.py`, `build_amv.py`, `compare_amv.py`, `analyze.py`, `validate.py`, `report_data.py`, `nav_profile.py`, `roll5.py`, `yearly2.py`, `win*.py` | AMV series loading, baseline execution, and result comparison |
| Strategy experiments | `bear*.py`, `slowbull*.py`, `lever*.py`, `floor*.py`, `macd*.py`, `part*.py`, `multi_etf*.py`, `peak_sweep.py`, `perm_final.py`, `final_spec.py`, `fix_bull.py`, `div_blend.py`, `entries.py`, `entry_grid.py`, `sens*.py` | Historical strategy and parameter experiments |
| Charts and report sections | `chart*.py`, `chartsens.py`, `sec*.py`, `sec*.md`, `0AMV策略回测报告*.md`, `compare_64d.md`, `策略终版_一页纸.md` | Figure generation and research writeups |
| Data fetch and API probes | `fetch*.py`, `get_codes.py`, `ts_*.py`, `probe*.py`, `gh_*.py`, `clone_repo.py`, `repo_probe.py`, `loc_stats.py`, `smoke.py` | Historical data gathering, upstream inspection, and diagnostics |
| Versioned diagnostics | `dbg*.py`, `diag*.py`, `test3.py`–`test6.py` | Preserved diagnostic and test iterations |

## Paths and outputs

- Research scripts resolve the repository through `scripts/_project_paths.py`.
- Reference and intermediate data remain at `amv_bt/data/`; the protected
  token remains at `amv_bt/.ts_token`. Neither is copied into this directory.
- Generated charts, fetched research inputs, and appended report output go to
  `research/amv/artifacts/`, which is ignored by source control.
- Report appenders initialize the generated report from the checked-in source
  report once. The artifact copy uses sibling chart links; existing generated
  reports are left intact, and a missing source template is an error.
- Upstream inspection helpers and `clone_repo.py` share
  `research/amv/artifacts/qbw_src/`; they do not create that checkout unless
  `clone_repo.py` is explicitly run.
- Existing Markdown reports link to charts in `artifacts/`. Server-only charts,
  `codes.json`, and `compare_64d.csv` are listed in the migration map for a
  separate artifact move; they are not part of this source snapshot.
- Run a script from any working directory by passing its path, for example
  `python research/amv/chart2.py`.

`ts_probe.py` is intentionally absent from this exported source tree because
the server copy contains a hardcoded token. Its original is retained only in
the restricted server archive and must not be reconstructed from references.
