# The prompt is the signature — one dialog, learned once, by what it DOES

**Status: PROPOSED (2026-10-12).** Written after the same card failed SIX times in five
weeks, the last with 2,188 Birch Tree at 14,625 each one tap from the sale.

Supersedes the diagnosis in `a_dialog_is_asked_about_once.md` (corrected in place) and is the
mechanism `dialogs_understood_not_matched.md` proposed without specifying.

**The aim** (user, 2026-10-12): *"I intend to have LLM handle all the dialogs, learn and
recognize them, so there is no need to write separately for each different dialog."*


## 1. What actually goes wrong

The Trade Goods Info card — the per-item quantity card a tile tap raises when `Put In Bulk`
is off — has broken a live leg SIX times. Every frame is collected and verified in
`data/sessions/goods_card_failures/`:

    Jakarta   2026-09-08  buy   Ebony          1/158    `Hold` not in the owner list
    Tripoli   2026-09-09  sell  Matchlock Gun  1/528
    Bordeaux  2026-09-09  trim  Iron           1/253    `FreeHold` not in the owner list
    London    2026-10-10  sell  Box of Nutmeg  1/3,709  ~1.29bn ducats, one tap away
    Seville   2026-10-11  sell  Iron           1/1,068
    Lisboa    2026-10-11  sell  Birch Tree     1/2,188  ~32m ducats

Six goods, six quantities, six prices, six ports — and the card is structurally identical in
all six. The staged figure reads `1` in every one, which is what makes the gold `Load`
dangerous rather than merely useless: pressed as-is it transacts ONE UNIT.

The count matters. Each occurrence was repaired by adding one name to a tuple, and two of
the six (Tripoli, Seville) were never diagnosed at all — they failed a non-fatal leg, were
logged, and nobody looked. A defect that costs a whole run gets a fix; the same defect
costing a leg gets a log line. Counting them is what turns six incidents into one problem. The fourth is now fixed by naming the rule
(`self.GOALS`) instead, so that particular bleed has stopped — but a per-dialog, per-goal
membership table is the thing this note exists to remove, not to maintain.

**The deeper symptom is that the bot cannot say what it wants to do.** At Lisboa the Claude
consult ran, read the card perfectly, and answered `dismissal: "tap_accept"` — which presses
`Load` at `1/2,188` and sells ONE UNIT. It was not wrong; it was answering the only question
the prompt asked. The schema has room for a single verb.


## 2. Two prompts exist, and the usable one is dead code

| | `_CONSULT_PROMPT` (runs) | `DialogModel.consult_prompt` (never called) |
|---|---|---|
| asks | what is this obstruction? | how do I proceed? |
| context | situation, goal chain, raw OCR | where + goal + **game idioms** + title/body/controls |
| answers with | `dismissal`: ONE verb | `to_achieve`: **ordered list** |
| can express "Max then Load" | **no** | yes |

`consult_prompt` was written, proven once by hand (it returned `to_achieve: ["Max","Load"]`
and the sequence executed), and never wired in. Grep finds exactly one hit: its own `def`.


## 3. The cache learns nothing, and the arithmetic says so

`_structural_hash` hashes the OCR tokens inside the box. Prices and quantities are tokens, so
every good and every price is a new "dialog":

    1,614 cached analyses, of which roughly 520 are SEVEN cards:

        Attempt Negotiation   154 entries
        Replenish Stock       127
        Trade Goods Info       96          <- the card above
        Confirm Purchase       73
        Trade Result           33
        Insufficient Space     30
        Auto Supply             7

Learn-once is paying an API call per price change. Worse, the key also carries `goal_intent`,
and the same Birch Tree card holds two entries that **contradict each other**:

    …__SellHold.json   relates_to_goal: true    dismissal: tap_accept
    …__no_goal.json    relates_to_goal: false   dismissal: tap_close_x   "irrelevant"

