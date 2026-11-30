"""The shipped English translations must match the source strings.

Home Assistant reads ``translations/en.json`` at runtime; ``strings.json``
is the source of truth used by the translation tooling. They are kept as
two files, so this guards against the drift that had crept in.
"""

import json
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent.parent / "custom_components/habi_panel"


def _load(name: str) -> dict:
    return json.loads((COMPONENT_DIR / name).read_text(encoding="utf-8"))


def test_english_translation_matches_strings() -> None:
    assert _load("translations/en.json") == _load("strings.json")
