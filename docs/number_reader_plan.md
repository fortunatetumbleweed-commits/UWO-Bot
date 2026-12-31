# The number reader: how it will be made and checked

Status 2026-12-30: matching is built (`vision/number_reader.py`), nothing trained, and it runs beside the old readers
without deciding anything (`compare`, lines marked `[numbers]` in the log). Part of `docs/perception_training_plan.md`.

## What the game draws

The amount on a thumbnail is always set the same way (measured on about 500 of them): the same ten shapes,
18 px high, 14.6 px apart, a comma 8.4 px, the last digit's middle at a fixed place from the tile's corner,
and a black outline of about 3 px round every digit. On the overflow card the comma takes 6.4 px, and on
the barter panel four digits stand without one. White, green or red, and dimmed when something lies over
the page. A spoon's handle is bright and upright like a 1, but has no black outline.

The ten shapes and the comma are cut out of the game's own frames, the middle value of 40 or more of each
(`python -m tools.train_number_reader glyphs`, kept in `data/reference/number_glyphs.npz`). No font is needed.

## Drawing (`draw` in `tools/train_number_reader.py`)

- The shapes, at the game's own spacing, over strips of the game's own thumbnails with no number on them.
- One to four digits, each length as often; about four in ten begin with a 1.
- White, green, red; full light and dimmed.
- **Strokes**: 1 to 3 bright thin upright lines, slightly leaning, from touching the first digit to 16 px left
  of it, with no outline, beside numbers with and without a leading 1.
- Never from a held-back run, a run a `spoon` number came from, or a day Silverware was carried.

`python -m tools.train_number_reader sheet` puts real and drawn side by side.

## The reader: matching first, a network only if that is not enough

**Matching needs no training.** At each digit's place it compares the picture with the ten shapes, light
where the digit is and BLACK where the outline is, moving left until nothing fits. A try-out read 76 of 76
real numbers from training frames, one of which the saved text had wrong (1,321 read as `321`, with a
confidence of 0.999998), and 240 of 240 drawn ones, half of them with strokes. It has not been run on the
test sets.

**If it falls short** (dimmed numbers, smaller tiles), a small network: the 44x119 strip in colour, four
convolution layers, and for each of five places counted from the right one of ten digits or "none"; about
150,000 weights, 0.6 MB, a millisecond or two. The shapes stay the second opinion.

## How it says "unsure", and the limits

A fit is 1 when the picture is exactly the shape: light where the digit is, black where its outline is.
It returns a number only when all of these hold, and otherwise nothing:

| Rule | Limit | On training frames |
|---|---|---|
| Every digit fits | 0.93 or more | the worst true digit 0.954, the best "digit" on tiles without a number 0.81 |
| The second-best digit fits worse by | 0.05 or more | the least 0.073 |
| No digit or comma fits anywhere 12 to 26 px left or right of the number | under 0.85 | the most 0.824 |
| The digits are equally bright | within 25% | |
| It is not at the edge of where it was looked for (16 px across, 14 px up or down) | | |
| No leading 0, not more than four digits | | |

Set on training runs only (2,300 tiles on 490 market pages, 72 overflow cards) and on 5,000 drawn numbers with
strokes beside them, half of the strokes with a dark edge. None was read wrong, and every one where the saved
text said otherwise was looked at by eye. **The limits were committed before the test sets were opened.**

The first version looked for the next digit at two fixed spots, and read 3,910 on the overflow card as 910,
surely: the comma is narrower there. So it looks along the whole stretch now.

**How far the tile's box may be off**: 12 px either way sideways and 6 px up or down change nothing (300 tiles);
at 12 px up or down up to 7 in 100 become unsure; from 20 px on all are unsure. No shift up to 90 px gave a wrong
number. A card's picture is taken from the card's top left corner and a tile's from its right edge and top, so a
box cut short at the bottom does no harm.

## The check

1. The 293 and the 55, once, with the limits already fixed. **One wrong and sure on the 55 rejects it.**
   Reported by kind beside today's reader (`python -m tools.number_today`): right, unsure, wrong.
2. 209 thumbnails without a mistake would only show that mistakes are under about 1.5 in 100. So every
   thumbnail number on the held-back market pages, some thousands, is read too, and each one where the reader
   is sure and the saved text says otherwise is looked at by eye.

## Results (2026-12-30, limits fixed before in `ab7309a`)

`python -m tools.number_reader_check`, each set read once. Right / nothing or unsure / wrong / no reader:

| Set | Kind | Today's reader | Matcher |
|---|---|---|---|
| the 293 | stock, 58 | 54 / 0 / 4 / 0 | 58 / 0 / 0 |
| the 293 | cargo, 28 | 20 / 7 / 0 / 1 | 28 / 0 / 0 |
| the 293 | good, 22 | 22 / 0 / 0 / 0 | 9 / 13 / 0 |
| the 55 | cargo, 23 | 14 / 3 / 2 / 4 | 20 / 3 / 0 |
| the 55 | stock, 22 | 19 / 2 / 1 / 0 | 21 / 1 / 0 |

