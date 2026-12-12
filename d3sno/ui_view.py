"""UI dialogs (``.ui``), fonts (``.fnt``) and Anim2D files (``.an2``) as views (stage 36).

The stored records are read by ``ui_write.parse_ui`` and ``ui_write.parse_font`` (all three builds); this module
names what they hold.

Dialogs (``read_dialog``)
    Each control is given by its path (parent path + "." + name; the key is ``ui_key`` of that path, lower-cased
    FNV-1a 64), its control type by name (``CONTROL_TYPES``, the ``UIT_*`` values), and its attributes by name.
    Attribute ids are numbered differently per build (``data/ui_attributes.tsv``, columns switch, x360, ps3, name):
    Xbox 360 has the Switch id up to 202, has no 203 (``ATT_BLINKER_ALPHA_SPEED``) and is one lower from 204;
    PS3 is lower by 1 to 12 in ranges (four attributes 203 to 206 and the two PS4 buttons 231 and 232 are not
    there). The table gives an id only where controls with the same path in both builds agree (73,486 values
    agree and 1,626 differ on Xbox 360, 46,476 and 2,515 on PS3: changed content); an id without a name stays
    ``#<id>``. Integer colours (foreground, drop shadow and the ``*_COLOR`` attributes) are given as
    ``0xAARRGGBB``. String attributes that name another file or a handler are gathered in ``links``: fonts and
    Anim2D files by name, texture frames (``UI:<frame>``, with ``image_handle`` of the frame name), string-list
    entries (``List:Label``), templates and styles (``Dialog:path``), actors, observers, lights, sounds and
    script handlers. Nothing in the game refers to a dialog, font or Anim2D file by its SNO handle.

Fonts (``read_font``)
    The font face and source file, hinting by name, each texture's resolution flags by name (SD, HD, PAL, 1080P,
    2160P, 900P) and size, each point size's metrics in pixels (stored in 26.6 fixed point) and its glyphs and
    kerning pairs. Glyph values are whole pixels on Switch and Xbox 360 and 26.6 on PS3; the view gives pixels
    for all three. ``font_atlas_png`` writes one texture as an RGBA PNG (white, alpha = coverage).

Anim2D (``read_anim2d``)
    A flip-book of texture frames or one solid colour. The 64-byte definition (60 on PS3, whose pointer slot is
    4 bytes) at the same file offsets on all builds:

    ====== ==== ===================== ===================================================================
    0x1C   u32  dwFlags               0 in every file
    0x20   i32  eCollection           image collection: 0 item, 1 map, 2 UI
    0x24   i32  ePlaybackMode         0 normal, 2 loop
    0x28   f32  flFrameRateMin        frames per tick (60 ticks a second)
    0x2C   f32  flFrameRateDelta      random extra rate
    0x30   u32  dwStartFrameMin
    0x34   u32  dwStartFrameDelta
    0x38   i32  snoSound              -1 in every file
    0x3C   u32  nFrameCount
    0x40   pair serFrames             frames of 68 bytes: name char[64], colour bytes r, g, b, a
    ====== ==== ===================== ===================================================================

    A frame name is the name of a frame in a texture (``.tex``) atlas; the texture's frame stores
    ``image_handle(name)`` (h = h * 33 + byte, from 0, 32 bits, case kept). In every shipped file the frames
    follow the definition directly and a name is zero after its NUL, so ``write_anim2d`` builds the file back
    from the view alone (only stored values are read: per-second rates and frame handles are for reading).

Import
    ``.ui`` and ``.fnt`` files are also exported as generic named JSON (``data/ui``, ``data/fnt``; they are in
    ``effects.GROUPS``), which ``apply`` imports back; ``.an2`` was already one of those groups.
"""

from __future__ import annotations

import csv
import struct
from functools import lru_cache

from .binary import ByteView, FormatError, build_order
from .datafiles import DATA
from .sno import parse_header, resolve_build

