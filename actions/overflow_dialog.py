"""The 'Insufficient Empty Space' overflow flow — read it, decide, clear it.

When a barter Exchange yields more than the hold can take, the game holds the output
PENDING in an overflow dialog and warns that "Unreceived trade goods will be discarded".
Dismissing it LOSES those goods. Freeing space lets them auto-receive incrementally
(observed live: 143 → 131 → 100 → 0 as three discards landed), and Receive closes it.

The awkward part is that the cargo tiles are icons with a quantity badge and no name —
OmniParser reports "226" and nothing else, so the bot cannot tell water from the barter
output by looking. The Discard Goods dialog DOES name the item, and it has a Cancel. So
the flow here is probe-then-decide: tap a tile, read what it actually is, and either
discard an exact quantity or back out untouched. No icon recognition, no guessing from
quantity, and nothing irreversible until the name has been read.

Safety, in order of importance:
  1. **Never dismiss the dialog with goods still pending** — that discards them.
  2. **Never drop water/food below the leg's reserve** — brain.jettison_planner owns that
     rule; this module only supplies it with what is actually aboard.
  3. **Never dump the barter output** we just came to collect.
  4. **Never dump MATERIALS that can still fund a round** — see THE LAST ROUND below.
  5. The Discard dialog defaults to ALL — always set the quantity explicitly.

THE LAST ROUND (user, 2026-09-04). Leftover materials are the best thing to dump, but only
once no further round can use them: dumping them earlier spends a whole round's product to
save a few units of space. Dumping mid-session could be made to pay, but it is much more
complicated, so it is deliberately not attempted — the rule is the last round or nothing.

  * NOT the last round -> materials are protected exactly like the output good.
  * The last round     -> they go first, ahead of spare supply, a whole stack at a time, and
    ONLY UNTIL NOTHING IS PENDING (user, 2026-12-14: "all the cookies are already loaded,
    there is no need to continue to check. It can simply receive"). See `nothing_waits`.

`last_round_reason` names the three ways a round is known to be the last. Any one of them
is enough, and each is read from this dialog plus the round count:

  1. **the overflow exceeds every material aboard** — even dumping the lot cannot clear it,
     so there is nothing left to hold back for;
  2. **a material is down to almost nothing** — below MIN_VIABLE_MATERIAL, so not even a
     minimum-size exchange can use it;
  3. **the day's last round has been played** — as many as the village allows, at most seven.

READ THE CARGO TILES, NEVER THE PANEL BEHIND. At frame 15 the Trade Material panel still
reads 182/170 Avocado and 201/170 Cassava, both GREEN, while the cargo holds 12 and 31 —
exactly 170 less, one round's consumption. The panel is a background window that has not
refreshed, so trusting it would report a funded round that does not exist.

Both halves matter. This module previously offered materials as dump candidates on EVERY
round, so a mid-barter overflow could throw away the inputs for every remaining round; that
became far more likely when plan_barter_rounds started planning deliberately into overflow.

All geometry is derived from detected elements (see actions/ui), because this dialog
moves with the camera-cutout offset like everything else.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple

from loguru import logger
from utils.digits import SEPARATORS as _SEP

_INT_RE = re.compile(r"^\d[\d,.\']*$")
_PAIR_RE = re.compile(r"^\s*(\d[\d,.\']*)\s*/\s*(\d[\d,.\']*)")
_USED_CAP_RE = re.compile(r"(\d[\d,.\']*)\s*/\s*(\d[\d,.\']*)\s*\((\d+)%\)")

OVERFLOW_TITLE = "insufficient empty space"
DISCARD_TITLE = "discard goods"


def _int(s: str) -> Optional[int]:
    s = (s or "").strip().translate(_SEP)
    return int(s) if s.isdigit() else None


def _label(e) -> str:
    return (getattr(e, "label", "") or "").strip()


@dataclass
class CargoTile:
    """One tappable tile in the dialog's Cargo row — quantity is all it shows."""
    qty: int
    element: object = None

    @property
    def pos(self) -> Optional[Tuple[int, int]]:
        e = self.element
        return (e.cx, e.cy) if e is not None else None


@dataclass
class OverflowState:
    pending: Optional[int] = None            # units waiting to be received
    cargo_used: Optional[int] = None
    cargo_capacity: Optional[int] = None
    tiles: List[CargoTile] = field(default_factory=list)
    receive: object = None                   # the Receive button element

    @property
    def free_space(self) -> Optional[int]:
        if self.cargo_used is None or self.cargo_capacity is None:
            return None
        return max(0, self.cargo_capacity - self.cargo_used)


@dataclass
class DiscardState:
    name: Optional[str] = None               # what the tile actually IS
    selected: Optional[int] = None           # quantity currently set (defaults to ALL)
    held: Optional[int] = None
    qty_field: object = None                 # tap to open the keypad
    ok: object = None
    cancel: object = None


def nothing_waits(state: Optional[OverflowState]) -> bool:
    """Is every unit of the output aboard? False when the card could not be read.

    FREE SPACE IS THE WITNESS, NOT THE ZERO. The pending tile's `0` is never proposed as text
    (live 2026-12-13 at Svear, frame 119: pending reads None with the card plainly showing 0),
    so a missing number cannot mean "cleared" by itself. The hold's own readout can: the game
    hands pending units over as fast as room appears, so a hold with room left has none
    waiting. There it read 4,894/5,373."""
    if state is None:
        return False
    return state.pending == 0 or bool(state.free_space)


