"""Re-encode the edited audio once and remux with the video stream copied."""

from __future__ import annotations

from pathlib import Path

from .media import AudioStreamInfo, MediaError, MediaInfo, run_ffmpeg

# Encoders selected to stay within an LGPL ffmpeg configuration.
_LOSSLESS = {"pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "flac", "alac", "truehd"}


def _encoder_args(src: AudioStreamInfo, out_stream: str) -> list[str]:
    """Codec args for the replacement audio stream, derived from the source:
    lossless stays lossless, lossy re-encodes at >= the source bitrate."""
    codec = src.codec
    if codec.startswith("pcm_"):
        return [f"-c:{out_stream}", codec]
    if codec in ("flac",):
        return [f"-c:{out_stream}", "flac"]
    if codec in ("alac",):
        return [f"-c:{out_stream}", "alac"]

    src_kbps = (src.bit_rate or 0) // 1000
    if codec == "aac":
        kbps = max(src_kbps, 192)
        return [f"-c:{out_stream}", "aac", f"-b:{out_stream}", f"{kbps}k"]
    if codec == "mp3":
        kbps = max(src_kbps, 192)
        return [f"-c:{out_stream}", "libmp3lame", f"-b:{out_stream}", f"{kbps}k"]
    if codec == "opus":
        kbps = max(src_kbps, 128)
        return [f"-c:{out_stream}", "libopus", f"-b:{out_stream}", f"{kbps}k"]
    if codec == "vorbis":
        kbps = max(src_kbps, 160)
        return [f"-c:{out_stream}", "libvorbis", f"-b:{out_stream}", f"{kbps}k"]
    # Unknown source codec: AAC at a generous bitrate is the safe default.
    return [f"-c:{out_stream}", "aac", f"-b:{out_stream}", "256k"]


def export(
    info: MediaInfo,
    edited_wav: str | Path,
    output_path: str | Path,
    audio_index: int = 0,
) -> Path:
    """Mux: every original stream copied except the target audio stream,
    which is replaced by the edited track."""
    output_path = Path(output_path)
    if output_path.suffix.lower() != info.path.suffix.lower():
        raise MediaError(
            f"output container must match input ({info.path.suffix} -> {output_path.suffix}); "
            "changing container family risks timebase/VFR issues"
        )
    src_audio = info.audio_streams[audio_index]

    # The replacement audio is appended after all kept streams, so its output
    # audio position is (original audio count - the one removed) = last.
    new_audio_pos = len(info.audio_streams) - 1
    out_stream = f"a:{new_audio_pos}"

    args = [
        "-i", str(info.path),
        "-i", str(edited_wav),
        "-map", "0",
        "-map", f"-0:a:{audio_index}",
        "-map", "1:a:0",
        "-c", "copy",
        *_encoder_args(src_audio, out_stream),
        "-map_metadata", "0",
        "-map_chapters", "0",
    ]
    if output_path.suffix.lower() in (".mp4", ".mov", ".m4a", ".m4v"):
        args += ["-movflags", "+faststart"]
    args.append(str(output_path))
    run_ffmpeg(args)
    return output_path