__all__ = ["read_dialog", "read_font", "read_anim2d", "write_anim2d", "font_atlas_png", "attribute_name", "attribute_id",
           "control_type_name", "image_handle", "CONTROL_TYPES", "DIALOG_FORMAT", "FONT_FORMAT", "ANIM2D_FORMAT",
           "FORMAT_VERSION", "TICKS_PER_SECOND"]

DIALOG_FORMAT, FONT_FORMAT, ANIM2D_FORMAT = "d3sno-dialog", "d3sno-font", "d3sno-anim2d"
FORMAT_VERSION = 1
TICKS_PER_SECOND = 60
BUILDS = ("switch", "x360", "ps3")

CONTROL_TYPES = (
    "UNDEFINED", "CONTROL", "WINDOW", "BUTTON", "TEXT", "EDIT", "HOTKEY", "CHATEDIT", "CHATLIST", "CONSOLEEDIT",
    "MINIMAP", "SCROLLBAR", "PROGRESSBAR", "LISTBOX", "LISTITEM", "TOOLTIP", "TUTORIAL", "DRAWHOOK", "CHECKBOX",
    "AUTOSCROLLINGTEXT", "COMBOBOX", "RACTOR", "RADIOBUTTON", "RADIOBUTTONGROUP", "FLOATBUBBLE", "SCROLLABLETEXT",
    "TIMER", "ITEMTAG", "BLINKER", "CUTSCENE", "ITEMBUTTON", "THUMBBUTTON", "ACTORTAG", "HOTBARBUTTON",
    "RECIPELISTRADIOBUTTON", "SHOPBUTTON", "KEYMAPPINGBUTTON", "CONTROLGROUP", "STACKPANEL", "WRAPPANEL", "DIALOGBOX",
    "CONTEXTMENU", "MENUITEM", "TITLEBAR", "DIALOGEDGE", "STORYBOARD", "CLONEONDRAGWINDOW", "TREE", "TREEFOLDER",
    "PIECHART", "TILELISTBOX", "CONSOLELISTBOX", "CONSOLESCROLLINDICATOR", "CONSOLESCROLLBOX", "CONSOLEBUFFINDICATOR",
    "COLORPICKER", "BROWSERWINDOW", "CONSOLESELECTOR", "DPADHANDLER", "SAFEZONESETTER",
)
ANIMATION_TYPES = {0: "int32", 1: "float", 2: "vector2"}
ANIMATION_LISTS = {0: "anim_int32s", 1: "anim_floats", 2: "anim_vector2s"}
BINDING_PROPERTIES = {-1: "NONE", 0: "LEFT", 1: "TOP", 2: "WIDTH", 3: "HEIGHT", 4: "LEFT_AND_TOP",
                      5: "WIDTH_AND_HEIGHT", 6: "ALPHA", 7: "BLINKER_ALPHA_SPEED", 8: "BLINKER_ROTATION_SPEED"}
RESOLUTIONS = ("SD", "HD", "PAL", "1080P", "2160P", "900P")
HINTING_MODES = {0: "NATIVE", 1: "NO", 2: "AUTO"}
HINTING_STYLES = {0: "NORMAL", 1: "LIGHT", 2: "LCD", 3: "LCD_VERTICAL"}
TEXTURE_FORMATS = {23: "A8"}
COLLECTIONS = {0: "ITEM", 1: "MAP", 2: "UI"}
PLAYBACK_MODES = {0: "NORMAL", 2: "LOOP"}
IMAGE_PREFIX = "UI:"
FONT_UNIT = 64  # 26.6 fixed point


