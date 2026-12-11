"""Hardware profile (gateway 1.14.0-beta.29+): only an explicit "no" hides entities."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from test_afterheat_control import Coordinator, setup_platform  # noqa: E402

from hch_passivelink import binary_sensor, button, climate, select, sensor  # noqa: E402
from hch_passivelink.hardware import profile_signature  # noqa: E402


@pytest.fixture(autouse=True)
def event_loop_for_entities():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    loop.close()


BASE = {
    "afterheat_control_mode": "pi",
    "afterheat_setpoint": 21,
    "afterheat_ha": {"algorithm": "x"},
    "afterheat_model_progress_percent": 50,
    "afterheat_valve_crack_test": {"status": "done"},
    "afterheat_valve_seat_leak": False,
    "afterheat_frost_lock": False,
    "actual_afterheat": False,
    "actual_afterheat_setpoint": 21,
    "afterheat_lift": 3,
    "co2": 700,
}
AFTERHEAT_CONTROLLER = {
    "afterheat_control_mode", "afterheat_level", "afterheat_ha_algorithm", "afterheat_model_progress_percent",
    "afterheat_valve_crack_test", "afterheat_valve_seat_leak", "afterheat_frost_lock", "actual_afterheat",
    "actual_afterheat_setpoint", "afterheat_lift", "valve_crack_test_start", "valve_crack_test_stop",
    "afterheat_model_relearn",
}


def everything(coordinator):
    entities = {}
    for module in (sensor, binary_sensor, button, select, climate):
        entities.update(setup_platform(module, coordinator))
    return entities


def passive_keys(coordinator):
    return {**setup_platform(sensor, coordinator), **setup_platform(binary_sensor, coordinator)}


def test_unknown_detecting_yes_fault_keep_everything():
    reference = set(everything(Coordinator(dict(BASE))))
    assert reference >= AFTERHEAT_CONTROLLER | {"afterheat_setpoint"}
    for value in ("detecting", "yes", "fault"):
        state = {**BASE, "hw_afterheat": value, "hw_hac1": value if value != "yes" else "yes"}
        assert set(everything(Coordinator(state))) >= reference


def test_no_afterheat_hides_all_afterheat_entities():
    plain = set(everything(Coordinator(dict(BASE))))
    hidden = set(everything(Coordinator({**BASE, "hw_afterheat": "no"})))
    gone = plain - hidden
    assert {"afterheat_setpoint", "valve_crack_test_start", "valve_crack_test_stop", "afterheat_model_relearn",
            "afterheat_valve_crack_test", "afterheat_valve_seat_leak", "afterheat_frost_lock",
            "actual_afterheat", "actual_afterheat_setpoint", "afterheat_lift",
            "afterheat_control_mode"} <= gone
    assert not [key for key in hidden if key.startswith(("afterheat", "actual_afterheat", "heating_coil_"))]
    assert "hac1_connected" not in hidden
    assert "mode" in hidden  # other entities stay


def test_no_hac1_only_hides_bus_entities_and_keeps_afterheat_control():
    state = {**BASE, "hw_afterheat": "yes", "hw_afterheat_valve": "shelly", "hw_hac1": "no"}
    keys = set(everything(Coordinator(state)))
    assert not {"co2", "air_quality_index", "hac1_connected", "heating_coil_after_temperature",
                "heating_coil_before_temperature", "heating_coil_air_delta", "afterheat_room_setpoint",
                "afterheat_extract_setpoint", "afterheat_active"} & keys
    assert {"valve_crack_test_start", "afterheat_model_relearn", "actual_afterheat", "afterheat_frost_lock"} <= keys
    assert "afterheat_setpoint" in keys  # the thermostat (controller entity) stays


def test_hac1_fault_keeps_bus_entities():
    keys = set(everything(Coordinator({**BASE, "hw_hac1": "fault"})))
    assert {"co2", "hac1_connected"} <= keys


def test_diagnostic_sensors_only_when_fields_exist():
    assert not {"hw_profile_text", "afterheat_shelly_firmware"} & set(setup_platform(sensor, Coordinator(dict(BASE))))
    state = {**BASE, "hw_profile_text": "Eftervarme med Shelly-ventil", "hw_afterheat": "yes", "hw_hac1": "no",
             "hw_water_sensors": "yes", "hw_afterheat_valve": "shelly", "afterheat_shelly_firmware": None}
    sensors = setup_platform(sensor, Coordinator(state))
    assert sensors["hw_profile_text"].native_value == "Eftervarme med Shelly-ventil"
    attributes = sensors["hw_profile_text"].extra_state_attributes
    assert attributes["hw_hac1"] == "no" and attributes["hw_afterheat_valve"] == "shelly"
    assert sensors["afterheat_shelly_firmware"].native_value is None
    assert sensors["afterheat_shelly_firmware"].has_data
    assert sensors["hw_profile_text"].name == "Anlæggets udstyr"
    assert sensors["afterheat_shelly_firmware"].name == "Shelly-ventil: firmware"


def test_signature_is_sticky_and_detects_changes():
    assert profile_signature({}) == (False, False)
    assert profile_signature({"hw_afterheat": "no"}) == (True, False)
    assert profile_signature({}, (True, True)) == (True, True)  # state gone while disconnected: no flip
    assert profile_signature({"hw_afterheat": "yes", "hw_hac1": "detecting"}, (True, True)) == (False, False)


def test_duct_temperature_sensors():
    keys = {"extract_duct_onewire_temperature", "extract_air_temperature", "extract_temp_raw", "duct_t3_offset_suggested_k"}
    assert not keys & set(setup_platform(sensor, Coordinator(dict(BASE))))  # older gateway: none
    state = {**BASE, "extract_duct_onewire_temperature": 19.456, "extract_duct_onewire_status": "ok",
             "extract_duct_onewire_age_seconds": 3, "extract_air_temperature": 20.1,
             "extract_air_temperature_source": "onewire_extract_duct", "extract_temp_raw": 19.2,
             "duct_t3_offset_suggested_k": None, "duct_t3_offset_samples": 5,
             "duct_t3_offset_samples_needed": 30, "duct_t3_offset_learning": True}
    sensors = setup_platform(sensor, Coordinator(state))
    assert keys <= set(sensors)
    duct = sensors["extract_duct_onewire_temperature"]
    assert duct.name == "Udsugningskanal temperatur" and duct.native_value == 19.46
    assert duct.extra_state_attributes == {"status": "ok", "alder": 3}
    assert sensors["extract_air_temperature"].extra_state_attributes == {"kilde": "onewire_extract_duct"}
    assert sensors["extract_temp_raw"].name == "T3 rå (anlæg)" and sensors["extract_temp_raw"].native_value == 19.2
    offset = sensors["duct_t3_offset_suggested_k"]
    assert offset.native_value is None and offset.has_data and offset.name == "T3 afvigelse forslag"
    assert offset.extra_state_attributes == {"samples": 5, "needed": 30, "learning": True}


def test_extract_temperature_kilde_and_fallback_warning():
    from hch_passivelink.coordinator import PassiveLinkCoordinator  # noqa: F401
    assert "extract_air_fallback" not in passive_keys(Coordinator(dict(BASE)))  # older gateway: none
    state = {**BASE, "extract_air_fallback": True, "extract_air_status": "stale"}
    entities = passive_keys(Coordinator(state))
    warning = entities["extract_air_fallback"]
    assert warning.name == "Udsugningsføler: bruger T3 i stedet"
    assert warning.is_on is True
    assert warning.extra_state_attributes == {"extract_air_status": "stale"}
    ok = passive_keys(Coordinator({**BASE, "extract_air_fallback": False, "extract_air_status": "ok"}))["extract_air_fallback"]
    assert ok.is_on is False and ok.extra_state_attributes == {"extract_air_status": "ok"}
    coordinator = Coordinator(dict(BASE))
    coordinator.data = {"extract_temperature": 21.4, "extract_air_source": "onewire_extract_duct"}
    t3 = passive_keys(coordinator)["extract_temperature"]
    assert t3.extra_state_attributes == {"kilde": "onewire_extract_duct"}