def is_overflow_dialog(elements) -> bool:
    return any(OVERFLOW_TITLE in _label(e).lower() for e in elements or [])


def is_discard_dialog(elements) -> bool:
    return any(DISCARD_TITLE in _label(e).lower() for e in elements or [])


def _header(elements, text: str):
    text = text.lower()
    for e in elements or []:
        if _label(e).lower().startswith(text):
            return e
    return None


def _dialog_span(elements, headers) -> Optional[tuple]:
    """The dialog's left and right edges in x, measured — never assumed.

    WHAT THE DIALOG COVERS CANNOT BE DETECTED; ONLY THE GUTTERS BESIDE IT CAN. So every
    element that does not belong to this card comes from the screen behind it, showing past
    one edge or the other — and a dialog is CENTRED (`docs/dialogs_are_windows.md`), which
    makes the two edges one fact. The section headers sit at the dialog's inner left margin
    and the TITLE is centred in it, so mirroring the first about the second gives both.

    This is the bug that made it worth measuring. `read_overflow` filtered candidate tiles by
    Y alone, so the Barter screen's Trade Count chip at x[399,506] — 150px clear of the
    dialog's edge at 559 — was collected as a cargo tile. Probing it tapped OUTSIDE the
    dialog, which DISMISSED it, and every action afterwards ran against a screen that no
    longer had one: the discards read nothing and logged "cancelling" with no dialog to
    cancel, and Receive tapped a remembered coordinate on bare screen. Live 2026-09-10 at San
    Village, five overflows, 235 units of Bambara Groundnut lost.
    """
    title = next((e for e in elements or []
                  if OVERFLOW_TITLE in _label(e).lower()), None)
    lefts = [h.x1 for h in headers if h is not None]
    if title is None or not lefts:
        return None                       # nothing to measure from — do not invent an edge
    left = min(lefts)
    centre = (title.x1 + title.x2) / 2.0
    if centre <= left:
        return None                       # the title is not where a centred title can be
    return left, centre + (centre - left)


def _reading_order(tiles) -> list:
    """Top row first, left to right. A row is what OVERLAPS in y, not what shares a y1: the
    parser puts tiles of one row a pixel or two apart (see `clear_overflow`)."""
    rows: list = []
    for e in sorted(tiles, key=lambda e: e.y1):
        if rows and e.y1 < (rows[-1][0].y1 + rows[-1][0].y2) / 2.0:
            rows[-1].append(e)
        else:
            rows.append([e])
    return [e for row in rows for e in sorted(row, key=lambda e: e.x1)]


def read_overflow(elements) -> Optional[OverflowState]:
    """Parse the overflow dialog. Sections are located by their HEADERS, and the tiles
    by which header they sit under — the dialog's absolute position is never assumed."""
    if not is_overflow_dialog(elements):
        return None
    st = OverflowState()

    numeric = [e for e in elements
               if getattr(e, "element_type", "") == "button" and _INT_RE.match(_label(e))]

    pending_hdr = _header(elements, "received trade")
    cargo_hdr = _header(elements, "cargo")

    # INSIDE THE CARD, OR IT IS NOT THE CARD'S. Judged on the element's CENTRE rather than
    # its edges: a tile's own border sits a few pixels outside the header text it lines up
    # with (measured 553 against 559), and a centre needs no slack to forgive that.
    span = _dialog_span(elements, (pending_hdr, cargo_hdr))
    if span is not None:
        lo, hi = span
        numeric = [e for e in numeric if lo <= (e.x1 + e.x2) / 2.0 <= hi]

    # 'Received Trade Goods' holds ONE tile: the pending output.
    if pending_hdr is not None:
        below = [e for e in numeric if pending_hdr.y1 <= e.y1 <= pending_hdr.y1 + 220]
        if below:
            st.pending = _int(_label(min(below, key=lambda e: e.x1)))

    # The 'N/M (P%)' readout shares the Cargo header's row.
    for e in elements:
        m = _USED_CAP_RE.search(_label(e))
        if m and (cargo_hdr is None or abs(e.y1 - cargo_hdr.y1) <= 60):
            st.cargo_used, st.cargo_capacity = _int(m.group(1)), _int(m.group(2))
            break

    # Cargo tiles: the numeric buttons on the row(s) under the Cargo header.
    if cargo_hdr is not None:
        tiles = [e for e in numeric if e.y1 > cargo_hdr.y1 - 10]
        if pending_hdr is not None:
            tiles = [e for e in tiles if e.y1 > pending_hdr.y1 + 220]
        st.tiles = [CargoTile(qty=_int(_label(e)), element=e)
                    for e in _reading_order(tiles)
                    if _int(_label(e)) is not None]

    for e in elements:
        if _label(e).lower() == "receive":
            st.receive = e
            break
    return st


