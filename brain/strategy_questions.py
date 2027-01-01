"""The questions put to `brain.strategy_advice`: what is known, and what each option earns and costs.

CODE DOES THE ARITHMETIC (`docs/strategy_by_llm.md`): in the test on recorded moments the mistakes were
options nobody had offered and numbers nobody had worked out, not the choosing. So every option says
what it gains and how long it takes, in the same units.

Pure functions, no screen and no clock of their own.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from brain.supply_planner import PER_DAY_EACH

# Measured on the Balas Ruby run of 2027-01-01.
DISCARD_S = 50                 # one good thrown out of a full hold
CARD_AGAIN_S = 30              # the overflow card of a later round, before anything can be discarded
MARKET_S, SCHEDULE_S = 60, 120

_SUPPLIES = ("water", "food")


def _clock(stamp: float) -> str:
    return f"{datetime.fromtimestamp(stamp):%H:%M:%S}"


def _listed(amounts: dict) -> str:
    return " and ".join(f"{n} {name}" for name, n in amounts.items())


def full_hold(*, good: str, pending: int, to_come: int, rounds_after: Optional[int],
              last_round: Optional[bool], spare, needs, reserve: int, plan, found,
              now: float, leave_by: Optional[float]) -> dict:
    """What goes overboard. `plan` is the rules' choice and `found` the tiles they had named."""
    held = {f["name"]: f["qty"] for f in found}
    needed = {str(n).strip().lower() for n in (needs or {})}
    over = {n: q - reserve for n, q in held.items() if n.lower() in _SUPPLIES and q > reserve}
    seen = [n for n in held if n.lower() in _SUPPLIES]
    left_over = ({n: q for n, q in held.items() if n.lower() in needed} if last_round else {})
    units = sum(left_over.values()) if last_round else sum(n for _left, n in spare or ())
    goods = len(left_over) if last_round else sum(1 for _left, n in spare or () if n)
    waits = pending + to_come

    def frees(n: int, discards: int) -> str:
        return (f"Makes room for {min(n, waits)} of the {waits} {good} waiting or still to come; "
                f"about {discards * DISCARD_S} s.")

    options = {"receive": f"Discard nothing: {pending} {good} are lost now; no time."}
    if len(seen) < 2:
        options["all_supply"] = (f"Look at the water and the food, and discard all beyond {reserve} of "
                                 f"each; about {2 * DISCARD_S} s. How much that is, is not known yet.")
    elif over:
        options["all_supply"] = (f"Discard all the supplies beyond {reserve} of each: {_listed(over)}. "
                                 + frees(sum(over.values()), len(over)))
        if len(over) > 1:
            most = max(over, key=over.get)
            options["one_supply"] = (f"Discard {over[most]} {most} only. " + frees(over[most], 1)
                                     + (f" A later round that overflows costs {CARD_AGAIN_S + DISCARD_S}"
                                        " s again." if to_come else ""))
    if units:
        options["materials"] = (
            f"Discard {units} units of {goods} material(s) "
            f"{'left over, no round uses them' if last_round else 'no later round can use'}. "
            + frees(units, goods))
    chosen = {d.name: d.qty for d in plan}
    supply = {n: q for n, q in chosen.items() if n.lower() in _SUPPLIES}
    if not chosen:
        rule = "receive"
    elif supply == chosen and supply == over and "all_supply" in options:
        rule = "all_supply"
    elif len(supply) == 1 and supply == chosen and "one_supply" in options:
        rule = "one_supply"
        options[rule] = (f"Discard {_listed(supply)} only. " + frees(sum(supply.values()), 1)
                         + (f" A later round that overflows costs {CARD_AGAIN_S + DISCARD_S} s again."
                            if to_come else ""))
    elif not supply and "materials" in options:
        rule = "materials"
        options[rule] = f"Discard {_listed(chosen)}. " + frees(sum(chosen.values()), len(chosen))
    else:
        rule = "these"
        options[rule] = f"Discard {_listed(chosen)}. " + frees(sum(chosen.values()), len(chosen))

    facts = [f"The hold is full and {pending} {good} wait; they are lost unless room is made.",
             (f"{rounds_after} more round(s) can follow, and will leave about {to_come} more waiting."
              if rounds_after else "No further round follows." if last_round
              else "How many rounds follow is not known."),
             f"The fleet uses {PER_DAY_EACH:g} water and {PER_DAY_EACH:g} food a day. {reserve} of each "
             f"is {reserve / PER_DAY_EACH:.1f} days: the longest stretch without a port and 5 days at "
             "the least."]
    if held:
        facts.append(f"Aboard, as far as looked at: {_listed(held)}.")
    facts += _the_hour(now, leave_by)
    return {"goal": f"Carry as much {good} as possible to its sale.", "facts": facts,
            "options": options, "rule": rule}


