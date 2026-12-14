# AMV data layout and migration

The active 0AMV input is stored beside the configured market-data root. Resolve
relative `settings.paths.data_dir` values from the project root; all commands in
this procedure take the resulting absolute path.

| Data | Active location | Use |
| --- | --- | --- |
| AMV values | `data_dir/series/amv/amv_partial.npy` | 0AMV strategy and chart series |
| Paired dates | `data_dir/series/amv/calendar.json` | Date labels paired with the AMV values |
| Optional reference market CSVs | `data_dir/reference/amv/*.csv` | Explicit `amv_reference` inputs and `build_warehouse` offline price fallback |
| Tushare token | Existing `amv_bt/.ts_token` compatibility location | Secret fallback; excluded from this migration |

The AMV date file remains paired with its value array. It is not the canonical
SSE calendar. If Tushare is unavailable, `build_warehouse` keeps its historical
offline behavior and uses the paired AMV observation dates as a seed for the
SSE calendar rows; the resulting dates are not described as a complete
exchange calendar. A successful Tushare query continues to take precedence.

Explicit `amv_reference` price files remain their original CSV bytes and stay
separate from warehouse prices. With no override, code looks in
`data_dir/reference/amv`. Setting `QBW_AMV_BT_DIR` explicitly selects the
legacy `<value>/data` directory for optional reference CSVs. The active AMV
series never falls back to that legacy directory. Existing backtest history
snapshots retain their saved paths and input identities.

## Allowlisted archive

`scripts/operations/archive_amv_data.py` recognizes only the 63 named files in
`amv_bt/data` and four files in these two directories:

- `amv_bt/data/_bak_amv_extend_20261207_114848/`
- `amv_bt/data/_bak_amv_extend_20261207_114952/`

The two AMV series files are copied to `data_dir/series/amv`. Seventeen named
CSV inputs still used as optional reference or warehouse fallback data are
copied to `data_dir/reference/amv`. The other 48 files are retained in the
external archive only. Every entry is copied byte for byte, sized, and hashed
with SHA-256. The archive preserves the original `amv_bt/data/...` relative
paths. `.ts_token` is outside the allowlist and is never read or changed.

Any new or unrecognized file under `amv_bt/data` is reported as `unprocessed`
and left in place. The tool does not recurse into or move it. It also refuses
symlinks, unexpected source roots, conflicting target bytes, and archive roots
inside the application or data directories.

## Staging sequence

Stop data maintenance and any process that can write AMV files. Confirm the
effective `data_dir` from the running settings, then supply all paths as
absolute paths. The following example is for a staging candidate; replace each
path with the reviewed staging path before execution:

```bash
PY=/home/qbw-user/quant-venv/bin/python
ROOT=/home/qbw-user/private/qbw-staging/amv-b1-20261210/candidate/qbw
LEGACY="$ROOT/amv_bt"
DATA="$ROOT/data"
ARCHIVE=/home/qbw-user/private/qbw-staging/amv-b1-20261210/candidate/runtime/archive/amv-data
TOOL="$ROOT/scripts/operations/archive_amv_data.py"

# Dry run: prints the file count, destinations, and any unprocessed entries.
"$PY" "$TOOL" prepare --project-root "$ROOT" --legacy-root "$LEGACY" --data-dir "$DATA" --archive-root "$ARCHIVE"

# Copy active inputs and archive every allowlisted source with hash verification.
"$PY" "$TOOL" prepare --project-root "$ROOT" --legacy-root "$LEGACY" --data-dir "$DATA" --archive-root "$ARCHIVE" --apply
"$PY" "$TOOL" verify --project-root "$ROOT" --legacy-root "$LEGACY" --data-dir "$DATA" --archive-root "$ARCHIVE"
```

After the application path switch and staging verification, run `finalize`
without `--apply` to review the exact legacy files to unlink, then repeat with
`--apply`. Finalization removes only entries recorded in the verified manifest;
unprocessed files, the token, and the archive remain. Run `verify` again after
finalization.

To restore the old layout, run `restore` in dry-run mode, inspect the manifest,
then repeat with `--apply`. This restores the archived pre-switch snapshot and
refuses to overwrite different bytes already present at an old path. It does
not preserve AMV values appended after the switch. The complete rollback step
that carries newer AMV values back to the legacy layout is documented in the
[2026-12-10 source rollback procedure](source-baseline.md).

Production migration is performed by the release operator after staging is
accepted. The migration tool does not change strategy code, history snapshots,
database files, API response shapes, or the archive.
