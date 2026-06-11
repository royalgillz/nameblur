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
        ("o'brien", "O'Brien"),
        ("ANNA.", "Anna"),
        # honorifics are stripped; bare ones are not names at all
        ("Mr. William", "William"),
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
    ],
)
def test_canonical_name(raw, expected):
    assert canonical_name(raw) == expected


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
