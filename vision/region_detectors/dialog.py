"""DialogModel — structural detector for bounded card dialogs.

Design: docs/dialog_and_event_models.md.  Phase 1: read-only
detection.  Build a DialogModel for every frame; the runtime
keeps using the existing interruptor pipeline.  Logging compares
the two so we can measure fire rate and agreement before any
behaviour change.

A dialog is recognised when a dense, centred element cluster is
anchored by at least ONE of:

  - **X close icon**       small icon in the cluster's top-right
  - **action verb button** Confirm / OK / Cancel / Claim / …
  - **NPC dialogue shape** NPC portrait bottom-left + Continue arrow

The X close anchor is the keystone signal — it handles informational
dialogs (no buttons), which the legacy keyword pipeline misses.
"""
from __future__ import annotations

from loguru import logger

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from vision.omniparser import DetectedElement


# ── Action verb whitelist (mirrors overlay.py + adds collect verbs) ──

_DIALOG_ACTION_VERBS = {
    "confirm", "ok", "okay", "yes", "no", "cancel", "decline",
    "purchase", "sell", "buy", "deposit", "withdraw", "recruit",
    "donate", "exchange", "continue", "next", "claim", "collect",
    "depart", "depart now", "set sail", "close", "back",
    "accept", "skip", "receive", "open",
}
# NOT "get", AND NOT "free". They are ordinary English words, so they turn up INSIDE prose,
# and one word is enough to manufacture a dialog out of a screen that has none.
#
# Live 2026-09-06 at Madeira, on the port overworld: an NPC says "You'll have to pay me if you
# want to get to the New World...". OmniParser split that sentence and returned a standalone
# 'get' at (1377,672)-(1438,716); it matched here, it was the ONLY anchor
# (`anchors=('actions',)`), and the whole overworld was reported as a confirmation dialog. The
# leg died with "a confirmation dialog nobody will answer (options=['get'])".
#
# REMOVING THEM COSTS NOTHING, which is what makes this the fix rather than a trade-off:
# neither word appears in `is_positive` here or in `game_rules._POSITIVE_WORDS`, so a REAL
# "Get" button was already unanswerable — detecting it only ever produced a stall. The verbs
# that stay are either answerable (ok, confirm, receive) or shape-defining (no, cancel).
#
# The general hazard remains: any single common word can do this, and the detector asks only
# whether a word matches, never whether a dialog exists.


# ── The brown title bar — the game's own layer marker ───────────────
#
# EVERY DIALOG IN THIS GAME HAS A BROWN TITLE BAR (user, 2026-09-03), and the game composites
# a flat ~50% scrim over whatever a dialog covers. So a bar's own brightness says WHICH LAYER
# it is on, and that is the signal the element-cluster approach could never see.
#
# Measured on the San Village barter, the same `Insufficient Empty Space` dialog in front
# (frame 334) and then behind a `Notice` (frame 335):
#
#                          R     G     B    R/B   G/B    median luminance
#   IES bar, in front     71    46    35   2.03  1.31         50.5
#   Notice bar, in front  70    46    35   2.00  1.31         50.5
#   IES bar, behind       36    23    18   2.00  1.28         25.4
#
# Two things fall out, and both are load-bearing:
#
#   * THE RATIOS SURVIVE THE DIM — scaling every channel by ½ leaves R/B and G/B untouched —
#     so COLOUR identifies "this is a title bar" regardless of layer, and LUMINANCE then
#     identifies the layer. Ranking bars by brightness needs no absolute constant.
#   * A FRONT BAR IS DARKER THAN A DIMMED BODY (50.5 against a rear card's 105-120). So the
#     bar can never be found by thresholding brightness, and a dialog's extent can never be
#     "the bright pixels": the title bar is dark BY DESIGN. That inversion is why the same
#     trick had to be re-derived for tab selection, and it is the whole reason this is a
#     colour test with a luminance ranking rather than a brightness test.
#
# Two false positives were found by sweeping 400 frames across 243 recorded sessions, and the
# guards below exist for them specifically:
#
#   * WARM SCENERY. Market beams, sacks and tavern wood are the same hue family and pass the
#     ratios outright. Chrome is FLAT PAINT and a photograph is not: real bars measured
#     std 2.1-5.0, scenery 12.8-23.0.
#   * THE MARKET'S TAN PRICE STRIPS (R=149 G=121 B=82) — flat, horizontal, and warm, but
#     R/B 1.82 and G/B 1.48 against a real bar's 2.00 and 1.33.
#
# After both guards the sweep gives at most TWO bars on any frame, front bars clustering at
# 48-54 and dimmed ones at 24-28.
#
# NOTE this finds any CHROME HEADER, not only a dialog's — a side panel's `Requested Trade
# Goods` header reads 51.7, front-level and perfectly real. Telling a modal from a panel is
# the geometric guards' job, and they can finally do it because they are handed the card
# rather than a full-height stripe.

_BAR_R_OVER_B = (1.88, 2.16)
_BAR_G_OVER_B = (1.20, 1.42)
_BAR_MIN_R, _BAR_MAX_R = 12, 170
_BAR_MIN_WIDTH_FRAC = 0.12
_BAR_MIN_H, _BAR_MAX_H = 18, 90
_BAR_MAX_STD = 8.0
# A NARROW CARD'S TITLE COVERS ITS BAR (2026-12-28, Portobelo). 'Attempt Negotiation' fills half of a
# 628px bar, so the rows behind the letters are not wide enough and the bar came back as two strips of
# 16px, each too low to count. Two strips this close, with the same ends and brightness, are one bar.
_BAR_TITLE_ROWS = 24
_BAR_SAME_END = 24
# A bar under a scrim reads 24-28 and a lit one 48-54 (the sweep above).
_BAR_LIT = 38.0
# A button's own brightness: 183 and up when lit, 91-96 behind a scrim.
_BUTTON_LIT = 140.0


