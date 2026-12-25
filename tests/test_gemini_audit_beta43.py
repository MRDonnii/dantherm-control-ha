"""Regression tests for 0.9.0-beta.43 room lease renewal, migration fallback and RestoreEntity availability."""
from __future__ import annotations

import ast
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

from tests.test_security_round_fixes import _load_pkg


def _load_smart_methods():
    src = (Path(__file__).parents[1] / "custom_components" / "hch_passivelink" / "smart_coordinator.py").read_text()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SmartPassiveLinkCoordinator")
    wanted = {"active_room_sources", "_async_room_cycle", "async_send_room_inputs"}
    fns = [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in wanted]
    ns = {
        "asyncio": asyncio,
        "_LOGGER": logging.getLogger("test_smart"),
        "sources_from_setup": lambda rooms: [r["name"] for r in rooms if r.get("enabled", True)],
    }
    exec(compile(ast.Module(body=fns, type_ignores=[]), "smart_coordinator.py", "exec"), ns)
    return ns


def test_room_cycle_bounds_setup_timeout_and_retries_lease_push() -> None:
    ns = _load_smart_methods()
    order: list[str] = []
    attempts = [0]

    class FakeClient:
        async def async_send_rooms(self, payload, valid_for):
            attempts[0] += 1
            order.append(f"send_{attempts[0]}")
            if attempts[0] == 1:
                raise TimeoutError("transient network hiccup")

    coord = SimpleNamespace()
    coord.controller_client = FakeClient()
    coord.rooms_enabled = True
    coord._pi_migrated = True
    coord.pi_rooms = [
        {"name": "Bath", "type": "bathroom", "enabled": True, "control": True,
         "sensors": {"humidity": "sensor.bath_rh"}},
    ]
    coord.room_sources = [{"name": "Legacy", "humidity": "sensor.legacy_rh"}]
    coord.smart_input_valid_for = 180
    coord._room_payload = lambda: {"Bath": {"humidity": 55.0}}

    async def fast_refresh():
        order.append("refresh")

    coord.async_refresh_room_setup = fast_refresh
    coord.active_room_sources = lambda: ns["active_room_sources"](coord)
    coord.async_send_room_inputs = lambda: ns["async_send_room_inputs"](coord)

    orig_sleep = asyncio.sleep
    asyncio.sleep = lambda _s: orig_sleep(0)
    try:
        asyncio.run(ns["_async_room_cycle"](coord, catalog=False))
    finally:
        asyncio.sleep = orig_sleep

    assert order == ["refresh", "send_1", "send_2"]

    # Empty Pi room list after migration must NOT revive legacy options-flow rooms.
    coord.pi_rooms = []
    coord._pi_migrated = True
    assert coord.active_room_sources() == []


def test_restored_setpoint_sensor_goes_unavailable_on_disconnect(monkeypatch) -> None:
    pkg = _load_pkg(monkeypatch, with_ha=True)
    sensor = __import__(f"{pkg}.sensor", fromlist=["DESCRIPTIONS", "PassiveLinkSensor"])
    desc = next(d for d in sensor.DESCRIPTIONS if d.key == "afterheat_room_setpoint")
    coord = SimpleNamespace(
        data={},
        available=True,
        controller_state={},
        controller_client=SimpleNamespace(connected=True),
    )
    ent = sensor.PassiveLinkSensor(coord, desc)
    ent.async_get_last_state = lambda: asyncio.sleep(0, result=SimpleNamespace(state="OFF"))
    asyncio.run(ent.async_added_to_hass())
    assert ent.available is True
    assert ent.native_value == "OFF"

    # When coordinator loses connection, restored value must NOT keep entity permanently available.
    coord.available = False
    assert ent.available is False

    # Once live data arrives, restored value is cleared.
    coord.available = True
    coord.data["afterheat_room_setpoint"] = "21"
    assert ent.native_value == "21 °C"
    assert ent._restored_value is None
