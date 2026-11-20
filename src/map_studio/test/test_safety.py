import math

import pytest

from map_studio.safety import (
    MAX_ANGULAR, MAX_LINEAR, ControlLock, NotInControl, Teleop, clamp)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def rig():
    sent = []
    clock = Clock()
    return Teleop(lambda vx, wz: sent.append((vx, wz)), clock), sent, clock


def test_clamp():
    assert clamp(0.3, 0.5) == 0.3
    assert clamp(9.0, 0.5) == 0.5
    assert clamp(-9.0, 0.5) == -0.5
    assert clamp(math.nan, 0.5) == 0.0
    assert clamp(math.inf, 0.5) == 0.0


def test_drive_publishes_clamped(rig):
    teleop, sent, _ = rig
    assert teleop.drive(5.0, -5.0) == (MAX_LINEAR, -MAX_ANGULAR)
    assert sent == [(MAX_LINEAR, -MAX_ANGULAR)]
    assert teleop.active


def test_watchdog_zeroes_after_timeout(rig):
    teleop, sent, clock = rig
    teleop.drive(0.2, 0.0)
    clock.t += 0.25
    teleop.tick()
    assert sent == [(0.2, 0.0)]          # still inside 0.3 s
    clock.t += 0.1
    teleop.tick()
    assert sent[-1] == (0.0, 0.0)
    assert not teleop.active
    teleop.tick()
    assert len(sent) == 2                # zero is sent once, not every tick


def test_fresh_drive_resets_watchdog(rig):
    teleop, sent, clock = rig
    for _ in range(5):
        teleop.drive(0.2, 0.0)
        clock.t += 0.2
        teleop.tick()
    assert (0.0, 0.0) not in sent


def test_stop_always_publishes_zero(rig):
    teleop, sent, _ = rig
    teleop.stop()
    assert sent == [(0.0, 0.0)]
    teleop.drive(0.1, 0.1)
    teleop.stop()
    assert sent[-1] == (0.0, 0.0)
    assert not teleop.active


def test_lock_claim_take_release():
    lock = ControlLock()
    assert lock.holder is None
    assert lock.claim('a')
    assert not lock.claim('b')           # claim never steals
    assert lock.holder == 'a'
    assert lock.take('b') == 'a'         # take does
    assert lock.holder == 'b'
    assert not lock.release('a')
    assert lock.release('b')
    assert lock.holder is None


def test_lock_check():
    lock = ControlLock()
    with pytest.raises(NotInControl, match='take control'):
        lock.check('a')
    lock.claim('a')
    lock.check('a')
    with pytest.raises(NotInControl, match='another tab'):
        lock.check('b')
    with pytest.raises(NotInControl):
        lock.check(None)
