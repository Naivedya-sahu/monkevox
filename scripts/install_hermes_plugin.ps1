# Install the monkevox TTS plugin into Hermes Agent Desktop.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_hermes_plugin.ps1
#
# Copies hermes-plugin/monkevox -> %LOCALAPPDATA%\hermes\plugins\monkevox and
# prints the config.yaml changes to apply. It does NOT edit config.yaml itself
# (so it can't break your Hermes setup) — paste the printed block by hand.
#
# Also installs the legacy voicebox plugin for backward compatibility.

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

# ── Install monkevox (new multi-backend plugin) ─────────────────────────────
$src  = Join-Path $repo "hermes-plugin\monkevox"
$dest = Join-Path $env:LOCALAPPDATA "hermes\plugins\monkevox"

if (-not (Test-Path $src)) { throw "plugin source not found: $src" }

New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Force (Join-Path $src "plugin.yaml") $dest
Copy-Item -Force (Join-Path $src "__init__.py") $dest
Write-Host "Installed monkevox plugin -> $dest" -ForegroundColor Green

# ── Also install legacy voicebox plugin ──────────────────────────────────────
$srcLegacy  = Join-Path $repo "hermes-plugin\voicebox"
$destLegacy = Join-Path $env:LOCALAPPDATA "hermes\plugins\voicebox"

if (Test-Path $srcLegacy) {
    New-Item -ItemType Directory -Force -Path $destLegacy | Out-Null
    Copy-Item -Force (Join-Path $srcLegacy "plugin.yaml") $destLegacy
    Copy-Item -Force (Join-Path $srcLegacy "__init__.py") $destLegacy
    Write-Host "Installed legacy voicebox plugin -> $destLegacy" -ForegroundColor DarkGray
}

# ── Print config ─────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "Add this to $env:LOCALAPPDATA\hermes\config.yaml" -ForegroundColor Cyan
Write-Host "(merge into the existing tts: block; add plugins: at top level):" -ForegroundColor Cyan
@'
tts:
  provider: monkevox
  monkevox:
    backend: voicebox          # voicebox | lmstudio | qwen3
    output_format: wav
    # voicebox settings (default backend — Pi 5 / low-VRAM)
    voicebox_url: http://127.0.0.1:17493
    profile: Monke
    engine: luxtts
    # lmstudio settings (load Qwen3-TTS or other TTS in LM Studio)
    # lmstudio_url: http://127.0.0.1:1234
    # lmstudio_model: qwen3-tts
    # qwen3 settings (direct GPU — 3050/5060)
    # qwen3_model: Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
    # qwen3_device: cuda:0
plugins:
  enabled:
    - monkevox

# IMPORTANT: ensure there is NO `tts.providers.monkevox` (type: command)
# entry -- a command provider shadows the plugin (built-in > command > plugin).
'@ | Write-Host

Write-Host ""
Write-Host "Then: keep the Voicebox app / LM Studio running, restart Hermes, toggle the mic." -ForegroundColor Cyan
Write-Host "Verify in %LOCALAPPDATA%\hermes\logs\agent.log:" -ForegroundColor Cyan
Write-Host "  Plugin 'monkevox' registered TTS provider: monkevox" -ForegroundColor DarkGray
