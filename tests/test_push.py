"""Two-way feedback and connection handling."""

from .conftest import entity_id, setup_entry, wait_for


async def test_device_side_change_updates_ha(hass, sim):
    """A change made on the UCX itself (front panel, LDC) shows up in HA by push."""
    await setup_entry(hass, sim)
    sig = entity_id(hass, "binary_sensor", "video_I3_signal")
    assert hass.states.get(sig).state == "off"
    sim.set_prop("/V1/MEDIA/VIDEO/XP/I3", "SignalPresent", "true")
    assert await wait_for(lambda: hass.states.get(sig).state == "on")
    vol = entity_id(hass, "number", "audio_volume")
    sim.set_prop("/V1/MEDIA/AUDIO/O3", "VolumePercent", "42.00")
    assert await wait_for(lambda: hass.states.get(vol).state == "42.0")


async def test_reconnects_and_rereads_after_link_drop(hass, sim):
    await setup_entry(hass, sim)
    link = entity_id(hass, "binary_sensor", "lw3_connection")
    o1 = entity_id(hass, "select", "video_O1_source")
    sim.drop_connections()
    # Changed while HA was disconnected: must be picked up by the re-read.
    sim.tree["/V1/MEDIA/VIDEO/XP/O1"]["props"]["ConnectedSource"]["value"] = "I4"
    assert await wait_for(lambda: hass.states.get(link).state == "on" and hass.states.get(o1).state == "HDMI in 4", 5)


async def test_entities_unavailable_while_down(hass, sim):
    await setup_entry(hass, sim)
    o1 = entity_id(hass, "select", "video_O1_source")
    await sim.stop()                           # device gone, not just a dropped socket
    assert await wait_for(lambda: hass.states.get(o1).state == "unavailable", 3)
