# Habi panel — Home Assistant integration

The Home Assistant side of the Habi panel: a custom integration that
pairs Waveshare ESP32-P4 touch panels over a per-panel
token-authenticated WebSocket session, and the WYSIWYG editor for
composing each panel's screens from a fixed component library.

- Design: [`docs/ha-integration.md`](docs/ha-integration.md)
- The panel firmware (sibling repo `habi-panel`) holds the other half of
  the same design: `docs/panel-firmware.md`

## Current scope

The integration can pair a panel, issue its dedicated Home Assistant
credentials, authenticate its WebSocket session, and track the panel's
reported health and applied layout revision. A panel that loses its
credentials (unpaired on the panel, reset, or rejected) re-advertises
and is re-paired through a reauth flow.

It also implements the relay half of live state: the panel advertises
its relays during pairing, Home Assistant creates one switch entity per
relay, the panel reports its authoritative relay state, and switch
operations in Home Assistant are sent to the panel. The panel keeps
working if Home Assistant is offline. Integration options choose an
unrelated entity for the panel's **Test command** card.

Layout documents are now stored per panel, validated against the
firmware's pinned component registry, and delivered on connect. Admin
services (`habi_panel.save_layout`, `get_layout`, `reset_layout`) and
matching admin WebSocket commands let a page save and push a layout; the
WYSIWYG editor itself is still to come. Entity state for the richer
panel UI remains a later phase.

Relay names, icons, areas and visibility use Home Assistant's standard
entity settings (**Settings → Devices & services → Entities**). The
test-command target is chosen from the integration's **Configure**
(options) page.

## Install

### Via HACS

1. In HACS, open **Custom repositories** and add this repository's URL.
2. Under **Integrations**, install **Habi Panel**, then restart Home
   Assistant.

### Manually

1. Copy `custom_components/habi_panel` into the Home Assistant configuration
   directory as `custom_components/habi_panel`.
2. Restart Home Assistant.

Then, either way:

3. Open **Settings → Devices & services → Add integration** and select
   **Habi Panel**.
4. Enter the panel's address (shown on its onboarding screen) and a
   Home Assistant URL reachable from the panel (normally its LAN URL),
   then the 6-digit PIN the panel displays.

The panel onboarding HTTP endpoint must be reachable from Home Assistant while
pairing. Access tokens are delivered directly to the panel and are never stored
in the integration's config entry.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check .
.venv/bin/pytest
```

The integration itself has no runtime dependencies beyond Home
Assistant core; `requirements_test.txt` only pins the test tooling.
