"""Keep destroyed Tk objects out of later background-worker collections."""

import gc
import sys
from pathlib import Path

import pytest

# Optional utilities live outside the distributable viewer package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture(autouse=True)
def collect_destroyed_tk_objects():
    yield
    # Tk variables can retain cycles after a window is destroyed. Finalize them
    # on the test's main thread before another test starts a cache/reload worker.
    gc.collect()
