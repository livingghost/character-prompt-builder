#!/usr/bin/env python3
"""Validate, discover, install, and activate Character Prompt Builder packs."""
from __future__ import annotations
import runtime_paths

import codecs
import functools
import fnmatch
import hashlib
import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Sequence
from io_budget import file_chunks

from cli_invocation import python_argv, shown
from execution_contract import atomic, atomic_write_json, file_lock, sha256_file
from package_identity import calver_key
from owned_json import freeze, mutable

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = ROOT / "schemas"
PACK_SCHEMA_PATH = SCHEMA_ROOT / "pack.schema.json"
PACK_LOCK_SCHEMA_PATH = SCHEMA_ROOT / "pack-lock.schema.json"
# The shipped commons pack. The core manifest verifies its files, so it has no lock.
COMMONS_PACK_ID = "01a0043b-2250-720d-87b7-f1e6fd7ed230"
PACK_RECORD_SCHEMA_PATH = SCHEMA_ROOT / "pack-record-file.schema.json"
PACK_STATE_SCHEMA_PATH = SCHEMA_ROOT / "pack-state.schema.json"
VISUAL_EVIDENCE_BUNDLE_SCHEMA_PATH = ROOT / "protocols" / "shared-state" / "schemas" / "visual-evidence-bundle.schema.json"
DEFAULT_PACK_STATE_PATH = ROOT / "config" / "default-pack-state.json"
PACK_INITIALIZATION_PATH = ROOT / "config" / "pack-initialization.json"

PACK_ID_RE = re.compile(
    r"^[a-f0-9]{8}-[a-f0-9]{4}-7[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
)
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class PackError(RuntimeError):
    """Raised when a pack operation cannot be completed safely."""


@dataclass(frozen=True)
class PackIssue:
    severity: str
    code: str
    message: str
    path: str | None = None
    pack_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        output: dict[str, Any] = {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
        }
        if self.path:
            output["path"] = self.path
        if self.pack_id:
            output["pack_id"] = self.pack_id
        return output


@dataclass(frozen=True)
class PackRecord:
    kind: str
    category: str | None
    record: dict[str, Any]
    source_file: str


class _PackValidationView:
    @property
    def valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)

    @property
    def pack_id(self) -> str | None:
        if not self.manifest:
            return None
        value = self.manifest.get("pack_id")
        return str(value) if value else None

    @property
    def release(self) -> str | None:
        if not self.manifest:
            return None
        value = self.manifest.get("release")
        return str(value) if value else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.valid,
            "root": str(self.root),
            "pack_id": self.pack_id,
            "release": self.release,
            "lock_present": self.lock_present,
            "record_count": len(self.records),
            "resource_file_count": len(self.resource_files),
            "resource_bindings": dict(sorted(self.resource_bindings.items())),
            "errors": [
                issue.to_dict() for issue in self.issues if issue.severity == "error"
            ],
            "warnings": [
                issue.to_dict() for issue in self.issues if issue.severity == "warning"
            ],
        }


@dataclass
class PackValidation(_PackValidationView):
    root: Path
    manifest: dict[str, Any] | None = None
    records: list[PackRecord] = field(default_factory=list)
    resource_files: list[str] = field(default_factory=list)
    resource_bindings: dict[str, str] = field(default_factory=dict)
    issues: list[PackIssue] = field(default_factory=list)
    lock_present: bool = False

    def snapshot(self) -> PackValidationResult:
        """Retain this completed validation as an immutable read-phase value."""
        return PackValidationResult(
            self.root, freeze(self.manifest), tuple(self.records),
            tuple(self.resource_files), freeze(self.resource_bindings),
            tuple(self.issues), self.lock_present,
        )


@dataclass(frozen=True)
class PackValidationResult(_PackValidationView):
    root: Path
    manifest: Mapping[str, Any] | None
    records: tuple[PackRecord, ...]
    resource_files: tuple[str, ...]
    resource_bindings: Mapping[str, str]
    issues: tuple[PackIssue, ...]
    lock_present: bool


@dataclass(frozen=True)
class DiscoveredPack:
    root: Path
    manifest: dict[str, Any]

    @property
    def pack_id(self) -> str:
        return str(self.manifest["pack_id"])

    @property
    def release(self) -> str:
        return str(self.manifest["release"])




