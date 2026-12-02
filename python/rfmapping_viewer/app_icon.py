"""Locate the app artwork shipped in source, installed and frozen viewers."""

import sys
import sysconfig
from pathlib import Path


def app_icon_path() -> Path:
    filename = "rf-mapping-viewer-icon-1024.png"
    if getattr(sys, "frozen", False):
        resources = Path(sys.executable).parent.parent / "Resources"
        return resources / ("RFMappingViewer.ico" if sys.platform == "win32" else filename)
    path = Path(__file__).parent.parent / "assets" / filename
    if path.is_file():
        return path
    return Path(sysconfig.get_path("data")) / "share" / "rfmapping-viewer" / filename
