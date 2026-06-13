import pytest

from nameblur.schema import Detection, DetectionDocument


def make_doc():
    doc = DetectionDocument(
        source="x.mp4", audio_index=0, sample_rate=48000, duration=60.0
    )
    doc.detections = [
        Detection(0, "John", "John's", 1.0, 1.4, 0.95, "…and John's dog…"),
        Detection(1, "Mary", "Mary", 5.0, 5.3, 0.91, "…with Mary today…"),
        Detection(2, "John", "John", 9.0, 9.3, 0.97, "…then John left…"),
    ]
    return doc


def test_round_trip(tmp_path):
    doc = make_doc()
    doc.assign_default_replacements()
    p = tmp_path / "d.json"
    doc.save(p)
    loaded = DetectionDocument.load(p)
    assert loaded == doc


def test_default_replacements_are_distinct_per_name():
    doc = make_doc()
    doc.assign_default_replacements()
    assert set(doc.replacements) == {"John", "Mary"}
    assert doc.replacements["John"] != doc.replacements["Mary"]


def test_default_replacements_are_neutral_person_labels():
    doc = make_doc()
    doc.assign_default_replacements()
    assert doc.replacements == {"John": "Person A", "Mary": "Person B"}


def test_default_replacements_skip_labels_already_in_use():
    doc = make_doc()
    doc.replacements = {"Mary": "Person A"}
    doc.assign_default_replacements()
    assert doc.replacements["John"] == "Person B"
    assert doc.replacements["Mary"] == "Person A"


def test_version_mismatch_rejected(tmp_path):
    p = tmp_path / "d.json"
    p.write_text('{"version": 99, "detections": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        DetectionDocument.load(p)
