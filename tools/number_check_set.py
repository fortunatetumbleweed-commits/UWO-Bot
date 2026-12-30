"""The check set for reading numbers: true values read off the picture by eye, on held-back runs.

    python -m tools.number_check_set page     # data/reports/number_check/index.html, to look them over
    python -m tools.number_check_set score    # how the saved whole-frame readings do on it
    python -m tools.number_check_set spoon    # data/reports/number_check/spoon.png, the second set

`data/reference/number_truth.jsonl` holds one number a line: `n` (its number on the page), `frame`,
`box`, `value` (as the game prints it), `kind`, `colour`. The boxes come from the layout of the screen
and not from what the parser found, so a number it never saw is in the set too.

`number_truth_spoon.jsonl` is a set of its own: Silverware, whose spoon handles were read as a 1 (166 as
1,166) and whose real 1 was lost with them (146 as 46), and other goods with something bright beside the
number. It is for TESTING ONLY, though many of its runs are not held back: nothing in it may be trained on.
"""
from __future__ import annotations

import base64
import html
import io
import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, Optional

from PIL import Image, ImageDraw

from tools.frame_index import HERE, checkouts
from utils.digits import GROUPED, to_int

TRUTH = HERE / "data" / "reference" / "number_truth.jsonl"
SPOON = TRUTH.with_name("number_truth_spoon.jsonl")
PAGE = HERE / "data" / "reports" / "number_check" / "index.html"
THUMBNAILS = ("stock", "cargo", "good", "material", "material unit")


def truth(path: Path = TRUTH) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def frame_path(frame: str) -> Optional[Path]:
    """Where a recorded frame is on this machine, None when it is not here."""
    return next((r / frame for r in checkouts() if (r / frame).exists()), None)


def numbers(text: str) -> tuple[int, ...]:
    """Every number in `text`, in order. A share in brackets, `(94%)`, says nothing new and is left out."""
    return tuple(to_int(m) for m in re.findall(GROUPED, re.sub(r"\(\d+%\)?", "", text)))


def verdict(value: str, read: str) -> str:
    """What became of `value` in `read`: right, missing, or the kind of mistake."""
    want, got = numbers(value), numbers(read)
    if not got:
        return "missing"
    if want == got:
        return "right"
    if len(want) != len(got):
        return "part missing" if len(got) < len(want) else "extra number"
    a, b = next((str(x), str(y)) for x, y in zip(want, got) if x != y)
    if len(b) < len(a):
        return "lost first digit" if a.endswith(b) else "lost digit"
    if len(b) > len(a):
        return "added first digit" if b.endswith(a) else "added digit"
    return "wrong digit"


def saved_reading(row: dict, elements: Iterable[dict]) -> str:
    """What the whole-frame parse saved beside the frame has at the number's place: the texts on its
    line, or else the label of the tile or the longer line it is part of. A thumbnail holds one number,
    so what such a label says after its first is not the thumbnail's."""
    x1, y1, x2, y2 = row["box"]
    inside, around = [], []
    for e in elements:
        if not re.search(r"\d", e["label"]):
            continue
        cx, cy = (e["x1"] + e["x2"]) / 2, (e["y1"] + e["y2"]) / 2
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            inside.append((e["x1"], e["label"]))
        elif (min(x2, e["x2"]) - max(x1, e["x1"]) > (x2 - x1) / 3
              and (y1 <= cy <= y2 or e["y1"] <= (y1 + y2) / 2 <= e["y2"])):
            around.append(((e["x2"] - e["x1"]) * (e["y2"] - e["y1"]), e["label"]))
    if inside:
        return " | ".join(label for _x, label in sorted(inside))
    label = min(around)[1] if around else ""
    return re.search(GROUPED, label).group() if label and row["kind"] in THUMBNAILS else label


def score(readings: dict[int, str], rows: list[dict]) -> dict[str, Counter]:
    """Verdicts by kind of number."""
    table: dict[str, Counter] = {}
    for row in rows:
        table.setdefault(row["kind"], Counter())[verdict(row["value"], readings[row["n"]])] += 1
    return table


def _print(table: dict[str, Counter]) -> None:
    for name, kinds in (("THUMBNAILS", THUMBNAILS), ("THE REST", set(table) - set(THUMBNAILS)), ("ALL", table)):
        total = sum((table.get(k, Counter()) for k in kinds), Counter())
        print(f"{name}: {sum(total.values())} numbers, {dict(total.most_common())}")
    for kind, c in table.items():
        print(f"  {kind:15} {sum(c.values()):3}  {dict(c.most_common())}")


def _saved_readings(rows: list[dict]) -> dict[int, str]:
    out = {}
    for row in rows:
        path = frame_path(row["frame"])
        if path is None:
            sys.exit(f"{row['frame']} is not on this machine")
        out[row["n"]] = saved_reading(row, json.loads(path.with_suffix(".json").read_text())["omni"])
    return out


