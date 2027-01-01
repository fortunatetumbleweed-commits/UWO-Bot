"""Steer the world map to a port or a village: measure the error, swipe by it, measure again.

The old pan (`actions.world_map_nav`) swiped on without knowing where it was. Here the view is
MEASURED before every swipe, from the port names drawn on it: each name and its place on the chart
say where the middle of the screen is, and the place most of them agree on wins. Over 1,669 recorded
maps that puts a port within 15 x 9 px of its label at the median, and 66 x 70 at the 99th percentile.

THE CONTROL IS PROPORTIONAL: finger = error / gain, no longer than one swipe may be, and the gain
(map px for each px of finger) is corrected from what the last swipe did. There is no I or D term
because there is nothing for them to remove: the error is measured afresh each step and never adds
up, and the map does not slide on after a swipe.

FAR AWAY, the map is zoomed out one level, where a swipe goes 2.8 times as far. No names are drawn
there, so `map_shift` keeps the reckoning until the map is zoomed back in.

A VILLAGE IS STEERED TO ON THE PORT TAB. The Explore tab draws one village name in a typical view,
too few to measure by; switching tabs does not move the map (12 of 12 recorded switches).

One action per step. Lost, it taps My Location and starts again; after that it hands over to the list.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

import numpy as np
from loguru import logger

from brain.dispatcher import BLOCKED, ActivityResult, WORKING

_PX_PER_UNIT = 2.0            # of the chart, at the normal level; 1.998 on both axes, 15,207 names
_VILLAGE_LABEL = (-105, 20)   # px from where the ports put a village to its name; 10 villages
_AGREE = 60                   # px: names this close in what they say of the view agree
_NEAR_THE_RECKONING = 300     # px: how far one or two names may move a view already reckoned
_WELL_APART = 200             # px: closer, two names agree at the wrong zoom level too
_LABEL_WITHIN = 150           # px from where the chart puts it, for a name to be the place itself
_UNDISCOVERED = re.compile(r"[?2]{3}")   # "???", which is read as "222"
_UNDISCOVERED_WITHIN = 60     # px from where the village's name would be; Sinhalese: 18
_BELOW_THE_BANNER = 170       # "Boom occurred in Cagliari." is not where Cagliari is
_GAIN = 2.1                   # map px for each px of finger, until a swipe has been measured
_MAX_SWIPE = (1600, 700)      # map px; leaves enough of the old view to measure it by
_FAR = 3                      # swipes; further than this the map is zoomed out first
_CLOSE_FROM_AFAR = 150        # px, zoomed out: near enough to zoom back in
_IN_VIEW = (0.14, 0.17, 0.85, 0.80)      # of the screen: clear of the map's own controls
_AT_THE_EDGE = (0.10, 0.10, 0.96, 0.86)  # the same where the map moves no further
_IN_THE_MIDDLE = (0.39, 0.40, 0.61, 0.59)     # still _IN_VIEW one level in, 3.07 times as far out
_MAX_SWIPES = 12              # for one start
_MAX_STARTS = 3


def _offset(a, b, width) -> Tuple[float, float]:
    """From chart place `b` to `a`, the short way round the world."""
    return (a[0] - b[0] + width / 2) % width - width / 2, a[1] - b[1]


def locate(seen, size, level, reckoned=None):
    """(centre of the view on the chart, how many names agree), or None. `seen` is what
    `parse_visible_ports` returns; `level` how much larger than normal the map is drawn.

    Three names are enough alone, and so are two well apart that nothing contradicts. Fewer only
    confirm a view already reckoned.
    """
    from brain.sea_distance import world_width
    if not seen:
        return None
    k, width = _PX_PER_UNIT * level, world_width()
    says = np.array([(p.game_x - (p.pix_cx - size[0] / 2) / k,
                      p.game_y - (p.pix_cy - size[1] / 2) / k) for p in seen])
    apart = says[:, None] - says[None]
    apart[..., 0] = (apart[..., 0] + width / 2) % width - width / 2
    near = (np.abs(apart) * k <= _AGREE).all(axis=2)
    best = int(near.sum(axis=1).argmax())
    votes = int(near[best].sum())
    # The median about `best`, so that a view across the chart's edge is not averaged over it.
    centre = says[best] - np.median(apart[best][near[best]], axis=0)
    centre = (float(centre[0] % width), float(centre[1]))
    at = np.array([(p.pix_cx, p.pix_cy) for p in seen])[near[best]]
    pair = votes == 2 == len(seen) and np.abs(at[0] - at[1]).max() >= _WELL_APART
    if votes < 3 and not pair:
        if reckoned is None:
            return None
        off = _offset(centre, reckoned, width)
        if max(map(abs, off)) * k > _NEAR_THE_RECKONING:
            return None
    return centre, votes


def _fits(moved, asked) -> bool:
    """Can a swipe that asked for `asked` have moved the map by `moved`? All of it, or nothing, or
    cut short north or south, where the world has an edge.

    Live 2026-12-21, zoomed out over the Caribbean, the `1,900` on one port matched the `1,900` on
    others: a swipe of 1,604 px was measured as 336, and the search ended over Siberia.
    """
    if max(map(abs, moved)) < 20:
        return True
    slack = 60
    (x, y), (ax, ay) = moved, asked
    low, high = sorted((0, 1.3 * ay))
    return abs(x - ax) <= 0.3 * abs(ax) + slack and low - slack <= y <= high + slack


class MapSteering:
    """Where one search for one place has got to. It belongs to the goal, like the counters of
    `WorldMapActivity`, and what it knows of the view is measured again at every step."""

    def __init__(self) -> None:
        self.tab: Optional[str] = None       # the tab to be on; None: the goal's own
        self.centre: Optional[Tuple[float, float]] = None     # the chart, mid-screen
        self.gain = [_GAIN, _GAIN]
        self.given_up = False
        self.starts = 1
        self.normal = False                  # the zoom was set because no name was readable
        self._start()

    def _start(self) -> None:
        self.centre, self.dragged, self.finger = None, None, (0, 0)
        self.swipes = self.still = 0
        self.homed = self.tapped = self.missed = False

    # ── one step ─────────────────────────────────────────────────────────────
    def step(self, act, goal, frame) -> Optional[ActivityResult]:
        """The next action towards `goal`, or None: this search has nothing more to offer."""
        from brain import sea_distance as sd
        from brain.activities.world_map import _ONE_LEVEL_IN, _ONE_LEVEL_OUT
        village = goal.kind == "village"
        target = (sd.village_position if village else sd.port_position)(goal.where)
        if self.given_up or target is None or not getattr(frame, "width", None):
            return None

        if self.tapped:
            # The tap opened nothing, or another place's panel, which moved the map to that place.
            self.tapped, self.centre = False, None
            if self.missed:
                return self._again(act, goal, frame, "two taps did not open it")
            self.missed = True
            if village:
                self.tab = "port"
                act._ensure_tab("port", goal)
                return self._did(goal, "back to the Port tab, to see where the map is")

        on_ports = not village or self.tab == "port"
        if village and self.tab is None:
            label = self._label(goal, frame, None)          # it may be in view as the map opens
            if label:
                return self._tap(act, goal, label)
            self.tab = "port"
            act._ensure_tab("port", goal)
            return self._did(goal, "went to the Port tab, whose names say where the map is")

        if act._zoom_was_lost(frame):
            act._set_zoom(act._zoom, frame, "the last zoom changed nothing")
            return self._did(goal, "zoomed the map again")
        self._reckon(frame, act._map_level)
        if on_ports:
            self._measure(act, frame)
        level = act._map_level

        if self.centre is None:
            label = None if village else self._label(goal, frame, None)
            if label:
                return self._tap(act, goal, label)
            if not self.normal:
                self.normal = True
                act._set_zoom(1.0, frame, "no names to tell where it is")
                return self._did(goal, "set the map's zoom")
            if not self.homed:
                return self._home(goal, frame)
            return self._again(act, goal, frame, "no names round the fleet either")

        k = _PX_PER_UNIT * level
        error = tuple(v * k for v in _offset(target, self.centre, sd.world_width()))
        at = (frame.width / 2 + error[0], frame.height / 2 + error[1])
        logger.info(f"[steer] {goal.where!r} is ({error[0]:.0f},{error[1]:.0f}) px from the middle, "
                    f"level {level}, gain ({self.gain[0]:.2f},{self.gain[1]:.2f})")

        if level == _ONE_LEVEL_OUT:
            edge = self.still and abs(error[0]) <= _CLOSE_FROM_AFAR      # only north or south is left
            if max(map(abs, error)) > _CLOSE_FROM_AFAR and self.still < 2 and not edge:
                return self._swipe(act, goal, frame, error)
            if abs(error[0]) > _CLOSE_FROM_AFAR:       # the world has no edge east or west
                return self._again(act, goal, frame, "the map does not move")
            self.still = 0
            act._set_zoom(1.0, frame, f"near {goal.where}")
            return self._did(goal, "zoomed back in")
        if level == _ONE_LEVEL_IN and not _inside(at, frame, _IN_VIEW):
            act._set_zoom(1.0, frame, f"{goal.where} is not in this close view")
            return self._did(goal, "zoomed out to the normal level")
        if level == 1.0 and any(abs(e) > _FAR * m for e, m in zip(error, _MAX_SWIPE)):
            act._set_zoom(_ONE_LEVEL_OUT, frame, f"{goal.where} is far")
            return self._did(goal, "zoomed out to cover the distance")

        if not _inside(at, frame, _AT_THE_EDGE if self.still >= 2 else _IN_VIEW):
            if self.still >= 2:
                return self._again(act, goal, frame, "the map moves no further")
            return self._swipe(act, goal, frame, error)

        if village and self.tab != "explore":
            self.tab = "explore"
            act._ensure_tab("explore", goal)
            return self._did(goal, "in view: went to the Explore tab, where villages are named")
        label = self._label(goal, frame, at, level)
        if label and not (self.missed and level == 1.0):
            return self._tap(act, goal, label)
        if village and self._undiscovered(frame, at):
            return ActivityResult(BLOCKED, {"undiscovered": goal.where},
                                  detail=f"{goal.where} is \"???\" on the map: the player has never "
                                         f"entered it, so its barter cannot be read until they do")
        if level == 1.0:
            # Covered by its neighbours, or run together with them: one level in they come apart.
            if not _inside(at, frame, _IN_THE_MIDDLE) and self.still < 2:
                return self._swipe(act, goal, frame, error)
            act._set_zoom(_ONE_LEVEL_IN, frame, f"{goal.where}'s name is not in the clear")
            return self._did(goal, "zoomed in to read the names")
        return self._again(act, goal, frame, "its name is not where the chart puts it")

    # ── where is the view? ───────────────────────────────────────────────────
    def _reckon(self, frame, level) -> None:
        """Where the last swipe took the view, going by the picture; the names then correct it."""
        if self.dragged is None:
            return
        from brain.sea_distance import world_width
        from vision.region_detectors.map_shift import map_shift
        asked = tuple(f * g for f, g in zip(self.finger, self.gain))
        moved = map_shift(self.dragged, frame)
        if moved is None or not _fits(moved, asked):
            moved = asked                    # not measurable: taken to have done what it was asked to
        else:
            for i, f in enumerate(self.finger):
                if abs(f) > 100 and 0.6 < moved[i] / (f * _GAIN) < 1.5:
                    self.gain[i] = (self.gain[i] + moved[i] / f) / 2
        self.still = self.still + 1 if sum(map(abs, moved)) < 0.2 * sum(map(abs, asked)) else 0
        k = _PX_PER_UNIT * level
        self.centre = ((self.centre[0] - moved[0] / k) % world_width(),
                       self.centre[1] - moved[1] / k)
        self.dragged = None

    def _measure(self, act, frame) -> None:
        """Put the reckoning right from the names in view. They also tell the zoom level, which
        nothing on the screen states: only at the true one do they agree."""
        from brain.activities.world_map import _ONE_LEVEL_IN
        from memory.places import fold_name
        from vision.world_map_parser import parse_visible_ports
        seen = [p for p in parse_visible_ports(frame) if p.pix_cy > _BELOW_THE_BANNER]
        believed = act._map_level
        fixes = {}
        for level in (1.0, _ONE_LEVEL_IN):
            # What was reckoned holds only for the level the map was believed to be at.
            fix = locate(seen, frame.size, level, self.centre if level == believed else None)
            if fix:
                fixes[level] = fix
        if not fixes:
            # ONE NAME READ IN FULL OUTWEIGHS A RECKONING, which is only swipes added up. Dikson stood
            # in clear view and was refused for contradicting one 1,900 units out (live 2026-12-21).
            full = [p for p in seen if fold_name(p.name) in fold_name(p.label_text)]
            if len(full) != 1 or (self.centre is None and not self.normal):
                return
            k, p = _PX_PER_UNIT * believed, full[0]
            self.centre = (p.game_x - (p.pix_cx - frame.width / 2) / k,
                           p.game_y - (p.pix_cy - frame.height / 2) / k)
            logger.info(f"[steer] {p.name} alone puts the middle of the map at "
                        f"({self.centre[0]:.0f},{self.centre[1]:.0f})")
            return
        level = max(fixes, key=lambda v: (fixes[v][1], v == believed))
        self.centre, votes = fixes[level]
        logger.info(f"[steer] {votes} of {len(seen)} names put the middle of the map at "
                    f"({self.centre[0]:.0f},{self.centre[1]:.0f}), level {level}")
        act._zoom, act._zoom_set, act._map_level = level, True, level

    def _label(self, goal, frame, at, level=1.0) -> Optional[Tuple[int, int]]:
        """Where the place's own name is drawn, near `at` when that is known. A name run together
        with a neighbour's has no place of its own, and is not returned."""
        from memory.places import fold_name
        from vision.world_map_parser import load_village_catalogue, parse_visible_ports
        village = goal.kind == "village"
        seen = (parse_visible_ports(frame, load_village_catalogue(), {}) if village
                else parse_visible_ports(frame))
        if at is not None and village:
            at = (at[0] + _VILLAGE_LABEL[0], at[1] + _VILLAGE_LABEL[1])
        reach = _LABEL_WITHIN * (2 if level > 1.0 else 1)
        spots = [p.tap_pos for p in seen if fold_name(p.name) == fold_name(goal.where)
                 and p.pix_cy > _BELOW_THE_BANNER
                 and _inside(p.tap_pos, frame, _AT_THE_EDGE)
                 # Unplaced, only the full name will do: `Port` alone is read as four ports.
                 and (at is not None or fold_name(p.name) in fold_name(p.label_text))
                 # A village's whole name is on the map once, so it is the place wherever it stands: with
                 # few names to measure by, the reckoning was 210 px off at Dene (2026-12-31).
                 and (at is None or (village and fold_name(p.label_text) == fold_name(goal.where))
                      or max(abs(p.pix_cx - at[0]), abs(p.pix_cy - at[1])) <= reach)]
        return spots[0] if spots else None

    def _undiscovered(self, frame, at) -> bool:
        """"???" where the village's name would be: one the player has not entered. The Source window
        names it all the same (user, 2026-12-27)."""
        from vision.omniparser import parse_fast_cached
        x, y = at[0] + _VILLAGE_LABEL[0], at[1] + _VILLAGE_LABEL[1]
        return any(_UNDISCOVERED.fullmatch((e.label or "").strip())
                   and max(abs(e.cx - x), abs(e.cy - y)) <= _UNDISCOVERED_WITHIN
                   for e in parse_fast_cached(frame))

    # ── the actions ──────────────────────────────────────────────────────────
    def _swipe(self, act, goal, frame, error) -> ActivityResult:
        from actions import ui
        if self.swipes >= _MAX_SWIPES:
            return self._again(act, goal, frame, f"{self.swipes} swipes did not reach it")
        self.swipes += 1
        self.finger = tuple(round(max(-m, min(m, -e)) / g)
                            for e, m, g in zip(error, _MAX_SWIPE, self.gain))
        self.dragged = frame
        ui.drag(*self.finger, frame=frame, why=f"world map: towards {goal.where}")
        return self._did(goal, f"swiped, {round(error[0])},{round(error[1])} px to go")

    def _tap(self, act, goal, at) -> ActivityResult:
        self.tapped = True
        act._tap_at(*at)
        return self._did(goal, f"tapped {goal.where} on the map")

    def _home(self, goal, frame) -> Optional[ActivityResult]:
        from actions import ui
        from vision.omniparser import parse_fast_cached
        here = next((e for e in parse_fast_cached(frame)
                     if "my location" in (e.label or "").lower()), None)
        if here is None:
            return self._give_up(goal, "no My Location button in this parse")
        self.homed = True
        ui.tap_element(here, why="world map: start from the fleet")
        return self._did(goal, "went back to the fleet's place")

    def _again(self, act, goal, frame, why) -> Optional[ActivityResult]:
        """Lost: from My Location once more, or the list when that has been tried enough."""
        if self.starts >= _MAX_STARTS:
            return self._give_up(goal, why)
        logger.info(f"[steer] {goal.where!r}: {why}; starting again from My Location")
        self.starts += 1
        self._start()
        self.normal = act._map_level == 1.0
        if goal.kind == "village":
            self.tab = "port"
        return self._home(goal, frame)

    def _give_up(self, goal, why) -> None:
        logger.warning(f"[steer] {goal.where!r} not found on the map ({why}); searching the list")
        self.given_up, self.tab = True, None

    def _did(self, goal, what) -> ActivityResult:
        return ActivityResult(WORKING, {"did": f"{what} (start {self.starts}, swipe {self.swipes})"},
                              detail=str(goal))


def _inside(at, frame, box) -> bool:
    return (box[0] * frame.width <= at[0] <= box[2] * frame.width
            and box[1] * frame.height <= at[1] <= box[3] * frame.height)
