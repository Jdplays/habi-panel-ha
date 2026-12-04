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
working if Home Assistant is offline, and returns to its local relay
page when a session is absent.

The editor authors one shared screen library for every paired panel,
then assigns each panel a **display**: an ordered swipe carousel, a home
screen, a return timeout, and its header chrome. The integration compiles
a per-panel layout document from the library, validates it against the
firmware's pinned component registry, and delivers it on connect. The
legacy per-panel services (`habi_panel.save_layout`, `get_layout`,
`reset_layout`) and matching admin WebSocket commands remain available;
the editor uses the `habi_panel/library/get|save|reset` commands.

The WYSIWYG editor is available at **Panel layout** in the sidebar
(admin-only). It composes the shared screens on a 720×720 canvas: drag,
resize, snap, and flag overlaps; pick components from the palette;
configure each card's entity, title, area-aware subtitle, and tap action;
manage screens; and publish. The header lives in its own Chrome section;
the display editor chooses the carousel order, home screen, and return
timeout. Screens left off a display stay in the library for card
navigation. The panel footer is gone: screens use the full height and
swipe between carousel screens, sliding back to home after inactivity.
A padlock in the header (shown on non-home screens) holds the current screen
until it is pressed again or the panel returns home.
The editor shows the selected panel’s applied revision, supports
reset-to-default, duplicates, and a home-card preset. It uses a
registry-driven web preview today; the real LVGL WASM preview is a
follow-up.

The header now receives Home Assistant's local date/time, weather
condition, and indoor/outdoor temperatures; the editor can pin the
weather and temperature entities or leave them on auto-detect. The
firmware renders it as one compact bar with the time in large type, a
small date · room/title line, the temperatures and weather, and dynamic
notification/timer icons that disappear when their lists are empty. Back
and settings moved to the panel's physical side button (short press =
Back, long press = local/settings page).

Notifications and timers are backed by two standalone demo HTTP services
in `demo_services/`. The integration polls them and forwards compact
snapshots over the panel session; set their URLs under **Configure →
Demo services** if they do not run beside Home Assistant. The services
are in-memory demo implementations and can be replaced later without
changing the panel firmware.

The home cards are now backed by Home Assistant entities: light/switch
cards show on state and brightness, climate and temperature-sensor cards
show current and target values, and cover cards show position and
movement. Card taps can toggle, turn on/off, navigate, or open an
in-place heating overlay with a live temperature picker. A heating card
can show a room sensor while the popup controls a separate climate
thermostat, and a blank card can be published as a preview. The header
notifications/timers are service-backed; the richer light layers remain a
later phase.

Relay names, icons, areas and visibility use Home Assistant's standard
entity settings (**Settings → Devices & services → Entities**).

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

cd frontend
npm install
npm run build
```

The integration itself has no runtime dependencies beyond Home
Assistant core; `requirements_test.txt` only pins the test tooling.
The frontend build is committed under `custom_components/habi_panel/static/`,
so only run it after changing `frontend/` and commit the result.
