"""Camera shake files (``.shk``, group 38) as a shake view, and back.

A ``.shk`` file is a ``ShakeDefinition`` header and eight curves (paths) of key frames, whose node arrays follow
the record in path order, each at the next 8-byte boundary (4 on PS3); paths with equal node arrays of
the same node type share one. Effect groups, animations (at a key frame), actors, particle systems and
ropes start it through the shared 192-byte trigger event, attachment kind 11, by its SNO id.

File offsets (the definition starts at 0x10; the names are those of ``data/f55_layouts.tsv``):

====== ==== ================ =========================================================================
0x1C   u32  dwShakeFlags     bits 0 and 1 are used; their meaning is not known
0x20   i32  tSystemDuration  ticks (60 a second)
0x24   i32  tOutroDuration   ticks
0x28   f32  wdMinRange       world units
0x2C   f32  wdMaxRange       world units
0x30        paths            eight paths, 48 bytes each (Switch, Xbox 360) or 40 (PS3)
====== ==== ================ =========================================================================

A path: 0 node count, 4 loop start, 8 loop end (both 0..1 of the duration), 12 ``DistributionFunction``, 16
``ScalarFunction``, 20 and 24 the scalar at 0 and at 1, 28 padding; on Switch and Xbox 360 a zero pointer slot at
32 and the node array pair (offset from 0x10, size) at 40; on PS3 the pair at 32. The tables list the array at
path offset 32 also for Switch and Xbox 360: that is the pointer slot, and the pair is the 8 bytes after it.

Nodes keep their time last. Position amplitude and frequency are ``VectorNode`` (28 bytes: min xyz, max xyz,
time); the roll, pitch and yaw amplitudes are ``AngleNode`` (12 bytes: min, max in radians, time); their
frequencies are ``FloatNode`` (12 bytes: min, max, time). A node time is a fraction of ``tSystemDuration``.

``read_shake`` gives the document the export writes as ``data/shake/<handle>.json``, beside the unchanged generic
``data/shk/<handle>.json``: durations in ticks and seconds, node times as a fraction, in ticks and in seconds,
and angles in degrees as well as radians. ``write_shake`` builds the file from such a document, with the node arrays
after the record in path order, each at the next 8-byte (PS3: 4-byte) boundary, and an array equal to an earlier
one of the same node type stored once, as every shipped file has them. It reads only the stored values
(``duration.ticks``, ``loop.start``, a node's ``time``, ``min`` and ``max`` ...); the derived ones (seconds, ticks
of a node, degrees, names) are for reading and are not used.
"""

from __future__ import annotations

import math
import struct

from .binary import ByteView, FormatError, build_order
from .effects import enum_names
from .explosion import header_view, pack_f32, runtime_unknown, write_header
from .sno import parse_header, resolve_build

__all__ = ["read_shake", "write_shake", "FORMAT", "FORMAT_VERSION", "PATHS", "PATH_SIZES", "NODE_SIZES", "TICKS_PER_SECOND"]

FORMAT = "d3sno-shake"
FORMAT_VERSION = 1
TICKS_PER_SECOND = 60
FIRST_PATH = 0x30
PATH_SIZES = {"switch": 48, "x360": 48, "ps3": 40}
NODE_SIZES = {"vector": 28, "angle": 12, "float": 12}
# each node array starts at a file offset that is a multiple of this; zeros fill the gap
ARRAY_ALIGN = {"switch": 8, "x360": 8, "ps3": 4}
# view key, table name, node kind
PATHS = (
    ("position_amplitude", "pathCameraPositionAmplitude", "vector"),
    ("position_frequency", "pathCameraPositionFrequency", "vector"),
    ("roll_amplitude", "pathCameraRollAmplitude", "angle"),
    ("roll_frequency", "pathCameraRollFrequency", "float"),
    ("pitch_amplitude", "pathCameraPitchAmplitude", "angle"),
    ("pitch_frequency", "pathCameraPitchFrequency", "float"),
    ("yaw_amplitude", "pathCameraYawAmplitude", "angle"),
    ("yaw_frequency", "pathCameraYawFrequency", "float"),
)


