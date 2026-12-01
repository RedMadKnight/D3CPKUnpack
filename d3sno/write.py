"""Writers and edit helpers for ``.stl``, ``.pow``, ``.scr``, ``.tex``, ``.gam`` and ``.app``;
every other SNO type of ``s11_layouts.tsv`` through ``sno_layout`` (W11).

``write(parsed)`` lays a parsed file out again, so parse then write gives the same bytes. The
fixed part is kept as it was, with its revision and source hash, and only pairs change.
"""

from __future__ import annotations

import struct
from .binary import fstruct  # ``65`` AM1, AM2: float32 NaNs by their stored bits
from dataclasses import dataclass, replace
from typing import Mapping

from . import appearance, archive, balance, material, power, scripts, sno_layout, text, texture
from .transform import Transform
from .binary import ByBuild, FormatError, build_order
from .luachunk import LUA_SIGNATURE
from .sno import hash33

_SCRIPT_CHUNK_PAIR = 0x20
_SCRIPT_MAP_PAIR = 0x30
_SCRIPT_COUNT = 0x40
_STL_ENTRIES_PAIR = 0x28


def _align(out: bytearray, alignment: int) -> None:
    out += bytes(-len(out) % alignment)


def _put_pair(out: bytearray, order: str, at: int, position: int, size: int) -> None:
    fstruct.pack_into(order + "II", out, at, position - 0x10, size)


def _clear_stale_pair(out: bytearray, order: str, at: int) -> None:
    """An emptied block leaves no size behind. An offset with size 0 is left as it was."""
    if fstruct.unpack_from(order + "I", out, at + 4)[0]:
        fstruct.pack_into(order + "II", out, at, 0, 0)


def _place_shared(out: bytearray, seen: dict[bytes, int], raw: bytes) -> int:
    """Add ``raw`` 8-aligned, or give the position of its first copy."""
    position = seen.get(raw)
    if position is None:
        _align(out, 8)
        position = len(out)
        out += raw
        seen[raw] = position
    return position


# --- .stl ---------------------------------------------------------------------------------

def write_stl(strings: text.StringList) -> bytes:
    order = strings.header.order
    out = bytearray(strings.fixed)
    table = len(out)
    out += bytes(text.ENTRY_SIZE * len(strings.entries))
    seen: dict[bytes, int] = {}
    for i, entry in enumerate(strings.entries):
        raw = entry.text.encode("utf-8") + b"\0"
        position = _place_shared(out, seen, raw)
        at = table + i * text.ENTRY_SIZE
        out[at:at + 8] = entry.slot_raw
        _put_pair(out, order, at + 8, position, len(raw))
        fstruct.pack_into(order + "II", out, at + 16, entry.label_hash, entry.zero)
    if strings.entries:
        _put_pair(out, order, _STL_ENTRIES_PAIR, table, text.ENTRY_SIZE * len(strings.entries))
    else:
        _clear_stale_pair(out, order, _STL_ENTRIES_PAIR)
    return bytes(out)


def _label_hash(label: str | int) -> int:
    return label if isinstance(label, int) else hash33(label)


def set_text(strings: text.StringList, label: str | int, value: str) -> None:
    target = _label_hash(label)
    for i, entry in enumerate(strings.entries):
        if entry.label_hash == target:
            strings.entries[i] = replace(entry, text=value)
            strings.by_hash[target] = value
            return
    raise FormatError(f"no label 0x{target:08X} in the list")


def add_entry(strings: text.StringList, label: str | int, value: str) -> None:
    """Add a label. New entries go last."""
    target = _label_hash(label)
    if target in strings.by_hash:
        raise FormatError(f"label 0x{target:08X} is already in the list")
    strings.entries.append(text.StringEntry(target, value))
    strings.by_hash[target] = value


def remove_entry(strings: text.StringList, label: str | int) -> None:
    target = _label_hash(label)
    if target not in strings.by_hash:
        raise FormatError(f"no label 0x{target:08X} in the list")
    strings.entries = [e for e in strings.entries if e.label_hash != target]
    del strings.by_hash[target]


