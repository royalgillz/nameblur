"""Guess which diarized speaker carries which detected name.

Two signals, in order of strength:
  - self-introduction: a name right after "this is" / "my name is" / "I'm"
    belongs to the speaker of that very segment (care coordinators open calls
    with "Hi, this is Bianca from ...").
  - address: any other spoken name usually refers to someone else on the
    call; with exactly two speakers that pins it to the other one.

The result pre-fills the transcript's speaker_names; the reviewer can always
rename a speaker in the UI, which overwrites these guesses.
"""

from __future__ import annotations

import re

INTRO_WEIGHT = 3
ADDRESS_WEIGHT = 1

_INTRO_RE = re.compile(
    r"(?:\bmy name is|\bmy name's|\bthis is|\bi am|\bi'm|\byou(?:'re| are) speaking with)\s*$",
    re.IGNORECASE,
)


def _is_intro(segment_text: str, matched_text: str) -> bool:
    """Does any occurrence of the name in this segment follow an intro cue?"""
    low = segment_text.lower()
    needle = matched_text.lower()
    start = 0
    while True:
        pos = low.find(needle, start)
        if pos < 0:
            return False
        if _INTRO_RE.search(segment_text[:pos].strip()):
            return True
        start = pos + 1


def infer_speaker_names(segments, speakers, detections) -> dict[str, str]:
    """{speaker id ("S1"): canonical name} from detections + speaker turns.

    `segments` and `speakers` are parallel (speaker may be None for music or
    silence); `detections` carry the canonical name, matched text and times.
    """
    known = [s for s in dict.fromkeys(speakers) if s is not None]
    if not known:
        return {}

    votes: dict[tuple[str, str], int] = {}
    for det in detections:
        mid = (det.start + det.end) / 2
        speaker = None
        seg_text = ""
        for seg, spk in zip(segments, speakers):
            if seg.start <= mid <= seg.end:
                speaker = spk
                seg_text = seg.text
                break
        if speaker is None:
            continue
        if _is_intro(seg_text, det.matched_text):
            key = (speaker, det.name)
            votes[key] = votes.get(key, 0) + INTRO_WEIGHT
        elif len(known) == 2:
            other = known[0] if speaker == known[1] else known[1]
            key = (other, det.name)
            votes[key] = votes.get(key, 0) + ADDRESS_WEIGHT

    # strongest votes first; every speaker and every name used at most once
    assigned: dict[str, str] = {}
    used_names: set[str] = set()
    for (speaker, name), _score in sorted(votes.items(), key=lambda kv: -kv[1]):
        if speaker in assigned or name in used_names:
            continue
        assigned[speaker] = name
        used_names.add(name)
    return assigned
