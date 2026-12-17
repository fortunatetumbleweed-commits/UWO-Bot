"""One port's investment, expressed as a CONDITION rather than a sequence.

Guiding Principle #8. The leg never holds a plan to walk through. Every tick it asks three
questions against the world as it now is — where am I, is the condition met, and if not what
SINGLE action moves toward it — so a popup, a dropped tap or a dialog that was already open
needs no recovery path. There is no path to lose.

    the port holds >= target, falling <= 5%  ->  done
    else, no dialog open                     ->  open a category dialog
    else, a row is not set to its plan       ->  set that row
    else, the dialog's own total reaches it  ->  commit
    else                                     ->  blocked, and say why

## THE DIALOG COVERS THE NUMBER THAT SAYS WHETHER THE WORK IS NEEDED — AND SUPPLIES ITS OWN

The port's holding is read from the right panel's `Investment Point Goal`, and the category
dialog is drawn OVER its left edge — live 2026-10-07 the panel read `stment Point Goal` and
`500`, with `86 /` behind the card. It was visible on 2026-10-06 only because the layout sat
46px further right that session, which is the camera-cutout shift this project already knows
about.

So the need is measured BEFORE the dialog opens and handed in. That is not a cached
conclusion: a port's holding is PLACE data that changes only when we commit, and the commit
is exactly when it is re-read (Data has an owner, and ACTING kills what the action changed).
The dialog phase therefore asks only its own question: the bar reads `2,088 (+2,001)` — THE
TOTAL THIS PORT WOULD HOLD ONCE COMMITTED — so the condition is answered from inside the
dialog without the covered panel at all. The holding is read only to decide whether to start.

## The gate is the GAME's arithmetic, not ours

`brain.investment` sizes the payment, but what gets committed is whatever is actually in the
fields, and the dialog prints the result of that: `Investment Point N`. So the commit is
gated on N, read back from the screen.

**And the gate asks whether the TARGET IS REACHED, not whether N equals the plan** — a
condition, bounded above: a mis-typed 9,600 where 96 was meant buys 192,000 points, so N is
refused when it exceeds the target by more than a silver's worth.

The dialog opens pre-filled with the Regular Investment minimum of 50,000 ducats. When the deeds
pay it is left there, at any balance — one point, and zeroing it with `Min` cost a step of ~22s at
every port. Below the floor nothing is paid with ducats and no deeds (user, 2026-12-17).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from brain.investment import (CERTIFICATES, DEFAULT_TARGET, DUCATS_PER_POINT,
                              MAX_WEEKLY_DROP, REGULAR_MINIMUM, Payment)

# A commit may overshoot by up to one silver's worth — the slack the deeds-first top-up can
# introduce (a port at 999 cleared with a silver lands at 2,999) — and never by more. A typo
# adds a digit, not a denomination. Tied to the silver, not to the target: with a 1,000
# target a one-target bound would refuse the very silver the rule says to spend.
MAX_OVERSHOOT = dict(CERTIFICATES)["silver"]

# The plan's rows, in the order the dialog draws them.
# Asked for by DENOMINATION, which the reader takes from what a page is worth: the printed name
# changes with the season.
_ROW_FOR = {"bronze": "Bronze", "silver": "Silver", "gold": "Gold"}

DONE, OPEN_DIALOG, SET_AMOUNT, COMMIT, BLOCKED, CLOSE_DIALOG, UNREADABLE = (
    "done", "open_dialog", "set_amount", "commit", "blocked", "close_dialog", "unreadable")

# The Regular row's own `Min` button. The keypad cannot zero it — 50,000 is the row's floor
# until a deed is staged — and the 2026-12-09 recording zeroed it exactly this way: stage the
# letter FIRST, then Min (50,000 -> 0).
SET_MIN = "set_min"
_REGULAR = "Regular"

# A REFUSAL AND A FAILED LOOK ARE NOT THE SAME ANSWER. `BLOCKED` means the world said no and
# the leg should stop; `UNREADABLE` means the number is on the screen and this parse did not
# return it, which is a reason to look again. Live 2026-10-07 OmniParser emitted
# `Investment Point` and `Total Investment` either side of the figure and not the figure
# itself, on a tick where it had returned it minutes earlier.

# ── what an action promised, and whether the world delivered it (Principle #9) ──
#
# RE-PERCEIVING IS NOT VERIFYING. This loop already perceives every tick and assumes
# nothing, and that was not enough: live 2026-10-07 a Back meant to close the dialog took
# the game to the Android launcher, and the next tick reported `cannot read what this port
# holds` — true, and about the wrong thing. Nothing asked what the action had promised.
LANDED, NO_CHANGE, ELSEWHERE, LOST = "landed", "no_change", "elsewhere", "lost"


@dataclass(frozen=True)
class Seen:
    """The fresh observation a verdict is read from. Built by the caller, which owns the
    perceiving; this layer only compares (Guiding Principles #1 and #7)."""
    in_game: bool = True
    modal: bool = False
    held: Optional[int] = None
    dialog: object = None


def verify(step: "Step", seen: Seen, *, target: int = DEFAULT_TARGET):
    """`(verdict, why)` for the action taken last tick.

    NO_CHANGE and LOST are the pair that matters. A swallowed tap — this game drops roughly
    one in twenty-five — wants the same action again; a Back that left the game wants
    anything but, because repeating it presses Back on a launcher.
    """
    if not seen.in_game:
        return LOST, "the game is not in front"

    has_dialog = bool(getattr(seen.dialog, "rows", None))

    if step.action == OPEN_DIALOG:
        if has_dialog:
            return LANDED, "the invest dialog is open"
        if seen.modal:
            return ELSEWHERE, "a modal is up but it is not the invest dialog"
        return NO_CHANGE, "no dialog opened"

    if step.action in (SET_AMOUNT, SET_MIN):
        if not has_dialog:
            return ELSEWHERE, "the dialog closed while entering an amount"
        row = seen.dialog.row(step.row)
        if row is None:
            return ELSEWHERE, f"the dialog no longer has a {step.row} row"
        if row.entered == step.amount:
            return LANDED, f"{step.row} reads {step.amount}"
        return NO_CHANGE, f"{step.row} reads {row.entered}, wanted {step.amount}"

    if step.action == CLOSE_DIALOG:
        return (LANDED, "the dialog is closed") if not seen.modal else \
               (NO_CHANGE, "the dialog is still up")

    if step.action == COMMIT:
        # THE ONE ACTION WHOSE EFFECT IS THE GOAL, so its promise is the goal's own condition
        # and is checked from a screen where that is READABLE — not from inside the dialog,
        # which covers the panel reporting it. What the dialog itself does in the instant
        # after a commit has never been observed; when it has been, the cheaper promise
        # belongs here and this becomes the heavy check behind it.
        # The promise is what the dialog said the commit would buy (`expect`) — the target
        # for a full payment, less for a deeds-only one the rules stopped short.
        want = step.expect or target
        if seen.held is None:
            return NO_CHANGE, "the holding is not readable from here yet"
        if seen.held >= want:
            return LANDED, f"the port now holds {seen.held:,}"
        return NO_CHANGE, f"the port holds {seen.held:,}, short of the {want:,} committed"

    return ELSEWHERE, f"nothing is declared for {step.action!r}"


@dataclass(frozen=True)
class Step:
    """The ONE action this tick. Never a list, never a plan."""
    action: str
    why: str = ""
    row: str = ""             # for SET_AMOUNT: the dialog row to type into
    amount: int = 0           # for SET_AMOUNT: what to type
    expect: int = 0           # for COMMIT: the point total being accepted


def next_step(*, held: Optional[int],
              payment: Payment,
              dialog=None,
              target: int = DEFAULT_TARGET,
              need: Optional[int] = None,
              deeds_known: bool = True,
              held_before: Optional[int] = None,
              drop: Optional[float] = None) -> Step:
    """What to do about this port, right now.

    `held` is the port's current points, readable only while NO dialog covers the panel —
    which is why it is used to decide whether to START, and never to decide whether to
    commit. The commit is gated on the dialog's own `total_after`. `need` is accepted for
    callers that size a payment and is not consulted here.

    `deeds_known=False` says the payment was sized without seeing the deeds — they are only
    shown inside the dialog. An empty payment then means "look", not "nothing can pay": a
    fleet below the ducat floor still invests with deeds.

    `target` is what `brain.investment.points_to_aim_for` said to reach, and `drop` the percent
    the page says the points will fall by. Holding the points is only half the condition.
    """
    if dialog is None or not dialog.rows:
        # Nothing is covering the panel, so this is where the holding is READ and the need
        # measured. Both questions are answered here and nowhere else.
        if held is None:
            # An unreadable holding sizes the payment wrongly, and the payment is the
            # irreversible part. Refuse rather than assume (Guiding Principle #3).
            return Step(BLOCKED, why="cannot read what this port holds")
        if held >= target:
            if drop is None:
                return Step(UNREADABLE, why=f"the port holds {held:,} of {target:,}, but how "
                                            f"much it will fall by was not in this parse")
            if drop > MAX_WEEKLY_DROP:
                # The points aimed for are there and the drop did not move. Paying again on
                # the same theory is how a run spends without end; stop and say so.
                return Step(BLOCKED, why=f"the port holds {held:,} of the {target:,} aimed for "
                                         f"and still falls by {drop:g}% — not paying again")
            return Step(DONE, why=f"the port holds {held:,} of {target:,} and falls by "
                                  f"{drop:g}%")
        if payment.is_empty and not deeds_known:
            return Step(OPEN_DIALOG,
                        why=f"holds {held:,}, needs {target - held:,}; the deeds are only "
                            f"shown in the dialog")
        if payment.is_empty:
            return Step(BLOCKED,
                        why=f"needs {target - held:,} points and nothing can pay for them")
        return Step(OPEN_DIALOG, why=f"holds {held:,}, needs {target - held:,} more")

    # Set each row the plan asks for. One row per tick — the screen is re-read in between,
    # so a row that did not take is simply chosen again.
    for key, count in payment.certificates.items():
        row_name = _ROW_FOR.get(key)
        row = dialog.row(row_name or "") if row_name else None
        if row is None:
            return Step(BLOCKED, why=f"the dialog has no {key} row")
        if row.available is not None and row.available < count:
            return Step(BLOCKED,
                        why=f"plan wants {count} {key} but the dialog offers {row.available}")
        if row.entered != count:
            return Step(SET_AMOUNT, row=row_name, amount=count,
                        why=f"{key}: {row.entered} entered, {count} planned")

    # THEN THE DUCATS — exactly what the plan says. When the deeds pay, the 50,000 the dialog
    # opened with is left there. Last, because the row only goes below 50,000 once a deed is
    # staged.
    if payment.ducats or payment.is_empty:
        # A ROW THAT WAS NOT READ IS NOT A ROW WITH NO DEEDS. The game draws both at 0/0, so a
        # missing one is a bad look. Live 2026-12-13 at Sofala the staged silver went unread,
        # the plan became all ducats, and the port was paid for twice: 99.8M too much.
        unread = [n for n in ("Bronze", "Silver")
                  if getattr(dialog.row(n), "available", None) is None]
        if unread:
            return Step(UNREADABLE, why=f"the {' and '.join(unread)} row was not read, so "
                                        f"ducats may not be needed")
    if payment.is_empty:
        # The dialog's own 50,000 would still buy a point, and with no deeds beside it that is
        # an investment in ducats alone.
        return Step(BLOCKED, why="no deeds, and the ducats are at the floor — nothing can pay")
    reg = dialog.row(_REGULAR)
    if reg is None:
        return Step(UNREADABLE, why="the Regular Investment row was not in this parse")
    want = int(payment.ducats)
    if not want and reg.entered == REGULAR_MINIMUM:
        want = REGULAR_MINIMUM
    if want and reg.available is not None and reg.available < want:
        return Step(BLOCKED, why=f"plan wants {want:,} ducats but the dialog allows "
                                 f"{reg.available:,}")
    if reg.entered != want:
        if want == 0:
            return Step(SET_MIN, row=_REGULAR, amount=0,
                        why=f"ducats: {reg.entered} entered, the deeds pay — Min to 0")
        return Step(SET_AMOUNT, row=_REGULAR, amount=want,
                    why=f"ducats: {reg.entered} entered, {want:,} planned")

    # Every row is set. THE DIALOG NOW STATES THE RESULTING TOTAL, which answers the leg's
    # condition directly — so nothing here needs the holding that the dialog covers.
    if dialog.total_after is None:
        return Step(UNREADABLE, why="the dialog's resulting total was not in this parse")

    # THE BAR CHECKS ITSELF: total minus gain is what the port holds now, measured before the
    # dialog opened. Live 2026-12-11 a frame taken as the bar updated read `30,001` for
    # `3,000 (+2,000)` and the overshoot gate refused a correct payment. A reading that fails
    # its own arithmetic is a bad LOOK, not a verdict (Guiding Principle #3).
    gain = getattr(dialog, "gain", None)
    if held_before is not None and gain is not None \
            and dialog.total_after - gain != held_before:
        return Step(UNREADABLE,
                    why=f"the bar reads {dialog.total_after:,} (+{gain:,}) but the port "
                        f"holds {held_before:,} — misread, looking again")

    if dialog.total_after > target + MAX_OVERSHOOT:
        return Step(BLOCKED,
                    why=f"committing would reach {dialog.total_after:,} against a target of "
                        f"{target:,} — refusing an overshoot that large")

    # PAY FOR THE PLAN AND NOTHING ELSE. The total is what every filled-in row buys together, so
    # it is the one figure that shows a row nobody planned for.
    worth = dict(CERTIFICATES)
    planned = (sum(n * worth[k] for k, n in payment.certificates.items())
               + want // DUCATS_PER_POINT)
    if held_before is not None and dialog.total_after != held_before + planned:
        return Step(UNREADABLE,
                    why=f"committing would reach {dialog.total_after:,}, but the plan is "
                        f"{held_before:,} + {planned:,} — something else is filled in")

    if dialog.total_after < target and payment.shortfall and payment.certificates \
            and not payment.ducats and dialog.total_after > (held or 0):
        # DEEDS FIRST, AS LONG AS THERE ARE DEEDS (user, 2026-12-10): the plan spends every
        # deed it can and no ducats — the floor forbids them — so this is all the rules allow.
        # Commit it; the goal stays unmet and the next look says so.
        return Step(COMMIT, expect=dialog.total_after,
                    why=f"the deeds take the port to {dialog.total_after:,} of {target:,} — "
                        f"all the rules allow; committing them")

    if dialog.total_after < target:
        return Step(BLOCKED,
                    why=f"rows are set but committing would only reach "
                        f"{dialog.total_after:,} of {target:,}")

    return Step(COMMIT, expect=dialog.total_after,
                why=f"committing leaves the port at {dialog.total_after:,}")
