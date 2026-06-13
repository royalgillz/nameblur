from nameblur.transcribe import (
    _sentences_from_words,
    engine_label,
    is_qwen_model,
    names_context,
)


def w(text, start=None, end=None):
    word = {"word": text}
    if start is not None:
        word["start"] = start
        word["end"] = end
    return word


def test_engine_detection_and_labels():
    assert is_qwen_model("qwen3-asr-0.6b")
    assert is_qwen_model("Qwen3-ASR-1.7B")
    assert not is_qwen_model("large-v3-turbo")
    assert engine_label("qwen3-asr-1.7b") == "Qwen3-ASR 1.7B"
    assert engine_label("small") == "whisper 'small'"


def test_names_context_dedupes_and_skips_blanks():
    ctx = names_context(["Bianca", "  ", "bianca", "Sara"])
    assert ctx == "Names of people who may be mentioned: Bianca, Sara."
    assert names_context([]) == ""


def test_sentences_split_on_terminal_punctuation():
    words = [
        w("Hello,", 0.0, 0.3), w("this", 0.4, 0.6), w("is", 0.7, 0.8),
        w("Bianca.", 0.9, 1.4),
        w("How", 2.0, 2.2), w("are", 2.3, 2.4), w("you?", 2.5, 2.8),
    ]
    segs = _sentences_from_words(words, 0.0, 3.0)
    assert [s["text"] for s in segs] == ["Hello, this is Bianca.", "How are you?"]
    assert segs[0]["start"] == 0.0 and segs[0]["end"] == 1.4
    assert segs[1]["start"] == 2.0 and segs[1]["end"] == 2.8
    assert [len(s["words"]) for s in segs] == [4, 3]


def test_sentences_unaligned_words_fall_back_to_neighbor_times():
    words = [w("42.", None), w("Sure.", 1.0, 1.5)]
    segs = _sentences_from_words(words, 0.0, 2.0)
    # the timeless sentence collapses onto the running edge instead of crashing
    assert segs[0]["start"] == 0.0 and segs[0]["end"] == 0.0
    assert segs[1]["start"] == 1.0 and segs[1]["end"] == 1.5


def test_sentences_runaway_speech_is_capped():
    words = [w(f"word{i}", i * 0.1, i * 0.1 + 0.05) for i in range(130)]
    segs = _sentences_from_words(words, 0.0, 14.0)
    assert len(segs) == 3  # 60 + 60 + 10
    assert all(len(s["words"]) <= 60 for s in segs)
