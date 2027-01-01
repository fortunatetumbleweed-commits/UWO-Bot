"""What earlier runs met, kept so that a new situation is handled by what came of the ones most like it
(user, 2027-01-01).

ONE KIND OF SITUATION, ONE FILE. `record` adds what was SEEN and never what was made of it: the lesson is
worked out again each time it is asked for, so a better way of working it out applies to everything already
kept. What counts as alike belongs to the kind, and is given as `apart`. Voyages are the first kind
(`brain/sea_distance.py`); docs/experience.md says how to add another.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, List, Optional

from loguru import logger

_DIR = Path(__file__).resolve().parents[1] / "memory" / "knowledge" / "experience"


class Experience:
    def __init__(self, kind: str, apart: Callable[[dict, dict], float]):
        """`apart(a, b)`: how unlike two situations are, 0 for the same one."""
        self.kind, self.apart = kind, apart
        self._rows: Optional[List[dict]] = None

    def _path(self) -> Path:
        return _DIR / f"{self.kind}.jsonl"

    def rows(self) -> List[dict]:
        if self._rows is None:
            try:
                self._rows = [json.loads(line) for line in self._path().read_text().splitlines() if line]
            except FileNotFoundError:
                self._rows = []
        return self._rows

    def record(self, **seen) -> None:
        """A run never stops because its diary could not be written."""
        self.rows().append(seen)
        try:
            self._path().parent.mkdir(parents=True, exist_ok=True)
            with self._path().open("a") as f:
                f.write(json.dumps(seen, ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.warning(f"[experience] {self.kind} not kept: {exc}")

    def like(self, situation: dict, within: float, most: int) -> List[dict]:
        """The rows most like `situation`, nearest first, none further apart than `within`."""
        near = sorted(((self.apart(row, situation), i) for i, row in enumerate(self.rows())))
        return [self.rows()[i] for d, i in near if d <= within][:most]