# --- names ------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _attribute_table() -> dict[str, dict[int, str]]:
    found: dict[str, dict[int, str]] = {b: {} for b in BUILDS}
    with open(DATA / "ui_attributes.tsv", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            name = row["name"].removeprefix("ATT_")
            for build in BUILDS:
                if row[build]:
                    found[build][int(row[build])] = name
    return found


def _build(build: str) -> str:
    if build not in BUILDS:
        raise FormatError(f"unknown build {build!r}")
    return build


def attribute_name(attribute_id: int, build: str = "switch") -> str | None:
    """The ``ATT_*`` name (without the prefix) of an attribute id of a build, or None where it is not known."""
    return _attribute_table()[_build(build)].get(attribute_id)


def attribute_id(name: str, build: str = "switch") -> int | None:
    """The id of a named attribute on a build (``"FONT"`` or ``"ATT_FONT"``), or None where it is not known."""
    name = name.removeprefix("ATT_")
    for found, known in _attribute_table()[_build(build)].items():
        if known == name:
            return found
    return None


def control_type_name(value: int) -> str | None:
    return CONTROL_TYPES[value] if 0 <= value < len(CONTROL_TYPES) else None


def image_handle(name: str | bytes) -> int:
    """The 32-bit handle a texture stores for a frame name: h = h * 33 + byte, from 0 (case kept)."""
    raw = name.encode("latin-1") if isinstance(name, str) else bytes(name)
    value = 0
    for byte in raw:
        value = (value * 33 + byte) & 0xFFFFFFFF
    return value


def _flag_names(value: int, names) -> list[str]:
    return [name for bit, name in enumerate(names) if value >> bit & 1]


# --- dialogs ----------------------------------------------------------------------------------------------------

def _is_colour(name: str) -> bool:
    return "FOREGROUND" in name or "DROPSHADOW" in name or name.endswith("_COLOR")


def _link_kind(name: str) -> str | None:
    if name.endswith("ANIMSNO"):
        return "anim2d"
    if name == "FONT":
        return "fonts"
    if "IMAGEFRAME" in name or name.endswith("IMAGE"):
        return "images"
    if name in ("TEXT", "TOOLTIP_TEXT", "COMBOBOX_PLACEHOLDER_TEXT", "EDIT_PLACEHOLDER_TEXT_LABEL"):
        return "strings"
    if name.endswith("TEMPLATE") and name != "TEMPLATE":
        return "templates"
    if name == "XML_STYLE":
        return "styles"
    if name in ("ACTOR", "STATIC_ACTOR"):
        return "actors"
    if name == "OBSERVER":
        return "observers"
    if name == "LIGHT":
        return "lights"
    if name.endswith("_SOUND"):
        return "sounds"
    if name.startswith("ON") or name.endswith("HANDLER") or name in ("DRAWHOOK", "CLICKPREDICATE", "TOOLTIP"):
        return "handlers"
    return None


def _number(value):
    from .export import plain

    return plain(value)


class _Names:
    def __init__(self, build: str):
        self.build = build
        self.links: dict[str, set] = {}

    def attributes(self, holder: dict) -> dict:
        out: dict = {}
        for kind in ("strings", "int32s", "float32s"):
            for element in holder.get(kind) or []:
                key = element["key"]
                name = attribute_name(key, self.build) or f"#{key}"
                if kind == "strings":
                    value = element.get("text") or ""
                    link = _link_kind(name)
                    if link and value:
                        self.links.setdefault(link, set()).add(value)
                elif kind == "int32s" and _is_colour(name):
                    value = f"0x{element['value'] & 0xFFFFFFFF:08X}"
                else:
                    value = _number(element["value"])
                if name in out:  # not seen in shipped files; kept rather than lost
                    out[name] = out[name] if isinstance(out[name], list) else [out[name]]
                    out[name].append(value)
                else:
                    out[name] = value
        return out

    def child_specs(self, style: dict) -> list[dict]:
        return [{"path": spec.get("path_to_child") or "", "attributes": self.attributes(spec)}
                for spec in style.get("child_specs") or []]


def _animations(control: dict) -> list[dict]:
    out = []
    for description in control.get("anim_descriptions") or []:
        kind = description["type"]
        first, end = description["node_range"]
        values = (control.get(ANIMATION_LISTS.get(kind, "")) or [])[first:end]
        keys = []
        for value in values:
            if kind == 2:
                keys.append([_number(value["time"]), _number(value["x"]), _number(value["y"])])
            else:
                keys.append([_number(value["time"]), _number(value["value"])])
        out.append({"name": description.get("name") or "", "type": ANIMATION_TYPES.get(kind, kind), "keys": keys})
    return out


def _bindings(control: dict) -> list[dict]:
    out = []
    for binding in control.get("anim_bindings") or []:
        entry = {"animation": binding.get("animation_name") or "",
                 "property": BINDING_PROPERTIES.get(binding["property"], binding["property"])}
        if "scale" in binding:  # Switch and Xbox 360; PS3 has no scale factor
            entry["scale"] = _number(binding["scale"])
        out.append(entry)
    return out


def read_dialog(data: bytes, build: str | None = None) -> dict:
    """The view of one ``.ui`` dialog: its controls in ordinal order, styles, constants and links."""
    from .ui_write import control_path, parse_ui, ui_key

    header = parse_header(data, build)
    resolved = resolve_build("ui", header, build)
    read = parse_ui(data, resolved)
    root = read.root
    names = _Names(resolved)
    controls = sorted(root.get("controls") or [], key=lambda c: c["ordinal"])
    children: dict[str, list[str]] = {}
    for control in controls:
        children.setdefault(control.get("parent_name") or "", []).append(control.get("name") or "")
    problems = list(read.problems)
    views = []
    for control in controls:
        path = control_path(control)
        parent = control.get("parent_name") or ""
        if control["key"] != ui_key(path):
            problems.append(f"control {path!r}: key is not the hash of its path")
        if control["parent_key"] != (ui_key(parent) if parent else 0):
            problems.append(f"control {path!r}: parent key is not the hash of its parent path")
        style = control.get("inline_style") or {}
        view = {"path": path, "name": control.get("name") or "", "parent": parent, "ordinal": control["ordinal"],
                "key": f"0x{control['key']:016X}", "type": control_type_name(control["control_type"]),
                "type_id": control["control_type"], "attributes": names.attributes(style)}
        specs = names.child_specs(style)
        if specs:
            view["child_specs"] = specs
        animations = _animations(control)
        if animations:
            view["animations"] = animations
        bindings = _bindings(control)
        if bindings:
            view["bindings"] = bindings
        if children.get(path):
            view["children"] = children[path]
        views.append(view)
    styles = [{"name": style.get("name") or "", "attributes": names.attributes(style),
               "child_specs": names.child_specs(style)} for style in root.get("styles") or []]
    constants = {kind: {f"0x{e['key']:016X}": (e.get("text") if kind == "strings" else _number(e["value"]))
                        for e in root.get(f"constant_{kind}") or []}
                 for kind in ("strings", "int32s", "float32s")}
    roots = [v["path"] for v in views if not v["parent"]]
    links = {kind: sorted(values) for kind, values in sorted(names.links.items())}
    if "images" in links:
        links["images"] = [{"name": v, "handle": image_handle(v.removeprefix(IMAGE_PREFIX))} for v in links["images"]]
    return {"format": DIALOG_FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
            "root": roots[0] if len(roots) == 1 else roots, "controls": views, "styles": styles,
            "constants": {k: v for k, v in constants.items() if v}, "links": links, "problems": problems}


# --- fonts ------------------------------------------------------------------------------------------------------

def _glyph_pixels(value: int, build: str):
    return _number(value / FONT_UNIT) if build == "ps3" else value


def read_font(data: bytes, build: str | None = None, glyphs: bool = True) -> dict:
    """The view of one ``.fnt`` file. ``glyphs=False`` leaves out the glyph and kerning lists."""
    from .ui_write import parse_font

    header = parse_header(data, build)
    resolved = resolve_build("fnt", header, build)
    read = parse_font(data, resolved)
    font = read.root
    textures = [{"index": i, "resolution": _flag_names(t["resolution_flags"], RESOLUTIONS),
                 "resolution_flags": t["resolution_flags"], "format": TEXTURE_FORMATS.get(t["format"], t["format"]),
                 "width": t["width"], "height": t["height"], "frame_count": t["frame_count"],
                 "texture_handle": t["texture_handle"]} for i, t in enumerate(font.get("textures") or [])]
    sizes = []
    for size in font.get("point_sizes") or []:
        entry = {"point_size": _number(size["point_size"]),
                 "resolution": _flag_names(size["resolution_flags"], RESOLUTIONS),
                 "resolution_flags": size["resolution_flags"],
                 "metrics_px": {k: _number(size[k] / FONT_UNIT) for k in (
                     "height", "width", "ascender", "max_ascender", "descender", "line_gap", "advance_y",
                     "icon_height")},
                 "glyph_count": size["glyph_count"], "kerning_count": size["kerning_count"]}
        if glyphs:
            entry["glyphs"] = [{"char": g["char"], "advance": _glyph_pixels(g["advance"], resolved),
                                "bearing_x": _glyph_pixels(g["bearing_x"], resolved),
                                "bearing_y": _glyph_pixels(g["bearing_y"], resolved),
                                "height": _glyph_pixels(g["height"], resolved),
                                "texture_index": g["texture_index"], "frame": g["frame"],
                                **({"line_break": True} if g["texture_handle"] == -2 else {})}
                               for g in size.get("glyphs") or []]
            entry["kernings"] = [{"previous_char": k["previous_char"], "char": k["char"],
                                  "x_px": _number(k["x"] / FONT_UNIT), "y_px": _number(k["y"] / FONT_UNIT)}
                                 for k in size.get("kernings") or []]
        sizes.append(entry)
    return {"format": FONT_FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
            "font_face": font["font_face"], "original_font_file": font["original_font_file"],
            "flags": font["flags"], "small_caps": font["small_caps"],
            "hinting_mode": HINTING_MODES.get(font["hinting_mode"], font["hinting_mode"]),
            "hinting_style": HINTING_STYLES.get(font["hinting_style"], font["hinting_style"]),
            "size_adjustment": font["size_adjustment"],
            "line_gap_adjustment": _number(font["line_gap_adjustment"]),
            "space_scalar": _number(font["space_scalar"]),
            "textures": textures, "point_sizes": sizes, "problems": list(read.problems)}


def font_atlas_png(data: bytes, index: int | None = None, build: str | None = None):
    """Texture ``index`` of a font as an RGBA PNG (white, with the stored coverage as alpha); with ``index`` None,
    the PNGs of every texture in order (the font is read once)."""
    from .ui_write import parse_font

    header = parse_header(data, build)
    resolved = resolve_build("fnt", header, build)
    textures = parse_font(data, resolved).root["textures"]
    if index is not None:
        return _atlas_png(textures[index], resolved)
    return [_atlas_png(texture, resolved) for texture in textures]


def _atlas_png(texture: dict, build: str) -> bytes:
    from .texture import Image, encode_png
    from .ui_write import font_image_pixels

    width, height = texture["width"], texture["height"]
    pixels = font_image_pixels(texture["image"], width, height, build)
    rgba = bytearray(b"\xFF" * (width * height * 4))
    rgba[3::4] = pixels
    return encode_png(Image(width, height, bytes(rgba)))


# --- Anim2D -----------------------------------------------------------------------------------------------------

ANIM2D_RECORD = {"switch": 0x40, "x360": 0x40, "ps3": 0x3C}  # from file 0x10
FRAME_SIZE = 68
_FRAMES = 0x40


def read_anim2d(data: bytes, build: str | None = None) -> dict:
    """The view of one ``.an2`` file."""
    from .explosion import header_view, runtime_unknown

    header = parse_header(data, build)
    resolved = resolve_build("an2", header, build)
    view = ByteView(data, build_order(resolved))
    view.need(0x10, ANIM2D_RECORD[resolved], "Animation2DDefinition")
    count = view.u32(0x3C, "nFrameCount")
    pair = view.pair(_FRAMES, "serFrames")
    raw = view.pair_data(pair, _FRAMES, "serFrames")
    problems = []
    if len(raw) != count * FRAME_SIZE:
        problems.append(f"{len(raw)} frame bytes for {count} frames of {FRAME_SIZE}")
    slot = view.take(0x48, ANIM2D_RECORD[resolved] + 0x10 - 0x48, "pointer slot")
    if any(slot):
        problems.append("pointer slot is not zero")
    frames = []
    for i in range(min(count, len(raw) // FRAME_SIZE)):
        record = raw[i * FRAME_SIZE:(i + 1) * FRAME_SIZE]
        name = record[:64].split(b"\0", 1)[0].decode("latin-1")
        frames.append({"name": name, "image_handle": image_handle(name), "rgba": record[64:68].hex().upper()})
    rate_min, rate_delta = view.unpack("ff", 0x28, "frame rate")
    collection, playback = view.i32(0x20, "eCollection"), view.i32(0x24, "ePlaybackMode")

    document = {"format": ANIM2D_FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
                "header": header_view(header),
                "flags": view.u32(0x1C, "dwFlags"),
                "collection": COLLECTIONS.get(collection, collection),
                "playback": PLAYBACK_MODES.get(playback, playback),
                "frame_rate": {"min_per_tick": _number(rate_min), "delta_per_tick": _number(rate_delta),
                               "min_per_s": _number(rate_min * TICKS_PER_SECOND),
                               "delta_per_s": _number(rate_delta * TICKS_PER_SECOND)},
                "start_frame": {"min": view.u32(0x30, "dwStartFrameMin"), "delta": view.u32(0x34, "dwStartFrameDelta")},
                "sound": view.i32(0x38, "snoSound"), "frames": frames, "problems": problems}
    if runtime_unknown(header):
        document["unknown"] = runtime_unknown(header)
    return document


def _enum_value(value, names: dict) -> int:
    if isinstance(value, int):
        return value
    for number, name in names.items():
        if name == value:
            return number
    raise FormatError(f"unknown name {value!r}", 0)


def write_anim2d(document: dict) -> bytes:
    """The ``.an2`` file of an Anim2D view (``read_anim2d``'s document, edited or not)."""
    from .explosion import pack_f32, write_header

    if document.get("format") != ANIM2D_FORMAT:
        raise FormatError(f"not an Anim2D view (format {document.get('format')!r})", 0)
    build = document.get("build")
    if build not in ANIM2D_RECORD:
        raise FormatError(f"unknown build {build!r}", 0)
    order = build_order(build)
    size = 0x10 + ANIM2D_RECORD[build]
    try:
        frames = document["frames"]
        out = write_header(order, document, size)
        struct.pack_into(order + "Iii", out, 0x1C, document["flags"], _enum_value(document["collection"], COLLECTIONS),
                         _enum_value(document["playback"], PLAYBACK_MODES))
        rate = document["frame_rate"]
        out[0x28:0x30] = pack_f32(order, rate["min_per_tick"]) + pack_f32(order, rate["delta_per_tick"])
        struct.pack_into(order + "IIiIII", out, 0x30, document["start_frame"]["min"], document["start_frame"]["delta"],
                         document["sound"], len(frames), size - 0x10, len(frames) * FRAME_SIZE)
        blob = bytearray()
        for frame in frames:
            name = frame["name"].encode("latin-1")
            if len(name) > 63:
                raise FormatError(f"frame name {frame['name']!r} is longer than 63 bytes", 0)
            blob += name.ljust(64, b"\0") + bytes.fromhex(frame["rgba"])[:4].ljust(4, b"\0")
    except (KeyError, TypeError, ValueError, struct.error) as exc:
        raise FormatError(f"Anim2D view: {exc!r}", 0) from None
    return bytes(out + blob)