`relates_to_goal` is a CONCLUSION, not an observation — Guiding Principle #2. A dialog's
FUNCTION does not depend on the goal; only the DECISION does. The first must be stored, the
second must be recomputed.


## 4. The design

**Normalise the volatile, keep the functional, and the result is simultaneously the prompt,
the signature and the cache key.**

> If the signature were verbatim there would be no need for a model — `strcmp` would do. The
> model earns its place on the variation. (user, 2026-10-12)

### 4.1 What is volatile and what is functional

Measured on the two cards side by side (buy: Azulejo 1/225; sell: Birch Tree 1/2,188), the
BUY and SELL cards differ in **three captions and nothing else**:

    Purchase Cost / Sales Cost      Discount / Surcharge      Final Purchase / Sales Price

Everything that decides how you operate it is identical: a `− [ <n>/<n> ⌨ ] +` quantity bar,
`Min`, `Max`, `Cancel`, `Load`. So buy and sell are ONE dialog, and normalising those three
captions collapses both into a single entry.

    VOLATILE  good name, category, every number, price history, flavour text,
              the three buy/sell captions, the port, the city
    FUNCTIONAL  title, field ROLES, control roles, whether a quantity setter is present,
                whether a keypad is currently open

**There is no city on this card, so there is none in its prompt.** What context it needs is
the situation, not the place.

### 4.2 The standard prompt

    CONTEXT
      screen   : a market's goods grid
      goal     : <one line>
      just did : tapped a good's tile to stage it
      intent   : put goods in the cart

    DIALOG — title: 'Trade Goods Info'
      shows    : <good> (<category>), <quantity> available
                 cost <n>, tax <n>, adjustment <n>, per price <n>
                 prices: current <n>, max <n>, min <n>
                 final price <n>
      quantity : field reading <staged>/<available>, with Min / Max / − / + / keypad icon
      controls : Min, Max, Cancel, Load
      keypad   : closed

That string is identical for Birch Tree, Box of Nutmeg, Azulejo, Pig and Almond, on both the
buy and the sell side — and it differs on the last line from the keypad-open variant, which
is the one distinction that MUST survive (see §6).

### 4.3 Build it from the PARSE, not from prose

A first attempt derived signatures from Claude's free-text `full_text` and got **38 groups
from 96 entries** — the variation being `in hold` vs `in stock`, a `Cancel` the OCR dropped,
and so on. That is noise in the READING, not variation in the dialog.

So the signature is built from `DialogModel`'s structured reading — title bar, `contents`
labels, body lines, the quantity-setter detector — where those fields are stable by
construction. The model then absorbs only genuine residue, rather than rescuing bad OCR.

### 4.4 One signature, several plans

    signature : Trade Goods Info                      (one entry, buy and sell)
    plans     : take_all    → [max, load]
                take_exact  → [quantity_field, <digits>, commit_keypad, load]
    selector  : does the goal name a quantity?

The branch is NOT buy-vs-sell. Both sides can take everything with `Max` or an exact figure
through the keypad (user, 2026-10-12). The existing code already splits on precisely this —
`on_goods_info` runs Max-then-Load for the goals that name no figure and routes `TrimHold` to
the keypad path — so the logic is right and merely hardcoded in two places.

### 4.5 Plans name ROLES, never captions

`["Max","Load"]` happens to work because those are captions. **The keypad icon has no
caption** — it is a calculator glyph inside the right end of the quantity bar. A
captions-only plan therefore cannot express `take_exact` at all.

Captions are also the first casualty of a redesign or a localisation, which is the exact
change this design exists to survive. So a plan is a list of ROLES, resolved against the
dialog model at execution time:

    commit, cancel, close, set_max, set_min, quantity_field, commit_keypad,
    step_up, step_down, digits(<n>)

`keypad.py` already recognises the keypad by what it IS when the caption is missing; this is
the same move applied to the rest of the card.


## 5. Recognition must not cost a tick

