# COZMO AI — Stage 2 Design Memo
**Reference dog:** 40 kg Golden Retriever, Dubai

## Design decision
Hybrid edge system: collar performs bark detection locally and logs timestamp, motion and outdoor GNSS. A mains-powered home base station maintains short rolling audio/video buffers and saves clips around collar events. Compact event packets travel over Wi-Fi when home (BLE for pairing/status); no continuous raw audio streaming. Offline detection; cloud optional for backup/analysis only.

## Architecture
Target architecture: collar (T5838 mic → ESP32-S3 int8 bark model; BMI270 motion; MAX-M10S GNSS) → Wi-Fi/BLE event packet → Raspberry Pi 5 base station (rolling audio/video and event clips) → phone-friendly local owner review. Current implementation uses a DSP threshold detector, has no TFLite Micro integration, writes media to local files without encryption, and includes no owner dashboard. Cloud is optional and not on the detection path.

## Hardware and indicative BOM
| Part | Rationale | Weight target | Indicative cost / power |
|---|---|---:|---|
| ESP32-S3-WROOM-1-N16R8 | MCU, Wi-Fi/BLE, quantised inference | module <2 g | ₹350–500 |
| TDK InvenSense T5838 PDM mic | Production part, low-power acoustic activity detect | <1 g incl PCB | ₹100–250; AAD ~20 µA, low-power mode ~130 µA |
| u-blox MAX-M10S + patch antenna | Multi-constellation outdoor GNSS | 5–8 g | ₹250–450; ~25 mW tracking |
| Bosch BMI270 | 6-axis wearable IMU | <1 g | ₹100–200; ~0.685 mA full ODR |
| Protected 1S 2000 mAh LiPo + charger/protection | 7.4 Wh nominal | 40–55 g | ₹250–400; estimated 18–24 h usable |
| Rounded housing, gasket, Gore acoustic vent, washable strap | Sand/water/chewing resistance | 35–50 g | ₹300–500; collar total target 100–140 g |
| Raspberry Pi 5 4 GB | Local event server/dashboard | ~50 g | AED 560–590; mains |
| Camera Module 3 Wide 120° | Room view | ~4 g | AED 135–180; mains |
| ReSpeaker 2-Mics Pi HAT/USB mic, 128 GB high-endurance microSD, PSU/case | Audio capture and local storage | 20–40 g | AED 180–300 allowance; mains |

Prices are prototype allowances, not quotes. UAE listings observed around AED 560–590 for Pi 5 4 GB and AED 135 for Camera Module 3 Wide; ESP32-S3 modules in India around ₹350–500. Shipping, duty, custom PCB/assembly and enclosure tooling excluded.

## Inference and model
Acoustic activity/energy gate → quantised int8 compact CNN (DS-CNN/small MobileNet-style), 16 kHz mono, 1 s windows, 0.5 s hop, ~40-bin log-Mel. Require two positive windows or one high-confidence window; merge bark bursts. Output bark probability, timestamp and confidence—not emotion. Start with YAMNet/PANNs as benchmark/label bootstrap, then fine-tune compact bark/non-bark model on consented collar data and home hard negatives. Do not train from scratch: initial data is too small and biased. Final model on ESP32-S3; Pi assembles clips. Dog/source-separated evaluation; report precision, recall, F1 and false alarms/hour.

## Context and labelling
Target event schema: UTC timestamp/sequence, bark score, IMU features (still/walk/run/shake/roll/chew-like repetitive motion), outdoor GNSS fix/accuracy/fix age, home/outdoor state and clip ID. Current firmware sends timestamp, uptime, bark score, coarse motion state, accelerometer RMS and optional GNSS fields; it does not yet send every target field. Indoors GNSS is unavailable; no claim of room-level indoor positioning. The Pi keeps configurable in-memory audio/video rolling buffers (current defaults provide 10 s pre-roll and 20 s post-roll, with buffer slack); event media is written to local files. The v0.3.2 event payload queue is durable in SQLite and the collar uses an acknowledged LittleFS outbox with retry/replay. However, Pi rolling media buffers remain RAM-only and historical media cannot be reconstructed after a Pi restart. HTTPS with CA validation is supported for collar-to-Pi event transport; plain HTTP remains available only for isolated-LAN bench testing. Local media files are not encrypted at rest. Configurable age/size media retention is implemented, but the 24 h target is not the default (defaults are documented in the Stage 3 README).

Planned phone-friendly local event card: short audio/video, time and motion/location (no dashboard is included in this prototype). One-tap labels: door/visitor; owner leaving/returning; another dog/animal; play/excitement; attention/frustration; alarm/startle; pain/discomfort; other; unsure. Optional confidence; batch “same as previous”, correction and delete. Never force a label.

## Three risks
1. **Heat/battery:** protected LiPo, battery temperature sensor, thermal cutoff/throttling; charge off-dog indoors/in shade. Do not claim safe 40°C direct-sun operation without chamber/field testing.
2. **Water/sand/chewing:** rounded sealed housing, gasket, strain relief/potting, mic acoustic membrane and protected strap placement. IP67 is a test target, not assumed; test immersion, sand, flex and drop.
3. **False positives/privacy:** two-stage detector, confidence/refractory logic, hard negatives. Local processing, physical camera shutter/LED, owner consent/schedules, recording disabled outside configured rooms, encryption, short retention and delete/export.

## Deliberately left out
Emotion/intent diagnosis, cloud-first inference, continuous upload, cellular modem, speaker feedback, multi-room camera mesh, precise indoor GPS, custom silicon and veterinary claims.

## Acceptance targets
Collar ≤140 g; ≥18 h practical runtime target; ≥90% timestamp completeness; outdoor open-sky GNSS median error target ≤10 m; ≥90% home clip coverage; report false positives/hour. Validate on actual dog, including swim/sand/roll and hot-weather limits.

## References
- ESP32-S3: https://www.espressif.com/en/products/modules/esp32-s3
- MAX-M10S: https://www.u-blox.com/en/product/max-m10-series
- BMI270: https://www.bosch-sensortec.com/en/products/motion-sensors/imus/bmi270
- T5838: https://www.invensense.tdk.com/en-us/products/microphone/t5838
- Camera Module 3: https://www.raspberrypi.com/products/camera-module-3/
- GORE acoustic vents: https://www.gore.com/gorer-acoustic-vents-automotive-microphones
