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

DONE, OPEN_DIALOG, SET_AMOUNT, COMMIT, BLOCKED, CLOSE_DIALOG, UNREADABLE = (
    "done", "open_dialog", "set_amount", "commit", "blocked", "close_dialog", "unreadable")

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

    if step.action == SET_AMOUNT:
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
        if seen.held is None:
            return NO_CHANGE, "the holding is not readable from here yet"
        if seen.held >= target:
            return LANDED, f"the port now holds {seen.held:,}"
        return NO_CHANGE, f"the port holds {seen.held:,}, short of {target:,}"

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
              need: Optional[int] = None) -> Step:
    """What to do about this port, right now.

    `held` is the port's current points, readable only while NO dialog covers the panel —
    which is why it is used to decide whether to START, and never to decide whether to
    commit. The commit is gated on the dialog's own `total_after`. `need` is accepted for
    callers that size a payment and is not consulted here.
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

    # Every row is set. THE DIALOG NOW STATES THE RESULTING TOTAL, which answers the leg's
    # condition directly — so nothing here needs the holding that the dialog covers.
    if dialog.total_after is None:
        return Step(UNREADABLE, why="the dialog's resulting total was not in this parse")

    if dialog.total_after < target:
        return Step(BLOCKED,
                    why=f"rows are set but committing would only reach "
                        f"{dialog.total_after:,} of {target:,}")

    if dialog.total_after > target + MAX_OVERSHOOT:
        return Step(BLOCKED,
                    why=f"committing would reach {dialog.total_after:,} against a target of "
                        f"{target:,} — refusing an overshoot that large")

    return Step(COMMIT, expect=dialog.total_after,
                why=f"committing leaves the port at {dialog.total_after:,}")