def read_discard(elements) -> Optional[DiscardState]:
    """Parse the Discard Goods dialog — crucially the item's NAME, which the cargo tile
    itself never showed. The `selected/held` pair anchors the layout: the name sits just
    above it, the keypad opens from it."""
    if not is_discard_dialog(elements):
        return None
    st = DiscardState()

    pair = None
    for e in elements:
        m = _PAIR_RE.match(_label(e))
        if m:
            sel, held = _int(m.group(1)), _int(m.group(2))
            if sel is not None and held is not None and sel <= held:
                if pair is None or e.y1 > pair[0].y1:
                    pair = (e, sel, held)
    if pair is not None:
        st.qty_field, st.selected, st.held = pair[0], pair[1], pair[2]
        # The name is the nearest text ABOVE the quantity pair, in its column.
        above = [e for e in elements
                 if getattr(e, "element_type", "") == "text"
                 and e.y2 <= pair[0].y1 + 6
                 and abs(e.cx - pair[0].cx) <= 220
                 and _label(e) and not _INT_RE.match(_label(e))
                 and "/" not in _label(e)]
        if above:
            st.name = _label(max(above, key=lambda e: e.y1))

    for e in elements:
        low = _label(e).lower()
        if low == "ok" and st.ok is None:
            st.ok = e
        elif low == "cancel" and st.cancel is None:
            st.cancel = e
    return st


# ── Driver: probe what is aboard, plan with the canonical policy, execute ──────

def _norm(s: str) -> str:
    return " ".join((s or "").lower().split())


def probe_tiles(capture_fn, tap_fn, state: OverflowState, *, omni_fn, ui,
                max_tiles: int = 12) -> list:
    """Tap each cargo tile to learn WHAT it is, cancelling out of every one.

    The tiles show a quantity and nothing else, so this is the only way to tell the
    barter output from the water we must not dump. Cancel makes the probe free: nothing
    is discarded until a plan says so."""
    found = []
    for tile in state.tiles[:max_tiles]:
        if tile.element is None:
            continue
        for _attempt in range(_DISCARD_TAPS):   # an ignored tap cost 194 Groundnut (2026-12-31)
            ui.tap_element(tile.element, dwell="dialog", why=f"identify the {tile.qty}-unit tile")
            dc = _opened(omni_fn, capture_fn)
            if dc is not None:
                break
        if dc is None or not dc.name:
            # ONE TILE ALWAYS LANDS HERE, AND IT IS NOT A FAULT: the game makes the tile of
            # the good being RECEIVED inert, so tapping the barter output opens nothing
            # (user, 2026-09-10: "that is the groundnut, so tapping it has no effect").
            # Verified across five overflows at San Village — frames 362/392/422/446/476 tap
            # the 2,917 Bambara Groundnut tile dead centre and 363/393/423/447/477 show the
            # card unchanged, while the Water tap on 364 opens its dialog on 365.
            #
            # Nothing is opened, so nothing needs cancelling, and the outcome is right either
            # way: `build_cargo` excludes the output by name. The cost is one wasted probe.
            logger.warning(f"[overflow] tile {tile.qty} did not identify — leaving it alone "
                           "(the output good's tile is inert; any other is a bad read)")
            if dc is not None and dc.cancel is not None:
                ui.tap_element(dc.cancel, dwell="dialog", why="cancel an unidentified tile")
            continue
        held = dc.held if dc.held is not None else tile.qty
        found.append({"name": dc.name, "qty": held, "tile": tile})
        logger.info(f"[overflow] tile {tile.qty} is {dc.name!r} (held {held})")
        if dc.cancel is not None:
            ui.tap_element(dc.cancel, dwell="dialog", why=f"done identifying {dc.name}")
    return found


_DISCARD_TAPS = 2
_KEYPAD_TAPS = 3


def _opened(omni_fn, capture_fn) -> Optional[DiscardState]:
    """The Discard card a tap opens, looked for twice. It can come late (Svear, 2026-12-30: Butter's
    opened after the bot had tapped Flour), and a tap made meanwhile lands on the card itself."""
    return read_discard(omni_fn(capture_fn())) or read_discard(omni_fn(capture_fn()))


# A material that can no longer fund a round is worth less to us than any other cargo: it
# cannot be used, and carrying it home is what the fleet was doing wrong. `plan_jettison`
# sorts trade goods by unit_value ascending, so this is what puts materials at the front.
_DEAD_WEIGHT = -1.0


def _needs_map(needs_per_round) -> dict:
    """{normalised material name: units one round consumes}."""
    return {_norm(m): int(q) for m, q in (needs_per_round or {}).items() if int(q or 0) > 0}


# Seven, not eight: the strip draws eight slots but the last is only reachable by PAYING
# for it, so seven is the ceiling for a day we actually play (brain.activities.village).
MAX_DAILY_ROUNDS = 7

# THE FLOOR IS THE MINIMUM-SIZE EXCHANGE, NOT THE FULL-SIZE ONE (user, 2026-09-04).
#
# The panel's `X/Y` is have/need AT THE CURRENT STEPPER VALUE (1-200), so a material short of
# the full-size need is NOT dead — the exchange can be stepped down and still run as a real
# round costing a real daily count (walkthrough notes, Melanesian round 2 at ~9.9%). Testing
# against the full-size need would therefore call it the last round while several usable
# rounds remained, and dump their inputs.
#
# What actually ends it is having so little of one material that no exchange can use it:
# "some barters may still go forward if one material is just 2, but most cannot — at Hutu
# there was 1 Raisin and 500 Pig left and it could not reach another round, as the minimum
# needed for Raisin is 2. And when it is less than 3 you cannot get many anyway."
#
# So 3 is a floor on VIABILITY, not on arithmetic: at or below it, the round that remains is
# too small to be worth the daily count even where the game would allow it.
MIN_VIABLE_MATERIAL = 3


def _held_materials(found: list, needs_per_round) -> dict:
    """{normalised material name: units of it aboard}, materials only."""
    needs = _needs_map(needs_per_round)
    held: dict = {}
    for f in found or []:
        key = _norm(f.get("name"))
        if key in needs:
            held[key] = held.get(key, 0) + int(f.get("qty") or 0)
    return held


