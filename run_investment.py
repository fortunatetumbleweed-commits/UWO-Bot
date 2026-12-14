#!/usr/bin/env python
"""Invest at every port in sight that holds fewer than 1,000 points, the nearest first.

    python run_investment.py --dry-run        # say where it would go; no sailing, no paying
    python run_investment.py                  # sails and PAYS, at up to 5 ports
    python run_investment.py --max-ports 1    # 0 is no limit
    python run_investment.py --below 2000     # every port under 2,000, not only under 1,000
    python run_investment.py --start Karibib  # sail there first, and look round from there

It states the task and drives the loop. `brain.investment_runner` decides what comes next and
the dispatcher takes the steps, so it can be started from a port, a building or the sea.
`run_invest.py` invests at the port the fleet is standing in and nowhere else.
"""
from __future__ import annotations

import argparse
import sys

from memory.logger import setup_logging

setup_logging()

from loguru import logger

from brain.investment import DEFAULT_TARGET
from brain.investment_runner import DONE, InvestmentRunner
from brain.run_goal import run_task

_MAX_STEPS = 200          # per port: the map, a voyage watched from the sea, the Bureau
_NO_LIMIT = 200           # ports, for `--max-ports 0`: more than the world has to invest in


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=DEFAULT_TARGET)
    ap.add_argument("--max-ports", type=int, default=5)
    ap.add_argument("--below", type=int, default=1000, choices=(1000, 2000))
    ap.add_argument("--start", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    from actions import action_trace
    trace = action_trace.start("investment_dry" if a.dry_run else "investment")
    runner = InvestmentRunner(target=a.target, max_ports=a.max_ports, dry_run=a.dry_run,
                              below=a.below, start=a.start)
    try:
        run_task(runner, max_ticks=_MAX_STEPS * ((a.max_ports or _NO_LIMIT) + 1))
    finally:
        action_trace.stop()
        logger.info(f"[investment] {runner.status}: {runner.reason or 'stopped part-way'}")
        for p in runner.ports:
            logger.info(f"[investment]   {runner.line(p)}")
        logger.info(f"[investment] trace: {trace}")
    return 0 if runner.status == DONE else 1


if __name__ == "__main__":
    sys.exit(main())
