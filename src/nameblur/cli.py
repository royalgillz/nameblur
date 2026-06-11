"""Command-line interface.

Workflow:
    nameblur analyze recording.mp4          -> recording.detections.json
    (review/edit the JSON: replacements, per-detection apply flags)
    nameblur apply recording.mp4 recording.detections.json -> recording.anonymized.mp4
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _setup_environment() -> None:
    # Keep model downloads inside the project (gitignored) and make HTTPS work
    # on machines whose network intercepts TLS (campus/AV proxies).
    os.environ.setdefault("HF_HOME", str(PROJECT_ROOT / "models" / "hf"))
    try:
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass
    # whisperx shells out to a bare "ffmpeg"; make sure it finds the same
    # binary the rest of the pipeline uses.
    try:
        from .media import ffmpeg_path

        os.environ["PATH"] = str(Path(ffmpeg_path()).parent) + os.pathsep + os.environ["PATH"]
    except Exception:
        pass  # probe/extract will raise a clearer error later


def cmd_analyze(args: argparse.Namespace) -> int:
    from .chunking import Checkpoint, checkpoint_path_for
    from .detect import detect_names
    from .media import extract_audio_wav, probe
    from .transcribe import SAMPLE_RATE, transcribe

    info = probe(args.input)
    stream = info.audio_streams[args.audio_index]
    print(f"{info.path.name}: {info.container}, {info.duration:.1f}s, "
          f"audio {stream.codec} {stream.sample_rate} Hz x{stream.channels}")

    # Ties an interrupted run's partial transcript to this exact file+settings.
    st = info.path.stat()
    checkpoint = Checkpoint(
        checkpoint_path_for(args.input),
        fingerprint={
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            "model": args.model,
            "audio_index": args.audio_index,
            "chunk_minutes": args.chunk_minutes,
        },
        resume=not args.no_resume,
    )

    with tempfile.TemporaryDirectory(prefix="nameblur_") as tmp:
        wav = extract_audio_wav(
            args.input, Path(tmp) / "audio.wav", args.audio_index,
            sample_rate=SAMPLE_RATE, channels=1,
        )
        print(f"transcribing with whisper '{args.model}' (cpu int8)...")
        transcript = transcribe(
            wav,
            model_name=args.model,
            chunk_target_s=args.chunk_minutes * 60.0,
            checkpoint=checkpoint,
            on_progress=lambda msg: print(f"  {msg}", flush=True),
        )
        print(f"{len(transcript.words)} aligned words in {len(transcript.segments)} segments "
              f"({transcript.language})")

        print("detecting person names...")
        doc = detect_names(
            transcript,
            source=str(Path(args.input).resolve()),
            audio_index=args.audio_index,
            sample_rate=stream.sample_rate,
            duration=info.duration,
            threshold=args.threshold,
        )

    out = Path(args.output) if args.output else Path(args.input).with_suffix(".detections.json")
    doc.save(out)
    checkpoint.discard()  # the partial transcript has served its purpose
    print(f"\n{len(doc.detections)} detections across {len(doc.replacements)} unique names:")
    for name, repl in doc.replacements.items():
        count = sum(1 for d in doc.detections if d.name == name)
        print(f"  {name} ({count}x) -> \"{repl}\"")
    print(f"\nwrote {out}\nReview/edit it, then run: nameblur apply \"{args.input}\" \"{out}\"")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    from .export import export
    from .media import extract_audio_wav, probe
    from .schema import DetectionDocument
    from .splice import splice_replacements

    doc = DetectionDocument.load(args.detections)
    info = probe(args.input)
    active = [d for d in doc.detections if d.apply]
    if not active:
        print("no detections marked apply=true; nothing to do")
        return 1

    out = (
        Path(args.output)
        if args.output
        else Path(args.input).with_stem(Path(args.input).stem + ".anonymized")
    )

    with tempfile.TemporaryDirectory(prefix="nameblur_") as tmp:
        wav = extract_audio_wav(args.input, Path(tmp) / "audio.wav", doc.audio_index)
        print(f"splicing {len(active)} replacements...")
        reports = splice_replacements(
            wav, doc, Path(tmp) / "edited.wav", voice=args.voice
        )
        for r in reports:
            note = " [truncated]" if r.truncated else ""
            print(f"  {r.start_s:8.2f}s  {r.name} -> \"{r.replacement}\" "
                  f"(gain {r.gain_db:+.1f} dB, fit {r.tts_fit:.2f}){note}")
        export(info, Path(tmp) / "edited.wav", out, audio_index=doc.audio_index)

    print(f"\nwrote {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _setup_environment()
    parser = argparse.ArgumentParser(prog="nameblur",
                                     description="Replace spoken names with synthesized words")
    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="transcribe and detect names, write detections JSON")
    p_an.add_argument("input")
    p_an.add_argument("-o", "--output", help="detections JSON path")
    p_an.add_argument("--model", default="small", help="whisper model size (default: small)")
    p_an.add_argument("--audio-index", type=int, default=0)
    p_an.add_argument("--threshold", type=float, default=0.4, help="NER confidence threshold")
    p_an.add_argument("--chunk-minutes", type=float, default=10.0,
                      help="target transcription chunk length for long files (default: 10)")
    p_an.add_argument("--no-resume", action="store_true",
                      help="ignore any partial transcript left by an interrupted run")
    p_an.set_defaults(func=cmd_analyze)

    p_ap = sub.add_parser("apply", help="synthesize, splice and export using a detections JSON")
    p_ap.add_argument("input")
    p_ap.add_argument("detections")
    p_ap.add_argument("-o", "--output")
    p_ap.add_argument("--voice", help="kokoro voice id (default: af_sarah)")
    p_ap.set_defaults(func=cmd_apply)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