def last_round_reason(found: list, needs_per_round, *, pending: Optional[int] = None,
                      rounds_done: Optional[int] = None,
                      max_rounds: int = MAX_DAILY_ROUNDS) -> Optional[str]:
    """Why no further round can use these materials, or None if one still can.

    Read from the overflow dialog itself: `found` is the probe, which names every tile, and
    `needs_per_round` is the recipe. The exchange has already taken this round's inputs by
    the time this dialog appears, so these quantities are the LEFTOVERS — at Camas (frames
    15-17) 12 Avocado and 31 Cassava against a round needing 170 of each.

    `needs_per_round` is the FULL-SIZE need and is used to identify the materials, NOT as the
    floor — see MIN_VIABLE_MATERIAL for why the floor is much lower.

    Returns a reason rather than a bool because this is the judgement that can cost a whole
    round's product, and a log saying WHICH condition fired is what makes it reviewable.
    None when the recipe is unknown: materials cannot then be told apart from any other
    cargo, and nothing here should pretend otherwise."""
    needs = _needs_map(needs_per_round)
    if not needs:
        return None

    if rounds_done is not None and int(rounds_done) >= int(max_rounds):
        return f"the day's last round ({rounds_done} of {max_rounds}) has been played"

    held = _held_materials(found, needs_per_round)
    shown = {_norm(m): str(m) for m in (needs_per_round or {})}   # the recipe's own casing
    spent = [m for m in needs if held.get(m, 0) < MIN_VIABLE_MATERIAL]
    if spent:
        have = ", ".join(f"{shown.get(m, m)} {held.get(m, 0)}" for m in spent)
        return (f"{have} left, under the {MIN_VIABLE_MATERIAL} any exchange needs, and a "
                "round needs every input")

    total = sum(held.values())
    if pending is not None and int(pending) > total:
        return (f"the {pending} pending exceed every material aboard ({total}), so dumping "
                "the lot still cannot clear it")
    return None


def _funds_a_round(found: list, needs_per_round) -> bool:
    """Is a FULL round of every material aboard, by the tiles the probe named?"""
    needs, held = _needs_map(needs_per_round), _held_materials(found, needs_per_round)
    return bool(needs) and all(held.get(m, 0) >= need for m, need in needs.items())


def is_last_round(found: list, needs_per_round, **kw) -> Optional[bool]:
    """`last_round_reason` as a bool. None when the recipe is unknown."""
    if not _needs_map(needs_per_round):
        return None
    return last_round_reason(found, needs_per_round, **kw) is not None


def build_cargo(found: list, *, output_good: str, reserves: dict,
                needs_per_round=None, last_round: Optional[bool] = None) -> list:
    """Turn probed tiles into `jettison_planner.CargoItem`s.

    Two classifications carry all the safety: supplies get a `resource` so the planner
    keeps their reserve, and the barter OUTPUT is **left out of the candidate list
    entirely**.

    Pricing the output high is NOT enough — `plan_jettison` sorts by value but still
    walks every trade good before it touches a supply, so an expensive output is dumped
    ahead of genuinely spare water. Simulated against the live Camas overflow it planned
    to throw away 100 of the 3,613 Camas while 122 units of spare supply sat untouched;
    the human dumped 50 food + 50 water instead. Excluding it is also what makes the
    planner's `shortfall` mean the right thing — "even after everything dumpable, the
    output itself must be sacrificed" — rather than silently sacrificing it first.

    MATERIALS are treated the same way until the last round: excluded, so a round's worth of
    space is never bought with a round's worth of product. On the last round they invert and
    become the cheapest thing aboard — see `plan_for_overflow`, which dumps them WHOLE rather
    than trimming them to the overflow. `last_round` overrides the reading when a caller
    knows better; None derives it from `needs_per_round`."""
    from brain.jettison_planner import CargoItem
    needs = _needs_map(needs_per_round)
    if last_round is None:
        last_round = is_last_round(found, needs_per_round)
    out = []
    for f in found:
        name, low = f["name"], _norm(f["name"])
        if _norm(output_good) and low == _norm(output_good):
            logger.info(f"[overflow] {name} is the barter output — not a dump candidate")
            continue
        resource = low if low in reserves else None
        if resource is None and low in needs:
            if not last_round:
                logger.info(f"[overflow] {name} is a MATERIAL and a round can still use it "
                            "— not a dump candidate")
                continue
            logger.info(f"[overflow] {name} is a leftover MATERIAL on the last round "
                        "— dumping it first")
            out.append(CargoItem(name=name, qty=f["qty"], unit_value=_DEAD_WEIGHT,
                                 resource=None))
            continue
        out.append(CargoItem(name=name, qty=f["qty"], unit_value=0.0, resource=resource))
    return out