@dataclass(frozen=True)
class TitleBarBand:
    """One brown chrome header, with the brightness that places it in the stack."""
    bbox:      Tuple[int, int, int, int]
    luminance: float
    flatness:  float


# TWO BARS IN ONE ROW ARE TWO BARS (2026-12-09, Davao, rotation 90). A Trade Goods Info
# card's bar shared its rows with the dimmed cart panel's header behind it: the card's bar
# at brightness 48-55, the header beside it at ~27 — the scrim halving it. Taken as one
# strip, the two depths made it "not flat" (std 8.5 against 8.0), no bar was found, and the
# card was read as the Purchase page. A scrim changes brightness by a factor, so a step of
# this size between neighbouring columns is a change of depth, never paint.
_BAR_DEPTH_STEP = 10.0


def _same_depth_spans(cols, lum_rows, brown_rows) -> List[Tuple[int, int]]:
    """Split the bar columns `cols` where the bar's brightness steps — one span per depth."""
    import numpy as np
    spans: List[Tuple[int, int]] = []
    start = prev = int(cols[0])
    prev_lum = None
    for c in cols:
        c = int(c)
        col = lum_rows[:, c][brown_rows[:, c]]
        v = float(np.median(col)) if col.size else prev_lum
        if prev_lum is not None and v is not None and abs(v - prev_lum) > _BAR_DEPTH_STEP:
            spans.append((start, prev))
            start = c
        prev, prev_lum = c, v
    spans.append((start, prev))
    return spans


def _join_strips(strips: Sequence[TitleBarBand]) -> List[TitleBarBand]:
    """The strips above and below a title's letters, as the one bar they are."""
    out: List[TitleBarBand] = []
    for s in strips:                                # top to bottom
        for i, b in enumerate(out):
            if (0 < s.bbox[1] - b.bbox[3] <= _BAR_TITLE_ROWS
                    and abs(s.bbox[0] - b.bbox[0]) <= _BAR_SAME_END
                    and abs(s.bbox[2] - b.bbox[2]) <= _BAR_SAME_END
                    and abs(s.luminance - b.luminance) <= _BAR_DEPTH_STEP):
                out[i] = TitleBarBand(bbox=(min(b.bbox[0], s.bbox[0]), b.bbox[1],
                                            max(b.bbox[2], s.bbox[2]), s.bbox[3]),
                                      luminance=b.luminance,
                                      flatness=max(b.flatness, s.flatness))
                break
        else:
            out.append(s)
    return out


def find_title_bars(frame) -> List[TitleBarBand]:
    """Every brown chrome header on `frame`, brightest (frontmost) FIRST.

    `frame` is a PIL Image. Returns [] when none is found, which is the common case —
    most screens are not showing a dialog or a panel.
    """
    import numpy as np

    a = np.asarray(frame.convert("RGB")).astype(float)
    h, w, _ = a.shape
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    Bs = np.maximum(B, 1.0)
    brown = ((R / Bs > _BAR_R_OVER_B[0]) & (R / Bs < _BAR_R_OVER_B[1])
             & (G / Bs > _BAR_G_OVER_B[0]) & (G / Bs < _BAR_G_OVER_B[1])
             & (R > _BAR_MIN_R) & (R < _BAR_MAX_R) & (R > G) & (G > B))
    lum = 0.2126 * R + 0.7152 * G + 0.0722 * B

    wide_enough = brown.sum(axis=1) > _BAR_MIN_WIDTH_FRAC * w
    strips: List[TitleBarBand] = []
    y = 0
    while y < h:
        if not wide_enough[y]:
            y += 1
            continue
        y0 = y
        while y < h and wide_enough[y]:
            y += 1
        cols = np.where(brown[y0:y].sum(axis=0) > 0.5 * (y - y0))[0]
        if cols.size < _BAR_MIN_WIDTH_FRAC * w:
            continue
        for x1, x2 in _same_depth_spans(cols, lum[y0:y], brown[y0:y]):
            if x2 - x1 < _BAR_MIN_WIDTH_FRAC * w:
                continue
            paint = lum[y0:y, x1:x2][brown[y0:y, x1:x2]]
            if paint.size == 0 or float(paint.std()) > _BAR_MAX_STD:
                continue
            strips.append(TitleBarBand(bbox=(x1, y0, x2, y),
                                       luminance=float(np.median(paint)),
                                       flatness=float(paint.std())))
    bars = [b for b in _join_strips(strips)
            if _BAR_MIN_H <= b.bbox[3] - b.bbox[1] <= _BAR_MAX_H]
    bars.sort(key=lambda b: -b.luminance)
    return bars


# The front card's BODY is bright, and the scrim makes "bright" relative rather than
# absolute: measured against a front bar at 50.5, its own body reads 235 (x4.7) while the
# card behind it reads 105-120 (x2.1-2.4). Three times the bar sits cleanly between them and
# needs no constant of its own — if the game ever re-grades its palette, the bar moves with
# the body and the ratio holds.
_BODY_OVER_BAR = 3.0


