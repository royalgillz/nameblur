from nameblur.diarize import SpeakerTurn, assign_speakers
from nameblur.transcribe import TranscriptSegment


def seg(i, start, end):
    return TranscriptSegment(id=i, text="", start=start, end=end)


def test_assign_speakers_by_max_overlap():
    turns = [
        SpeakerTurn(0.0, 5.0, "S1"),
        SpeakerTurn(5.0, 9.0, "S2"),
        SpeakerTurn(9.0, 12.0, "S1"),
    ]
    segments = [
        seg(0, 0.5, 4.0),    # inside S1
        seg(1, 4.5, 8.0),    # 0.5s S1, 3.0s S2 -> S2
        seg(2, 8.5, 11.5),   # 0.5s S2, 2.5s S1 -> S1
        seg(3, 20.0, 21.0),  # nothing overlaps
    ]
    assert assign_speakers(segments, turns) == ["S1", "S2", "S1", None]


def test_assign_speakers_empty_turns():
    assert assign_speakers([seg(0, 0.0, 1.0)], []) == [None]
