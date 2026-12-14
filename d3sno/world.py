"""Level layout: ``.scn`` beyond navigation, ``.mrk`` marker sets and ``.wrl`` worlds."""

from __future__ import annotations

import struct
from .binary import fstruct  # ``65`` AM1, AM2: float32 NaNs by their stored bits
from dataclasses import dataclass, field

from .binary import ByBuild, ByteView, FormatError, Pair
from .power import TAG_FLOAT, TagMap, read_tag_map
from .sno import SnoHeader, parse_header, resolve_build
from .transform import Quaternion, Vector, quat_multiply, rotate

SCENE_FIXED = 0x218
MARKER_SET_FIXED = 0xC8
MARKER_SIZE = 88
CIRCLE_SIZE = 12
LINK_SIZE = 8
LABEL_ALWAYS = -1
SCALE_TAG = 0x80000
SCENE_GROUP = 33
TYPE_ACTOR = 0
TYPE_SUB_SCENE = 16
ACTOR_SCALE_FLOOR = 1e-6
_WORLD_FIXED = ByBuild({"switch": 0xC0, "ps3": 0x100})
_BLOCK_SIZE = ByBuild({"switch": 144, "ps3": 112})
_ENTRY_SIZE = ByBuild({"switch": 256, "ps3": 240})
_TILE_SIZE = ByBuild({"switch": 80, "ps3": 72})
_GENERATOR_SIZE = 120
_LIST_SIZE = 24
_COMMAND_SIZE = 152
_COMMAND_NAME = 128
_CELL_SIZE = 36
# ``72``: the world's scene clusters (the server block's pair at 0x50; the same offsets on every build).
CLUSTER_SIZE = 0xB8
CLUSTER_NAME = 128
GROUP_SIZE = 32
SUB_ENTRY_SIZE = 32
LABEL_SIZE = 8
CONDITION_GROUP = 51
# ``72``: the two conditions that the Switch clusters use (Condition files ``GameIsStoryMode`` and
# ``GameIsOpenWorld``); a group with no condition stores -1.
CONDITION_STORY_MODE = 337758
CONDITION_ADVENTURE_MODE = 316384
MODE_CONDITIONS = {"story": (CONDITION_STORY_MODE,), "adventure": (CONDITION_ADVENTURE_MODE,), "none": ()}
_CLUSTER_AT = ByBuild({"switch": 0x48, "ps3": 0x44})  # a tile's cluster id
# The scene entry's SceneSpecification starts at 0x24; its DRLG words (``71``): DRLG index, scene chunk,
# on-path bits (every build), then on Switch and x360 tile type, tile family and the creation info.
_SPEC_AT = 0x24
CREATION_FIELDS = (
    "created_from_drlg", "command_index", "add_order", "command_type", "border", "dead_end", "road",
    "replacement", "perimeter", "ignore_navmesh", "tile_set",
)
# ``71``: the command types, named by the commands that use them (the type has no enum in the data;
# the names are the most common command names of each type over the Switch worlds).
COMMAND_TYPES = {
    0: "add_rooms", 1: "add_entrance", 2: "add_exit", 3: "add_hub", 4: "add_spoke", 9: "group",
    10: "select", 11: "add_entrance_exit", 12: "test_tiles", 13: "add_custom_tile", 14: "fill_hub",
    15: "add_perimeter", 16: "add_fields", 18: "add_chokepoint", 19: "substitute_entrance_exit",
    20: "substitute_random_tile", 21: "label", 22: "add_nubs", 23: "add_perimeter_nubs",
}

MARKER_TYPES = {
    0: "actor", 1: "light", 3: "camera", 4: "audio_volume", 5: "weather_volume",
    6: "ambient_sound", 7: "particle", 10: "encounter", 13: "script", 14: "adventure",
    16: "sub_scene_slot", 28: "map", 29: "event", 30: "conductor", 31: "effect_group",
    **{50 + i: f"gizmo_location_{chr(65 + i)}" for i in range(26)},
    **{i: f"location_{i}" for i in range(76, 102)},
}
# Marker type: the group its reference belongs to.
MARKER_GROUPS = {0: 1, 1: 23, 5: 47, 6: 5, 7: 27, 10: 15, 13: 35, 14: 2, 29: 31, 31: 14}
EXIT_NORTH, EXIT_SOUTH, EXIT_EAST, EXIT_WEST = 1, 2, 4, 8

