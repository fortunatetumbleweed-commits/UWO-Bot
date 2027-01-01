"""The task runner for one sail leg, port to port or port to village. PASSIVE.

Guiding Principle #7. It answers one question per consult: given where the fleet is and what
just came back, what should the dispatcher do next?

    in a building        -> nothing to ask; the dispatcher routes out
    at a port, departing -> Depart (the harbour, so the leg starts topped up)
    at sea, no course    -> ChooseDestination
    at sea, under way    -> ArriveAshore
    ashore after sailing -> done

WHAT THIS REPLACES. `SailToGoal` is an eight-phase state machine — INIT, EXIT_BUILDING,
GO_TO_HARBOR, FLEET_CHECK, DEPART, SEA_NAVIGATE, WORLD_MAP, SAILING — that walks to the
harbour, opens the world map, picks the destination and then POLLS FOR ARRIVAL in its own
SAILING phase. Every one of those has an owner now:

  EXIT_BUILDING / GO_TO_HARBOR   the dispatcher's routing (ENTER_BUILDING, EXIT_BUILDING)
  DEPART                          HarborActivity
  SEA_NAVIGATE / WORLD_MAP        ChooseDestination -> OPEN_WORLD_MAP -> WorldMapActivity
  SAILING                         SeaActivity, which watches the ETA

The SAILING phase is the one that mattered most. It was a second sea watch that did not
perceive through the dispatcher, so it received neither the interruptor pass that dismisses a
daily-news popup nor `IdleLockActivity` — the exact failure `_await_route_arrival` was deleted
for, still live on every port and village leg.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from brain.activities.harbor import Depart
from brain.activities.sea import ArriveAshore, ListPorts
from brain.activities.world_map import ChooseDestination, ReadCargoPrices
from brain.dispatcher import still_working, BLOCKED, FINISHED, UNRECOGNISED, WORKING

UNDER_WAY = "under-way"
ARRIVED = "arrived"
FAILED = "failed"

# Where a voyage can end. Anywhere ashore, in other words — which port it is gets checked
# against the destination by the caller, not here.
_ASHORE = ("port_overworld", "village", "port_map")
_AT_SEA = ("sea", "sea_cinematic")
_UNDER_WAY_SPEED = 5.0        # below it the ship is still gathering way and its ETA says nothing
_WORTH_LEARNING_DAYS = 4       # the HUD counts whole days, so a shorter voyage says little


_LOOK_AT_PRICES_DAYS = 5       # a voyage this long sleeps long enough to open the map meanwhile
_MOST_DAYS = 60        # more than the Adventure ratio's 48, the longest seen
_A_LEAP = 20           # a shorter one may be the last reading's mistake, not this one's


@dataclass
class SailRunner:
    """One leg to `destination`.

    `resupply` departs through the harbour rather than straight off the map, so the leg
    starts topped up — supplies load at Supply Departure, which is why 0 days in port is
    normal and gating on it aborts good missions.
    """

    destination: str
    kind: str = "port"                 # 'port', 'village' or 'route'
    resupply: bool = True
    min_supply_days: Optional[float] = None
    ends_at: str = ""                  # a route only: where it has to end
    prices_at: tuple = ()              # [(port, goods)]: looked up on the map once under way, where the voyage is long

    status: str = UNDER_WAY
    reason: str = ""
    port: Optional[str] = None
    elsewhere: str = ""                # where the route really ends, when that is not `ends_at`

    # Bounds. Each is a backstop against a step that reports success and changes nothing,
    # never a policy: the world decides when a leg is done, and these decide when to stop
    # asking it the same question.
    _MAX_DEPARTS: int = 2
    _MAX_COURSES: int = 2

    # TWO DIFFERENT FACTS, and collapsing them made a leg arrive before it left.
    #   `_seen_sea`      — the fleet has been OBSERVED at sea. Only this can mean arrival.
    #   `_departure_ok`  — the harbour CONFIRMED a departure. Only this suppresses re-asking.
    # Setting one flag for both read "departed and ashore" as arrival on the tick between the
    # harbour's confirmation and the ship actually leaving, so the leg finished at its origin.
    _seen_sea: bool = field(default=False)
    _days: Optional[int] = None              # the days of supply last believed on this voyage
    _set_out_from: Optional[str] = None      # the first shore state this leg saw
    _departure_ok: bool = field(default=False)
    _course_set: bool = field(default=False)
    _departs: int = field(default=0)
    _courses: int = field(default=0)
    _pending: Any = None
    # PUTTING IN FOR SUPPLIES (`brain.resupply`). The port the leg turned aside to, while it is
    # sailing there; and once it has been, that the next departure goes through the harbour,
    # which is where supplies are loaded, even on a leg that left straight off the map.
    _putting_in: Optional[str] = None
    _resupplied: bool = field(default=False)
    # Which port that is. `_stops` are the listed ones not tried yet, `_stop_km` the distance of the one
    # being tried (None: settled, nothing more to compare), `_tried` the days each turned out to take.
    _stops: list = field(default_factory=list)
    _stop_km: Optional[float] = None
    _long_looks: int = 0
    _tried: dict = field(default_factory=dict)
    _at_sea: dict = field(default_factory=dict)      # the last report from the sea
    _voyage: dict = field(default_factory=dict)      # what this voyage showed, kept on arrival

    # ── the interface the dispatcher uses ────────────────────────────────────

    def next_goal(self, result: Optional[Any], state: Any) -> Optional[Any]:
        if result is not None and self._absorb(result):
            return None

        where = getattr(state, "state", None) or getattr(state, "location", None)

        if where in _AT_SEA:
            # BEING AT SEA IS THE DEPARTURE, whatever produced it. The fleet may have been at
            # sea when the leg began, so this is read from the world rather than remembered
            # from a Depart that may never have been asked for (Guiding Principle #2).
            self._seen_sea = True
        elif where in _ASHORE:
            # A SHORT HOP CAN BE OVER BEFORE THE SEA IS SEEN. A village has no harbour, so a leg
            # that set out from a port and stands in one has sailed. Live 2026-12-22, Doha to
            # Qashqai: the bot looked for the harbour while the fleet crossed, then asked the
            # village to depart and ended the mission where it wanted to be.
            if self._set_out_from is None:
                self._set_out_from = where
            elif self._course_set and where == "village" != self._set_out_from:
                self._seen_sea = True

        # ALREADY THERE? THEN DO NOT SAIL. `drive_sail_to` checked this and it is not
        # optional: the scheduler can pick the port the fleet is standing in, and a leg that
        # departs anyway crosses the map to arrive where it started. Live 2026-08-17 (Malé)
        # it did exactly that, because the port name read None and the check was skipped.
        #
        # The name is compared loosely because OCR is: 'Lisboa' may come back with a trailing
        # mark or a dropped accent, and a prefix on either side is enough when the answer only
        # decides whether to sail at all.
        if not self._seen_sea and where in _ASHORE and _same_place(
                getattr(state, "port", None), self.destination):
            self.status = ARRIVED
            self.port = getattr(state, "port", None)
            self.reason = f"already at {self.destination}"
            logger.info(f"[sail] {self.reason} — not sailing")
            self._pending = None
            return None

        if self._seen_sea and where in _ASHORE:
            # ARRIVED. Which port it is belongs to the caller: this runner was told where to
            # sail, not how to recognise success, and re-checking the name here would be a
            # second copy of a decision the mission already owns.
            if self._landed(getattr(state, "port", None)):
                return None

        # THE GOAL PERSISTS UNTIL THE PHASE ENDS, whatever screen we are looking at.
        #
        # Returning None for a screen this runner does not recognise ended the leg: None
        # means FINISHED to the loop, so standing in the harbour — where the Depart is
        # actually worked — stopped the task. It is also what makes routing possible at all,
        # since `to_intent` needs a goal to turn into ENTER_BUILDING or EXIT_BUILDING. So the
        # phase decides what to ask for, and where we are decides only whether the phase has
        # moved on.
        # THE COURSE COMES FIRST, THEN THE DEPARTURE (user, 2026-08-29).
        #
        # This asked for the departure first and set the course afterwards, at sea. The ship
        # duly left London and sat there: HUD destination None, ETA None, speed 0.0 — put to
        # sea with nowhere to go. Supply Departure sails toward a destination that has
        # ALREADY been chosen; without one it is just leaving.
        #
        # The order is safe whichever way the game behaves. If committing a destination on
        # the map sails immediately, the next tick reads `sea`, `_departed` becomes true by
        # OBSERVATION and the harbour step is skipped. If it only sets the course, the
        # harbour then departs toward it — topped up, which is why the leg goes that way at
        # all.
        if not self._course_set:
            return self._ask_for_a_course()
        if not (self._seen_sea or self._departure_ok):
            return self._ask_to_depart()
        if where in _AT_SEA and self._may_look_at_prices():
            (port, goods), self.prices_at = self.prices_at[0], tuple(self.prices_at[1:])
            self._pending = ReadCargoPrices(port, tuple(goods))
        if not isinstance(self._pending, (ListPorts, ReadCargoPrices)):
            self._pending = ArriveAshore(f"the leg to {self._bound_for}")
        return self._pending

    def _may_look_at_prices(self) -> bool:
        """The fleet sails on while the map is open, so this costs a long voyage nothing (2027-01-01)."""
        eta, speed = self._at_sea.get("eta_days"), self._at_sea.get("speed")
        return bool(self.prices_at and self._putting_in is None and isinstance(self._pending, ArriveAshore)
                    and (eta or 0) >= _LOOK_AT_PRICES_DAYS and (speed or 0) >= _UNDER_WAY_SPEED)

    @property
    def _bound_for(self) -> str:
        return self._putting_in or self.destination

    def _landed(self, port: Optional[str]) -> bool:
        """Ashore after sailing: the end of the leg, or of the detour for supplies, after which
        the leg sets out again for its destination, through the harbour."""
        self._pending = None
        self._keep_the_voyage(port)
        if self._putting_in is None:
            self.status, self.port = ARRIVED, port
            return True
        logger.info(f"[sail] put in at {port or self._putting_in} for supplies — on to "
                    f"{self.destination} through the harbour")
        self._putting_in, self._resupplied, self._days = None, True, None
        self._seen_sea = self._departure_ok = self._course_set = False
        self._courses = self._departs = 0
        self._stops, self._stop_km, self._tried = [], None, {}
        return False

    def _believed(self, days: Optional[int]) -> Optional[int]:
        """SUPPLIES DO NOT GROW AT SEA, except on a route, which loads them at its stops. The ship before
        "5 Days of Sailing Left" is read as a digit at times: 45 on 2026-12-22 between a 7 and a 6, with
        14 days to go, and 415 for 15. A leap up loses that digit, or is no reading at all."""
        if days is None or self.kind == "route":
            return days
        last = _MOST_DAYS if self._days is None else self._days
        if days > last + _A_LEAP:
            rest = int(str(days)[1:] or 0)
            logger.info(f"[sail] {days}d of supply after {self._days}d is the ship read as a digit")
            days = rest if 0 < rest <= last else None
        self._days = self._days if days is None else days
        return days

    def _learn(self, observed: dict) -> None:
        """What the voyage shows, from the first reading that says something to the last; kept on arrival. Not on
        a route, whose ETA is the whole route's, and not by the first ETA, which reads high after a new course."""
        eta, speed, latlon, seen, supply = (observed.get(k) for k in (
            "eta_days", "speed", "latlon", "etas_seen", "supply_days"))
        if self.kind == "route" or eta is None or supply is None:
            return
        if self._voyage.get("to") == self._bound_for:
            self._voyage["left"] = supply - eta                 # what will be aboard on arrival
        elif (latlon and (seen or 0) >= 2 and eta >= _WORTH_LEARNING_DAYS
                and (speed or 0) >= _UNDER_WAY_SPEED):
            self._voyage = {"latlon": latlon, "to": self._bound_for, "eta": eta, "speed": speed,
                            "supply": supply, "left": None}

    def _keep_the_voyage(self, port: Optional[str]) -> None:
        from brain.sea_distance import learn_voyage
        v, self._voyage = self._voyage, {}
        if v and (port is None or _same_place(port, v["to"])):
            used = None if v["left"] is None else v["supply"] - v["left"]
            learn_voyage(v["latlon"], v["to"], v["eta"], v["speed"], used)

    def _turn_aside(self, observed: dict) -> None:
        """The supply rule (`brain.resupply`), weighed on every report from the sea."""
        from brain import resupply
        days, eta = observed.get("supply_days"), observed.get("eta_days")
        if self._putting_in is not None:
            self._weigh_the_stop(observed)
        elif resupply.needs_resupply(days, eta, self.kind == "route",
                                     to_a_village=self.kind == "village"):
            logger.info(f"[sail] {days}d of supply and {eta}d to {self.destination}: looking for "
                        "the nearest port in the list")
            self._at_sea, self._pending = observed, ListPorts()

    def _weigh_the_stop(self, observed: dict) -> None:
        """Does the port being put in at really take as long as its distance? If not, the next one;
        and with none left, the shortest of those tried."""
        from brain import resupply
        eta, speed, dest = (observed.get(k) for k in ("eta_days", "speed", "destination"))
        if (self._stop_km is None or eta is None or not speed or speed < _UNDER_WAY_SPEED
                or (dest and not _same_place(dest, self._putting_in))):
            return
        if not resupply.too_long(eta, self._stop_km, speed, observed.get("supply_days")):
            self._stop_km = None
            return
        self._long_looks += 1
        if self._long_looks < 2:             # the first ETA after a new course reads high
            return
        self._tried[self._putting_in] = eta
        logger.info(f"[sail] {self._putting_in} is {self._stop_km:.0f} km off but takes {eta}d")
        if self._stops:
            self._put_in_at(*self._stops.pop(0))
            return
        best = min(self._tried, key=self._tried.get)
        if best == self._putting_in:
            self._stop_km = None
        else:
            self._put_in_at(best, None)

    def _put_in_at(self, port: str, km: Optional[float]) -> None:
        logger.info(f"[sail] putting in at {port} for supplies")
        self._putting_in, self._stop_km, self._long_looks = port, km, 0
        self._course_set, self._courses, self._pending = False, 0, None

    def _ports_near(self, ports) -> None:
        """The list was read, or could not be: then the chart is asked."""
        from brain import resupply
        from brain.sea_distance import from_latlon
        self._stops = resupply.stops_to_try(ports, self.destination)
        if self._stops:
            self._put_in_at(*self._stops.pop(0))
            return
        days, eta, latlon = (self._at_sea.get(k) for k in ("supply_days", "eta_days", "latlon"))
        if not latlon:
            logger.info(f"[sail] {days}d of supply and {eta}d to sail, but the position did "
                        "not read — looking again before turning aside")
            return
        port = resupply.resupply_port(from_latlon(*latlon), self.destination, float(days))
        if port is None:
            logger.warning(f"[sail] {days}d of supply and {eta}d to sail, and the chart knows "
                           f"no port near {latlon}")
            return
        self._put_in_at(port, None)

    # ── what to ask for ──────────────────────────────────────────────────────

    def _ask_to_depart(self):
        if not self.resupply and not self._resupplied:
            # Straight off the map. The course itself is what puts the fleet to sea.
            return self._ask_for_a_course()
        if isinstance(self._pending, Depart):
            return self._pending          # the same attempt, still being worked
        if self._departs >= self._MAX_DEPARTS:
            self.status = FAILED
            self.reason = f"could not put to sea after {self._departs} attempts"
            logger.warning(f"[sail] {self.reason}")
            self._pending = None
            return None
        self._departs += 1
        self._pending = Depart(destination=self._bound_for)
        logger.info(f"[sail] departing for {self.destination!r} "
                    f"({self._departs}/{self._MAX_DEPARTS})")
        return self._pending

    def _ask_for_a_course(self):
        if isinstance(self._pending, ChooseDestination):
            return self._pending          # the same attempt, still being worked
        if self._courses >= self._MAX_COURSES:
            self.status = FAILED
            self.reason = (f"could not set a course for {self.destination!r} after "
                           f"{self._courses} attempts")
            logger.warning(f"[sail] {self.reason}")
            self._pending = None
            return None
        self._courses += 1
        self._pending = ChooseDestination(where=self._bound_for,
                                          kind="port" if self._putting_in else self.kind,
                                          ends_at="" if self._putting_in else self.ends_at)
        logger.info(f"[sail] setting the course for {self._bound_for!r} "
                    f"({self._courses}/{self._MAX_COURSES})")
        return self._pending

    # ── updating task status ─────────────────────────────────────────────────

    def _absorb(self, result: Any) -> bool:
        """True when there is nothing more to ask for."""
        status = getattr(result, "status", None)
        observed = getattr(result, "observed", None) or {}

        # THE SUPPLY FLOOR IS WEIGHED HERE, because it is a MISSION question. `SeaActivity`
        # reports the days aboard on every tick and decides nothing — whether to press on or
        # turn back needs the destination, which is this runner's. A village has no harbour,
        # so its leg carries a round-trip floor and running dry means the game force-returns
        # the fleet (the gather run died that way on 2026-08-17).
        #
        # Reported, not diverted: where to resupply is the mission's, one layer further up
        # again. Saying so beats inventing a recovery here.
        observed = {**observed, "supply_days": self._believed(observed.get("supply_days"))}
        days = observed["supply_days"]
        if (self.min_supply_days is not None and days is not None
                and float(days) < float(self.min_supply_days)):
            self.status = FAILED
            self.reason = (f"supply is down to {days}d, below the "
                           f"{self.min_supply_days}d floor for the leg to {self.destination}")
            logger.warning(f"[sail] {self.reason}")
            self._pending = None
            return True

        # ONLY A TERMINAL RESULT ENDS AN ATTEMPT.
        #
        # WORKING means an activity is part-way through, and UNRECOGNISED means no activity
        # served this goal HERE so the dispatcher is routing toward one — a transition in
        # flight. Neither is a failed attempt, and clearing the pending goal on either makes
        # the next tick count a fresh one.
        #
        # Live 2026-08-29: `Depart` at a port_overworld is served by nobody (`PortActivity`
        # is there but serves ArriveAshore and ReadHold), so every tick of the walk to the
        # harbour reported "no activity for state 'port_overworld'". The two-attempt bound was
        # spent in two ticks and the leg gave up while the character was still walking.
        if isinstance(self._pending, ArriveAshore) and status == WORKING:
            self._at_sea = observed
            self._learn(observed)
            self._turn_aside(observed)

        if status in (WORKING, UNRECOGNISED):
            return False

        pending, self._pending = self._pending, None

        if isinstance(pending, ReadCargoPrices):
            return False                     # whatever it read, the voyage goes on
        if isinstance(pending, ListPorts):
            self._ports_near(observed.get("ports") or [])
            return False

        # WHICH GOAL PRODUCED THIS? FINISHED means something different for each, and reading
        # it without the goal ends the leg at the first success of any kind.
        if isinstance(pending, ChooseDestination):
            # AN IN-PROGRESS TICK IS NOT A REFUSAL. The world map takes several actions to
            # set a course — open the list, type, tap the row, press Move — and says WORKING
            # through all of them. Reading that as "did not take" recorded a failure on every
            # step of a working course-set and logged it as one. See `still_working`.
            if still_working(result):
                return False
            self._course_set = status == FINISHED
            if not self._course_set:
                if (getattr(result, "observed", None) or {}).get("ends_at"):
                    self.elsewhere = result.observed["ends_at"]
                    self._courses = self._MAX_COURSES       # asking again gets the same route
                logger.info(f"[sail] the course did not take: "
                            f"{getattr(result, 'detail', '') or status}")
            return False

        if isinstance(pending, Depart):
            if status == FINISHED:
                # A CONFIRMED DEPARTURE IS COMMITTED, even though the fleet is not at sea
                # yet. The harbour said it tapped Supply Departure and the ship left; what
                # follows is the departure cinematic, and asking again during it is repeating
                # an action whose effect has not landed — which the dispatcher refuses to do
                # for an intent, and this must refuse for an activity's action.
                #
                # Live 2026-08-29: "departed for Amsterdam via supply_depart", then one tick
                # still read as the harbour, so it asked again, found no departure button
                # (there is none once you have sailed), and that doomed second attempt
                # exhausted the bound. The leg failed on a departure that had worked.
                logger.info(f"[sail] {self.destination}: the harbour confirmed the "
                            "departure — watching for the sea rather than asking again")
                self._departure_ok = True
                return False
            if status == BLOCKED:
                self.reason = getattr(result, "detail", "") or "the harbour refused to depart"
                logger.info(f"[sail] {self.reason}")
            return False

        if isinstance(pending, ArriveAshore):
            if status == FINISHED:
                # ASHORE IS NOT ARRIVED UNTIL WE HAVE BEEN AT SEA. `ArriveAshore` means
                # "keep going until the fleet is no longer at sea", and standing in the port
                # we started from satisfies that on the tick it is asked. The two-flag note
                # at the top of this class is about exactly this — "collapsing them made a
                # leg arrive before it left" — and it was applied to the other arrival path
                # and not to this one.
                #
                # Live 2026-09-01: the harbour tapped Supply Departure with no course set,
                # `ArriveAshore` was dispatched at `port_overworld` at TRIPOLI, came back
                # FINISHED at once, and the leg to Barcelona was ARRIVED before the ship had
                # moved. The mission went on to the market order and spent twenty minutes at
                # sea asking to enter a building.
                #
                # Not a failure — the departure simply has not landed. Returning False keeps
                # the phase running, so a course and a departure are asked for again, and
                # `_MAX_COURSES`/`_MAX_DEPARTS` bound how long that can go on.
                if not self._seen_sea:
                    logger.info(f"[sail] ashore at {observed.get('port') or 'somewhere'} "
                                f"having never been at sea — the departure for "
                                f"{self.destination!r} has not landed, not arrival")
                    return False
                return self._landed(observed.get("port"))
            if status == BLOCKED and observed.get("moving") is False:
                # NOT MOVING. The course did not take after all — ask for it again rather
                # than watching an ETA that will never fall.
                logger.info("[sail] at sea but not moving — the course needs setting again")
                self._course_set = False
                return False
            if status == BLOCKED:
                self.status = FAILED
                self.reason = getattr(result, "detail", "") or "the leg was blocked"
                return True

        return False


def _same_place(port: Optional[str], destination: str) -> bool:
    """Is the port we are standing in the one we were going to?

    A prefix match either way, five characters minimum: OCR drops accents and adds marks, and
    a village's own interior reports no name at all — which is why this returns False for a
    missing port rather than guessing, and the leg proceeds.
    """
    import unicodedata

    def _flat(x: str) -> str:
        # The map panel reads names WITHOUT accents ('Male') while the catalogue stores them
        # with ('Malé'), so a comparison that keeps them never matches the one port it most
        # needs to: the one the fleet is standing in.
        return "".join(c for c in unicodedata.normalize("NFKD", (x or "").strip().lower())
                       if not unicodedata.combining(c))

    a, b = _flat(port), _flat(destination)
    if not a or not b:
        return False
    n = min(5, len(a), len(b))
    return a[:n] == b[:n]
