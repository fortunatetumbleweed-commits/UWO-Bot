"""The check set for finding things on the screen: true boxes drawn by eye, on 113 full screens.

    python -m tools.element_check_set page      # data/reports/element_check/index.html, to look them over
    python -m tools.element_check_set score     # how OmniParser and the goods-card finder do on it

`data/reference/element_truth.jsonl` holds one screen a line: `n`, `set`, `frame`, `screen` and `boxes`,
each with its `kind`, `box`, and some with a `name` or a `state`.

Sets: `check` (100 screens of held-back runs), `known` (10 with the Almond card and the Specialties bar
that cost money on 2026-09-10) and `supply` (3 of the harbour Supply page). The last two are NOT held
back and are scored apart. Only 6 harbour screens were ever held back, so that row says little.

Kinds: `card` (goods for sale), `tile` (a small picture of a good), `tab`, `button`, `checkbox`,
`dialog` (the front one; what lies behind it is left out). A `panel` could be argued either way: it is
neither a miss nor a false box. `words` marks a tab or button that is bare text, with no edge to measure.
An `arrow` in the table is a button that is only the `>` at the end of a row, which has a box of its own.
Left out: the title row (back, help, chat, home).

A BOX IS RIGHT when each edge is within `TOLERANCE` px of the thing's own visible edge. OmniParser draws
3-10 px outside it as a habit, and that harms nobody. 12 px is a twentieth of a card's height. The stock
number of a card is looked for by its height on the card, and is lost once 48 px are cut off.

OmniParser's boxes are the ones SAVED on the day of each run, so this measures it as it was then.
"""
from __future__ import annotations

import base64
import html
import io
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

from PIL import Image, ImageDraw

from tools.frame_index import HERE, checkouts

TRUTH = HERE / "data" / "reference" / "element_truth.jsonl"
PAGE = HERE / "data" / "reports" / "element_check" / "index.html"
TOLERANCE = 12
SAME = 0.5                  # two boxes are about the same thing when they share this much of their area
TITLE_ROW = 100             # px
TAPPABLE = ("card", "tile", "tab", "button", "checkbox")
COLOURS = {"card": "magenta", "tile": "deepskyblue", "tab": "orange", "button": "red",
           "checkbox": "lime", "dialog": "yellow", "panel": "slateblue"}


class Found(NamedTuple):
    """One box a finder gave: where, and what it called it."""
    box: tuple
    kind: str = ""
    label: str = ""


def truth() -> list[dict]:
    return [json.loads(line) for line in TRUTH.read_text().splitlines()]


def frame_path(frame: str) -> Optional[Path]:
    """Where a recorded frame is on this machine, None when it is not here."""
    return next((r / frame for r in checkouts() if (r / frame).exists()), None)


def _shared(a: Iterable, b: Iterable) -> tuple[float, float]:
    """The area two boxes share, as a part of both together and as a part of `a`."""
    (ax1, ay1, ax2, ay2), (bx1, by1, bx2, by2) = a, b
    both = max(0, min(ax2, bx2) - max(ax1, bx1)) * max(0, min(ay2, by2) - max(ay1, by1))
    area = (ax2 - ax1) * (ay2 - ay1)
    return both / (area + (bx2 - bx1) * (by2 - by1) - both), both / area


def _centre_in(inner: Iterable, outer: Iterable) -> bool:
    (ax1, ay1, ax2, ay2), (bx1, by1, bx2, by2) = inner, outer
    return bx1 <= (ax1 + ax2) / 2 <= bx2 and by1 <= (ay1 + ay2) / 2 <= by2


def verdict(true: dict, found: list[Found]) -> tuple[str, int, Optional[Found]]:
    """What became of a true box: `right`, `cut short`, `too big`, `part only` (a box on some of it, so a
    tap still lands) or `missed`; by how many px, at the worst edge; and the box that was judged."""
    box = true["box"]
    if true.get("words"):       # bare text: a box over most of it, centred on its line
        on = [f for f in found if _shared(box, f.box)[1] >= SAME
              and box[1] <= (f.box[1] + f.box[3]) / 2 <= box[3]]
        return ("right", 0, min(on, key=lambda f: f.box[3] - f.box[1])) if on else ("missed", 0, None)
    best = max(found, key=lambda f: _shared(box, f.box)[0], default=None)
    if best is None or _shared(box, best.box)[0] < SAME:
        inside = [f for f in found if _centre_in(f.box, box)]
        return ("part only", 0, inside[0]) if inside else ("missed", 0, None)
    x1, y1, x2, y2 = best.box
    cut = max(x1 - box[0], y1 - box[1], box[2] - x2, box[3] - y2)
    over = max(box[0] - x1, box[1] - y1, x2 - box[2], y2 - box[3])
    if cut > TOLERANCE:
        return "cut short", round(cut), best
    return ("too big" if over > TOLERANCE else "right"), round(max(cut, over)), best


