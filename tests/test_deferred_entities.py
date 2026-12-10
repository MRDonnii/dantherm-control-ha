import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from hch_passivelink import binary_sensor, number, sensor  # noqa: E402
from hch_passivelink.entity import HCP4_KEYS, OPTIONAL_CONTROLLER_KEYS  # noqa: E402

PASSIVE_SENSOR_KEYS = {
    "extract_fan_percent", "supply_fan_percent", "fan_control_delta",
    "afterheat_raw", "operating_mode", "current_level",
}
PASSIVE_BINARY_KEYS = {"fireplace", "standby"}


class Coordinator:
    def __init__(self, *, controller: bool = True):
        self.available = True
        self.client = None  # the HAC1 bus client; not an Mk2Client, so the MK1 entity set
        self.data = {}
        self.controller_state = {}
        self.controller_client = SimpleNamespace(connected=True) if controller else None
        self._auxiliary_client = None
        self.listeners = []

    def async_add_listener(self, update_callback, context=None):
        self.listeners.append(update_callback)
        return lambda: self.listeners.remove(update_callback)

    def publish(self, **values):
        self.data = {**self.data, **values}
        self._notify()

    def publish_controller(self, **values):
        self.controller_state = {**self.controller_state, **values}
        self._notify()

    def _notify(self):
        for update_callback in list(self.listeners):
            update_callback()


def setup_platform(module, coordinator):
    unloaders = []
    entry = SimpleNamespace(runtime_data=coordinator, async_on_unload=unloaders.append)
    batches = []
    asyncio.run(module.async_setup_entry(None, entry, lambda entities: batches.append(list(entities))))
    return batches, unloaders


def keys(batches):
    return [entity.key for batch in batches for entity in batch]


def test_hcp4_sensors_wait_for_first_value_when_pi_is_master():
    coordinator = Coordinator()
    batches, unloaders = setup_platform(sensor, coordinator)
    created = keys(batches)
    assert not PASSIVE_SENSOR_KEYS & set(created)
    assert not OPTIONAL_CONTROLLER_KEYS & set(created)
    assert "outdoor_temperature" in created and "active_master" in created

    coordinator.publish(extract_fan_percent=55, supply_fan_percent=43, fan_control_delta=-12.0)
    created = keys(batches)
    assert {"extract_fan_percent", "supply_fan_percent", "fan_control_delta"} <= set(created)
    assert not {"afterheat_raw", "operating_mode", "current_level"} & set(created)

    coordinator.publish(afterheat_raw=0, operating_mode="manual_2", current_level="level_2")
    coordinator.publish(extract_fan_percent=25, supply_fan_percent=13)
    created = keys(batches)
    assert PASSIVE_SENSOR_KEYS <= set(created)
    assert len(created) == len(set(created))
    assert len(unloaders) == 1


def test_hcp4_binary_sensors_wait_for_first_value_when_pi_is_master():
    coordinator = Coordinator()
    batches, _ = setup_platform(binary_sensor, coordinator)
    created = keys(batches)
    assert not PASSIVE_BINARY_KEYS & set(created)
    assert {"night_mode", "bypass_active", "hcp4_detected"} <= set(created)

    coordinator.publish(fireplace=False, standby=False)
    created = keys(batches)
    assert PASSIVE_BINARY_KEYS <= set(created)
    assert len(created) == len(set(created))


def test_values_already_present_at_setup_are_added_at_once():
    coordinator = Coordinator()
    coordinator.data = {"extract_fan_percent": 85, "supply_fan_percent": 73}
    batches, _ = setup_platform(sensor, coordinator)
    created = keys(batches)
    assert {"extract_fan_percent", "supply_fan_percent"} <= set(created)
    assert not {"fan_control_delta", "operating_mode"} & set(created)


def test_without_pi_everything_is_created_at_setup():
    coordinator = Coordinator(controller=False)
    sensors, unloaders = setup_platform(sensor, coordinator)
    binaries, _ = setup_platform(binary_sensor, coordinator)
    assert PASSIVE_SENSOR_KEYS <= set(keys(sensors))
    assert PASSIVE_BINARY_KEYS <= set(keys(binaries))
    # Only the HRC2 room sensor waits; it has no value without an HRC2 remote.
    assert "room_temperature" not in keys(sensors)
    assert len(unloaders) == 1 and len(coordinator.listeners) == 1


