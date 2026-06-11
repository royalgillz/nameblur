"""The detections document: what was found, and what to replace it with.

This JSON file is the contract between the analyze and apply stages. In the
CLI workflow the user reviews/edits it by hand; the future UI will edit the
same structure. Replacements are per unique name so the same person always
becomes the same word throughout a recording.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

SCHEMA_VERSION = 1

# Short words first: a one-word name leaves a small gap, and shorter inserts
# need less speed-up to fit it.
DEFAULT_REPLACEMENT_POOL = [
    "the friend",
    "the boss",
    "the doctor",
    "the nurse",
    "the teacher",
    "the student",
    "the manager",
    "the neighbor",
]


@dataclass
class Detection:
    id: int
    name: str  # canonical name this detection belongs to (groups variants)
    matched_text: str  # exact transcript text, e.g. "John's"
    start: float  # seconds in the audio stream
    end: float
    confidence: float
    context: str  # surrounding transcript text, for review
    apply: bool = True  # reviewer can switch off individual detections
    source: str = "ner"  # what found it: ner | dictionary | nickname | fuzzy


@dataclass
class DetectionDocument:
    source: str
    audio_index: int
    sample_rate: int
    duration: float
    replacements: dict[str, str] = field(default_factory=dict)  # canonical name -> spoken replacement
    detections: list[Detection] = field(default_factory=list)
    version: int = SCHEMA_VERSION

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: str | Path) -> "DetectionDocument":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("version") != SCHEMA_VERSION:
            raise ValueError(
                f"detections file version {data.get('version')} != supported {SCHEMA_VERSION}"
            )
        detections = [Detection(**d) for d in data.pop("detections", [])]
        return cls(detections=detections, **{k: v for k, v in data.items() if k != "version"})

    def assign_default_replacements(self) -> None:
        """Give every unique name a distinct default replacement word."""
        pool = iter(DEFAULT_REPLACEMENT_POOL)
        for det in self.detections:
            if det.name not in self.replacements:
                self.replacements[det.name] = next(pool, "the person")
