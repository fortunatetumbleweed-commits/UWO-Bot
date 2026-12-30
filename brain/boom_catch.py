"""Is this boom worth sailing for, and if so, the mission that catches it.

The good comes from a port's market or from a village's barter (user, 2026-12-27); the game's Source
window says which. Either way the mission is one the bot already runs: buy or barter, sail, sell. What
is added is its end, `brain.boom_runner`, which sells at a boom's price or not at all.

FOUR REASONS TO STAY HOME, asked before anything is bought: a barter mission is unfinished, a unit
sells for under `MIN_PRICE`, the fleet cannot be there in time, or the profit is under `MIN_PROFIT`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from loguru import logger

from brain import boom_watch, mission_progress
from brain.sea_distance import port_position, village_position
from memory.places import fold_name

MIN_PRICE = 300_000            # ducats a unit; a boom at 70k is not worth the run (user, 2026-12-29)
MIN_PROFIT = 300_000_000
# What a barter's materials cost, blue gems aside: cookies 56M, Balas Ruby 73M (2026-12-27).
LOAD_RATIO = 0.84          # the trade goods' share of the hold: 4,536 of 5,401 went in at Portobelo
BARTER_COST = 75_000_000
SUPPLY_DAYS = 12                        # a longer leg is sailed by a route, as the saved missions do


def _way(*places) -> Optional[tuple]:
    """(days by sea, legs) through these positions, or None if a part of it is not known. A canal
    splits a voyage in two: the fleet puts in at one end and sets a new course from the other."""
    from brain.canals import crossing, voyage_days
    hops = list(zip(places, places[1:]))
    days = [voyage_days(a, b) if a and b else None for a, b in hops]
    if None in days:
        return None
    return sum(days), len(hops) + sum(crossing(a, b) is not None for a, b in hops)


def _aboard() -> dict:
    """The trade goods last seen aboard. A day old will do: every trade the bot makes drops it."""
    from brain.barter_command import _last_known_hold
    return {k: v for k, v in (_last_known_hold(max_age_s=86400.0) or {}).items()
            if v and fold_name(k) not in ("water", "food")}


def _not_enough(quantity: int, unit: int, cost: float) -> Optional[str]:
    profit = quantity * unit - cost
    logger.info(f"[boom] {quantity:,} at {unit:,} less {cost / 1e6:,.0f}M is {profit / 1e6:,.0f}M")
    return None if profit >= MIN_PROFIT else (f"the profit would be about {profit / 1e6:,.0f}M, "
                                              f"under {MIN_PROFIT / 1e6:,.0f}M")


def catch(boom: dict, offer: dict, fleet_at: Optional[str], *, dry_run: bool = False,
          clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> dict:
    """{"ok", "reason"}, and "sailed": whether the fleet set off for it."""
    def no(why: str) -> dict:
        logger.info(f"[boom] not sailing for {boom['good']} in {boom['port']}: {why}")
        return {"ok": False, "sailed": False, "reason": why}

    unfinished = mission_progress.current()
    if unfinished:
        return no(f"a barter mission to {unfinished.get('village')} is unfinished")
    if offer["low"] < MIN_PRICE:
        return no(f"it sells for {offer['low']:,} a unit, under {MIN_PRICE:,}")
    here, there, started = port_position(fleet_at), port_position(boom["port"]), \
        boom_watch.start_of(clock())
    if here is None or there is None:
        return no(f"cannot measure the way from {fleet_at or 'an unknown place'} to {boom['port']}")
    if started is None:
        return no("nobody knows when it started")

    def soonest(names, position):
        ways = [(_way(here, position(n), there), n) for n in names
                if fold_name(n) != fold_name(boom["port"])]
        return min((w for w in ways if w[0] is not None),
                   key=lambda w: boom_watch.sailing_time(*w[0]), default=None)

    port, village = soonest(offer["ports"], port_position), soonest(offer["villages"], village_position)
    if port is None and village is None:
        return no(f"no source of {boom['good']} can be reached "
                  f"({offer['ports'] + offer['villages'] or 'none was read'})")
    late = "no port sells it"
    if port is not None:
        late = boom_watch.too_late(started, clock(), boom["left"], *port[0])
        if late is None:
            return _from_a_port(boom, offer, port[1], started, dry_run, no)
    if village is not None:
        # The village's own materials are fetched first, so this is the least it can take.
        days, legs = village[0]
        late = boom_watch.too_late(started, clock(), boom["left"], days, legs + 1)
        if late is None:
            return _from_a_village(boom, offer, village[1], here, started, dry_run, clock, no)
    return no(late)


def _from_a_port(boom, offer, source, started, dry_run, no) -> dict:
    """Fill the hold with it (user, 2026-12-28): the port takes the whole cargo while the boom is on."""
    from brain.canals import voyage_days
    from brain.barter_mission_live import catalogue_coords
    from brain.mission import SubTask
    from brain.mission_runner import DONE, MissionRunner
    from brain.run_goal import run_task
    from memory.observed_facts import recall

    seen = recall("fleet_capacity", max_age_s=None)
    if seen is None:
        return no("the fleet's capacity has never been read")
    aboard = _aboard()
    good, port = boom["good"], boom["port"]
    quantity = max(0, int(seen[0] * LOAD_RATIO) - sum(aboard.values()))
    until = boom_watch.leave_by(started, *_way(port_position(source), port_position(port)))
    # What it costs is not on any screen yet: about its ordinary price, which is the boom's over its
    # index. The low index makes that the dearest it can be.
    why = _not_enough(quantity, offer["low"], quantity * offer["low"] * 100 / boom["low"])
    if why:
        return no(why)
    logger.info(f"[boom] {good} from {source}, about {quantity}, to {port}, leaving by {until.astimezone():%H:%M}")
    if dry_run:
        return {"ok": True, "sailed": False, "reason": f"would fill the hold (about {quantity}) with {good} in "
                                                       f"{source} and sell in {port}"}
    legs = [SubTask(f"gather:{source}", "gather", source,
                    params={"port": source, "orders": {good: seen[0]}, "fill": True, "until": until}),
            SubTask("sail_to_sell", "sail_to_sell", port,
                    params={"sell_port": port, "good": good, "boom": True},
                    deps=(f"gather:{source}",))]
    # `keep` names what was aboard already: making room must not sell it.
    mission = run_task(MissionRunner(subtasks=legs, coords=catalogue_coords(), good=good, village="",
                                     keep=("Water", "Food", good, *sorted(aboard)),
                                     days_fn=voyage_days, supply_days=SUPPLY_DAYS), max_ticks=600)
    ok = mission.status == DONE
    return {"ok": ok, "sailed": True,
            "reason": f"sold at the boom in {port}" if ok else mission.where_it_stopped()}


def _from_a_village(boom, offer, village, here, started, dry_run, clock, no) -> dict:
    from brain.barter_command import BarterCommand, run_barter_command

    def worth(plan, task) -> Optional[str]:
        """Asked with the recipe read and the ports chosen, and nothing bought."""
        needed = {fold_name(m) for m in task.keep}
        others = [g for g in _aboard() if fold_name(g) not in needed]
        if others:
            return f"{', '.join(others)} is aboard, and a barter mission sells what it does not need"
        way = _way(here, *(port_position(p) for p in task.gather_route), village_position(village),
                   port_position(boom["port"]))
        if way is None:
            return "the way through the materials' ports cannot be measured"
        why = boom_watch.too_late(started, clock(), boom["left"], way[0], way[1] + 1) \
            or _not_enough(plan.output_qty, offer["low"], BARTER_COST)
        return why or ("this is a dry run, and it would have sailed" if dry_run else None)

    command = BarterCommand(boom["good"], village, "sail", boom["port"], SUPPLY_DAYS, boom=True)
    logger.info(f"[boom] {command.describe()}")
    result = run_barter_command(command.describe(), worth=worth)
    if result.get("ok"):
        return {"ok": True, "sailed": True, "reason": f"sold at the boom in {boom['port']}"}
    reason = str(result.get("reason") or "the mission stopped")
    return {"ok": False, "sailed": True, "reason": reason} if result.get("step") == "mission" \
        else no(reason)
