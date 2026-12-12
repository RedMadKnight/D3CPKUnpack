"""Observer files (``.obs``, group 26) as a camera view (stage 37).

An ``.obs`` file is one ``ObserverDefinition``: a camera. The gameplay cameras (``observer``, ``consoleObserver``,
``wide``, ``zoom`` ...) are chosen by the game; menu viewports name theirs in the UI (``ATT_OBSERVER``), and scripts
switch to one with ``SetCameraObserver("<name>")``.

Switch files are 168 bytes. Xbox 360 files (164) have no ``flOrthographicHeight``, so every field from ``aFOV`` on
sits 4 bytes earlier. PS3 files (160) have no ``flOrthographicHeight`` and no ``wdMicrophonePanningDistance``:
fields up to ``wdMicrophoneXYOffset`` sit 4 bytes earlier, the rest 8 bytes earlier. File versions are 53 PS3,
56 Xbox 360, 58 Switch.

Switch file offsets (``FIELDS`` holds them; angles are radians):

====== ======= ===================================== ==================================================
0x1C   i32     fOrthographic                         1 for an orthographic camera
0x20   f32     flOrthographicHeight                  view height in world units (Switch only)
0x24   f32     aFOV                                  vertical field of view
0x28   f32     flZFar / 0x2C flZNear                 clip planes
0x30   f32     wdMaxVelForward
0x34   f32     aYaw / 0x38 aPitch / 0x3C flDist      direction and distance to the look-at point
0x40   3 f32   wvCameraOffsetVector                  flDist * (cos p sin y, cos p cos y, sin p)
0x4C   3 f32   wvLookAtOffsetVector                  look-at point from the followed actor
0x58   f32     wdMicrophoneHeight / 0x5C XYOffset / 0x60 PanningDistance (not PS3)
0x64   f32     flRolloffFactor / 0x68 flDopplerFactor
0x6C   f32     flMinSpeed / 0x70 flMaxSpeed / 0x74 flSpringMagnitude / 0x78 flSpringStiffness
0x7C   f32     flZoomSpeed
0x80   f32     flOrbitSLerpScalar / 0x84 flOrbitTransitionExponentialScalar / 0x88 flOrbitTransitionDuration
0x8C   3 f32   wvOrbitOffsetCenterForAngleLimiting
0x98   f32     flOrbitMaxAngleFromOffsetCenter
0x9C   3 f32   vConsoleCameraShakeScalar             multiplies a camera shake per axis on console
====== ======= ===================================== ==================================================

``read_observer`` gives the document the export writes as ``data/observer/<handle>.json``, beside the generic
``data/obs/<handle>.json``. ``camera_offset_derived`` is the offset computed from yaw, pitch and distance, and
``camera_offset_matches`` says whether the stored vector equals it (it does in all but two files per build).
"""

from __future__ import annotations

import math

from .binary import ByteView, FormatError, build_order
from .sno import parse_header, resolve_build

__all__ = ["read_observer", "import_observer", "field_offsets", "FORMAT", "FORMAT_VERSION", "FILE_SIZE",
           "FIELDS"]

FORMAT = "d3sno-observer"
FORMAT_VERSION = 1
FILE_SIZE = {"switch": 0xA8, "x360": 0xA4, "ps3": 0xA0}
# view key -> (Switch file offset, number of floats; 0 for the i32 flag)
FIELDS = {
    "orthographic": (0x1C, 0),
    "orthographic_height": (0x20, 1),
    "fov": (0x24, 1),
    "z_far": (0x28, 1),
    "z_near": (0x2C, 1),
    "max_velocity_forward": (0x30, 1),
    "yaw": (0x34, 1),
    "pitch": (0x38, 1),
    "distance": (0x3C, 1),
    "camera_offset": (0x40, 3),
    "look_at_offset": (0x4C, 3),
    "microphone_height": (0x58, 1),
    "microphone_xy_offset": (0x5C, 1),
    "microphone_panning_distance": (0x60, 1),
    "rolloff_factor": (0x64, 1),
    "doppler_factor": (0x68, 1),
    "min_speed": (0x6C, 1),
    "max_speed": (0x70, 1),
    "spring_magnitude": (0x74, 1),
    "spring_stiffness": (0x78, 1),
    "zoom_speed": (0x7C, 1),
    "orbit_slerp_scalar": (0x80, 1),
    "orbit_transition_exponential_scalar": (0x84, 1),
    "orbit_transition_duration": (0x88, 1),
    "orbit_offset_center": (0x8C, 3),
    "orbit_max_angle": (0x98, 1),
    "console_shake_scalar": (0x9C, 3),
}
_ANGLES = ("fov", "yaw", "pitch", "orbit_max_angle")
_MATCH = 1e-3  # relative tolerance of the derived camera offset


