"""Second detection pass: catch name variants the NER model missed.

GLiNER finds names it can recognize in context; this layer then sweeps the
whole transcript for possessives, nicknames and misspellings of those names —
plus everything in the user's persistent dictionary. Matches here are
deliberately conservative and carry a `source` tag plus lower confidence, so
the reviewer can see exactly why each one fired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schema import Detection, DetectionDocument
from .transcribe import Transcript, Word

FUZZY_THRESHOLD = 90.0  # Jaro-Winkler similarity x100; catches transpositions
MIN_FUZZY_LEN = 3
# Same-name matches closer together than this merge into one span, so
# "William H. Ryan" becomes a single replacement, not three. Wide enough to
# bridge a spoken middle initial between first and last name.
MERGE_GAP_S = 0.75
BOUNDARY_PAD_S = 0.04  # keep in sync with detect.BOUNDARY_PAD_S

CONF_DICTIONARY = 0.95
CONF_EXACT = 0.9
CONF_EXACT_LOWERCASE = 0.6
CONF_NICKNAME = 0.7

# Name tokens that double as everyday English words. A lowercase transcript
# token matching one of these is almost certainly the everyday word; title-case
# occurrences are still matched.
COMMON_WORD_NAMES = frozenset(
    "will bill mark art gene may june rose grace jack drew chase pat sue bob don "
    "ray jay dawn hope faith penny summer autumn august dick frank rich josh "
    "norm grant herb hazel iris ivy olive amber crystal daisy destiny".split()
)

_STRIP_RE = re.compile(r"^[\"'‘’“”(\[]+|[\"'‘’“”.,!?;:)\]]+$")
_POSSESSIVE_RE = re.compile(r"(?:'s|’s)$", re.IGNORECASE)
_SENTENCE_END_RE = re.compile(r"[.!?…]$")


@dataclass(frozen=True)
class NameTarget:
    canonical: str  # groups variants; keys the replacements dict
    kind: str  # "dictionary" | "alias" | "exact" | "nickname"


def strip_token(text: str) -> str:
    """Remove surrounding punctuation and a possessive suffix."""
    t = _STRIP_RE.sub("", text.strip())
    return _POSSESSIVE_RE.sub("", t)


def _is_title_case(token: str) -> bool:
    return bool(token) and token[0].isupper()


def build_targets(
    ner_names: list[str], dictionary: list[tuple[str, list[str]]]
) -> dict[str, NameTarget]:
    """Lowercase variant -> target. Variants are the name tokens themselves,
    explicit aliases, and nickname relations in both directions."""
    from nicknames import NickNamer

    nn = NickNamer()
    targets: dict[str, NameTarget] = {}

    def put(variant: str, canonical: str, kind: str) -> None:
        key = variant.lower()
        if key and key not in targets:
            targets[key] = NameTarget(canonical=canonical, kind=kind)

    def expand(canonical: str, tokens: list[str], token_kind: str) -> None:
        for tok in tokens:
            put(tok, canonical, token_kind)
            low = tok.lower()
            for nick in nn.nicknames_of(low) | nn.canonicals_of(low):
                put(nick, canonical, "nickname")

    # Dictionary entries first: deliberate user input outranks NER grouping.
    for name, aliases in dictionary:
        expand(name, name.split(), "dictionary")
        for alias in aliases:
            put(alias, name, "alias")
    for name in ner_names:
        expand(name, name.split(), "exact")

    return targets


def fold_canonicals(detections: list[Detection]) -> None:
    """Fold partial-name canonicals into the full name ("Ryan" -> "Ryan
    Ortiz") so one person keeps one replacement throughout. Only when the
    token maps to exactly one multi-word name — ambiguity stays split."""
    multi = {d.name for d in detections if " " in d.name}
    single = {d.name for d in detections if " " not in d.name}
    mapping: dict[str, str] = {}
    for name in single:
        owners = {m for m in multi if name.lower() in (t.lower() for t in m.split())}
        if len(owners) == 1:
            mapping[name] = owners.pop()
    for det in detections:
        if det.name in mapping:
            det.name = mapping[det.name]


def _sentence_initial_flags(words: list[Word]) -> list[bool]:
    flags: list[bool] = []
    prev: Word | None = None
    for w in words:
        if prev is None or prev.segment_id != w.segment_id:
            flags.append(True)
        else:
            flags.append(bool(_SENTENCE_END_RE.search(prev.text)))
        prev = w
    return flags


def _match_word(
    token: str, targets: dict[str, NameTarget], sentence_initial: bool
) -> tuple[NameTarget, str, float] | None:
    """-> (target, source, confidence) or None."""
    stripped = strip_token(token)
    if not stripped:
        return None
    key = stripped.lower()
    title = _is_title_case(stripped)

    target = targets.get(key)
    if target is not None:
        if target.kind == "dictionary" and (title or key not in COMMON_WORD_NAMES):
            return target, "dictionary", CONF_DICTIONARY
        if target.kind == "alias":
            # Aliases are deliberate, but often short nickname-like words:
            # require the capitalization to look like a name.
            if title:
                return target, "dictionary", CONF_DICTIONARY
            return None
        if target.kind == "exact":
            if title:
                return target, "ner", CONF_EXACT
            if key not in COMMON_WORD_NAMES and len(key) >= 4:
                return target, "ner", CONF_EXACT_LOWERCASE
            return None
        if target.kind == "nickname":
            if title and not sentence_initial:
                return target, "nickname", CONF_NICKNAME
            return None

    # Misspellings: fuzzy match against the variant keys. Guarded hard —
    # title case, not at a sentence start, minimum length. Jaro-Winkler
    # because mistranscriptions are mostly transpositions/near-misses.
    if not title or sentence_initial or len(key) < MIN_FUZZY_LEN:
        return None
    from rapidfuzz import process
    from rapidfuzz.distance import JaroWinkler

    found = process.extractOne(
        key,
        targets.keys(),
        scorer=JaroWinkler.normalized_similarity,
        score_cutoff=FUZZY_THRESHOLD / 100.0,
    )
    if found is None:
        return None
    variant, similarity, _ = found
    score = similarity * 100.0
    target = targets[variant]
    confidence = 0.5 + 0.3 * (score - FUZZY_THRESHOLD) / (100.0 - FUZZY_THRESHOLD)
    return target, "fuzzy", confidence


def _context(words: list[Word], idx: int, radius: int = 5) -> str:
    lo, hi = max(0, idx - radius), min(len(words), idx + radius + 1)
    return "…" + " ".join(w.text for w in words[lo:hi]) + "…"


def merge_adjacent(detections: list[Detection], gap_s: float = MERGE_GAP_S) -> list[Detection]:
    """Merge same-name detections separated by less than gap_s (covers middle
    initials and split first/last names). Output is sorted and re-numbered."""
    ordered = sorted(detections, key=lambda d: (d.start, d.end))
    merged: list[Detection] = []
    for det in ordered:
        prev = merged[-1] if merged else None
        if prev is not None and prev.name == det.name and det.start - prev.end < gap_s:
            prev.end = max(prev.end, det.end)
            if det.matched_text not in prev.matched_text:
                prev.matched_text = f"{prev.matched_text} {det.matched_text}"
            prev.confidence = max(prev.confidence, det.confidence)
            prev.apply = prev.apply or det.apply
            continue
        merged.append(det)
    for i, det in enumerate(merged):
        det.id = i
    return merged


def augment_detections(
    doc: DetectionDocument,
    transcript: Transcript,
    dictionary: list[tuple[str, list[str]]],
    threshold: float = FUZZY_THRESHOLD,  # noqa: ARG001 - reserved for CLI tuning
) -> int:
    """Add dictionary/nickname/fuzzy matches to doc.detections, merge adjacent
    spans and re-number. Returns how many new detections the sweep added."""
    fold_canonicals(doc.detections)
    ner_names = sorted({d.name for d in doc.detections})
    targets = build_targets(ner_names, dictionary)
    if not targets:
        doc.detections = merge_adjacent(doc.detections)
        return 0

    covered = [(d.start, d.end) for d in doc.detections]

    def already_covered(w: Word) -> bool:
        return any(s <= w.start and w.end <= e for s, e in covered)

    words = transcript.words
    initial = _sentence_initial_flags(words)
    added = 0
    for i, w in enumerate(words):
        if already_covered(w):
            continue
        m = _match_word(w.text, targets, initial[i])
        if m is None:
            continue
        target, source, confidence = m
        doc.detections.append(
            Detection(
                id=-1,  # renumbered in merge_adjacent
                name=target.canonical,
                matched_text=w.text,
                start=round(max(0.0, w.start - BOUNDARY_PAD_S), 3),
                end=round(min(doc.duration, w.end + BOUNDARY_PAD_S), 3),
                confidence=round(confidence, 3),
                context=_context(words, i),
                source=source,
            )
        )
        added += 1

    doc.detections = merge_adjacent(doc.detections)
    return added
