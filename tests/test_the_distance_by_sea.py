"""Days under sail between real ports, on the chart of the game's own water (2026-12-13)."""
import json

import pytest

from brain.sea_distance import _DIR, ice_open, port_position, sailing_days


def _days(a, b):
    return sailing_days(port_position(a), port_position(b))


# What the sea screen said soon after leaving. Longer than the truth is safe; shorter is not.
@pytest.mark.parametrize("a,b,said", [
    ("Baghdad", "Beirut", 42), ("Massawa", "Doha", 4), ("Basrah", "Baghdad", 1),
    ("Diu", "Dhofar", 2), ("Ceylon", "Diu", 2), ("Socotra", "Aden", 1), ("Lopburi", "Pegu", 4)])
def test_it_is_not_shorter_than_the_game_says(a, b, said):
    assert said * 0.97 <= _days(a, b) <= said * 2.5


def test_the_canals_are_closed():
    """`Go to City` does not use them, so neither may the distance."""
    assert _days("Suez", "Port Said") > 30
    assert _days("Panama", "Portobelo") > 30


def test_the_world_is_round():
    assert _days("Ohlone", "Edo") < 25                  # across the Pacific, over the chart's edge


def test_every_port_but_one_is_on_the_water():
    """Arviat lies under cloud: nobody has been there. The last two to be charted were on the south
    coast of Australia and on Tasmania (user, 2026-12-13)."""
    names = [p["name"] for p in
             json.loads((_DIR / "port_coordinates.json").read_text())["ports"].values()]
    with ice_open():                    # Barrow and Cambridge Bay lie in waters closed without it
        assert [n for n in names if _days("Karibib", n) is None] == ["Arviat"]
    assert _days("Port Pirie", "Hobart") < 5


def test_nubia_village_is_reached_up_the_nile_and_not_through_suez():
    from brain.canals import crossing
    from brain.sea_distance import village_position
    nubia = village_position("Nubia Village")
    for port in ("Cairo", "London"):
        assert crossing(port_position(port), nubia) is None
    assert sailing_days(port_position("Cairo"), nubia) < 4
