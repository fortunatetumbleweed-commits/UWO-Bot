"""Would Claude have chosen better than the bot did? Asked about moments of recorded runs.

    python -m tools.strategy_test [--times 3] [--effort low] [--bare] [--only small_overflow] [--out answers.json]

The moments are in `data/reference/strategy_moments.json`: the goal, the facts the bot had or could
have worked out (`bare`: only what its screens showed), the options, what the bot did, and what would have been best (`good`; null where
nobody can say). Claude sees the goal, the facts and the options, in a new order every time, and
never the last two. No phone is needed. See `docs/strategy_by_llm.md`.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic
from PIL import Image

from brain.unknown_screens import _picture

ROOT = Path(__file__).resolve().parents[1]
MOMENTS = ROOT / "data/reference/strategy_moments.json"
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


def ask(client: anthropic.Anthropic, moment: dict, effort: str, seed: int, bare: bool) -> dict:
    facts = moment.get("bare", moment["facts"]) if bare else moment["facts"]
    names = list(moment["options"])
    random.Random(seed).shuffle(names)
    content = [{"type": "text", "text": PROMPT.format(
        goal=moment["goal"], facts="\n".join(f"- {f}" for f in facts),
        options="\n".join(f"- {n}: {moment['options'][n]}" for n in names))}]
    if moment.get("picture"):
        content.insert(0, _picture(Image.open(ROOT / moment["picture"])))
    started = time.monotonic()
    reply = client.messages.create(
        model=MODEL, max_tokens=8000,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": {
            "type": "object", "additionalProperties": False, "required": ["why", "choice"],
            "properties": {"why": {"type": "string"},
                           "choice": {"type": "string", "enum": names}}}}},
        messages=[{"role": "user", "content": content}])
    took = time.monotonic() - started
    if reply.stop_reason != "end_turn":
        return {"choice": None, "why": f"stopped: {reply.stop_reason}", "seconds": took}
    text = next(b.text for b in reply.content if b.type == "text")
    return {**json.loads(text), "seconds": round(took, 1),
            "tokens": [reply.usage.input_tokens, reply.usage.output_tokens]}


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("--times", type=int, default=3)
    cli.add_argument("--effort", default="low")
    cli.add_argument("--only")
    cli.add_argument("--bare", action="store_true",
                     help="only what the screens showed, without the worked-out costs")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    moments = [m for m in json.loads(MOMENTS.read_text()) if args.only in (None, m["id"])]
    client = anthropic.Anthropic()
    with ThreadPoolExecutor(4) as pool:
        jobs = [[pool.submit(ask, client, m, args.effort, i, args.bare) for i in range(args.times)]
                for m in moments]
        answers = {m["id"]: [j.result() for j in js] for m, js in zip(moments, jobs)}
    right = bot_right = judged = 0
    for m in moments:
        got = [a["choice"] for a in answers[m["id"]]]
        if m["good"]:
            judged += 1
            right += sum(c in m["good"] for c in got)
            bot_right += m["bot"] in m["good"]
        print(f"{m['id']:28} bot {m['bot']:16} best {'/'.join(m['good'] or ['?']):16} "
              f"Claude {', '.join(map(str, got))}")
    every = [a for js in answers.values() for a in js]
    seconds = sorted(a["seconds"] for a in every)
    print(f"\nClaude {right} of {judged * args.times}, the bot {bot_right} of {judged}; an answer "
          f"took {seconds[len(seconds) // 2]:.1f} s, the slowest {seconds[-1]:.1f} s")
    if args.out:
        args.out.write_text(json.dumps(answers, indent=1))


if __name__ == "__main__":
    main()