def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PackError(f"Missing JSON file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PackError(f"Invalid JSON in {path}: {exc}") from exc


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def generate_uuid7() -> str:
    """Generate a lowercase RFC 9562 UUIDv7 without requiring Python 3.14."""
    timestamp_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    random_a = secrets.randbits(12)
    random_b = secrets.randbits(62)
    value = (
        (timestamp_ms << 80)
        | (0x7 << 76)
        | (random_a << 64)
        | (0x2 << 62)
        | random_b
    )
    generated = str(uuid.UUID(int=value))
    if not PACK_ID_RE.fullmatch(generated):
        raise RuntimeError("Generated UUID does not satisfy the UUIDv7 pack ID contract.")
    return generated


def initial_pack_release() -> str:
    """Initial release for a newly created independent pack, not the host product.

    The pack distribution contract uses calendar ordering and locks each release
    to immutable content. Updating an existing released pack remains explicit.
    """
    return datetime.now(timezone.utc).strftime("%Y.%m.%d") + ".1"


def initialize_pack(
    root: Path,
    *,
    name: str,
    release: str | None = None,
    description: str = "",
    license_id: str = "GPL-3.0-only",
) -> dict[str, Any]:
    """Create one empty development pack with a UUIDv7 identity."""
    root = root.resolve()
    if root.exists():
        if not root.is_dir():
            raise PackError(f"Pack initialization target is not a directory: {root}")
        if any(root.iterdir()):
            raise PackError(f"Pack initialization target is not empty: {root}")
    if not str(name).strip():
        raise PackError("Pack name must not be empty.")
    release = initial_pack_release() if release is None else release
    calver_key(release, field="pack release")
    root.mkdir(parents=True, exist_ok=True)
    (root / "records").mkdir(exist_ok=True)
    manifest: dict[str, Any] = {
        "pack_id": generate_uuid7(),
        "name": str(name).strip(),
        "release": release,
        "content": {
            "record_globs": ["records/**/*.json"],
            "resource_globs": [],
            "resource_bindings": {},
        },
        "capabilities": [],
        "dependencies": [],
        "optional_dependencies": [],
        "replaces": [],
        "license": license_id,
    }
    if description.strip():
        manifest["description"] = description.strip()
    atomic_write_json(root / "pack.json", manifest)
    report = validate_pack(root)
    if not report.valid:
        raise PackError(
            "Initialized pack failed validation: "
            + "; ".join(issue.message for issue in report.issues if issue.severity == "error")
        )
    return manifest


def _load_schema(path: Path) -> dict[str, Any]:
    """Use the operation's checked schema documents for every pack member."""
    from state_protocol import read_schema
    try:
        return read_schema(path)
    except (OSError, ValueError) as exc:
        raise PackError(f"Invalid schema {path}: {exc}") from exc


def _schema_issues(value: Any, schema_path: Path, source_path: Path) -> list[PackIssue]:
    from state_protocol import validate_against_schema
    schema = _load_schema(schema_path)
    return [
        PackIssue("error", "schema", message, str(source_path))
        for message in validate_against_schema(value, schema)
    ]


def species_scaffold_issues(records: Iterable[Mapping[str, Any]]) -> list[str]:
    """Check that every species record names a known scaffold family.

    The records may come from every enabled pack at once, so the check reads
    the resolved catalog rather than one pack's files.
    """
    from state_protocol import validate_against_schema
    schema = _load_schema(PACK_RECORD_SCHEMA_PATH)
    reference = {"$ref": "#/$defs/species-scaffold"}
    issues: list[str] = []
    for record in records:
        record_id = str(record.get("id") or "")
        if "scaffold" not in record:
            issues.append(f"{record_id}: species record requires scaffold")
            continue
        issues.extend(
            f"{record_id}: {message}"
            for message in validate_against_schema(
                record["scaffold"], reference, "scaffold", schema
            )
        )
    return issues


def _safe_relative_pattern(pattern: str) -> bool:
    if not pattern or "\\" in pattern or pattern.startswith("/"):
        return False
    if re.match(r"^[A-Za-z]:", pattern):
        return False
    parts = PurePosixPath(pattern).parts
    return bool(parts) and all(part not in {"", ".", ".."} and ("**" not in part or part == "**")
                               for part in parts)


def _safe_relative_file(value: str) -> bool:
    if not _safe_relative_pattern(value) or any(character in value for character in "*?[]"):
        return False
    return not value.endswith("/")


def _is_link(path: Path) -> bool:
    """Whether ``path`` redirects elsewhere rather than holding its own bytes.

    A Windows directory junction is not a symbolic link, so ``is_symlink`` alone
    lets one carry bytes from outside the pack root under a pack-relative name.
    Check both kinds of redirection with the supported Python's path methods.
    """

    return path.is_symlink() or path.is_junction()


def _relative_path(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise PackError(f"Pack path escapes its root: {path}") from exc


def _expand_globs(root: Path, patterns: Sequence[str]) -> tuple[list[Path], list[PackIssue]]:
    """Acquire a directory inventory for an explicit current-source query."""
    nodes: dict[str, str] = {}
    _all_pack_files(root, nodes=nodes)
    return _select_globs(root, nodes, patterns)


def declared_record_ids(root: Path, manifest: Mapping[str, Any]) -> set[str]:
    """The record IDs a pack's record files declare, read without validating the pack.

    A run's freshness check uses this to see whether a newly enabled pack
    declares a record the run uses. Unreadable files declare nothing here;
    catalog validation reports them.
    """

    content = manifest.get("content") if isinstance(manifest.get("content"), Mapping) else {}
    files, _ = _expand_globs(Path(root), [str(item) for item in content.get("record_globs") or []])
    found: set[str] = set()
    for path in files:
        try:
            document = load_json(path)
        except (PackError, OSError, ValueError):
            continue
        rows = document.get("records") if isinstance(document, Mapping) else None
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, Mapping) and isinstance(row.get("id"), str):
                found.add(row["id"])
    return found


def _snapshot_issues(inputs: PackInput, offering: dict[str, Any], model_id: str) -> list[str]:
    """What is wrong with the attributed parameter schema an offering of model record `model_id` points at.

    The file must stay in the pack and meet the one observed-schema contract
    that request building and request validation also apply.
    """

    from model_contract import parameter_schema_issues, offering_expectation

    where = f"offering on {offering.get('service')!r}: schema_snapshot {str(offering.get('schema_snapshot'))!r}"
    relative = str(offering.get("schema_snapshot"))
    if not _safe_relative_file(relative):
        return [f"{where} leaves the pack"]
    relative = PurePosixPath(relative).as_posix()
    if relative not in inputs.files:
        return [f"{where} is not in the pack"]
    try:
        snapshot = inputs.json(relative)
    except PackError as exc:
        return [f"{where} did not load: {exc}"]
    expected, model_key = offering_expectation(model_id, offering)
    return [f"{where}: {issue}" for issue in parameter_schema_issues(snapshot, expected, model_key=model_key)]


def _all_pack_files(root: Path, *, nodes: dict[str, str] | None = None) -> tuple[list[tuple[str, Path]], list[PackIssue]]:
    """Inventory every file the pack root itself holds.

    The walk is explicit rather than ``rglob`` so a redirecting entry is
    reported and never descended: walking through one would inventory bytes
    from outside the pack root under pack-relative names, and a junction that
    names an ancestor would not terminate.
    """

    files: list[tuple[str, Path]] = []
    issues: list[PackIssue] = []

    def walk(directory: Path, prefix: str) -> None:
        # Keep each relative name with its file instead of deriving it again
        # for sorting, hashing and document acquisition. Inspect current node
        # metadata once; directory-entry metadata can predate an earlier read.
        with os.scandir(directory) as entries:
            children = sorted(entries, key=lambda entry: entry.name)
        for entry in children:
            relative = prefix + entry.name
            path = Path(entry.path)
            try:
                metadata = os.lstat(entry.path)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(metadata.st_mode) or (os.name == "nt" and
                    metadata.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT):
                if nodes is not None:
                    nodes[relative] = "link"
                issues.append(
                    PackIssue(
                        "error",
                        "symbolic-link",
                        "Symbolic links and directory junctions are forbidden in packs.",
                        relative,
                    )
                )
            elif stat.S_ISDIR(metadata.st_mode):
                if nodes is not None:
                    nodes[relative] = "directory"
                walk(path, relative + "/")
            elif stat.S_ISREG(metadata.st_mode):
                if nodes is not None:
                    nodes[relative] = "file"
                files.append((relative, path))

    walk(root, "")
    files.sort(key=lambda item: item[0])
    return files, issues


@dataclass(frozen=True)
class AcquiredFile:
    """One file's exact digest and decoded text from the same byte stream.

    Binary files need no retained payload for catalog construction. Copying one
    into a production snapshot is a separate I/O boundary that verifies these
    bytes again. Text needed by validation is retained and never reopened.
    """
    relative: str
    size: int
    sha256: str
    text: str | None

    @classmethod
    def read(cls, path: Path, relative: str) -> AcquiredFile:
        digest = hashlib.sha256()
        size = 0
        decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
        parts: list[str] | None = []
        with path.open("rb") as stream:
            for chunk in file_chunks(stream):
                digest.update(chunk)
                size += len(chunk)
                if parts is not None:
                    try:
                        parts.append(decoder.decode(chunk))
                    except UnicodeDecodeError:
                        parts = None
        if parts is not None:
            try:
                parts.append(decoder.decode(b"", final=True))
            except UnicodeDecodeError:
                parts = None
        return cls(relative, size, digest.hexdigest(), "".join(parts) if parts is not None else None)

    def json(self, root: Path) -> Any:
        path = root / self.relative
        if self.text is None:
            raise PackError(f"Invalid JSON in {path}: file is not UTF-8 text")
        try:
            return freeze(json.loads(self.text))
        except json.JSONDecodeError as exc:
            raise PackError(f"Invalid JSON in {path}: {exc}") from exc

    def bytes_for_capture(self, read_binary: Callable[[str], bytes]) -> bytes:
        """Return retained text or verify a binary at the snapshot write boundary."""
        if self.text is not None:
            return self.text.encode("utf-8")
        raw = read_binary(self.relative)
        if len(raw) != self.size or sha256_bytes(raw) != self.sha256:
            raise PackError(f"Pack file changed after acquisition: {self.relative}")
        return raw


@dataclass(frozen=True)
class PackInput:
    """Own the inventory and contents used to validate and build one pack."""
    root: Path
    files: Mapping[str, AcquiredFile]
    nodes: Mapping[str, str]
    issues: tuple[PackIssue, ...]
    exists: bool
    commons: bool
    _documents: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)
    _media_types: Mapping[str, str] | None = field(default=None, compare=False, repr=False)

    @classmethod
    def read(cls, root: Path, *, manifest: AcquiredFile | None = None,
             manifest_value: Mapping[str, Any] | None = None) -> PackInput:
        root = Path(root).resolve()
        if not root.is_dir():
            return cls(root, MappingProxyType({}), MappingProxyType({}), (), False, False)
        nodes: dict[str, str] = {}
        paths, issues = _all_pack_files(root, nodes=nodes)
        files = {
            relative: (
                manifest if relative == "pack.json" and manifest is not None
                else AcquiredFile.read(path, relative)
            ) for relative, path in paths
        }
        # A manifest acquired by discovery remains part of this input even if
        # its source disappears before the rest of the inventory is acquired.
        if manifest is not None:
            files.setdefault("pack.json", manifest)
            nodes.setdefault("pack.json", "file")
        expected = ROOT / "packs" / "commons"
        commons = not expected.is_symlink() and root == expected.resolve()
        documents = {"pack.json": freeze(manifest_value)} if manifest_value is not None else {}
        return cls(root, MappingProxyType(dict(sorted(files.items()))), MappingProxyType(nodes),
                   tuple(issues), True, commons, documents)

    def json(self, relative: str) -> Any:
        if relative not in self.files:
            raise PackError(f"Missing JSON file: {self.root / relative}")
        if relative not in self._documents:
            self._documents[relative] = self.files[relative].json(self.root)
        return self._documents[relative]

    def parameter_document(self, relative: str) -> Any:
        """Supply the model contract's document-reader value/error interface."""
        if not _safe_relative_file(relative):
            raise ValueError(f"Parameter schema path leaves the pack: {relative}")
        try:
            return self.json(PurePosixPath(relative).as_posix())
        except PackError as exc:
            raise ValueError(str(exc)) from exc

    def inventory(self) -> list[dict[str, Any]]:
        if not self.exists:
            raise PackError(f"Pack root is not a directory: {self.root}")
        if self.issues:
            raise PackError(self.issues[0].message)
        return [{"path": relative, "bytes": item.size, "sha256": item.sha256,
                 "media_type": self.media_type(relative), "role": _file_role(relative)}
                for relative, item in self.files.items() if relative != "pack.lock.json"]

    def media_type(self, relative: str) -> str:
        """Use explicitly captured validation policy, or the ordinary MIME lookup."""
        if self._media_types is not None:
            return self._media_types[relative]
        return _media_type(Path(relative))

    def snapshot(self, pack_id: str) -> dict[str, Any]:
        if self.issues:
            issue = self.issues[0]
            raise PackError(f"{issue.message} ({pack_id}: {issue.path})")
        manifest = self.files.get("pack.json")
        lock_file = self.files.get("pack.lock.json")
        return {"pack_id": pack_id, "root": str(self.root), "root_present": self.exists,
                "directories": sorted(relative for relative, kind in self.nodes.items() if kind == "directory"),
                "manifest_sha256": manifest.sha256 if manifest else None,
                "lock_sha256": lock_file.sha256 if lock_file else None,
                "files": [{"path": relative, "sha256": item.sha256}
                          for relative, item in self.files.items()]}

    def expand(self, patterns: Sequence[str]) -> tuple[list[Path], list[PackIssue]]:
        """Expand the pack's declared POSIX globs against its acquired tree."""
        return _select_globs(self.root, self.nodes, patterns)


def _select_globs(root: Path, nodes: Mapping[str, str], patterns: Sequence[str]) -> tuple[list[Path], list[PackIssue]]:
    """Match directory segments independently of the host Python glob version."""
    files: set[str] = set()
    issues: list[PackIssue] = []

    def matches(parts: tuple[str, ...], pattern: tuple[str, ...], directory: bool) -> bool:
        if not pattern:
            return not parts
        if pattern[0] == "**":
            if len(pattern) == 1:
                return directory
            return matches(parts, pattern[1:], directory) or bool(parts) and matches(parts[1:], pattern, directory)
        return bool(parts) and fnmatch.fnmatchcase(parts[0], pattern[0]) and matches(parts[1:], pattern[1:], directory)

    for raw_pattern in patterns:
        pattern = str(raw_pattern)
        if not _safe_relative_pattern(pattern):
            issues.append(PackIssue("error", "unsafe-glob", f"Content glob must be a safe POSIX-relative pattern: {pattern!r}", "pack.json"))
            continue
        trailing_slash = pattern.endswith("/")
        parts = PurePosixPath(pattern).parts
        found = matches((), parts, True)
        for relative, kind in sorted(nodes.items()):
            if trailing_slash and kind != "directory":
                continue
            if not matches(PurePosixPath(relative).parts, parts, kind == "directory"):
                continue
            found = True
            if kind == "file":
                files.add(relative)
            elif kind == "link":
                issues.append(PackIssue("error", "symbolic-link", "Symbolic links and directory junctions are forbidden in packs.", relative))
        if not found:
            issues.append(PackIssue("warning", "empty-glob", f"Content glob matched no files: {pattern}", "pack.json"))
    return [root / relative for relative in sorted(files)], issues

# A lock records one media type per file on every interpreter. The table of the
# standard library differs between Python releases, so the types a pack commonly
# holds are named here first.
_MEDIA_TYPES = {".webp": "image/webp", ".avif": "image/avif", ".jsonl": "application/jsonl"}


def _media_type(path: Path) -> str:
    explicit = _MEDIA_TYPES.get(path.suffix.lower())
    if explicit:
        return explicit
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _file_role(relative: str) -> str:
    lower = relative.lower()
    if relative == "pack.json":
        return "manifest"
    if relative.startswith("records/") and lower.endswith(".json"):
        return "record"
    if relative.startswith("resources/"):
        return "resource"
    if relative.startswith("evidence/") or relative == "evidence-index.json":
        return "evidence"
    if lower.startswith("license") or lower.startswith("copying"):
        return "license"
    if lower.endswith(".md") or lower.endswith(".txt"):
        return "documentation"
    return "other"


def inventory_rows(root: Path) -> list[dict[str, Any]]:
    """Export one inventory computed from the acquired file streams."""
    return PackInput.read(root).inventory()


def build_lock_data(root: Path) -> dict[str, Any]:
    from state_protocol import schema_read_scope
    inputs = PackInput.read(root)
    with schema_read_scope():
        validation = validate_pack_input(inputs, require_lock=False, verify_lock=False)
    if not validation.valid or not validation.manifest:
        raise PackError(
            "Cannot build a lock for an invalid pack: "
            + "; ".join(issue.message for issue in validation.issues if issue.severity == "error")
        )
    if not validation.records and not validation.resource_files:
        raise PackError(
            "Cannot build a released pack lock without at least one matched record or resource."
        )
    rows = inputs.inventory()
    return {
        "pack_id": validation.pack_id,
        "release": validation.release,
        "files": rows,
        "content_sha256": sha256_bytes(canonical_json(rows).encode("utf-8")),
    }


