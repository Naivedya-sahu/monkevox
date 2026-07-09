"""Async client for the local Voicebox REST API.

Talks to the same Voicebox desktop app (github.com/jamiepine/voicebox) that
the Hermes plugin uses (default ``http://127.0.0.1:17493``), using its real
API — ``POST /generate/stream`` synthesizes and streams WAV bytes back in a
single call, no polling. Uses aiohttp so it plays nicely with discord.py's
async event loop.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import aiohttp

logger = logging.getLogger(__name__)

_DEFAULT_URL = "http://127.0.0.1:17493"

_PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"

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
        language: str | None = None,
    ) -> None:
        self.url = (url or os.getenv("VOICEBOX_URL") or _DEFAULT_URL).rstrip("/")
        self.profile_name = profile or os.getenv("VOICEBOX_PROFILE") or "Monke"
        self.engine = engine or os.getenv("VOICEBOX_ENGINE") or "luxtts"
        self.language = language or os.getenv("VOICEBOX_LANGUAGE") or "en"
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

        # Profile not loaded yet — auto-import the bundled monke export so
        # the bot works against a stock Voicebox install, zero manual setup.
        zip_path = _PROFILES_DIR / "monke" / "profile-monke.voicebox.zip"
        if self.profile_name.lower() == "monke" and zip_path.exists():
            logger.info("Voicebox profile '%s' not found — importing %s …",
                        self.profile_name, zip_path)
            form = aiohttp.FormData()
            form.add_field("file", zip_path.read_bytes(),
                           filename=zip_path.name, content_type="application/zip")
            async with session.post(f"{self.url}/profiles/import", data=form) as r:
                profile = await r.json()
            self._profile_id = profile["id"]
            logger.info("Imported Voicebox profile '%s' (id=%s)",
                        profile.get("name"), self._profile_id)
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
            "language": self.language,
            "personality": False,
        }
        async with session.post(
            f"{self.url}/generate/stream", json=payload,
            timeout=aiohttp.ClientTimeout(total=120),
        ) as r:
            audio = await r.read()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(audio)
        return output_path
