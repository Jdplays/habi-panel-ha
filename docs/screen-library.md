# Screen library and logical displays

Status: **implemented** in the HA integration and editor. The firmware
bounce-background item remains in the sibling `habi-panel` firmware repo.

This document describes the screen library model shipped in the Habi
Panel editor and HA-side layout storage. The previous implementation
(integration `v0.5.0b3`) stored one shared `library` with a `screens` list
and `displays` keyed by config entry id, where every screen was shared by
every panel.

The v2 model keeps the shared library idea but separates **screens**,
**logical displays**, and **physical panels**, adds global/local screen
scopes, archive support, and a Tailor flow.

Schema 3 adds optional library-only `modes` and `rules` to each screen for
dynamic presentation; they are stripped from panel documents and evaluated
by Home Assistant. See `docs/ha-integration.md` -> "Dynamic screen modes".

---

## 1. Goals

- Let users author screens independently of any physical panel.
- Support reusable **global** screens across displays.
- Support **local** screens owned by one logical display.
- Ensure local screens survive panel repair, replacement, or re-pairing.
- Let a display be composed from global and local screens.
- Allow a global screen to be tailored into a display-local copy.
- Keep the panel-facing document and firmware contract unchanged
  (apart from the bounce-background fix).
- Keep the editor understandable: Screens are content; Displays are
  composition; Panels are hardware.
- Retain work when a display is deleted by archiving its local screens.

## 2. Non-goals

- Multiple physical panels mirroring one display.
- Multiple displays on one physical panel.
- A full CMS-style component library; components remain the fixed,
  registry-driven set.
- Panel-side knowledge of global/local scope.
- Moving local screens between displays implicitly. A local screen can be
  restored/promoted explicitly, but is not silently reassigned.

---

## 3. Terminology

| Term | Meaning |
|---|---|
| **Screen** | A 720×720 layout of placed components, cards, bindings, and actions. |
| **Global screen** | A screen reusable by any number of displays. Edited once. |
| **Local screen** | A screen owned by exactly one logical display. Not tied to a physical panel. |
| **Archived screen** | A local screen retained after its display is deleted. Not used by any display until restored or promoted. |
| **Display** | A logical room/panel role, e.g. “Living Room”. Owns a carousel, home screen, timeout, header chrome, and local screens. |
| **Panel** | A paired Home Assistant config entry / physical device. Assignable to one display. |
| **Tailor** | Create a local copy of a global screen for the current display and switch that display to the copy. |
| **Carousel** | The ordered list of screens a display swipes through. |
| **Reachable set** | The carousel screens plus the transitive closure of their `navigate` targets. |

The crucial distinction: **local screens belong to the logical display,
not to the physical panel.** Replacing a panel only changes the display’s
`panel_entry_id`.

---

## 4. Conceptual model

```text
Screen Library
├── Global screens
│   ├── Home
│   ├── Cameras
│   └── Whole-home status
├── Local screens
│   ├── Living Room / Media
│   ├── Bedroom 1 / Alarm
│   └── Bedroom 2 / Alarm
└── Archived screens
    └── Old Kitchen / Home

Displays
├── Living Room     → panel entry A
├── Bedroom 1       → panel entry B
├── Bedroom 2       → unassigned
└── Hallway         → panel entry C

Panels
├── Dev Panel       → Living Room
├── Bedroom Panel 1 → Bedroom 1
└── Bedroom Panel 2 → Bedroom 2
```

A display can exist without a panel. A panel can exist without a display.
The editor lets the user assign one panel to one display, or leave either
side unassigned.

### 4.1 Display lifecycle

- **Created**: display has a stable id, a name, and no local screens yet.
- **Composed**: carousel/home/header/timeout configured using global and
  local screens.
- **Assigned**: a physical panel entry is attached; HA compiles and pushes
  the display’s document.
- **Unassigned**: the panel is removed/re-paired/deleted; the display and
  its local screens remain.
- **Deleted**: local screens are archived, not destroyed. The display
  record is removed. Any assigned panel falls back to its compiled UI.

### 4.2 Panel assignment

- One panel per display; one display per panel.
- Assignment is a soft link (`panel_entry_id`), not the display’s primary
  key.
- Replacing a panel: change the assignment dropdown; local screens and
  composition stay.
