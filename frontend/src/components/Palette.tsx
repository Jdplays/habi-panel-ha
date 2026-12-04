import { useMemo, useState } from "react";

import { componentMap, sizeOf } from "../model";
import type {
  ChromeConfig,
  ChromeSlot,
  ComponentInfo,
  DisplayConfig,
  Registry,
} from "../types";

interface PaletteProps {
  registry: Registry;
  chrome: ChromeConfig;
  display: DisplayConfig | null;
  selectedChrome: ChromeSlot | null;
  onChromeChange: (chrome: ChromeConfig) => void;
  onSelectChrome: (slot: ChromeSlot | null) => void;
  onAdd: (name: string) => void;
  onPreset: () => void;
  disabled: boolean;
  readOnly?: boolean;
}

export function Palette({
  registry,
  chrome,
  display,
  selectedChrome,
  onChromeChange,
  onSelectChrome,
  onAdd,
  onPreset,
  disabled,
  readOnly = false,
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
                disabled={disabled || readOnly}
                onAdd={onAdd}
              />
            ))
          )}
        </div>
      </div>
      <div className="hp-card">
        <h3>Chrome &amp; display</h3>
        <div
          className={`hp-chrome-row ${
            selectedChrome === "header" ? "selected" : ""
          }`}
        >
          <label>
            <input
              type="checkbox"
              checked={chrome.header.enabled}
              disabled={disabled || readOnly || !display}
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
            disabled={
              disabled || readOnly || !display || !chrome.header.enabled
            }
          >
            Edit
          </button>
        </div>
        <div className="hp-hint" style={{ marginTop: 8 }}>
          {display
            ? `${display.name}: ${display.order.length} carousel screen${
                display.order.length === 1 ? "" : "s"
              }, home ${display.home || "unset"}. Edit composition in the Displays workspace.`
            : "Open this screen from a display to edit that display's header and chrome."}
        </div>
      </div>
      {hasPreset ? (
        <div className="hp-card">
          <h3>Preset</h3>
          <button
            className="hp-button small"
            onClick={onPreset}
            disabled={disabled || readOnly}
          >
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
