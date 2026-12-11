#!/usr/bin/env python3
"""Shared command-line boundary for selecting one exact pack runtime."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from runtime_paths import PackSettings


PACK_RUNTIME_SELECTION_HELP = (
    "Select one explicit pack runtime with --state-file, --cache-dir, and --managed-root together. "
    "Omit all three to use the configured default runtime. "
    "With the explicit three-path selection, use repeatable --pack-root for additional roots "
    "or repeatable --discovery-root for the complete invocation root list. The pack state also "
    "supplies any roots registered in it."
)


@dataclass(frozen=True)
class PackRuntimeContext:
    """Resolved runtime and the root selection used to acquire it."""

    settings: PackSettings
    pack_roots: tuple[Path, ...]
    def options(self) -> dict:
        """Retain the acquired roots in an editable work action."""
        from runtime_paths import selection_options
        settings = self.settings
        return selection_options(settings.state_file, settings.cache_dir, settings.managed_root,
                                 settings.roots, resolved=True)

    def command_arguments(self) -> list[str]:
        """Return a complete runtime argument vector for a child process."""
        from pack_manager import pack_runtime_arguments
        return pack_runtime_arguments(self.settings)


def add_pack_runtime_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the complete pack-runtime selector shared by catalog-aware CLIs."""
    group = parser.add_argument_group("pack runtime", PACK_RUNTIME_SELECTION_HELP)
    group.add_argument("--state-file", type=Path, help="Pack-state path in the explicit three-path selection")
    group.add_argument("--cache-dir", type=Path, help="Derived-cache directory in the explicit three-path selection")
    group.add_argument("--managed-root", type=Path, help="Managed-pack root in the explicit three-path selection")
    roots = group.add_mutually_exclusive_group()
    roots.add_argument(
        "--pack-root",
        action="append",
        type=Path,
        default=[],
        help="Additional discovery root for this invocation; use with all three runtime paths and repeat for multiple roots",
    )
    roots.add_argument(
        "--discovery-root",
        action="append",
        type=Path,
        help="Complete invocation root list, including bundled and managed roots when selected. "
             "Use to replay a resolved selection without adding this installation's roots.",
    )


def has_pack_runtime_arguments(args: argparse.Namespace) -> bool:
    """Return whether the caller supplied any runtime-selection argument."""
    return bool(
        getattr(args, "state_file", None)
        or getattr(args, "cache_dir", None)
        or getattr(args, "managed_root", None)
        or getattr(args, "pack_root", None)
        or getattr(args, "discovery_root", None)
    )


def resolve_pack_runtime(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> PackRuntimeContext:
    """Validate and resolve CLI runtime paths without partial fallbacks."""
    runtime_paths = (
        getattr(args, "state_file", None),
        getattr(args, "cache_dir", None),
        getattr(args, "managed_root", None),
    )
    if any(value is not None for value in runtime_paths) and not all(
        value is not None for value in runtime_paths
    ):
        parser.error("--state-file, --cache-dir, and --managed-root must be supplied together")
    pack_roots = tuple(Path(value).resolve() for value in getattr(args, "pack_root", ()) or ())
    discovery_roots = getattr(args, "discovery_root", None)
    if (pack_roots or discovery_roots) and not all(value is not None for value in runtime_paths):
        option = "--discovery-root" if discovery_roots else "--pack-root"
        parser.error(option + " requires explicit --state-file, --cache-dir, and --managed-root")

    from pack_manager import default_settings
    settings = default_settings(
        extra_roots=pack_roots,
        discovery_roots=discovery_roots,
        state_file=runtime_paths[0],
        cache_dir=runtime_paths[1],
        managed_root=runtime_paths[2],
    )
    return PackRuntimeContext(settings=settings, pack_roots=pack_roots)
