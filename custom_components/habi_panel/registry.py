"""The vendored component registry.

The registry is generated in the sibling firmware repository from the
LVGL Pro project and pinned here under ``registry/`` (see
``docs/ha-integration.md`` -> "The component registry"). It is the build
manifest of the panel's compiled component set: layout validation, the
editor palette, and the binding dropdowns all read it.

The file never changes at runtime, so :func:`load_registry` caches the
parsed, immutable result.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REGISTRY_PATH = Path(__file__).parent / "registry" / "registry.json"
SCHEMA_VERSION = 1
BINDING_TYPES = frozenset({"int", "string", "float"})


class RegistryError(ValueError):
    """The vendored registry is malformed or unsupported."""


def _fail(path: str, message: str) -> None:
    raise RegistryError(f"{path}: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(path, "expected a non-empty string")
    return value


def _size(value: Any, path: str) -> tuple[int, int]:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(_is_int(part) and part >= 0 for part in value)
    ):
        _fail(path, "expected [width, height] with non-negative integers")
    return (value[0], value[1])


@dataclass(frozen=True, slots=True)
class BindingSlot:
    """One slot a component exposes to a layout document."""

    slot: str
    type: str
    default: str | None = None


@dataclass(frozen=True, slots=True)
class Component:
    """One entry of the firmware's component registry."""

    name: str
    factory: str
    placeable: bool
    pinned: bool
    icon: str
    bindings: tuple[BindingSlot, ...]
    default_size: tuple[int, int] | None = None
    min_size: tuple[int, int] | None = None
    max_size: tuple[int, int] | None = None

    def binding(self, slot: str) -> BindingSlot | None:
        """The declared slot named ``slot``, if any."""
        return next(
            (binding for binding in self.bindings if binding.slot == slot), None
        )


@dataclass(frozen=True, slots=True)
class Subject:
    """A subject the firmware data model exposes (from ``globals.xml``)."""

    name: str
    type: str


@dataclass(frozen=True, slots=True)
class Registry:
    """The parsed registry: immutable and safe to share."""

    schema_version: int
    version: str
    components: dict[str, Component]
    subjects: dict[str, Subject]

    def component(self, name: str) -> Component | None:
        """The component called ``name``, if the firmware has it."""
        return self.components.get(name)

    def subject(self, name: str) -> Subject | None:
        """The subject called ``name``, if the data model has it."""
        return self.subjects.get(name)

    def as_dict(self) -> dict[str, Any]:
        """The registry as the JSON shape consumed by editor frontends."""
        components: list[dict[str, Any]] = []
        for component in self.components.values():
            entry: dict[str, Any] = {
                "name": component.name,
                "factory": component.factory,
                "placeable": component.placeable,
                "pinned": component.pinned,
                "icon": component.icon,
                "bindings": [
                    {
                        "slot": binding.slot,
                        "type": binding.type,
                        **(
                            {"default": binding.default}
                            if binding.default is not None
                            else {}
                        ),
                    }
                    for binding in component.bindings
                ],
            }
            for key in ("default_size", "min_size", "max_size"):
                size = getattr(component, key)
                if size is not None:
                    entry[key] = list(size)
            components.append(entry)
        return {
            "schema_version": self.schema_version,
            "registry_version": self.version,
            "components": components,
            "subjects": [
                {"name": subject.name, "type": subject.type}
                for subject in self.subjects.values()
            ],
        }


def _parse_component(raw: Any, path: str) -> Component:
    if not isinstance(raw, dict):
        _fail(path, "expected an object")
    name = _string(raw.get("name"), f"{path}.name")
    if not isinstance(raw.get("placeable"), bool):
        _fail(f"{path}.placeable", "expected a boolean")
    if not isinstance(raw.get("pinned"), bool):
        _fail(f"{path}.pinned", "expected a boolean")

    raw_bindings = raw.get("bindings", [])
    if not isinstance(raw_bindings, list):
        _fail(f"{path}.bindings", "expected a list")
    bindings: list[BindingSlot] = []
    seen_slots: set[str] = set()
    for index, binding in enumerate(raw_bindings):
        binding_path = f"{path}.bindings[{index}]"
        if not isinstance(binding, dict):
            _fail(binding_path, "expected an object")
        slot = _string(binding.get("slot"), f"{binding_path}.slot")
        if slot in seen_slots:
            _fail(binding_path, f"duplicate slot {slot!r}")
        seen_slots.add(slot)
        slot_type = binding.get("type")
        if slot_type not in BINDING_TYPES:
            _fail(f"{binding_path}.type", f"expected one of {sorted(BINDING_TYPES)}")
        default = binding.get("default")
        if default is not None:
            default = _string(default, f"{binding_path}.default")
        bindings.append(BindingSlot(slot=slot, type=slot_type, default=default))

    sizes: dict[str, tuple[int, int] | None] = {
        "default_size": None,
        "min_size": None,
        "max_size": None,
    }
    for key in sizes:
        if key in raw:
            sizes[key] = _size(raw[key], f"{path}.{key}")

    return Component(
        name=name,
        factory=_string(raw.get("factory"), f"{path}.factory"),
        placeable=raw["placeable"],
        pinned=raw["pinned"],
        icon=_string(raw.get("icon"), f"{path}.icon"),
        bindings=tuple(bindings),
        default_size=sizes["default_size"],
        min_size=sizes["min_size"],
        max_size=sizes["max_size"],
    )


def _parse_subjects(raw: Any) -> dict[str, Subject]:
    if not isinstance(raw, list):
        _fail("subjects", "expected a list")
    subjects: dict[str, Subject] = {}
    for index, item in enumerate(raw):
        path = f"subjects[{index}]"
        if not isinstance(item, dict):
            _fail(path, "expected an object")
        name = _string(item.get("name"), f"{path}.name")
        if name in subjects:
            _fail(path, f"duplicate subject {name!r}")
        subject_type = item.get("type")
        if subject_type not in BINDING_TYPES:
            _fail(f"{path}.type", f"expected one of {sorted(BINDING_TYPES)}")
        subjects[name] = Subject(name=name, type=subject_type)
    return subjects


def parse_registry(raw: Any) -> Registry:
    """Validate and parse a registry document."""
    if not isinstance(raw, dict):
        _fail("registry", "expected an object")
    if raw.get("schema_version") != SCHEMA_VERSION:
        _fail(
            "schema_version",
            f"unsupported registry schema {raw.get('schema_version')!r}",
        )
    version = _string(raw.get("registry_version"), "registry_version")

    raw_components = raw.get("components")
    if not isinstance(raw_components, list):
        _fail("components", "expected a list")
    components: dict[str, Component] = {}
    for index, item in enumerate(raw_components):
        component = _parse_component(item, f"components[{index}]")
        if component.name in components:
            _fail(
                f"components[{index}].name", f"duplicate component {component.name!r}"
            )
        components[component.name] = component

    return Registry(
        schema_version=SCHEMA_VERSION,
        version=version,
        components=components,
        subjects=_parse_subjects(raw.get("subjects")),
    )


@functools.cache
def load_registry() -> Registry:
    """Load the pinned registry (cached for the process)."""
    try:
        raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise RegistryError(f"{REGISTRY_PATH}: {err}") from err
    return parse_registry(raw)
