import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components"))

pytest.importorskip("homeassistant")
pytest.importorskip("serial")
from hch_passivelink import diagnostics  # noqa: E402

REDACTED = "**REDACTED**"


def test_token_and_addresses_are_redacted_in_data_and_options():
    secret = "example-token-0123456789"
    entry = SimpleNamespace(
        data={"host": "192.0.2.1", "port": 4196, "controller_token": secret},
        options={
            "controller_token": secret,
            "controller_host": "192.0.2.2",
            "preheater_sensor_host": "192.0.2.3",
            "controller_port": 8080,
            "smart_rooms": [{"name": "Stue", "temperature": "sensor.t"}],
        },
        runtime_data=SimpleNamespace(client=SimpleNamespace(connected=True), data={"co2": 600}),
    )
    result = asyncio.run(diagnostics.async_get_config_entry_diagnostics(None, entry))
    assert secret not in repr(result)
    assert result["config"]["controller_token"] == REDACTED
    assert result["config"]["host"] == REDACTED
    assert result["options"]["controller_token"] == REDACTED
    assert result["options"]["controller_host"] == REDACTED
    assert result["options"]["preheater_sensor_host"] == REDACTED
    assert result["options"]["controller_port"] == 8080
    assert result["options"]["smart_rooms"][0]["name"] == "Stue"
