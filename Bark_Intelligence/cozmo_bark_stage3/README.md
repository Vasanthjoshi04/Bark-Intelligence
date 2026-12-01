# Cozmo Bark Intelligence — Stage 3 prototype (v0.3.2)

This is a software prototype for an ESP32-S3 collar and Raspberry Pi base station. It contains collar firmware, event-triggered media capture, dataset preparation, an offline CNN training/export pipeline, prediction evaluation, and measurement templates.

## Verified implementation status

- **Collar detector:** DSP baseline using RMS energy, zero-crossing rate and consecutive-window persistence. It is not the trained CNN.
- **AI pipeline:** Offline log-Mel CNN training and INT8 TFLite export are implemented. Training requires labelled WAV/FLAC recordings and TensorFlow. The exported model is **not integrated into collar firmware**. Feature extraction uses the centre one-second window of each event-centred clip.
- **Base station event queue:** Event payloads are committed to SQLite before HTTP 202. Identical retries are acknowledged idempotently; reusing an event ID with changed content returns HTTP 409. Pending events survive process restarts. Terminal failures can be manually requeued with `POST /api/events/{event_id}/retry` (the `X-API-Key` header is required when `API_KEY` is configured); transient failures retry with exponential backoff.
- **Media capture:** Audio history is bounded by actual sample count and elapsed time. Overlapping events can wait for post-roll concurrently. Video capture remains best-effort. Rolling media buffers are still in RAM and are lost on Pi restart; a delayed collar replay is preserved as an event record but cannot recover historical media that was never retained.
- **Collar delivery:** Events are written atomically to a bounded LittleFS outbox before transmission. Only committed `.json` files are eligible for delivery; abandoned `.tmp` writes are removed at boot and malformed or permanently rejected payloads are quarantined so they cannot block valid events. The collar retries transient failures and deletes an item only after a 2xx acknowledgement. Event IDs combine the device MAC, a random boot nonce and a per-boot counter. Outbox-full drops increment a persistent NVS counter included in the next successfully queued event; a full outbox still means that the new event itself cannot be retained.
- **Transport security:** HTTPS with CA validation is supported and fails closed if `BASE_CA_CERT` is missing. Plain HTTP remains available only for a trusted isolated LAN; API keys sent over HTTP are not encrypted.
- **Storage:** Media retention is bounded by age and total size. Terminal SQLite event rows and `*.event.json` metadata default to 90-day retention; pending/processing events are never expired by this policy. The JSONL index prunes expired entries by server receive time and rotates at 10 MB, keeping one bounded archive. Event-ID deduplication history is therefore retained for the configured event-retention period. Set `EVENT_RETENTION_DAYS=0` or `EVENT_INDEX_MAX_MB=0` to disable the corresponding limit.
- **Dataset integrity:** Manifest validation and training reject duplicate file paths and duplicate file content (SHA256), reducing the risk of train/test leakage from copied recordings.
- **Measurements:** No hardware measurements or model metrics are supplied. CSV files are templates/raw-data schemas; do not represent them as test results.
- **Hardware:** GPIO mapping, microphone breakout wiring, I2S/PDM compatibility, sensor behavior and enclosure safety require physical validation.

## Repository layout

- `firmware/collar`: PlatformIO ESP32-S3 Arduino project
- `base_station`: FastAPI event receiver, SQLite durable queue and rolling audio/video capture
- `ai`: feature extraction, CNN training/export, evaluation and manifest validation
- `dataset`: label guide, manifest template and dataset assembly script
- `reports`: test report and measurement templates
- `tests`: automated software regression tests
- `scripts`: Raspberry Pi setup helper

## Requirements

- Python **3.10 or 3.11** recommended for the AI stack.
- Raspberry Pi OS with working ALSA/PortAudio input for live audio capture.
- PlatformIO Core with pinned `espressif32@6.10.0` platform for firmware project.
- Physical components and wiring listed in the design memo; example GPIOs are not universal.

## Base station setup

```bash
cd base_station
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set CLIP_DIR, EVENT_DB_PATH, AUDIO_DEVICE and a long random API_KEY.
python -c 'import sounddevice as sd; print(sd.query_devices())'
uvicorn app:app --host 0.0.0.0 --port 8000
```

