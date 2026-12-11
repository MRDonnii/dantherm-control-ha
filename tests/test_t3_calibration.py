"""No T3 correction; the Pi's duct sensor replaces the bus T3 (beta.30)."""
import asyncio
import unittest
import ast
import math
from pathlib import Path
from types import SimpleNamespace

from test_temperature_sync import TEMPERATURE_KEYS, coordinator_class

def coordinator(override=None):
    cls = coordinator_class()
    c = object.__new__(cls)
    c.data = {}
    c.updates = []
    c.hass = SimpleNamespace(async_create_task=asyncio.create_task)
    c._temperature_task = None
    c._temperature_sample = None
    c._night_mode = c._filter_reset_epoch = c._filter_interval_days = None
    c._efficiency_reference = None
    c._filter_reset_history = []
    c._schedule_notification_check = lambda: None
    c._update_health_issues = lambda: None
    c._auxiliary_client = None
    c.controller_state = {}
    c.extract_air_override = lambda: override[0] if override else None
    return c


def sample(extract, stamp):
    values = dict(zip(TEMPERATURE_KEYS, [20.] * len(TEMPERATURE_KEYS)))
    values.update(outdoor_temperature=0., supply_temperature=18., extract_temperature=extract,
                  exhaust_temperature=5., temperature_sample_monotonic=stamp)
    return values


class ExtractOverrideTests(unittest.IsolatedAsyncioTestCase):
    def test_bus_value_is_raw_without_override(self):
        c = coordinator()
        c.async_handle_update(sample(21., 1.))
        self.assertEqual(c.data["extract_temperature"], 21.)
        self.assertEqual(c.data["extract_temperature_raw"], 21.)
        self.assertEqual(c.data["extract_air_source"], "bus")
        self.assertEqual(c.data["supply_extract_delta"], round(18. - 21., 1))

    def test_duct_value_replaces_t3_and_feeds_derived_values(self):
        c = coordinator([21.4])
        c.async_handle_update(sample(21., 1.))
        self.assertEqual(c.data["extract_temperature"], 21.4)
        self.assertEqual(c.data["extract_temperature_raw"], 21.)
        self.assertEqual(c.data["extract_air_source"], "onewire_extract_duct")
        self.assertEqual(c.data["supply_extract_delta"], round(18. - 21.4, 1))

    def test_dropout_returns_to_bus_and_traffic_never_compounds(self):
        override = [21.4]
        c = coordinator(override)
        c.async_handle_update(sample(21., 1.))
        c.async_handle_update(dict(sample(25., 2.), co2=700))
        self.assertEqual(c.data["extract_temperature"], 21.4)
        self.assertEqual(c.data["extract_temperature_raw"], 25.)
        override.clear()
        c.async_handle_update(dict(sample(25., 3.), co2=710))
        self.assertEqual(c.data["extract_temperature"], 25.)
        self.assertEqual(c.data["extract_air_source"], "bus")

    def test_missing_bus_value(self):
        c = coordinator()
        c.async_handle_update(sample(None, 1.))
        self.assertIsNone(c.data["extract_temperature"])


class SmartOverrideTests(unittest.TestCase):
    def fn(self):
        tree = ast.parse((Path(__file__).parents[1] / "custom_components" / "hch_passivelink" / "smart_coordinator.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SmartPassiveLinkCoordinator")
        names = [n.name for n in cls.body if isinstance(n, ast.FunctionDef)]
        self.assertNotIn("t3_offset", names)
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "extract_air_override")
        ns = {"math": math}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "smart_coordinator.py", "exec"), ns)
        return ns["extract_air_override"]

    def test_only_with_duct_source_fresh_and_in_range(self):
        f = self.fn()
        def run(state, fresh=True):
            return f(SimpleNamespace(controller_client=SimpleNamespace(is_fresh=fresh), controller_state=state))
        good = {"extract_air_temperature": 21.4, "extract_air_temperature_source": "onewire_extract_duct"}
        self.assertEqual(run(good), 21.4)
        self.assertIsNone(run(good, fresh=False))
        self.assertIsNone(run(dict(good, extract_air_temperature_source="hac1_t3")))
        self.assertIsNone(run(dict(good, extract_air_temperature_source=None)))
        for bad in (None, True, "x", float("nan"), 99.0):
            self.assertIsNone(run(dict(good, extract_air_temperature=bad)))
        self.assertIsNone(f(SimpleNamespace(controller_client=None, controller_state=good)))
