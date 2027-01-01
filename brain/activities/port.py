"""The port overworld: the one world where a building can be entered.

WHY THIS EXISTS, AND WHAT IT REPLACES. It was `AshoreActivity`, which served the port
overworld AND the village — two worlds that afford nothing in common. A port has the ☰, the
globe and the building list; a village is a chromed screen with a back arrow and the
Explore/Gifting/Loot/Recruit/Barter menu, and none of the three. That forced the only
per-world capability declarations in the codebase:

    CAN_START = {"port_overworld": ("OPEN_WORLD_MAP", "ENTER_BUILDING"),
                 "village":        ("EXIT_BUILDING",)}

An activity that must ask WHICH WORLD IT WOKE UP IN before it can say what it can do is two
activities sharing a name (user, 2026-09-11: *"village having a AshoreActivity seems odd ...
consistent both would need its own activity"*). Every other activity is named by a state the
classifier emits; there was never an `ashore` state.

The village half needed nothing: `VillageActivity` already declared
`CAN_START = ("EXIT_BUILDING",)` and `LEADS_TO {"EXIT_BUILDING": "sea"}`, so those entries
were a duplicate, not a dependency. It now answers `ArriveAshore` at its own screen, which is
the same rule stated once — THE ACTIVITY THAT OWNS A SCREEN IS THE ONE THAT SAYS YOU HAVE
ARRIVED ON IT.

WHAT THE SPLIT FIXES ON ITS OWN. `ReadHold` reads the fleet panel from behind the ☰, and a
village has no ☰. `AshoreActivity` declared `GOALS = (ArriveAshore, ReadHold)` for BOTH its
worlds, so routing answered "already where the work happens" at a village, handed the read to
an activity that could not do it, and got BLOCKED back. Live 2026-08-29 at Svear that was dead
on tick 2, before touching the game. `ReadHold` is not served here for the village any more,
so the same order now routes OUT to the sea, where the hamburger exists.

WHAT IT NOW OWNS. The port's work moved out of `actions/sail_actions.py` into
`actions/port_panel.py` (2026-09-11) — the tab strip, the building list, the nameplate over a
door, the port map as the last way in — and the intent dispatcher asks `enter_building` below
instead of importing a reader by name. It had accumulated among the SAILING primitives for
the plain reason that the port overworld was the only world with no activity to own it.

WHAT IS STILL WRONG, and unchanged by that move. `tap_building_entry` claims to tap ONCE and,
in that one call, checks for a nameplate, selects the Buildings tab (trying each candidate and
verifying by re-reading the list), reads the menu, pages it up to four times, opens the port
map, and taps. Two nested loops inside a primitive the dispatcher calls to make one
transition. It has already misfired: at Bordeaux the Tasks tab was showing and the fuzzy match
hit the word "market" inside a QUEST OBJECTIVE.

Flattening it into one action per tick is a SEPARATE change and needs the dispatcher to carry
a progress marker, because `_screen_signature` returns the family verdict on a port (0.9998)
— so a tab switch or a scroll leaves it identical, the in-flight guard reads the tap as lost,
and `_MAX_RETRIES` ends the goal after three such ticks. `_INTENT_SETTLE_S` would also charge
ENTER_BUILDING's 20s to every scroll.

Those are CONTEXTS of this screen, in the market's sense: which of Tasks / Buildings / Players
is lit, the location pin that toggles independently of those three
(`memory/port-tab-strip-two-can-be-lit`), whether a building nameplate is up, whether the
wanted row is below the fold. See `docs/activity_architecture.md` §6.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from loguru import logger

from brain.activities.sea import ArriveAshore, ReadHold, read_the_hold
from brain.dispatcher import ActivityResult, FINISHED, WORKING

STATE = "port_overworld"


# A BUILDING'S OWN MENU PAGES ARE STILL THE BUILDING. Each item in a building's left menu opens
# a page titled with the ITEM, not the building, so perceive reads `sub_menu:invest` — a name
# that says nothing about the Bureau. Measured on the 2026-12-08 recording at Manila: the
# overworld, then `building:bureau` (title "Bureau"), then `sub_menu:invest` (title "Invest").
#
# Only pages SEEN on screen are listed. A building with no entry is just its landing page,
# and a page missing from its entry costs one Back to the landing page, which is then
# recognised — never a wrong verdict. The market's and the harbour's are their activities'
# `SERVES`, pinned equal by a test rather than imported, because those modules import this one.
_SCREENS_OF = {
    "market": ("building:market", "sub_menu:market", "sub_menu:purchase", "sub_menu:sell"),
    "harbor": ("building:harbor", "building:harbour",
               "sub_menu:harbor", "sub_menu:harbour", "sub_menu:departure",
               "sub_menu:supply"),
    "bureau": ("building:bureau", "sub_menu:invest"),
    # The title is "Immigration Office"; perceive names it by the word it knows.
    "immigration office": ("building:office",),
}
_SPELLINGS = {"harbour": "harbor", "office": "immigration office"}


def building_key(name: str) -> str:
    """One spelling per building: lowercase, and the harbour by its American name."""
    key = " ".join((name or "").lower().split())
    return _SPELLINGS.get(key, key)


def screens_of(name: str) -> tuple:
    """Every state that is INSIDE `name`: its landing page and its own menu pages."""
    key = building_key(name)
    return _SCREENS_OF.get(key, (f"building:{key}",))


@dataclass(frozen=True)
class EnterBuilding:
    """Be inside the building called `name` — any building, by the name the game shows.

    A CONDITION, NOT A ROUTE (Guiding Principle #8). It says nothing about how: leaving the
    building we stand in is the dispatcher's routing, and getting in is the port's
    `enter_building` — the nameplate over the door when the character stands by it, else
    the building list in the right panel, paged down until the name shows, else the port map.

    `met` is read off the screen on every consult, so being inside already — the bot was
    left in the Bureau, or the user walked it there — costs no tap at all.
    """
    name: str

    def met(self, state: Any) -> bool:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        return where in screens_of(self.name)

    def __str__(self) -> str:
        return f"enter the {building_key(self.name)}"


def enter_building(name: str, frame=None) -> dict:
    """Take one step toward being inside `name`. The port's own entry point.

    THE DISPATCHER ASKS THE PORT, NOT A PRIMITIVE (user, 2026-09-11: *"dispatcher should not
    know about tap building entry, that is the PortActivity's responsibility"*). It used to
    `from actions.sail_actions import tap_building_entry` inside `dispatch()`, which named a
    port-specific reader from the layer that is supposed to know only which world handles
    what. Now it names the port, and how a port lets you in is the port's business.

    Returns what the tap reported: {tapped, via, position, reason}. `tapped` means a control
    was pressed, NOT that we are inside — entering takes a walk across the port and there is
    no local signal telling "walking" from "the tap missed", so the next perceive answers.
    """
    from actions.port_panel import tap_building_entry
    # FORWARD WHAT WE WERE GIVEN, and nothing more. Passing `frame=None` explicitly changes
    # the call the reader sees, which is what several stubs assert on — and a dispatch has no
    # tick frame to hand down anyway, so the reader captures its own.
    return (tap_building_entry(name, frame) if frame is not None
            else tap_building_entry(name)) or {}


@dataclass(frozen=True)
class WaitAshore:
    """Stand in port until a moment, a `time.time()` stamp. The dispatcher does the waiting."""
    until: float
    why: str = ""

    def __str__(self) -> str:
        return f"wait in port for {self.why or 'the time to come'}"


# A long wait is broken up, so a notice or the idle lock is met on the way and not at the end.
_LONGEST_WAIT_S = 600.0


def wait_until(goal: Any, port: Any = None) -> ActivityResult:
    """One look at the clock for a goal with an `until`. The dispatcher does the waiting."""
    left = goal.until - time.time()
    if left <= 0:
        return ActivityResult(FINISHED, {"port": port}, detail=f"{goal}: it is time")
    return ActivityResult(WORKING, {"port": port, "waiting_s": int(left),
                                    "checkback_s": min(left, _LONGEST_WAIT_S)},
                          detail=f"{goal} ({left / 60:.0f} min to go)")


class PortActivity:
    """The port overworld. Says you have arrived, and reads the hold.

    NARROW BY CONSTRUCTION, and deliberately so: it declares `GOALS`, so `_pick` resolves it
    only for those two orders and the port's ordinary behaviour is unchanged — no activity
    for a `Hold`, so the dispatcher asks the task runner for a goal and dispatches an intent.
    The dispatcher's own comment says why that must not be short-circuited.
    """

    name = "port"

    SERVES = (STATE,)

    # WHAT THIS WORLD CAN BEGIN. The globe opens the world map; the building list is the way
    # into a building. Both are transitions, and both are the dispatcher's to perform — an
    # activity declares that they are POSSIBLE here, never takes them.
    #
    # A flat tuple again, which is the point of the split: there is one world now, so there
    # is one answer.
    CAN_START = ("OPEN_WORLD_MAP", "ENTER_BUILDING")

    # ...AND WHERE IT LANDS, for the half that has a single destination. ENTER_BUILDING is
    # parameterised and lands in whichever building was asked for, so it declares none; the
    # router already treats every building and sub-menu as one hop from a world that can
    # start it.
    LEADS_TO = {"OPEN_WORLD_MAP": "world_map"}

    GOALS: tuple = (ArriveAshore, ReadHold, WaitAshore)

    def work(self, goal: Any, state: Any) -> ActivityResult:
        where = getattr(state, "state", None) or getattr(state, "location", None)
        port = getattr(state, "port", None)
        logger.info(f"[port] {goal} — {where!r}{f' at {port}' if port else ''}")

        if isinstance(goal, ReadHold):
            return read_the_hold(where, port)

        if isinstance(goal, WaitAshore):
            return wait_until(goal, port)

        # ARRIVAL IS AN OBSERVATION, NOT AN ACTION. Being on this screen IS the answer, so
        # there is nothing to do but say so. `voyage_runner` reads the port out of `observed`
        # to record where the voyage ended, which is why it is carried here rather than left
        # to the next perceive.
        #
        # This is the shape that argues the goal should carry its own done-condition and need
        # no activity at all (`docs/the_plan_is_a_checklist.md`); until it does, something has
        # to answer, and the activity that owns the screen is the right something.
        return ActivityResult(FINISHED, {"port": port, "state": where},
                              detail=f"ashore at {port or where}")
