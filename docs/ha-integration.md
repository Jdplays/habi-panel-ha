# Home Assistant side (design)

Status: phases 1 and the relay half of phase 2 implemented (pairing,
session skeleton, live relay state and commands — see "Phases (HA
side)" below); the rest of this document is the plan. It covers
everything that runs on the Home Assistant side: the custom
integration and the WYSIWYG layout editor it ships. The firmware on the
panel lives in the sibling repo **habi-panel**
(`docs/panel-firmware.md`).

The two sides share two contracts: the WebSocket session protocol and
the layout document. This document is canonical for the document format;
the panel document is canonical for how it is enforced on the glass.

## What it is

A custom integration that pairs with one or more panels, each with its
own identity and a token-authenticated WebSocket session. It feeds each
panel its layout and live state, receives its commands, and ships a
frontend editor for composing the panel's screens from a fixed component
library.

It has **zero required dependencies** — no MQTT, no third-party
packages. HA core plus this integration.

## Package and stack

A standalone repo (installed via HACS; kept separate from the firmware
repo — the toolchains don't overlap):

```
habi-ha/
└── custom_components/habi_panel/
    ├── __init__.py        # setup: session manager, entity mapping,
    │                      #   panel registration
    ├── const.py           # domain, config keys, message types, caps
    ├── manifest.json      # {"domain": "habi_panel", "config_flow": true,
    │                      #  "iot_class": "local_push"} — no dependencies
    ├── config_flow.py     # pairing dialog (discovered or manual
    │                      #   address, challenge, PIN); entity mapping in
    │                      #   phase 2
    ├── pairing.py         # one-time unauthenticated HTTP listener (panel
    │                      #   side): the three-step challenge/PIN exchange,
    │                      #   token issuance and delivery
    ├── session.py         # per-panel WS session: auth verification,
    │                      #   bootstrap, delta push, command dispatch,
    │                      #   media push, status tracking
    ├── switch.py          # panel-advertised relay switches (live state)
    ├── layout.py          # document codec: validation, checksum, version,
    │                      #   registry checks
    ├── state.py           # mapped HA entities → data channels → deltas
    ├── commands.py        # panel commands → HA service calls → responses
    ├── media.py           # (later) cameras → encoding settings → frames
    ├── editor.py          # frontend panel registration (PanelBootstrap)
    ├── services.yaml      # e.g. habi_panel.reload
    ├── translations/en.json
    ├── static/            # built editor bundle (shipped)
    └── frontend/          # editor source: TypeScript + React + Vite
```

- The backend is Python/async on HA core APIs only; the session is a
  registered WebSocket handler.
- The frontend is a React SPA served via `PanelBootstrap` — the supported
  way for an integration to ship its own panel.
- The integration bundles a copy of the component metadata registry
  (below).

## The session (HA side)

One long-lived WebSocket session per panel, on HA's WebSocket API,
authenticated with the token issued at pairing. There is no bus and no
topic space: nothing a third party can read or publish, and every
message the panel sends comes from the session's authenticated identity,
by construction.

Why not MQTT (the original design, now dropped): MQTT is a broadcast
bus — HA's built-in broker uses a single shared credential and has no
per-user ACLs, so "authenticated" meant "anyone on the LAN who knows
the password"; MQTT messages carry no publisher identity, so the HA side
could never verify a command came from the panel it claimed to be from;
and the two things MQTT uniquely provided (retained messages, LWT) are
replaced by a bootstrap-on-connect and by simply seeing the socket
close.

Sequence:

1. **Auth + identity.** Protocol-level `auth` with the long-lived token;
   HA resolves the device ID behind the token and compares it with the
   ID the panel declares in its first application message. Mismatch →
   reject.
2. **Bootstrap (HA → panel; phase 3).** The first application message
   the panel receives: the current layout document (versioned,
   checksummed, addressed to the device). Reconnect = re-bootstrap, so
   a panel that was offline while the layout was edited converges when
   it returns. Panel-owned state (the relays) is not pushed as a
   snapshot: the panel reports its own state after `hello`, because the
   panel is the source of truth and must keep working when Home
   Assistant is down.
3. **Live state.** Two directions. For panel-owned channels the panel
   sends a compact report (today `relay_state`) after `hello` and after
   every local action. For Home Assistant-owned channels, mapped
   entity changes become compact deltas (`state`, HA → panel). A state
   change made in Home Assistant on a panel-owned channel is sent as a
   delta too; the panel applies it to the hardware and reports the
   result.
4. **Commands (panel → HA, with response).** A user action that is not
   a panel-owned channel (today the test-command card) is a request;
   Home Assistant executes the real service and answers ok/error on the
   same id.
5. **Media (later, HA → panel).** Binary frames: stream id, sequence
   number, codec, JPEG payload. The server chooses size/rate/quality;
   the panel stays a dumb decoder (panel document).
6. **Status (panel → HA).** Applied layout version, session health, last
   validation error — surfaced in the integration UI and used by the
   editor's applied-revision indicator.

A dropped session marks the panel offline and stops pushes; the next
reconnect re-bootstraps.

### The wire (pinned, HA 2026.10)

Both ends speak HA's WebSocket API as of HA 2026.10. Three behaviours
the panel must live with (they differ from older releases):

- **The auth phase is mandatory and timed.** On connect, HA first
  sends `{"type": "auth_required", "ha_version": ...}`. The panel must
  answer within 10 seconds with
  `{"type": "auth", "access_token": <jwt>}`. HA answers
  `{"type": "auth_ok", "ha_version": ...}` on success. A token it does
  not recognise, an out-of-order message, or silence gets
  `{"type": "auth_invalid", "message": ...}` and the connection is
  closed. There is no other way in: command messages are only read
  after a successful auth, so "unauthorized" is not a command-level
  answer — the socket is simply dropped (a panel that retries will
  fail at `auth` again, which is its stale-token path).
- **One envelope, a `success` flag.** Every command answer, success or
  failure, is `{"id": <the request's id>, "type": "result", ...}`:
  success carries `"success": true, "result": ...`; failure carries
  `"success": false, "error": {"code": ..., "message": ...}`. (Older
  HA releases used a distinct `{"type": "error"}` message; the panel
  must not expect it.)
- **Request ids.** `id` is a positive integer and must strictly
  increase per connection (the WS API rejects a reused or non-
  increasing id). It is connection-local: reset it on (re)connect.

Command-level error codes the panel keys on: the standard WS API
codes (`unauthorized`, `invalid_format`, `unknown_command`,
`not_allowed`, ...) plus the integration's own `identity_mismatch`
(a `hello` declared a device id the token does not belong to — the
token is revoked, the panel drops back to onboarding),
`protocol_order` (a message arrived before its `hello`),
`relay_count_mismatch` (a `relay_state` report does not match the
advertised relay count), and the command errors
`test_not_configured` / `test_target_missing` / `command_failed`.

## Live state and commands (phase 2)

### Capabilities

The panel advertises fixed hardware so Home Assistant can create the
right entities before the first session. The document is a JSON object;
today it has one key:

```json
{ "relays": 2 }
```

It is returned by `/pair/confirm` alongside `device_id` and `name`, and
repeated in `hello`. Pairing data creates the entities; the `hello`
copy is the live check. A panel that predates the field is treated as a
two-relay panel.

Home Assistant creates one `switch` entity per relay. Names, icons,
areas and visibility are ordinary entity-registry settings, so the
integration does not need a per-relay options form. The entities are
**unavailable while the panel is offline** and keep their last known
state underneath.

### Panel-owned state: relays

The panel owns the relay hardware and its state:

1. After a successful `hello` the panel sends
   `{"type": "habi_panel/relay_state", "relays": [false, false]}`.
   `relay_state` is authoritative; the entities adopt it.
2. A local tap toggles the GPIO first, then sends the same report. The
   panel remains usable with Home Assistant down.
3. A Home Assistant switch service call sends
   `{"type": "habi_panel/state", "relays": [true, false]}` to the
   panel. The panel applies the array to its GPIOs (without echoing a
   report); Home Assistant has already updated the entity
   optimistically, and the next report reconciles it.

Neither side loops: the panel reports only real changes, and Home
Assistant sends deltas only for service calls, not for state reports.

### The test-command card

The panel's local screen has a third card that proves the command path
on an entity the panel does not own. Integration options choose one
`light`, `switch`, `fan` or `input_boolean`; the card sends:

```json
{ "id": 7, "type": "habi_panel/command", "command": "test" }
```

Home Assistant calls `homeassistant.toggle` on the configured entity and
answers with the normal `result` envelope. The panel renders the
outcome on the card. A missing option or target is a command error
(`test_not_configured` / `test_target_missing`), so a misconfiguration
is visible on the glass rather than silently ignored.

## Per-panel identity and pairing

Every panel has a unique **device ID** (a UUID the panel generates on
first boot).

Pairing mirrors HA's companion-app pattern, with the direction inverted
from the original sketch: the panel does not show a QR for HA to scan —
it advertises itself over mDNS (only while unpaired) and displays a
short-lived PIN, and the integration drives the exchange over the
panel's **one-time, unauthenticated HTTP listener** (short TTL,
rate-limited):

