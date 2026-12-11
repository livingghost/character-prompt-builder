#!/usr/bin/env python3
"""Read how one service is called: transport, endpoint, auth shape, envelope, operations, delivery, and when that was observed.

Usage: python scripts/service_profile.py <service-id> [--profiles <services.json>] [--json]
       [--state-file PATH] [--cache-dir PATH] [--managed-root PATH]

The record is the `service-profiles` resource of the active pack runtime, so
nothing here carries an endpoint of its own. Print it beside anything sent to
the service, so an ageing record is seen before it fails.
"""
from __future__ import annotations
import operation_context as _operation_context

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pack_cache import load_runtime_catalog  # noqa: E402
from pack_manager import PackError, default_settings  # noqa: E402
from transport_contract import NAME  # noqa: E402

RESOURCE = "service-profiles"


def resolve_path(explicit: str | None, *, state_file: str | None, cache_dir: str | None, managed_root: str | None,
                 settings: Any = None) -> Path:
    """The service-profiles resource of a pack runtime: the one given, or the one these three paths settle.

    A caller that already resolved a runtime passes its settings, so the service
    record and the model record that names it come from the same set of packs.
    """
    if explicit:
        return Path(explicit)
    if settings is None:
        settings = default_settings(
            state_file=Path(state_file) if state_file else None,
            cache_dir=Path(cache_dir) if cache_dir else None,
            managed_root=Path(managed_root) if managed_root else None,
        )
    catalog = load_runtime_catalog(settings)
    resource = catalog.resources.get(RESOURCE)
    if resource is None:
        raise PackError(f"no enabled pack provides the {RESOURCE} resource")
    return Path(resource.path)


def load_service(service: str, path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return select_service(service, data, label=path)


def select_service(service: str, data: Any, *, label: Any = 'service-profiles',
                   required: bool = True) -> dict[str, Any] | None:
    """Select one service from an acquired document without reading a path."""
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        raise PackError(f"{label}: not a service-profiles record")
    record = services.get(service)
    if record is None:
        if not required:
            return None
        raise PackError(f"{label}: no service {service!r}; it records {sorted(services)}")
    transport = record.get("transport") if isinstance(record, dict) else None
    if not isinstance(transport, str) or not NAME.fullmatch(transport):
        raise PackError(f"{label}: the service {service!r} gives the transport {transport!r}; a transport is the "
                        "<name> of scripts/transport_<name>.py, in lowercase letters, digits and underscores")
    return record


def active_service(service: str) -> dict[str, Any] | None:
    """Read the selected service from acquired pack bytes, when it is registered."""
    from catalog_retrieval.runtime import load_pack_catalog, selected_pack_settings
    from execution_contract import decode
    from pack_cache import resource_warning
    from runtime_snapshot import CompileRuntime

    catalog = load_pack_catalog()
    problem = resource_warning(catalog, RESOURCE)
    if problem:
        raise ValueError(problem)
    if RESOURCE not in catalog.resources:
        return None
    read_resource = catalog.resource_reader
    if read_resource is None:
        read_resource = CompileRuntime.from_catalog(catalog, selected_pack_settings()).read_guidance
    selected = read_resource(RESOURCE)
    if selected is None:
        return None
    origin, raw = selected
    try:
        return select_service(service, decode(raw), label=origin['path'], required=False)
    except PackError as exc:
        raise ValueError(str(exc)) from exc


def _watch_schedule(delivery: dict[str, Any]) -> str:
    """How resume --watch asks again for a pending task of this delivery entry."""
    interval = delivery.get("poll_interval_seconds")
    if interval is None:
        return "no poll schedule declared, so resume --watch needs --interval"
    from production_execution import PollSchedule
    schedule = PollSchedule(float(delivery.get("poll_first_delay_seconds") or 0), float(interval),
                            float(delivery.get("poll_backoff_factor") or 1),
                            float(delivery.get("poll_max_interval_seconds") or interval))
    return "resume --watch asks " + schedule.describe()


def main(argv: list[str] | None = None) -> int:
    parser = _operation_context.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("service")
    parser.add_argument("--profiles", help="Path to a service-profiles JSON file, instead of the active pack's")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--state-file")
    parser.add_argument("--cache-dir")
    parser.add_argument("--managed-root")
    args = parser.parse_args(argv)
    try:
        path = resolve_path(args.profiles, state_file=args.state_file, cache_dir=args.cache_dir, managed_root=args.managed_root)
        record = load_service(args.service, path)
    except (PackError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"service": args.service, "path": str(path), "record": record}, ensure_ascii=False, indent=2))
        return 0
    endpoint = record.get("endpoint") or {}
    auth = record.get("auth") or {}
    print(f"{args.service}: {record.get('label')} (observed {record.get('observed_at')}, read from {path})")
    print(f"  transport  scripts/transport_{record['transport']}.py")
    print(f"  endpoint   {endpoint.get('method', 'POST')} {endpoint.get('base_url')}")
    print(f"  auth       {auth.get('scheme')} in {auth.get('header')}; value selected by the Studio profile for {args.service}")
    print(f"  request    {(record.get('envelope') or {}).get('request')}")
    print("  operations")
    for name, operation in (record.get("operations") or {}).items():
        print(f"    {name:<16} {operation.get('purpose')}; returns {operation.get('returns')}")
    print("  delivery")
    for name, delivery in (record.get("delivery") or {}).items():
        print(f"    {name:<16} {delivery.get('mode')}; poll {delivery.get('poll')}; {_watch_schedule(delivery)}")
    return 0


if __name__ == "__main__":
    import stdio_utf8
    stdio_utf8.configure()
    raise SystemExit(_operation_context.run_cli(main))