- Deleting a config entry: the display becomes unassigned and appears with
  an “Unassigned” badge.
- A newly paired panel appears as an unassigned panel, available for
  assignment.

---

## 5. Screen scopes

| Scope | Shared by | Can navigate to | Appears in add picker | Deletion |
|---|---|---|---|---|
| **Global** | Any display | Global screens only | Every display | Warn if in use |
| **Local** | One display | Global + same display’s local screens | Only its owner display | Removed from owner’s carousel |
| **Archived** | No display | Nothing while archived | Archived filter only | Permanent delete |

### 5.1 Global screens

- Created from the Screens workspace by default.
- Edited once; all displays using it see the change.
- Show a “Used by N displays” badge.
- Deleting a global screen that is in use must be explicit:
  either remove it from all displays and delete, or block and show usage.
- Navigation targets must be global. A global screen cannot reference
  another display’s local screen.

### 5.2 Local screens

- Created from a display context or by tailoring a global screen.
- Owner is a logical display id.
- Hidden from other displays’ add pickers.
- Can navigate to global screens and local screens of the same display.
- Survives panel replacement because ownership is by display, not entry.
- Editing is normal; only visibility/scope is restricted.

### 5.3 Archived screens

When a display is deleted, its local screens are archived:

```json
{
  "id": "old_kitchen_home",
  "scope": "local",
  "owner_display_id": "kitchen",
  "archived": true,
  "archived_from": "Kitchen"
}
```

- Archived screens are excluded from all add pickers and from assembly.
- They appear under the Library’s **Archived** filter.
- They are read-only until restored or promoted.
- Actions:
  - **Restore to display** — becomes local to the chosen display.
  - **Promote to global** — becomes a reusable global screen.
  - **Duplicate** — creates a new global or local copy.
  - **Delete** — permanent.

If the original display id no longer exists, `owner_display_id` is retained
as provenance; `archived_from` keeps the human-readable display name.

---

## 6. Navigation rules

Card `navigate` actions are validated against screen scope:

- **Global screen** → may target only global screens.
- **Local screen** → may target global screens and local screens owned by
  the same display.
- **Archived screen** → cannot be a target.
- A target may be outside the carousel; it is then a design-only screen,
  reachable only through navigation, as today.

Why: every display must compile into a self-contained panel document.
A global screen cannot decide which display’s local screen it means.

Tailor remaps local references in the current display from the tailored
global screen to the new local copy, so in-display navigation stays
consistent.

---

## 7. Data model

Library storage (`habi_panel.library`) becomes schema version 3:

```json
{
  "schema_version": 3,
  "revision": 12,
  "screens": [
    {
      "id": "home",
      "scope": "global",
      "instances": []
    },
    {
      "id": "bedroom1_alarm",
      "scope": "local",
      "owner_display_id": "bedroom_1",
      "instances": []
    },
    {
      "id": "old_kitchen_home",
      "scope": "local",
      "owner_display_id": "kitchen",
      "archived": true,
      "archived_from": "Kitchen",
      "instances": []
    }
  ],
  "displays": {
    "living_room": {
      "name": "Living Room",
      "panel_entry_id": "01M8PZRQFS0NN6QS9NF52P5XHX",
      "order": ["home", "cameras"],
      "home": "home",
      "return_after": 30,
      "header": {
        "enabled": true,
        "title": "",
        "widgets": {
          "title": true,
          "clock": true,
          "inside": true,
          "weather": true,
          "notifications": true,
          "timers": true
        }
      }
    },
    "bedroom_1": {
      "name": "Bedroom 1",
      "panel_entry_id": null,
      "order": ["home", "bedroom1_alarm"],
      "home": "home",
      "return_after": 30,
      "header": {
        "enabled": true,
        "title": "Bedroom"
      }
    }
  }
}
```

### 7.1 Field rules

- `screens[].scope`: `"global"` or `"local"`.
- `screens[].owner_display_id`: required for local screens, forbidden for
  global screens.
- `screens[].archived`: optional boolean; only valid on local screens.
- `screens[].archived_from`: optional display-name snapshot for archived
  screens.
- `displays[].id`: stable, unique, URL-safe; name is editable.
- `displays[].name`: human-readable.
- `displays[].panel_entry_id`: optional; must reference an existing
  `habi_panel` config entry and be unique across displays.
