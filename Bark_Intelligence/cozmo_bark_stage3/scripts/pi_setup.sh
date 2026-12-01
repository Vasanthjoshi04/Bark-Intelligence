#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_DIR="${PROJECT_DIR}/.venv"

sudo apt update
sudo apt install -y python3-venv python3-dev libportaudio2 portaudio19-dev libsndfile1 ffmpeg

python3 -m venv "${VENV_DIR}"
# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"
python -m pip install --upgrade pip
python -m pip install -r "${PROJECT_DIR}/base_station/requirements.txt"

echo "Base-station environment ready."
echo "Activate with: source \"${VENV_DIR}/bin/activate\""
echo "Then: cd \"${PROJECT_DIR}/base_station\" && uvicorn app:app --host 0.0.0.0 --port 8000"
