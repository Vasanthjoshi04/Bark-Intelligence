# Stage 3 — Test Report and Raw Measurement Record

**Physical validation status: NOT YET MEASURED ON PHYSICAL HARDWARE.**

**Software regression status for package v0.3.2: 27 automated tests passed in the packaging environment.** These are software checks only, not bark-detection performance measurements.

## Build and test identity

- Package version: `0.3.2`
- Firmware build/version: NOT RECORDED
- Wearable: ESP32-S3 DevKitC-1 (selected board; exact GPIO wiring still to be confirmed)
- Microphone: TDK T5838 breakout (confirm breakout pinout and PDM compatibility)
- IMU: BMI270
- GNSS: u-blox MAX-M10S
- Base station: Raspberry Pi 5, USB microphone, camera enabled optionally
- Test date / ambient temperature for physical test: NOT RECORDED

## Software checks performed

| Check | Result | Scope |
|---|---|---|
| ZIP archive integrity | Passed | Final archive reopened and tested |
| Python syntax compilation | Passed | Python sources under base_station, ai, dataset and tests |
| Shell syntax | Passed | Raspberry Pi setup script (`bash -n`) |
| Automated regression tests | 27 passed | Dataset integrity, payload-aware duplicate handling, manual retry, event retention/index rotation, media-history clock policy, restart recovery, audio buffer bounds, firmware outbox recovery/overflow source contracts and dog-level grouping |
| TensorFlow training/export | Not run | TensorFlow training is not part of the regression suite |
| PlatformIO firmware build | Not run | PlatformIO build toolchain not available in this environment |
| ESP32/PDM/IMU/GNSS bench test | Not run | Physical hardware unavailable |
| Pi live audio/video capture | Not run | Physical audio/camera devices unavailable |

## Physical results summary

| Measurement | Result | Status |
|---|---:|---|
| Labelled bark events | 0 verified event rows supplied | Pending data collection |
| Held-out precision / recall / F1 | Not available | Pending |
| Door slam false-positive rate | Not measured | Pending |
| Vacuum false-positive rate | Not measured | Pending |
| Human cough false-positive rate | Not measured | Pending |
| Child shouting false-positive rate | Not measured | Pending |
| TV false-positive rate | Not measured | Pending |
| Battery runtime (minimum 4 h test) | Not measured | Pending |
| GPS error against known route | Not measured | Pending |
| Audio/video capture success and clock offset | Not measured | Pending |
| Real failure/retest records | Not supplied | Pending |

## Raw measurement files

Fill these files with one row per observed trial/sample. Do not enter estimates as measurements.

- `raw_measurements/audio_event_trials.csv`
- `raw_measurements/battery_samples.csv`
- `raw_measurements/confounder_trials.csv`
- `raw_measurements/failure_log.csv`
- `raw_measurements/gps_route_points.csv`
- `raw_measurements/home_capture_trials.csv`

## Required calculations

- Precision = TP / (TP + FP)
- Recall = TP / (TP + FN)
- F1 = 2 × precision × recall / (precision + recall)
- Confounder false-positive rate = false triggers / total trials for that sound.
- Also report false alarms per hour over representative household audio.
- GPS error must be calculated from each device coordinate against a known reference coordinate/track. HDOP is a quality indicator, not measured position error.
- Battery runtime must come from a continuous run of at least four hours. Any extrapolated runtime must be labelled as an estimate and kept separate from observed duration.

## Minimum physical protocol

1. Collect and label at least 100 bark events plus diverse non-bark/hard-negative clips.
2. Split train/test by dog or recording session; do not randomly split adjacent windows from the same recording.
3. Record each confounder trial individually and report numerator/denominator.
4. Run the collar continuously for at least four hours; log voltage/current/temperature and radio/GNSS duty cycle.
5. Walk a known route with reference points/track and calculate coordinate error.
6. Exercise home capture with known event times; measure pre/post-roll and collar-to-Pi clock offset.
7. Log actual failures only if they occur; record reproduction, change and retest evidence. Do not manufacture failures to satisfy a count.

## Remaining implementation and validation caveats

- The collar uses a DSP threshold baseline (RMS/zero-crossing), not the trained CNN.
- The AI folder trains/exports a quantized TFLite model, but TFLite Micro inference is not integrated into ESP32 firmware.
- Feature extraction uses the centre one-second segment of each event-centred audio file. Longer clips are not scanned across all windows; curate/trim clips and centre the event before training.
- PlatformIO firmware compilation has not been run; compile against the pinned platform and verify board-specific APIs.
- Pin mapping, microphone PDM behavior, BMI270 API/address, GNSS wiring, clock synchronization, network recovery and physical safety require bench and supervised validation.
- The base-station event payload queue is durable in SQLite, but rolling audio/video buffers are in memory. A Pi restart preserves event payloads but loses recent media history.
- The collar's LittleFS outbox retries and replays events until a 2xx acknowledgement. It is limited to 100 committed JSON events; if full, a newly detected event cannot be queued and older pending events are not evicted. A persistent overflow counter is reported on later event payloads. Corrupt and permanently rejected items are quarantined for diagnostics.
- HTTPS requires a correctly provisioned server certificate and CA bundle in the collar's local `secrets.h`. Plain HTTP is suitable only for an isolated trusted LAN.
- Local media is not encrypted at rest. Configurable age/size retention is implemented; event metadata and the SQLite database are retained separately.


"All tests passed" refers only to the included automated software regression tests. It does not mean firmware compilation, hardware operation or bark-recognition performance has been demonstrated.

\n- Terminal SQLite event rows and event metadata are retained for 90 days by default; pending/processing rows are not expired. The JSONL index rotates at 10 MB, retaining one archive.\n- Training enforces dog-level splits when dog IDs are supplied; session-level splits are used only when dog IDs are absent.\n- The video rolling-buffer memory implementation is unchanged in v0.3.2 per requested scope.\n