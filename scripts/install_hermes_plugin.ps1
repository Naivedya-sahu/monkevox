# Install the Voicebox TTS plugin into Hermes Agent Desktop.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_hermes_plugin.ps1
#
# Copies hermes-plugin/voicebox -> %LOCALAPPDATA%\hermes\plugins\voicebox and
# prints the config.yaml changes to apply. It does NOT edit config.yaml itself
# (so it can't break your Hermes setup) — paste the printed block by hand.

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$src  = Join-Path $repo "hermes-plugin\voicebox"
$dest = Join-Path $env:LOCALAPPDATA "hermes\plugins\voicebox"

if (-not (Test-Path $src)) { throw "plugin source not found: $src" }

New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Force (Join-Path $src "plugin.yaml") $dest
Copy-Item -Force (Join-Path $src "__init__.py") $dest
Write-Host "Installed Voicebox plugin -> $dest" -ForegroundColor Green

Write-Host ""
Write-Host "Add this to $env:LOCALAPPDATA\hermes\config.yaml" -ForegroundColor Cyan
Write-Host "(merge into the existing tts: block; add plugins: at top level):" -ForegroundColor Cyan
@'
tts:
  provider: voicebox
  voicebox:
    output_format: wav      # Voicebox returns WAV
    engine: luxtts          # the Monke profile's cloned engine
plugins:
  enabled:
    - voicebox

# IMPORTANT: ensure there is NO `tts.providers.voicebox` (type: command)
# entry -- a command provider shadows the plugin (built-in > command > plugin).
'@ | Write-Host

Write-Host ""
Write-Host "Then: keep the Voicebox app running, restart Hermes, toggle the mic." -ForegroundColor Cyan
Write-Host "Verify in %LOCALAPPDATA%\hermes\logs\agent.log:" -ForegroundColor Cyan
Write-Host "  Plugin 'voicebox' registered TTS provider: voicebox" -ForegroundColor DarkGray
