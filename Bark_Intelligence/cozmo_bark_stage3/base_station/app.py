#!/usr/bin/env python3
"""Durable event receiver and event-triggered media capture for the Cozmo prototype."""
import json
import logging
import math
import os
import queue
import re
import sqlite3
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
LOG = logging.getLogger("cozmo.base_station")

CLIP_DIR = Path(os.getenv("CLIP_DIR", "./clips")).expanduser()
SR = int(os.getenv("SAMPLE_RATE", "16000"))
CHANNELS = int(os.getenv("CHANNELS", "1"))
BLOCKSIZE = int(os.getenv("AUDIO_BLOCKSIZE", "1024"))
PRE = float(os.getenv("PRE_ROLL_SECONDS", "10"))
POST = float(os.getenv("POST_ROLL_SECONDS", "20"))
VIDEO_ON = os.getenv("ENABLE_VIDEO", "0").strip() == "1"
VIDEO_DEVICE = int(os.getenv("VIDEO_DEVICE", "0"))
VIDEO_FPS = int(os.getenv("VIDEO_FPS", "15"))
VIDEO_W = int(os.getenv("VIDEO_WIDTH", "1280"))
VIDEO_H = int(os.getenv("VIDEO_HEIGHT", "720"))
API_KEY = os.getenv("API_KEY", "").strip()
QUEUE_MAXSIZE = int(os.getenv("EVENT_QUEUE_MAXSIZE", "100"))
MAX_SEEN_EVENTS = int(os.getenv("MAX_SEEN_EVENTS", "10000"))  # retained for backwards-compatible config
MAX_CAPTURE_WORKERS = int(os.getenv("MAX_CAPTURE_WORKERS", "4"))
MAX_EVENT_ATTEMPTS = int(os.getenv("MAX_EVENT_ATTEMPTS", "5"))
# Only small future clock error is tolerated. Past events are considered eligible
# for live media only while they can still fit inside the rolling media history.
FUTURE_CLOCK_TOLERANCE = float(os.getenv("FUTURE_CLOCK_TOLERANCE_SECONDS", "2"))
EVENT_RETENTION_DAYS = int(os.getenv("EVENT_RETENTION_DAYS", "90"))
EVENT_INDEX_MAX_MB = int(os.getenv("EVENT_INDEX_MAX_MB", "10"))
SHUTDOWN_TIMEOUT = float(os.getenv("SHUTDOWN_TIMEOUT_SECONDS", "35"))
CLIP_RETENTION_DAYS = int(os.getenv("CLIP_RETENTION_DAYS", "30"))
MAX_CLIP_STORAGE_MB = int(os.getenv("MAX_CLIP_STORAGE_MB", "2048"))
DB_PATH = Path(os.getenv("EVENT_DB_PATH", str(CLIP_DIR / "events.sqlite3"))).expanduser()

if SR <= 0 or CHANNELS <= 0 or BLOCKSIZE <= 0:
    raise RuntimeError("SAMPLE_RATE, CHANNELS and AUDIO_BLOCKSIZE must be positive")
if PRE < 0 or POST < 0 or QUEUE_MAXSIZE <= 0 or MAX_SEEN_EVENTS <= 0:
    raise RuntimeError("Pre/post-roll and queue/cache settings are invalid")
if MAX_CAPTURE_WORKERS <= 0 or MAX_EVENT_ATTEMPTS <= 0 or FUTURE_CLOCK_TOLERANCE < 0:
    raise RuntimeError("Worker, retry and clock-skew settings are invalid")
if EVENT_RETENTION_DAYS < 0 or EVENT_INDEX_MAX_MB < 0:
    raise RuntimeError("Event retention settings must be non-negative")
if SHUTDOWN_TIMEOUT < 0 or CLIP_RETENTION_DAYS < 0 or MAX_CLIP_STORAGE_MB < 0:
    raise RuntimeError("Shutdown and retention settings must be non-negative")
