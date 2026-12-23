"""ATLAS memory provider — bridge module for Hermes plugin discovery.

Hermes memory discovery loads plugins/memory/<name>/; the user-installed
name here is 'atlas' ($HERMES_HOME/plugins/atlas → this directory).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from atlas_memory import AtlasMemoryProvider, register, register_memory_provider  # noqa: F401
