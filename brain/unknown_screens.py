"""A screen nobody has taught the bot: ask Claude once, act, and keep the answer if it worked.

THE ONE PLACE FOR SCREENS NOT SEEN BEFORE (user, 2026-12-15). The dispatcher comes here when it
would otherwise give up: a dialog no activity and no game rule will answer, or a screen nobody
can name. Whatever the order was, the goal on such a screen is the same: get back to a screen
the bot knows, and carry on.

Claude is asked four things: a NAME, a SIGNATURE (which of the lines on screen identify this
kind of screen the next time), an ACTION, and whether the screen belongs to the work in hand. A
lesson is data, one file per screen in `memory/knowledge/learned_screens/`.

Three rules keep it honest:

  * CLAUDE CHOOSES, IT DOES NOT AIM. It picks a control by number from the ones the bot found. A
    pixel it offered on 2026-09-08 was nine hundred pixels out.
  * THE BOT'S RULES DISPOSE. A control that spends, commits or discards is refused whatever the
    answer said (`_may_tap`).
  * A LESSON IS SAVED BY THE NEXT LOOK, never by the tap. It is kept once its own signature is
    gone and the bot is on a screen it can name. A file here means it worked.

It takes one action per call and never waits for the result: the dispatcher's next step is the
check, as it is for everything else.
"""
from __future__ import annotations

import base64
import difflib
import io
import json
import re
import statistics
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

LESSONS_DIR = Path(__file__).resolve().parents[1] / "memory/knowledge/learned_screens"

_MODEL = "claude-opus-5-5"
_MAX_ANSWERS = 3          # different answers tried on one screen before reporting it
_MAX_TAPS = 2             # a swallowed tap is repeated once; twice unanswered is a wrong answer
_LINE_MATCH = 0.82        # OCR re-reads one line slightly differently from frame to frame
_NEAR_PX = 80             # how far a control may be from where its lines say it is

TAP, TAP_OUTSIDE, WAIT, LEAVE_ALONE = "tap_control", "tap_outside", "wait", "leave_alone"

# What a control may never say if it is to be tapped from here, and the few words a gold button
# may carry. Gold is this game's colour for "commit".
_NEVER = re.compile(r"\b(purchase|buy|sell|pay|spend|recharge|invest|confirm|yes|receive|claim|"
                    r"use|discard|depart|sail|recruit|hire|exit game|quit|delete|gems?|"
                    # Puts the whole hold up for sale, the goods the plan keeps with it. Answered
                    # live 2026-12-18 to a sale that was going well, and kept as a lesson.
                    r"load all)\b")
_HARMLESS = ("ok", "okay", "close", "cancel", "no", "skip", "later", "next", "continue", "x", "×")

_PROMPT = """\
You are the eyes of a bot playing the mobile game "Uncharted Waters Origin". It has met a screen
it does not recognise, so its work has stopped. Help it past this screen, and teach it to know
this KIND of screen next time without asking you.

What it was doing: {doing}
What it needs now: to get back to a screen it knows (the port or sea overworld behind this one,
or the page it was on), so that it can carry on.
Why it stopped: {why}
{tried}
LINES OF TEXT it read, as [id] (x,y) text:
{lines}

CONTROLS it found, as [id] (x,y) width x height, label. An icon has no readable label:
{controls}

Answer these:

- name: a short snake_case name for this KIND of screen. Another offer, event or day must get the
  same name, so leave out product names, numbers and dates.
- what_it_is: one sentence.
- belongs_to_work: true when this screen is a step of what the bot was doing, or a decision about
  its money, cargo, ships or crew. Then choose leave_alone: another part of the bot must decide.
- signature: the ids of 2 to 4 LINES that will be there every time this kind of screen appears and
  on no ordinary screen. Use fixed wording. Never use a product name, a number, a timer, a chat
  message, or text that belongs to the world behind.
- action:
    tap_control   tap one of the CONTROLS, given in control_id. For a popup this is nearly always
                  its close X. Look at the picture to be sure which one it is.
    tap_outside   tap an empty place beside the popup, when it has no close control
    wait          the screen is loading and will pass by itself
    leave_alone   nothing here is safe to tap, or the control needed is not in the list
  Never choose a control that buys, spends, confirms or discards anything.
- control_id: the id of that control, or "" for the other actions.
- control: what the control is, in a few words ("the card's close X").
- why: one sentence.
"""

_ANSWER = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "what_it_is": {"type": "string"},
        "belongs_to_work": {"type": "boolean"},
        "signature": {"type": "array", "items": {"type": "string"}},
        "action": {"type": "string", "enum": [TAP, TAP_OUTSIDE, WAIT, LEAVE_ALONE]},
        "control_id": {"type": "string"},
        "control": {"type": "string"},
        "why": {"type": "string"},
    },
    "required": ["name", "what_it_is", "belongs_to_work", "signature", "action", "control_id",
                 "control", "why"],
    "additionalProperties": False,
}