def card_from_bar(frame, bar: TitleBarBand) -> Optional[Tuple[int, int, int, int]]:
    """The full card under `bar` — the bar itself plus the bright body beneath it.

    This is what replaces "every element in a vertical band". The band had no bottom, so it
    ran from a dialog's title straight through the panel behind it to the footer at the
    bottom of the screen — 932px on the San Village frame, which then tripped the very height
    guard meant to reject side panels. The card is 566px, and it is the dialog.
    """
    import numpy as np
    from scipy import ndimage

    a = np.asarray(frame.convert("RGB")).astype(float)
    lum = 0.2126 * a[:, :, 0] + 0.7152 * a[:, :, 1] + 0.0722 * a[:, :, 2]
    bx1, by1, bx2, by2 = bar.bbox

    body = lum > bar.luminance * _BODY_OVER_BAR
    body[:by2, :] = False                       # the card is BELOW its own bar
    labelled, n = ndimage.label(body)
    if not n:
        return None
    # The card is the biggest bright thing whose columns overlap the bar's.
    best, best_size = None, 0
    for sl, idx in zip(ndimage.find_objects(labelled), range(1, n + 1)):
        if sl is None:
            continue
        y1, y2 = sl[0].start, sl[0].stop
        x1, x2 = sl[1].start, sl[1].stop
        if x2 < bx1 or x1 > bx2:
            continue                            # a bright thing somewhere else entirely
        size = int((labelled[sl] == idx).sum())
        if size > best_size:
            best, best_size = (x1, y1, x2, y2), size
    if best is None:
        return None
    return (min(bx1, best[0]), by1, max(bx2, best[2]), best[3])


# ── Data shapes ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class TitleBar:
    bbox:       Tuple[int, int, int, int]
    text:       Optional[str]


@dataclass(frozen=True)
class DialogAction:
    label:      str
    bbox:       Tuple[int, int, int, int]
    is_positive: bool = False


DialogKind = str   # "informational"|"confirmation"|"system"|"reward"|"quest_offer"
                   # |"overflow"|"discard_notice"|"unknown"


