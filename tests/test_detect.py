import pytest

from nameblur.detect import _segment_text_with_offsets, canonical_name
from nameblur.transcribe import Word


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("John", "John"),
        ("John's", "John"),
        ("John’s,", "John"),
        ('"Mary!"', "Mary"),
        ("O'BRIEN.", "O'Brien"),
        ("ANNA.", "Anna"),
        # honorifics are stripped; bare ones are not names at all
        ("Mr. Walter", "Walter"),
        ("Dr. Smith's", "Smith"),
        ("Nurse Johnson", "Johnson"),
        ("Nurse", ""),
        ("Doctor", ""),
        # pronouns and digit strings are not names (GLiNER mislabels these
        # in conversational speech)
        ("I", ""),
        ("You", ""),
        ("it", ""),
        ("Sir", ""),
        ("787-543-0440", ""),
        # relational/role phrases are not names either
        ("your granddaughter", ""),
        ("Your Grandmother's", ""),
        ("my supervisor", ""),
        ("Primary Care Doctor", ""),
        ("her caregiver", ""),
        ("POA", ""),
        # but a possessive before a real name still yields the name
        ("my Walter", "Walter"),
        # pronoun contractions and lowercase prose are not names; whisper
        # capitalizes the real thing
        ("I'm sorry.", ""),
        ("I'm", ""),
        ("I've spoken to him", ""),
        ("the medical assistant", ""),
        ("I'm Jordan Blake", "Jordan Blake"),
        ("Mr. Less", "Less"),
    ],
)
def test_canonical_name(raw, expected):
    assert canonical_name(raw) == expected


def test_attach_saved_replacements_matches_exact_token_and_fuzzy():
    from nameblur.detect import attach_saved_replacements
    from nameblur.schema import DetectionDocument

    doc = DetectionDocument(
        source="x", audio_index=0, sample_rate=16000, duration=10.0,
        replacements={
            "Priya Quinn": "the boss",       # token match on "Priya"
            "Kayla Brooks": "the teacher",   # fuzzy match "Kaila" ~ "Kayla"
            "Marco Lane": "the doctor",      # no saved key: untouched
            "Dana": "the nurse",             # exact match
        },
        detections=[],
    )
    attach_saved_replacements(
        doc, {"priya": "the patient", "kaila": "CC", "dana": "the auditor"}
    )
    assert doc.replacements == {
        "Priya Quinn": "the patient",
        "Kayla Brooks": "CC",
        "Marco Lane": "the doctor",
        "Dana": "the auditor",
    }


def test_segment_text_offsets_map_back_to_words():
    words = [
        Word("My", 0.0, 0.2, 1.0, 0),
        Word("name", 0.2, 0.5, 1.0, 0),
        Word("is", 0.5, 0.6, 1.0, 0),
        Word("John.", 0.6, 1.0, 1.0, 0),
    ]
    text, spans = _segment_text_with_offsets(words)
    assert text == "My name is John."
    for w, (lo, hi) in zip(words, spans):
        assert text[lo:hi] == w.text