def _named(enum: str, value: int) -> dict:
    return {"value": value, "name": enum_names(enum).get(value)}


def _seconds(ticks) -> float:
    from .export import plain

    return plain(ticks / TICKS_PER_SECOND)


def _node(view: ByteView, at: int, kind: str, duration: int) -> dict:
    from .export import plain

    if kind == "vector":
        values = view.unpack("7f", at, "VectorNode")
        low, high, time = list(values[0:3]), list(values[3:6]), values[6]
    else:
        low, high, time = view.unpack("3f", at, "AngleNode" if kind == "angle" else "FloatNode")
    node = {"time": plain(time), "tick": plain(time * duration), "seconds": _seconds(time * duration),
            "min": plain(low), "max": plain(high)}
    if kind == "angle":
        node["min_degrees"] = plain(math.degrees(low))
        node["max_degrees"] = plain(math.degrees(high))
    return node


def _path(view: ByteView, at: int, build: str, key: str, kind: str, duration: int, end: int) -> dict:
    from .export import plain

    count, loop_start, loop_end, distribution, function, at_zero, at_one, padding = view.unpack(
        "iffiiffI", at, key)
    if PATH_SIZES[build] == 48:
        slot = view.u64(at + 32, f"{key} pointer slot")
        if slot:
            raise FormatError(f"{key}: pointer slot is {slot:#x}, not 0", at + 32)
    pair_at = at + PATH_SIZES[build] - 8
    pair = view.pair(pair_at, f"{key} nodes")
    node_size = NODE_SIZES[kind]
    if count < 0 or pair.size != count * node_size:
        raise FormatError(f"{key}: array of {pair.size} bytes for {count} nodes of {node_size}", pair_at)
    first = pair.offset + 0x10
    if pair.size and (first < end or first + pair.size > len(view.data)):
        raise FormatError(f"{key}: node array at {first:#x} outside the file", pair_at)
    path = {
        "kind": kind,
        "loop": {"start": plain(loop_start), "end": plain(loop_end),
                 "start_seconds": _seconds(loop_start * duration), "end_seconds": _seconds(loop_end * duration)},
        "distribution": _named("DistributionFunction", distribution),
        "scalar": {"function": _named("ScalarFunction", function), "at_zero": plain(at_zero),
                   "at_one": plain(at_one)},
        "nodes": [_node(view, first + k * node_size, kind, duration) for k in range(count)],
    }
    if padding:
        path["unknown"] = {"0x001C": padding}
    return path


def read_shake(data: bytes, build: str | None = None) -> dict:
    """The shake view of one ``.shk`` file."""
    from .export import plain

    header = parse_header(data, build)
    resolved = resolve_build("shk", header, build)
    end = FIRST_PATH + len(PATHS) * PATH_SIZES[resolved]
    if len(data) < end:
        raise FormatError(f".shk of {len(data)} bytes, the record alone is {end}", 0)
    view = ByteView(data, build_order(resolved))
    flags = view.u32(0x1C, "dwShakeFlags")
    duration = view.i32(0x20, "tSystemDuration")
    outro = view.i32(0x24, "tOutroDuration")
    low, high = view.unpack("2f", 0x28, "range")
    paths = {}
    for k, (key, _name, kind) in enumerate(PATHS):
        paths[key] = _path(view, FIRST_PATH + k * PATH_SIZES[resolved], resolved, key, kind, duration, end)
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
        "header": header_view(header),
        "flags": {"value": flags, "bits": [b for b in range(32) if flags >> b & 1]},
        "duration": {"ticks": duration, "seconds": _seconds(duration)},
        "outro": {"ticks": outro, "seconds": _seconds(outro)},
        "range": {"min": plain(low), "max": plain(high)},
        "paths": paths,
    }
    unknown = runtime_unknown(header)
    if not _back_to_back(view, resolved, end):
        unknown["layout"] = "the node arrays are not laid out as write_shake lays them out: it moves them"
    if unknown:
        document["unknown"] = unknown
    return document


def _aligned(at: int, build: str) -> int:
    step = ARRAY_ALIGN[build]
    return (at + step - 1) // step * step


