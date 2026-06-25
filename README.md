# 🐵 monke-voice

Give **[Hermes Agent Desktop](https://github.com/NousResearch/hermes-agent)** and
**Discord** a cloned **"Monke"** voice — local-first, no cloud, no API key, no
subscription.

Two paths to the same cloned monkey101 voice:

1. **Hermes TTS plugin** — routes every Hermes reply to the local
   **[Voicebox app](https://voicebox.sh)** (great for Pi 5 / low-VRAM setups).
2. **Discord TTS bot** — joins a voice channel and speaks with the monkey101
   personality, powered by **[Qwen3-TTS](https://huggingface.co/collections/Qwen/qwen3-tts)**
   running locally on your GPU (3050 / 5060), or by Voicebox as a fallback.

---

## How it works

### Hermes TTS plugin (Pi 5 / low-VRAM)

```mermaid
flowchart LR
    A[Hermes reply text] -->|tts.provider: voicebox| B[voicebox plugin<br/>synthesize]
    B -->|POST /generate| C[Voicebox app<br/>127.0.0.1:17493]
    C -->|luxtts + &quot;Monke&quot; profile| D[WAV bytes]
    D --> B
    B --> E[Hermes plays the reply]
```

The plugin is **stdlib-only** and runs **in Hermes' own process** — no per-reply
subprocess. As a user plugin it also **survives Hermes updates** (unlike editing
Hermes' core, which gets clobbered).

### Discord TTS bot (GPU machine)

```mermaid
flowchart LR
    A[Discord message<br/>!monke say ...] --> B[monkey101 bot]
    B -->|personality pass| C{TTS backend}
    C -->|qwen3| D[Qwen3-TTS<br/>local GPU]
    C -->|voicebox| E[Voicebox app<br/>127.0.0.1:17493]
    D --> F[WAV]
    E --> F
    F --> G[Discord voice channel<br/>FFmpeg playback]
```

The bot voice-clones from the same `profiles/monke/reference.wav` used by
Voicebox, so both paths produce the same monkey101 voice.

---

## Requirements

### Hermes plugin
- **[Voicebox desktop app](https://voicebox.sh)** with a cloned **"Monke"**
  profile, and it **must be running** (it serves the REST API on
  `127.0.0.1:17493`).
- **[Hermes Agent Desktop](https://github.com/NousResearch/hermes-agent)**.
- No Python packages, no GPU, no model downloads on the Hermes side.

### Discord bot
- **Python 3.10+**
- **ffmpeg** on PATH (for Discord voice playback)
- **NVIDIA GPU** with CUDA — RTX 3050 (8 GB) runs the 0.6B model;
  RTX 5060 (16 GB) runs the 1.7B model for better quality.
- A **Discord bot token** (create one at the
  [Discord Developer Portal](https://discord.com/developers/applications)).
- Or: skip the GPU and use the **Voicebox backend** instead
  (`MONKEVOX_TTS_BACKEND=voicebox`).

---

## Install

### Hermes plugin

```powershell
# from the repo root — copies the plugin + prints the config block
powershell -ExecutionPolicy Bypass -File scripts\install_hermes_plugin.ps1
```

That copies `hermes-plugin/voicebox/` to `%LOCALAPPDATA%\hermes\plugins\voicebox\`.
Then add to `%LOCALAPPDATA%\hermes\config.yaml`:

```yaml
tts:
  provider: voicebox
  voicebox:
    output_format: wav      # Voicebox returns WAV
    engine: luxtts          # the Monke profile's cloned engine
plugins:
  enabled:
    - voicebox              # plugins are opt-in
voice:
  auto_tts: true            # speak every reply in voice-conversation mode
```

> **Precedence gotcha:** there must be **no** `tts.providers.voicebox`
> (`type: command`) entry — a command provider shadows the plugin. Order is:
> built-in > command > plugin.

Finally: **open the Voicebox app**, **restart Hermes**, toggle the mic. Confirm in
`%LOCALAPPDATA%\hermes\logs\agent.log`:

```
Plugin 'voicebox' registered TTS provider: voicebox
```

### Discord bot

```bash
# 1. Install dependencies (GPU machine with CUDA)
pip install -r requirements-discord.txt

# 2. Configure — copy the example and fill in your bot token
cp discord_bot/.env.example .env
#    edit .env → set DISCORD_BOT_TOKEN

# 3. Pick your TTS backend in .env:
#    MONKEVOX_TTS_BACKEND=qwen3      ← Qwen3-TTS on local GPU (default)
#    MONKEVOX_TTS_BACKEND=voicebox   ← Voicebox desktop app

# 4. Run the bot
python run_discord_bot.py
```

**Discord bot commands** (prefix: `!monke`):

| Command | What it does |
|---|---|
| `!monke join` | Join your voice channel, greet in monkey101 voice |
| `!monke leave` | Say goodbye and disconnect |
| `!monke say <text>` | Speak `<text>` in the monkey101 voice |
| `!monke quip` | Drop a random monkey101 wisdom bomb |

**GPU model selection** (set `QWEN3_TTS_MODEL` in `.env`):

| Model | VRAM | Quality | GPU |
|---|---|---|---|
| `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` | ~2.5 GB | Good | RTX 3050 (8 GB) |
| `Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice` | ~4.2 GB | Better | RTX 5060 (16 GB) |

---

## Usage

Toggle Hermes' voice-conversation mode (mic). Every reply is spoken automatically
in the Monke voice — no commands. A demo of the output:
[`samples/monke_sample.wav`](samples/monke_sample.wav).

## Tuning the voice (pitch, effects, character)

**Voice character is tuned in the Voicebox app, not in this repo.** The plugin
just calls the app's `/generate` with the **"Monke" profile**, so whatever the
profile produces is what Hermes speaks. To change pitch / reverb / delay / the
cloned sample:

1. Open the Voicebox app → the **Monke** profile.
2. Adjust its **effects chain** (pitch, delay…), swap the reference **sample**,
   or change the **engine**. Save.
3. Hermes picks it up on the next reply — no code or restart needed.

**Pronunciation** of stylised words (e.g. `monke` → `monkey`) is fixed in the
plugin via a small lexicon in
[`hermes-plugin/voicebox/__init__.py`](hermes-plugin/voicebox/__init__.py)
(`_LEXICON`) — extend it for any word the model mispronounces.

## Build a voice sample (profile)

A profile is `profiles/<name>/reference.wav` (3–15 s, clean, mono) + a matching
`reference.txt`. Three ways to make one:

- **From a Voicebox export** — the `.voicebox.zip` the app produces
  (`profiles/monke/profile-monke.voicebox.zip` is the Monke one). Re-import it
  into the Voicebox app, or unzip it for the sample WAV + transcript.
- **From YouTube** —
  [`scripts/make_sample_from_youtube.py`](scripts/make_sample_from_youtube.py)
  (needs `yt-dlp` + `ffmpeg`; `pip install -r requirements-youtube.txt`):

  ```powershell
  python scripts\make_sample_from_youtube.py "https://youtu.be/ID" --name dave --start 0:30 --end 0:42
  ```

  Downloads just that window, converts to clean mono WAV, and transcribes it with
  **faster-whisper (large-v3, GPU-auto)** — accurate and matched to the audio,
  which is what cloning needs. Lighter model via `--whisper-model distil-large-v3`
  (or `small`); zero-dependency captions via `--transcript subs`. Always skim
  `reference.txt` afterward.
- **Manually** — drop your own `reference.wav` + `reference.txt` into
  `profiles/<name>/`.

Then add it as a cloned profile in the Voicebox app and point
`tts.voicebox` at it (`profile`/`engine`).

## Performance / speed

- **Cold start ~15–20 s:** the first `/generate` after launching the Voicebox app
  loads the luxtts model. **Warm calls are ~1.5–4 s.**
- **Pre-warm:** generate one line in the Voicebox app right after opening it, so
  the first Hermes reply is already fast.
- **Faster, lower-fidelity:** the app's lighter engines (Kokoro, Chatterbox
  Turbo) trade some cloning accuracy for speed — switch via `tts.voicebox.engine`.
- **Keep the app running** — if it closes, synthesis fails with connection-refused.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| No audio, `connection refused` | Voicebox app isn't running. Start it. |
| No audio, plugin not used | A `tts.providers.voicebox` command entry is shadowing the plugin — remove it. |
| Plugin missing from log | Not in `plugins.enabled`. Set `HERMES_PLUGINS_DEBUG=1` and check `agent.log`. |
| First reply very slow | Cold model load — pre-warm (see above). |
| Says "monk" not "monkey" | Extend `_LEXICON` in the plugin. |

---

## Repo layout

```
monkevox/
├── discord_bot/                    # Discord TTS bot (monkey101 personality)
│   ├── bot.py                      #   bot commands & voice playback
│   ├── tts_engine.py               #   TTS backend abstraction (Qwen3 / Voicebox)
│   ├── voicebox_client.py          #   async Voicebox REST API client
│   ├── personality.py              #   monkey101 character & quips
│   └── .env.example                #   config template
├── hermes-plugin/voicebox/         # the native Hermes TTS plugin (source of truth)
│   ├── plugin.yaml
│   └── __init__.py
├── profiles/monke/                 # the Monke voice (shared by both paths)
│   ├── reference.wav / .txt        #   trimmed clone reference (3–15 s)
│   ├── full.wav / .txt             #   full untrimmed source clip
│   └── profile-monke.voicebox.zip  #   Voicebox app profile export (re-importable)
├── samples/monke_sample.wav        # demo of the output voice
├── scripts/
│   ├── install_hermes_plugin.ps1   # deploy the plugin into Hermes
│   └── make_sample_from_youtube.py # build a profile from a YouTube clip
├── run_discord_bot.py              # entry point for the Discord bot
├── requirements-discord.txt        # Discord bot + Qwen3-TTS deps
├── requirements-youtube.txt        # yt-dlp (for the sample script only)
├── README.md · LICENSE · .gitignore
```

## House rules

- **One path, one source of truth** — the Voicebox native plugin lives here and is
  *copied* into Hermes; edit it here.
- **No absolute paths** — everything relative or config/env-driven.
- **No committed venv / build artifacts.**
- **Docs match reality** — this README describes the path that's actually wired and tested.

## License

MIT — see [LICENSE](LICENSE). Voicebox and Hermes Agent are separate open-source
projects with their own licenses; this repo is integration glue.