# ── reading the frame ────────────────────────────────────────────────────────

def _lines(frame) -> list:
    """(text, x, y) for every line on the frame. Shares the frame's one OCR pass."""
    from actions.sail_actions import _ocr_frame
    return [(str(t), int(x), int(y)) for t, _c, x, y in _ocr_frame(frame, min_conf=0.3)
            if str(t).strip()]


def _controls(frame) -> list:
    from vision.omniparser import parse_fast_cached
    return named([e for e in parse_fast_cached(frame) if e.element_type in ("button", "icon")],
                 _lines(frame))


def named(controls: list, lines: list) -> list:
    """A control the parse could only call `icon`, called by the one line of text inside it.

    Live 2026-12-29 the OK of a sale's result card came back as an `icon` on gold while the text
    reader had its "OK". So the right answer from Claude was refused as a button that might commit
    something, and nothing was learned."""
    out = []
    for e in controls:
        inside = [t for t, x, y in lines if e.x1 <= x <= e.x2 and e.y1 <= y <= e.y2]
        plain = _norm(e.label) in ("", "icon") and len(inside) == 1
        out.append(replace(e, label=inside[0]) if plain else e)
    return out


def _listed_lines(lines: list) -> str:
    return "\n".join(f"[L{i}] ({x},{y}) {t}" for i, (t, x, y) in enumerate(lines))


def _listed_controls(controls: list) -> str:
    return "\n".join(f"[C{i}] ({int(e.cx)},{int(e.cy)}) {e.x2 - e.x1}x{e.y2 - e.y1} {e.label}"
                     for i, e in enumerate(controls))


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))


def _where_it_says(phrase: str, lines: list) -> Optional[tuple]:
    """The (x, y) of the line that says `phrase`, or None."""
    want, best = _norm(phrase), None
    for text, x, y in lines:
        score = difflib.SequenceMatcher(None, want, _norm(text)).ratio()
        if score >= _LINE_MATCH and (best is None or score > best[0]):
            best = (score, x, y)
    return best[1:] if best else None


# ── a lesson ─────────────────────────────────────────────────────────────────

def matches(lesson: dict, lines: list) -> bool:
    """Is this the lesson's screen? ONE line may be missing when there are three or more: a chat
    bubble can cover one, as it did on 2026-12-15."""
    said = lesson.get("signature") or []
    found = sum(1 for s in said if _where_it_says(s["says"], lines))
    return found >= max(2, len(said) - 1 if len(said) >= 3 else len(said))


def find_control(lesson: dict, lines: list, controls: list) -> Any:
    """The lesson's control on THIS frame, or None.

    LOCATED FROM ITS OWN LINES, then taken from what was detected, so nothing here is a
    remembered place on the screen: the game moves its layout between sessions.
    """
    spots = [(at[0] + s["to_control"][0], at[1] + s["to_control"][1])
             for s in lesson["signature"] if (at := _where_it_says(s["says"], lines))]
    if not spots:
        return None
    x, y = (statistics.median(v) for v in zip(*spots))
    label = _norm(lesson.get("label") or "")
    near = [(abs(e.cx - x) + abs(e.cy - y), e) for e in controls
            if abs(e.cx - x) <= _NEAR_PX and abs(e.cy - y) <= _NEAR_PX
            and (label in ("", "icon") or not re.search("[a-z]", label)    # a price is no name
                 or _norm(e.label) == label)]
    return min(near, key=lambda n: n[0])[1] if near else None


def _may_tap(el, frame) -> bool:
    """The bot's own say. An answer is a proposal, and a wrong one here can cost real money."""
    from brain.commit_actions import has_positive_background
    label = _norm(el.label)
    if _NEVER.search(label):
        return False
    return label in _HARMLESS or not has_positive_background(frame, el)


def load_lessons() -> list:
    out = []
    for path in sorted(LESSONS_DIR.glob("*.json")):
        try:
            out.append(json.loads(path.read_text()))
        except Exception as exc:                  # noqa: BLE001 — one bad file is not all of them
            logger.warning(f"[unknown_screen] could not read {path.name}: {exc}")
    return out


def _save(lesson: dict) -> None:
    LESSONS_DIR.mkdir(parents=True, exist_ok=True)
    path = LESSONS_DIR / f"{lesson['name']}.json"
    path.write_text(json.dumps(lesson, indent=2, ensure_ascii=False) + "\n")


# ── asking ───────────────────────────────────────────────────────────────────

