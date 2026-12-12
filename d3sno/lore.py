"""Lore files (``.lor``, group 59) as a lore view (stage 37).

A ``.lor`` file is one 52-byte ``LoreDefinition``: an entry of the in-game journal (a quest journal, a book, a
letter, a bestiary page). The offsets are the same in all three builds; only the byte order differs (file versions
17 PS3, 17 Xbox 360, 18 Switch).

File offsets (the names are those of ``data/f62_layouts.tsv``):

====== ==== ================ ============================================================================
0x1C   u32  dwFlags          only bit 0 is ever set: every bestiary entry and a few boss entries; no name
0x20   i32  eCategory        ``lore_category``: 0 quest, 1 world, 2 people, 3 bestiary
0x24   i32  nXPLevel         the level that sizes the experience given for reading the entry
0x28   i32  nXPTier          0, or 2 in four Switch entries: the reward tier (``LoreRewardTier1..3``)
0x2C   SNO  snoConversation  the conversation (group 12, kind 8 "lore book") that holds the text and voice
0x30   u32  hSignatureLabel  label of the "signed by" line in ``LoreSignatures.stl``; -1 for none
====== ==== ================ ============================================================================

The entry's own text is found by name, not by a field: its title is the label ``hash33(<lore name>)`` of
``Lore.stl``, and its body is the string list ``Conv_<conversation name>.stl``. ``read_lore`` lists those keys
when the names are given. The export writes the view as ``data/lore/<handle>.json``.
"""

from __future__ import annotations

from .binary import FormatError
from .enums import enum_name
from .skills import LORE_FIXED, parse_lore
from .sno import hash33

__all__ = ["read_lore", "import_lore", "FORMAT", "FORMAT_VERSION", "FILE_SIZE", "NONE"]

FORMAT = "d3sno-lore"
FORMAT_VERSION = 1
FILE_SIZE = LORE_FIXED  # 0x34 on every build
NONE = -1  # an empty conversation or signature


def _signed(value: int) -> int:
    return value - (1 << 32) if value & 0x80000000 else value


def read_lore(data: bytes, build: str | None = None, name: str | None = None,
              conversation_name: str | None = None) -> dict:
    """The lore view of one ``.lor`` file. ``name`` (the file's own name) and ``conversation_name`` (the name of
    its conversation) add the string-list keys of its title and body."""
    if len(data) < FILE_SIZE:
        raise FormatError(f".lor of {len(data)} bytes, expected {FILE_SIZE}", 0)
    lore = parse_lore(data, build)
    conversation = _signed(lore.conversation)
    signature = _signed(lore.signature_label_hash)
    flags = lore.flags
    document = {
        "format": FORMAT, "version": FORMAT_VERSION, "build": lore.build, "handle": lore.header.handle,
        "flags": {"value": flags, "bits": [b for b in range(32) if flags >> b & 1]},
        "category": {"value": _signed(lore.category), "name": enum_name("lore_category", _signed(lore.category))},
        "xp_level": _signed(lore.xp_level),
        "xp_tier": _signed(lore.xp_tier),
        "conversation": None if conversation == NONE else {"group": "cnv", "handle": conversation},
        "signature_label": None if signature == NONE else lore.signature_label_hash,
    }
    text = {}
    if name:
        text["title"] = {"string_list": "Lore", "label": hash33(name)}
    if signature != NONE:
        text["signature"] = {"string_list": "LoreSignatures", "label": lore.signature_label_hash}
    if conversation_name and conversation != NONE:
        text["body"] = {"string_list": f"Conv_{conversation_name}"}
    if text:
        document["text"] = text
    return document


def import_lore(template: bytes, edited: dict, build: str | None = None) -> tuple[bytes, list[dict]]:
    """The ``.lor`` file of an edited lore view, written onto ``template`` (the stored file): only changed fields
    are written. ``text`` keys are derived and not written. Returns the bytes and the changed view keys."""
    from .binary import build_order
    from .view_import import Writer, ViewRefused, check_view, normal, number, wrap_format_error

    old = normal(wrap_format_error(lambda: read_lore(template, build)))
    check_view(edited, old)
    out = Writer(template, build_order(old["build"]))
    for key, offset in (("flags", 0x1C), ("category", 0x20)):
        if key in edited and edited[key] != old[key]:
            value = edited[key].get("value") if isinstance(edited[key], dict) else edited[key]
            out.put(key, offset, "I" if key == "flags" else "i", number(value, key, True), old[key], edited[key])
    for key, offset in (("xp_level", 0x24), ("xp_tier", 0x28)):
        if key in edited and edited[key] != old[key]:
            out.put(key, offset, "i", number(edited[key], key, True), old[key], edited[key])
    if "conversation" in edited and edited["conversation"] != old["conversation"]:
        link = edited["conversation"]
        if link is None:
            handle = NONE
        elif isinstance(link, dict) and link.get("group", "cnv") == "cnv":
            handle = number(link.get("handle"), "conversation.handle", True)
        elif isinstance(link, int) and not isinstance(link, bool):
            handle = link
        else:
            raise ViewRefused(f"conversation: {link!r} is not a conversation link")
        out.put("conversation", 0x2C, "i", handle, old["conversation"], link)
    if "signature_label" in edited and edited["signature_label"] != old["signature_label"]:
        label = edited["signature_label"]
        value = 0xFFFFFFFF if label is None else number(label, "signature_label", True) & 0xFFFFFFFF
        out.put("signature_label", 0x30, "I", value, old["signature_label"], label)
    return out.result()
