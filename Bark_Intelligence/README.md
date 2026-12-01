# Cozmo AI — Bark Intelligence Collar (combined project)

**Project package version: 0.3.2**

This ZIP consolidates the Stage 1 research note, Stage 2 architecture/design memo and Stage 3 prototype software.

## Contents

- `RESEARCH_NOTE.md` — research note
- `DESIGN_MEMO.md` — system architecture and design decisions
- `architecture_diagram.png` — architecture illustration
- `cozmo_bark_stage3/firmware/collar/` — ESP32-S3 PlatformIO firmware
- `cozmo_bark_stage3/base_station/` — Raspberry Pi FastAPI receiver, SQLite durable queue and media capture
- `cozmo_bark_stage3/ai/` — feature extraction, CNN training/export, evaluation
- `cozmo_bark_stage3/dataset/` — label guide, manifest template and dataset builder
- `cozmo_bark_stage3/reports/` — test report and raw measurement schemas
- `cozmo_bark_stage3/tests/` — automated software regression tests
- `cozmo_bark_stage3/scripts/` — Raspberry Pi setup helper
- `CHANGELOG.md` — release changes
- `VERIFICATION.md` — checks performed and remaining validation
- `SHA256SUMS.txt` — SHA256 hashes for packaged files

## v0.3.2 highlights

- Durable collar-side LittleFS outbox with acknowledged delivery, retry/backoff and unique boot-scoped event IDs.
- Persistent SQLite event inbox on the Raspberry Pi, duplicate suppression across restarts and bounded concurrent processing.
- Graceful queue draining with a bounded shutdown deadline; unprocessed database jobs recover on next start.
- Payload-aware event idempotency (HTTP 409 for conflicting duplicate IDs), plus media-history-aware timestamp handling.
- Audio ring buffer bounded by actual samples, plus media retention limits.
- HTTPS with CA certificate validation; plain HTTP is explicitly limited to an isolated trusted LAN.
- Duplicate audio-content detection and strict dog-level dataset splits when dog IDs are provided.
- Recoverable firmware outbox writes, corrupt/terminal payload quarantine and persistent outbox-overflow reporting.
- Manual retry for terminally failed server events, 90-day terminal metadata retention and bounded JSONL index rotation.

## Important status and limitations

This remains an engineering prototype, not a finished or hardware-validated product.

- Collar detection is a DSP threshold baseline; the trained CNN is not integrated into firmware.
- The base station's rolling audio/video buffers are in-memory and are lost on Raspberry Pi restart. The event queue and event payload metadata are durable, but old media cannot be reconstructed after a restart.
- The collar outbox is bounded to 100 committed events. When full, it does not evict older pending events; the dropped-event count is persisted and reported on later events.
- HTTPS requires a server certificate and matching CA certificate in the collar's local `secrets.h`. HTTP is supported only for an isolated LAN.
- GPIO mapping and exact microphone/IMU/GNSS compatibility must be confirmed on physical hardware.
- No real precision/recall, false-positive rates, battery runtime, GPS error or home-capture results are included. Raw CSV files are empty schemas.
- Software tests do not certify firmware compilation or hardware operation.

## Quick start

1. Read `RESEARCH_NOTE.md` and `DESIGN_MEMO.md`.
2. Read `cozmo_bark_stage3/README.md` for setup, TLS and operating instructions.
3. Confirm exact board, breakout pinouts and GPIO wiring before compiling/flashing.
4. Configure Pi `.env`, including a strong `API_KEY` and persistent `EVENT_DB_PATH`.
5. Configure collar `secrets.h` with matching API key, `BASE_URL` and (for HTTPS) trusted `BASE_CA_CERT`.
6. Run automated software tests, then compile firmware with PlatformIO.
7. Create a real labelled dataset and run model evaluation only after collecting recordings.
8. Record physical measurements in `reports/raw_measurements/` and update the test report.

Do not put an unvalidated prototype on a dog. Bench-test first; perform supervised trials only after enclosure, temperature, battery and mechanical safety checks. Never charge the LiPo while worn.


## v0.3.2 update
This release hardens payload-aware idempotency, event timestamp/media-window matching, firmware outbox recovery and overflow telemetry, event-history retention, manual retry of terminal failures, and dog-level dataset partitioning. The video rolling-buffer memory implementation is intentionally unchanged per scope.

