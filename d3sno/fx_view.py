"""Views over the named generic JSON (stage 39): the engine of the effect group, light, weather and rope views.

A view is read from the generic JSON of a file (``effects.decode``, stage 23) and written back through it
(``effects.create``, stage 25), so it inherits that JSON's exact round trip on every build. A view names each
field it knows (a ``Field``, a ``Curve`` or a list of ``Items``); what it does not name stays under ``"raw"``
with its generic leaf name, so nothing is lost. Unnamed words of 0 are left out of ``"raw"`` (a word a view does
not give is written as 0), and so is the count word of a list (the writer sets it from the list).

Units come from the layout table's type and unit of each leaf:

============ ================================================== =================================
table type   view form                                          written back from
============ ================================================== =================================
TIME         ``{"ticks": n, "s": n / 60}``                      ``ticks``
IMPULSE,     ``{"per_tick": v, "per_s": v * 60}``               ``per_tick``
VELOCITY,
"per tick"
ANGLE        ``{"rad": v, "deg": v * 180 / pi}``                ``rad``
(degrees)    ``{"deg": v, "rad": v * pi / 180}``                ``deg``
RGBACOLOR    ``{"rgba": [r, g, b, a] / 255, "bytes": [...]}``   ``bytes``
MASS         ``{"stored": v, "authored_weight": v * 32.2}``     ``stored``
SNO link     ``{"group", "handle", "path"}`` or null            ``group`` and ``handle``
BYTE array   hex text                                           the hex
enum         ``{"value", "name"}``                              ``value`` (else ``name``)
flag bits    ``{"value", "names"}``                             ``value`` (else ``names``)
============ ================================================== =================================

``"path"`` (``Group\\Name.ext``) is given when the reader has the game folder's names. A curve is
``{"axis", "unit", "loop": {"start", "end"}, "distribution", "scalar", "nodes": [{"t", "min", "max"}]}``; ``t`` is
0..1 along the axis (``life``: of the duration the view names; ``length``: along the ribbon or rope). Node
values take the form of the node type (colour, angle, per tick, vector or number). Node arrays stored once for
several curves are listed under ``layout.shared`` by view path; the writer keeps an entry only while both lists
are equal.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

from . import effects as E
from .binary import FormatError
from .sno import group_by_extension, group_by_id

__all__ = ["Field", "Curve", "Items", "Hook", "read_view", "write_view", "TICKS_PER_SECOND", "link_json",
           "MISSING"]

TICKS_PER_SECOND = 60
MASS_SCALE = 32.2
RAW = "raw"
MISSING = object()
_PER_TICK_TYPES = ("IMPULSE", "VELOCITY")
_NODE_KINDS = {"ColorNode": "colour", "AngleNode": "angle", "VelocityNode": "per_tick",
               "VelocityVectorNode": "per_tick"}
NODE_UNITS = {"colour": "rgba 0..1 (stored bytes beside)", "angle": "radians (degrees beside)",
              "per_tick": "per tick (per second beside)"}


# --- the table ----------------------------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _rows(build: str, ext: str) -> dict:
    out: dict[tuple, E.Leaf] = {}
    for leaf in E.leaf_table(build, ext):
        out.setdefault((leaf.record, leaf.name), leaf)
    return out


def _row(ctx, table: str | None, leaf: str):
    return _rows(ctx.build, ctx.ext).get((table, leaf))


def _kind(row) -> str:
    if row is None:
        return "plain"
    unit = (row.unit or "").lower()
    if row.is_array:
        if row.element == "BYTE":
            return "bytes"
        return "links" if row.element == "SNO" and row.group is not None else "plain"
    if row.enum:
        return "enum"
    if row.flags:
        return "flags"
    if row.type == "TIME":
        return "ticks"
    if row.type in _PER_TICK_TYPES or unit.startswith("per tick"):
        return "per_tick"
    if row.type == "ANGLE":
        return "angle"
    if row.type == "RGBACOLOR":
        return "colour"
    if row.type == "MASS":
        return "mass"
    if row.group is not None and row.type == "SNO":
        return "link"
    return "plain"


# --- values -------------------------------------------------------------------------------------------------

def _scaled(value, factor):
    from .export import plain

    if isinstance(value, str):  # a non-finite float as the export writes it
        return value
    if isinstance(value, list):
        return [_scaled(v, factor) for v in value]
    return plain(value * factor)


def link_json(group_id: int, handle, names=None) -> dict | None:
    """``{"group", "handle"}`` (with ``"path"`` when ``names`` has the file); null for -1."""
    if handle is None or handle == -1:
        return None
    group = group_by_id(group_id)
    out = {"group": group.extension if group else str(group_id), "handle": handle}
    if names and group is not None:
        name = names.get((group.id, handle & 0xFFFFFFFF))
        if name is not None:
            out["path"] = f"{group.name}\\{name}.{group.extension}"
    return out


def _link_of(ctx, value):
    """A generic link (``{"group", "handle"}`` or null) as the view gives it."""
    if not isinstance(value, dict):
        return value
    group = group_by_extension(value.get("group", ""))
    if group is None:
        return dict(value)
    return link_json(group.id, value["handle"], ctx.names)


def to_view(ctx, kind: str, value, group: int | None = None):
    if kind == "ticks" and isinstance(value, int):
        return {"ticks": value, "s": _scaled(value, 1 / TICKS_PER_SECOND)}
    if kind == "per_tick":
        return {"per_tick": value, "per_s": _scaled(value, TICKS_PER_SECOND)}
    if kind == "angle":
        return {"rad": value, "deg": _scaled(value, 180 / math.pi)}
    if kind == "degrees":
        return {"deg": value, "rad": _scaled(value, math.pi / 180)}
    if kind == "colour" and isinstance(value, list):
        return {"rgba": [round(b / 255, 6) for b in value], "bytes": value}
    if kind == "mass":
        return {"stored": value, "authored_weight": _scaled(value, MASS_SCALE)}
    if kind == "link":
        return _link_of(ctx, value)
    if kind == "bytes" and isinstance(value, list):
        return bytes(value).hex().upper()
    if kind == "shader_tex" and isinstance(value, dict):
        from .trail import shader_tex_name

        return {"value": value["value"], "name": shader_tex_name(value["value"])}
    if kind == "hardpoint" and isinstance(value, int):
        from .hardpoints import hardpoint_name

        return {"hash": value, "name": hardpoint_name(value) if value else None}
    if kind == "links" and isinstance(value, list):
        return [None if v == -1 else link_json(group, v, ctx.names) for v in value]
    return value


def _pick(value, key, kind):
    if isinstance(value, dict):
        if key not in value:
            raise FormatError(f"a {kind} value needs {key!r}", 0)
        return value[key]
    return value


def from_view(kind: str, value):
    if kind == "ticks":
        return _pick(value, "ticks", kind)
    if kind == "per_tick":
        return _pick(value, "per_tick", kind)
    if kind == "angle":
        return _pick(value, "rad", kind)
    if kind == "degrees":
        return _pick(value, "deg", kind)
    if kind == "colour":
        return _pick(value, "bytes", kind)
    if kind == "mass":
        return _pick(value, "stored", kind)
    if kind == "hardpoint":
        return _pick(value, "hash", kind)
    if kind == "bytes" and isinstance(value, str):
        return list(bytes.fromhex(value))
    if kind == "shader_tex":
        return from_view("enum", value)
    if kind == "link":
        return None if value is None else {"group": value["group"], "handle": value["handle"]}
    if kind == "links":
        return [-1 if v is None else v["handle"] for v in value]
    if kind == "enum" and isinstance(value, dict):
        return {"value": value["value"]} if "value" in value else {"name": value.get("name")}
    if kind == "flags" and isinstance(value, dict):
        return {"value": value["value"]} if "value" in value else {"names": value.get("names", [])}
    return value


# --- paths in a view ------------------------------------------------------------------------------------------

def _get(doc, path: tuple, default=MISSING):
    value = doc
    for part in path:
        if isinstance(part, int):
            if not isinstance(value, list) or part >= len(value) or value[part] is None:
                return default
            value = value[part]
        else:
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
    return value


def _set(doc, path: tuple, value) -> None:
    at = doc
    for k, part in enumerate(path[:-1]):
        nxt = path[k + 1]
        empty = [] if isinstance(nxt, int) else {}
        if isinstance(part, int):
            while len(at) <= part:
                at.append(None)
            if at[part] is None:
                at[part] = empty
            at = at[part]
        else:
            at = at.setdefault(part, empty)
    last = path[-1]
    if isinstance(last, int):
        while len(at) <= last:
            at.append(None)
    at[last] = value


def _text(path: tuple) -> str:
    from .json_import import path_text

    return path_text(path)


# --- the spec -----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """A leaf of the generic record at ``path`` of the view; ``kind`` None takes it from the table."""

    path: tuple
    leaf: str
    kind: str | None = None


@dataclass(frozen=True)
class Curve:
    """A curve (``<prefix>`` with its nodes) at ``path``; ``axis`` life or length; ``unit`` of a number node."""

    path: tuple
    prefix: str
    axis: str
    unit: str = "number"
    of: str | None = None  # the view key of the duration a life axis is a fraction of


@dataclass(frozen=True)
class Items:
    """A list of records (pair ``leaf``) at ``path``, each read by ``spec``."""

    path: tuple
    leaf: str
    spec: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class Hook:
    """Custom: ``read(ctx, rest, table) -> value or MISSING`` (taking what it uses from ``rest``) and
    ``write(ctx, value, record, table)``."""

    path: tuple
    read: object
    write: object


class _Ctx:
    def __init__(self, build: str, ext: str, names=None) -> None:
        self.build, self.ext, self.names = build, ext, names
        self.paths: dict[str, str] = {}  # generic path text <-> view path text (shared blocks)
        self.values: dict[str, object] = {}  # generic path text -> the generic list written there


# --- reading ------------------------------------------------------------------------------------------------

def _node_kind(ctx, table, prefix: str) -> str:
    row = _row(ctx, table, f"{prefix}.{E.NODES}")
    return _NODE_KINDS.get(row.element if row is not None else "", "plain")


def _curve_view(ctx, table, item: Curve, curve: dict, gpath: tuple, vpath: tuple) -> dict:
    kind = _node_kind(ctx, table, item.prefix)
    nodes = []
    for node in curve.get("nodes", []):
        rest = dict(node)
        out = {"t": rest.pop("time", None), "min": to_view(ctx, kind, rest.pop("min", None)),
               "max": to_view(ctx, kind, rest.pop("max", None))}
        if rest:
            out[RAW] = rest
        nodes.append(out)
    loop = curve.get("loop") or [None, None]
    view = {"axis": item.axis, "unit": NODE_UNITS.get(kind, item.unit),
            "loop": {"start": loop[0], "end": loop[1]}, "distribution": curve.get("distribution"),
            "scalar": curve.get("scalar"), "nodes": nodes}
    if item.axis == "life" and item.of:
        view["of"] = item.of
    if "stored_count" in curve:
        view["stored_count"] = curve["stored_count"]
    ctx.paths[_text(gpath + (item.prefix, "nodes"))] = _text(vpath + item.path + ("nodes",))
    return view


def _read_record(ctx, generic: dict, spec, table, gpath: tuple, vpath: tuple) -> dict:
    rest = dict(generic)
    out: dict = {}
    for item in spec:
        if isinstance(item, Field):
            if item.leaf not in rest:
                continue
            row = _row(ctx, table, item.leaf)
            kind = item.kind or _kind(row)
            if row is not None and row.is_array:
                ctx.paths[_text(gpath + (item.leaf,))] = _text(vpath + item.path)
            _set(out, item.path, to_view(ctx, kind, rest.pop(item.leaf), row.group if row is not None else None))
        elif isinstance(item, Curve):
            if item.prefix in rest:
                _set(out, item.path, _curve_view(ctx, table, item, rest.pop(item.prefix), gpath, vpath))
        elif isinstance(item, Items):
            if item.leaf not in rest:
                continue
            row = _row(ctx, table, item.leaf)
            element = row.element if row is not None else None
            ctx.paths[_text(gpath + (item.leaf,))] = _text(vpath + item.path)
            values = rest.pop(item.leaf)
            _set(out, item.path, [_read_record(ctx, v, item.spec, element, gpath + (item.leaf, i), vpath + item.path + (i,))
                                  for i, v in enumerate(values)])
        elif isinstance(item, Hook):
            value = item.read(ctx, rest, table)
            if value is not MISSING:
                _set(out, item.path, value)
    unnamed = rest.pop(E.UNNAMED, None)
    if unnamed:
        kept = {k: v for k, v in unnamed.items() if v}
        if kept:
            rest[E.UNNAMED] = kept
    if rest:
        out[RAW] = rest
    return out


def read_view(data: bytes, ext: str, build: str | None, spec, fmt: str, version: int, names=None) -> dict:
    """The view of one file of ``ext`` by ``spec`` (the top record's)."""
    generic = E.decode(data, ext, build)
    head = generic["header"]
    ctx = _Ctx(generic["build"], ext, names)
    table = E._top_table_record(ctx.build, ext)
    record = dict(generic["record"])
    if record.get(E.OWN_HANDLE) == head["handle"]:
        del record[E.OWN_HANDLE]
    unnamed = record.get(E.UNNAMED)
    if unnamed:  # a list's count word: the writer derives it from the list (``sno_layout.count_links``)
        from . import sno_layout as L

        counts = {f"0x{link.count_offset:04X}" for link in L.count_links(ctx.build, ext, L.top_record(ctx.build, ext))}
        record[E.UNNAMED] = {k: v for k, v in unnamed.items() if k not in counts}
    body = _read_record(ctx, record, spec, table, ("record",), ())
    view = {"format": fmt, "version": version, "build": ctx.build, "handle": head["handle"],
            "header": {"version": head["version"], "revision": head["revision"], "source_hash": head["source_hash"]}}
    view.update(body)
    shared = [[ctx.paths.get(a, a), ctx.paths.get(b, b)] for a, b in generic.get(E.SHARED) or []]
    if shared:
        view["layout"] = {"shared": shared}
    return view


# --- writing ------------------------------------------------------------------------------------------------

def _curve_generic(ctx, table, item: Curve, view: dict, gpath: tuple, vpath: tuple) -> dict:
    kind = _node_kind(ctx, table, item.prefix)
    nodes = []
    for node in view.get("nodes", []):
        out = dict(node.get(RAW) or {})
        out["min"] = from_view(kind, node["min"])
        out["max"] = from_view(kind, node["max"])
        out["time"] = node["t"]
        nodes.append(out)
    loop = view.get("loop") or {}
    scalar = dict(view.get("scalar") or {})
    if isinstance(scalar.get("function"), dict):
        scalar["function"] = from_view("enum", scalar["function"])
    curve = {"loop": [loop.get("start"), loop.get("end")], "distribution": from_view("enum", view.get("distribution")),
             "scalar": scalar, "nodes": nodes}
    if "stored_count" in view:
        curve["stored_count"] = view["stored_count"]
    where = _text(gpath + (item.prefix, "nodes"))
    ctx.paths[_text(vpath + item.path + ("nodes",))] = where
    ctx.values[where] = nodes
    return curve


def _write_record(ctx, view: dict, spec, table, gpath: tuple, vpath: tuple) -> dict:
    out = dict(view.get(RAW) or {})
    for item in spec:
        if isinstance(item, Field):
            value = _get(view, item.path)
            if value is MISSING:
                continue
            row = _row(ctx, table, item.leaf)
            if row is None or row.offset is None:
                continue  # no row, or a PS3 row with no place, on this build: not written (a hook may give its words)
            out[item.leaf] = from_view(item.kind or _kind(row), value)
            if row is not None and row.is_array:
                ctx.paths[_text(vpath + item.path)] = _text(gpath + (item.leaf,))
                ctx.values[_text(gpath + (item.leaf,))] = out[item.leaf]
        elif isinstance(item, Curve):
            value = _get(view, item.path)
            if value is not MISSING:
                out[item.prefix] = _curve_generic(ctx, table, item, value, gpath, vpath)
        elif isinstance(item, Items):
            values = _get(view, item.path)
            if values is MISSING:
                continue
            row = _row(ctx, table, item.leaf)
            element = row.element if row is not None else None
            ctx.paths[_text(vpath + item.path)] = _text(gpath + (item.leaf,))
            out[item.leaf] = [_write_record(ctx, v, item.spec, element, gpath + (item.leaf, i), vpath + item.path + (i,))
                              for i, v in enumerate(values)]
            ctx.values[_text(gpath + (item.leaf,))] = out[item.leaf]
        elif isinstance(item, Hook):
            value = _get(view, item.path)
            if value is not MISSING:
                item.write(ctx, value, out, table)
    return out


def generic_of(view: dict, ext: str, spec, fmt: str) -> dict:
    """The generic JSON (``effects.decode``'s form) of a view."""
    if view.get("format") != fmt:
        raise FormatError(f"not a {fmt} view (format {view.get('format')!r})", 0)
    build = view["build"]
    ctx = _Ctx(build, ext)
    table = E._top_table_record(build, ext)
    try:
        record = _write_record(ctx, view, spec, table, ("record",), ())
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise FormatError(f"{fmt} view: {exc!r}", 0) from None
    head = view.get("header") or {}
    generic = {"header": {"handle": view["handle"], "version": head.get("version"), "revision": head.get("revision", 1),
                          "source_hash": head.get("source_hash", 0)},
               "build": build, "group": ext, "record": record}
    shared = []
    for pair in (view.get("layout") or {}).get("shared", []):
        a, b = (ctx.paths.get(p, p) for p in pair)
        # an entry stays only while both lists are equal (a list the view does not give: the generic writer checks)
        if a not in ctx.values or b not in ctx.values or ctx.values[a] == ctx.values[b]:
            shared.append([a, b])
    generic[E.SHARED] = shared
    return generic


def write_view(view: dict, ext: str, spec, fmt: str) -> bytes:
    """The file of a view, built from the view alone through ``effects.create``."""
    from .json_import import Refused

    generic = generic_of(view, ext, spec, fmt)
    try:
        return E.create(generic, ext, view["build"])
    except Refused as exc:
        raise FormatError(f"{fmt} view: {exc}", 0) from None
