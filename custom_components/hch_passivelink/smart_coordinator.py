"""PassiveLink coordinator extensions for Pi control and HA room inputs."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import timedelta

from homeassistant.util import dt as dt_util

from homeassistant.components import persistent_notification
from homeassistant.core import Event, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)

from .const import (
    CONF_FORECAST_HIGH_ENTITY,
    CONF_HEATING_PUMP_ENTITY,
    CONF_HEATING_SUPPLY_ENTITY,
    CONF_HEATING_SUPPLY_WANTED_ENTITY,
    CONF_TODAY_HIGH_ENTITY,
    DEFAULT_FORECAST_HIGH_ENTITY,
    DEFAULT_TODAY_HIGH_ENTITY,
    DOMAIN,
    ROOM_SENSOR_KEYS,
    HUMIDITY_OVERSHOOT_PCT,
    ROOM_SENSOR_RANGES,
)
from .forecast_source import forecast_signals, resolve_entity, water_signals
from .coordinator import (
    HEALTH_ISSUE_DELAY,
    ISSUE_CONTROLLER_TOKEN,
    ISSUE_CONTROLLER_UNREACHABLE,
    PassiveLinkCoordinator,
)
from .room_catalog import build_catalog, legacy_payload, sources_from_setup, tracked_entities
from .weather_source import dew_point_c, weather_payload
from .runtime_memory import RuntimeMemory
from .sensor_age import reported_age_seconds

_LOGGER = logging.getLogger(__name__)
SIGNAL_VALID_FOR = 300
WATER_VALID_FOR = 120   # the heating supply: the Pi drops it 2 min after it came anyway
WATER_PUSH_MIN_S = 10.0
# How often HA's area/sensor catalogue is sent to the Pi for the WebUI page "Rum".
CATALOG_INTERVAL = timedelta(minutes=10)
# The Pi keeps the catalogue in memory; resend it when it is older than this (or gone after a restart).
CATALOG_MAX_AGE_S = 900


ROOM_SENSOR_LABELS = {
    "temperature": "temperatur",
    "humidity": "luftfugtighed",
    "co2": "CO2",
    "pm25": "PM2.5",
}


_NO_DATA = {"unknown", "unavailable", "none", ""}


def _state_age(hass, entity_id: str, state, now, memory) -> int | None:
    if memory is not None:
        return memory.age_seconds(entity_id, state, now)
    return reported_age_seconds(state, now)


def device_seen_age(hass, entity_id: str, now, memory) -> int | None:
    """Seconds since the device behind a sensor last reported anything at all.

    A sensor that reports only on change (PM2.5) keeps an old value while the
    device is fine; its sibling entities (CO2, temperature) show that it is alive.
    """
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None or not entry.device_id:
        return None
    best: int | None = None
    for other in er.async_entries_for_device(registry, entry.device_id):
        state = hass.states.get(other.entity_id)
        if state is None or state.state in _NO_DATA:
            continue
        age = _state_age(hass, other.entity_id, state, now, memory)
        if age is not None and (best is None or age < best):
            best = age
    return best


def room_readings(
    hass, source: dict[str, object], *, memory: RuntimeMemory | None = None, device_seen: bool = False,
) -> tuple[dict[str, object], dict[str, str], dict[str, str]]:
    """Valid values (with ages), their entities, and selected sensors without a valid value.

    A sensor counts as missing only when one is selected for the kind and it is
    gone from the state machine, unavailable/unknown, non-numeric or out of range.
    ``memory`` keeps real report times across Home Assistant restarts;
    ``device_seen`` adds how recently the whole device was heard from.
    """
    values: dict[str, object] = {}
    entities: dict[str, str] = {}
    missing: dict[str, str] = {}
    now = dt_util.utcnow()
    device_ages: list[int] = []
    for kind, (minimum, maximum) in ROOM_SENSOR_RANGES.items():
        entity_id = source.get(kind)
        if not entity_id:
            continue
        state = hass.states.get(entity_id)
        if state is None or state.state in _NO_DATA:
            missing[kind] = str(entity_id)
            continue
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            missing[kind] = str(entity_id)
            continue
        if kind == "humidity" and maximum < value <= maximum + HUMIDITY_OVERSHOOT_PCT:
            value = maximum  # fog: a reading just over 100 % means saturated air
        # The Pi rejects the whole message on one out-of-range value.
        if not minimum <= value <= maximum:
            missing[kind] = str(entity_id)
            continue
        values[kind] = value
        entities[kind] = str(entity_id)
        age = _state_age(hass, str(entity_id), state, now, memory)
        if age is not None:
            values[f"{kind}_age_s"] = age
        if device_seen:
            seen = device_seen_age(hass, str(entity_id), now, memory)
            if seen is not None:
                device_ages.append(seen)
                values[f"{kind}_device_seen_age_s"] = seen
    if device_ages:
        # The worst device in the room, so one dead device never hides behind a live one.
        values["device_seen_age_s"] = max(device_ages)
    temperature, humidity = values.get("temperature"), values.get("humidity")
    if isinstance(temperature, float) and isinstance(humidity, float):
        dew = dew_point_c(temperature, humidity)
        if dew is not None:
            values["dew_point_c"] = dew
    return values, entities, missing


def describe_missing_sensors(missing: dict[str, dict[str, str]]) -> list[str]:
    """Danish lines for the UI, e.g. "Køkken: luftfugtighed (sensor.rh) mangler data"."""
    return [
        f"{room}: {ROOM_SENSOR_LABELS.get(kind, kind)} ({entity_id}) mangler data"
        for room, kinds in missing.items()
        for kind, entity_id in kinds.items()
    ]


class SmartPassiveLinkCoordinator(PassiveLinkCoordinator):
    """Keep PassiveLink receive-only while adding a separate Pi controller API."""

    def __init__(self, *args, controller_client=None, room_sources=None,
                 smart_input_valid_for: int = 180, unit_power_entity: str | None = None,
                 energy_entities: dict[str, str | None] | None = None,
                 weather_entity: str | None = None,
                 climate_entities: dict[str, str] | None = None,
                 water_entities: dict[str, str] | None = None,
                 rooms_enabled: bool | None = None,
                 device_seen_enabled: bool = False,
                 **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # Real report times of the room sensors survive a Home Assistant restart.
        self.age_memory = RuntimeMemory(self.hass, self.entry_id)
        # Optional (off by default): tell the Pi how recently each sensor's device was heard from.
        self.device_seen_enabled = bool(device_seen_enabled)
        self._controller_lost_since: float | None = None
        self._reconnect_task: asyncio.Task | None = None
        self.controller_client = controller_client
        self.controller_state: dict[str, object] = {}
        self.controller_task = None
        # Rooms from the old options flow: sent once to the Pi to be taken over,
        # and used only while the Pi has no room setup of its own.
        self.room_sources = list(room_sources or [])
        self.rooms_enabled = bool(self.room_sources) if rooms_enabled is None else bool(rooms_enabled)
        # The room setup made in the Dantherm WebUI (Opsætning → Rum), read from the Pi.
        self.pi_rooms: list[dict[str, object]] | None = None
        self._room_entities: list[str] = []
        self._remove_catalog_timer = None
        self._room_cycle_task: asyncio.Task | None = None
        # Set once the Pi says it has taken the old rooms over (or has its own).
        self._pi_migrated = False
        self.smart_input_valid_for = max(30, min(900, int(smart_input_valid_for)))
        self._remove_room_listener = None
        self._remove_room_timer = None
        self._room_send_task: asyncio.Task | None = None
        # Automatic fireplace signal. The Pi leases it for SIGNAL_VALID_FOR
        # seconds and HA renews it every minute while it is on, so a stopped
        # HA lets it expire on the Pi instead of holding fireplace mode.
        self.fireplace_signal = False
        self._remove_signal_timer = None
        # Optional power meter on the unit, leased to the Pi like the fireplace signal.
        self.unit_power_entity = unit_power_entity
        self._remove_power_listener = None
        self._power_sent_at = 0.0
        # Optional daily energy meter and prices for the Pi's energy tiles; renewed each minute.
        self.energy_entities = {
            field: entity_id for field, entity_id in (energy_entities or {}).items() if entity_id
        }
        self.weather_entity = weather_entity if weather_entity and weather_entity.startswith("weather.") else None
        self._remove_weather_listener = None
        self._weather_sent_at = 0.0
        # Forecast highs for the Pi's night cooling
        # (options: a chosen entity, "" for none, or absent for the default).
        self.climate_entities = dict(climate_entities or {})
        # The district-heating unit's heating supply (measured / wanted) for the afterheat's water side:
        # sent on change (at most every WATER_PUSH_MIN_S) and each minute; the Pi uses it only while fresh.
        self.water_entities = {key: value for key, value in (water_entities or {}).items() if value}
        self._remove_water_listener = None
        self._water_sent_at = 0.0
        self._cancel_water_push = None  # a push held back by WATER_PUSH_MIN_S, sent when it has passed

    def co2_offset(self) -> int:
        """The Pi's CO2 calibration, so HA shows the same corrected CO2 as the WebUI."""
        offset = self.controller_state.get("co2_offset")
        if isinstance(offset, (int, float)) and not isinstance(offset, bool) and -1000 <= offset <= 1000:
            return int(offset)
        return 0

    def extract_air_override(self) -> float | None:
        """The Pi's duct 1-Wire sensor while the Pi shows it as the extract air (else the bus T3 is used)."""
        client = self.controller_client
        if client is None or not getattr(client, "is_fresh", False):
            return None
        state = self.controller_state
        if state.get("extract_air_temperature_source") != "onewire_extract_duct":
            return None
        value = state.get("extract_air_temperature")
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                and math.isfinite(value) and -40.0 <= value <= 60.0:
            return float(value)
        return None

    def supply_air_override(self) -> float | None:
        """The Pi's own after-coil sensor while the Pi shows it and answers (else the bus value is used).

        Only when the Pi's /state says the shown supply air comes from the 1-Wire
        sensor (actual_supply_air_temperature_source "onewire_after_coil"); when the
        Pi falls back to HAC1 or stops answering, HA uses the bus value as before.
        """
        client = self.controller_client
        if client is None or not getattr(client, "is_fresh", False):
            return None
        state = self.controller_state
        source = state.get("actual_supply_air_temperature_source")
        if not isinstance(source, str) or not source.startswith("onewire"):
            return None
        value = state.get("actual_supply_air_temperature")
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                and math.isfinite(value) and -20.0 <= value <= 60.0:
            return float(value)
        return None

    @callback
    def async_handle_controller_update(self, state: dict[str, object]) -> None:
        self.controller_state = dict(state)
        if self.data and hasattr(self, "_update_derived_temperatures"):
            self._update_derived_temperatures(self.data)
        self._sync_alarm_notifications(state.get("diagnostics_alarms"))
        # Controller entities use the same coordinator listener mechanism as
        # PassiveLink entities, but controller state remains separately namespaced.
        self.async_update_listeners()

    @callback
    def _sync_alarm_notifications(self, alarms: object) -> None:
        """One HA notification per active Pi diagnostics alarm, dismissed when it clears."""
        if not isinstance(alarms, list):
            return
        active = {
            str(alarm["code"]): str(alarm.get("text") or alarm["code"])
            for alarm in alarms
            # Info alarms (e.g. exchanger frost risk, which the unit handles itself) stay on the Pi's page only.
            if isinstance(alarm, dict) and alarm.get("code") and alarm.get("severity") != "info"
        }
        known = getattr(self, "_alarm_codes", set())
        for code in active.keys() - known:
            persistent_notification.async_create(
                self.hass, active[code], title="Ventilation",
                notification_id=f"hch5_diagnostics_{code}",
            )
        for code in known - active.keys():
            persistent_notification.async_dismiss(self.hass, f"hch5_diagnostics_{code}")
        self._alarm_codes = set(active)

    @callback
    def _handle_controller_connected(self) -> None:
        """The Pi answers again: send rooms and catalogue at once instead of waiting for the timers."""
        if not self.rooms_enabled or self.controller_client is None:
            return
        if self._room_cycle_task is not None and not self._room_cycle_task.done():
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self.hass.async_create_background_task(
            self._async_room_cycle(catalog=True), "Dantherm HCH Pi reconnect room push"
        )

    @callback
    def _handle_controller_disconnected(self) -> None:
        """Notify controller entities immediately when the Pi stops answering."""
        self.async_update_listeners()

    def _update_health_issues(self) -> None:
        super()._update_health_issues()
        self._update_controller_health()

    def _update_controller_health(self) -> None:
        """Repair issue when the Pi controller API stays away; also unfreezes a stuck poll loop."""
        client = self.controller_client
        if client is None:
            return
        now = time.monotonic()
        if client.connected and not client.is_fresh:
            # The poll loop is stuck or dead: do not show old values as live.
            client.connected = False
            client.last_error = "No answer from the controller"
            self.async_update_listeners()
        if client.connected:
            self._controller_lost_since = None
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_CONTROLLER_UNREACHABLE)
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_CONTROLLER_TOKEN)
            return
        self._controller_lost_since = self._controller_lost_since or now
        if now - self._controller_lost_since <= HEALTH_ISSUE_DELAY:
            return
        rejected = bool(client.auth_failed)
        ir.async_delete_issue(
            self.hass, DOMAIN, ISSUE_CONTROLLER_UNREACHABLE if rejected else ISSUE_CONTROLLER_TOKEN
        )
        ir.async_create_issue(
            self.hass, DOMAIN, ISSUE_CONTROLLER_TOKEN if rejected else ISSUE_CONTROLLER_UNREACHABLE,
            is_fixable=False, severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_CONTROLLER_TOKEN if rejected else ISSUE_CONTROLLER_UNREACHABLE,
        )

    async def async_controller_command(self, patch: dict[str, object]) -> dict[str, object]:
        if self.controller_client is None:
            raise ConnectionError("Controller API is not configured")
        return await self.controller_client.async_command(patch)

    def _room_payload(self) -> dict[str, dict[str, object]]:
        """Build leased room observations plus controller metadata.

        HA remains only a sensor catalogue/frontend. Priority and control flags
        are hints to the Pi; all demand calculation stays on the controller.
        """
        rooms: dict[str, dict[str, object]] = {}
        for source in SmartPassiveLinkCoordinator.active_room_sources(self):
            name = str(source.get("name") or "").strip()
            if not name:
                continue
            values: dict[str, object] = {
                "source": "home_assistant",
                "measurement_age_version": 1,
                "enabled": bool(source.get("enabled", True)),
                "control": bool(source.get("control", True)),
                "priority": str(source.get("priority") or "auto"),
                "room_type": str(source.get("room_type") or "auto"),
            }
            readings, entities, missing = room_readings(
                self.hass, source, memory=getattr(self, "age_memory", None),
                device_seen=bool(getattr(self, "device_seen_enabled", False)),
            )
            values.update(readings)
            # A room without one valid value stays out: an older Pi rejects the
            # whole message for a room it does not know with no measurements.
            if entities:
                # Lets the Pi show which HA sensor each value came from.
                values["entities"] = entities
                if missing:
                    # Selected sensors without a valid value right now, so the Pi
                    # can tell them from kinds no sensor was chosen for. Older Pi
                    # versions ignore unknown keys.
                    values["missing_sensors"] = list(missing)
                rooms[name] = values
        return rooms

    def missing_room_sensors(self) -> dict[str, dict[str, str]]:
        """Selected room sensors without a valid value: {room: {kind: entity_id}}.

        Also covers rooms where every selected sensor is down, which the
        payload leaves out entirely.
        """
        result: dict[str, dict[str, str]] = {}
        for source in SmartPassiveLinkCoordinator.active_room_sources(self):
            name = str(source.get("name") or "").strip()
            if not name:
                continue
            _readings, _entities, missing = room_readings(
                self.hass, source, memory=getattr(self, "age_memory", None)
            )
            if missing:
                result[name] = missing
        return result

    def active_room_sources(self) -> list[dict[str, object]]:
        """The rooms set up on the Pi, or the old options-flow rooms until the Pi has some."""
        pi_rooms = getattr(self, "pi_rooms", None)
        if getattr(self, "_pi_migrated", False) or pi_rooms:
            return sources_from_setup(pi_rooms or [])
        return list(self.room_sources)

    @callback
    def _apply_room_setup(self, view: object) -> None:
        if not isinstance(view, dict) or not isinstance(view.get("rooms"), list):
            return
        self.pi_rooms = [room for room in view["rooms"] if isinstance(room, dict)]
        self._pi_migrated = view.get("migrated") is True or bool(self.pi_rooms)
        self._update_room_listener()

    @callback
    def _update_room_listener(self) -> None:
        """Follow the sensors of the current rooms; they change when the WebUI setup changes."""
        entity_ids = tracked_entities(self.active_room_sources())
        if entity_ids == self._room_entities and (self._remove_room_listener is not None or not entity_ids):
            return
        if self._remove_room_listener is not None:
            self._remove_room_listener()
            self._remove_room_listener = None
        self._room_entities = entity_ids
        if entity_ids:
            self._remove_room_listener = async_track_state_change_event(
                self.hass, entity_ids, self._schedule_room_push
            )

    async def async_send_catalog(self) -> None:
        """Send HA's areas and sensors to the Pi and take its room setup back."""
        if self.controller_client is None or not self.rooms_enabled:
            return
        try:
            view = await self.controller_client.async_send_catalog(
                build_catalog(self.hass),
                None if self._pi_migrated else (legacy_payload(self.room_sources) or None),
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - an older Pi has no room setup; keep the old rooms
            _LOGGER.debug("Unable to send the room catalogue to the Pi controller: %s", error)
            return
        self._apply_room_setup(view)

    async def async_refresh_room_setup(self) -> None:
        """Read the room setup from the Pi; resend the catalogue if the Pi has lost it."""
        if self.controller_client is None or not self.rooms_enabled:
            return
        try:
            view = await self.controller_client.async_get_rooms()
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - keep the last known setup
            _LOGGER.debug("Unable to read the room setup from the Pi controller: %s", error)
            return
        age = view.get("catalog_age_seconds") if isinstance(view, dict) else None
        if not isinstance(age, (int, float)) or age > CATALOG_MAX_AGE_S:
            await self.async_send_catalog()
            return
        self._apply_room_setup(view)

    async def _async_room_cycle(self, *, catalog: bool = False) -> None:
        if getattr(self, "_room_cycle_in_progress", False):
            return
        self._room_cycle_in_progress = True
        try:
            try:
                async with asyncio.timeout(15 if catalog else 8):
                    if catalog:
                        await self.async_send_catalog()
                    else:
                        await self.async_refresh_room_setup()
            except TimeoutError:
                _LOGGER.debug("Pi room setup check timed out; renewing room lease immediately")
            await self.async_send_room_inputs()
        finally:
            self._room_cycle_in_progress = False

    async def async_send_room_inputs(self) -> None:
        if self.controller_client is None or not self.rooms_enabled:
            return
        if not self.active_room_sources():
            return
        payload = self._room_payload()
        for attempt in range(2):
            try:
                await self.controller_client.async_send_rooms(
                    payload, self.smart_input_valid_for
                )
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - fire-and-forget push, never fatal
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                # Covers OSError/ConnectionError/TimeoutError plus aiohttp's own
                # exception hierarchy (e.g. ServerDisconnectedError), which does
                # not subclass the builtins above and previously escaped this
                # background task and failed config entry unload/reload.
                _LOGGER.debug("Unable to push room data to Pi controller: %s", error)

    async def async_set_fireplace_signal(self, value: bool) -> None:
        if self.controller_client is None:
            raise ConnectionError("Controller API is not configured")
        self.fireplace_signal = bool(value)
        await self.controller_client.async_send_signals(
            {"fireplace": self.fireplace_signal}, SIGNAL_VALID_FOR
        )
        self.async_update_listeners()

    def _unit_power(self) -> float | None:
        state = self.hass.states.get(self.unit_power_entity) if self.unit_power_entity else None
        if state is None:
            return None
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            return None
        if str(state.attributes.get("unit_of_measurement", "W")).lower() == "kw":
            value *= 1000
        return value if 0 <= value <= 5000 else None

    async def _async_send_unit_power(self) -> None:
        power = self._unit_power()
        if self.controller_client is None or power is None:
            return
        self._power_sent_at = self.hass.loop.time()
        try:
            await self.controller_client.async_send_signals(
                {"unit_power_w": round(power, 1)}, SIGNAL_VALID_FOR
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - retried on the next change or minute
            _LOGGER.debug("Unable to send unit power to Pi controller: %s", error)

    @callback
    def _schedule_unit_power(self, _event: Event | None = None) -> None:
        # A Shelly reports every few seconds; ten seconds is plenty for a display.
        if _event is not None and self.hass.loop.time() - self._power_sent_at < 10:
            return
        self.hass.async_create_background_task(
            self._async_send_unit_power(), "Dantherm HCH unit power push"
        )

    def _energy_signal(self, field: str, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            return None
        unit = str(state.attributes.get("unit_of_measurement") or "").lower()
        if field == "unit_energy_measured_today_kwh":
            if unit == "wh":
                value /= 1000
            elif unit == "mwh":
                value *= 1000
            return value if 0 <= value <= 10000 else None
        # Prices must reach the Pi in kr/kWh; Danish price sensors often use øre/kWh.
        if "øre" in unit or "ore/" in unit:
            value /= 100
        if unit.endswith("/mwh"):
            value /= 1000
        return value if 0 <= value <= 100 else None

    async def _async_send_energy_signals(self) -> None:
        if self.controller_client is None or not self.energy_entities:
            return
        signals = {}
        for field, entity_id in self.energy_entities.items():
            value = self._energy_signal(field, entity_id)
            if value is not None:
                signals[field] = round(value, 4)
        if not signals:
            return
        try:
            await self.controller_client.async_send_signals(signals, SIGNAL_VALID_FOR)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - retried on the next minute
            _LOGGER.debug("Unable to send energy data to Pi controller: %s", error)

    async def _async_send_weather(self) -> None:
        if self.controller_client is None or not self.weather_entity:
            return
        state = self.hass.states.get(self.weather_entity)
        weather = weather_payload(self.weather_entity, state)
        try:
            await self.controller_client.async_send_signals({"weather": weather}, SIGNAL_VALID_FOR)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - weather is optional; retry next minute
            _LOGGER.debug("Unable to send weather data to Pi controller: %s", error)

    @callback
    def _schedule_weather_push(self, _event: Event | None = None) -> None:
        if _event is not None and self.hass.loop.time() - self._weather_sent_at < 10:
            return
        self._weather_sent_at = self.hass.loop.time()
        self.hass.async_create_background_task(
            self._async_send_weather(), "Dantherm HCH weather push"
        )

    def _climate_payload(self) -> dict[str, object]:
        exists = lambda entity_id: self.hass.states.get(entity_id) is not None  # noqa: E731
        forecast = resolve_entity(self.climate_entities, CONF_FORECAST_HIGH_ENTITY, DEFAULT_FORECAST_HIGH_ENTITY, exists)
        today = resolve_entity(self.climate_entities, CONF_TODAY_HIGH_ENTITY, DEFAULT_TODAY_HIGH_ENTITY, exists)
        return forecast_signals(self.hass.states.get, forecast, today)

    async def _async_send_climate_signals(self) -> None:
        """Forecast highs (night cooling) for the Pi, renewed each minute."""
        if self.controller_client is None:
            return
        payload = self._climate_payload()
        if not payload:
            return
        try:
            await self.controller_client.async_send_signals(payload, SIGNAL_VALID_FOR)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - optional; retried next minute
            _LOGGER.debug("Unable to send the forecast highs to Pi controller: %s", error)

    def _water_payload(self) -> dict[str, object]:
        return water_signals(self.hass.states.get, self.water_entities.get(CONF_HEATING_SUPPLY_ENTITY),
                             self.water_entities.get(CONF_HEATING_SUPPLY_WANTED_ENTITY),
                             self.water_entities.get(CONF_HEATING_PUMP_ENTITY))

    async def _async_send_water_signals(self) -> None:
        """The heating supply for the Pi's afterheat (0.9.0-beta.26); nothing without chosen entities."""
        if self.controller_client is None or not self.water_entities:
            return
        payload = self._water_payload()
        if not payload:
            return
        sent_before, self._water_sent_at = self._water_sent_at, self.hass.loop.time()
        try:
            await self.controller_client.async_send_signals(payload, WATER_VALID_FOR)
        except asyncio.CancelledError:
            self._water_sent_at = sent_before
            raise
        except Exception as error:  # noqa: BLE001 - optional; retried on the next change or minute
            self._water_sent_at = sent_before  # a failed send holds nothing back
            _LOGGER.debug("Unable to send the heating supply to Pi controller: %s", error)

    @callback
    def _schedule_water_push(self, _event: Event | None = None) -> None:
        """Send the heating supply now, or (a change within WATER_PUSH_MIN_S of the last send) once when
        that time has passed: a change is never dropped until the next minute's renewal."""
        if _event is not None:
            wait = WATER_PUSH_MIN_S - (self.hass.loop.time() - self._water_sent_at)
            if wait > 0:
                if self._cancel_water_push is None:
                    self._cancel_water_push = async_call_later(self.hass, wait, self._water_push_later)
                return
        self.hass.async_create_background_task(
            self._async_send_water_signals(), "Dantherm HCH heating supply push"
        )

    @callback
    def _water_push_later(self, _now: object = None) -> None:
        self._cancel_water_push = None
        self._schedule_water_push()

    async def _async_renew_signals(self) -> None:
        await self._async_send_unit_power()
        await self._async_send_energy_signals()
        await self._async_send_weather()
        await self._async_send_climate_signals()
        await self._async_send_water_signals()
        if self.controller_client is None or not self.fireplace_signal:
            return
        try:
            await self.controller_client.async_send_signals(
                {"fireplace": True}, SIGNAL_VALID_FOR
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - renewal retries next minute
            _LOGGER.debug("Unable to renew fireplace signal: %s", error)

    @callback
    def _schedule_room_push(self, _event: Event | None = None) -> None:
        if self._room_send_task is not None and not self._room_send_task.done():
            return

        async def delayed_push() -> None:
            await asyncio.sleep(1)
            await self.async_send_room_inputs()

        self._room_send_task = self.hass.async_create_background_task(
            delayed_push(), "Dantherm HCH Smart Auto room push"
        )

    async def async_start_controller(self) -> None:
        if self.controller_client is None:
            return
        await self.age_memory.async_load()
        self.controller_client._update = self.async_handle_controller_update
        self.controller_client.on_connected = self._handle_controller_connected
        self.controller_client.on_disconnected = self._handle_controller_disconnected
        # Seed controller_state before platforms load so hardware_profile matches on startup
        # (prevents an infinite reload loop on installations without afterheat or HAC 1).
        try:
            async with asyncio.timeout(5):
                await self.controller_client.async_get_state()
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - background loop retries if the Pi is offline
            _LOGGER.debug("Initial Pi controller state fetch skipped: %s", error)
        self.controller_task = self.hass.async_create_background_task(
            self.controller_client.run(), "Dantherm HCH Pi controller API"
        )
        self._remove_signal_timer = async_track_time_interval(
            self.hass,
            callback(lambda _now: self.hass.async_create_background_task(
                self._async_renew_signals(), "Dantherm HCH fireplace signal renewal"
            )),
            timedelta(seconds=60),
        )
        if self.unit_power_entity:
            self._remove_power_listener = async_track_state_change_event(
                self.hass, [self.unit_power_entity], self._schedule_unit_power
            )
            self._schedule_unit_power()
        if self.energy_entities:
            self.hass.async_create_background_task(
                self._async_send_energy_signals(), "Dantherm HCH energy data push"
            )
        if self.weather_entity:
            self._remove_weather_listener = async_track_state_change_event(
                self.hass, [self.weather_entity], self._schedule_weather_push
            )
            self._schedule_weather_push()
        self.hass.async_create_background_task(
            self._async_send_climate_signals(), "Dantherm HCH forecast push"
        )
        if self.water_entities:
            self._remove_water_listener = async_track_state_change_event(
                self.hass, list(self.water_entities.values()), self._schedule_water_push
            )
            self._schedule_water_push()
        if self.rooms_enabled:
            self._update_room_listener()
            self._remove_room_timer = async_track_time_interval(
                self.hass,
                callback(lambda _now: self.hass.async_create_background_task(
                    self._async_room_cycle(), "Dantherm HCH Smart Auto room cycle"
                )),
                timedelta(seconds=60),
            )
            self._remove_catalog_timer = async_track_time_interval(
                self.hass,
                callback(lambda _now: self.hass.async_create_background_task(
                    self.async_send_catalog(), "Dantherm HCH room catalogue"
                )),
                CATALOG_INTERVAL,
            )
            self._room_cycle_task = self.hass.async_create_background_task(
                self._async_room_cycle(catalog=True), "Dantherm HCH room catalogue and push"
            )

    async def async_shutdown(self) -> None:
        if self._remove_water_listener is not None:
            self._remove_water_listener()
            self._remove_water_listener = None
        if self._cancel_water_push is not None:
            self._cancel_water_push()
            self._cancel_water_push = None
        if self._remove_weather_listener is not None:
            self._remove_weather_listener()
            self._remove_weather_listener = None
        if self._remove_power_listener is not None:
            self._remove_power_listener()
            self._remove_power_listener = None
        if self._remove_signal_timer is not None:
            self._remove_signal_timer()
            self._remove_signal_timer = None
        if self._remove_room_listener is not None:
            self._remove_room_listener()
            self._remove_room_listener = None
        if self._remove_room_timer is not None:
            self._remove_room_timer()
            self._remove_room_timer = None
        if self._remove_catalog_timer is not None:
            self._remove_catalog_timer()
            self._remove_catalog_timer = None
        if self._room_cycle_task is not None and not self._room_cycle_task.done():
            self._room_cycle_task.cancel()
            try:
                await self._room_cycle_task
            except asyncio.CancelledError:
                pass
            except Exception as error:  # noqa: BLE001 - never block shutdown
                _LOGGER.debug("Room catalogue task ended with error during shutdown: %s", error)
        self._room_cycle_task = None
        if self._reconnect_task is not None and not self._reconnect_task.done():
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
            except Exception as error:  # noqa: BLE001 - never block shutdown
                _LOGGER.debug("Reconnect push task ended with error during shutdown: %s", error)
        self._reconnect_task = None
        if self._room_send_task is not None:
            self._room_send_task.cancel()
            try:
                await self._room_send_task
            except asyncio.CancelledError:
                pass
            except Exception as error:  # noqa: BLE001 - never block shutdown
                _LOGGER.debug("Room push task ended with error during shutdown: %s", error)
            self._room_send_task = None
        if self.controller_client is not None:
            await self.controller_client.stop()
        if self.controller_task is not None:
            self.controller_task.cancel()
            try:
                await self.controller_task
            except asyncio.CancelledError:
                pass
            self.controller_task = None
        await self.age_memory.async_save()
        await super().async_shutdown()
