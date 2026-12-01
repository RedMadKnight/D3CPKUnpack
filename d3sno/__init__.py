"""Readers and tools for CPK archives and SNO asset files."""

from .binary import FormatError, Pair

__all__ = ["FormatError", "Pair"]
__version__ = "0.30.0"
STAGE = 30  # description files up to 68_export_hardpoints.md (with 17_x360.md)