def is_commons_pack(root: Path, manifest: Mapping[str, Any] | None = None) -> bool:
    """Only this checkout's commons is maintained by the core manifest.

    A third-party pack cannot opt out of locking by copying a UUID or setting
    an untrusted manifest flag. Symlinked pack roots are never exempt.
    """
    root = Path(root)
    expected = ROOT / "packs" / "commons"
    if root.is_symlink() or expected.is_symlink() or root.resolve() != expected.resolve():
        return False
    data = manifest if manifest is not None else load_json(root / "pack.json")
    return data.get("pack_id") == COMMONS_PACK_ID


def write_lock(root: Path) -> dict[str, Any]:
    """Write the canonical lock for ``root``.

    This low-level helper intentionally permits fixture and maintenance callers
    to rewrite a development pack. The public ``pack_cli.py build-lock`` command
    enforces released UUID/CalVer immutability before calling this function.
    """

    root = root.resolve()
    if is_commons_pack(root):
        raise PackError("Bundled commons is core-managed and must not have pack.lock.json")
    data = build_lock_data(root)
    atomic_write_json(root / "pack.lock.json", data)
    return data


def _validate_lock(inputs: PackInput, manifest: Mapping[str, Any]) -> list[PackIssue]:
    root = inputs.root
    lock_path = root / "pack.lock.json"
    issues: list[PackIssue] = []
    try:
        lock = inputs.json("pack.lock.json")
    except PackError as exc:
        return [PackIssue("error", "invalid-lock-json", str(exc), "pack.lock.json")]
    issues.extend(_schema_issues(lock, PACK_LOCK_SCHEMA_PATH, lock_path))
    if not isinstance(lock, Mapping):
        return issues
    if lock.get("pack_id") != manifest.get("pack_id"):
        issues.append(
            PackIssue(
                "error",
                "lock-pack-id",
                "pack.lock.json pack_id does not match pack.json.",
                "pack.lock.json",
            )
        )
    if lock.get("release") != manifest.get("release"):
        issues.append(
            PackIssue(
                "error",
                "lock-release",
                "pack.lock.json release does not match pack.json.",
                "pack.lock.json",
            )
        )
    try:
        actual_rows = inputs.inventory()
    except PackError as exc:
        issues.append(PackIssue("error", "lock-inventory", str(exc), "pack.lock.json"))
        return issues
    expected_rows = lock.get("files")
    if isinstance(expected_rows, list):
        declared_paths = [
            str(row.get("path")) for row in expected_rows if isinstance(row, Mapping)
        ]
        seen_declared_paths: set[str] = set()
        duplicate_declared_paths: set[str] = set()
        for declared_path in declared_paths:
            if declared_path in seen_declared_paths:
                duplicate_declared_paths.add(declared_path)
            seen_declared_paths.add(declared_path)
        duplicate_paths = sorted(duplicate_declared_paths)
        if duplicate_paths:
            issues.append(
                PackIssue(
                    "error",
                    "lock-duplicate-path",
                    f"pack.lock.json declares duplicate file paths: {duplicate_paths}",
                    "pack.lock.json",
                )
            )
        expected_by_path = {
            str(row.get("path")): row for row in expected_rows if isinstance(row, Mapping)
        }
        actual_by_path = {row["path"]: row for row in actual_rows}
        missing = sorted(set(expected_by_path) - set(actual_by_path))
        extra = sorted(set(actual_by_path) - set(expected_by_path))
        if missing:
            issues.append(
                PackIssue(
                    "error",
                    "lock-missing-files",
                    f"Files declared by the lock are missing: {missing}",
                    "pack.lock.json",
                )
            )
        if extra:
            issues.append(
                PackIssue(
                    "error",
                    "lock-extra-files",
                    f"Files not declared by the lock are present: {extra}",
                    "pack.lock.json",
                )
            )
        for relative in sorted(set(expected_by_path) & set(actual_by_path)):
            expected = expected_by_path[relative]
            actual = actual_by_path[relative]
            for key in ("bytes", "sha256", "media_type", "role"):
                if expected.get(key) != actual.get(key):
                    issues.append(
                        PackIssue(
                            "error",
                            "lock-file-mismatch",
                            f"Lock field {key!r} does not match the file inventory.",
                            relative,
                        )
                    )
                    break
        actual_content_hash = sha256_bytes(canonical_json(actual_rows).encode("utf-8"))
        if lock.get("content_sha256") != actual_content_hash:
            issues.append(
                PackIssue(
                    "error",
                    "lock-content-hash",
                    "pack.lock.json content_sha256 does not match the canonical inventory.",
                    "pack.lock.json",
                )
            )
    return issues


def _validate_asset_contract(
    inputs: PackInput,
    record: Mapping[str, Any],
    *,
    record_id: str,
    source_file: str,
    resource_file_set: set[str],
    lock_rows_by_path: Mapping[str, Mapping[str, Any]] | None,
) -> list[PackIssue]:
    """Cross-check one asset record against the acquired resource and lock values."""
    root = inputs.root
    issues: list[PackIssue] = []
    raw_refs = record.get("resource_refs")
    resource_refs = {
        str(value) for value in raw_refs
    } if isinstance(raw_refs, list) else set()
    raw_artifacts = record.get("artifacts")
    artifacts = (
        [row for row in raw_artifacts if isinstance(row, Mapping)]
        if isinstance(raw_artifacts, list)
        else []
    )

    artifacts_by_id: dict[str, Mapping[str, Any]] = {}
    artifact_paths: set[str] = set()
    for artifact in artifacts:
        artifact_id = str(artifact.get("artifact_id") or "")
        relative = str(artifact.get("path") or "")
        if artifact_id in artifacts_by_id:
            issues.append(
                PackIssue(
                    "error",
                    "asset-duplicate-artifact-id",
                    f"Asset record {record_id!r} repeats artifact_id {artifact_id!r}.",
                    source_file,
                )
            )
        else:
            artifacts_by_id[artifact_id] = artifact
        if relative in artifact_paths:
            issues.append(
                PackIssue(
                    "error",
                    "asset-duplicate-artifact-path",
                    f"Asset record {record_id!r} repeats artifact path {relative!r}.",
                    source_file,
                )
            )
        artifact_paths.add(relative)
        if not _safe_relative_file(relative) or relative not in resource_file_set:
            issues.append(
                PackIssue(
                    "error",
                    "asset-artifact-resource",
                    f"Asset record {record_id!r} artifact {artifact_id!r} refers to an undeclared resource: {relative}",
                    source_file,
                )
            )
            continue
        if relative not in resource_refs:
            issues.append(
                PackIssue(
                    "error",
                    "asset-artifact-ref",
                    f"Asset record {record_id!r} artifact {artifact_id!r} is absent from resource_refs.",
                    source_file,
                )
            )
        expected_media_type = str(artifact.get("media_type") or "")
        expected_sha256 = str(artifact.get("sha256") or "")
        if lock_rows_by_path is not None:
            lock_row = lock_rows_by_path.get(relative)
            if lock_row is None:
                issues.append(
                    PackIssue(
                        "error",
                        "asset-artifact-lock-missing",
                        f"Asset record {record_id!r} artifact path is absent from the lock: {relative}",
                        source_file,
                    )
                )
            elif (
                lock_row.get("media_type") != expected_media_type
                or lock_row.get("sha256") != expected_sha256
            ):
                issues.append(
                    PackIssue(
                        "error",
                        "asset-artifact-lock-mismatch",
                        f"Asset record {record_id!r} artifact media_type or sha256 differs from the lock: {relative}",
                        source_file,
                    )
                )
        else:
            if (
                inputs.media_type(relative) != expected_media_type
                or inputs.files[relative].sha256 != expected_sha256
            ):
                issues.append(
                    PackIssue(
                        "error",
                        "asset-artifact-file-mismatch",
                        f"Asset record {record_id!r} artifact media_type or sha256 differs from the file: {relative}",
                        source_file,
                    )
                )

    if record.get("asset_type") != "visual-evidence-bundle":
        return issues

    bundle_refs = sorted(
        relative
        for relative in resource_refs
        if PurePosixPath(relative).name == "visual-evidence-bundle.json"
    )
    if len(bundle_refs) != 1:
        issues.append(
            PackIssue(
                "error",
                "asset-bundle-reference",
                f"Visual-evidence asset {record_id!r} requires exactly one visual-evidence-bundle.json resource_ref.",
                source_file,
            )
        )
        return issues
    bundle_relative = bundle_refs[0]
    bundle_path = root / bundle_relative
    try:
        bundle = inputs.json(bundle_relative)
    except PackError as exc:
        issues.append(PackIssue("error", "asset-bundle-json", str(exc), bundle_relative))
        return issues
    issues.extend(_schema_issues(bundle, VISUAL_EVIDENCE_BUNDLE_SCHEMA_PATH, bundle_path))
    if not isinstance(bundle, Mapping):
        return issues

    duplicated_fields = (
        ("source_ref_id", "source_ref_id"),
        ("source_sha256", "source_sha256"),
        ("source_dimensions", "source_dimensions"),
        ("canonical_record_ids", "canonical_record_refs"),
        ("disposition", "disposition"),
        ("evidence_relation", "evidence_relation"),
    )
    for record_field, bundle_field in duplicated_fields:
        if record.get(record_field) != bundle.get(bundle_field):
            issues.append(
                PackIssue(
                    "error",
                    "asset-bundle-metadata-mismatch",
                    f"Asset record {record_id!r} field {record_field!r} differs from bundle field {bundle_field!r}.",
                    source_file,
                )
            )

    bundle_parent = PurePosixPath(bundle_relative).parent
    bundle_artifacts_by_id: dict[str, dict[str, Any]] = {}
    raw_bundle_artifacts = bundle.get("artifacts")
    if isinstance(raw_bundle_artifacts, list):
        for bundle_artifact in raw_bundle_artifacts:
            if not isinstance(bundle_artifact, Mapping):
                continue
            artifact_id = str(bundle_artifact.get("artifact_id") or "")
            raw_relative = str(bundle_artifact.get("path") or "")
            if artifact_id in bundle_artifacts_by_id:
                issues.append(
                    PackIssue(
                        "error",
                        "asset-bundle-duplicate-artifact-id",
                        f"Visual-evidence bundle repeats artifact_id {artifact_id!r}.",
                        bundle_relative,
                    )
                )
                continue
            if not _safe_relative_file(raw_relative):
                issues.append(
                    PackIssue(
                        "error",
                        "asset-bundle-artifact-path",
                        f"Visual-evidence bundle has an unsafe artifact path: {raw_relative!r}.",
                        bundle_relative,
                    )
                )
                continue
            bundle_artifacts_by_id[artifact_id] = {
                "artifact_id": artifact_id,
                "role": bundle_artifact.get("role"),
                "path": (bundle_parent / PurePosixPath(raw_relative)).as_posix(),
                "media_type": bundle_artifact.get("media_type"),
                "sha256": bundle_artifact.get("sha256"),
            }

    asset_ids = set(artifacts_by_id)
    bundle_ids = set(bundle_artifacts_by_id)
    if asset_ids != bundle_ids:
        issues.append(
            PackIssue(
                "error",
                "asset-bundle-artifact-set",
                f"Asset record {record_id!r} and its bundle declare different artifact IDs; missing={sorted(bundle_ids - asset_ids)}, extra={sorted(asset_ids - bundle_ids)}.",
                source_file,
            )
        )
    for artifact_id in sorted(asset_ids & bundle_ids):
        asset_artifact = artifacts_by_id[artifact_id]
        expected = bundle_artifacts_by_id[artifact_id]
        if any(asset_artifact.get(key) != expected.get(key) for key in (
            "artifact_id", "role", "path", "media_type", "sha256"
        )):
            issues.append(
                PackIssue(
                    "error",
                    "asset-bundle-artifact-mismatch",
                    f"Asset record {record_id!r} artifact {artifact_id!r} differs from its bundle manifest.",
                    source_file,
                )
            )
    return issues


