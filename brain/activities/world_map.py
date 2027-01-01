"""The world map: choose a destination and commit to it. One action per tick.

It replaces the map half of `open_world_map` (151 lines, two nested loops) and of
`_try_port_search` / `_try_village_search`. Those did five jobs at once — waking an OS lock,
exiting a building, refusing a village, tapping, and verifying — and four of them belong
elsewhere now: the bootstrap establishes position, the clearing activities peel interruptions,
and the dispatcher perceives after every action. What is left is the map's own work.

FINDING A PLACE: the map is steered to it (`map_steering`). When that does not find it, the list,
in order of cost (memory: look-first-then-type-never-scroll):

    1. LOOK — is it already in the OmniParser results, on the map or in the open rail?
    2. TYPE a prefix into the search box. Typing is FASTER than scrolling.
    3. SCROLL — the BACKUP, for when the soft keyboard breaks the search.

Searching CHANGES the screen it is searching: the keyboard covers the lower half of the map,
so a search that runs before looking degrades the very read that would have succeeded. That
is why the free read is first and why the scroll exists at all.

PORTS AND VILLAGES ARE ON DIFFERENT TABS, and the left rail is whichever tab is lit — so the
tab is READ before the rail is touched, never assumed. Not doing that is how "Barc" was typed
into the Explore rail and came back with `carved horn`, and how the VILLAGE icon was learned
and persisted as the port-list icon (memory: world-map-state-dies-with-the-map).
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from loguru import logger

from brain import world_map_context as _ctx
from brain.dispatcher import (ActivityResult, BLOCKED, FINISHED, UNREAD, UNRECOGNISED,
                              WORKING)


@dataclass(frozen=True)
class ChooseDestination:
    """Select `where` on the world map and commit to it.

    `kind` is 'port', 'village' or 'route' — it decides which TAB the rail belongs to, which
    is a fact about the game, not about this bot: ports are on Port, villages on Explore,
    saved routes on Route.
    """
    where: str
    kind: str = "port"
    ends_at: str = ""          # a saved route only: where it has to end

    def __str__(self) -> str:
        return f"choose {self.kind} {self.where!r} on the world map"

    @property
    def reached_by(self) -> str:
        if self.kind == "route":
            return (f"tapping {self.where!r} in the list of saved routes, which the Route tab shows, "
                    "and then Move")
        return (f"tapping {self.where!r}, on the map itself or in the list of {self.kind}s at the "
                "left, and then the button that sails there")


@dataclass(frozen=True)
class RemoteCheck:
    """Read a village's trade list from the world map, without sailing to it.

    A UI RECIPE, NOT A BUSINESS TASK. It opens Village Info, switches Base -> Barter, and
    scrolls a list — a sequence of screen operations whose only product is a reading. The
    test is not "is it complicated?" (buying materials is at least as involved and nobody
    doubts that is the market's) but "is it about the SCREEN or the MISSION?".

    What would make it the mission's: deciding WHICH village to check, or whether the ratio
    is worth sailing for. Neither happens here. See docs/activity_as_context.md §14.3.
    """
    village: str
    good: Optional[str] = None      # the good whose materials must be complete before stopping

    kind: str = "village"           # so `to_intent` puts us on the Explore tab
    where: str = ""                 # filled from `village` below

    def __post_init__(self):
        object.__setattr__(self, "where", self.village)

    def __str__(self) -> str:
        return f"remote-check {self.village!r}" + (f" for {self.good!r}" if self.good else "")

    @property
    def reached_by(self) -> str:
        return (f"tapping {self.village!r}, on the map itself or in the list of villages at the left, "
                "and reading the Barter tab of the info panel that opens")


@dataclass(frozen=True)
class ReadEventSchedule:
    """Read the world map's Trade Event Schedule — which cities have events, and when.

    A reading, not a decision. Which event is worth sailing for depends on the CARGO and the
    mission, and belongs to the task runner: naming a category by hand once sent the fleet
    after goods it was not carrying (memory: trade-event-selling-flow).
    """
    kind: str = "port"          # the schedule button lives on the Port tab
    where: str = ""

    def __str__(self) -> str:
        return "read the trade event schedule"

    @property
    def reached_by(self) -> str:
        return "tapping the Trade Event Schedule button and reading the table that opens"


@dataclass(frozen=True)
class CheckForBoom:
    """Is a boom on, and where, for what, at what price, with how much still to be bought?"""
    kind: str = "port"
    where: str = ""

    def __str__(self) -> str:
        return "look for a boom"

    @property
    def reached_by(self) -> str:
        return "tapping the 'Boom occurred in' notice at the top of the map and reading the City " \
               "Info it opens"


@dataclass(frozen=True)
class ReadBoomOffer:
    """What a unit of the booming good sells for, and which ports or villages it comes from."""
    good: str
    kind: str = "trade"         # the Booming Notice is on the Trade tab
    where: str = ""

    def __str__(self) -> str:
        return f"read the boom's price for {self.good} and where it comes from"

    @property
    def reached_by(self) -> str:
        return "the Trade tab, the '>' beside Booming Notice, and the pin beside the good; both " \
               "windows are then closed by their X"


@dataclass(frozen=True)
class ReadCargoPrices:
    """What `goods`, aboard, sell for at a port in range, without landing there. Kept in `brain.prices`."""
    where: str
    goods: tuple = ()
    kind: str = "port"

    def __str__(self) -> str:
        return f"read what the cargo sells for at {self.where}"

    @property
    def reached_by(self) -> str:
        return f"{self.where} on the Port tab, then Trade and Cargo on its City Info, which is closed by its X; " \
               "never 'Go to City', which changes the course"


@dataclass(frozen=True)
class MoveViaLocationInfo:
    """Depart to `where` through a city pin's Location Info panel.

    A DIFFERENT departure path from the destination panel, and the distinction is load-bearing:
    the row's location pin only OPENS Location Info — it is that panel's gold Move button that
    sails (memory: trade-event-selling-flow).
    """
    where: str
    kind: str = "port"

    def __str__(self) -> str:
        return f"move to {self.where!r} via Location Info"

    @property
    def reached_by(self) -> str:
        return f"opening the info panel of {self.where!r} and tapping Move in it"


@dataclass(frozen=True)
class FindLowPort:
    """The nearest port in sight holding fewer than `below` of our investment points.

    A READING, like the event schedule: it sails nowhere and pays nothing. `skip` names ports
    this run has already dealt with, which the task runner knows and the map cannot show.

    `settled` is where a close look has already found nothing low under the names, in the port
    catalogue's units, so the same covered number is not zoomed in on at every search of a run.

    NEAREST IS BY SEA, from `origin` (the port the fleet is in), and a port more than `reach` days
    away is passed over: the supplies would not last. Without an `origin` it is a straight line.
    """
    skip: tuple = ()
    settled: tuple = ()
    kind: str = "port"
    where: str = ""
    origin: str = ""
    reach: Optional[float] = None
    below: int = 1000                  # 1,000 or 2,000: what a plate can be judged against

    def __str__(self) -> str:
        return f"find the nearest port below {self.below:,} investment points"

    @property
    def reached_by(self) -> str:
        return (f"tapping a port whose number on the map, its investment points, is below "
                f"{self.below:,}; the City Info window that opens confirms it"
                + (f". Not these, they are done with or closed to us: {', '.join(self.skip)}"
                   if self.skip else ""))


def _keyable_query(name: str, limit: int | None = None) -> str:
    """The best thing we can actually type to filter the list down to `name`.

    THE SEARCH MATCHES A SUBSTRING, NOT A PREFIX (user, 2026-09-09: "for Malaga you can type
    laga or lag, it searches for the sub string"). Verified live on the world map: typing
    `laga` left one row, `Málaga`. So the query need not start the name — it only has to
    appear in it, which is what makes an accented name reachable at all.

    AND IT MUST BE TYPEABLE. `adb shell input text` cannot carry a non-ASCII character; the
    input service hands the Binder a null array and throws, which is not a failed search but
    a dead run:

        typing 'Gijó' (prefix of 'Gijón')
        ADB error: java.lang.NullPointerException: Attempt to get length of null array

    Live 2026-09-09, one leg short of Gijón with the Pig aboard.

    CUTTING, NEVER STRIPPING. The game filters on ITS spelling, which keeps the accent, so
    `Gijo` matches nothing — character four is `ó`, not `o`. The longest run of ASCII inside
    the name is both typeable and a true substring of what the game holds:

        Gijón -> 'Gij'      Málaga -> 'laga'     Ávila -> 'vila'
        Malé  -> 'Mal'      Lübeck -> 'beck'     Mérida -> 'rida'

    A name with no ASCII in it at all yields '', and the caller scrolls instead — an empty
    query would CLEAR the filter, which is worse than never typing.
    """
    limit = _PREFIX_LEN if limit is None else limit   # defined below the class
    # "Village" IS IN EVERY VILLAGE'S NAME: the longest run of `Bororó Village` was `Vill`, which
    # filters nothing out (2026-12-31).
    name = str(name or "")
    name = name[:-len(" village")] if name.lower().endswith(" village") else name
    runs, current = [], ""
    for ch in name:
        if ch.isascii():
            current += ch
        else:
            runs.append(current)
            current = ""
    runs.append(current)
    best = max(runs, key=len) if runs else ""
    return best.strip()[:limit]


from brain.activities.map_steering import MapSteering  # noqa: E402
from brain.activities.route_planner import PlanRoute, RoutePlanning  # noqa: E402
from brain.activities.route_planner import step as plan_route_step  # noqa: E402


class WorldMapActivity:
    """Read the tab, find the place, commit. One step per call."""

    name = "world_map"
    SERVES = ("world_map",)

    # The map is a full-screen overlay over the place the fleet is standing in, so the only
    # transition it starts is closing itself. Opening it from here is meaningless.
    CAN_START = ("CLOSE_WORLD_MAP",)

    # CLOSING THE MAP LANDS WHERE WE WERE, and nothing here knows where that was — the map is
    # an overlay over a place it does not record. Declaring no destination is the honest
    # answer: a route may not be planned THROUGH the map, only to it.
    LEADS_TO: dict = {}
    CONTEXT_STATES = _ctx.CONTEXT_STATES
    # What `brain.stuck` asks Claude to choose between when this activity is going round in
    # circles, what the last screen was read as, and the readings corrected for this goal.
    READINGS = _ctx.READINGS
    reading: Optional[str] = None
    read_as: Mapping[str, str] = {}
    go_on = False              # Claude: the goal can be worked on from here, stop insisting
    # What may be done to the map itself when it is the picture that is in the way (user, 2026-12-16).
    MOVES = {"zoom_in": "show the map three times larger: names and numbers that cover each other come "
                        "apart, and fewer ports are in view",
             "nudge": "drag the map a little, so that what is drawn behind the tabs, a button or the "
                      "edge comes out from under it"}
    _zoom = 1.0                # how much larger than the normal level the map is shown
    _tab_taken: Optional[str] = None
    GOALS: tuple = (ChooseDestination, RemoteCheck, ReadEventSchedule, CheckForBoom, ReadBoomOffer, ReadCargoPrices,
                    MoveViaLocationInfo,
                    FindLowPort, PlanRoute)

    _TAB_FOR = {"port": "port", "village": "explore", "route": "route", "trade": "trade"}

    _tick_frame = None
    _list_taps = 0
    _free_taps = 0
    _cargo: Optional[dict] = None       # what a port's Cargo page said, until its card is closed
    _no_notice = False                  # looked once for a boom's notice and saw none
    _BOOM_CONTEXTS = (_ctx.MAP_OPEN, _ctx.LOCATION_INFO, _ctx.DESTINATION_PANEL)
    _offer: Optional[dict] = None       # a boom's price and sources, until its windows are closed
    _events: Optional[list] = None      # the schedule as read, until its card is closed
    _list_opened = False

    def __init__(self, *, context_fn=None, tab_fn=None, require_tab_fn=None,
                 find_fn=None, tap_fn=None, type_fn=None, scroll_fn=None,
                 scroll_panel_fn=None, kb_up_fn=None, kb_dismiss_fn=None,
                 commit_fn=None, panel_for_fn=None, capture_fn=None, open_list_fn=None,
                 read_base_fn=None, switch_tab_fn=None, read_screen_fn=None,
                 merge_fn=None, complete_fn=None, read_events_fn=None,
                 village_list_open_fn=None, port_list_open_fn=None, back_fn=None) -> None:
        self._read_events_fn = read_events_fn
        self._village_list_open_fn = village_list_open_fn
        self._port_list_open_fn = port_list_open_fn
        self._back = back_fn
        self._open_list_fn = open_list_fn
        self._read_base_fn = read_base_fn
        self._switch_tab_fn = switch_tab_fn
        self._read_screen_fn = read_screen_fn
        self._merge_fn = merge_fn
        self._complete_fn = complete_fn
        self._context_fn = context_fn
        self._tab = tab_fn
        self._require_tab = require_tab_fn
        self._find = find_fn
        self._tap = tap_fn
        self._type = type_fn
        self._scroll = scroll_fn
        self._scroll_panel = scroll_panel_fn
        self._kb_up_fn = kb_up_fn
        self._kb_dismiss_fn = kb_dismiss_fn
        self._kb_clears = 0
        self._kb_hygiene = 0
        self._last_rail_sig = None
        self._commit = commit_fn
        # Injectable like every other collaborator here: the default READS THE
        # SCREEN, so tests must be able to answer it without one.
        self._panel_for = panel_for_fn
        self._capture = capture_fn
        self._typed = 0            # typings that LANDED in the box
        self._shortenings = 0      # a filter that came back empty, retyped shorter
        self._cannot_sail = ""           # why the game refused the last course, if it did
        self._panel_closes = 0     # another place's panel, closed so the map
                                   # can be searched — bounded like the rest
        self._type_attempts = 0    # typings SENT — the backstop against a
                                   # keyboard that never accepts anything
        self._pending_query = None
        self._scrolls = 0
        self._rewinds = 0
        self._to_trade_list = 0
        # The remote check accumulates ACROSS TICKS — one screen read, one scroll, repeat.
        # It belongs to this goal, not to the activity: the registry reuses one instance, so
        # screens kept across goals would merge one village's list into another's.
        self._screens: list = []
        self._base: dict = {}
        self._goal_key: Optional[tuple] = None
        self._low = _LowPortSearch()
        self._steering = MapSteering()
        self._route = RoutePlanning()
        self._route_leg: Optional[tuple] = None   # (to, origin) the planning above is for
        self._zoom_set = False     # by this run; the map keeps it from then on
        self._map_level = 1.0      # where the last zoom put the map, through closing it and sailing
        self._back_from_afar = False       # the last step zoomed back in, and may not have
        self._unzoomed = None      # the frame before a zoom that ought to have changed the map

    # ── the one entry point ──────────────────────────────────────────────────
    def work(self, goal: Any, state: Any) -> ActivityResult:
        # The tick's frame, for the helpers that take no state. Cleared implicitly each
        # tick because it is set each tick.
        self._tick_frame = getattr(state, "frame", None)
        self._tab_taken = None
        where = getattr(state, "state", None) or getattr(state, "location", None)
        if where is not None and where not in self.SERVES:
            return ActivityResult(UNRECOGNISED, {"state": where},
                                  detail=f"not on the world map ({where!r})")
        # Check against GOALS, not one class — the world map serves several errands and a
        # second one was added the moment `RemoteCheck` arrived. Naming a single class here
        # is the same drift `SERVES`/`GOALS` exist to prevent.
        if not isinstance(goal, tuple(self.GOALS)):
            return ActivityResult(BLOCKED, {}, detail=f"the world map cannot serve {goal!r}")

        # The attempt counters belong to THIS destination. The registry reuses one activity,
        # so a count kept across goals would report the previous search's attempts as this
        # one's (Guiding Principle #4 — a datum outliving its owner).
        key = (type(goal).__name__, goal.where, goal.kind, getattr(goal, "skip", None),
               getattr(goal, "settled", None), getattr(goal, "origin", None))
        if key != self._goal_key:
            self._low = _LowPortSearch()
            self._steering = MapSteering()
            self._back_to_the_normal_zoom()
            self._goal_key, self._typed, self._scrolls = key, 0, 0
            self._type_attempts, self._pending_query = 0, None
            self._kb_clears = 0
            self._panel_closes = 0
            self._shortenings = 0
            self._kb_hygiene = 0
            self._last_rail_sig = None
            self._list_taps = 0
            self._free_taps = 0
            self._list_opened = False
            self._screens, self._base = [], {}
            self._top_seen = False
            self._rewind_prev = None
            self._rewinds = 0
            self._to_trade_list = 0

        # THE ROUTE PLANNER HIDES THE TABS, so it is asked before the tab is: the planner, its
        # cards and the route list are `brain.activities.route_planner`'s.
        if isinstance(goal, PlanRoute):
            # THE PLANNING BELONGS TO THE LEG, not to the goal in hand. A detour between (a
            # consult, another goal) used to start it over: live 2026-12-18 the route was saved,
            # a detour came, and the fresh planner saw the next Empty Slot and planned again.
            leg = (goal.to, goal.origin)
            if leg != self._route_leg:
                self._route, self._route_leg = RoutePlanning(), leg
            from vision.omniparser import parse_fast_cached
            frame = self._frame(state)
            result = plan_route_step(self._route, self, goal, frame,
                                     list(parse_fast_cached(frame)))
            if getattr(result, "status", None) in (FINISHED, BLOCKED):
                self._route_leg = None              # done with: the next plan starts afresh
            return result

        # THE TAB BEFORE THE RAIL. The rail belongs to whichever tab is lit, so touching it
        # first is reading another list's rows. But the tab is only a MEANS: not being able to
        # read it stops nothing that this goal does not need it for (`_shows_what_is_needed`).
        # A village is steered to on the Port tab first (`map_steering`).
        wanted_tab = self._steering.tab or self._TAB_FOR.get(goal.kind, "port")
        # THE SCHEDULE'S BUTTON IS ON THE PORT AND THE EXPLORE TAB, and a panel at the right leaves it
        # clear: changing the tab only shut the village panel (user, 2026-12-31).
        in_reach = isinstance(goal, ReadEventSchedule) and self._shows_what_is_needed(goal)
        if not in_reach and not self._ensure_tab(wanted_tab, goal):
            return ActivityResult(UNREAD, {"tab": wanted_tab},
                                  detail=f"could not select the {wanted_tab!r} tab — refusing "
                                         "to read another tab's rail")

        # THE KEYBOARD IS PUT AWAY BEFORE THE CONTEXT IS DECIDED (user, 2026-09-03).
        #
        # It was first placed inside `_on_list`, which was too late — that path is never
        # reached, because the keyboard defeats the CONTEXT CLASSIFIER itself. `_village_list_open`
        # reads the left panel, the keyboard covers it, so an OPEN list reads as `map_open`:
        #
        #     11:07:59  destination_list -> _on_list      types 'San ', keyboard comes up
        #     11:08:19  map_open -> _on_map               "not on screen — opening the list"
        #     11:08:31  map_open -> _on_map               ...and the rail tap TOGGLES IT SHUT
        #
        # San Village was in that list the whole time — the user watched the typing land and
        # the row appear — and the bot closed the list instead of tapping it, twice over.
        # A tap issued then is consumed dismissing the IME rather than selecting anything.
        #
        # So it is asked here, before `where` is turned into a context and before anything is
        # read or tapped.
        #
        # LOOK AT THE LIST WHEN THE KEYBOARD IS GONE (user, 2026-09-03). This used to be
        # conditioned on the TYPING BUDGET as well, and that left a hole in precisely the
        # state the guard exists for: typing SUCCEEDS, `_typed` reaches its max, the keyboard
        # is still up over the list it just filtered — and the guard switches off. `_on_list`
        # then looks (line ~341) at rows the IME is covering, finds nothing, and falls through
        # to scrolling the map for a port sitting in plain view. Whether we may type again has
        # no bearing on whether we can SEE; the budget belonged to the retype, not to the look.
        #
        # `_kb_hygiene` alone bounds it, so the poisoned-query recovery in `_on_list` — which
        # dismisses AND resets the attempts — is still reached once these are spent.
        if self._kb_hygiene < _MAX_KB_HYGIENE and self._keyboard_is_up():
            # LOOK BEFORE DECIDING THE KEYBOARD IS IN THE WAY. The filtered list renders
            # ABOVE the IME, so typing a query and seeing its one matching row is the normal,
            # successful case — and this gate used to spend that tick hiding the keyboard
            # instead of tapping the row.
            #
            # Live 2026-09-15 hunting Bordeaux: 'bord' was typed, the list filtered to a
            # single starred row reading 'Bordeaux' at (234,198), and the gate fired anyway.
            # The dismissal then took the map with it, so the query and the row went too and
            # the next tick began again from sea.
            #
            # `_find_on_screen` is the same reader `_on_list` uses to decide whether to tap,
            # so this asks the question that handler is about to ask rather than a new one.
            visible = None
            where, kind = getattr(goal, "where", None), getattr(goal, "kind", None)
            if where and kind:
                try:
                    visible = self._find_on_screen(where, kind, in_list=True)
                except Exception as exc:      # noqa: BLE001 — unreadable is not "visible"
                    logger.debug(f"[world_map] could not look past the keyboard: {exc}")
            if visible:
                logger.info(f"[world_map] the keyboard is up but {where!r} is already "
                            f"readable @ {visible} — looking, not hiding")
            else:
                self._kb_hygiene += 1
                logger.info("[world_map] the soft keyboard is up and the destination is not "
                            f"readable — putting it away ({self._kb_hygiene}/"
                            f"{_MAX_KB_HYGIENE}); it covers the list, so an open list reads "
                            "as a bare map")
                self._dismiss_keyboard()
                return ActivityResult(WORKING, {"did": "put the keyboard away"},
                                      detail=str(goal))

        self.reading = self._classify(state)
        local = self.read_as.get(self.reading, self.reading)      # see `brain.stuck`
        # Remember that the rail opened at all: the icon that produced it is settled, and a
        # later failure must not send the search back to a different icon.
        if local in (_ctx.DESTINATION_LIST, _ctx.ROUTE_LIST):
            self._list_opened = True

        if isinstance(goal, FindLowPort) and local in self._LOW_PORT_HANDLERS:
            handler = self._LOW_PORT_HANDLERS[local]
            logger.info(f"[world_map] {local} -> {handler.__name__}")
            return handler(self, goal)

        if isinstance(goal, CheckForBoom) and local in self._BOOM_CONTEXTS:
            return self._look_for_a_boom(goal)
        if isinstance(goal, ReadBoomOffer) and local in self._BOOM_CONTEXTS:
            return self._read_the_boom_offer(goal)
        if isinstance(goal, ReadCargoPrices) and local in self._BOOM_CONTEXTS:
            return self._read_the_cargo_prices(goal)

        if in_reach and local != _ctx.EVENT_SCHEDULE:
            return self._open_the_schedule(goal)

        entry = self._HANDLERS.get(local)
        if entry is None:
            return ActivityResult(UNRECOGNISED, {"state": where, "context": local},
                                  detail=f"no world-map screen matched ({local})")
        handler, serves = entry

        # THIS SCREEN DOES NOT ANSWER THIS ERRAND — SO DO NOT ACT ON IT.
        #
        # A context the errand cannot use is one of two things, and from here they look the
        # same: a screen a stray tap opened, or a MISREAD. Tapping Back commits to the first
        # reading. When it is the second, the tap leaves the very screen the errand needed —
        # live 2026-08-29 a port's info panel read as EVENT_SCHEDULE and the back-out walked
        # off the panel carrying Move, so the course could never be committed.
        #
        # The activity has no way to tell them apart, and it does not have to. It never
        # tapped the Trade Event button, so it has no business handling that dialog either
        # way. Hand back instead: UNRECOGNISED ends the attempt now and the dispatcher
        # regains bearings with a fresh perceive, which is where an unexpected screen is
        # someone's job (memory: lost-means-reorient-not-reread).
        if not isinstance(goal, serves):
            logger.info(f"[world_map] {local} does not answer {goal!r} — lost, handing back")
            return ActivityResult(UNRECOGNISED,
                                  {"state": where, "context": local},
                                  detail=f"{local} cannot serve {goal} — not acting on it")

        logger.info(f"[world_map] {local} -> {handler.__name__}")
        return handler(self, goal)

    def on_tick_frame(self, frame) -> None:
        self._tick_frame = frame

    def on_dialog(self, dialog, goal):
        """First refusal on a card over the map: the route planner's for PlanRoute, and the event
        schedule for the errand that opened it."""
        if isinstance(goal, ReadEventSchedule):
            return self._on_schedule_card(goal, dialog)
        if isinstance(goal, ReadBoomOffer):
            return self._read_the_boom_offer(goal)
        if not isinstance(goal, PlanRoute) or self._goal_key is None:
            return None
        from vision.omniparser import parse_fast_cached
        frame = self._frame()
        return self._route.on_card(goal, frame, list(parse_fast_cached(frame)))

    # ── one handler per context state ────────────────────────────────────────
    def _on_map(self, goal: ChooseDestination) -> ActivityResult:
        """LOOK FIRST. If the place is already drawn on the map, tap it — no rail, no
        keyboard, no state change. This is the step the port path never had.

        BUT ONLY ONCE. The free read scans the whole map, and the map is covered in text that
        is not a port: live 2026-08-29 something at (1484,494) matched 'Amsterdam', and
        tapping it opened the EVENT SCHEDULE. The screen-goal guard caught that and backed
        out — and the next tick read the same frame, found the same thing, and tapped it
        again.

        A look that does not pay off is not evidence to look harder. After one unrewarded tap
        the rail is used instead, which is searchable and cannot be mistaken for scenery.

        SINCE 2026-12-21 THE MAP IS STEERED TO THE PLACE FIRST (user), and the list is what is
        left when that does not find it: see `brain.activities.map_steering`.
        """
        if isinstance(goal, ReadEventSchedule):
            return self._open_the_schedule(goal)
        if isinstance(goal, (ChooseDestination, RemoteCheck)) and goal.kind in ("port", "village"):
            steered = self._steering.step(self, goal, self._frame())
            if steered is not None:
                return steered
        found = self._find_on_screen(goal.where, goal.kind) if self._free_taps < _MAX_FREE_TAPS \
            else None
        if found:
            self._free_taps += 1
            logger.info(f"[world_map] {goal.where!r} is already on screen @ {found} — tapping")
            self._tap_at(*found)
            return ActivityResult(WORKING, {"did": f"tapped {goal.where} on the map"},
                                  detail=str(goal))
        # A QUERY WE TYPED THAT FOUND NOTHING IS A WRONG QUERY, NOT A CLOSED LIST.
        #
        # The game filters on ITS spelling and we type OURS, and the two differ wherever the
        # name carries an accent: the port is `Gijón`, our KB and the map OCR both flatten it
        # to `Gijon`, and the prefix `Gijo` matches nothing because character four is `ó`.
        # The list then holds ZERO rows — and an empty list looks exactly like no list, so
        # this branch re-opened it, which TOGGLES the rail shut. Live 2026-09-06:
        #
        #     typing 'Gijo' (prefix of 'Gijon') — attempt 1/4, 0/2 landed
        #     'Gijon' is not on screen — opening the list          (x3)
        #     NOTHING CHANGED for 3 ticks ... choose port 'Gijon'
        #
        # The box read `gijo` with the rows below it empty and the map showing through. Every
        # "is the list open?" check says no, because they all look for the search FIELD and
        # the parse returned only the 58px word we typed — undetectable exactly when it
        # matters. So the screen cannot answer this one; our own RECORDED INTENT can. We know
        # we typed, and we know nothing came back.
        #
        # Shortening is the remedy because a shorter prefix is a SUPERSET: it cannot exclude
        # the destination, only filter less. An accent can sit anywhere in a name — `Málaga`
        # fails at two, `Ávila` at one — so this walks down rather than guessing a safe length.
        if self._typed and self._shortenings < _MAX_SHORTENINGS:
            return self._retype_shorter(goal)

        logger.info(f"[world_map] {goal.where!r} is not on screen — opening the list")
        self._open_list(goal)
        return ActivityResult(WORKING, {"did": "opened the destination list"}, detail=str(goal))

    def _retype_shorter(self, goal) -> ActivityResult:
        """The filter came back empty: type one letter less of the name."""
        self._shortenings += 1
        shorter = self._query_for(goal)
        logger.info(f"[world_map] the filter for {goal.where!r} came back empty — its "
                    f"name is spelled differently in the game (an accent, most likely), "
                    f"so retyping the shorter {shorter!r} "
                    f"({self._shortenings}/{_MAX_SHORTENINGS})")
        self._pending_query = shorter
        self._typed = self._type_attempts = 0
        self._type_prefix(shorter)
        return ActivityResult(WORKING, {"did": f"typed {shorter!r}"}, detail=str(goal))

    def _query_for(self, goal) -> str:
        """What to type for this goal now, after any shortening."""
        return _keyable_query(goal.where, limit=max(1, _PREFIX_LEN - self._shortenings))

    def _settle_last_typing(self) -> None:
        """Count the previous typing only if the box now holds it. Never raises."""
        prefix, self._pending_query = self._pending_query, None
        if not prefix:
            return
        try:
            from actions.sail_actions import search_box_holds
            landed = search_box_holds(prefix, self._frame())
        except Exception as exc:                   # noqa: BLE001 — unknown is not "landed"
            logger.debug(f"[world_map] could not read the search box: {exc}")
            return
        if landed:
            self._typed += 1
            logger.info(f"[world_map] the box holds {prefix!r} — the search is filtered")
        else:
            logger.info(f"[world_map] {prefix!r} never reached the box — not spending the "
                        "attempt on a typing that did not land")

    def _on_list(self, goal: ChooseDestination) -> ActivityResult:
        """The rail is open. Make sure it is OURS, then look, then type, then scroll.

        A RAIL IS NOT THE RAIL WE WANT. The Explore tab has four icons and each opens its own
        list; a village goal needs the second one. Looking at whatever happens to be open is
        how the bot read its own leftover query out of another list's search box and called it
        the village (live 2026-08-29). Which list is open is checked BEFORE its contents are
        believed — the same order as reading the tab before the rail.
        """
        # BOTH LISTS ARE VERIFIED, not just the village one (user, 2026-09-01). This asked
        # "is the village list open?" for a village goal and took the classifier's word for a
        # port goal — so when a bare map was wrongly called `destination_list`, the port path
        # went straight to reading and typing into a list that was not there, and the prefix
        # landed on the MAP at frames 100 and 103. The village branch existed because that
        # case had bitten once; the port one had not yet.
        if not self._list_is_open_for(goal.kind):
            logger.info(f"[world_map] the {goal.kind} list is not open — opening it before "
                        "reading it")
            self._open_list(goal)
            return ActivityResult(WORKING, {"did": f"opened the {goal.kind} list"},
                                  detail=str(goal))

        found = self._find_on_screen(goal.where, goal.kind, in_list=True)
        if found:
            logger.info(f"[world_map] {goal.where!r} is in the open list @ {found} — tapping "
                        "without searching")
            self._tap_at(*found)
            return ActivityResult(WORKING, {"did": f"tapped {goal.where} in the list"},
                                  detail=str(goal))

        # A TYPING IS SPENT WHEN THE QUERY IS IN THE BOX, not when the tap was sent (user,
        # 2026-09-01). `self._typed += 1` recorded that we had PERFORMED a type — a stored
        # conclusion — and nothing ever asked whether the text arrived. Live 2026-09-01 the
        # bare map was mistaken for an open list, both attempts were typed INTO THE MAP at
        # frames 100 and 103, and when the real list finally opened at frame 108 the budget
        # was gone: the search could only scroll, six times, and never reached Barcelona.
        #
        # Typing is the recovery, so burning it on a fumbled tap disables the remedy exactly
        # when something has already gone wrong. The box shows the query, so this is a
        # question the screen answers.
        self._settle_last_typing()
        # A QUERY THAT IS ALREADY IN THE BOX IS NOT TYPED AGAIN (user, 2026-09-03).
        #
        # `_type_prefix` taps the search field and types with clear_first, so retyping WIPES
        # the box and un-filters the list — undoing the very filter that was about to show the
        # destination. Live 2026-09-03 hunting Faro:
        #
        #     11:54:27  'Faro' not found      -> typing (1/4, 0/2 landed)
        #     11:54:53  typing (2/4, 1/2 landed)   the query had LANDED; this cleared it
        #     11:56:54  'Faro' is in the open list @ (209,200) — tapping
        #
        # It got there in the end, two minutes and a wasted filter later. `_MAX_TYPED` allowed
        # a second typing whether or not the first worked, and "did it work?" is a question
        # the box answers — `search_box_holds` is already how `_settle_last_typing` counts it.
        #
        # So: look, and if the filter is already applied, look again or scroll. Never retype a
        # query that is sitting in the box.
        already = False
        try:
            from actions.sail_actions import search_box_holds
            # THE SAME QUERY WE TYPE, or the check answers about a query nobody sent.
            # `goal.where[:_PREFIX_LEN]` is `Gijó`; `_keyable_query` types `Gij`, because
            # the keyboard cannot send the accent. Comparing one against the other says
            # "not typed yet" for every accented port, and the remedy for not-yet-typed is
            # to retype — which taps the box and CLEARS the filter that was already showing
            # the row. Live 2026-09-09 at frames 91 and 94, twice, and the voyage ended at
            # Porto.
            already = search_box_holds(self._query_for(goal), self._frame())
        except Exception as exc:                   # noqa: BLE001 — unknown is not "already"
            logger.debug(f"[world_map] could not read the search box: {exc}")
        if already:
            logger.info(f"[world_map] the box already holds the query for {goal.where!r} — "
                        "the list is filtered; not retyping, which would clear it")
            # AN EMPTY LIST UNDER OUR QUERY IS A WRONG QUERY here as on the bare map (see
            # `_on_map`). Live 2026-12-13: the game writes `Gdańsk`, so `Gdan` matches nothing.
            if self._filter_is_empty() and self._shortenings < _MAX_SHORTENINGS:
                return self._retype_shorter(goal)
        if (not already and self._typed < _MAX_TYPED
                and self._type_attempts < _MAX_TYPE_ATTEMPTS):
            self._type_attempts += 1
            prefix = self._query_for(goal)
            if not prefix:
                logger.info(f"[world_map] nothing in {goal.where!r} can be typed — "
                            "scrolling the list instead")
                self._open_list(goal)
                return ActivityResult(WORKING, {"did": "opened the destination list"},
                                      detail=str(goal))
            logger.info(f"[world_map] typing {prefix!r} (of {goal.where!r}) "
                        f"— attempt {self._type_attempts}/{_MAX_TYPE_ATTEMPTS}, "
                        f"{self._typed}/{_MAX_TYPED} landed")
            self._pending_query = prefix
            self._type_prefix(prefix)
            return ActivityResult(WORKING, {"did": f"typed {prefix!r}"}, detail=str(goal))

        # A SWIPE OVER THE SOFT KEYBOARD IS TYPING, NOT SCROLLING. This branch used to say
        # "the keyboard may be in the way" and then swipe anyway. On a phone the keyboard
        # covers the lower half, so (300,700) lands on the keys and GLIDE-TYPES: live
        # 2026-08-30 the search box went from 'gijo' to 'gijo aww awwawwaww', one 'aww' per
        # scroll. Every retry made the query worse, so the port could never surface and the
        # leg ended "looked, typed and scrolled" having sabotaged its own search.
        #
        # The keyboard is not something to work around by feel — the OS says whether it is
        # up. Put it away, and retype: `_type_search_prefix` clears the box, which is what
        # removes the junk already in it.
        if self._kb_clears < _MAX_KB_CLEARS and self._keyboard_is_up():
            self._kb_clears += 1
            logger.info(f"[world_map] the soft keyboard is up — putting it away before "
                        f"looking again ({self._kb_clears}/{_MAX_KB_CLEARS}); a swipe over it "
                        f"would type, not scroll")
            self._dismiss_keyboard()
            # The query may be poisoned; a retype clears the box. Reset the ATTEMPTS too —
            # keeping them would leave the retype unable to run, which is the whole point of
            # having put the keyboard away.
            self._typed = self._type_attempts = 0
            self._pending_query = None
            return ActivityResult(WORKING, {"did": "put the keyboard away"}, detail=str(goal))

        # A SWIPE THAT MOVED NOTHING IS THE END OF THE LIST, NOT A REASON TO SWIPE AGAIN
        # (user, 2026-09-03). This branch used to swipe and report the fixed string "scrolled
        # the list" — so it could not tell a list that was paging from one that was not moving,
        # and the report carried nothing that changed. Live 2026-09-03 it swiped five times at
        # Faro and the stall guard ended the mission for three indistinguishable ticks.
        #
        # The building list has had this test since 2026-08-19 and `explore_port` has its own
        # copy; the live path was the one without it. Now all three ask
        # `actions.ui.lists.signature`. This activity does one action per tick, so it compares
        # ACROSS ticks rather than looping.
        sig = self._rail_signature()
        if sig is not None and sig == self._last_rail_sig:
            logger.info(f"[world_map] the rail did not move on the last swipe — "
                        f"{goal.where!r} is not in the {goal.kind} list")
            return ActivityResult(BLOCKED, {"where": goal.where},
                                  detail=f"{goal.where!r} is not in the {goal.kind} list — "
                                         "the list stopped moving")
        if self._scrolls < _MAX_SCROLLS:
            self._scrolls += 1
            logger.info(f"[world_map] the search did not surface {goal.where!r} — scrolling "
                        f"({self._scrolls}/{_MAX_SCROLLS})")
            self._last_rail_sig = sig
            self._scroll_list()
            # The count goes in the report so consecutive scrolls are DISTINGUISHABLE: the
            # stall guard compares what a step amounted to, and "scrolled the list" every time
            # reads as a step that changed nothing.
            return ActivityResult(WORKING, {"did": f"scrolled the list ({self._scrolls})"},
                                  detail=str(goal))

        return ActivityResult(BLOCKED, {"where": goal.where},
                              detail=f"{goal.where!r} is not in the {goal.kind} list — "
                                     "looked, typed and scrolled")

    def _filter_is_empty(self) -> bool:
        """Does the open list show no rows? Never raises; cannot tell is "no"."""
        try:
            from actions.sail_actions import filtered_list_is_empty
            return filtered_list_is_empty(self._frame())
        except Exception as exc:                   # noqa: BLE001 — unknown is not "empty"
            logger.debug(f"[world_map] could not read the list: {exc}")
            return False

    def _on_panel(self, goal: ChooseDestination) -> ActivityResult:
        """A destination is selected and the commit control is showing. Tap it and finish —
        where that leaves us is the next perceive's business, not a claim to make here."""
        if goal.kind == "route" and goal.ends_at:
            # A SAVED ROUTE IS A NAME, AND WHAT STANDS UNDER IT CAN CHANGE. Live 2026-12-29
            # 'Sailing Route 4', kept for Qashqai Village, had been changed in the game to end at
            # Ohlone, and the fleet crossed the Pacific. The panel names the end: read it first.
            from brain.sail_runner import _same_place
            from vision.region_detectors.route_planner import route_end
            from vision.omniparser import parse_fast_cached
            end = route_end(parse_fast_cached(self._frame()))
            if not end:
                return ActivityResult(UNREAD, {"where": goal.where},
                                      detail=f"cannot read where {goal.where!r} ends")
            if not _same_place(end, goal.ends_at):
                return ActivityResult(BLOCKED, {"where": goal.where, "ends_at": end},
                                      detail=f"{goal.where!r} ends at {end}, not {goal.ends_at}")
        if not self._commit_departure(goal.where):
            return self._not_committed(goal.where,
                                       "the destination panel offered no commit control")
        return ActivityResult(FINISHED, {"where": goal.where, "kind": goal.kind},
                              detail=f"committed to {goal.where}")

    def _on_route_list(self, goal: ChooseDestination) -> ActivityResult:
        """Saved routes are a list like any other — the same look/type/scroll ladder."""
        return self._on_list(goal)

    def _on_village_info_base(self, goal) -> ActivityResult:
        """Base carries amity and the day's remaining rounds. Read it, then switch to Barter.

        Read BEFORE switching, not after: the Base tab is the only place the rounds appear,
        and coming back for them would mean a second trip through the panel.
        """
        # A COURSE CAN BE SET FROM HERE. Tapping a village in the rail opens THIS panel, and
        # it carries the gold 'Move to Village' button — so for a `ChooseDestination` this
        # screen is not a wrong turn, it is the destination panel under another name.
        #
        # Live 2026-08-29: with the materials all aboard, the fleet found Svear Village in
        # the list, tapped it, and then handed back three times running because
        # `village_info_base` did not answer `ChooseDestination` — the mission stopped one
        # tap short of the village it had spent an hour gathering for. The city path had
        # already been given both errands; the village path was never carried across.
        if isinstance(goal, ChooseDestination):
            return self._on_location_info(goal)
        if not isinstance(goal, RemoteCheck):
            return ActivityResult(BLOCKED, {}, detail="Village Info is open but the goal is "
                                                      "not a remote check")
        # WHOSE PANEL? A barter in stages reads one village after another, and the first one's stays open:
        # Dene's goods were read, and kept, as Bororó's (live 2026-12-31).
        if not self._base and self._panel_is_for(goal.village) is False:
            return self._not_this_place(goal.village)
        if not self._base:
            self._base = self._read_base() or {}
            logger.info(f"[world_map] {goal.village}: base tab reads {self._base}")
        self._switch_to_barter()
        return ActivityResult(WORKING, {"did": "read the base tab"}, detail=str(goal))

    def _write_back(self, goal, trades) -> None:
        """Persist what a COMPLETE remote read learned, exactly as the on-site check does.

        The remote path never did. `village_check.write_back_invariants` is called when the
        fleet reads a village it is standing in; a read taken from the world map produced the
        same knowledge and threw it away — so `_run_mission_for`'s `load_recipe`, whose own
        comment says "written back by the check moments ago", found nothing.

        Live 2026-09-04, the first mission for a good the KB had never seen: Berber Village
        read cleanly (Argan Oil, 651 from 73 Myrrh + 146 Mutton + 146 Almond), the plan was
        built from it — 7 rounds, 2,940 units of material — and the run then died on

            FAILED at step plan: no recipe for 'Argan Oil' even after the check wrote back

        with recipes.json still holding the same thirteen goods it started with. Every run
        against an unknown good would have failed the same way, and every run against a known
        one hid it, because the KB already had what the write-back would have added.

        ONLY ON A COMPLETE READ. A partial list is refused above and must not be persisted
        either — materials are invariant, so a short read is a reading failure, and writing it
        would teach the KB a recipe with an ingredient missing.

        Never fatal: this is bookkeeping about a reading that has already succeeded, so a
        failure here is logged and the check still stands.
        """
        try:
            from actions.village_check import write_back_invariants
            write_back_invariants(self._as_check(goal, trades))
        except Exception as exc:                       # noqa: BLE001 — bookkeeping only
            logger.warning(f"[world_map] {goal.village}: could not write the check back to "
                           f"the KB ({exc}) — the mission still has this reading")

    def _as_check(self, goal, trades):
        """The duck `write_back_invariants` reads: trades, village and the Base tab."""
        from types import SimpleNamespace
        base = dict(self._base or {})
        used, total = base.get("barters_used"), base.get("barters_total")
        remaining = None
        if used is not None and total is not None:
            remaining = max(0, int(total) - int(used))
        return SimpleNamespace(
            village=goal.village, trades=list(trades),
            # SOURCE PORTS ARE NOT SOMETHING A REMOTE READ CAN KNOW — they are learned at
            # markets, not from the village panel. Empty is honest, and `write_back_invariants`
            # already falls back to whatever the KB holds rather than clearing it.
            sources={},
            amity_grade=base.get("amity_grade"),
            # `write_back_invariants` reads amity_points as a SEQUENCE — `(pts or (None,))[0]`.
            amity_points=((base.get("amity_points"),)
                          if base.get("amity_points") is not None else None),
            barters_used=used, barters_total=total, rounds_remaining=remaining)

    def _on_village_info_barter(self, goal) -> ActivityResult:
        """ONE SCREEN OF THE TRADE LIST PER TICK, then one scroll.

        `read_village_barter_remote` did this in a `for i in range(max_scrolls)` loop. Here
        the screens accumulate on the goal and the dispatcher does the looping, so an
        interruption mid-list is cleared by whoever owns it rather than being read through —
        which is how a partial list came to be certified complete in the first place.
        """
        # Same panel, other tab — and the Move button belongs to the panel, not the tab.
        if isinstance(goal, ChooseDestination):
            return self._on_location_info(goal)
        if not isinstance(goal, RemoteCheck):
            return ActivityResult(BLOCKED, {}, detail="the trade list is open but the goal "
                                                      "is not a remote check")
        if not self._base and self._panel_is_for(goal.village) is False:
            return self._not_this_place(goal.village)

        # THE PANEL DOES NOT ALWAYS OPEN ON BASE. `_on_village_info_base` reads the rounds and
        # then switches here, so this assumed the rounds were already in hand — but the panel
        # reopens on whichever tab it was last left on, and a previous run left it on Barter.
        # The trade list then read perfectly, the rounds were never read at all, and the
        # mission died on "Daily Barter Progress unreadable" holding a complete recipe (live
        # 2026-08-29).
        #
        # The rounds live ONLY on the Base tab, so go and get them rather than finish without
        # them. One action, and the next tick comes back here.
        if not self._base:
            logger.info(f"[world_map] {goal.village}: the panel opened on Barter and the "
                        "day's rounds have not been read — going to the Base tab first")
            self._switch_to_base()
            return ActivityResult(WORKING, {"did": "switched to the base tab"},
                                  detail=str(goal))

        # THE BARTER TAB HAS TWO PAGES, and the trades are on only one of them. Nubia Village's opened
        # on `Closeout`, which was scrolled as if it were the list (live 2026-12-29).
        if self._closeout_is_showing():
            if self._to_trade_list >= _MAX_TRADE_LIST_TAPS:
                return ActivityResult(BLOCKED, {"village": goal.village},
                                      detail="the Trade List page does not open")
            self._to_trade_list += 1
            self._switch_to_trade_list()
            return ActivityResult(WORKING, {"did": "switched to the trade list"}, detail=str(goal))

        screen = self._read_trade_screen()
        if screen is not None:
            self._screens.append(screen)

        if self._read_is_complete(goal):
            return self._finish_the_read(goal)

        # THE LIST ITSELF SAYS WHEN IT IS FINISHED — ask it before counting scrolls.
        #
        # Live 2026-10-11 at Turk Village: the list reached its end after four scrolls and
        # the panel was PIXEL-IDENTICAL for the next twelve frames, while this loop scrolled
        # eight times and then reported "did not complete in 8 scrolls — PARTIAL". The read
        # was finished; nothing asked.
        #
        # `actions.village_check` has carried the right test all along —
        # `moved is False and at_end` — and measured on the stuck frame it returns
        # at_end=True, moved=False. It would have stopped. This path simply never used it,
        # which is the "one canonical implementation per concern" rule being broken: two
        # scroll loops for one list, and the live one had the weaker test.
        # THE LIST REMEMBERS WHERE IT WAS LEFT. Reopening the panel does not rewind it, so a
        # read that starts at the bottom is at `at_end` on its first look and would declare
        # itself finished having seen one screen. Live 2026-10-11: "the trade list reached
        # its end after 1 scroll(s)" — one good read out of three, because the previous run
        # had left the list at the bottom. `tools/village_scroll_report` already closes the
        # map "to clear the remembered list position"; this asks the list instead.
        #
        # So the end only counts once the TOP has been seen. Until then, rewind.
        # BOUNDED, AND NEVER A REASON NOT TO READ. Rewinding is an optimisation: starting
        # at the top means the whole list gets seen. If the top cannot be established — an
        # unreadable frame, a panel the detector cannot measure — the right answer is to read
        # from wherever we are and report what was found, not to spend the entire budget
        # rewinding and return nothing. A failed look is a reason to carry on, not to stop.
        if self._rewinds < _MAX_REWINDS and not self._seen_list_top():
            self._rewinds += 1
            # WHAT WAS SEEN ON THE WAY UP IS NOT PART OF THE READ. The screens are joined in
            # the order they were taken, so the bottom one came first and the good on it was
            # given the rows above it: Holiday Cookie with Juniper Berry's Lingonberry and
            # Vodka (live 2026-12-13).
            self._screens = []
            self._scroll_trade_list(up=True)
            return ActivityResult(WORKING, {"did": f"rewound the trade list "
                                                   f"({self._rewinds})"}, detail=str(goal))

        # THE END OF THE LIST IS NOT THE END OF THE READ.
        #
        # Reaching the bottom stops the SCROLLING — it does not certify that the good we
        # came for was read. `_read_is_complete` above is the only thing that may say
        # FINISHED. An earlier version of this returned FINISHED here and
        # `test_a_list_that_never_completes_is_reported_PARTIAL_not_complete` caught it:
        # materials are invariant, so fewer than the KB knows means the read fell short, and
        # certifying it is how a two-of-three recipe was planned from for five runs.
        #
        # What this DOES buy is an honest, immediate answer instead of eight more scrolls at
        # a list that has stopped moving (Turk Village 2026-10-11: the panel was
        # pixel-identical for twelve frames while the loop counted to its maximum).
        if self._list_has_ended():
            if self._read_is_complete(goal, list_ended=self._top_seen):
                return self._finish_the_read(goal)
            trades = self._merge_screens()
            logger.info(f"[world_map] {goal.village}: the trade list reached its end after "
                        f"{self._scrolls} scroll(s) — {len(trades)} trade(s) read")
            self._write_back(goal, trades)
            return ActivityResult(BLOCKED,
                                  {"village": goal.village, "trades": trades,
                                   "base": dict(self._base),
                                   "screens": len(self._screens), "partial": True},
                                  detail=f"the trade list ended after {self._scrolls} "
                                         f"scroll(s) without completing {goal.good!r} "
                                         f"— PARTIAL")


        if self._scrolls >= _MAX_LIST_SCROLLS:
            # A PARTIAL READ IS SAID SO, NEVER PASSED OFF AS COMPLETE. A recipe does not lose
            # an ingredient — fewer materials than known means the read fell short, and
            # certifying it is how a two-of-three recipe was planned from for five runs.
            return ActivityResult(BLOCKED,
                                  {"village": goal.village, "trades": self._merge_screens(),
                                   "base": dict(self._base), "partial": True},
                                  detail=f"the trade list did not complete in "
                                         f"{self._scrolls} scrolls — PARTIAL")

        self._scrolls += 1
        if not self._scroll_trade_list():
            return ActivityResult(UNREAD,
                                  {"village": goal.village, "trades": self._merge_screens(),
                                   "base": dict(self._base), "partial": True},
                                  detail="the trade list is open but its panel could not be "
                                         "located, so there is nothing to scroll")
        return ActivityResult(WORKING, {"did": f"scrolled the trade list "
                                               f"({self._scrolls})"}, detail=str(goal))

    def _look_for_a_boom(self, goal) -> ActivityResult:
        """Tap the notice, then read the card it opens. No notice, twice, is no boom."""
        from memory.places import fold_name
        from vision.boom_reader import read_boom, read_left, read_notice
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.city_info import read_city_info
        frame = self._frame()
        els = parse_fast_cached(frame)
        notice = read_notice(els)
        if notice is None:
            if not self._no_notice:
                self._no_notice = True
                return ActivityResult(UNREAD, {"state": "world_map"}, detail="no boom notice yet")
            self._no_notice = False
            return ActivityResult(FINISHED, {"boom": None}, detail=str(goal))
        self._no_notice = False
        card, boom = read_city_info(frame, els), read_boom(els)
        # ANOTHER PORT'S CARD may be open, left by whoever used the map last.
        if boom and card and fold_name(card.port) == fold_name(notice.port):
            return ActivityResult(FINISHED, {"boom": {
                "port": card.port, "good": boom.good, "low": boom.low, "high": boom.high,
                "left": boom.left if boom.left is not None else read_left(frame, els)}},
                detail=str(goal))
        self._tap_at(notice.cx, notice.cy)
        return ActivityResult(WORKING, {"did": "tapped the boom notice"}, detail=str(goal))

    def _read_the_boom_offer(self, goal) -> Optional[ActivityResult]:
        """One tap a step: open the notice, read the price, open the Source, read it, close both.

        Which window is in front is read each time, so a swallowed tap is simply made again."""
        from vision import boom_reader as br
        from vision.omniparser import parse_fast_cached
        frame = self._frame()
        els = parse_fast_cached(frame)
        window = br.window_open(els)
        read = self._offer if self._offer and self._offer["good"] == goal.good else None

        if window is None:
            if read and "ports" in read:
                self._offer = None
                return ActivityResult(FINISHED, {"offer": read}, detail=str(goal))
            at, did = br.notice_arrow(els), "opened the Booming Notice"
        elif window == "source" and read:
            if "ports" not in read:
                from actions.village_remote_reader import read_material_sources_by_kind_frame
                kinds = read_material_sources_by_kind_frame(frame)
                if not (kinds.get("market") or kinds.get("village")):
                    return ActivityResult(UNREAD, {"state": "world_map"},
                                          detail=f"no source of {goal.good} was read")
                read["ports"] = list(kinds.get("market") or ())
                read["villages"] = list(kinds.get("village") or ())
                logger.info(f"[world_map] the boom's offer: {read}")
            at, did = br.close_x(els, window), "closed the Source window"
        elif window == "notice" and not (read and "ports" in read):
            offer = br.read_offer(els, goal.good)
            if offer is not None:
                self._offer = {"good": goal.good, "low": offer.low, "high": offer.high}
                self._tap_at(*offer.pin)
                return ActivityResult(WORKING, {"did": "opened the good's Source"},
                                      detail=str(goal))
            at, did = None, ""
        else:
            at, did = br.close_x(els, window), f"closed the {window} window"
        if at is None:
            return ActivityResult(UNREAD, {"state": "world_map"},
                                  detail=f"the boom's {window or 'notice'} could not be read")
        self._tap_at(at.cx, at.cy)
        return ActivityResult(WORKING, {"did": did}, detail=str(goal))

    _MOST_CARGO_TAPS, _MOST_CARGO_SCROLLS = 4, 3

    def _read_the_cargo_prices(self, goal) -> ActivityResult:
        """One tap a step: the port, Trade, Cargo, a scroll while a good is missing, and the card's X. A port out
        of range has no such page (user, 2027-01-01); then, as when it is not found, there is nothing to keep."""
        from difflib import get_close_matches
        from types import SimpleNamespace
        from brain import prices
        from memory.places import fold_name
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.city_info import read_cargo_page, read_city_info
        did = lambda what: ActivityResult(WORKING, {"did": what}, detail=str(goal))
        if self._cargo is None or self._cargo["port"] != goal.where:
            self._cargo = {"port": goal.where, "seen": {}, "taps": 0, "scrolls": 0, "read": False}
        c, frame = self._cargo, self._frame()
        els = parse_fast_cached(frame)
        info = read_city_info(frame, els)
        if info is None:
            step = None if c["read"] else self._steering.step(self, goal, frame)
            if step is not None:
                return step
            self._cargo = None
            return ActivityResult(FINISHED, {"prices": c["seen"]}, detail=str(goal))
        if not info.port:
            return ActivityResult(UNREAD, {"state": "world_map"}, detail="whose City Info is open was not read")
        if not c["read"] and fold_name(info.port) == fold_name(goal.where):
            page = read_cargo_page(frame, els, info)
            for name, index, price in page.rows:
                for good in get_close_matches(name, goal.goods, n=1, cutoff=0.8):
                    c["seen"][good] = (price, index)
            tab = None if page.cargo_lit else page.cargo_tab or page.trade_tab
            if tab and c["taps"] < self._MOST_CARGO_TAPS:
                c["taps"] += 1
                self._tap_at(*tab)
                return did("opened the Cargo page" if page.cargo_tab else "opened the Trade tab")
            if page.rows and len(c["seen"]) < len(goal.goods) and c["scrolls"] < self._MOST_CARGO_SCROLLS:
                c["scrolls"] += 1
                if self._scroll_trade_list():
                    return did("scrolled the cargo")
            c["read"] = True
            logger.info(f"[world_map] the cargo at {goal.where}: {c['seen'] or 'no prices, out of range'}")
            prices.keep([SimpleNamespace(name=g, sell_price=p, index_pct=i) for g, (p, i) in c["seen"].items()],
                        goal.where)
        if info.close is None:
            return ActivityResult(UNREAD, {"state": "world_map"}, detail="City Info's X was not found")
        self._tap_at(*info.close)
        return did(f"closed {info.port}'s City Info")

    def _open_the_schedule(self, goal) -> ActivityResult:
        """The map with nothing on it: press the schedule's button, or report what it said.

        Live 2026-12-27 nothing pressed it: the schedule was served only once it was open."""
        if self._events is not None:
            events, self._events = self._events, None
            return ActivityResult(FINISHED, {"events": events}, detail=str(goal))
        from vision.omniparser import parse_fast_cached
        button = next((e for e in parse_fast_cached(self._frame())
                       if "trade event" in (e.label or "").lower()), None)
        if button is None:
            return ActivityResult(UNREAD, {"state": "world_map"},
                                  detail="no Trade Event Schedule button found on the map")
        self._tap_at(button.cx, button.cy)
        return ActivityResult(WORKING, {"did": "opened the trade event schedule"},
                              detail=str(goal))

    def _on_schedule_card(self, goal, dialog) -> Optional[ActivityResult]:
        """The schedule is a window over the map: read it, then press its OK."""
        from vision.trade_event_reader import schedule_dialog_present
        if not schedule_dialog_present(self._frame()):
            return None
        events = self._read_events()
        if not events:
            return ActivityResult(UNREAD, {"state": "world_map"},
                                  detail="the trade event schedule is open and no row was read")
        logger.info(f"[world_map] the schedule lists {len(events)} event(s)")
        ok = next((a.bbox for a in getattr(dialog, "actions", None) or ()
                   if (a.label or "").strip().lower() == "ok"), None)
        if ok is None:
            return ActivityResult(FINISHED, {"events": events}, detail=str(goal))
        self._events = events
        self._tap_at((ok[0] + ok[2]) // 2, (ok[1] + ok[3]) // 2)
        return ActivityResult(WORKING, {"did": "read the trade event schedule and closed it"},
                              detail=str(goal))

    def _on_event_schedule(self, goal) -> ActivityResult:
        """Read the schedule and finish. WHICH event to act on is the task runner's."""
        events = self._read_events()
        logger.info(f"[world_map] the schedule lists {len(events)} event(s)")
        return ActivityResult(FINISHED, {"events": events}, detail=str(goal))

    def _on_location_info(self, goal) -> ActivityResult:
        """The pin's own panel. Its gold Move button is what sails — the pin only opened it.

        WHOSE PANEL IS IT? The commit control is found by its own label, "Go to City", which
        says what it does and nothing about where. Live 2026-09-01 the map could not find
        Barcelona, taps meant for the port list opened FARO's panel, and the commit went in on
        that — the right button, the wrong city. The game asked "Moving to Faro after Auto
        Supply. Continue?", and the mission believed its course was set for Barcelona.
        """
        where = getattr(goal, "where", None)
        for_us = self._panel_is_for(where)

        # A BARE `Move` NAMES NOTHING, SO UNKNOWN IS A REFUSAL HERE (live 2026-09-05).
        #
        # "Unknown is not no" is right for a CITY: its panel is the city's, the control says
        # "Go to City", and refusing an unreadable panel would strand a correct departure.
        # A saved route has neither — its commit control says only `Move`, so if the panel
        # cannot be confirmed as ours then NOTHING on the screen ties the tap to the
        # destination, and pressing it sails wherever the panel already pointed.
        #
        # At Hutu the route list was opened over route 2's panel. `location_panel_is_for`
        # crops the CITY panel's region and matches the destination's FIRST WORD — 'Sans' of
        # 'Sans to London' — so on a route panel it read nothing, returned None, and the bare
        # Move went in. The fleet sailed 'sailing route 2': ETA 39 days on 6 days of supply,
        # and the activity reported FINISHED for 'Sans to London'.
        kind = getattr(goal, "kind", "port")
        if kind == "route" and for_us is not True:
            logger.warning(f"[world_map] the open panel cannot be confirmed as the route "
                           f"{where!r} (reads {for_us!r}) — a bare 'Move' names nothing, so "
                           "this would commit whichever route is already selected")
            return ActivityResult(UNREAD if for_us is None else BLOCKED,
                                  {"where": where, "why": "route not confirmed"},
                                  detail=f"cannot confirm the open panel is {where!r}")
        if for_us is False:
            # NOT ours. Sailing from here goes somewhere nobody chose — but REFUSING IS NOT
            # ENOUGH, because nothing else closes it.
            #
            # Live 2026-09-06, the Seville leg. A stale Marseille panel was already open when
            # the activity took control; this branch reported BLOCKED, `sail_runner` counted
            # the attempt and dispatched again, met the IDENTICAL screen, and the leg died
            # after two:
            #
            #     the open Location Info panel is not 'Seville' — not committing
            #     could not set a course for 'Seville' after 2 attempts
            #
            # "Hand back and let the map be searched again" was the intent, and it does not
            # follow from handing back: the search cannot run while the panel covers it. So
            # take the ONE action that changes the screen — close it — and hand back, which
            # is the pattern this activity exists to follow. The map's own state dies with it
            # (`memory/world-map-state-dies-with-the-map`), so nothing is lost by closing.
            return self._not_this_place(where)
        if not self._commit_departure(where):
            return self._not_committed(where, "Location Info is open but has no Move button, or "
                                              "the tap on it changed nothing")
        return ActivityResult(FINISHED, {"where": where,
                                         "via": "location_info"}, detail=str(goal))

    def _not_this_place(self, where) -> ActivityResult:
        """Another place's panel is open: close it, and say so after a few tries."""
        if self._panel_closes < _MAX_PANEL_CLOSES:
            self._panel_closes += 1
            logger.warning(f"[world_map] the open Location Info panel is not {where!r} — "
                           f"closing it so the map can be searched "
                           f"({self._panel_closes}/{_MAX_PANEL_CLOSES})")
            self._close_panel()
            return ActivityResult(WORKING, {"where": where,
                                            "did": "closed another place's panel"},
                                  detail=f"Location Info was open for another place")
        logger.warning(f"[world_map] the Location Info panel is still not {where!r} after "
                       f"{_MAX_PANEL_CLOSES} closes — reporting rather than tapping on")
        return ActivityResult(BLOCKED, {"where": where, "why": "panel is another place"},
                              detail=f"Location Info is open, but not for {where!r}")

    def _close_panel(self) -> None:
        """Close whatever panel is over the map, through the seam already declared.

        `back_fn` has been a constructor argument with no caller since the activity was
        written; this is the case it was for. On the world map Back closes the panel, and if
        it closes the MAP too that is equally fine — the map reopens on the Port tab and
        holds no state worth keeping.
        """
        if self._back is not None:
            self._back()
            return
        from actions import ui
        ui.back(why="a Location Info panel for another place is covering the map")


    def _panel_is_for(self, where) -> Optional[bool]:
        """Whether the open panel belongs to `where`. None when it cannot be read — unknown
        is not "no", and refusing on an unreadable panel would strand a correct departure."""
        if self._panel_for is not None:
            return self._panel_for(where)
        if not where:
            return None
        from actions.sail_actions import location_panel_is_for
        return location_panel_is_for(self._frame(), where)

    @staticmethod
    def _to_invest_mode(mode) -> Optional[str]:
        """One tap towards `Invest`, the mode that draws the ports' numbers, and what was done. "" when
        the map is in it, None when the selector is not readable."""
        from actions import ui
        if mode.is_mode("Invest"):
            return ""
        option = mode.option_box("Invest")
        box = option or mode.selector_box
        if box is None:
            return None
        ui.tap_at((box[0] + box[2]) // 2, (box[1] + box[3]) // 2, why="world map: "
                  + ("pick Invest mode" if option else f"open the modes (now {mode.current!r})"))
        return "picked Invest mode" if option else "opened the map's modes"

    # ── finding the nearest port that needs investing ────────────────────────
    def _look_for_a_low_port(self, goal: FindLowPort) -> ActivityResult:
        """The bare map. Centre it on the fleet, read the plates, open the nearest low one."""
        from actions import ui
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.investment_plates import (LOW, UNSURE, Plate, is_from_afar,
                                                                plate_under_the_ship, read_plates)
        from vision.region_detectors.map_mode import read_map_mode
        from vision.region_detectors.city_info import read_city_info
        s, frame = self._low, self._frame()
        els = list(parse_fast_cached(frame))
        # CITY INFO BY ITS LAYOUT, whatever its title read as. `City Info` came back as `Info` at
        # Massawa, the screen passed for the bare map, and the map had already moved to that port
        # (live 2026-12-13).
        info = read_city_info(frame, els)
        if info is not None and info.port:
            return self._judge_the_open_port(goal)

        def did(what):
            return ActivityResult(WORKING, {"did": what, "judged": s.progress}, detail=str(goal))

        # THE MODE FIRST: the plates are only drawn in `Invest` mode.
        mode = read_map_mode(frame, els)
        done = self._to_invest_mode(mode)
        if done is None:
            return ActivityResult(UNREAD, {}, detail="the map's mode selector is not readable")
        if done:
            return did(done)

        # THEN THE ZOOM, because distances are measured on this map. Set once, and again when no port
        # is named: the two wider levels draw none (live 2026-12-13, the map had been left on one of
        # them and everything read 2.8 times too near). Names seen once settle it for this search: the
        # stop north-east of Taganrog has no port in it, and cost a new start (live 2026-12-17).
        s.named = s.named or self._zoom == _ONE_LEVEL_OUT or (self._zoom_set
                                                              and _names_are_drawn(els))
        if not self._zoom_set or (s.zooms < _MAX_ZOOMS and not s.named):
            s.zooms, s.centred = s.zooms + 1, False
            self._set_zoom(1.0, frame, "distances are measured on it")
            return did("set the map's zoom")
        if self._zoom_was_lost(frame):
            self._set_zoom(self._zoom, frame, "the last zoom changed nothing")
            return did("zoomed the map again")
        back, self._back_from_afar = self._back_from_afar, False
        if back and is_from_afar(frame):
            # STILL OUT, and the swipe that came with it has moved the map three times as far.
            s.centred = False
            self._set_zoom(1.0, frame, "the step back in changed nothing")
            return did("zoomed the map again")

        # THEN THE CENTRE. The middle of the screen stands for the fleet, so it has to be there:
        # opening a port's City Info moves the map to that port.
        if not s.centred:
            here = next((e for e in els if "my location" in (e.label or "").lower()), None)
            if here is None:
                return ActivityResult(UNREAD, {}, detail="no My Location button in this parse")
            if self._zoom == _ONE_LEVEL_OUT:
                self._set_zoom(1.0, frame, "back from the wide look")
            ui.tap_element(here, why="world map: centre on the fleet")
            s.centred, s.view, s.dragged, s.still, s.there = True, (0, 0), None, 0, False
            return did("centred the map on the fleet")

        if s.asked is not None:
            # THE TAP DID NOT OPEN CITY INFO. Once is a dropped tap; twice is a plate that
            # cannot be opened, which is a port nobody could judge.
            s.misses += 1
            if s.misses >= 2:
                s.give_up_on_asked()

        if self._zoom == _ONE_LEVEL_OUT:
            return self._look_from_afar(goal, frame, els, mode)

        # THEN THE VIEW. Where the fleet is first; with nothing low there, the stops round it.
        s.measure(frame)
        moved = self._move_the_view(frame)
        if moved:
            return did(moved)

        mx, my = frame.width // 2, frame.height // 2
        k = self._zoom
        lower = _LOWER_CLOSE_UP if k != 1.0 else 0

        def _under(p):
            return (abs(p.centre[0] - mx) < 40 + lower // 2
                    and abs(p.centre[1] - my - lower) < 30 + lower // 2)

        furniture = _map_furniture(frame, els, mode)
        # From here on every position is the one it has on the CENTRED map, whatever is in view.
        plates = [s.centred_place(p) for p in read_plates(frame, ignore=furniture, below=goal.below)]
        s.views.append((s.view, furniture, frame.width, frame.height))
        if s.view != (0, 0) or s.before is not None:        # that port was settled from the centre
            plates = [p for p in plates if not (p.verdict == UNSURE and _under(p))]   # the ship
        elif plate_under_the_ship(frame):
            # THE PORT THE FLEET STANDS IN. Its icon covers a one-digit plate so well that nothing
            # is read there: live 2026-12-12 the run sailed away from Lopburi's `5`, twice from
            # the port it was in. Opened and judged like any plate nobody could read.
            under = [p for p in plates if _under(p)]
            if not any(p.verdict != UNSURE for p in under):
                plates = [p for p in plates if p not in under] + [
                    Plate((mx - 22, my - 17, mx + 22, my + 26), UNSURE)]
        s.clear += [p.centre for p in plates if p.whole]
        plates = [p for p in plates
                  if p.verdict in (LOW, UNSURE) and not s.has_judged(p.centre)
                  and (p.whole or not _is_settled(goal, (p.centre[0] - mx, p.centre[1] - my)))
                  and (s.near is None or _is_near(p.centre, s.near, k))]
        if s.before is None:
            # SOMETHING LIES OVER ITS NUMBER, so neither the verdict nor the tap can be relied on.
            # Another stop may show it whole; what none of them does is looked at at the very end,
            # or before a port further away is opened.
            # Not one that only the edge of the screen cuts off: the wide looks have that in view.
            (vx, vy), w, h = s.view, frame.width, frame.height
            s.unclear += [p.centre for p in plates if not p.whole and not _under(p)
                          and p.box[0] - vx > 2 and p.box[1] - vy > 2
                          and p.box[2] - vx < w - 2 and p.box[3] - vy < h - 2]
            plates = [p for p in plates if p.whole or _under(p)]
        # WHAT THE SUPPLIES CANNOT REACH IS PASSED OVER, however near it looks: Beirut is 477 px from
        # Baghdad and 42 days round Africa (live 2026-12-13).
        days = {p.centre: _days_to(goal, (p.centre[0] - mx) / k, (p.centre[1] - my) / k)
                for p in plates}
        too_far = [p for p in plates if not _under(p) and _beyond(goal, days[p.centre])]
        s.pass_over(p.centre for p in too_far)
        plates = [p for p in plates if p not in too_far]
        # The low ones first. An unsure one is usually a plate with something standing on it, and
        # comes last unless the something is the fleet: that port needs no voyage at all.
        plates.sort(key=lambda p: (p.verdict != LOW and not _under(p), days[p.centre] or 0,
                                   (p.centre[0] - mx) ** 2 + (p.centre[1] - my) ** 2))
        logger.info(f"[world_map] view {s.view}: plates still to judge: "
                    f"{[(p.centre, p.verdict, round(days[p.centre] or 0, 1)) for p in plates]}; "
                    f"judged {len(s.judged)}, unread {s.unread}, too far {len(too_far)}")
        if not plates and k != 1.0:
            # THE CLOSE LOOK IS OVER, AND IT SAW A NINTH OF THE MAP. "None in sight" is for the
            # normal level to say.
            self._low = s.back_out() or _LowPortSearch()
            self._set_zoom(1.0, frame, "the close look is over")
            return did("nothing low close up; back to the map's normal size")
        s.seen_at = frame
        if not plates and s.stops < _STOPS:                # with the last wide look they are all done
            self._set_zoom(_ONE_LEVEL_OUT, frame, "the whole region at once")
            return did("zoomed out for a look at the whole region")
        if not plates:
            return self._look_closer_or_end(goal, frame)
        nearer = self._covered(goal, frame, nearer_than=days[plates[0].centre] or 0)
        if nearer:
            return self._look_closer(goal, nearer[0], frame)
        if s.asked is None or s.asked.centre != plates[0].centre:
            s.asked, s.misses = plates[0], 0
        ui.tap_at(plates[0].centre[0] - s.view[0], plates[0].centre[1] - s.view[1],
                  why=f"world map: a port whose plate reads {plates[0].verdict}")
        return did(f"opened the port at {plates[0].centre}")

    def _look_from_afar(self, goal, frame, els, mode) -> ActivityResult:
        """The map one step out: the numbers of a whole region, under castles, without names. Open the
        nearest low one, or zoom back in and swipe on to the next stop (user, 2026-12-17)."""
        from actions import ui
        from vision.region_detectors.investment_plates import LOW, Plate, read_plates_from_afar
        s = self._low
        mx, my = frame.width // 2, frame.height // 2
        seen = {}
        for p in read_plates_from_afar(frame, ignore=_map_furniture(frame, els, mode),
                                       below=goal.below):
            # Where it would be on the CENTRED map at the normal level, as everywhere else.
            at = (round(mx + s.view[0] + (p.centre[0] - mx) / _ONE_LEVEL_OUT),
                  round(my + s.view[1] + (p.centre[1] - my - _LOWER_FROM_AFAR) / _ONE_LEVEL_OUT))
            if p.verdict == LOW and p.whole and not s.has_judged(at, from_afar=True):
                seen[at] = p
        days = {at: _days_to(goal, at[0] - mx, at[1] - my) for at in seen}
        s.pass_over(at for at in seen if _beyond(goal, days[at]))
        low = sorted((at for at in seen if not _beyond(goal, days[at])),
                     key=lambda at: (days[at] or 0, (at[0] - mx) ** 2 + (at[1] - my) ** 2))
        logger.info(f"[world_map] from afar, view {s.view}: low in reach "
                    f"{[(at, round(days[at] or 0, 1)) for at in low]}; too far {len(seen) - len(low)}")
        nearer = self._covered(goal, frame, nearer_than=days[low[0]] or 0) if low else []
        if nearer:
            self._set_zoom(1.0, frame, "a covered number is nearer")
            self._back_from_afar = True
            return self._look_closer(goal, nearer[0], s.seen_at)
        if low:
            if s.asked is None or s.asked.centre != low[0]:
                x, y = low[0]
                s.asked, s.misses = Plate((x - 22, y - 21, x + 22, y + 21), LOW), 0
            ui.tap_at(*seen[low[0]].centre, why="world map: a low port in the wide look")
            return ActivityResult(WORKING, {"did": f"opened the port at {low[0]} from afar",
                                            "judged": s.progress}, detail=str(goal))
        self._set_zoom(1.0, frame, "back from the wide look")
        self._back_from_afar = True
        if not s.next_view():
            return self._look_closer_or_end(goal, s.seen_at)
        return ActivityResult(WORKING, {"did": self._move_the_view(s.seen_at),
                                        "judged": s.progress}, detail=str(goal))

    def _look_closer_or_end(self, goal, frame) -> ActivityResult:
        """Every stop is done and nothing is low. What was covered at all of them is looked at one
        level closer, and then the search is over."""
        s = self._low
        mx, my = frame.width // 2, frame.height // 2
        covered = self._covered(goal, frame)
        if covered:
            return self._look_closer(goal, min(covered, key=lambda at: (
                at[0] - mx - s.view[0]) ** 2 + (at[1] - my - s.view[1]) ** 2), frame)
        return ActivityResult(FINISHED, {"port": None, "unread": s.unread, "beyond": len(s.beyond),
                                         "settled": s.settled_for(goal, frame.size)},
                              detail=f"no port in sight is below {goal.below:,}"
                                     + (f" ({s.unread} could not be read)" if s.unread else ""))

    def _covered(self, goal, frame, nearer_than=None) -> list:
        """Places whose number no look has shown whole, the nearest by sea first. `nearer_than` so many
        days: Hamburg's `930` lay under Bremen's, a quarter of a day away, and Lübeck's `800` in full
        view was taken, 2.4 days away (live 2026-12-17)."""
        s = self._low
        mx, my = frame.width // 2, frame.height // 2
        if s.before is not None:
            return []                                      # already as close as it gets
        days = {at: _days_to(goal, at[0] - mx, at[1] - my) for at in s.unclear
                if not s.has_judged(at) and not s.was_clear(at)
                and not _is_settled(goal, (at[0] - mx, at[1] - my))}
        return sorted((at for at, d in days.items() if not _beyond(goal, d) and (
            nearer_than is None or (d is not None and d < nearer_than))),
            key=lambda at: days[at] or 0)

    def _look_closer(self, goal, at, frame) -> ActivityResult:
        s = self._low
        s.look_closer_at(at, (frame.width // 2, frame.height // 2))
        return ActivityResult(WORKING, {"did": self._move_the_view(frame), "judged": s.progress},
                              detail=str(goal))

    def _move_the_view(self, frame) -> Optional[str]:
        """One drag towards the place the search wants to look at, or one zoom once it is there and
        wants a closer look. None when this is the view it wants."""
        from actions import ui
        s = self._low
        drag = s.drag_wanted()
        if drag is not None:
            s.dragged, s.moving = frame, drag
            ui.drag(round(drag[0] / _MAP_PER_FINGER), round(drag[1] / _MAP_PER_FINGER),
                    frame=frame, why=f"world map: from {s.view} towards {s.targets[0]}")
            return f"dragged the map from {s.view} towards {s.targets[0]}, try {s.still}"
        if s.close_on is None:
            return None
        s.dragged = frame                 # what the map has to look like again after the close look
        self._low = s.close_up(frame)
        self._set_zoom(_ONE_LEVEL_IN, frame, "names and numbers overlap here")
        return f"zoomed in on the ports round {s.close_on}"

    def _judge_the_open_port(self, goal: FindLowPort) -> ActivityResult:
        """City Info is open. Whose is it, and does it really need investing?"""
        from actions import ui
        from memory.places import fold_name
        from vision.region_detectors.city_info import read_city_info
        from vision.region_detectors.investment_plates import LOW
        s = self._low
        s.centred = False
        info = read_city_info(self._frame())
        if s.asked is not None and info is not None and info.port:
            if not info.invest_lit:
                ui.tap_at(*info.invest_tab, why="world map: City Info's Invest tab")
                return ActivityResult(WORKING, {"did": f"opened {info.port}'s Invest tab"},
                                      detail=str(goal))
            logger.info(f"[world_map] City Info: {info}")
            low = info.below(goal.below)
            if low is None:
                low = True if s.asked.verdict == LOW else None   # no row of ours to count
            known = fold_name(info.port) in {fold_name(p) for p in goal.skip}
            if low and not known:
                settled = (s.before or s).settled_for(goal, self._frame().size)
                return ActivityResult(FINISHED, {"port": info.port, "points": info.points,
                                                 "settled": settled},
                                      detail=f"{info.port} is below {goal.below:,}")
            if known or low is False:
                s.judged.append(s.asked.centre)
                # A plate read low whose tap opened a port that is fine was some OTHER port's.
                s.unread += int(not known and s.asked.verdict == LOW)
                s.asked = None
            else:
                s.give_up_on_asked()
        elif s.asked is not None:
            s.looks += 1
            if s.looks < 3:
                return ActivityResult(UNREAD, {}, detail="City Info is open and its port is not "
                                                         "readable")
            s.give_up_on_asked()
        if info is not None and info.close:
            ui.tap_at(*info.close, why="world map: close City Info")
        else:
            self._close_panel()
        return ActivityResult(WORKING, {"did": "closed City Info", "judged": s.progress},
                              detail=str(goal))

    def move(self, name: str, frame) -> None:
        """One of `MOVES`, asked for when the run was stuck. What it does to the search is kept
        here: distances are measured on this map, and a zoomed one shows them larger."""
        from actions import ui
        s = self._low
        if name == "zoom_in":
            if self._zoom == 1.0:
                self._low = _LowPortSearch()
                self._set_zoom(_ONE_LEVEL_IN, frame, "a closer look")
        elif name == "nudge" and self._zoom != _ONE_LEVEL_OUT:
            ui.drag(round(_NUDGE[0] / _MAP_PER_FINGER), round(_NUDGE[1] / _MAP_PER_FINGER),
                    frame=frame, why="world map: move what is in the way")
            if s.centred:                   # and stay there, instead of going back to the middle
                s.dragged, s.moving = frame, _NUDGE
                s.targets[0] = (s.view[0] - _NUDGE[0], s.view[1] - _NUDGE[1])

    def _set_zoom(self, level: float, frame, why: str) -> None:
        from actions import ui
        back = level == 1.0 and self._zoom_set and self._map_level == _ONE_LEVEL_OUT
        zoom = (ui.zoom_map_out if level == _ONE_LEVEL_OUT else
                ui.zoom_map_in if back or level != 1.0 else ui.zoom_map_to_normal)
        zoom(frame=frame, why=f"world map: {why}")
        self._unzoomed = frame if level != self._map_level else None
        self._zoom, self._zoom_set, self._map_level = level, True, level

    def _zoom_was_lost(self, frame) -> bool:
        """Is the map just as it was before a zoom that ought to have changed it? Asked once.

        Nothing on the map names its level, and one too close reads every distance 3 times too far.
        """
        from vision.region_detectors.map_shift import map_shift
        before, self._unzoomed = self._unzoomed, None
        moved = map_shift(before, frame) if before is not None else None
        return moved is not None and max(map(abs, moved)) < 20

    def _back_to_the_normal_zoom(self) -> None:
        """The map keeps its zoom, so the next search has to set it again."""
        if self._zoom != 1.0:
            self._zoom, self._zoom_set = 1.0, False

    def _close_the_rail(self, goal: FindLowPort) -> ActivityResult:
        """The port list covers the left of the map, plates included. Its own X closes it; Back
        closes the whole map, list or no list (user, 2026-12-16)."""
        from actions import ui
        from vision.region_detectors.destination_rail import detect_destination_rail
        rail = detect_destination_rail(self._frame())
        if rail is None:
            return ActivityResult(UNREAD, {}, detail="the list over the map has no X to close it by")
        ui.tap_at(*rail.close_x, why="world map: close the port list")
        return ActivityResult(WORKING, {"did": "closed the list over the map"}, detail=str(goal))

    # ── helpers, all injectable: the defaults CAPTURE THE SCREEN ─────────────
    def _classify(self, state) -> str:
        if self._context_fn is not None:
            return self._context_fn(state)
        frame = self._frame(state)
        return _ctx.classify(frame, tab=self._tab_taken)

    def _frame(self, state=None):
        """The frame for THIS tick — the one the dispatcher classified, wherever possible.

        Most callers here have no `state` to pass, so without the per-tick copy they each
        captured a fresh screen: several captures inside one tick, every one of them a
        DIFFERENT screen from the one that routed us here. The copy is set at the top of
        `work()` and belongs to the tick, the way `_goal_key` belongs to the goal.
        """
        got = getattr(state, "frame", None) if state is not None else self._tick_frame
        if got is not None:
            return got
        if self._capture is not None:
            return self._capture()
        from capture.adb_capture import capture_screen
        return capture_screen()

    def _ensure_tab(self, tab: str, goal) -> bool:
        if self._require_tab is not None:
            return bool(self._require_tab(tab))
        from actions.sail_actions import active_world_map_tab, require_world_map_tab
        # Pass the tick's frame: the guard READS which tab is live, and reading it from a
        # screen taken after the one we were routed on is how a guard ends up answering about
        # a different moment than the decision it guards.
        frame = self._frame()
        lit = active_world_map_tab(frame)
        if lit is None and (self.go_on or self._shows_what_is_needed(goal)):
            logger.info(f"[world_map] the lit tab cannot be read, and {goal} does not need it: "
                        "the screen shows what it is after")
            self._tab_taken = tab
            return True
        was_already_lit = lit == tab
        ok = bool(require_world_map_tab(tab, why=f"the {goal.kind} list lives on it",
                                        frame=frame))

        # SWITCHING TABS IS A SCREEN CHANGE, SO THE TICK'S FRAME IS SPENT (live 2026-09-05).
        #
        # `_tick_frame` exists so every reader in one tick answers about the SAME screen —
        # right, until something in that tick CHANGES the screen. This runs before the
        # context is classified and before any handler, so after a switch the whole rest of
        # the tick was reading the tab we just left.
        #
        # At Hutu, taking the route home: the tick opened on the PORT tab, this switched to
        # Route, and everything downstream still read the port screen. The classifier called
        # it MAP_OPEN instead of ROUTE_LIST; `_find_on_screen` OCR'd 32 tokens with no route
        # in them and reported 'Sans to London' not on screen (it was on screen, and matches
        # fuzzily — the frame was simply the wrong one); `_open_list` then took the PORT
        # rail's icon at (69,170) and tapped it into the route list that had appeared, where
        # that point is the divider between 'Sailing Route 2' and 'san to london'. It
        # selected the row above, the bare Move committed it, and the fleet sailed a 39-day
        # route on 6 days of supply.
        #
        # Dropping the frame costs one capture and only when a switch actually happened.
        if ok and not was_already_lit:
            logger.info("[world_map] the tab changed, so the tick's frame is spent — "
                        "re-reading rather than deciding from the tab we just left")
            self._tick_frame = None
        return ok

    def _shows_what_is_needed(self, goal) -> bool:
        """Can THIS goal be worked on from the screen as it is, whichever tab is lit?

        THE GOAL IS THE DECIDING FACTOR (user, 2026-12-16): the map is opened to find a village, a
        port, a port to invest in or a saved route, and the tab is only a way to get there. Live that
        day the Port tab was lit and Casablanca's red `4` was in view, the tab could not be read, and
        the run ended without ever looking at the map. Asked only when the tab cannot be read: one
        that reads as another tab is put right with a tap.
        """
        from vision.omniparser import parse_fast_cached
        frame = self._frame()
        els = list(parse_fast_cached(frame))
        if isinstance(goal, FindLowPort):
            from vision.region_detectors.city_info import read_city_info
            from vision.region_detectors.investment_plates import read_plates
            from vision.region_detectors.map_mode import read_map_mode
            info = read_city_info(frame, els)
            if info is not None and info.port:
                return True
            mode = read_map_mode(frame, els)
            return mode.is_mode("Invest") and bool(read_plates(
                frame, ignore=_map_furniture(frame, els, mode), below=goal.below))
        if isinstance(goal, ReadEventSchedule):
            return any("trade event" in (e.label or "").lower() for e in els)
        if goal.kind == "route":
            return self._find_on_screen(goal.where, goal.kind, in_list=True) is not None
        # ON THE MAP ITSELF, not in the list at the left: which list that is, only the tab says, and
        # 'London' is also in the saved route 'Sans to London'.
        from actions.sail_actions import _VILLAGE_LIST_MAX_X
        found = self._find_on_screen(goal.where, goal.kind) if goal.where else None
        return found is not None and found[0] > _VILLAGE_LIST_MAX_X

    def _find_on_screen(self, where: str, kind: str = "port", *, in_list: bool = False):
        """(cx, cy) of `where` if it is already visible, else None.

        WHICH READER DEPENDS ON WHAT WE ARE LOOKING FOR. `_find_port_on_world_map` indexes
        PORTS, so asking it for a village returns None however plainly the village is drawn —
        which is why "look first" appeared dead for villages. The village reader is
        `_visible_row`, which matches occluded and merged labels fuzzily: Svear Village sits
        beside a discovery marker that covers part of its name.

        `in_list` narrows the search to the left-hand rail. Scanning the whole frame matched
        a village's name in the right-hand Village Info PANEL and tapped that instead of the
        list row (live 2026-08-24, Svear at x=1961), which left the list unopened and the
        read returned the wrong good entirely.

        AND THE PORT READER RETURNS A PAIR — (position | None, the port names it could see).
        This took the pair for the position, and a miss is `(None, [...])`, which is truthy:
        a village that was not on screen "was found" and the tap went to x=None. Live
        2026-08-29: "'Svear Village' is already on screen @ (None, ['porto', 'copenhagen',
        ...])". The names in that line were the tell — every one a PORT, from a reader that
        does not index villages at all.
        """
        if self._find is not None:
            return self._find(where)
        try:
            if kind == "village":
                from actions.sail_actions import (_VILLAGE_LIST_MAX_X, _visible_row,
                                                  list_bottom)
                from vision.omniparser import parse_fast_cached
                frame = self._frame()
                els = [e for e in parse_fast_cached(frame)
                       if not self._is_the_search_box(frame, e)]
                hit = _visible_row(els, where,
                                   x_max=_VILLAGE_LIST_MAX_X if in_list else None,
                                   y_max=list_bottom(frame) if in_list else None)
                return (hit.cx, hit.cy) if hit is not None else None
            if kind == "route" and any(c.isdigit() for c in where):
                # ONE DIGIT IS THE WHOLE NAME. Live 2026-12-19 `Sailing Route 3` was a 95% match for
                # `Sailing Route 4`, and a hold of Maya Blue for Kuching was sent to San Juan.
                from vision.omniparser import parse_fast_cached
                from vision.region_detectors.route_planner import route_rows_read_closely
                frame = self._frame()
                want = "".join(where.lower().split())
                for name, el in route_rows_read_closely(frame, parse_fast_cached(frame)):
                    if "".join(name.lower().split()) == want:
                        return el.cx, el.cy
                return None
            from actions.sail_actions import _find_port_on_world_map
            # NARROWED TO THE RAIL WHEN READING A LIST — the same fix the village reader
            # already carries, and for the same reason. The list is on the LEFT; the panel on
            # the right shows whatever is selected, under the same name. Live 2026-08-29 the
            # port reader matched '# Amsterdam' at x=1974 in that panel, tapped it, landed on
            # the event schedule, and the course was never set.
            from actions.sail_actions import _VILLAGE_LIST_MAX_X, list_bottom
            frame = self._frame()
            pos, _seen = _find_port_on_world_map(
                frame, where, x_max=_VILLAGE_LIST_MAX_X if in_list else None,
                y_max=list_bottom(frame) if in_list else None)

            # NEVER MATCH YOUR OWN TYPING — on this path too. Having typed 'Amst' into the
            # box, the box now reads 'Amst', which matches 'Amsterdam' as surely as any row
            # does. The village reader excludes the field; this one did not, so it tapped the
            # search box at (255,199) and the list never opened a destination (live
            # 2026-08-29). The rule belongs to the SCREEN, not to one reader.
            #
            # A BACKSTOP SINCE 2026-09-03, because this was the rule applied at the WRONG
            # LAYER: it REJECTED THE ANSWER instead of EXCLUDING THE CANDIDATE. The box scores
            # 1.00 on our own typing and the row 0.62, so the box won the reader's `best_conf`
            # — and this guard then threw away the whole read, taking the real row down with
            # it. Hunting Faro that day the row was on screen at (209,200) the entire time and
            # `_find_on_screen` returned None, so the search fell through to swiping the map
            # for a port in plain view. `_find_port_on_world_map` now drops the box from the
            # candidates, which lets the row win; this stays as a second line of defence for
            # the case where the box is the only match.
            if pos is not None and self._is_the_search_box(
                    frame, _AtPoint(cx=pos[0], cy=pos[1])):
                logger.info(f"[world_map] the {where!r} match sits in the search box — that "
                            "is what we typed, not a result")
                return None
            return pos
        except Exception as exc:
            logger.debug(f"[world_map] free read failed: {exc}")
            return None

    def _list_is_open_for(self, kind) -> bool:
        """Is the list this goal needs actually on screen?

        The rail's identity is what is IN it, never which icon we believe we tapped — the
        icons carry no label, so that belief is the thing needing checking.

        CANNOT TELL IS NOT NO, the same answer the village check has always given: reading an
        unreadable frame as "not ours" reopens the list on every tick forever, and tapping the
        rail while a list is open toggles it SHUT (measured 2026-08-24). Both checks must
        agree on this, or a vision hiccup behaves oppositely depending on the goal's kind.
        """
        # THE RAIL IS ONE COMPONENT AND ITS IDENTITY IS THE LIT TAB (user, 2026-09-16: "the
        # list and box are one component, they always show together, the list can be empty if
        # everything is filtered out, but it is still there").
        #
        # So this asks two independent things instead of two views of one thing ANDed
        # together: is the rail up, and which tab owns it. Neither depends on what is IN the
        # rail, which is what both previous versions got wrong in opposite directions — a
        # filter narrowed to one row read as "no list" (2026-08-24), and a typed-into box
        # read as "no list" from the moment the search SUCCEEDED (2026-09-16 at Svear, the
        # mission dying one leg out with the row on screen).
        #
        # The injection points stay, so existing tests drive this unchanged.
        if kind not in ("port", "village"):
            return True                            # not this rail's business — see above
        try:
            # THE INJECTED READER IS INSIDE THE GUARD TOO. It was, before this was rewritten,
            # and a test exists for exactly that: an injected reader that raises must read as
            # CANNOT TELL, not as "no" — treating it as no reopens the rail forever.
            if kind == "village" and self._village_list_open_fn is not None:
                return bool(self._village_list_open_fn())
            if kind == "port" and self._port_list_open_fn is not None:
                return bool(self._port_list_open_fn())
            # PARSE FIRST, SO "COULD NOT LOOK" STAYS DISTINCT FROM "NOT THERE". The detector
            # answers None for both, and only one of them may be read as a shut rail: an
            # unreadable frame taken for "no rail" reopens it on every tick forever, and
            # tapping the rail while it IS open toggles it shut (2026-08-24). So the parse is
            # done here, where a failure can fall into the CANNOT TELL guard below.
            from vision.omniparser import parse_fast_cached
            from vision.region_detectors.destination_rail import detect_destination_rail
            frame = self._frame()
            elements = list(parse_fast_cached(frame))
            if detect_destination_rail(frame, elements) is None:
                return False
            from actions.sail_actions import active_world_map_tab
            lit = active_world_map_tab(frame)
            if lit is None:
                return True                        # CANNOT TELL IS NOT NO
            return lit == self._TAB_FOR.get(kind, kind)
        except Exception as exc:                   # noqa: BLE001 — see above
            logger.debug(f"[world_map] rail check failed: {exc}")
            return True

    def _is_the_search_box(self, frame, el) -> bool:
        # `el` needs only a `cy`; `_AtPoint` lets a bare coordinate be checked the same way an
        # element is, so both readers apply one rule rather than two copies of it.
        """NEVER MATCH YOUR OWN TYPING.

        The search box holds what we typed into it, so it fuzzy-matches the thing we are
        searching for BY CONSTRUCTION — and it is never the answer. Live 2026-08-29 a previous
        run left 'Svea' in the field; this one read it back as 'sveal', scored it 0.80 against
        'Svear Village', announced the village was already on screen, and tapped the search box
        instead. Tapping a text field changes nothing, so it did that until the budget ran out.

        The row is identified by POSITION, not by what it says — what it says is the problem.
        """
        # ONE TEST, SHARED. This band and `_find_port_on_world_map`'s exclusion were two
        # copies of the same rule and they disagreed — the reader's looked for the search
        # FIELD, which is only findable when the box is empty, so on 2026-09-06 it failed to
        # exclude a box holding 'gijo' and this backstop then discarded the real 'Gijon' with
        # it. Both now ask `sail_actions.is_the_search_box`, which answers by POSITION.
        try:
            from actions.sail_actions import is_the_search_box
            return is_the_search_box(frame, getattr(el, "cx", 0), el.cy)
        except Exception:
            return False

    def _tap_at(self, x, y) -> None:
        if self._tap is not None:
            self._tap(x, y)
            return
        from actions import ui
        ui.tap_at(int(x), int(y), why="world map: the destination we are looking for")

    def _open_list(self, goal=None) -> None:
        """Open the rail by the DETECTED icon, never a remembered point.

        `ChromeDetector`-style template positions and calibrated constants both go stale;
        worse, a learned one was persisted as `port_list_icon` after it opened the VILLAGE
        list, and because the saved value RANKED the candidate sweep it pulled later attempts
        back toward the same wrong icon. Nothing about the map is persisted now
        (memory: world-map-state-dies-with-the-map).

        WHICH ICON DEPENDS ON THE TAB (user, 2026-08-29): on Port the list is the FIRST icon
        in the rail, on Explore the village list is the SECOND. This asked for the topmost
        one unconditionally — a regression, because the path it replaced knew that and this
        did not. It tapped the wrong icon eight times running while the map never changed.

        The rail's icons carry no label at all — OmniParser returns four bare 'icon's — so
        there is no word to match on and position is the only identity available. Which is
        why the icon is tried IN ORDER OF LIKELIHOOD and the next tick judges it: if the list
        did not open, the context is still `map_open` and the next candidate is tried. The
        old path did the same thing in a loop with its own verification; here the loop is the
        dispatcher's and the verification is the next perceive.
        """
        if self._open_list_fn is not None:
            self._open_list_fn()
            return

        # THE ROUTE TAB HAS NO LIST ICON — ITS LIST *IS* THE TAB (user, 2026-09-05: "it
        # should not try to tap the Port icon when it is on another tab, because the port
        # list icon is only on the Port tab").
        #
        # The rail's icons belong to whichever tab is lit: index 0 opens the PORT list,
        # index 1 the Explore/village list. A route goal falls through to `else 0` and so
        # aims at the PORT icon — a control that does not exist on the Route tab. There the
        # saved routes are already listed, so that coordinate is over the LIST, and tapping
        # it cannot open anything; it can only select a row.
        #
        # Live 2026-09-05 it landed on the divider between 'Sailing Route 2' and 'san to
        # london', selected the row above, and the bare `Move` that appeared as a RESULT of
        # that selection was then taken for a destination panel and pressed. The fleet sailed
        # a 39-day route on 6 days of supply.
        #
        # Nothing to open means nothing to tap: hand back, and the next tick classifies the
        # list that is already there (ROUTE_LIST) and searches it by name.
        if (getattr(goal, "kind", None) or "port") == "route":
            logger.info("[world_map] the Route tab lists its routes itself — there is no list "
                        "icon to open, so looking again rather than tapping the port rail")
            return

        from actions.sail_actions import (_explore_left_icons, _RAIL_FALLBACK_POINTS,
                                          _VILLAGE_LIST_ICON_INDEX)

        icons = _explore_left_icons(self._frame())
        detected = bool(icons)
        if not icons:
            # NOTHING TO LOOK UP HERE, AND THAT IS THE MEASUREMENT, NOT A GUESS. The rail's
            # icons are only detectable once a list is open behind them; over the bare map
            # the parse returns nothing at their x at all. Refusing outright left the search
            # with no way in — live 2026-09-01 it declined every tick and the leg stalled.
            #
            # The rail is fixed chrome, so its position is knowable; and the tap is JUDGED
            # the same way a detected icon's is, by whether a list opened. See
            # `_RAIL_FALLBACK_POINTS`.
            from vision.omniparser import parse_fast_cached
            from vision.region_detectors.destination_rail import left_margin_shift
            shift = left_margin_shift(parse_fast_cached(self._frame()))
            icons = [(x + shift, y) for x, y in _RAIL_FALLBACK_POINTS]
            logger.warning("[world_map] no icon rail detected — the rail is invisible to the "
                           "parse over a bare map, so trying its CALIBRATED positions; the "
                           "next tick says whether a list opened")

        kind = getattr(goal, "kind", None) or "port"
        first = _VILLAGE_LIST_ICON_INDEX if kind == "village" else 0
        if len(icons) <= first:
            logger.warning(f"[world_map] no rail position for the {kind} list — handing back")
            return
        pick = icons[first]

        # THE SAME ICON, OR NOTHING (user, 2026-09-08: "if it can not see a list, it should
        # not try another icon, that is almost always wrong").
        #
        # This walked the rail: the goal's own icon first, then every other one in turn, on
        # the theory that they carry no label so only the next tick can judge them. But the
        # rail's icons are not interchangeable candidates for one thing — each opens a
        # DIFFERENT list, and the one we want is known from the goal. Tapping a second is not
        # a retry, it is asking a different question.
        #
        # Live 2026-09-08 (frames 31-33 of trace_barter_cmd_2026-09-08T00-43-13): the port
        # icon at (66,171) opened the port list correctly — frame 32 shows it, search box and
        # all — and the next tick failed to SEE it, so this moved on to the next position
        # (70,300), the goods icon, and threw the open list away. It then reported "attempt 4
        # of 2", the bound having no effect, and the leg stalled until the no-progress guard
        # ended the mission.
        #
        # So a list that will not open is reported, not worked around. Re-tapping the SAME
        # point is the one honest retry — the game drops about one tap in twenty — and past
        # that the screen is refusing rather than dropping.
        if self._list_opened:
            self._list_taps = 0
        self._list_taps += 1
        if self._list_taps > _MAX_LIST_TAPS:
            logger.warning(f"[world_map] the {kind} list did not open after "
                           f"{_MAX_LIST_TAPS} taps at {pick} — reporting rather than trying "
                           "another icon, which would open a different list")
            return
        logger.info(f"[world_map] opening the {kind} list — "
                    f"{'icon' if detected else 'CALIBRATED point'} {pick} "
                    f"(attempt {self._list_taps} of {_MAX_LIST_TAPS}); the rail's icons carry "
                    f"no label, so the next tick says whether it opened")
        self._tap_at(*pick)

    def _type_prefix(self, prefix: str) -> None:
        """Tap the search box and type the query, at a human interval (anti-cheat).

        `_keyable_query` decides WHAT to type; this only sends it. The guard stays because a
        non-ASCII character reaching the input service ends the run rather than the search.
        """
        if not prefix or not prefix.isascii():
            logger.warning(f"[world_map] refusing to type {prefix!r} — the keyboard cannot "
                           "send it, and an empty query would clear the filter")
            return
        if self._type is not None:
            self._type(prefix)
            return
        from actions.sail_actions import _map_search_box, _type_search_prefix
        box = _map_search_box(self._frame())
        _type_search_prefix(box, prefix)

    def _keyboard_is_up(self) -> bool:
        """Is the soft keyboard showing? THE OS KNOWS — do not infer it from pixels."""
        if self._kb_up_fn is not None:
            return bool(self._kb_up_fn())
        # ONE CANONICAL READER. `sail_actions` asked the same question by counting short OCR
        # tokens and got a different answer; both now ask the OS through the same helper.
        from actions.adb_actions import keyboard_is_up as _kb_up
        return _kb_up()

    def _dismiss_keyboard(self) -> None:
        """Put the IME away without leaving the screen underneath it.

        This used to press BACK, on the docstring's own claim that Back hides the keyboard
        and nothing else. That held on the old phone and does not hold on this one — see
        `actions.adb_actions.hide_keyboard` for the A/B that settles it. Live 2026-09-15 one
        Back took the world map, the typed query and a filtered row reading 'Bordeaux', and
        the search restarted from sea.
        """
        if self._kb_dismiss_fn is not None:
            self._kb_dismiss_fn()
            return
        from actions.adb_actions import hide_keyboard as _hide
        _hide()

    # The rail's rows, as (label, x, y) — the shape `actions.ui.lists` works in. The crop is
    # the left panel, which is where this list lives; OCR of the whole frame would pick up the
    # map's own labels and the Village Info panel on the right.
    _RAIL_CROP = (0, 150, 650, 1080)

    def _rail_rows(self, frame=None):
        try:
            from actions.sail_actions import _ocr_frame
            fr = frame if frame is not None else self._frame()
            x0, y0 = self._RAIL_CROP[0], self._RAIL_CROP[1]
            return [(t, int(cx) + x0, int(cy) + y0)
                    for t, _conf, cx, cy in _ocr_frame(fr.crop(self._RAIL_CROP))]
        except Exception as exc:
            logger.debug(f"[world_map] could not read the rail rows: {exc}")
            return []

    def _rail_signature(self, frame=None):
        """Where the rail is scrolled to, comparable across ticks.

        THE SHARED TEST (actions.ui.lists.signature), used here rather than a fourth copy.
        This activity does ONE action per tick, so it cannot loop the way `find_in_list`
        does — it remembers the signature instead and compares on the next look. Same
        question, asked across ticks."""
        from actions.ui.lists import signature
        rows = self._rail_rows(frame)
        return signature(rows) if rows else None

    def _scroll_list(self) -> None:
        """Scroll the WORLD MAP's own destination list, down the left side."""
        if self._scroll is not None:
            self._scroll()
            return
        from actions import ui
        ui.scroll(300, 700, -260, why="world map list — the search did not surface it")

    def _seen_list_top(self) -> bool:
        """True once the trade list is known to be at its top.

        ASK WHETHER THE REWIND MOVED ANYTHING, not whether the scrollbar says `at_top`.
        Measured 2026-10-11 at Turk Village with the list already rewound: viewport
        (367,980), thumb (394,644) — the thumb's top sits 27px below the viewport's, so
        `at_top` is False at a list that cannot scroll up any further, and a gate waiting
        for it rewinds for ever. Eight rewinds, pixel-identical panel, "could not rewind
        the trade list to its top".

        A scroll that changes nothing is the end of travel, whichever end it is — the same
        signal `_list_has_ended` already trusts, and it needs no agreement between the
        thumb's geometry and the viewport's. `at_top` is kept only as a fast path.

        STICKY: the read scrolls away from the top immediately, so the question is "did this
        read begin there", not "is it there now".
        """
        if getattr(self, "_top_seen", False):
            return True
        try:
            from vision.list_position import bar_position, content_shift, scrollbar_thumb
            from actions.village_check import _list_viewport, trade_list_elements
            frame = self._frame()
            prev, self._rewind_prev = getattr(self, "_rewind_prev", None), frame
            viewport = _list_viewport(trade_list_elements(frame))
            if viewport is not None:
                at_top, _at_end = bar_position(scrollbar_thumb(frame, viewport), viewport)
                if at_top:
                    self._top_seen = True
                    return True
            if prev is None:
                return False               # no baseline yet — rewind once to make one
            dy, err, zero = content_shift(prev, frame)
            if not bool(dy != 0 and err < 0.6 * zero):
                self._top_seen = True      # the rewind moved nothing: this IS the top
            return bool(self._top_seen)
        except Exception as exc:           # noqa: BLE001 — a failed look, not a top
            logger.debug(f"[world_map] could not tell whether the list is at its top: {exc}")
            return False

    def _list_has_ended(self) -> bool:
        """True when the trade list cannot be scrolled any further.

        TWO SIGNALS, because neither alone is safe. A screen that did not MOVE might be a
        screen we failed to read; a scrollbar at the bottom might be a bar we misread. Both
        together are the end of the list, and that is the same pair `village_check` uses.

        Unreadable is NOT ended — a failed look is a reason to look again, never a reason to
        claim the list finished (`a-fallback-fires-when-guessing-is-worst`).
        """
        try:
            from vision.list_position import (bar_position, content_shift, scrollbar_thumb)
            from actions.village_check import _list_viewport, trade_list_elements
            frame = self._frame()
            prev, self._prev_list_frame = getattr(self, "_prev_list_frame", None), frame
            if prev is None:
                return False                      # nothing to compare against yet
            viewport = _list_viewport(trade_list_elements(frame))
            if viewport is None:
                return False
            _at_top, at_end = bar_position(scrollbar_thumb(frame, viewport), viewport)
            dy, err, zero = content_shift(prev, frame)
            moved = bool(dy != 0 and err < 0.6 * zero)
            return bool((not moved) and at_end)
        except Exception as exc:                  # noqa: BLE001 — a failed look, not an end
            logger.debug(f"[world_map] could not tell whether the list ended: {exc}")
            return False

    def _scroll_trade_list(self, up: bool = False) -> bool:
        """Scroll the VILLAGE PANEL's trade list. A DIFFERENT LIST, on the other side.

        Live 2026-08-30 at Hutu Village: this shared `_scroll_list` with the map's own list,
        so it swiped (300,700) — the left rail, which held one already-selected result and
        nothing to move — while the trade list it was reading sat in the panel on the RIGHT.
        Every scroll re-read the same screen, the read never completed, and the mission
        stopped after sixteen ticks holding a partial recipe. The `why=` string went with it,
        logging "the search did not surface it" about a search that was not running.

        The panel knows where it is, so ask it rather than pick a second coordinate: a bbox
        that moves with the layout cannot drift out of date the way a literal would.
        """
        if self._scroll_panel is not None:
            self._scroll_panel()
            return True
        from actions import ui
        from vision.omniparser import parse_fast_cached
        from vision.region_detectors.panels import detect_right_panel
        frame = self._frame()
        w = getattr(frame, "width", 0) or 0
        h = getattr(frame, "height", 0) or 0
        panel = detect_right_panel(list(parse_fast_cached(frame)), w, h) if (w and h) else None
        bbox = getattr(panel, "bbox", None) if panel is not None else None
        if not bbox:
            logger.warning("[world_map] the trade list needs scrolling but the right panel "
                           "was not located — not guessing where to swipe")
            return False
        x1, y1, x2, y2 = bbox
        # `up` rewinds a list an earlier read left part-way down; the distance is the same
        # either way, only the sign differs.
        ui.scroll((x1 + x2) // 2, (y1 + y2) // 2, 260 if up else -260,
                  why=f"the village panel's trade list ({'rewind' if up else 'advance'})")
        return True

    # ── the remote check's own readers, injectable like the rest ────────────
    def _read_base(self) -> dict:
        if self._read_base_fn is not None:
            return self._read_base_fn()
        from actions.village_check import parse_base_tab
        from vision.omniparser import parse_fast_cached
        return parse_base_tab(parse_fast_cached(self._frame())) or {}

    def _switch_to_base(self) -> None:
        """Back to the Base tab, where the day's rounds are. The panel remembers which tab it
        was left on, so this is not a step that can be assumed to have happened already."""
        if self._switch_tab_fn is not None:
            self._switch_tab_fn("base")
            return
        from actions import ui
        ui.tap_text(self._frame(), "base", why="Village Info -> Base tab (the day's rounds)")

    def _switch_to_barter(self) -> None:
        if self._switch_tab_fn is not None:
            self._switch_tab_fn("barter")
            return
        from actions import ui
        ui.tap_text(self._frame(), "barter", why="Village Info -> Barter tab")

    def _closeout_is_showing(self) -> bool:
        """Is `Closeout` the lit page of the Barter tab? False when it cannot be told: the read then
        goes on as it always did."""
        if self._read_screen_fn is not None:
            return False
        from actions.sail_actions import selected_tab_index
        from vision.omniparser import parse_fast_cached
        try:
            frame = self._frame()
            named = [((e.label or "").strip().lower(), (e.x1 + e.x2) // 2, (e.y1 + e.y2) // 2, e)
                     for e in parse_fast_cached(frame) or []]
            trades = next((n for n in named if n[0] == "trade list"), None)
            # beside it, not the column of the same name lower down
            closeout = next((n for n in named if trades and n[0] == "closeout"
                             and trades[3].y1 < n[2] < trades[3].y2), None)
            if closeout is None:
                return False
            points = [trades[1:3], closeout[1:3]]
            return selected_tab_index(frame, points, trailing_toggles=0) == 1
        except Exception as exc:                    # noqa: BLE001 — a look, not a decision
            logger.debug(f"[world_map] the barter page did not read: {exc}")
            return False

    def _switch_to_trade_list(self) -> None:
        from actions import ui
        ui.tap_text(self._frame(), "trade list", why="Village Info -> Barter -> Trade List")

    def _read_trade_screen(self):
        if self._read_screen_fn is not None:
            return self._read_screen_fn()
        from actions.village_check import parse_trade_list, trade_list_elements
        try:
            return parse_trade_list(trade_list_elements(self._frame()), self._frame())
        except Exception as exc:
            logger.debug(f"[world_map] trade screen unreadable: {exc}")
            return None

    def _merge_screens(self):
        if self._merge_fn is not None:
            return self._merge_fn(self._screens)
        from actions.village_check import merge_trade_screens
        return merge_trade_screens([s for s in self._screens if s])

    def _finish_the_read(self, goal) -> ActivityResult:
        trades = self._merge_screens()
        logger.info(f"[world_map] {goal.village}: read complete after "
                    f"{len(self._screens)} screen(s)")
        self._write_back(goal, trades)
        return ActivityResult(FINISHED,
                              {"village": goal.village, "trades": trades,
                               "base": dict(self._base),
                               "screens": len(self._screens)},
                              detail=str(goal))

    def _read_is_complete(self, goal, list_ended: bool = False) -> bool:
        """Stop when the good we came for is fully read, or the list has ended.

        MATERIALS ARE INVARIANT: a recipe does not lose an ingredient, so fewer than the KB
        knows means the read fell short, not that the recipe changed. That check is what
        `_target_complete` exists for, and it must be asked of the MERGED screens — asking
        the per-village list written by this same partial read is how a two-of-three recipe
        certified itself complete (2026-08-27).
        """
        if self._complete_fn is not None:
            return bool(self._complete_fn(self._merge_screens(), goal))
        if not goal.good:
            return bool(self._screens)          # nothing named — one screen is the answer
        try:
            from actions.village_check import _target_complete
            return bool(_target_complete(self._merge_screens(), goal.good, goal.village,
                                         list_ended))
        except Exception as exc:
            logger.debug(f"[world_map] completeness check failed: {exc}")
            return False

    def _read_events(self) -> list:
        if self._read_events_fn is not None:
            return self._read_events_fn()
        try:
            from vision.trade_event_reader import read_trade_events
            return list(read_trade_events(self._frame()) or [])
        except Exception as exc:
            logger.debug(f"[world_map] event schedule unreadable: {exc}")
            return []

    def _commit_departure(self, where: str) -> bool:
        """Tap the commit control on the panel that is ALREADY open, then clear the notice.

        NOT `commit_departure` — that primitive opens the world map and navigates to the
        destination itself, which is the whole flow. Called from a panel with the place
        already selected it would re-open the map and start again. (It was also called with
        no destination at all, so it raised on every live attempt from f9b31a6 until now.)

        The control is found where the action layer has always said it lives: the bottom
        action bar, verb+noun. Returns whether the tap went in — never whether the fleet
        moved, which is the next perceive's business.
        """
        if self._commit is not None:
            return bool(self._commit(where))
        from actions.sail_actions import (confirm_departure_notice,
                                          destination_commit_control)
        # `allow_bare_move`: a saved route's button says only `Move`. Opt-in, because a bare
        # `Move` is also the sea-waypoint marker — see `destination_commit_control`. By the
        # time we are here the classifier has already established this is a destination panel.
        pos = destination_commit_control(self._frame(), allow_bare_move=True)
        if pos is None:
            return False
        self._tap_at(*pos)
        notice = confirm_departure_notice(where)
        self._cannot_sail = notice["reason"] if notice.get("cannot_sail") else ""
        if not notice.get("seen") and self._commit_still_offered():
            # THE SAME BUTTON IS STILL THERE, SO NOTHING WAS COMMITTED. In a port a tap that lands
            # brings the notice, at sea the map closes within a second. Live 2026-12-13 at Karibib
            # neither happened, "no notice" passed for "nothing to confirm", and the fleet put to
            # sea with no course.
            logger.warning(f"[world_map] the tap for {where!r} changed nothing")
            return False
        return not (notice.get("seen") and not notice.get("confirmed"))


    def _not_committed(self, where: str, why: str) -> ActivityResult:
        """Look again, unless the game said this ship cannot go there: no look changes that."""
        refused, self._cannot_sail = self._cannot_sail, ""
        if refused:
            return ActivityResult(BLOCKED, {"where": where, "why": refused}, detail=refused)
        return ActivityResult(UNREAD, {"where": where}, detail=why)

    @staticmethod
    def _commit_still_offered() -> bool:
        from actions.sail_actions import destination_commit_control
        from capture.adb_capture import capture_screen
        return destination_commit_control(capture_screen(), allow_bare_move=True) is not None


# The map moves further than the finger. Measured 2026-12-13 over five drags, 1.9 to 2.2.
_MAP_PER_FINGER = 2.1
# The furthest one drag may move the map and leave enough of the old view to measure it by.
_MAX_DRAG = (1600, 700)
# THE SEARCH, when no port round the fleet is low (user, 2026-12-17): north, then east or west as it
# falls out, and on round a rectangle in that direction. Four sides of it are twice as long as the
# first two swipes, and an inch of finger north would leave no room for two inches south: this is
# 0.85 of an inch across and a third of one up, in map px. Then the search ends.
_TO_A_SIDE = (700, 300)
_ROUGHLY = 0.10                  # each stop is off by up to this much, so no two rectangles agree
_STOPS = 6                       # where the fleet is, and the five round it


def _round_the_fleet() -> list:
    side = random.choice((1, -1))
    return [tuple(round(_TO_A_SIDE[i] * (way + random.uniform(-_ROUGHLY, _ROUGHLY)))
                  for i, way in enumerate(stop))
            for stop in ((0, -1), (side, -1), (side, 1), (-side, 1), (-side, -1))]


_ZOOM_FROM = (150, 60)           # this near the middle, a place and what is round it stay in view
_NUDGE = (150, 150)              # map px: more than a plate is high or a tab's row
_ONE_LEVEL_IN = 3.07             # one level closer against the normal one; Ceuta to Casablanca
_ONE_LEVEL_OUT = 0.352           # one level further away; measured over 16 ports, 2026-12-17
_LOWER_FROM_AFAR = 32            # the number stands under a castle there too
_LOWER_CLOSE_UP = 29             # there a castle stands over each name and pushes the number down
# Ports whose names and numbers can lie over each other at the normal level: a name is up to 300 px
# wide, and name, number and icon together are 124 high.
_OVERLAP = (150, 124)
_MAX_ZOOMS = 2                   # times one search sets the zoom because no port is named


def _is_near(at, place, zoom) -> bool:
    """Close enough to `place` for the two to overlap at the normal level?"""
    spare = 0 if zoom == 1.0 else 30
    return (abs(at[0] - place[0]) <= _OVERLAP[0] * zoom + spare
            and abs(at[1] - place[1]) <= _OVERLAP[1] * zoom + spare)


def _is_among(at, places, within) -> bool:
    return any(abs(at[0] - x) < within[0] and abs(at[1] - y) < within[1] for x, y in places)


class _LowPortSearch:
    """What one search for a low port has settled so far, in positions on the CENTRED map."""

    def __init__(self) -> None:
        self.centred = False
        self.judged: list = []       # plates already opened
        self.unread = 0              # of those, the ones nobody could judge
        self.asked = None            # the plate whose City Info was asked for
        self.misses = 0              # taps on it that opened nothing
        self.looks = 0               # looks at a City Info that could not be read
        # THE VIEW: how far the middle of the screen is from the fleet, in map px.
        self.view = (0, 0)
        self.targets: list = [(0, 0)]    # views to look from; the first is the current one
        self.stops = 0                   # the ones done with, reached or not
        self.unclear: list = []          # numbers with something over them
        self.clear: list = []            # numbers seen whole, whatever they said
        self.seen_at = None              # the last frame read at the normal level
        self.views: list = []            # (view, controls, w, h) already read
        self.zooms = 0                   # times this search set the map's zoom
        self.named = False               # ports were named at that zoom, so it is the right one
        self.beyond: list = []           # plates further away than the supplies last
        self.dragged = None              # the frame the last drag was made on
        self.moving = (0, 0)             # what that drag was asked to do, in map px
        self.still = 0                   # drags in a row that moved nothing
        self.there = False               # the swipe towards this stop has been made
        # THE CLOSE LOOK at ports that overlap. It is a search of its own, one level in, and the one
        # it came from goes on afterwards where it was.
        self.close_on = None             # the place to zoom in on
        self.looked_at: list = []        # the ones done with: nothing low within reach of them
        self.settled: list = []          # of those, the ones where everything could be read
        self.before = None               # in a close look: the search it came from
        self.near = None                 # in a close look: the only place it is about

    @property
    def progress(self) -> int:
        """Grows with every place done with, so that a search which gets on is not a circle."""
        return (len(self.judged) + len(self.looked_at) + self.stops
                + (self.before.progress if self.before else 0))

    def pass_over(self, places) -> None:
        """Out of reach. The same port is seen from several stops, and is still one port."""
        for at in places:
            if not _is_among(at, self.beyond, (60, 50)):
                self.beyond.append(at)

    def settled_for(self, goal, size) -> tuple:
        """The places the next search need not zoom in on again."""
        return tuple(filter(None, (_on_the_chart(goal, (x - size[0] // 2, y - size[1] // 2))
                                   for x, y in self.settled)))

    def look_closer_at(self, at, middle) -> None:
        self.close_on, self.still = at, 0
        self.targets.insert(0, (at[0] - middle[0], at[1] - middle[1]))

    def close_up(self, frame):
        """The search that looks at `close_on`, with the map one level in about the same middle."""
        mx, my, k = frame.width // 2, frame.height // 2, _ONE_LEVEL_IN

        def closer(at):
            return (round(mx + (at[0] - mx) * k), round(my + (at[1] - my) * k) + _LOWER_CLOSE_UP)
        close = _LowPortSearch()
        close.before, close.near = self, closer(self.close_on)
        close.judged = [closer(at) for at in self.judged]
        close.view = (round(self.view[0] * k), round(self.view[1] * k))
        close.targets, close.centred, close.zooms = [close.view], True, _MAX_ZOOMS
        return close

    def back_out(self):
        """The close look found nothing low: the search it came from, told so. None outside one.
        It goes on from where the map is, which the next look measures."""
        search = self.before
        if search is not None:
            unread = self.unread or int(not self.has_seen(self.near))
            search.unread += unread
            search.looked_at.append(search.close_on)
            if not unread and not self.beyond:
                search.settled.append(search.close_on)
            search.targets.pop(0)
            search.close_on = None
        return search

    def centred_place(self, plate):
        """`plate`, with its box where it would be on the centred map."""
        (dx, dy), (x1, y1, x2, y2) = self.view, plate.box
        return type(plate)((x1 + dx, y1 + dy, x2 + dx, y2 + dy), plate.verdict, plate.whole)

    def has_seen(self, at) -> bool:
        """Was this place of the centred map in clear view of one of the looks so far?"""
        for (vx, vy), controls, w, h in self.views:
            x, y = at[0] - vx, at[1] - vy
            if 60 < x < w - 60 and 30 < y < h - 30 and not any(
                    a <= x <= c and b <= y <= d for a, b, c, d in controls):
                return True
        return False

    def measure(self, frame) -> None:
        """Where the last drag left the view. Where that cannot be seen, over the open sea, the drag
        is taken to have done what was asked: roughly right is enough, and starting over is not."""
        if self.dragged is None:
            return
        from vision.region_detectors.map_shift import map_shift
        moved, self.dragged = map_shift(self.dragged, frame), None
        asked, self.moving = self.moving, (0, 0)
        moved = asked if moved is None else moved
        self.view = (self.view[0] - moved[0], self.view[1] - moved[1])
        if asked == (0, 0):
            return                      # back from a close look: no drag was made, so none failed
        self.still = self.still + 1 if max(map(abs, moved)) < 20 else 0
        self.there = not self.still

    def drag_wanted(self):
        """How far the map's content must move for the next look, or None: look from here."""
        dx, dy = self.view[0] - self.targets[0][0], self.view[1] - self.targets[0][1]
        if self.close_on is None and self.there or (
                abs(dx) <= _ZOOM_FROM[0] and abs(dy) <= _ZOOM_FROM[1]):
            return None                        # one swipe to a stop; where it ends is the stop
        if self.still >= 2:
            return None                        # the edge of the world: this is as far as it goes
        return (max(-_MAX_DRAG[0], min(_MAX_DRAG[0], dx)),
                max(-_MAX_DRAG[1], min(_MAX_DRAG[1], dy)))

    def next_view(self) -> bool:
        """Nothing low from here. Another place to look from, or False when there is none."""
        self.stops += 1
        if self.stops == 1:
            self.targets += _round_the_fleet()
        if len(self.targets) == 1:
            return False
        self.targets.pop(0)
        self.still, self.there = 0, False
        return True

    def was_clear(self, at) -> bool:
        return _is_among(at, self.clear, (30, 25))

    def has_judged(self, at, from_afar=False) -> bool:
        return (_is_among(at, self.judged, (60, 50) if from_afar else (30, 25))
                or any(_is_near(at, place, 1.0) for place in self.looked_at))

    def give_up_on_asked(self) -> None:
        self.judged.append(self.asked.centre)
        self.unread += 1
        self.asked, self.misses, self.looks = None, 0, 0


_PX_PER_UNIT = 1.98              # this map against the port catalogue; from 8 voyages, 1.94 to 1.99


def _names_are_drawn(els) -> bool:
    from brain.sea_distance import port_position
    return any(port_position(e.label) is not None for e in els if e.label)


def _days_to(goal, dx, dy) -> Optional[float]:
    """Days by sea from the fleet to the place (dx, dy) px from it, or None when nobody can say."""
    from brain.sea_distance import port_position, sailing_days
    here = port_position(goal.origin)
    if here is None:
        return None
    return sailing_days(here, (here[0] + dx / _PX_PER_UNIT, here[1] + dy / _PX_PER_UNIT))


def _on_the_chart(goal, off) -> Optional[tuple]:
    """Where the place `off` px from the fleet is in the port catalogue, or None without its port."""
    from brain.sea_distance import port_position
    here = port_position(goal.origin)
    return here and (here[0] + off[0] / _PX_PER_UNIT, here[1] + off[1] / _PX_PER_UNIT)


def _is_settled(goal, off) -> bool:
    """Was this covered number looked at close up before, from another port? The catalogue and the
    map agree to 30 or 40 px, and a close look reads 150 x 124 px round its place."""
    at = _on_the_chart(goal, off) if goal.settled else None
    return at is not None and any(abs(at[0] - x) * _PX_PER_UNIT < 60
                                  and abs(at[1] - y) * _PX_PER_UNIT < 50 for x, y in goal.settled)


def _beyond(goal, days) -> bool:
    """Out of reach? A place the chart cannot answer for is; without the fleet's port nothing is."""
    from brain.sea_distance import port_position
    if goal.reach is None or port_position(goal.origin) is None:
        return False
    return days is None or days > goal.reach


def _map_furniture(frame, els, mode) -> list:
    """Boxes the map's own controls cover. A plate under one cannot be tapped: the control takes
    the tap. Measured from the controls themselves, which move with the phone's landscape."""
    w, h = frame.width, frame.height
    x1, _, x2, y2 = mode.selector_box
    width = x2 - x1
    left = x1 - width                                     # `My Location`, one button to the left
    boxes = [(0, 0, w, int(h * 0.10)),                    # title, tabs, home
             (0, int(h * 0.96), w, h),                    # the status line
             (left - 30, int(h * 0.82), x2 + 30, h),      # the three buttons
             (left - 30, int(h * 0.09), left + 90, int(h * 0.34))]     # the list icons
    # `Go to City` ONLY WHEN IT IS THERE. It comes with a port's panel, and the bare map has none:
    # ignored always, it hid Toamasina's `4` and the run ended with "no port in sight is below
    # 1,000" (live 2026-12-13).
    button = (int(w * 0.39), int(h * 0.82), int(w * 0.63), h)
    if any((e.label or "").strip().lower().startswith(("go to", "move"))
           and button[0] < (e.x1 + e.x2) / 2 < button[2] and (e.y1 + e.y2) / 2 > button[1]
           for e in els):
        boxes.append(button)
    legend = [e for e in els if "undiscovered" in (e.label or "").lower()]
    if legend:
        boxes.append((legend[0].x1 - 40, legend[0].y1 - 30, w, h))
    return boxes


# A prefix, not the whole name: OCR mangles accents and the game filters as you type.
_PREFIX_LEN = 4
# How far the prefix may be walked back when the filter comes back empty. Three
# gets `Gijo` down to `G`, which cannot exclude anything; past that the query is
# not the problem.
_MAX_SHORTENINGS = 3

# One re-tap answers a dropped tap, which the game does about once in twenty. Past that the
# rail is refusing, and the answer is to REPORT — never to tap a different icon, which opens
# a different list (user, 2026-09-08).
_MAX_LIST_TAPS = 2
# Typing twice on the same destination means the box did not take it. Scrolling is next.
# How far from the search box's centre still counts as the search box's own row. The field is
# a single line; anything sharing its band is its text or its furniture, never a list row.
_SEARCH_BOX_BAND = 40

@dataclass(frozen=True)
class _AtPoint:
    """A bare coordinate, shaped like an element, so the search-box test works on both.

    One rule, applied by both readers. Two copies would drift, and the one that drifted would
    tap a text field.
    """

    cx: int
    cy: int


# How many times to trust the free read of the map before falling back to the rail. Once: a
# look that did not pay off is not a reason to look again at an unchanged screen.
_MAX_FREE_TAPS = 1

_MAX_TYPED = 2              # typings that must LAND before we fall back to scrolling
_MAX_TYPE_ATTEMPTS = 4      # ...and how many may be SENT trying to land them
# Another place's panel, closed so the map can be searched. TWO, because a stale panel
# is cleared by one Back and a second says the Back is not landing — at which point it
# is a fact to report, not something to grind at.
_MAX_PANEL_CLOSES = 2
_MAX_KB_CLEARS = 2
# Putting the keyboard away as routine hygiene BEFORE reading or tapping, budgeted apart
# from _MAX_KB_CLEARS above. That one is the poisoned-query recovery and resets the typing
# attempts; sharing a budget would let hygiene exhaust the remedy.
_MAX_KB_HYGIENE = 4
# The backup's own bound — a rail that never surfaces it is a fact to report, not to grind at.
# The port list is long and unsorted, and six swipes did not reach Barcelona from
# Tripoli even once the list was open (live 2026-09-01). Typing is the real
# mechanism; scrolling is the fallback, and it needs enough room to finish.
_MAX_SCROLLS = 20

# The trade list's own bound. It is the BACKUP for a list that will not surface what we
# came for, not a plan — the read stops when the good is complete or the list ends.
_MAX_LIST_SCROLLS = 8
# Enough to rewind a list left part-way down by an earlier read, and few enough that a list
# whose top cannot be measured costs a few ticks rather than the whole read. Svear's five goods
# take five rewinds from the bottom and a sixth to see that it stopped (2026-12-13).
_MAX_REWINDS = 8
_MAX_TRADE_LIST_TAPS = 3

# WHICH GOAL EACH SCREEN ANSWERS FOR. The world map serves four errands and has eight
# sub-screens, and a handler is written for ONE errand — but only two of them checked, so the
# rest answered for whatever goal arrived.
#
# Live 2026-08-29: a `ChooseDestination` tap landed on the event schedule, `_on_event_schedule`
# reported FINISHED ("the schedule lists 0 events"), and `SailRunner` read that as the course
# being set. The ship then sat at sea with no destination while everything upstream believed
# it was under way. A handler answering for a goal it was not written for is worse than one
# that fails, because it succeeds.
WorldMapActivity._HANDLERS = {
    _ctx.MAP_OPEN:             (WorldMapActivity._on_map,
                                (ChooseDestination, RemoteCheck, MoveViaLocationInfo,
                                 ReadEventSchedule)),
    _ctx.DESTINATION_LIST:     (WorldMapActivity._on_list,
                                (ChooseDestination, RemoteCheck)),
    _ctx.DESTINATION_PANEL:    (WorldMapActivity._on_panel, (ChooseDestination,)),
    _ctx.ROUTE_LIST:           (WorldMapActivity._on_route_list, (ChooseDestination,)),
    # BOTH ERRANDS, like the city panel above. This panel is what a village pin opens, and
    # its gold 'Move to Village' button is how a course to a village is committed.
    _ctx.VILLAGE_INFO_BASE:    (WorldMapActivity._on_village_info_base,
                                (RemoteCheck, ChooseDestination)),
    _ctx.VILLAGE_INFO_BARTER:  (WorldMapActivity._on_village_info_barter,
                                (RemoteCheck, ChooseDestination)),
    _ctx.EVENT_SCHEDULE:       (WorldMapActivity._on_event_schedule, (ReadEventSchedule,)),
    # BOTH ERRANDS. This panel and the bottom bar are the same fact seen twice — a place is
    # selected and its gold Move button is showing — and both handlers do the same thing.
    # When a map pin opens the panel, the panel wins the classification, so refusing
    # ChooseDestination here would hand back on the one screen that can commit it.
    _ctx.LOCATION_INFO:        (WorldMapActivity._on_location_info,
                                (MoveViaLocationInfo, ChooseDestination)),
}
assert set(WorldMapActivity._HANDLERS) == set(WorldMapActivity.CONTEXT_STATES), \
    "every declared context state needs a handler, and vice versa"

# THE SAME SCREENS, READ FOR ANOTHER ERRAND. A port left selected shows its `Go to City` button
# on the bare map, which is the panel to a voyage and furniture to a search.
WorldMapActivity._LOW_PORT_HANDLERS = {
    _ctx.MAP_OPEN:          WorldMapActivity._look_for_a_low_port,
    _ctx.DESTINATION_PANEL: WorldMapActivity._look_for_a_low_port,
    _ctx.LOCATION_INFO:     WorldMapActivity._judge_the_open_port,
    _ctx.DESTINATION_LIST:  WorldMapActivity._close_the_rail,
}
