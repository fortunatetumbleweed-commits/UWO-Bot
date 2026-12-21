"""Going round in circles: ask Claude once, try what it says, and keep the answer if it worked.

`brain/unknown_screens.py` is for a screen nobody can name. This is for the other way to stop
(user, 2026-12-16): every screen has a name, every step does something, and the bot is no further.
Live that day the bare world map was read as an open port list, "closing the list" closed the map,
and it opened the map and closed it again until the run ended, eight ports in.

THE GOAL IS WHAT IS ASKED ABOUT (user, 2026-12-16). Every screen is opened for a goal, and which tab
is lit or which list is open is a means to it. Asked why the Port tab could not be selected, Claude
said it WAS selected and had nothing to offer; a port to invest in was in view all along.

THREE GOES, THEN ASK. `note` is told what every step amounted to. The third time one comes out the
same for the same goal, Claude is shown the last few steps and EVERY SCREEN IN THE CIRCLE, says which
of them it goes wrong on, and picks one way out of there. Every screen, because the step that came
round three times need not be the one at fault: shown only the port the map had closed onto, Claude
blamed a harmless card on it, three times over.

    go_on            the goal can be worked on from this screen; what the bot insists on is no need
    read_as          the bot took the screen for something it is not, and this is what it is
    zoom_in / nudge  things on a map cover each other: look closer, or move it a little
    tap_control / tap_outside / wait       as for an unknown screen, under the same refusals
    leave_alone      nothing to try: the run reports it and stops, as it did before

A LESSON IS SAVED WHEN THE GOAL IS REACHED, never by the remedy having been applied. Known, it is
used the first time the step repeats, without asking. It is never used on a first go: a reading that
was wrong once is right on most days, and only the repeat says this is one of the other days.
"""
from __future__ import annotations

import json
import re
from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from brain import unknown_screens as _screens
from brain.dispatcher import FINISHED, WORKING

LESSONS_DIR = Path(__file__).resolve().parents[1] / "memory/knowledge/learned_stuck"

HELPED, GIVE_UP = "helped", "give up"      # what `note` may answer; None is "carry on"
READ_AS, GO_ON = "read_as", "go_on"        # said to the activity; the other answers are done by hand
_MOVES = ("zoom_in", "nudge")              # done by the activity, to its own picture

_GOES = 3                 # the same step this many times is a circle (user, 2026-12-16)
_MAX_SCENES = 3           # screens of one circle shown to Claude
_MAX_ANSWERS = 3          # different answers tried for one goal before giving up

_PROMPT = """\
You are the eyes of a bot playing the mobile game "Uncharted Waters Origin". It is going round in
circles: it knows every screen it meets, but it keeps doing the same thing and gets no further.

ITS GOAL, which decides everything: {goal}
{reached_by}
Every screen was opened for that goal, and anything else the bot does or checks is only a means to
it. A means that fails does not matter when the goal can be reached without it.
{needs}Choose the one thing that gets the bot closer to its goal.

Its last steps, oldest first:
{steps}

THE SCREENS IN THE CIRCLE, one picture each, in the order the pictures are given. For each: what the
bot calls it, what it did there, and what it found there as [id] (x,y) text and, for a control,
[id] (x,y) width x height, label. An icon has no readable label.
{scenes}
{tried}
First look at each picture and say what is really there. Do not take the bot's word for it: a bot
going in circles has usually misread one of the screens, or does something there that does not do
what it thinks. Compare what it says it did with what the picture shows and with where it ended up.
Then ask of each picture: does it already show what the goal needs, whatever the bot says it is
missing or refuses to go on without? If so, that is the way on. Now answer:

- picture: the number of the picture where it goes wrong.
- name: a short snake_case name for this KIND of trouble, without places, names or numbers.
- what_it_is: one or two sentences: what the bot has wrong.
- action, to be done the next time that screen comes up:
    go_on         only for a picture marked GO_ON: it already shows what the goal needs. The bot
                  will stop insisting on what it was missing and work on the goal from there.
    read_as       only for a picture with READINGS listed: the bot took the screen for the wrong
                  one. Give the right one in `reading`, and it will do what it does for that one.
    tap_control   tap one of the CONTROLS, given in control_id, as the next step to the goal
    tap_outside   tap an empty place, to close something that has no close control
    zoom_in, nudge    only for a picture with MOVES listed: the picture itself is in the way, with
                  things drawn over each other or behind a button, and this would clear it
    wait          it only needs time
    leave_alone   nothing here would help, or it is a decision about money, cargo, ships or crew
  Never choose a control that buys, spends, confirms or discards anything.
- reading: the name of the right reading, or "" for the other actions.
- control_id: the id of that control, or "" for the other actions.
- control: what the control is, in a few words, or "".
- signature: the ids of 2 to 4 LINES of that picture that will be there every time this happens. Use
  the screen's fixed wording, never a name, a number or a timer.
- why: one sentence.
"""

