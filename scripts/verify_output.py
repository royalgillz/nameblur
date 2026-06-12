"""Phase 1 gate checks for an anonymized output file.

Verifies:
1. The video bitstream is byte-identical to the original (md5 of -c:v copy).
2. Container durations match within one video frame.
3. Detection timestamps vs ground truth (alignment error, pad removed).

Usage:
  uv run python scripts/verify_output.py ORIGINAL ANONYMIZED \
      --ground-truth testdata/ground_truth.json --detections file.detections.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from nameblur.detect import BOUNDARY_PAD_S
from nameblur.media import ffmpeg_path, probe


def video_md5(path: str) -> str:
    proc = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-v", "error",
         "-i", path, "-map", "0:v:0", "-c", "copy", "-f", "md5", "-"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"video md5 failed for {path}: {proc.stderr}")
    return proc.stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("original")
    ap.add_argument("anonymized")
    ap.add_argument("--ground-truth")
    ap.add_argument("--detections")
    ap.add_argument("--frame-rate", type=float, default=25.0)
    args = ap.parse_args()

    failed = False

    info_orig = probe(args.original)
    if info_orig.has_video:
        md5_orig, md5_anon = video_md5(args.original), video_md5(args.anonymized)
        same = md5_orig == md5_anon
        print(f"[{'PASS' if same else 'FAIL'}] video bitstream identical: {md5_orig}")
        failed |= not same
    else:
        print("[skip] no video stream (audio-only input)")

    d_orig = info_orig.duration
    d_anon = probe(args.anonymized).duration
    frame = 1.0 / args.frame_rate
    ok = abs(d_orig - d_anon) <= frame
    print(f"[{'PASS' if ok else 'FAIL'}] duration {d_orig:.3f}s -> {d_anon:.3f}s "
          f"(delta {abs(d_orig - d_anon) * 1000:.1f} ms, allowed {frame * 1000:.0f} ms)")
    failed |= not ok

    if args.ground_truth and args.detections:
        gt = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))["names"]
        det = json.loads(Path(args.detections).read_text(encoding="utf-8"))["detections"]
        matched = 0
        errors = []
        for g in gt:
            # best-overlapping detection, pad removed before comparing
            best, best_err = None, None
            for d in det:
                ds, de = d["start"] + BOUNDARY_PAD_S, d["end"] - BOUNDARY_PAD_S
                if de > g["start"] and ds < g["end"]:
                    err = max(abs(ds - g["start"]), abs(de - g["end"]))
                    if best_err is None or err < best_err:
                        best, best_err = d, err
            if best is None:
                print(f"[FAIL] missed name: {g['name']} at {g['start']:.2f}s")
                failed = True
            else:
                matched += 1
                errors.append(best_err)
                print(f"[ok]   {g['name']} at {g['start']:.3f}s: boundary error "
                      f"{best_err * 1000:.0f} ms (detected as '{best['matched_text']}')")
        if errors:
            print(f"recall {matched}/{len(gt)}, max boundary error {max(errors) * 1000:.0f} ms, "
                  f"mean {sum(errors) / len(errors) * 1000:.0f} ms")

    print("GATE:", "FAIL" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
