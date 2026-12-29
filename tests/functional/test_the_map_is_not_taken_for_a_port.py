"""The world map is named as the world map, whatever part of the world it shows.

Live 2026-12-29: the map zoomed out over Arabia came back as `port_overworld`, over 0.9, on 17
frames, and the bot asked to open a map it was already looking at. The Baltic did it on the 21st.
"""
from pathlib import Path

import pytest
from PIL import Image

from vision.family_classifier import _MODEL_PATH, _reset_for_test, classify_family

FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"


@pytest.mark.parametrize("name, family", [
    ("map_over_arabia.png", "world_map"),
    ("map_over_the_baltic.png", "world_map"),
    ("port_edinburgh_overworld.png", "port_overworld"),
])
def test_the_screen_is_named(name, family):
    path = FRAMES / name
    if not path.exists() or not _MODEL_PATH.exists():
        pytest.skip("needs the captured frame and the trained model")
    _reset_for_test()
    verdict = classify_family(Image.open(path).convert("RGB"))
    assert (verdict.family, verdict.confidence >= 0.7) == (family, True), verdict