if VIDEO_FPS <= 0 or VIDEO_W <= 0 or VIDEO_H <= 0:
    raise RuntimeError("Video FPS and frame dimensions must be positive")

CLIP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# Audio history is bounded by actual samples, not callback count. This handles
# backends that deliver variable-sized callback blocks.
audio_lock = threading.Lock()
audio_chunks = deque()
audio_times = deque()
audio_sample_count = 0
max_audio_samples = int(math.ceil((PRE + POST + 15) * SR))
video_lock = threading.Lock()
jsonl_lock = threading.Lock()
video_frames = deque()
max_video_seconds = PRE + POST + 15
MEDIA_HISTORY_SECONDS = PRE + POST + 15

state_lock = threading.Lock()
stop_event = threading.Event()          # interrupts capture waits only on forced shutdown
_dispatcher_stop = threading.Event()
_accepting_events = False
_worker_thread = None
_camera_thread = None
_executor = None
_futures = set()
_futures_lock = threading.Lock()
stream = None
camera = None
_last_cleanup = 0.0


class BarkEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
    device_id: str = Field(default="unknown", max_length=128)
    timestamp_utc: str = Field(min_length=1, max_length=64)
    uptime_ms: Optional[int] = Field(default=None, ge=0)
    bark_score: float = Field(ge=0, le=1)
    detector: str = Field(default="unknown", max_length=64)
    motion_state: str = Field(default="unknown", max_length=64)
    accel_rms_g: Optional[float] = Field(default=None, ge=0, le=100)
    gps_valid: bool = False
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    gps_hdop: Optional[float] = Field(default=None, ge=0)
    gps_fix_age_ms: Optional[int] = Field(default=None, ge=0)
    satellites: Optional[int] = Field(default=None, ge=0, le=100)
    outbox_overflow_count: Optional[int] = Field(default=None, ge=0)

    @field_validator("bark_score", "accel_rms_g", "latitude", "longitude", "gps_hdop")
    @classmethod
    def validate_finite_numbers(cls, value):
        if value is not None and not math.isfinite(value):
            raise ValueError("numeric telemetry values must be finite")
        return value

    @model_validator(mode="after")
    def validate_gps_consistency(self):
        if self.gps_valid:
            if self.latitude is None or self.longitude is None or self.satellites is None:
                raise ValueError("gps_valid=true requires latitude, longitude and satellites")
        elif any(value is not None for value in (
            self.latitude, self.longitude, self.gps_hdop,
            self.gps_fix_age_ms, self.satellites,
        )):
            raise ValueError("GPS telemetry fields must be null when gps_valid=false")
        return self

    @field_validator("event_id")
    @classmethod
    def validate_event_id(cls, value):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError("event_id may contain only letters, numbers, dot, underscore and hyphen")
        return value

    @field_validator("timestamp_utc")
    @classmethod
    def validate_timestamp(cls, value):
        if value == "UNSYNCED":
            return value
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp_utc must be ISO-8601 or UNSYNCED") from exc
        if parsed.tzinfo is None:
            raise ValueError("timestamp_utc must include a timezone offset")
        return value


