# NameBlur

Local-first desktop tool that anonymizes spoken names in audio and video.
Instead of beeping or muting, NameBlur replaces each spoken name with a
natural-sounding synthesized word ("the teacher", "the patient"),
loudness-matched and crossfaded into the original audio. The video stream is
copied bit-exact, so there is no quality loss. Everything runs locally —
nothing is uploaded anywhere.

## Status

Early development. Current focus: command-line proof of concept of the full
pipeline (transcribe → detect names → synthesize replacements → splice →
re-export).

## How it works

1. Extract the audio track to lossless WAV.
2. Transcribe with Whisper and refine word timestamps with forced alignment.
3. Detect person names with GLiNER, plus a review step before anything is cut.
4. Synthesize a replacement word per unique name (Kokoro TTS).
5. Splice replacements into the PCM audio with crossfades and EBU R128
   loudness matching.
6. Re-encode the audio track once and remux with the original video stream
   copied (`-c:v copy`).

## License

MIT — see [LICENSE](LICENSE).