@dataclass(frozen=True)
class DialogModel:
    """Bounded card with dark title bar.

    A Dialog is STRICTLY defined as: title bar + body + optional X
    close button + optional action buttons (Confirm/Cancel/OK/etc.).
    Action buttons are NOT mandatory — informational dialogs have
    only an X close.

    NPC overlays (transient post-transaction NPC speech in buildings)
    are NOT dialogs and live in vision.region_detectors.building_npc_overlay.
    """
    bbox:           Tuple[int, int, int, int]
    title_bar:      Optional[TitleBar] = None
    close_button:   Optional[Tuple[int, int, int, int]] = None
    body_text:      Tuple[str, ...] = ()
    actions:        Tuple[DialogAction, ...] = ()
    anchors_fired:  Tuple[str, ...] = ()
    # EVERY label inside the card, not only the ones that matched a known verb.
    # `actions` is what the word list recognised; a dialog's real repertoire is wider —
    # `Min`, `Max`, a `1/3,709` quantity field — and a prompt built from `actions` alone
    # cannot describe what this card can do. Live 2026-10-10 that gap is what left 3,709
    # Box of Nutmeg unsold: the model saw `Cancel` and nothing else.
    contents:       Tuple[Tuple[str, Tuple[int, int, int, int]], ...] = ()

    def kind(self) -> DialogKind:
        """Classify by which fields are populated.

        Priority: quest_offer → confirmation → reward → system →
        informational → unknown.
        """
        action_labels = {a.label.strip().lower() for a in self.actions}

        # STRUCTURE BEFORE BUTTON WORDS. A button is the WEAKEST evidence a card carries, and
        # `Receive` is overloaded: it claims a prize on a reward card and ACCEPTS GOODS on the
        # overflow card, where accepting is the branch that discards them.
        #
        # Live 2026-09-12 at Hutu Village, and it ended the mission. An "Insufficient Empty
        # Space" card — 147 units pending, hold at 4,952/4,952 — matched `receive` below and
        # came back `reward`; `game_rules` then refused to answer a reward whose only option
        # is Receive, which was RIGHT, and the run failed with "a reward dialog nobody will
        # answer". The title and the body both say plainly what the card is. Nothing read them.
        #
        # It had never bitten because `kind()` is only consulted when NOBODY owns the dialog.
        # At San on 2026-09-10 the same card was claimed by `VillageActivity`, which used this
        # very detector and dumped Water and Food. The label was wrong that day too.
        #
        # The same wording-vs-structure lesson `village_context` already carries: its
        # OVERFLOW_PROMPT once keyed on "cargo is full" while the game says "Insufficient
        # Empty Space", so its handler was unreachable and 360 units went silently overboard.
        # See `docs/dialogs_understood_not_matched.md` for where this should end up.
        structural = self._structural_kind(action_labels)
        if structural is not None:
            return structural

        if "accept" in action_labels and "decline" in action_labels:
            return "quest_offer"
        if "confirm" in action_labels and "cancel" in action_labels:
            return "confirmation"
        if action_labels & {"claim", "collect", "receive", "continue"}:
            return "reward"
        if action_labels & {"ok", "okay", "yes"} and len(self.actions) == 1:
            return "system"
        if not self.actions and self.close_button is not None:
            return "informational"
        if self.actions:
            return "confirmation"   # fallback when actions don't match priors
        return "unknown"

    def _structural_kind(self, action_labels) -> Optional[DialogKind]:
        """The kinds that are known by what the card CONTAINS, or None.

        Read off the body text, which is where a card says what it is. Never raises: a
        classifier that cannot answer must fall through to the words, not break the tick.
        """
        try:
            from vision.region_detectors.overflow_cards import (is_discard_notice,
                                                                is_overflow_card)
            text = " | ".join(list(self.body_text) + sorted(action_labels))
            # THE NOTICE FIRST — it opens OVER the overflow card, so both sets of furniture
            # are on screen at once and the innermost is the live one.
            if is_discard_notice(text):
                return "discard_notice"
            if is_overflow_card(text):
                return "overflow"
        except Exception as exc:                   # noqa: BLE001 — a reading, not a decision
            logger.debug(f"[dialog] structural kind unavailable: {exc}")
        return None

    # ── Asking what to do about this card ────────────────────────────────────
    #
    # THE GOAL IS UNBLOCKING, NEVER DISMISSING (user, 2026-10-10: *"the goal of dialog should
    # always be unblocking rather than dismissing. Dialog shows when the bot is trying to do
    # a task, the goal is to finish the task"*). Dismissing is ONE way to unblock — right for
    # a daily-news notice, wrong for a card holding a 1.29-billion-ducat staged sale.
    #
    # ONE TEMPLATE, NEVER TWEAKED PER DIALOG. The bot has been carrying a program per card,
    # each written only after a run died on it. A notice answers `["OK"]`; the Trade Goods
    # Info card answers `["Max", "Load"]`. Same question, same schema, different length of
    # answer — which is what makes one template enough.
    #
    # Four slots vary; the idioms are a CONSTANT, and they are the only part a general model
    # cannot infer from the picture.
    #
    # CONTAINED, NOT MAXIMAL. Filled in for the Trade Goods Info card this is ~3.3k chars and
    # gets the right answer. The 26,441-char KB dump of 2026-10-06 returned
    # `scene_type: harbor` for a screen it was looking straight at. Containment is not a cost
    # saving, it is what makes the answer correct.

    UI_IDIOMS = (
        "  - A GOLD/YELLOW filled button is the commit. Grey/white ones are secondary or cancel.\n"
        "  - An X in a corner dismisses without committing.\n"
        "  - `Min` / `Max` / `-` / `+` around a field like `1/3,709` is a QUANTITY SETTER:\n"
        "    the field shows <staged>/<available>, and `Max` stages everything available.\n"
        "  - Tapping the field itself opens a numeric keypad.\n"
        "  - Android Back is NOT available: it kills the game.\n"
    )

    ANSWER_SCHEMA = (
        '{\n'
        '  "says": "one or two sentences: what this dialog is telling the player",\n'
        '  "controls": [{"name": "<exact label as listed>", "role": "what tapping it does"}],\n'
        '  "to_achieve": ["<control name>", "..."],\n'
        '  "costs": "what committing spends, or \'none\'",\n'
        '  "confidence": "high | medium | low"\n'
        '}'
    )

    def consult_prompt(self, where: str, goal: str) -> str:
        """The standard question: given where I am and what I am doing, how do I proceed?

        `where` is the screen in words ("the Sell sub-menu at the port of London") and `goal`
        is the one-line intent. Both come from the caller, which is the only thing that knows
        them — the model supplies the card.
        """
        title = (self.title_bar.text if self.title_bar and self.title_bar.text else "(untitled)")
        body = "\n".join(f"    {line}" for line in self.body_text) or "    (no body text)"
        listed = "\n".join(
            f"  {lab!r} at ({b[0]},{b[1]})-({b[2]},{b[3]})" for lab, b in self.contents
        ) or "  (nothing parsed inside the card)"
        return (
            'A bot is playing "Uncharted Waters Origin", an Age of Sail trading game. A dialog\n'
            "is open and the bot has no rule for it. Tell it what the dialog does and which of\n"
            "ITS OWN controls to use to CARRY ON WITH THE TASK — dismissing is only right when\n"
            "nothing else moves the task forward.\n"
            "\nWHERE THE BOT IS\n"
            f"  {where}\n"
            "\nWHAT IT IS TRYING TO DO\n"
            f"  {goal}\n"
            "\nTHIS GAME'S CONTROL IDIOMS (you cannot infer these from the picture)\n"
            f"{self.UI_IDIOMS}"
            f"\nTHE DIALOG — title: {title!r}\n"
            "  body:\n"
            f"{body}\n"
            "  controls and text inside the card:\n"
            f"{listed}\n"
            "\nAn image of the dialog is attached.\n"
            "\nReturn ONLY JSON:\n"
            f"{self.ANSWER_SCHEMA}\n"
            "\nRules:\n"
            "- `to_achieve` is the ORDERED list of controls that accomplishes WHAT IT IS TRYING\n"
            "  TO DO. It may be a single dismissal, or several steps.\n"
            "- Use the EXACT labels listed above. Never give coordinates; the bot finds them.\n"
            "- If a quantity must be set before committing, the setter comes FIRST.\n"
            "- If the task cannot be advanced from this dialog, return an empty `to_achieve`\n"
            "  and say why in `says`.\n"
        )

    def dismiss_action(self) -> str:
        """Recommended action to clear this dialog when the goal is to continue.

        Returns one of: 'tap_close', 'tap_ok', 'tap_claim',
        'caller_decides' (confirmation / quest_offer).
        """
        k = self.kind()
        if k == "informational":           return "tap_close"
        if k == "system":                  return "tap_ok"
        if k == "reward":                  return "tap_claim"
        # NOBODY DISMISSES AN OVERFLOW CARD GENERICALLY. Its button accepts goods and discards
        # whatever will not fit, so only the activity that knows what is expendable may press
        # it — `VillageActivity._on_overflow` frees space first, protecting materials a
        # further round can still use.
        if k in ("overflow", "discard_notice"):
            return "caller_decides"
        if k in ("confirmation", "quest_offer"):
            return "caller_decides"
        return "unknown"


