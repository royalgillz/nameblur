"""ffmpeg/ffprobe discovery, stream probing, and audio extraction."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class MediaError(RuntimeError):
    pass


def _find_tool(name: str) -> str:
    # Prefer the project-local binary in tools/, fall back to PATH.
    local = list(PROJECT_ROOT.glob(f"tools/**/{name}.exe")) + list(
        PROJECT_ROOT.glob(f"tools/**/{name}")
    )
    if local:
        return str(local[0])
    on_path = shutil.which(name)
    if on_path:
        return on_path
    raise MediaError(
        f"{name} not found. Place a build under {PROJECT_ROOT / 'tools'} or add it to PATH."
    )


def ffmpeg_path() -> str:
    return _find_tool("ffmpeg")


def ffprobe_path() -> str:
    return _find_tool("ffprobe")


def run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    cmd = [ffmpeg_path(), "-hide_banner", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise MediaError(f"ffmpeg failed ({proc.returncode}):\n{' '.join(cmd)}\n{proc.stderr}")
    return proc


@dataclass
class AudioStreamInfo:
    index: int  # absolute stream index in the container
    audio_index: int  # index among audio streams only
    codec: str
    sample_rate: int
    channels: int
    bit_rate: int | None  # bits/s, None if the container doesn't report it
    duration: float | None


@dataclass
class MediaInfo:
    path: Path
    container: str
    duration: float
    has_video: bool
    audio_streams: list[AudioStreamInfo]
    raw: dict


def probe(path: str | Path) -> MediaInfo:
    path = Path(path)
    if not path.exists():
        raise MediaError(f"input file not found: {path}")
    cmd = [
        ffprobe_path(),
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise MediaError(f"ffprobe failed: {proc.stderr}")
    raw = json.loads(proc.stdout)

    fmt = raw.get("format", {})
    streams = raw.get("streams", [])
    audio_streams = []
    audio_ordinal = 0
    for s in streams:
        if s.get("codec_type") == "audio":
            audio_streams.append(
                AudioStreamInfo(
                    index=int(s["index"]),
                    audio_index=audio_ordinal,
                    codec=s.get("codec_name", "unknown"),
                    sample_rate=int(s.get("sample_rate", 0)),
                    channels=int(s.get("channels", 0)),
                    bit_rate=int(s["bit_rate"]) if s.get("bit_rate") else None,
                    duration=float(s["duration"]) if s.get("duration") else None,
                )
            )
            audio_ordinal += 1

    if not audio_streams:
        raise MediaError(f"no audio stream in {path}")

    return MediaInfo(
        path=path,
        container=fmt.get("format_name", ""),
        duration=float(fmt.get("duration", 0.0)),
        has_video=any(
            s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) == 0
            for s in streams
        ),
        audio_streams=audio_streams,
        raw=raw,
    )


def extract_audio_wav(
    input_path: str | Path,
    output_wav: str | Path,
    audio_index: int = 0,
    sample_rate: int | None = None,
    channels: int | None = None,
) -> Path:
    """Decode one audio stream to PCM WAV. Sample rate/channels follow the source
    unless overridden."""
    output_wav = Path(output_wav)
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-i", str(input_path),
        "-map", f"0:a:{audio_index}",
        "-vn",
        "-acodec", "pcm_s16le",
    ]
    if sample_rate:
        args += ["-ar", str(sample_rate)]
    if channels:
        args += ["-ac", str(channels)]
    args.append(str(output_wav))
    run_ffmpeg(args)
    return output_wav