- `displays[].order`: non-empty unique list of screen ids; may include
  global and local screens owned by this display.
- `displays[].home`: one of `order`.
- `displays[].return_after`: 0–3600 seconds.
- `displays[].header`: per-display header chrome (unchanged shape).
- Screen ids and card ids remain unique across the whole library.

### 7.2 Library limits

- The library may contain more than 8 screens.
- Each display’s **reachable set** must be ≤ 8 screens.
- The existing panel document remains capped at 8 screens / 24 instances
  per screen / 16 KiB.
- Global screen count and local screen count are bounded by practical
  library/document limits; proposed library cap: 64 screens total, with
  per-display validation doing the real work.

---

## 8. Display assembly

For each display with a assigned panel:

1. Start with `display.order`.
2. Follow every `navigate` action target from those screens.
3. Recursively include global targets and same-display local targets.
4. Stop when the closure is complete.
5. Reject the save if the closure exceeds 8 screens.
6. Build the panel document:
   - `chrome`: display header
   - `display`: `{ order, home, return_after }`
   - `screens`: the reachable screens only

Global screens not reachable from this display are not sent. Other
displays’ local screens are never sent.

### 8.1 Example

```text
Living Room order: [home, cameras]
home navigates to: media, lights
media navigates to: lights
cameras: no navigation

Reachable: home, cameras, media, lights → 4 screens sent.
```

### 8.2 Validation errors

- `Living Room uses 9 screens including linked screens; the panel limit is 8.`
- `Bedroom 1 includes a local screen owned by Bedroom 2.`
- `Global screen "Home" navigates to local screen "bedroom1_alarm".`
- `Panel "Dev Panel" is already assigned to Living Room.`

### 8.3 Panel document compatibility

The panel document schema stays at version 1:

```json
{
  "schema_version": 1,
  "revision": 40,
  "device": "<panel device id>",
  "chrome": { "header": {} },
  "display": {
    "order": ["home", "cameras"],
    "home": "home",
    "return_after": 30
  },
  "screens": []
}
```

Firmware changes are not required for the library model. It already parses
`display` and ignores footer chrome.

---

## 9. Migration from v1

Current v1 library:

```json
{
  "schema_version": 1,
  "screens": [],
  "displays": {
    "<config entry id>": { "order": [], "home": "", "return_after": 30, "header": {} }
  }
}
```

Migration to v2:

1. Create one logical display per entry-keyed display.
2. Generate a stable display id:
   - slugify the panel/display name, e.g. `dev_panel`
   - add a numeric suffix if needed
3. Set `panel_entry_id` to the old key.
4. Carry over `order`, `home`, `return_after`, and `header`.
5. Mark every existing screen `scope: "global"` (they are currently shared).
6. No local or archived screens are created.
7. Persist the v2 library.

Repair/replacement is then:

- delete/re-pair the panel → display becomes unassigned
- assign the replacement panel → same local screens and composition
- no screen migration is required

---

## 10. Editor UX

Top-level workspaces:

```text
[ Screens ]  [ Displays ]
```

### 10.1 Screens workspace

Purpose: author content independent of placement.

- Filter chips: **All · Global · Local · Archived · Unused**.
- Screen cards show:
  - thumbnail/name
  - `Global` badge or `Local · Bedroom 1`
  - “Used by 4 displays” for global
  - “Archived from Kitchen” for archived
- Actions:
  - **New screen** → global
  - **Duplicate** → global
  - **Delete**
  - open editor
- Selecting a screen opens the existing canvas/editor.
- A global screen’s inspector shows its usage list.
- A local screen’s inspector shows its owner display.
- Archived screen inspector is read-only with **Restore**, **Promote**,
  **Duplicate**, **Delete**.

### 10.2 Displays workspace

Purpose: compose displays and assign hardware.

```text
┌───────────────┬──────────────────────────────────────────────┐
│ Displays      │ Living Room                    [ Assigned ]  │
│               │ Panel: Dev Panel (online)      [ Change ]    │
│ Living Room ● │ Home: Home                     [ Change ]    │
│ Bedroom 1  ○  │ Timeout: 30s                   [ Edit ]      │
│ Bedroom 2     │                                              │
│ Hallway       │ Carousel                                     │
│               │ 1. Home          Global      [Tailor] [↑↓]   │
│               │ 2. Cameras       Global      [Tailor] [↑↓]   │
│               │ 3. Media         Local       [Edit]   [↑↓]   │
│               │ [+ Add screens]                              │
└───────────────┴──────────────────────────────────────────────┘
```