# ── Detection ───────────────────────────────────────────────────────


def detect_dialog(
    elements:     Sequence[DetectedElement],
    frame_width:  int,
    frame_height: int,
    frame=None,
) -> Optional[DialogModel]:
    """Return a DialogModel when a bounded card overlay is detected.

    Strategy:
      1. Identify the central element cluster (excluding screen-edge
         chrome rows).
      2. Look for the three anchor signals inside the cluster.
      3. If ≥ 1 anchor fires, build the DialogModel.

    Phase-1 thresholds are tuned conservatively; the spotcheck script
    measures fire rate against labelled frames and we iterate.
    """
    fw, fh = frame_width, frame_height

    # THE CARD FIRST, WHEN WE HAVE PIXELS (user, 2026-09-03). With a frame we can ask the
    # screen where the dialog actually is, instead of inferring it from where elements happen
    # to sit. `_card_cluster` returns the elements INSIDE the frontmost card; everything
    # below then proceeds unchanged on a set that contains only this dialog's own widgets.
    #
    # This is what fixes the stacked case. Before it, hunting the anchors across the whole
    # frame took a side panel's close-X (2173,336) over the dialog's own (1616,238), and
    # counted the panel's `Receive` button as one of the dialog's actions — then the
    # full-height cluster tripped the side-panel height guard and a plainly-visible modal was
    # reported CLEAN on every frame for two minutes.
    card_bbox, every = None, elements
    if frame is not None:
        try:
            card_bbox, elements = _card_cluster(frame, elements)
        except Exception:                        # noqa: BLE001 — pixels are a bonus, never required
            card_bbox = None

    # Exclude top-and-bottom chrome strips (status bars, system chrome).
    top_chrome_y = int(0.06 * fh)
    bottom_chrome_y = int(0.97 * fh)
    candidates = [
        e for e in elements
        if top_chrome_y < e.cy < bottom_chrome_y
    ]
    if len(candidates) < 4:
        return None

    # Anchor 1 — X close icon: small icon in upper-half, isolated to its
    # right (no element with cx > this icon's cx + ~150 px on the same
    # band).
    close_btn = _find_x_close(candidates, fw, fh)

    # Anchor 2 — action verb buttons in the centre band.
    action_btns = _find_action_buttons(candidates, fw, fh, frame)
    # The haggle's answers stand BESIDE its card. Lit ones are the dialog's, dimmed ones the page's.
    beside = [] if action_btns or card_bbox is None else _lit_buttons(every, fw, fh, frame)
    action_btns = action_btns or beside

    fired = []
    if close_btn:     fired.append("close")
    if action_btns:   fired.append("actions")
    if not fired and card_bbox is not None:
        # A LIT CARD OVER A DARKENED SCREEN IS A DIALOG, whether or not a button on it was read: the
        # number keypad's X is sometimes missed, and its keys are pictures.
        from actions.ui import chrome_is_dimmed
        if chrome_is_dimmed(frame):
            fired.append("card")
    if not fired:
        return None

    # A DIALOG DIMS WHAT IT COVERS, AND A LIT SCREEN HAS NO DIALOG ON IT (user, 2026-09-07:
    # "there is no dialog, dialog needs to dim the area outside of it").
    #
    # The anchors above say "something here looks like a dialog's furniture"; they cannot say
    # a dialog is present, because ordinary screens carry furniture too. This detector fired
    # on ONE anchor and that anchor was a misread: live 2026-09-07 at Samarai, on the plain
    # Purchase grid (frame 49 of trace_barter_cmd_2026-09-07T23-05-09), OmniParser labelled
    # Palm Oil's gold `110%` price-index chip as an action called `Ok`, and this returned a
    # dialog spanning (356,121)-(2240,1039) — nearly the whole screen, with no title bar.
    #
    # Everything downstream then trusted it. The obstruction classifier reported
    # `kind='dialog'`, which let a learned interruptor's broad keywords match the PAGE'S OWN
    # words (they were "inside the dialog" because the dialog was the screen), and its
    # dismissal tapped the `Ok` — the 110% chip — which staged 816 Palm Oil in bulk and bought
    # them for 165,648 ducats. Nothing had chosen Palm Oil.
    #
    # `chrome_is_dimmed` is the canonical measure and needs no baseline: it reads the SCREEN'S
    # OWN TITLE glyphs, which are bright when lit and dim under a scrim (the game's
    # FLAG_DIM_BEHIND ×1.98 — see docs/dialogs_are_windows.md). Measured over six frames:
    # the three plain Purchase pages and the Village Info PANEL read False; the cart-confirm
    # and overflow cards read True.
    #
    # ONLY A DEFINITE `False` REJECTS. `None` means the title could not be measured, and the
    # rule that function states is that "could not tell" must never be read as "nothing in the
    # way" — so an unmeasurable screen keeps the anchors' verdict.
    if frame is not None:
        try:
            from actions.ui import chrome_is_dimmed
            if chrome_is_dimmed(frame) is False:
                return None
        except Exception as exc:              # noqa: BLE001 — unmeasurable is not "lit"
            logger.debug(f"[dialog] could not measure the scrim: {exc}")

    # Build the cluster bbox.  Anchors tell us the dialog exists; the
    # dialog's body / title extend WELL beyond the anchor bbox (the
    # title bar is at the top, the body in the middle, the action
    # buttons at the bottom).  So we use the anchor centroid to define
    # a horizontal band, and accept the entire usable vertical range.
    # ANCHORS MUST BELONG TO THE SAME DIALOG. `_find_x_close` returns the RIGHTMOST close-X
    # on the frame, which is often a side panel's rather than this dialog's. Averaging it
    # with the action row drags the band across unrelated UI, the cluster swallows the panel,
    # and the "is this an info panel?" height guard below then rejects a real dialog.
    #
    # Live 2026-08-23, the departure Notice on the world map: Ok@1306 / Cancel@1091 with the
    # Village Info panel's X at (2180,118). The mixed centroid was cx=1535, the band became
    # (575,2400), the cluster spanned (826,113)-(2237,1044) — height 931 > 864 — and a modal
    # dialog was reported as `kind=none`. The bot proceeded as though nothing blocked it.
    #
    # The action row is the reliable anchor: it is unambiguous, it belongs to the dialog by
    # construction, and it sits inside the dialog's width. Use the close-X only when there is
    # no action row, and only then as a last resort.
    if action_btns:
        anchor_pts = [a.bbox for a in action_btns]
        band_half_w = int(0.20 * fw)     # tight: a dialog is not much wider than its buttons
    elif close_btn is None:
        anchor_pts = [card_bbox]
        band_half_w = int(0.40 * fw)
    else:
        anchor_pts = [close_btn]
        band_half_w = int(0.40 * fw)

    anchor_cx = sum((b[0] + b[2]) / 2 for b in anchor_pts) / len(anchor_pts)
    rx1 = max(0,  int(anchor_cx - band_half_w))
    rx2 = min(fw, int(anchor_cx + band_half_w))

    cluster = candidates if beside else [
        e for e in candidates
        if rx1 <= e.cx <= rx2
    ]
    if len(cluster) < 3:
        return None

    bbox = card_bbox or (
        min(e.x1 for e in cluster),
        min(e.y1 for e in cluster),
        max(e.x2 for e in cluster),
        max(e.y2 for e in cluster),
    )

    # Geometric guards — distinguish a blocking modal dialog from an
    # information side panel (city info, nearby-ports list, fleet
    # sidebar, etc.).  A real modal:
    #   - is horizontally centred (bbox cx within central band)
    #   - is bounded vertically (does not span full screen height)
    #   - does not hug a screen edge
    # An info panel violates each of these — it sits flush against an
    # edge, runs nearly full height, and its centroid is past the
    # centred band.  Origin: 2026-05-23 Berber sail, world-map nearby-
    # ports panel at bbox=(1921, 123, 2399, 1028) was matched as a
    # dialog via a close-X icon in the panel header; the bot tried to
    # dismiss it, losing navigation context.
    bbox_w = bbox[2] - bbox[0]
    bbox_h = bbox[3] - bbox[1]
    bbox_cx = (bbox[0] + bbox[2]) / 2
    # THE HEIGHT GUARD WAS FOR A CONTAMINATED CLUSTER, NOT FOR A CARD. It was written when
    # the "cluster" was a full-height vertical STRIPE that swallowed whatever shared its
    # columns, so height stood in for "this is not really one widget". Now that the card is
    # segmented off its own title bar, height means what it says — and real dialogs are tall.
    #
    # Live 2026-09-04: a `Gear Info` modal measured 880px against this 864px limit and was
    # reported CLEAN, so nothing could close a dialog the bot had just opened, and the run
    # died. ff60c83's own commit message predicted exactly this ("it would be rejecting
    # genuinely tall dialogs") and deferred it; the deferral cost the mission.
    #
    # The guard's original case is covered twice over WITHOUT it. The 2026-05-23 world-map
    # nearby-ports panel sat at (1921,123)-(2399,1028): centre x=2160 (0.90 fw) fails the
    # centring test below, and left edge 1921 > 0.70 fw fails the edge test. Those two are
    # what actually distinguish a side panel from a modal — a panel HUGS AN EDGE, a modal is
    # centred and inset. Height never separated them; it only happened to correlate.
    #
    # SO THE LIMIT DEPENDS ON HOW THE BBOX WAS DERIVED, which the frameless path proves:
    # without pixels the cluster is still that full-height stripe — 932px on the very frame
    # this fix was built from — and there the guard is doing real work. Segmented from the
    # card, 0.92 leaves room for a genuinely tall dialog; inferred from elements, 0.80 keeps
    # the contaminated cluster out.
    if bbox_h > (0.92 if card_bbox else 0.80) * fh:
        return None
    if not (0.30 * fw <= bbox_cx <= 0.70 * fw):
        return None
    if bbox[0] > 0.70 * fw or bbox[2] < 0.30 * fw:
        return None

    # Title bar — the topmost text element of substantial width.
    title_bar = _find_title_bar(cluster, bbox)

    # Body text — text elements between title and actions/footer.
    body_y_lo = (title_bar.bbox[3] + 8) if title_bar else bbox[1]
    body_y_hi = (min(a.bbox[1] for a in action_btns) - 8
                 if action_btns else bbox[3])
    body_text = tuple(
        e.label.strip()
        for e in cluster
        if e.element_type == "text"
        and body_y_lo <= e.cy <= body_y_hi
        and len(e.label.strip()) > 1
    )

    # SCOPED TO THE CARD, NOT TO THE CLUSTER. `cluster` is an x-band around the detected
    # action buttons — half-width 0.20*fw — used to FIND the card. It is the wrong scope for
    # listing what the card holds: on the Trade Goods Info dialog the only recognised action
    # was `Cancel` (cx 1091), so the band came out [611,1571] and `Max` at cx 1684 fell
    # outside it. `Max` is the control the task needs, and a prompt that cannot name it
    # cannot be answered. (Recognising `Load` as well would have moved the band to
    # [722,1682] — still short by two pixels. The band is not the fix; the bbox is.)
    contents = tuple(
        (e.label.strip(), (int(e.x1), int(e.y1), int(e.x2), int(e.y2)))
        for e in candidates
        if (e.label or "").strip() and (e.label or "").strip().lower() != "icon"
        and bbox[0] <= e.cx <= bbox[2] and bbox[1] <= e.cy <= bbox[3]
    )

    return DialogModel(
        bbox=bbox,
        title_bar=title_bar,
        close_button=close_btn,
        body_text=body_text,
        actions=tuple(action_btns),
        anchors_fired=tuple(fired),
        contents=contents,
    )



