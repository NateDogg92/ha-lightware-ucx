"""Every UCX model: setup, which entities exist, model-specific features and repairs."""

import pytest

from custom_components.lightware_ucx.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

from .conftest import entity_id, setup_entry
from .lw3sim import MODEL_SPECS

ALL_MODELS = list(MODEL_SPECS)
OUTPUTS = {"2x1": 1, "2x2": 2, "4x2": 2, "4x3": 3}
ANALOG = {"2x1": "O2", "2x2": "O3", "4x2": "O3", "4x3": "O4"}


@pytest.mark.parametrize("sim", ALL_MODELS, indirect=True)
async def test_model_setup(hass, sim):
    layout, usbc_w, dante = MODEL_SPECS[sim.model]
    entry = await setup_entry(hass, sim)
    assert entry.state is ConfigEntryState.LOADED

    # One source select per HDMI output, and no more.
    for n in range(1, 4):
        eid = entity_id(hass, "select", f"video_O{n}_source")
        assert (eid is not None) == (n <= OUTPUTS[layout]), f"O{n} source on {sim.model}"
    assert hass.states.get(entity_id(hass, "select", "video_O1_source")).state in ("USB-C in 1", "HDMI in 3")

    # Analog audio is found on whichever port this model uses.
    a = ANALOG[layout]
    assert entity_id(hass, "switch", f"audio_{a}_mute"), f"analog mute on {sim.model}"
    assert entity_id(hass, "select", f"audio_{a}_source")
    assert entity_id(hass, "number", "audio_volume")

    # USB-C charging power only where there are USB-C inputs, with the model's limit.
    power = entity_id(hass, "sensor", "usb_U1_charge_power")
    if usbc_w:
        assert power and hass.states.get(power).attributes["max_per_port"] == usbc_w
    else:
        assert power is None

    # Dante controls only on the -BD model.
    assert (entity_id(hass, "select", "dante_in_device_type") is not None) == (dante == "bidirectional")
    assert (entity_id(hass, "text", "dante_in_name") is not None) == (dante == "bidirectional")
    assert (entity_id(hass, "switch", "dante_usb_sound_card") is not None) == (dante == "bidirectional")

    # Nothing unavailable, and the device carries the chosen model.
    states = [s for s in hass.states.async_all() if s.entity_id.split(".")[1].startswith("test_ucx")]
    assert states and not [s.entity_id for s in states if s.state == "unavailable"]
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"model_mismatch_{entry.entry_id}")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_model_mismatch_raises_repair(hass, sim):
    entry = await setup_entry(hass, sim, model="UCX-4x3-HC40-BD")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"model_mismatch_{entry.entry_id}")
    assert issue and issue.translation_placeholders["detected"] == "UCX-4x2-HC30"


async def test_partial_tree_while_booting_retries(hass, sim):
    sim.booting = True
    entry = await setup_entry(hass, sim)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    sim.booting = False
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_ocs_sensor_only_when_connected(hass, sim):
    entry = await setup_entry(hass, sim)
    assert entity_id(hass, "binary_sensor", "ocs_occupancy") is None
    await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "ocs_connected": True})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    eid = entity_id(hass, "binary_sensor", "ocs_occupancy")
    assert eid and hass.states.get(eid).state == "on"      # recorded state: Occupied
