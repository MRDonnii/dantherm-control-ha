"""Frost source, fan fault, seat leak, crack test sensor and the patch buttons."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from test_afterheat_control import Coordinator, setup_platform  # noqa: E402

from hch_passivelink import binary_sensor, button, sensor  # noqa: E402


@pytest.fixture(autouse=True)
def event_loop_for_entities():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    loop.close()


STATE = {
    "afterheat_control_mode": "pi",
    "actual_unit_frost_source": None,
    "actual_unit_frost_fan_fault": False,
    "afterheat_valve_seat_leak": True,
    "afterheat_valve_seat_leak_text": "Ventilen lukker ikke helt",
    "afterheat_valve_crack_test": {"status": "done", "step": 3, "reason": None, "suggestion": "8 %", "results": [{"p": 8}]},
}


def test_sensors_and_binary_sensors():
    coordinator = Coordinator(STATE)
    sensors = setup_platform(sensor, coordinator)
    assert sensors["actual_unit_frost_source"].native_value is None
    assert sensors["afterheat_valve_crack_test"].native_value == "done"
    assert sensors["afterheat_valve_crack_test"].extra_state_attributes["suggestion"] == "8 %"
    binaries = setup_platform(binary_sensor, coordinator)
    assert binaries["actual_unit_frost_fan_fault"].is_on is False
    assert binaries["afterheat_valve_seat_leak"].is_on is True
    assert binaries["afterheat_valve_seat_leak"].extra_state_attributes["text"] == "Ventilen lukker ikke helt"


def test_older_gateway_creates_nothing():
    coordinator = Coordinator({"afterheat_control_mode": "pi"})
    assert "afterheat_valve_crack_test" not in setup_platform(sensor, coordinator)
    assert "afterheat_valve_seat_leak" not in setup_platform(binary_sensor, coordinator)


def test_buttons_post_patches():
    coordinator = Coordinator(STATE)
    sent = []

    async def command(patch):
        sent.append(patch)

    coordinator.async_controller_command = command
    buttons = setup_platform(button, coordinator)
    for key in ("valve_crack_test_start", "valve_crack_test_stop", "afterheat_model_relearn"):
        asyncio.run(buttons[key].async_press())
    assert sent == [{"afterheat_valve_crack_test": "start"}, {"afterheat_valve_crack_test": "stop"}, {"afterheat_model_relearn": True}]


def test_crack_test_refused_and_dict_suggestion():
    state = {
        **STATE,
        "afterheat_valve_crack_test": {
            "status": "refused",
            "step": None,
            "reason": "For koldt udenfor",
            "blocked_reason": "Frostsikring aktiv",
            "suggestion": {"crack_percent": 12.0, "text": "Ventilen åbner omkring 12 %"},
            "results": [],
        },
    }
    sensors = setup_platform(sensor, Coordinator(state))
    crack = sensors["afterheat_valve_crack_test"]
    assert crack.native_value == "refused"
    assert crack.extra_state_attributes["suggestion"] == "Ventilen åbner omkring 12 %"
    assert crack.extra_state_attributes["blocked_reason"] == "Frostsikring aktiv"
