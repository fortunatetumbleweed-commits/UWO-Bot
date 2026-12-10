"""Learn mode's recorder: the user's touches, rotated into the frame, and the use-case store.

No phone: getevent output is canned text, and the store writes under tmp_path.
"""
from __future__ import annotations

from PIL import Image

from capture.touch_recorder import (Touch, TouchDevice, TouchDown, TouchParser,
                                    find_touch_device, gesture, input_rotation, to_display)
from memory import usecase_kb as kb
from run_learn import same_screen

DEV = TouchDevice("/dev/input/event3", max_x=1079, max_y=2399)

# `getevent -lp` as this phone printed it (trimmed): a key device, then the touchscreen.
LP = """\
add device 1: /dev/input/event0
  name:     "gpio_keys"
  events:
    KEY (0001): KEY_VOLUMEDOWN        KEY_VOLUMEUP
add device 2: /dev/input/event3
  name:     "touchscreen"
  events:
    ABS (0003): ABS_MT_SLOT           : value 0, min 0, max 9, fuzz 0, flat 0, resolution 0
                ABS_MT_POSITION_X     : value 0, min 0, max 1079, fuzz 0, flat 0, resolution 0
                ABS_MT_POSITION_Y     : value 0, min 0, max 2399, fuzz 0, flat 0, resolution 0
"""


def _tap(t0: float, x: int, y: int, t1: float, x2: int | None = None, y2: int | None = None):
    lines = [
        f"[{t0:14.6f}] EV_ABS       ABS_MT_TRACKING_ID   00000a5d",
        f"[{t0:14.6f}] EV_ABS       ABS_MT_POSITION_X    {x:08x}",
        f"[{t0:14.6f}] EV_ABS       ABS_MT_POSITION_Y    {y:08x}",
        f"[{t0:14.6f}] EV_KEY       BTN_TOUCH            DOWN",
        f"[{t0:14.6f}] EV_SYN       SYN_REPORT           00000000",
    ]
    if x2 is not None:
        lines += [f"[{t1 - 0.01:14.6f}] EV_ABS       ABS_MT_POSITION_X    {x2:08x}",
                  f"[{t1 - 0.01:14.6f}] EV_ABS       ABS_MT_POSITION_Y    {y2:08x}",
                  f"[{t1 - 0.01:14.6f}] EV_SYN       SYN_REPORT           00000000"]
    lines += [
        f"[{t1:14.6f}] EV_ABS       ABS_MT_TRACKING_ID   ffffffff",
        f"[{t1:14.6f}] EV_KEY       BTN_TOUCH            UP",
        f"[{t1:14.6f}] EV_SYN       SYN_REPORT           00000000\r",     # -tt adds \r
    ]
    return lines


def test_the_touchscreen_is_found_by_what_it_reports_not_its_name():
    assert find_touch_device(LP) == DEV


def test_a_tap_lands_then_lifts():
    evs = list(TouchParser().feed_all(_tap(100.0, 540, 1200, 100.08)))
    assert evs == [TouchDown(100.0, 540, 1200), Touch(100.0, 100.08, 540, 1200, 540, 1200)]


def test_a_swipe_ends_where_the_finger_lifted():
    evs = list(TouchParser().feed_all(_tap(5.0, 500, 600, 5.4, x2=500, y2=1600)))
    assert evs[-1] == Touch(5.0, 5.4, 500, 600, 500, 1600)
    assert gesture(evs[-1], 90, DEV) == "swipe"


def test_an_unchanged_coordinate_is_not_resent_and_still_counts():
    # Protocol B omits values that did not change: the second tap at the same X sends only Y.
    p = TouchParser()
    list(p.feed_all(_tap(1.0, 300, 400, 1.1)))
    lines = ["[      2.000000] EV_ABS       ABS_MT_TRACKING_ID   00000a5e",
             "[      2.000000] EV_ABS       ABS_MT_POSITION_Y    00000500",
             "[      2.000000] EV_SYN       SYN_REPORT           00000000",
             "[      2.050000] EV_ABS       ABS_MT_TRACKING_ID   ffffffff",
             "[      2.050000] EV_SYN       SYN_REPORT           00000000"]
    assert list(p.feed_all(lines))[0] == TouchDown(2.0, 300, 0x500)


def test_a_second_finger_is_ignored():
    p = TouchParser()
    lines = _tap(1.0, 300, 400, 1.5)
    second = ["[      1.200000] EV_ABS       ABS_MT_SLOT          00000001",
              "[      1.200000] EV_ABS       ABS_MT_TRACKING_ID   00000a60",
              "[      1.200000] EV_ABS       ABS_MT_POSITION_X    00000010",
              "[      1.200000] EV_SYN       SYN_REPORT           00000000",
              "[      1.300000] EV_ABS       ABS_MT_SLOT          00000000"]
    evs = list(p.feed_all(lines[:5] + second + lines[5:]))
    assert evs[-1] == Touch(1.0, 1.5, 300, 400, 300, 400)


def test_a_long_press_is_not_a_tap():
    t = list(TouchParser().feed_all(_tap(1.0, 300, 400, 1.8)))[-1]
    assert gesture(t, 90, DEV) == "long_press"


def test_rotation_90_puts_the_natural_bottom_on_the_right():
    # Natural portrait (x=1079-44, y=2219) is the Home icon's corner in landscape: top-right.
    assert to_display(1079 - 44, 2219, 90, DEV) == (2219, 44)
    assert to_display(0, 0, 90, DEV) == (0, 1079)