def test_pi_optional_sensors_wait_for_a_reported_value():
    coordinator = Coordinator()
    batches, _ = setup_platform(sensor, coordinator)
    assert not OPTIONAL_CONTROLLER_KEYS & set(keys(batches))

    coordinator.publish_controller(hcp4_last_foreign_write_age=None, actual_afterheat_valve_percent=None)
    assert not OPTIONAL_CONTROLLER_KEYS & set(keys(batches))

    coordinator.publish_controller(actual_afterheat_valve_percent=40)
    created = keys(batches)
    assert "actual_afterheat_valve_percent" in created
    assert "hcp4_last_foreign_write_age" not in created

    coordinator.publish_controller(hcp4_last_foreign_write_age=12)
    created = keys(batches)
    assert "hcp4_last_foreign_write_age" in created
    # Filter values from HCH5 Control 1.4.3 arrive later on older Pis.
    coordinator.publish_controller(filter_power_change_percent=-1.5, filter_hours_since_change=2,
                                   extract_rooms_temperature=23.0, extract_duct_loss_k=3.0,
                                   extract_duct_loss_percent=23.1, cool_boost_remaining_seconds=0,
                                   afterheat_valve_state="hac1", afterheat_model_state="ready",
                                   afterheat_model_progress_percent=100)
    created = keys(batches)
    assert OPTIONAL_CONTROLLER_KEYS <= set(created)
    assert len(created) == len(set(created))


def test_listener_is_removed_on_unload_and_stops_adding():
    coordinator = Coordinator()
    batches, unloaders = setup_platform(sensor, coordinator)
    assert len(coordinator.listeners) == 1
    unloaders[0]()
    assert not coordinator.listeners
    coordinator.publish(extract_fan_percent=55)
    assert "extract_fan_percent" not in keys(batches)


def standby_sensor(state):
    coordinator = Coordinator()
    coordinator.controller_state = state
    return sensor.ControllerStatusSensor(coordinator, "standby_remaining_seconds", "x", "s", "mdi:power-sleep")


def test_standby_remaining_is_zero_while_the_unit_is_on():
    assert standby_sensor({"standby_active": False, "standby_remaining_seconds": None}).native_value == 0
    assert standby_sensor({"standby_active": False, "standby_remaining_seconds": 0}).native_value == 0


def test_standby_remaining_keeps_the_pi_value_when_it_is_off():
    assert standby_sensor({"standby_active": True, "standby_remaining_seconds": 120}).native_value == 120
    assert standby_sensor({"standby_active": True, "standby_remaining_seconds": None}).native_value is None
    assert standby_sensor({"standby_remaining_seconds": None}).native_value is None


def test_hcp4_key_sets_match_the_declared_descriptions():
    described = {description.key for description in sensor.DESCRIPTIONS}
    described |= {description.key for description in binary_sensor.DESCRIPTIONS}
    assert HCP4_KEYS <= described
    # The valve control sensor is its own enum entity, not a plain status sensor.
    assert OPTIONAL_CONTROLLER_KEYS <= {spec[0] for spec in sensor.CONTROLLER_SENSOR_SPECS} | {"afterheat_valve_state", "afterheat_model_state", "afterheat_model_progress_percent"}


def test_house_temperature_waits_for_an_hrc2_value():
    coordinator = Coordinator()
    batches, _ = setup_platform(sensor, coordinator)
    assert "room_temperature" not in keys(batches)
    coordinator.publish(room_temperature=None, room_sensor_missing=True)
    assert "room_temperature" not in keys(batches)
    coordinator.publish(room_temperature=21.9, room_sensor_missing=False)
    assert keys(batches).count("room_temperature") == 1


def test_house_temperature_source_is_gone_only_when_the_unit_says_so():
    coordinator = Coordinator()
    batches, _ = setup_platform(sensor, coordinator)
    coordinator.publish(room_temperature=21.9)
    room = next(e for batch in batches for e in batch if e.key == "room_temperature")
    assert room.source_gone is False
    coordinator.publish(room_sensor_missing=True)
    assert room.source_gone is True
    outdoor = next(e for batch in batches for e in batch if e.key == "outdoor_temperature")
    assert outdoor.source_gone is None


def fan_setting_keys(batches):
    return [e.key for batch in batches for e in batch if isinstance(e, number.FanSettingNumber)]


def test_four_step_settings_wait_for_four_steps():
    coordinator = Coordinator()
    coordinator.controller_state = {"fan_step_count": 6, "fan_settings": {"extract": 70}}
    batches, _ = setup_platform(number, coordinator)
    assert fan_setting_keys(batches) == []
    setting = next(iter(number.FAN_SETTINGS))
    probe = number.FanSettingNumber(coordinator, *setting)
    assert probe.source_gone is True

    coordinator.publish_controller(fan_step_count=4)
    created = fan_setting_keys(batches)
    assert len(created) == len(number.FAN_SETTINGS) == len(set(created))
    assert probe.source_gone is False
    # Other numbers are created at setup as before.
    assert len(keys(batches)) > len(created)


def test_four_step_settings_are_not_orphans_on_an_old_pi():
    coordinator = Coordinator()
    probe = number.FanSettingNumber(coordinator, *number.FAN_SETTINGS[0])
    assert probe.source_gone is False
