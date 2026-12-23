"""Memory-provider bridge: expose AtlasMemoryProvider to plugin discovery."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from atlas_memory import AtlasMemoryProvider, register, register_memory_provider  # noqa: F401
