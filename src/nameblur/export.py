"""Re-encode the edited audio once and remux with every other stream copied.

The edited track takes the replaced stream's position, language, title and
default flag, so players see the same file layout as before. Video, other
audio tracks, subtitles, attachments, chapters and global metadata are copied
untouched.
"""

from __future__ import annotations

from pathlib import Path

from .media import AudioStreamInfo, MediaError, MediaInfo, run_ffmpeg

# Encoders selected to stay within an LGPL ffmpeg configuration.
_MP4_FAMILY = (".mp4", ".mov", ".m4a", ".m4v")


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


def _is_mp4_chapter_track(stream: dict) -> bool:
    """mp4/mov chapters live in a hidden timed-text data track
    (bin_data, codec tag 'text'). Real data tracks (e.g. tmcd) differ."""
    return (
        stream.get("codec_type") == "data"
        and stream.get("codec_name") == "bin_data"
        and stream.get("codec_tag_string") == "text"
    )


def _video_track_timescale(streams: list[dict]) -> str | None:
    """The mp4/mov track timescale of the main video stream ('1/15360' ->
    '15360'). Re-deriving it on mux can round timestamps and flip CFR to VFR,
    so the original value is passed through."""
    for s in streams:
        if (
            s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic", 0)
        ):
            time_base = s.get("time_base", "")
            if "/" in time_base:
                return time_base.split("/", 1)[1]
            return None
    return None


def export(
    info: MediaInfo,
    edited_wav: str | Path,
    output_path: str | Path,
    audio_index: int = 0,
) -> Path:
    """Mux: every original stream copied in place, except the target audio
    stream, which is replaced by the edited track in the same position."""
    output_path = Path(output_path)
    if output_path.suffix.lower() != info.path.suffix.lower():
        raise MediaError(
            f"output container must match input ({info.path.suffix} -> {output_path.suffix}); "
            "changing container family risks timebase/VFR issues"
        )
    src_audio = info.audio_streams[audio_index]
    streams = info.raw.get("streams", [])

    args = ["-i", str(info.path), "-i", str(edited_wav)]
    for s in streams:
        idx = int(s["index"])
        if idx == src_audio.index:
            args += ["-map", "1:a:0"]
        elif _is_mp4_chapter_track(s):
            # -map_chapters recreates this hidden track; mapping it too
            # would duplicate it.
            continue
        else:
            args += ["-map", f"0:{idx}"]

    # Stream order is preserved, so the edited track sits at the same
    # audio position as the stream it replaces.
    out_stream = f"a:{audio_index}"
    args += ["-c", "copy", *_encoder_args(src_audio, out_stream)]

    src_stream = next(s for s in streams if int(s["index"]) == src_audio.index)
    tags = src_stream.get("tags") or {}
    for key in ("language", "title"):
        if tags.get(key):
            args += [f"-metadata:s:{out_stream}", f"{key}={tags[key]}"]
    if (src_stream.get("disposition") or {}).get("default"):
        args += [f"-disposition:{out_stream}", "default"]

    args += ["-map_metadata", "0", "-map_chapters", "0"]

    if output_path.suffix.lower() in _MP4_FAMILY:
        timescale = _video_track_timescale(streams)
        if timescale:
            args += ["-video_track_timescale", timescale]
        args += ["-movflags", "+faststart"]
    args.append(str(output_path))
    run_ffmpeg(args)
    return output_path