def another_round(*, good: str, in_time: int, round_s: float, now: float, leave_by: float,
                  margin_s: float, rounds_played: int, brings: Optional[int], funded: Optional[int],
                  materials, before) -> dict:
    """One more round, or off to the bazaar."""
    spare = leave_by - now
    after = spare - round_s
    facts = [*_the_hour(now, leave_by),
             f"That moment reaches the bazaar {margin_s / 60:.0f} min before it closes, at the usual "
             "sailing and selling times. A bazaar missed is a sale at the ordinary price, or a wait "
             "for a later one.",
             f"A round takes about {round_s:.0f} s and brings {brings or 'an unread number of'} {good}; "
             f"{rounds_played} were played on this visit.",
             f"The materials aboard fund {funded if funded is not None else 'an unread number of'} "
             "more round(s)."]
    if materials:
        facts.append("Materials aboard / used per round: " + ", ".join(materials) + ".")
    if before:
        facts.append("The same before the last round: " + ", ".join(before) + ".")
    return {"goal": f"Sell as much {good} as possible while the bazaar is on.", "facts": facts,
            "options": {
                "round": f"Play one more round, and leave {_beside(after)} that moment.",
                "leave": f"Leave now, {_beside(spare)} that moment."},
            "rule": "round" if in_time else "leave"}


def _beside(seconds: float) -> str:
    whole = abs(int(seconds))
    return f"{whole // 60} min {whole % 60:02d} s {'after' if seconds < 0 else 'before'}"


def _the_hour(now: float, leave_by: Optional[float]) -> list:
    if leave_by is None:
        return [f"It is {_clock(now)}. Nothing has to be reached by a fixed hour."]
    return [f"It is {_clock(now)}. To sell at the bazaar the fleet leaves the village by "
            f"{_clock(leave_by)}."]


def event_or_market(*, good: str, port: str, now: datetime, listed_until: Optional[datetime]) -> dict:
    """Ashore at the port of the sale, before the first step. The rules look at the good and then
    read the schedule whatever the page said."""
    return {"goal": f"Sell the {good} at the bazaar in {port}, for the most profit per hour of play.",
            "facts": [f"The fleet has just arrived in {port}. It is {now.astimezone():%H:%M}.",
                      _listing(port, listed_until),
                      f"Entering the market and opening the Sell page takes {MARKET_S} s. The page shows "
                      "the price index, and whether a bazaar is on now; not the later ones.",
                      "The event schedule is on the world map. Reading it takes "
                      f"{SCHEDULE_S} s. It shows the coming bazaars and their hours."],
            "options": {
                "both": "Go into the market to see what the good is, then out to read the schedule "
                        f"whatever the page says, then in again: {2 * MARKET_S + SCHEDULE_S} s.",
                "event_first": f"Read the schedule first, then go into the market: "
                               f"{MARKET_S + SCHEDULE_S} s.",
                "market_first": f"Go into the market, sell at once if a bazaar is on ({MARKET_S} s), and "
                                "come out to read the schedule only if none is."},
            "rule": "both"}


def sell_or_schedule(*, good: str, port: str, now: datetime, index: int, least: int,
                     listed_until: Optional[datetime]) -> dict:
    """On the Sell page, with the price index read."""
    return {"goal": f"Sell the {good} at the bazaar in {port}, for the most profit per hour of play.",
            "facts": [f"It is {now.astimezone():%H:%M}. The Sell page shows {good} at {index}%.",
                      f"An ordinary price is near 100%, at a bazaar it is {least}% or more. It drifts "
                      "down as players sell.",
                      _listing(port, listed_until),
                      "The event schedule is on the world map: there and back takes "
                      f"{SCHEDULE_S + MARKET_S} s."],
            "options": {"sell": "Sell now.",
                        "schedule": "Go out, read the event schedule, and decide after that."},
            "rule": "schedule"}


def _listing(port: str, until: Optional[datetime]) -> str:
    return (f"When the run was planned, the event schedule listed a bazaar in {port} until "
            f"{until.astimezone():%H:%M}." if until else
            "The event schedule has not been read on this run.")
