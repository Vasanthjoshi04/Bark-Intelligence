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