# --- .pow ---------------------------------------------------------------------------------

def write_pow(file: power.PowerFile) -> bytes:
    order = build_order(file.build)
    out = bytearray(file.fixed)
    placed: dict[str, int] = {}
    for name, at in power.MAP_POSITIONS:
        tag_map = file.maps[name]
        if not tag_map.raw:
            continue
        root = tag_map.shares_with or name
        if root not in placed:
            _align(out, 4)
            placed[root] = len(out)
            out += tag_map.raw
        _put_pair(out, order, at, placed[root], len(tag_map.raw))
    for i, buff in enumerate(file.buff_filters):
        if buff.raw:
            _align(out, 8)
            _put_pair(out, order, power.BUFF_FILTERS_AT + i * 16, len(out), len(buff.raw))
            out += buff.raw
    script_at = power.TRAILER_AT[file.build] + 0x18
    if file.script:
        _align(out, 8)
        _put_pair(out, order, script_at, len(out), len(file.script))
        out += file.script
    else:
        _clear_stale_pair(out, order, script_at)
    return bytes(out)


def _formula_bytes(formula: power.Formula, order: str) -> bytes:
    raw = formula.text.encode("latin-1") + b"\0"
    head = fstruct.pack(order + "8I", 0, 0, 0, 0, 0, len(raw), 0, len(formula.code))
    return head + raw + bytes(-len(raw) % 4) + formula.code


def _record_bytes(record: power.TagRecord, order: str) -> bytes:
    head = fstruct.pack(order + "II", record.type, record.tag)
    if record.type == power.TAG_FORMULA:
        return head + _formula_bytes(record.value, order)
    code = "f" if record.type == power.TAG_FLOAT else "i"
    try:
        return head + fstruct.pack(order + code, record.value)
    except (struct.error, TypeError):
        raise FormatError(f"tag 0x{record.tag:X}: bad value {record.value!r}") from None


def _store_map(file: power.PowerFile, tag_map: power.TagMap) -> None:
    """Serialise an edited map into every map that shares its block."""
    order = build_order(file.build)
    raw = fstruct.pack(order + "I", len(tag_map.records))
    raw += b"".join(_record_bytes(record, order) for record in tag_map.records)
    root = tag_map.shares_with or tag_map.name
    for other in file.maps.values():
        if other.name == root or other.shares_with == root:
            other.records = list(tag_map.records)
            other.raw = raw


def _find_tag(file: power.PowerFile, map_name: str, tag: int) -> tuple[power.TagMap, int]:
    tag_map = file.maps.get(map_name)
    if tag_map is None:
        raise FormatError(f"no tag map {map_name!r}")
    for index, record in enumerate(tag_map.records):
        if record.tag == tag:
            return tag_map, index
    raise FormatError(f"no tag 0x{tag:X} in map {map_name}")


def set_tag(file: power.PowerFile, map_name: str, tag: int, value) -> None:
    """Set a tag of a non-formula type. A shared block changes for all its maps."""
    tag_map, index = _find_tag(file, map_name, tag)
    record = tag_map.records[index]
    if record.type == power.TAG_FORMULA:
        raise FormatError(f"tag 0x{tag:X} is a formula: use set_formula")
    tag_map.records[index] = replace(record, value=value)
    _store_map(file, tag_map)


def set_formula(file: power.PowerFile, map_name: str, tag: int, formula_text: str, code: bytes) -> None:
    """Replace a formula. The game runs the code, so text and code go together."""
    tag_map, index = _find_tag(file, map_name, tag)
    record = tag_map.records[index]
    if record.type != power.TAG_FORMULA:
        raise FormatError(f"tag 0x{tag:X} is not a formula")
    if len(code) % 4:
        raise FormatError(f"code length {len(code)} is not a multiple of 4")
    tag_map.records[index] = replace(record, value=power.Formula(formula_text, bytes(code)))
    _store_map(file, tag_map)


