import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT = Path(__file__).resolve().parents[1]
AI_DIR = PROJECT / "ai"
DATASET_DIR = PROJECT / "dataset"


def run_script(script, *args):
    return subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        cwd=PROJECT, text=True, capture_output=True, check=False,
    )


def test_evaluator_correctly_merges_predictions(tmp_path):
    manifest = tmp_path / "manifest.csv"
    predictions = tmp_path / "predictions.csv"
    pd.DataFrame([
        {"path": "a.wav", "label": "bark", "category": "dog"},
        {"path": "b.wav", "label": "non_bark", "category": "door"},
        {"path": "c.wav", "label": "bark", "category": "dog"},
    ]).to_csv(manifest, index=False)
    pd.DataFrame([
        {"path": "a.wav", "predicted_label": "bark"},
        {"path": "b.wav", "predicted_label": "bark"},
        {"path": "c.wav", "predicted_label": "non_bark"},
    ]).to_csv(predictions, index=False)

    result = run_script(AI_DIR / "evaluate.py", "--manifest", manifest,
                        "--predictions", predictions)
    assert result.returncode == 0, result.stderr
    assert "Matched rows evaluated: 3" in result.stdout
    assert "TN=0, FP=1, FN=1, TP=1" in result.stdout
    assert "False Positives by Category" in result.stdout


def test_evaluator_rejects_duplicate_paths(tmp_path):
    manifest = tmp_path / "manifest.csv"
    predictions = tmp_path / "predictions.csv"
    pd.DataFrame([
        {"path": "a.wav", "label": "bark"},
        {"path": "a.wav", "label": "bark"},
    ]).to_csv(manifest, index=False)
    pd.DataFrame([{"path": "a.wav", "predicted_label": "bark"}]).to_csv(
        predictions, index=False
    )
    result = run_script(AI_DIR / "evaluate.py", "--manifest", manifest,
                        "--predictions", predictions)
    assert result.returncode == 2
    assert "duplicate paths" in result.stderr


def test_dataset_builder_copies_with_hash_and_manifest(tmp_path):
    audio_root = tmp_path / "audio"
    audio_root.mkdir()
    # Builder validates file presence/extension and hashes bytes; it does not decode audio.
    (audio_root / "sample.wav").write_bytes(b"test-wav-payload")
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "label", "dog_id", "session_id"])
        writer.writeheader()
        writer.writerow({"path": "sample.wav", "label": "bark", "dog_id": "dog-1",
                         "session_id": "session-1"})
    output = tmp_path / "built"
    result = run_script(DATASET_DIR / "build_dataset.py", "--manifest", manifest,
                        "--audio-root", audio_root, "--output", output)
    assert result.returncode == 0, result.stderr
    built_manifest = pd.read_csv(output / "built_manifest.csv")
    assert len(built_manifest) == 1
    copied = output / built_manifest.loc[0, "built_path"]
    assert copied.is_file()
    assert hashlib.sha256(copied.read_bytes()).hexdigest() == built_manifest.loc[0, "sha256"]


def test_dataset_builder_rejects_empty_template(tmp_path):
    manifest = tmp_path / "empty.csv"
    manifest.write_text("path,label\n", encoding="utf-8")
    result = run_script(DATASET_DIR / "build_dataset.py", "--manifest", manifest,
                        "--audio-root", tmp_path, "--output", tmp_path / "built")
    assert result.returncode == 2
    assert "no data rows" in result.stderr


def test_dataset_builder_rejects_path_traversal(tmp_path):
    outside = tmp_path.parent / "outside.wav"
    outside.write_bytes(b"outside")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("path,label\n../outside.wav,bark\n", encoding="utf-8")
    result = run_script(DATASET_DIR / "build_dataset.py", "--manifest", manifest,
                        "--audio-root", tmp_path, "--output", tmp_path / "built")
    assert result.returncode == 2
    assert "escapes audio root" in result.stderr


