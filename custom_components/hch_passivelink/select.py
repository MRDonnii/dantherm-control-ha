"""Select entities for the Raspberry Pi HCH controller."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller_entity import AFTERHEAT_CONTROL_KEY, AfterheatControlEntity, ControllerEntity
from .entity import async_add_entities_when_ready
from .hardware import filter_entities
from .mk2_entities import Mk2LevelSelect, Mk2OperationSelect, is_direct_mk2


class ControllerSelect(ControllerEntity, SelectEntity):
    def __init__(self, coordinator, key: str, name: str, options: list[str]) -> None:
        super().__init__(coordinator, key, name)
        self._attr_options = options

    @property
    def current_option(self) -> str | None:
        value = self.controller_value
        return str(value) if value is not None else None

    async def async_select_option(self, option: str) -> None:
        await self.async_command({self.key: option})


class ControllerLevelSelect(ControllerEntity, SelectEntity):
    """OFF switches the unit off until switched on again (as in the WebUI)."""

    @property
    def options(self) -> list[str]:
        return ["OFF", *(str(level) for level in range(1, self.max_level + 1))]

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "manual_level", "Ventilationsniveau")

    @property
    def current_option(self) -> str | None:
        state = self.coordinator.controller_state
        if state.get("standby_active"):
            return "OFF"
        value = state.get("manual_level")
        return str(value) if value is not None else None

    async def async_select_option(self, option: str) -> None:
        if option == "OFF":
            await self.async_command({"standby_minutes": STANDBY_OPTIONS["Permanent"]})
            return
        patch = {"mode": "manual", "manual_level": int(option)}
        if self.coordinator.controller_state.get("standby_active"):
            patch["standby_minutes"] = 0
        await self.async_command(patch)


STEP_CONTROL_OPTIONS = {"4 trin (Dantherm)": 4, "6 trin": 6}


class StepControlSelect(ControllerEntity, SelectEntity):
    """Four Dantherm steps or the free six-step table (HCH5 Control 1.4.0+)."""

    _attr_options = list(STEP_CONTROL_OPTIONS)
    _attr_icon = "mdi:stairs"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "fan_step_count", "Trinstyring")

    @property
    def current_option(self) -> str | None:
        count = self.controller_value
        return next((label for label, value in STEP_CONTROL_OPTIONS.items() if value == count), None)

    async def async_select_option(self, option: str) -> None:
        await self.async_command({"fan_step_count": STEP_CONTROL_OPTIONS[option]})


class FireplaceDurationSelect(ControllerEntity, SelectEntity):
    _attr_options = ["Slukket", "15 min", "30 min"]
    _attr_icon = "mdi:fireplace"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "fireplace_duration_minutes", "Pejsetid")

    @property
    def current_option(self) -> str | None:
        minutes = int(self.coordinator.controller_state.get("fireplace_duration_minutes") or 0)
        return {0: "Slukket", 15: "15 min", 30: "30 min"}.get(minutes, "Slukket")

    async def async_select_option(self, option: str) -> None:
        minutes = {"Slukket": 0, "15 min": 15, "30 min": 30}[option]
        await self.async_command({"fireplace_minutes": minutes})


BONFIRE_OPTIONS = {"Slukket": 0, "30 min": 30, "1 time": 60, "2 timer": 120, "3 timer": 180, "4 timer": 240}


class BonfireDurationSelect(ControllerEntity, SelectEntity):
    """Bonfire in the garden: fans at minimum for the chosen time, then back to normal."""

    _attr_options = list(BONFIRE_OPTIONS)
    _attr_icon = "mdi:campfire"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "bonfire_minutes", "Bål i haven")

    @property
    def available(self) -> bool:
        client = getattr(self.coordinator, "controller_client", None)
        return bool(client and client.connected and "bonfire_active" in self.coordinator.controller_state)

    @property
    def current_option(self) -> str | None:
        state = self.coordinator.controller_state
        if not state.get("bonfire_active"):
            return "Slukket"
        minutes = int(state.get("bonfire_minutes") or 0)
        return next((name for name, value in BONFIRE_OPTIONS.items() if value == minutes), None)

    async def async_select_option(self, option: str) -> None:
        await self.async_command({"bonfire_minutes": BONFIRE_OPTIONS[option]})


# -2 = until the next 07:00 on the Pi, -1 = until switched on again.
STANDBY_OPTIONS = {
    "Tændt": 0, "1 time": 60, "4 timer": 240, "8 timer": 480,
    "Til i morgen kl. 07": -2, "Permanent": -1,
}


class StandbyDurationSelect(ControllerEntity, SelectEntity):
    """Switch the unit off for a while, until tomorrow morning or permanently."""

    _attr_options = list(STANDBY_OPTIONS)
    _attr_icon = "mdi:power"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "standby_minutes", "Sluk anlæg")

    @property
    def available(self) -> bool:
        client = getattr(self.coordinator, "controller_client", None)
        return bool(client and client.connected and "standby_active" in self.coordinator.controller_state)

    @property
    def current_option(self) -> str | None:
        state = self.coordinator.controller_state
        if not state.get("standby_active"):
            return "Tændt"
        minutes = int(state.get("standby_minutes") or 0)
        return next((name for name, value in STANDBY_OPTIONS.items() if value == minutes), None)

    async def async_select_option(self, option: str) -> None:
        await self.async_command({"standby_minutes": STANDBY_OPTIONS[option]})


class AfterheatControlModeSelect(AfterheatControlEntity, SelectEntity):
    """Pi regulates the HAC1 afterheat level, or HAC1 regulates on its own (HCH5 Control 1.9.0+).

    The options are the Pi's own values; the translations show them as Pi / HAC1.
    """

    _attr_options = ["pi", "native"]
    _attr_icon = "mdi:tune-variant"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "afterheat_control_mode"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, AFTERHEAT_CONTROL_KEY, "Eftervarme regulering")

    @property
    def current_option(self) -> str | None:
        value = self.controller_value
        return value if value in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        if option not in self._attr_options:
            raise ValueError(f"Unsupported afterheat control mode: {option}")
        await self.async_command({AFTERHEAT_CONTROL_KEY: option})


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if is_direct_mk2(coordinator):
        async_add_entities([Mk2OperationSelect(coordinator), Mk2LevelSelect(coordinator)])
    if coordinator.controller_client is None:
        return
    entities = [
        ControllerSelect(
            coordinator,
            "mode",
            "Driftstilstand",
            ["local_auto", "smart_auto", "manual"],
        ),
        ControllerLevelSelect(coordinator),
        StepControlSelect(coordinator),
        ControllerSelect(coordinator, "bypass", "Bypassstyring", ["off", "on"]),
        FireplaceDurationSelect(coordinator),
        BonfireDurationSelect(coordinator),
        StandbyDurationSelect(coordinator),
        ControllerSelect(coordinator, "balance_ratio_mode", "Luftbalance kanalforhold", ["auto", "fixed"]),
        AfterheatControlModeSelect(coordinator),
    ]
    async_add_entities_when_ready(
        entry, coordinator, async_add_entities, filter_entities(hass, coordinator, "select", entities)
    )
