"""An open port list that was read as the bare map and opened again and again (live 2026-12-17)."""
from pathlib import Path

import pytest
from PIL import Image

from brain import world_map_context
from vision.region_detectors.destination_rail import detect_destination_rail

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"


@pytest.mark.parametrize("name", ["port_list_over_snow", "port_list_without_its_x"])
def test_it_is_seen(name):
    path = _FRAMES / f"{name}.png"
    if not path.exists():
        pytest.skip("no captured frame")
    frame = Image.open(path).convert("RGB")
    rail = detect_destination_rail(frame)
    assert rail is not None and rail.typed_query == ""
    assert rail.close_x == pytest.approx((641, 143), abs=6)
    assert world_map_context.classify(frame) == world_map_context.DESTINATION_LIST
