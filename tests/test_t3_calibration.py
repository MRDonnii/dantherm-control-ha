"""The Pi's T3 correction (duct_t3_offset_k) applied to the raw RS485 T3."""
import asyncio
import unittest
from types import SimpleNamespace

from test_temperature_sync import TEMPERATURE_KEYS, coordinator_class

OFFSET = 0.35


def coordinator(offset=OFFSET):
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
    c.t3_offset = lambda: offset
    return c


def sample(extract, stamp):
    values = dict(zip(TEMPERATURE_KEYS, [20.] * len(TEMPERATURE_KEYS)))
    values.update(outdoor_temperature=0., supply_temperature=18., extract_temperature=extract,
                  exhaust_temperature=5., temperature_sample_monotonic=stamp)
    return values


class T3CalibrationTests(unittest.IsolatedAsyncioTestCase):
    def test_offset_feeds_display_delta_and_efficiency(self):
        c = coordinator()
        c.async_handle_update(sample(21., 1.))
        self.assertEqual(c.data["extract_temperature"], 21.35)
        self.assertEqual(c.data["extract_temperature_raw"], 21.)
        self.assertEqual(c.data["supply_extract_delta"], round(18. - 21.35, 1))
        self.assertEqual(c.data["heat_recovery_efficiency"], round((21.35 - 5.) / 21.35 * 100, 1))

    def test_repeated_frames_never_compound(self):
        c = coordinator()
        for stamp in (1., 2., 3.):
            c.async_handle_update(sample(21., stamp))
        c.async_handle_update(dict(sample(21., 3.), co2=700))
        self.assertEqual(c.data["extract_temperature"], 21.35)

    async def test_auxiliary_path_corrects_once(self):
        c = coordinator()
        async def fetch():
            return {}
        c._auxiliary_client = SimpleNamespace(async_fetch=fetch)
        c.async_handle_update(sample(21., 1.))
        # Unrelated bus traffic between samples carries the stored value.
        c.async_handle_update(dict(sample(22., 1.), co2=700))
        await c._temperature_task
        self.assertEqual(c.data["extract_temperature"], 21.35)
        c.async_handle_update(dict(sample(22., 2.), co2=700))
        await c._temperature_task
        self.assertEqual(c.data["extract_temperature"], 22.35)
        c.async_handle_update(dict(sample(23., 2.), co2=710))
        self.assertEqual(c.data["extract_temperature"], 22.35)
        self.assertEqual(c.data["extract_temperature_raw"], 22.)

    def test_no_offset_and_missing_value(self):
        c = coordinator(0.0)
        c.async_handle_update(sample(21., 1.))
        self.assertEqual(c.data["extract_temperature"], 21.)
        c = coordinator()
        c.async_handle_update(sample(None, 1.))
        self.assertIsNone(c.data["extract_temperature"])


class SmartOffsetTests(unittest.TestCase):
    def test_reads_and_range_checks_pi_value(self):
        import ast
        from pathlib import Path
        import math
        tree = ast.parse((Path(__file__).parents[1] / "custom_components" / "hch_passivelink" / "smart_coordinator.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SmartPassiveLinkCoordinator")
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "t3_offset")
        ns = {"math": math}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "smart_coordinator.py", "exec"), ns)
        t3 = ns["t3_offset"]
        for value, expected in ((0.35, 0.35), (-1, -1.0), (3.5, 0.0), ("x", 0.0), (True, 0.0),
                                (float("nan"), 0.0), (None, 0.0)):
            self.assertEqual(t3(SimpleNamespace(controller_state={"duct_t3_offset_k": value})), expected)
