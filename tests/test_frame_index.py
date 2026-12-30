import json

from tools import frame_index


def test_a_row_for_every_frame_that_is_there(tmp_path, monkeypatch):
    run = tmp_path / "data/sessions/trace_x_1"
    run.mkdir(parents=True)
    for name in ("frame_0000.png", "frame_0000.json", "frame_0001.png"):
        (run / name).touch()
    lines = [{"kind": "capture", "x": -1, "y": -1, "t": "1", "frame": "frame_0000.png"},
             {"kind": "tap", "x": 5, "y": 6, "t": "2", "frame": "frame_0001.png"},
             {"kind": "tap", "x": 5, "y": 6, "t": "3", "frame": "frame_0002.png"}]
    (run / "actions.jsonl").write_text("\n".join(map(json.dumps, lines)) + '\n{"kind": "ta')
    monkeypatch.setattr(frame_index, "checkouts", lambda: [tmp_path])
    got = list(frame_index.build())
    assert [(r["frame"][-14:], r["kind"], r["elements"]) for r in got] == [
        ("frame_0000.png", "capture", True), ("frame_0001.png", "tap", False)]


def test_runs_are_held_back_whole_and_about_one_in_five():
    n = sum(frame_index.held_back(f"run {i}") for i in range(1000))
    assert 150 < n < 250