- Health: `GET /health`
- Event receiver: `POST /api/events`
- The SQLite database defaults to `clips/events.sqlite3`. Back it up with the base station stopped, or use SQLite's online backup API; do not copy only the main DB file while WAL writes are active.
- A 202 response is returned only after the event payload is committed to SQLite. Event IDs are unique in the persistent database, so retries after server restarts are idempotent.
- The queue is bounded by `EVENT_QUEUE_MAXSIZE`. `MAX_CAPTURE_WORKERS` controls concurrent post-roll processing. Failed jobs retry up to `MAX_EVENT_ATTEMPTS`; after that their status is `failed` and is visible in `/health` under `event_status_counts`.
- Graceful shutdown waits up to `SHUTDOWN_TIMEOUT_SECONDS`. If the deadline expires, unprocessed jobs remain durable for the next start. Running capture tasks are interrupted after the deadline; media may be incomplete for those tasks.
- Audio buffers are bounded by actual sample count and elapsed time. Video and audio rolling buffers are in memory, so a Pi restart loses the media history, even though queued event metadata survives.
- A delayed collar replay retains its original event timestamp. Because its pre/post-roll media is no longer in the Pi's RAM buffer, the record will normally have null media paths rather than attaching unrelated current audio/video.
- Media retention is controlled by `CLIP_RETENTION_DAYS` and `MAX_CLIP_STORAGE_MB`. Set either to `0` to disable that limit. Event JSON metadata and terminal SQLite rows are managed separately by `EVENT_RETENTION_DAYS` and `EVENT_INDEX_MAX_MB`.
- Set `ENABLE_VIDEO=1` only when OpenCV and a working camera are available. Camera capture is best-effort.

## HTTPS setup (recommended)

For a LAN deployment, create a private CA and a server certificate whose Subject Alternative Name matches the hostname/IP used by the collar. Example (replace `raspberrypi.local` and the IP with your actual values):

```bash
openssl genrsa -out ca.key 4096
openssl req -x509 -new -nodes -key ca.key -sha256 -days 3650 \
  -out ca.crt -subj "/CN=Cozmo Local CA"
openssl genrsa -out server.key 2048
openssl req -new -key server.key -out server.csr \
  -subj "/CN=raspberrypi.local"
printf 'subjectAltName=DNS:raspberrypi.local,IP:192.168.1.50\nextendedKeyUsage=serverAuth\n' > server.ext
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 825 -sha256 -extfile server.ext
```

Run the API with TLS:

```bash
uvicorn app:app --host 0.0.0.0 --port 8000 \
  --ssl-certfile server.crt --ssl-keyfile server.key
```

Set `BASE_URL` in the collar's local `secrets.h` to the matching `https://` URL. Put the CA certificate PEM contents in `BASE_CA_CERT` as a C string with `\n` line endings. `secrets.h` is ignored by git and must never be included in the ZIP. The firmware validates the server certificate and refuses HTTPS if no CA is configured; it does not use an insecure TLS bypass.

For a temporary isolated bench LAN only, `BASE_URL="http://192.168.1.50:8000"` is supported. Do not expose that HTTP endpoint to the internet or send sensitive credentials over an untrusted network. Configure the same non-empty `API_KEY` on the Pi and collar.

## Collar firmware build

Copy `firmware/collar/include/secrets.example.h` to `secrets.h` and replace placeholders. Confirm TLS settings and the actual board pinout before building.

```bash
cd firmware/collar
pio run
pio run -t upload
pio device monitor -b 115200
```

The collar stores up to 100 pending JSON events in LittleFS `/outbox`. A file is removed only after a 2xx acknowledgement. Delivery retries use exponential backoff, capped at five minutes. If the outbox is full, firmware logs the condition and refuses to evict older unacknowledged events; the new event is not queued. Check free LittleFS partition space and inspect serial logs during testing.

The PlatformIO platform is pinned to `espressif32@6.10.0` to reduce toolchain drift. A successful build still does not prove microphone wiring or sensor behavior. Confirm the exact ESP32-S3 module, T5838 breakout pinout, BMI270 address and GNSS UART wiring.