def plan_for_overflow(state: OverflowState, found: list, *, output_good: str,
                      reserves: dict, needs_per_round=None,
                      last_round: Optional[bool] = None, rounds_done: Optional[int] = None):
    """(dump_plan, shortfall) for this dialog, via the canonical jettison policy.

    On the last round the materials are offered WHOLE — whole stacks, never amounts trimmed
    to the overflow — and only the remainder is taken from spare supply. The Discard dialog
    defaults to the full stack, so a whole-stack dump is one tap and never opens the keypad.

    THIS IS THE ORDER TO GO THROUGH, NOT A LIST TO FINISH. `clear_overflow` stops at the
    first dump that leaves nothing pending (user, 2026-12-14), which replaced "dump all the
    materials" of 2026-09-04. What a whole stack frees beyond the overflow is still room the
    fleet can resupply into.
    """
    from brain.jettison_planner import DumpAction, plan_jettison
    if last_round is None:
        last_round = is_last_round(found, needs_per_round, pending=state.pending,
                                   rounds_done=rounds_done)
    need = state.pending or 0

    plan: list = []
    if last_round:
        needs = _needs_map(needs_per_round)
        for f in found or []:
            qty = int(f.get("qty") or 0)
            if _norm(f.get("name")) in needs and qty > 0:
                plan.append(DumpAction(f["name"], qty, None))
                need -= qty

    cargo = build_cargo(found, output_good=output_good, reserves=reserves,
                        needs_per_round=needs_per_round, last_round=False)
    rest, shortfall = plan_jettison(max(0, need), cargo, reserves)
    return plan + rest, shortfall


# An early dump costs a probe and a typed quantity, about half a minute. Below this many units
# it is not worth it (user, 2026-09-10, of 70s spent to save six).
_WORTH_AN_EARLY_DUMP = 20


def _left_over_tiles(state: OverflowState, spare) -> list:
    """The tiles no barter here uses, dumped before any of its materials (user, 2026-12-31, at Dene:
    "the ship is carrying some left over materials, they should be dumped first"). The largest tile that
    is neither supply nor a material is the output itself, which cannot be discarded."""
    materials = {left for left, _extra in spare or []}
    others = [t for t in state.tiles[2:] if t.qty and t.qty not in materials]
    output = max(others, key=lambda t: t.qty, default=None)
    return sorted((t for t in others if t is not output and t.qty >= _WORTH_AN_EARLY_DUMP),
                  key=lambda t: -t.qty)


def _spare_tiles(state: OverflowState, spare) -> list:
    """[(tile, units)] to dump while rounds remain: the fewest that cover what is pending.

    THE QUANTITY FINDS THE TILE. `spare` is `[(units left, units no later round needs)]` read
    off the panel before the exchange, and a tile shows exactly the units left, so only the
    tiles to be dumped need tapping instead of the whole row. Two materials with the same
    amount left cannot be told apart, so both get the smaller spare.

    ONLY WHAT IS PENDING GOES. Live 2026-12-30 at Nubia Village 104 Mastic were pending and all
    1,433 spare Wine went: more Silverware could still be bought, and the Wine could not come back.
    """
    pending = state.pending or 0
    if sum(extra for _left, extra in spare or []) < _WORTH_AN_EARLY_DUMP:
        return []
    out, freed = [], 0
    by_left: dict = {}
    for left, extra in spare or []:
        by_left[left] = min(extra, by_left.get(left, extra))
    for left, extra in sorted(by_left.items(), key=lambda r: -r[1]):
        for tile in state.tiles:
            if tile.qty == left and extra > 0 and freed < pending:
                units = min(extra, pending - freed)
                out.append((tile, units))
                freed += units
    return out


# SUPPLY ABOVE THE RESERVE IS WORTH A PROBE ONCE THE OVERFLOW IS LARGE (user, 2026-12-20).
# The "just receive" rule below was made at San Village for 47 pending, where the probe found
# six units of supply to spare. At Mura on 2026-12-20 rounds four to six let 426 Maya Blue go
# EACH while 1,850 Water sat aboard against 319 Food — water the fleet could never drink,
# since its days at sea are set by whichever of the two runs out first — and the last round
# then dumped 426 of that same Water without trouble. About 1,100 Maya Blue were lost.
_WORTH_A_SUPPLY_DUMP = 100


def _supply_candidates(state: OverflowState, spare, reserves: dict) -> list:
    """The tiles that could be supply with something above its reserve.

    A tile at or below the reserve has nothing to give, and a tile showing exactly what a
    material has left is that material, so neither needs opening. What remains is opened,
    the output among it (inert, so its probe costs one tap)."""
    floor = min((int(v) for v in (reserves or {}).values()), default=0)
    materials = {left for left, _extra in spare or []}
    return [t for t in state.tiles
            if (t.qty or 0) > floor and t.qty not in materials]


def _supply_first(state: OverflowState, pending: int, to_come: int, reserves: dict, probe):
    """([what to discard], what the probe found) from water and food, or None when they cannot take in
    everything waiting.

    AS MUCH OF THE OUTPUT AS POSSIBLE, AND SUPPLY IS WHAT MAKES ROOM FIRST, down to what the longest leg
    needs, which is `reserves` (user, 2026-12-31, at Dene: spare muntjac was discarded beside 2,242
    Water). ALL that is beyond it goes at once, so that no later round has to do it again (user, the same
    day). Each discard takes over half a minute, so the smaller of the two is only touched when the larger
    does not make the room; `to_come` is what the rounds still to play will leave waiting.

    Discarding cannot be undone, so both tiles are opened and must say what the card says."""
    from brain.jettison_planner import DumpAction
    pair = state.tiles[:2]                          # the supplies lead the row
    if len(pair) < 2 or not all(t.qty for t in pair):
        return None
    floor = max((int(v) for v in (reserves or {}).values()), default=0)
    spare = [max(0, t.qty - floor) for t in pair]
    if sum(spare) < pending:
        return None
    both = max(spare) < pending + to_come
    found = probe(pair)
    if {_norm(f["name"]) for f in found} != {"water", "food"} \
            or any(f["qty"] != f["tile"].qty for f in found):
        logger.info(f"[overflow] the first two tiles are not water and food as read: "
                    f"{[(f['name'], f['qty']) for f in found]}")
        return None
    found.sort(key=lambda f: -f["qty"])
    return [DumpAction(f["name"], f["qty"] - floor, None)
            for f in (found if both else found[:1]) if f["qty"] > floor], found


