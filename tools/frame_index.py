"""One row for every recorded frame, for whoever trains or tests a reader.

    python -m tools.frame_index        # writes data/sessions/frame_index.jsonl (gitignored)

The recordings are only in the main checkout and in the worktree that ran the bot, so `rows()` looks in
both from any worktree. Frames are read where they are, never copied.

A row: `run`, `frame` (its path from the checkout's folder), `root` (which checkout), `at` (the time),
`kind` / `x` / `y` (what was recorded with it: a capture, or a tap and where), `elements` (whether what
OmniParser saw is saved beside it, as `.json`), `held_back` (kept for testing: nobody trains on it).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Iterator

HERE = Path(__file__).resolve().parents[1]
INDEX = Path("data/sessions/frame_index.jsonl")


def held_back(run: str) -> bool:
    """One run in five, WHOLE: frames of one run look alike, so a split by frame would test a model on
    pictures it has nearly seen."""
    return int(hashlib.md5(run.encode()).hexdigest(), 16) % 5 == 0


def checkouts() -> list[Path]:
    """This checkout and its siblings, the main one first."""
    out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=HERE, capture_output=True,
                         text=True, check=True).stdout
    return [Path(line.split(" ", 1)[1]) for line in out.splitlines() if line.startswith("worktree ")]


def _rows_of(run: Path, root: Path) -> Iterator[dict]:
    names = {p.name for p in run.iterdir()}
    for line in (run / "actions.jsonl").read_text().splitlines():
        try:
            a = json.loads(line)
        except json.JSONDecodeError:            # the last line of a run that was stopped
            continue
        frame = a.get("frame")
        if frame not in names:
            continue
        yield {"run": run.name, "frame": str((run / frame).relative_to(root)), "root": root.name,
               "at": a.get("t"), "kind": a.get("kind"), "x": a.get("x"), "y": a.get("y"),
               "elements": Path(frame).with_suffix(".json").name in names,
               "held_back": held_back(run.name)}


def build() -> Iterator[dict]:
    seen = set()
    for root in checkouts():
        for actions in sorted((root / "data" / "sessions").glob("*/actions.jsonl")):
            if actions.parent.name not in seen:       # a run copied into a worktree counts once
                seen.add(actions.parent.name)
                yield from _rows_of(actions.parent, root)


def rows() -> Iterator[tuple[dict, Path]]:
    """Every row of the index, with the frame's full path on this machine."""
    roots = {r.name: r for r in checkouts()}
    with (checkouts()[0] / INDEX).open() as f:
        for line in f:
            row = json.loads(line)
            if row["root"] in roots:
                yield row, roots[row["root"]] / row["frame"]


def main() -> None:
    from collections import Counter
    out, n = checkouts()[0] / INDEX, Counter()
    with out.open("w") as f:
        for row in build():
            f.write(json.dumps(row) + "\n")
            n["frames"] += 1
            n["held back"] += row["held_back"]
            n["with elements"] += row["elements"]
            n["taps"] += row["kind"] == "tap"
    print(dict(n), "->", INDEX)


if __name__ == "__main__":
    main()