def _picture(frame) -> dict:
    buf = io.BytesIO()
    frame.convert("RGB").save(buf, format="JPEG", quality=88)
    return {"type": "image", "source": {
        "type": "base64", "media_type": "image/jpeg",
        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def ask_claude(frame, prompt: str, *, schema: dict = _ANSWER, more: tuple = (),
               about: str = "unknown screen") -> Optional[dict]:
    """Claude's answer as a dict, or None. Never raises: no answer means the bot reports, as it
    did before there was anybody to ask. `more` is further pictures, after the first."""
    import anthropic
    started = time.monotonic()
    text = ""
    try:
        reply = anthropic.Anthropic(timeout=90.0).messages.create(
            model=_MODEL, max_tokens=8000,
            output_config={"effort": "medium",
                           "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": [
                *(_picture(f) for f in (frame, *more)),
                {"type": "text", "text": prompt}]}])
        text = next((b.text for b in reply.content if b.type == "text"), "")
        if reply.stop_reason != "end_turn":
            logger.warning(f"[{about}] Claude stopped early: {reply.stop_reason}")
            return None
        return json.loads(text)
    except anthropic.AuthenticationError:
        logger.error(f"[{about}] Claude refused the API key — nothing can be "
                     "learned until ANTHROPIC_API_KEY is good")
    except (anthropic.APIError, ValueError) as exc:
        logger.warning(f"[{about}] no answer from Claude: {exc}")
    finally:
        from vision.llm_trace import record
        record(f"claude ({about})", "What is this screen, and how do we get past it?",
               prompt, text, elapsed_s=time.monotonic() - started)
    return None


def _safe_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:60]


def _lesson_from(answer: dict, lines: list, controls: list) -> Optional[dict]:
    """Claude's answer turned into a lesson that can be found again, or None if it cannot."""
    by_id = {f"L{i}": line for i, line in enumerate(lines)}
    picked = [by_id[i] for i in answer["signature"] if i in by_id]
    if len({_norm(text) for text, _x, _y in picked}) < 2:
        logger.warning("[unknown_screen] the answer names fewer than two lines — that would "
                       "not recognise this screen again")
        return None
    lesson = {"name": _safe_name(answer["name"]),
              "what_it_is": answer["what_it_is"], "action": answer["action"],
              "control": answer["control"], "why": answer["why"], "label": ""}
    cx = cy = 0
    if answer["action"] == TAP:
        el = {f"C{i}": e for i, e in enumerate(controls)}.get(answer["control_id"])
        if el is None:
            logger.warning(f"[unknown_screen] {answer['control_id']!r} is not a control on this "
                           "screen")
            return None
        cx, cy, lesson["label"] = int(el.cx), int(el.cy), str(el.label)
    lesson["signature"] = [{"says": text, "to_control": [cx - x, cy - y]}
                           for text, x, y in picked]
    return lesson


# ── the handler the dispatcher holds ─────────────────────────────────────────

