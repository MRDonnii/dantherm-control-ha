"""Base entity for Dantherm Control."""

import logging
import time

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, PI_DIAGNOSTIC_KEYS, main_device_model, main_device_name
from .coordinator import PassiveLinkCoordinator
from .runtime_memory import ORPHAN_AFTER_S

MAIN_DEVICE = (DOMAIN, "hch5_mk1_hac1")
# HA 2026.8 replaced DeviceInfo via_device (identifier) with via_device_id
# (registry id); older versions only know via_device.
_VIA_DEVICE_ID = "via_device_id" in getattr(DeviceInfo, "__annotations__", {})


def parent_link(coordinator) -> dict:
    """Link a sub-device to the main unit device in the way this HA supports."""
    device_id = getattr(coordinator, "main_device_id", None)
    if _VIA_DEVICE_ID and device_id:
        return {"via_device_id": device_id}
    return {"via_device": MAIN_DEVICE}


def sub_model(coordinator, hac1: str, generic: str) -> str:
    """A sub-device model that names the HAC1 only on an MK1 + HAC1, not on a unit read over Modbus."""
    return generic if getattr(coordinator, "mk2_info", None) is not None else hac1


AFTERHEAT_KEYS = {
    "afterheat_setpoint",
    "afterheat_room_setpoint",
    "afterheat_extract_setpoint",
    "afterheat_supply_setpoint",
    "afterheat_temperature",
    "heating_coil_before_temperature",
    "heating_coil_after_temperature",
    "heating_coil_air_delta",
    "afterheat_active",
    "afterheat_raw",
}
INDOOR_CLIMATE_KEYS = {
    "co2",
    "room_temperature",
    "relative_humidity",
    "measured_relative_humidity",
    "air_quality",
    "air_quality_index",
}
FILTER_KEYS = {
    "filter_interval_days",
    "filter_days_remaining",
    "filter_life_percent",
    "filter_status",
    "filter_alarm",
    "filter_source",
    "filter_reset",
}
PREHEATER_KEYS = {
    "preheater_flow_temperature",
    "preheater_return_temperature",
    "preheater_water_delta",
    "preheater_activity",
    "preheater_sensor_connected",
}
PI_KEYS = set(PI_DIAGNOSTIC_KEYS)
ALARM_KEYS = {
    "extract_fan_fault", "supply_fan_fault", "outdoor_temperature_sensor_fault",
    "supply_temperature_sensor_fault", "extract_temperature_sensor_fault",
    "exhaust_temperature_sensor_fault", "room_temperature_sensor_fault",
    "outdoor_temperature_low", "supply_temperature_low", "fire_temperature_alarm",
}
# Values that only exist once an HCP4/HRC2 panel has written on the bus. With the
# Pi as master and no panel, nothing ever produces them, so they are created when
# the first value arrives instead of sitting unavailable from the start.
HCP4_KEYS = {
    "extract_fan_percent",
    "supply_fan_percent",
    "fan_control_delta",
    "afterheat_raw",
    "operating_mode",
    "current_level",
    "fireplace",
    "standby",
}
# The HRC2 remote's own room sensor (T5). Without an HRC2 the unit reports no
# real value, so the sensor is created only once one arrives.
HRC2_KEYS = {"room_temperature"}
# Pi values that are reported only in some installations.
OPTIONAL_CONTROLLER_KEYS = {
    "hcp4_last_foreign_write_age",
    "actual_afterheat_valve_percent",
    # HCH5 Control 1.4.3+: the unit's filter counter and the clean-filter power reference.
    "filter_power_change_percent",
    "filter_hours_since_change",
    # HCH5 Control 1.4.8+: extract duct cooling, once an extract room is chosen.
    "extract_rooms_temperature",
    "extract_duct_loss_k",
    "extract_duct_loss_percent",
    # HCH5 Control 1.5.0+: Køl.
    "cool_boost_remaining_seconds",
    # HCH5 Control 1.14.0+: the Shelly drives the afterheat valve.
    "afterheat_valve_state",
    # HCH5 Control 1.14.0-beta.23+: how far the afterheat model is in learning.
    "afterheat_model_progress_percent",
    "afterheat_model_state",
}


class PassiveLinkEntity(CoordinatorEntity[PassiveLinkCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PassiveLinkCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"hch5_mk1_hac1_{key}"
        if key in INDOOR_CLIMATE_KEYS:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_hac1_indoor_climate")},
                name="Indeklima",
                manufacturer="Dantherm",
                model=sub_model(coordinator, "HAC1 indeklimasensor", "Indeklimasensor"),
                **parent_link(coordinator),
            )
        elif key in AFTERHEAT_KEYS or key in PREHEATER_KEYS:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_hac1_afterheat")},
                name="Eftervarme",
                manufacturer="Dantherm",
                model=sub_model(coordinator, "HAC1 eftervarme", "Eftervarme"),
                **parent_link(coordinator),
            )
        elif key in PI_KEYS:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_hac1_pi")},
                name="Raspberry Pi",
                manufacturer="Raspberry Pi Foundation",
                model="Dantherm Control gateway host",
                **parent_link(coordinator),
            )
        elif key in FILTER_KEYS:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_filter")},
                name="Filter",
                manufacturer="Dantherm",
                model="Filtertimer",
                **parent_link(coordinator),
            )
        elif key in ALARM_KEYS:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_hac1_alarms")},
                name="Alarmer",
                manufacturer="Dantherm",
                model="Derived fault monitoring",
                **parent_link(coordinator),
            )
        else:
            mk2_info = getattr(coordinator, "mk2_info", None)
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "hch5_mk1_hac1")},
                name=getattr(coordinator, "main_device_name", None) or main_device_name(mk2_info),
                manufacturer="Dantherm",
                model=main_device_model(mk2_info),
            )

    @property
    def available(self) -> bool:
        return self.coordinator.available and self.key in self.coordinator.data and self.coordinator.data.get(self.key) is not None

    @property
    def defer_until_data(self) -> bool:
        """Whether the entity is created only when its first value arrives."""
        if self.key in HRC2_KEYS:
            return True
        return self.key in HCP4_KEYS and getattr(self.coordinator, "controller_client", None) is not None

    @property
    def source_gone(self) -> bool | None:
        """True when the unit says the value's source is not fitted (None: never an orphan)."""
        if self.key in HRC2_KEYS:
            return self.coordinator.data.get("room_sensor_missing") is True
        return None

    @property
    def has_data(self) -> bool:
        return self.coordinator.data.get(self.key) is not None


