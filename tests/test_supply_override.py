"""The Pi's own after-coil 1-Wire sensor replaces the bus supply air (0.9.0-beta.25)."""
import ast
import asyncio
import math
import unittest
from pathlib import Path
from types import SimpleNamespace

from test_t3_calibration import coordinator as t3_coordinator
from test_temperature_sync import TEMPERATURE_KEYS


def coordinator(override=None):
    c = t3_coordinator()
    c.supply_air_override = lambda: override[0] if override else None
    return c


def sample(supply, after, stamp):
    values = dict(zip(TEMPERATURE_KEYS, [20.] * len(TEMPERATURE_KEYS)))
    values.update(outdoor_temperature=0., supply_temperature=supply, extract_temperature=21.,
                  exhaust_temperature=5., heating_coil_after_temperature=after,
                  temperature_sample_monotonic=stamp)
    return values


def smart_override():
    tree = ast.parse((Path(__file__).parents[1] / "custom_components" / "hch_passivelink"
                      / "smart_coordinator.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SmartPassiveLinkCoordinator")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "supply_air_override")
    ns = {"math": math}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "smart_coordinator.py", "exec"), ns)
    return ns["supply_air_override"]


class SupplyOverrideTests(unittest.IsolatedAsyncioTestCase):
    def test_pi_value_replaces_bus_and_feeds_delta(self):
        c = coordinator([23.4])
        c.async_handle_update(sample(22.1, 20.5, 1.))
        self.assertEqual(c.data["supply_temperature"], 23.4)
        self.assertEqual(c.data["heating_coil_after_temperature"], 23.4)
        self.assertEqual(c.data["supply_temperature_raw"], 22.1)
        self.assertEqual(c.data["heating_coil_after_temperature_raw"], 20.5)
        self.assertEqual(c.data["supply_air_source"], "pi_onewire")
        self.assertEqual(c.data["supply_extract_delta"], round(23.4 - 21., 1))

    def test_heating_coil_air_delta_uses_pi_lift_and_never_fakes_zero(self):
        c = coordinator([23.4])
        s = dict(sample(22.1, 20.5, 1.), temperature_source="hac1_snapshot_180_209")
        # No lift or before-heater temperature on controller_state: must be None, not 0.0.
        c.async_handle_update(s)
        self.assertIsNone(c.data["heating_coil_air_delta"])

        # Explicit finite afterheat_lift from Pi.
        c.controller_state = {"afterheat_lift": 1.85}
        c.async_handle_update(dict(s, temperature_sample_monotonic=2.))
        self.assertEqual(c.data["heating_coil_air_delta"], 1.85)

        # Fallback to actual_supply_air_temperature - (actual_supply_before_heater_temperature + t2_offset_k).
        c.controller_state = {
            "actual_supply_air_temperature": 23.4,
            "actual_supply_before_heater_temperature": 21.0,
            "t2_offset_k": 0.4,
        }
        c.async_handle_update(dict(s, temperature_sample_monotonic=3.))
        self.assertEqual(c.data["heating_coil_air_delta"], 2.0)

        # Bus source still uses bus afterheat - supply.
        c_bus = coordinator(None)
        c_bus.async_handle_update(dict(sample(20.5, 22.1, 1.), temperature_source="hac1_snapshot_180_209"))
        self.assertEqual(c_bus.data["heating_coil_air_delta"], 1.6)

    def test_bus_value_without_pi(self):
        c = coordinator(None)
        c.async_handle_update(sample(22.1, 20.5, 1.))
        self.assertEqual(c.data["supply_temperature"], 22.1)
        self.assertEqual(c.data["heating_coil_after_temperature"], 20.5)
        self.assertEqual(c.data["supply_air_source"], "bus")

    def test_pi_dropping_out_returns_to_the_bus_value(self):
        override = [23.4]
        c = coordinator(override)
        c.async_handle_update(sample(22.1, 20.5, 1.))
        override.clear()
        c.async_handle_update(dict(sample(22.1, 20.5, 1.), co2=700))
        self.assertEqual(c.data["supply_temperature"], 22.1)
        self.assertEqual(c.data["heating_coil_after_temperature"], 20.5)

    async def test_auxiliary_path_keeps_bus_values_raw(self):
        override = [23.4]
        c = coordinator(override)
        async def fetch():
            return {}
        c._auxiliary_client = SimpleNamespace(async_fetch=fetch)
        c.async_handle_update(sample(22.1, 20.5, 1.))
        await c._temperature_task
        self.assertEqual(c.data["supply_temperature"], 23.4)
        # Unrelated traffic carries the stored values: the raw ones stay the bus values.
        c.async_handle_update(dict(sample(25., 25., 1.), co2=700))
        self.assertEqual(c.data["supply_temperature_raw"], 22.1)
        self.assertEqual(c.data["extract_temperature"], 21.)
        override.clear()
        c.async_handle_update(dict(sample(25., 25., 1.), co2=710))
        self.assertEqual(c.data["supply_temperature"], 22.1)
        self.assertEqual(c.data["heating_coil_after_temperature"], 20.5)
        self.assertEqual(c.data["extract_temperature"], 21.)
        c.async_handle_update(dict(sample(22.4, 20.9, 2.), co2=710))
        await c._temperature_task
        self.assertEqual(c.data["supply_temperature"], 22.4)


class SmartOverrideTests(unittest.TestCase):
    def test_only_fresh_pi_with_onewire_source(self):
        fn = smart_override()
        fresh = SimpleNamespace(is_fresh=True)

        def run(state, client=fresh):
            return fn(SimpleNamespace(controller_client=client, controller_state=state))

        good = {"actual_supply_air_temperature": 23.4, "actual_supply_air_temperature_source": "onewire_after_coil"}
        self.assertEqual(run(good), 23.4)
        self.assertIsNone(run(good, SimpleNamespace(is_fresh=False)))
        self.assertIsNone(run(good, None))
        self.assertIsNone(run(dict(good, actual_supply_air_temperature_source="hac1_t2ah")))
        self.assertIsNone(run(dict(good, actual_supply_air_temperature_source="hac1_t2ah_fallback")))
        self.assertIsNone(run(dict(good, actual_supply_air_temperature_source=None)))
        for bad in (None, "23", True, float("nan"), 85.0, -30.0):
            self.assertIsNone(run(dict(good, actual_supply_air_temperature=bad)))


if __name__ == "__main__":
    unittest.main()
