"""The one place that says which Claude reads a picture or a short question for the bot.

Used by every older consult: popups, market tiles, new scenes, recovery. The decisions have their own
model (`brain/strategy_advice.py`, `brain/unknown_screens.py`).
"""
from __future__ import annotations

# Compared with Sonnet 4.6 on 44 saved market tiles and 32 saved popups, 2027-01-01
# (`docs/vision_pipeline.md`).
MODEL = "claude-sonnet-5-6"

# This model always thinks first, and the thinking counts as output: a limit sized for the answer alone
# cuts it off before the answer begins.
SETTINGS = {"model": MODEL, "max_tokens": 4000, "output_config": {"effort": "low"}}


def text_of(response) -> str:
    """The answer, past any thinking in front of it; "" when there is none."""
    for block in response.content or []:
        if getattr(block, "type", None) not in ("thinking", "redacted_thinking"):
            return block.text or ""
    return ""