def _card_cluster(frame, elements: Sequence[DetectedElement]):
    """(card bbox, the elements inside it) for the frontmost dialog card.

    Falls back to (None, elements) whenever the screen does not offer a card, so a caller
    that hands us a frame is never worse off than one that does not.
    """
    # What is darkened is not active (user, 2026-12-28): a dimmed bar is the page behind the dialog.
    bars = [b for b in find_title_bars(frame) if b.luminance >= _BAR_LIT]
    if not bars:
        return None, elements
    card = card_from_bar(frame, bars[0])
    if card is None:
        return None, elements
    x1, y1, x2, y2 = card
    inside = [e for e in elements if x1 <= e.cx <= x2 and y1 <= e.cy <= y2]
    if len(inside) < 3:
        return None, elements          # a card we cannot populate is not evidence
    return card, inside

# ── Anchor detectors ────────────────────────────────────────────────


def _find_x_close(
    elements: Sequence[DetectedElement], fw: int, fh: int,
) -> Optional[Tuple[int, int, int, int]]:
    """An X close icon is small, in the upper half (but below chrome),
    and has no element-cluster to its right within ~10% of frame width.
    """
    min_y = int(0.08 * fh)
    max_y = int(0.55 * fh)
    candidates = [
        e for e in elements
        if e.element_type == "icon"
        and min_y < e.cy < max_y
        and 25 <= e.width  <= 100
        and 25 <= e.height <= 100
        and e.cx > 0.40 * fw
    ]
    if not candidates:
        return None

    # Prefer rightmost candidate with empty space to its right.
    candidates.sort(key=lambda e: -e.cx)
    for cand in candidates:
        gap_band_top = cand.cy - 60
        gap_band_bot = cand.cy + 60
        right_of = [
            o for o in elements
            if o is not cand
            and o.cx > cand.cx + 50
            and gap_band_top <= o.cy <= gap_band_bot
        ]
        if not right_of:
            return (cand.x1, cand.y1, cand.x2, cand.y2)
    return None


