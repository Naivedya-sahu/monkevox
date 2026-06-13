#!/usr/bin/env python3
"""Build a voice profile (reference clip + transcript) from a YouTube video.

Downloads audio with yt-dlp, trims to a [start, end] window, converts to clean
mono WAV, and fetches a matching transcript — producing the same profile shape
the rest of monke-voice uses:

    <out-dir>/<name>/reference.wav   # mono, trimmed (the cloning reference)
    <out-dir>/<name>/reference.txt   # transcript of exactly that clip

Transcript source (--transcript):
    subs     (default) pull YouTube's subtitles for the window — no model
    whisper  transcribe the clip locally with faster-whisper (most accurate)
    none     leave reference.txt empty for you to fill in

Requirements:
    yt-dlp + ffmpeg on PATH        (pip install yt-dlp ; install ffmpeg)
    --transcript whisper also needs: pip install faster-whisper

Examples:
    python make_sample_from_youtube.py "https://youtu.be/ID" --name monke \\
        --start 0:30 --end 0:42
    python make_sample_from_youtube.py URL --name dave --start 65 --end 78 --transcript whisper

Keep the window short and clean (3-15 s of one speaker) — that's what makes a
good clone reference. Always review reference.txt; auto-captions can be rough.
"""

from __future__ import annotations

import argparse
import glob
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _seconds(ts: str | None) -> float | None:
    """Parse '90', '1:30', or '0:01:30(.5)' into seconds."""
    if ts is None:
        return None
    ts = ts.strip()
    if not ts:
        return None
    parts = ts.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError:
        raise SystemExit(f"bad timestamp: {ts!r}")
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs


def _fmt(secs: float) -> str:
    """Seconds -> HH:MM:SS.mmm for yt-dlp --download-sections."""
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def _need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise SystemExit(f"{tool} not found on PATH — install it first")
    return path


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout + "\n" + proc.stderr + "\n")
        raise SystemExit(f"command failed ({proc.returncode}): {cmd[0]}")


# --------------------------------------------------------------------------- #
# VTT subtitle parsing
# --------------------------------------------------------------------------- #

_TS_RE = re.compile(
    r"(\d{1,2}:\d{2}:\d{2}[.,]\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{3})")
_TAG_RE = re.compile(r"<[^>]+>")


def _vtt_to_text(vtt_path: Path, start: float | None, end: float | None) -> str:
    """Extract subtitle text whose cues overlap [start, end] (all if None)."""
    lines = vtt_path.read_text(encoding="utf-8", errors="replace").splitlines()
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        m = _TS_RE.search(lines[i])
        if not m:
            i += 1
            continue
        cs = _seconds(m.group(1).replace(",", "."))
        ce = _seconds(m.group(2).replace(",", "."))
        i += 1
        cue: list[str] = []
        while i < n and lines[i].strip() and not _TS_RE.search(lines[i]):
            cue.append(_TAG_RE.sub("", lines[i]).strip())
            i += 1
        if start is not None and end is not None:
            if ce < start or cs > end:   # cue outside the window
                continue
        for piece in cue:
            piece = piece.strip()
            if piece and (not out or out[-1] != piece):  # drop rolling dupes
                out.append(piece)
    return " ".join(out).strip()


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> int:
    p = argparse.ArgumentParser(
        description="Make a voice profile (reference.wav + .txt) from YouTube.")
    p.add_argument("url", help="YouTube URL")
    p.add_argument("--name", required=True, help="profile name (folder)")
    p.add_argument("--start", help="clip start (e.g. 0:30 or 30)")
    p.add_argument("--end", help="clip end (e.g. 0:42 or 42)")
    p.add_argument("--out-dir", default="profiles", help="profiles root (default: profiles)")
    p.add_argument("--transcript", choices=["subs", "whisper", "none"],
                   default="subs", help="how to get the transcript (default: subs)")
    p.add_argument("--lang", default="en", help="subtitle language (default: en)")
    p.add_argument("--sr", type=int, default=24000, help="output sample rate (default: 24000)")
    args = p.parse_args()

    ytdlp, ffmpeg = _need("yt-dlp"), _need("ffmpeg")
    start, end = _seconds(args.start), _seconds(args.end)
    if (start is None) ^ (end is None):
        raise SystemExit("provide both --start and --end, or neither")
    if start is not None and end <= start:
        raise SystemExit("--end must be after --start")
    if start is None:
        sys.stderr.write("[yt] no window given — using the whole video; a short "
                         "--start/--end window makes a far better reference.\n")

    target = Path(args.out_dir) / args.name
    target.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="ytsample_"))

    try:
        # 1) download audio (only the window, if given)
        dl = [ytdlp, "-x", "--audio-format", "wav", "--no-playlist",
              "-o", str(tmp / "clip.%(ext)s")]
        if start is not None:
            dl += ["--download-sections", f"*{_fmt(start)}-{_fmt(end)}",
                   "--force-keyframes-at-cuts"]
        dl.append(args.url)
        sys.stderr.write("[yt] downloading audio...\n")
        _run(dl)
        wavs = glob.glob(str(tmp / "clip*.wav"))
        if not wavs:
            raise SystemExit("yt-dlp produced no WAV — check the URL / yt-dlp version")
        raw = wavs[0]

        # 2) normalize to clean mono WAV at the target sample rate
        ref_wav = target / "reference.wav"
        sys.stderr.write("[yt] converting to mono WAV...\n")
        _run([ffmpeg, "-y", "-i", raw, "-ac", "1", "-ar", str(args.sr), str(ref_wav)])

        # 3) transcript
        text = ""
        if args.transcript == "subs":
            sys.stderr.write("[yt] fetching subtitles...\n")
            _run([ytdlp, "--skip-download", "--write-auto-subs", "--write-subs",
                  "--sub-langs", f"{args.lang}.*", "--sub-format", "vtt",
                  "--no-playlist", "-o", str(tmp / "subs.%(ext)s"), args.url])
            vtts = glob.glob(str(tmp / "subs*.vtt"))
            if vtts:
                text = _vtt_to_text(Path(vtts[0]), start, end)
            else:
                sys.stderr.write("[yt] no subtitles found — leaving transcript empty "
                                 "(try --transcript whisper).\n")
        elif args.transcript == "whisper":
            sys.stderr.write("[yt] transcribing with faster-whisper...\n")
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                raise SystemExit("faster-whisper not installed (pip install faster-whisper)")
            model = WhisperModel("small", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(ref_wav), language=args.lang)
            text = " ".join(s.text.strip() for s in segments).strip()

        (target / "reference.txt").write_text(text, encoding="utf-8")

        secs = (end - start) if start is not None else None
        sys.stderr.write(
            f"[yt] done -> {ref_wav}"
            + (f" ({secs:.1f}s)" if secs else "")
            + f"\n[yt] transcript: {text[:80]!r}\n")
        if not text:
            sys.stderr.write("[yt] reference.txt is EMPTY — fill it in to match the clip.\n")
        elif args.transcript == "subs":
            sys.stderr.write("[yt] review reference.txt — auto-captions are imperfect.\n")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