@contextmanager
def db_connect():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA synchronous=FULL")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_event_db():
    with db_connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            received_epoch REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt REAL NOT NULL DEFAULT 0,
            last_error TEXT,
            created_utc TEXT NOT NULL,
            updated_utc TEXT NOT NULL
        )""")
        # A process crash may leave rows in processing. They are safe to retry;
        # output artifacts are written atomically and keyed by the stable event ID.
        db.execute("UPDATE events SET status='pending', next_attempt=0, updated_utc=? WHERE status='processing'",
                   (datetime.now(timezone.utc).isoformat(),))


def queue_counts():
    with db_connect() as db:
        rows = db.execute("SELECT status, COUNT(*) AS n FROM events GROUP BY status").fetchall()
    return {row["status"]: row["n"] for row in rows}


def pending_count():
    counts = queue_counts()
    return counts.get("pending", 0) + counts.get("processing", 0)


def enqueue_event(event: BarkEvent, received_epoch: Optional[float] = None):
    received_epoch = time.time() if received_epoch is None else received_epoch
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = event.model_dump_json()
    with db_connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT status,payload FROM events WHERE event_id=?", (event.event_id,)).fetchone()
        if existing:
            # A retry must be byte-semantically equivalent to the original event.
            # Reusing an ID for different telemetry is a producer bug, not a duplicate.
            try:
                same_payload = json.loads(existing["payload"]) == json.loads(payload)
            except (TypeError, json.JSONDecodeError):
                same_payload = existing["payload"] == payload
            if not same_payload:
                raise HTTPException(status_code=409,
                                    detail="event_id already exists with a different payload")
            return {"accepted": True, "duplicate": True, "event_id": event.event_id,
                    "status": existing["status"]}
        count = db.execute("SELECT COUNT(*) FROM events WHERE status IN ('pending','processing')").fetchone()[0]
        if count >= QUEUE_MAXSIZE:
            raise HTTPException(status_code=503, detail="Event queue is full; retry later")
        db.execute("""INSERT INTO events(event_id,payload,received_epoch,status,created_utc,updated_utc)
                      VALUES(?,?,?,'pending',?,?)""",
                   (event.event_id, payload, received_epoch, now_iso, now_iso))
    return {"accepted": True, "duplicate": False, "event_id": event.event_id, "status": "pending"}


def claim_next_event():
    now = time.time()
    with db_connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM events WHERE status='pending' AND next_attempt<=? ORDER BY created_utc LIMIT 1",
                         (now,)).fetchone()
        if row is None:
            return None
        changed = db.execute("UPDATE events SET status='processing', updated_utc=? WHERE event_id=? AND status='pending'",
                             (datetime.now(timezone.utc).isoformat(), row["event_id"])).rowcount
        if not changed:
            return None
        return dict(row)


def mark_event_processed(event_id):
    with db_connect() as db:
        db.execute("UPDATE events SET status='processed',last_error=NULL,updated_utc=? WHERE event_id=?",
                   (datetime.now(timezone.utc).isoformat(), event_id))


def mark_event_failed(row, exc):
    attempts = int(row["attempts"]) + 1
    status = "failed" if attempts >= MAX_EVENT_ATTEMPTS else "pending"
    delay = min(300, 2 ** min(attempts, 8))
    with db_connect() as db:
        db.execute("""UPDATE events SET status=?,attempts=?,next_attempt=?,last_error=?,updated_utc=?
                      WHERE event_id=?""",
                   (status, attempts, time.time() + delay, str(exc)[:1000],
                    datetime.now(timezone.utc).isoformat(), row["event_id"]))
    LOG.error("Event %s failed (attempt %s/%s): %s", row["event_id"], attempts,
              MAX_EVENT_ATTEMPTS, exc)


def resolve_event_time(timestamp_utc: str, received_epoch: float):
    """Return (selected epoch, source, signed clock skew seconds)."""
    if timestamp_utc == "UNSYNCED":
        return received_epoch, "receive_time_unsynced", None
    try:
        parsed = datetime.fromisoformat(timestamp_utc.replace("Z", "+00:00"))
        epoch = parsed.timestamp()
        skew = epoch - received_epoch
        if skew > FUTURE_CLOCK_TOLERANCE:
            LOG.warning("Device clock is %.1fs ahead; anchoring media to receive time", skew)
            return received_epoch, "receive_time_future_clock_skew", skew
        if skew < -MEDIA_HISTORY_SECONDS:
            # Beyond the rolling buffer horizon this is a replay. Preserve the
            # original timestamp for audit, but never attach current unrelated media.
            LOG.warning("Delayed event is %.1fs old, beyond %.1fs media history; preserving device time",
                        -skew, MEDIA_HISTORY_SECONDS)
            return epoch, "device_time_delayed_replay", skew
        return epoch, "device_time_within_media_history", skew
    except (ValueError, TypeError, OverflowError, OSError):
        return received_epoch, "receive_time_invalid", None


def event_epoch(timestamp_utc: str, received_epoch: float) -> float:
    """Compatibility helper returning the selected media timestamp."""
    return resolve_event_time(timestamp_utc, received_epoch)[0]


def audio_callback(indata, frames, time_info, status):
    global audio_sample_count
    if status:
        LOG.warning("Audio callback status: %s", status)
    chunk = np.asarray(indata, dtype=np.float32).copy()
    captured_at = time.time()
    with audio_lock:
        audio_chunks.append(chunk)
        audio_times.append(captured_at)
        audio_sample_count += int(chunk.shape[0])
        cutoff = captured_at - max_audio_samples / SR
        while audio_times and (audio_times[0] < cutoff or audio_sample_count > max_audio_samples):
            old = audio_chunks.popleft()
            audio_times.popleft()
            audio_sample_count -= int(old.shape[0])


def camera_loop():
    global camera
    try:
        import cv2
        camera = cv2.VideoCapture(VIDEO_DEVICE)
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, VIDEO_W)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, VIDEO_H)
        camera.set(cv2.CAP_PROP_FPS, VIDEO_FPS)
        if not camera.isOpened():
            LOG.error("Camera device %s could not be opened", VIDEO_DEVICE)
            return
        while not stop_event.is_set():
            ok, frame = camera.read()
            if ok:
                stamp = time.time()
                with video_lock:
                    video_frames.append((stamp, frame.copy()))
                    cutoff = stamp - max_video_seconds
                    while video_frames and video_frames[0][0] < cutoff:
                        video_frames.popleft()
            else:
                time.sleep(0.1)
    except Exception:
        LOG.exception("Camera capture loop failed")
    finally:
        if camera is not None:
            camera.release()
            camera = None


def write_video_clip(event_epoch_seconds: float, event_id: str):
    if not VIDEO_ON:
        return None
    try:
        import cv2
        with video_lock:
            frames = [(stamp, frame.copy()) for stamp, frame in video_frames
                      if event_epoch_seconds - PRE <= stamp <= event_epoch_seconds + POST]
        if not frames:
            return None
        frames.sort(key=lambda item: item[0])
        height, width = frames[0][1].shape[:2]
        final_path = CLIP_DIR / f"{event_id}.mp4"
        temp_path = CLIP_DIR / f"{event_id}.tmp.mp4"
        writer = cv2.VideoWriter(str(temp_path), cv2.VideoWriter_fourcc(*"mp4v"), VIDEO_FPS, (width, height))
        if not writer.isOpened():
            LOG.error("Could not open video writer for %s", temp_path)
            return None
        try:
            for _, frame in frames:
                if frame.shape[:2] == (height, width):
                    writer.write(frame)
        finally:
            writer.release()
        os.replace(temp_path, final_path)
        return str(final_path)
    except Exception:
        LOG.exception("Video clip creation failed for event %s", event_id)
        return None


def _jsonl_has_event(event_id):
    # Search active index and its single bounded archive during recovery.
    for index_path in (CLIP_DIR / "events.jsonl", CLIP_DIR / "events.jsonl.1"):
        if not index_path.exists():
            continue
        try:
            with index_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        if json.loads(line).get("event_id") == event_id:
                            return True
                    except json.JSONDecodeError:
                        continue
        except OSError:
            LOG.exception("Could not inspect event index %s", index_path)
    return False


def save_event(event: BarkEvent, received_epoch: Optional[float] = None):
    received_epoch = time.time() if received_epoch is None else received_epoch
    event_time, time_source, clock_skew = resolve_event_time(event.timestamp_utc, received_epoch)
    record_path = CLIP_DIR / f"{event.event_id}.event.json"
    index_path = CLIP_DIR / "events.jsonl"

    # If the process died after atomically writing the event record but before
    # marking the DB row processed, finish indexing without recapturing media.
    if record_path.is_file():
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if not _jsonl_has_event(event.event_id):
            with index_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, allow_nan=False) + "\n")
        return record

    remaining_post_roll = max(0.0, event_time + POST - time.time())
    if remaining_post_roll and not stop_event.is_set():
        stop_event.wait(remaining_post_roll)

    with audio_lock:
        selected = [chunk.copy() for stamp, chunk in zip(audio_times, audio_chunks)
                    if event_time - PRE <= stamp <= event_time + POST]
    audio_path = None
    if selected:
        final_audio = CLIP_DIR / f"{event.event_id}.wav"
        temp_audio = CLIP_DIR / f"{event.event_id}.tmp.wav"
        sf.write(str(temp_audio), np.concatenate(selected, axis=0), SR)
        os.replace(temp_audio, final_audio)
        audio_path = str(final_audio)
    else:
        LOG.warning("No audio samples available for event %s", event.event_id)
        (CLIP_DIR / f"{event.event_id}.wav").unlink(missing_ok=True)

    video_path = write_video_clip(event_time, event.event_id)
    if video_path is None:
        (CLIP_DIR / f"{event.event_id}.mp4").unlink(missing_ok=True)
    record = event.model_dump()
    record.update({
        "received_utc": datetime.fromtimestamp(received_epoch, timezone.utc).isoformat(),
        "event_time_used_utc": datetime.fromtimestamp(event_time, timezone.utc).isoformat(),
        "event_time_source": time_source,
        "device_clock_skew_seconds": clock_skew,
        "audio_path": audio_path,
        "video_path": video_path,
        "clip_window_seconds": {"pre": PRE, "post": POST},
        "audio_chunks_saved": len(selected),
        "audio_samples_saved": int(sum(chunk.shape[0] for chunk in selected)),
    })
    temp_record = record_path.with_suffix(".tmp")
    temp_record.write_text(json.dumps(record, allow_nan=False), encoding="utf-8")
    os.replace(temp_record, record_path)
    with jsonl_lock:
        if not _jsonl_has_event(event.event_id):
            with index_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, allow_nan=False) + "\n")
    LOG.info("Saved event %s (audio=%s, video=%s)", event.event_id, audio_path, video_path)
    return record


def process_event_row(row):
    try:
        event = BarkEvent.model_validate_json(row["payload"])
        save_event(event, float(row["received_epoch"]))
        mark_event_processed(row["event_id"])
    except Exception as exc:
        mark_event_failed(row, exc)


def _future_done(future):
    with _futures_lock:
        _futures.discard(future)


def worker_loop():
    global _last_cleanup
    while not _dispatcher_stop.is_set():
        dispatched = False
        while True:
            with _futures_lock:
                active = len(_futures)
            if active >= MAX_CAPTURE_WORKERS:
                break
            row = claim_next_event()
            if row is None:
                break
            future = _executor.submit(process_event_row, row)
            with _futures_lock:
                _futures.add(future)
            future.add_done_callback(_future_done)
            dispatched = True
        if time.time() - _last_cleanup > 3600:
            try:
                cleanup_media()
                cleanup_event_history()
            except Exception:
                LOG.exception("Media/event retention cleanup failed")
            _last_cleanup = time.time()
        if not dispatched:
            time.sleep(0.15)


def cleanup_media():
    """Apply age and total-size limits to media clips; retain event metadata and DB."""
    media = [p for pattern in ("*.wav", "*.mp4") for p in CLIP_DIR.glob(pattern) if p.is_file()]
    now = time.time()
    # Remove abandoned atomic-write temporaries left by abrupt power loss.
    for temp_path in CLIP_DIR.glob("*.tmp*"):
        try:
            if temp_path.is_file() and temp_path.stat().st_mtime < now - 86400:
                temp_path.unlink(missing_ok=True)
        except OSError:
            LOG.warning("Could not remove stale temporary file %s", temp_path)
    if CLIP_RETENTION_DAYS > 0:
        cutoff = now - CLIP_RETENTION_DAYS * 86400
        for path in media:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
    media = sorted((p for p in media if p.exists()), key=lambda p: p.stat().st_mtime)
    if MAX_CLIP_STORAGE_MB > 0:
        max_bytes = MAX_CLIP_STORAGE_MB * 1024 * 1024
        total = sum(p.stat().st_size for p in media)
        for path in media:
            if total <= max_bytes:
                break
            size = path.stat().st_size
            path.unlink(missing_ok=True)
            total -= size


def cleanup_event_history():
    """Bound terminal event metadata and the append-only JSONL index."""
    cutoff_epoch = None
    if EVENT_RETENTION_DAYS > 0:
        cutoff_epoch = time.time() - EVENT_RETENTION_DAYS * 86400
        cutoff_iso = datetime.fromtimestamp(cutoff_epoch, timezone.utc).isoformat()
        with db_connect() as db:
            deleted = db.execute(
                "DELETE FROM events WHERE status IN ('processed','failed') AND updated_utc < ?",
                (cutoff_iso,),
            ).rowcount
        if deleted:
            LOG.info("Expired %s terminal event rows older than %s days", deleted, EVENT_RETENTION_DAYS)
        for path in CLIP_DIR.glob("*.event.json"):
            try:
                if path.stat().st_mtime < cutoff_epoch:
                    path.unlink(missing_ok=True)
            except OSError:
                LOG.warning("Could not expire event metadata %s", path)

    index_path = CLIP_DIR / "events.jsonl"
    archive_path = CLIP_DIR / "events.jsonl.1"
    with jsonl_lock:
        # Prune old index entries by server receive time, preserving malformed
        # lines for diagnostics rather than silently deleting unparseable data.
        if cutoff_epoch is not None:
            for source_path in (index_path, archive_path):
                if not source_path.is_file():
                    continue
                temp_path = source_path.with_name(source_path.name + ".prune.tmp")
                try:
                    with source_path.open("r", encoding="utf-8") as source, temp_path.open(
                        "w", encoding="utf-8"
                    ) as target:
                        for line in source:
                            keep = True
                            try:
                                record = json.loads(line)
                                received = record.get("received_utc")
                                if received:
                                    parsed = datetime.fromisoformat(str(received).replace("Z", "+00:00"))
                                    keep = parsed.timestamp() >= cutoff_epoch
                            except (json.JSONDecodeError, ValueError, TypeError, OverflowError, OSError):
                                keep = True
                            if keep:
                                target.write(line)
                    os.replace(temp_path, source_path)
                except OSError:
                    temp_path.unlink(missing_ok=True)
                    LOG.exception("Could not prune event index %s", source_path)

        if EVENT_INDEX_MAX_MB > 0 and index_path.is_file():
            limit = EVENT_INDEX_MAX_MB * 1024 * 1024
            try:
                if index_path.stat().st_size > limit:
                    temp_path = CLIP_DIR / "events.jsonl.rotate.tmp"
                    # Keep only the newest bounded tail, even if one line is oversized.
                    with index_path.open("rb") as source:
                        source.seek(max(0, index_path.stat().st_size - limit))
                        if source.tell():
                            source.readline()  # discard a partial first line
                        tail = source.read()
                    temp_path.write_bytes(tail)
                    os.replace(index_path, archive_path)
                    os.replace(temp_path, index_path)
                    LOG.info("Rotated event index at %s bytes", limit)
            except OSError:
                LOG.exception("Could not rotate event index")


def check_api_key(provided: Optional[str]):
    if API_KEY and provided != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def start_services():
    global stream, _worker_thread, _camera_thread, _executor, _accepting_events
    init_event_db()
    stop_event.clear()
    _dispatcher_stop.clear()
    _accepting_events = True
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise RuntimeError("sounddevice is required on the base station; install base_station/requirements.txt") from exc
    device_value = os.getenv("AUDIO_DEVICE", "").strip()
    device = int(device_value) if device_value else None
    stream = sd.InputStream(device=device, samplerate=SR, channels=CHANNELS, dtype="float32",
                            blocksize=BLOCKSIZE, callback=audio_callback)
    stream.start()
    _executor = ThreadPoolExecutor(max_workers=MAX_CAPTURE_WORKERS, thread_name_prefix="event-capture")
    _worker_thread = threading.Thread(target=worker_loop, name="event-dispatcher", daemon=True)
    _worker_thread.start()
    if VIDEO_ON:
        _camera_thread = threading.Thread(target=camera_loop, name="camera-capture", daemon=True)
        _camera_thread.start()
    if not API_KEY:
        LOG.warning("API_KEY is unset. Event endpoint is unauthenticated; use only on a trusted isolated LAN.")


def stop_services():
    global stream, _accepting_events
    _accepting_events = False
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT
    # Keep the dispatcher and capture threads alive while accepted work drains.
    while time.monotonic() < deadline:
        with _futures_lock:
            active = len(_futures)
        if pending_count() == 0 and active == 0:
            break
        time.sleep(0.1)
    remaining = pending_count()
    if remaining:
        LOG.warning("Shutdown deadline reached with %s queued/processing events; they remain durable for restart", remaining)
    _dispatcher_stop.set()
    if _worker_thread and _worker_thread.is_alive():
        _worker_thread.join(timeout=2)
    if remaining:
        # Interrupt only after the graceful-drain window has expired.
        stop_event.set()
    if stream is not None:
        stream.stop()
        stream.close()
        stream = None
    if camera is not None:
        camera.release()
    if _executor is not None:
        _executor.shutdown(wait=True, cancel_futures=False)
        _executor = None
    if _camera_thread and _camera_thread.is_alive():
        _camera_thread.join(timeout=2)
    stop_event.set()


@asynccontextmanager
async def lifespan(application):
    start_services()
    try:
        yield
    finally:
        stop_services()


app = FastAPI(title="Cozmo Bark Base Station", version="0.3.1", lifespan=lifespan)


@app.get("/health")
def health():
    with audio_lock:
        buffered_chunks = len(audio_chunks)
        buffered_samples = audio_sample_count
    counts = queue_counts()
    return {
        "status": "ok", "audio_chunks_buffered": buffered_chunks,
        "audio_seconds_buffered": round(buffered_samples / SR, 2),
        "event_queue_depth": counts.get("pending", 0) + counts.get("processing", 0),
        "event_status_counts": counts, "capture_workers": MAX_CAPTURE_WORKERS,
        "video_enabled": VIDEO_ON, "api_key_required": bool(API_KEY),
        "accepting_events": _accepting_events,
    }


@app.post("/api/events", status_code=202)
def receive_event(event: BarkEvent, x_api_key: Optional[str] = Header(default=None)):
    check_api_key(x_api_key)
    if not _accepting_events and _worker_thread is not None:
        raise HTTPException(status_code=503, detail="Base station is shutting down")
    return enqueue_event(event)


@app.post("/api/events/{event_id}/retry")
def retry_failed_event(event_id: str, x_api_key: Optional[str] = Header(default=None)):
    """Manually requeue a terminally failed event without changing its payload."""
    check_api_key(x_api_key)
    with db_connect() as db:
        changed = db.execute(
            """UPDATE events SET status='pending',attempts=0,next_attempt=0,last_error=NULL,updated_utc=?
               WHERE event_id=? AND status='failed'""",
            (datetime.now(timezone.utc).isoformat(), event_id),
        ).rowcount
    if not changed:
        with db_connect() as db:
            exists = db.execute("SELECT status FROM events WHERE event_id=?", (event_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Event not found")
        raise HTTPException(status_code=409, detail=f"Event is {exists['status']}, not failed")
    return {"accepted": True, "event_id": event_id, "status": "pending"}
