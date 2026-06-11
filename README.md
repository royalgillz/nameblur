# NameBlur

Local-first desktop tool that anonymizes spoken names in audio and video.
Instead of beeping or muting, NameBlur replaces each spoken name with a
natural-sounding synthesized word ("the teacher", "the patient"),
loudness-matched and crossfaded into the original audio. The video stream is
copied bit-exact, so there is no quality loss. Everything runs locally —
nothing is uploaded anywhere.

## Status

Early development. The command-line pipeline works end to end
(transcribe → detect names → review → synthesize replacements → splice →
re-export). A desktop review app (Tauri + Svelte) is in progress under
`desktop/`: waveform and transcript views, per-detection accept/reject with
replacement-word choice, A/B preview of original vs edited audio, progress
and cancellation for long jobs.

### Desktop app (development)

The app talks to a local Python sidecar (`nameblur serve`) over HTTP on
127.0.0.1 with a per-launch token; nothing listens externally. To run it you
need Rust and Node in addition to the Python environment:

```
uv sync
cd desktop
npm install
npm run tauri dev
```

`wavesurfer.js` is vendored under `desktop/vendor/` (some networks corrupt
its registry tarball; the vendored build is packed from the upstream 7.12.7
tag).

## How it works

1. Extract the audio track to lossless WAV.
2. Transcribe with Whisper and refine word timestamps with forced alignment.
   Long recordings are processed in silence-aligned chunks with progress
   reporting; interrupted runs resume where they stopped.
3. Detect person names with GLiNER, then sweep the transcript for variants it
   missed — possessives, nicknames, misspellings — plus everything in your
   persistent name dictionary (`nameblur names add "..."`). A review step
   precedes any edit.
4. Synthesize a replacement word per unique name (Kokoro TTS), the same word
   for every occurrence of that name.
5. Splice replacements into the PCM audio with crossfades, pitch-preserving
   time fitting and EBU R128 loudness matching.
6. Re-encode the audio track once and remux. The video stream is copied
   bit-exact, and other audio tracks, subtitles, chapters and metadata are
   preserved in place.

## License

MIT — see [LICENSE](LICENSE).
