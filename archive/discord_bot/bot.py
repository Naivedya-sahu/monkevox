"""monkey101 Discord TTS bot.

Joins voice channels, synthesises speech with the Monke cloned voice
(Voicebox or Qwen3-TTS), and plays it back — all with the monkey101
personality.

Env vars:
  DISCORD_BOT_TOKEN        (required) Discord bot token
  MONKEVOX_TTS_BACKEND     voicebox | qwen3 (default: qwen3)
  MONKEVOX_TTS_CHANNEL     text channel name to listen in (default: all)
  VOICEBOX_URL / _PROFILE / _ENGINE   (if backend=voicebox)
  QWEN3_TTS_MODEL / _DEVICE           (if backend=qwen3)
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from . import personality
from .tts_engine import create_engine

logger = logging.getLogger(__name__)

TEMP_DIR = Path(tempfile.gettempdir()) / "monkevox"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


class MonkevoxBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        super().__init__(command_prefix="!monke ", intents=intents)
        self.tts = create_engine()
        self._tts_lock = asyncio.Lock()
        self._listen_channel: str | None = os.getenv("MONKEVOX_TTS_CHANNEL")

    async def setup_hook(self) -> None:
        self.add_command(cmd_join)
        self.add_command(cmd_leave)
        self.add_command(cmd_say)
        self.add_command(cmd_quip)
        await self.tree.sync()
        logger.info("monkey101 bot ready — commands synced")

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (id=%s)", self.user, self.user.id)
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.listening,
                name="banana economics",
            )
        )

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        await self.process_commands(message)

        if self._listen_channel and message.channel.name != self._listen_channel:
            return

        reaction = personality.get_reaction(message.content)
        if reaction:
            await message.channel.send(reaction)

    async def speak_in_vc(
        self,
        voice_client: discord.VoiceClient,
        text: str,
        *,
        notify_channel: discord.abc.Messageable | None = None,
    ) -> None:
        """Synthesise *text* and play it in the connected voice channel."""
        wav_path = TEMP_DIR / f"tts_{id(text)}_{hash(text) & 0xFFFF}.wav"
        try:
            async with self._tts_lock:
                await self.tts.synthesize(text, wav_path)

            source = discord.FFmpegPCMAudio(str(wav_path))
            if voice_client.is_playing():
                voice_client.stop()

            done = asyncio.Event()
            voice_client.play(source, after=lambda e: done.set())
            await done.wait()
        except Exception as exc:
            logger.error("TTS failed: %s", exc)
            if notify_channel:
                await notify_channel.send(f"Monkey's voice broke: {exc}")
        finally:
            try:
                wav_path.unlink(missing_ok=True)
            except OSError:
                pass

    async def close(self) -> None:
        await self.tts.close()
        await super().close()


# ── Commands ─────────────────────────────────────────────────────────────────

@commands.command(name="join")
async def cmd_join(ctx: commands.Context) -> None:
    """Join the voice channel you're in."""
    if not ctx.author.voice or not ctx.author.voice.channel:
        await ctx.send("You're not in a voice channel, primate.")
        return

    vc = ctx.author.voice.channel
    if ctx.voice_client and ctx.voice_client.is_connected():
        await ctx.voice_client.move_to(vc)
    else:
        await vc.connect()

    greeting = personality.get_greeting()
    await ctx.send(greeting)
    if ctx.voice_client:
        await ctx.bot.speak_in_vc(ctx.voice_client, greeting, notify_channel=ctx.channel)


@commands.command(name="leave")
async def cmd_leave(ctx: commands.Context) -> None:
    """Leave the current voice channel."""
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        await ctx.send("Monkey isn't in a voice channel.")
        return

    farewell = personality.get_farewell()
    await ctx.bot.speak_in_vc(ctx.voice_client, farewell, notify_channel=ctx.channel)
    await ctx.send(farewell)
    await ctx.voice_client.disconnect()


@commands.command(name="say")
async def cmd_say(ctx: commands.Context, *, text: str) -> None:
    """Speak the given text in the monkey101 voice."""
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        await ctx.send("Monkey needs to be in a voice channel first. Use `!monke join`.")
        return

    spoken = personality.monkeyify(text)
    await ctx.send(f"🐵 *{spoken}*")
    await ctx.bot.speak_in_vc(ctx.voice_client, spoken, notify_channel=ctx.channel)


@commands.command(name="quip")
async def cmd_quip(ctx: commands.Context) -> None:
    """Drop a random monkey101 wisdom bomb in voice."""
    if not ctx.voice_client or not ctx.voice_client.is_connected():
        await ctx.send("Monkey needs to be in a voice channel first. Use `!monke join`.")
        return

    quip = personality.get_idle_quip()
    await ctx.send(f"🐵 *{quip}*")
    await ctx.bot.speak_in_vc(ctx.voice_client, quip, notify_channel=ctx.channel)


# ── Entry point ──────────────────────────────────────────────────────────────

def run_bot() -> None:
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit(
            "Set DISCORD_BOT_TOKEN env var. "
            "Create one at https://discord.com/developers/applications"
        )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    bot = MonkevoxBot()
    bot.run(token, log_handler=None)
