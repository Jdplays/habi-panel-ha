export const EDITOR_CSS = `
:host {
  display: block;
  height: 100%;
  min-height: 100vh;
  color: var(--primary-text-color, #f2efe4);
  background: var(--primary-background-color, #151d19);
}

* { box-sizing: border-box; }

.hp-app {
  --hp-bg: var(--primary-background-color, #151d19);
  --hp-panel: var(--card-background-color, #202a24);
  --hp-raised: var(--secondary-background-color, #2b382f);
  --hp-raised-strong: #35483a;
  --hp-line: var(--divider-color, #3f5145);
  --hp-text: var(--primary-text-color, #f2efe4);
  --hp-secondary: var(--secondary-text-color, #bac8b8);
  --hp-muted: #93a396;
  --hp-accent: var(--primary-color, #88a689);
  --hp-accent-strong: var(--accent-color, #a8c4a6);
  --hp-danger: var(--error-color, #e07a6a);
  --hp-warning: var(--warning-color, #d8b45c);
  --hp-radius: 14px;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  background:
    radial-gradient(circle at 12% -10%, rgba(136, 166, 137, 0.12), transparent 34rem),
    var(--hp-bg);
  font-family: var(--paper-font-body1_-_font-family, "Roboto", "Segoe UI", sans-serif);
  font-size: 14px;
  line-height: 1.4;
}

.hp-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--hp-line);
  background: rgba(21, 29, 25, 0.86);
  backdrop-filter: blur(12px);
  position: sticky;
  top: 0;
  z-index: 20;
}

.hp-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 210px;
}
.hp-brand ha-icon {
  color: var(--hp-accent);
  --mdc-icon-size: 26px;
}
.hp-brand-title { font-size: 16px; font-weight: 600; letter-spacing: 0.01em; }
.hp-brand-sub { color: var(--hp-muted); font-size: 12px; }

.hp-spacer { flex: 1 1 auto; }

.hp-button {
  appearance: none;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: var(--hp-raised);
  color: var(--hp-text);
  font: inherit;
  padding: 7px 13px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  transition: background 120ms ease, border-color 120ms ease, transform 120ms ease;
  white-space: nowrap;
}
.hp-button:hover:not(:disabled) { background: var(--hp-raised-strong); border-color: var(--hp-accent); }
.hp-button:active:not(:disabled) { transform: translateY(1px); }
.hp-button:disabled { opacity: 0.45; cursor: not-allowed; }
.hp-button.primary {
  background: var(--hp-accent);
  border-color: var(--hp-accent);
  color: #142016;
  font-weight: 600;
}
.hp-button.primary:hover:not(:disabled) { background: var(--hp-accent-strong); }
.hp-button.danger { color: var(--hp-danger); }
.hp-button.ghost { background: transparent; }
.hp-button.small { padding: 5px 9px; font-size: 12px; }
.hp-button ha-icon { --mdc-icon-size: 18px; }

.hp-select, .hp-input {
  appearance: none;
  background: var(--hp-raised);
  color: var(--hp-text);
  border: 1px solid var(--hp-line);
  border-radius: 9px;
  font: inherit;
  padding: 7px 10px;
  min-width: 0;
}
.hp-select:focus, .hp-input:focus { outline: 2px solid var(--hp-accent); outline-offset: 1px; }
.hp-input[type="number"] { width: 72px; }

.hp-entity-picker { position: relative; }
.hp-entity-picker .hp-input { width: 100%; }
.hp-entity-menu {
  position: absolute;
  z-index: 40;
  left: 0;
  right: 0;
  top: calc(100% + 4px);
  max-height: 260px;
  overflow: auto;
  padding: 4px;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: var(--hp-panel);
  box-shadow: 0 16px 36px rgba(0,0,0,.35);
}
.hp-entity-option {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 2px 8px;
  width: 100%;
  text-align: left;
  padding: 7px 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--hp-text);
  font: inherit;
  cursor: pointer;
}
.hp-entity-option:hover, .hp-entity-option.selected { background: var(--hp-raised); }
.hp-entity-name { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.hp-entity-id {
  grid-column: 1;
  color: var(--hp-muted);
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-entity-meta {
  grid-column: 2;
  grid-row: 1 / span 2;
  align-self: center;
  color: var(--hp-muted);
  font-size: 10px;
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 110px;
}

.hp-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 11px;
  border-radius: 999px;
  border: 1px solid var(--hp-line);
  color: var(--hp-secondary);
  font-size: 12px;
}
.hp-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--hp-muted); }
.hp-dot.online { background: var(--hp-accent); box-shadow: 0 0 0 3px rgba(136,166,137,.16); }
.hp-dot.dirty { background: var(--hp-warning); }
.hp-dot.offline { background: var(--hp-danger); }

.hp-workspace {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr) 300px;
  gap: 16px;
  padding: 16px 20px 24px;
  align-items: start;
  flex: 1;
}
.hp-workspace.saving { pointer-events: none; opacity: .72; }

.hp-sidebar {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.hp-card {
  background: var(--hp-panel);
  border: 1px solid var(--hp-line);
  border-radius: var(--hp-radius);
  padding: 12px;
}
.hp-card h3 {
  margin: 0 0 10px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--hp-muted);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.hp-card h3 .hp-count { color: var(--hp-muted); font-weight: 400; letter-spacing: 0; }

.hp-search {
  width: 100%;
  margin-bottom: 10px;
  background: var(--hp-bg);
}

.hp-palette { display: flex; flex-direction: column; gap: 6px; max-height: 46vh; overflow: auto; padding-right: 2px; }
.hp-palette-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  text-align: left;
  padding: 8px 9px;
  border: 1px dashed transparent;
  border-radius: 10px;
  background: var(--hp-raised);
  color: var(--hp-text);
  cursor: grab;
  font: inherit;
}
.hp-palette-item:hover { border-color: var(--hp-accent); background: var(--hp-raised-strong); }
.hp-palette-item:active { cursor: grabbing; }
.hp-palette-item ha-icon { color: var(--hp-accent); --mdc-icon-size: 20px; flex: none; }
.hp-palette-name { font-weight: 500; }
.hp-palette-size { display: block; color: var(--hp-muted); font-size: 11px; }

.hp-palette-group { color: var(--hp-muted); font-size: 11px; letter-spacing: 0.06em; text-transform: uppercase; margin: 4px 0 2px; }

.hp-center { min-width: 0; display: flex; flex-direction: column; gap: 10px; }

.hp-screenbar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.hp-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--hp-secondary);
  padding: 7px 12px;
  border-radius: 999px;
  font: inherit;
  cursor: pointer;
}
.hp-tab:hover { background: var(--hp-raised); color: var(--hp-text); }
.hp-tab.active { background: var(--hp-raised-strong); border-color: var(--hp-accent); color: var(--hp-text); }
.hp-tab.off-display { opacity: .55; border-style: dashed; }
.hp-tab.off-display.active { opacity: .9; }

.hp-canvas-wrap {
  background:
    linear-gradient(rgba(255,255,255,.025) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.025) 1px, transparent 1px),
    var(--hp-panel);
  background-size: 24px 24px;
  border: 1px solid var(--hp-line);
  border-radius: var(--hp-radius);
  padding: 24px;
  overflow: auto;
  display: flex;
  justify-content: safe center;
  align-items: flex-start;
  min-height: 420px;
}
.hp-canvas-shell { position: relative; flex: none; }
.hp-canvas {
  position: relative;
  width: 720px;
  height: 720px;
  background: #151d19;
  border-radius: 26px;
  box-shadow: 0 24px 60px rgba(0,0,0,.35), 0 0 0 1px rgba(255,255,255,.06);
  overflow: hidden;
  touch-action: none;
  transform-origin: top left;
  user-select: none;
}
.hp-content-band {
  position: absolute;
  left: 0;
  right: 0;
  border-top: 1px dashed rgba(136,166,137,.25);
  border-bottom: 1px dashed rgba(136,166,137,.25);
  background: rgba(136,166,137,.025);
  pointer-events: none;
}
.hp-grid {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image:
    linear-gradient(rgba(255,255,255,.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.045) 1px, transparent 1px);
  background-size: 8px 8px;
  opacity: .4;
}
.hp-pinned {
  position: absolute;
  left: 0;
  width: 720px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 7px;
  padding: 12px 24px;
  color: var(--hp-muted);
  background: linear-gradient(180deg, #202a24, #1b241f);
  border-color: rgba(255,255,255,.06);
  overflow: hidden;
  cursor: pointer;
}
.hp-pinned:hover { background: linear-gradient(180deg, #243128, #1e2822); }
.hp-pinned.selected {
  outline: 2px solid var(--hp-accent);
  outline-offset: -2px;
  box-shadow: inset 0 0 0 1px rgba(136,166,137,.35);
}
.hp-pinned.top { top: 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.hp-pinned-head { display: flex; align-items: center; gap: 10px; }
.hp-pinned ha-icon { --mdc-icon-size: 22px; color: var(--hp-accent); }
.hp-pinned-name { font-weight: 600; color: var(--hp-secondary); }
.hp-locked {
  margin-left: auto;
  font-size: 10px;
  letter-spacing: .08em;
  text-transform: uppercase;
  border: 1px solid var(--hp-line);
  border-radius: 999px;
  padding: 2px 7px;
}
.hp-pinned-preview {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
  color: var(--hp-secondary);
  font-size: 12px;
}
.hp-pinned-preview strong { font-size: 16px; color: var(--hp-text); }
.hp-pinned-meta { color: var(--hp-muted); font-size: 11px; }
.hp-chrome-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 0;
}
.hp-chrome-row.selected {
  padding: 6px 8px;
  border-radius: 9px;
  background: var(--hp-raised);
}
.hp-chrome-row label, .hp-check {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--hp-secondary);
}
.hp-chrome-label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  color: var(--hp-secondary);
}
.hp-chrome-label small { color: var(--hp-muted); font-size: 11px; }
.hp-check { margin-top: 8px; }
.hp-chrome-row input[type="checkbox"], .hp-check input[type="checkbox"] {
  accent-color: var(--hp-accent);
}
.hp-display-list { display: flex; flex-direction: column; gap: 6px; }
.hp-display-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: rgba(255,255,255,.02);
}
.hp-home-pick {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.hp-home-pick input { accent-color: var(--hp-accent); }
.hp-display-index {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  background: var(--hp-raised);
  color: var(--hp-muted);
  font-size: 11px;
}
.hp-display-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--hp-text);
  font-size: 13px;
}
.hp-home-badge {
  margin-left: 6px;
  padding: 1px 6px;
  border: 1px solid var(--hp-accent);
  border-radius: 999px;
  color: var(--hp-accent);
  font-size: 9px;
  letter-spacing: .06em;
  text-transform: uppercase;
}
.hp-display-actions { display: inline-flex; align-items: center; gap: 4px; flex: none; }
.hp-display-actions .hp-button { padding: 4px 7px; }
.hp-display-add {
  display: flex;
  gap: 6px;
  margin-top: 10px;
}
.hp-display-add .hp-select { flex: 1 1 auto; min-width: 0; }
.hp-timeout-row { display: flex; align-items: center; gap: 8px; }
.hp-quick-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.hp-widget-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 2px;
}
.hp-widget-grid .hp-check { margin-top: 2px; }

.hp-instance {
  position: absolute;
  border-radius: 20px;
  background: #2b382f;
  border: 2px solid transparent;
  box-shadow: 0 10px 26px rgba(0,0,0,.22);
  color: var(--hp-text);
  cursor: grab;
  overflow: hidden;
  touch-action: none;
}
.hp-instance:hover { border-color: rgba(136,166,137,.55); }
.hp-instance.selected { border-color: var(--hp-accent); box-shadow: 0 0 0 3px rgba(136,166,137,.2), 0 14px 32px rgba(0,0,0,.3); cursor: grabbing; }
.hp-instance.overlap { border-color: var(--hp-danger); }
.hp-instance-body { position: absolute; inset: 0; padding: 16px; display: flex; flex-direction: column; gap: 6px; }
.hp-instance-head { display: flex; align-items: center; gap: 9px; font-weight: 600; }
.hp-instance-head ha-icon { --mdc-icon-size: 22px; color: #bed0b9; }
.hp-instance-sub { color: #bac8b8; font-size: 12px; }
.hp-binding-chips { margin-top: auto; display: flex; flex-wrap: wrap; gap: 4px; }
.hp-chip {
  font-size: 10px;
  color: #c9d7c7;
  background: rgba(255,255,255,.06);
  border: 1px solid rgba(255,255,255,.08);
  border-radius: 6px;
  padding: 2px 5px;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-chip b { color: #88a689; font-weight: 500; }
.hp-empty-card {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: #7e8f81;
  font-size: 13px;
  text-align: center;
  padding: 30px;
  pointer-events: none;
}

/* Screen modes */
.hp-mode-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 8px 12px;
  border: 1px solid rgba(136, 166, 137, 0.45);
  border-radius: 12px;
  background: rgba(136, 166, 137, 0.08);
  color: var(--hp-secondary);
  font-size: 12px;
}
.hp-mode-bar ha-icon { color: var(--hp-accent-strong); --mdc-icon-size: 18px; }
.hp-mode-bar strong { color: var(--hp-text); }
.hp-mode-bar .hp-hint { font-size: 11px; }

.hp-instance.mode-hidden {
  opacity: 0.38;
  border-style: dashed;
  border-color: rgba(216, 180, 92, 0.75);
  background: rgba(43, 56, 47, 0.55);
  cursor: pointer;
}
.hp-instance.mode-hidden .hp-instance-body { filter: grayscale(1); }
.hp-instance.mode-hidden:hover { border-color: var(--hp-warning); }
.hp-mode-eye {
  position: absolute;
  right: 8px;
  top: 8px;
  z-index: 3;
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 1px solid var(--hp-warning);
  border-radius: 9px;
  background: rgba(21, 29, 25, 0.8);
  color: var(--hp-warning);
  cursor: pointer;
}
.hp-mode-eye:hover { background: var(--hp-raised-strong); }
.hp-mode-eye ha-icon { --mdc-icon-size: 18px; }
.hp-mode-ghost {
  position: absolute;
  border: 1px dashed rgba(136, 166, 137, 0.45);
  border-radius: 20px;
  background: rgba(136, 166, 137, 0.035);
  pointer-events: none;
}

.hp-mode-list { display: flex; flex-direction: column; gap: 6px; }
.hp-mode-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.02);
}
.hp-mode-row.active {
  border-color: var(--hp-accent);
  background: var(--hp-raised);
}
.hp-mode-row-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.hp-mode-row-title {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.hp-mode-row-title strong {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-mode-active-badge {
  flex: none;
  padding: 1px 6px;
  border: 1px solid var(--hp-accent);
  border-radius: 999px;
  color: var(--hp-accent-strong);
  font-size: 9px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.hp-mode-meta { color: var(--hp-muted); font-size: 11px; }
.hp-mode-actions { display: inline-flex; align-items: center; gap: 4px; flex: none; }
.hp-mode-actions .hp-button { padding: 4px 7px; }
.hp-mode-editing {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--hp-secondary);
  font-size: 13px;
}
.hp-mode-add { display: flex; gap: 6px; }
.hp-mode-add .hp-input { flex: 1 1 auto; min-width: 0; }
.hp-mode-error { color: var(--hp-danger); font-size: 11px; margin-top: 3px; }
.hp-mode-compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  margin: 8px 0 2px;
}
.hp-mode-compare div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  padding: 7px 8px;
  border: 1px solid var(--hp-line);
  border-radius: 9px;
  background: rgba(0, 0, 0, 0.08);
}
.hp-mode-compare span {
  color: var(--hp-muted);
  font-size: 10px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.hp-mode-compare strong {
  color: var(--hp-secondary);
  font-size: 11px;
  font-weight: 500;
}
.hp-timeout-row input[type="range"] {
  flex: 1 1 auto;
  min-width: 0;
  accent-color: var(--hp-accent);
}

/* Screen rules */
.hp-rule-list { display: flex; flex-direction: column; gap: 6px; }
.hp-rule-row {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 8px 9px;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.02);
}
.hp-rule-row.active {
  border-color: var(--hp-accent);
  background: var(--hp-raised);
}
.hp-rule-row-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.hp-rule-row-title {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}
.hp-rule-row-title strong {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-rule-mode {
  color: var(--hp-accent-strong);
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-rule-summary {
  color: var(--hp-secondary);
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-rule-meta { color: var(--hp-muted); font-size: 10px; }
.hp-rule-actions { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.hp-rule-actions .hp-button { padding: 4px 7px; }
.hp-rule-editor { margin-top: 2px; }

.hp-trigger-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 8px;
}
.hp-trigger-grid .hp-field-wide { grid-column: 1 / -1; }

.hp-day-chips { display: flex; flex-wrap: wrap; gap: 4px; }
.hp-day-chip {
  appearance: none;
  border: 1px solid var(--hp-line);
  border-radius: 999px;
  background: transparent;
  color: var(--hp-secondary);
  font: inherit;
  font-size: 11px;
  padding: 3px 8px;
  cursor: pointer;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.hp-day-chip:hover { background: var(--hp-raised); color: var(--hp-text); }
.hp-day-chip.active {
  background: var(--hp-raised-strong);
  border-color: var(--hp-accent);
  color: var(--hp-text);
}

.hp-scope-list { display: flex; flex-direction: column; gap: 2px; }
.hp-scope-list .hp-check { margin-top: 2px; }

.hp-handle {
  position: absolute;
  width: 12px;
  height: 12px;
  background: var(--hp-accent);
  border: 2px solid #151d19;
  border-radius: 4px;
  z-index: 2;
}
.hp-handle.nw { left: -7px; top: -7px; cursor: nwse-resize; }
.hp-handle.n { left: calc(50% - 6px); top: -7px; cursor: ns-resize; }
.hp-handle.ne { right: -7px; top: -7px; cursor: nesw-resize; }
.hp-handle.e { right: -7px; top: calc(50% - 6px); cursor: ew-resize; }
.hp-handle.se { right: -7px; bottom: -7px; cursor: nwse-resize; }
.hp-handle.s { left: calc(50% - 6px); bottom: -7px; cursor: ns-resize; }
.hp-handle.sw { left: -7px; bottom: -7px; cursor: nesw-resize; }
.hp-handle.w { left: -7px; top: calc(50% - 6px); cursor: ew-resize; }

.hp-inspector { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.hp-inspector .hp-card { padding: 14px; }
.hp-instance-title { display: flex; align-items: center; gap: 9px; margin-bottom: 4px; }
.hp-instance-title ha-icon { color: var(--hp-accent); --mdc-icon-size: 22px; }
.hp-instance-title strong { font-size: 15px; }
.hp-hint { color: var(--hp-muted); font-size: 12px; }

.hp-field-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 10px; }
.hp-field { display: flex; flex-direction: column; gap: 4px; }
.hp-field label { color: var(--hp-muted); font-size: 11px; text-transform: uppercase; letter-spacing: .06em; }
.hp-field .hp-input { width: 100%; }

.hp-binding-row { display: grid; grid-template-columns: 88px minmax(0, 1fr); gap: 8px; align-items: center; margin-top: 8px; }
.hp-binding-label { font-size: 12px; color: var(--hp-secondary); overflow: hidden; text-overflow: ellipsis; }
.hp-binding-label small { display: block; color: var(--hp-muted); font-size: 10px; }
.hp-binding-row .hp-select { width: 100%; font-size: 12px; padding: 6px 8px; }

.hp-divider { height: 1px; background: var(--hp-line); margin: 12px 0; }
.hp-button-row { display: flex; gap: 6px; flex-wrap: wrap; }

.hp-banner {
  margin: 0 20px;
  padding: 10px 14px;
  border-radius: 10px;
  border: 1px solid var(--hp-line);
  background: var(--hp-raised);
  color: var(--hp-secondary);
  display: flex;
  gap: 10px;
  align-items: flex-start;
  font-size: 13px;
}
.hp-banner.error { border-color: var(--hp-danger); color: var(--hp-danger); background: rgba(224,122,106,.08); }
.hp-banner.warn { border-color: var(--hp-warning); color: var(--hp-warning); background: rgba(216,180,92,.07); }
.hp-banner.ok { border-color: var(--hp-accent); color: var(--hp-accent); background: rgba(136,166,137,.07); }
.hp-banner button { margin-left: auto; flex: none; }

.hp-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  padding: 10px 20px 18px;
  color: var(--hp-muted);
  font-size: 12px;
}
.hp-footer strong { color: var(--hp-secondary); font-weight: 500; }

.hp-zoom { display: inline-flex; align-items: center; gap: 7px; }
.hp-zoom input { width: 110px; accent-color: var(--hp-accent); }

.hp-empty {
  display: grid;
  place-items: center;
  min-height: 60vh;
  color: var(--hp-muted);
  text-align: center;
  gap: 10px;
}
.hp-empty h2 { color: var(--hp-text); margin: 0; font-weight: 500; }

.hp-screen-settings { display: flex; flex-direction: column; gap: 8px; }

/* Workspaces */
.hp-workspace-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--hp-line);
  border-radius: 12px;
  background: var(--hp-bg);
}
.hp-workspace-tab {
  appearance: none;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--hp-secondary);
  font: inherit;
  padding: 7px 14px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.hp-workspace-tab ha-icon { --mdc-icon-size: 18px; }
.hp-workspace-tab:hover { background: var(--hp-raised); color: var(--hp-text); }
.hp-workspace-tab.active {
  background: var(--hp-raised-strong);
  color: var(--hp-text);
  box-shadow: inset 0 0 0 1px var(--hp-accent);
}

.hp-editor-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 18px;
  padding: 12px 20px 0;
}
.hp-breadcrumb {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--hp-muted);
  font-size: 13px;
}
.hp-breadcrumb button {
  appearance: none;
  border: 0;
  background: transparent;
  color: var(--hp-accent-strong);
  font: inherit;
  padding: 2px 4px;
  border-radius: 6px;
  cursor: pointer;
}
.hp-breadcrumb button:hover { background: var(--hp-raised); }
.hp-breadcrumb strong { color: var(--hp-text); font-weight: 600; }
.hp-editor-context {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.hp-library {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 20px;
  flex: 1;
  min-width: 0;
}
.hp-library-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.hp-library-head.compact { align-items: center; padding: 0; }
.hp-library-head h2 { margin: 0 0 4px; font-size: 20px; font-weight: 600; }
.hp-library-head p { margin: 0; max-width: 62ch; }

.hp-filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.hp-filter-chip {
  appearance: none;
  border: 1px solid var(--hp-line);
  border-radius: 999px;
  background: transparent;
  color: var(--hp-secondary);
  font: inherit;
  font-size: 13px;
  padding: 6px 12px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.hp-filter-chip:hover { background: var(--hp-raised); color: var(--hp-text); }
.hp-filter-chip.active {
  background: var(--hp-raised-strong);
  border-color: var(--hp-accent);
  color: var(--hp-text);
}
.hp-filter-count {
  min-width: 18px;
  padding: 1px 5px;
  border-radius: 999px;
  background: rgba(255,255,255,.07);
  color: var(--hp-muted);
  font-size: 10px;
  text-align: center;
}
.hp-filter-chip.active .hp-filter-count { color: var(--hp-accent-strong); }

.hp-screen-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 12px;
}
.hp-screen-card {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--hp-line);
  border-radius: var(--hp-radius);
  background: var(--hp-panel);
  overflow: hidden;
  min-width: 0;
}
.hp-screen-card.archived { border-style: dashed; opacity: .92; }
.hp-screen-open {
  appearance: none;
  border: 0;
  background: transparent;
  color: var(--hp-text);
  font: inherit;
  text-align: left;
  padding: 14px 14px 10px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.hp-screen-open:hover { background: rgba(255,255,255,.025); }
.hp-screen-open:disabled { cursor: default; }
.hp-screen-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.hp-screen-card-head ha-icon {
  --mdc-icon-size: 20px;
  color: var(--hp-accent);
  flex: none;
}
.hp-screen-name {
  font-weight: 600;
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1 1 auto;
  min-width: 0;
}
.hp-screen-meta { color: var(--hp-muted); font-size: 12px; }
.hp-screen-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--hp-line);
  background: rgba(0,0,0,.08);
}
.hp-restore-select { flex: 1 1 100px; min-width: 0; font-size: 12px; padding: 5px 8px; }

.hp-scope-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid var(--hp-line);
  font-size: 10px;
  letter-spacing: .05em;
  text-transform: uppercase;
  white-space: nowrap;
  flex: none;
}
.hp-scope-badge.global { color: #b9d3f0; border-color: rgba(126,166,214,.55); }
.hp-scope-badge.local { color: var(--hp-accent-strong); border-color: rgba(136,166,137,.55); }
.hp-scope-badge.archived { color: var(--hp-warning); border-color: rgba(216,180,92,.55); }

.hp-screen-scope {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 2px 0 10px;
}

.hp-empty-library {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 120px;
}
.hp-empty-library ha-icon {
  --mdc-icon-size: 34px;
  color: var(--hp-accent);
  flex: none;
}
.hp-empty-library strong { display: block; margin-bottom: 4px; }
.hp-empty-library p { margin: 0; }

/* Displays */
.hp-display-workspace {
  display: grid;
  grid-template-columns: 250px minmax(0, 1fr);
  gap: 16px;
  padding: 20px;
  align-items: start;
  flex: 1;
  min-width: 0;
}
.hp-display-rail {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.hp-display-rail-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.hp-display-rail-item {
  appearance: none;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--hp-text);
  font: inherit;
  text-align: left;
  padding: 8px 10px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.hp-display-rail-item:hover { background: var(--hp-raised); }
.hp-display-rail-item.active {
  background: var(--hp-raised-strong);
  border-color: var(--hp-accent);
}
.hp-display-rail-name {
  display: flex;
  align-items: center;
  gap: 7px;
  font-weight: 500;
}
.hp-display-rail-meta { color: var(--hp-muted); font-size: 11px; padding-left: 15px; }
.hp-unassigned-badge {
  display: inline-flex;
  padding: 1px 7px;
  border: 1px solid rgba(216,180,92,.5);
  border-radius: 999px;
  color: var(--hp-warning);
  font-size: 10px;
  letter-spacing: .04em;
  text-transform: uppercase;
}
.hp-display-detail {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.hp-detail-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.hp-detail-head h2 { margin: 0 0 4px; font-size: 20px; }
.hp-detail-head p { margin: 0; }
.hp-field-grid.two { grid-template-columns: 1fr 1fr; margin-top: 0; }
.hp-carousel-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.hp-carousel-head h3 { margin: 0 0 4px; }
.hp-carousel-list { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; }
.hp-carousel-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: rgba(255,255,255,.02);
}
.hp-carousel-name {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}
.hp-carousel-actions { display: inline-flex; align-items: center; gap: 4px; flex: none; }
.hp-carousel-actions .hp-button { padding: 4px 7px; }
.hp-banner.inline { margin: 8px 0 0; }

/* Relay controls */
.hp-control-source { display: flex; flex-direction: column; gap: 4px; }
.hp-radio-row {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--hp-secondary);
  font-size: 13px;
  cursor: pointer;
}
.hp-radio-row input { accent-color: var(--hp-accent); }
.hp-relay-picker { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.hp-relay-option {
  appearance: none;
  border: 1px solid var(--hp-line);
  border-radius: 10px;
  background: var(--hp-raised);
  color: var(--hp-text);
  font: inherit;
  text-align: left;
  padding: 8px 9px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.hp-relay-option small {
  color: var(--hp-muted);
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-relay-option:hover { border-color: var(--hp-accent); }
.hp-relay-option.active {
  border-color: var(--hp-accent);
  background: var(--hp-raised-strong);
  box-shadow: inset 0 0 0 1px rgba(136,166,137,.35);
}
.hp-tab.archived { opacity: .6; border-style: dotted; }

@media (max-width: 1180px) {
  .hp-display-workspace { grid-template-columns: 210px minmax(0, 1fr); }
}

@media (max-width: 900px) {
  .hp-display-workspace { grid-template-columns: minmax(0, 1fr); }
  .hp-field-grid.two { grid-template-columns: minmax(0, 1fr); }
}

@media (max-width: 1180px) {
  .hp-workspace { grid-template-columns: 190px minmax(0, 1fr); }
  .hp-inspector { grid-column: 1 / -1; display: grid; grid-template-columns: 1fr 1fr; }
}

@media (max-width: 860px) {
  .hp-workspace { grid-template-columns: minmax(0, 1fr); padding: 12px; }
  .hp-inspector { grid-template-columns: minmax(0, 1fr); }
  .hp-canvas-wrap { padding: 12px; }
}
`;
