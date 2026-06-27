"""monkevox — monkey101 TTS plugin for Hermes Agent.

Multi-backend TTS with the cloned Monke voice. Supports four local backends:

  1. **pocket** (default) — Pocket TTS by Kyutai. Zero-shot voice cloning,
     100M params, runs real-time on Pi 5 CPU. No GPU, no Docker.
  2. **voicebox** — Voicebox desktop app REST API. Zero deps on the Hermes
     side. Requires the app running on 127.0.0.1:17493.
  3. **lmstudio** — LM Studio's local TTS API. Point it at any TTS model
     loaded in LM Studio (e.g. Qwen3-TTS via LM Studio's model loader).
     Also used for remote TTS over Tailscale via serve_tts.py.
  4. **qwen3** — Qwen3-TTS loaded directly on a local GPU via qwen-tts.
     Needs CUDA + torch. Best for 3050/5060 setups.

config.yaml::

    tts:
      provider: monkevox
      monkevox:
        backend: pocket            # pocket | voicebox | lmstudio | qwen3
        output_format: wav
        profile: monke             # voice profile (profiles/<name>/)
        # pocket settings (default — Pi 5 CPU)
        # (no extra config needed, clones from profiles/<profile>/reference.wav)
        # voicebox settings
        # voicebox_url: http://127.0.0.1:17493
        # engine: luxtts
        # lmstudio settings (local or remote over Tailscale)
        # lmstudio_url: http://127.0.0.1:1234
        # lmstudio_model: qwen3-tts
        # qwen3 settings
        # qwen3_model: Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
        # qwen3_device: cuda:0
    plugins:
      enabled: [monkevox]

Env vars override config (prefix MONKEVOX_ or backend-specific).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict

from agent.tts_provider import TTSProvider

logger = logging.getLogger(__name__)

_LEXICON = {"monke": "monkey", "monkes": "monkeys"}

_PLUGIN_DIR = Path(__file__).resolve().parent
_PROFILES_DIR = _PLUGIN_DIR.parent.parent / "profiles"


# ── Shared helpers ───────────────────────────────────────────────────────────

def _load_monkevox_cfg() -> Dict[str, Any]:
    """Read the ``tts.monkevox`` block from config.yaml ({} on any failure)."""
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        tts = cfg.get("tts") if isinstance(cfg, dict) else None
        mv = tts.get("monkevox") if isinstance(tts, dict) else None
        return mv if isinstance(mv, dict) else {}
    except Exception as exc:
        logger.debug("monkevox: could not load config: %s", exc)
        return {}


def _setting(cfg: Dict[str, Any], key: str, env: str, default: str) -> str:
    val = os.environ.get(env)
    if val:
        return val
    val = cfg.get(key)
    if isinstance(val, str) and val.strip():
        return val
    return default


def _fix_pronunciation(text: str) -> str:
    for src, dst in _LEXICON.items():
        text = re.sub(rf"\b{re.escape(src)}\b", dst, text, flags=re.IGNORECASE)
    return text


def _get_json(url: str, path: str, timeout: float = 10.0):
    with urllib.request.urlopen(url + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(url: str, path: str, payload: dict, timeout: float = 60.0):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url + path, data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _write_audio(audio: bytes, output_path: str, fmt: str) -> str:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt = (fmt or "wav").lower().lstrip(".")

    if fmt == "wav":
        out.write_bytes(audio)
        return str(out)

    tmp = out.parent / (out.stem + ".vbtmp.wav")
    tmp.write_bytes(audio)
    ffmpeg = shutil.which("ffmpeg")
    try:
        if ffmpeg:
            subprocess.run([ffmpeg, "-y", "-i", str(tmp), str(out)],
                           check=True, capture_output=True)
        else:
            logger.warning("monkevox: ffmpeg not found; writing WAV as-is")
            out.write_bytes(audio)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return str(out)


# ── Backend: Pocket TTS (Pi 5 CPU) ───────────────────────────────────────────

_pocket_model = None
_pocket_voice = None


def _synth_pocket(text: str, cfg: Dict[str, Any]) -> bytes:
    """Zero-shot voice clone via Pocket TTS — runs on Pi 5 CPU."""
    global _pocket_model, _pocket_voice

    import io
    import numpy as np
    import soundfile as sf
    from pocket_tts import TTSModel

    profile = _setting(cfg, "profile", "MONKEVOX_PROFILE", "monke")
    ref_audio = str(_PROFILES_DIR / profile / "reference.wav")

    if _pocket_model is None:
        logger.info("monkevox: loading Pocket TTS model …")
        _pocket_model = TTSModel.load_model()
        logger.info("monkevox: Pocket TTS loaded.")

    if _pocket_voice is None:
        logger.info("monkevox: cloning voice from %s …", ref_audio)
        _pocket_voice = _pocket_model.get_state_for_audio_prompt(ref_audio)
        logger.info("monkevox: voice cloned.")

    audio = _pocket_model.generate_audio(_pocket_voice, text)
    buf = io.BytesIO()
    if isinstance(audio, tuple):
        samples, sr = audio
    else:
        samples = audio
        sr = 24000
    if hasattr(samples, "numpy"):
        samples = samples.numpy()
    samples = np.squeeze(samples)
    sf.write(buf, samples, sr, format="WAV")
    return buf.getvalue()


# ── Backend: Voicebox ────────────────────────────────────────────────────────

def _synth_voicebox(text: str, cfg: Dict[str, Any]) -> bytes:
    url = _setting(cfg, "voicebox_url", "VOICEBOX_URL",
                   "http://127.0.0.1:17493").rstrip("/")
    engine = _setting(cfg, "engine", "VOICEBOX_ENGINE", "luxtts")

    pid = _setting(cfg, "profile_id", "VOICEBOX_PROFILE_ID", "")
    if not pid:
        name = _setting(cfg, "profile", "VOICEBOX_PROFILE", "Monke")
        for pf in _get_json(url, "/profiles"):
            if str(pf.get("name", "")).lower() == name.lower():
                pid = pf["id"]
                break
        else:
            raise RuntimeError(
                f"Voicebox profile '{name}' not found — is the app running?")

    gen = _post_json(url, "/generate", {
        "profile_id": pid, "text": text, "engine": engine,
        "personality": False,
    })
    gid = gen.get("id") or gen.get("generation_id")
    if not gid:
        raise RuntimeError(f"Voicebox: no generation id: {gen}")

    deadline = time.time() + 110.0
    status = gen.get("status", "")
    while time.time() < deadline:
        rec = _get_json(url, f"/history/{gid}")
        status = rec.get("status", "")
        if status == "completed":
            break
        if status in ("failed", "error", "cancelled"):
            raise RuntimeError(f"Voicebox generation {status}: {rec.get('error')}")
        time.sleep(0.4)
    else:
        raise RuntimeError(f"Voicebox: timed out (last status={status})")

    with urllib.request.urlopen(url + f"/audio/{gid}", timeout=60) as r:
        return r.read()


# ── Backend: LM Studio ──────────────────────────────────────────────────────

def _synth_lmstudio(text: str, cfg: Dict[str, Any]) -> bytes:
    """Use LM Studio's OpenAI-compatible TTS endpoint."""
    url = _setting(cfg, "lmstudio_url", "LMSTUDIO_URL",
                   "http://127.0.0.1:1234").rstrip("/")
    model = _setting(cfg, "lmstudio_model", "LMSTUDIO_TTS_MODEL", "qwen3-tts")
    voice = _setting(cfg, "lmstudio_voice", "LMSTUDIO_TTS_VOICE", "")

    payload: Dict[str, Any] = {
        "model": model,
        "input": text,
    }
    if voice:
        payload["voice"] = voice

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url + "/v1/audio/speech", data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