_FIELDS = {**{k: v for k, v in _screens._ANSWER["properties"].items() if k != "belongs_to_work"},
           "action": {"type": "string", "enum": [GO_ON, READ_AS, _screens.TAP, _screens.TAP_OUTSIDE,
                                                 *_MOVES, _screens.WAIT, _screens.LEAVE_ALONE]},
           "reading": {"type": "string"}, "picture": {"type": "integer"}}
_ANSWER = {"type": "object", "properties": _FIELDS, "required": list(_FIELDS),
           "additionalProperties": False}


def _ask_claude(frames: list, prompt: str) -> Optional[dict]:
    return _screens.ask_claude(frames[0], prompt, schema=_ANSWER, more=tuple(frames[1:]),
                               about="stuck")


def _words(text: Any) -> str:
    """What was done, without where or how much: `opened the port at (926, 750)` is one thing."""
    return " ".join(re.findall(r"[a-z]{2,}", str(text or "").lower()))


def load_lessons() -> list:
    out = []
    for path in sorted(LESSONS_DIR.glob("*.json")):
        try:
            out.append(json.loads(path.read_text()))
        except Exception as exc:                  # noqa: BLE001 — one bad file is not all of them
            logger.warning(f"[stuck] could not read {path.name}: {exc}")
    return out


