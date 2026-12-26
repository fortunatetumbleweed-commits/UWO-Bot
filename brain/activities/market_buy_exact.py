"""The last purchase of a material: type what is still needed instead of taking the shelf.

A bulk tap loads the whole shelf, and a trim afterwards sold the excess back. Live 2026-12-24 at
Lübeck, 323 Flour were still needed and 486 were bought; selling back the 163 was a leg of its own
and took three minutes (user: "it could just buy what is needed at the last round").

So when the shelf holds MORE than is still needed, the good is loaded by its card, one move a step:
Put In Bulk off, tap the tile, tap the amount, type it and Load. The purchase that follows is the
ordinary one: the price commits it and the confirm card credits it.

Whatever goes wrong here gives the good up to the bulk tap, which costs a trim and nothing else.
"""
from __future__ import annotations

from typing import Mapping, Optional, Sequence

from loguru import logger

_MAX_BULK_TAPS = 3
_MAX_TILE_TAPS = 2
_MAX_PRICE_LOOKS = 3


def amounts_under_the_shelf(state, orders: Mapping, goods: Mapping,
                            buyable: Sequence[str]) -> dict:
    """{material: amount still needed}, for those whose shelf holds more than that."""
    from actions.buy_materials import material_states
    if state.ledger is None:
        return {}
    rows = material_states(state.ledger, dict(orders))
    out = {}
    for m in buyable:
        if m.lower() in state.exact_refused:
            continue
        shelf = getattr(goods.get(m.lower()), "available_qty", None)
        row = rows.get(m) or {}
        needed = int(row.get("want") or 0) - int(row.get("have") or 0)
        if shelf is not None and 0 < needed < int(shelf):
            out[m] = needed
    return out


def give_up(state, why: str) -> None:
    """This good goes back to the bulk tap for the rest of the visit."""
    logger.warning(f"[market] not buying an exact amount of {state.exact_good}: {why}")
    state.exact_refused.add(str(state.exact_good).lower())
    state.exact_bulk_off = False              # the bulk tap turns the box on for itself
    clear(state)


def clear(state) -> None:
    state.exact_good = state.exact_qty = None
    state.exact_loaded = False


def loaded_but_unpriced(state, moved: bool) -> Optional[dict]:
    """After Load: the shelf went down, so the amount IS in the cart, and no price could be read.

    Tapping the tile again would load it twice. Look again, a few times, then say so.
    """
    if not (state.exact_loaded and moved):
        return None
    if state.repeated("exact price", _MAX_PRICE_LOOKS):
        return {"do": "blocked", "why": f"{state.exact_qty} {state.exact_good} is in the cart and "
                                        "its price cannot be read"}
    return {"do": "waited", "why": "the cart is loaded and its price did not read"}


def on_purchase_page(state, material: str, amount: int, tile, *, frame, tap_fn, signature,
                     set_bulk_fn) -> dict:
    """Put In Bulk off, or the tile tapped to open the good's card."""
    from actions.market_actions import _is_bulk_mode_on

    state.exact_good, state.exact_qty, state.exact_loaded = material, int(amount), False
    if _is_bulk_mode_on(frame):
        if state.repeated("exact bulk off", _MAX_BULK_TAPS):
            give_up(state, "Put In Bulk would not turn off")
            return {"do": "waited", "why": "Put In Bulk would not turn off"}
        set_bulk_fn(False, frame)
        state.exact_bulk_off = True
        state.did("turned Put In Bulk off")
        return {"do": "waited", "why": f"only {amount} {material} is needed"}
    if tile is None:
        return {"do": "waited", "why": f"no {material} tile to tap this step"}
    if state.repeated(f"exact:{material}", _MAX_TILE_TAPS):
        give_up(state, "its card would not load")
        return {"do": "waited", "why": f"{material}'s card would not load"}
    if state.shelf_before_cart is None:
        state.shelf_before_cart = signature
    logger.info(f"[market] {material}: {amount} still needed, less than the shelf — buying just that")
    tap_fn(*tile)
    state.did("opened a goods card to buy an exact amount", (material, amount))
    return {"do": "opened the goods card"}


def on_goods_info(state, *, frame, tap_fn, omni_fn) -> dict:
    """The good's card is up: tap its amount, which opens the keypad."""
    from actions.sell_goods import _bare_qty_field, _find_qty_field
    from vision.overlay import detect_overlay

    els, box = omni_fn(frame), detect_overlay(frame).bbox
    field = _find_qty_field(els, dialog_bbox=box)
    if field is None and box is not None:
        # Live 2026-12-25 at Bremen `1/505` came back as `505`: 308 Flour were wanted, 505 bought.
        field = _bare_qty_field(els, box, None)
    if field is None or int(field[2]) < int(state.exact_qty):
        give_up(state, "no amount to type on its card" if field is None
                else f"the card offers {field[2]}, not {state.exact_qty}")
        return {"do": "dismiss", "why": "the card will not take the amount"}
    tap_fn(field[0], field[1])
    state.did("opened the keypad", (state.exact_good, state.exact_qty))
    return {"do": "opened the keypad"}


def on_keypad(state, *, frame, capture_fn, tap_fn, type_qty_fn=None) -> dict:
    """The keypad is up: type the amount, which is read back before Enter, then Load."""
    from actions.sail_actions import _find_button

    if type_qty_fn is None:
        from actions.market_actions import type_quantity_on_keypad as type_qty_fn
    if not type_qty_fn(state.exact_qty, capture_fn=capture_fn, tap_fn=tap_fn):
        give_up(state, "the typed amount would not confirm")
        return {"do": "dismiss", "why": "the typed amount would not confirm"}
    # Read on this step's frame: the keypad covers the card's middle and not its buttons.
    load = _find_button(frame, "load")
    if load is None:
        return {"do": "unread", "why": "no Load button on the goods card"}
    tap_fn(*load)
    state.exact_loaded = True
    state.did("loaded the exact amount", (state.exact_good, state.exact_qty))
    return {"do": "loaded the exact amount"}
