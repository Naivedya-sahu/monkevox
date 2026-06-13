"""Voicebox desktop-app TTS backend for Hermes.

Routes ``text_to_speech`` to the local Voicebox REST API (default
``http://127.0.0.1:17493``), which holds the cloned "Monke" profile and the
luxtts model. Synthesis runs in the Voicebox app's process, so Hermes needs
no GPU, torch, or model of its own — and unlike a forked core file, this
user plugin survives Hermes updates.

    POST /generate  {profile_id, text, engine}  -> {id, status: generating}
    poll GET /history/{id}  until status == "completed"
    GET  /audio/{id}        -> WAV bytes -> output_path

config.yaml (all optional)::

    tts:
      provider: voicebox
      voicebox:
        output_format: wav          # voicebox returns wav — keep it wav
        url: http://127.0.0.1:17493
        profile: Monke
        engine: luxtts
    plugins:
      enabled: [voicebox]           # plugins are opt-in

Env vars win over config: VOICEBOX_URL, VOICEBOX_PROFILE,
VOICEBOX_PROFILE_ID, VOICEBOX_ENGINE.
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

_DEFAULT_URL = "http://127.0.0.1:17493"
# Make the TTS say the stylised brand word right (monke -> monkey).
_LEXICON = {"monke": "monkey", "monkes": "monkeys"}


def _load_voicebox_cfg() -> Dict[str, Any]:
    """Read the ``tts.voicebox`` block from config.yaml ({} on any failure)."""
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        tts = cfg.get("tts") if isinstance(cfg, dict) else None
        vb = tts.get("voicebox") if isinstance(tts, dict) else None
        return vb if isinstance(vb, dict) else {}
    except Exception as exc:  # config is optional — never fail synth on it
        logger.debug("voicebox: could not load config: %s", exc)
        return {}


def _setting(cfg: Dict[str, Any], key: str, env: str, default: str) -> str:
    """Resolve a setting: env var > config block > default."""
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


class VoiceboxTTSProvider(TTSProvider):
    """TTS backend that proxies to the local Voicebox desktop app."""

    @property
    def name(self) -> str:
        return "voicebox"

    @property
    def display_name(self) -> str:
        return "Voicebox"

    def _url(self) -> str:
        return _setting(_load_voicebox_cfg(), "url", "VOICEBOX_URL",
                        _DEFAULT_URL).rstrip("/")

    def is_available(self) -> bool:
        try:
            with urllib.request.urlopen(self._url() + "/health", timeout=4) as r:
                return r.status == 200
        except Exception:
            return False

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": "Voicebox",
            "badge": "local",
            "tag": "Local Voicebox app — cloned voice, no GPU on Hermes' side",
            "env_vars": [],
        }

    def _resolve_profile_id(self, url: str, cfg: Dict[str, Any]) -> str:
        pid = _setting(cfg, "profile_id", "VOICEBOX_PROFILE_ID", "")
        if pid:
            return pid
        name = _setting(cfg, "profile", "VOICEBOX_PROFILE", "Monke")
        for pf in _get_json(url, "/profiles"):
            if str(pf.get("name", "")).lower() == name.lower():
                return pf["id"]
        raise RuntimeError(
            f"Voicebox profile '{name}' not found — is the app running and the "
            f"profile present?")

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
        cfg = _load_voicebox_cfg()
        url = self._url()
        engine = _setting(cfg, "engine", "VOICEBOX_ENGINE", "luxtts")
        spoken = _fix_pronunciation((text or "").strip())
        if not spoken:
            raise RuntimeError("Voicebox: empty text")

        payload = {
            "profile_id": self._resolve_profile_id(url, cfg),
            "text": spoken,
            "engine": engine,
            "personality": False,  # speak the reply verbatim
        }
        gen = _post_json(url, "/generate", payload)
        gid = gen.get("id") or gen.get("generation_id")
        if not gid:
            raise RuntimeError(f"Voicebox: no generation id in response: {gen}")

        deadline = time.time() + 110.0
        status = gen.get("status", "")
        while time.time() < deadline:
            rec = _get_json(url, f"/history/{gid}")
            status = rec.get("status", "")
            if status == "completed":
                break
            if status in ("failed", "error", "cancelled"):
                raise RuntimeError(
                    f"Voicebox generation {status}: {rec.get('error')}")
            time.sleep(0.4)
        else:
            raise RuntimeError(f"Voicebox: timed out (last status={status})")

        with urllib.request.urlopen(url + f"/audio/{gid}", timeout=60) as r:
            audio = r.read()

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        fmt = (format or "wav").lower().lstrip(".")

        if fmt == "wav":
            out.write_bytes(audio)
            return str(out)

        # Voicebox returns WAV; convert to the requested format via ffmpeg.
        tmp = out.parent / (out.stem + ".vbtmp.wav")
        tmp.write_bytes(audio)
        ffmpeg = shutil.which("ffmpeg")
        try:
            if ffmpeg:
                subprocess.run([ffmpeg, "-y", "-i", str(tmp), str(out)],
                               check=True, capture_output=True)
            else:
                logger.warning("voicebox: ffmpeg not found; writing WAV as-is")
                out.write_bytes(audio)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        return str(out)


def register(ctx) -> None:
    """Plugin entry point — wire the Voicebox TTS provider into Hermes."""
    ctx.register_tts_provider(VoiceboxTTSProvider())