- Left rail displays include assigned panel name and online/offline state.
- The detail view edits:
  - panel assignment
  - carousel order
  - home screen
  - return timeout
  - header chrome
- Add-screens picker has two groups:
  - **Global screens**
  - **This display’s local screens**
- Archived screens are not offered.
- A display with no panel can still be composed and published later.
- A panel can be unassigned without deleting the display.

### 10.3 Editing a screen from a display

Breadcrumb:

```text
Displays / Living Room / Home
```

The editor remains the same canvas/inspector. The context adds:

- a **Tailor** button for global screens in this display
- a local/global scope badge
- a “Used by” panel for global screens
- a “Local to Living Room” panel for local screens

---

## 11. Tailor flow

Input: a global screen `G`, current display `D`.

1. Clone `G` into a new screen `L`.
2. Generate a new screen id (`D_slug + "_" + G_id`, truncated to 32 with a
   uniqueness suffix).
3. Generate new card ids for every card instance in `L`.
4. Set `L.scope = "local"` and `L.owner_display_id = D.id`.
5. In `D.order`, replace `G.id` with `L.id`.
6. If `D.home === G.id`, set `D.home = L.id`.
7. In every local screen owned by `D`, replace `action_target === G.id`
   with `L.id` when the action is `navigate`.
8. Leave global screens and other displays untouched.
9. Open `L` in the editor.

Confirmation:

> Tailor “Home” for Living Room? This creates a local copy. Other displays
> keep using the global screen.

### 11.1 Reverting / promoting

- **Promote to global**: change scope to global, clear owner, validate
  navigation targets (must be global).
- **Restore to display**: for archived screens; assign a new owner display.
- **Revert to global** is a possible later feature; not required for the
  first pass.

---

## 12. Built-in relay selection

### 12.1 Problem

Today a light card selects an HA entity. The built-in panel relays appear
as ordinary switch entities, so the user has to pick “Dev Panel Relay 1”.
That is poor UX and, worse, a global screen would be pinned to one panel’s
entity.

### 12.2 Proposed model

Store a relay index on the card, not a switch entity:

```json
{
  "component": "main_light_card",
  "id": "card_bedroom_lights",
  "relay": 1,
  "action": "toggle",
  ...
}
```

Rules:

- `relay` is only valid on `main_light_card`.
- `relay` is one of `1` or `2`.
- A card may not have both `relay` and `entity`.
- The library screen stores `relay`.
- When HA compiles a display’s document, it replaces `relay` with the
  assigned panel’s relay switch entity in the assembled card `entity`.
- If the display has no panel, the relay cannot be resolved; the editor
  shows a warning and publish is blocked for that display.
- The panel document still carries a normal `entity`, so `state.py` and
  `cards.py` action handling remain unchanged.

### 12.3 Editor UI

In the light-card inspector:

```text
Control source
( ) Home Assistant entity
(•) Built-in relay

Built-in relay
[ Relay 1 ]  [ Relay 2 ]
```

- Selecting **Built-in relay** hides the entity picker and sets `relay`.
- Selecting **Home Assistant entity** clears `relay` and shows the picker.
- The editor resolves the two relay entity ids from the assigned panel for
  preview/labels, but the saved library keeps only the index.

### 12.4 Backend resolution

Add a helper that, for a config entry, returns its two relay switch
entities (or `None` if not available). Assembly injects:

```json
{ "component": "main_light_card", "entity": "switch.dev_panel_relay_1", ... }
```

into the panel document only. The library remains panel-independent.

---

## 13. Firmware: bounce background

When the swipe hits an edge, the screen animates ±24px. The exposed strip
is currently the LVGL display background, which is white. Set the display
background to the theme `#background` colour so the bounce and any slide
edge match the screen.

This is a small firmware change; no protocol change.

---

## 14. Backend/API changes

### 14.1 Library schema

- `library.validate_library` gains scope/owner/archive/navigation checks.
- `library.assemble_document` selects the reachable set instead of all
  screens.
