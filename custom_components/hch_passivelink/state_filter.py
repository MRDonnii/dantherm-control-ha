"""Fewer recorder rows for noisy live values, and a daily total that never steps back.

Claude AI, 2026-12-02. The Pi and the bus send a new value every few seconds, and
fan speeds, heat power and air balance jitter on every sample: each sensor wrote
17-21,000 rows a day. A sensor listed in SMOOTHING now shows the mean of the
last minute (30 s for values that ramp) and only moves when that mean has moved by its dead band; a real
step (a fan level change) still shows at once. Only what HA shows is filtered:
the coordinator data, the Pi and its control are untouched.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from datetime import date

WINDOW_S = 60.0


@dataclass(frozen=True)
class Smoothing:
    deadband: float  # the shown value moves when the minute's mean is this far from it
    jump: float  # a sample this far from the shown value is a real step: shown at once
    decimals: int  # the resolution the value had before (0 = whole numbers)
    window_s: float = WINDOW_S  # shorter for values that ramp for real, so the shown value keeps up


SMOOTHING: dict[str, Smoothing] = {
    # The passive CO2 display only. The Pi and the room demand keep every sample.
    "co2": Smoothing(5, 25, 0, 15.0),
    # Fan speeds from the bus and from the Pi (rpm)
    "extract_fan_rpm": Smoothing(10, 60, 0),
    "supply_fan_rpm": Smoothing(10, 60, 0),
    "fan_rpm_delta": Smoothing(10, 60, 0),
    "actual_fan_extract_rpm": Smoothing(10, 60, 0),
    "actual_fan_supply_rpm": Smoothing(10, 60, 0),
    # Heat and fan power
    "recovered_heat_w": Smoothing(10, 100, 0),
    "afterheat_power_w": Smoothing(10, 100, 0, 30.0),
    "afterheat_ha_power": Smoothing(0.01, 0.1, 3, 30.0),
    "specific_fan_power": Smoothing(10, 100, 0),
    "supply_airflow_estimate_m3h": Smoothing(2, 10, 1),
    # Shares and differences
    "balance_running_excess_percent": Smoothing(0.5, 5, 1),
    "supply_recovery_percent": Smoothing(0.5, 5, 1),
    "extract_recovery_percent": Smoothing(0.5, 5, 1),
    "extract_duct_loss_k": Smoothing(0.05, 0.5, 2),
    "extract_duct_loss_percent": Smoothing(0.5, 5, 1),
    "filter_power_ratio": Smoothing(0.005, 0.05, 3),
    "filter_power_change_percent": Smoothing(0.5, 5, 1),
    "filter_rpm_change_percent": Smoothing(0.3, 3, 1),
    "filter_saturation_percent": Smoothing(2.0, 15, 1),
    # The afterheat model's correction and heat per level
    "afterheat_ha_offset": Smoothing(0.05, 0.5, 2, 30.0),
    "afterheat_ha_step_k": Smoothing(0.05, 0.5, 2),
}


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


class SmoothedValue:
    """The mean of the last minute's samples, shown only when it has really moved.

    ``source`` is the dict the sample came from: HA reads a state several times per
    update, and only a new dict is a new sample.
    """

    def __init__(self, spec: Smoothing) -> None:
        self.spec = spec
        self.window_s = spec.window_s
        self._samples: deque[tuple[float, float]] = deque()
        self._source: object = None
        self._shown: float | int | None = None

    def value(self, source: object, raw: object, now: float | None = None):
        number = _number(raw)
        if number is None:
            # Unknown or text: pass it on and start afresh when numbers come back.
            self._samples.clear()
            self._source, self._shown = None, None
            return None if isinstance(raw, (bool, float)) else raw
        if source is not None and source is self._source and self._shown is not None:
            return self._shown
        self._source = source
        now = time.monotonic() if now is None else now
        if self._shown is not None and abs(number - self._shown) >= self.spec.jump:
            self._samples.clear()
        self._samples.append((now, number))
        while self._samples and self._samples[0][0] < now - self.window_s:
            self._samples.popleft()
        mean = sum(sample for _, sample in self._samples) / len(self._samples)
        all_zero = all(sample == 0 for _, sample in self._samples)
        if self._shown is None or abs(mean - self._shown) >= self.spec.deadband or (all_zero and self._shown != 0):
            rounded = 0.0 if all_zero else round(mean, self.spec.decimals)
            self._shown = int(rounded) if self.spec.decimals == 0 else rounded
        return self._shown


# A day's total this low is the Pi's counter starting a new day (or starting over).
DAILY_RESET_KWH = 0.01


class DailyTotal:
    """A day's running total (total_increasing) that never steps back within the same day.

    A Pi restart can bring back a total saved a few minutes earlier; HA would read the
    small drop as a meter reset. Within the same local day a lower value is held until
    the Pi has caught up; a value near zero is a real new start and goes through.
    """

    def __init__(self) -> None:
        self._day: date | None = None
        self._kept: float | None = None

    def value(self, raw: object, day: date):
        number = _number(raw)
        if number is None:
            return None if isinstance(raw, (bool, float)) else raw
        if (self._kept is not None and day == self._day and number < self._kept
                and number > DAILY_RESET_KWH):
            return self._kept
        self._day, self._kept = day, number
        return raw


class HeatCounter:
    """Expose the exact running total at minute boundaries. Never average cumulative energy."""

    def __init__(self) -> None:
        self.minute: int | None = None
        self.last: float | None = None
        self.shown: float | None = None

    def value(self, raw: object, now: float | None = None):
        number = _number(raw)
        if number is None:
            self.minute = self.last = self.shown = None
            return None if isinstance(raw, (bool, float)) else raw
        minute = int((time.time() if now is None else now) // 60)
        if self.shown is None or self.last is None:
            self.shown = number
            self.minute = minute
        elif number < self.shown:
            if number <= DAILY_RESET_KWH:
                self.shown = number
                self.minute = minute
        elif minute != self.minute or number - self.shown >= 0.1:
            self.shown = number
            self.minute = minute
        self.last = number
        return self.shown