1. The admin adds the integration — by picking the mDNS discovery or by
   entering the address shown on the panel's onboarding screen. The
   integration calls `/pair/start`; the panel generates a challenge,
   displays the 6-digit PIN (300 s TTL), and returns the challenge id.
2. The admin enters the PIN in the config flow; the integration
   confirms it (`/pair/confirm`) and learns the panel's device ID and
   display name. Five wrong PINs lock the challenge (429) until a
   fresh start.
3. The integration mints the panel's **long-lived access token**
   (dedicated to that device ID) and hands it to the panel
   (`/pair/token`) together with the HA URL and instance name; the
   panel stores the token.
4. The integration stores the pairing (device ID ↔ credentials ↔
   name); the config entry itself keeps only ids, never the token.

The three calls, all inside the onboarding window (shared contract with
the firmware repo — the exact JSON shapes are fixed here):

1. `POST /pair/start` with `{}` → `200 {"challenge_id", "expires_in"}`;
   `400 {"error": "already_paired"}` if the panel is already paired.
2. `POST /pair/confirm` with `{"challenge_id", "pin"}` (the six
   digits, no space) → `200 {"device_id": "<uuid>", "name",
   "capabilities": {"relays": 2}}`; `400
   {"error": "invalid_pin" | "challenge_expired"}`; five failed pins
   lock the challenge until a fresh start (`429
   {"error": "too_many_attempts"}`).