def _check_chunk(chunk: bytes, build: str | None = None) -> None:
    if chunk and not chunk.startswith(LUA_SIGNATURE):
        raise FormatError("not a Lua chunk")
    if chunk and build is not None:
        from .luachunk import parse_chunk

        parsed = parse_chunk(bytes(chunk), build)  # W15-A8: the build's header, whole chunk
        if parsed.trailing_bytes:
            raise FormatError(f"{parsed.trailing_bytes} bytes follow the chunk's main function")


# W15-A10: script pair positions in the top record (file position - 0x10) of .con and .cnv.
_TREE_SCRIPT_TYPES = ("con", "cnv")


def _tree_script_slot(tree: sno_layout.SnoTree) -> int:
    from .luachunk import SCRIPT_PAIRS

    if tree.ext not in _TREE_SCRIPT_TYPES:
        raise FormatError(f".{tree.ext} holds no script chunk")
    offset = SCRIPT_PAIRS[tree.ext][0 if tree.build == "ps3" else 1] - 0x10
    if not any(s.offset == offset for s in sno_layout.pair_slots(tree.build, tree.ext, tree.top.name)):
        raise FormatError(f"{tree.build} .{tree.ext}: no pair at +0x{offset:X} in the layout")
    return offset


def tree_script(tree: sno_layout.SnoTree) -> bytes:
    """The script chunk of a ``.con`` or ``.cnv`` tree (empty bytes for none)."""
    value = tree.top.pairs.get(_tree_script_slot(tree))
    return b"" if value is None or value.block is None else bytes(value.block.data or b"")


def replace_script(file, chunk, check_handlers: bool = False) -> None:
    """W15-A10: replace the script chunk of a ``.pow`` (``PowerFile``), ``.scr`` (``ScriptFile``),
    ``.con`` or ``.cnv`` (``sno_layout.SnoTree``); then lay it out with the type's writer
    (``write_pow``, ``write_scr``, ``sno_layout.write_tree``, or ``write``). Empty bytes remove
    the chunk (pair {0, 0}).

    ``chunk`` is chunk bytes, or a ``LuaChunk`` / ``LuaFunction`` tree, which is serialised
    with the file's build (W15-A8). Chunk bytes must carry the file's build header and nothing
    after the main function. With ``check_handlers`` a ``.scr`` whose message handler names are
    not all global functions of the chunk is refused (``scripts.handler_problems``)."""
    from .luachunk import LuaChunk, LuaFunction

    build = getattr(file, "build", None)
    if isinstance(chunk, (LuaChunk, LuaFunction)):
        from .lua_write import dump_chunk

        if build is None:
            raise FormatError("the file has no build to serialise the chunk with")
        chunk = dump_chunk(chunk, build)
    chunk = bytes(chunk)
    _check_chunk(chunk, build)
    if isinstance(file, power.PowerFile):
        file.script = chunk
    elif isinstance(file, scripts.ScriptFile):
        if check_handlers:
            problems = scripts.handler_problems(file, chunk)
            if problems:
                raise FormatError(problems[0])
        file.chunk = chunk
    elif isinstance(file, sno_layout.SnoTree):
        offset = _tree_script_slot(file)
        file.top.pairs[offset] = sno_layout.PairValue(sno_layout.Block(chunk) if chunk else None)
    else:
        raise FormatError(f"no script chunk in a {type(file).__name__}")


# --- .scr ---------------------------------------------------------------------------------

def write_scr(file: scripts.ScriptFile) -> bytes:
    order = build_order(file.build)
    out = bytearray(file.fixed)
    if file.chunk:
        _align(out, 8)
        _put_pair(out, order, _SCRIPT_CHUNK_PAIR, len(out), len(file.chunk))
        out += file.chunk
    else:
        _clear_stale_pair(out, order, _SCRIPT_CHUNK_PAIR)
    if not file.messages:
        return bytes(out)
    _align(out, 8)
    table = len(out)
    size = len(file.messages[0].raw)
    _put_pair(out, order, _SCRIPT_MAP_PAIR, table, size * len(file.messages))
    fstruct.pack_into(order + "i", out, _SCRIPT_COUNT, len(file.messages))
    out += b"".join(message.raw for message in file.messages)
    seen: dict[bytes, int] = {}
    for i, message in enumerate(file.messages):
        for slot, raw in enumerate(message.strings):
            if raw is not None:
                at = table + i * size + scripts.string_pair_at(file.build, slot)
                _put_pair(out, order, at, _place_shared(out, seen, raw), len(raw))
    return bytes(out)