# Tallest a dialog action button may be, as a fraction of frame height. Measured: `No`
# 43px, `Ok` 73px on a 1080-tall frame (4% and 7%). 12% is loose enough to ride a
# re-layout and tight enough to reject a 314px parse artefact.
_MAX_ACTION_H = 0.12


def _find_action_buttons(
    elements: Sequence[DetectedElement], fw: int, fh: int, frame=None,
) -> List[DialogAction]:
    """Action-verb buttons in the centre band, lower half.

    Accepts BOTH `button`-typed and `text`-typed elements.  OmniParser
    types elements with visual fills/borders/rounded-corner backgrounds
    as `button` and everything else as `text`.  Material-Design-style
    action buttons (colored text on a transparent background, common in
    Android system dialogs and modern app chrome) lack those visual
    cues, so OmniParser types them as `text` — but they ARE buttons by
    behaviour.  Same pattern affects iOS-style nav-bar buttons, inline
    card links ("See more"), and tab-bar text controls.

    The action-verb whitelist (`ok`, `cancel`, `confirm`, `claim`, …)
    is specific enough that a text element matching it in the
    bottom-centre of the screen is overwhelmingly likely to be a real
    action element.  DO NOT tighten this back to `button` only — that
    will reintroduce the Android system-dialog miss.

    Centre band widened to 0.20..0.80 horizontally so right-aligned
    Android OK buttons (cx ~ 1855 on a 2400-wide frame, which is 77%)
    aren't excluded.
    """
    out: List[DialogAction] = []
    for e in elements:
        if e.element_type not in ("button", "text"):
            continue
        label = e.label.strip().lower()
        if label not in _DIALOG_ACTION_VERBS:
            continue
        if not (0.20 * fw <= e.cx <= 0.80 * fw):
            continue
        if not (0.45 * fh <= e.cy <= 0.95 * fh):
            continue
        # A BOX BIGGER THAN ITS THING IS NOT THE THING. A caller taps an action at its
        # CENTRE, so an oversized box does not merely describe the button loosely — it aims
        # somewhere the button is not.
        #
        # Live 2026-09-06 at Tripoli. OmniParser returned the negotiation card's `No` as a
        # 725x314 `button` spanning (1488,367)-(2213,681); the real control is the 63x43 text
        # at (1771,617)-(1834,660). `game_rules` chose 'No' correctly, the dispatcher tapped
        # the big box's centre (1850,524) — about 110px above the button — three times, and
        # the leg failed with "a confirmation dialog will not close". The very next frame
        # parsed the same card correctly, so this is parse noise, not a layout.
        #
        # Measured buttons: `No` 63x43, a Result card's `Ok` 217x73. Nothing legitimate comes
        # close to 130px tall, and rejecting the bad box is what lets the card reach a reader
        # that CAN place it — `market._on_negotiation` finds this same 'No' by OCR at
        # (1803,639).
        if (e.y2 - e.y1) > _MAX_ACTION_H * fh:
            continue
        out.append(DialogAction(
            label=e.label.strip(),
            bbox=(e.x1, e.y1, e.x2, e.y2),
            is_positive=label in {
                "confirm", "ok", "okay", "yes", "claim", "collect",
                "continue", "accept", "depart", "depart now", "set sail",
                "open", "receive", "purchase", "sell", "buy", "recruit",
            },
        ))
    if out:
        return out
    # NO READABLE VERB — LOOK FOR THE GOLD PILL INSTEAD.
    #
    # This game marks its positive control by COLOUR, not by wording (CLAUDE.md: "a POSITIVE
    # button is identified by its yellow/gold background"), and OmniParser does not always
    # give that control a word. On a purchase Result card it comes back as a bare `icon`:
    #
    #     'Result' … 'Total Amount' 275,175 … 'Balance' 68,606,484,238
    #     icon (1092,676)-(1309,749)          <- 217x73, gold, bottom centre: the OK
    #
    # so the verb loop above found nothing, the dialog reported `actions=[]`, and every layer
    # downstream concluded the card had no button to press. `tap_one_positive` found nothing
    # five times running at Barcelona on 2026-09-06 and the run stalled. The X in the corner
    # was closing these cards instead — a dismissal standing in for a completion, which is
    # backwards (user: "using the Ok button would be the preferred method for all the
    # confirmation dialogs", and *Back / Home = Cancel, not progress*).
    #
    # The test is the CANONICAL one, not a new one: `looks_like_commit_button` — a wide pill
    # with enough gold — which already accepts this button (217x73, aspect 2.97, yellow 0.324
    # against a 0.25 floor). Same reasoning as `keypad.py`: recognise the control by what it
    # IS when the caption is missing.
    gold = _find_gold_action(elements, frame, fw, fh)
    return [gold] if gold is not None else []


