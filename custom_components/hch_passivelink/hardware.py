"""Hardware profile from the gateway (1.14.0-beta.29+): hide entities for parts the plant does not have.

Only an explicit "no" hides anything. A missing field (older gateway), "detecting",
"yes" and "fault" keep every entity, so a fault stays visible.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN
from .device_lookup import find_entry_device
from .entity import PassiveLinkEntity

HW_KEYS = ("hw_afterheat", "hw_hac1", "hw_water_sensors", "hw_afterheat_valve")
HW_PROFILE_KEY = "hw_profile_text"
AFTERHEAT_DEVICE_ID = "hch5_mk1_hac1_afterheat"

# Besides everything whose key starts with "afterheat" / "actual_afterheat" / "heating_coil_".
_AFTERHEAT_EXTRA = frozenset({"valve_crack_test_start", "valve_crack_test_stop", "hac1_connected"})
_AFTERHEAT_PREFIXES = ("afterheat", "actual_afterheat", "heating_coil_")
# Values only the HAC1 bus module carries (parser entities).
_HAC1_ONLY = frozenset({"co2", "air_quality_index", "hac1_connected"})


def _state(coordinator) -> dict:
    state = getattr(coordinator, "controller_state", None)
    return state if isinstance(state, dict) else {}


def afterheat_absent(state: dict) -> bool:
    return state.get("hw_afterheat") == "no"


def hac1_absent(state: dict) -> bool:
    return state.get("hw_hac1") == "no"


def profile_signature(state: dict, previous: tuple[bool, bool] = (False, False)) -> tuple[bool, bool]:
    """(afterheat absent, HAC1 absent); a field the gateway does not send keeps its earlier value."""
    return (
        afterheat_absent(state) if "hw_afterheat" in state else previous[0],
        hac1_absent(state) if "hw_hac1" in state else previous[1],
    )


def is_hidden(state: dict, entity) -> bool:
    key = getattr(entity, "key", None)
    if not isinstance(key, str):
        return False
    if afterheat_absent(state) and (key.startswith(_AFTERHEAT_PREFIXES) or key in _AFTERHEAT_EXTRA):
        return True
    if hac1_absent(state) and isinstance(entity, PassiveLinkEntity):
        from .entity import AFTERHEAT_KEYS
        return key in _HAC1_ONLY or key in AFTERHEAT_KEYS or key.startswith("heating_coil_")
    return False


def filter_entities(hass: HomeAssistant | None, coordinator, domain: str, entities: list) -> list:
    """Leave out hidden entities and delete their registry entries."""
    state = _state(coordinator)
    if not (afterheat_absent(state) or hac1_absent(state)):
        return entities
    visible = []
    registry = er.async_get(hass) if hass is not None else None
    for entity in entities:
        if not is_hidden(state, entity):
            visible.append(entity)
            continue
        if registry is not None and entity.unique_id:
            entity_id = registry.async_get_entity_id(domain, DOMAIN, entity.unique_id)
            if entity_id:
                registry.async_remove(entity_id)
    return visible


@callback
def remove_empty_afterheat_device(hass: HomeAssistant, coordinator) -> None:
    """Drop the "Eftervarme" device once a plant without afterheat has no entities on it."""
    if not afterheat_absent(_state(coordinator)):
        return
    devices = dr.async_get(hass)
    device = find_entry_device(devices, (DOMAIN, AFTERHEAT_DEVICE_ID), coordinator.entry_id)
    if device is not None and not er.async_entries_for_device(
        er.async_get(hass), device.id, include_disabled_entities=True
    ):
        devices.async_remove_device(device.id)
