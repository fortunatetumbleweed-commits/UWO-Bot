"""Ceuta, live 2026-12-17: Seville holds 102,902, and what Ceuta's name leaves of it reads as three
digits. The number is marked as covered there, and one level closer it is whole and fine."""
from pathlib import Path

import pytest
from PIL import Image

from vision.region_detectors.investment_plates import FINE, LOW, read_plates

_FRAMES = Path(__file__).resolve().parents[1] / "stage_suite/frames"


def _plates(name, at):
    path = _FRAMES / name
    if not path.exists():
        pytest.skip("no captured frame")
    found = read_plates(Image.open(path).convert("RGB"))
    return [(p.verdict, p.whole) for p in found
            if abs(p.centre[0] - at[0]) < 20 and abs(p.centre[1] - at[1]) < 20]


def test_seville_reads_low_from_afar_and_is_marked_as_covered():
    assert _plates("map_seville_under_ceutas_name.png", (1114, 501)) == [(LOW, False)]


def test_close_up_it_is_fine():
    assert _plates("map_seville_close_up.png", (1049, 442)) == [(FINE, True)]


def test_casablancas_red_4_is_in_full_view():
    assert _plates("map_seville_under_ceutas_name.png", (1066, 681)) == [(LOW, True)]
