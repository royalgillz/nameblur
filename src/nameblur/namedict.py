"""Persistent user name dictionary: names that must always be caught.

Lives in the per-user config directory (not next to any one recording), so it
applies to every file the user processes. Each entry is a canonical name plus
optional aliases (nicknames, alternate spellings) the user knows show up, and
optionally a fixed replacement word ("care coordinator") used whenever that
name is detected in any file.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

DICT_VERSION = 1


@dataclass
class NameEntry:
    name: str
    aliases: list[str] = field(default_factory=list)
    replacement: str | None = None


def config_dir() -> Path:
    # Windows: %APPDATA%\nameblur, macOS: ~/Library/Application Support/nameblur,
    # elsewhere: $XDG_CONFIG_HOME/nameblur. The future desktop app will use the
    # same locations.
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "nameblur"


def dictionary_path() -> Path:
    return config_dir() / "names.json"


def load_entries(path: str | Path | None = None) -> list[NameEntry]:
    p = Path(path) if path else dictionary_path()
    if not p.exists():
        return []
    # utf-8-sig: hand-edited configs on Windows often carry a BOM
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    if data.get("version") != DICT_VERSION:
        raise ValueError(f"name dictionary version {data.get('version')} unsupported")
    return [NameEntry(**e) for e in data.get("names", [])]


def save_entries(entries: list[NameEntry], path: str | Path | None = None) -> Path:
    p = Path(path) if path else dictionary_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": DICT_VERSION, "names": [asdict(e) for e in entries]}
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return p