class StuckWatch:
    """Held by the dispatcher: `note` after every step, `before` ahead of every activity."""

    def __init__(self, ask_fn: Optional[Callable] = None, hands: Any = None) -> None:
        self._ask_fn = ask_fn or _ask_claude
        self._hands = hands or _screens.UnknownScreens()    # finds and taps a control, or refuses
        self._about: Any = None
        self._forget()

    def _forget(self) -> None:
        self._counts: Counter = Counter()
        self._last, self._row = None, 0
        self._steps: deque = deque(maxlen=8)
        self._scenes: dict = {}                   # (state, reading) -> the latest `_Scene` there
        self._remedy: Optional[dict] = None       # the answer being tried
        self._to_do = False                       # its one tap has not been made yet
        self._mover: Any = None                   # the activity a move is asked of
        self._corrected: Any = None               # the activity whose reading was put right
        self._tried: list = []
        self._no_answer: set = set()              # steps nobody had an answer for
        self._needs = ""                          # what the activity says it needs first, and why

    # ── after a step ─────────────────────────────────────────────────────────
    def note(self, record: dict, here: tuple, d: Any) -> Optional[str]:
        """`here` is what the step amounted to. HELPED: something was arranged, go on from here."""
        result = record.get("result")
        about = (repr(d.goal), here[3])           # the order in full, and how far the task has got
        # "LOOK AGAIN, 2 OF 4" IS THE SAME STEP AS "1 OF 4". Counted as different ones, eight looks
        # at a map whose tabs could not be read never came to three (live 2026-12-16).
        here = (*here[:5], tuple(kv for kv in here[5] if kv[0] != "unread_looks"))
        if about != self._about:
            self.goal_over(result)
            self._about = about
        if result is None:
            # A wait, or a popup cleared: no work was tried, so it does not count. Claude is told
            # of it all the same. Live 2026-12-16 the bot was closing its own dialog this way, and
            # Claude, shown only the opening, blamed the button that opened it.
            if record.get("did"):
                self._steps.append(f"then, on {record.get('state')}: {record['did']}")
            return None
        activity, where, frame = d.acted_on
        reading = getattr(activity, "reading", None)
        # WHAT IT NEEDS FIRST, in the activity's own words (user, 2026-12-18). The goal alone let
        # Claude call a required step a means it could skip: at Las Palmas the market needed the
        # Sell tab to count the cargo, and Claude, told only "buy Sugar", said leave it alone.
        self._needs = (result.observed or {}).get("needs") or self._needs
        did = result.observed.get("did") or (f"asked for {record['intent']}" if record.get("intent")
                                             else result.detail or result.status)
        if frame is not None:
            self._scenes.pop((where, reading), None)              # the latest look at each screen
            self._scenes[where, reading] = _Scene(activity, where, reading, did, frame)
        self._steps.append(f"on {where}" + (f", read as {reading}" if reading else "")
                           + f": {did} -> then on {record.get('state')}")
        self._row = self._row + 1 if here == self._last else 1
        self._last = here
        self._counts[here] += 1
        # A step that says it worked may come round again with others in between. One that does not
        # (a notice cleared, a walk across the port) only counts when nothing at all came between.
        times = self._counts[here] if result.status == WORKING else self._row
        if times < 2 or here in self._no_answer or not self._scenes:
            return None
        if times < _GOES:
            known = None if self._remedy else self._known(_goal_name(d.goal))
            return self._try(*known, d) if known else None
        if self._remedy is not None:
            self._tried.append(_in_words(self._remedy))
            logger.warning(f"[stuck] that did not help: {self._tried[-1]}")
            self._drop_the_remedy()
        if len(self._tried) >= _MAX_ANSWERS:
            logger.error(f"[stuck] {did!r} again, after {len(self._tried)} answers — giving up")
            return GIVE_UP
        try:
            answer = self._ask(did, times, d)
        except Exception as exc:                  # noqa: BLE001 — help that fails is no help, not a crash
            logger.warning(f"[stuck] could not ask: {exc}")
            answer = None
        if answer is None:
            self._no_answer.add(here)
            return None
        return self._try(*answer, d)

    def _try(self, lesson: dict, activity: Any, d: Any) -> str:
        self._remedy, self._to_do = lesson, lesson["action"] not in (READ_AS, GO_ON)
        self._mover = activity
        self._counts.clear()
        self._last, self._row = None, 0
        if lesson["action"] == READ_AS:
            activity.read_as = {lesson["reading"]: lesson["read_as"]}
            self._corrected = activity
        elif lesson["action"] == GO_ON:
            activity.go_on, self._corrected = True, activity
        d.forget_what_is_in_flight()
        logger.info(f"[stuck] trying: {_in_words(lesson)}")
        return HELPED

    # ── ahead of an activity ─────────────────────────────────────────────────
    def before(self, state: Any, where: Any, goal: Any) -> Optional[str]:
        """The remedy's one action, when its screen is up again. What was done, or None."""
        lesson, frame = self._remedy, getattr(state, "frame", None)
        if not self._to_do or frame is None or where != lesson["where"] \
                or _goal_name(goal) != lesson["goal"]:
            return None
        if lesson["action"] in _MOVES:
            self._to_do = False
            self._mover.move(lesson["action"], frame)
            return _in_words(lesson)
        lines = self._hands.read_lines(frame)
        if not _screens.matches(lesson, lines):
            return None
        self._to_do = False
        return self._hands.act(lesson, frame, lines)

    # ── what worked ──────────────────────────────────────────────────────────
    def goal_over(self, result: Any) -> None:
        """REACHED, not merely dropped: a goal given up on says nothing for the remedy."""
        if self._remedy is not None and getattr(result, "status", None) == FINISHED \
                and not self._to_do:
            lesson, new = self._remedy, "learned_at" not in self._remedy
            lesson.setdefault("learned_at",
                              datetime.now(timezone.utc).isoformat(timespec="seconds"))
            lesson["worked"] = int(lesson.get("worked", 0)) + 1
            LESSONS_DIR.mkdir(parents=True, exist_ok=True)
            (LESSONS_DIR / f"{lesson['name']}.json").write_text(
                json.dumps(lesson, indent=2, ensure_ascii=False) + "\n")
            logger.info(f"[stuck] {'LEARNED' if new else 'confirmed'} {lesson['name']} "
                        f"(worked {lesson['worked']}x)")
        self._drop_the_remedy()
        self._forget()

    def _drop_the_remedy(self) -> None:
        if self._corrected is not None:
            self._corrected.read_as = {}
            if hasattr(self._corrected, "go_on"):
                self._corrected.go_on = False
        self._remedy, self._to_do, self._corrected = None, False, None

    def _known(self, goal: str) -> Optional[tuple]:
        for lesson in load_lessons():
            for scene in self._in_the_circle():
                if all(lesson.get(k) == v for k, v in scene.key(goal).items()) \
                        and _in_words(lesson) not in self._tried:
                    logger.info(f"[stuck] this is {lesson['name']}, learned "
                                f"{lesson.get('learned_at', '')[:10]}")
                    return lesson, scene.activity
        return None

    def _in_the_circle(self) -> list:
        return list(self._scenes.values())[-_MAX_SCENES:]

    # ── asking ───────────────────────────────────────────────────────────────
    def _ask(self, did: str, times: int, d: Any) -> Optional[tuple]:
        """(lesson, the activity it is about), or None."""
        from brain.perceive import _the_game_has_gone_and_was_relaunched
        if _the_game_has_gone_and_was_relaunched():
            return None                           # the next look starts again from the game
        scenes = self._in_the_circle()
        found = [(self._hands.read_lines(s.frame), self._hands.read_controls(s.frame))
                 for s in scenes]
        prompt = _PROMPT.format(
            goal=d.goal, steps="\n".join(f"  {s}" for s in self._steps),
            reached_by=(f"It is reached by {d.goal.reached_by}."
                        if getattr(d.goal, "reached_by", "") else ""),
            scenes="\n".join(s.described(i, *seen)
                             for i, (s, seen) in enumerate(zip(scenes, found), 1)),
            tried=("Already tried, and it did NOT help: " + "; ".join(self._tried) + "\n"
                   if self._tried else ""),
            needs=(f"WHAT IT NEEDS FIRST, said by the part of the bot that works this screen. This is "
                   f"NOT a means to skip: the goal cannot go on without it. Help it get this:\n"
                   f"  {self._needs}\n" if self._needs else ""))
        logger.info(f"[stuck] asking Claude: {did!r} {times} times for {d.goal}, no further")
        answer = self._ask_fn([s.frame for s in scenes], prompt)
        if answer is None:
            return None
        logger.info(f"[stuck] Claude: {answer['name']} — {answer['what_it_is']} → picture "
                    f"{answer['picture']}: {answer['action']} "
                    f"{answer['reading'] or answer['control']} ({answer['why']})")
        if answer["action"] == _screens.LEAVE_ALONE or not 1 <= answer["picture"] <= len(scenes):
            return None
        scene, (lines, controls) = (x[answer["picture"] - 1] for x in (scenes, found))
        if answer["action"] == READ_AS:
            right = answer["reading"]
            if scene.reading is None or right == scene.reading or right not in scene.readings:
                logger.warning(f"[stuck] {right!r} is not another reading of that screen")
                return None
            lesson = {"name": _screens._safe_name(answer["name"]), "action": READ_AS,
                      "what_it_is": answer["what_it_is"], "why": answer["why"], "read_as": right}
        elif answer["action"] in (GO_ON, *_MOVES):
            if not (scene.may_go_on if answer["action"] == GO_ON
                    else answer["action"] in scene.moves):
                logger.warning(f"[stuck] that screen has no use for {answer['action']}")
                return None
            lesson = {"name": _screens._safe_name(answer["name"]), "action": answer["action"],
                      "what_it_is": answer["what_it_is"], "why": answer["why"], "control": ""}
        else:
            lesson = _screens._lesson_from(answer, lines, controls)
        if lesson is None:
            return None
        return {**lesson, **scene.key(_goal_name(d.goal))}, scene.activity