def validate_pack(
    root: Path,
    *,
    require_lock: bool = False,
    verify_lock: bool = True,
) -> PackValidation:
    """Acquire one pack at the public file boundary, then validate its values."""
    from state_protocol import schema_read_scope
    with schema_read_scope():
        return validate_pack_input(PackInput.read(root), require_lock=require_lock, verify_lock=verify_lock)


def validate_pack_input(
    inputs: PackInput,
    *,
    require_lock: bool = False,
    verify_lock: bool = True,
) -> PackValidation:
    """Validate one acquired input without reopening any pack member."""
    from model_contract import recommended_parameter_issues, validate_model_record
    from resource_policy import KNOWN_RESOURCE_VALIDATORS, validate_known_resource
    root = inputs.root
    report = PackValidation(root=root)
    if not inputs.exists:
        report.issues.append(
            PackIssue("error", "missing-pack-root", "Pack root is not a directory.", str(root))
        )
        return report

    files = [root / relative for relative in inputs.files]
    report.issues.extend(inputs.issues)
    for relative, acquired in inputs.files.items():
        if acquired.text is None:
            continue
        found = {character for character in ("\u2014", "\u2013") if character in acquired.text}
        for character, name, codepoint in (
            ("\u2014", "em dash", "U+2014"),
            ("\u2013", "en dash", "U+2013"),
        ):
            if character in found:
                report.issues.append(
                    PackIssue(
                        "error",
                        "forbidden-punctuation",
                        f"Unicode {name} ({codepoint}) is forbidden in pack UTF-8 content.",
                        relative,
                    )
                )
    manifest_path = root / "pack.json"
    if "pack.json" not in inputs.files:
        report.issues.append(
            PackIssue("error", "missing-manifest", "Pack root must contain pack.json.", "pack.json")
        )
        return report
    try:
        manifest = inputs.json("pack.json")
    except PackError as exc:
        report.issues.append(PackIssue("error", "invalid-manifest-json", str(exc), "pack.json"))
        return report
    if not isinstance(manifest, dict):
        report.issues.append(
            PackIssue("error", "manifest-type", "pack.json must contain an object.", "pack.json")
        )
        return report
    report.manifest = manifest
    report.issues.extend(_schema_issues(manifest, PACK_SCHEMA_PATH, manifest_path))

    try:
        calver_key(manifest.get("release"), field="pack release")
    except ValueError as exc:
        report.issues.append(PackIssue("error", "calver", str(exc), "pack.json"))

    pack_id = str(manifest.get("pack_id") or "")
    dependencies = manifest.get("dependencies") or []
    optional_dependencies = manifest.get("optional_dependencies") or []
    dependency_ids = [
        str(row.get("pack_id") or "")
        for row in list(dependencies) + list(optional_dependencies)
        if isinstance(row, Mapping)
    ]
    if pack_id and pack_id in dependency_ids:
        report.issues.append(
            PackIssue("error", "self-dependency", "A pack cannot depend on itself.", "pack.json")
        )
    if len(dependency_ids) != len(set(dependency_ids)):
        report.issues.append(
            PackIssue(
                "error",
                "duplicate-dependency",
                "Dependency pack IDs must be unique across required and optional dependencies.",
                "pack.json",
            )
        )

    content = manifest.get("content") if isinstance(manifest.get("content"), Mapping) else {}
    record_patterns = [str(value) for value in content.get("record_globs") or []]
    resource_patterns = [str(value) for value in content.get("resource_globs") or []]
    if not record_patterns and not resource_patterns:
        report.issues.append(
            PackIssue(
                "error",
                "empty-content",
                "A pack must declare at least one record or resource glob.",
                "pack.json",
            )
        )
    record_files, record_glob_issues = inputs.expand(record_patterns)
    resource_files, resource_glob_issues = inputs.expand(resource_patterns)
    report.issues.extend(record_glob_issues)
    report.issues.extend(resource_glob_issues)
    # Every file below the root is declared, so a stray file cannot enter a lock.
    declared = {"pack.json", "pack.lock.json"}
    declared.update(path.relative_to(root).as_posix() for path in record_files)
    declared.update(path.relative_to(root).as_posix() for path in resource_files)
    for path in files:
        relative = path.relative_to(root).as_posix()
        if relative in declared or ("/" not in relative and _file_role(relative) in {"license", "documentation"}):
            continue
        report.issues.append(
            PackIssue(
                "error",
                "undeclared-file",
                "A file below the pack root is not the manifest, the lock, a top-level README, NOTICE or "
                "LICENSE, or a file a declared glob matches.",
                relative,
            )
        )
    eligible_resource_files: list[Path] = []
    for path in resource_files:
        relative = path.relative_to(root).as_posix()
        if relative in {"pack.json", "pack.lock.json"} or relative.startswith("records/"):
            report.issues.append(
                PackIssue(
                    "error",
                    "resource-location",
                    "Resource globs may not select record files or pack control files.",
                    relative,
                )
            )
            continue
        eligible_resource_files.append(path)
    resource_files = eligible_resource_files
    report.resource_files = [path.relative_to(root).as_posix() for path in resource_files]
    resource_file_set = set(report.resource_files)
    lock_path = root / "pack.lock.json"
    lock_rows_by_path: dict[str, Mapping[str, Any]] | None = None
    if verify_lock and "pack.lock.json" in inputs.files:
        try:
            lock_value = inputs.json("pack.lock.json")
        except PackError:
            lock_value = None
        if isinstance(lock_value, Mapping) and isinstance(lock_value.get("files"), list):
            raw_lock_rows = lock_value["files"]
            if all(
                isinstance(row, Mapping) and isinstance(row.get("path"), str)
                for row in raw_lock_rows
            ):
                lock_rows_by_path = {}
                for row in raw_lock_rows:
                    lock_rows_by_path.setdefault(str(row["path"]), row)
    raw_bindings = content.get("resource_bindings") or {}
    if isinstance(raw_bindings, Mapping):
        for name, raw_path in sorted(raw_bindings.items(), key=lambda item: str(item[0])):
            relative = str(raw_path)
            if not _safe_relative_file(relative):
                report.issues.append(
                    PackIssue(
                        "error",
                        "unsafe-resource-binding",
                        f"Named resource {name!r} must use one safe POSIX-relative file path.",
                        "pack.json",
                    )
                )
            elif relative not in resource_file_set:
                report.issues.append(
                    PackIssue(
                        "error",
                        "unselected-resource-binding",
                        f"Named resource {name!r} is not selected by resource_globs: {relative}",
                        "pack.json",
                    )
                )
            else:
                report.resource_bindings[str(name)] = relative

    for name, relative in sorted(report.resource_bindings.items()):
        if name not in KNOWN_RESOURCE_VALIDATORS:
            continue
        try:
            resource_value = inputs.json(relative)
        except PackError as exc:
            report.issues.append(
                PackIssue(
                    "error",
                    "known-resource-contract",
                    f"Named resource {name!r} is not valid JSON: {exc}",
                    relative,
                )
            )
            continue
        for message in validate_known_resource(name, resource_value):
            report.issues.append(
                PackIssue(
                    "error",
                    "known-resource-contract",
                    f"Named resource {name!r}: {message}",
                    relative,
                )
            )

    seen_ids: dict[str, str] = {}
    for path in record_files:
        relative = path.relative_to(root).as_posix()
        if not relative.startswith("records/") or path.suffix.lower() != ".json":
            report.issues.append(
                PackIssue(
                    "error",
                    "record-location",
                    "Record globs may select only JSON files below records/.",
                    relative,
                )
            )
            continue
        try:
            document = inputs.json(relative)
        except PackError as exc:
            report.issues.append(PackIssue("error", "invalid-record-json", str(exc), relative))
            continue
        report.issues.extend(_schema_issues(document, PACK_RECORD_SCHEMA_PATH, path))
        if not isinstance(document, Mapping):
            continue
        kind = str(document.get("kind") or "")
        category = str(document.get("category") or "") or None
        if kind == "module" and not category:
            report.issues.append(
                PackIssue(
                    "error",
                    "module-category",
                    "Module record files require a category.",
                    relative,
                )
            )
        for record in document.get("records") or []:
            if not isinstance(record, dict):
                continue
            record_id = str(record.get("id") or "")
            if not record_id:
                continue
            payload_category = str(record.get("category") or "") or None
            if kind == "module" and payload_category != category:
                report.issues.append(
                    PackIssue(
                        "error",
                        "module-record-category",
                        f"Module record {record_id!r} category {payload_category!r} "
                        f"does not match container category {category!r}.",
                        relative,
                    )
                )
            previous = seen_ids.get(record_id)
            if previous:
                report.issues.append(
                    PackIssue(
                        "error",
                        "duplicate-record-id",
                        f"Record ID {record_id!r} is already declared in {previous}.",
                        relative,
                    )
                )
                continue
            seen_ids[record_id] = relative
            if kind == "model":
                for message in validate_model_record(record):
                    report.issues.append(
                        PackIssue(
                            "error",
                            "model-record-contract",
                            message,
                            relative,
                        )
                    )
                # An offering that points at an attributed parameter schema points at
                # a file in this pack, and that file names the same model.
                for offering in record.get("offerings") or []:
                    if not isinstance(offering, dict) or not offering.get("schema_snapshot"):
                        continue
                    for message in _snapshot_issues(inputs, offering, str(record.get("id"))):
                        report.issues.append(
                            PackIssue("error", "observed-schema", message, relative)
                        )
                    # A recommendation the offering maps to a request key must be one
                    # the selected parameter schema accepts there.
                    for message in recommended_parameter_issues(record, offering, root, read_document=inputs.parameter_document):
                        report.issues.append(
                            PackIssue("error", "recommended-parameters", message, relative)
                        )
            if kind == "asset":
                references = record.get("resource_refs") or []
                if not isinstance(references, list) or not references:
                    report.issues.append(
                        PackIssue(
                            "error",
                            "asset-resource-refs",
                            f"Asset record {record_id!r} requires a non-empty resource_refs array.",
                            relative,
                        )
                    )
                    references = []
                normalized_refs = [str(value) for value in references]
                for resource_ref in normalized_refs:
                    if not _safe_relative_file(resource_ref) or resource_ref not in resource_file_set:
                        report.issues.append(
                            PackIssue(
                                "error",
                                "asset-resource-ref",
                                f"Asset record {record_id!r} refers to an undeclared resource: {resource_ref}",
                                relative,
                            )
                        )
                primary = str(record.get("primary_resource") or "")
                if primary and primary not in normalized_refs:
                    report.issues.append(
                        PackIssue(
                            "error",
                            "asset-primary-resource",
                            f"Asset record {record_id!r} primary_resource must also appear in resource_refs.",
                            relative,
                        )
                    )
                report.issues.extend(
                    _validate_asset_contract(
                        inputs,
                        record,
                        record_id=record_id,
                        source_file=relative,
                        resource_file_set=resource_file_set,
                        lock_rows_by_path=lock_rows_by_path,
                    )
                )
            search_terms = record.get("search_terms") or []
            if not isinstance(search_terms, list):
                report.issues.append(
                    PackIssue(
                        "error",
                        "search-terms-type",
                        f"Record {record_id!r} search_terms must be an array.",
                        relative,
                    )
                )
                search_terms = []
            for index, term in enumerate(search_terms):
                if not isinstance(term, Mapping):
                    report.issues.append(
                        PackIssue(
                            "error",
                            "search-term-type",
                            f"Record {record_id!r} search_terms[{index}] must be an object.",
                            relative,
                        )
                    )
                    continue
                phrase = str(term.get("phrase") or "").strip()
                facet = str(term.get("facet") or "").strip()
                source = str(term.get("source") or "").strip()
                try:
                    weight = float(term.get("weight"))
                except (TypeError, ValueError):
                    weight = float("nan")
                if not phrase:
                    report.issues.append(
                        PackIssue("error", "search-term-phrase", f"Record {record_id!r} has an invalid search phrase.", relative)
                    )
                if not re.fullmatch(r"[a-z][a-z0-9_-]*", facet):
                    report.issues.append(
                        PackIssue("error", "search-term-facet", f"Record {record_id!r} has an invalid search facet: {facet!r}.", relative)
                    )
                if not re.fullmatch(r"[a-z][a-z0-9_-]*", source):
                    report.issues.append(
                        PackIssue("error", "search-term-source", f"Record {record_id!r} has an invalid search source: {source!r}.", relative)
                    )
                if not math.isfinite(weight) or weight <= 0 or weight > 10:
                    report.issues.append(
                        PackIssue("error", "search-term-weight", f"Record {record_id!r} has an invalid search weight.", relative)
                    )
            record_category = (
                payload_category if kind == "module" else category or payload_category
            )
            report.records.append(PackRecord(kind, record_category, record, relative))

    report.lock_present = "pack.lock.json" in inputs.files
    if not report.records and not report.resource_files:
        if report.lock_present:
            report.issues.append(
                PackIssue(
                    "error",
                    "empty-released-content",
                    "A locked pack must contain at least one matched record or resource.",
                    "pack.lock.json",
                )
            )
        else:
            report.issues.append(
                PackIssue(
                    "warning",
                    "empty-development-content",
                    "This unlocked development pack has no matched records or resources.",
                    "pack.json",
                )
            )
    commons_owned = inputs.commons and manifest.get("pack_id") == COMMONS_PACK_ID
    if require_lock and not report.lock_present and not commons_owned:
        report.issues.append(
            PackIssue(
                "error",
                "missing-lock",
                "Released and installed packs require pack.lock.json.",
                "pack.lock.json",
            )
        )
    elif report.lock_present and verify_lock:
        report.issues.extend(_validate_lock(inputs, manifest))
    elif not report.lock_present and not commons_owned:
        report.issues.append(
            PackIssue(
                "warning",
                "development-pack",
                "pack.lock.json is absent; the directory is treated as a mutable development pack.",
                "pack.lock.json",
            )
        )
    return report


