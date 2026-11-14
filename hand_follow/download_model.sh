#!/usr/bin/env bash
# Downloads the MediaPipe hand landmarker model (not stored in git).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p models
curl -fL -o models/hand_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
echo "Saved $(pwd)/models/hand_landmarker.task"
