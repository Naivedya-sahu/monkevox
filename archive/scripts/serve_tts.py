#!/usr/bin/env python3
"""Lightweight TTS server — serves Qwen3-TTS over HTTP for remote Hermes agents.

Run this on your GPU machine (3050/5060). Your Pi 5 running Hermes connects
to it over Tailscale using the ``lmstudio`` backend (OpenAI-compatible API).

    # GPU machine (e.g. 100.x.x.x on Tailscale)
    python scripts/serve_tts.py

    # Pi 5 Hermes config.yaml
    tts:
      provider: monkevox
      monkevox:
        backend: lmstudio
        lmstudio_url: http://100.x.x.x:8817

Exposes POST /v1/audio/speech (OpenAI-compatible) so both the Hermes
plugin (lmstudio backend) and any OpenAI TTS client can use it.

Env vars:
  QWEN3_TTS_MODEL   model id (default: Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice)
  QWEN3_TTS_DEVICE  cuda device (default: cuda:0)
  MONKEVOX_HOST     bind address (default: 0.0.0.0)
  MONKEVOX_PORT     port (default: 8817)
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import sys
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

logger = logging.getLogger("monkevox-server")

_LEXICON = {"monke": "monkey", "monkes": "monkeys"}
_PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"
_model = None
_model_lock = threading.Lock()


def _fix_pronunciation(text: str) -> str:
    for src, dst in _LEXICON.items():
        text = re.sub(rf"\b{re.escape(src)}\b", dst, text, flags=re.IGNORECASE)
    return text


def _get_model():
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is not None:
            return _model
        import torch
        from qwen_tts import Qwen3TTSModel

        model_id = os.getenv("QWEN3_TTS_MODEL",
                             "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
        device = os.getenv("QWEN3_TTS_DEVICE", "cuda:0")
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        logger.info("Loading %s on %s (%s) …", model_id, device, dtype)
        _model = Qwen3TTSModel.from_pretrained(
            model_id, device_map=device, dtype=dtype)
        logger.info("Model loaded.")
        return _model


def _synthesize(text: str, profile: str = "monke") -> bytes:
    import soundfile as sf

    ref_audio = str(_PROFILES_DIR / profile / "reference.wav")
    ref_text = (_PROFILES_DIR / profile / "reference.txt").read_text(
        encoding="utf-8").strip()

    model = _get_model()
    wavs, sr = model.generate_voice_clone(
        text=text, ref_audio=ref_audio, ref_text=ref_text, language="English")

    buf = io.BytesIO()
    sf.write(buf, wavs[0], sr, format="WAV")
    return buf.getvalue()


class TTSHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path.rstrip("/") == "/v1/audio/speech":
            self._handle_speech()
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path.rstrip("/") in ("/health", "/v1/models"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            body = {"status": "ok", "models": ["qwen3-tts"]}
            self.wfile.write(json.dumps(body).encode())
        else:
            self.send_error(404)

    def _handle_speech(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self.send_error(400, "invalid JSON")
            return

        text = payload.get("input", "").strip()
        if not text:
            self.send_error(400, "missing 'input' field")
            return

        text = _fix_pronunciation(text)
        try:
            audio = _synthesize(text)
        except Exception as exc:
            logger.error("synthesis failed: %s", exc)
            self.send_error(500, str(exc))
            return

        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)

    def log_message(self, fmt, *args):
        logger.info(fmt, *args)


def main() -> int:
    p = argparse.ArgumentParser(description="monkevox TTS server (Qwen3-TTS)")
    p.add_argument("--host", default=os.getenv("MONKEVOX_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(os.getenv("MONKEVOX_PORT", "8817")))
    p.add_argument("--preload", action="store_true",
                   help="Load the model at startup instead of on first request")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")

    if args.preload:
        _get_model()

    server = HTTPServer((args.host, args.port), TTSHandler)
    logger.info("monkevox TTS server listening on %s:%d", args.host, args.port)
    logger.info("Pi 5 config → backend: lmstudio, lmstudio_url: http://<tailscale-ip>:%d",
                args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