- `library.migrate_from_panel_documents` upgrades v1 to v2.

### 14.2 WebSocket commands

Keep:

- `habi_panel/library/get`
- `habi_panel/library/save`
- `habi_panel/library/reset`

Extend payloads:

```
library/get →
{
  library: { schema_version: 3, revision, screens, displays },
  panels: [{ entry_id, name, device_id, online, display, relays: [...] }]
}
```

`library/save` validates and publishes every assigned display, returning
per-display push results. It resets/leaves unassigned panels untouched
(or resets to compiled UI; see below).

### 14.3 Panel rows

Add:

- `relays`: `[{ index: 1, entity_id }, { index: 2, entity_id }]` or empty.
- `display`: the logical display assigned to this entry, or null.
- `assigned_display_id`.

No new panel-facing commands are required.

### 14.4 Publishing an unassigned display

- A display with no panel is valid to save.
- No panel document is pushed.
- A panel with no display keeps its last document or resets to compiled
  UI; decide based on current reset semantics. Recommended: reset only
  when the panel was previously assigned and is explicitly unassigned.

---

## 15. Edge cases

| Case | Behaviour |
|---|---|
| Replace a panel | Reassign `panel_entry_id`; local screens unchanged. |
| Delete a panel config entry | Display becomes unassigned; local screens unchanged. |
| Delete a display | Archive its local screens; remove display. |
| Delete a global screen in use | Block or require “remove from all displays and delete”. |
| Delete a local screen | Remove from owner carousel/home; if home, choose first. |
| Rename a display | Display id stays; name updates. |
| Rename a screen id | Remap carousel/home and same-display local targets. |
| Tailor a screen already tailored | Create another local copy or block; recommend block and offer “edit existing local copy”. |
| Global screen navigates to local | Reject at save. |
| Local screen navigates to another display’s local | Reject at save. |
| Reachable set > 8 | Reject save with a clear per-display error. |
| Archived screen referenced by a display | Reject; archived screens are not targets. |
| Unassigned display published | Save library; no push. |
| Panel online but on old registry | Store document; push when compatible. |
| Built-in relay on unassigned display | Block publish for that display with a clear error. |

---

## 16. Implementation phases

1. **Model and migration**
   - v2 schema, scope/owner/archived validation
   - v1 → v2 migration
   - display ids, panel assignment
2. **Assembly**
   - reachable-set closure
   - per-display cap and validation
   - relay resolution for built-in relay
3. **Editor navigation**
   - Screens/Displays workspaces
   - library filters and usage badges
   - display composer + panel assignment
4. **Tailor and archive**
   - Tailor copy/replace/remap
   - archive on display deletion
   - restore/promote/duplicate/delete archived screens
5. **Built-in relay UI**
   - control-source toggle
   - relay 1/2 picker
   - per-display resolution labels/warnings
6. **Firmware QOL**
   - display background colour for bounce
7. **Tests and docs**
   - migration, scope/navigation validation, closure, tailor, archive,
     relay resolution
   - update `docs/ha-integration.md`

---

## 17. Open assumptions

These are assumed unless changed:

- One physical panel per display and one display per physical panel.
- A display with no panel is valid and can be composed/published.
- Archived screens are read-only until restored/promoted.
- Header chrome stays per display.
- Global screens default for library-created screens; display context
  creates local screens.
- Tailor replaces the screen in the current display only and remaps local
  navigation targets in that display.
- Built-in relay is stored as an index and resolved per assigned panel.
- The panel document schema remains v1; only HA storage/API changes.

---

## 18. Test plan

- v1 → v2 migration preserves order/home/timeout/header and marks screens
  global.
- Panel replacement keeps local screens and composition.
- Deleting a display archives local screens; they are excluded from
  assembly and visible under Archived.
- Restore/promote archived screens.
- Global → local navigation rejected.
- Local → other-display local navigation rejected.
- Carousel + navigate closure assembly; >8 rejected.
- Tailor creates a local copy, replaces in one display, remaps local
  targets, leaves other displays unchanged.
- Duplicate screen/card id generation.
- Built-in relay resolves to the assigned panel’s relay entity; unassigned
  display blocks publish.
- Publish pushes only assigned displays and leaves unassigned ones alone.
- Firmware bounce background matches the screen background.
