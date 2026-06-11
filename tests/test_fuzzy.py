"""Fuzzy/nickname/dictionary matching over a synthetic transcript."""

from nameblur.fuzzy import (
    augment_detections,
    build_targets,
    merge_adjacent,
    strip_token,
)
from nameblur.schema import Detection, DetectionDocument
from nameblur.transcribe import Transcript, TranscriptSegment, Word


def make_transcript(token_lists: list[list[str]]) -> Transcript:
    """Each inner list is one segment; words get 0.4 s each, 0.1 s apart."""
    segments, words = [], []
    t = 0.0
    for seg_id, tokens in enumerate(token_lists):
        start = t
        for tok in tokens:
            words.append(Word(text=tok, start=t, end=t + 0.4, score=0.9, segment_id=seg_id))
            t += 0.5
        segments.append(
            TranscriptSegment(id=seg_id, text=" ".join(tokens), start=start, end=t - 0.1)
        )
    return Transcript(language="en", segments=segments, words=words)


def make_doc(transcript: Transcript, detected: list[tuple[str, str]]) -> DetectionDocument:
    """detected: (canonical, exact transcript token) pairs already found by NER."""
    doc = DetectionDocument(source="x", audio_index=0, sample_rate=16000,
                            duration=transcript.segments[-1].end + 1.0)
    for i, (canonical, token) in enumerate(detected):
        w = next(w for w in transcript.words if w.text == token)
        doc.detections.append(
            Detection(id=i, name=canonical, matched_text=token,
                      start=round(w.start - 0.04, 3), end=round(w.end + 0.04, 3),
                      confidence=0.8, context="", source="ner")
        )
    return doc


def test_strip_token():
    assert strip_token("John's") == "John"
    assert strip_token("John’s,") == "John"
    assert strip_token('"Mary!"') == "Mary"
    assert strip_token("plain") == "plain"


def test_build_targets_includes_nicknames_both_directions():
    targets = build_targets(["Robert"], [])
    assert targets["robert"].canonical == "Robert"
    assert targets["bob"].canonical == "Robert"
    assert targets["bob"].kind == "nickname"
    # reverse direction: NER found the nickname, transcript has the full name
    targets = build_targets(["Bob"], [])
    assert targets["robert"].canonical == "Bob"


def test_possessive_of_detected_name_is_caught():
    tr = make_transcript([["I", "saw", "John", "today"], ["that", "is", "John's", "car"]])
    doc = make_doc(tr, [("John", "John")])
    added = augment_detections(doc, tr, [])
    assert added == 1
    extra = [d for d in doc.detections if d.matched_text == "John's"]
    assert len(extra) == 1
    assert extra[0].name == "John"
    assert extra[0].source == "ner"


def test_nickname_of_detected_name_is_caught_mid_sentence():
    tr = make_transcript([["Robert", "spoke", "first"], ["we", "asked", "Bobby", "about", "it"]])
    doc = make_doc(tr, [("Robert", "Robert")])
    added = augment_detections(doc, tr, [])
    assert added == 1
    hit = next(d for d in doc.detections if d.matched_text == "Bobby")
    assert hit.name == "Robert" and hit.source == "nickname"


def test_nickname_not_matched_at_sentence_start():
    # "Will you ..." at a sentence start must not fire even with William known
    tr = make_transcript([["Will", "you", "join", "us"]])
    doc = make_doc(make_transcript([["William", "left"]]), [("William", "William")])
    doc.duration = 10.0
    added = augment_detections(doc, tr, [])
    assert added == 0


def test_lowercase_common_word_not_matched():
    tr = make_transcript([["she", "will", "mark", "the", "bill"]])
    doc = make_doc(make_transcript([["Will", "and", "Mark", "met"]]),
                   [("Will", "Will"), ("Mark", "Mark")])
    doc.duration = 10.0
    assert augment_detections(doc, tr, []) == 0


def test_misspelling_fuzzy_match():
    tr = make_transcript([["John", "called", "us"], ["then", "Jhon", "arrived"]])
    doc = make_doc(tr, [("John", "John")])
    added = augment_detections(doc, tr, [])
    assert added == 1
    hit = next(d for d in doc.detections if d.matched_text == "Jhon")
    assert hit.name == "John" and hit.source == "fuzzy"
    assert hit.confidence < 0.9