@dataclass
class UnknownScreens:
    """One action per call. `known` is asked on every step; `ask` only when nothing else is left."""

    ask_fn: Optional[Callable[[Any, str], Optional[dict]]] = None     # None: `ask_claude`
    read_lines: Callable[[Any], list] = _lines
    read_controls: Callable[[Any], list] = _controls
    _pending: Optional[dict] = None            # the lesson whose action is being checked
    _taps: int = 0
    _tried: list = field(default_factory=list)  # answers that did not clear this screen
    _worked: list = field(default_factory=list)  # cleared, waiting for a screen we can name
    _distrusted: set = field(default_factory=set)

    def known(self, state: Any, doing: str, *, owned: bool = False) -> Optional[str]:
        """Check the last action, then act if a learned screen is up. What was done, or None.

        `owned`: an activity has yet to say whether the dialog on this screen is its own. The last
        action is still checked, but nothing is tapped.
        """
        frame = getattr(state, "frame", None)
        if frame is None:
            return None
        lessons = load_lessons()
        if not (lessons or self._pending or self._worked):
            return None                           # nothing to look for: do not read the frame
        lines = self.read_lines(frame)
        if self._pending is not None:
            lesson, self._pending = self._pending, None
            if matches(lesson, lines):
                if owned:
                    self._pending = lesson        # still up: looked at again once it is refused
                    return None
                if self._taps < _MAX_TAPS:
                    return self.act(lesson, frame, lines, again=True)
                self._gave_up_on(lesson)
                return self.ask(state, doing, "the last answer did not clear this screen")
            logger.info(f"[unknown_screen] {lesson['name']} is gone")
            self._tried = []
            if lesson["action"] != WAIT:
                self._worked.append(lesson)
        # GONE IS NOT ENOUGH: the launcher after a crash does not show the popup either.
        if self._worked and getattr(state, "state", None) not in (None, "unknown"):
            for lesson in self._worked:
                self._remember(lesson, frame_state=state.state)
            self._worked = []
        if owned:
            return None
        for lesson in lessons:
            if lesson["name"] not in self._distrusted and matches(lesson, lines):
                logger.info(f"[unknown_screen] this is {lesson['name']}, learned "
                            f"{lesson.get('learned_at', '')[:10]} — {lesson['what_it_is']}")
                self._taps = 0
                done = self.act(lesson, frame, lines)
                if done is None:
                    self._gave_up_on(lesson)
                return done
        return None

    def was_somebodys(self) -> None:
        """An activity answered the dialog as its own, so its going is no proof of any lesson."""
        self._pending = None

    def ask(self, state: Any, doing: str, why: str) -> Optional[str]:
        """Ask Claude about this screen and act on the answer. None leaves it to the caller."""
        frame = getattr(state, "frame", None)
        if frame is None:
            return None
        if len(self._tried) >= _MAX_ANSWERS:
            logger.warning(f"[unknown_screen] {len(self._tried)} answers tried and the screen is "
                           "still up — reporting it")
            return None
        # IS THE GAME STILL THERE? Android answers that in one call, and a launcher is not a
        # screen of the game to be learned.
        from brain.perceive import _the_game_has_gone_and_was_relaunched
        if _the_game_has_gone_and_was_relaunched():
            return "relaunched the game"
        lines, controls = self.read_lines(frame), self.read_controls(frame)
        from brain.unexpected_dialog import looks_like_game_unavailable
        if looks_like_game_unavailable(" ".join(t for t, _x, _y in lines)):
            return None                           # a person has to restart it; nothing to learn
        prompt = _PROMPT.format(
            doing=doing or "nothing in particular", why=why,
            tried=("Already tried, and it did NOT clear the screen: "
                   + "; ".join(self._tried) + "\n" if self._tried else ""),
            lines=_listed_lines(lines),
            controls=_listed_controls(controls))
        logger.info(f"[unknown_screen] asking Claude about a screen nobody here knows — {why}")
        answer = (self.ask_fn or ask_claude)(frame, prompt)
        if answer is None:
            return None
        logger.info(f"[unknown_screen] Claude: {answer['name']} — {answer['what_it_is']} → "
                    f"{answer['action']} {answer['control']} ({answer['why']})")
        if answer["belongs_to_work"] or answer["action"] == LEAVE_ALONE:
            return None
        lesson = _lesson_from(answer, lines, controls)
        if lesson is None:
            return None
        self._taps = 0
        done = self.act(lesson, frame, lines, controls)
        if done is None:
            self._tried.append(f"{lesson['action']} {lesson['control']} (refused as unsafe or "
                               "not found)")
        return done

    def act(self, lesson: dict, frame, lines: list, controls: Optional[list] = None, *,
             again: bool = False) -> Optional[str]:
        """The lesson's one action. The PROMISE is that its signature is gone at the next look."""
        from actions import ui
        name, what = lesson["name"], lesson["control"] or lesson["action"]
        if lesson["action"] == WAIT:
            ui.settle("transition", why=f"{name}: it passes by itself")
        elif lesson["action"] == TAP_OUTSIDE:
            from brain.activities.transient import _TAP_NORM
            ui.tap_at(int(_TAP_NORM[0] * frame.width), int(_TAP_NORM[1] * frame.height),
                      why=f"{name}: an empty place beside it", frame=frame)
        else:
            el = find_control(lesson, lines, controls or self.read_controls(frame))
            if el is None:
                logger.warning(f"[unknown_screen] {name}: {what} is not where its lines say")
                return None
            if not _may_tap(el, frame):
                logger.warning(f"[unknown_screen] {name}: REFUSING to tap {el.label!r} — it "
                               "would commit something")
                return None
            if not ui.tap_element(el, why=f"{name}: {what}", frame=frame):
                return None
        self._pending, self._taps = lesson, self._taps + 1
        return f"{name}: {what}" + (" (again)" if again else "")

    def _gave_up_on(self, lesson: dict) -> None:
        self._tried.append(f"{lesson['action']} {lesson['control']}".strip())
        self._distrusted.add(lesson["name"])
        logger.warning(f"[unknown_screen] {lesson['name']}: {lesson['control']} did not clear it")

    def _remember(self, lesson: dict, *, frame_state: str) -> None:
        new = "learned_at" not in lesson
        lesson.setdefault("learned_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        lesson["worked"] = int(lesson.get("worked", 0)) + 1
        self._distrusted.discard(lesson["name"])
        _save(lesson)
        logger.info(f"[unknown_screen] {'LEARNED' if new else 'confirmed'} {lesson['name']} "
                    f"(worked {lesson['worked']}x) — back on {frame_state}")
