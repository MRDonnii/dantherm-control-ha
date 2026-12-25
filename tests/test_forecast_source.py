import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

import pytest  # noqa: E402

pytest.importorskip("homeassistant")
from hch_passivelink.forecast_source import forecast_signals, number, resolve_entity  # noqa: E402


def state(value):
    return SimpleNamespace(state=value)


def test_entity_resolution_default_cleared_and_chosen():
    exists = {"sensor.dmi"}.__contains__
    assert resolve_entity({}, "k", "sensor.dmi", exists) == "sensor.dmi"
    assert resolve_entity({}, "k", "sensor.other", exists) is None
    assert resolve_entity({"k": ""}, "k", "sensor.dmi", exists) is None
    assert resolve_entity({"k": "sensor.mine"}, "k", "sensor.dmi", exists) == "sensor.mine"


def test_numbers_outside_the_range_are_unknown():
    assert number(state("26.3")) == 26.3
    assert number(state("unknown")) is None
    assert number(state("99")) is None
    assert number(None) is None


def test_signals_for_the_pi_carry_only_the_forecast():
    states = {"sensor.f": state("26.3"), "sensor.t": state("unknown"), "zone.home": state("0"),
              "alarm_control_panel.a": state("armed_away")}
    assert forecast_signals(states.get, "sensor.f", "sensor.t") == {"forecast_high_c": 26.3, "today_high_c": None}
    assert forecast_signals(states.get, None, None) == {}


def test_heating_supply_signals_only_for_chosen_entities():
    from hch_passivelink.forecast_source import water_number, water_signals
    states = {"sensor.supply": state("50.94"), "sensor.wanted": state("unavailable")}
    assert water_signals(states.get, None, None) == {}
    assert water_signals(states.get, "sensor.supply", None) == {"heating_supply_c": 50.94}
    assert water_signals(states.get, "sensor.supply", "sensor.wanted") == {
        "heating_supply_c": 50.94, "heating_supply_wanted_c": None}
    assert water_number(state("120")) is None
    assert water_number(state("4")) is None
    assert water_number(None) is None


def test_heating_supply_only_in_celsius():
    from hch_passivelink.forecast_source import water_number

    def with_unit(value, unit):
        return SimpleNamespace(state=value, attributes={"unit_of_measurement": unit})
    assert water_number(with_unit("50.9", "°C")) == 50.9
    assert water_number(with_unit("122", "°F")) == 50.0
    assert water_number(with_unit("323.15", "K")) is None  # an unknown unit is not guessed
    assert water_number(SimpleNamespace(state="50.9", attributes={})) == 50.9


def test_pump_running_from_on_off_text_speed_or_flow():
    from hch_passivelink.forecast_source import pump_running, water_signals

    def with_unit(value, unit):
        return SimpleNamespace(state=value, attributes={"unit_of_measurement": unit})
    for text in ("on", "Til", "Kører", "1", "1.0"):
        assert pump_running(state(text)) is True
    for text in ("off", "Fra", "Standby", "stoppet", "0"):
        assert pump_running(state(text)) is False
    # Unknown is never "stopped": the valve goes on as without the sensor.
    for text in ("unavailable", "unknown", "None", "255", "nan", "-1", ""):
        assert pump_running(state(text)) is None
    assert pump_running(None) is None
    assert pump_running(with_unit("2100", "rpm")) is True
    assert pump_running(with_unit("0", "%")) is False
    assert pump_running(with_unit("0.0", "L/h")) is False
    assert pump_running(with_unit("0", "W")) is None  # a power does not tell
    states = {"sensor.pump": state("Fra")}
    assert water_signals(states.get, None, None, "sensor.pump") == {"heating_pump_running": False}
    assert water_signals(states.get, None, None, "sensor.gone") == {"heating_pump_running": None}
