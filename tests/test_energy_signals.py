import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from hch_passivelink.smart_coordinator import SmartPassiveLinkCoordinator  # noqa: E402


def _signal(field, state, unit):
    states = {"sensor.x": SimpleNamespace(state=state, attributes={"unit_of_measurement": unit})}
    fake = SimpleNamespace(hass=SimpleNamespace(states=SimpleNamespace(get=states.get)))
    return SmartPassiveLinkCoordinator._energy_signal(fake, field, "sensor.x")


def test_energy_is_sent_in_kwh():
    assert _signal("unit_energy_measured_today_kwh", "1.36", "kWh") == pytest.approx(1.36)
    assert _signal("unit_energy_measured_today_kwh", "1360", "Wh") == pytest.approx(1.36)
    assert _signal("unit_energy_measured_today_kwh", "unavailable", "kWh") is None


def test_prices_are_sent_in_kr_per_kwh():
    assert _signal("electricity_price_dkk_kwh", "2.1", "DKK/kWh") == pytest.approx(2.1)
    assert _signal("electricity_price_dkk_kwh", "210", "øre/kWh") == pytest.approx(2.1)
    assert _signal("heat_price_dkk_kwh", "600", "DKK/MWh") == pytest.approx(0.6)
    assert _signal("heat_price_dkk_kwh", "-1", "kr/kWh") is None


def test_heating_supply_is_sent_only_when_chosen():
    import asyncio
    sent = []

    class Client:
        async def async_send_signals(self, signals, valid_for_s=300):
            sent.append((signals, valid_for_s))

    states = {"sensor.supply": SimpleNamespace(state="50.9"), "sensor.wanted": SimpleNamespace(state="51.92")}
    loop = SimpleNamespace(time=lambda: 100.0)
    fake = SimpleNamespace(hass=SimpleNamespace(states=SimpleNamespace(get=states.get), loop=loop),
                           controller_client=Client(), water_entities={}, _water_sent_at=0.0)
    fake._water_payload = lambda: SmartPassiveLinkCoordinator._water_payload(fake)
    asyncio.run(SmartPassiveLinkCoordinator._async_send_water_signals(fake))
    assert sent == []  # nothing chosen: nothing sent
    fake.water_entities = {"heating_supply_entity": "sensor.supply", "heating_supply_wanted_entity": "sensor.wanted"}
    asyncio.run(SmartPassiveLinkCoordinator._async_send_water_signals(fake))
    assert sent == [({"heating_supply_c": 50.9, "heating_supply_wanted_c": 51.92}, 120)]


def _water_fake(now, sent, fail=False):
    class Client:
        async def async_send_signals(self, signals, valid_for_s=300):
            if fail:
                raise OSError("down")
            sent.append(signals)

    states = {"sensor.supply": SimpleNamespace(state="50.9")}
    clock = {"t": now}
    tasks, later = [], []
    hass = SimpleNamespace(states=SimpleNamespace(get=states.get), loop=SimpleNamespace(time=lambda: clock["t"]),
                           async_create_background_task=lambda coro, _name: tasks.append(coro))
    fake = SimpleNamespace(hass=hass, controller_client=Client(), _water_sent_at=0.0, _cancel_water_push=None,
                           water_entities={"heating_supply_entity": "sensor.supply"})
    fake._water_payload = lambda: SmartPassiveLinkCoordinator._water_payload(fake)
    fake._async_send_water_signals = lambda: SmartPassiveLinkCoordinator._async_send_water_signals(fake)
    fake._water_push_later = lambda _now=None: SmartPassiveLinkCoordinator._water_push_later(fake, _now)
    fake._schedule_water_push = lambda event=None: SmartPassiveLinkCoordinator._schedule_water_push(fake, event)
    return fake, clock, tasks, later


def test_a_change_soon_after_a_push_is_sent_when_the_pause_has_passed(monkeypatch):
    import asyncio
    from hch_passivelink import smart_coordinator as sc
    sent, calls = [], []

    def call_later(_hass, delay, action):
        calls.append((delay, action))
        return lambda: calls.append("cancelled")
    monkeypatch.setattr(sc, "async_call_later", call_later)
    fake, clock, tasks, _later = _water_fake(100.0, sent)
    fake._schedule_water_push(object())  # a change: sent at once
    asyncio.run(tasks.pop())
    assert sent == [{"heating_supply_c": 50.9}] and fake._water_sent_at == 100.0
    clock["t"] = 104.0
    fake._schedule_water_push(object())  # within WATER_PUSH_MIN_S: held back, not dropped
    fake._schedule_water_push(object())  # ... and only once
    assert tasks == [] and len(calls) == 1 and calls[0][0] == pytest.approx(sc.WATER_PUSH_MIN_S - 4.0)
    clock["t"] = 110.0
    calls[0][1](None)  # the pause has passed: sent now
    asyncio.run(tasks.pop())
    assert len(sent) == 2 and fake._cancel_water_push is None
    # Shutting down removes the listener and cancels a held-back push.
    clock["t"] = 112.0
    fake._schedule_water_push(object())
    coordinator = object.__new__(SmartPassiveLinkCoordinator)
    for name in ("_remove_weather_listener", "_remove_power_listener", "_remove_signal_timer",
                 "_remove_room_listener", "_remove_room_timer", "_remove_catalog_timer", "_room_cycle_task",
                 "_reconnect_task", "_room_send_task", "controller_client", "controller_task"):
        setattr(coordinator, name, None)
    coordinator._remove_water_listener = lambda: calls.append("listener removed")
    coordinator._cancel_water_push = fake._cancel_water_push

    async def saved():
        return None
    coordinator.age_memory = SimpleNamespace(async_save=saved)
    base = SmartPassiveLinkCoordinator.__mro__[1]
    monkeypatch.setattr(base, "async_shutdown", lambda self: saved())
    asyncio.run(coordinator.async_shutdown())
    assert calls[-2:] == ["listener removed", "cancelled"]
    assert coordinator._cancel_water_push is None and coordinator._remove_water_listener is None


def test_a_failed_push_holds_nothing_back():
    import asyncio
    sent = []
    fake, _clock, _tasks, _later = _water_fake(100.0, sent, fail=True)
    asyncio.run(fake._async_send_water_signals())
    assert sent == [] and fake._water_sent_at == 0.0
