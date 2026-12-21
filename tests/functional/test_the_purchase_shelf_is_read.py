"""The number on a Purchase tile is the shelf's stock, whatever its colour (live 2026-12-18, Kochi)."""
import pathlib

import pytest

_FRAME = (pathlib.Path(__file__).resolve().parents[1] / "stage_suite" / "frames"
          / "kochi_purchase_red_stock.png")


def test_a_red_number_is_stock():
    if not _FRAME.exists():
        pytest.skip("captured frame not present")
    from PIL import Image

    from vision.market_reader import read_market_page_omni
    goods = {g.name: g for g in read_market_page_omni(Image.open(_FRAME).convert("RGB"),
                                                      tab="purchase", claude_fallback=False)}
    assert goods["Indigo"].available_qty == 152
    assert goods["Musk"].available_qty == 62
