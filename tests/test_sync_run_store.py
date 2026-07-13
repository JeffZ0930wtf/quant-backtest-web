from __future__ import annotations

from app.data.sync.runs import SyncRunRecord, SyncRunStatus, SyncRunStore


def test_sync_run_store_saves_record_with_progress_checkpoint_and_duration(tmp_path) -> None:
    store = SyncRunStore(tmp_path)
    record = _record("daily-1", created_at="2026-07-13T01:00:00+00:00")

    saved = store.save(record)
    loaded = store.list()[0]

    assert saved.sync_id == "daily-1"
    assert loaded.status == SyncRunStatus.SUCCESS
    assert loaded.progress == {"total_targets": 2, "completed_targets": 2}
    assert loaded.checkpoint == {"dimension": "trade_date", "last_success": "20260105"}
    assert loaded.duration_seconds == 12.5


def test_sync_run_store_lists_newest_records_first(tmp_path) -> None:
    store = SyncRunStore(tmp_path)
    store.save(_record("old", created_at="2026-07-13T01:00:00+00:00"))
    store.save(_record("new", created_at="2026-07-13T02:00:00+00:00"))

    assert [item.sync_id for item in store.list()] == ["new", "old"]


def test_sync_run_store_ignores_tmp_files(tmp_path) -> None:
    store = SyncRunStore(tmp_path)
    store.save(_record("daily-1", created_at="2026-07-13T01:00:00+00:00"))
    (store.sync_runs_dir / "broken.tmp").write_text("not-json", encoding="utf-8")

    assert [item.sync_id for item in store.list()] == ["daily-1"]


def _record(sync_id: str, *, created_at: str) -> SyncRunRecord:
    return SyncRunRecord(
        sync_id=sync_id,
        dataset="stock.daily",
        status=SyncRunStatus.SUCCESS,
        request={"start_date": "20260102", "end_date": "20260105"},
        progress={"total_targets": 2, "completed_targets": 2},
        checkpoint={"dimension": "trade_date", "last_success": "20260105"},
        created_at=created_at,
        finished_at="2026-07-13T01:00:12.5+00:00",
        duration_seconds=12.5,
        requested_count=2,
        row_count=4,
        success_count=2,
        skipped_count=0,
        empty_count=0,
        failed_count=0,
        errors=[],
        warnings=[],
    )