def false_box(f: Found, boxes: list[dict]) -> Optional[str]:
    """Why a box should not be there, None when it is on something real or cannot be judged."""
    dialog = next((b["box"] for b in boxes if b["kind"] == "dialog"), None)
    if dialog is None and (f.box[1] + f.box[3]) / 2 < TITLE_ROW:
        return None
    real = [b for b in boxes if b["kind"] != "dialog"]
    if dialog and not _centre_in(f.box, dialog) and not any(_centre_in(f.box, b["box"]) for b in real):
        return None                                 # behind the dialog
    if any(_shared(b["box"], f.box)[0] >= SAME or verdict(b, [f])[0] == "right" for b in boxes):
        return None
    if any(b["kind"] == "card" and _centre_in(f.box, b["box"]) for b in real):
        return "inside a card"
    if any(_centre_in(f.box, b["box"]) for b in real):
        return None
    if any(b["kind"] in TAPPABLE and _shared(b["box"], f.box)[1] > 0.9 for b in real):
        return "round something real"
    return "on nothing"


def score(rows: list[dict], found: dict[int, list[Found]], kinds: Iterable[str], buttons_only: bool) -> dict:
    """Verdicts by kind, by screen for buttons, what each found one was called, and the false boxes."""
    out = {"verdicts": {k: Counter() for k in kinds}, "px": {k: {"right": [], "cut short": [], "too big": []} for k in kinds},
           "called": {k: Counter() for k in kinds}, "false": Counter(), "false_on": Counter(), "worst": []}
    for row in rows:
        for b in row["boxes"]:
            kind = "arrow" if b.get("name", "").startswith((">", "->")) else b["kind"]
            if kind not in out["verdicts"]:
                continue
            what, px, f = verdict(b, found[row["n"]])
            out["verdicts"][kind][what] += 1
            if px:
                out["px"][kind][what].append(px)
            if f:
                out["called"][kind][f.kind] += 1
            if b["kind"] == "card" and what != "right":
                out["worst"].append((row["n"], b.get("state"), what, px))
        for f in found[row["n"]]:
            why = false_box(f, row["boxes"]) if f.kind == "button" or not buttons_only else None
            if why:
                out["false"][why] += 1
                out["false_on"][row["screen"].split()[0], why, f.label[:24]] += 1
    return out


def saved_elements(row: dict) -> list[Found]:
    elements = json.loads(_path(row).with_suffix(".json").read_text())["omni"]
    return [Found((e["x1"], e["y1"], e["x2"], e["y2"]), e["element_type"], e["label"]) for e in elements]


def goods_cards(rows: list[dict]) -> tuple[dict[int, list[Found]], list[float]]:
    """What `goods_tiles` finds on each screen, and the seconds each took."""
    from vision.region_detectors.goods_tiles import detect_goods_tiles
    found, seconds = {}, []
    for row in rows:
        image = Image.open(_path(row)).convert("RGB")
        start = time.perf_counter()
        tiles = detect_goods_tiles(image)
        seconds.append(time.perf_counter() - start)
        found[row["n"]] = [Found((t.x1, t.y1, t.x2, t.y2), "card") for t in tiles]
    return found, seconds


def _path(row: dict) -> Path:
    path = frame_path(row["frame"])
    if path is None:
        sys.exit(f"{row['frame']} is not on this machine")
    return path


