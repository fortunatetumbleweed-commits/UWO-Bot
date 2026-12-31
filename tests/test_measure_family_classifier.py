"""The family classifier is measured against what a frame shows, never against itself.

No model and no recorded frame is needed here.
"""
from __future__ import annotations

import json

import pytest

from tools import measure_family_classifier as m
from tools.frame_index import held_back

FAMILIES = {"chromed", "port_overworld", "sea", "transient", "world_map", "lock", None}


def _words(*items):
    return [{"label": label, "x1": x - 20, "x2": x + 20, "y1": y - 10, "y2": y + 10} for label, x, y in items]


MARKET = (("Purchase", 200, 200), ("Sell", 200, 300))
PORT = (("Harbor", 2100, 500), ("Market", 2100, 560), ("Bank", 2100, 620))


def test_the_words_name_the_screen():
    assert m.screen_from_words(_words(*MARKET)) == ("chromed", "market")
    assert m.screen_from_words(_words(("Barter", 200, 200), ("Loot", 200, 300))) == ("chromed", "village")
    assert m.screen_from_words(_words(*PORT)) == ("port_overworld", "port")
    assert m.screen_from_words(_words(("Dangerous Waters", 300, 60))) == ("sea", "sea")
    assert m.screen_from_words(_words(("World Map", 300, 60))) == ("world_map", "world map")


def test_a_dialog_wins_over_the_screen_behind_it():
    assert m.screen_from_words(_words(*MARKET, ("OK", 1200, 700)))[0] == "transient"
    assert m.screen_from_words(_words(*PORT, ("Notice", 1200, 300)))[0] == "transient"


def test_words_that_do_not_settle_it_are_not_a_guess():
    assert m.screen_from_words([]) is None
    assert m.screen_from_words(_words(("Market", 1200, 300))) is None      # a name plate over a building


def test_what_counts_as_wrong():
    def j(truth, said):
        return {"truth": truth, "said": said}
    assert m.wrong(j("world_map", "port_overworld"))
    assert not m.wrong(j("sea", "sea"))
    assert not m.wrong(j("lock", "transient")) and m.wrong(j("lock", "sea"))
    assert not m.wrong(j(None, "sea"))


def test_the_same_mistake_on_a_still_screen_is_one_visit(tmp_path, monkeypatch):
    frames = [f"data/sessions/r/{i}.png" for i in range(4)]
    shown = dict(zip(frames, [("sea", "sea"), ("sea", "sea"), ("chromed", "market"), ("sea", "sea")]))
    verdicts = tmp_path / "v.jsonl"
    verdicts.write_text("".join(json.dumps({"frame": f, "family": "transient", "confidence": .9}) + "\n"
                                for f in frames))
    monkeypatch.setattr(m, "VERDICTS", verdicts)
    monkeypatch.setattr(m, "seen_by_eye", lambda: shown)
    monkeypatch.setattr(m, "rows", lambda: [({"run": "r", "frame": f, "held_back": True, "elements": False}, None)
                                            for f in frames])
    judged = list(m.judged())
    assert [j["visit"] for j in judged] == [1, 1, 2, 3]
    assert m._count(judged) == "4/3/1"


def test_the_frames_looked_at_are_held_back_and_named_without_a_machine():
    lines = [json.loads(line) for line in m.TRUTH.open()]
    names = [(t["run"], n) for t in lines for n in t["frames"]]
    assert len(names) == len(set(names))
    assert all(held_back(t["run"]) and t["family"] in FAMILIES for t in lines)
    assert not any("/" in part for pair in names for part in pair)


def test_the_added_training_pictures_come_from_runs_that_are_not_held_back():
    from tools.finetune_family_classifier import ADDED
    lines = [json.loads(line) for line in ADDED.open()]
    names = [(t["run"], n) for t in lines for n in t["frames"]]
    assert len(names) == len(set(names))
    assert not any(held_back(t["run"]) for t in lines)
    assert all(t["family"] in FAMILIES - {"lock", None} for t in lines)
    assert not any("/" in part for pair in names for part in pair)


def test_a_corrected_label_is_refused_on_another_set(tmp_path, monkeypatch):
    from tools import finetune_family_classifier as tune
    fixes = tmp_path / "fixes.jsonl"
    fixes.write_text('{"screen": "city loading", "was": "port_overworld", "family": "transient", "pictures": [1]}')
    monkeypatch.setattr(tune, "FIXES", fixes)
    assert tune.corrected(["sea", "port_overworld", "port_overworld"]) == ["sea", "transient", "port_overworld"]
    with pytest.raises(SystemExit):
        tune.corrected(["sea", "sea", "sea"])
