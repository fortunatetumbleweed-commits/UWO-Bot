"""A dialog that is PART OF THE WORK and that nobody has taught the bot: ask Claude, act, keep what
worked.

`brain/unknown_screens.py` gets the bot PAST a screen that is in its way. This is for a screen the
bot opened itself, to get something done there (user, 2026-12-29: *"do not try to write logic for
specific dialogs any more, try to let the bot learn and consult Claude if needed"*). So no dialog is
named in this file, and none may be.

    the ACTIVITY  opens it, says what must come of it (`WorkInHand`), and judges the outcome from
                  its own screen afterwards. It knows nothing about the dialog.
    CLAUDE        is shown the screen and the need, and picks one control at a time, by number.
    THIS FILE     refuses what may not be spent, and remembers the steps.

THE STEPS ARE KEPT ONLY IF THE WORK GOT DONE. One screen going away proves nothing here, because a
dialog can be left by its X. The next time, the steps are repeated without asking, and Claude is
asked again only where the screen is not the one that was learned.

One action per call, and it never waits for the result: the dispatcher's next step is the check.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from brain.unknown_screens import (_controls, _lesson_from, _lines, _listed_controls,
                                   _listed_lines, _norm, _safe_name, ask_claude, find_control,
                                   matches)

LEARNED_DIR = Path(__file__).resolve().parents[1] / "memory/knowledge/learned_work"

_MAX_STEPS = 10           # controls pressed and looks waited for one piece of work
_BESIDE = 150             # px each side of a control's words, where a price's gem would be
_MAX_PRESSES = 2          # the same control on a screen that did not change

PRESS, WAIT, BACK_OUT = "tap_control", "wait", "back_out"

# Whatever the answer says. Real money, a sale nobody asked for, or the end of the game.
_NEVER = re.compile(r"\b(purchase|buy|recharge|gems?|quit|exit game|delete|discard)\b")
_WAY_OUT = ("cancel", "close", "no", "back", "x", "×")

_PROMPT = """\
You are the eyes of a bot playing the mobile game "Uncharted Waters Origin". It opened this screen
ITSELF, as part of its work, and nobody has taught it this screen. Choose the ONE next thing to
press. You will be shown the screen again after it.

The work: {need}
What this work may use up: {may_spend}
Done so far in this piece of work: {done}
{trouble}
LINES OF TEXT it read, as [id] (x,y) text:
{lines}

CONTROLS it found, as [id] (x,y) width x height, label. An icon has no readable label:
{controls}

Read the numbers on the screen before you answer: when it shows what a step will cost or where it
will leave things, compare that with what the work needs.

Answer these:

- name: a short snake_case name for this KIND of screen, without names, numbers or dates.
- what_it_is: one sentence.
- signature: the ids of 2 to 4 LINES that will be there every time this kind of screen appears.
  Use fixed wording: never a product name, a number or a timer.
- action:
    tap_control   press one of the CONTROLS, given in control_id, because it moves the work forward
    wait          something is still playing or loading
    back_out      the work cannot be done here as it was asked. Give the control that leaves
                  without committing to anything (Cancel, or the close X) in control_id
- control_id: the id of that control, or "" for wait. When the control is plainly on the screen but
  is not among the CONTROLS, give the id of the LINE written on it ("L12"). Do not wait for it.
- control: what the control is, in a few words.
- uses_up: what pressing it uses up or commits to: "nothing", "only_what_the_work_may_use",
  "ducats", "blue_gems", "red_gems" or "something_else".