`dialogs_understood_not_matched.md` already rules a model call out of the tick path, and
`navigation_is_not_a_business_run.md` measures why: a whole-frame parse is ~2.6s, a third of
a business tick.

    1. structural signature  (free — the parse is already done)
    2. exact match on it     (a dict lookup; the common case)
    3. nearest stored signature by EMBEDDING similarity (microseconds, no model call)
    4. LLM, once, on a genuine miss — then stored

A local LLM comparison per dialog encounter would be a model call per tick. Embedding the
normalised description once and comparing vectors buys the same tolerance for nothing. The
LLM is for GENERATING understanding, not for re-deriving it on every look.


## 6. What must NOT be merged

Every outlier in the 96 was the same variant: `enter number` — the numeric keypad open OVER
the card. That is a different interaction state with a different plan, and the codebase
already separates it (`QUANTITY_DIALOG` vs `TRADE_GOODS_INFO`).

A similarity threshold alone would merge them at ~0.5. So `keypad: open|closed` is part of the
signature, not a detail inside it. **Generalising dialogs by function is right; generalising
across a difference that changes the plan is the failure mode to design against.**


## 7. Safety — what the model may and may not decide

This is where the ambition meets CLAUDE.md, which says plainly:

> *Irreversible actions stay hardcoded. Spending, confirming, discarding, departing. The model
> proposes, `brain.game_rules` disposes. A general loop that can tap anything is a general
> loop that can sell the cargo.*

The design does not relax that, and "the LLM handles all dialogs" must not be read as "the
LLM may press anything". The split:

    THE MODEL SUPPLIES   what the dialog is, what each control does, and the ORDER
                         of roles that advances the stated intent
    THE BOT DECIDES      whether to run that plan at all

Concretely, the executor:

  - accepts only roles from the whitelist in §4.5 — an unknown role is a refusal, logged;
  - runs ONE role per tick, so the dispatcher re-perceives between steps (Principle #5, no
    sub-loops) and Principle #9's promise/verdict applies to each step;
  - passes any step that COMMITS through `game_rules`, so red-gem discipline is unchanged —
    red gems are real money and remain a refusal regardless of what any model proposed;
  - never accepts a coordinate. The plan names roles; the bot finds them
    (`a-fallback-fires-when-guessing-is-worst`).

A learned plan is therefore a PROPOSAL about control order, which is the part a model is
genuinely better at, and not an authority to spend.


## 8. What this replaces

    REPLACED  the per-dialog, per-goal ownership tables (`_mine`, `_on_goods_info`'s
              isinstance chain) for cards with no irreversible consequence
    REPLACED  `_structural_hash` as the cache key, and `goal_intent` as part of it
    REPLACED  the single-verb `dismissal` schema, for dialogs
    KEPT      `game_rules` and the red-gem rule, unchanged and still authoritative
    KEPT      activity-owned cards whose handling needs knowledge the card does not carry —
              the overflow card is the standing example: only the activity knows what in the
              hold is expendable (`dumping materials only on the last round`)
    KEPT      `DialogModel`'s structural reading, which the signature is built FROM


## 9. Open questions

  - **Where does `intent` come from?** §4.2 wants "just did: tapped a good's tile to stage
    it". The dispatcher knows the last action and the goal; it does not today phrase them.
    Principle #9's promise field is the natural source and may already be the answer.
  - **Which embedding?** It must run locally and cheaply. Not yet chosen, and the signature
    is short enough that something small should do.
  - **Re-learning.** If the game changes a dialog so that a stored plan stops working, what
    invalidates the entry? A plan whose first role cannot be resolved is the obvious trigger;
    whether a failed plan should re-consult immediately or report is undecided.
  - **How far does this generalise?** Seven families cover ~520 of 1,614 cached entries. The
    remaining ~1,090 are popups and notices, where the single-verb answer may genuinely be
    right and this machinery is overhead.