def _crops(rows: list[dict], pad: int = 6) -> dict[int, bytes]:
    """A PNG of each number, a little wider than its box. Each frame is opened once."""
    by_frame: dict[str, list[dict]] = {}
    for row in rows:
        by_frame.setdefault(row["frame"], []).append(row)

    def cut(frame: str) -> list[tuple[int, bytes]]:
        image, out = Image.open(frame_path(frame)).convert("RGB"), []
        for row in by_frame[frame]:
            x1, y1, x2, y2 = row["box"]
            buffer = io.BytesIO()
            image.crop((x1 - pad, y1 - pad, x2 + pad, y2 + pad)).save(buffer, "PNG")
            out.append((row["n"], buffer.getvalue()))
        return out

    with ThreadPoolExecutor(2) as pool:
        return dict(pair for pairs in pool.map(cut, by_frame) for pair in pairs)


_HEAD = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Number check</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{font:16px system-ui;margin:0;padding:16px 16px 90px;background:#f4f2ee;color:#222}
h2{margin:28px 0 10px;font-size:19px}main{max-width:1200px;margin:auto}
.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
button.c{font:inherit;color:inherit;text-align:left;background:#fff;border:2px solid #ddd;border-radius:8px;padding:8px;cursor:pointer}
button.c[aria-pressed=true]{border-color:#c22;background:#fdeaea}
.c img{display:block;width:100%;height:84px;object-fit:contain;object-position:left;background:#333;border-radius:4px}
.c span{display:flex;justify-content:space-between;align-items:baseline;margin-top:6px}
.c b{font-size:24px;overflow-wrap:anywhere}.c i{font-style:normal;color:#666}
footer{position:fixed;inset:auto 0 0 0;background:#222;color:#fff;padding:14px 16px;overflow-wrap:anywhere}
</style><main><h1>Is each number written down right?</h1>
<p>Under each picture is what I read in it. Tap one that is wrong; the bar at the bottom lists the
numbers to send me. Commas do not matter.</p>"""
_TAIL = """</main><footer id="f">Wrong: none</footer><script>
document.querySelectorAll('.c').forEach(b=>b.onclick=()=>{b.setAttribute('aria-pressed',b.getAttribute('aria-pressed')!='true');
const w=[...document.querySelectorAll('.c[aria-pressed=true]')].map(x=>x.dataset.n);
document.getElementById('f').textContent='Wrong: '+(w.join(', ')||'none')})</script></html>"""


def page(rows: list[dict], crops: dict[int, bytes]) -> str:
    parts, kind = [_HEAD], None
    for row in rows:
        if row["kind"] != kind:
            parts.append(("</div>" if kind else "") + f"<h2>{html.escape(row['kind'].capitalize())}</h2><div class=g>")
            kind = row["kind"]
        picture = base64.b64encode(crops[row["n"]]).decode()
        parts.append(f'<button class=c data-n={row["n"]} aria-pressed=false><img alt="" src="data:image/png;base64,'
                     f'{picture}"><span><b>{html.escape(row["value"])}</b><i>no. {row["n"]}</i></span></button>')
    return "".join(parts) + "</div>" + _TAIL


def picture(rows: list[dict], crops: dict[int, bytes], across: int = 6) -> Image.Image:
    """All of them side by side, each with its number and true value under it."""
    wide, high = 300, 170
    sheet = Image.new("RGB", (across * wide, -(-len(rows) // across) * high), "white")
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(rows):
        crop = Image.open(io.BytesIO(crops[row["n"]]))
        scale = min((wide - 12) / crop.width, 112 / crop.height)
        x, y = i % across * wide + 6, i // across * high + 6
        sheet.paste(crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.LANCZOS), (x, y))
        draw.text((x, y + 114), row["value"], fill="black", font_size=28)
        draw.text((x + 100, y + 116), f"no. {row['n']}  {row['good']}\n{row['colour']}", fill="dimgray", font_size=14)
    return sheet


def main() -> None:
    rows = truth()
    if sys.argv[1:] == ["page"]:
        PAGE.parent.mkdir(parents=True, exist_ok=True)
        PAGE.write_text(page(rows, _crops(rows)))
        print(len(rows), "numbers ->", PAGE.relative_to(HERE))
    elif sys.argv[1:] == ["spoon"]:
        rows = truth(SPOON)
        PAGE.parent.mkdir(parents=True, exist_ok=True)
        picture(rows, _crops(rows)).save(PAGE.with_name("spoon.png"))
        print(len(rows), "numbers ->", PAGE.with_name("spoon.png").relative_to(HERE))
    elif sys.argv[1:] == ["score"]:
        readings = _saved_readings(rows)
        _print(score(readings, rows))
        for row in rows:
            what = verdict(row["value"], readings[row["n"]])
            if what != "right":
                print(f"{row['n']:4} {row['kind']:14} {row['colour']:7} {row['value']!r:>22} read "
                      f"{readings[row['n']]!r}: {what}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
