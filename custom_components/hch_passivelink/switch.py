"""Switch entities for the Raspberry Pi HCH controller."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .controller_entity import ControllerEntity, _bool, has_pressure_meter
from .entity import async_add_entities_when_ready
from .mk2_entities import Mk2BypassSwitch, is_direct_mk2


class FireplaceSwitch(ControllerEntity, SwitchEntity):
    _attr_icon = "mdi:fireplace"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "fireplace", "Pejsetilstand")

    @property
    def is_on(self) -> bool:
        return bool(self.controller_value)

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"fireplace": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"fireplace": False})


class CoolingSwitch(ControllerEntity, SwitchEntity):
    _attr_icon = "mdi:snowflake"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "cooling_enabled", "Frikøling")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"cooling_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"cooling_enabled": False})


class VacationSwitch(ControllerEntity, SwitchEntity):
    """Vacation on the Pi: the unit runs the vacation step until switched off.

    Switched on from Home Assistant it starts now and has no end date, so the
    house mode (or the alarm) decides when it ends.
    """

    _attr_icon = "mdi:palm-tree"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "vacation_enabled", "Ferie")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {"trin": state.get("vacation_level"), "aktiv": state.get("vacation_active"),
                "slut": state.get("vacation_until"), "venter_på_start": state.get("vacation_pending")}

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"vacation_enabled": True, "vacation_from": None, "vacation_until": None})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"vacation_enabled": False})


class FireplaceSignalSwitch(ControllerEntity, RestoreEntity, SwitchEntity):
    """External fireplace signal for the Pi's automatic fireplace mode.

    Anything in HA (a stove sensor automation, a button, a voice command) can
    turn it on. The Pi only acts on it when Automatic fireplace mode is enabled
    in its WebUI, holds the unit's fireplace mode while it is on and runs the
    configured afterrun when it turns off.
    """

    _attr_icon = "mdi:fireplace"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "fireplace_auto_enabled", "Pejs automatik-signal")
        self._attr_unique_id = "hch5_pi_controller_fireplace_signal"

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.fireplace_signal)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {
            "automatik_aktiveret": state.get("fireplace_auto_enabled"),
            "automatik_aktiv": state.get("fireplace_auto_active"),
            "aarsag": state.get("fireplace_auto_reason"),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            try:
                await self.coordinator.async_set_fireplace_signal(True)
            except Exception:  # noqa: BLE001 - Pi may still be starting
                # Keep the switch on; the minute renewal sends it once the Pi answers.
                self.coordinator.fireplace_signal = True
                self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_fireplace_signal(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_fireplace_signal(False)


class BalanceSwitch(ControllerEntity, SwitchEntity):
    """Air balance Auto: the Pi solves supply from extract in m3/h (HCH5 Control 1.2.1-beta.11+)."""

    _attr_icon = "mdi:scale-balance"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "balance_enabled", "Luftbalance")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        balance = self.coordinator.controller_state.get("balance") or {}
        levels = balance.get("levels") or {}
        return {
            "udsugning_over_indblaesning_pct": balance.get("target_excess_percent"),
            "kanalforhold": balance.get("duct_ratio"),
            "kanalforhold_kilde": balance.get("duct_ratio_source"),
            "trin": {level: f"{values.get('supply')}/{values.get('extract')} %" for level, values in levels.items()},
            "fejl": balance.get("error"),
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"balance_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"balance_enabled": False})


class DryReleaseStepsSwitch(ControllerEntity, SwitchEntity):
    """Gradual step-by-step release of dry-air protection when CO2 rises."""

    _attr_icon = "mdi:stairs-up"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "dry_release_steps_enabled", "Tør luft slip i trin")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {
            "aktiv_nu": state.get("dry_release_active"),
            "trin_loft_nu": state.get("dry_release_cap_level"),
            "co2_pr_trin_ppm": state.get("dry_release_step_ppm"),
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"dry_release_steps_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"dry_release_steps_enabled": False})


class OverpressureSwitch(ControllerEntity, SwitchEntity):
    """Controlled overpressure while the fireplace mode runs (HCH5 Control 1.14.0-beta.42+).

    Off by default. Created only when the Pi has a pressure meter with a value.
    """

    _attr_icon = "mdi:home-export-outline"
    _unrecorded_attributes = frozenset({"status", "indblaesning_pct", "tid_tilbage_s"})

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "overpressure_enabled", "Styret overtryk")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def defer_until_data(self) -> bool:
        return True

    @property
    def has_data(self) -> bool:
        return self.key in self.coordinator.controller_state and has_pressure_meter(self.coordinator.controller_state)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {
            "aktiv_nu": state.get("overpressure_active"),
            "status": state.get("overpressure_text"),
            "status_kode": state.get("overpressure_status"),
            "indblaesning_pct": state.get("overpressure_supply_percent"),
            "tid_tilbage_s": state.get("overpressure_remaining_seconds"),
            "maks_minutter": state.get("overpressure_max_minutes"),
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"overpressure_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"overpressure_enabled": False})


class NightCoolingSwitch(ControllerEntity, SwitchEntity):
    """Proactive summer night cooling based on weather forecast (HCH5 Control 1.14.0-beta.47+)."""

    _attr_icon = "mdi:weather-night"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "night_cool_enabled", "Sommer-natkøling")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def defer_until_data(self) -> bool:
        return True

    @property
    def has_data(self) -> bool:
        return self.key in self.coordinator.controller_state

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {
            "aktiv_nu": state.get("night_cool_active"),
            "status": state.get("night_cool_reason"),
            "prognose_maks_c": state.get("forecast_high_c"),
            "saesonsnit_c": state.get("night_cool_season_mean_c"),
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"night_cool_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"night_cool_enabled": False})


class PeakPriceLimitSwitch(ControllerEntity, SwitchEntity):
    """Soft fan cap during expensive electricity hours / peak window (HCH5 Control 1.14.0-beta.47+)."""

    _attr_icon = "mdi:flash-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "peak_price_limit_enabled", "Elpris-dæmpning")

    @property
    def is_on(self) -> bool | None:
        return _bool(self.controller_value)

    @property
    def defer_until_data(self) -> bool:
        return True

    @property
    def has_data(self) -> bool:
        return self.key in self.coordinator.controller_state

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        state = self.coordinator.controller_state
        return {
            "aktiv_nu": state.get("peak_price_limit_active"),
            "status": state.get("peak_price_limit_text"),
            "maks_trin": state.get("peak_price_max_level"),
            "prisgraense_kr_kwh": state.get("peak_price_threshold_dkk"),
            "aktuel_elpris_kr_kwh": state.get("electricity_price_dkk_kwh"),
        }

    async def async_turn_on(self, **kwargs) -> None:
        await self.async_command({"peak_price_limit_enabled": True})

    async def async_turn_off(self, **kwargs) -> None:
        await self.async_command({"peak_price_limit_enabled": False})


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if is_direct_mk2(coordinator):
        async_add_entities([Mk2BypassSwitch(coordinator)])
    if coordinator.controller_client is not None:
        # The fireplace switch is retired: the Pejsetid select (Fra/15/30 min) is
        # the canonical control, so only the cooling switch is set up here.
        async_add_entities([CoolingSwitch(coordinator), VacationSwitch(coordinator), FireplaceSignalSwitch(coordinator), BalanceSwitch(coordinator), DryReleaseStepsSwitch(coordinator)])
        # Created lazily when the Pi exposes the corresponding capability/keys.
        async_add_entities_when_ready(entry, coordinator, async_add_entities, [
            OverpressureSwitch(coordinator),
            NightCoolingSwitch(coordinator),
            PeakPriceLimitSwitch(coordinator),
        ])
