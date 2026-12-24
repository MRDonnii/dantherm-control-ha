"""Fewer recorder rows for noisy live values, and the afterheat energy that never steps back (0.9.0-beta.18)."""

import asyncio
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from test_afterheat_control import Coordinator, setup_platform  # noqa: E402

from hch_passivelink import sensor  # noqa: E402
from hch_passivelink.state_filter import SMOOTHING, DailyTotal, Smoothing, SmoothedValue  # noqa: E402


@pytest.fixture(autouse=True)
def event_loop_for_entities():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    loop.close()


def _feed(smooth, values, every=5.0):
    return [smooth.value(object(), v, now=i * every) for i, v in enumerate(values)]


def test_rpm_jitter_is_held_and_a_fan_step_shows_at_once():
    smooth = SmoothedValue(SMOOTHING["actual_fan_extract_rpm"])
    shown = _feed(smooth, [1517, 1522, 1495, 1534, 1507, 1520, 1511, 1531, 1508, 1523, 1513, 1509])
    assert len(set(shown)) == 1 and shown[0] == 1517
    # Level change: 1515 -> 1874 rpm is shown on the first sample
    assert smooth.value(object(), 1874, now=100.0) == 1874


def test_a_slow_drift_moves_by_the_dead_band():
    smooth = SmoothedValue(Smoothing(0.05, 0.5, 2))
    shown = _feed(smooth, [-0.46 + 0.01 * i for i in range(30)])
    assert shown[0] == -0.46 and shown[-1] > -0.30
    assert len(set(shown)) <= 6  # 30 samples, a handful of rows


def test_same_update_read_twice_is_one_sample():
    smooth = SmoothedValue(Smoothing(10, 100, 0))
    source = {}
    assert smooth.value(source, 700, now=0) == 700
    assert smooth.value(source, 800, now=1) == 700  # same dict: no new sample
    assert smooth.value({}, 800, now=2) == 800  # new dict, a jump of 100


def test_unknown_passes_through_and_starts_afresh():
    smooth = SmoothedValue(Smoothing(10, 100, 0))
    assert smooth.value({}, 700, now=0) == 700
    assert smooth.value({}, None, now=5) is None
    assert smooth.value({}, 750, now=10) == 750


def test_whole_numbers_stay_whole():
    smooth = SmoothedValue(Smoothing(10, 100, 0))
    assert isinstance(smooth.value({}, 739.4, now=0), int)


def test_daily_total_holds_a_small_drop_within_the_day():
    total, day = DailyTotal(), date(2026, 12, 1)
    assert total.value(1.77, day) == 1.77
    assert total.value(1.754, day) == 1.77  # Pi restart brought back an older save
    assert total.value(1.76, day) == 1.77
    assert total.value(1.78, day) == 1.78


def test_daily_total_new_day_and_real_reset_go_through():
    total = DailyTotal()
    assert total.value(3.2, date(2026, 12, 1)) == 3.2
    assert total.value(0.0, date(2026, 12, 1)) == 0.0  # the Pi's midnight a few seconds early
    assert total.value(0.004, date(2026, 12, 2)) == 0.004
    total = DailyTotal()
    assert total.value(3.2, date(2026, 12, 1)) == 3.2
    assert total.value(3.21, date(2026, 12, 2)) == 3.21  # HA's midnight first: yesterday's last value
    assert total.value(0.0, date(2026, 12, 2)) == 0.0


def test_energy_today_sensor_never_steps_back(monkeypatch):
    state = {"afterheat_ha": {"energy_today_kwh": 1.77, "heat_kw": 1.0}}
    coordinator = Coordinator(state)
    entity = setup_platform(sensor, coordinator)["afterheat_ha_energy_today"]
    monkeypatch.setattr(sensor.dt_util, "now", lambda: __import__("datetime").datetime(2026, 12, 1, 9, 22))
    assert entity.native_value == 1.77
    coordinator.controller_state = {"afterheat_ha": {"energy_today_kwh": 1.754, "heat_kw": 1.0}}
    assert entity.native_value == 1.77


def test_controller_rpm_sensor_is_smoothed():
    coordinator = Coordinator({"actual_fan_supply_rpm": 958})
    entity = setup_platform(sensor, coordinator)["actual_fan_supply_rpm"]
    assert entity.native_value == 958
    coordinator.controller_state = {"actual_fan_supply_rpm": 962}
    assert entity.native_value == 958


def test_heat_counter_preserves_precision_and_resets():
    from hch_passivelink.state_filter import HeatCounter
    c = HeatCounter()
    assert c.value(23.001, 58) == 23.001
    assert c.value(23.003, 59) == 23.001
    assert c.value(23.004, 60) == 23.004
    assert c.value(0.0, 61) == 0
    assert c.value(None, 62) is None
    assert c.value(0.003, 63) == 0.003


def test_small_co2_jitter_but_fast_response_to_jump():
    f = SmoothedValue(SMOOTHING["co2"])
    assert [f.value({}, x, i) for i, x in enumerate([479, 481, 479, 481, 510])] == [479, 479, 479, 479, 510]
