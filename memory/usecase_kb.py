"""Learned use cases — what the user said each one is FOR, its branch points, its sessions.

Learn mode (`docs/learn_mode.md`) records a use case by watching the user play it. Two kinds
of thing come out of a recording, and they live in different places because they have
different owners:

  * the CAPTURES — every touch with the frame before and after it. Large, raw, evidence.
    `data/learn/<usecase>/sessions/<session>/` (not committed, like `data/sessions/`).
  * the USE CASE — its goal in the user's words, its BRANCH POINTS, and the list of sessions
    recorded for it. Small, and knowledge. `memory/knowledge/usecases/<usecase>/usecase.json`.

A BRANCH POINT is a choice the BOT will have to make (Put In Bulk on or off; pay with
certificates or ducats) — not a screen the game sometimes shows, which needs no marking and
simply joins the map when it is recorded. Each option carries the RULE for taking it, in the
user's words, or None until the user gives one: knowing both paths exist is not knowing
which to take.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

_REPO = Path(__file__).resolve().parents[1]
KB_ROOT = _REPO / "memory" / "knowledge" / "usecases"
CAPTURE_ROOT = _REPO / "data" / "learn"

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def check_name(name: str, what: str = "name") -> str:
    """A use-case, session, branch-point or option name: lowercase, digits, underscores.

    They become folder names and JSON keys, and are typed by hand at a prompt — so one
    spelling, enforced, rather than `Payment` and `payment` becoming two branch points.
    """
    n = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not _NAME.match(n):
        raise ValueError(f"{what} {name!r}: use letters, digits and underscores, "
                         f"starting with a letter")
    return n


@dataclass
class BranchPoint:
    name: str
    options: Dict[str, Optional[str]] = field(default_factory=dict)   # option -> rule text


@dataclass
class RunInfo:
    """One pass through the use case. A session may hold several — recording runs back to
    back is the natural way to play (the first investment session did two)."""
    n: int
    branch: Dict[str, str] = field(default_factory=dict)              # point -> option taken
    result: Optional[str] = None      # what the user SAW that shows it worked, in their words


@dataclass
class SessionInfo:
    name: str
    started: str
    ended: Optional[str] = None
    runs: List[RunInfo] = field(default_factory=list)
    touches: int = 0
    mistakes: int = 0

    def run(self, n: int) -> RunInfo:
        r = next((r for r in self.runs if r.n == n), None)
        if r is None:
            r = RunInfo(n)
            self.runs.append(r)
        return r

    @classmethod
    def from_dict(cls, d: dict) -> "SessionInfo":
        d = dict(d)
        legacy = d.pop("branch", None)          # before runs existed: one branch per session
        runs = [RunInfo(**r) for r in d.pop("runs", [])]
        if legacy and not runs:
            runs = [RunInfo(1, dict(legacy))]
        return cls(runs=runs, **d)


@dataclass
class UseCase:
    name: str
    goal: str
    created: str
    branch_points: Dict[str, BranchPoint] = field(default_factory=dict)
    sessions: List[SessionInfo] = field(default_factory=list)

    def session(self, name: str) -> Optional[SessionInfo]:
        return next((s for s in self.sessions if s.name == name), None)

    def mark_branch(self, point: str, option: str, rule: Optional[str]) -> BranchPoint:
        """Record that `point` has `option`. A rule given now replaces none; an existing rule
        is kept unless a new one is given — re-marking a branch must not erase its rule."""
        bp = self.branch_points.setdefault(point, BranchPoint(point))
        if rule or option not in bp.options:
            bp.options[option] = rule or bp.options.get(option)
        return bp

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "UseCase":
        return cls(
            name=d["name"], goal=d.get("goal", ""), created=d.get("created", ""),
            branch_points={k: BranchPoint(**v) for k, v in d.get("branch_points", {}).items()},
            sessions=[SessionInfo.from_dict(s) for s in d.get("sessions", [])],
        )


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def kb_path(name: str, root: Path = KB_ROOT) -> Path:
    return root / name / "usecase.json"


def session_dir(usecase: str, session: str, root: Path = CAPTURE_ROOT) -> Path:
    return root / usecase / "sessions" / session


def load(name: str, root: Path = KB_ROOT) -> Optional[UseCase]:
    p = kb_path(name, root)
    if not p.exists():
        return None
    return UseCase.from_dict(json.loads(p.read_text()))


def save(uc: UseCase, root: Path = KB_ROOT) -> Path:
    p = kb_path(uc.name, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(uc.to_dict(), indent=2, ensure_ascii=False) + "\n")
    tmp.replace(p)                 # a crash mid-write must not leave half a use case
    return p


def create(name: str, goal: str, root: Path = KB_ROOT) -> UseCase:
    if load(name, root) is not None:
        raise ValueError(f"use case {name!r} already exists")
    uc = UseCase(name=check_name(name, "use case"), goal=goal.strip(), created=now())
    save(uc, root)
    return uc