def set_handler(file: scripts.ScriptFile, index: int, name: str) -> None:
    """Change the handler of one message map entry."""
    if not 0 <= index < len(file.messages):
        raise FormatError(f"no message map entry {index}")
    message = file.messages[index]
    message.handler = name
    message.strings[scripts.FILTER_COUNT] = name.encode("latin-1") + b"\0"


# --- .tex ---------------------------------------------------------------------------------

def write_tex(tex: texture.TextureFile) -> bytes:
    order = build_order(tex.build)
    out = bytearray(tex.fixed)
    aligned = tex.build != "ps3"  # Switch and x360 (X5)
    for raw, at in (
        (tex.image_ids_raw, texture.image_id_pair_at(tex.build)),
        (tex.frames_raw, texture.FRAME_PAIR_AT),
    ):
        if aligned:
            _align(out, 8)  # also for an empty block
        if raw:
            _put_pair(out, order, at, len(out), len(raw))
            out += raw
    if tex.payload:
        _put_pair(out, order, texture.PAYLOAD_AT, len(out), len(tex.payload))
        out += tex.payload
    return bytes(out)


def replace_pixels(
    tex: texture.TextureFile, elements: bytes, level: int = 0, face: int = 0, z: int = 0,
) -> None:
    """Replace a surface at the same format and size.

    ``elements`` holds stored elements in row order: DXT blocks as given, or texels in the
    file's own channel order. On switch they go through the block-linear addressing.
    """
    offsets = texture.element_offsets(tex, level, face, z)
    bpp = texture.FORMATS[tex.format][1]
    if len(elements) != len(offsets) * bpp:
        raise FormatError(f"{len(elements)} bytes for {len(offsets)} elements of {bpp}")
    payload = bytearray(tex.payload)
    for i, at in enumerate(offsets):
        payload[at:at + bpp] = elements[i * bpp:(i + 1) * bpp]
    tex.payload = bytes(payload)
    if tex.nv is not None:
        start = tex.nv.image_offset
        tex.nv.image = tex.payload[start:start + len(tex.nv.image)]


# --- .gam ---------------------------------------------------------------------------------
# Layout procedure D6: fixed part, row table at the next multiple of 8, then the blocks of each
# row in row order and, within a row, in increasing pair offset. A block that shares its source
# position with one placed before points at that copy.

_NAME_ALIGN = ByBuild({"switch": 8, "ps3": 4})
_CODE_ALIGN = 4
_ARRAY_ALIGN = 8


class _GamLayout:
    def __init__(self, file: balance.BalanceFile) -> None:
        self.file = file
        self.order = file.header.order
        self.out = bytearray(file.source[:balance.FIXED_END[file.build]])
        self.placed: dict[int, int] = {}

    def place(self, at: int, block: balance.GamBlock | None, alignment: int) -> int | None:
        """Write the pair at ``at``. Returns where a new copy went, None when reused or empty."""
        out = self.out
        if block is None or not block.data:
            _align(out, _CODE_ALIGN)
            _put_pair(out, self.order, at, len(out), 0)
            return None
        if block.source is not None and block.source in self.placed:
            _put_pair(out, self.order, at, self.placed[block.source], len(block.data))
            return None
        _align(out, alignment)
        position = len(out)
        if block.source is not None:
            self.placed[block.source] = position
        _put_pair(out, self.order, at, position, len(block.data))
        out += block.data
        return position

    def run(self) -> bytes:
        file, out = self.file, self.out
        _align(out, 8)
        table = len(out)
        out += b"".join(row.raw for row in file.rows)
        _put_pair(out, self.order, file.slot, table, len(out) - table)
        slots = balance.gam_pair_slots(file.build, file.type)
        for number, row in enumerate(file.rows):
            row_at = table + number * file.row_size
            for slot in slots:
                at = row_at + slot.offset
                block = row.blocks.get(slot.offset)
                if slot.kind == "array":
                    self._array(at, slot, block)
                elif slot.kind == "name":
                    if block is None or not block.data:
                        # V8-X7: an empty name pair is {0, 0}; the cursor is not aligned or used.
                        fstruct.pack_into(self.order + "II", out, at, 0, 0)
                    else:
                        self.place(at, block, _NAME_ALIGN[file.build])
                else:
                    self.place(at, block, _CODE_ALIGN)
        return bytes(out)

    def _array(self, at: int, slot: balance.GamPairSlot, block: balance.GamBlock | None) -> None:
        if block is None or not block.data:
            fstruct.pack_into(self.order + "II", self.out, at, 0, 0)
            return
        position = self.place(at, block, _ARRAY_ALIGN)
        if position is None:
            return  # shared with an array placed before, nested pairs already written
        size = slot.element_size or 1
        for number, nested in enumerate(block.elements):
            for offset in slot.nested_code_offsets:
                self.place(position + number * size + offset, nested.get(offset), _CODE_ALIGN)


