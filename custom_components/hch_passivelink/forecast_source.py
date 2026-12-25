"""Forecast highs for the Pi controller's night cooling.

Home Assistant only reads the states; the Pi decides what to do with them.
Kept free of Home Assistant objects (states are passed in) so it is easy to test.
"""
from __future__ import annotations

import math
from collections.abc import Callable


def number(state: object) -> float | None:
    """A numeric state between -40 and 60 °C, or None."""
    value = getattr(state, "state", None)
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if -40 <= result <= 60 else None


def resolve_entity(configured: dict, key: str, default: str | None, exists: Callable[[str], bool]) -> str | None:
    """The entity to read: the chosen one, nothing if the field was cleared ("") or the default if it exists."""
    if key in configured:
        value = configured.get(key)
        return str(value) if value else None
    return default if default and exists(default) else None


def water_number(state: object) -> float | None:
    """A numeric water temperature between 5 and 95 °C, or None. The entity's unit must be °C (or none
    given); °F is converted, any other unit gives None."""
    value = getattr(state, "state", None)
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    attributes = getattr(state, "attributes", None) or {}
    unit = attributes.get("unit_of_measurement") if hasattr(attributes, "get") else None
    if unit in ("°F", "F"):
        result = (result - 32.0) * 5.0 / 9.0
    elif unit not in (None, "", "°C", "C"):
        return None
    return round(result, 2) if 5 <= result <= 95 else None


PUMP_ON = frozenset(("on", "true", "til", "tændt", "kører", "running", "active", "aktiv", "1"))
PUMP_OFF = frozenset(("off", "false", "fra", "slukket", "stoppet", "stopped", "standby", "idle", "inactive", "inaktiv", "0"))
PUMP_NUMBER_UNITS = frozenset(("%", "rpm", "l/h", "l/min", "m³/h"))


def pump_running(state: object) -> bool | None:
    """Whether the pump runs, from an on/off entity (also as text, e.g. "Til"/"Fra") or its speed or flow
    (over 0 = runs). Anything else, also a power in W (a pump at rest still draws a little), gives None."""
    text = str(getattr(state, "state", None)).strip().casefold()
    attributes = getattr(state, "attributes", None) or {}
    unit = attributes.get("unit_of_measurement") if hasattr(attributes, "get") else None
    if unit in (None, ""):
        if text in PUMP_ON:
            return True
        if text in PUMP_OFF:
            return False
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    if str(unit or "").strip().casefold() in PUMP_NUMBER_UNITS:
        return value > 0
    return {0.0: False, 1.0: True}.get(value) if unit in (None, "") else None


def water_signals(get_state: Callable[[str], object], supply_entity: str | None,
                  wanted_entity: str | None, pump_entity: str | None = None) -> dict[str, object]:
    """The heating supply the Pi takes for the afterheat's water side: heating_supply_c,
    heating_supply_wanted_c and heating_pump_running (None clears; nothing for a field without an entity)."""
    signals: dict[str, object] = {}
    if supply_entity:
        signals["heating_supply_c"] = water_number(get_state(supply_entity))
    if wanted_entity:
        signals["heating_supply_wanted_c"] = water_number(get_state(wanted_entity))
    if pump_entity:
        signals["heating_pump_running"] = pump_running(get_state(pump_entity))
    return signals


def forecast_signals(get_state: Callable[[str], object], forecast_entity: str | None,
                     today_entity: str | None) -> dict[str, object]:
    """The leased signals the Pi takes: forecast_high_c and today_high_c (None clears)."""
    signals: dict[str, object] = {}
    if forecast_entity:
        signals["forecast_high_c"] = number(get_state(forecast_entity))
    if today_entity:
        signals["today_high_c"] = number(get_state(today_entity))
    return signals