def clear_overflow(*, output_good: str, reserves: dict, needs_per_round=None,
                   rounds_done: Optional[int] = None, last_round: Optional[bool] = None,
                   rounds_after: Optional[int] = None,
                   spare=None, keep: tuple = (), to_come: int = 0,
                   capture_fn=None, tap_fn=None, omni_fn=None, ui_mod=None,
                   type_qty_fn=None, max_discards: int = 8, on_choice=None) -> dict:
    """Clear an open overflow dialog: probe → plan → discard exactly → Receive.

    Returns {ok, pending_before, discarded, sacrificed, reason}. `sacrificed` > 0 means
    the reserve could not be preserved AND the overflow cleared, so that many units of
    the output were knowingly given up — reported, never silent. `keep` names goods aboard for a
    later stage of the mission: never discarded, on the last round either.
    `on_choice(plan, found)` is told what was chosen, before anything is discarded."""
    chose = on_choice or (lambda plan, found: None)
    if capture_fn is None:
        from capture.adb_capture import capture_screen as capture_fn
    if tap_fn is None:
        from actions.adb_actions import tap as tap_fn
    if omni_fn is None:
        from vision.omniparser import parse_fast_cached as omni_fn
    if ui_mod is None:
        from actions import ui as ui_mod
    if type_qty_fn is None:
        from actions.market_actions import type_quantity_on_keypad as type_qty_fn

    frame = capture_fn()
    state = read_overflow(omni_fn(frame))
    if state is not None:
        from vision.number_reader import compare, picture_of_tile
        for t in state.tiles:
            if t.element is not None:
                compare("overflow card", t.qty, frame,
                        picture_of_tile((t.element.x1, t.element.y1, t.element.x2, t.element.y2)))
    if state is None:
        return {"ok": True, "pending_before": 0, "discarded": [], "sacrificed": 0,
                "reason": "no overflow dialog on screen"}
    pending_before = state.pending or 0
    if not pending_before:
        ok = _receive(state, ui_mod)
        return {"ok": ok, "pending_before": 0, "discarded": [], "sacrificed": 0,
                "reason": "nothing pending — received"}

    supplies = _supply_first(
        state, pending_before, to_come, reserves,
        lambda tiles: probe_tiles(capture_fn, tap_fn, replace(state, tiles=tiles), omni_fn=omni_fn,
                                  ui=ui_mod)) if (
        last_round or pending_before + to_come >= _WORTH_A_SUPPLY_DUMP) else None
    if supplies:
        plan, found = supplies
        logger.info(f"[overflow] {pending_before} waiting and {to_come} to come: supply first, "
                    f"{[(d.name, d.qty) for d in plan]}")
        chose(plan, found)
        return _carry_out(plan, found, state, pending_before, max_discards, whole=True,
                          capture_fn=capture_fn, tap_fn=tap_fn, omni_fn=omni_fn, ui_mod=ui_mod,
                          type_qty_fn=type_qty_fn)

    # WHILE A ROUND REMAINS, ONLY WHAT NO ROUND CAN USE IS WORTH DUMPING (user, 2026-12-14).
    # The rounds' own materials are protected, the output is never a candidate, and what that
    # leaves is surplus supply — which the fleet needs at sea and which cannot cover an
    # overflow anyway. With no spare material the card's own answer is Receive.
    #
    # Live 2026-09-10 at San Village, five times over: twelve probe taps and ~70s a round to
    # plan `[('Water', 3), ('Food', 3)]` against 47 pending — six units recoverable at best,
    # bought with supply. User: *"if it is not the last round, just receive. Just lose the 47
    # that overflowed. Only do probe at the last round."*
    left_over = (_left_over_tiles(state, spare)
                 if last_round is False and _needs_map(needs_per_round)
                 and pending_before >= _WORTH_A_SUPPLY_DUMP else [])
    still = pending_before - sum(t.qty for t in left_over)
    early = (_spare_tiles(replace(state, pending=still) if left_over else state, spare)
             if last_round is False and _needs_map(needs_per_round) and still > 0 else [])
    supply = (_supply_candidates(state, spare, reserves)
              if last_round is False and _needs_map(needs_per_round)
              and pending_before >= _WORTH_A_SUPPLY_DUMP
              and sum(n for _t, n in early) < still else [])
    if last_round is False and not early and not supply and not left_over:
        chose([], [])
        ok = _receive(state, ui_mod)
        logger.info(f"[overflow] not the last round — receiving what fits of {pending_before} "
                    "and letting the rest go; a further round still needs the materials, and "
                    "supply is not worth spending on the remainder")
        return {"ok": ok, "pending_before": pending_before, "discarded": [],
                "sacrificed": pending_before,
                "reason": f"not the last round — {pending_before} given up rather than "
                          "spending supply or a round's materials"}

    found = probe_tiles(capture_fn, tap_fn,
                        replace(state, tiles=left_over + [t for t, _n in early]
                                + [t for t in supply if t not in left_over])
                        if early or supply or left_over else state,
                        omni_fn=omni_fn, ui=ui_mod)
    held_back = {_norm(k) for k in keep}
    for f in found:
        if _norm(f["name"]) in held_back:
            logger.info(f"[overflow] {f['name']} is for a later stage — not a dump candidate")
    # An early dump takes the material of THIS barter that its rounds cannot use, so it is named by the
    # recipe; everything planned below comes out of `found`.
    found = [f for f in found if _norm(f["name"]) not in held_back]
    # Decided BEFORE anything is discarded, and logged WITH ITS REASON, because it is the
    # one judgement here that can cost a whole round's product if it is wrong either way.
    if early or left_over:
        last = False
        why = (f"rounds remain: {[t.qty for t in left_over]} no barter here uses, then these are more than they can use: "
               f"{[(t.qty, n) for t, n in early]} (aboard, spare)"
               + (", with supply above the reserve for the rest" if supply else ""))
    elif supply:
        last = False
        why = (f"rounds remain, and {pending_before} pending is worth supply above the "
               "reserve — materials are protected")
    elif last_round and rounds_after and _funds_a_round(found, needs_per_round):
        # THE CARGO OUTRANKS THE PANEL. Live 2026-12-31 at Turk Village the panel's 1,158 Wine was
        # read as 158, so this was called the last round with four to go, and 972 Silverware went
        # for 129 Mastic, beside tiles this probe had just named and counted.
        last = False
        why = (f"the panel said last round, but a full round is aboard and {rounds_after} are left "
               "— materials are protected")
    elif last_round:
        # THE CALLER READ THE PANEL; THIS CARD COVERS IT. An answer taken from the barter
        # panel beats one re-derived from the tiles in front of us — see `_is_last_round`.
        last = True
        why = ("LAST ROUND — the village says no further round is available; dumping every "
               "material")
    elif not _needs_map(needs_per_round):
        last, why = None, "the recipe is unknown — materials cannot be identified"
    else:
        why = last_round_reason(found, needs_per_round, pending=pending_before,
                                rounds_done=rounds_done)
        last = why is not None
        why = (f"LAST ROUND — {why}; dumping every material"
               if last else "a further round is still funded — materials are protected")
    logger.info(f"[overflow] {why}")
    if early or left_over:
        # NAMED BEFORE IT IS DUMPED: a quantity can belong to water as easily as to Flour.
        from brain.jettison_planner import DumpAction
        units = {id(t): n for t, n in early}
        needed = _needs_map(needs_per_round)
        plan = [DumpAction(f["name"], f["qty"], None) for f in found
                if any(f["tile"] is t for t in left_over) and _norm(f["name"]) not in
                {*needed, _norm(output_good), "water", "food"}]
        plan += [DumpAction(f["name"], min(units[id(f["tile"])], f["qty"]), None)
                 for f in found if id(f["tile"]) in units and _norm(f["name"]) in needed]
        shortfall = max(0, pending_before - sum(d.qty for d in plan))
        if supply and shortfall:
            # BOTH, WHERE NEITHER IS ENOUGH: one used to stand in for the other. 81 spare units hid 400
            # of supply at Svear, and then 41 of supply hid 265 of material at Turk Village, where 292
            # Mastic went (2026-12-30 and 31).
            more, shortfall = plan_for_overflow(replace(state, pending=shortfall),
                                                [f for f in found
                                                 if all(f["tile"] is not t for t in left_over)],
                                                output_good=output_good, reserves=reserves,
                                                needs_per_round=needs_per_round, last_round=False)
            plan += more
    else:
        plan, shortfall = plan_for_overflow(state, found, output_good=output_good,
                                            reserves=reserves,
                                            needs_per_round=needs_per_round, last_round=last)
    logger.info(f"[overflow] pending {pending_before} → plan "
                f"{[(d.name, d.qty) for d in plan]} shortfall={shortfall}")
    chose(plan, found)
    return _carry_out(plan, found, state, pending_before, max_discards, capture_fn=capture_fn,
                      tap_fn=tap_fn, omni_fn=omni_fn, ui_mod=ui_mod, type_qty_fn=type_qty_fn)