# ── Backend: Qwen3-TTS (direct GPU) ─────────────────────────────────────────

_qwen3_model = None


def _synth_qwen3(text: str, cfg: Dict[str, Any]) -> bytes:
    """Run Qwen3-TTS locally on GPU."""
    global _qwen3_model

    import io
    import torch
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel

    model_id = _setting(cfg, "qwen3_model", "QWEN3_TTS_MODEL",
                        "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
    device = _setting(cfg, "qwen3_device", "QWEN3_TTS_DEVICE", "cuda:0")
    profile = _setting(cfg, "profile", "MONKEVOX_PROFILE", "monke")

    ref_audio = str(_PROFILES_DIR / profile / "reference.wav")
    ref_text = (_PROFILES_DIR / profile / "reference.txt").read_text(
        encoding="utf-8").strip()

    if _qwen3_model is None:
        # bf16 needs Ampere+; fall back to fp16 for Turing (1650/2060)
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        logger.info("monkevox: loading Qwen3-TTS %s on %s (%s) …",
                    model_id, device, dtype)
        _qwen3_model = Qwen3TTSModel.from_pretrained(
            model_id, device_map=device, dtype=dtype)
        logger.info("monkevox: Qwen3-TTS loaded.")

    wavs, sr = _qwen3_model.generate_voice_clone(
        text=text, ref_audio=ref_audio, ref_text=ref_text, language="English")

    buf = io.BytesIO()
    sf.write(buf, wavs[0], sr, format="WAV")
    return buf.getvalue()


# ── Main provider ────────────────────────────────────────────────────────────

_BACKENDS = {
    "pocket": _synth_pocket,
    "voicebox": _synth_voicebox,
    "lmstudio": _synth_lmstudio,
    "qwen3": _synth_qwen3,
}


class MonkevoxTTSProvider(TTSProvider):
    """monkey101 TTS — multi-backend, local-first, cloned voice."""

    @property
    def name(self) -> str:
        return "monkevox"

    @property
    def display_name(self) -> str:
        return "monkevox (monkey101)"

    def _cfg(self) -> Dict[str, Any]:
        return _load_monkevox_cfg()

    def _backend_name(self) -> str:
        return _setting(self._cfg(), "backend", "MONKEVOX_TTS_BACKEND", "pocket")

    def is_available(self) -> bool:
        backend = self._backend_name()
        if backend == "pocket":
            try:
                import pocket_tts
                return True
            except ImportError:
                return False
        if backend == "voicebox":
            url = _setting(self._cfg(), "voicebox_url", "VOICEBOX_URL",
                           "http://127.0.0.1:17493").rstrip("/")
            try:
                with urllib.request.urlopen(url + "/health", timeout=4) as r:
                    return r.status == 200
            except Exception:
                return False
        if backend == "lmstudio":
            url = _setting(self._cfg(), "lmstudio_url", "LMSTUDIO_URL",
                           "http://127.0.0.1:1234").rstrip("/")
            try:
                with urllib.request.urlopen(url + "/v1/models", timeout=4) as r:
                    return r.status == 200
            except Exception:
                return False
        if backend == "qwen3":
            try:
                import torch
                return torch.cuda.is_available()
            except ImportError:
                return False
        return False

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": "monkevox",
            "badge": "local",
            "tag": "monkey101 voice — Pocket TTS / Voicebox / LM Studio / Qwen3-TTS",
            "env_vars": [
                {"name": "MONKEVOX_TTS_BACKEND",
                 "description": "TTS backend: pocket, voicebox, lmstudio, or qwen3",
                 "required": False},
            ],
        }

    def synthesize(
        self,
        text: str,
        output_path: str,
        *,
        voice=None,
        model=None,
        speed=None,
        format: str = "wav",
        **extra: Any,
    ) -> str:
        cfg = self._cfg()
        backend = self._backend_name()
        spoken = _fix_pronunciation((text or "").strip())
        if not spoken:
            raise RuntimeError("monkevox: empty text")

        synth_fn = _BACKENDS.get(backend)
        if not synth_fn:
            raise RuntimeError(
                f"monkevox: unknown backend '{backend}' "
                f"(use: {', '.join(_BACKENDS)})")

        logger.debug("monkevox: synthesizing via %s (%d chars)", backend, len(spoken))
        audio = synth_fn(spoken, cfg)
        return _write_audio(audio, output_path, format)


# ── Plugin entry point ───────────────────────────────────────────────────────

def register(ctx) -> None:
    """Wire the monkevox TTS provider into Hermes."""
    ctx.register_tts_provider(MonkevoxTTSProvider())
