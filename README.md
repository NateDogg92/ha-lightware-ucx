# Lightware UCX for Home Assistant

Local-push integration for **Lightware UCX** USB-C switchers (Taurus UCX). It was built and tested on a
UCX-4x2-HC30 running firmware v2.16.

It talks **LW3 over TCP (port 6107)**. LW3 subscriptions push every change the moment it happens, whether
it came from Home Assistant, the front panel, autoselect, LDC or another controller. The REST API can only
be polled, so this integration doesn't use it.

## Features
- **Routing:** source selects for each HDMI output, the USB hub and the analog audio output. There are
  buttons to send an input to all outputs.
- **Live status:** connection and signal per port, and resolution and refresh rate. Shows which outputs
  each input feeds, USB-C alt mode, charging state and charging power. Also CPU temperature, input voltage
  and health.
- **Control:** video and audio mute and lock, analog volume and balance, autoselect policies, front panel
  lock, dark mode, identify and restart.
- **Advanced entities (optional):** per-port HDCP, 5V, hotplug, USB-C power roles and DP alt mode,
  Ethernet ports, EDID and similar. They're off by default. Turn them on under
  *Settings → Devices & services → Lightware UCX → Configure*.
- **Resilience:**
  - Reconnects immediately if the link drops.
  - Waits out the UCX's boot (its LW3 tree is incomplete for about a minute).
  - Re-reads everything after every reconnect.

## Supported models
Setup asks which model you have, pre-selected from what the switcher reports. LCC units report the same
name, so pick the -LCC variant yourself. The model switches on model-specific features.

| Model | USB-C in | HDMI in | HDMI out | Dante | USB-C charging |
|---|---|---|---|---|---|
| UCX-2x1-HC30 / HC40 | 1 | 1 | 1 | – | 60 W / 100 W |
| UCX-2x2-H30 / H40 | – | 2 | 2 | – | – |
| UCX-4x2-HC30 / HC40 | 2 | 2 | 2 | – | 60 W / 100 W |
| UCX-4x2-HC30D / HC40D | 2 | 2 | 2 | output (de-embedded audio) | 60 W / 100 W |
| UCX-4x3-HC40 | 2 | 2 | 3 | – | 100 W |
| UCX-4x3-HC40-BD | 2 | 2 | 3 | input + output, Dante USB sound card | 100 W |

Each model also has a -LCC variant (Lightware Crypto Core, FIPS 140-3) with identical I/O.

- Ports are discovered from the device itself, so the routing entities always match your unit.
- Dante controls (USB sound card, input device type and name) appear on models that have them.
- The USB-C charging-power sensor reports the model's per-port limit.
- If the chosen model doesn't match what the device reports, a Repairs issue appears.
- The OCS occupancy input and the GPIO pins are available on every model. The occupancy sensor appears
  only when you say one is wired up. The GPIO pins are advanced entities.
- *Download diagnostics* on the device page gives the full LW3 state for bug reports.

Tested hardware: UCX-4x2-HC30. The other models are implemented from Lightware's user manual.

## Services
| Service | What it does |
|---|---|
| `lightware_ucx.route` | Applies several routes at once, e.g. `I1:O1;I3:O2;U1:H1`. Video goes in one atomic switch, then the USB hub. Use `0` or `off` to disconnect. |
| `lightware_ucx.switch_video` | Sends an input to one output, or to all outputs. |
| `lightware_ucx.toggle_video` | Cycles through inputs, or through layouts such as `[{O1: I1, O2: I3, H1: U1}, …]`. Handy on a single button. |
| `lightware_ucx.send_command` | Sends a raw LW3 command and returns the reply. Admin users only. |

Ports can be given as an id (`I1`, `U2`), a number, or the port name shown on the device.

## Installation (HACS)
1. In HACS, go to *⋮ → Custom repositories*, add this repository and choose the *Integration* category.
2. Install **Lightware UCX** and restart Home Assistant.
3. Go to *Settings → Devices & services → Add integration → Lightware UCX*, then enter the switcher's IP.
   Leave the port at 6107.

The UCX's LW3 port (6107) needs no password. Keep the switcher on a trusted network.

## Tests
`pytest` runs the integration inside real Home Assistant code (`pytest-homeassistant-custom-component`)
against an LW3 simulator (`tests/lw3sim.py`).

- The simulator's property tree is a redacted recording of a real UCX-4x2-HC30: every node, value and the
  device's own help text.
- The other nine models are derived from it with the port tables in Lightware's user manual.
- It covers: config and options flows; every model's entities, analog-audio port, charging limit and
  Dante controls; the route and toggle services; push feedback; reconnects; the booting partial tree;
  Repairs; diagnostics redaction; and the admin and CR/LF guards.
- CI runs it on every push.

```
pip install -r requirements_test.txt
pytest
```

## Licence and trademarks
Released under the [MIT licence](LICENSE).

Lightware, UCX and the Lightware logo are trademarks of Lightware Visual Engineering. This project is
an independent, community-made integration. It is not affiliated with, endorsed by, or supported by
Lightware. The name and logo are used only to identify the hardware the integration works with, and
remain the property of their owner.
