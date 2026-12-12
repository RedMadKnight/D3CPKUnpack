"""Weather files (``.wth``, group 47) as a weather view (stage 39).

A weather file is a ``WeatherDefinition``: wind (a world and a local velocity curve over the wind duration), the
weather intensity curve over the weather duration, the weather and fog particles, the ambient sound and skybox
actor, lightning (threshold, delay, light and effect group) and thunder (delay, sound), depth of field, two sets of
fog, shadow and sun parameters (when not raining and when raining), the blend speed between them, colour
correction textures, the weathers it may pick from at random, and its weather group (-1 in most files).

Curve node times are 0..1 of the duration the curve names. Wind nodes are per tick (per second beside). The sun
altitude and azimuth are stored in degrees (the game files hold 0 to 60 and 0 to 330).

The names are those of ``data/f62_layouts.tsv``; PS3 (an older revision) has no height fog and normal map factor
in both parameter sets, and what the table does not place stays in ``raw``. ``read_weather`` gives the document
the export writes as ``data/weather/<handle>.json`` beside the generic ``data/wth/<handle>.json``;
``write_weather`` builds the file from it alone (``fx_view``).
"""

from __future__ import annotations

from . import fx_view as V
from .effect_group import record_header_spec
from .fx_view import Curve, Field

__all__ = ["read_weather", "write_weather", "FORMAT", "FORMAT_VERSION", "SPEC"]

FORMAT = "d3sno-weather"
FORMAT_VERSION = 1


def _params(key: str, prefix: str) -> list:
    p = prefix + "."
    return [
        Field((key, "fogged"), p + "fIsFogged"),
        Field((key, "fog_colour"), p + "rgbaFogColor"),
        Field((key, "fog", "start"), p + "flFogStart"),
        Field((key, "fog", "end"), p + "flFogEnd"),
        Field((key, "height_fog", "start"), p + "flHeightFogStart"),
        Field((key, "height_fog", "end"), p + "flHeightFogEnd"),
        Field((key, "zoom_fog", "start"), p + "flZoomFogStart"),
        Field((key, "zoom_fog", "end"), p + "flZoomFogEnd"),
        Field((key, "shadow_colour"), p + "rgbaShadowColor"),
        Field((key, "ao_factor"), p + "flAOFactor"),
        Field((key, "ao_shadow_factor"), p + "flAOShadowFactor"),
        Field((key, "normal_map_factor"), p + "flNormalMapFactor"),
        Field((key, "sun", "light_scene"), p + "snoSunLightScene"),
        Field((key, "sun", "light_actor"), p + "snoSunLightActor"),
        Field((key, "sun", "altitude"), p + "flSunAltitude", "degrees"),
        Field((key, "sun", "azimuth"), p + "flSunAzimuth", "degrees"),
        Field((key, "player_light", "scene"), p + "snoPlayerLightScene"),
        Field((key, "player_light", "actor"), p + "snoPlayerLightActor"),
        Field((key, "local_player_head_light"), p + "snoLocalPlayerHeadLight"),
    ]


SPEC = (
    *record_header_spec(),
    Field(("flags",), "dwFlags"),
    Field(("wind", "duration"), "dwWindDuration"),
    Curve(("wind", "world"), "pathWind", "life", of="wind.duration"),
    Curve(("wind", "local"), "pathWindLocal", "life", of="wind.duration"),
    Field(("weather", "duration"), "dwWeatherDuration"),
    Curve(("weather", "intensity"), "pathWeatherIntensity", "life", "scale", of="weather.duration"),
    Field(("particles", "weather"), "snoWeatherParticle"),
    Field(("particles", "fog"), "snoFogParticle"),
    Field(("sound",), "snoSound"),
    Field(("skybox_actor",), "snoSkyboxActor"),
    Field(("lightning", "threshold"), "flLightningThreshold"),
    Field(("lightning", "delay", "min"), "dwLightningDelayMin"),
    Field(("lightning", "delay", "delta"), "dwLightningDelayDelta"),
    Field(("lightning", "light"), "snoLightning"),
    Field(("lightning", "effect_group"), "snoLightningEffectGroup"),
    Field(("thunder", "delay_max"), "dwThunderDelayMax"),
    Field(("thunder", "sound"), "snoThunder"),
    Field(("depth_of_field", "near"), "flDepthOfFieldNear"),
    Field(("depth_of_field", "far"), "flDepthOfFieldFar"),
    Field(("depth_of_field", "max"), "flDepthOfFieldMax"),
    *_params("not_raining", "tParamsNotRaining"),
    *_params("when_raining", "tParamsWhenRaining"),
    Field(("blend_approach_speed",), "flBlendApproachSpeed"),
    Field(("colour_correction", "saturation_vignette"), "tColorCorrection.snoTexSaturationVignette"),
    Field(("colour_correction", "correction_a"), "tColorCorrection.snoTexCorrectionA"),
    Field(("colour_correction", "correction_b"), "tColorCorrection.snoTexCorrectionB"),
    Field(("colour_correction", "retro"), "tColorCorrection.fRetro"),
    Field(("random_weathers",), "arRandomWeatherSNOs"),
    Field(("weather_group",), "eWeatherGroup"),
    Field(("padding",), "dwPadding"),
)


def read_weather(data: bytes, build: str | None = None, names=None) -> dict:
    """The weather view of one ``.wth`` file (``names``: see ``effect_group.read_effect_group``)."""
    return V.read_view(data, "wth", build, SPEC, FORMAT, FORMAT_VERSION, names)


def write_weather(view: dict) -> bytes:
    """The ``.wth`` file of a weather view (edited or not), from the view alone."""
    return V.write_view(view, "wth", SPEC, FORMAT)