def _print(name: str, s: dict) -> None:
    order = ("right", "cut short", "too big", "part only", "missed")
    print(f"\n{name}\n  {'':9}{'all':>5}" + "".join(f"{w:>11}" for w in order))
    for kind, c in s["verdicts"].items():
        if c:
            print(f"  {kind:9}{sum(c.values()):5}" + "".join(f"{c[w]:11}" for w in order)
                  + "".join(f"  {w}: {'up to ' if w == 'right' else f'{min(v)}-'}{max(v)} px" for w, v in s["px"][kind].items() if v)
                  + f"  called {dict(s['called'][kind].most_common())}")
    print("  false boxes:", dict(s["false"]))
    for (screen, why, label), n in s["false_on"].most_common(14):
        print(f"    {n:3} {screen:8} {why:21} {label!r}")
    if s["worst"]:
        print("  cards not right (screen, state, verdict, px):", s["worst"])


def _score() -> None:
    rows = truth()
    omni = {r["n"]: saved_elements(r) for r in rows}
    cards, seconds = goods_cards(rows)
    kinds = (*TAPPABLE, "arrow", "dialog")
    for part in ("check", "known", "supply"):
        of = [r for r in rows if r["set"] == part]
        _print(f"OMNIPARSER, {part}: {len(of)} screens", score(of, omni, kinds, True))
        if part == "check":
            for screen in ("market", "village", "dialog", "harbour"):
                some = [r for r in of if r["screen"].startswith(screen)]
                _print(f"  of which {screen}: {len(some)} screens" + (" (too few to say much)" if len(some) < 10 else ""),
                       score(some, omni, kinds, True))
        _print(f"GOODS-CARD FINDER, {part}: {len(of)} screens", score(of, cards, ("card",), False))
    seconds.sort()
    print(f"\nfinder: {seconds[len(seconds) // 2]:.2f} s a screen, {seconds[-1]:.2f} s at worst")


_HEAD = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Element check</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{font:16px system-ui;margin:0;padding:16px 16px 90px;background:#f4f2ee;color:#222}
main{max-width:1200px;margin:auto}img{display:block;width:100%;border-radius:6px}
button{display:block;width:100%;font:inherit;color:inherit;text-align:left;background:#fff;border:3px solid #ddd;border-radius:8px;padding:8px;margin:14px 0}
button[aria-pressed=true]{border-color:#c22;background:#fdeaea}p span{display:inline-block;margin:0 14px 4px 0}
i{display:inline-block;width:14px;height:14px;border:3px solid;margin-right:5px;vertical-align:-3px}
footer{position:fixed;inset:auto 0 0 0;background:#222;color:#fff;padding:14px 16px;overflow-wrap:anywhere}
</style><main><h1>Is every box in the right place?</h1>
<p>Each colour is one kind of thing. Tap a picture where a box is wrong or missing; the bar at the bottom
lists the numbers to send me. Turn the phone sideways to see more.</p><p>"""
_TAIL = """</main><footer id="f">Wrong: none</footer><script>
document.querySelectorAll('button').forEach(b=>b.onclick=()=>{b.setAttribute('aria-pressed',b.getAttribute('aria-pressed')!='true');
document.getElementById('f').textContent='Wrong: '+([...document.querySelectorAll('[aria-pressed=true]')].map(x=>x.dataset.n).join(', ')||'none')})
</script></html>"""


def picture(row: dict, width: int = 1400) -> bytes:
    """The screen with its true boxes drawn on it, as a JPEG."""
    image = Image.open(_path(row)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for b in row["boxes"]:
        draw.rectangle(b["box"], outline=COLOURS[b["kind"]], width=4)
    out = io.BytesIO()
    image.resize((width, image.height * width // image.width), Image.LANCZOS).save(out, "JPEG", quality=72)
    return out.getvalue()


def _page() -> None:
    rows = truth()
    with ThreadPoolExecutor(2) as pool:
        pictures = list(pool.map(picture, rows))
    legend = "".join(f'<span><i style="border-color:{c}"></i>{k}</span>' for k, c in COLOURS.items())
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(_HEAD + legend + "</p>" + "".join(
        f'<button data-n={r["n"]} aria-pressed=false><b>no. {r["n"]}</b> {html.escape(r["screen"])}<img alt="" loading=lazy '
        f'src="data:image/jpeg;base64,{base64.b64encode(p).decode()}"></button>' for r, p in zip(rows, pictures)) + _TAIL)
    print(len(rows), "screens ->", PAGE.relative_to(HERE))


if __name__ == "__main__":
    if sys.argv[1:] == ["page"]:
        _page()
    elif sys.argv[1:] == ["score"]:
        _score()
    else:
        sys.exit(__doc__)
