"""Lights (``.lit``, group 23) as a light view (stage 39).

A light file is a ``LightDefinition``: its type (``LightType``: directional, point, spotlight, cylindrical, point
linear), flags (``LIGHT_DEF_INFINITE_DURATION_BIT`` ...), the actor types it ignores, a projected texture, its
duration in ticks, a priority, the player distance past which it is not drawn, and two states, A and B, of thirteen
curves each: inner radius, radius, three attenuation terms, hotspot and falloff angles, ambient colour and
intensity, colour and intensity, specular colour and intensity. Each curve's node time is 0..1 of the duration
(74 of the 45,513 Switch light nodes, 24 PS3 and 54 Xbox 360, have a time outside 0..1).

The names are those of ``data/f62_layouts.tsv``; PS3 (an older revision) places some words elsewhere, and what the
table does not place stays in ``raw``. ``read_light`` gives the document the export writes as
``data/light/<handle>.json`` beside the generic ``data/lit/<handle>.json``; ``write_light`` builds the file from it
alone (``fx_view``).
"""

from __future__ import annotations

from . import fx_view as V
from .effect_group import record_header_spec
from .fx_view import Curve, Field

__all__ = ["read_light", "write_light", "FORMAT", "FORMAT_VERSION", "SPEC", "STATE_CURVES"]

FORMAT = "d3sno-light"
FORMAT_VERSION = 1
# view key, leaf after ``tState<X>.``, unit of a number node
STATE_CURVES = (
    ("inner_radius", "pathInnerRadius", "world units"),
    ("radius", "pathRadius", "world units"),
    (("attenuation", 0), "pathAttenuation[0]", "number"),
    (("attenuation", 1), "pathAttenuation[1]", "number"),
    (("attenuation", 2), "pathAttenuation[2]", "number"),
    ("hotspot", "pathHotspot", "radians"),
    ("falloff", "pathFalloff", "radians"),
    ("ambient_colour", "pathAmbientColor", "rgba"),
    ("ambient_intensity", "pathAmbientIntensity", "scale"),
    ("colour", "pathColor", "rgba"),
    ("intensity", "pathIntensity", "scale"),
    ("specular_colour", "pathSpecularColor", "rgba"),
    ("specular_intensity", "pathSpecularIntensity", "scale"),
)


def _states() -> list:
    out = []
    for state in ("A", "B"):
        for key, leaf, unit in STATE_CURVES:
            key = key if isinstance(key, tuple) else (key,)
            out.append(Curve(("states", state.lower()) + key, f"tState{state}.{leaf}", "life", unit, "duration"))
    return out


SPEC = (
    *record_header_spec(),
    Field(("type",), "eType"),
    Field(("flags",), "dwFlags"),
    Field(("ignore_actor_types",), "dwIgnoreActorTypeFlags"),
    Field(("projected_texture", "texture"), "tMatTexProjected.snoTex"),
    Field(("projected_texture", "animation_bytes"), "tMatTexProjected.pTexAnimCompParams"),
    Field(("projected_texture", "padding"), "tMatTexProjected.dwPad"),
    Field(("duration",), "nSystemDuration"),
    Field(("priority",), "nPriority"),
    Field(("max_player_distance",), "flMaxPlayerDist"),
    *_states(),
)


def read_light(data: bytes, build: str | None = None, names=None) -> dict:
    """The light view of one ``.lit`` file (``names``: see ``effect_group.read_effect_group``)."""
    return V.read_view(data, "lit", build, SPEC, FORMAT, FORMAT_VERSION, names)


def write_light(view: dict) -> bytes:
    """The ``.lit`` file of a light view (edited or not), from the view alone."""
    return V.write_view(view, "lit", SPEC, FORMAT)
