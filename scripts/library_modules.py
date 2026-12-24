"""The library's own scripts as modules: they sit in action folders, in no importable package."""

import importlib.util
from pathlib import Path

LIBRARY_ROOT = Path(__file__).resolve().parent.parent


def load_module(path):
    """The module at a path from the library's root."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, LIBRARY_ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
