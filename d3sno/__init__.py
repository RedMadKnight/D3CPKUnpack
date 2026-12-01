"""Readers and tools for CPK archives and SNO asset files."""

from .binary import FormatError, Pair

__all__ = ["FormatError", "Pair"]
__version__ = "0.27.1"
STAGE = 27  # description files up to 65_corrections40.md (with 17_x360.md)
