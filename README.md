# 🐵 monkevox

Give **[Hermes Agent Desktop](https://github.com/NousResearch/hermes-agent)** and
**Discord** a cloned **"monkey101"** voice — local-first, no cloud, no API key, no
subscription.

Four TTS backends, one cloned voice:

| Backend | What runs | Best for |
|---|---|---|
| **Pocket TTS** (default) | Kyutai Pocket TTS, CPU voice cloning | **Pi 5 — no GPU, no Docker, no network** |
| **Voicebox** | [jamiepine/voicebox](https://github.com/jamiepine/voicebox) desktop app, native REST API | Desktop — 7 built-in engines (Qwen3-TTS, Chatterbox, TADA, Kokoro, LuxTTS) |
| **LM Studio** | LM Studio's OpenAI-compatible TTS | Load any TTS model in LM Studio |
| **Qwen3-TTS** | Direct GPU inference via `qwen-tts` | RTX 3050 (0.6B) / RTX 5060 (1.7B) |

Two delivery paths:

1. **Hermes TTS plugin** (`hermes-plugin/monkevox/`) — installable via the Hermes
   plugin system. Every Hermes reply is spoken in the monkey101 voice.
2. **Discord TTS bot** (`discord_bot/`) — joins voice channels and speaks with the
   monkey101 personality.

### Pi 5 + GPU split (Tailscale)

The Pi 5 (4 GB) can't run Qwen3-TTS locally. The intended setup:

```
Pi 5 (Hermes Agent)  ──Tailscale──▶  GPU machine (3050/5060)
  monkevox plugin                      serve_tts.py (Qwen3-TTS)
  backend: lmstudio                    or LM Studio / Voicebox
  lmstudio_url: http://100.x.x.x:8817
```

The GPU machine runs `scripts/serve_tts.py` (or LM Studio with Qwen3-TTS
loaded). Hermes on the Pi uses the `lmstudio` backend pointed at the
Tailscale IP. The Discord bot also runs on the GPU machine.

---

## How it works

### Hermes plugin

```mermaid
flowchart LR
    A[Hermes on Pi 5] -->|tts.provider: monkevox| B[monkevox plugin]
    B --> C{backend}
    C -->|pocket| P[Pocket TTS<br/>CPU voice cloning]
    C -->|voicebox| D[Voicebox app<br/>local or Tailscale]
    C -->|lmstudio| E[serve_tts.py / LM Studio<br/>GPU via Tailscale]
    C -->|qwen3| F[Qwen3-TTS<br/>local GPU only]
    P --> G[WAV]
    D --> G
    E --> G
    F --> G
    G --> H[Hermes plays the reply]
```

The plugin runs **in Hermes' own process** and **survives Hermes updates**.
For Pi 5, use `lmstudio` backend pointed at your GPU machine over Tailscale.

### Discord bot

```mermaid
flowchart LR
    A[Discord<br/>!monke say ...] --> B[monkey101 bot]
    B -->|personality pass| C{backend}
    C -->|pocket| P[Pocket TTS CPU]
    C -->|voicebox| D[Voicebox app]
    C -->|lmstudio| E[LM Studio]
    C -->|qwen3| F[Qwen3-TTS GPU]
    P --> G[WAV]
    D --> G
    E --> G
    F --> G
    G --> H[Discord voice channel]
```

Both paths voice-clone from the same `profiles/monke/reference.wav`.

---

## Requirements

### Hermes plugin (Pi 5 / any machine)
- **[Hermes Agent Desktop](https://github.com/NousResearch/hermes-agent)**
- At least one backend running:
  - **Pocket TTS** — `pip install pocket-tts soundfile numpy` (no GPU needed)
  - **[Voicebox](https://github.com/jamiepine/voicebox)** app running — the
    plugin auto-imports the "monke" profile on first use
  - **LM Studio** — [LM Studio](https://lmstudio.ai) with a TTS model loaded
  - **Qwen3-TTS** — NVIDIA GPU + `pip install qwen-tts torch soundfile`

### Discord bot
- **Python 3.10+**, **ffmpeg** on PATH
- **Discord bot token** from the
  [Developer Portal](https://discord.com/developers/applications)
- Same backend choices as above

---

## Install

### Hermes plugin

**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_hermes_plugin.ps1
```

**Linux / macOS / Pi:**
```bash
bash scripts/install_hermes_plugin.sh
```

Then add to your Hermes `config.yaml`:

```yaml
tts:
  provider: monkevox
  monkevox:
    backend: pocket            # pocket | voicebox | lmstudio | qwen3
    output_format: wav
    # ── pocket (default — Pi 5 CPU, no GPU needed) ──
    # profile: monke
    # ── voicebox ──
    # voicebox_url: http://127.0.0.1:17493
    # profile: Monke
    # engine: luxtts
    # ── lmstudio (load Qwen3-TTS or any TTS in LM Studio) ──
    # lmstudio_url: http://127.0.0.1:1234
    # lmstudio_model: qwen3-tts
    # ── qwen3 (direct GPU — 3050/5060) ──
    # qwen3_model: Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
    # qwen3_device: cuda:0
plugins:
  enabled:
    - monkevox
voice:
  auto_tts: true
```

> **Precedence gotcha:** there must be **no** `tts.providers.monkevox`
> (`type: command`) entry — a command provider shadows the plugin.

Restart Hermes and confirm in the log:
```
Plugin 'monkevox' registered TTS provider: monkevox
```

### TTS server (Pi 5 → GPU over Tailscale)

Run on your GPU machine to serve Qwen3-TTS to the Pi 5 over Tailscale:

```bash
# On the GPU machine (e.g. Tailscale IP 100.64.1.5)
pip install qwen-tts torch soundfile
python scripts/serve_tts.py --preload
# Serves on 0.0.0.0:8817
```

Then on the Pi 5, set `config.yaml`:

```yaml
tts:
  provider: monkevox
  monkevox:
    backend: lmstudio
    lmstudio_url: http://100.64.1.5:8817    # ← your GPU's Tailscale IP
```

The server exposes an OpenAI-compatible `/v1/audio/speech` endpoint, so it
also works with LM Studio clients, the Discord bot, or any OpenAI TTS tool.

Env vars for the server: `QWEN3_TTS_MODEL`, `QWEN3_TTS_DEVICE`,
`MONKEVOX_HOST`, `MONKEVOX_PORT`.

### Discord bot

```bash
pip install -r requirements-discord.txt
cp discord_bot/.env.example .env
# edit .env → set DISCORD_BOT_TOKEN and MONKEVOX_TTS_BACKEND
python run_discord_bot.py
```

**Commands** (prefix: `!monke`):

| Command | What it does |
|---|---|
| `!monke join` | Join your voice channel, greet in monkey101 voice |
| `!monke leave` | Say goodbye and disconnect |
| `!monke say <text>` | Speak `<text>` in the monkey101 voice |
| `!monke quip` | Drop a random monkey101 wisdom bomb |

---

## TTS backend details

### Pocket TTS (default — Pi 5 CPU)

Zero-shot voice cloning via [Kyutai Pocket TTS](https://github.com/kyutai-labs/pocket-tts).
Runs real-time on ARM64 CPU — no GPU, no Docker, no network needed. Clones
the monkey101 voice from `profiles/monke/reference.wav`.

```bash
pip install pocket-tts soundfile numpy
```

```yaml
monkevox:
  backend: pocket
  # profile: monke            # default voice profile
```

### Voicebox

Talks to [Voicebox](https://github.com/jamiepine/voicebox)'s native REST API
(`POST /generate/stream`, one call, no polling) on `127.0.0.1:17493`. If the
"monke" profile isn't loaded yet, the plugin auto-imports
`profiles/monke/profile-monke.voicebox.zip` via `POST /profiles/import` —
just have the app running, no manual profile setup needed.

Voicebox bundles seven TTS engines behind one API — pick any of them:

```yaml
monkevox:
  backend: voicebox
  voicebox_url: http://127.0.0.1:17493
  profile: monke
  engine: luxtts     # luxtts | qwen | qwen_custom_voice | chatterbox | chatterbox_turbo | tada | kokoro
  # language: en
```

Or via env: `VOICEBOX_URL`, `VOICEBOX_PROFILE`, `VOICEBOX_PROFILE_ID`,
`VOICEBOX_ENGINE`, `VOICEBOX_LANGUAGE`.

### LM Studio

Load any TTS model in [LM Studio](https://lmstudio.ai) (e.g. Qwen3-TTS) and
point monkevox at it. LM Studio exposes an OpenAI-compatible
`/v1/audio/speech` endpoint.

```yaml
monkevox:
  backend: lmstudio
  lmstudio_url: http://127.0.0.1:1234
  lmstudio_model: qwen3-tts     # model name as loaded in LM Studio
```

Or via env: `LMSTUDIO_URL`, `LMSTUDIO_TTS_MODEL`.

### Qwen3-TTS (direct GPU)

Runs [Qwen3-TTS](https://huggingface.co/collections/Qwen/qwen3-tts) directly
on your NVIDIA GPU with voice cloning from the monkey reference audio.

```bash
pip install qwen-tts torch soundfile
# optional: pip install flash-attn  (saves ~30% VRAM)
```

| Model | VRAM | GPU |
|---|---|---|
| `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` | ~2.5 GB | RTX 3050 (8 GB) |
| `Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice` | ~4.2 GB | RTX 5060 (16 GB) |

```yaml
monkevox:
  backend: qwen3
  qwen3_model: Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
  qwen3_device: cuda:0
```

---

## Usage

Toggle Hermes' voice-conversation mode (mic). Every reply is spoken automatically
in the monkey101 voice — no commands. Demo:
[`samples/monke_sample.wav`](samples/monke_sample.wav).

## Tuning the voice

**On the `voicebox` backend, voice character is tuned in the Voicebox app,
not in this repo.** The plugin streams from whatever profile is configured
(`monke` by default), so adjusting pitch, reverb, delay, the effects chain,
or the reference sample in the Voicebox app changes what Hermes speaks on
the next reply — no restart needed.

On `pocket` and `qwen3`, the voice is fixed by
`profiles/<profile>/reference.wav` — replace that file to change the clone.

**Pronunciation** of stylised words (e.g. `monke` → `monkey`) is fixed via a
lexicon in the plugin (`_LEXICON`). Extend it for any word the model
mispronounces.

## Build a voice sample (profile)

A profile is `profiles/<name>/reference.wav` (3–15 s, clean, mono) + a matching
`reference.txt`. Three ways to make one:

- **From a Voicebox export** — re-import
  `profiles/monke/profile-monke.voicebox.zip` into the Voicebox app.
- **From YouTube** —
  ```bash
  python scripts/make_sample_from_youtube.py "https://youtu.be/ID" --name dave --start 0:30 --end 0:42
  ```
  Needs `pip install -r requirements-youtube.txt`.
- **Manually** — drop `reference.wav` + `reference.txt` into `profiles/<name>/`.

## Performance

- **Pocket TTS cold start ~2–5 s** on Pi 5 CPU (model load + voice clone). Warm: near real-time.
- **Voicebox cold start ~15–20 s** (first `/generate/stream` loads the engine). Warm: ~1.5–4 s.
- **Qwen3-TTS cold start ~10–15 s** (model download + load). Warm: ~1–3 s.
- **LM Studio** — depends on the model loaded; typically warm after first call.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `connection refused` | Backend app isn't running (Voicebox / LM Studio) |
| Plugin not used | Check `plugins.enabled` includes `monkevox` |
| First reply very slow | Cold model load — generate one line to pre-warm |
| Says "monk" not "monkey" | Extend `_LEXICON` in the plugin |
| Voicebox: `profile not found` | App isn't running, or the zip auto-import failed — check the app is reachable at `voicebox_url` |
| Discord bot: no voice | Missing ffmpeg or PyNaCl (`pip install PyNaCl`) |

---

## Repo layout

```
monkevox/
├── hermes-plugin/
│   └── monkevox/                   # multi-backend Hermes TTS plugin (v0.3)
│       ├── plugin.yaml
│       └── __init__.py
├── discord_bot/                    # Discord TTS bot (monkey101 personality)
│   ├── bot.py                      #   bot commands & voice playback
│   ├── tts_engine.py               #   TTS backend abstraction
│   ├── voicebox_client.py          #   async Voicebox REST API client
│   ├── personality.py              #   monkey101 character & quips
│   └── .env.example                #   config template
├── profiles/monke/                 # the Monke voice (shared by all backends)
│   ├── reference.wav / .txt
│   ├── full.wav / .txt
│   └── profile-monke.voicebox.zip
├── scripts/
│   ├── install_hermes_plugin.ps1   # Windows installer
│   ├── install_hermes_plugin.sh    # Linux / macOS / Pi installer
│   ├── serve_tts.py                # Qwen3-TTS HTTP server (Pi→GPU over Tailscale)
│   └── make_sample_from_youtube.py # build a profile from YouTube
├── run_discord_bot.py
├── requirements-pi.txt             # Pocket TTS deps (Pi 5)
├── requirements-discord.txt        # Discord bot deps
├── requirements-server.txt         # serve_tts.py / GPU machine deps
├── requirements-youtube.txt
├── README.md · LICENSE · .gitignore
```

## License

MIT — see [LICENSE](LICENSE). Voicebox, LM Studio, Hermes Agent, and Qwen3-TTS
are separate projects with their own licenses; this repo is integration glue.
