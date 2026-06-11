"""User name dictionary persistence."""

import pytest

from nameblur.namedict import NameEntry, load_entries, save_entries


def test_roundtrip(tmp_path):
    p = tmp_path / "names.json"
    entries = [NameEntry("Sehajdeep Gill", ["Sehaj"]), NameEntry("John Smith")]
    save_entries(entries, p)
    assert load_entries(p) == entries


def test_missing_file_is_empty(tmp_path):
    assert load_entries(tmp_path / "nope.json") == []


def test_unsupported_version_raises(tmp_path):
    p = tmp_path / "names.json"
    p.write_text('{"version": 99, "names": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        load_entries(p)
