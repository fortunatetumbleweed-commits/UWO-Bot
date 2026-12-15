# tests/test_orientation_guard.py
# Orientation guard — parsing + hold_landscape logic, adb mocked.

import pytest

from actions import orientation as orient

_DUMPSYS = (
    'foo mBaseDisplayInfo=... real 2400 x 1080 ... \n'
    '    mDisplayRotation=ROTATION_{rot} mRotation=ROTATION_{rot}\n'
)


def _fake_adb(rotation, autorotate="0"):
    """Return an _adb_out stub answering by command, recording writes."""
    writes = []

    def _stub(args):
        if args[:2] == ["shell", "dumpsys"]:
            return _DUMPSYS.format(rot=rotation)
        if args[:4] == ["shell", "settings", "get", "system"]:
            return autorotate + "\n"
        if args[:3] == ["shell", "settings", "put"]:
            writes.append(args[-1])
            return ""
        return ""

    _stub.writes = writes
    return _stub


def test_parse_rotation():
    assert orient._parse_rotation("x mDisplayRotation=ROTATION_270 y") == 270
    assert orient._parse_rotation("mDisplayRotation=ROTATION_90") == 90
    assert orient._parse_rotation("no rotation field here") is None


def test_the_phones_own_display_is_read_when_scrcpy_is_listed_first():
    out = ("Display: mDisplayId=4\n mDisplayRotation=ROTATION_0\n"
           "Display: mDisplayId=0 (organized)\n mDisplayRotation=ROTATION_90\n")
    assert orient._parse_rotation(out) == 90


@pytest.mark.parametrize("rotation", [90, 270])
def test_either_landscape_will_do(monkeypatch, rotation):
    stub = _fake_adb(rotation, autorotate="0")
    monkeypatch.setattr(orient, "_adb_out", stub)
    assert orient.hold_landscape() is True
    assert stub.writes == []                  # already held — nothing to change


@pytest.mark.parametrize("rotation", [90, 270])
def test_it_is_locked_so_it_cannot_flip_mid_run(monkeypatch, rotation):
    stub = _fake_adb(rotation, autorotate="1")
    monkeypatch.setattr(orient, "_adb_out", stub)
    assert orient.hold_landscape() is True
    assert stub.writes == ["0"]


def test_portrait_is_refused(monkeypatch):
    monkeypatch.setattr(orient, "_adb_out", _fake_adb(0, autorotate="1"))
    assert orient.hold_landscape(raise_on_mismatch=False) is False
    with pytest.raises(orient.OrientationError):
        orient.hold_landscape()
