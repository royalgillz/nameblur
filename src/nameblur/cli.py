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
    from .transcribe import SAMPLE_RATE, engine_label, names_context, transcribe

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

    # Dictionary + filename hints come before transcription so the expected
    # names can bias the Qwen3-ASR engine via its context string.
    dictionary: list[tuple[str, list[str]]] = []
    saved_replacements: dict[str, str] = {}
    if not args.no_dictionary:
        from .namedict import load_entries

        entries = load_entries()
        dictionary = [(e.name, e.aliases) for e in entries]
        saved_replacements = {
            e.name.lower(): e.replacement for e in entries if e.replacement
        }
        if dictionary:
            print(f"name dictionary: {len(dictionary)} entries")

    # names encoded in the file name itself (filename_rules.json)
    import json as _json

    from .filerules import name_hints

    try:
        hints = name_hints(args.input)
    except (ValueError, _json.JSONDecodeError, OSError) as exc:
        hints = []
        print(f"warning: filename rules ignored (bad file): {exc}")
    if hints:
        print("file name matches a naming rule: "
              + ", ".join(f"{n} -> \"{r}\"" for n, r in hints))
    for hint_name, hint_repl in hints:
        if all(hint_name.lower() != n.lower() for n, _ in dictionary):
            dictionary.append((hint_name, []))
        saved_replacements.setdefault(hint_name.lower(), hint_repl)

    with tempfile.TemporaryDirectory(prefix="nameblur_") as tmp:
        wav = extract_audio_wav(
            args.input, Path(tmp) / "audio.wav", args.audio_index,
            sample_rate=SAMPLE_RATE, channels=1,
        )
        print(f"transcribing with {engine_label(args.model)}...")
        transcript = transcribe(
            wav,
            model_name=args.model,
            chunk_target_s=args.chunk_minutes * 60.0,
            checkpoint=checkpoint,
            context=names_context(
                n for name, aliases in dictionary for n in (name, *aliases)
            ),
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
            dictionary=dictionary,
        )
        from .detect import attach_saved_replacements

        attach_saved_replacements(doc, saved_replacements)

    out = Path(args.output) if args.output else Path(args.input).with_suffix(".detections.json")
    doc.save(out)
    checkpoint.discard()  # the partial transcript has served its purpose
    print(f"\n{len(doc.detections)} detections across {len(doc.replacements)} unique names:")
    for name, repl in doc.replacements.items():
        dets = [d for d in doc.detections if d.name == name]
        sources = sorted({d.source for d in dets})
        print(f"  {name} ({len(dets)}x, via {'/'.join(sources)}) -> \"{repl}\"")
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
            squeeze = f", squeeze {r.squeeze:.2f}x" if r.squeeze > 1.0 else ""
            print(f"  {r.start_s:8.2f}s  {r.name} -> \"{r.replacement}\" "
                  f"(gain {r.gain_db:+.1f} dB, fit {r.tts_fit:.2f}{squeeze}){note}")
        export(info, Path(tmp) / "edited.wav", out, audio_index=doc.audio_index)

    print(f"\nwrote {out}")
    return 0


def cmd_names(args: argparse.Namespace) -> int:
    from .namedict import NameEntry, dictionary_path, load_entries, save_entries

    entries = load_entries()

    if args.names_command == "list":
        if not entries:
            print(f"name dictionary is empty ({dictionary_path()})")
            return 0
        print(f"name dictionary ({dictionary_path()}):")
        for e in entries:
            alias_note = f"  (aliases: {', '.join(e.aliases)})" if e.aliases else ""
            repl_note = f"  -> \"{e.replacement}\"" if e.replacement else ""
            print(f"  {e.name}{alias_note}{repl_note}")
        return 0

    if args.names_command == "add":
        existing = next((e for e in entries if e.name.lower() == args.name.lower()), None)
        if existing is not None:
            for alias in args.alias:
                if alias.lower() not in (a.lower() for a in existing.aliases):
                    existing.aliases.append(alias)
            if args.replacement is not None:
                existing.replacement = args.replacement.strip() or None
            print(f"updated \"{existing.name}\"")
        else:
            entries.append(
                NameEntry(
                    name=args.name,
                    aliases=list(args.alias),
                    replacement=(args.replacement or "").strip() or None,
                )
            )
            print(f"added \"{args.name}\"")
        save_entries(entries)
        return 0

    if args.names_command == "remove":
        kept = [e for e in entries if e.name.lower() != args.name.lower()]
        if len(kept) == len(entries):
            print(f"\"{args.name}\" not in the dictionary")
            return 1
        save_entries(kept)
        print(f"removed \"{args.name}\"")
        return 0

    raise AssertionError(f"unhandled names command {args.names_command}")


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(host=args.host, port=args.port, parent_pid=args.parent_pid)
    return 0


def main(argv: list[str] | None = None) -> int:
    _setup_environment()
    parser = argparse.ArgumentParser(prog="nameblur",
                                     description="Replace spoken names with synthesized words")
    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="transcribe and detect names, write detections JSON")
    p_an.add_argument("input")
    p_an.add_argument("-o", "--output", help="detections JSON path")
    p_an.add_argument("--model", default="small",
                      help="whisper model size (small/medium/large-v3-turbo) or "
                           "qwen3-asr-0.6b / qwen3-asr-1.7b (default: small)")
    p_an.add_argument("--audio-index", type=int, default=0)
    p_an.add_argument("--threshold", type=float, default=0.4, help="NER confidence threshold")
    p_an.add_argument("--chunk-minutes", type=float, default=10.0,
                      help="target transcription chunk length for long files (default: 10)")
    p_an.add_argument("--no-resume", action="store_true",
                      help="ignore any partial transcript left by an interrupted run")
    p_an.add_argument("--no-dictionary", action="store_true",
                      help="skip the persistent user name dictionary")
    p_an.set_defaults(func=cmd_analyze)

    p_ap = sub.add_parser("apply", help="synthesize, splice and export using a detections JSON")
    p_ap.add_argument("input")
    p_ap.add_argument("detections")
    p_ap.add_argument("-o", "--output")
    p_ap.add_argument("--voice", help="kokoro voice id (default: af_sarah)")
    p_ap.set_defaults(func=cmd_apply)

    p_nm = sub.add_parser("names", help="manage the persistent user name dictionary")
    nm_sub = p_nm.add_subparsers(dest="names_command", required=True)
    nm_sub.add_parser("list", help="show all dictionary entries")
    p_add = nm_sub.add_parser("add", help="add a name (or aliases to an existing one)")
    p_add.add_argument("name")
    p_add.add_argument("--alias", action="append", default=[],
                       help="alternate spelling/nickname; repeatable")
    p_add.add_argument("--replacement",
                       help="always replace this name with this word (e.g. \"care coordinator\")")
    p_rm = nm_sub.add_parser("remove", help="remove a name")
    p_rm.add_argument("name")
    p_nm.set_defaults(func=cmd_names)

    p_sv = sub.add_parser("serve", help="run the local HTTP server the desktop UI talks to")
    p_sv.add_argument("--host", default="127.0.0.1")
    p_sv.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    p_sv.add_argument("--parent-pid", type=int, default=None,
                      help="exit when this process dies (set by the desktop app)")
    p_sv.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
