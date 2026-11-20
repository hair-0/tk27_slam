"""Teleop speed caps and watchdog, and the one-tab control lock.

Pure: no ROS and no I/O, so both are unit-tested with a fake clock.
"""
import math
import threading

MAX_LINEAR = 0.5    # m/s, whatever the browser sends
MAX_ANGULAR = 1.0   # rad/s
WATCHDOG_S = 0.3    # zero cmd_vel when no drive message arrived for this long


def clamp(v, limit):
    if not math.isfinite(v):
        return 0.0
    return max(-limit, min(limit, v))


class Teleop:
    """Forwards drive commands and zeroes them when the browser goes quiet.

    publish(vx, wz) gets the clamped command on every drive(), and (0, 0)
    once when the watchdog trips and on every stop(). tick() must be called
    regularly (ros_io runs it at 20 Hz).
    """

    def __init__(self, publish, now, timeout=WATCHDOG_S):
        self._publish = publish
        self._now = now
        self._timeout = timeout
        self._last = None   # time of the last drive(); None when stopped
        self._lock = threading.Lock()

    @property
    def active(self):
        return self._last is not None

    def drive(self, vx, wz):
        vx, wz = clamp(vx, MAX_LINEAR), clamp(wz, MAX_ANGULAR)
        with self._lock:
            self._last = self._now()
            self._publish(vx, wz)
        return vx, wz

    def stop(self):
        with self._lock:
            self._last = None
            self._publish(0.0, 0.0)

    def tick(self):
        with self._lock:
            if self._last is not None and self._now() - self._last > self._timeout:
                self._last = None
                self._publish(0.0, 0.0)


class NotInControl(Exception):
    pass


class ControlLock:
    """One browser tab (by client id) may drive and start/stop things."""

    def __init__(self):
        self._holder = None
        self._lock = threading.Lock()

    @property
    def holder(self):
        return self._holder

    def claim(self, cid):
        """Take control only if nobody has it. True if cid holds it afterwards."""
        with self._lock:
            if self._holder is None:
                self._holder = cid
            return self._holder == cid

    def take(self, cid):
        """Take control unconditionally; returns the previous holder."""
        with self._lock:
            prev, self._holder = self._holder, cid
            return prev

    def release(self, cid):
        with self._lock:
            if self._holder is not None and self._holder == cid:
                self._holder = None
                return True
            return False

    def check(self, cid):
        holder = self._holder
        if cid is None or cid != holder:
            raise NotInControl(
                'another tab has control' if holder is not None else 'take control first')