- why: one sentence, with the numbers you compared.
"""

_ANSWER = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "what_it_is": {"type": "string"},
        "signature": {"type": "array", "items": {"type": "string"}},
        "action": {"type": "string", "enum": [PRESS, WAIT, BACK_OUT]},
        "control_id": {"type": "string"},
        "control": {"type": "string"},
        "uses_up": {"type": "string", "enum": ["nothing", "only_what_the_work_may_use", "ducats",
                                               "blue_gems", "red_gems", "something_else"]},
        "why": {"type": "string"},
    },
    "required": ["name", "what_it_is", "signature", "action", "control_id", "control", "uses_up",
                 "why"],
    "additionalProperties": False,
}


@dataclass
class WorkInHand:
    """What an activity opened a screen for. It sets `done` once its own screen has told it."""
    name: str                       # one kind of work, one file of steps
    need: str                       # what must come of it, in words, with today's numbers
    may_spend: str
    paid_in: str = ""               # work that costs something: the one currency a price may be in
    done: Optional[bool] = None     # None until the activity is back on its own screen
    given_up: bool = False          # left without doing it; only the way out is pressed now


@dataclass
class WorkDialogs:
    ask_fn: Optional[Callable[[Any, str], Optional[dict]]] = None     # None: `ask_claude`
    read_lines: Callable[[Any], list] = _lines
    read_controls: Callable[[Any], list] = _controls
    _work: Optional[WorkInHand] = None
    _known: list = field(default_factory=list)      # the steps that worked before
    _steps: list = field(default_factory=list)      # the steps pressed this time
    _count: int = 0
    _presses: int = 0                               # of the last step, with nothing changing
    _saw: frozenset = frozenset()

    def step(self, state: Any, work: WorkInHand) -> Optional[str]:
        """One action towards `work` on this screen. What was done, or None: nothing safe is left."""
        frame = getattr(state, "frame", None)
        if frame is None:
            return None
        if work is not self._work:
            self._work, self._known = work, _load(work.name)
            self._steps, self._count, self._presses, self._saw = [], 0, 0, frozenset()
        lines, controls = self.read_lines(frame), self.read_controls(frame)
        self._count += 1
        if self._count > 2 * _MAX_STEPS:
            return None
        if work.given_up or self._count > _MAX_STEPS:
            return self._leave(work, frame, lines, controls)

        saw = frozenset(_norm(t) for t, _x, _y in lines)
        same, self._saw = saw == self._saw, saw
        trouble = ""
        if same and self._steps:
            last = self._steps[-1]
            if self._presses < _MAX_PRESSES:
                el = find_control(last, lines, controls + _written(lines))
                if el is not None:
                    return self._press(last, el, frame, again=True)
            trouble = f"Pressing {last['control']} changed nothing on this screen."
            self._steps.pop()

        at = len(self._steps)
        if not trouble and at < len(self._known) and matches(self._known[at], lines):
            step = self._known[at]
            el = find_control(step, lines, controls + _written(lines))
            if el is not None and self._allowed(el, lines) and self._payable(work, el, frame):
                logger.info(f"[work] {step['name']}: known from before — {step['control']}")
                return self._press(step, el, frame)
        return self._ask(work, frame, lines, controls, trouble)

    def settle(self) -> None:
        """The activity has seen how the work came out: keep the steps, or let them go."""
        work = self._work
        if work is None or work.done is None:
            return
        if work.done and self._steps:
            _save(work.name, self._steps)
        elif not work.done:
            logger.info(f"[work] {work.name} did not get done — nothing is learned from it")
        self._work = None

    def _ask(self, work, frame, lines, controls, trouble) -> Optional[str]:
        prompt = _PROMPT.format(
            need=work.need, may_spend=work.may_spend, trouble=trouble,
            done="; then ".join(f"{s['control']} on {s['name']}" for s in self._steps) or "nothing",
            lines=_listed_lines(lines), controls=_listed_controls(controls))
        logger.info(f"[work] asking Claude how to do this here: {work.name}")
        ask = self.ask_fn or (lambda f, p: ask_claude(f, p, schema=_ANSWER, about="work dialog"))
        answer = ask(frame, prompt)
        if answer is None:
            return self._leave(work, frame, lines, controls)
        logger.info(f"[work] Claude: {answer['name']} — {answer['what_it_is']} → "
                    f"{answer['action']} {answer['control']}, uses up {answer['uses_up']} "
                    f"({answer['why']})")
        if answer["action"] == WAIT:
            from actions import ui
            ui.settle("transition", why=f"{answer['name']}: still playing")
            self._saw = frozenset()
            return f"{answer['name']}: waited, look {self._count}"
        if answer["action"] == BACK_OUT:
            return self._leave(work, frame, lines, controls, answer["control_id"])
        if answer["uses_up"] not in ("nothing", "only_what_the_work_may_use") \
                and answer["uses_up"].replace("_gems", " gem") != work.paid_in:
            logger.warning(f"[work] REFUSING {answer['control']}: it uses up {answer['uses_up']}")
            return self._leave(work, frame, lines, controls)
        el = _by_id(answer["control_id"], controls, lines)
        step = _lesson_from({**answer, "name": _safe_name(answer["name"]), "control_id": "C0"},
                            lines, [el]) if el is not None else None
        if step is None or el is None or not self._allowed(el, lines) \
                or not self._payable(work, el, frame):
            return self._leave(work, frame, lines, controls)
        return self._press(step, el, frame)

    def _press(self, step: dict, el, frame, *, again: bool = False) -> Optional[str]:
        from actions import ui
        if not ui.tap_element(el, why=f"{step['name']}: {step['control']}", frame=frame):
            return None
        if again:
            self._presses += 1
        else:
            self._steps.append(step)
            self._presses = 1
        return f"{step['name']}: {step['control']}, step {self._count}"

    def _leave(self, work, frame, lines, controls, control_id: str = "") -> Optional[str]:
        """Out without committing to anything: the control Claude named for it, or a plain one."""
        from actions import ui
        from brain.commit_actions import has_positive_background
        work.given_up = True
        named = _by_id(control_id, controls, lines)
        ways = ([named] if named is not None else []) + [
            e for e in controls if _norm(e.label) in _WAY_OUT]
        for el in ways:
            if not has_positive_background(frame, el) and not _NEVER.search(_norm(el.label)):
                ui.tap_element(el, why=f"leave without doing it: {work.name}", frame=frame)
                return f"left {work.name} undone, look {self._count}"
        logger.warning(f"[work] {work.name}: no safe way out is in view")
        return None

    @staticmethod
    def _allowed(el, lines) -> bool:
        said = " ".join(_norm(t) for t, _x, _y in lines)
        if "red gem" in said or _NEVER.search(_norm(el.label)):
            logger.warning(f"[work] REFUSING to press {el.label!r}")
            return False
        return True


    @staticmethod
    def _payable(work: WorkInHand, el, frame) -> bool:
        """For work that pays: a red gem on the control, or a price on it that is not recognised as
        the currency agreed on, refuses it. Whatever the answer says."""
        if not work.paid_in:
            return True
        from vision.region_detectors.canal_office import RED_GEM
        from vision.region_detectors.gifting import currency_in
        # Clear of the rim: what is behind the button shows round it, and a crewmate's red clothes
        # round the "Yes." of the frame of 2026-08-14 were taken for a red gem.
        rim = int(0.15 * (el.y2 - el.y1))
        box = (el.x1 + rim, el.y1 + rim, el.x2 - rim, el.y2 - rim)
        if el.element_type == "text":             # only its words were found: look beside them too
            box = (el.cx - _BESIDE, el.y1, el.cx + _BESIDE, el.y2)
        kind = currency_in(frame, box)
        if kind == RED_GEM or (re.search(r"\d", el.label or "") and kind != work.paid_in):
            logger.warning(f"[work] REFUSING to press {el.label!r}: its price is in {kind}, "
                           f"not in {work.paid_in}")
            return False
        return True


def _written(lines: list) -> list:
    """Each line of text as something to press, for a control the parse saw only the words of.

    Live 2026-12-31: a see-through "Yes." over a busy picture came back as text and no button, twice
    running, so the right answer was refused and the work was given up."""
    from vision.omniparser import DetectedElement
    return [DetectedElement(t, "text", x - 30, y - 12, x + 30, y + 12) for t, x, y in lines]


def _by_id(control_id: str, controls: list, lines: list):
    return {**{f"C{i}": e for i, e in enumerate(controls)},
            **{f"L{i}": e for i, e in enumerate(_written(lines))}}.get(control_id)


def _load(name: str) -> list:
    path = LEARNED_DIR / f"{_safe_name(name)}.json"
    try:
        return json.loads(path.read_text())["steps"] if path.exists() else []
    except (ValueError, KeyError) as exc:
        logger.warning(f"[work] could not read {path.name}: {exc}")
        return []


def _save(name: str, steps: list) -> None:
    LEARNED_DIR.mkdir(parents=True, exist_ok=True)
    path = LEARNED_DIR / f"{_safe_name(name)}.json"
    new = _load(name) != steps
    path.write_text(json.dumps({"work": name, "steps": steps}, indent=2, ensure_ascii=False) + "\n")
    logger.info(f"[work] {'LEARNED' if new else 'confirmed'} {name}: "
                + " → ".join(s["control"] for s in steps))