def require_valid(report: PackValidation) -> PackValidation:
    if report.valid:
        return report
    messages = [issue.message for issue in report.issues if issue.severity == "error"]
    raise PackError("Pack validation failed: " + "; ".join(messages))




def default_settings(
    *,
    extra_roots: Sequence[str | Path] = (),
    discovery_roots: Sequence[str | Path] | None = None,
    state_file: Path | None = None,
    cache_dir: Path | None = None,
    managed_root: Path | None = None,
    default_enabled_packs: Sequence[str] | None = None,
) -> runtime_paths.PackSettings:
    state_home = runtime_paths.user_data_home()
    if state_file is not None:
        resolved_state_file = state_file.resolve()
    elif cache_dir is not None:
        resolved_state_file = (cache_dir.resolve().parent / "pack-state.json").resolve()
    else:
        resolved_state_file = (state_home / "pack-state.json").resolve()
    if cache_dir is not None:
        resolved_cache_dir = cache_dir.resolve()
    elif state_file is not None:
        resolved_cache_dir = (resolved_state_file.parent / "cache").resolve()
    else:
        resolved_cache_dir = (state_home / "cache").resolve()
    # Personal packs live beside the state, outside the Skill directory, so a
    # Skill update that replaces its own packs/ leaves them in place.
    managed = (managed_root or resolved_state_file.parent / "packs").resolve()
    if discovery_roots is not None and extra_roots:
        raise PackError("Select additional pack roots or a complete discovery root list.")
    roots = discovery_roots if discovery_roots is not None else (ROOT / "packs", managed, *extra_roots)
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        resolved = Path(root).resolve()
        key = os.path.normcase(str(resolved))
        if key not in seen:
            seen.add(key)
            unique.append(resolved)
    if default_enabled_packs is None:
        resolved_defaults = tuple(load_state(DEFAULT_PACK_STATE_PATH)["enabled_packs"])
    else:
        resolved_defaults = tuple(str(value) for value in default_enabled_packs)
    # The floor belongs to the runtime that reads the user's own state file. A
    # runtime pointed at some other state file is an isolated one, and the
    # specification makes explicit user state the sole activation authority
    # there. The test is the resolved path, so naming the default path
    # explicitly keeps the floor and moving the state file elsewhere, however
    # it moved, drops it.
    isolated = resolved_state_file != (state_home / "pack-state.json").resolve()
    return runtime_paths.PackSettings(
        roots=tuple(unique),
        state_file=resolved_state_file,
        cache_dir=resolved_cache_dir,
        managed_root=managed,
        quarantine_root=(managed / ".quarantine").resolve(),
        default_enabled_packs=resolved_defaults,
        protected_pack_ids=() if isolated else resolved_defaults,
        initialize_all_discovered=(
            default_enabled_packs is None
            and load_json(PACK_INITIALIZATION_PATH)["enable_all_discovered"] is True
        ),
    )


def state_lock(settings: runtime_paths.PackSettings):
    """Hold the state file for one read-modify-write, across threads and processes."""
    initialize_state_file(settings)
    return file_lock(settings.state_file)


def _under_state_lock(operation):
    """Run one change to the state file while holding its lock, so none is lost."""

    @functools.wraps(operation)
    def locked(settings: runtime_paths.PackSettings, *arguments: Any, **options: Any) -> Any:
        with state_lock(settings):
            return operation(settings, *arguments, **options)

    return locked


def pack_runtime_arguments(
    settings: runtime_paths.PackSettings, *, pack_roots: Sequence[Path] | None = None,
) -> list[str]:
    """Use exact discovery roots by default, or explicit additions to the receiving installation."""
    roots = settings.roots if pack_roots is None else pack_roots
    return runtime_paths.selection_arguments(settings.state_file.resolve(), settings.cache_dir.resolve(),
                                            settings.managed_root.resolve(), (root.resolve() for root in roots),
                                            resolved=pack_roots is None)


def pack_cli_command(settings: runtime_paths.PackSettings) -> str:
    """The `pack_cli.py` invocation that acts on this runtime, for a printed fix."""
    return shown(python_argv(Path(__file__).with_name("pack_cli.py"), *pack_runtime_arguments(settings)))


def _manifest_only(pack_root: Path, *, acquired: AcquiredFile | None = None) -> tuple[dict[str, Any] | None, list[PackIssue]]:
    manifest_path = pack_root / "pack.json"
    try:
        value = acquired.json(pack_root) if acquired is not None else load_json(manifest_path)
    except PackError as exc:
        return None, [PackIssue("error", "manifest", str(exc), str(manifest_path))]
    if not isinstance(value, dict):
        return None, [
            PackIssue("error", "manifest-type", "pack.json must contain an object.", str(manifest_path))
        ]
    issues = _schema_issues(value, PACK_SCHEMA_PATH, manifest_path)
    return value, issues


def configured_roots(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any] | None = None,
) -> tuple[Path, ...]:
    state_value = dict(state or load_effective_state(settings))
    roots = list(settings.roots)
    roots.extend(Path(value).expanduser().resolve() for value in state_value.get("pack_roots") or [])
    output: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        resolved = root.resolve()
        key = os.path.normcase(str(resolved))
        if key not in seen:
            seen.add(key)
            output.append(resolved)
    return tuple(output)


def _configured_pack_locations(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any] | None = None,
) -> dict[str, Path]:
    locations_by_path: dict[str, Path] = {}
    for root in configured_roots(settings, state):
        if not root.is_dir():
            continue
        if (root / "pack.json").is_file():
            resolved = root.resolve()
            locations_by_path[os.path.normcase(str(resolved))] = resolved
        else:
            for child in sorted(root.iterdir(), key=lambda value: value.name.lower()):
                if (
                    child.is_dir()
                    and not child.name.startswith(".")
                    and (child / "pack.json").is_file()
                ):
                    resolved = child.resolve()
                    locations_by_path[os.path.normcase(str(resolved))] = resolved
    return locations_by_path


