#!/usr/bin/env bash
# Records the demo video from the running stack and turns it into an MP4.
#   1. frontend/scripts/demo-video.mjs drives the dashboard and records a WebM,
#      and lists long waits in skips.json.
#   2. ffmpeg cuts those waits out and encodes H.264 MP4 (plays everywhere, uploads to YouTube/Drive).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=docs/demo-video
mkdir -p "$OUT"
rm -f "$OUT"/*.webm "$OUT"/skips.json

(cd frontend && node scripts/demo-video.mjs "${1:-http://127.0.0.1:8080}" "../$OUT")

# Build an ffmpeg "select" expression that keeps every frame outside the skip ranges.
read -r RAW KEEP < <(python3 - "$OUT/skips.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
cuts = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in d["skips"])
print(d["video"], f"not({cuts})" if cuts else "1")
PY
)
ffmpeg -y -loglevel error -i "$RAW" \
  -vf "fps=30,select='$KEEP',setpts=N/30/TB" \
  -c:v libx264 -preset slow -crf 20 -pix_fmt yuv420p -movflags +faststart -an \
  "$OUT/iiot-data-hub-demo.mp4"
rm -f "$RAW"
echo "Saved $OUT/iiot-data-hub-demo.mp4 ($(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/iiot-data-hub-demo.mp4" | cut -d. -f1) s)"
