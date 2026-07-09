#!/usr/bin/env bash
# Hermes `command`-type TTS provider — speaks {input_path} via Voicebox's
# native REST API (POST /generate/stream) and writes WAV to {output_path}.
#
# config.yaml:
#   tts:
#     provider: voicebox
#     providers:
#       voicebox:
#         type: command
#         command: "/path/to/hermes-config/voicebox-speak.sh {input_path} {output_path}"
#         output_format: wav
#         timeout: 60
#
# Requires: curl, jq. Set VOICEBOX_URL and VOICEBOX_PROFILE_ID in Hermes' .env
# (or export them wherever this script runs).
set -euo pipefail

VOICEBOX_URL="${VOICEBOX_URL:-http://127.0.0.1:17493}"
VOICEBOX_ENGINE="${VOICEBOX_ENGINE:-luxtts}"
VOICEBOX_LANGUAGE="${VOICEBOX_LANGUAGE:-en}"
: "${VOICEBOX_PROFILE_ID:?set VOICEBOX_PROFILE_ID — see hermes-config/README section in the main README for how to look it up}"

text_file="$1"
out_file="$2"

jq -n --rawfile text "$text_file" \
      --arg profile_id "$VOICEBOX_PROFILE_ID" \
      --arg engine "$VOICEBOX_ENGINE" \
      --arg language "$VOICEBOX_LANGUAGE" \
      '{profile_id: $profile_id, text: $text, engine: $engine, language: $language, personality: false}' \
  | curl -sf -X POST "${VOICEBOX_URL%/}/generate/stream" \
      -H "Content-Type: application/json" -d @- \
      -o "$out_file"
