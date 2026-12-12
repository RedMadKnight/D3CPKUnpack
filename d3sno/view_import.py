"""Importing an edited view (stage 37): the lore, tutorial and camera views written back onto their file.

A view importer starts from the stored file (the template) and writes only the fields whose value in the edited
view differs from the view of the template, so an unedited view gives the template's bytes back (NaN bits and
all). Values a view derives (degrees beside radians, seconds beside ticks, flag names beside the flag value) are
used when only they were changed; a field changed in both forms takes the stored form (radians, ticks, value).
"""

from __future__ import annotations

import json
import math
import struct

from .binary import FormatError

__all__ = ["ViewRefused", "normal", "check_view", "Writer"]


class ViewRefused(ValueError):
    """An edited view that cannot be written back (wrong format, build or handle, or a bad value)."""


def normal(view: dict) -> dict:
    """A view as the export writes it (float32 text, non-finite floats as strings), read back."""
    from .export import dumps

    return json.loads(dumps(view))


def check_view(edited, old: dict) -> None:
    if not isinstance(edited, dict):
        raise ViewRefused("the view is not a JSON object")
    for key in ("format", "build", "handle"):
        if edited.get(key) != old[key]:
            raise ViewRefused(f"{key} {edited.get(key)!r} differs from the file's {old[key]!r}")


def number(value, what: str, integer: bool = False):
    if isinstance(value, bool) or value is None:
        raise ViewRefused(f"{what}: {value!r} is not a number")
    if isinstance(value, str):
        try:
            value = float(value.split(":")[0])
        except ValueError:
            raise ViewRefused(f"{what}: {value!r} is not a number") from None
    if not isinstance(value, (int, float)):
        raise ViewRefused(f"{what}: {value!r} is not a number")
    if integer:
        if isinstance(value, float) and (not math.isfinite(value) or value != int(value)):
            raise ViewRefused(f"{what}: {value!r} is not a whole number")
        return int(value)
    return float(value)


class Writer:
    """The template's bytes, changed field by field; ``changes`` lists each changed view key."""

    def __init__(self, template: bytes, order: str):
        self.data = bytearray(template)
        self.order = order
        self.changes: list[dict] = []

    def put(self, path: str, offset: int, code: str, values, old=None, new=None) -> None:
        values = values if isinstance(values, (list, tuple)) else [values]
        if code in "iI":
            limit = (-(1 << 31), (1 << 31) - 1) if code == "i" else (0, (1 << 32) - 1)
            for v in values:
                if not limit[0] <= v <= limit[1]:
                    raise ViewRefused(f"{path}: {v} is out of range")
        try:
            struct.pack_into(self.order + code * len(values), self.data, offset, *values)
        except (struct.error, OverflowError) as exc:
            raise ViewRefused(f"{path}: {exc}") from None
        self.changes.append({"path": path, "old": old, "new": new})

    def result(self) -> tuple[bytes, list[dict]]:
        return bytes(self.data), self.changes


def changed(edited: dict, old: dict, key: str) -> bool:
    return key in edited and edited[key] != old.get(key)


def pick(edited: dict, old: dict, key: str, stored: str, derived: str, to_stored):
    """The stored form of a field given as ``{stored: ..., derived: ...}``: the stored value when it changed,
    else the derived one converted, else None (unchanged)."""
    new, was = edited.get(key), old.get(key)
    if new is None or new == was:
        return None
    if not isinstance(new, dict):
        raise ViewRefused(f"{key}: expected an object with {stored!r}")
    if new.get(stored) != was.get(stored):
        return number(new.get(stored), f"{key}.{stored}")
    if new.get(derived) != was.get(derived):
        return to_stored(number(new.get(derived), f"{key}.{derived}"))
    return None


def wrap_format_error(call):
    try:
        return call()
    except FormatError as exc:
        raise ViewRefused(str(exc)) from None
