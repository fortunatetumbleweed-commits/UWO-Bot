"""The building list is see-through: a building's sign behind it is not a row of the list."""
from pathlib import Path

import pytest
from PIL import Image

FRAME = Path(__file__).resolve().parents[1] / "stage_suite" / "frames" / "port_list_over_the_shipyard_sign.png"


@pytest.mark.skipif(not FRAME.exists(), reason="recorded frame not present")
def test_market_is_where_the_word_is_not_the_middle_of_the_shipyards_sign():
    """Edinburgh, 2026-12-19: five taps at y 573-575, the line between Market and Shipyard."""
    from actions.port_panel import _building_row
    from vision.ocr import read_building_menu

    rows = read_building_menu(Image.open(FRAME).convert("RGB"))

    _, y = _building_row(rows, "market")
    assert 526 <= y <= 556