def test_dictionary_name_matched_without_ner():
    tr = make_transcript([["meeting", "with", "Sehajdeep", "tomorrow"]])
    doc = make_doc(tr, [])
    added = augment_detections(doc, tr, [("Sehajdeep Gill", ["Sehaj"])])
    assert added == 1
    hit = doc.detections[0]
    assert hit.name == "Sehajdeep Gill" and hit.source == "dictionary"


def test_dictionary_alias_requires_title_case():
    tr = make_transcript([["ask", "Sehaj", "about", "sehaj", "stuff"]])
    doc = make_doc(tr, [])
    added = augment_detections(doc, tr, [("Sehajdeep Gill", ["Sehaj"])])
    assert added == 1
    assert doc.detections[0].matched_text == "Sehaj"


def test_adjacent_same_name_tokens_merge_into_one_span():
    tr = make_transcript([["report", "by", "William", "H", "Ryan", "today"]])
    doc = make_doc(tr, [])
    augment_detections(doc, tr, [("William Ryan", [])])
    spans = [d for d in doc.detections if d.name == "William Ryan"]
    assert len(spans) == 1
    # one span covering William through Ryan, middle initial included
    william = next(w for w in tr.words if w.text == "William")
    ryan = next(w for w in tr.words if w.text == "Ryan")
    assert spans[0].start <= william.start and spans[0].end >= ryan.end
    assert "William" in spans[0].matched_text and "Ryan" in spans[0].matched_text


def test_merge_keeps_distinct_names_apart():
    a = Detection(id=0, name="John", matched_text="John", start=1.0, end=1.5,
                  confidence=0.9, context="")
    b = Detection(id=1, name="Mary", matched_text="Mary", start=1.6, end=2.1,
                  confidence=0.9, context="")
    merged = merge_adjacent([a, b])
    assert len(merged) == 2


def test_existing_detections_not_duplicated():
    tr = make_transcript([["I", "saw", "John", "today"]])
    doc = make_doc(tr, [("John", "John")])
    added = augment_detections(doc, tr, [])
    assert added == 0
    assert len(doc.detections) == 1


def test_partial_names_fold_into_full_name():
    tr = make_transcript(
        [["Ryan", "Ortiz", "called"], ["then", "Ryan", "answered", "again"]]
    )
    doc = make_doc(tr, [])
    ryan_ortiz = Detection(id=0, name="Ryan Ortiz", matched_text="Ryan Ortiz",
                           start=0.0, end=0.9, confidence=0.9, context="")
    lone_ryan = Detection(id=1, name="Ryan", matched_text="Ryan",
                          start=2.0, end=2.4, confidence=0.6, context="")
    doc.detections = [ryan_ortiz, lone_ryan]
    augment_detections(doc, tr, [])
    assert {d.name for d in doc.detections} == {"Ryan Ortiz"}


def test_ambiguous_partial_name_stays_split():
    doc = DetectionDocument(source="x", audio_index=0, sample_rate=16000, duration=20.0)
    doc.detections = [
        Detection(id=0, name="Ryan Ortiz", matched_text="Ryan Ortiz",
                  start=0.0, end=0.9, confidence=0.9, context=""),
        Detection(id=1, name="Ryan Gill", matched_text="Ryan Gill",
                  start=5.0, end=5.9, confidence=0.9, context=""),
        Detection(id=2, name="Ryan", matched_text="Ryan",
                  start=10.0, end=10.4, confidence=0.6, context=""),
    ]
    from nameblur.fuzzy import fold_canonicals

    fold_canonicals(doc.detections)
    assert any(d.name == "Ryan" for d in doc.detections)


def test_replacements_cover_augmented_names():
    tr = make_transcript([["meeting", "with", "Sehajdeep", "tomorrow"]])
    doc = make_doc(tr, [])
    augment_detections(doc, tr, [("Sehajdeep Gill", [])])
    doc.assign_default_replacements()
    assert "Sehajdeep Gill" in doc.replacements