def _discover_pack_locations(
    locations_by_path: Mapping[str, Path],
    *, manifests: dict[Path, AcquiredFile] | None = None,
) -> tuple[dict[str, DiscoveredPack], list[PackIssue]]:
    discovered: dict[str, DiscoveredPack] = {}
    issues: list[PackIssue] = []

    claims: dict[str, list[tuple[Path, dict[str, Any], list[PackIssue]]]] = {}
    for pack_root in locations_by_path.values():
        acquired = None
        if manifests is not None:
            try:
                acquired = AcquiredFile.read(pack_root / "pack.json", "pack.json")
            except FileNotFoundError:
                issues.append(PackIssue("error", "manifest", f"Missing JSON file: {pack_root / 'pack.json'}", str(pack_root / "pack.json")))
                continue
            manifests[pack_root] = acquired
        manifest, manifest_issues = _manifest_only(pack_root, acquired=acquired)
        issues.extend(manifest_issues)
        if manifest is None:
            continue
        pack_id = str(manifest.get("pack_id") or "")
        if not PACK_ID_RE.fullmatch(pack_id):
            continue
        claims.setdefault(pack_id, []).append((pack_root, manifest, manifest_issues))

    for pack_id, rows in sorted(claims.items()):
        if len(rows) > 1:
            rendered = ", ".join(str(row[0]) for row in rows)
            issues.append(
                PackIssue(
                    "error",
                    "duplicate-pack-id",
                    f"Pack ID {pack_id!r} appears at multiple roots and every candidate is inactive: {rendered}.",
                    pack_id=pack_id,
                )
            )
            continue
        pack_root, manifest, manifest_issues = rows[0]
        if any(issue.severity == "error" for issue in manifest_issues):
            continue
        discovered[pack_id] = DiscoveredPack(pack_root, manifest)
    return discovered, issues


def discover_packs(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any] | None = None,
) -> tuple[dict[str, DiscoveredPack], list[PackIssue]]:
    return _discover_pack_locations(_configured_pack_locations(settings, state))


@dataclass(frozen=True)
class StateInput:
    """One state-file read owns both its value and whether it was absent."""
    value: Mapping[str, Any]
    present: bool

    @classmethod
    def read(cls, path: Path, *, default_enabled_packs: Sequence[str] = ()) -> StateInput:
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return cls(freeze({"pack_roots": [],
                               "enabled_packs": [str(value) for value in default_enabled_packs],
                               "disabled_packs": [], "pack_order": []}), False)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PackError(f"Invalid JSON in {path}: {exc}") from exc
        return cls(freeze(_state_value(path, value)), True)


def load_state(path: Path, *, default_enabled_packs: Sequence[str] = ()) -> dict[str, Any]:
    """Export the acquired state as an editable management value."""
    return mutable(StateInput.read(path, default_enabled_packs=default_enabled_packs).value)


