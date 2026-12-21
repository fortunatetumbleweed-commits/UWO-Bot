"""A fleet stopped in the tropics reads 0.0, not nothing (live 2026-12-18, off Tucano, San Juan)."""
import pathlib

import pytest

_FRAMES = pathlib.Path(__file__).resolve().parents[1] / "stage_suite" / "frames"


@pytest.mark.parametrize("name", ["sea_stopped_tropical_tucano", "sea_stopped_tropical_san_juan"])
def test_a_stopped_fleet_reads_zero(name):
    path = _FRAMES / f"{name}.png"
    if not path.exists():
        pytest.skip("captured frame not present")
    from PIL import Image

    from vision.sea_hud import read_speed
    assert read_speed(Image.open(path).convert("RGB"), locate=True) == 0.0
