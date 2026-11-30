#!/usr/bin/env python3
"""Vendor the firmware's component registry into the integration.

The registry is generated in the sibling ``habi-panel`` repository (see
``ui/habi_ui/tools/export_registry.py``). This integration never edits it;
it pins a snapshot under ``custom_components/habi_panel/registry/`` and
records the source commit and a SHA-256 per file in ``VERSION``.

Usage::

  python3 scripts/sync_registry.py --from ../habi-panel
  python3 scripts/sync_registry.py --check

``--check`` verifies the installed snapshot against ``VERSION`` (and,
when ``--from`` is given, against the source checkout). It is the CI
guard against silent drift.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "custom_components" / "habi_panel" / "registry"

# Source path (relative to the firmware repo) -> vendored file name.
FILES = {
    "ui/habi_ui/dist/registry.json": "registry.json",
    "ui/habi_ui/registry.schema.json": "registry.schema.json",
    "ui/habi_ui/component-meta.schema.json": "component-meta.schema.json",
    "ui/habi_ui/globals.xml": "globals.xml",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(source: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(source), *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except OSError, subprocess.CalledProcessError:
        return None
    return result.stdout.strip()


def read_registry_version(source: Path) -> str:
    try:
        registry = json.loads(
            (source / "ui/habi_ui/dist/registry.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as err:
        raise SystemExit(f"error: {err}") from err
    return registry["registry_version"]


def sync(source: Path) -> int:
    paths = {name: source / rel for rel, name in FILES.items()}
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        print(f"error: missing source files: {missing}", file=sys.stderr)
        return 1

    TARGET.mkdir(parents=True, exist_ok=True)
    version = {
        "source": "habi-panel",
        "source_commit": git(source, "rev-parse", "HEAD"),
        "source_dirty": bool(git(source, "status", "--porcelain")),
        "registry_version": read_registry_version(source),
        "files": {},
    }
    for name, path in paths.items():
        payload = path.read_bytes()
        (TARGET / name).write_bytes(payload)
        version["files"][name] = hashlib.sha256(payload).hexdigest()

    (TARGET / "VERSION").write_text(
        json.dumps(version, indent=2) + "\n", encoding="utf-8"
    )
    print(f"synced {len(paths)} files from {source} into {TARGET.relative_to(ROOT)}")
    return 0


def check(source: Path | None) -> int:
    try:
        version = json.loads((TARGET / "VERSION").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    problems: list[str] = []
    recorded = version.get("files", {})
    for rel, name in FILES.items():
        path = TARGET / name
        expected = recorded.get(name)
        if expected is None:
            problems.append(f"{name}: not recorded in VERSION")
        elif not path.is_file():
            problems.append(f"{name}: missing")
        elif digest(path) != expected:
            problems.append(f"{name}: hash does not match VERSION")
        if source is not None and (source / rel).is_file():
            if not path.is_file() or (source / rel).read_bytes() != path.read_bytes():
                problems.append(f"{name}: differs from {source / rel}")

    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        print("run scripts/sync_registry.py --from <habi-panel>", file=sys.stderr)
        return 1
    print("registry snapshot is consistent")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from",
        dest="source",
        type=Path,
        help="path to the habi-panel checkout",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the snapshot instead of writing it",
    )
    args = parser.parse_args(argv)

    if args.check:
        return check(args.source)
    if args.source is None:
        parser.error("--from is required unless --check is used")
    return sync(args.source.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
