#!/usr/bin/env python
"""Invest at the port the fleet is standing in, until it holds the target and its points
fall by no more than 5% a week.

    python run_invest.py --dry-run     # everything except the payment
    python run_invest.py               # pays, gated on the dialog's own total

It states the GOAL and nothing else. `brain.activities.bureau` takes the steps, one per
dispatcher step, and the dispatcher deals with whatever gets in between — so this can be
started from anywhere in the port, a wrong building included.
"""
from __future__ import annotations

import argparse
import sys

from loguru import logger

from brain.activities.bureau import BureauActivity, Invest
from brain.dispatcher import FINISHED
from brain.investment import DEFAULT_TARGET, SUCCESS
from brain.run_goal import default_activities, run_goal


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=DEFAULT_TARGET)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    # EVERY RUN LEAVES A TRACE (CLAUDE.md, Trace Viewer Reports): the frames are what a
    # failed or doubted run is reviewed from.
    from actions import action_trace
    trace = action_trace.start("invest_dry" if a.dry_run else "invest")
    try:
        return invest(Invest(a.target, dry_run=a.dry_run))
    finally:
        action_trace.stop()
        logger.info(f"[invest] trace: {trace}")


def invest(goal: Invest) -> int:
    activities = default_activities()
    bureau = next(a for a in activities[BureauActivity.SERVES[0]]
                  if isinstance(a, BureauActivity))
    result = run_goal(goal, activities=activities)
    logger.info(f"[invest] {goal}: {getattr(result, 'status', 'stalled')} — "
                f"{dict(getattr(result, 'observed', None) or {})}")
    verdict = bureau.verdict()
    if goal.dry_run:
        return 0 if result is not None and result.status == FINISHED else 1
    return 0 if verdict == SUCCESS else 1


if __name__ == "__main__":
    sys.exit(main())