def _lit_buttons(elements, fw: int, fh: int, frame) -> List[DialogAction]:
    """The worded action buttons on `frame` that no scrim darkens."""
    import numpy as np
    lum = np.asarray(frame.convert("L"))
    return [b for b in _find_action_buttons(elements, fw, fh)
            if np.median(lum[int(b.bbox[1]):int(b.bbox[3]), int(b.bbox[0]):int(b.bbox[2])]) >= _BUTTON_LIT]


def _find_gold_action(elements, frame, fw: int, fh: int) -> Optional[DialogAction]:
    """The positive control, by colour, when it carries no readable word.

    NEVER a red-gem button. Those spend real money, and `commit_button.cost_currency` is the
    same reading `brain/action_executor.py` gates on — a control this function cannot price
    is not offered as an option at all.
    """
    if frame is None:
        return None
    try:
        import numpy as _np

        from vision.region_detectors.commit_button import (cost_currency,
                                                           looks_like_commit_button,
                                                           yellow_fraction)
        arr = _np.asarray(frame.convert("RGB"))
    except Exception:                       # noqa: BLE001 — a poorer read, not a broken one
        return None
    best = None
    for e in elements:
        if not (0.20 * fw <= e.cx <= 0.80 * fw and 0.45 * fh <= e.cy <= 0.95 * fh):
            continue
        x1, y1, x2, y2 = int(e.x1), int(e.y1), int(e.x2), int(e.y2)
        w, h = x2 - x1, y2 - y1
        if w <= 0 or h <= 0:
            continue
        try:
            frac = yellow_fraction(arr, x1, y1, x2, y2)
            if not looks_like_commit_button(w, h, frac):
                continue
            if cost_currency(arr, x1, y1, x2, y2) == "red_gem":
                continue
        except Exception:                   # noqa: BLE001
            continue
        if best is None or frac > best[0]:
            best = (frac, DialogAction(label="Ok", bbox=(x1, y1, x2, y2), is_positive=True))
    return best[1] if best else None


def _find_title_bar(
    cluster: Sequence[DetectedElement],
    cluster_bbox: Tuple[int, int, int, int],
) -> Optional[TitleBar]:
    """Topmost wide text element of the cluster."""
    cb_x1, cb_y1, cb_x2, _ = cluster_bbox
    cb_width = cb_x2 - cb_x1
    top_band_y = cb_y1 + int(0.20 * (cluster_bbox[3] - cb_y1))
    candidates = [
        e for e in cluster
        if e.element_type in ("text", "button")
        and e.cy <= top_band_y
        and e.width >= 0.20 * cb_width
    ]
    if not candidates:
        return None
    top = min(candidates, key=lambda e: e.y1)
    return TitleBar(
        bbox=(top.x1, top.y1, top.x2, top.y2),
        text=top.label.strip() or None,
    )