_LOGGER = logging.getLogger(__name__)
ORPHAN_CHECK_INTERVAL_S = 3600
# Only values that depend on a room the owner chose can become orphans for good
# (the extract duct needs an extract room). Others, such as the Køl countdown,
# are empty most of the time and must keep their registry entry.
ORPHAN_CLEANUP_KEYS = {"extract_rooms_temperature", "extract_duct_loss_k", "extract_duct_loss_percent"}


def _duct_source_missing(coordinator) -> bool:
    """True only when the Pi says no extract duct source is set, or its room is gone."""
    state = getattr(coordinator, "controller_state", None) or {}
    if "duct_extract_source" not in state:
        return False  # old Pi: cannot tell, so never remove
    source = str(state.get("duct_extract_source") or "").strip()
    if not source:
        return True
    if source.startswith("room:"):
        wanted = source[5:].strip().casefold()
        try:
            rooms = coordinator.active_room_sources()
        except Exception:  # noqa: BLE001
            return False
        names = {str(r.get("name") or "").strip().casefold() for r in rooms}
        return bool(names) and wanted not in names
    return False


@callback
def _clean_up_orphans(entry, coordinator, pending: list) -> None:
    """Remove registry entries of deferred entities that have had no data for weeks.

    Such an entity (e.g. extract duct loss after its source room was deleted)
    would otherwise stay "restored, unavailable" for ever. Only entries that are
    still just restored placeholders are removed, and only while the Pi is up and
    has sent its state. If the data ever returns, the entity is created again.
    """
    memory = getattr(coordinator, "age_memory", None)
    hass = getattr(coordinator, "hass", None)
    if memory is None or hass is None or not pending:
        return
    now = time.time()
    checks = getattr(memory, "_last_orphan_checks", None)
    if not isinstance(checks, dict):
        checks = {}
        memory._last_orphan_checks = checks
    if memory.last_orphan_check == 0:
        checks.clear()
    group_key = id(pending)
    if now - checks.get(group_key, 0.0) < ORPHAN_CHECK_INTERVAL_S:
        return
    controller = getattr(coordinator, "controller_client", None)
    if not (controller is not None and controller.connected and getattr(coordinator, "controller_state", None)):
        return
    checks[group_key] = now
    memory.last_orphan_check = now
    source_missing = _duct_source_missing(coordinator)
    if hass.is_running and now - memory.created_at > 600:
        memory.prune_missing(hass)
    registry = er.async_get(hass)
    by_unique_id = {
        item.unique_id: item for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    for entity in list(pending):
        # An entity may say itself whether its source is gone (e.g. no HRC2, or
        # six fan steps for the four-step settings); otherwise only the extract
        # duct values are candidates.
        gone = getattr(entity, "source_gone", None)
        if gone is None:
            if getattr(entity, "key", None) not in ORPHAN_CLEANUP_KEYS:
                continue
            gone = source_missing
        unique_id = entity.unique_id
        if not gone:
            # Empty values are normal (e.g. a warm summer): only a missing source is an orphan.
            memory.clear_missing(unique_id)
            continue
        since = memory.note_missing(unique_id, now)
        if now - since < ORPHAN_AFTER_S:
            continue
        item = by_unique_id.get(unique_id)
        if item is None:
            memory.clear_missing(unique_id)
            continue
        state = hass.states.get(item.entity_id)
        if state is not None and not state.attributes.get("restored"):
            continue  # a live entity from somewhere else: leave it alone
        _LOGGER.info("Removing %s: no data for %d days", item.entity_id, ORPHAN_AFTER_S // 86400)
        registry.async_remove(item.entity_id)
        memory.clear_missing(unique_id)


@callback
def async_add_entities_when_ready(entry, coordinator, async_add_entities, entities) -> None:
    """Add entities now, or as soon as their first value arrives when they defer."""
    pending = [entity for entity in entities if entity.defer_until_data]
    now = [entity for entity in entities if not entity.defer_until_data]
    if now:
        async_add_entities(now)
    if not pending:
        return

    @callback
    def _add_ready() -> None:
        ready = [entity for entity in pending if entity.has_data]
        memory = getattr(coordinator, "age_memory", None)
        for entity in ready:
            pending.remove(entity)
            if memory is not None:
                memory.clear_missing(entity.unique_id)
        if ready:
            async_add_entities(ready)
        _clean_up_orphans(entry, coordinator, pending)

    entry.async_on_unload(coordinator.async_add_listener(_add_ready))
    _add_ready()
