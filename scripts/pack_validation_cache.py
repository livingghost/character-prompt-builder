"""Reuse pure pack validation after current bytes and schema ownership are known.

Discovery, byte acquisition, activation, precedence, dependency closure and
publication remain with their existing owners. This module remembers only the
result of validating an exact acquired pack against an exact captured builder.
Standalone validation and replaced validators always execute normally.
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path
import re
import sys
from types import MappingProxyType

from builder_inputs import BuilderInputs
import builder_inputs
import execution_contract
import model_contract
import model_prompt_input
import model_schema_numeric
import model_suitability
import owned_json
import package_identity
import pack_manager as packs
import prompt_weighting
import prompt_writing_guide
import protocol_contract
import render_contract_lib
import request_contract
import resource_policy
import search_prompt_vocabulary
import state_protocol
import structure_contract


# These are the implementation bindings used by acquired pack validation.
# A replacement can read arbitrary external state, so it has no captured-input
# dependency contract and must not inherit an earlier successful result.
_POLICY_MODULES = (
    packs, model_contract, model_prompt_input, model_schema_numeric,
    model_suitability, resource_policy, prompt_writing_guide,
    search_prompt_vocabulary, render_contract_lib, state_protocol,
    protocol_contract, owned_json, builder_inputs, package_identity,
    prompt_weighting, request_contract, structure_contract,
)
_FUNCTIONS = tuple(
    (module, name, value)
    for module in (*_POLICY_MODULES, execution_contract)
    for name, value in vars(module).items()
    if callable(value) and not isinstance(value, type)
)
_CLASSES = tuple(
    (module, name, value)
    for module in (*_POLICY_MODULES, execution_contract)
    for name, value in vars(module).items()
    if isinstance(value, type)
)
_METHODS = tuple(
    (owner, name, value)
    for owner in dict.fromkeys(value for _, _, value in _CLASSES)
    if owner.__module__ in {module.__name__ for module in _POLICY_MODULES}
    for name, value in vars(owner).items()
    if callable(value) or isinstance(value, (classmethod, staticmethod, property))
)
_CONSTANT_TYPES = (str, int, float, bool, bytes, tuple, list, dict, set, frozenset, Path, re.Pattern)
_CONSTANTS = tuple(
    (module, name, copy.deepcopy(value))
    for module in _POLICY_MODULES
    for name, value in vars(module).items()
    if name.lstrip('_').isupper() and isinstance(value, _CONSTANT_TYPES)
)
_VALIDATE = packs.validate_pack_input
_MAX_ENTRIES = 32
_MAX_BYTES = 32 * 1024 * 1024
# Conservatively charge each entry for a whole one-item dictionary and state
# tuple as well as its own value tuple and size counters. Shared objects are
# counted afresh across entries, so actual retained graphs can only be smaller.
_ENTRY_OVERHEAD = sys.getsizeof({None: None}) + sys.getsizeof((None, 0)) + 2 * sys.getsizeof(0)
# Published dictionaries are never mutated. Concurrent producers may discard a
# reuse opportunity; readers never observe a partial entry or shared work list.
_STATE = ({}, 0)


def _ordinary_policy(validator) -> bool:
    return (validator is _VALIDATE
        and all(getattr(module, name, None) is value for module, name, value in _FUNCTIONS)
        and all(getattr(module, name, None) is value for module, name, value in _CLASSES)
        and all(vars(owner).get(name) is value for owner, name, value in _METHODS)
        and all(getattr(module, name, None) == value for module, name, value in _CONSTANTS))


def _acquired(inputs: packs.PackInput) -> packs.PackInput:
    """Own caller mappings and MIME policy without trusting its mutable JSON memo."""
    files = dict(inputs.files)
    media_types = {relative: inputs.media_type(relative) for relative in files}
    return packs.PackInput(
        inputs.root, MappingProxyType(files), MappingProxyType(dict(inputs.nodes)),
        tuple(inputs.issues), inputs.exists, inputs.commons,
        _media_types=MappingProxyType(media_types))


def _key(inputs: packs.PackInput, builder: BuilderInputs, require_lock: bool, verify_lock: bool):
    # AcquiredFile is frozen and includes the exact retained text, size and
    # digest of its byte stream. The key never relies on filesystem metadata.
    return (inputs.root, inputs.exists, inputs.commons, tuple(inputs.files.items()),
        tuple(sorted(inputs.nodes.items())), inputs.issues, tuple(inputs._media_types.items()),
        builder.root, builder.fingerprint, require_lock, verify_lock)


def _view(result: packs.PackValidationResult) -> packs.PackValidation:
    """Give each caller its own mutable report containers and immutable values."""
    return packs.PackValidation(result.root, result.manifest, list(result.records),
        list(result.resource_files), dict(result.resource_bindings), list(result.issues),
        result.lock_present)


def _size(value, seen: set[int]) -> int:
    identity = id(value)
    if identity in seen:
        return 0
    seen.add(identity)
    size = sys.getsizeof(value)
    if isinstance(value, Mapping):
        if not isinstance(value, dict):
            size += sys.getsizeof(dict(value))
        return size + sum(_size(k, seen) + _size(v, seen) for k, v in value.items())
    if isinstance(value, (tuple, list, set, frozenset)):
        return size + sum(_size(item, seen) for item in value)
    if is_dataclass(value) and not isinstance(value, type):
        if hasattr(value, '__dict__'):
            return size + _size(vars(value), seen)
        return size + sum(_size(getattr(value, field.name), seen) for field in fields(value))
    if isinstance(value, Path):
        for owner in type(value).__mro__:
            for slot in getattr(owner, '__slots__', ()):
                if hasattr(value, slot):
                    size += _size(getattr(value, slot), seen)
    return size


def _remember(key, result: packs.PackValidationResult) -> None:
    global _STATE
    weight = _size((key, result), set()) + _ENTRY_OVERHEAD
    if weight > _MAX_BYTES or _MAX_ENTRIES < 1:
        return
    previous, size = _STATE
    current = dict(previous)
    old = current.pop(key, None)
    if old is not None:
        size -= old[1]
    while current and (len(current) >= _MAX_ENTRIES or size + weight > _MAX_BYTES):
        _, removed_weight = current.pop(next(iter(current)))
        size -= removed_weight
    current[key] = (result, weight)
    _STATE = current, size + weight


def validate_acquired_pack(
    inputs: packs.PackInput,
    builder: BuilderInputs | None,
    *,
    require_lock: bool = False,
    verify_lock: bool = True,
    force: bool = False,
    validator=None,
) -> packs.PackValidation:
    """Validate current acquired values, reusing only a complete pure result.

    An absent or custom schema source leaves ordinary validation unchanged.
    With a captured builder, every miss reads its schemas through that exact
    source. A forced call recomputes and replaces the entry. Invalid results are
    reusable under the same complete identity; exceptions are never retained.
    """
    validator = packs.validate_pack_input if validator is None else validator
    if (type(builder) is not BuilderInputs or type(inputs) is not packs.PackInput
            or any(type(value) is not packs.AcquiredFile for value in inputs.files.values())
            or not _ordinary_policy(validator)):
        if isinstance(builder, BuilderInputs):
            with state_protocol.schema_read_scope(source=builder):
                return validator(inputs, require_lock=require_lock, verify_lock=verify_lock)
        return validator(inputs, require_lock=require_lock, verify_lock=verify_lock)
    acquired = _acquired(inputs)
    key = _key(acquired, builder, require_lock, verify_lock)
    retained = None if force else _STATE[0].get(key)
    if retained is not None:
        return _view(retained[0])
    with state_protocol.schema_read_scope(source=builder):
        result = validator(acquired, require_lock=require_lock, verify_lock=verify_lock)
    snapshot = result.snapshot()
    if _ordinary_policy(validator):
        _remember(key, snapshot)
    return _view(snapshot)
