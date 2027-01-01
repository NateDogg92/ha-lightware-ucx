"""Diagnostics download is useful but leaks nothing identifying."""

import json

from custom_components.lightware_ucx.diagnostics import async_get_config_entry_diagnostics

from .conftest import setup_entry


async def test_diagnostics_redacted(hass, sim):
    sim.tree["/V1/MANAGEMENT/NETWORK"]["props"]["IpAddress"]["value"] = "10.9.8.7"
    entry = await setup_entry(hass, sim)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag)
    assert "10.9.8.7" not in text and "TEST0001" not in text and "ucx-test" not in text
    assert diag["entry"]["data"]["host"] == "**REDACTED**"
    assert diag["model"]["detected"] == "UCX-4x2-HC30"
    assert diag["state"]["/V1/MEDIA/VIDEO/XP/O1.ConnectedSource"] in ("I1", "I2", "I3", "I4", "I5", "0")
    assert len(diag["ports"]["video_inputs"]) == 5
