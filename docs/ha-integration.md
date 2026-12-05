# Home Assistant side (design)

Status: phases 1–4 implemented, plus per-card live data for the home
cards: relay state, layout authoring and delivery, the WYSIWYG editor,
a shared screen library with global/local/archived screens and logical
displays assigned to panels, header chrome with
per-screen removal, entity-backed lights, climate, and covers with titles,
area-aware subtitles, and tap actions, plus an in-place heating popup with a
temperature picker. The panel footer is gone: screens are full height and
swipe between an editor-defined carousel, returning to the home screen after
inactivity.
The header's weather, temperatures and room subtitle, and the
notification/timer lists (proxied from the standalone demo HTTP
services) are HA-owned; the richer light layers remain the plan. The editor's
live preview currently uses the web renderer; the LVGL WASM renderer is
a follow-up. This document covers everything that runs on the Home
Assistant side: the custom integration and the WYSIWYG layout editor it
ships. The firmware on the panel lives in the sibling repo
**habi-panel** (`docs/panel-firmware.md`).

The two sides share two contracts: the WebSocket session protocol and
the layout document. This document is canonical for the document format;
the panel document is canonical for how it is enforced on the glass.

## What it is

A custom integration that pairs with one or more panels, each with its
own identity and a token-authenticated WebSocket session. It feeds each
panel its layout and live state, receives its commands, and ships a
frontend editor for composing the shared screens and logical displays from
a fixed component library.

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
    │                      #   bootstrap, delta push, media push,
    │                      #   status tracking
    ├── switch.py          # panel-advertised relay switches (live state)
    ├── layout.py          # document codec: validation, checksum, revision,
    │                      #   registry checks
    ├── library.py         # shared screens + logical displays/local screens
    ├── cards.py           # per-card entity/title/action metadata
    ├── layout_api.py      # admin WS commands for the editor page
    ├── registry.py        # loader for the vendored component registry
    ├── services.py        # admin save/get/reset layout services
    ├── registry/          # vendored registry.json + schema + globals.xml,
    │                      #   pinned by VERSION; never hand-edited
    ├── state.py           # mapped HA entities → data channels → deltas
    ├── media.py           # media-card cover art: fetch, resize, JPEG chunks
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
- This integration vendors a pinned snapshot of the firmware's component
  registry (`registry/`), refreshed by `scripts/sync_registry.py`; see
  "The component registry" below.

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
   reject. The panel also declares its `registry_version` there, so HA
   validates layout documents against the component set actually
   compiled into that panel.