Bounds = tuple[Vector, Vector]


def _body(body: int) -> int:
    return 0x10 + body


def _bounds(view: ByteView, body: int) -> Bounds:
    values = view.f32s(_body(body), 6, "bounds")
    return values[:3], values[3:]


def _u32_list(view: ByteView, body: int, what: str) -> list[int]:
    position = _body(body)
    raw = view.pair_data(view.pair(position), position, what)
    if len(raw) % 4:
        raise FormatError(f"{what}: {len(raw)} bytes is not a list of u32", position)
    return list(ByteView(raw, view.order).unpack(f"{len(raw) // 4}I", 0))


@dataclass
class SceneInfo:
    header: SnoHeader
    build: str
    bounds: Bounds
    marker_bounds: Bounds
    exclusions: list[int]
    inclusions: list[int]
    marker_sets: list[int]
    look_hash: int
    xp_density: float | None
    appearance: int
    collision_mesh: int
    warnings: list[str] = field(default_factory=list)


def parse_scene_info(data: bytes, build: str | None = None, strict: bool = False) -> SceneInfo:
    header = parse_header(data, build)
    resolved = resolve_build("scn", header, build, strict)
    view = ByteView(data, header.order)
    view.need(0, _body(SCENE_FIXED), "scene fixed part")
    warnings = []
    if resolved == "switch":
        xp, appearance, collision = view.f32(_body(0x208)), view.i32(_body(0x20C)), view.i32(_body(0x210))
    else:  # ps3, and x360 (X4: 8 zero bytes at body 0x208, the handles at the ps3 positions)
        xp, appearance, collision = None, view.i32(_body(0x210)), view.i32(_body(0x214))
        if resolved == "x360" and any(view.take(_body(0x208), 8)):
            warnings.append("x360 scene: body 0x208..0x20F is not zero")
    if strict and warnings:
        raise FormatError(warnings[0], _body(0x208))
    return SceneInfo(
        header, resolved, _bounds(view, 0x10), _bounds(view, 0x28),
        _u32_list(view, 0xA0, "exclusions"), _u32_list(view, 0xE0, "inclusions"),
        _u32_list(view, 0x120, "marker sets"), view.u32(_body(0x160)), xp, appearance, collision,
        warnings,
    )


@dataclass
class Marker:
    name_hash: int
    type: int
    rotation: Quaternion
    position: Vector
    group: int
    handle: int
    tag_map_raw: bytes
    links: list[tuple[int, int]]
    order: str

    @property
    def type_name(self) -> str | None:
        return MARKER_TYPES.get(self.type)

    @property
    def tags(self) -> TagMap:
        """The tag map. Type 7 is a 4-byte value here, and ``error`` says where reading stopped."""
        if not self.tag_map_raw:
            return TagMap("marker", Pair(0, 0))
        view = ByteView(bytes(0x10) + self.tag_map_raw, self.order)
        return read_tag_map(view, Pair(0, len(self.tag_map_raw)), "marker", lenient=True)

    @property
    def scale(self) -> float:
        """Tag 0x80000, which defaults to 1.0."""
        record = self.tags.get(SCALE_TAG)
        return record.value if record is not None and record.type == TAG_FLOAT else 1.0

    def actor_scale(
        self, actor_flags: int, scale_minimum: float, scale_delta: float, random_fraction=None,
    ) -> float:
        """The scale an actor marker ends up with.

        ``scale_minimum`` and ``scale_delta`` are actor tags 0x10007 and 0x10008.
        ``random_fraction()`` is only called for a non-zero delta.
        """
        scale = self.scale
        if self.type != TYPE_ACTOR or (scale >= ACTOR_SCALE_FLOOR and not actor_flags & 1):
            return scale
        if scale_delta == 0:
            return scale_minimum
        if random_fraction is None:
            raise FormatError("a scale delta needs a random source")
        return scale_minimum + random_fraction() * scale_delta