def _carry_out(plan, found, state, pending_before, max_discards, *, capture_fn, tap_fn, omni_fn, ui_mod,
               type_qty_fn, whole: bool = False) -> dict:
    """Discard what was planned, and Receive. `whole`: all of it, not only until nothing waits."""
    by_name = {_norm(f["name"]): f["tile"] for f in found}

    # RIGHT TO LEFT, because DISCARDING RE-FLOWS THE ROW. The tiles here were located during
    # the probe, before anything was dumped; emptying one removes it and every tile to its
    # RIGHT slides left, so a coordinate taken earlier now lands on its neighbour.
    #
    # Live 2026-09-10 at Hutu, last round: the row was Water(623) Food(751) Pig(878)
    # Raisin(1007) Output(1136). Pig was discarded first, Raisin slid into 878, and the tap at
    # the remembered 1007 hit the OUTPUT tile — which is inert, so it opened nothing and
    # logged "expected Raisin, got None". Water and Food still worked, because they sit LEFT
    # of Pig where nothing moved. 141 Raisin were left aboard and 141 more Bambara Groundnut
    # were dropped for want of the room they would have freed.
    #
    # Taking the rightmost target first makes every remaining coordinate stay valid, with no
    # re-read: removals only ever move tiles that come after. A partial dump leaves its tile
    # in place and shifts nothing, and a dump that FAILS shifts nothing either, so the order
    # holds in both cases.
    #
    # RANKED BY PLACE IN THE ROW, NOT BY RAW (y1, x1). Boxes in ONE row differ by a pixel in
    # y, and sorting on that first shuffled them: live 2026-12-13 at Svear the row read
    # y1 = 523, 522, 522, 523 and the dumps ran Ginger, FLOUR, Butter, Honey, so both taps
    # after Flour landed on a neighbour.
    #
    # This is the same defect CLAUDE.md records for the sell grid — "selling re-flows the
    # grid, so the fix is sell-page → scroll → repeat, never read-all-then-tap".
    place = {id(t): i for i, t in enumerate(state.tiles)}

    def _where(action):
        return place.get(id(by_name.get(_norm(action.name))), -1)

    discarded = []
    for action in sorted(plan[:max_discards], key=_where, reverse=True):
        tile = by_name.get(_norm(action.name))
        if tile is None or tile.element is None:
            logger.warning(f"[overflow] no tile for {action.name} — skipping")
            continue
        for _attempt in range(_DISCARD_TAPS):
            ui_mod.tap_element(tile.element, dwell="dialog", why=f"discard {action.name}")
            dc = _opened(omni_fn, capture_fn)
            if dc is not None:
                break
        if dc is None or _norm(dc.name or "") != _norm(action.name):
            # The dialog that opened is not the item we planned for — back out rather
            # than discard something unidentified.
            logger.warning(f"[overflow] expected {action.name}, got {dc.name if dc else None}"
                           " — cancelling")
            if dc is not None and dc.cancel is not None:
                ui_mod.tap_element(dc.cancel, dwell="dialog", why="wrong item")
            continue
        # The dialog DEFAULTS TO ALL — set the exact quantity whenever we want less.
        if dc.held is not None and action.qty < dc.held:
            if dc.qty_field is None:
                logger.warning(f"[overflow] cannot set a partial {action.name} — cancelling")
                if dc.cancel is not None:
                    ui_mod.tap_element(dc.cancel, dwell="dialog", why="no qty field")
                continue
            # TAPPED AGAIN WHILE THE CARD STANDS WITHOUT A KEYPAD: the game ignored the tap at Dene
            # (2026-12-31), "digit '1' not detected", and 139 Pipe went with 2,242 Water aboard.
            for _attempt in range(_KEYPAD_TAPS):
                ui_mod.tap_element(dc.qty_field, dwell="dialog", why="open the keypad")
                typed = type_qty_fn(action.qty, capture_fn=capture_fn, tap_fn=tap_fn)
                again = None if typed else read_discard(omni_fn(capture_fn()))
                if again is None or again.qty_field is None:
                    break
                dc = again
            if not typed:
                logger.warning(f"[overflow] could not confirm {action.qty} — cancelling")
                dc2 = read_discard(omni_fn(capture_fn()))
                if dc2 is not None and dc2.cancel is not None:
                    ui_mod.tap_element(dc2.cancel, dwell="dialog", why="unconfirmed qty")
                continue
            dc = _opened(omni_fn, capture_fn)
        # DISCARDING CANNOT BE UNDONE, so OK is pressed only on a card that shows this amount.
        if dc is None or dc.ok is None or dc.selected != action.qty:
            logger.warning(f"[overflow] the card shows {dc.selected if dc else None}, not "
                           f"{action.qty} {action.name} — not discarding")
            if dc is not None and dc.cancel is not None:
                ui_mod.tap_element(dc.cancel, dwell="dialog", why="not the amount we meant")
            continue
        # PRESSED AGAIN WHILE THE SAME CARD STANDS: the game ignored the first OK at Dene (2026-12-31),
        # and the bot went on to Receive with nothing discarded.
        for _attempt in range(_DISCARD_TAPS):
            ui_mod.tap_element(dc.ok, dwell="dialog", why=f"discard {action.qty} {action.name}")
            els = omni_fn(capture_fn())
            dc = read_discard(els)
            if dc is None or dc.ok is None or dc.selected != action.qty:
                break
        discarded.append((action.name, action.qty))
        # LOOK BEFORE THE NEXT ONE. The plan was made for a full hold; once everything
        # waiting is aboard, the rest of it would throw cargo away for nothing.
        # NOT THROUGH A DISCARD DIALOG: one still closing covers half the readout, and frame 122
        # read `5,372 free` off a hold with 479.
        if is_discard_dialog(els):
            continue
        state = read_overflow(els) or state
        if nothing_waits(state) and not whole:
            logger.info("[overflow] everything is aboard — receiving, nothing more to dump")
            break

    remaining = 0 if nothing_waits(state) else (state.pending or 0)
    ok = _receive(state, ui_mod)
    return {"ok": ok, "pending_before": pending_before, "discarded": discarded,
            "sacrificed": remaining,
            "reason": (f"received {pending_before - remaining} of {pending_before}"
                       + (f"; {remaining} discarded to protect the supply reserve"
                          if remaining else ""))}


def _receive(state: OverflowState, ui_mod) -> bool:
    """Tap Receive. This is the ONLY way to close the dialog without losing goods —
    the X and Back both discard whatever is still pending."""
    if state.receive is None:
        logger.error("[overflow] Receive button not found — NOT dismissing (that would "
                     "discard the pending goods)")
        return False
    return ui_mod.tap_element(state.receive, dwell="screen", why="receive pending goods")
