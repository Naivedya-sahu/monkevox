#!/usr/bin/env python3
"""Build a voice profile (reference clip + transcript) from a YouTube video.

Downloads audio with yt-dlp, trims to a [start, end] window, converts to clean
mono WAV, and transcribes it — producing the same profile shape the rest of the
project uses:

    <out-dir>/<name>/reference.wav   # mono, trimmed (the cloning reference)
    <out-dir>/<name>/reference.txt   # transcript of exactly that clip

Transcript source (--transcript):
    whisper  (default) transcribe the clip locally with faster-whisper.
             Best quality and — crucially for cloning — matches the audio
             exactly. Default model large-v3; pick lighter with --whisper-model.
    subs     pull YouTube's captions for the window (no model, but rough:
             no punctuation, ASR errors, timed to the original video).
    none     leave reference.txt empty for you to fill in.

Requirements:
    yt-dlp + ffmpeg on PATH               (pip install yt-dlp ; install ffmpeg)
    default --transcript whisper needs:    pip install faster-whisper

Examples:
    python make_sample_from_youtube.py "https://youtu.be/ID" --name monke --start 0:30 --end 0:42
    python make_sample_from_youtube.py URL --name dave --start 65 --end 78 --whisper-model distil-large-v3
    python make_sample_from_youtube.py URL --name fast --start 0:10 --end 0:20 --transcript subs

Keep the window short and clean (3-15 s of one speaker) — that's what makes a
good clone reference. Always review reference.txt before using it.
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
    try:
        parts = [float(p) for p in ts.split(":")]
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
# Transcription — faster-whisper (preferred) and VTT captions (fallback)
# --------------------------------------------------------------------------- #

def _load_whisper(model_name: str, device: str):
    """Load a faster-whisper model, auto-falling back from CUDA to CPU."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit(
            "faster-whisper not installed (pip install faster-whisper), "
            "or use --transcript subs for caption-based transcripts.")
    if device == "auto":
        attempts = [("cuda", "int8_float16"), ("cpu", "int8")]
    else:
        attempts = [(device, "int8_float16" if device == "cuda" else "int8")]
    last = None
    for dev, ct in attempts:
        try:
            sys.stderr.write(f"[yt] loading whisper '{model_name}' on {dev} ({ct})...\n")
            return WhisperModel(model_name, device=dev, compute_type=ct)
        except Exception as exc:  # cuda missing / OOM / model error -> try next
            last = exc
    raise SystemExit(f"could not load whisper '{model_name}': {last}")


def _whisper_transcribe(wav: Path, model_name: str, device: str, lang: str | None) -> str:
    model = _load_whisper(model_name, device)
    sys.stderr.write("[yt] transcribing clip...\n")
    segments, _info = model.transcribe(
        str(wav), language=lang or None, vad_filter=True, beam_size=5)
    return " ".join(s.text.strip() for s in segments).strip()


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
        if start is not None and end is not None and (ce < start or cs > end):
            continue
        for piece in cue:
            piece = piece.strip()
            if piece and (not out or out[-1] != piece):  # drop rolling dupes
                out.append(piece)
    return " ".join(out).strip()


def _subs_transcribe(ytdlp: str, url: str, tmp: Path, lang: str,
                     start: float | None, end: float | None) -> str:
    sys.stderr.write("[yt] fetching captions...\n")
    _run([ytdlp, "--skip-download", "--write-subs", "--write-auto-subs",
          "--sub-langs", f"{lang}.*", "--sub-format", "vtt",
          "--no-playlist", "-o", str(tmp / "subs.%(ext)s"), url])
    vtts = sorted(glob.glob(str(tmp / "subs*.vtt")))
    if not vtts:
        sys.stderr.write("[yt] no captions found — try --transcript whisper.\n")
        return ""
    # Prefer a human/manual track over an auto-generated one when both exist.
    manual = [v for v in vtts if "auto" not in Path(v).name.lower()]
    return _vtt_to_text(Path((manual or vtts)[0]), start, end)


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
    p.add_argument("--transcript", choices=["whisper", "subs", "none"],
                   default="whisper", help="transcript source (default: whisper)")
    p.add_argument("--whisper-model", default="large-v3",
                   help="faster-whisper model: tiny|base|small|medium|large-v3|"
                        "distil-large-v3 (default: large-v3; distil-large-v3 is "
                        "faster, English)")
    p.add_argument("--device", default="auto", help="whisper device: auto|cuda|cpu")
    p.add_argument("--lang", default="en", help="language hint (default: en; '' = auto)")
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

        # 2) normalize to clean mono WAV at the target sample rate
        ref_wav = target / "reference.wav"
        sys.stderr.write("[yt] converting to mono WAV...\n")
        _run([ffmpeg, "-y", "-i", wavs[0], "-ac", "1", "-ar", str(args.sr), str(ref_wav)])

        # 3) transcript
        if args.transcript == "whisper":
            text = _whisper_transcribe(ref_wav, args.whisper_model, args.device, args.lang)
        elif args.transcript == "subs":
            text = _subs_transcribe(ytdlp, args.url, tmp, args.lang, start, end)
        else:
            text = ""

        (target / "reference.txt").write_text(text, encoding="utf-8")

        secs = (end - start) if start is not None else None
        sys.stderr.write(
            f"[yt] done -> {ref_wav}" + (f" ({secs:.1f}s)" if secs else "")
            + f"\n[yt] transcript: {text[:80]!r}\n")
        if not text:
            sys.stderr.write("[yt] reference.txt is EMPTY — fill it in to match the clip.\n")
        else:
            sys.stderr.write("[yt] review reference.txt so it matches the audio exactly.\n")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
