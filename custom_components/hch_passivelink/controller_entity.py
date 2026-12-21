"""Base entities for the Raspberry Pi controller (Dantherm Control)."""
from __future__ import annotations

import asyncio
import math

from aiohttp import ClientError
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONTROLLER_DEVICE_NAME, DOMAIN
from .controller_api import ControllerRejectedError
from .entity import OPTIONAL_CONTROLLER_KEYS, parent_link


def has_pressure_meter(state: dict) -> bool:
    """The Pi has a pressure meter indoor/outdoor on I2C with a value (HCH5 Control 1.14.0-beta.42+).

    The pressure sensor, the controlled overpressure switch and its target are created
    only then; without a meter the Pi reports no value and they never appear.
    """
    value = state.get("house_pressure_pa")
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class ControllerEntity(CoordinatorEntity):
    """Entity backed by controller state while the Pi remains source of truth."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, key: str, name: str) -> None:
        super().__init__(coordinator)
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"hch5_pi_controller_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "hch5_pi_controller")},
            name=getattr(coordinator, "controller_device_name", None) or CONTROLLER_DEVICE_NAME,
            manufacturer="Dantherm / Dantherm Control",
            model="Raspberry Pi controller",
            **parent_link(coordinator),
        )

    @property
    def available(self) -> bool:
        client = getattr(self.coordinator, "controller_client", None)
        return bool(client and client.connected and self.key in self.coordinator.controller_state)

    @property
    def max_level(self) -> int:
        """Highest fan step: 4 with Dantherm steps, 6 otherwise (and before 1.4.0)."""
        try:
            return int(self.coordinator.controller_state.get("max_level") or 6)
        except (TypeError, ValueError):
            return 6

    @property
    def controller_value(self):
        return self.coordinator.controller_state.get(self.key)

    @property
    def defer_until_data(self) -> bool:
        """Whether the entity is created only when the Pi first reports a value."""
        return self.key in OPTIONAL_CONTROLLER_KEYS

    @property
    def has_data(self) -> bool:
        return self.controller_value is not None

    @property
    def frost_lock(self) -> bool:
        """Afterheat frost lock reported by the Pi (False on firmware without it)."""
        return self.coordinator.controller_state.get("afterheat_frost_lock") is True

    @property
    def frost_lock_floor(self) -> float | None:
        value = self.coordinator.controller_state.get("afterheat_frost_lock_floor")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    async def async_command(self, patch: dict[str, object]) -> None:
        """Send a patch to the Pi; its own rejection text reaches the user as is."""
        try:
            await self.coordinator.async_controller_command(patch)
        except ControllerRejectedError as error:
            raise ServiceValidationError(str(error)) from error
        except (OSError, ClientError, ConnectionError, asyncio.TimeoutError) as error:
            raise HomeAssistantError(f"Dantherm Control svarer ikke: {error}") from error


# HCH5 Control 1.9.0+: the Pi can regulate the HAC1 afterheat level itself.
# Older firmware never reports this key; its entities are then never created.
AFTERHEAT_CONTROL_KEY = "afterheat_control_mode"


def has_afterheat_control(state: dict) -> bool:
    return AFTERHEAT_CONTROL_KEY in state


AFTERHEAT_VALVE_KEY = "actual_afterheat_valve_percent"
# HAC1 register 101 (0..10 = 0-10 V to the valve actuator), as the gateway reports it.
AFTERHEAT_LEVEL_KEYS = ("actual_afterheat_level", "afterheat_level")


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def has_afterheat_valve(state: dict) -> bool:
    """Whether the Pi reports the valve opening, or a HAC1 level it can be derived from."""
    return AFTERHEAT_VALVE_KEY in state or any(key in state for key in AFTERHEAT_LEVEL_KEYS)


def afterheat_valve_percent(state: dict) -> float | None:
    """The afterheat valve opening in % (0..100, one decimal): the HAC1 level times 10, one level per volt.

    The gateway sends it itself (and None while register 101 is stale); an older
    gateway only sends the level, so it is derived from that. Register 209 is just
    an on/off flag and never used here.
    """
    if AFTERHEAT_VALVE_KEY in state:
        value = _finite(state.get(AFTERHEAT_VALVE_KEY))
        return None if value is None else round(min(100.0, max(0.0, value)), 1)
    for key in AFTERHEAT_LEVEL_KEYS:
        level = _finite(state.get(key))
        if level is not None:
            return round(min(10.0, max(0.0, level)) * 10, 1)
    return None


# HCH5 Control 1.14.0+: who drives the afterheat valve. "shelly" and "starting" mean the
# Shelly 0-10 V dimmer drives it (or is taking over) through the relay; every other state
# (hac1, cooldown, latched, ...) means HAC1 drives the valve itself.
AFTERHEAT_VALVE_STATE_KEY = "afterheat_valve_state"
VALVE_CONTROLLERS = ("shelly", "starting", "hac1")
VALVE_INFO_KEYS = frozenset({
    "valve_controller", "valve_state", "valve_effective_percent", "valve_equivalent_percent",
    "valve_pulse_active", "valve_pulse_duty", "valve_pulse_low_percent", "valve_pulse_high_percent",
    "valve_pulse_period_s", "valve_reason",
    # A Shelly is set up, so HAC1 driving means it took over after a fault (shown as a warning).
    "valve_shelly_configured", "valve_takeover", "valve_handback_reason", "valve_retry_seconds",
    "valve_relay_ok", "valve_shelly_online",
})
PULSE_PERIOD_DEFAULT_S = 120


def _percent(value: object) -> float | None:
    value = _finite(value)
    return None if value is None else round(min(100.0, max(0.0, value)), 1)


def afterheat_valve_controller(state: dict) -> str | None:
    """"shelly", "starting" or "hac1"; None on a gateway without the Shelly valve control."""
    valve_state = state.get(AFTERHEAT_VALVE_STATE_KEY)
    if not isinstance(valve_state, str):
        return None
    if state.get("afterheat_actuator") == "hac1":
        # The Shelly is switched off in the settings; a left-over state is stale.
        return "hac1"
    return valve_state if valve_state in ("shelly", "starting") else "hac1"


def afterheat_shelly_configured(state: dict) -> bool:
    """True when the gateway is set up to let the Shelly drive the valve.

    The gateway turns `afterheat_actuator` back to "hac1" when no Shelly address
    is set, so "shelly" means configured; "hac1" means switched off by the user.
    """
    actuator = state.get("afterheat_actuator")
    if actuator in ("shelly", "hac1"):
        return actuator == "shelly"
    host = state.get("afterheat_shelly_host")
    return isinstance(host, str) and host.strip() != ""


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def afterheat_valve_info(state: dict) -> dict | None:
    """Who drives the valve and the opening it works as, for the HCH5 card.

    While the Shelly pulses (e.g. 11 % and 16 % in turns) the raw opening jumps;
    `valve_effective_percent` is then the equivalent steady opening. None on an
    older gateway, so no new attributes appear there.
    """
    controller = afterheat_valve_controller(state)
    if controller is None:
        return None
    pulse = controller == "shelly" and state.get("afterheat_valve_pulse_active") is True
    equivalent = _percent(state.get("afterheat_valve_equivalent_percent"))
    duty = _finite(state.get("afterheat_valve_pulse_duty"))
    # The gateway sends the duty in percent (0..100, 0.1 steps); 0.5 means 0.5 %, not half.
    duty = None if duty is None else min(100.0, max(0.0, duty))
    period = _finite(state.get("afterheat_valve_pulse_period_s"))
    actual = afterheat_valve_percent(state)
    configured = afterheat_shelly_configured(state)
    retry = _finite(state.get("afterheat_valve_retry_seconds"))
    return {
        "valve_controller": controller,
        "valve_state": state.get(AFTERHEAT_VALVE_STATE_KEY),
        "valve_effective_percent": equivalent if pulse and equivalent is not None else actual,
        "valve_equivalent_percent": equivalent,
        "valve_pulse_active": pulse,
        "valve_pulse_duty": round(duty) if pulse and duty is not None else None,
        "valve_pulse_low_percent": _percent(state.get("afterheat_valve_pulse_low_percent")) if pulse else None,
        "valve_pulse_high_percent": _percent(state.get("afterheat_valve_pulse_high_percent")) if pulse else None,
        "valve_pulse_period_s": (int(period) if period and period > 0 else PULSE_PERIOD_DEFAULT_S) if pulse else None,
        "valve_reason": state.get("afterheat_valve_reason") if controller != "hac1" or configured else None,
        "valve_shelly_configured": configured,
        # HAC1 drives although a Shelly is set up: the Shelly gave the valve back (fault, cooldown, latched).
        "valve_takeover": configured and controller == "hac1",
        "valve_handback_reason": _text(state.get("afterheat_valve_handback_reason")) if configured else None,
        "valve_retry_seconds": (int(retry) if retry is not None and retry > 0 else None) if configured else None,
        "valve_relay_ok": _bool(state.get("afterheat_valve_relay_ok")) if configured else None,
        "valve_shelly_online": _bool(state.get("afterheat_shelly_online")) if configured else None,
    }


class AfterheatControlEntity(ControllerEntity):
    """Afterheat level regulation (Pi or HAC1); created once the Pi reports it.

    Its values may be null for a while (stale level, native mode), which shows
    as unknown rather than unavailable.
    """

    @property
    def available(self) -> bool:
        client = getattr(self.coordinator, "controller_client", None)
        return bool(client and client.connected and has_afterheat_control(self.coordinator.controller_state))

    @property
    def defer_until_data(self) -> bool:
        return True

    @property
    def has_data(self) -> bool:
        return has_afterheat_control(self.coordinator.controller_state)


# HCH5 Control 1.14.0-beta.23+: the afterheat model's learning progress, in plain words.
MODEL_STATES = ("learning", "uncertain", "ready")


def _number_or_none(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def afterheat_model_state(state: dict) -> str | None:
    value = state.get("afterheat_model_state")
    return value if value in MODEL_STATES else None


def afterheat_model_info(state: dict) -> dict | None:
    """Learning progress of the afterheat model for entity attributes; None on an older gateway."""
    word = afterheat_model_state(state)
    percent = _number_or_none(state.get("afterheat_model_progress_percent"))
    if word is None and percent is None and not isinstance(state.get("afterheat_model_text"), str):
        return None
    text = state.get("afterheat_model_text")
    return {
        "model_state": word,
        "learning_progress": None if percent is None else int(round(percent)),
        "learning_text": text if isinstance(text, str) and text else None,
    }