@dataclass(frozen=True)
class _Scene:
    """One screen of the circle: who worked there, what it took it for, and what it did."""
    activity: Any
    where: str
    reading: Optional[str]
    did: str
    frame: Any

    @property
    def readings(self) -> dict:
        return getattr(self.activity, "READINGS", None) or {}

    @property
    def moves(self) -> dict:
        return getattr(self.activity, "MOVES", None) or {}

    @property
    def may_go_on(self) -> bool:
        return hasattr(self.activity, "go_on")

    def key(self, goal: str) -> dict:
        return {"where": self.where, "reading": self.reading, "did": _words(self.did), "goal": goal}

    def described(self, number: int, lines: list, controls: list) -> str:
        out = [f"--- PICTURE {number}: the bot calls it {self.where!r}"
               + (f" and read it as {self.reading!r}" if self.reading else "")
               + f". There it: {self.did}",
               "LINES", _screens._listed_lines(lines), "CONTROLS",
               _screens._listed_controls(controls)]
        if self.may_go_on:
            out.append("GO_ON may be answered for this picture")
        if self.moves:
            out += ["MOVES it can make here",
                    *(f"  {name}: {does}" for name, does in self.moves.items())]
        if self.reading and self.readings:
            out += ["READINGS it can choose between here",
                    *(f"  {name}: {means}" for name, means in self.readings.items())]
        return "\n".join(out)


def _goal_name(goal: Any) -> str:
    """What KIND of goal this is: finding a village and taking a saved route are one class of order."""
    return ":".join(filter(None, (type(goal).__name__, getattr(goal, "kind", None))))


def _in_words(lesson: dict) -> str:
    if lesson["action"] == READ_AS:
        return f"read {lesson['reading']} as {lesson['read_as']}"
    return f"{lesson['action']} {lesson['control']}".strip()
