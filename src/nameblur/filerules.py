"""Filename naming-convention rules: auto-assign names and replacements.

Many organizations encode who is on a recording in the file name itself, e.g.
20Apr2026_ccm01_Sehaj_G_Bob.mp3 is
{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}.
A rule describes that layout once. Every file whose name matches contributes
its captured names as detection hints (caught even if NER misses them) with a
fixed replacement word per role.

Rules live in <config>/filename_rules.json:

{
  "version": 1,
  "rules": [
    {
      "name": "care-coordination calls",
      "pattern": "{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}",
      "replacements": {"patient_first": "the patient", "cc_first": "CC"}
    }
  ]
}

Pattern syntax: tokens separated by "_". "{field}" captures one token; any
other token is a literal that must match case-insensitively. A rule matches
when the file stem has the same number of tokens and every literal lines up;
the first matching rule wins. As a guard against coincidental matches, a
captured field whose name starts with "date" must contain a digit.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .namedict import config_dir

RULES_VERSION = 1

_FIELD_RE = re.compile(r"^\{([A-Za-z0-9_]+)\}$")


def _pattern_tokens(pattern: str) -> list[str]:
    """Split on "_" but never inside {braces}: field names may contain
    underscores ({patient_first}) while the separator is also "_"."""
    tokens: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in pattern:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if ch == "_" and depth == 0:
            tokens.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    tokens.append("".join(buf))
    return tokens


@dataclass
class Rule:
    name: str
    pattern: str
    replacements: dict[str, str] = field(default_factory=dict)

    def match(self, file_stem: str) -> dict[str, str] | None:
        """Captured {field: token} if the stem fits this rule, else None."""
        want = _pattern_tokens(self.pattern)
        have = file_stem.split("_")
        if len(want) != len(have):
            return None
        captured: dict[str, str] = {}
        for w, h in zip(want, have):
            m = _FIELD_RE.match(w)
            if m is None:
                if w.lower() != h.lower():
                    return None
                continue
            name = m.group(1)
            if name.lower().startswith("date") and not any(c.isdigit() for c in h):
                return None
            captured[name] = h
        return captured


def rules_path() -> Path:
    return config_dir() / "filename_rules.json"


def load_rules(path: str | Path | None = None) -> list[Rule]:
    p = Path(path) if path else rules_path()
    if not p.exists():
        return []
    # utf-8-sig: hand-edited configs on Windows often carry a BOM
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    if data.get("version") != RULES_VERSION:
        raise ValueError(f"filename rules version {data.get('version')} unsupported")
    return [
        Rule(
            name=r.get("name", ""),
            pattern=r["pattern"],
            replacements=dict(r.get("replacements", {})),
        )
        for r in data.get("rules", [])
    ]


def save_rules(rules: list[Rule], path: str | Path | None = None) -> Path:
    p = Path(path) if path else rules_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": RULES_VERSION,
        "rules": [
            {"name": r.name, "pattern": r.pattern, "replacements": r.replacements}
            for r in rules
        ],
    }
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def name_hints(media_path: str | Path, rules: list[Rule] | None = None) -> list[tuple[str, str]]:
    """[(captured name, replacement word)] from the first rule the file
    name matches; [] when nothing matches or no rules exist."""
    if rules is None:
        rules = load_rules()
    stem = Path(media_path).stem
    for rule in rules:
        captured = rule.match(stem)
        if captured is None:
            continue
        hints: list[tuple[str, str]] = []
        for field_name, replacement in rule.replacements.items():
            value = captured.get(field_name, "").strip()
            if value and replacement:
                hints.append((value, replacement))
        return hints
    return []
