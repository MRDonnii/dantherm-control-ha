"""Pressure meter indoor/outdoor and controlled overpressure (HCH5 Control 1.14.0-beta.42+)."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass  # noqa: E402

from hch_passivelink import number, sensor, switch  # noqa: E402
from hch_passivelink.number import OverpressureTargetNumber  # noqa: E402
from hch_passivelink.sensor import HousePressureSensor  # noqa: E402
from hch_passivelink.switch import OverpressureSwitch  # noqa: E402

# What a Pi without a pressure meter reports: the settings, but no value.
NO_METER = {
    "overpressure_enabled": False, "overpressure_target_pa": 3.0, "overpressure_max_minutes": 30,
    "house_pressure_invert": False, "house_pressure_pa": None, "house_pressure_10s_pa": None,
    "house_pressure_status": "no_bus", "overpressure_status": "off", "overpressure_text": "Slået fra.",
}
METER = {
    **NO_METER, "house_pressure_pa": 2.87, "house_pressure_10s_pa": 3.12, "house_pressure_temperature": 21.4,
    "house_pressure_status": "ok", "house_pressure_sensor": "SDP8xx på 0x25 (±125 Pa)",
    "house_pressure_inverted": False, "house_pressure_age_seconds": 0.6,
    "overpressure_active": True, "overpressure_status": "holding", "overpressure_supply_percent": 52,
    "overpressure_text": "Holder 3,0 Pa. Måler 3,1 Pa, mål 3,0 Pa, indblæsning 52 %.",
    "overpressure_remaining_seconds": 1500,
}


class Coordinator:
    def __init__(self, state=None):
        self.available = True
        self.client = None
        self.data = {}
        self.controller_state = dict(state or {})
        self.controller_client = SimpleNamespace(connected=True)
        self._auxiliary_client = None
        self.listeners = []
        self.sent = []

    def async_add_listener(self, update_callback, context=None):
        self.listeners.append(update_callback)
        return lambda: self.listeners.remove(update_callback)

    def publish_controller(self, **values):
        self.controller_state = {**self.controller_state, **values}
        for update_callback in list(self.listeners):
            update_callback()

    async def async_controller_command(self, patch):
        self.sent.append(patch)


def setup(module, coordinator):
    entry = SimpleNamespace(runtime_data=coordinator, async_on_unload=lambda _unload: None)
    batches = []
    asyncio.run(module.async_setup_entry(None, entry, lambda entities: batches.append(list(entities))))
    return batches


def created(batches, cls):
    return [entity for batch in batches for entity in batch if isinstance(entity, cls)]


@pytest.mark.parametrize("module, cls", [
    (sensor, HousePressureSensor), (switch, OverpressureSwitch), (number, OverpressureTargetNumber),
])
def test_created_only_when_the_meter_has_a_value(module, cls):
    coordinator = Coordinator(NO_METER)
    batches = setup(module, coordinator)
    assert created(batches, cls) == []  # no meter: no entity
    coordinator.publish_controller(**METER)
    assert len(created(batches, cls)) == 1
    coordinator.publish_controller(house_pressure_pa=2.5)
    assert len(created(batches, cls)) == 1  # created once


def test_old_pi_without_the_feature_gets_nothing():
    coordinator = Coordinator({"balance_enabled": True})
    for module, cls in ((sensor, HousePressureSensor), (switch, OverpressureSwitch), (number, OverpressureTargetNumber)):
        assert created(setup(module, coordinator), cls) == []


def test_pressure_sensor():
    entity = HousePressureSensor(Coordinator(METER))
    assert entity.available and entity.native_value == 2.87
    assert entity.device_class == SensorDeviceClass.PRESSURE and entity.state_class == SensorStateClass.MEASUREMENT
    assert entity.native_unit_of_measurement == "Pa" and entity.suggested_display_precision == 2
    assert entity.unique_id == "hch5_pi_controller_house_pressure_pa"
    attributes = entity.extra_state_attributes
    assert attributes["middel_10s_pa"] == 3.12 and attributes["maaler_temperatur"] == 21.4
    assert attributes["maaler"] == "SDP8xx på 0x25 (±125 Pa)"
    assert "kompenseret" not in attributes
    entity.coordinator.controller_state.update({
        "house_pressure_compensated": True,
        "house_pressure_raw_pa": 3.07,
        "house_pressure_stack_offset_pa": 0.2,
        "house_pressure_stack_height_m": 0.25,
        "house_pressure_zero_offset_pa": 0.0,
    })
    comp_attrs = entity.extra_state_attributes
    assert comp_attrs["kompenseret"] is True
    assert comp_attrs["ra_maaling_pa"] == 3.07 and comp_attrs["skorstenseffekt_pa"] == 0.2
    entity.coordinator.controller_state["house_pressure_pa"] = None
    assert not entity.available  # the meter stopped answering


def test_switch_and_target_send_to_the_pi():
    coordinator = Coordinator(METER)
    entity = OverpressureSwitch(coordinator)
    assert entity.available and entity.is_on is False
    assert entity.extra_state_attributes["status"].startswith("Holder 3,0 Pa")
    assert entity.extra_state_attributes["indblaesning_pct"] == 52
    asyncio.run(entity.async_turn_on())
    target = OverpressureTargetNumber(coordinator)
    assert (target.native_min_value, target.native_max_value, target.native_step) == (1, 5, 0.5)
    assert target.native_value == 3.0 and target.native_unit_of_measurement == "Pa"
    asyncio.run(target.async_set_native_value(2.5))
    assert coordinator.sent == [{"overpressure_enabled": True}, {"overpressure_target_pa": 2.5}]
