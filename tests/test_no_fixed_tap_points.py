"""A tap goes where an element WAS FOUND, never where one was remembered. Enforced.

Screenshots and `adb input tap` both work in on-screen coordinates, at ROTATION_90 and at
ROTATION_270 alike, so a control found on the frame is tapped correctly whatever way the phone
is held. What the rotation moves is the camera-notch margin, ~110px, from one side to the other
— and with it every FIXED coordinate. The orientation guard (`ensure_canonical_orientation`)
exists only to protect those; once none are left, the bot has no reason to know the rotation
(user, 2026-12-09: *"the layout and UI components do not change … recognize the components
instead of relying on fixed positions"*).

A RATCHET, like the layering test: `KNOWN` lists the fixed taps that remain, and

  * a fixed tap NOT in `KNOWN` fails — no new ones;
  * an entry in `KNOWN` that is no longer in the code fails too — delete it, so the list only
    ever shrinks.

What counts as fixed: a tap/swipe whose first argument is a NUMBER, or a starred CONSTANT
(`tap(*MINIMAP_PORT_MAP_COORD)`, `tap(*MARKET_COORDS["purchase"])`). A tap on a name computed
from this frame (`tap(*pos)`, `ui.tap_at(cx, cy, …)`) is what the rule asks for.
"""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCANNED = ("actions", "brain", "vision")
TAP_CALLS = {"tap", "_tap", "tap_at", "_tap_at", "tap_fn", "swipe", "adb_swipe", "long_press",
             "press_and_hold"}
_CONST = re.compile(r"^_?[A-Z][A-Z0-9_]*$")

# (file, call) — the call as written, so a moved line does not break the entry.
# Stage 2/3 of the rotation work (docs/no_fixed_positions.md) empties these.
KNOWN = {
    # Sea steering: found once at startup is the plan (navigation may not parse per tick).
    ("actions/sea_actions.py", "tap(*RUDDER_TOGGLE_XY)"),
    # Swipes in the middle of a list: a 110px shift still lands inside the list.
    ("actions/route_execution.py", "swipe(1200, 880, 1200, 320, 500)"),
    ("actions/market_actions.py", "adb_swipe(1200, 700, 1200, 300, duration_ms=400)"),
}


def _name(func) -> str:
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _root_name(node) -> str:
    while isinstance(node, (ast.Subscript, ast.Attribute)):
        node = node.value
    return getattr(node, "id", "")


def _is_fixed(call: ast.Call) -> bool:
    if not call.args:
        return False
    a = call.args[0]
    if isinstance(a, ast.Constant) and isinstance(a.value, (int, float)):
        return True
    if isinstance(a, ast.Starred):
        return bool(_CONST.match(_root_name(a.value)))
    return False


def fixed_taps():
    out = set()
    for pkg in SCANNED:
        for p in sorted((ROOT / pkg).rglob("*.py")):
            src = p.read_text()
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Call) and _name(node.func) in TAP_CALLS \
                        and _is_fixed(node):
                    call = ast.get_source_segment(src, node) or ""
                    call = call.split(".")[-1] if "(" not in call.split(".")[-1] else call
                    call = re.sub(r"^[\w.]*?\b(" + "|".join(TAP_CALLS) + r")\(", r"\1(", call)
                    out.add((p.relative_to(ROOT).as_posix(), re.sub(r"\s+", " ", call)))
    return out


def test_no_new_fixed_tap_points():
    new = fixed_taps() - KNOWN
    assert not new, ("tap(s) at a fixed point — find the element on the frame instead:\n  "
                     + "\n  ".join(f"{f}: {c}" for f, c in sorted(new)))


def test_the_known_list_only_shrinks():
    gone = KNOWN - fixed_taps()
    assert not gone, ("no longer in the code — delete from KNOWN:\n  "
                      + "\n  ".join(f"{f}: {c}" for f, c in sorted(gone)))


def test_the_scan_sees_a_fixed_tap():
    tree = ast.parse("tap(2300, 45)\ntap(*HOME_XY)\ntap(*MARKET_COORDS['purchase'])\n"
                     "tap(*pos)\nui.tap_at(cx, cy, why='found')")
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _name(n.func) in TAP_CALLS]
    assert [_is_fixed(c) for c in calls] == [True, True, True, False, False]
