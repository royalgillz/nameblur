"""Export a listening snippet per detection, plus a ground-truth template.

For measuring word-boundary error on real speech: each detection becomes a
short WAV (detection span + context) for quick auditing, and the template
JSON is prefilled with the detected boundaries (pad removed). Correct the
start/end values by ear (e.g. in Audacity, against the original file), save
the file as <name>.ground_truth.json, then run scripts/verify_output.py with
--ground-truth to get the error numbers.

Usage:
  uv run python scripts/snip_detections.py MEDIA DETECTIONS.json [-o OUTDIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from nameblur.detect import BOUNDARY_PAD_S
from nameblur.media import run_ffmpeg
from nameblur.schema import DetectionDocument

CONTEXT_S = 0.7


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("media")
    ap.add_argument("detections")
    ap.add_argument("-o", "--outdir", default=None, help="default: <media dir>/snips")
    args = ap.parse_args()

    doc = DetectionDocument.load(args.detections)
    media = Path(args.media)
    outdir = Path(args.outdir) if args.outdir else media.parent / "snips"
    outdir.mkdir(parents=True, exist_ok=True)

    template = {"names": []}
    for det in doc.detections:
        start = max(0.0, det.start - CONTEXT_S)
        dur = (det.end + CONTEXT_S) - start
        safe = "".join(c if c.isalnum() else "_" for c in det.name)
        snip = outdir / f"det{det.id:03d}_{safe}_{det.start:.2f}s.wav"
        run_ffmpeg(
            [
                "-ss", f"{start:.3f}",
                "-t", f"{dur:.3f}",
                "-i", str(media),
                "-map", f"0:a:{doc.audio_index}",
                "-acodec", "pcm_s16le",
                str(snip),
            ]
        )
        template["names"].append(
            {
                "name": det.name,
                "matched_text": det.matched_text,
                "snippet": snip.name,
                # detected boundaries with the pad removed; correct these by ear
                "start": round(det.start + BOUNDARY_PAD_S, 3),
                "end": round(det.end - BOUNDARY_PAD_S, 3),
            }
        )
        print(f"wrote {snip}")

    tpl_path = outdir / "ground_truth_template.json"
    tpl_path.write_text(json.dumps(template, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {tpl_path}")
    print("Fix start/end by ear, save as ground_truth.json, then run verify_output.py "
          "with --ground-truth.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
