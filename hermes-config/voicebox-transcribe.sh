#!/usr/bin/env bash
# Hermes `command`-type STT provider — transcribes {input_path} via
# Voicebox's native REST API (POST /transcribe) and writes plain text to
# {output_path}. Used for Hermes' own mic voice mode and Discord voice
# channels (the gateway's built-in per-utterance VAD calls this per turn).
#
# config.yaml:
#   stt:
#     enabled: true
#     provider: voicebox
#     providers:
#       voicebox:
#         type: command
#         command: "/path/to/hermes-config/voicebox-transcribe.sh {input_path} {output_path}"
#         timeout: 60
#
# Requires: curl, jq. Set VOICEBOX_URL in Hermes' .env (or export it
# wherever this script runs).
set -euo pipefail

VOICEBOX_URL="${VOICEBOX_URL:-http://127.0.0.1:17493}"

audio_file="$1"
out_file="$2"

curl -sf -X POST "${VOICEBOX_URL%/}/transcribe" \
     -F "file=@${audio_file}" \
  | jq -r '.text' > "$out_file"
