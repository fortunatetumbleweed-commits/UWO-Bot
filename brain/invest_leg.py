"""One port's investment, expressed as a CONDITION rather than a sequence.

Guiding Principle #8. The leg never holds a plan to walk through. Every tick it asks three
questions against the world as it now is — where am I, is the condition met, and if not what
SINGLE action moves toward it — so a popup, a dropped tap or a dialog that was already open
needs no recovery path. There is no path to lose.

    the port holds >= target                 ->  done
    else, no dialog open                     ->  open a category dialog
    else, a row is not set to its plan       ->  set that row
    else, the dialog's own total reaches it  ->  commit
    else                                     ->  blocked, and say why

## THE DIALOG COVERS THE NUMBER THAT SAYS WHETHER THE WORK IS NEEDED

The port's holding is read from the right panel's `Investment Point Goal`, and the category
dialog is drawn OVER its left edge — live 2026-10-07 the panel read `stment Point Goal` and
`500`, with `86 /` behind the card. It was visible on 2026-10-06 only because the layout sat
46px further right that session, which is the camera-cutout shift this project already knows
about.

So the need is measured BEFORE the dialog opens and handed in. That is not a cached
conclusion: a port's holding is PLACE data that changes only when we commit, and the commit
is exactly when it is re-read (Data has an owner, and ACTING kills what the action changed).
The dialog phase therefore asks only "does this buy at least `need`?", which needs no holding
at all.

## The gate is the GAME's arithmetic, not ours

`brain.investment` sizes the payment, but what gets committed is whatever is actually in the
fields, and the dialog prints the result of that: `Investment Point N`. So the commit is
gated on N, read back from the screen.

**And the gate asks whether the TARGET IS REACHED, not whether N equals the plan.** That
difference matters here: the dialog opens pre-filled with the Regular Investment minimum of
50,000 ducats, which is one point the plan never asked for. Demanding equality would refuse
every commit forever over a point worth 50,000 ducats out of a 98-billion balance. Asking
"does this reach 2,000?" accepts it and moves on — which is what a condition does and what an
equality check cannot.

The overshoot bound is what keeps that honest: a mis-typed 9,600 where 96 was meant buys
192,000 points, so N is refused when it exceeds the need by more than one target's worth.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from brain.investment import DEFAULT_TARGET, Payment

# A commit may overshoot by up to one target's worth — the slack a single certificate
# denomination can introduce — and never by more. A typo adds a digit, not a denomination.
MAX_OVERSHOOT = DEFAULT_TARGET

# The plan's rows, in the order the dialog draws them.
_ROW_FOR = {"bronze": "Bronze Share Certificate",
            "silver": "Silver Share Certificate",
            "gold": "Gold Share Certificate"}

DONE, OPEN_DIALOG, SET_AMOUNT, COMMIT, BLOCKED = (
    "done", "open_dialog", "set_amount", "commit", "blocked")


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
              need: Optional[int] = None) -> Step:
    """What to do about this port, right now.

    `held` is the port's current points, readable only while NO dialog covers the panel.
    `need` is what was measured at that moment and carries through the dialog phase.
    """
    if dialog is None or not dialog.rows:
        # Nothing is covering the panel, so this is where the holding is READ and the need
        # measured. Both questions are answered here and nowhere else.
        if held is None:
            # An unreadable holding sizes the payment wrongly, and the payment is the
            # irreversible part. Refuse rather than assume (Guiding Principle #3).
            return Step(BLOCKED, why="cannot read what this port holds")
        if held >= target:
            return Step(DONE, why=f"the port holds {held:,} of {target:,}")
        if payment.is_empty:
            return Step(BLOCKED,
                        why=f"needs {target - held:,} points and nothing can pay for them")
        return Step(OPEN_DIALOG, why=f"holds {held:,}, needs {target - held:,} more")

    if need is None:
        return Step(BLOCKED, why="the dialog covers the port's holding and the need was "
                                 "not measured before it opened")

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

    # Every row is set. Now the game says what that buys.
    if dialog.points is None:
        return Step(BLOCKED, why="the dialog's point total could not be read")

    if dialog.points < need:
        return Step(BLOCKED,
                    why=f"rows are set but the dialog only buys {dialog.points:,}, "
                        f"short of the {need:,} needed")

    if dialog.points > need + MAX_OVERSHOOT:
        return Step(BLOCKED,
                    why=f"the dialog buys {dialog.points:,} against a need of {need:,} — "
                        f"refusing an overshoot that large")

    return Step(COMMIT, expect=dialog.points,
                why=f"the dialog buys {dialog.points:,} against a need of {need:,}")