def _state_value(path: Path, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PackError(f"Pack state must be an object: {path}")
    schema_errors = _schema_issues(value, PACK_STATE_SCHEMA_PATH, path)
    if schema_errors:
        raise PackError(
            f"Pack state failed schema validation: {schema_errors[0].message}: {path}"
        )
    unexpected = sorted(set(value) - {"pack_roots", "enabled_packs", "disabled_packs", "pack_order"})
    if unexpected:
        raise PackError(f"Pack state contains unexpected fields {unexpected}: {path}")
    enabled = value.get("enabled_packs")
    if not isinstance(enabled, list) or any(not isinstance(item, str) for item in enabled):
        raise PackError(f"enabled_packs must be an array of pack IDs: {path}")
    if len(enabled) != len(set(enabled)):
        raise PackError(f"enabled_packs contains duplicate IDs: {path}")
    pack_roots = value.get("pack_roots", [])
    if not isinstance(pack_roots, list) or any(not isinstance(item, str) for item in pack_roots):
        raise PackError(f"pack_roots must be an array of directory paths: {path}")
    normalized_roots = [str(Path(value).expanduser().resolve()) for value in pack_roots]
    if len(normalized_roots) != len(set(os.path.normcase(value) for value in normalized_roots)):
        raise PackError(f"pack_roots contains duplicate paths: {path}")
    return {
        "pack_roots": normalized_roots,
        "enabled_packs": list(enabled),
        # The packs the author chose to leave out. A discovered pack in neither
        # list has appeared since, and nobody has decided about it yet.
        "disabled_packs": [str(item) for item in value.get("disabled_packs") or []],
        # Which of two packs that neither requires the other supplies a name; earlier wins.
        "pack_order": [str(item) for item in value.get("pack_order") or []],
    }


def load_effective_state(
    settings: runtime_paths.PackSettings,
    *,
    only: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Load user state, or the first-use state when no user state exists.

    First use enables every discovered pack, or exactly the packs in `only`.
    """
    acquired = StateInput.read(settings.state_file, default_enabled_packs=settings.default_enabled_packs)
    state = mutable(acquired.value)
    if not acquired.present and (settings.initialize_all_discovered or only is not None):
        # A pack discovery cannot read is left out here and reported by every
        # command that loads the catalog, like any other unusable pack.
        discovered, _ = discover_packs(settings, state)
        if only is not None:
            unknown = sorted(set(only) - set(discovered))
            if unknown:
                raise PackError(f"Unknown pack ID: {', '.join(unknown)}")
            state["disabled_packs"] = sorted(set(discovered) - set(only))
            discovered = {pack_id: discovered[pack_id] for pack_id in only}
            state["enabled_packs"] = sorted(discovered)
        else:
            state["enabled_packs"] = sorted(set(state["enabled_packs"]) | set(discovered))
    return state


def save_state(path: Path, state: Mapping[str, Any], *, replace: bool = True) -> None:
    enabled = sorted(set(str(value) for value in state.get("enabled_packs") or []))
    roots: list[str] = []
    seen: set[str] = set()
    for value in state.get("pack_roots") or []:
        resolved = str(Path(value).expanduser().resolve())
        key = os.path.normcase(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)
    value: dict[str, Any] = {
        "pack_roots": roots,
        "enabled_packs": enabled,
    }
    disabled = sorted(set(str(item) for item in state.get("disabled_packs") or []) - set(enabled))
    if disabled:
        value["disabled_packs"] = disabled
    order = [str(item) for item in state.get("pack_order") or []]
    if order:
        value["pack_order"] = order
    schema_errors = _schema_issues(value, PACK_STATE_SCHEMA_PATH, path)
    if schema_errors:
        raise PackError(f"Pack state failed schema validation: {schema_errors[0].message}: {path}")
    raw = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    atomic(path, raw, replace=replace)


@_under_state_lock
def add_pack_root(settings: runtime_paths.PackSettings, root: Path) -> dict[str, Any]:
    state = load_effective_state(settings)
    resolved = root.expanduser().resolve()
    if not resolved.is_dir():
        raise PackError(f"Pack root is not a directory: {resolved}")
    proposed = {**state, "pack_roots": [*state["pack_roots"], str(resolved)]}
    discovered, _ = discover_packs(settings, proposed)
    missing = sorted(set(proposed["enabled_packs"]) - set(discovered))
    if missing:
        raise PackError(
            f"Adding this root would orphan enabled packs {missing}; disable them first. "
            "A pack UUID that appears under more than one root resolves from none of them."
        )
    save_state(settings.state_file, proposed)
    return load_effective_state(settings)


@_under_state_lock
def remove_pack_root(settings: runtime_paths.PackSettings, root: Path) -> dict[str, Any]:
    state = load_effective_state(settings)
    resolved_key = os.path.normcase(str(root.expanduser().resolve()))
    retained = [
        value
        for value in state["pack_roots"]
        if os.path.normcase(str(Path(value).resolve())) != resolved_key
    ]
    proposed = {**state, "pack_roots": retained}
    discovered, _ = discover_packs(settings, proposed)
    missing = sorted(set(proposed["enabled_packs"]) - set(discovered))
    if missing:
        raise PackError(
            f"Removing this root would orphan enabled packs {missing}; disable them first."
        )
    save_state(settings.state_file, proposed)
    return load_effective_state(settings)


def _required_pack_ids(manifest: Mapping[str, Any]) -> frozenset[str]:
    """The packs this one needs present. A dependency names a pack, not a version."""

    return frozenset(
        str(row.get("pack_id"))
        for row in manifest.get("dependencies") or []
        if isinstance(row, Mapping) and row.get("pack_id")
    )


def required_dependency_cycles(
    packs: Mapping[str, DiscoveredPack],
) -> list[tuple[str, ...]]:
    """Return canonical required-dependency cycles in the supplied pack set."""
    graph = {
        pack_id: sorted(set(_required_pack_ids(pack.manifest)) & set(packs))
        for pack_id, pack in packs.items()
    }
    visiting: list[str] = []
    visiting_set: set[str] = set()
    visited: set[str] = set()
    cycles: set[tuple[str, ...]] = set()

    def visit(pack_id: str) -> None:
        if pack_id in visited:
            return
        if pack_id in visiting_set:
            start = visiting.index(pack_id)
            cycle = visiting[start:]
            rotations = [tuple(cycle[index:] + cycle[:index]) for index in range(len(cycle))]
            cycles.add(min(rotations))
            return
        visiting.append(pack_id)
        visiting_set.add(pack_id)
        for dependency_id in graph.get(pack_id, []):
            visit(dependency_id)
        visiting.pop()
        visiting_set.remove(pack_id)
        visited.add(pack_id)

    for pack_id in sorted(graph):
        visit(pack_id)
    return sorted(cycles)


def _resolve_enabled_from_discovery(
    state_value: Mapping[str, Any],
    discovered: Mapping[str, DiscoveredPack],
) -> list[DiscoveredPack]:
    enabled_ids = [str(value) for value in state_value.get("enabled_packs") or []]
    missing = sorted(set(enabled_ids) - set(discovered))
    if missing:
        raise PackError(f"Enabled packs are missing: {missing}")
    selected = [discovered[pack_id] for pack_id in enabled_ids]
    for item in selected:
        require_valid(validate_pack(item.root))
    selected_by_id = {item.pack_id: item for item in selected}
    cycles = required_dependency_cycles(selected_by_id)
    if cycles:
        rendered = [" -> ".join((*cycle, cycle[0])) for cycle in cycles]
        raise PackError("Required dependency cycles are forbidden: " + "; ".join(rendered))
    for item in selected:
        for dependency_id in sorted(_required_pack_ids(item.manifest)):
            if dependency_id not in selected_by_id:
                raise PackError(
                    f"Enabled pack {item.pack_id!r} requires enabled pack {dependency_id!r}."
                )
    return selected


def resolve_enabled(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any] | None = None,
) -> list[DiscoveredPack]:
    state_value = dict(state or load_effective_state(settings))
    discovered, _ = discover_packs(settings, state_value)
    return _resolve_enabled_from_discovery(state_value, discovered)


def _resolve_enabled_with_managed_candidate(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any],
    *,
    target: Path,
    candidate: Path,
) -> list[DiscoveredPack]:
    """Validate the enabled graph as it would exist after publishing candidate."""
    locations = _configured_pack_locations(settings, state)
    locations[os.path.normcase(str(target.resolve()))] = candidate.resolve()
    discovered, _ = _discover_pack_locations(locations)
    return _resolve_enabled_from_discovery(state, discovered)


def resolve_enabled_lenient(
    settings: runtime_paths.PackSettings,
    state: Mapping[str, Any] | None = None,
) -> tuple[list[DiscoveredPack], list[PackIssue]]:
    """Resolve available enabled packs without retaining records from missing packs.

    Runtime lookup uses this form so an out-of-band pack deletion invalidates
    the cache immediately instead of making stale records searchable. Strict
    management operations continue to use ``resolve_enabled``.
    """
    state_value = dict(state or load_effective_state(settings))
    enabled_ids = [str(value) for value in state_value.get("enabled_packs") or []]
    discovered, discovery_issues = discover_packs(settings, state_value)
    issues: list[PackIssue] = list(discovery_issues)
    selected: list[DiscoveredPack] = []
    for pack_id in enabled_ids:
        pack = discovered.get(pack_id)
        if pack is None:
            issues.append(
                PackIssue(
                    "error",
                    "enabled-pack-unavailable",
                    f"Enabled pack is missing or has an invalid manifest: {pack_id}",
                    pack_id=pack_id,
                )
            )
        else:
            selected.append(pack)
    return selected, issues


@_under_state_lock
def enable_pack(settings: runtime_paths.PackSettings, pack_id: str) -> dict[str, Any]:
    if not PACK_ID_RE.fullmatch(pack_id):
        raise PackError(f"Pack ID must be a lowercase UUIDv7: {pack_id!r}")
    state = load_effective_state(settings)
    discovered, _ = discover_packs(settings, state)
    target = discovered.get(pack_id)
    if target is None:
        raise PackError(f"Unknown pack ID: {pack_id}")
    required = _required_pack_ids(target.manifest)
    missing = sorted(set(required) - set(state["enabled_packs"]))
    if missing:
        raise PackError(f"Enable required dependencies first: {missing}")
    proposed = {
        **state,
        "enabled_packs": sorted({*state["enabled_packs"], pack_id}),
        "disabled_packs": [value for value in state["disabled_packs"] if value != pack_id],
    }
    # The pack being enabled and the packs it requires are validated. Every
    # other enabled pack keeps its own standing, which the catalog reports; a
    # large pack elsewhere is not read in full to enable a small one.
    closure: dict[str, DiscoveredPack] = {}
    waiting = [pack_id]
    while waiting:
        current = waiting.pop()
        if current in closure:
            continue
        if current not in discovered:
            raise PackError(f"Enabled pack {pack_id!r} requires enabled pack {current!r}, which is missing.")
        closure[current] = discovered[current]
        waiting.extend(sorted(_required_pack_ids(discovered[current].manifest)))
    for pack in closure.values():
        require_valid(validate_pack(pack.root))
    cycles = required_dependency_cycles(
        {key: discovered[key] for key in proposed["enabled_packs"] if key in discovered}
    )
    if any(pack_id in cycle for cycle in cycles):
        rendered = [" -> ".join((*cycle, cycle[0])) for cycle in cycles if pack_id in cycle]
        raise PackError("Required dependency cycles are forbidden: " + "; ".join(rendered))
    if pack_id in state["enabled_packs"]:
        return state
    save_state(settings.state_file, proposed)
    return proposed


@_under_state_lock
def disable_pack(settings: runtime_paths.PackSettings, pack_id: str, *, cascade: bool = False) -> dict[str, Any]:
    if not PACK_ID_RE.fullmatch(pack_id):
        raise PackError(f"Pack ID must be a lowercase UUIDv7: {pack_id!r}")
    if pack_id in settings.protected_pack_ids:
        raise PackError(
            f"Pack {pack_id!r} is a bundled default pack and cannot be disabled; "
            "it supplies the shipped catalog records and named resources every "
            "other pack resolves against."
        )
    state = load_effective_state(settings)
    enabled = set(state["enabled_packs"])
    if pack_id not in enabled:
        # Disabling a pack that is not enabled records the decision, so the
        # pack is not asked about again.
        proposed = {
            **state,
            "disabled_packs": sorted({*state["disabled_packs"], pack_id}),
        }
        if proposed == state:
            return state
        save_state(settings.state_file, proposed)
        return proposed
    discovered, _ = discover_packs(settings)
    dependents = {
        current_id
        for current_id in enabled
        if current_id in discovered and pack_id in _required_pack_ids(discovered[current_id].manifest)
    }
    if dependents and not cascade:
        raise PackError(
            f"Pack {pack_id!r} is required by enabled packs {sorted(dependents)}; use cascade to disable them together."
        )
    removal = {pack_id}
    if cascade:
        changed = True
        while changed:
            changed = False
            for current_id in enabled - removal:
                if current_id not in discovered:
                    continue
                if set(_required_pack_ids(discovered[current_id].manifest)) & removal:
                    removal.add(current_id)
                    changed = True
    proposed = {
        **state,
        "enabled_packs": sorted(enabled - removal),
        "disabled_packs": sorted({*state["disabled_packs"], *removal}),
    }
    save_state(settings.state_file, proposed)
    return proposed


@dataclass(frozen=True)
class RuntimeInputs:
    """The state, discovery and exact selected contents acquired for one read."""
    state: Mapping[str, Any]
    discovered: Mapping[str, DiscoveredPack]
    selected: tuple[DiscoveredPack, ...]
    packs: Mapping[str, PackInput]
    issues: tuple[PackIssue, ...]
    snapshot: Mapping[str, Any]


def acquire_runtime_inputs(settings: runtime_paths.PackSettings, *, strict: bool = False) -> RuntimeInputs:
    """Acquire the runtime once; downstream stages consume these values.

    Disabled packs contribute only their manifests to discovery. Selected pack
    files are streamed once for their digests and retained text. The snapshot
    hashes those same contents, including the manifest already read by discovery.
    """
    from state_protocol import schema_read_scope
    with schema_read_scope():
        acquired_state = StateInput.read(settings.state_file, default_enabled_packs=settings.default_enabled_packs)
        state = mutable(acquired_state.value)
        manifests: dict[Path, AcquiredFile] = {}
        discovered, discovery_issues = _discover_pack_locations(
            _configured_pack_locations(settings, state), manifests=manifests)
        if not acquired_state.present and settings.initialize_all_discovered:
            state["enabled_packs"] = sorted(set(state["enabled_packs"]) | set(discovered))
        selected: list[DiscoveredPack] = []
        issues = list(discovery_issues)
        for pack_id in state["enabled_packs"]:
            pack = discovered.get(pack_id)
            if pack is None:
                if strict:
                    missing = sorted(set(state["enabled_packs"]) - set(discovered))
                    raise PackError(f"Enabled packs are missing: {missing}")
                issues.append(PackIssue("error", "enabled-pack-unavailable",
                    f"Enabled pack is missing or has an invalid manifest: {pack_id}", pack_id=pack_id))
            else:
                selected.append(pack)
        packs = {
            pack.pack_id: PackInput.read(pack.root, manifest=manifests[pack.root], manifest_value=pack.manifest)
            for pack in selected
        }
        if strict:
            for pack in selected:
                require_valid(validate_pack_input(packs[pack.pack_id]))
            cycles = required_dependency_cycles({pack.pack_id: pack for pack in selected})
            if cycles:
                rendered = [" -> ".join((*cycle, cycle[0])) for cycle in cycles]
                raise PackError("Required dependency cycles are forbidden: " + "; ".join(rendered))
            for pack in selected:
                for dependency in sorted(_required_pack_ids(pack.manifest)):
                    if dependency not in packs:
                        raise PackError(f"Enabled pack {pack.pack_id!r} requires enabled pack {dependency!r}.")
        payload = {
            "enabled_packs": list(state["enabled_packs"]),
            "pack_order": list(state["pack_order"]),
            "available_enabled_packs": [pack.pack_id for pack in selected],
            "discovery_issues": [issue.to_dict() for issue in issues],
            "packs": [packs[pack.pack_id].snapshot(pack.pack_id) for pack in selected],
        }
        payload["fingerprint"] = sha256_bytes(canonical_json(payload).encode("utf-8"))
        return RuntimeInputs(freeze(state), MappingProxyType(discovered), tuple(selected),
                             MappingProxyType(packs), tuple(issues), freeze(payload))


def quick_pack_snapshot(pack: DiscoveredPack) -> dict[str, Any]:
    """Read the exact contents of one pack and export their fingerprint input."""
    return PackInput.read(pack.root).snapshot(pack.pack_id)


def active_snapshot(settings: runtime_paths.PackSettings, *, strict: bool = False) -> dict[str, Any]:
    """Export the content identity from the same owner used by cache construction."""
    return mutable(acquire_runtime_inputs(settings, strict=strict).snapshot)


def _safe_extract_zip(archive: Path, destination: Path) -> Path:
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            members: list[tuple[zipfile.ZipInfo, PurePosixPath, str, bool]] = []
            member_keys: set[str] = set()
            file_keys: set[str] = set()
            for info in infos:
                if info.flag_bits & 0x1:
                    raise PackError(
                        f"Encrypted archive members are not supported: {info.filename!r}"
                    )
                if "\\" in info.filename:
                    raise PackError(f"Archive member uses a backslash path: {info.filename!r}")
                member = PurePosixPath(info.filename)
                if (
                    member.is_absolute()
                    or not member.parts
                    or any(part in {"", ".", ".."} for part in member.parts)
                    or re.match(r"^[A-Za-z]:", member.parts[0])
                ):
                    raise PackError(f"Archive member has an unsafe path: {info.filename!r}")
                member_key = "/".join(os.path.normcase(part) for part in member.parts)
                if member_key in member_keys:
                    raise PackError(f"Archive contains a duplicate member path: {info.filename!r}")
                member_keys.add(member_key)
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise PackError(f"Archive contains a symbolic link: {info.filename!r}")
                is_directory = info.is_dir()
                if not is_directory:
                    file_keys.add(member_key)
                members.append((info, member, member_key, is_directory))

            for info, member, member_key, _ in members:
                parts = member_key.split("/")
                for end in range(1, len(parts)):
                    if "/".join(parts[:end]) in file_keys:
                        raise PackError(
                            "Archive contains a file/directory path collision: "
                            f"{info.filename!r}"
                        )

            for info, member, _, is_directory in members:
                target = destination.joinpath(*member.parts)
                _relative_path(destination, target)
                if is_directory:
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as source, target.open("wb") as output:
                        shutil.copyfileobj(source, output)
    except (zipfile.BadZipFile, EOFError) as exc:
        raise PackError(f"Invalid or truncated ZIP archive {archive}: {exc}") from exc
    if (destination / "pack.json").is_file():
        return destination
    roots = [
        child for child in destination.iterdir()
        if child.is_dir() and (child / "pack.json").is_file()
    ]
    if len(roots) != 1:
        raise PackError("Archive must contain pack.json at its root or in one top-level directory.")
    return roots[0]


def _source_pack_root(source: Path, temporary_root: Path) -> Path:
    source = source.resolve()
    if source.is_dir():
        return source
    if source.is_file() and source.suffix.lower() == ".zip":
        extracted = temporary_root / "extracted"
        extracted.mkdir()
        return _safe_extract_zip(source, extracted)
    raise PackError("Pack source must be a directory or a .zip archive.")


def _within(path: Path, root: Path) -> bool:
    resolved = path.resolve()
    base = root.resolve()
    return resolved == base or base in resolved.parents


def _make_owner_writable(path: Path) -> None:
    mode = path.stat().st_mode
    owner_bits = stat.S_IWUSR
    if path.is_dir():
        owner_bits |= stat.S_IRUSR | stat.S_IXUSR
    path.chmod(mode | owner_bits)


def _copy_pack_tree(source: Path, destination: Path) -> None:
    """Copy exact file bytes without importing source permission metadata."""
    destination.mkdir()
    _make_owner_writable(destination)
    for source_path in sorted(source.iterdir(), key=lambda value: value.name):
        if _is_link(source_path):
            raise PackError(
                "Symbolic links and directory junctions are forbidden in packs: "
                f"{source_path}"
            )
        destination_path = destination / source_path.name
        if source_path.is_dir():
            _copy_pack_tree(source_path, destination_path)
        elif source_path.is_file():
            shutil.copyfile(source_path, destination_path)
            _make_owner_writable(destination_path)
        else:
            raise PackError(f"Unsupported pack filesystem entry: {source_path}")


def _remove_transaction_tree(path: Path) -> None:
    """Remove a transaction-owned tree, including read-only partial copies."""
    if not path.exists():
        return
    _make_owner_writable(path)
    for child in path.rglob("*"):
        _make_owner_writable(child)

    def retry_with_write_permission(function: Any, value: str, _: Any) -> None:
        target = Path(value)
        _make_owner_writable(target)
        function(value)

    shutil.rmtree(path, onerror=retry_with_write_permission)


def _note_secondary_failure(
    original: BaseException,
    operation: str,
    secondary: BaseException,
) -> None:
    original.add_note(f"{operation} also failed: {secondary}")


def install_pack(
    settings: runtime_paths.PackSettings,
    source: Path,
    *,
    update: bool = False,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="cpb-pack-install-") as temp:
        source_root = _source_pack_root(source, Path(temp))
        report = require_valid(validate_pack(source_root, require_lock=True))
        assert report.pack_id and report.release
        target = settings.managed_root.resolve() / report.pack_id
        if update and not target.exists():
            raise PackError(
                f"Cannot update pack {report.pack_id}: it is not installed in the managed root."
            )
        settings.managed_root.mkdir(parents=True, exist_ok=True)
        if _is_link(target):
            raise PackError(f"Managed pack target must not be a link: {target}")
        if not _within(target, settings.managed_root):
            raise PackError("Resolved installation target escapes the managed pack root.")
        if target.exists() and not update:
            raise PackError(f"Pack is already installed: {report.pack_id}")
        previous_release: str | None = None
        if target.exists():
            previous = require_valid(validate_pack(target))
            previous_release = previous.release
            if not previous_release or calver_key(report.release) <= calver_key(previous_release):
                raise PackError(
                    f"Update release must be newer than {previous_release}; got {report.release}."
                )
        staging = settings.managed_root / f".staging-{report.pack_id}-{uuid.uuid4().hex}"
        backup: Path | None = None
        quarantine_created = False
        try:
            _copy_pack_tree(source_root, staging)
            require_valid(validate_pack(staging, require_lock=True))
            state = load_effective_state(settings)
            if report.pack_id in state["enabled_packs"]:
                _resolve_enabled_with_managed_candidate(
                    settings,
                    state,
                    target=target,
                    candidate=staging,
                )
            if target.exists():
                quarantine_created = not settings.quarantine_root.exists()
                settings.quarantine_root.mkdir(parents=True, exist_ok=True)
                if not _within(settings.quarantine_root, settings.managed_root):
                    raise PackError("Quarantine must remain inside the managed pack root.")
                backup = settings.quarantine_root / (
                    f"{report.pack_id}-{previous_release}-replaced-{int(time.time())}-{uuid.uuid4().hex[:8]}"
                )
                os.replace(target, backup)
            os.replace(staging, target)
        except Exception as original:
            if backup is not None:
                try:
                    if backup.exists() and not target.exists():
                        os.replace(backup, target)
                except Exception as rollback_error:
                    _note_secondary_failure(
                        original,
                        f"Rollback to the original pack at {target}",
                        rollback_error,
                    )
            try:
                if staging.exists():
                    _remove_transaction_tree(staging)
            except Exception as cleanup_error:
                _note_secondary_failure(
                    original,
                    f"Cleanup of transaction staging directory {staging}",
                    cleanup_error,
                )
            try:
                if quarantine_created and settings.quarantine_root.exists():
                    if not any(settings.quarantine_root.iterdir()):
                        _make_owner_writable(settings.quarantine_root)
                        settings.quarantine_root.rmdir()
            except Exception as cleanup_error:
                _note_secondary_failure(
                    original,
                    f"Cleanup of transaction quarantine directory {settings.quarantine_root}",
                    cleanup_error,
                )
            raise
        return {
            "ok": True,
            "operation": "update" if update else "install",
            "pack_id": report.pack_id,
            "release": report.release,
            "path": str(target),
            "previous_release": previous_release,
            "recoverable_backup": str(backup) if backup else None,
        }


@_under_state_lock
def remove_pack(settings: runtime_paths.PackSettings, pack_id: str) -> dict[str, Any]:
    if not PACK_ID_RE.fullmatch(pack_id):
        raise PackError(f"Pack ID must be a lowercase UUIDv7: {pack_id!r}")
    state = load_effective_state(settings)
    if pack_id in state["enabled_packs"]:
        raise PackError("Disable the pack before removing it.")
    target = settings.managed_root.resolve() / pack_id
    if _is_link(target):
        raise PackError(f"Managed pack target must not be a link: {target}")
    if not _within(target, settings.managed_root) or not target.is_dir():
        raise PackError(f"Pack is not installed in the managed root: {pack_id}")
    release: str | None = None
    manifest, _ = _manifest_only(target)
    if isinstance(manifest, Mapping):
        candidate_release = manifest.get("release")
        try:
            calver_key(candidate_release, field="pack release")
        except ValueError:
            pass
        else:
            release = candidate_release
    settings.quarantine_root.mkdir(parents=True, exist_ok=True)
    if not _within(settings.quarantine_root, settings.managed_root):
        raise PackError("Quarantine must remain inside the managed pack root.")
    release_token = release or "unknown-release"
    quarantine = settings.quarantine_root / (
        f"{pack_id}-{release_token}-removed-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    )
    os.replace(target, quarantine)
    remaining = {
        **state,
        "disabled_packs": [value for value in state["disabled_packs"] if value != pack_id],
    }
    if remaining != state:
        save_state(settings.state_file, remaining)
    return {
        "ok": True,
        "operation": "remove",
        "pack_id": pack_id,
        "release": release,
        "quarantine_path": str(quarantine),
        "recoverable": True,
    }


def list_packs(
    settings: runtime_paths.PackSettings,
    *,
    verify_lock: bool = True,
) -> dict[str, Any]:
    """List discovered packs without overstating runtime eligibility."""

    state = load_effective_state(settings)
    enabled = set(state["enabled_packs"])
    discovered, issues = discover_packs(settings, state)
    rows: list[dict[str, Any]] = []
    for pack_id, pack in sorted(discovered.items()):
        validation = validate_pack(pack.root, verify_lock=verify_lock)
        lock_issue_codes = {
            "invalid-lock-json", "lock-pack-id", "lock-release",
            "lock-inventory", "lock-duplicate-path", "lock-missing-files",
            "lock-extra-files", "lock-file-mismatch", "lock-content-hash",
            "missing-lock",
        }
        structurally_valid = not any(
            issue.severity == "error" and issue.code not in lock_issue_codes
            for issue in validation.issues
        )
        lock_errors = [
            issue for issue in validation.issues
            if issue.severity == "error" and issue.code in lock_issue_codes
        ]
        lock_verified = bool(
            verify_lock and validation.lock_present and not lock_errors
        )
        rows.append(
            {
                "pack_id": pack_id,
                "name": pack.manifest.get("name"),
                "release": pack.release,
                "capabilities": sorted(
                    str(value) for value in pack.manifest.get("capabilities") or []
                ),
                "enabled": pack_id in enabled,
                "root": str(pack.root),
                "lock_present": validation.lock_present,
                "lock_verified": lock_verified,
                "record_count": len(validation.records),
                "structurally_valid": structurally_valid,
                "valid": validation.valid if verify_lock else None,
                "errors": [
                    issue.to_dict()
                    for issue in validation.issues
                    if issue.severity == "error"
                ],
            }
        )
    return {
        "ok": not any(issue.severity == "error" for issue in issues),
        "lock_verification_requested": verify_lock,
        "state_file": str(settings.state_file),
        "roots": [str(root) for root in configured_roots(settings, state)],
        "enabled_packs": sorted(enabled),
        "packs": rows,
        "discovery_issues": [issue.to_dict() for issue in issues],
        # An id claimed by more than one enabled pack resolves to the pack that
        # outranks the others, or to the one that declares it replaces them;
        # otherwise it is excluded from the catalog entirely. That is settled
        # where the catalog is resolved, so it is reported here rather than
        # discovered by a lookup that comes back empty.
        "catalog_diagnostics": _catalog_diagnostics(settings),
    }


def _catalog_diagnostics(settings: runtime_paths.PackSettings) -> list[dict[str, Any]]:
    try:
        from pack_cache import load_runtime_catalog

        return [dict(row) for row in load_runtime_catalog(settings).diagnostics]
    except Exception:  # noqa: BLE001 - listing packs must not fail on a cold cache
        return []


def initialize_state_file(settings: runtime_paths.PackSettings, *, only: Sequence[str] | None = None) -> bool:
    """Persist the first-use state when the state file is absent; say whether it was.

    `only` names the packs a new state enables instead of every discovered one.
    An existing state file is never rewritten, so deliberate disabling survives.
    """
    if settings.state_file.is_file():
        if only is not None and set(load_state(settings.state_file)["enabled_packs"]) != set(only):
            raise PackError(
                f"{settings.state_file} already exists and enables other packs; "
                "--only chooses the packs of a new state"
            )
        return False
    try:
        save_state(settings.state_file, load_effective_state(settings, only=only), replace=False)
    except FileExistsError:
        # Another initializer or explicit state writer owns the complete file.
        if only is not None and set(load_state(settings.state_file)["enabled_packs"]) != set(only):
            raise PackError(
                f"{settings.state_file} already exists and enables other packs; "
                "--only chooses the packs of a new state"
            ) from None
        return False
    return True
