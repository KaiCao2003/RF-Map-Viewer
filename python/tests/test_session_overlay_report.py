import json
from pathlib import Path
import runpy

import pytest


def test_overlay_destinations_and_aliases(tmp_path):
    render = runpy.run_path(str(Path(__file__).resolve().parents[1] / "script/render_session_overlay.py"))["render_report"]
    source = tmp_path / "overlay.json"
    original = json.dumps({"meta": {"session": "example", "unit_id": 1}})
    source.write_text(original, encoding="utf-8")
    alias = tmp_path / "link.html"
    alias.hardlink_to(source)
    for target in (source, alias):
        with pytest.raises(ValueError, match="different"):
            render(source, target)
    target = tmp_path / "report.html"
    render(source, target)
    assert source.read_text(encoding="utf-8") == original
    assert alias.samefile(source)
    assert "<title>example · unit 1 overlay</title>" in target.read_text(encoding="utf-8")
