"""Local HTTP server for the desktop UI (the Tauri sidecar).

Binds 127.0.0.1 only. Every request must carry the session token the server
prints on startup (header `X-NameBlur-Token`, or `?token=` for endpoints the
webview reaches through plain <audio>/EventSource elements that can't set
headers). The token is generated per launch, so nothing else on the machine
can drive the pipeline.

The desktop app spawns this process and reads one JSON line from stdout:
    {"port": 54321, "token": "..."}
If --parent-pid is given, the server exits as soon as that process dies, so a
crashed or force-killed UI never leaves an orphaned Python behind.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from .jobs import JobManager
from .media import MediaError, extract_audio_wav, probe
from .schema import DEFAULT_REPLACEMENT_POOL, Detection, DetectionDocument

PREVIEW_PAD_S = 2.5  # context around a detection in A/B previews


# ---------------------------------------------------------------- request DTOs

class ProbeRequest(BaseModel):
    path: str


class AnalyzeRequest(BaseModel):
    path: str
    model: str = "small"
    audio_index: int = 0
    threshold: float = 0.4
    # where detections/transcript JSONs go; None = next to the input file
    output_dir: str | None = None
    # label who speaks when (requires a Hugging Face token in the keychain)
    diarize: bool = False
    # Finer than the CLI default on purpose: chunks are the progress ticks,
    # pause/cancel points and checkpoint grain of the UI. Cuts land on silence,
    # so transcription quality is unaffected.
    chunk_minutes: float = 1.0
    use_dictionary: bool = True
    resume: bool = True


class ApplyRequest(BaseModel):
    path: str
    detections_path: str
    output_path: str | None = None
    voice: str | None = None


class SaveDetectionsRequest(BaseModel):
    path: str
    document: dict


class SaveTranscriptRequest(BaseModel):
    path: str
    document: dict


class SettingsRequest(BaseModel):
    hf_token: str | None = None


class PreviewRequest(BaseModel):
    path: str
    audio_index: int = 0
    name: str
    replacement: str
    start: float
    end: float
    voice: str | None = None


class NameRequest(BaseModel):
    name: str
    aliases: list[str] = []
    replacement: str | None = None
    # merge semantics by default (CLI-style "add alias"); the dictionary
    # editor sends replace=True so removing an alias actually sticks
    replace: bool = False


class FileRulesRequest(BaseModel):
    rules: list[dict]


MEDIA_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".m4a", ".mp3", ".wav", ".flac", ".webm", ".ogg",
}


# ---------------------------------------------------------------- app factory

def create_app(token: str) -> FastAPI:
    app = FastAPI(title="nameblur", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # localhost-only bind; the token is the real gate
        allow_methods=["*"],
        allow_headers=["*"],
    )

    jobs = JobManager()
    cache_dir = Path(tempfile.mkdtemp(prefix="nameblur_ui_"))
    atexit.register(shutil.rmtree, cache_dir, ignore_errors=True)
    extract_lock = threading.Lock()

    def require_token(request: Request, token_qs: str | None = Query(None, alias="token")):
        supplied = request.headers.get("x-nameblur-token") or token_qs
        if supplied != token:
            raise HTTPException(status_code=401, detail="missing or bad token")

    auth = [Depends(require_token)]

    def resolve_media(path_str: str) -> Path:
        p = Path(path_str)
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"file not found: {path_str}")
        return p

    def playback_wav(path: Path, audio_index: int) -> Path:
        """Extract (once) the audio stream as PCM WAV for waveform + playback +
        previews. Keyed by file identity so a re-exported file re-extracts."""
        st = path.stat()
        key = hashlib.sha1(
            f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{audio_index}".encode()
        ).hexdigest()[:24]
        wav = cache_dir / f"{key}.wav"
        if wav.exists():
            return wav
        with extract_lock:
            if not wav.exists():
                try:
                    extract_audio_wav(path, wav, audio_index)
                except MediaError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
        return wav

    # ------------------------------------------------------------------ basics

    @app.get("/health", dependencies=auth)
    def health() -> dict:
        return {"ok": True}

    @app.post("/media/probe", dependencies=auth)
    def media_probe(req: ProbeRequest) -> dict:
        path = resolve_media(req.path)
        try:
            info = probe(path)
        except MediaError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "path": str(info.path),
            "container": info.container,
            "duration": info.duration,
            "has_video": info.has_video,
            "audio_streams": [asdict(s) for s in info.audio_streams],
        }

    @app.get("/media/audio", dependencies=auth)
    def media_audio(path: str, audio_index: int = 0):
        wav = playback_wav(resolve_media(path), audio_index)
        return FileResponse(wav, media_type="audio/wav")

    @app.get("/media/list", dependencies=auth)
    def media_list(dir: str, output_dir: str | None = None) -> dict:
        d = Path(dir)
        if not d.is_dir():
            raise HTTPException(status_code=404, detail=f"not a folder: {dir}")
        out_dir = Path(output_dir) if output_dir else d / "anonymous_calls"
        files = []
        for p in sorted(d.iterdir()):
            if not p.is_file() or p.suffix.lower() not in MEDIA_EXTENSIONS:
                continue
            files.append(
                {
                    "path": str(p),
                    "name": p.name,
                    "has_detections": (out_dir / f"{p.stem}.detections.json").exists()
                    or p.with_suffix(".detections.json").exists(),
                    "has_output": (out_dir / f"{p.stem}.anonymized{p.suffix}").exists(),
                }
            )
        return {"dir": str(d), "output_dir": str(out_dir), "files": files}

    @app.get("/media/peaks", dependencies=auth)
    def media_peaks(path: str, audio_index: int = 0, buckets: int = 2000) -> dict:
        wav = playback_wav(resolve_media(path), audio_index)
        info = sf.info(str(wav))
        frames = info.frames
        buckets = max(16, min(buckets, 20000))
        per = max(1, frames // buckets)
        mins: list[float] = []
        maxs: list[float] = []
        with sf.SoundFile(str(wav)) as f:
            while True:
                block = f.read(per * 64, dtype="float32", always_2d=True)
                if len(block) == 0:
                    break
                mono = block.mean(axis=1)
                n = (len(mono) // per) * per
                if n:
                    chunks = mono[:n].reshape(-1, per)
                    mins.extend(np.round(chunks.min(axis=1), 4).tolist())
                    maxs.extend(np.round(chunks.max(axis=1), 4).tolist())
                tail = mono[n:]
                if len(tail) and len(block) < per * 64:
                    mins.append(round(float(tail.min()), 4))
                    maxs.append(round(float(tail.max()), 4))
        return {
            "duration": frames / info.samplerate,
            "sample_rate": info.samplerate,
            "min": mins,
            "max": maxs,
        }

    # -------------------------------------------------------------- detections

    @app.get("/detections", dependencies=auth)
    def detections_get(path: str) -> dict:
        p = Path(path)
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"no detections file at {path}")
        try:
            doc = DetectionDocument.load(p)
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return asdict(doc)

    @app.put("/detections", dependencies=auth)
    def detections_put(req: SaveDetectionsRequest) -> dict:
        data = dict(req.document)
        try:
            detections = [Detection(**d) for d in data.pop("detections", [])]
            doc = DetectionDocument(
                detections=detections, **{k: v for k, v in data.items() if k != "version"}
            )
        except TypeError as exc:
            raise HTTPException(status_code=422, detail=f"bad document: {exc}") from exc
        doc.save(req.path)
        return {"saved": req.path}

    @app.get("/replacement-pool", dependencies=auth)
    def replacement_pool() -> dict:
        return {"words": DEFAULT_REPLACEMENT_POOL}

    @app.get("/transcript", dependencies=auth)
    def transcript_get(path: str) -> dict:
        p = Path(path)
        if not p.is_file():
            raise HTTPException(status_code=404, detail=f"no transcript file at {path}")
        return json.loads(p.read_text(encoding="utf-8"))

    @app.put("/transcript", dependencies=auth)
    def transcript_put(req: SaveTranscriptRequest) -> dict:
        # persists speaker renames; same trust model as PUT /detections
        Path(req.path).write_text(
            json.dumps(req.document, ensure_ascii=False), encoding="utf-8"
        )
        return {"saved": req.path}

    # ---------------------------------------------------------------- settings

    @app.get("/settings", dependencies=auth)
    def settings_get() -> dict:
        from .diarize import get_hf_token

        return {"has_hf_token": bool(get_hf_token())}

    @app.put("/settings", dependencies=auth)
    def settings_put(req: SettingsRequest) -> dict:
        from .diarize import get_hf_token, set_hf_token

        set_hf_token(req.hf_token)
        return {"has_hf_token": bool(get_hf_token())}

    # -------------------------------------------------------------------- jobs

    @app.post("/jobs/analyze", dependencies=auth)
    def jobs_analyze(req: AnalyzeRequest) -> dict:
        path = resolve_media(req.path)

        def run(job):
            from .chunking import Checkpoint, checkpoint_path_for
            from .detect import detect_names
            from .transcribe import SAMPLE_RATE, engine_label, names_context, transcribe

            info = probe(path)
            stream = info.audio_streams[req.audio_index]
            job.emit("progress", stage="probe", fraction=0.0,
                     message=f"{info.container}, {info.duration:.1f}s")

            st = path.stat()
            checkpoint = Checkpoint(
                checkpoint_path_for(path),
                fingerprint={
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "model": req.model,
                    "audio_index": req.audio_index,
                    "chunk_minutes": req.chunk_minutes,
                },
                resume=req.resume,
            )

            # Dictionary + filename hints are gathered before transcription so
            # the expected names can bias the Qwen3-ASR engine via its context.
            dictionary: list[tuple[str, list[str]]] = []
            saved_replacements: dict[str, str] = {}
            if req.use_dictionary:
                from .namedict import load_entries

                entries = load_entries()
                dictionary = [(e.name, e.aliases) for e in entries]
                saved_replacements = {
                    e.name.lower(): e.replacement for e in entries if e.replacement
                }

            # names encoded in the file name itself (filename_rules.json)
            from .filerules import name_hints

            try:
                hints = name_hints(path)
            except (ValueError, json.JSONDecodeError, OSError) as exc:
                hints = []
                job.emit("log", message=f"filename rules ignored (bad file): {exc}")
            if hints:
                job.emit("log", message="file name matches a naming rule: " + ", ".join(
                    f"{n} -> \"{r}\"" for n, r in hints
                ))
            for hint_name, hint_repl in hints:
                if all(hint_name.lower() != n.lower() for n, _ in dictionary):
                    dictionary.append((hint_name, []))
                saved_replacements.setdefault(hint_name.lower(), hint_repl)

            with tempfile.TemporaryDirectory(prefix="nameblur_") as tmp:
                wav = extract_audio_wav(
                    path, Path(tmp) / "audio.wav", req.audio_index,
                    sample_rate=SAMPLE_RATE, channels=1,
                )
                job.emit("progress", stage="transcribe", fraction=0.0,
                         message=f"transcribing with {engine_label(req.model)}")
                transcript = transcribe(
                    wav,
                    model_name=req.model,
                    chunk_target_s=req.chunk_minutes * 60.0,
                    checkpoint=checkpoint,
                    context=names_context(
                        n for name, aliases in dictionary for n in (name, *aliases)
                    ),
                    on_progress=lambda msg: job.emit("log", message=msg),
                    on_fraction=lambda f: job.emit(
                        "progress", stage="transcribe", fraction=f
                    ),
                    check_cancel=job.check_cancelled,
                )
                job.check_cancelled()

                speakers: list[str | None] | None = None
                if req.diarize:
                    from .diarize import assign_speakers, diarize, get_hf_token

                    hf_token = get_hf_token()
                    if not hf_token:
                        job.emit("log", message="speaker labels skipped: "
                                 "no Hugging Face token saved (see Settings)")
                    else:
                        job.emit("progress", stage="diarize", fraction=None,
                                 message="separating speakers")
                        try:
                            turns = diarize(
                                wav, hf_token,
                                on_progress=lambda m: job.emit("log", message=m),
                            )
                            speakers = assign_speakers(transcript.segments, turns)
                        except Exception as exc:  # never lose the analysis over labels
                            job.emit("log", message=f"speaker labels failed: {exc}")
                job.check_cancelled()

                job.emit("progress", stage="detect", fraction=None,
                         message="detecting person names")
                doc = detect_names(
                    transcript,
                    source=str(path.resolve()),
                    audio_index=req.audio_index,
                    sample_rate=stream.sample_rate,
                    duration=info.duration,
                    threshold=req.threshold,
                    dictionary=dictionary,
                )
                # the user's saved replacement for a name beats the default pool
                from .detect import attach_saved_replacements

                attach_saved_replacements(doc, saved_replacements)
            job.check_cancelled()

            out_dir = Path(req.output_dir) if req.output_dir else path.parent
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / f"{path.stem}.detections.json"
            doc.save(out)
            transcript_path = out_dir / f"{path.stem}.transcript.json"
            seg_dicts = [asdict(s) for s in transcript.segments]
            speaker_names: dict[str, str] = {}
            if speakers is not None:
                for seg_dict, speaker in zip(seg_dicts, speakers):
                    seg_dict["speaker"] = speaker
                from .speakers import infer_speaker_names

                speaker_names = infer_speaker_names(
                    transcript.segments, speakers, doc.detections
                )
                if speaker_names:
                    job.emit("log", message="speakers recognized: " + ", ".join(
                        f"{s} = {n}" for s, n in sorted(speaker_names.items())
                    ))
            transcript_path.write_text(
                json.dumps(
                    {
                        "language": transcript.language,
                        "segments": seg_dicts,
                        "words": [asdict(w) for w in transcript.words],
                        "speaker_names": speaker_names,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            checkpoint.discard()
            return {
                "detections_path": str(out),
                "transcript_path": str(transcript_path),
                "document": asdict(doc),
            }

        job = jobs.start("analyze", run)
        return {"job_id": job.id}

    @app.post("/jobs/apply", dependencies=auth)
    def jobs_apply(req: ApplyRequest) -> dict:
        path = resolve_media(req.path)
        try:
            doc = DetectionDocument.load(req.detections_path)
        except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        active = [d for d in doc.detections if d.apply]
        if not active:
            raise HTTPException(status_code=422, detail="no detections marked apply")

        out = (
            Path(req.output_path)
            if req.output_path
            else path.with_stem(path.stem + ".anonymized")
        )
        if out.resolve() == path.resolve():
            raise HTTPException(
                status_code=422, detail="output would overwrite the original recording"
            )
        out.parent.mkdir(parents=True, exist_ok=True)

        def run(job):
            from .export import export
            from .splice import splice_replacements

            info = probe(path)
            with tempfile.TemporaryDirectory(prefix="nameblur_") as tmp:
                job.emit("progress", stage="extract", fraction=0.0,
                         message="extracting audio")
                wav = extract_audio_wav(path, Path(tmp) / "audio.wav", doc.audio_index)
                job.check_cancelled()

                def on_splice(i: int, total: int) -> None:
                    job.check_cancelled()
                    job.emit("progress", stage="splice", fraction=i / total,
                             message=f"splicing {i + 1}/{total}")

                reports = splice_replacements(
                    wav, doc, Path(tmp) / "edited.wav",
                    voice=req.voice, on_progress=on_splice,
                )
                for r in reports:
                    job.emit("log", message=(
                        f"{r.start_s:.2f}s {r.name} -> \"{r.replacement}\" "
                        f"(gain {r.gain_db:+.1f} dB, fit {r.tts_fit:.2f})"
                    ))
                job.check_cancelled()
                job.emit("progress", stage="export", fraction=None,
                         message="re-encoding audio and muxing")
                export(info, Path(tmp) / "edited.wav", out, audio_index=doc.audio_index)
            return {"output_path": str(out), "reports": [asdict(r) for r in reports]}

        job = jobs.start("apply", run)
        return {"job_id": job.id}

    @app.get("/jobs/{job_id}", dependencies=auth)
    def job_get(job_id: str) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="no such job")
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "result": job.result,
            "error": job.error,
        }

    @app.get("/jobs/{job_id}/events", dependencies=auth)
    def job_events(job_id: str, after: int = -1):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="no such job")

        def stream():
            for ev in job.follow(after=after):
                payload = {"seq": ev.seq, "type": ev.type, **ev.data}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            final = {"type": "status", "status": job.status, "result": job.result,
                     "error": job.error}
            yield f"data: {json.dumps(final, ensure_ascii=False)}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.post("/jobs/{job_id}/cancel", dependencies=auth)
    def job_cancel(job_id: str) -> dict:
        return {"cancelled": jobs.cancel(job_id)}

    @app.post("/jobs/{job_id}/pause", dependencies=auth)
    def job_pause(job_id: str) -> dict:
        return {"paused": jobs.set_paused(job_id, True)}

    @app.post("/jobs/{job_id}/resume", dependencies=auth)
    def job_resume(job_id: str) -> dict:
        return {"resumed": jobs.set_paused(job_id, False)}

    # ----------------------------------------------------------------- preview

    @app.post("/preview", dependencies=auth)
    def preview(req: PreviewRequest):
        """Splice one replacement into a short window around the detection and
        return the edited snippet as WAV. The 'original' side of the A/B is
        just the same window of /media/audio, played client-side."""
        from .splice import splice_replacements

        path = resolve_media(req.path)
        wav = playback_wav(path, req.audio_index)
        info = sf.info(str(wav))
        sr = info.samplerate
        w0 = max(0.0, req.start - PREVIEW_PAD_S)
        w1 = min(info.frames / sr, req.end + PREVIEW_PAD_S)
        if w1 <= w0 or req.end <= req.start:
            raise HTTPException(status_code=422, detail="bad detection window")

        snippet, _sr = sf.read(
            str(wav), dtype="float32", always_2d=True,
            start=int(w0 * sr), stop=int(w1 * sr),
        )
        with tempfile.TemporaryDirectory(prefix="nameblur_prev_") as tmp:
            snip_wav = Path(tmp) / "snippet.wav"
            sf.write(str(snip_wav), snippet, sr, subtype="PCM_16")
            doc = DetectionDocument(
                source=str(path),
                audio_index=req.audio_index,
                sample_rate=sr,
                duration=w1 - w0,
                replacements={req.name: req.replacement},
                detections=[
                    Detection(
                        id=0, name=req.name, matched_text=req.name,
                        start=req.start - w0, end=req.end - w0,
                        confidence=1.0, context="",
                    )
                ],
            )
            out_wav = Path(tmp) / "edited.wav"
            splice_replacements(snip_wav, doc, out_wav, voice=req.voice)
            data = out_wav.read_bytes()
        return Response(
            content=data,
            media_type="audio/wav",
            headers={"X-Window-Start": f"{w0:.3f}", "X-Window-End": f"{w1:.3f}"},
        )

    # --------------------------------------------------------- name dictionary

    @app.get("/names", dependencies=auth)
    def names_list() -> dict:
        from .namedict import load_entries

        return {"names": [asdict(e) for e in load_entries()]}

    @app.post("/names", dependencies=auth)
    def names_add(req: NameRequest) -> dict:
        from .namedict import NameEntry, load_entries, save_entries

        entries = load_entries()
        existing = next((e for e in entries if e.name.lower() == req.name.lower()), None)
        if existing is not None:
            if req.replace:
                existing.aliases = list(req.aliases)
            else:
                for alias in req.aliases:
                    if alias.lower() not in (a.lower() for a in existing.aliases):
                        existing.aliases.append(alias)
            if req.replacement is not None:
                existing.replacement = req.replacement.strip() or None
        else:
            entries.append(
                NameEntry(
                    name=req.name,
                    aliases=list(req.aliases),
                    replacement=(req.replacement or "").strip() or None,
                )
            )
        save_entries(entries)
        return {"names": [asdict(e) for e in entries]}

    @app.delete("/names/{name}", dependencies=auth)
    def names_remove(name: str) -> dict:
        from .namedict import load_entries, save_entries

        entries = load_entries()
        kept = [e for e in entries if e.name.lower() != name.lower()]
        if len(kept) == len(entries):
            raise HTTPException(status_code=404, detail=f"\"{name}\" not in dictionary")
        save_entries(kept)
        return {"names": [asdict(e) for e in kept]}

    # ------------------------------------------------------ file naming rules

    def rules_as_dicts(rules) -> list[dict]:
        return [
            {"name": r.name, "pattern": r.pattern, "replacements": r.replacements}
            for r in rules
        ]

    @app.get("/filerules", dependencies=auth)
    def filerules_get() -> dict:
        from .filerules import load_rules

        try:
            rules = load_rules()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"rules": rules_as_dicts(rules)}

    @app.put("/filerules", dependencies=auth)
    def filerules_put(req: FileRulesRequest) -> dict:
        from .filerules import Rule, save_rules

        rules = [
            Rule(
                name=str(r.get("name", "")),
                pattern=str(r.get("pattern", "")),
                replacements={str(k): str(v) for k, v in (r.get("replacements") or {}).items()},
            )
            for r in req.rules
            if r.get("pattern")
        ]
        save_rules(rules)
        return {"rules": rules_as_dicts(rules)}

    @app.get("/filerules/test", dependencies=auth)
    def filerules_test(filename: str) -> dict:
        """Live preview for the rules editor: what would this file name yield?"""
        from .filerules import name_hints

        try:
            hints = name_hints(filename)
        except (ValueError, json.JSONDecodeError, OSError):
            hints = []
        return {"hints": [{"name": n, "replacement": r} for n, r in hints]}

    return app


# ------------------------------------------------------------------- lifecycle

def _watch_parent(pid: int) -> None:
    """Exit when the parent process dies, so the sidecar can't be orphaned."""
    if sys.platform == "win32":
        import ctypes

        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            os._exit(0)
        ctypes.windll.kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        os._exit(0)
    else:
        import time

        while True:
            try:
                os.kill(pid, 0)
            except OSError:
                os._exit(0)
            time.sleep(2.0)


def serve(host: str = "127.0.0.1", port: int = 0, parent_pid: int | None = None) -> None:
    import uvicorn

    token = secrets.token_hex(16)
    app = create_app(token)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    actual_port = sock.getsockname()[1]

    if parent_pid:
        threading.Thread(target=_watch_parent, args=(parent_pid,), daemon=True).start()

    # The one line the desktop app waits for.
    print(json.dumps({"port": actual_port, "token": token}), flush=True)
    # Library prints (whisperx, HF, tqdm) must never write to this pipe again:
    # if the spawning shell stops reading it, a buffered flush dies with
    # EINVAL on Windows and takes the running job with it.
    sys.stdout = sys.stderr

    config = uvicorn.Config(app, log_level="warning")
    uvicorn.Server(config).run(sockets=[sock])
