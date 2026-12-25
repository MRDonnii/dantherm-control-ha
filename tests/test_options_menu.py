import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

import pytest  # noqa: E402

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from hch_passivelink.config_flow import PassiveLinkOptionsFlow  # noqa: E402

TRANSLATIONS = Path(__file__).parents[1] / "custom_components/hch_passivelink/translations"


def _flow(options):
    flow = PassiveLinkOptionsFlow(SimpleNamespace(data={}, options=options))
    shown = {}
    flow.async_show_menu = lambda **kwargs: shown.update(kwargs) or kwargs
    flow.async_show_form = lambda **kwargs: shown.update(kwargs) or kwargs
    return flow, shown


def test_rooms_and_settings_are_only_pointed_to_the_webui():
    flow, shown = _flow({"controller_host": "10.0.0.5", "controller_port": 8080,
                         "smart_rooms": [{"name": "Bad", "humidity": "sensor.bad"}]})
    asyncio.run(flow.async_step_controller_menu())
    assert shown["menu_options"] == ["controller_sensors", "rooms_info", "webui_info", "finish_controller"]
    asyncio.run(flow.async_step_rooms_info())
    assert shown["step_id"] == "rooms_info"
    assert shown["description_placeholders"] == {"url": "http://10.0.0.5:8080/#/rooms", "count": "1"}
    asyncio.run(flow.async_step_webui_info())
    assert shown["description_placeholders"]["url"] == "http://10.0.0.5:8080/#/settings"
    # No room editing steps are left in the integration.
    for step in ("rooms_menu", "add_room", "edit_room", "remove_room", "controller_settings", "fan_profiles"):
        assert not hasattr(flow, f"async_step_{step}")


def test_old_rooms_are_kept_unchanged_when_options_are_saved():
    flow, _shown = _flow({"smart_rooms": [{"name": "Bad", "humidity": "sensor.bad"}]})
    flow.async_create_entry = lambda **kwargs: kwargs
    result = asyncio.run(flow.async_step_finish_controller())
    assert result["data"]["smart_rooms"][0]["name"] == "Bad"


@pytest.mark.parametrize("lang", ["da", "en"])
def test_translations_cover_the_menu(lang):
    steps = json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))["options"]["step"]
    assert set(steps["controller_menu"]["menu_options"]) == {"controller_sensors", "rooms_info", "webui_info", "finish_controller"}
    assert "{url}" in steps["rooms_info"]["description"]
    assert "rooms_menu" not in steps and "controller_settings" not in steps


def test_forecast_entities_default_and_can_be_cleared():
    flow, shown = _flow({"controller_host": "10.0.0.5"})
    states = {"sensor.dmi_vejr_hojeste_temperatur_naeste_dogn_ensemble_90": SimpleNamespace(state="25")}
    flow.hass = SimpleNamespace(states=SimpleNamespace(get=states.get, async_all=lambda _domain: []))
    flow._pending = {}
    asyncio.run(flow.async_step_controller_sensors())
    suggested = {str(key): key.description.get("suggested_value") for key in shown["data_schema"].schema}
    assert suggested["forecast_high_entity"] == "sensor.dmi_vejr_hojeste_temperatur_naeste_dogn_ensemble_90"
    assert suggested["today_high_entity"] is None  # the default does not exist here
    assert "home_away_entity" not in suggested  # removed with the occupancy rules
    flow.async_step_controller_menu = lambda: asyncio.sleep(0)
    asyncio.run(flow.async_step_controller_sensors({"today_high_entity": "sensor.mine"}))
    assert flow._pending["forecast_high_entity"] == ""  # cleared: not sent, the default is not picked again
    assert flow._pending["today_high_entity"] == "sensor.mine"
    assert "home_away_entity" not in flow._pending


@pytest.mark.parametrize("lang", ["da", "en"])
def test_translations_cover_the_new_signal_fields(lang):
    data = json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))["options"]["step"]["controller_sensors"]["data"]
    assert {"forecast_high_entity", "today_high_entity"} <= set(data)
    assert "home_away_entity" not in data


def test_heating_supply_entities_are_chosen_cleared_and_kept(monkeypatch):
    # Chosen on the sensor page; an emptied selector removes the option (no default is ever picked).
    flow, shown = _flow({"heating_supply_entity": "sensor.supply"})
    flow.hass = SimpleNamespace(states=SimpleNamespace(get=lambda _e: None, async_all=lambda _domain: []))
    flow._pending = {"heating_supply_entity": "sensor.supply"}
    asyncio.run(flow.async_step_controller_sensors())
    suggested = {str(key): key.description.get("suggested_value") for key in shown["data_schema"].schema}
    assert suggested["heating_supply_entity"] == "sensor.supply"
    assert suggested["heating_supply_wanted_entity"] is None
    flow.async_step_controller_menu = lambda: asyncio.sleep(0)
    asyncio.run(flow.async_step_controller_sensors({"heating_supply_wanted_entity": "sensor.wanted"}))
    assert "heating_supply_entity" not in flow._pending
    assert flow._pending["heating_supply_wanted_entity"] == "sensor.wanted"
    # The pump may be an on/off entity or a sensor with text or speed.
    pump = next(value for key, value in shown["data_schema"].schema.items() if str(key) == "heating_pump_entity")
    assert set(pump.config["domain"]) >= {"binary_sensor", "sensor"}
    asyncio.run(flow.async_step_controller_sensors({"heating_pump_entity": "sensor.pump"}))
    assert flow._pending["heating_pump_entity"] == "sensor.pump"

    # The first options page keeps them (they are only changed on the sensor page).
    from hch_passivelink import config_flow as cf

    class Probe:
        def __init__(self, *_args):
            pass

        async def probe(self):
            return None
    monkeypatch.setattr(cf, "PassiveSerialClient", Probe)
    flow, _shown = _flow({"connection_type": "serial", "serial_port": "/dev/ttyUSB0",
                          "heating_supply_entity": "sensor.supply"})
    flow.hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda _domain: []))
    flow._config_entry = SimpleNamespace(entry_id="x", data={}, options=flow._current)
    flow.async_create_entry = lambda **kwargs: kwargs
    result = asyncio.run(flow.async_step_init({"connection_type": "serial", "serial_port": "/dev/ttyUSB0",
                                               "controller_api_enabled": False}))
    assert result["data"]["heating_supply_entity"] == "sensor.supply"