def test_base_station_event_validation_and_durable_duplicate_handling(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from pydantic import ValidationError
        base_app.init_event_db()
        valid = base_app.BarkEvent(
            event_id="device-1-123", device_id="device-1",
            timestamp_utc="2026-01-01T00:00:00Z", bark_score=0.9,
        )
        with pytest.raises(ValidationError):
            base_app.BarkEvent(event_id="../bad", timestamp_utc="2026-01-01T00:00:00Z", bark_score=0.9)
        with pytest.raises(ValidationError):
            base_app.BarkEvent(event_id="bad-time", timestamp_utc="2026-01-01T00:00:00", bark_score=0.9)
        first = base_app.enqueue_event(valid, received_epoch=1000.0)
        second = base_app.enqueue_event(valid, received_epoch=1001.0)
        assert first["accepted"] is True and first["duplicate"] is False
        assert second["duplicate"] is True
        assert base_app.queue_counts()["pending"] == 1
        row = base_app.claim_next_event()
        assert row["event_id"] == valid.event_id
        base_app.mark_event_processed(valid.event_id)
        assert base_app.queue_counts()["processed"] == 1
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_grouped_split_has_no_group_leakage():
    import numpy as np
    sys.path.insert(0, str(AI_DIR))
    try:
        from train_model import grouped_split
        # Every recording group contains both classes; group IDs must not cross partitions.
        groups = np.repeat(np.array([f"dog-{i}" for i in range(8)]), 2)
        y = np.tile(np.array([0, 1]), 8)
        x = np.zeros((len(y), 4), dtype=np.float32)
        train_idx, held_idx = grouped_split(
            x, y, groups, test_size=0.25, seed=17, description="unit-test"
        )
        assert set(groups[train_idx]).isdisjoint(set(groups[held_idx]))
        assert set(y[train_idx]) == {0, 1}
        assert set(y[held_idx]) == {0, 1}
    finally:
        sys.path.remove(str(AI_DIR))
        sys.modules.pop("train_model", None)
        sys.modules.pop("features", None)


def test_base_station_api_key_check(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from fastapi import HTTPException
        base_app.API_KEY = "test-secret"
        base_app.check_api_key("test-secret")
        with pytest.raises(HTTPException) as error:
            base_app.check_api_key("wrong")
        assert error.value.status_code == 401
        base_app.API_KEY = ""
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_manifest_validator_checks_relative_paths(tmp_path):
    audio = tmp_path / "clip.wav"
    audio.write_bytes(b"placeholder-audio-bytes")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("path,label\nclip.wav,bark\n", encoding="utf-8")
    result = run_script(AI_DIR / "validate_manifest.py", "--manifest", manifest)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Issues: 0" in result.stdout

    manifest.write_text("path,label\nmissing.wav,non_bark\n", encoding="utf-8")
    result = run_script(AI_DIR / "validate_manifest.py", "--manifest", manifest)
    assert result.returncode == 1
    assert "missing audio file" in result.stdout



def test_firmware_no_gps_payload_is_accepted_and_negative_sentinels_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        no_fix = {
            "event_id": "collar-1-10", "device_id": "collar-1",
            "timestamp_utc": "UNSYNCED", "uptime_ms": 1000,
            "bark_score": 0.8, "detector": "dsp_baseline",
            "motion_state": "unknown", "accel_rms_g": 0.0,
            "gps_valid": False, "latitude": None, "longitude": None,
            "gps_hdop": None, "gps_fix_age_ms": None, "satellites": None,
        }
        event = base_app.BarkEvent.model_validate(no_fix)
        assert event.gps_valid is False
        bad = dict(no_fix, gps_fix_age_ms=-1)
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            base_app.BarkEvent.model_validate(bad)
        bad = dict(no_fix, gps_hdop=-1.0)
        with pytest.raises(ValidationError):
            base_app.BarkEvent.model_validate(bad)
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_base_station_rejects_inconsistent_gps_and_nonfinite_values(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            base_app.BarkEvent(
                event_id="gps-missing", timestamp_utc="UNSYNCED",
                bark_score=0.7, gps_valid=True,
            )
        with pytest.raises(ValidationError):
            base_app.BarkEvent(
                event_id="nan-score", timestamp_utc="UNSYNCED",
                bark_score=float("nan"),
            )
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_event_epoch_does_not_accept_far_future_timestamp(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        received = 1_800_000_000.0
        assert base_app.event_epoch("2099-01-01T00:00:00Z", received) == received
        assert base_app.event_epoch("UNSYNCED", received) == received
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_choose_group_column_rejects_missing_group_ids():
    sys.path.insert(0, str(AI_DIR))
    try:
        from train_model import choose_group_column
        frame = pd.DataFrame({
            "dog_id": ["dog-1", "dog-2", None, "dog-3"],
            "session_id": ["s1", "s2", "s3", "s4"],
        })
        # Incomplete dog IDs must not silently fall back to session IDs,
        # because sessions from the same dog could leak across partitions.
        with pytest.raises(ValueError, match="dog_id is present but contains missing"):
            choose_group_column(frame)
        column, groups = choose_group_column(pd.DataFrame({
            "session_id": ["s1", "s2", "s3", "s4"]
        }))
        assert column == "session_id"
        assert groups.notna().all()
        with pytest.raises(ValueError, match="dog_id is present but contains missing"):
            choose_group_column(pd.DataFrame({
                "dog_id": ["dog-1", None, "dog-2"],
                "session_id": ["s1", "s2", "s3"],
            }))
    finally:
        sys.path.remove(str(AI_DIR))
        sys.modules.pop("train_model", None)
        sys.modules.pop("features", None)



def test_firmware_source_uses_null_for_unavailable_gps_values():
    source = (PROJECT / "firmware/collar/src/main.cpp").read_text()
    assert 'd["gps_fix_age_ms"]=nullptr' in source
    assert 'd["gps_hdop"]=nullptr' in source
    assert 'gps.location.isValid()?gps.location.age():-1' not in source
    assert 'gps.hdop.hdop():-1.0' not in source


def test_event_clock_skew_falls_back_in_both_directions(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        received = 1_800_000_000.0
        selected, source, skew = base_app.resolve_event_time("2099-01-01T00:00:00Z", received)
        assert selected == received and source == "receive_time_future_clock_skew" and skew > 0
        selected, source, skew = base_app.resolve_event_time("2000-01-01T00:00:00Z", received)
        assert selected < received and source == "device_time_delayed_replay" and skew < 0
        selected, source, _ = base_app.resolve_event_time("UNSYNCED", received)
        assert selected == received and source == "receive_time_unsynced"
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_audio_ring_buffer_is_bounded_by_actual_sample_count(tmp_path, monkeypatch):
    import numpy as np
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        with base_app.audio_lock:
            base_app.audio_chunks.clear()
            base_app.audio_times.clear()
            base_app.audio_sample_count = 0
        # Different callback sizes exercise the sample-count rather than chunk-count limit.
        for size in (500, 1500, 2000):
            base_app.audio_callback(np.zeros((size, 1), dtype=np.float32), size, None, None)
        with base_app.audio_lock:
            assert base_app.audio_sample_count == 4000
            assert sum(chunk.shape[0] for chunk in base_app.audio_chunks) == 4000
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_event_retry_status_and_persistent_database_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        base_app.init_event_db()
        event = base_app.BarkEvent(event_id="persist-boot-1", timestamp_utc="UNSYNCED", bark_score=0.8)
        base_app.enqueue_event(event, received_epoch=1234.0)
        row = base_app.claim_next_event()
        assert row["status"] == "pending"
        base_app.mark_event_failed(row, RuntimeError("simulated transient error"))
        counts = base_app.queue_counts()
        assert counts.get("pending", 0) == 1
        # Simulate a process restart: DB remains durable and processing rows recover.
        with base_app.db_connect() as db:
            db.execute("UPDATE events SET status='processing' WHERE event_id=?", (event.event_id,))
        base_app.init_event_db()
        assert base_app.queue_counts().get("pending", 0) == 1
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_manifest_validator_rejects_duplicate_audio_content(tmp_path):
    audio_root = tmp_path / "audio"
    audio_root.mkdir()
    payload = b"same-audio-content"
    (audio_root / "a.wav").write_bytes(payload)
    (audio_root / "b.wav").write_bytes(payload)
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("path,label\na.wav,bark\nb.wav,non_bark\n", encoding="utf-8")
    result = run_script(AI_DIR / "validate_manifest.py", "--manifest", manifest,
                        "--audio-root", audio_root)
    assert result.returncode == 1
    assert "duplicate audio content" in result.stdout


def test_firmware_has_durable_outbox_unique_boot_ids_and_tls_verification():
    source = (PROJECT / "firmware/collar/src/main.cpp").read_text()
    config = (PROJECT / "firmware/collar/include/config.h").read_text()
    assert 'LittleFS.mkdir(OUTBOX_DIR)' in source
    assert 'persistEvent(String(id),body)' in source
    assert 'LittleFS.remove(path)' in source
    assert 'bootNonce=esp_random()' in source
    assert 'WiFiClientSecure' in source
    assert 'client.setCACert(BASE_CA_CERT)' in source
    assert 'setInsecure' not in source
    assert 'BASE_CA_CERT' in config


def test_base_station_has_concurrent_workers_graceful_drain_and_retention():
    source = (PROJECT / "base_station/app.py").read_text()
    assert 'ThreadPoolExecutor(max_workers=MAX_CAPTURE_WORKERS' in source
    assert 'Shutdown deadline reached' in source
    assert 'cleanup_media()' in source
    assert 'audio_sample_count > max_audio_samples' in source
    assert 'skew > FUTURE_CLOCK_TOLERANCE' in source and 'skew < -MEDIA_HISTORY_SECONDS' in source


def test_media_retention_zero_disables_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        base_app.CLIP_RETENTION_DAYS = 0
        base_app.MAX_CLIP_STORAGE_MB = 0
        base_app.CLIP_DIR.mkdir(parents=True, exist_ok=True)
        clip = base_app.CLIP_DIR / "retained.wav"
        clip.write_bytes(b"keep")
        base_app.cleanup_media()
        assert clip.is_file()
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_duplicate_event_id_with_different_payload_returns_conflict(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from fastapi import HTTPException
        base_app.init_event_db()
        first = base_app.BarkEvent(event_id="same-id", timestamp_utc="UNSYNCED", bark_score=0.2)
        changed = base_app.BarkEvent(event_id="same-id", timestamp_utc="UNSYNCED", bark_score=0.9)
        base_app.enqueue_event(first, received_epoch=1000)
        assert base_app.enqueue_event(first, received_epoch=1001)["duplicate"] is True
        with pytest.raises(HTTPException) as exc:
            base_app.enqueue_event(changed, received_epoch=1002)
        assert exc.value.status_code == 409
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_timestamp_policy_respects_media_history_and_small_future_skew(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        received = 1_800_000_000.0
        # A two-minute-old event is outside the configured ~45 second rolling history.
        old = datetime_from_epoch(received - 120)
        selected, source, skew = base_app.resolve_event_time(old, received)
        assert selected == received - 120
        assert source == "device_time_delayed_replay"
        # A timestamp ahead by more than the small future tolerance uses receive time.
        future = datetime_from_epoch(received + 10)
        selected, source, skew = base_app.resolve_event_time(future, received)
        assert selected == received
        assert source == "receive_time_future_clock_skew"
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def datetime_from_epoch(value):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def test_failed_event_can_be_manually_requeued(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from fastapi import HTTPException
        base_app.init_event_db()
        event = base_app.BarkEvent(event_id="retry-me", timestamp_utc="UNSYNCED", bark_score=0.8)
        base_app.enqueue_event(event)
        with base_app.db_connect() as db:
            db.execute("UPDATE events SET status='failed',attempts=5,last_error='terminal' WHERE event_id='retry-me'")
        result = base_app.retry_failed_event("retry-me")
        assert result["status"] == "pending"
        with base_app.db_connect() as db:
            row = db.execute("SELECT status,attempts,last_error FROM events WHERE event_id='retry-me'").fetchone()
        assert row["status"] == "pending" and row["attempts"] == 0 and row["last_error"] is None
        with pytest.raises(HTTPException) as exc:
            base_app.retry_failed_event("missing-event")
        assert exc.value.status_code == 404
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_event_history_retention_and_index_rotation(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "clips" / "events.sqlite3"))
    monkeypatch.setenv("EVENT_RETENTION_DAYS", "1")
    monkeypatch.setenv("EVENT_INDEX_MAX_MB", "1")
    sys.path.insert(0, str(PROJECT / "base_station"))
    try:
        import app as base_app
        from datetime import datetime, timedelta, timezone
        base_app.init_event_db()
        old_iso = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        with base_app.db_connect() as db:
            db.execute(
                """INSERT INTO events(event_id,payload,received_epoch,status,created_utc,updated_utc)
                   VALUES(?,?,?,?,?,?)""",
                ("old-terminal", "{}", 1.0, "processed", old_iso, old_iso),
            )
            db.execute(
                """INSERT INTO events(event_id,payload,received_epoch,status,created_utc,updated_utc)
                   VALUES(?,?,?,?,?,?)""",
                ("old-pending", "{}", 1.0, "pending", old_iso, old_iso),
            )
        old_record = base_app.CLIP_DIR / "old-terminal.event.json"
        old_record.write_text("{}", encoding="utf-8")
        os.utime(old_record, (1, 1))
        index = base_app.CLIP_DIR / "events.jsonl"
        index.write_text(
            json.dumps({"event_id": "old-index", "received_utc": old_iso}) + "\n" +
            (" " * (1024 * 1024 + 10)), encoding="utf-8"
        )
        base_app.cleanup_event_history()
        with base_app.db_connect() as db:
            statuses = {row["event_id"]: row["status"] for row in db.execute("SELECT event_id,status FROM events")}
        assert "old-terminal" not in statuses
        assert statuses["old-pending"] == "pending"
        assert not old_record.exists()
        assert (base_app.CLIP_DIR / "events.jsonl.1").exists()
        assert index.stat().st_size <= 1024 * 1024
        combined_index = index.read_text(encoding="utf-8") + (base_app.CLIP_DIR / "events.jsonl.1").read_text(encoding="utf-8")
        assert "old-index" not in combined_index
    finally:
        sys.path.remove(str(PROJECT / "base_station"))
        sys.modules.pop("app", None)


def test_firmware_outbox_recovery_filters_committed_json_and_counts_overflow():
    source = (PROJECT / "firmware/collar/src/main.cpp").read_text()
    assert 'name.endsWith(".json")' in source
    assert 'path.endsWith(".tmp")' in source
    assert 'quarantineOutboxFile(path,".corrupt")' in source
    assert 'outbox_overflow_count' in source
    assert 'eventPrefs.putUInt("outbox_drop",outboxOverflowCount)' in source
    assert 'eventPrefs.getUInt("outbox_drop",0)' in source
    assert 'code==409' in source and 'code==422' in source
    assert 'code==429' not in source  # rate limiting remains on retry/backoff path


def test_training_prefers_dog_level_and_never_falls_back_from_partial_dog_ids():
    sys.path.insert(0, str(AI_DIR))
    try:
        from train_model import choose_group_column
        dog_data = pd.DataFrame({
            "dog_id": ["d1", "d2", "d3", "d1", "d2", "d3"],
            "session_id": ["s1", "s2", "s3", "s4", "s5", "s6"],
        })
        column, groups = choose_group_column(dog_data)
        assert column == "dog_id"
        assert groups.nunique() == 3
        with pytest.raises(ValueError, match="fewer than three distinct dogs"):
            choose_group_column(pd.DataFrame({
                "dog_id": ["d1", "d2", "d1", "d2"],
                "session_id": ["s1", "s2", "s3", "s4"],
            }))
    finally:
        sys.path.remove(str(AI_DIR))
        sys.modules.pop("train_model", None)
        sys.modules.pop("features", None)
