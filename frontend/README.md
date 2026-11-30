# Habi Panel editor frontend

The WYSIWYG layout editor, shipped as a Home Assistant custom panel
(`habi-panel-editor`). It is a React + TypeScript SPA built with Vite.

```bash
npm install
npm run build
```

`npm run build` type-checks and writes the committed bundle to
`../custom_components/habi_panel/static/habi-panel-editor.js`. Rebuild and
commit that file whenever this directory changes; the Python integration
serves only the built bundle.

`npm run dev` starts Vite for quick UI work. Vite's dev server does not
provide a `hass` object, so the panel shows its "Connecting" state; use a
small mock harness or the real integration when testing data flow.

## Shape

- `src/App.tsx` — data loading, draft state, publish/reset, keyboard.
- `src/components/Canvas.tsx` — 720×720 canvas, drag/resize, snapping,
  overlap flags, pinned chrome.
- `src/components/Palette.tsx` — placeable components and the preset.
- `src/components/Inspector.tsx` — x/y/w/h and binding dropdowns.
- `src/model.ts` — document ↔ draft conversion, geometry, validation.
- `src/api.ts` — the admin WebSocket commands (`habi_panel/layout/*`,
  `habi_panel/registry/get`).

The preview is the registry-driven web renderer for now. The LVGL
`lved-runtime` WASM preview is a follow-up and should stay isolated from
the document editing code.