def _arrays(view: ByteView, build: str) -> list[bytes]:
    out = []
    for k in range(len(PATHS)):
        pair = view.pair(FIRST_PATH + k * PATH_SIZES[build] + PATH_SIZES[build] - 8)
        out.append(view.take(pair.offset + 0x10, pair.size, "nodes"))
    return out


def _layout(arrays: list[bytes], build: str, end: int) -> tuple[list[int], int]:
    """Where ``write_shake`` puts the node arrays: in path order, each at the next boundary, an array equal to an
    earlier one of the same node type sharing its place (an angle and a float array of equal bytes do not). The file offsets and the file size."""
    placed: dict[tuple[str, bytes], int] = {}
    offsets, at = [], end
    for (_key, _name, kind), raw in zip(PATHS, arrays):
        if (kind, raw) not in placed:
            placed[kind, raw] = _aligned(at, build)
            at = placed[kind, raw] + len(raw)
        offsets.append(placed[kind, raw])
    return offsets, at


def _back_to_back(view: ByteView, build: str, end: int) -> bool:
    """Whether the node arrays are laid out as ``write_shake`` lays them out (every shipped file is)."""
    offsets, size = _layout(_arrays(view, build), build, end)
    stored = [view.pair(FIRST_PATH + k * PATH_SIZES[build] + PATH_SIZES[build] - 8).offset + 0x10
              for k in range(len(PATHS))]
    return stored == offsets and size == len(view.data)


def _node_bytes(order: str, node: dict, kind: str) -> bytes:
    if kind == "vector":
        if len(node["min"]) != 3 or len(node["max"]) != 3:
            raise FormatError("a VectorNode needs 3 values for min and for max", 0)
        values = [*node["min"], *node["max"], node["time"]]
    else:
        values = [node["min"], node["max"], node["time"]]
    return b"".join(pack_f32(order, v) for v in values)


def write_shake(document: dict) -> bytes:
    """The ``.shk`` file of a shake view (``read_shake``'s document, edited or not)."""
    if document.get("format") != FORMAT:
        raise FormatError(f"not a shake view (format {document.get('format')!r})", 0)
    build = document["build"]
    if build not in PATH_SIZES:
        raise FormatError(f"unknown build {build!r}", 0)
    order, path_size = build_order(build), PATH_SIZES[build]
    end = FIRST_PATH + len(PATHS) * path_size
    out = write_header(order, document, end)
    try:
        struct.pack_into(order + "Iii", out, 0x1C, document["flags"]["value"], document["duration"]["ticks"],
                         document["outro"]["ticks"])
        out[0x28:0x30] = pack_f32(order, document["range"]["min"]) + pack_f32(order, document["range"]["max"])
        arrays = []
        for k, (key, _name, kind) in enumerate(PATHS):
            path = document["paths"][key]
            if path.get("kind", kind) != kind:
                raise FormatError(f"{key}: kind {path.get('kind')!r}, expected {kind!r}", 0)
            at = FIRST_PATH + k * path_size
            arrays.append(b"".join(_node_bytes(order, node, kind) for node in path["nodes"]))
            scalar = path["scalar"]
            struct.pack_into(order + "i", out, at, len(path["nodes"]))
            out[at + 4:at + 12] = pack_f32(order, path["loop"]["start"]) + pack_f32(order, path["loop"]["end"])
            struct.pack_into(order + "ii", out, at + 12, path["distribution"]["value"], scalar["function"]["value"])
            out[at + 20:at + 28] = pack_f32(order, scalar["at_zero"]) + pack_f32(order, scalar["at_one"])
            struct.pack_into(order + "I", out, at + 28, path.get("unknown", {}).get("0x001C", 0))
        offsets, size = _layout(arrays, build, end)
        out += bytes(size - end)
        for k, (raw, place) in enumerate(zip(arrays, offsets)):
            struct.pack_into(order + "II", out, FIRST_PATH + k * path_size + path_size - 8, place - 0x10, len(raw))
            out[place:place + len(raw)] = raw
    except (KeyError, TypeError, ValueError, struct.error) as exc:
        raise FormatError(f"shake view: {exc!r}", 0) from None
    return bytes(out)