@dataclass
class MarkerSet:
    header: SnoHeader
    build: str
    markers: list[Marker]
    circles: list[tuple[float, float, float]]
    bounds: Bounds
    flags: int
    label: int
    special_indices: list[int]

    @property
    def always_active(self) -> bool:
        return self.label == LABEL_ALWAYS


def _read_marker(view: ByteView, at: int) -> Marker:
    raw = view.take(at, MARKER_SIZE, "marker")
    r = ByteView(raw, view.order)
    tag_pair = r.pair(0x30)
    link_count = r.i32(0x40)
    link_pair = r.pair(0x44)
    if link_count < 0 or link_pair.size != link_count * LINK_SIZE:
        raise FormatError(f"links size {link_pair.size} for {link_count}", at + 0x44)
    links_raw = view.pair_data(link_pair, at + 0x44, "marker links")
    links = list(fstruct.iter_unpack(view.order + "II", links_raw))
    return Marker(
        r.u32(0), r.u32(8), r.f32s(0x0C, 4), r.f32s(0x1C, 3), r.i32(0x28), r.i32(0x2C),
        view.pair_data(tag_pair, at + 0x30, "marker tag map"), links, view.order,
    )


def parse_marker_set(data: bytes, build: str | None = None) -> MarkerSet:
    header = parse_header(data, build)
    view = ByteView(data, header.order)
    view.need(0, _body(MARKER_SET_FIXED), "marker set fixed part")
    pair = view.pair(_body(0x0C))
    if pair.size % MARKER_SIZE:
        raise FormatError(f"markers of {pair.size} bytes", _body(0x0C))
    view.pair_data(pair, _body(0x0C), "markers")
    markers = [
        _read_marker(view, pair.file_offset + i * MARKER_SIZE)
        for i in range(pair.size // MARKER_SIZE)
    ]
    circles_raw = view.pair_data(view.pair(_body(0x50)), _body(0x50), "no-spawn circles")
    if len(circles_raw) % CIRCLE_SIZE:
        raise FormatError(f"circles of {len(circles_raw)} bytes", _body(0x50))
    special_count = view.i32(_body(0xB0))
    special_pair = view.pair(_body(0xB4))
    if special_count < 0 or special_pair.size != special_count * 2:
        raise FormatError(f"special index size {special_pair.size}", _body(0xB4))
    special_raw = view.pair_data(special_pair, _body(0xB4), "special indices")
    return MarkerSet(
        header, resolve_build("mrk", header, build), markers,
        list(fstruct.iter_unpack(view.order + "3f", circles_raw)), _bounds(view, 0x90),
        view.u32(_body(0xA8)), view.i32(_body(0xAC)),
        list(ByteView(special_raw, view.order).unpack(f"{special_count}H", 0)),
    )


@dataclass
class SceneEntry:
    group: int
    handle: int
    rotation: Quaternion
    position: Vector  # the scene's minimum corner
    level_areas: tuple[int, ...]
    cluster_id: int
    drlg: dict = field(default_factory=dict)  # ``71``: the SceneSpecification's DRLG words


@dataclass(frozen=True)
class CustomCell:
    """``71``: one cell of a custom (multi-cell) tile."""

    enabled: int
    tile_type: int
    tile_set: int
    scene: int
    height: int
    exit_heights: tuple[int, ...]


@dataclass(frozen=True)
class CustomTile:
    """``71``: a tile of several cells (kind 0: none)."""

    kind: int = 0
    size_x: int = 0
    size_y: int = 0
    anchor: tuple[int, int] = (0, 0)
    cells: tuple[CustomCell, ...] = ()


@dataclass(frozen=True)
class Tile:
    exits: int  # the tile type: its exits as EXIT_* bits
    tile_set: int
    scene: int
    weight: int
    tags: TagMap | None = field(default=None, compare=False)  # ``71``
    custom: CustomTile = CustomTile()
    cluster_id: int = -1


@dataclass(frozen=True)
class Command:
    """``71``: a generator command: its name, type (``COMMAND_TYPES``) and tags."""

    name: str
    kind: int
    tags: TagMap


@dataclass
class Generator:
    tiles: list[Tile]
    command_count: int
    commands_raw: bytes
    raw: bytes
    commands: list[Command] = field(default_factory=list)  # ``71``
    parents: list[int] = field(default_factory=list)       # each command's parent command, -1 none
    tags: TagMap | None = None                              # the generator's own tags


@dataclass(frozen=True)
class SubSceneLabel:
    """``72``: a label a sub-scene entry may switch on: the ``label`` of one of the chosen scene's marker
    sets (-1: none), with its weight."""

    label: int
    weight: int


@dataclass(frozen=True)
class SubSceneEntry:
    """``72``: a scene that can fill a sub-scene slot, with its weight and labels."""

    scene: int  # a scene handle (group 33)
    weight: int
    labels: tuple[SubSceneLabel, ...] = ()


@dataclass(frozen=True)
class SubSceneGroup:
    """``72``: weighted scenes. ``count``: how many of the cluster's slots the group fills (0 in the
    default group, which fills the rest). ``condition``: a Condition handle (group 51), -1 for none."""

    condition: int
    count: int
    entries: tuple[SubSceneEntry, ...] = ()


@dataclass(frozen=True)
class SceneCluster:
    """``72``: one record of the world's scene clusters; the scene entries with this ``cluster_id``
    hold its slots."""

    name: str
    cluster_id: int
    groups: tuple[SubSceneGroup, ...]
    default: SubSceneGroup


@dataclass
class ServerBlock:
    generators: list[Generator]
    scene_lists: list[list[SceneEntry]]
    next_cluster_id: int
    cluster_count: int
    clusters_raw: bytes  # kept for the byte-exact JSON import; ``clusters`` is the decoded view
    navigation_powers: tuple[int, ...]
    script_handle: int
    seed: int
    clusters: list[SceneCluster] = field(default_factory=list)  # ``72``


@dataclass
class WorldFile:
    header: SnoHeader
    build: str
    is_generated: int
    server: ServerBlock | None
    marker_sets: list[int]
    skybox_actor: int | None  # open on ps3, where the word is exposed as skybox_word
    skybox_word: int
    music: int
    ambient: int
    reverb: int
    weather: int
    warnings: list[str] = field(default_factory=list)

    @property
    def scene_entries(self) -> list[SceneEntry]:
        if self.server is None:
            return []
        return [entry for entries in self.server.scene_lists for entry in entries]


def _read_entries(view: ByteView, record: ByteView, build: str, position: int) -> list[SceneEntry]:
    pair = record.pair(0)
    count = record.i32(8)
    size = _ENTRY_SIZE[build]
    if count < 0 or pair.size != count * size:
        raise FormatError(f"scene chunk size {pair.size} for {count} entries", position)
    raw = view.pair_data(pair, position, "scene chunk")
    entries = []
    cluster_at = 0xAC if build != "ps3" else 0x9C
    for i in range(count):
        e = ByteView(raw[i * size:(i + 1) * size], view.order)
        entries.append(SceneEntry(
            e.i32(0), e.u32(4), e.f32s(8, 4), e.f32s(0x18, 3), e.unpack("4i", 0x30),
            e.i32(cluster_at), _entry_drlg(e, build),
        ))
    return entries


def _entry_drlg(e: ByteView, build: str) -> dict:
    at = _SPEC_AT + 0x48
    out = {"drlg_index": e.i32(at), "scene_chunk": e.i32(at + 4), "on_path_bits": e.u32(at + 8)}
    if build != "ps3":
        out["tile_type"] = e.i32(at + 0xC)
        out["tile_family"] = e.i32(at + 0x10)
        out["creation"] = dict(zip(CREATION_FIELDS, e.unpack(f"{len(CREATION_FIELDS)}i", at + 0x14)))
    return out


def _read_tile(view: ByteView, at: int, build: str) -> Tile:
    custom = CustomTile()
    kind, size_x, size_y, ax, ay = view.unpack("5i", at + 0x20)
    cells_pair = view.pair(at + 0x34)
    if cells_pair.size % _CELL_SIZE:
        raise FormatError(f"custom tile cells of {cells_pair.size} bytes", at + 0x34)
    cells = tuple(
        CustomCell(*view.unpack("5i", c), view.unpack("4i", c + 0x14))
        for c in range(cells_pair.file_offset, cells_pair.file_offset + cells_pair.size, _CELL_SIZE)
    ) if cells_pair.size else ()
    if kind or cells:
        custom = CustomTile(kind, size_x, size_y, (ax, ay), cells)
    return Tile(*view.unpack("4i", at), read_tag_map(view, view.pair(at + 0x10), "tile", at, type_7=True),
                custom, view.i32(at + _CLUSTER_AT[build]))


def _read_generator(view: ByteView, raw: bytes, build: str, position: int) -> Generator:
    r = ByteView(raw, view.order)
    size = _TILE_SIZE[build]
    tiles_pair = r.pair(0)
    tiles_raw = view.pair_data(tiles_pair, position, "tiles")
    if len(tiles_raw) % size:
        raise FormatError(f"tiles of {len(tiles_raw)} bytes", position)
    tiles = [_read_tile(view, tiles_pair.file_offset + i, build) for i in range(0, len(tiles_raw), size)]
    count = r.i32(0x40)
    commands_pair = r.pair(0x44)
    commands_raw = view.pair_data(commands_pair, position, "commands")
    if len(commands_raw) % _COMMAND_SIZE or len(commands_raw) // _COMMAND_SIZE != max(count, 0):
        raise FormatError(f"{count} commands in {len(commands_raw)} bytes", position)
    commands = []
    for c in range(commands_pair.file_offset, commands_pair.file_offset + len(commands_raw), _COMMAND_SIZE):
        name = view.data[c:c + _COMMAND_NAME].split(b"\0", 1)[0].decode("latin-1")
        commands.append(Command(name, view.i32(c + _COMMAND_NAME),
                                read_tag_map(view, view.pair(c + 0x84), "command", c, type_7=True)))
    parents_pair = r.pair(0x58)
    parents_raw = view.pair_data(parents_pair, position, "parent indices")
    if len(parents_raw) % 4:
        raise FormatError(f"parent indices of {len(parents_raw)} bytes", position)
    parents = list(ByteView(parents_raw, view.order).unpack(f"{len(parents_raw) // 4}i", 0))
    tags = read_tag_map(view, r.pair(0x68), "generator", position, type_7=True)
    return Generator(tiles, count, commands_raw, raw, commands, parents, tags)


def _array(view: ByteView, at: int, count: int, size: int, what: str) -> Pair:
    pair = view.pair(at)
    if count < 0 or pair.size != count * size:
        raise FormatError(f"{what}: {pair.size} bytes for {count} of {size}", at)
    view.pair_data(pair, at, what)
    return pair


def _read_group(view: ByteView, at: int) -> SubSceneGroup:
    condition, count, entry_count = view.unpack("3i", at)
    pair = _array(view, at + 0x18, entry_count, SUB_ENTRY_SIZE, "sub-scene entries")
    entries = []
    for e in range(pair.file_offset, pair.file_offset + pair.size, SUB_ENTRY_SIZE):
        scene, weight, label_count = view.unpack("3i", e)
        labels = _array(view, e + 0x18, label_count, LABEL_SIZE, "sub-scene labels")
        entries.append(SubSceneEntry(scene, weight, tuple(
            SubSceneLabel(*view.unpack("2i", l))
            for l in range(labels.file_offset, labels.file_offset + labels.size, LABEL_SIZE)
        )))
    return SubSceneGroup(condition, count, tuple(entries))


def read_clusters(view: ByteView, pair: Pair, count: int, position: int) -> list[SceneCluster]:
    """``72``: the scene clusters: ``count`` records of 184 bytes (name, id, groups, default group)."""
    if count < 0 or pair.size != count * CLUSTER_SIZE:
        raise FormatError(f"clusters of {pair.size} bytes for {count}", position)
    view.pair_data(pair, position, "clusters")
    clusters = []
    for at in range(pair.file_offset, pair.file_offset + pair.size, CLUSTER_SIZE):
        name = view.data[at:at + CLUSTER_NAME].split(b"\0", 1)[0].decode("latin-1")
        cluster_id, group_count = view.unpack("2i", at + 0x80)
        groups = _array(view, at + 0x90, group_count, GROUP_SIZE, "sub-scene groups")
        clusters.append(SceneCluster(
            name, cluster_id,
            tuple(_read_group(view, g) for g in range(groups.file_offset, groups.file_offset + groups.size, GROUP_SIZE)),
            _read_group(view, at + 0x98),
        ))
    return clusters


def _read_server(view: ByteView, pair: Pair, build: str, warnings: list[str]) -> ServerBlock:
    size = _BLOCK_SIZE[build]
    if pair.size != size:
        raise FormatError(f"server block of {pair.size} bytes", _body(0x10))
    raw = view.pair_data(pair, _body(0x10), "server block")
    r = ByteView(raw, view.order)
    generators_raw = view.pair_data(r.pair(0), pair.file_offset, "generators")
    if len(generators_raw) % _GENERATOR_SIZE:
        raise FormatError(f"generators of {len(generators_raw)} bytes", pair.file_offset)
    generators = [
        _read_generator(view, generators_raw[i:i + _GENERATOR_SIZE], build, pair.file_offset)
        for i in range(0, len(generators_raw), _GENERATOR_SIZE)
    ]
    lists_raw = view.pair_data(r.pair(0x10), pair.file_offset + 0x10, "scene lists")
    if len(lists_raw) % _LIST_SIZE:
        raise FormatError(f"scene lists of {len(lists_raw)} bytes", pair.file_offset + 0x10)
    scene_lists = [
        _read_entries(view, ByteView(lists_raw[i:i + _LIST_SIZE], view.order), build,
                      pair.file_offset + 0x10)
        for i in range(0, len(lists_raw), _LIST_SIZE)
    ]
    if generators and any(scene_lists):
        warnings.append("world has both scene lists and generator data")
    script_at, seed_at = (0x74, 0x78) if build != "ps3" else (0x68, 0x6C)
    clusters_pair = view.pair(pair.file_offset + 0x50)
    clusters_raw = view.pair_data(clusters_pair, pair.file_offset + 0x50, "clusters")
    try:
        clusters = read_clusters(view, clusters_pair, r.i32(0x40), pair.file_offset + 0x50)
    except FormatError as error:
        clusters = []
        warnings.append(f"scene clusters not read: {error}")
    return ServerBlock(
        generators, scene_lists, r.i32(0x38), r.i32(0x40), clusters_raw, r.unpack("4i", 0x58),
        r.i32(script_at), r.i32(seed_at), clusters,
    )


def parse_world(data: bytes, build: str | None = None, strict: bool = False) -> WorldFile:
    header = parse_header(data, build)
    resolved = resolve_build("wrl", header, build)
    view = ByteView(data, header.order)
    view.need(0, _body(_WORLD_FIXED[resolved]), "world fixed part")
    skybox, music, ambient, reverb, weather = (
        (0x84, 0x88, 0x98, 0x9C, 0xA0) if resolved != "ps3" else (0xD4, 0xD8, 0xDC, 0xE0, 0xE4)
    )
    warnings: list[str] = []
    pair = view.pair(_body(0x10), "server block pair")
    server = None if pair.size == 0 else _read_server(view, pair, resolved, warnings)
    skybox_word = view.i32(_body(skybox))
    world = WorldFile(
        header, resolved, view.u32(_body(0x0C)), server, _u32_list(view, 0x20, "world marker sets"),
        skybox_word if resolved != "ps3" else None, skybox_word,
        view.i32(_body(music)), view.i32(_body(ambient)),
        view.i32(_body(reverb)), view.i32(_body(weather)), warnings,
    )
    if strict and warnings:
        raise FormatError(warnings[0], _body(0x10))
    return world


@dataclass
class PlacedMarker:
    marker: Marker
    marker_set: int
    scene: SceneEntry | None  # None for a set on the world itself
    position: Vector
    rotation: Quaternion
    conditional: bool


@dataclass
class WorldLayout:
    scenes: list[SceneEntry]
    markers: list[PlacedMarker]
    sub_scene_slots: list[PlacedMarker]
    missing_scenes: list[int]
    missing_marker_sets: list[int]


def _place(layout: WorldLayout, placed: PlacedMarker) -> None:
    layout.markers.append(placed)
    if placed.marker.type == TYPE_SUB_SCENE:
        layout.sub_scene_slots.append(placed)


def lay_out_world(
    world: WorldFile, scenes: dict[int, SceneInfo], marker_sets: dict[int, MarkerSet],
    active_labels: dict[int, set[int]] | None = None, origin: tuple[float, float] = (0.0, 0.0),
) -> WorldLayout:
    """Place every marker of a static world. Both dictionaries are keyed by handle.

    With ``active_labels``, per scene handle, a scene's labelled sets are made only if listed,
    as in normal play. Without it every set is made, as in editor modes, and flagged
    ``conditional``. Sets on the world are never filtered, and move by minus ``origin``.
    """
    layout = WorldLayout(world.scene_entries, [], [], [], [])
    for entry in world.scene_entries:
        scene = scenes.get(entry.handle)
        if scene is None:
            layout.missing_scenes.append(entry.handle)
            continue
        for set_handle in scene.marker_sets:
            marker_set = marker_sets.get(set_handle)
            if marker_set is None:
                layout.missing_marker_sets.append(set_handle)
                continue
            if active_labels is not None and not marker_set.always_active:
                if marker_set.label not in active_labels.get(entry.handle, ()):
                    continue
            for marker in marker_set.markers:
                moved = rotate(entry.rotation, marker.position)
                _place(layout, PlacedMarker(
                    marker, set_handle, entry,
                    (
                        entry.position[0] + moved[0],
                        entry.position[1] + moved[1],
                        entry.position[2] + moved[2],
                    ),
                    quat_multiply(entry.rotation, marker.rotation),
                    not marker_set.always_active,
                ))
    for set_handle in world.marker_sets:
        marker_set = marker_sets.get(set_handle)
        if marker_set is None:
            layout.missing_marker_sets.append(set_handle)
            continue
        for marker in marker_set.markers:
            position = (
                marker.position[0] - origin[0], marker.position[1] - origin[1], marker.position[2],
            )
            _place(layout, PlacedMarker(
                marker, set_handle, None, position, marker.rotation, False,
            ))
    return layout


# --- ``72``: filling the sub-scene slots ---------------------------------------------------------------

FILL_NO_CLUSTER = "scene_not_in_cluster"     # the slot's scene entry has cluster id -1
FILL_NO_RECORD = "no_cluster_record"         # the cluster id has no record in the world's clusters
FILL_NO_ENTRIES = "no_scene_for_slot"        # every pick is used and the default group is empty
_GOLDEN = 0x9E3779B9


class FillRandom:
    """``72``: our own generator (not the game's): xorshift32 from a seed mixed with the cluster id.
    Small on purpose, so that another reader (the engine) can give the same picks."""

    def __init__(self, seed: int, cluster_id: int) -> None:
        state = (seed ^ ((cluster_id + 1) * _GOLDEN)) & 0xFFFFFFFF
        self.state = state or _GOLDEN

    def next(self) -> int:
        x = self.state
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        self.state = x
        return x

    def below(self, n: int) -> int:
        return self.next() % n

    def weighted(self, weights) -> int:
        """An index, each with the chance weight / total (weights below 0 count as 0). With a total
        of 0, every index is equally likely."""
        weights = [max(w, 0) for w in weights]
        total = sum(weights)
        if total == 0:
            return self.below(len(weights))
        r = self.below(total)
        for i, w in enumerate(weights):
            if r < w:
                return i
            r -= w
        raise AssertionError("unreachable")


@dataclass
class SubSceneFill:
    """``72``: one sub-scene slot and the scene placed in it (``scene`` None: empty, ``reason`` says why).

    ``position`` / ``rotation``: where the chosen scene's origin (its minimum corner) goes in the world:
    the slot marker composed with its scene entry. ``group``: the index of the group picked from, -1 for
    the default group. ``label``: the marker-set label switched on in the chosen scene, -1 for none."""

    slot: PlacedMarker
    cluster_id: int
    scene: int | None
    label: int
    group: int
    position: Vector
    rotation: Quaternion
    reason: str | None = None


def _pick_label(entry: SubSceneEntry, rng: FillRandom) -> int:
    if not entry.labels:
        return -1
    return entry.labels[rng.weighted([l.weight for l in entry.labels])].label


def _cluster_picks(cluster: SceneCluster, slots: int, conditions, rng: FillRandom) -> list[tuple[int, SubSceneEntry | None]]:
    """(group index, entry) for each slot of the cluster, in slot order."""
    picks: list[tuple[int, SubSceneEntry | None]] = []
    for g, group in enumerate(cluster.groups):
        if group.condition != -1 and group.condition not in conditions:
            continue
        left = list(group.entries)
        for _ in range(group.count):
            if not group.entries:
                break
            if not left:
                left = list(group.entries)
            picks.append((g, left.pop(rng.weighted([e.weight for e in left]))))
    picks = picks[:slots]
    while len(picks) < slots:
        entries = cluster.default.entries
        picks.append((-1, entries[rng.weighted([e.weight for e in entries])] if entries else None))
    for i in range(len(picks) - 1, 0, -1):  # Fisher-Yates: which slot gets which pick
        j = rng.below(i + 1)
        picks[i], picks[j] = picks[j], picks[i]
    return picks


def fill_sub_scenes(
    world: WorldFile, layout: WorldLayout, seed: int | None = None, conditions=(CONDITION_STORY_MODE,),
) -> list[SubSceneFill]:
    """``72``: a scene for each sub-scene slot of ``layout`` (from ``lay_out_world``), in slot order.

    Read from the data: which slots belong to which cluster (the slot's scene entry's ``cluster_id``),
    the groups, their conditions, how many slots each fills, the weights and the labels. Our own rule:
    the random source (``FillRandom``, seeded by ``seed``, else the world's stored seed), no entry
    picked twice by one group while others are left, the default group for every slot left over,
    and a shuffle that hands the picks to the slots. ``conditions``: the Condition handles that hold
    (story mode by default; ``MODE_CONDITIONS``). The same inputs always give the same fills."""
    if seed is None:
        seed = world.server.seed if world.server is not None else 0
    clusters = {c.cluster_id: c for c in world.server.clusters} if world.server is not None else {}
    conditions = set(conditions)
    by_cluster: dict[int, list[int]] = {}
    for i, slot in enumerate(layout.sub_scene_slots):
        if slot.scene is not None and slot.scene.cluster_id in clusters:
            by_cluster.setdefault(slot.scene.cluster_id, []).append(i)
    chosen: dict[int, tuple[int, SubSceneEntry | None, int]] = {}
    for cluster_id in sorted(by_cluster):
        rng = FillRandom(seed, cluster_id)
        slots = by_cluster[cluster_id]
        picks = _cluster_picks(clusters[cluster_id], len(slots), conditions, rng)
        for i, (group, entry) in zip(slots, picks):
            chosen[i] = (group, entry, _pick_label(entry, rng) if entry is not None else -1)
    fills = []
    for i, slot in enumerate(layout.sub_scene_slots):
        cluster_id = slot.scene.cluster_id if slot.scene is not None else -1
        group, entry, label = chosen.get(i, (-1, None, -1))
        reason = None
        if entry is None:
            reason = (FILL_NO_CLUSTER if cluster_id == -1 else
                      FILL_NO_RECORD if cluster_id not in clusters else FILL_NO_ENTRIES)
        fills.append(SubSceneFill(
            slot, cluster_id, None if entry is None else entry.scene, label, group,
            slot.position, slot.rotation, reason,
        ))
    return fills