3. `POST /pair/token` with `{"device_id", "token", "ha_url",
   "instance_name"}` → `200 {"ok": true}`; `400
   {"error": "not_pairing"}` when the panel has left onboarding (no
   confirmed challenge, wrong device, or bad fields); `500
   {"error": "storage_failed"}` when it could not persist them.

Revocation: re-pairing or deleting the pairing invalidates the token; a
panel whose session is rejected drops back to onboarding. The only
unauthenticated surface in the entire system is that short-lived pairing
endpoint.

Lifecycle: reloading the integration (or a config-entry update) is
**non-destructive** — the panel keeps its credentials and its live
session, because revocation happens only when the pairing is deleted
(`async_remove_entry`). A panel whose credentials are gone (unpaired on
the panel, factory reset keeping its UUID, or rejected identity)
re-advertises over mDNS; discovery then starts a reauth flow that mints
fresh credentials, replaces the entry's data, and revokes the old token.
A panel that is still paired answers `/pair/start` with
`already_paired`, which the flow reports as such rather than pretending
the panel is unreachable.

Mechanics: the token is an access-token JWT (10-year lifetime) issued
from a per-panel **system user** in HA's auth store. System users can
only hold system-type refresh tokens, and those never expire — so the
pairing is permanent until revoked. The system-user identity is what
keeps the session panel-only: the session's WebSocket commands are
gated to system users, which ordinary accounts and the frontend cannot
reach. The config entry stores only the user id and the refresh-token
id — never the token. Revocation deletes the refresh token, which both
invalidates the JWT and cancels any live session (the WS auth phase
registers a per-token revoke callback at handshake time).

