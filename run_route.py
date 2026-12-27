#!/usr/bin/env python
"""Sail to a port too far for one load of supplies: plan the route in the game, then sail it.

    python run_route.py Ohlone                    # legs of up to 12 days
    python run_route.py Ohlone --leg-days 20
    python run_route.py Ohlone --plan-only        # save the route, do not sail
    python run_route.py Kochi --no-canal          # by sea all the way

The route is saved in the Route tab's `Empty Slot`. With no empty slot, a route this bot saved
before is deleted to free it; the user's own routes never are, and the "+" rows (red gems) are
never touched. `brain.route_runner` decides what comes next and the dispatcher takes the steps.
"""
from __future__ import annotations

import argparse
import sys

from memory.logger import setup_logging

setup_logging()

from loguru import logger

from brain.route_runner import DONE, RouteRunner
from brain.run_goal import run_task

_MAX_STEPS = 400          # the planning is ~4 steps a stop; the voyage is watched from the sea


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("to")
    ap.add_argument("--leg-days", type=float, default=12)
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--no-canal", action="store_true")
    a = ap.parse_args()

    from actions import action_trace
    trace = action_trace.start("route")
    runner = RouteRunner(to=a.to, leg_days=a.leg_days, plan_only=a.plan_only,
                         canals=not a.no_canal)
    try:
        run_task(runner, max_ticks=_MAX_STEPS)
    finally:
        action_trace.stop()
        logger.info(f"[route] {runner.status}: {runner.reason or 'stopped part-way'}")
        logger.info(f"[route] trace: {trace}")
    return 0 if runner.status == DONE else 1


if __name__ == "__main__":
    sys.exit(main())