## Dataset preparation

Create a populated `dataset/manifest.csv` using `dataset/manifest_template.csv` and `dataset/LABEL_GUIDE.md`.

Required columns: `path,label`. Recommended grouping and traceability columns: `dog_id,session_id,source,notes`. Labels must be `bark` or `non_bark`. Relative audio paths are resolved against the manifest directory for validation/training, or against the explicitly supplied `--audio-root` for dataset assembly.

```bash
python dataset/build_dataset.py --manifest dataset/manifest.csv \
  --audio-root dataset --output dataset_built
python ai/validate_manifest.py --manifest dataset/manifest.csv --audio-root dataset
```

The validator and trainer reject duplicate paths and duplicate content hashes, as well as missing files, unsupported extensions, invalid labels and unsafe relative paths. Hash-based duplicate detection does not detect acoustically identical recordings that were re-encoded or resampled; use careful session-level collection and grouping as well.

## Train and evaluate the offline model

Install AI dependencies in Python 3.10/3.11:

```bash
python -m pip install -r ai/requirements.txt
python ai/train_model.py --manifest dataset/manifest.csv \
  --audio-root dataset --output-dir ai/output
```

Training requires both classes and at least five clips per class. If `dog_id` is present, it must be complete and contain at least three distinct dogs; the trainer will not silently fall back to session IDs when dog IDs are partial or insufficient, because that could leak the same dog across partitions. If no `dog_id` column is supplied, complete `session_id` values can be used, and the output clearly labels the evaluation as session-held-out rather than dog-held-out. It creates group-separated train/validation/test partitions. If it cannot create valid partitions with both classes represented, it stops rather than falling back to clip-level random splitting.

The training script exports `keras_model.keras`, `bark_int8.tflite` and `holdout_metrics.json`. The exported model remains offline and is not deployed to the collar firmware.

## Automated software tests

From `cozmo_bark_stage3/`:

```bash
python -m pip install -r tests/requirements.txt
python -m pytest -q
```

The regression suite covers dataset validation/building, dog/session grouping, persistent event enqueue and payload-aware deduplication, failed-event retry, event-history retention/index rotation, clock skew against the media-history horizon, audio ring-buffer bounds, firmware outbox recovery/overflow reporting/TLS source contracts and base-station worker configuration. Tests do not compile PlatformIO firmware or validate physical sensors/media devices.

## Physical validation still required

Use `reports/measurement_template.md`. Measure held-out precision/recall, category-specific false positives, at least four hours of battery drain, GPS error against a known route, and home media capture coverage/clock offset. HDOP is not ground-truth GPS accuracy. Record only real failures and retest evidence.

Do not put an unvalidated prototype on a dog. Bench-test first, then conduct supervised short trials only after enclosure, temperature, battery and mechanical safety checks. Never charge a LiPo while worn.


## v0.3.2 operational changes

- Identical event retries return duplicate acknowledgement; changed payloads reusing an existing ID return HTTP 409.
- The timestamp policy uses a small future tolerance (`FUTURE_CLOCK_TOLERANCE_SECONDS`, default 2 seconds) and the actual rolling media-history horizon (`PRE + POST + 15` seconds) to distinguish usable recent events from delayed replays.
- Failed event rows can be retried manually:
  ```bash
  curl -X POST -H "X-API-Key: $API_KEY" \\
    http://raspberrypi.local:8000/api/events/EVENT_ID/retry
  ```
- Terminal event rows and `*.event.json` records expire after `EVENT_RETENTION_DAYS` (default 90). Pending and processing rows are retained. `events.jsonl` rotates at `EVENT_INDEX_MAX_MB` (default 10 MB), keeping one archive file.
- The firmware removes uncommitted `.tmp` files on startup, transmits only `.json` outbox entries, quarantines corrupt or terminally rejected files, and reports cumulative outbox overflow on subsequent event payloads.
- Dog-level model evaluation is enforced whenever a `dog_id` column is supplied. Session-level splitting is used only when dog IDs are not supplied.
- The video rolling buffer implementation is unchanged in this release, as requested. It remains RAM-backed and may use substantial memory at high resolution/frame rate.