## Data channels and entity mapping

There are two kinds of channel:

- **Panel-owned hardware.** The panel advertises it (today the two
  relays) and is the source of truth for its state. Home Assistant
  creates matching entities (one `switch` per relay) and sends deltas
  only when those entities are operated. This is the phase-2 path
  implemented today.
- **Home Assistant-owned data.** The panel's richer data model
  (light layers per room, climate, blinds, weather, notices, timers) is
  fed from HA entities in later phases. The config flow/options map HA
  entities onto those channels. Mapping is optional per channel:
  unmapped channels keep their panel-local behaviour.

- HA entity change → `state.py` formats a compact delta for the mapped
  channel → session push.
- Panel command → `commands.py` dispatches the mapped entity's service →
  response. The panel-owned hardware path uses `relay_state` reports in
  the other direction instead.

## The layout document (canonical format)

JSON, one document per panel:

```json
{
  "version": 1,
  "checksum": "…",
  "device": "<panel device ID>",
  "screens": [
    {
      "id": "home",
      "instances": [
        { "component": "context_header", "x": 0, "y": 0, "w": 720, "h": 184, "pinned": true },
        { "component": "main_light_card", "x": 24, "y": 196, "w": 672, "h": 148,
          "bindings": { "on": "lights_on", "brightness": "brightness" } },
        { "component": "blinds_card", "x": 364, "y": 364, "w": 332, "h": 244,
          "bindings": { "position": "blind_position", "moving": "blind_moving" } },
        { "component": "navigation_dock", "x": 0, "y": 0, "w": 720, "h": 720, "pinned": true }
      ]
    },
    { "id": "rooms", "instances": [ "…" ] }
  ]
}
```

Rules (the integration checks these on save; the panel re-checks them on
apply and is authoritative):

- `version` is a schema integer; `checksum` is a hash of the canonical
  encoding; `device` names the target panel.
- At most 8 screens, 24 instances per screen, 16 KiB total.
- `component` must be a name from the component registry.
- **Pinned vs placed.** Chrome components (`context_header`,
  `navigation_dock`) self-position from their internal view geometry, so
  instances marked `"pinned": true` ignore x/y/w/h and are locked in the
  editor. Content components are freely placed in the band between them
  (`y` 184…628).
- `x`/`y` within 0…719; `w`/`h` within the component's min/max size;
  non-pinned instances must not overlap (editor-enforced; the panel
  checks bounds, not overlap).
- `bindings` map the component's declared binding slots to subject names
  from `globals.xml`, with matching int/string types. The data model is
  fixed — a document can rewire, not invent.

Prerequisites in the firmware repo: the current home cards are inline
`lv_button`s in `screens/home.xml` (`main_light_widget`, `heating_widget`,
`blinds_widget`) and must be promoted to first-class `<component>` files
(`main_light_card`, `heating_card`, `blinds_card`, suggested names) so
the editor can place them. Modal components (`light_controls`,
`heating_controls`, …) are **not** placeable instances; they stay
invoked by the runtime from component events, exactly as today. Later,
the camera screen's placeholder becomes a placeable `camera_card` whose
only binding is a **stream id** — the video itself arrives over the
session's `media` messages, so the layout never references a codec or
transport.

