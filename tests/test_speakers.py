from nameblur.schema import Detection
from nameblur.speakers import infer_speaker_names
from nameblur.transcribe import TranscriptSegment


def seg(i, text, start, end):
    return TranscriptSegment(id=i, text=text, start=start, end=end)


def det(i, name, matched, start, end):
    return Detection(
        id=i, name=name, matched_text=matched,
        start=start, end=end, confidence=0.9, context="",
    )


def test_self_introduction_wins_over_address():
    segments = [
        seg(0, "Hi, this is Bianca calling from the clinic.", 0.0, 4.0),
        seg(1, "Am I speaking with Sara?", 4.0, 7.0),
        seg(2, "Yes, this is Sara.", 7.0, 9.0),
    ]
    speakers = ["S1", "S1", "S2"]
    detections = [
        det(0, "Bianca", "Bianca", 1.0, 1.5),
        det(1, "Sara", "Sara", 5.5, 6.0),   # addressed -> points at S2
        det(2, "Sara", "Sara", 8.0, 8.5),   # self-intro -> S2
    ]
    assert infer_speaker_names(segments, speakers, detections) == {
        "S1": "Bianca",
        "S2": "Sara",
    }


def test_addressed_name_belongs_to_the_other_speaker():
    segments = [
        seg(0, "Good morning Sara, how are you today?", 0.0, 3.0),
        seg(1, "I'm doing fine, thank you.", 3.0, 5.0),
    ]
    speakers = ["S1", "S2"]
    detections = [det(0, "Sara", "Sara", 0.8, 1.2)]
    assert infer_speaker_names(segments, speakers, detections) == {"S2": "Sara"}


def test_address_heuristic_skipped_with_three_speakers():
    segments = [
        seg(0, "Good morning Sara.", 0.0, 2.0),
        seg(1, "Hello.", 2.0, 3.0),
        seg(2, "Hi there.", 3.0, 4.0),
    ]
    speakers = ["S1", "S2", "S3"]
    detections = [det(0, "Sara", "Sara", 0.8, 1.2)]
    assert infer_speaker_names(segments, speakers, detections) == {}


def test_one_name_never_lands_on_two_speakers():
    segments = [
        seg(0, "This is Bianca.", 0.0, 2.0),
        seg(1, "Hi Bianca, nice to meet you.", 2.0, 5.0),
    ]
    speakers = ["S1", "S2"]
    detections = [
        det(0, "Bianca", "Bianca", 0.8, 1.2),   # intro -> S1 (weight 3)
        det(1, "Bianca", "Bianca", 2.2, 2.6),   # addressed -> S1 too (weight 1)
    ]
    assert infer_speaker_names(segments, speakers, detections) == {"S1": "Bianca"}


def test_possessive_matched_text_still_counts_as_intro():
    segments = [seg(0, "Hello, my name is Bianca Lopez.", 0.0, 3.0)]
    speakers = ["S1"]
    detections = [det(0, "Bianca Lopez", "Bianca Lopez", 1.5, 2.5)]
    assert infer_speaker_names(segments, speakers, detections) == {"S1": "Bianca Lopez"}


def test_no_speakers_no_names():
    segments = [seg(0, "This is Bianca.", 0.0, 2.0)]
    assert infer_speaker_names(segments, [None], [det(0, "Bianca", "Bianca", 0.8, 1.2)]) == {}
