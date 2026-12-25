"""HTTP client for the Raspberry Pi HCH controller.

Home Assistant is a remote control and sensor source only. The Pi remains the
controller/source of truth and is the only component that may write Modbus.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from aiohttp import ClientError, ClientSession, ClientTimeout

_LOGGER = logging.getLogger(__name__)


class ControllerRejectedError(ConnectionError):
    """The Pi refused a request (HTTP 4xx); its message is meant for the user.

    Subclasses ConnectionError so existing handlers keep catching it.
    """

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class ControllerApiClient:
    def __init__(
        self,
        session: ClientSession,
        host: str,
        port: int,
        token: str,
        update: Callable[[dict[str, object]], None],
        *,
        poll_seconds: float = 5.0,
    ) -> None:
        self.session = session
        self.base_url = f"http://{host}:{int(port)}"
        self.token = token
        self._update = update
        self.poll_seconds = max(2.0, float(poll_seconds))
        self.connected = False
        self._stopped = False
        self.last_error: str | None = None
        # Monotonic time of the last answer from the Pi (any successful request).
        self.last_ok: float | None = None
        # True while the Pi rejects the token (HTTP 401/403).
        self.auth_failed = False
        # Called once when the Pi rejects the token (starts a reauth flow).
        self.on_auth_failed: Callable[[], None] | None = None
        # Called when the Pi answers again after having been away (or on the first answer).
        self.on_connected: Callable[[], None] | None = None
        # Called when a previously connected client loses its connection.
        self.on_disconnected: Callable[[], None] | None = None
        self._ever_connected = False

    @property
    def is_fresh(self) -> bool:
        """Connected and answered recently (a stuck poll loop must not look healthy)."""
        if not self.connected or self.last_ok is None:
            return False
        return time.monotonic() - self.last_ok <= max(30.0, 4 * self.poll_seconds)

    def _mark_ok(self) -> None:
        was_connected = self.connected
        first_ever = not self._ever_connected
        self._ever_connected = True
        self.connected = True
        self.last_error = None
        self.last_ok = time.monotonic()
        self.auth_failed = False
        if not was_connected and not first_ever and self.on_connected is not None:
            try:
                self.on_connected()
            except Exception:  # noqa: BLE001 - a callback must never break the poll loop
                _LOGGER.exception("Controller reconnect callback failed")

    def _mark_disconnected(self, error: object) -> None:
        was_connected = self.connected
        self.connected = False
        self.last_error = str(error)
        if was_connected and self.on_disconnected is not None:
            try:
                self.on_disconnected()
            except Exception:  # noqa: BLE001 - a callback must never break the poll loop
                _LOGGER.exception("Controller disconnect callback failed")

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    async def _json(self, method: str, path: str, payload: dict | None = None) -> dict[str, object]:
        async with self.session.request(
            method,
            f"{self.base_url}{path}",
            headers=self.headers,
            json=payload,
            timeout=ClientTimeout(total=10),
        ) as response:
            try:
                body = await response.json(content_type=None)
            except ValueError:
                body = None
            if response.status == 401 or (
                response.status == 403 and method == "GET" and path.split("?", 1)[0].endswith("/state")
            ):
                # A 403 on a command can be a scope or role refusal with a fine token.
                self._note_auth_failure()
            if response.status >= 400:
                message = body.get("error") if isinstance(body, dict) else None
                if isinstance(message, str) and message.strip() and 400 <= response.status < 500:
                    raise ControllerRejectedError(message.strip(), response.status)
                raise ConnectionError(message or f"Controller HTTP {response.status}")
            if not isinstance(body, dict):
                raise ConnectionError("Controller returned invalid JSON")
            return body

    def _note_auth_failure(self) -> None:
        first = not self.auth_failed
        self.auth_failed = True
        if first and self.on_auth_failed is not None:
            try:
                self.on_auth_failed()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Controller reauth callback failed")

    async def async_get_state(self) -> dict[str, object]:
        state = await self._json("GET", "/api/controller/state?compact=1")
        self._mark_ok()
        self._update(state)
        return state

    async def async_command(self, patch: dict[str, object]) -> dict[str, object]:
        if "enabled" in patch:
            raise ValueError("Pi controller cannot be disabled")
        state = await self._json("POST", "/api/controller/command", patch)
        self._mark_ok()
        self._update(state)
        return state

    async def async_send_rooms(self, rooms: dict[str, dict[str, object]], valid_for_s: int = 180) -> dict[str, object]:
        state = await self._json(
            "POST",
            "/api/controller/inputs",
            {"source": "home_assistant", "valid_for_s": int(valid_for_s), "rooms": rooms},
        )
        self._mark_ok()
        self._update(state)
        return state

    async def async_send_catalog(
        self, areas: list[dict[str, object]], legacy_rooms: dict[str, dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """HA's areas and sensors for the WebUI page "Rum"; answers with the room setup.

        ``legacy_rooms`` (the old options-flow rooms) lets the Pi take them
        over once, if it has no room setup yet.
        """
        payload: dict[str, object] = {"source": "home_assistant", "areas": areas}
        if legacy_rooms:
            payload["legacy_rooms"] = legacy_rooms
        return await self._json("POST", "/api/controller/ha-catalog", payload)

    async def async_get_rooms(self) -> dict[str, object]:
        """The room setup on the Pi (rooms, catalogue age)."""
        return await self._json("GET", "/api/controller/rooms?catalog=0")

    async def async_send_signals(self, signals: dict[str, object], valid_for_s: int = 300) -> dict[str, object]:
        """Leased external switches, e.g. the automatic fireplace signal."""
        state = await self._json(
            "POST",
            "/api/controller/signals",
            {**signals, "valid_for_s": int(valid_for_s)},
        )
        self._mark_ok()
        self._update(state)
        return state

    async def async_probe(self) -> dict[str, object]:
        return await self.async_get_state()

    async def run(self) -> None:
        delay = 1.0
        while not self._stopped:
            try:
                await self.async_get_state()
                delay = 1.0
                await asyncio.sleep(self.poll_seconds)
            except asyncio.CancelledError:
                raise
            except (OSError, ClientError, ConnectionError, asyncio.TimeoutError) as error:
                self._mark_disconnected(error)
                _LOGGER.debug("Controller API reconnect: %s", error)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
            except Exception as error:  # noqa: BLE001 - the poll loop must never end
                self._mark_disconnected(error)
                _LOGGER.warning("Controller API error, retrying: %r", error)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def stop(self) -> None:
        self._stopped = True
