"""Readers and tools for CPK archives and SNO asset files."""

from .binary import FormatError, Pair

__all__ = ["FormatError", "Pair"]
__version__ = "0.26.0"
STAGE = 26  # description files up to 63_export_anim_sets.md (with 17_x360.md)
