"""Acquire installed implementation bytes without an import-analysis cache.

Every non-test Python module is owned, so computed imports need no inference.
Complete schema, protocol, configuration, reference and template families also
cover data-selected names. User packs remain separate runtime inputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import stat
from types import MappingProxyType
from typing import Iterator, Mapping


DATA_DIRECTORIES = ("schemas", "protocols", "config", "references", "templates")
# This generated source inventory is not a semantic builder input. Root release
# metadata (including MANIFEST.json) is outside the acquired source families.
DERIVED_INVENTORIES = frozenset({"config/implementation-files.json"})


@dataclass(frozen=True)
class FileInput:
    path: str
    content: bytes = field(repr=False)
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "sha256", hashlib.sha256(self.content).hexdigest())

    def row(self) -> dict[str, str | int]:
        return {"path": self.path, "sha256": self.sha256, "size": len(self.content)}


@dataclass(frozen=True)
class BuilderInputs:
    """One acquired implementation and its exact immutable file contents."""

    root: Path
    files: tuple[FileInput, ...]
    fingerprint: str = field(init=False)
    paths: frozenset[str] = field(init=False)
    _content: Mapping[str, bytes] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        files = tuple(sorted(self.files, key=lambda item: item.path))
        object.__setattr__(self, "files", files)
        content = {item.path: item.content for item in files}
        if len(content) != len(files):
            raise ValueError("duplicate implementation input path")
        object.__setattr__(self, "_content", MappingProxyType(content))
        object.__setattr__(self, "paths", frozenset(content))
        raw = json.dumps(self.rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        object.__setattr__(self, "fingerprint", hashlib.sha256(raw).hexdigest())

    @property
    def rows(self) -> list[dict[str, str | int]]:
        """Return an independent JSON inventory for diagnostics or persistence."""
        return [item.row() for item in self.files]

    def read_bytes(self, path: str | Path) -> bytes:
        """Read acquired bytes by relative path or an absolute path inside root."""
        selected = Path(path)
        if ".." in selected.parts:
            raise ValueError(f"implementation input is outside its root: {path}")
        if selected.is_absolute():
            # Capture already resolved the installation and rejected its links.
            # Select that edition lexically; later filesystem changes cannot
            # redirect an immutable input or introduce an external dependency.
            try:
                selected = selected.relative_to(self.root)
            except ValueError as exc:
                raise ValueError(f"implementation input is outside its root: {path}") from exc
        relative = selected.as_posix()
        try:
            return self._content[relative]
        except KeyError as exc:
            raise FileNotFoundError(f"file is not in the acquired implementation: {relative}") from exc


def _regular_files(directory: str, relative: str) -> Iterator[tuple[os.DirEntry[str], str]]:
    """Traverse a source family while rejecting file and directory links.

    Inspect directory entries before descending, since rglob can silently omit
    a linked package. Windows junctions and other reparse points are rejected
    alongside symbolic links. Missing optional source families are empty.
    """
    try:
        metadata = os.lstat(directory)
    except FileNotFoundError:
        return
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & reparse:
        raise ValueError(f"implementation input is a link or reparse point: {relative}")
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError(f"implementation source family is not a directory: {relative}")
    with os.scandir(directory) as entries:
        # Keep acquisition and the first invalid-entry diagnostic in name order.
        for entry in sorted(entries, key=lambda entry: entry.name):
            selected = f"{relative}/{entry.name}"
            # DirEntry may hold enumeration-time metadata on Windows. Observe
            # the current entry before reading it or descending into it.
            metadata = os.lstat(entry.path)
            if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & reparse:
                raise ValueError(f"implementation input is a link or reparse point: {selected}")
            if entry.name == "__pycache__":
                continue
            if stat.S_ISDIR(metadata.st_mode):
                yield from _regular_files(entry.path, selected)
            elif stat.S_ISREG(metadata.st_mode):
                yield entry, selected
            else:
                raise ValueError(f"implementation input is not a regular file: {selected}")


def capture(root: Path) -> BuilderInputs:
    """Read the complete installed implementation once for this operation.

    Exact current bytes determine identity, including modules selected only by
    dynamic imports. There is no retained discovery graph, parse cache or
    validation result. A later operation observes additions, edits and removals.
    """
    root = Path(root).resolve()
    files = []
    for family in ("scripts", *DATA_DIRECTORIES):
        for entry, relative in _regular_files(os.fspath(root / family), family):
            if relative in DERIVED_INVENTORIES:
                continue
            if family == "scripts":
                dot = entry.name.rfind(".")
                suffix = entry.name[dot:] if dot > 0 else ""
                if suffix in {".pyc", ".pyo"}:
                    continue
                if suffix == ".py" and (entry.name.startswith("test_") or entry.name.endswith("_test.py")):
                    continue
            with open(entry, "rb") as source:
                files.append(FileInput(relative, source.read()))
    # Filesystem enumeration order has no semantic meaning. Canonicalize the
    # complete inventory once in BuilderInputs, after acquiring current bytes.
    return BuilderInputs(root, tuple(files))
