"""Async client for the local Voicebox REST API.

Talks to the same Voicebox desktop app that the Hermes plugin uses
(default ``http://127.0.0.1:17493``), but uses aiohttp so it plays
nicely with discord.py's async event loop.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

import aiohttp

logger = logging.getLogger(__name__)

_DEFAULT_URL = "http://127.0.0.1:17493"

_LEXICON = {"monke": "monkey", "monkes": "monkeys"}


def _fix_pronunciation(text: str) -> str:
    for src, dst in _LEXICON.items():
        text = re.sub(rf"\b{re.escape(src)}\b", dst, text, flags=re.IGNORECASE)
    return text


class VoiceboxClient:
    """Async wrapper around the Voicebox desktop app's REST API."""

    def __init__(
        self,
        url: str | None = None,
        profile: str | None = None,
        engine: str | None = None,
    ) -> None:
        self.url = (url or os.getenv("VOICEBOX_URL") or _DEFAULT_URL).rstrip("/")
        self.profile_name = profile or os.getenv("VOICEBOX_PROFILE") or "Monke"
        self.engine = engine or os.getenv("VOICEBOX_ENGINE") or "luxtts"
        self._profile_id: str | None = os.getenv("VOICEBOX_PROFILE_ID") or None
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def health_check(self) -> bool:
        try:
            session = await self._get_session()
            async with session.get(f"{self.url}/health", timeout=aiohttp.ClientTimeout(total=4)) as r:
                return r.status == 200
        except Exception:
            return False

    async def _resolve_profile_id(self) -> str:
        if self._profile_id:
            return self._profile_id
        session = await self._get_session()
        async with session.get(f"{self.url}/profiles") as r:
            profiles = await r.json()
        for pf in profiles:
            if str(pf.get("name", "")).lower() == self.profile_name.lower():
                self._profile_id = pf["id"]
                return self._profile_id
        raise RuntimeError(
            f"Voicebox profile '{self.profile_name}' not found — "
            f"is the app running with the profile loaded?"
        )

    async def synthesize(self, text: str, output_path: Path) -> Path:
        """Generate speech for *text* and write WAV to *output_path*."""
        spoken = _fix_pronunciation(text.strip())
        if not spoken:
            raise ValueError("empty text")

        session = await self._get_session()
        profile_id = await self._resolve_profile_id()

        payload = {
            "profile_id": profile_id,
            "text": spoken,
            "engine": self.engine,
            "personality": False,
        }
        async with session.post(f"{self.url}/generate", json=payload) as r:
            gen = await r.json()

        gid = gen.get("id") or gen.get("generation_id")
        if not gid:
            raise RuntimeError(f"Voicebox returned no generation id: {gen}")

        for _ in range(275):
            async with session.get(f"{self.url}/history/{gid}") as r:
                rec = await r.json()
            status = rec.get("status", "")
            if status == "completed":
                break
            if status in ("failed", "error", "cancelled"):
                raise RuntimeError(f"Voicebox generation {status}: {rec.get('error')}")
            await asyncio.sleep(0.4)
        else:
            raise RuntimeError(f"Voicebox timed out (last status={status})")

        async with session.get(f"{self.url}/audio/{gid}") as r:
            audio = await r.read()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(audio)
        return output_path