def write_gam(file: balance.BalanceFile) -> bytes:
    """Lay out a ``.gam`` by rule D6. A file with no table, or an empty slot, is copied."""
    if file.row_size is None or file.slot is None or not file.rows:
        if not file.source:
            raise FormatError("this balance file holds no source bytes to copy")
        return bytes(file.source)
    return _GamLayout(file).run()


def _row(file: balance.BalanceFile, row: int) -> balance.BalanceRow:
    if not 0 <= row < len(file.rows):
        raise FormatError(f"no row {row}")
    return file.rows[row]


def _slot(file: balance.BalanceFile, offset: int) -> balance.GamPairSlot:
    for slot in balance.gam_pair_slots(file.build, file.type):
        if slot.offset == offset:
            return slot
    raise FormatError(f"type {file.type} rows have no pair at +0x{offset:X}")


def set_row_name(file: balance.BalanceFile, row: int, name: str) -> None:
    """Rename a row. Its game balance id changes with it."""
    target = _row(file, row)
    if _slot(file, 0).kind != "name":
        raise FormatError(f"type {file.type} rows have no name")
    target.blocks[0] = balance.GamBlock("name", name.encode("latin-1") + b"\0")
    target.name = name


def set_row_code(
    file: balance.BalanceFile, row: int, offset: int, code: bytes, element: int | None = None,
) -> None:
    """Replace formula bytecode held by a row; balance tables hold no formula text.

    ``element`` picks an element of the switch item attribute array (pair at +0x108); then
    ``offset`` is the code pair inside the element. Empty code means no formula.
    """
    from .formula import stream_ends_with_end

    target = _row(file, row)
    if len(code) % 4:
        raise FormatError(f"code length {len(code)} is not a multiple of 4")
    if not stream_ends_with_end(bytes(code), file.build):
        raise FormatError("code does not end in END as its last word")
    block = balance.GamBlock("code", bytes(code))
    if element is None:
        if _slot(file, offset).kind != "code":
            raise FormatError(f"row {row} +0x{offset:X} is not a code pair")
        target.blocks[offset] = block
        return
    arrays = [
        s for s in balance.gam_pair_slots(file.build, file.type)
        if s.kind == "array" and offset in s.nested_code_offsets
    ]
    if not arrays:
        raise FormatError(f"no array element has a code pair at +0x{offset:X}")
    array = target.blocks.get(arrays[0].offset)
    if array is None or not 0 <= element < len(array.elements):
        raise FormatError(f"row {row} has no element {element}")
    array.source = None  # the array is now its own copy
    array.elements[element][offset] = block


def set_row_formula(file: balance.BalanceFile, row: int, position: int, formula_text: str, code: bytes) -> None:
    """Old name of ``set_row_code``. The text is not stored: balance tables hold bytecode only."""
    del formula_text
    set_row_code(file, row, position, code)


