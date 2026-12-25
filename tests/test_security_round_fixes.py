"""Standalone runtime tests for H2-H8 when Home Assistant is not installed in the test venv."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

COMPONENT_DIR = Path(__file__).parents[1] / "custom_components" / "hch_passivelink"


def _load_pkg(monkeypatch, *, with_ha: bool = False):
    pkg_name = "_hch_sec_pkg"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(COMPONENT_DIR)]
    monkeypatch.setitem(sys.modules, pkg_name, pkg)

    aiohttp_mod = types.ModuleType("aiohttp")
    aiohttp_mod.ClientError = type("ClientError", (Exception,), {})
    aiohttp_mod.ClientSession = object
    aiohttp_mod.ClientTimeout = lambda **kw: kw
    monkeypatch.setitem(sys.modules, "aiohttp", aiohttp_mod)

    if with_ha:
        ha = types.ModuleType("homeassistant")
        ha_comp = types.ModuleType("homeassistant.components")

        class _EnumStr(str):
            pass

        ha_sensor = types.ModuleType("homeassistant.components.sensor")
        ha_sensor.SensorDeviceClass = SimpleNamespace(
            TEMPERATURE="temperature", HUMIDITY="humidity", CO2="co2", ENUM="enum",
            VOLTAGE="voltage", DURATION="duration", POWER="power", ENERGY="energy", PRESSURE="pressure",
        )
        ha_sensor.SensorStateClass = SimpleNamespace(MEASUREMENT="measurement", TOTAL_INCREASING="total_increasing")
        from dataclasses import dataclass

        @dataclass(frozen=True)
        class _SensorEntityDescription:
            key: str
            translation_key: str | None = None
            native_unit_of_measurement: str | None = None
            device_class: object = None
            state_class: object = None
            entity_category: object = None
            entity_registry_enabled_default: bool = True
            icon: str | None = None
            options: list[str] | None = None

        ha_sensor.SensorEntity = type("SensorEntity", (), {})
        ha_sensor.SensorEntityDescription = _SensorEntityDescription

        ha_number = types.ModuleType("homeassistant.components.number")
        ha_number.NumberEntity = type("NumberEntity", (), {})
        ha_number.NumberMode = SimpleNamespace(BOX="box")

        ha_switch = types.ModuleType("homeassistant.components.switch")
        ha_switch.SwitchEntity = type("SwitchEntity", (), {})

        ha_button = types.ModuleType("homeassistant.components.button")
        ha_button.ButtonEntity = type("ButtonEntity", (), {})

        ha_select = types.ModuleType("homeassistant.components.select")
        ha_select.SelectEntity = type("SelectEntity", (), {})

        ha_climate = types.ModuleType("homeassistant.components.climate")
        ha_climate.ClimateEntity = type("ClimateEntity", (), {"native_current_temperature": None, "native_min_temp": None})
        ha_climate_const = types.ModuleType("homeassistant.components.climate.const")
        ha_climate_const.ClimateEntityFeature = SimpleNamespace(TARGET_TEMPERATURE=1)
        ha_climate_const.HVACAction = SimpleNamespace(HEATING="heating", IDLE="idle")
        ha_climate_const.HVACMode = SimpleNamespace(HEAT="heat", OFF="off")

        ha_const = types.ModuleType("homeassistant.const")
        ha_const.PERCENTAGE = "%"
        ha_const.UnitOfElectricPotential = SimpleNamespace(VOLT="V")
        ha_const.UnitOfEnergy = SimpleNamespace(KILO_WATT_HOUR="kWh")
        ha_const.UnitOfPower = SimpleNamespace(WATT="W", KILO_WATT="kW")
        ha_const.UnitOfPressure = SimpleNamespace(PA="Pa")
        ha_const.UnitOfTemperature = SimpleNamespace(CELSIUS="°C")
        ha_const.UnitOfTime = SimpleNamespace(SECONDS="s", HOURS="h", DAYS="d")
        ha_const.UnitOfRatio = SimpleNamespace(PARTS_PER_MILLION="ppm")

        ha_core = types.ModuleType("homeassistant.core")
        ha_core.HomeAssistant = object
        ha_core.callback = lambda f: f

        ha_cfg = types.ModuleType("homeassistant.config_entries")
        ha_cfg.ConfigEntry = object

        ha_exc = types.ModuleType("homeassistant.exceptions")
        ha_exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
        ha_exc.ServiceValidationError = type("ServiceValidationError", (Exception,), {})

        ha_helpers = types.ModuleType("homeassistant.helpers")
        ha_dr = types.ModuleType("homeassistant.helpers.device_registry")
        ha_dr.DeviceInfo = dict
        ha_er = types.ModuleType("homeassistant.helpers.entity_registry")
        ha_ent = types.ModuleType("homeassistant.helpers.entity")
        ha_ent.EntityCategory = SimpleNamespace(DIAGNOSTIC="diagnostic", CONFIG="config")
        ha_ep = types.ModuleType("homeassistant.helpers.entity_platform")
        ha_ep.AddEntitiesCallback = object
        ha_ir = types.ModuleType("homeassistant.helpers.issue_registry")
        ha_restore = types.ModuleType("homeassistant.helpers.restore_state")
        ha_restore.RestoreEntity = type("RestoreEntity", (), {"async_added_to_hass": lambda self: asyncio.sleep(0)})
        ha_storage = types.ModuleType("homeassistant.helpers.storage")
        ha_storage.Store = object
        ha_ev = types.ModuleType("homeassistant.helpers.event")
        ha_ev.async_track_time_interval = lambda *a, **k: (lambda: None)

        class _CoordinatorEntity:
            def __init__(self, coordinator, *a, **k):
                self.coordinator = coordinator

            @classmethod
            def __class_getitem__(cls, _):
                return cls

            async def async_added_to_hass(self):
                return None

        ha_uc = types.ModuleType("homeassistant.helpers.update_coordinator")
        ha_uc.CoordinatorEntity = _CoordinatorEntity
        ha_uc.DataUpdateCoordinator = type("DataUpdateCoordinator", (), {"__class_getitem__": classmethod(lambda cls, _: cls)})

        ha_util = types.ModuleType("homeassistant.util")
        ha_util.slugify = lambda s: str(s).lower().replace(" ", "_")
        ha_dt = types.ModuleType("homeassistant.util.dt")
        ha_dt.now = lambda: datetime(2026, 12, 1, 10, 0)
        ha_util.dt = ha_dt

        ha_pn = types.ModuleType("homeassistant.components.persistent_notification")
        ha_serial = types.ModuleType("serial")
        ha_serial.Serial = object

        for name, mod in (
            ("homeassistant", ha),
            ("homeassistant.components", ha_comp),
            ("homeassistant.components.sensor", ha_sensor),
            ("homeassistant.components.number", ha_number),
            ("homeassistant.components.switch", ha_switch),
            ("homeassistant.components.button", ha_button),
            ("homeassistant.components.select", ha_select),
            ("homeassistant.components.climate", ha_climate),
            ("homeassistant.components.climate.const", ha_climate_const),
            ("homeassistant.components.persistent_notification", ha_pn),
            ("homeassistant.const", ha_const),
            ("homeassistant.core", ha_core),
            ("homeassistant.config_entries", ha_cfg),
            ("homeassistant.exceptions", ha_exc),
            ("homeassistant.helpers", ha_helpers),
            ("homeassistant.helpers.device_registry", ha_dr),
            ("homeassistant.helpers.entity_registry", ha_er),
            ("homeassistant.helpers.entity", ha_ent),
            ("homeassistant.helpers.entity_platform", ha_ep),
            ("homeassistant.helpers.issue_registry", ha_ir),
            ("homeassistant.helpers.restore_state", ha_restore),
            ("homeassistant.helpers.storage", ha_storage),
            ("homeassistant.helpers.event", ha_ev),
            ("homeassistant.helpers.update_coordinator", ha_uc),
            ("homeassistant.util", ha_util),
            ("homeassistant.util.dt", ha_dt),
            ("serial", ha_serial),
        ):
            monkeypatch.setitem(sys.modules, name, mod)

    return pkg_name


def test_h4_h5_state_filter_runtime(monkeypatch):
    pkg = _load_pkg(monkeypatch)
    sf = importlib.import_module(f"{pkg}.state_filter")

    # H5: SmoothedValue drops cleanly to 0 when whole window is 0
    smooth = sf.SmoothedValue(sf.SMOOTHING["afterheat_power_w"])
    assert smooth.value({}, 8, now=0) == 8
    assert smooth.value({}, 0, now=35) == 0
    assert isinstance(smooth.value({}, 0, now=35), int)
    for bad in (True, False, float("nan"), float("inf"), float("-inf")):
        assert smooth.value({}, bad, now=40) is None
        assert sf.DailyTotal().value(bad, date(2026, 12, 1)) is None

    # H4: HeatCounter drop protection + NaN/bool rejection
    hc = sf.HeatCounter()
    assert hc.value(23.5, 50) == 23.5
    assert hc.value(23.45, 55) == 23.5
    assert hc.value(23.47, 120) == 23.5  # must not drop on next minute boundary
    assert hc.value(23.52, 180) == 23.52
    assert hc.value(0.005, 190) == 0.005  # real reset <= 0.01
    for bad in (True, float("nan"), float("inf")):
        assert hc.value(bad, 200) is None


def test_h6_controller_api_disconnect_callback(monkeypatch):
    pkg = _load_pkg(monkeypatch)
    api_mod = importlib.import_module(f"{pkg}.controller_api")

    api = api_mod.ControllerApiClient(SimpleNamespace(), "h", 1, "t", lambda _: None, poll_seconds=2)
    events = []
    api.on_disconnected = lambda: events.append("down")
    calls = 0

    async def fake_get_state():
        nonlocal calls
        calls += 1
        if calls == 1:
            api._mark_ok()
            return {}
        if calls >= 3:
            api._stopped = True
        raise ConnectionError("lost")

    async def no_sleep(_delay):
        return None

    monkeypatch.setattr(api, "async_get_state", fake_get_state)
    monkeypatch.setattr(api_mod.asyncio, "sleep", no_sleep)
    asyncio.run(api.run())
    assert api.connected is False
    assert events == ["down"]


def test_h2_h3_h5_h8_entities_runtime(monkeypatch):
    pkg = _load_pkg(monkeypatch, with_ha=True)
    sensor = importlib.import_module(f"{pkg}.sensor")
    switch = importlib.import_module(f"{pkg}.switch")
    number = importlib.import_module(f"{pkg}.number")
    climate = importlib.import_module(f"{pkg}.climate")

    # H2: afterheat_room_setpoint normalization & restore
    desc = next(d for d in sensor.DESCRIPTIONS if d.key == "afterheat_room_setpoint")
    coord = SimpleNamespace(data={}, available=True, controller_state={}, controller_client=SimpleNamespace(connected=True))
    ps = sensor.PassiveLinkSensor(coord, desc)
    for bad_state, exp_restored, exp_display in (
        ("OFF", "off", "OFF"),
        ("OFF °C °C °C °C", "off", "OFF"),
        ("off°C", "off", "OFF"),
        ("22 °C °C °C", "22", "22 °C"),
        ("22", "22", "22 °C"),
    ):
        ps.async_get_last_state = lambda s=bad_state: asyncio.sleep(0, result=SimpleNamespace(state=s))
        asyncio.run(ps.async_added_to_hass())
        assert ps._restored_value == exp_restored
        assert ps.native_value == exp_display
    ps._restored_value = None
    assert ps.native_value is None

    # H3: AfterheatModelSensor available when block present and field is None
    coord.controller_state = {"afterheat_ha": {"performance": {"24h": {"changes_per_hour": None}}}}
    spec = next(s for s in sensor.AFTERHEAT_MODEL_SPECS if s[0] == "changes_24h")
    ms = sensor.AfterheatModelSensor(coord, *spec)
    assert ms.available is True and ms.native_value is None
    coord.controller_client.connected = False
    assert ms.available is False
    coord.controller_client.connected = True
    coord.controller_state = {}
    assert ms.available is False

    # H8: *_today_kwh ENERGY + TOTAL_INCREASING + DailyTotal protection
    for key in ("recovered_energy_today_kwh", "afterheat_energy_today_kwh", "unit_energy_today_kwh"):
        spec_c = next(s for s in sensor.CONTROLLER_SENSOR_SPECS if s[0] == key)
        cs = sensor.ControllerStatusSensor(coord, *spec_c)
        assert cs._attr_device_class == "energy"
        assert cs._attr_state_class == "total_increasing"
        coord.controller_state = {key: 3.0}
        assert cs.native_value == 3.0
        coord.controller_state = {key: 2.95}
        assert cs.native_value == 3.0

    # H8: switches return None when controller_value is None
    coord.controller_state = {}
    for sw_cls in (
        switch.CoolingSwitch,
        switch.VacationSwitch,
        switch.BalanceSwitch,
        switch.DryReleaseStepsSwitch,
        switch.OverpressureSwitch,
    ):
        assert sw_cls(coord).is_on is None

    # H5: number & climate reject bool and NaN/inf
    coord.controller_state = {
        "rh_setpoint": True,
        "afterheat_setpoint": float("nan"),
        "actual_supply_air_temperature": True,
        "fan_settings": {"extract": float("nan")},
        "profiles": {"1": {"extract": float("inf")}},
    }
    num = number.ControllerNumber(coord, next(s for s in number.SPECS if s.key == "rh_setpoint"))
    assert num.native_value is None
    assert number.FanSettingNumber(coord, *number.FAN_SETTINGS[0]).native_value is None
    assert number.FanProfileNumber(coord, 1, "extract").native_value is None
    cl = climate.AfterheatClimate(coord)
    assert cl._target_temperature() is None
    assert cl._current_temperature() is None
    for bad in (True, float("nan")):
        try:
            asyncio.run(num.async_set_native_value(bad))
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
        try:
            asyncio.run(cl.async_set_temperature(temperature=bad))
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
