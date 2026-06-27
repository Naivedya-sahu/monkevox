"""TTS engine abstraction with multiple backends.

Picks the backend based on config / env:
  MONKEVOX_TTS_BACKEND=pocket     -> Pocket TTS, CPU voice cloning (default)
  MONKEVOX_TTS_BACKEND=voicebox   -> local Voicebox desktop app (REST API)
  MONKEVOX_TTS_BACKEND=lmstudio   -> LM Studio's OpenAI-compatible TTS API
  MONKEVOX_TTS_BACKEND=qwen3      -> local Qwen3-TTS on GPU
"""

from __future__ import annotations

import asyncio
import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path

import aiohttp

logger = logging.getLogger(__name__)

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"


class TTSEngine(ABC):
    @abstractmethod
    async def synthesize(self, text: str, output_path: Path) -> Path:
        """Generate speech for *text*, write WAV to *output_path*, return it."""

    async def close(self) -> None:
        pass


# ── Pocket TTS backend (Pi 5 CPU) ───────────────────────────────────────────

class PocketTTSEngine(TTSEngine):
    """Zero-shot voice cloning via Pocket TTS — runs on Pi 5 CPU."""

    def __init__(self, profile: str = "monke") -> None:
        self._ref_audio = str(PROFILES_DIR / profile / "reference.wav")
        self._model = None
        self._voice = None
        self._lock = asyncio.Lock()

    def _load(self):
        if self._model is not None:
            return
        from pocket_tts import TTSModel

        logger.info("Loading Pocket TTS model …")
        self._model = TTSModel.load_model()
        logger.info("Cloning voice from %s …", self._ref_audio)
        self._voice = self._model.get_state_for_audio_prompt(self._ref_audio)
        logger.info("Pocket TTS ready.")

    def _synthesize_sync(self, text: str, output_path: Path) -> None:
        import numpy as np
        import soundfile as sf

        self._load()
        audio = self._model.generate_audio(self._voice, text)
        if isinstance(audio, tuple):
            samples, sr = audio
        else:
            samples = audio
            sr = 24000
        if hasattr(samples, "numpy"):
            samples = samples.numpy()
        samples = np.squeeze(samples)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_path), samples, sr)

    async def synthesize(self, text: str, output_path: Path) -> Path:
        from .voicebox_client import _fix_pronunciation

        spoken = _fix_pronunciation(text.strip())
        if not spoken:
            raise ValueError("empty text")

        async with self._lock:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._synthesize_sync, spoken, output_path)
        return output_path


# ── Voicebox backend ────────────────────────────────────────────────────────

class VoiceboxEngine(TTSEngine):
    """Delegates to the local Voicebox desktop app via its REST API."""

    def __init__(self) -> None:
        from .voicebox_client import VoiceboxClient
        self._client = VoiceboxClient()

    async def synthesize(self, text: str, output_path: Path) -> Path:
        return await self._client.synthesize(text, output_path)

    async def close(self) -> None:
        await self._client.close()


# ── LM Studio backend ───────────────────────────────────────────────────────

class LMStudioEngine(TTSEngine):
    """Uses LM Studio's OpenAI-compatible /v1/audio/speech endpoint."""

    def __init__(
        self,
        url: str | None = None,
        model: str | None = None,
        voice: str | None = None,
    ) -> None:
        self.url = (url or os.getenv("LMSTUDIO_URL") or "http://127.0.0.1:1234").rstrip("/")
        self.model = model or os.getenv("LMSTUDIO_TTS_MODEL") or "qwen3-tts"
        self.voice = voice or os.getenv("LMSTUDIO_TTS_VOICE") or ""
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def synthesize(self, text: str, output_path: Path) -> Path:
        from .voicebox_client import _fix_pronunciation

        spoken = _fix_pronunciation(text.strip())
        if not spoken:
            raise ValueError("empty text")

        payload: dict = {"model": self.model, "input": spoken}
        if self.voice:
            payload["voice"] = self.voice

        session = await self._get_session()
        async with session.post(
            f"{self.url}/v1/audio/speech",
            json=payload,
            timeout=aiohttp.ClientTimeout(total=120),
        ) as r:
            audio = await r.read()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(audio)
        return output_path

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()


# ── Qwen3-TTS backend ───────────────────────────────────────────────────────

class Qwen3TTSEngine(TTSEngine):
    """Runs Qwen3-TTS locally on GPU for voice-cloned synthesis."""

    def __init__(
        self,
        model_id: str | None = None,
        profile: str = "monke",
        device: str | None = None,
    ) -> None:
        self.model_id = (
            model_id
            or os.getenv("QWEN3_TTS_MODEL")
            or "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
        )
        self.device = device or os.getenv("QWEN3_TTS_DEVICE") or "cuda:0"
        self._profile = profile
        self._model = None
        self._ref_audio = str(PROFILES_DIR / profile / "reference.wav")
        self._ref_text = (PROFILES_DIR / profile / "reference.txt").read_text(
            encoding="utf-8"
        ).strip()
        self._lock = asyncio.Lock()

    def _load_model(self):
        if self._model is not None:
            return self._model
        import torch
        from qwen_tts import Qwen3TTSModel

        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        logger.info("Loading Qwen3-TTS model %s on %s (%s) …",
                    self.model_id, self.device, dtype)
        self._model = Qwen3TTSModel.from_pretrained(
            self.model_id,
            device_map=self.device,
            dtype=dtype,
        )
        logger.info("Qwen3-TTS model loaded.")
        return self._model

    async def synthesize(self, text: str, output_path: Path) -> Path:
        from .voicebox_client import _fix_pronunciation

        spoken = _fix_pronunciation(text.strip())
        if not spoken:
            raise ValueError("empty text")

        async with self._lock:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._synthesize_sync, spoken, output_path)
        return output_path

    def _synthesize_sync(self, text: str, output_path: Path) -> None:
        import soundfile as sf

        model = self._load_model()
        wavs, sr = model.generate_voice_clone(
            text=text,
            ref_audio=self._ref_audio,
            ref_text=self._ref_text,
            language="English",
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_path), wavs[0], sr)


# ── Factory ──────────────────────────────────────────────────────────────────

def create_engine(backend: str | None = None, **kwargs) -> TTSEngine:
    backend = (backend or os.getenv("MONKEVOX_TTS_BACKEND") or "pocket").lower()
    if backend == "pocket":
        return PocketTTSEngine(**kwargs)
    if backend == "voicebox":
        return VoiceboxEngine()
    if backend == "lmstudio":
        return LMStudioEngine(**kwargs)
    if backend == "qwen3":
        return Qwen3TTSEngine(**kwargs)
    raise ValueError(
        f"Unknown TTS backend: {backend!r} "
        f"(use 'pocket', 'voicebox', 'lmstudio', or 'qwen3')"
    )
