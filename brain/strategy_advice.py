"""What Claude would have chosen, asked beside the rules and written down. It decides nothing.

`docs/strategy_by_llm.md`, step 2. At a turning point of a run the code that decides hands over the
goal, the numbers it has, the options and ITS OWN CHOICE, and goes on without waiting. Claude answers
in the background; the log and `data/training/strategy/decisions.jsonl` get both choices, and later
what came of it. Those rows are also what a local model could be trained on one day.

Off unless a run turns it on, so nothing is asked from a test or a dry run. Nothing here may ever stop
a run: a question that cannot be put together is a line in the log.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Optional

from loguru import logger

ROWS = Path(__file__).resolve().parents[1] / "data/training/strategy/decisions.jsonl"
MODEL = "claude-opus-5-6"

PROMPT = """\
You decide for a bot that plays the trading game "Uncharted Waters Origin". One aim stands over
everything: the most profit per hour of play, and the fleet never runs out of supplies.

Limits nobody may cross: never spend red gems, and never discard supplies below 5 days.

THE GOAL NOW: {goal}

WHAT IS KNOWN:
{facts}

THE OPTIONS:
{options}

Work out what each option earns and what it costs in time and risk, then choose one. `why` is one
or two sentences with the numbers that decided it."""

_run: Optional[str] = None
_asked = 0
_pool: Optional[ThreadPoolExecutor] = None
_open: list = []
_tally = {"same": 0, "other": 0, "none": 0}
_writing = Lock()


def prompt_for(goal: str, facts, options: dict) -> str:
    return PROMPT.format(goal=goal, facts="\n".join(f"- {f}" for f in facts),
                         options="\n".join(f"- {n}: {text}" for n, text in options.items()))


def answer_schema(names) -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["why", "choice"],
            "properties": {"why": {"type": "string"},
                           "choice": {"type": "string", "enum": list(names)}}}


def start(run: str) -> None:
    """Ask from now on. `run` names the session the rows belong to."""
    global _run, _asked, _pool
    _run, _asked, _pool = run, 0, ThreadPoolExecutor(2, thread_name_prefix="strategy")
    _open.clear()
    _tally.update(same=0, other=0, none=0)


def ask(kind: str, question: Callable[[], dict]) -> Optional[str]:
    """Put a decision to Claude and go on. `question` gives {goal, facts, options, rule}, `rule` being
    the option the code is taking. Returns the decision's id, for `came_of`; None when nothing was asked."""
    global _asked
    if _run is None:
        return None
    try:
        q = question()
        if q["rule"] not in q["options"]:
            raise ValueError(f"the rule's own choice {q['rule']!r} is not among the options")
        _asked += 1
        ident = f"{_run}#{_asked}"
        row = {"id": ident, "kind": kind, "at": datetime.now().isoformat(timespec="seconds"), **q}
        _open.append(_pool.submit(_answer, row))
        return ident
    except Exception as exc:                              # noqa: BLE001 — advice never stops a run
        logger.warning(f"[strategy] {kind}: no question could be put ({exc})")
        return None


def came_of(ident: Optional[str], what: Any) -> None:
    """What the rule's choice led to, kept beside the decision."""
    if ident is not None:
        _write({"id": ident, "came_of": what})


def finish(result: Any) -> None:
    """The run is over: wait a moment for the last answers, and say how often the two agreed."""
    global _run, _pool
    if _run is None:
        return
    wait(_open, timeout=15)
    _write({"id": _run, "run_ended": result, "at": datetime.now().isoformat(timespec="seconds")})
    if _asked:
        logger.info(f"[strategy] {_asked} decisions: Claude agreed on {_tally['same']}, would have "
                    f"chosen otherwise on {_tally['other']}, did not answer {_tally['none']}")
    _pool.shutdown(wait=False, cancel_futures=True)
    _run = _pool = None


def _answer(row: dict) -> None:
    started = time.monotonic()
    try:
        row.update(_consult(row))
    except Exception as exc:                              # noqa: BLE001
        row.update(choice=None, why=f"no answer: {type(exc).__name__}: {exc}"[:300])
    row["seconds"] = round(time.monotonic() - started, 1)
    same = row["choice"] == row["rule"]
    _tally["none" if row["choice"] is None else "same" if same else "other"] += 1
    _write(row)
    logger.info(f"[strategy] {row['kind']}: the rules chose {row['rule']}, Claude "
                f"{'the same' if same else row['choice'] or 'did not answer'} — {row['why']}")


def _consult(row: dict) -> dict:
    import anthropic
    reply = anthropic.Anthropic(timeout=30.0, max_retries=1).messages.create(
        model=MODEL, max_tokens=8000,
        output_config={"effort": "low", "format": {
            "type": "json_schema", "schema": answer_schema(row["options"])}},
        messages=[{"role": "user",
                   "content": prompt_for(row["goal"], row["facts"], row["options"])}])
    if reply.stop_reason != "end_turn":
        raise ValueError(f"stopped early: {reply.stop_reason}")
    return json.loads(next(b.text for b in reply.content if b.type == "text"))


def _write(row: dict) -> None:
    try:
        with _writing:
            ROWS.parent.mkdir(parents=True, exist_ok=True)
            with ROWS.open("a") as out:
                out.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    except OSError as exc:
        logger.warning(f"[strategy] the decision was not kept: {exc}")
