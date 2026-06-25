#!/usr/bin/env bash
# Install the monkevox TTS plugin into Hermes Agent Desktop (Linux / macOS / Pi).
#
#   bash scripts/install_hermes_plugin.sh
#
# Copies hermes-plugin/monkevox into the Hermes plugins directory.
# Also prints the config.yaml block you need to add.

set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$REPO/hermes-plugin/monkevox"

# Hermes plugin dir — XDG on Linux, ~/Library on macOS
if [[ "$(uname)" == "Darwin" ]]; then
    HERMES_DIR="$HOME/Library/Application Support/hermes"
else
    HERMES_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/hermes"
fi

DEST="$HERMES_DIR/plugins/monkevox"

if [[ ! -d "$SRC" ]]; then
    echo "ERROR: plugin source not found: $SRC" >&2
    exit 1
fi

mkdir -p "$DEST"
cp "$SRC/plugin.yaml" "$DEST/"
cp "$SRC/__init__.py" "$DEST/"
echo "Installed monkevox plugin -> $DEST"

# Legacy voicebox plugin
LEGACY_SRC="$REPO/hermes-plugin/voicebox"
if [[ -d "$LEGACY_SRC" ]]; then
    LEGACY_DEST="$HERMES_DIR/plugins/voicebox"
    mkdir -p "$LEGACY_DEST"
    cp "$LEGACY_SRC/plugin.yaml" "$LEGACY_DEST/"
    cp "$LEGACY_SRC/__init__.py" "$LEGACY_DEST/"
    echo "Installed legacy voicebox plugin -> $LEGACY_DEST"
fi

cat <<'CONFIG'

Add this to your Hermes config.yaml:

tts:
  provider: monkevox
  monkevox:
    backend: voicebox          # voicebox | lmstudio | qwen3
    output_format: wav
    voicebox_url: http://127.0.0.1:17493
    profile: Monke
    engine: luxtts
plugins:
  enabled:
    - monkevox

Then restart Hermes. Check the log for:
  Plugin 'monkevox' registered TTS provider: monkevox
CONFIG
