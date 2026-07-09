# 🐵 monkevox

Give **[Hermes Agent Desktop](https://github.com/NousResearch/hermes-agent)** and
**Discord** a cloned **"monkey101"** voice, using Hermes' own **native**
integration points — no custom plugin, no custom bot, no custom server.

## How it fits together

```
Laptop / desktop (GPU)              Pi 5 (Hermes harness)
┌────────────────────────┐          ┌───────────────────────────────┐
│ Voicebox app            │  Tailscale  │ Hermes Agent Desktop            │
│  • "monke" cloned voice │◀───────────▶│  tts.provider  → command script │
│  • TTS: /generate/stream│             │  stt.provider  → command script │
│  • STT: /transcribe     │             │  gateway.discord → hermes gateway│
└────────────────────────┘             └───────────────────────────────┘
```

**Voicebox** ([jamiepine/voicebox](https://github.com/jamiepine/voicebox)) does
all the actual voice work — cloned TTS and Whisper STT — on your laptop or
desktop GPU. **Hermes** talks to it through its own built-in `command`-type
TTS/STT providers (two tiny shell scripts, no plugin) and its own built-in
**messaging gateway** (`hermes gateway`) for Discord — so Discord voice
channels are a real two-way conversation: join → listen → transcribe → agent
reply → speak, all handled natively by Hermes.

The Pi 5 does no model inference at all — it's a pure harness, same as
before, just without a custom Python layer in between.

---

## Deploy

### 1. Voicebox (laptop/desktop — your GPU compute)

1. Install the [Voicebox app](https://github.com/jamiepine/voicebox).
2. Import the cloned voice: **Profiles → Import** →
   `profiles/monke/profile-monke.voicebox.zip`.
3. **Settings → Server Connection → toggle "Remote"** — this binds the API
   to `0.0.0.0:17493` instead of localhost, so the Pi can reach it.
4. Pick a lightweight engine for the profile — **`luxtts`** (~1 GB VRAM,
   English) is the default and fits any laptop GPU. Voicebox also bundles
   Qwen3-TTS, Chatterbox, TADA, and Kokoro if you want to switch later.
5. Install [Tailscale](https://tailscale.com) on this machine (same network
   as the Pi). Note its Tailscale IP — you'll need it on the Pi.
6. Keep the app running. It's now serving both TTS and STT to your Tailscale
   network on port `17493`.

Look up the imported profile's ID once (used by the Pi's TTS script):
```bash
curl -s http://<tailscale-ip>:17493/profiles | jq '.[] | select(.name|test("monke";"i")) | .id'
```

### 2. Hermes on the Pi 5

Install Tailscale on the Pi too, then copy `hermes-config/` into place
(anywhere — the paths in config.yaml just need to point at it):

```bash
git clone <this-repo> ~/monkevox
```

Merge [`hermes-config/config.yaml.example`](hermes-config/config.yaml.example)
into Hermes' `config.yaml`, and
[`hermes-config/.env.example`](hermes-config/.env.example) into Hermes' `.env`
(fill in `VOICEBOX_URL` with the laptop's Tailscale IP and the
`VOICEBOX_PROFILE_ID` from step 1). Install `curl` and `jq` if not already
present: `sudo apt install curl jq`.

That's the whole TTS/STT setup — two `command` providers, no plugin:

```yaml
tts:
  provider: voicebox
  providers:
    voicebox:
      type: command
      command: "/home/pi/monkevox/hermes-config/voicebox-speak.sh {input_path} {output_path}"
      output_format: wav

stt:
  enabled: true
  provider: voicebox
  providers:
    voicebox:
      type: command
      command: "/home/pi/monkevox/hermes-config/voicebox-transcribe.sh {input_path} {output_path}"
```

Restart Hermes (or reload config) and confirm the mic voice mode speaks in
the cloned voice — this already covers Hermes' own CLI/desktop voice mode.

### 3. Discord — native gateway, no bot code

Hermes ships its own Discord integration as part of the messaging gateway.
Run the interactive setup once:

```bash
hermes gateway setup
```

This walks you through the bot token (create one at the
[Discord Developer Portal](https://discord.com/developers/applications),
enable **Message Content** + **Server Members** intents), allowed users, and
writes the `gateway.platforms.discord` block for you. Then:

```bash
hermes gateway            # run in foreground
hermes gateway install    # or install as a background service
hermes gateway start
```

Invite the bot, join a voice channel, and have it join too (voice-channel
join is triggered from Discord the same way any Hermes voice session
starts — see `hermes gateway --help` / the interactive setup for the exact
trigger in your installed version). From there: it listens per-speaker,
detects end-of-utterance by silence, transcribes via the `voicebox`
STT script above, runs the transcript through the real Hermes agent, and
speaks the reply back via the `voicebox` TTS script — a genuine back-and-forth
conversation, not a canned command.

---

## Fallback: free cloud voice (no Voicebox, no code)

If the laptop/Voicebox is offline, swap the two provider blocks for Hermes'
built-in providers — a config change, nothing to install or write:

```yaml
tts:
  provider: edge      # free, no API key — but no cloned voice
stt:
  enabled: true
  provider: local       # faster-whisper on the Pi's own CPU
```

Or, for a free-tier cloud option:

```yaml
tts:
  provider: gemini     # Google, needs GEMINI_API_KEY, generous free tier
stt:
  enabled: true
  provider: groq         # Groq Whisper, needs GROQ_API_KEY, generous free tier
```

None of these clone the monkey101 voice — that only comes from Voicebox with
the imported profile. They're a stopgap for when the GPU machine is off.

---

## Tuning the voice

Voice character is tuned **in the Voicebox app**, not in this repo — pitch,
reverb, delay, the effects chain, or the reference sample itself. Changes
apply on the next reply, no restart needed on either side.

**Pronunciation** of stylised words (e.g. `monke` → `monkey`) isn't
special-cased anymore since there's no custom code in the loop — say it the
way you want it pronounced in the reference sample and reference text, or
adjust it via Voicebox's own text-normalization/personality features.

## Build a voice sample (profile)

A profile is `profiles/<name>/reference.wav` (3–15 s, clean, mono) + a
matching `reference.txt`. Three ways to make one:

- **From a Voicebox export** — re-import
  `profiles/monke/profile-monke.voicebox.zip` into the Voicebox app.
- **From YouTube** —
  ```bash
  python scripts/make_sample_from_youtube.py "https://youtu.be/ID" --name dave --start 0:30 --end 0:42
  ```
  Needs `pip install -r requirements-youtube.txt`.
- **Manually** — drop `reference.wav` + `reference.txt` into `profiles/<name>/`,
  then import/create the profile in the Voicebox app.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Pi can't reach Voicebox | Confirm Tailscale is up on both machines, and Voicebox's Server Connection is set to **Remote**, not local |
| `command failed` in Hermes logs | Run `hermes-config/voicebox-speak.sh` / `-transcribe.sh` by hand with a test file to see the raw curl/jq error |
| Wrong/no voice | Check `VOICEBOX_PROFILE_ID` matches the imported "monke" profile's actual id (`GET /profiles`) |
| Discord bot doesn't join voice | Check bot permissions (Connect, Speak, Use Voice Activity) and that Message Content + Server Members intents are enabled |
| No conversation, just canned replies | Make sure you're using `hermes gateway`, not a third-party bot — the native gateway is what wires STT → agent → TTS together |

---

## Repo layout

```
monkevox/
├── hermes-config/                  # the entire "custom" footprint
│   ├── config.yaml.example         #   command-provider + gateway config to merge in
│   ├── .env.example                #   VOICEBOX_URL / PROFILE_ID / Discord token
│   ├── voicebox-speak.sh           #   TTS command provider (curl → /generate/stream)
│   └── voicebox-transcribe.sh      #   STT command provider (curl → /transcribe)
├── profiles/monke/                 # the cloned voice (source of truth)
│   ├── reference.wav / .txt
│   ├── full.wav / .txt
│   └── profile-monke.voicebox.zip  # import this into the Voicebox app
├── scripts/
│   └── make_sample_from_youtube.py # build a new voice profile from YouTube
├── archive/                        # earlier custom-code approach (Python Hermes
│   │                                # plugin, standalone Discord bot, GPU HTTP
│   │                                # server) — superseded by hermes-config/ and
│   │                                # Hermes' native command providers + gateway.
│   │                                # Kept for reference / Pi-CPU fallback ideas.
│   ├── hermes-plugin/
│   ├── discord_bot/
│   ├── scripts/
│   └── requirements-*.txt
├── requirements-youtube.txt
├── README.md · LICENSE · .gitignore
```

## License

MIT — see [LICENSE](LICENSE). Voicebox and Hermes Agent are separate projects
with their own licenses; this repo is just the cloned voice profile and the
handful of config/scripts that wire them together.
