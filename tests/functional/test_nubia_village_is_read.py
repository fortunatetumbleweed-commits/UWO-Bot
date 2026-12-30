"""The barter tab of Nubia Village, from the frames of 2026-12-29: it opened on the wrong page, and a
fork's handle read as a digit."""
from pathlib import Path

import pytest
from PIL import Image

FRAMES = Path(__file__).resolve().parents[1] / "stage_suite" / "frames"


def _frame(name):
    path = FRAMES / name
    if not path.exists():
        pytest.skip(f"{name} is not on this machine")
    return Image.open(path).convert("RGB")


@pytest.mark.parametrize("name", ["nubia_trade_list_silverware_166.png",
                                  "nubia_trade_list_silverware_166_b.png"])
def test_the_silverware_is_166_and_not_1166(name):
    from actions.village_check import parse_trade_list, trade_list_elements
    mastic = parse_trade_list(trade_list_elements(_frame(name)))[0]
    assert (mastic.good, mastic.obtain) == ("Mastic", 554)
    assert mastic.materials == {"Silverware": 166, "Coffee": 166, "Wine": 186}


def test_the_silverware_is_146_and_not_46():
    """2026-12-30: the first digit was lost, and a third of the Silverware was bought."""
    from actions.village_check import parse_trade_list, trade_list_elements
    mastic = parse_trade_list(trade_list_elements(_frame("nubia_trade_list_silverware_146.png")))[0]
    assert mastic.materials == {"Silverware": 146, "Coffee": 166, "Wine": 166}


@pytest.mark.parametrize("name, closeout", [("nubia_village_info_closeout.png", True),
                                            ("nubia_trade_list_silverware_166.png", False)])
def test_which_page_of_the_barter_tab_is_showing(name, closeout):
    from brain.activities.world_map import WorldMapActivity
    frame = _frame(name)
    assert WorldMapActivity(capture_fn=lambda: frame)._closeout_is_showing() is closeout