def test_rotation_270_is_the_mirror():
    assert to_display(44, 2399 - 2219, 270, DEV) == (2219, 44)


def test_rotation_comes_from_the_input_viewport_not_the_window_config():
    # Both lines as the phone printed them on 2026-12-09, game in landscape at 90.
    windows = "overrideConfig={... mDisplayRotation=ROTATION_0 mWindowingMode=fullscreen}"
    viewport = ("      Viewport INTERNAL: displayId=0, uniqueId=local:46, port=0, orientation=1, "
                "densityDpi=420 logicalFrame=[0, 0, 2400, 1080], isActive=[1]")
    assert input_rotation(windows + "\n" + viewport) == 90
    assert input_rotation(windows) is None


def test_same_screen_is_coarse():
    a = Image.new("RGB", (2400, 1080), (40, 40, 40))
    b = Image.new("RGB", (2400, 1080), (41, 40, 40))
    c = Image.new("RGB", (2400, 1080), (200, 200, 200))
    assert same_screen(a, b) and not same_screen(a, c)


def test_a_use_case_round_trips(tmp_path):
    uc = kb.create("investment", "bring a port up to N points", root=tmp_path)
    uc.sessions.append(kb.SessionInfo(name="main", started=kb.now(), touches=3))
    uc.mark_branch("payment", "certificates", "if they cover the amount")
    kb.save(uc, root=tmp_path)
    back = kb.load("investment", root=tmp_path)
    assert back.goal == "bring a port up to N points"
    assert back.branch_points["payment"].options == {"certificates": "if they cover the amount"}
    assert back.session("main").touches == 3


def test_a_session_holds_runs_each_with_its_own_choice_and_result(tmp_path):
    uc = kb.create("investment", "g", root=tmp_path)
    info = kb.SessionInfo(name="invest", started=kb.now())
    uc.sessions.append(info)
    info.run(1).branch["payment"] = "ducats"
    info.run(1).result = "points went up, rank-up popup"
    info.run(2).branch["payment"] = "deed"
    kb.save(uc, root=tmp_path)
    back = kb.load("investment", root=tmp_path).session("invest")
    assert [(r.n, r.branch, r.result) for r in back.runs] == [
        (1, {"payment": "ducats"}, "points went up, rank-up popup"),
        (2, {"payment": "deed"}, None)]


def test_a_session_saved_before_runs_existed_still_loads():
    d = {"name": "invest", "started": "t", "branch": {"invest_with_deed": "n"}, "touches": 9}
    info = kb.SessionInfo.from_dict(d)
    assert [(r.n, r.branch) for r in info.runs] == [(1, {"invest_with_deed": "n"})]
    assert info.touches == 9


def test_touch_messages_wait_while_a_question_is_open(tmp_path, capsys):
    from run_learn import Session
    uc = kb.UseCase("investment", "g", kb.now())
    sess = Session(uc, kb.SessionInfo(name="s", started=kb.now()), tmp_path)
    sess.quiet.set()
    sess.say("  touch 7: tap at (1,2)")
    assert capsys.readouterr().out == ""
    sess.speak_again()
    assert capsys.readouterr().out == "  touch 7: tap at (1,2)\n"
    sess.say("  touch 8: tap at (3,4)")
    assert "touch 8" in capsys.readouterr().out


def test_a_single_letter_is_not_an_option(monkeypatch):
    import run_learn
    answers = iter(["n", "deed"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert run_learn._ask_option("which option", None) == "deed"


def test_re_marking_a_branch_keeps_its_rule():
    uc = kb.UseCase("investment", "g", kb.now())
    uc.mark_branch("payment", "ducats", "otherwise")
    uc.mark_branch("payment", "ducats", None)
    uc.mark_branch("payment", "certificates", None)
    assert uc.branch_points["payment"].options == {"ducats": "otherwise", "certificates": None}


def test_names_have_one_spelling():
    assert kb.check_name("Put In-Bulk") == "put_in_bulk"
    for bad in ("", "1st", "a/b"):
        try:
            kb.check_name(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} accepted")


def _frames(*specs):
    """FrameWatcher with canned frames: (n, grey level, t_start, t_end). Never started."""
    from run_learn import Frame, FrameWatcher
    w = FrameWatcher()
    w._frames = [Frame(n, Image.new("RGB", (2400, 1080), (g, g, g)), a, b)
                 for n, g, a, b in specs]
    return w


def test_an_after_frame_never_comes_from_after_the_next_touch():
    # Touch 2 lifts at 10.0 on a screen still animating; touch 3 lands at 11.5. The settled
    # pair (5, 6) exists, but only behind touch 3 — taking it would record touch 3's effect.
    w = _frames((3, 10, 10.1, 10.4), (4, 60, 10.6, 11.0), (5, 200, 11.8, 12.1),
                (6, 200, 12.2, 12.5))
    got = w.settled_after(10.0, next_down=lambda: 11.5, timeout=0.1)
    assert got.n == 4


def test_a_settled_screen_is_taken_when_no_touch_follows():
    w = _frames((3, 10, 10.1, 10.4), (4, 60, 10.6, 11.0), (5, 61, 11.2, 11.5))
    assert w.settled_after(10.0, timeout=0.1).n == 5