def set_row_text(file: balance.BalanceFile, row: int, offset: int, value: str) -> None:
    """Replace a ``text`` block, such as the event name of ps3 type 37 at +0x14."""
    target = _row(file, row)
    if _slot(file, offset).kind != "text":
        raise FormatError(f"row {row} +0x{offset:X} is not a text pair")
    target.blocks[offset] = balance.GamBlock("text", value.encode("latin-1") + b"\0")


def set_row_field(file: balance.BalanceFile, row: int, offset: int, fmt: str, value) -> None:
    """Change a plain field of a row in place, for example ``set_row_field(f, 0, 0x14, "i", 3)``."""
    target = _row(file, row)
    size = struct.calcsize(fmt)
    if file.row_size is None or offset < 0 or offset + size > file.row_size:
        raise FormatError(f"field +0x{offset:X} is outside the row")
    for slot in balance.gam_pair_slots(file.build, file.type):
        if offset < slot.offset + 8 and slot.offset < offset + size:
            raise FormatError(f"field +0x{offset:X} overlaps a pair; use the block helpers")
    raw = bytearray(target.raw)
    try:
        fstruct.pack_into(file.header.order + fmt, raw, offset, value)
    except struct.error as exc:
        raise FormatError(f"bad value for +0x{offset:X}: {exc}") from None
    target.raw = bytes(raw)


# --- .app ----------------------------------------------------------------------------------

_BONE_SIZE = ByBuild({"ps3": 176, "switch": 256})
_BONE_TRANSFORMS = ByBuild({
    "ps3": {"rest": 0x30, "rest_inverse": 0x50, "local": 0x70},
    "switch": {"rest": 0x34, "rest_inverse": 0x54, "local": 0x74, "bind": 0x94, "bind_inverse": 0xB4},
})


def app_tree(app: appearance.AppearanceFile) -> sno_layout.SnoTree:
    """The structure tree of an ``.app`` (``22`` section 3), from its source with the in-place
    edits, and with the block edits of ``set_app_block`` applied."""
    tree = sno_layout.parse_tree(bytes(app.source), "app", app.build)
    for path, data in app.block_edits.items():
        sno_layout.set_block(tree, path, data)
    return tree


def write_app(app: appearance.AppearanceFile, tree: sno_layout.SnoTree | None = None,
              check_mesh: bool = True) -> bytes:
    """Lay out an ``.app`` by the structure-level writer (``22`` section 3, W11-1 to W11-7).

    In-place edits (bone transforms, hardpoints, material textures) are kept; block edits
    (``set_app_block``, ``set_packed_vertices``) are laid out again with correct pairs. ``tree``
    may be a tree from ``app_tree`` changed by the caller.

    A source that is not laid out by W11 (its rebuild is not the same bytes; no game file, only
    hand-made ones) is copied when nothing changes a block, and refused otherwise (Q348).

    V11-9: with ``check_mesh`` (the default) a laid-out file whose mesh no longer reads raises
    FormatError, for instance after a count-tied block changed length without its counts."""
    source = bytes(app.source)
    edited = tree is not None or bool(app.block_edits)
    if not edited:
        try:
            out = sno_layout.write_tree(app_tree(app))
        except FormatError:
            return source
        return out if out == source else source
    if not sno_layout.is_canonical(source, "app", app.build):
        raise FormatError("this .app is not laid out by W11; its blocks cannot be laid out again")
    out = sno_layout.write_tree(tree if tree is not None else app_tree(app))
    if check_mesh:
        try:
            appearance.parse_appearance(out, app.build)
        except FormatError as exc:
            raise FormatError(f"the laid-out .app does not read ({exc}); a block whose length is "
                              "tied to a count changed without the count (V11-9)") from exc
    return out


# Pair offsets of the switch / x360 .app records (s11_layouts.tsv): the top record's tStructure
# at 0x10 holds tGeoSets at 0x50 (two GeoSet of 24 bytes, ptSubObjects at +4); a SubObject has
# serPackVertList at 0xB0 and ptSkinningInfo at 0xB8; a SkinningInfo has its vertex list at 0x28
# and its index list at 0x40.
_GEOSET_SUBOBJECTS = 0x10 + 0x50 + 4
_GEOSET_SIZE = 24
_SUB_PACKED = 0xB0
_SUB_SKINNING = 0xB8
_SKIN_LISTS = {"vertices": 0x28, "indices": 0x40}


