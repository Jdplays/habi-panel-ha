"""The vendored component registry snapshot.

The registry is generated in the firmware repository. This test guards the
copy in the integration: it must be self-consistent, pinned by hash, and
satisfy the invariants layout validation will rely on.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

REGISTRY_DIR = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "habi_panel"
    / "registry"
)
NAME = re.compile(r"^[a-z][a-z0-9_]*$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
TYPES = {"int", "string", "float"}


def _load(name: str) -> dict:
    return json.loads((REGISTRY_DIR / name).read_text(encoding="utf-8"))


def test_snapshot_matches_pinned_hashes() -> None:
    version = _load("VERSION")
    assert version["files"]
    for name, expected in version["files"].items():
        actual = hashlib.sha256((REGISTRY_DIR / name).read_bytes()).hexdigest()
        assert actual == expected, name


def test_registry_header() -> None:
    registry = _load("registry.json")
    version = _load("VERSION")
    assert registry["schema_version"] == 1
    assert SEMVER.match(registry["registry_version"])
    assert registry["registry_version"] == version["registry_version"]


def test_components_are_well_formed() -> None:
    registry = _load("registry.json")
    names = [component["name"] for component in registry["components"]]
    assert names == sorted(names)
    assert len(names) == len(set(names))

    for component in registry["components"]:
        name = component["name"]
        assert NAME.match(name), name
        assert component["factory"] == f"{name}_create"
        assert component["placeable"] or not component["pinned"]

        slots = [binding["slot"] for binding in component["bindings"]]
        assert len(slots) == len(set(slots))
        for binding in component["bindings"]:
            assert NAME.match(binding["slot"])
            assert binding["type"] in TYPES

        if component["placeable"]:
            for key in ("default_size", "min_size", "max_size"):
                width, height = component[key]
                assert 0 <= width <= 720
                assert 0 <= height <= 720
            bounds = zip(
                component["min_size"],
                component["default_size"],
                component["max_size"],
                strict=True,
            )
            assert all(low <= default <= high for low, default, high in bounds)


def test_subjects_are_well_formed() -> None:
    subjects = _load("registry.json")["subjects"]
    names = [subject["name"] for subject in subjects]
    assert names == sorted(names)
    assert len(names) == len(set(names))
    for subject in subjects:
        assert NAME.match(subject["name"])
        assert subject["type"] in TYPES


def test_editor_serialization_roundtrips() -> None:
    """The payload served to the editor is the vendored registry unchanged."""
    from custom_components.habi_panel.registry import load_registry

    assert load_registry().as_dict() == _load("registry.json")


def test_schemas_parse() -> None:
    for name in ("registry.schema.json", "component-meta.schema.json"):
        schema = _load(name)
        assert schema["$schema"].startswith("https://json-schema.org/")