The current `screens/*.xml` files are the source of the **initial**
document (exported once, then addressed per panel). After that, this
document is the source of truth for composition; re-exporting from the
XML is how you reset to the default layout.

## Component metadata (shared source of truth)

One registry entry per component, generated from the LVGL Pro project at
export time:

```json
{
  "name": "main_light_card",
  "factory": "main_light_card_create",
  "pinned": false,
  "default_size": [672, 148],
  "min_size": [320, 120],
  "max_size": [672, 244],
  "bindings": [
    { "slot": "on", "type": "int" },
    { "slot": "brightness", "type": "int" }
  ],
  "icon": "…"
}
```

Three consumers, one file: the firmware's factory registry and
validation table, the editor's palette and binding UI, and the preview.
It is versioned in the firmware repo and bundled by this integration, so
it changes in lockstep with the component XML — a firmware concern,
never something the editor invents.

## The WYSIWYG editor

A drag-and-drop editor for the panel's 720×720 screens, a frontend page
of the integration ("Panel layout").

The boundary with the LVGL Pro editor:

- **LVGL Pro (desktop)** remains the authoring tool for component
  *internals*; the XML under `ui/habi_ui/` stays the source of truth for
  what a component looks like and does.
- **This editor** only *composes* the fixed component library: place,
  size, and wire instances. It never touches a component's internals.

UX:

- A 720×720 canvas (zoomable) with a screen selector for the document's
  screens.
- Palette on the left: the placeable components from the registry, at
  their default sizes.
- Select, drag, and resize instances; snap to an 8 px grid and to screen
  edges; overlaps flagged. Pinned chrome renders as locked bands at top
  and bottom.
- Selecting an instance shows a binding panel: one row per declared
  slot, each a dropdown over the subjects of matching type in
  `globals.xml`. The list is finite because the data model is fixed.
- **Live preview:** the canvas renders the *actual* LVGL components via
  a WebAssembly build (LVGL's emscripten target) so the preview is the
  real thing, including fonts and bindings. This needs evaluation — the
  component C must compile under emscripten with the embedded font data
  — and the fallback is a plain web renderer consuming the same registry.
- Save: recompute the checksum, bump a revision, validate, and push the
  new document to any open panel session (a panel that reconnects later
  receives it in its bootstrap). The page shows the revision last
  applied by the panel (from the panel's `status`) against the current
  unsaved revision, so a rejected document is visibly stuck at the old
  version.

## Security

- **One authenticated channel.** Every panel↔HA byte travels over the
  token-authenticated session; the sole unauthenticated surface is the
  short-lived pairing endpoint (TTL, single-use, rate-limited).
- Tokens are kept in HA's secret storage; nothing sensitive is stored in
  config entries, logs, or layout documents.
- TLS (WSS) where HA serves it; on a trusted LAN the token remains the
  primary control.
- Documents are reject-on-violation (whitelists, caps, checksum, target)
  and can reference only the compiled-in component set — they cannot
  add widgets, fonts, callbacks, or data channels, so they cannot
  escalate into code execution or memory exhaustion on the panel.

## Phases (HA side)

1. **Pairing and session skeleton:** config flow, pairing endpoint,
   token issuance, session with auth/identity check, status tracking.
2. **Live state:** entity mapping in the config flow, state deltas,
   command dispatch and responses. — *Relay half done:* capability
   advertisement, panel-owned `relay_state` reports, switch entities,
   HA→panel state deltas, availability, and the configurable
   test-command card. The remaining HA-owned channels (lights, climate,
   blinds, weather, notices, timers) and their mapping UI are still to
   come.
3. **Layout:** document format, validation, initial export from
   `screens/*.xml`, save-and-push; the bootstrap carries it.
4. **Editor:** canvas MVP (move/resize/publish) → bindings → polish
   (duplicates, presets, reset-to-default).

**Later — media:** camera selection and encoding settings, frame push
over the session's `media` envelope.

Phases line up with the panel's phases in the firmware document.