def app_pair_path(app: appearance.AppearanceFile, sub_object: int, geo_set: int = 0,
                  skin: int | None = None, which: str = "vertices") -> str:
    """The pair path of a sub-object's packed vertex list, or of a skinning record's vertex or
    index list (switch and x360)."""
    if app.build == "ps3":
        raise FormatError("ps3 sub-objects have no packed vertex lists (their draws hold streams)")
    tree = sno_layout.parse_tree(bytes(app.source), "app", app.build)
    geo = tree.top.pairs.get(_GEOSET_SUBOBJECTS + geo_set * _GEOSET_SIZE)
    if geo is None or geo.block is None or not 0 <= sub_object < len(geo.block.elements):
        raise FormatError(f"no sub-object {sub_object} in geo set {geo_set}")
    sub = geo.block.elements[sub_object]
    target_record, target = sub, _SUB_PACKED
    if skin is not None:
        skins = sub.pairs.get(_SUB_SKINNING)
        if skins is None or skins.block is None or not 0 <= skin < len(skins.block.elements):
            raise FormatError(f"no skinning record {skin} in sub-object {sub_object}")
        target_record, target = skins.block.elements[skin], _SKIN_LISTS[which]
    for path, record, slot, _ in sno_layout.iter_pairs(tree):
        if record is target_record and slot.offset == target:
            return path
    raise FormatError("pair not found")


# V11-9, V12-1: blocks whose length is tied to a count (record, pair offset in the record):
# packed vertex lists (count x stride), the skinning bone-id list (4 bytes per entry), the ps3
# draw descriptor and streams A and C. The skinning index list is not shown to be tied (V12-1);
# write_app's mesh check still covers it.
APP_COUNT_TIED = {
    "switch": frozenset({("SubObject", 0xB0), ("SkinningInfo", 0x28), ("SkinningInfo", 0x04)}),
    "x360": frozenset({("SubObject", 0xB0), ("SkinningInfo", 0x28), ("SkinningInfo", 0x04)}),
    "ps3": frozenset({("DrawP3", 0x08), ("DrawP3", 0x2C), ("DrawP3", 0x6C)}),
}
# Packed vertex lists and their strides: an empty one may get a whole number of vertices (Q372).
APP_PACKED_STRIDES = {("SubObject", 0xB0): 28, ("SkinningInfo", 0x28): 36}


def is_count_tied(app: appearance.AppearanceFile, path: str) -> bool:
    """V11-9: whether the block at ``path`` has a length tied to a count."""
    record, slot, _ = sno_layout.find_pair(sno_layout.parse_tree(bytes(app.source), "app", app.build), path)
    return (record.name, slot.offset) in APP_COUNT_TIED.get(app.build, frozenset())


def set_app_block(app: appearance.AppearanceFile, path: str, data: bytes,
                  allow_count_change: bool = False) -> None:
    """Replace one block of an ``.app`` by pair path (``sno_layout.iter_pairs``); ``write_app``
    lays the file out again. The decoded mesh is not updated (mesh level is OPEN).

    V11-9, V12-1: a block whose length is tied to a count (``APP_COUNT_TIED``) may change only
    to the same length; ``allow_count_change`` lifts this for a caller who also changes the
    counts. A packed vertex list that was empty may get a whole number of vertices (a multiple
    of its stride); ``write_app`` then checks that the mesh reads."""
    record, slot, value = sno_layout.find_pair(
        sno_layout.parse_tree(bytes(app.source), "app", app.build), path)
    old = 0 if value is None or value.block is None else value.block.size()
    key = (record.name, slot.offset)
    stride = APP_PACKED_STRIDES.get(key)
    filled = old == 0 and stride is not None and len(data) % stride == 0
    if (not allow_count_change and not filled and len(data) != old
            and key in APP_COUNT_TIED.get(app.build, frozenset())):
        raise FormatError(f"{path}: its length ({old}) is tied to a count; a block of {len(data)} "
                          "bytes needs the counts changed too, and the mesh level is OPEN (V11-9)")
    app.block_edits[path] = bytes(data)


