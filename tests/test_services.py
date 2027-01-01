"""route / switch_video / toggle_video / send_command against the simulator."""

import pytest

from custom_components.lightware_ucx.const import DOMAIN
from homeassistant.exceptions import ServiceValidationError

from .conftest import entity_id, setup_entry, wait_for

XP = "/V1/MEDIA/VIDEO/XP"


async def test_route_video_and_usb(hass, sim):
    await setup_entry(hass, sim)
    await hass.services.async_call(DOMAIN, "route", {"routes": "I1:O1;I3:O2;U3:H1"}, blocking=True)
    assert sim.get(f"{XP}/O1", "ConnectedSource") == "I1" and sim.get(f"{XP}/O2", "ConnectedSource") == "I3"
    # USB is applied after video, so it wins over "follow video" (which would pick U1).
    assert sim.get("/V1/MEDIA/USB/XP/H1", "ConnectedSource") == "U3"
    # Feedback reaches HA through the subscription, not a re-read.
    o2 = entity_id(hass, "select", "video_O2_source")
    assert await wait_for(lambda: hass.states.get(o2).state == "HDMI in 3")
    # One atomic video switch, then one USB switch.
    calls = [c for c in sim.log if c.startswith("CALL")]
    assert calls[-2:] == ["CALL /V1/MEDIA/VIDEO/XP:switch(I1:O1;I3:O2)", "CALL /V1/MEDIA/USB/XP:switch(U3:H1)"]


async def test_route_by_name_and_disconnect(hass, sim):
    await setup_entry(hass, sim)
    await hass.services.async_call(DOMAIN, "route", {"routes": "Welcome Screen:HDMI out 1;off:2"}, blocking=True)
    assert sim.get(f"{XP}/O1", "ConnectedSource") == "I5" and sim.get(f"{XP}/O2", "ConnectedSource") == "0"


@pytest.mark.parametrize("routes", ["I9:O1", "I1", "I1:O7", "U9:H1", ""])
async def test_route_rejects_bad_input(hass, sim, routes):
    await setup_entry(hass, sim)
    before = sim.get(f"{XP}/O1", "ConnectedSource")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "route", {"routes": routes}, blocking=True)
    assert sim.get(f"{XP}/O1", "ConnectedSource") == before


async def test_toggle_layouts_cycles_and_ignores_hand_moved_usb(hass, sim):
    await setup_entry(hass, sim)
    layouts = [{"O1": "I1", "O2": "I3", "H1": "U1"}, {"O1": "I2", "O2": "I4", "H1": "U2"}]
    await hass.services.async_call(DOMAIN, "route", {"routes": "I1:O1;I3:O2;U3:H1"}, blocking=True)
    resp = await hass.services.async_call(DOMAIN, "toggle_video", {"layouts": layouts}, blocking=True, return_response=True)
    assert resp["layout"] == 2        # layout 1 was showing (USB moved by hand doesn't matter)
    assert sim.get("/V1/MEDIA/USB/XP/H1", "ConnectedSource") == "U2"
    resp = await hass.services.async_call(DOMAIN, "toggle_video", {"layouts": layouts}, blocking=True, return_response=True)
    assert resp["layout"] == 1 and sim.get(f"{XP}/O1", "ConnectedSource") == "I1"


async def test_select_entity_switches(hass, sim):
    await setup_entry(hass, sim)
    o1 = entity_id(hass, "select", "video_O1_source")
    await hass.services.async_call("select", "select_option", {"entity_id": o1, "option": "HDMI in 4"}, blocking=True)
    assert sim.get(f"{XP}/O1", "ConnectedSource") == "I4"
    assert await wait_for(lambda: hass.states.get(o1).state == "HDMI in 4")


async def test_send_command_and_crlf_guard(hass, sim):
    await setup_entry(hass, sim)
    resp = await hass.services.async_call(DOMAIN, "send_command", {"command": "GET /.ProductName"},
                                          blocking=True, return_response=True)
    assert resp["response"] == ["pr /.ProductName=UCX-4x2-HC30"]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "send_command", {"command": "GET /.ProductName\r\nCALL /V1/SYS:restart()"},
                                       blocking=True, return_response=True)
    assert not any("restart" in c for c in sim.log)


async def test_send_command_is_admin_only(hass, sim, hass_read_only_user):
    from homeassistant.core import Context
    from homeassistant.exceptions import Unauthorized
    await setup_entry(hass, sim)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "send_command", {"command": "GET /.ProductName"}, blocking=True,
                                       return_response=True, context=Context(user_id=hass_read_only_user.id))


@pytest.mark.parametrize("service,data", [
    ("route", {"routes": "I2:O1"}),
    ("switch_video", {"input": "I2", "output": "O1"}),
    ("toggle_video", {"layouts": [{"O1": "I1"}, {"O1": "I2"}]}),
])
async def test_routing_services_respect_entity_permissions(hass, sim, hass_read_only_user, hass_admin_user, service, data):
    from homeassistant.core import Context
    from homeassistant.exceptions import Unauthorized
    await setup_entry(hass, sim)
    before = sim.get(f"{XP}/O1", "ConnectedSource")
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, service, data, blocking=True,
                                       return_response=service == "toggle_video",
                                       context=Context(user_id=hass_read_only_user.id))
    assert sim.get(f"{XP}/O1", "ConnectedSource") == before
    # Admins (and automations, which have no user) can.
    await hass.services.async_call(DOMAIN, service, data, blocking=True,
                                   return_response=service == "toggle_video",
                                   context=Context(user_id=hass_admin_user.id))
    assert sim.get(f"{XP}/O1", "ConnectedSource") != before or service == "toggle_video"
