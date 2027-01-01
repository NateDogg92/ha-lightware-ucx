"""Shared fixtures: a simulated UCX and a helper to set the integration up against it."""

from __future__ import annotations

import asyncio

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lightware_ucx.const import CONF_ADVANCED, CONF_MODEL, CONF_OCS, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import entity_registry as er

from .lw3sim import UCXSim

SERIAL = "TEST0001"   # what the recorded fixture reports after redaction


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def allow_localhost_sockets(socket_enabled):
    """The simulator is a real TCP server on 127.0.0.1."""
    yield


@pytest.fixture
async def sim(request):
    """A running simulator; parametrise indirectly with a model name to pick the model."""
    s = UCXSim(getattr(request, "param", "UCX-4x2-HC30"))
    await s.start()
    yield s
    await s.stop()


async def setup_entry(hass, sim, *, model=None, advanced=False, ocs=False, title="Test UCX"):
    entry = MockConfigEntry(
        domain=DOMAIN, title=title, unique_id=SERIAL,
        data={CONF_HOST: sim.host, CONF_PORT: sim.port},
        options={CONF_MODEL: model or sim.model, CONF_ADVANCED: advanced, CONF_OCS: ocs},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def entity_id(hass, domain: str, key: str) -> str | None:
    """Entity id for an integration entity key (unique_id = '<serial>_<key>')."""
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{SERIAL}_{key}")


async def wait_for(predicate, timeout: float = 3.0) -> bool:
    """Poll a condition while letting the simulator and HA run."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return predicate()
