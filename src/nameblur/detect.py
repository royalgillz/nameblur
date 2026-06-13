"""Person-name detection over the aligned transcript (GLiNER)."""

from __future__ import annotations

import re
from pathlib import Path

from .schema import Detection, DetectionDocument
from .transcribe import Transcript, Word

DEFAULT_GLINER_MODEL = "urchade/gliner_medium-v2.1"
DEFAULT_THRESHOLD = 0.4
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Padding applied around the aligned word boundaries when cutting, to absorb
# residual alignment error. The splice engine snaps these to zero crossings.
BOUNDARY_PAD_S = 0.04


# GLiNER labels these "person" in conversational speech, but they are not
# names. Confidence does not separate them (pronouns can score higher than
# real names), so they are filtered outright.
PRONOUNS = frozenset(
    "i you we me it he she they us him her them myself yourself everyone "
    "everybody someone somebody anyone anybody nobody sir ma'am madam "
    "mister".split()
)
# Stripped from the front of names ("Mr. Walter" -> "Walter"); dropped
# entirely when nothing follows ("Nurse", "Doctor").
HONORIFICS = frozenset(
    "mr mrs ms mx miss dr prof rev fr sgt capt lt col gen det sen rep "
    "mister doctor nurse professor officer judge coach pastor father "
    "brother sister aunt uncle".split()
)
# "your granddaughter", "my supervisor", "primary care doctor": GLiNER tags
# relational/role phrases as person too. A phrase that is only these words
# (once leading possessives are stripped) is not a name.
POSSESSIVES = frozenset("my your his her our their".split())
ROLE_WORDS = frozenset(
    "primary care health home doctor nurse supervisor coordinator manager "
    "boss teacher therapist pharmacist specialist caregiver caretaker "
    "patient grandmother grandfather granddaughter grandson grandma grandpa "
    "mom mother dad father son daughter brother sister aunt uncle cousin "
    "wife husband partner friend neighbor poa medical assistant".split()
)


def _is_pronoun_contraction(token: str) -> bool:
    """ "I'm", "I've", "you're", "it's" — the part before the apostrophe is
    a pronoun, so the token is prose, not a name."""
    base = re.split(r"['’]", token)[0].lower()
    return base in PRONOUNS


def canonical_name(text: str) -> str:
    """ "Mr. John's," -> "John" — groups surface variants of one name.
    Returns "" for things that are not usable as a name (pronouns, bare
    honorifics, digit strings)."""
    t = re.sub(r"[\"'‘’“”.,!?;:]+$", "", text.strip())
    t = re.sub(r"(?:'s|’s)$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"^[\"'‘’“”]+", "", t)
    tokens = t.split()
    while tokens and (
        tokens[0].rstrip(".").lower() in (HONORIFICS | POSSESSIVES)
        or _is_pronoun_contraction(tokens[0])
    ):
        tokens = tokens[1:]
    t = " ".join(tokens).strip()
    if not t or not any(c.isalpha() for c in t):
        return ""
    # Whisper capitalizes real names; a lowercase word mid-phrase is prose
    # GLiNER swept up ("I'm sorry", "I've spoken to him").
    if any(tok[:1].islower() for tok in tokens):
        return ""
    if t.lower() in PRONOUNS:
        return ""
    if all(tok.rstrip(".").lower() in ROLE_WORDS for tok in t.split()):
        return ""
    return t.title()


def _segment_text_with_offsets(words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    """Join the aligned words into one string, recording each word's char span.

    Built from the word list (not segment.text) so char offsets map back to
    timestamped words exactly.
    """
    parts: list[str] = []
    spans: list[tuple[int, int]] = []
    pos = 0
    for w in words:
        if parts:
            pos += 1  # the joining space
        spans.append((pos, pos + len(w.text)))
        parts.append(w.text)
        pos += len(w.text)
    return " ".join(parts), spans


def detect_names(
    transcript: Transcript,
    source: str,
    audio_index: int,
    sample_rate: int,
    duration: float,
    model_name: str = DEFAULT_GLINER_MODEL,
    threshold: float = DEFAULT_THRESHOLD,
    dictionary: list[tuple[str, list[str]]] | None = None,
) -> DetectionDocument:
    from gliner import GLiNER

    model = GLiNER.from_pretrained(model_name, cache_dir=str(PROJECT_ROOT / "models" / "gliner"))

    doc = DetectionDocument(
        source=source, audio_index=audio_index, sample_rate=sample_rate, duration=duration
    )

    det_id = 0
    by_segment: dict[int, list[Word]] = {}
    for w in transcript.words:
        by_segment.setdefault(w.segment_id, []).append(w)

    for seg in transcript.segments:
        words = by_segment.get(seg.id, [])
        if not words:
            continue
        text, spans = _segment_text_with_offsets(words)
        entities = model.predict_entities(text, labels=["person"], threshold=threshold)

        for ent in entities:
            name = canonical_name(ent["text"])
            if not name:
                continue  # pronoun, bare honorific or digit string
            # All aligned words overlapping the entity's char span.
            hit = [
                w
                for w, (ws, we) in zip(words, spans)
                if ws < ent["end"] and we > ent["start"]
            ]
            if not hit:
                continue
            start = min(w.start for w in hit)
            end = max(w.end for w in hit)
            ctx_lo = max(0, ent["start"] - 40)
            ctx_hi = min(len(text), ent["end"] + 40)
            doc.detections.append(
                Detection(
                    id=det_id,
                    name=name,
                    matched_text=ent["text"],
                    start=round(max(0.0, start - BOUNDARY_PAD_S), 3),
                    end=round(min(duration, end + BOUNDARY_PAD_S), 3),
                    confidence=round(float(ent["score"]), 3),
                    context=f"…{text[ctx_lo:ctx_hi]}…",
                )
            )
            det_id += 1

    # Second pass: possessives, nicknames, misspellings and user-dictionary
    # names that the NER model missed. Also merges adjacent same-name spans.
    from .fuzzy import augment_detections

    augment_detections(doc, transcript, dictionary or [])

    doc.assign_default_replacements()
    return doc


# Looser than the detection layer's 90: a saved key only picks the
# replacement word for an already-detected name, so a near-miss spelling
# ("Kaila" vs transcribed "Kayla" = 89.3) should still attach.
ATTACH_FUZZY_THRESHOLD = 85.0


def attach_saved_replacements(doc: DetectionDocument, saved: dict[str, str]) -> None:
    """Apply user-saved replacement words ({lowercase name: word}).

    The saved key is often shorter or spelled differently than the canonical
    detection name (dictionary "Priya" vs transcribed "Priya Quinn" or
    "Prya Quinn"), so match exact first, then by name token, then fuzzily
    per token.
    """
    if not saved:
        return
    from rapidfuzz.distance import JaroWinkler

    for name in doc.replacements:
        tokens = [t.lower() for t in name.split()]
        word = saved.get(name.lower())
        if word is None:
            word = next((w for key, w in saved.items() if key in tokens), None)
        if word is None:
            word = next(
                (
                    w
                    for key, w in saved.items()
                    if any(
                        JaroWinkler.normalized_similarity(key, tok) * 100.0
                        >= ATTACH_FUZZY_THRESHOLD
                        for tok in tokens
                    )
                ),
                None,
            )
        if word:
            doc.replacements[name] = word