def field_offsets(build: str) -> dict[str, int]:
    """The file offset of every field a build has (fields a build lacks are left out)."""
    out = {}
    for key, (offset, _count) in FIELDS.items():
        if build == "switch" or offset < 0x20:
            out[key] = offset
        elif key == "orthographic_height" or (build == "ps3" and key == "microphone_panning_distance"):
            continue
        elif build == "ps3" and offset > 0x60:
            out[key] = offset - 8
        else:
            out[key] = offset - 4
    return out


def _round(value: float) -> float:
    from .export import plain

    return plain(value)


def read_observer(data: bytes, build: str | None = None) -> dict:
    """The camera view of one ``.obs`` file."""
    header = parse_header(data, build)
    resolved = resolve_build("obs", header, build)
    size = FILE_SIZE[resolved]
    if len(data) < size:
        raise FormatError(f".obs of {len(data)} bytes, expected {size}", 0)
    view = ByteView(data, build_order(resolved))
    values = {}
    for key, offset in field_offsets(resolved).items():
        count = FIELDS[key][1]
        if count == 0:
            values[key] = view.i32(offset, key)
        elif count == 1:
            values[key] = view.f32(offset, key)
        else:
            values[key] = list(view.f32s(offset, count, key))
    yaw, pitch, dist = values["yaw"], values["pitch"], values["distance"]
    derived = [dist * math.cos(pitch) * math.sin(yaw), dist * math.cos(pitch) * math.cos(yaw),
               dist * math.sin(pitch)]
    scale = max(1.0, abs(dist))
    matches = all(abs(a - b) <= _MATCH * scale for a, b in zip(values["camera_offset"], derived))
    document = {"format": FORMAT, "version": FORMAT_VERSION, "build": resolved, "handle": header.handle,
                "orthographic": bool(values.pop("orthographic"))}
    for key, value in values.items():
        if key in _ANGLES:
            document[key] = {"radians": _round(value), "degrees": _round(math.degrees(value))}
        elif isinstance(value, list):
            document[key] = [_round(v) for v in value]
        else:
            document[key] = _round(value)
        if key == "camera_offset":
            document["camera_offset_derived"] = [_round(v) for v in derived]
            document["camera_offset_matches"] = matches
    return document


def import_observer(template: bytes, edited: dict, build: str | None = None) -> tuple[bytes, list[dict]]:
    """The ``.obs`` file of an edited camera view, written onto ``template`` (the stored file): only changed
    fields are written; degrees are used when only they changed. ``camera_offset_derived`` and
    ``camera_offset_matches`` are derived and not written. Returns the bytes and the changed view keys."""
    from .view_import import Writer, ViewRefused, check_view, normal, number, pick, wrap_format_error

    old = normal(wrap_format_error(lambda: read_observer(template, build)))
    check_view(edited, old)
    out = Writer(template, build_order(old["build"]))
    for key, offset in field_offsets(old["build"]).items():
        if key not in edited or edited[key] == old[key]:
            continue
        count = FIELDS[key][1]
        new = edited[key]
        if count == 0:
            if not isinstance(new, bool):
                raise ViewRefused(f"{key}: expected true or false")
            out.put(key, offset, "i", int(new), old[key], new)
        elif key in _ANGLES:
            radians = pick(edited, old, key, "radians", "degrees", math.radians)
            if radians is not None:
                out.put(key, offset, "f", radians, old[key], new)
        elif count == 1:
            out.put(key, offset, "f", number(new, key), old[key], new)
        else:
            if not isinstance(new, list) or len(new) != count:
                raise ViewRefused(f"{key}: expected {count} numbers")
            out.put(key, offset, "f", [number(v, key) for v in new], old[key], new)
    return out.result()
