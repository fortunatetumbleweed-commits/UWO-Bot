"""The harbour's Supply page, London, 2026-12-30: 433 of each aboard, then the Trade ratio's 811."""
from pathlib import Path

import pytest
from PIL import Image

FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"


def _page(name):
    from vision.omniparser import parse_fast_cached
    from vision.region_detectors.supply_page import read_supply_page
    path = FRAMES / name
    if not path.exists():
        pytest.skip(f"{name} is not on this machine")
    frame = Image.open(path).convert("RGB")
    return read_supply_page(frame, list(parse_fast_cached(frame)))


@pytest.mark.parametrize("name, lit, water, food, over", [
    ("harbor_supply_custom.png", "custom", (433, 433), (432, 432), False),
    ("harbor_supply_trade.png", "trade", (433, 811), (432, 810), False),
    ("harbor_supply_overload.png", "custom", (811, 433), (810, 432), True),
    ("harbor_supply_sold.png", "custom", (433, 433), (432, 432), False),
])
def test_the_ratio_and_what_it_loads(name, lit, water, food, over):
    page = _page(name)
    assert (page.lit, page.water, page.food, page.overloaded) == (lit, water, food, over)
    assert (page.capacity, page.goods) == (5401, 1)
    assert page.sell_overload is not None


def test_another_page_is_not_this_one():
    assert _page("nubia_trade_list_silverware_146.png") is None
