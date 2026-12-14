"""Standing on the world map at Pegu with no way off it (live 2026-12-12): a port's plate was drawn
behind Home, and the Home template has a dark background of its own."""
import types
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from actions.screen_exit import exit_current_screen, find_exit_icon

_SHAPES = Path(__file__).resolve().parents[1] / "vision" / "assets" / "chrome"


def _bar(*icons, behind=(219, 211, 206)):
    im = Image.new("RGB", (2400, 1080), behind)
    for name, at in icons:
        shape = Image.open(_SHAPES / f"{name}_shape.png").convert("L")
        im.paste((255, 255, 255), (at[0] - shape.width // 2, at[1] - shape.height // 2), shape)
    return im


def test_home_is_found_on_any_background():
    for behind in ((219, 211, 206), (20, 20, 20), (120, 100, 60)):
        x, y = find_exit_icon(_bar(("home", (2333, 47)), behind=behind), "home")
        assert abs(x - 2333) <= 1 and abs(y - 47) <= 1


def test_the_hamburger_is_not_home():
    im = _bar(behind=(60, 70, 50))
    for y in (27, 46, 65):
        ImageDraw.Draw(im).rectangle((2307, y, 2360, y + 7), fill="white")
    assert find_exit_icon(im, "home") is None


def test_leaving_taps_home_when_the_template_misses_it():
    nothing = types.SimpleNamespace(has_home=False, has_hamburger=False, has_back_arrow=False,
                                    positions={})
    with mock.patch("vision.chrome_detector.get_chrome_detector",
                    return_value=types.SimpleNamespace(detect=lambda _f: nothing)), \
            mock.patch("vision.omniparser.parse_fast_cached", return_value=[]), \
            mock.patch("actions.adb_actions.tap") as tap:
        assert exit_current_screen(_bar(("home", (2333, 47)), ("back_arrow", (169, 48)))).ok
    (x, y), _ = tap.call_args
    assert abs(x - 2333) <= 1 and abs(y - 47) <= 1

