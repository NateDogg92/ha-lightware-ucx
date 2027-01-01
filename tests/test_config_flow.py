"""Config flow (host -> model step) and options flow."""


from custom_components.lightware_ucx.const import CONF_ADVANCED, CONF_MODEL, CONF_OCS, DOMAIN
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType

from .conftest import SERIAL, entity_id, setup_entry


async def _start(hass, sim, name="Desk KVM"):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: sim.host, CONF_PORT: sim.port, CONF_NAME: name})


async def test_user_then_model_step(hass, sim):
    result = await _start(hass, sim)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "model"
    assert result["description_placeholders"]["detected"] == "UCX-4x2-HC30"
    # The detected model is pre-selected.
    defaults = {str(k): k.default() for k in result["data_schema"].schema if hasattr(k, "default")}
    assert defaults[CONF_MODEL] == "UCX-4x2-HC30"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MODEL: "UCX-4x2-HC30-LCC", CONF_OCS: False})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.unique_id == SERIAL and entry.title == "Desk KVM"
    assert entry.data == {CONF_HOST: sim.host, CONF_PORT: sim.port}
    assert entry.options[CONF_MODEL] == "UCX-4x2-HC30-LCC"
    # The LCC variant of the detected model is not a mismatch.
    from homeassistant.helpers import issue_registry as ir
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"model_mismatch_{entry.entry_id}")


async def test_name_blank_uses_device_label_or_model(hass, sim):
    # Factory label ("LW_...") -> "Lightware <model>"
    sim.tree["/V1/MANAGEMENT/LABEL"]["props"]["DeviceLabel"]["value"] = "LW_UCX-4x2-HC30_TEST0001"
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    import voluptuous as vol
    (name_key,) = [k for k in result["data_schema"].schema if str(k) == CONF_NAME]
    assert isinstance(name_key, vol.Optional) and name_key.default is vol.UNDEFINED   # blank, not "Desk KVM"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: sim.host, CONF_PORT: sim.port})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MODEL: "UCX-4x2-HC30", CONF_OCS: False})
    await hass.async_block_till_done()
    assert result["title"] == "Lightware UCX-4x2-HC30"


async def test_name_blank_uses_custom_device_label(hass, sim):
    sim.tree["/V1/MANAGEMENT/LABEL"]["props"]["DeviceLabel"]["value"] = "Boardroom switcher"
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: sim.host, CONF_PORT: sim.port, CONF_NAME: "  "})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MODEL: "UCX-4x2-HC30", CONF_OCS: False})
    await hass.async_block_till_done()
    assert result["title"] == "Boardroom switcher"


async def test_cannot_connect(hass, sim):
    port = sim.port
    await sim.stop()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_NAME: "x"})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "cannot_connect"}


async def test_not_a_ucx(hass, sim):
    sim.tree["/"]["props"]["ProductName"]["value"] = "MMX8x8-HDMI"
    result = await _start(hass, sim)
    assert result["errors"] == {"base": "not_ucx"}


async def test_already_configured(hass, sim):
    await setup_entry(hass, sim)
    result = await _start(hass, sim)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_options_flow_toggles_advanced_entities(hass, sim):
    entry = await setup_entry(hass, sim)
    assert entity_id(hass, "select", "video_I1_hdcp") is None          # advanced: hidden by default
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MODEL: "UCX-4x2-HC30", CONF_OCS: False, CONF_ADVANCED: True})
    await hass.async_block_till_done()
    eid = entity_id(hass, "select", "video_I1_hdcp")
    assert eid and hass.states.get(eid).state == "HDCP 1.4"            # shown, enabled and live
    # Turning it off again removes them from the registry (no orphans).
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MODEL: "UCX-4x2-HC30", CONF_OCS: False, CONF_ADVANCED: False})
    await hass.async_block_till_done()
    assert entity_id(hass, "select", "video_I1_hdcp") is None