16 of the 17 unsure were not read, because the parse has no box for that tile: 13 on the barter panel and 3 on the
discard card. With `thumbnails` (below) all 16 are right, so **152 of 153 right, 1 unsure (a 580 on a spoon), 0 wrong**.

`python -m tools.number_reader_check all`: 1,866 held-back frames, 9,397 sure readings. 8,152 are as saved; 117
differ from the saved text (14 different numbers) and the matcher is right in all of them, by eye; 1,128 have no
saved number, and of a random 150 looked at all are right. The same tile is often on many frames, so these are far
fewer than 9,397 different numbers.

74 held-back tiles had a saved number and were unsure. In 55 it is the small picture of the barter panel's Trade
Count row, dimmed behind a dialog; 9 are true four-digit amounts, the ones looked at on a card half scrolled out of
view, where the edge cuts the comma's tail; the other 10 hold no thumbnail's number, as far as they were looked at.

## The discard card and the barter panel

The parser gives no box for their tile, so `thumbnails` finds it by its edges: dark, 121 px square, light all
round. What lies behind a dialog is dimmed and is not found. On training frames: 78 of 78 discard cards and 149 of
149 open barter panels, every number as printed beside it. `picture_beside` picks the one left of `Trade Quantity`.

## The days left at sea and the ☰ menu's water and food (`vision/line_number_reader.py`)

One thin font, 20 px high, 15.5 px apart, without a black outline. A shape must be light where the digit is and
darker close round it, wherever the light comes from. Shapes: `python -m tools.cut_line_glyphs`.

At sea the word `Days` is found first, the digits are read leftwards from it, and the SHIP must stand right before
the first one, so none can be lost or made up. In green, and in red for the last days, which are written in red.

| Rule | Limit | On training frames |
|---|---|---|
| A digit fits, at sea | 0.80 | a true digit 0.756 and up, 0.87 for 95 in 100; the best "digit" on the ship 0.37 |
| A digit fits, in the menu | 0.90 | the worst true digit 0.948 |
| The next best digit is behind by | 0.10 | the least 0.168 |
| The word `Days` fits | 0.85 | |
| The ship fits, right before the number | 0.70 | the least 0.733; where a digit was left out 0.14 |
| Menu: nothing fits left of the number | under 0.80 | the most 0.42 |
| Menu: the last digit is within 14 px of its place | | |

Training frames: 936 lines at sea, 929 read, 7 unsure; 200 in the menu, all read. None wrong: every kind of
disagreement with the saved text was looked at. **Committed before the check rows were read with it.**

**The box may be off** at sea by 40 px sideways, 10 up, 14 down, and the same box (20, 175, 500, 235) read all of 80
lines from different runs; in the menu by 8 px sideways and 6 up or 4 down. Beyond that it is unsure: no shift
up to 150 px gave a wrong number.

Read once with the limits fixed (`python -m tools.number_reader_check lines`): 18 of 18 days (today's reader 17) and
6 of 6 of water and food (today's 4), few as they are. On the held-back frames 377 lines: 335 as saved, 1 unsure, and
the other 41 (28 different) are all right by eye.

## The 91 px tiles of the Trade List

Found by `thumbnails(frame, side=91)`; a row cut by the edge of the list is not square and is left out.
`read_number` tells the size from the box. The shapes are the same ones, 0.74 as large, each half a pixel apart
(`python -m tools.train_number_reader small`): digits cut from training frames fit them 0.98 to 0.99. The numbers are
always white, so the darkest colour is looked at, in which gold and honey are dark.

Limits as for the large tiles, but nothing beside the number may fit 0.90 or more: Candle's white paper fits up to
0.86, and the worst true digit 0.94. On 1,051 training tiles: 998 read, none wrong (238 as saved, the rest by eye,
each different number once), 26 unsure, 27 no number tiles. On 6,000 drawn ones, half with strokes: none wrong.
The box may be 8 px off either way; beyond that it is unsure, and no shift up to 60 px gave a wrong number.

Read once with the limits fixed (`python -m tools.number_reader_check materials`): 36 of 36 and 7 of 7 right, as
today's reader has them. On held-back lists 350 tiles, all read: 61 as saved, 289 with no saved number, whose 81
different ones are all right by eye.

## Today's readers, for comparison (2026-12-30, every frame parsed afresh)

The 293: right 249, nothing 11, wrong 7, no reader 26. The 55: right 40, nothing 5, wrong 3, no reader 7.

| What is wrong | Read by |
|---|---|
| stock 202 as 2021, 269 and 452 as 990 (the "99%" below), 75 as 78 | `read_market_page_omni`, Purchase |
| Silverware 142 as 1142, 189 as 1189 | `read_overflow` |
| Food 344 and 370 as 0 | `read_supply_rows` |
| 12 days left as 412 | `read_sea_hud` |

In all four stocks the re-reading of the tile alone (`fill_missing_quantities`) had the right number, but on the
Purchase page it is filed as `owned_qty` and used only where the page gave nothing.