def set_packed_vertices(app: appearance.AppearanceFile, sub_object: int, raw: bytes,
                        geo_set: int = 0, skin: int | None = None,
                        allow_count_change: bool = False) -> None:
    """A new packed vertex list for a sub-object or one of its skinning records. The bytes are
    stored as given: counts, bounds, scale and bias are not changed (``22``: the mesh-level
    writer is OPEN), so a new length is refused unless ``allow_count_change`` (V11-9)."""
    set_app_block(app, app_pair_path(app, sub_object, geo_set, skin), raw, allow_count_change)


def set_bone_transform(app: appearance.AppearanceFile, index: int, which: str, value: Transform) -> None:
    """Set one of a bone's transforms: rest, rest_inverse, local, and on switch bind, bind_inverse."""
    if not 0 <= index < len(app.bones):
        raise FormatError(f"no bone {index}")
    offsets = _BONE_TRANSFORMS[app.build]
    if which not in offsets:
        raise FormatError(f"bones on {app.build} have no {which} transform")
    order = app.header.order
    table = fstruct.unpack_from(order + "I", app.source, 0x28)[0] + 0x10
    at = table + index * _BONE_SIZE[app.build] + offsets[which]
    fstruct.pack_into(order + "8f", app.source, at, *value.q, *value.t, value.s)
    app.bones[index] = replace(app.bones[index], **{which: value})


def set_hardpoint(app: appearance.AppearanceFile, index: int, rotation, position) -> None:
    if not 0 <= index < len(app.hardpoints):
        raise FormatError(f"no hardpoint {index}")
    order = app.header.order
    at = fstruct.unpack_from(order + "I", app.source, 0xCC)[0] + 0x10 + index * 40 + 12
    fstruct.pack_into(order + "7f", app.source, at, *rotation, *position)
    app.hardpoints[index] = replace(
        app.hardpoints[index], rotation=tuple(rotation), position=tuple(position),
    )


def set_material_texture(
    app: appearance.AppearanceFile, material_hash: int, look: int, slot_type: int, handle: int,
) -> None:
    """Point one texture slot of one look of a material at another texture."""
    found = app.material_data.find(material_hash)
    if found is None or not 0 <= look < len(found.per_look):
        raise FormatError(f"no material 0x{material_hash:X} with look {look}")
    block = found.per_look[look][0]
    for i, slot in enumerate(block.textures):
        if slot.type == slot_type:
            fstruct.pack_into(app.header.order + "i", app.source, slot.position, handle)
            block.textures[i] = replace(slot, handle=handle)
            return
    raise FormatError(f"material 0x{material_hash:X} look {look} has no slot type {slot_type}")


# --- Dispatch -----------------------------------------------------------------------------

def write(parsed) -> bytes:
    """Lay out a parsed ``.stl``, ``.pow``, ``.scr`` or ``.tex``."""
    if isinstance(parsed, text.StringList):
        return write_stl(parsed)
    if isinstance(parsed, power.PowerFile):
        return write_pow(parsed)
    if isinstance(parsed, scripts.ScriptFile):
        return write_scr(parsed)
    if isinstance(parsed, texture.TextureFile):
        return write_tex(parsed)
    if isinstance(parsed, balance.BalanceFile):
        return write_gam(parsed)
    if isinstance(parsed, appearance.AppearanceFile):
        return write_app(parsed)
    if isinstance(parsed, sno_layout.SnoTree):
        return sno_layout.write_tree(parsed)  # W11: every type of s11_layouts.tsv
    raise FormatError(f"no writer for {type(parsed).__name__}")


def replace_in_archive(source, files: Mapping[str, object], **options) -> archive.RebuildResult:
    """Rebuild an archive with parsed files from these writers put in by name."""
    return archive.rebuild(
        source, replace={name: write(parsed) for name, parsed in files.items()}, **options,
    )
