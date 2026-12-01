import { useMemo, useState } from "react";

import { componentMap, sizeOf } from "../model";
import type {
  ChromeConfig,
  ChromeSlot,
  ComponentInfo,
  Registry,
} from "../types";

interface PaletteProps {
  registry: Registry;
  chrome: ChromeConfig;
  selectedChrome: ChromeSlot | null;
  onChromeChange: (chrome: ChromeConfig) => void;
  onSelectChrome: (slot: ChromeSlot | null) => void;
  onAdd: (name: string) => void;
  onPreset: () => void;
  disabled: boolean;
}

export function Palette({
  registry,
  chrome,
  selectedChrome,
  onChromeChange,
  onSelectChrome,
  onAdd,
  onPreset,
  disabled,
}: PaletteProps) {
  const [query, setQuery] = useState("");
  const components = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return registry.components
      .filter(
        (component) =>
          component.placeable &&
          !component.pinned &&
          (!needle ||
            component.name.includes(needle) ||
            component.icon.toLowerCase().includes(needle)),
      )
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [registry, query]);
  const hasPreset = useMemo(
    () =>
      ["main_light_card", "heating_card", "blinds_card"].some((name) => {
        const component = componentMap(registry).get(name);
        return component?.placeable && !component.pinned;
      }),
    [registry],
  );

  return (
    <aside className="hp-sidebar">
      <div className="hp-card">
        <h3>
          Components
          <span className="hp-count">{components.length}</span>
        </h3>
        <input
          className="hp-input hp-search"
          type="search"
          placeholder="Filter components"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          aria-label="Filter components"
        />
        <div className="hp-palette">
          {components.length === 0 ? (
            <div className="hp-hint">No matching components.</div>
          ) : (
            components.map((component) => (
              <PaletteItem
                key={component.name}
                component={component}
                disabled={disabled}
                onAdd={onAdd}
              />
            ))
          )}
        </div>
      </div>
      <div className="hp-card">
        <h3>Chrome</h3>
        <div
          className={`hp-chrome-row ${
            selectedChrome === "header" ? "selected" : ""
          }`}
        >
          <label>
            <input
              type="checkbox"
              checked={chrome.header.enabled}
              disabled={disabled}
              onChange={(event) =>
                onChromeChange({
                  ...chrome,
                  header: { ...chrome.header, enabled: event.target.checked },
                })
              }
            />
            Header
          </label>
          <button
            className="hp-button small ghost"
            onClick={() => onSelectChrome("header")}
            disabled={disabled || !chrome.header.enabled}
          >
            Edit
          </button>
        </div>
        <div
          className={`hp-chrome-row ${
            selectedChrome === "footer" ? "selected" : ""
          }`}
        >
          <label>
            <input
              type="checkbox"
              checked={chrome.footer.enabled}
              disabled={disabled}
              onChange={(event) =>
                onChromeChange({
                  ...chrome,
                  footer: { ...chrome.footer, enabled: event.target.checked },
                })
              }
            />
            Footer
          </label>
          <button
            className="hp-button small ghost"
            onClick={() => onSelectChrome("footer")}
            disabled={disabled || !chrome.footer.enabled}
          >
            Edit
          </button>
        </div>
        <div className="hp-hint" style={{ marginTop: 8 }}>
          Shared by every screen. Use Screen settings to remove the chrome from
          one screen.
        </div>
      </div>
      {hasPreset ? (
        <div className="hp-card">
          <h3>Preset</h3>
          <button className="hp-button small" onClick={onPreset} disabled={disabled}>
            Add home cards
          </button>
          <div className="hp-hint" style={{ marginTop: 8 }}>
            Drops the light, heating, and blinds cards at their default
            positions with their default bindings.
          </div>
        </div>
      ) : null}
      <div className="hp-card">
        <h3>Tips</h3>
        <div className="hp-hint">
          Drag a component onto the canvas to place it. Drag card edges to
          resize, double-click to duplicate, and use arrow keys to nudge.
        </div>
      </div>
    </aside>
  );
}

function PaletteItem({
  component,
  disabled,
  onAdd,
}: {
  component: ComponentInfo;
  disabled: boolean;
  onAdd: (name: string) => void;
}) {
  const size = sizeOf(component);
  return (
    <button
      className="hp-palette-item"
      type="button"
      disabled={disabled}
      draggable={!disabled}
      onDragStart={(event) => {
        event.dataTransfer.setData(
          "application/x-habi-component",
          component.name,
        );
        event.dataTransfer.setData("text/plain", component.name);
        event.dataTransfer.effectAllowed = "copy";
      }}
      onClick={() => onAdd(component.name)}
      title={`Add ${component.name}`}
    >
      <ha-icon icon={component.icon} />
      <span>
        <span className="hp-palette-name">{component.name}</span>
        <span className="hp-palette-size">
          {size.w} × {size.h}
        </span>
      </span>
    </button>
  );
}
