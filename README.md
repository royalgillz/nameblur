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

## File-name conventions

If your recordings encode who is on the call in the file name (many intake and
care-coordination workflows do), NameBlur can read that and assign names and
replacement words automatically. Describe the layout once in
`filename_rules.json` in the per-user config directory (Windows:
`%APPDATA%\nameblur`, macOS: `~/Library/Application Support/nameblur`,
Linux: `$XDG_CONFIG_HOME/nameblur`):

```json
{
  "version": 1,
  "rules": [
    {
      "name": "care-coordination call",
      "pattern": "{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}",
      "replacements": {
        "patient_first": "the patient",
        "cc_first": "CC"
      }
    }
  ]
}
```

With that rule, a file named `20Apr2026_ccm01_Sehaj_G_Bob.mp3` is parsed as
date `20Apr2026`, call type `ccm01`, patient `Sehaj` and care coordinator
`Bob` — so "Sehaj" is caught even if NER misses him and becomes
"the patient", and "Bob" becomes "CC". Notes on the pattern syntax:

- Tokens are separated by `_`. `{field}` captures one token; anything else is
  a literal that must match (case-insensitive).
- Only fields listed under `replacements` turn into name assignments; the
  rest (`{date}`, `{call_type}`, …) just describe the layout.
- The first rule that fits a file's name wins; add one rule per variant.
- A field whose name starts with `date` must contain a digit, so ordinary
  multi-word file names don't match by accident.
- Short replacement words splice better: a long phrase has to be sped up to
  fit the gap a short name left ("CC" beats "care coordinator").

Files that match no rule (or no rules file at all) are processed exactly as
before.

## License

MIT — see [LICENSE](LICENSE).
