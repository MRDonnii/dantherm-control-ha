"""Who drives the afterheat valve (Shelly or HAC1) and the opening it works as while pulsing."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from homeassistant.const import PERCENTAGE  # noqa: E402
from hch_passivelink import sensor  # noqa: E402
from hch_passivelink.climate import AfterheatClimate  # noqa: E402
from hch_passivelink.controller_entity import VALVE_INFO_KEYS, afterheat_valve_info  # noqa: E402
from hch_passivelink.sensor import AfterheatValveControlSensor, ControllerStatusSensor  # noqa: E402

KEY = "actual_afterheat_valve_percent"


class Coordinator:
    def __init__(self, state=None):
        self.data = {}
        self.controller_state = dict(state or {})
        self.controller_client = SimpleNamespace(connected=True)
        self._auxiliary_client = None
        self.client = None
        self.available = True
        self.listeners = []

    def async_add_listener(self, update_callback, context=None):
        self.listeners.append(update_callback)
        return lambda: self.listeners.remove(update_callback)

    def publish(self, state):
        self.controller_state = dict(state)
        for update_callback in list(self.listeners):
            update_callback()


BASE = {
    "afterheat_setpoint": 21, "afterheat_control_mode": "pi", "afterheat_control_active": "pi",
    "afterheat_level": 2, "afterheat_level_wanted": 1.6, "afterheat_target": 21.0,
    "afterheat_hac1_setpoint": 26, "actual_afterheat_level": 2, KEY: 20,
}
SHELLY = {
    "afterheat_actuator": "shelly", "afterheat_valve_state": "shelly", "afterheat_valve_active": True,
    "afterheat_valve_reason": "Shelly'en holder luften på 22 °C",
    KEY: 13.4, "afterheat_valve_percent": 13.4, "afterheat_valve_pulse_active": False,
    "afterheat_valve_equivalent_percent": 13.4,
}
PULSE = {
    **SHELLY, KEY: 16.0, "afterheat_valve_percent": 16.0, "afterheat_valve_pulse_active": True,
    "afterheat_valve_pulse_low_percent": 11, "afterheat_valve_pulse_high_percent": 16,
    "afterheat_valve_pulse_duty": 22.4, "afterheat_valve_equivalent_percent": 12.1,
    "afterheat_valve_pulse_period_s": 120,
}


def test_old_gateway_has_no_valve_info_and_unchanged_climate_attributes():
    assert afterheat_valve_info(BASE) is None
    attributes = AfterheatClimate(Coordinator(BASE)).extra_state_attributes
    assert set(attributes) == {
        "hac1_level", "level_wanted", "level_target", "level_max", "control_active",
        "control_reason", "control_target", "hac1_setpoint", "valve_percent",
    }


def test_shelly_steady():
    info = afterheat_valve_info({**BASE, **SHELLY})
    assert info["valve_controller"] == "shelly"
    assert info["valve_effective_percent"] == 13.4
    assert info["valve_pulse_active"] is False
    for key in ("valve_pulse_duty", "valve_pulse_low_percent", "valve_pulse_high_percent", "valve_pulse_period_s"):
        assert info[key] is None
    assert info["valve_reason"] == SHELLY["afterheat_valve_reason"]


def test_shelly_pulsing_works_as_the_equivalent_opening():
    info = afterheat_valve_info({**BASE, **PULSE})
    assert info["valve_controller"] == "shelly"
    assert info["valve_pulse_active"] is True
    assert info["valve_effective_percent"] == 12.1
    assert info["valve_equivalent_percent"] == 12.1
    assert info["valve_pulse_duty"] == 22
    assert (info["valve_pulse_low_percent"], info["valve_pulse_high_percent"]) == (11, 16)
    assert info["valve_pulse_period_s"] == 120


def test_small_duty_is_percent_and_missing_period():
    # The gateway sends percent; a duty just above the low level (0.6 %) must not become 60 %.
    state = {**BASE, **PULSE, "afterheat_valve_pulse_duty": 0.6}
    del state["afterheat_valve_pulse_period_s"]
    info = afterheat_valve_info(state)
    assert info["valve_pulse_duty"] == 1
    assert info["valve_pulse_period_s"] == 120


def test_pulse_without_equivalent_uses_the_real_opening():
    info = afterheat_valve_info({**BASE, **PULSE, "afterheat_valve_equivalent_percent": None})
    assert info["valve_effective_percent"] == 16.0


def test_starting_is_shown_as_the_shelly_taking_over():
    state = {**BASE, "afterheat_actuator": "shelly", "afterheat_valve_state": "starting",
             "afterheat_valve_reason": "Shelly'en starter", "afterheat_valve_pulse_active": True,
             "afterheat_valve_pulse_duty": 30}
    info = afterheat_valve_info(state)
    assert info["valve_controller"] == "starting"
    assert info["valve_reason"] == "Shelly'en starter"
    assert info["valve_pulse_active"] is False
    assert info["valve_pulse_duty"] is None


@pytest.mark.parametrize("valve_state", ["cooldown", "latched", "hac1", "something_new"])
def test_other_states_mean_hac1_drives(valve_state):
    state = {**BASE, "afterheat_actuator": "shelly", "afterheat_valve_state": valve_state,
             "afterheat_valve_reason": "Shelly'en er koblet fra"}
    info = afterheat_valve_info(state)
    assert info["valve_controller"] == "hac1"
    assert info["valve_effective_percent"] == 20
    # A Shelly is set up, so HAC1 driving is a takeover; its reason is kept for the warning.
    assert info["valve_shelly_configured"] is True
    assert info["valve_takeover"] is True
    assert info["valve_reason"] == "Shelly'en er koblet fra"


def test_cooldown_takeover_carries_handback_reason_and_retry():
    state = {**BASE, "afterheat_actuator": "shelly", "afterheat_valve_state": "cooldown",
             "afterheat_valve_reason": "Shelly svarer ikke · HAC1 styrer 4 min endnu",
             "afterheat_valve_handback_reason": "Shelly svarer ikke", "afterheat_valve_retry_seconds": 212.6,
             "afterheat_valve_relay_ok": True, "afterheat_shelly_online": False}
    info = afterheat_valve_info(state)
    assert info["valve_takeover"] is True
    assert info["valve_handback_reason"] == "Shelly svarer ikke"
    assert info["valve_retry_seconds"] == 212
    assert (info["valve_relay_ok"], info["valve_shelly_online"]) == (True, False)


def test_shelly_driving_reports_relay_and_online_but_no_takeover():
    info = afterheat_valve_info({**BASE, **SHELLY, "afterheat_valve_relay_ok": True, "afterheat_shelly_online": True,
                                 "afterheat_valve_handback_reason": "gammel fejl"})
    assert info["valve_takeover"] is False
    assert info["valve_shelly_configured"] is True
    assert (info["valve_relay_ok"], info["valve_shelly_online"]) == (True, True)
    assert info["valve_handback_reason"] == "gammel fejl"


@pytest.mark.parametrize("extra", [
    {"afterheat_actuator": "hac1", "afterheat_shelly_host": "10.0.0.5"},  # switched off in the settings
    {"afterheat_shelly_host": ""},  # no actuator key, no host
    {},
])
def test_hac1_without_a_shelly_is_not_a_takeover(extra):
    state = {**BASE, "afterheat_valve_state": "hac1", "afterheat_valve_reason": "HAC1 styrer ventilen",
             "afterheat_valve_handback_reason": "x", "afterheat_valve_retry_seconds": 30,
             "afterheat_valve_relay_ok": None, **extra}
    info = afterheat_valve_info(state)
    assert info["valve_controller"] == "hac1"
    assert info["valve_shelly_configured"] is False
    assert info["valve_takeover"] is False
    for key in ("valve_reason", "valve_handback_reason", "valve_retry_seconds", "valve_relay_ok", "valve_shelly_online"):
        assert info[key] is None


def test_shelly_host_without_actuator_key_counts_as_configured():
    info = afterheat_valve_info({**BASE, "afterheat_valve_state": "latched", "afterheat_shelly_host": " 10.0.0.5 "})
    assert info["valve_shelly_configured"] is True
    assert info["valve_takeover"] is True


def test_actuator_hac1_wins_over_a_stale_shelly_state():
    info = afterheat_valve_info({**BASE, **PULSE, "afterheat_actuator": "hac1"})
    assert info["valve_controller"] == "hac1"
    assert info["valve_pulse_active"] is False


def test_percentages_are_clamped():
    info = afterheat_valve_info({**BASE, **PULSE, "afterheat_valve_equivalent_percent": 140,
                                 "afterheat_valve_pulse_low_percent": -3})
    assert info["valve_effective_percent"] == 100
    assert info["valve_pulse_low_percent"] == 0


def test_climate_carries_the_valve_info_unrecorded():
    attributes = AfterheatClimate(Coordinator({**BASE, **PULSE})).extra_state_attributes
    assert attributes["valve_controller"] == "shelly"
    assert attributes["valve_effective_percent"] == 12.1
    assert attributes["valve_percent"] == 16.0  # the raw opening stays as it is
    assert VALVE_INFO_KEYS <= set(attributes)
    assert VALVE_INFO_KEYS <= AfterheatClimate._unrecorded_attributes


def test_valve_sensor_keeps_raw_state_with_effective_attributes():
    coordinator = Coordinator({**BASE, **PULSE})
    valve = ControllerStatusSensor(coordinator, KEY, "Eftervarme ventil", PERCENTAGE, "mdi:valve")
    assert valve.native_value == 16.0
    assert valve.extra_state_attributes == {"controller": "shelly", "effective_percent": 12.1, "pulse_active": True}
    assert set(valve.extra_state_attributes) <= ControllerStatusSensor._unrecorded_attributes
    coordinator.publish(BASE)
    assert valve.extra_state_attributes is None


@pytest.mark.parametrize(("valve_state", "expected"), [
    ("shelly", "shelly"), ("starting", "starting"), ("hac1", "hac1"), ("cooldown", "hac1"), ("latched", "hac1"),
])
def test_valve_control_sensor_value(valve_state, expected):
    entity = AfterheatValveControlSensor(Coordinator({**BASE, "afterheat_actuator": "shelly",
                                                       "afterheat_valve_state": valve_state}))
    assert entity.native_value == expected
    assert entity.options == ["shelly", "starting", "hac1"]
    assert entity.extra_state_attributes["valve_state"] == valve_state


def test_valve_control_sensor_is_created_only_when_reported():
    coordinator = Coordinator(BASE)
    entry = SimpleNamespace(runtime_data=coordinator, async_on_unload=lambda unload: None)
    batches = []
    asyncio.run(sensor.async_setup_entry(None, entry, lambda entities: batches.append(list(entities))))
    created = lambda: [e for batch in batches for e in batch if e.key == "afterheat_valve_state"]  # noqa: E731
    assert created() == []
    coordinator.publish({**BASE, **SHELLY})
    assert len(created()) == 1
    assert created()[0].native_value == "shelly"