2. **Bootstrap (HA → panel; HA side implemented).** The first
   application message the panel receives after the hello result: the
   current layout document in a checksum envelope (see "The layout
   document"), addressed to the device and pre-checked against that
   panel's `registry_version`. It is sent only when HA has a stored
   document; a freshly paired panel keeps its compiled-in UI. Reconnect
   = re-bootstrap, so a panel that was offline while the layout was
   edited converges when it returns. Panel-owned state (the relays) is not
   pushed as a snapshot: the panel reports its own state after `hello`,
   because the panel is the source of truth and must keep working when
   Home Assistant is down.
3. **Live state.** Two directions. For panel-owned channels the panel
   sends a compact report (today `relay_state`) after `hello` and after
   every local action. For Home Assistant-owned channels, entity changes
   become compact `cards` messages (HA → panel) with each placed card's
   title, subtitle, and display values. A card tap comes back as an
   `action` message; HA checks it against the stored layout and operates
   the card's configured entity. A state change made in Home Assistant on
   a panel-owned channel is sent as a relay delta too; the panel applies
   it to the hardware and reports the result.
4. **Media (later, HA → panel).** Binary frames: stream id, sequence
   number, codec, JPEG payload. The server chooses size/rate/quality;
   the panel stays a dumb decoder (panel document).
5. **Status (panel → HA).** Applied layout revision and registry
   version, session health, last validation error — surfaced in the
   integration UI and used by the editor's applied-revision indicator.

A dropped session marks the panel offline and stops pushes; the next
reconnect re-bootstraps. While the session is absent the panel shows its
local relay page (after a short grace period), then returns to the
stored layout when HA reconnects and bootstraps it.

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
`protocol_order` (a message arrived before its `hello`), and
`relay_count_mismatch` (a `relay_state` report does not match the
advertised relay count).

## Live state (phase 2)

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
  only when those entities are operated.
- **Home Assistant-owned card data.** Each placed home card may carry an
  entity in the layout document. `state.py` subscribes to those
  entities, formats component-appropriate values, and pushes them as
  `cards` messages.

Card mapping is per card, not global: a panel can show several lights,
covers, or climate cards. `main_light_card` accepts `light`, `switch`,
`input_boolean`, and `fan`; `heating_card` accepts `climate` and
`sensor`; `blinds_card` accepts `cover`. Unmapped cards keep their
subject bindings and the firmware's demo values.

### Titles, subtitles, and areas

A card's title is explicit in the layout, falling back to the entity's
friendly name and then the component name. Its subtitle is:

- the explicit `subtitle` string when the document supplies one
  (including `""`, which hides it);
- otherwise the entity's area name, but **only when that area differs
  from the panel device's own area**. A panel in the kitchen therefore
  does not label kitchen devices "Kitchen".

The panel's area is the ordinary Home Assistant device area.

### Card values

The integration formats what the current components draw:

- light/switch: on state and brightness (`50%`, or `On`/`Off`);
- climate: current temperature and target/action text; sensor:
  state and unit;
- cover: position, moving, and closed state;
- media_player: playback state, track title, artist/album subtitle, and
  `progress` (`1:23 / 3:45`) plus `progress_pct` for the card's bar. While
  playing, HA pushes a progress update once a second; pauses and track
  changes use the normal entity-change path.

The `cards` payload carries each card's stable `id`, `title`,
`subtitle`, and a small `values` object. Values are pushed after the
layout bootstrap and whenever a mapped entity changes.

### Media artwork

A media card's cover art is fetched from its `media_player` with
`async_get_media_image()`, resized to fit **320x320** with its aspect
ratio preserved, then letterboxed/pillarboxed onto a square 320x320
canvas over a neutral background and JPEG-encoded. The square canvas
means the firmware never stretches non-square art. Decoding, resizing,
and encoding run in Home Assistant's executor, not the event loop, and
absurd image payloads/dimensions are rejected before decode. HA sends the
result as a stream of chunks in `habi_panel/media` messages:

```json
{ "type": "habi_panel/media", "card": "card_media", "stream": 0,
  "seq": 0, "last": false, "mime": "image/jpeg",
  "data": "<base64 chunk>" }
```

- `stream` identifies one artwork send: a per-card counter incremented
  for each send and repeated in every frame of that send.
- `seq` starts at `0` and increments; `last` is `true` on the final
  frame, and the panel reassembles the base64-decoded chunks in order.
- Each **raw** chunk (before base64) is at most **6144 bytes**.
- `mime` is `image/jpeg`.

Artwork is sent after the card snapshot when a panel configures its
cards (including every `hello`), and when a media card's entity changes.
The artwork identity is a digest of the *stable* parts of the image URL
(scheme/host/path plus query parameters other than volatile tokens,
signatures, and expiry values) and the track title/artist/album/ids. HA
computes this candidate identity from the entity `State` alone —
cheaply, before fetching anything — and skips both the fetch and the
send when it matches the last artwork sent for that `(entry, card)`.
Progress/position updates therefore cost only a hash, and they do not
cancel an in-flight fetch for the same image. Only a changed identity
replaces the running fetch, so one fetch per card is in flight at a
time. The cache is cleared whenever cards are reconfigured or unloaded,
so a reconnecting panel always receives the art again. A missing or
disabled entity, an unavailable player, a missing image, or a provider
error is a quiet no-op (debug log only); the panel keeps the last
artwork it drew.

### Header clock, weather, and temperatures

The header clock/date, weather condition, and indoor/outside
temperatures are Home Assistant-owned. `chrome.header` may name
`weather_entity` (a `weather.*`), `indoor_entity` and `outdoor_entity`
(temperature `sensor.*`); any left blank is auto-detected (first weather
entity, temperature sensor in the panel's device area, and the weather
entity's temperature). HA pushes:

```json
{ "type": "habi_panel/header", "time": "14:35", "date": "Mon 19 Oct",
  "date_time": "Mon 19 Oct · 14:35", "inside": "21.5°C",
  "outside": "12°C", "weather": "sunny", "room": "Kitchen" }
```

after the layout bootstrap, whenever a selected entity changes, and once
a minute for the clock. `room` is the panel device's Home Assistant area
name (empty when it has none); it becomes the small room part of the
subtitle. The panel stops its demo clock on the first header message and
keeps the last known values if HA drops.

The compiled header is a single row: large time with a small
`date · room/title` subtitle on the left, indoor temperature, weather and
outside temperature, then the padlock and the notification/timer buttons. The
padlock is shown on non-home screens; pressing it stops the inactivity return
until it is pressed again or the panel reaches home. The back and settings
buttons were removed; the panel's physical side button is Back on a short press
and opens the local/settings page on a long press. The layout schema still
accepts `back`/`panel` widget flags for old documents, but the firmware ignores
them.

### Notifications and timers

Notifications and timers are Home Assistant-owned too, but they come
from two standalone HTTP services rather than entities:

- `notification-service` (`GET/POST/DELETE /notifications`)
- `time-service` (`GET/POST/DELETE /timers`)

The repository ships in-memory demos under `demo_services/`; the
integration polls them while a panel session is live and pushes:

```json
{ "type": "habi_panel/notifications",
  "notifications": [{"id": "n1", "title": "Front door", "message": "Motion"}] }
{ "type": "habi_panel/timers",
  "timers": [{"id": "t1", "name": "Tea", "remaining": 272}] }
```

Each list is capped at three rows. The panel hides a header icon when its
list is empty and reflows the flex bar. Timers tick locally between
polls. Panel actions come back as
`{"type":"habi_panel/notification_action","action":"dismiss","notification_id":"n1"}`
or `"clear"`, and
`{"type":"habi_panel/timer_action","action":"start","seconds":300}` or
`"cancel"`/`"clear"` with a `timer_id` where needed. HA validates the session
and calls the service.

Service URLs are per-panel options (Configure → Demo services), with
defaults `http://127.0.0.1:8099` and `http://127.0.0.1:8100`. An
unreachable service is ignored, so the panel keeps its last known lists
rather than clearing them.

### Actions

A card's tap action is one of `none`, `toggle`, `turn_on`, `turn_off`,
`navigate` (to another layout screen), or `popup` (an in-place overlay).
Service actions are executed server-side with
`homeassistant.toggle`/`turn_on`/`turn_off` on the card's entity. The
panel sends `{"type":"habi_panel/action","card":"<id>","action":"toggle"}`;
HA looks the card up in the stored document, checks that the action
matches, and only then calls the service. A compromised panel can
therefore only run the actions an admin already published. `navigate` is
handled locally on the panel.

A media card's transport buttons are separate from its tap action. The
panel sends `media_previous`, `media_play_pause`, or `media_next` with the
media card's id in the same `action` message; HA requires the card to be
a `media_card` backed by a `media_player` entity and then calls
`media_player.media_previous_track`, `media_player.media_play_pause`, or
`media_player.media_next_track` on it. These actions are not
editor-selectable tap actions and do not have to match the card's
configured `action`.

The heating popup is also local: `action: "popup"` with `popup:
"heating"` opens the compiled heating overlay over the current screen.
HA's card values include numeric `current`, `target_value`, and
`enabled`, which seed the overlay; the current value comes from the card
entity (typically a `sensor`) and the target/power values from the
popup's climate control entity. Moving the dial or pressing the power
button sends `set_temperature` (with a `value`), `turn_on`, or `turn_off`
for that card; HA re-checks that the card is a heating popup backed by a
climate control entity before calling the service. With no control
entity the overlay is a local preview and those messages are not sent.

- HA entity change → `state.py` formats compact per-card values →
  `cards` push. The panel-owned hardware path uses `relay_state` reports
  in the other direction instead.

## The shared screen library

The editor authors one screen library for every paired panel. Screens are
content (`global`, `local`, or `archived`); a **display** is a logical
room/role that owns a carousel, home screen, timeout, header, local screens,
and at most one panel assignment. HA stores the library in its own store
(not in a panel document):

```json
{
  "schema_version": 3,
  "revision": 12,
  "screens": [
    { "id": "home", "scope": "global", "instances": [ "…" ] },
    { "id": "bedroom1_alarm", "scope": "local",
      "owner_display_id": "bedroom_1", "instances": [ "…" ] },
    { "id": "old_kitchen_home", "scope": "local",
      "owner_display_id": "kitchen", "archived": true,
      "archived_from": "Kitchen", "instances": [ "…" ] }
  ],
  "displays": {
    "living_room": {
      "id": "living_room",
      "name": "Living Room",
      "panel_entry_id": "01M8PZRQFS0NN6QS9NF52P5XHX",
      "order": ["home", "cameras"],
      "home": "home",
      "return_after": 30,
      "header": { "enabled": true, "title": "" }
    }
  }
}
```

- Screen ids and card ids are unique across the library. `scope` is
  `global` or `local`; local screens name an `owner_display_id`. An archived
  screen is a local screen retained after its display was deleted; it is
  read-only and never a navigation target until restored or promoted.
- The library may hold up to 64 screens. Each display's **reachable set**
  (carousel plus the transitive closure of card `navigate` targets) is
  capped at 8, matching the panel document limit.
- Display ids are stable, URL-safe slugs and are the `displays` keys; each
  display repeats its `id`. `name` is editable. `panel_entry_id` is nullable
  and must reference a known `habi_panel` entry, unique across displays.
  `order` is a non-empty unique list of global screens or local screens
  owned by that display; `home` is one of `order`; `return_after` is
  0–3600 seconds.
- A global screen may navigate only to global screens. A local screen may
  navigate to global screens and local screens owned by the same display.
  Archived screens cannot be targets. Navigation may leave the carousel;
  such screens are design-only but still reachable.
- Saving validates the library, normalises each display, and compiles a
  fresh panel document for every assigned display from its reachable set.
  Each panel keeps its own monotonic document revision. Panels that were
  assigned and are now unassigned are reset to their compiled-in UI; panels
  that were never assigned are left untouched.
- Built-in relay cards store `relay: 1|2` in the library. Assembly replaces
  it with the assigned panel's switch entity; a display whose reachable set
  uses a relay but has no panel cannot be saved.
- On first read after an upgrade, a stored v1 library is migrated in place:
  its entry-keyed displays become slugged logical displays with
  `panel_entry_id`, and every existing screen becomes global. A stored v2
  library only gains the schema marker; its screens keep their content.
  When no library exists, the stored per-panel documents are merged into one:
  screens are merged by id (first document wins), and each panel gets a
  display from its old footer tab order (then any remaining screens), its
  `display`/home when present, and its header. Legacy documents without
  `chrome` keep their per-screen header removal, and a legacy document with
  no pinned header keeps the header disabled.
- Deleting a config entry unassigns its display and keeps the display and
  its local screens. Deleting a display archives its local screens.
- The admin API exposes `habi_panel/library/get`, `save`, and `reset`, plus
  atomic `tailor`, `promote`, `restore`, `duplicate`, and `delete_screen`
  operations. The editor loads with `get`, keeps structural edits in a
  draft, and persists them with `save`/`reset`; a save or library mutation
  fires `habi_panel_library_updated`.

### Dynamic screen modes (library schema 3)

A screen may carry two optional, library-only collections. Neither ever
appears in a panel document; Home Assistant evaluates them and sends the
resolved presentation over the session.

```json
{
  "id": "home",
  "modes": {
    "media": {
      "transition_ms": 450,
      "cards": {
        "card_media":  { "x": 24, "y": 96,  "w": 672, "h": 520 },
        "card_lights": { "x": 24, "y": 632, "w": 328, "h": 72 }
      }
    }
  },
  "rules": [
    {
      "id": "media_playing",
      "mode": "media",
      "when": { "type": "state", "entity": "media_player.living_room",
                "to": ["playing"], "for": 2 },
      "priority": 20,
      "navigate": true
    }
  ]
}
```

- A **mode** is a named set of overrides for the cards on that screen.
  Each override may set `x`, `y`, `w`, `h`, and `visible`; omitted fields
  inherit the card's base rect, and `visible: false` animates the card out.
  The merged rect must still satisfy the component's size range. Up to 8
  modes per screen; `transition_ms` is 100–2000 (default 400).
- A **rule** selects one of that screen's modes. Higher `priority` wins
  (0–100, default 0); `hold` is seconds (0 means while the trigger holds
  for state/numeric, and until dismissed or superseded for time/event);
  `navigate` switches the panel to this screen; `dismissible` lets the
  panel clear the rule; `displays` optionally scopes it (up to 32).
- Triggers are `state` (entity, `to`/`from`, optional `for`), `numeric`
  (`above`/`below`, optional `for`), `time` (`at` HH:MM plus optional
  `days`), `event` (HA bus event type, up to 64 characters), and `manual`.
  A state `from` requires `hold > 0`: it marks an edge transition.
  Home Assistant templates are not accepted: the trigger set is fixed and
  validated.
- Up to 32 rules per screen. Mode and rule ids start with a lowercase
  letter and contain lowercase letters, digits, or `_`; the mode id
  `default` is reserved. Duplicating or tailoring a screen clones its
  modes and rules, remaps the mode card ids to the new cards, and drops
  local-clone rules scoped to other displays.
- Archived screens retain their modes and rules read-only; the runtime
  never activates a rule on an archived screen.

**Runtime.** Home Assistant evaluates the rules for each connected,
assigned display and pushes a `habi_panel/presentation` message over the
session. It re-evaluates after `hello` and after every successful library
save; a reset or unassignment stops the runtime, while a disconnect only
pauses its pushes. A save while the panel is offline keeps the runtime and
its state; sends are simply dropped until the panel returns. The runtime
object survives a reconnect and any save that leaves its cards, modes, and
rules unchanged, so dismissals and timed activations are not lost; it
re-sends the active snapshot when the panel reconnects. A rebuilt controller
carries suppression and held time/event/edge activations across the rebuild.
An explicit `reset_layout` disables dynamics until a new layout is published.

```json
{
  "type": "habi_panel/presentation",
  "revision": 12,
  "presentations": {
    "home": {
      "mode": "media",
      "transition_ms": 450,
      "cards": [
        { "id": "card_lights", "x": 24, "y": 632, "w": 328, "h": 72,
          "visible": true }
      ]
    }
  },
  "navigate": "home"
}
```

- Only screens whose resolved mode changed since the last push are
  included. A screen returning to its default sends
  `{"mode": "default", "transition_ms": 400, "cards": []}` so the panel
  resets cards that a previous mode moved.
- A non-default mode includes every card touched by any mode on that
  screen, sorted by card id: the active mode's override where present and
  the base card rect otherwise. `visible: false` hides a card.
- `navigate` is present only on a real activation that takes a screen
  from default to a rule whose `navigate` is true; the initial evaluation
  after start never navigates.
- For `state`/`numeric` rules, `hold: 0` is level-triggered (active while
  the condition holds); `hold > 0` fires on false-to-true and stays active
  for that many seconds. For `time`/`event`/`manual`, `hold: 0` stays
  active until dismissed or superseded and `hold > 0` is a timed
  activation. `for` requires the condition to stay true continuously
  before activation.
- Higher `priority` wins per screen; ties go to the most recently
  activated rule. A screen with no active rule is `default`.
- The panel may dismiss a rule with
  `{"type": "habi_panel/dismiss", "id": 7, "screen": "home", "mode":
  "media"}`. Only dismissible rules clear. Dismissing a level-triggered
  state/numeric rule suppresses it until its condition goes false; other
  rules are simply deactivated.
- Admin WebSocket commands: `habi_panel/dynamics/get` returns
  `{"panels": {entry_id: {screen: mode}}}` for running runtimes, and
  `habi_panel/dynamics/test` accepts `{entry_id, screen, mode, hold?}` to
  activate a synthetic manual rule on the live panel.

## The layout document (canonical format)

JSON, one compiled document per panel:

```json
{
  "schema_version": 1,
  "revision": 3,
  "device": "<panel device ID>",
  "chrome": {
    "header": {
      "enabled": true,
      "title": "Kitchen",
      "widgets": {
        "title": true, "clock": true, "inside": true, "weather": true,
        "notifications": true, "timers": true
      }
    }
  },
  "display": {
    "order": ["home", "rooms"],
    "home": "home",
    "return_after": 30
  },
  "screens": [
    {
      "id": "home",
      "instances": [
        { "component": "main_light_card", "id": "card_kitchen_lights",
          "entity": "light.kitchen", "title": "Kitchen lights",
          "action": "toggle", "x": 24, "y": 196, "w": 672, "h": 148 },
        { "component": "blinds_card", "id": "card_living_blinds",
          "entity": "cover.living_blinds", "subtitle": "",
          "action": "toggle", "x": 364, "y": 364, "w": 332, "h": 244 }
      ]
    },
    {
      "id": "rooms",
      "chrome": { "header": false },
      "instances": [ "…" ]
    }
  ]
}
```

The document travels inside a bootstrap envelope:

```json
{
  "type": "bootstrap",
  "checksum": "<sha256 of the raw layout bytes>",
  "layout": { "schema_version": 1, "revision": 3, "device": "…", "screens": [] }
}
```

Rules (the integration checks these on save; the panel re-checks them on
apply and is authoritative):

- `schema_version` is the document schema integer; `revision` is the
  per-panel monotonic edit counter; `device` names the target panel.
- At most 8 screens, 24 instances per screen, 16 KiB for the document.
- `component` must be a name from the registry of **the panel's own
  firmware**, and must be `placeable` there.
- **Display.** When `display` is present, `order` and `home` are required;
  `return_after` may be omitted and defaults to 30. `order` is an ordered
  subset of the document's screens (unique, non-empty, at most 8);
  `home` is one of them. `return_after` is 0–3600 seconds; 0 disables the
  inactivity return. When `display` is entirely absent (legacy documents)
  the panel derives `order` from document order, `home` from `"home"` or
  the first screen, and `return_after` from the 30-second default.
- **Chrome.** `chrome.header` configures the panel-wide header.
  `header.enabled` defaults to true; `header.title` overrides the room
  name (empty/absent uses the panel device's area). `header.widgets`
  toggles `title`, `clock`, `inside`, `weather`, `notifications`, and
  `timers`; omitted widgets stay visible. The legacy `back` and `panel`
  keys are still accepted but ignored — they moved to the physical side
  button. `header.weather_entity`, `indoor_entity`, and `outdoor_entity`
  are optional entity overrides for live header data; blank values are
  auto-detected. `chrome.footer` is legacy-only: old documents may carry
  it, but the panel never renders a footer and HA never emits one.
- **Per-screen chrome.** A screen may set `chrome.header` to `false` to
  remove the header on that screen only. It cannot add chrome the
  panel-wide config disabled. `chrome.footer` is accepted for legacy
  documents and ignored.
- **Pinned vs placed.** Legacy documents may still list
  `context_header`/`navigation_dock` as pinned instances; the editor,
  migration, and the save path strip them when `chrome` is present. When
  `chrome` is present the panel builds the configured header itself. Content
  components are freely placed over the full 720 px height below the visible
  header. HA also strips legacy `chrome.footer` and per-screen
  `chrome.footer` before storing or sending a document.
- `x`/`y` within 0…719; `w`/`h` within the component's min/max size;
  non-pinned instances are flagged when they overlap, but publishing is
  not blocked (the panel checks bounds, not overlap).
- `bindings` map the component's declared slots to subjects listed in
  the registry's `subjects` (derived from `globals.xml`), with matching
  int/string/float types. The data model is fixed — a document can
  rewire, not invent.
- Entity cards may add `id` (stable, unique per panel), `entity`,
  `title`, `subtitle`, `action`, `action_target`, `popup`, and
  `popup_entity`. `id` is required when any of the other card fields
  appear. `entity` must be `domain.object_id`; its domain must be
  accepted by that component. `title`/`subtitle` are at most 48
  characters; an explicit empty subtitle hides it. `action` is `none`,
  `toggle`, `turn_on`, `turn_off`, `navigate`, or `popup`; service
  actions require a controllable entity, and `navigate` requires an
  existing screen id in `action_target` (including a design-only screen).
  A library card may instead set `relay` (`1` or `2`) on a
  `main_light_card`. It cannot coexist with `entity`, allows a service
  action without one, and is replaced with the assigned panel's relay
  switch entity during assembly; it never appears in a panel document.
  `popup` is `heating` and requires `action: "popup"` on a
  `heating_card`; the popup needs a `climate` control entity, which is
  `popup_entity` when the card itself shows a `sensor`, or the card's
  own `entity` when that is a climate. The card can therefore show a room
  sensor while the overlay sets the thermostat. Both may be omitted to
  publish a preview: the card and overlay use the compiled-in demo values
  and the popup does not send Home Assistant actions.
- The document has no `checksum` member. HA hashes the UTF-8 bytes of
  `layout` as sent; the panel hashes the same bytes off the wire. No
  canonical-JSON encoding is required on either side.

The home cards are now first-class components in the firmware repo:
`main_light_card`, `heating_card`, and `blinds_card`, with declared
slots and default subjects. `ui/habi_ui/tools/export_layout.py` reads
`screens/home.xml` and writes the initial document
(`dist/default_layout.json`). Screens whose content is still inline
(`rooms`, `scenes`, `lights`, `cameras`, `local_control`, `pairing`) are
skipped by the exporter, so the panel keeps their compiled screens until
those widgets are promoted too. Modal components (`light_controls`,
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

### Editing surfaces (phase 3)

Layouts are stored per config entry in HA's `.storage` and can be
changed two ways, both admin-only:

- Services: `habi_panel.save_layout`, `habi_panel.get_layout`,
  `habi_panel.reset_layout`, each taking `entry_id` (and `layout` for
  save). Save returns the stored document and whether it reached a live
  panel; get also returns `connected`, `applied_revision`, `health`,
  `last_validation_error`, and `registry_version`.
- Admin WebSocket commands: `habi_panel/layout/save`,
  `habi_panel/layout/get`, `habi_panel/layout/reset`. A future editor
  page calls these directly; get has the same shape as the service.

The revision is assigned by HA (`previous + 1`, starting at 1); callers
never supply it. Validation failure is a `ServiceValidationError`
(services) or `invalid_format` (WS), and nothing is stored. A save to
an offline panel is stored and sent on its next `hello`. If a live
panel reports a different `registry_version`, the document is stored but
not pushed (`pushed: false`) and a warning names the mismatch.

To seed a panel before the editor exists, pass the firmware repo's
`ui/habi_ui/dist/default_layout.json` to `habi_panel.save_layout`; HA
fills `device` and `revision` and pushes it.

`reset_layout` stores an explicit reset marker and sends
`{"type":"habi_panel/bootstrap","layout":null}` to a live panel, which
clears its persisted layout and returns to the compiled-in default. A
panel that is offline receives the reset on its next connect.

## The component registry

A layout document may only name components the panel was compiled with, so
the registry is a **build manifest of one firmware**, not a schema with an
independent life. That settles ownership: the firmware repo generates it
from the same LVGL Pro project that produces the C, and this integration
consumes a pinned copy. The layout format runs the other way — HA produces
it, the panel consumes it — which is why *it* is canonical here.

### Where each artifact lives

| Artifact | Canonical source | Consumers |
| --- | --- | --- |
| `components/*.xml`, `screens/*.xml`, `globals.xml` | firmware repo (`ui/habi_ui/`) | firmware build, registry export, preview |
| `components/*.meta.json` | firmware repo, beside each component | registry export |
| `registry.json` | firmware repo `ui/habi_ui/dist/` (generated, committed) | firmware factory table + validation, this integration, editor palette, preview |
| `registry.schema.json`, `component-meta.schema.json` | firmware repo | validation and type generation in both repos |
| `preview-bin/lved-runtime.js` + `.wasm` | firmware repo build output (LVGL Pro export) | editor preview, vendored |

`registry.json` is produced by `ui/habi_ui/tools/export_registry.py` from
the XML, the sidecars, and `globals.xml`; firmware CI runs it with
`--check` and fails when the committed file is stale. This repo vendors
the result under `custom_components/habi_panel/registry/` together with
the schema and `globals.xml`, pinned by a `VERSION` file (source commit
and SHA-256 of each file). `scripts/sync_registry.py` refreshes the copy;
`--check` fails on drift. Nothing in `registry/` is hand-edited.

### The registry file

```json
{
  "schema_version": 1,
  "registry_version": "0.4.0",
  "components": [
    {
      "name": "context_header",
      "factory": "context_header_create",
      "placeable": true,
      "pinned": true,
      "icon": "mdi:page-layout-header",
      "bindings": [],
      "default_size": [720, 184],
      "min_size": [720, 184],
      "max_size": [720, 184]
    }
  ],
  "subjects": [
    { "name": "brightness", "type": "int" },
    { "name": "room_name", "type": "string" }
  ]
}
```

- `schema_version` is the shape of the registry file itself;
  `registry_version` is semver over the component set.
- `placeable` means the component may appear as a layout instance.
  `pinned` means chrome that ignores x/y/w/h. Palette entries are simply
  `placeable && !pinned`; modals and internal glyphs are not placeable.
- `bindings` are the slots a layout may wire. Empty today: no component
  declares a slot until the inline home cards are promoted.
- `subjects` is a derived view of `globals.xml` (names and types only);
  panel state and demo defaults are not part of the contract.

### Metadata sidecars

The XML does not carry editor metadata, so each component gets a
`<name>.meta.json` beside it. It moves with the component, diffs cleanly,
and is the only place the extra fields are authored:

```json
{
  "placeable": true,
  "pinned": false,
  "default_size": [672, 148],
  "min_size": [320, 120],
  "max_size": [672, 244],
  "icon": "mdi:lightbulb",
  "bindings": [
    { "slot": "on", "type": "int" },
    { "slot": "brightness", "type": "int" }
  ]
}
```

The `<name>.xml` supplies the component; the sidecar supplies how the
editor may use it; the exporter checks the two agree (the file stem is the
name, the factory is `<name>_create`, sizes are ordered, slots unique).

### Versioning and compatibility

- Adding a component: minor `registry_version`.
- Changing or removing a slot, type, or size range: major — saved
  documents may no longer validate.
- `schema_version` changes only for an incompatible registry file shape.

Compatibility is negotiated per panel, not assumed. `hello` carries the
panel's `registry_version`; HA keeps documents per component set. If the
editor's copy and the panel's build differ, the editor greys out
components the panel lacks and refuses the push with "update the panel
firmware" rather than sending a document the panel would reject. A panel
that reconnects after a firmware update re-bootstraps and picks up the
document authored for its new set.

### Preview rendering

The preview does not need a per-component build, but it does need a
build of the project. LVGL Pro already exports one:
`ui/habi_ui/preview-bin/lved-runtime.js` + `.wasm`. It links the
project's compiled UI (`lib-ui`, for callbacks, fonts and assets) and
exposes XML-loading entry points (`_lvrt_xml_load_component_data`,
`_lvrt_component_create`), so the editor renders instances from the same
component XML the firmware compiles without a rebuild per instance. Keep
the three concerns apart:

- **Contract:** `registry.json` — small, text, reviewable, stable.
- **Renderer:** the exported `lved-runtime` bundle — a firmware-repo build
  artifact, pinned to the project's LVGL version and component set.
- **Data:** the UI source bundle (component XML, fonts, images) — the same
  tree the registry is generated from.

If the WASM path is rejected, the fallback web renderer consumes the same
registry and XML, so the contract and the editor UI do not change.

## The WYSIWYG editor

A drag-and-drop editor for the shared library's 720×720 screens, a
frontend page of the integration ("Panel layout").

The boundary with the LVGL Pro editor:

- **LVGL Pro (desktop)** remains the authoring tool for component
  *internals*; the XML under `ui/habi_ui/` stays the source of truth for
  what a component looks like and does.
- **This editor** only *composes* the fixed component library: place,
  size, and wire instances. It never touches a component's internals.

UX:

- Two top-level workspaces, **Screens** and **Displays**. Screens are
  content; displays are composition; panels are hardware.
- **Screens workspace.** The shared library with All, Global, Local,
  Archived, and Unused filter chips. Screen cards show their id, scope
  badge, card count, and either “used by N displays” (global), their owner
  display (local), or archived provenance (“Archived from Kitchen”).
  New screens are global. Duplicate and Delete are available from the
  card. Archived screens are read-only and open with Restore to a chosen
  display, Promote to global, Duplicate, and Delete.
- **Displays workspace.** A left rail lists logical displays with their
  assigned panel, online/offline state, and an Unassigned badge. The
  detail view edits the display name, panel assignment, home screen,
  return timeout, and header chrome. The carousel can add only global
  screens and that display's own local screens; archived screens are
  excluded from pickers. Rows can be reordered up/down, set as home, or
  removed. A global row offers **Tailor**, which creates a display-local
  copy, replaces it in that carousel, and remaps same-display navigation
  references. Assigning a panel already owned by another display asks for
  confirmation before moving the soft link.
- Opening a screen opens the existing 720×720 canvas. The breadcrumb is
  `Screens / Living Room / Home` when opened from a display, and
  `Screens / Home` from the library. A local screen opened from the
  Screens workspace still previews with its owner display's header.
  Global screens in a display context show a Tailor button and their
  usage list; local screens show “Local to …”. Archived screens are
  read-only until restored or promoted.
- Palette on the left: the `placeable && !pinned` components from the
  panel's registry, at their default sizes. The header is shared chrome
  for the current display, not a palette component; it can be enabled or
  disabled and selected on the canvas. Header controls are disabled when
  no display context is open.
- Select, drag, and resize instances; snap to an 8 px grid and to screen
  edges; overlaps flagged. The header renders as a selectable band at the
  top; there is no bottom band, so content can use the full height.
  Zoom and grid controls live in the toolbar; arrow keys nudge and Delete
  removes the selected instance.
- Selecting an instance shows its **Card content**: a searchable entity
  picker limited to the component's domains (heating cards narrow sensors
  to temperature sensors), title, subtitle mode (auto room / hidden /
  custom), and a tap action. Light cards also choose a **Control source**:
  **Home Assistant entity** or **Built-in relay**, followed by a Relay 1/2
  picker. Choosing a relay clears the entity; choosing an entity clears
  the relay. The inspector shows the resolved relay switch entity from the
  assigned panel and warns when the display has no panel. A heating card
  may use **Open heating controls**, which opens the temperature overlay
  instead of navigating; its **Control entity** picker chooses the climate
  thermostat while the card itself can keep showing a room sensor.
  Leaving either entity blank is allowed as a preview: the card shows
  “Unavailable” and the overlay still opens with demo values. Auto room
  subtitles hide when the entity is in the panel device's own area. The
  panel below it shows one binding row per declared slot for unmapped
  cards; the subject list is finite because the data model is fixed.
- Navigate targets follow screen scope: a global screen offers only other
  global screens; a local screen offers global screens plus local screens
  of the same display. Archived screens are never offered.
- Selecting the header edits the current display's title override, which
  widgets show (clock, indoor/outside values, weather, notifications,
  timers), and the weather/indoor/outdoor entity pickers for live data.
  The demo-service URLs live in the integration's Configure/options
  dialog, not the layout. The Screen inspector can remove the header from
  the current screen without changing other screens.
- The Displays detail view and footer show the assigned panel's
  online/offline state and applied document revision, refreshed by the
  `habi_panel_layout_updated` subscription without reloading the library
  draft.
- **Live preview:** the canvas renders the *actual* LVGL components via
  the project's exported `lved-runtime` WASM build, so the preview is the
  real thing, including fonts and bindings. The fallback is a plain web
  renderer consuming the same registry and XML.
- Save: validate the library against the panel's registry, bump the
  library revision, compile a fresh panel document for every assigned
  display, and send each one in a checksum envelope to its open panel
  session (a panel that reconnects later receives it in its bootstrap).
  A panel that was assigned and is now unassigned is reset to its
  compiled-in UI; a panel that was never assigned is left untouched. The
  page shows each panel's applied revision and the publish result
  (pushed, stored offline/firmware mismatch, or reset); a rejected
  document is visibly stuck at the old revision.

### Editor implementation (phase 4)

The page is a `panel_custom` panel at `/habi-panel-layout`, registered
by `editor.py` and restricted to admins. Its TypeScript/React/Vite source
lives in `frontend/`; `npm run build` writes the shipped bundle to
`custom_components/habi_panel/static/habi-panel-editor.js`. The bundle is
committed so HACS installs work without a Node toolchain.

It talks only to admin WebSocket commands:

- `habi_panel/library/get` returns the shared screen library and one row
  per paired panel, including `online`, `assigned_display_id`, the full
  `display`, and its existing relay `switch` entities.
- `habi_panel/library/save` validates the library, normalises displays (a
  stale `panel_entry_id` becomes null), compiles and pushes a document to
  every assigned display, resets only panels that were previously assigned,
  and returns the saved library, panel rows, and per-panel push results.
- `habi_panel/library/reset` removes one display (preferred `display_id`,
  legacy `entry_id`), archives its local screens, and resets its assigned
  panel; no argument clears the whole library and resets all panels.
- `habi_panel/library/tailor`, `promote`, `restore`, `duplicate`, and
  `delete_screen` apply one screen operation and return the normal save
  result (plus `screen_id` when a new screen is created).
- `habi_panel/layout/panels` lists paired panels with the same live state
  as `layout/get`, plus `has_layout` / `is_reset` for the empty state.
- `habi_panel/registry/get` returns the vendored registry (components,
  bindings, subjects) and the document limits, so the palette and binding
  dropdowns cannot drift from the Python validator.
- `habi_panel/layout/get|save|reset` remain the legacy per-panel
  commands.

`EVENT_LAYOUT_UPDATED` (`habi_panel_layout_updated`) is fired on connect,
disconnect, status, save, and reset. `EVENT_LIBRARY_UPDATED`
(`habi_panel_library_updated`) is fired when the shared library is saved,
reset, or otherwise mutated. The page subscribes to both to keep the
applied-revision indicator and the shared screens current without polling.

The Screens and Displays workspaces are the editor's navigation roots.
Screens exposes the library filters, scope/usage badges, and the archived
read-only actions (restore, promote, duplicate, delete). Displays owns the
display rail, panel assignment, carousel order/home, return timeout, and
header chrome, and offers Tailor on global carousel rows. Opening a screen
shows the canvas with a `Screens / Display / Screen` breadcrumb and keeps
the selected display's header in preview.

The canvas snaps to an 8 px grid, clamps moved/resized cards to the full
height below the visible header, and flags overlaps without blocking
publish (the panel checks bounds, not overlap). The header is edited as
shared chrome for the current display, not a palette component: the
Palette card enables it, the canvas band selects it, and the inspector
edits its title, widgets, and live-data entities. Header editing is
disabled outside a display context. Screen settings can remove the header
on one screen. The instance inspector edits x/y/w/h and one dropdown per
declared slot, filtered to subjects of the matching type; light cards
expose the HA-entity vs built-in-relay control source and Relay 1/2
picker. Duplicate (instance or screen), delete, keyboard nudge, the
home-card preset, and reset-to-default are included. Archived screens
open read-only.

Preview rendering: this phase ships the fallback web renderer described
above — the canvas draws cards from registry metadata and shows their
bindings. The real `lved-runtime` WASM preview is a follow-up: the
`preview-bin/lved-runtime.js` + `.wasm` build and the component XML still
need to be vendored from the firmware repo and driven through the
runtime's XML loading entry points. The editor keeps preview rendering
separate from document editing so that change does not affect the
contract.

## Security

- **One authenticated channel.** Every panel↔HA byte travels over the
  token-authenticated session; the sole unauthenticated surface is the
  short-lived pairing endpoint (TTL, single-use, rate-limited).
- Tokens are kept in HA's secret storage; nothing sensitive is stored in
  config entries, logs, or layout documents.
- TLS (WSS) where HA serves it; on a trusted LAN the token remains the
  primary control.
- Documents are reject-on-violation (whitelists, caps, checksum, target)
  and can reference only the components, placeable flags, and binding
  slots the panel's own registry declares — they cannot add widgets,
  fonts, callbacks, or data channels, so they cannot escalate into code
  execution or memory exhaustion on the panel.
- Card actions are not commands from the panel: HA looks the card id up
  in the stored document and runs only the action and entity an admin
  published. The panel can request `toggle`, `turn_on`, or `turn_off`
  for that card, never an arbitrary service.

## Phases (HA side)

1. **Pairing and session skeleton:** config flow, pairing endpoint,
   token issuance, session with auth/identity check, status tracking.
2. **Live state:** entity mapping, state deltas. — *Done for the home
   cards:* capability advertisement, panel-owned `relay_state` reports,
   switch entities, relay deltas, per-card entity mapping, live light/
   climate/cover values, area-aware subtitles, and simple tap actions.
   Weather, the header clock/room subtitle, and the notification/timer
   channels are in; the richer light layers are still to come.
3. **Layout:** registry export (firmware repo) and its vendored snapshot
   here, document format, validation, initial export from
   `screens/*.xml`, save-and-push; the bootstrap carries it. — *Done:*
   the HA backend (registry, codec/validation, storage, bootstrap,
   revision tracking, services/admin WS) and the firmware channel
   (validator, generated factory table, apply/swap, partition
   persistence, status). The initial document covers the promoted home
   screen; promoting the remaining screens is follow-on work.
4. **Editor:** canvas MVP (move/resize/publish) → bindings → polish
   (duplicates, presets, reset-to-default). — *Done:* the admin panel,
   canvas with snapping/overlap flags, palette, Screens and Displays
   workspaces, global/local/archived screens, Tailor and archive/restore/
   promote actions, logical displays assigned to panels (order, home,
   return timeout), header chrome with per-screen removal, built-in relay
   selection, binding inspector, publish/reset with per-panel revision
   tracking, duplicate/delete and the home-card preset. The LVGL WASM live
   preview is the remaining follow-up; the web renderer is in place.

**Media:** media-card cover art (320x320 JPEG, 6 KiB chunks) and
transport actions are in. **Later:** camera selection and encoding
settings, frame push over the session's `media` envelope.

Phases line up with the panel's phases in the firmware document.
