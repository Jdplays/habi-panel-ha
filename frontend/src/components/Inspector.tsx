import { useEffect, useMemo, useRef, useState } from "react";

import {
  CARD_CONTROL_DOMAINS,
  CARD_ENTITY_DOMAINS,
  CARD_TITLES,
  CHROME_HEADER_WIDGETS,
  componentMap,
  componentSupportsEntity,
  entityDomain,
  maxLibraryScreens,
  navTargetAllowed,
  sanitizeScreenId,
} from "../model";
import type {
  BindingType,
  CardAction,
  ChromeConfig,
  ChromeSlot,
  ComponentInfo,
  DisplayConfig,
  DraftInstance,
  DraftScreen,
  EntityInfo,
  Rect,
  Registry,
  ScreenChrome,
} from "../types";
import { ScopeBadge } from "./Badges";

interface InspectorProps {
  registry: Registry;
  screen: DraftScreen | null;
  instance: DraftInstance | null;
  component: ComponentInfo | null;
  chrome: ChromeConfig;
  display: DisplayConfig | null;
  selectedChrome: ChromeSlot | null;
  screens: DraftScreen[];
  displays: Record<string, DisplayConfig>;
  entities: EntityInfo[];
  panelAreaId: string | null;
  overlaps: boolean;
  usageDisplayIds: string[];
  relayEntities: Array<string | null>;
  onUpdate: (key: string, rect: Rect) => void;
  onCardChange: (key: string, patch: Partial<DraftInstance>) => void;
  onBinding: (key: string, slot: string, subject: string | null) => void;
  onChromeChange: (chrome: ChromeConfig) => void;
  onScreenChromeChange: (key: string, patch: ScreenChrome) => void;
  onSelectChrome: (slot: ChromeSlot | null) => void;
  onDelete: (key: string) => void;
  onDuplicate: (key: string) => void;
  onRenameScreen: (key: string, id: string) => void;
  onDuplicateScreen: (key: string) => void;
  onDeleteScreen: (key: string) => void;
  onPromoteScreen: (key: string) => void;
  onRestoreScreen: (key: string, displayId: string) => void;
  onPreset: () => void;
}

function subjectsFor(
  registry: Registry,
  type: BindingType,
): Array<{ name: string; type: BindingType }> {
  return registry.subjects
    .filter((subject) => subject.type === type)
    .sort((a, b) => a.name.localeCompare(b.name));
}

export function Inspector({
  registry,
  screen,
  instance,
  component,
  chrome,
  display,
  selectedChrome,
  screens,
  displays,
  entities,
  panelAreaId,
  overlaps,
  usageDisplayIds,
  relayEntities,
  onUpdate,
  onCardChange,
  onBinding,
  onChromeChange,
  onScreenChromeChange,
  onSelectChrome,
  onDelete,
  onDuplicate,
  onRenameScreen,
  onDuplicateScreen,
  onDeleteScreen,
  onPromoteScreen,
  onRestoreScreen,
  onPreset,
}: InspectorProps) {
  if (!screen) {
    return null;
  }

  if (screen.archived) {
    return (
      <aside className="hp-inspector">
        <ArchivedScreenSettings
          screen={screen}
          displays={displays}
          onPromote={() => onPromoteScreen(screen.key)}
          onRestore={(displayId) => onRestoreScreen(screen.key, displayId)}
          onDuplicate={() => onDuplicateScreen(screen.key)}
          onDelete={() => onDeleteScreen(screen.key)}
        />
      </aside>
    );
  }

  if (selectedChrome === "header") {
    return (
      <aside className="hp-inspector">
        <ChromeSettings
          chrome={chrome}
          registry={registry}
          entities={entities}
          onChromeChange={onChromeChange}
        />
        <ScreenChromeSettings
          chrome={chrome}
          screen={screen}
          onScreenChromeChange={onScreenChromeChange}
        />
        <button
          className="hp-button small ghost"
          onClick={() => onSelectChrome(null)}
        >
          Done editing header
        </button>
      </aside>
    );
  }

  if (!instance || !component) {
    return (
      <aside className="hp-inspector">
        <div className="hp-card">
          <h3>Screen</h3>
          <div className="hp-screen-scope">
            <ScopeBadge
              screen={screen}
              displayName={
                screen.owner_display_id
                  ? (displays[screen.owner_display_id]?.name ??
                    screen.owner_display_id)
                  : undefined
              }
            />
            <span className="hp-hint">
              {screen.scope === "global"
                ? usageDisplayIds.length > 0
                  ? `Used by ${usageDisplayIds.length} display${
                      usageDisplayIds.length === 1 ? "" : "s"
                    }: ${usageDisplayIds
                      .map((id) => displays[id]?.name ?? id)
                      .join(", ")}`
                  : "Not used by any display."
                : `Local to ${
                    displays[screen.owner_display_id ?? ""]?.name ??
                    screen.owner_display_id ??
                    "an unknown display"
                  }.`}
            </span>
          </div>
          <div className="hp-screen-settings">
            <div className="hp-field">
              <label htmlFor="hp-screen-id">Screen id</label>
              <input
                id="hp-screen-id"
                className="hp-input"
                value={screen.id}
                maxLength={32}
                onChange={(event) =>
                  onRenameScreen(screen.key, sanitizeScreenId(event.target.value))
                }
              />
            </div>
            <div className="hp-hint">
              The panel uses this id to remember the active screen. Lowercase
              letters, digits and underscores only.
            </div>
            <div className="hp-divider" />
            <div className="hp-button-row">
              <button
                className="hp-button small"
                onClick={() => onDuplicateScreen(screen.key)}
                disabled={screens.length >= maxLibraryScreens(registry)}
              >
                Duplicate screen
              </button>
              <button
                className="hp-button small danger"
                onClick={() => onDeleteScreen(screen.key)}
                disabled={screens.length <= 1}
              >
                Delete screen
              </button>
            </div>
          </div>
        </div>
        <ScreenChromeSettings
          chrome={chrome}
          screen={screen}
          onScreenChromeChange={onScreenChromeChange}
        />
        <div className="hp-card">
          <h3>Getting started</h3>
          <p className="hp-hint" style={{ marginTop: 0 }}>
            Select a card on the canvas to edit its position, size, and
            bindings. Select the header to edit the display's chrome. Open the
            screen from Displays to change its carousel, timeout, and panel.
          </p>
          <button className="hp-button small" onClick={onPreset}>
            Add home preset
          </button>
        </div>
      </aside>
    );
  }

  const rect: Rect = {
    x: instance.x ?? 0,
    y: instance.y ?? 0,
    w: instance.w ?? 0,
    h: instance.h ?? 0,
  };
  const min = component.min_size;
  const max = component.max_size;
  const supportsEntity = componentSupportsEntity(component.name);
  const entityDomains = CARD_ENTITY_DOMAINS[component.name] ?? [];
  const entity = instance.entity
    ? entities.find((item) => item.entity_id === instance.entity)
    : undefined;
  const entityOptions = entities.filter((item) => {
    if (!entityDomains.includes(item.domain)) {
      return false;
    }
    if (component.name === "heating_card" && item.domain === "sensor") {
      if (item.device_class === "temperature") {
        return true;
      }
      if (item.unit && (item.unit.includes("°") || /^[CF]$/.test(item.unit))) {
        return true;
      }
      return (
        !item.device_class &&
        !item.unit &&
        /heat|temp|thermo/i.test(`${item.entity_id} ${item.name}`)
      );
    }
    return true;
  });
  const climateOptions = entities.filter((item) => item.domain === "climate");
  const domain = entityDomain(instance.entity);
  const controlDomain =
    entityDomain(instance.popup_entity) ?? domain;
  const isRelay = instance.relay === 1 || instance.relay === 2;
  const isLightCard = component.name === "main_light_card";
  const canControl = Boolean(
    isRelay || (domain && CARD_CONTROL_DOMAINS.has(domain)),
  );
  const relayEntityId = isRelay
    ? (relayEntities[(instance.relay as number) - 1] ?? null)
    : null;
  const displayHasPanel = Boolean(display?.panel_entry_id);
  const navigateOptions = screens.filter(
    (item) =>
      item.id !== screen.id &&
      !item.archived &&
      navTargetAllowed(screen, item),
  );
  const action = instance.action ?? "none";
  const subtitleMode =
    instance.subtitle === undefined
      ? "auto"
      : instance.subtitle === ""
        ? "hidden"
        : "custom";
  const autoSubtitle =
    entity?.area_id && entity.area_id !== panelAreaId
      ? (entity.area_name ?? "")
      : "";

  const setEntity = (entityId: string) => {
    const nextDomain = entityDomain(entityId);
    const controllable = Boolean(
      nextDomain && CARD_CONTROL_DOMAINS.has(nextDomain),
    );
    const currentAction = instance.action ?? "none";
    const keepPopup =
      currentAction === "popup" && component?.name === "heating_card";
    const keepAction =
      currentAction === "navigate" ||
      currentAction === "none" ||
      controllable ||
      keepPopup;
    onCardChange(instance.key, {
      entity: entityId || undefined,
      relay: undefined,
      action: keepAction ? currentAction : "none",
      action_target: keepAction ? instance.action_target : undefined,
      popup: keepAction ? instance.popup : undefined,
      popup_entity: keepAction ? instance.popup_entity : undefined,
    });
  };

  const setRelay = (relay: 1 | 2) => {
    onCardChange(instance.key, {
      relay,
      entity: undefined,
    });
  };

  const commit = (field: keyof Rect, raw: string) => {
    const value = Number.parseInt(raw, 10);
    if (Number.isNaN(value)) {
      return;
    }
    const next = { ...rect, [field]: value };
    if (field === "x") {
      next.x = Math.max(0, Math.min(value, registry.limits.panel_width - next.w));
    }
    if (field === "y") {
      next.y = Math.max(0, Math.min(value, registry.limits.panel_height - next.h));
    }
    if (field === "w") {
      next.w = Math.max(
        min?.[0] ?? 64,
        Math.min(value, max?.[0] ?? registry.limits.panel_width),
      );
      next.x = Math.min(next.x, registry.limits.panel_width - next.w);
    }
    if (field === "h") {
      next.h = Math.max(
        min?.[1] ?? 64,
        Math.min(value, max?.[1] ?? registry.limits.panel_height),
      );
      next.y = Math.min(next.y, registry.limits.panel_height - next.h);
    }
    onUpdate(instance.key, next);
  };

  return (
    <aside className="hp-inspector">
      <div className="hp-card">
        <div className="hp-instance-title">
          <ha-icon icon={component.icon} />
          <div>
            <strong>{component.name}</strong>
            <div className="hp-hint">{component.factory}</div>
          </div>
        </div>
        {overlaps ? (
          <div className="hp-banner warn" style={{ margin: 0 }}>
            This card overlaps another card.
          </div>
        ) : null}

        {supportsEntity ? (
          <>
            <div className="hp-divider" />
            <h3 style={{ marginTop: 0 }}>Card content</h3>
            {isLightCard ? (
              <div className="hp-field">
                <label>Control source</label>
                <div className="hp-control-source">
                  <label className="hp-radio-row">
                    <input
                      type="radio"
                      name={`hp-control-${instance.key}`}
                      checked={!isRelay}
                      onChange={() =>
                        onCardChange(instance.key, { relay: undefined })
                      }
                    />
                    Home Assistant entity
                  </label>
                  <label className="hp-radio-row">
                    <input
                      type="radio"
                      name={`hp-control-${instance.key}`}
                      checked={isRelay}
                      onChange={() => setRelay(instance.relay ?? 1)}
                    />
                    Built-in relay
                  </label>
                </div>
              </div>
            ) : null}
            {isRelay ? (
              <div className="hp-field" style={{ marginTop: 8 }}>
                <label>Built-in relay</label>
                <div className="hp-relay-picker">
                  {([1, 2] as const).map((index) => {
                    const resolved = relayEntities[index - 1];
                    return (
                      <button
                        type="button"
                        key={index}
                        className={`hp-relay-option ${
                          instance.relay === index ? "active" : ""
                        }`}
                        onClick={() => setRelay(index)}
                      >
                        <span>Relay {index}</span>
                        <small>
                          {resolved
                            ? resolved
                            : displayHasPanel
                              ? "Not exposed by this panel"
                              : "Panel not assigned"}
                        </small>
                      </button>
                    );
                  })}
                </div>
                <div className="hp-hint">
                  {relayEntityId
                    ? `Resolves to ${relayEntityId} from the assigned panel.`
                    : displayHasPanel
                      ? "The assigned panel does not expose this relay entity yet."
                      : display
                        ? "This display has no panel. Publishing with a built-in relay is blocked until one is assigned."
                        : "The relay is resolved from the assigned panel when a display is published."}
                </div>
              </div>
            ) : (
              <div className="hp-field" style={{ marginTop: 8 }}>
                <label htmlFor="hp-card-entity">Entity</label>
                <EntityPicker
                  entities={entityOptions}
                  value={instance.entity}
                  onChange={setEntity}
                  allowEmpty
                  emptyLabel="No entity (demo bindings)"
                  placeholder="Unavailable — search to set"
                  ariaLabel="Card entity"
                />
                {entity ? (
                  <div className="hp-hint">
                    {entity.state}
                    {entity.area_name ? ` · ${entity.area_name}` : ""}
                  </div>
                ) : (
                  <div className="hp-hint">
                    No entity selected — the card preview uses demo values.
                  </div>
                )}
              </div>
            )}
            <div className="hp-field" style={{ marginTop: 8 }}>
              <label htmlFor="hp-card-title">Title</label>
              <input
                id="hp-card-title"
                className="hp-input"
                maxLength={48}
                placeholder={
                  entity?.name ??
                  (isRelay
                    ? `Relay ${instance.relay ?? 1}`
                    : (CARD_TITLES[component.name] ?? ""))
                }
                value={instance.title ?? ""}
                onChange={(event) =>
                  onCardChange(instance.key, { title: event.target.value })
                }
              />
            </div>
            <div className="hp-field" style={{ marginTop: 8 }}>
              <label htmlFor="hp-card-subtitle">Subtitle</label>
              <select
                id="hp-card-subtitle"
                className="hp-select"
                value={subtitleMode}
                onChange={(event) => {
                  const mode = event.target.value;
                  if (mode === "auto") {
                    onCardChange(instance.key, { subtitle: undefined });
                  } else if (mode === "hidden") {
                    onCardChange(instance.key, { subtitle: "" });
                  } else {
                    onCardChange(instance.key, {
                      subtitle:
                        instance.subtitle ||
                        autoSubtitle ||
                        entity?.area_name ||
                        "",
                    });
                  }
                }}
              >
                <option value="auto">Auto room name</option>
                <option value="hidden">Hidden</option>
                <option value="custom">Custom</option>
              </select>
              {subtitleMode === "custom" ? (
                <input
                  className="hp-input"
                  style={{ marginTop: 6 }}
                  maxLength={48}
                  value={instance.subtitle ?? ""}
                  onChange={(event) =>
                    onCardChange(instance.key, { subtitle: event.target.value })
                  }
                />
              ) : (
                <div className="hp-hint">
                  {subtitleMode === "hidden"
                    ? "No subtitle"
                    : autoSubtitle
                      ? `Shows “${autoSubtitle}”`
                      : entity
                        ? "Same room as the panel — hidden"
                        : "Choose an entity to use its room"}
                </div>
              )}
            </div>
            <div className="hp-field" style={{ marginTop: 8 }}>
              <label htmlFor="hp-card-action">Tap action</label>
              <select
                id="hp-card-action"
                className="hp-select"
                value={action}
                onChange={(event) => {
                  const next = event.target.value as CardAction;
                  onCardChange(instance.key, {
                    action: next,
                    action_target:
                      next === "navigate"
                        ? (instance.action_target ?? navigateOptions[0]?.id)
                        : undefined,
                    popup:
                      next === "popup"
                        ? (instance.popup ?? "heating")
                        : undefined,
                    popup_entity:
                      next === "popup" ? instance.popup_entity : undefined,
                  });
                }}
              >
                <option value="none">None</option>
                <option value="toggle" disabled={!canControl}>
                  Toggle entity
                </option>
                <option value="turn_on" disabled={!canControl}>
                  Turn entity on
                </option>
                <option value="turn_off" disabled={!canControl}>
                  Turn entity off
                </option>
                <option value="navigate">Navigate to screen</option>
                <option
                  value="popup"
                  disabled={component.name !== "heating_card"}
                >
                  Open heating controls
                </option>
              </select>
            </div>
            {action === "popup" ? (
              <>
                <div className="hp-field" style={{ marginTop: 8 }}>
                  <label htmlFor="hp-card-popup">Popup</label>
                  <select
                    id="hp-card-popup"
                    className="hp-select"
                    value={instance.popup ?? "heating"}
                    onChange={(event) =>
                      onCardChange(instance.key, {
                        popup: event.target.value,
                      })
                    }
                  >
                    <option value="heating">Heating controls</option>
                  </select>
                </div>
                <div className="hp-field" style={{ marginTop: 8 }}>
                  <label htmlFor="hp-card-popup-entity">Control entity</label>
                  <EntityPicker
                    entities={climateOptions}
                    value={instance.popup_entity}
                    onChange={(entityId) =>
                      onCardChange(instance.key, {
                        popup_entity: entityId || undefined,
                      })
                    }
                    allowEmpty
                    emptyLabel={
                      domain === "climate"
                        ? "Use the card entity"
                        : "Choose a climate entity"
                    }
                    placeholder={
                      domain === "climate"
                        ? "Use the card entity"
                        : "Unavailable — preview only"
                    }
                    ariaLabel="Popup control entity"
                  />
                  <div className="hp-hint">
                    {controlDomain === "climate"
                      ? "The card shows live values; the popup sends temperature and power changes to this climate entity."
                      : "Preview only — choose a climate control entity to enable temperature and power changes."}
                  </div>
                </div>
              </>
            ) : null}
            {action === "navigate" ? (
              <div className="hp-field" style={{ marginTop: 8 }}>
                <label htmlFor="hp-card-target">Target screen</label>
                <select
                  id="hp-card-target"
                  className="hp-select"
                  value={instance.action_target ?? ""}
                  onChange={(event) =>
                    onCardChange(instance.key, {
                      action_target: event.target.value,
                    })
                  }
                >
                  <option value="">Choose a screen…</option>
                  {navigateOptions.map((item) => (
                    <option value={item.id} key={item.key}>
                      {item.id}
                    </option>
                  ))}
                </select>
                <div className="hp-hint">
                  {screen.scope === "global"
                    ? "A global screen can only navigate to other global screens."
                    : `A local screen can navigate to global screens and ${
                        screen.owner_display_id
                          ? (displays[screen.owner_display_id]?.name ??
                            screen.owner_display_id)
                          : (display?.name ?? "this display's")
                      } local screens.`}
                </div>
                {navigateOptions.length === 0 ? (
                  <div className="hp-hint">
                    No valid target screens yet.
                  </div>
                ) : null}
              </div>
            ) : null}
            <div className="hp-hint" style={{ marginTop: 8 }}>
              Home Assistant sends this card's live values and runs its tap
              action. Bindings are ignored while an entity or built-in relay is
              set.
            </div>
          </>
        ) : null}

        <div className="hp-field-grid">
          {(["x", "y", "w", "h"] as Array<keyof Rect>).map((field) => (
            <div className="hp-field" key={field}>
              <label htmlFor={`hp-${field}`}>{field.toUpperCase()}</label>
              <input
                id={`hp-${field}`}
                className="hp-input"
                type="number"
                step={1}
                value={rect[field]}
                min={field === "w" ? min?.[0] : 0}
                max={
                  field === "w"
                    ? max?.[0] ?? registry.limits.panel_width
                    : registry.limits.panel_width
                }
                onChange={(event) => commit(field, event.target.value)}
              />
            </div>
          ))}
        </div>
        <div className="hp-hint" style={{ marginTop: 8 }}>
          {min && max
            ? `Allowed size ${min[0]}×${min[1]} to ${max[0]}×${max[1]}.`
            : "This component declares no size range."}{" "}
          Moves snap to 8 px.
        </div>
        <div className="hp-divider" />
        <div className="hp-button-row">
          <button
            className="hp-button small"
            onClick={() => onDuplicate(instance.key)}
          >
            Duplicate
          </button>
          <button
            className="hp-button small danger"
            onClick={() => onDelete(instance.key)}
          >
            Delete
          </button>
        </div>
      </div>

      {instance.entity || isRelay ? null : (
        <div className="hp-card">
          <h3>Bindings</h3>
          {component.bindings.length === 0 ? (
            <p className="hp-hint" style={{ margin: 0 }}>
              This component declares no slots. Its behaviour is fixed.
            </p>
          ) : (
            component.bindings.map((slot) => {
              const selected = instance.bindings?.[slot.slot] ?? "";
              const options = subjectsFor(registry, slot.type);
              return (
                <div className="hp-binding-row" key={slot.slot}>
                  <div className="hp-binding-label">
                    {slot.slot}
                    <small>{slot.type}</small>
                  </div>
                  <select
                    className="hp-select"
                    value={selected}
                    onChange={(event) =>
                      onBinding(
                        instance.key,
                        slot.slot,
                        event.target.value || null,
                      )
                    }
                  >
                    <option value="">Unbound</option>
                    {options.map((subject) => (
                      <option value={subject.name} key={subject.name}>
                        {subject.name}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })
          )}
          <div className="hp-hint" style={{ marginTop: 10 }}>
            Subjects come from the panel firmware's data model. A document can
            rewire a slot but cannot invent one.
          </div>
        </div>
      )}
    </aside>
  );
}

function EntityPicker({
  entities,
  value,
  onChange,
  placeholder,
  allowEmpty = false,
  emptyLabel = "None",
  ariaLabel,
}: {
  entities: EntityInfo[];
  value?: string;
  onChange: (entityId: string) => void;
  placeholder: string;
  allowEmpty?: boolean;
  emptyLabel?: string;
  ariaLabel: string;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const selected = entities.find((entity) => entity.entity_id === value);
  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return entities
      .filter(
        (entity) =>
          !needle ||
          entity.name.toLowerCase().includes(needle) ||
          entity.entity_id.includes(needle) ||
          (entity.area_name ?? "").toLowerCase().includes(needle),
      )
      .slice(0, 80);
  }, [entities, query]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const close = (event: PointerEvent) => {
      const path = event.composedPath();
      if (box.current && !path.includes(box.current)) {
        setOpen(false);
      }
    };
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [open]);

  const display = open
    ? query
    : selected
      ? `${selected.name} (${selected.entity_id})`
      : "";

  return (
    <div className="hp-entity-picker" ref={box}>
      <input
        className="hp-input"
        aria-label={ariaLabel}
        placeholder={placeholder}
        value={display}
        onPointerDown={() => {
          setQuery("");
          setOpen(true);
        }}
        onFocus={() => {
          setQuery("");
          setOpen(true);
        }}
        onBlur={() => setOpen(false)}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
        }}
      />
      {open ? (
        <div className="hp-entity-menu" role="listbox">
          {allowEmpty ? (
            <button
              type="button"
              className={`hp-entity-option ${value ? "" : "selected"}`}
              onPointerDown={(event) => {
                event.preventDefault();
                event.stopPropagation();
                onChange("");
                setOpen(false);
              }}
            >
              <span className="hp-entity-name">{emptyLabel}</span>
            </button>
          ) : null}
          {matches.length === 0 ? (
            <div className="hp-hint" style={{ padding: "8px 10px" }}>
              No matches
            </div>
          ) : (
            matches.map((entity) => (
              <button
                type="button"
                className={`hp-entity-option ${
                  entity.entity_id === value ? "selected" : ""
                }`}
                key={entity.entity_id}
                onPointerDown={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  onChange(entity.entity_id);
                  setOpen(false);
                }}
              >
                <span className="hp-entity-name">{entity.name}</span>
                <span className="hp-entity-id">{entity.entity_id}</span>
                <span className="hp-entity-meta">
                  {entity.area_name ? `${entity.area_name} · ` : ""}
                  {entity.state}
                </span>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}

export function ChromeSettings({
  chrome,
  registry,
  entities,
  onChromeChange,
}: {
  chrome: ChromeConfig;
  registry: Registry;
  entities: EntityInfo[];
  onChromeChange: (chrome: ChromeConfig) => void;
}) {
  const weatherOptions = entities.filter(
    (entity) => entity.domain === "weather",
  );
  const temperatureOptions = entities.filter(
    (entity) =>
      entity.domain === "sensor" &&
      (entity.device_class === "temperature" ||
        Boolean(entity.unit?.includes("°")) ||
        /^[CF]$/.test(entity.unit ?? "")),
  );
  const setHeader = (
    key: "weather_entity" | "indoor_entity" | "outdoor_entity",
    value: string,
  ) =>
    onChromeChange({
      ...chrome,
      header: {
        ...chrome.header,
        [key]: value || undefined,
      },
    });
  return (
      <div className="hp-card">
        <div className="hp-instance-title">
          <ha-icon icon="mdi:page-layout-header" />
          <div>
            <strong>Header</strong>
            <div className="hp-hint">Shared by this display's screens</div>
          </div>
        </div>
        <label className="hp-check">
          <input
            type="checkbox"
            checked={chrome.header.enabled}
            onChange={(event) =>
              onChromeChange({
                ...chrome,
                header: { ...chrome.header, enabled: event.target.checked },
              })
            }
          />
          Show the header
        </label>
        <div className="hp-field" style={{ marginTop: 10 }}>
          <label htmlFor="hp-chrome-title">Title</label>
          <input
            id="hp-chrome-title"
            className="hp-input"
            maxLength={registry.limits.max_chrome_title}
            placeholder="Room name"
            value={chrome.header.title}
            onChange={(event) =>
              onChromeChange({
                ...chrome,
                header: { ...chrome.header, title: event.target.value },
              })
            }
          />
          <div className="hp-hint">
            Leave blank to use the panel device's room name.
          </div>
        </div>
        <div className="hp-divider" />
        <h3 style={{ marginTop: 0 }}>Widgets</h3>
        <div className="hp-widget-grid">
          {CHROME_HEADER_WIDGETS.map((widget) => (
            <label className="hp-check" key={widget.id}>
              <input
                type="checkbox"
                checked={chrome.header.widgets[widget.id]}
                onChange={(event) =>
                  onChromeChange({
                    ...chrome,
                    header: {
                      ...chrome.header,
                      widgets: {
                        ...chrome.header.widgets,
                        [widget.id]: event.target.checked,
                      },
                    },
                  })
                }
              />
              {widget.label}
            </label>
          ))}
        </div>
        <div className="hp-divider" />
        <h3 style={{ marginTop: 0 }}>Live data</h3>
        <div className="hp-field">
          <label htmlFor="hp-header-weather">Weather entity</label>
          <EntityPicker
            entities={weatherOptions}
            value={chrome.header.weather_entity}
            onChange={(entityId) => setHeader("weather_entity", entityId)}
            allowEmpty
            emptyLabel="Auto — first weather entity"
            placeholder="Auto"
            ariaLabel="Header weather entity"
          />
        </div>
        <div className="hp-field" style={{ marginTop: 8 }}>
          <label htmlFor="hp-header-indoor">Indoor temperature</label>
          <EntityPicker
            entities={temperatureOptions}
            value={chrome.header.indoor_entity}
            onChange={(entityId) => setHeader("indoor_entity", entityId)}
            allowEmpty
            emptyLabel="Auto — panel room sensor"
            placeholder="Auto"
            ariaLabel="Header indoor temperature entity"
          />
        </div>
        <div className="hp-field" style={{ marginTop: 8 }}>
          <label htmlFor="hp-header-outdoor">Outdoor temperature</label>
          <EntityPicker
            entities={temperatureOptions}
            value={chrome.header.outdoor_entity}
            onChange={(entityId) => setHeader("outdoor_entity", entityId)}
            allowEmpty
            emptyLabel="Auto — weather entity"
            placeholder="Auto"
            ariaLabel="Header outdoor temperature entity"
          />
        </div>
        <div className="hp-hint">
          Date and time come from Home Assistant. Leave a picker on Auto to
          detect the entity.
        </div>
      </div>
  );
}

function ArchivedScreenSettings({
  screen,
  displays,
  onPromote,
  onRestore,
  onDuplicate,
  onDelete,
}: {
  screen: DraftScreen;
  displays: Record<string, DisplayConfig>;
  onPromote: () => void;
  onRestore: (displayId: string) => void;
  onDuplicate: () => void;
  onDelete: () => void;
}) {
  const displayList = useMemo(
    () =>
      Object.values(displays).sort((a, b) => a.name.localeCompare(b.name)),
    [displays],
  );
  const [target, setTarget] = useState(displayList[0]?.id ?? "");

  useEffect(() => {
    if (!displayList.some((display) => display.id === target)) {
      setTarget(displayList[0]?.id ?? "");
    }
  }, [displayList, target]);

  const owner = screen.owner_display_id
    ? (displays[screen.owner_display_id]?.name ?? screen.owner_display_id)
    : undefined;

  return (
    <div className="hp-card">
      <div className="hp-instance-title">
        <ha-icon icon="mdi:archive-outline" />
        <div>
          <strong>{screen.id}</strong>
          <div className="hp-hint">
            Archived {screen.archived_from ? `from ${screen.archived_from}` : "display"}
          </div>
        </div>
      </div>
      <div className="hp-screen-scope">
        <ScopeBadge screen={screen} />
        <span className="hp-hint">
          {owner ? `Originally local to ${owner}. ` : ""}
          This screen is read-only and is not sent to any panel.
        </span>
      </div>
      <div className="hp-field" style={{ marginTop: 8 }}>
        <label htmlFor="hp-archived-restore">Restore to display</label>
        <select
          id="hp-archived-restore"
          className="hp-select"
          value={target}
          onChange={(event) => setTarget(event.target.value)}
          disabled={displayList.length === 0}
        >
          {displayList.length === 0 ? (
            <option value="">Create a display first</option>
          ) : (
            displayList.map((display) => (
              <option value={display.id} key={display.id}>
                {display.name}
              </option>
            ))
          )}
        </select>
      </div>
      <div className="hp-button-row" style={{ marginTop: 10 }}>
        <button
          className="hp-button small"
          onClick={() => onRestore(target)}
          disabled={!target}
        >
          Restore
        </button>
        <button className="hp-button small" onClick={onPromote}>
          Promote to global
        </button>
        <button className="hp-button small ghost" onClick={onDuplicate}>
          Duplicate
        </button>
        <button className="hp-button small danger" onClick={onDelete}>
          Delete
        </button>
      </div>
      <div className="hp-hint" style={{ marginTop: 8 }}>
        Promote clears the display owner. Restore makes it local to the chosen
        display. Both check that navigation targets are still valid.
      </div>
    </div>
  );
}

function ScreenChromeSettings({
  chrome,
  screen,
  onScreenChromeChange,
}: {
  chrome: ChromeConfig;
  screen: DraftScreen;
  onScreenChromeChange: (key: string, patch: ScreenChrome) => void;
}) {
  return (
    <div className="hp-card">
      <h3>Chrome on this screen</h3>
      <label className="hp-check">
        <input
          type="checkbox"
          checked={chrome.header.enabled && screen.chrome?.header !== false}
          disabled={!chrome.header.enabled}
          onChange={(event) =>
            onScreenChromeChange(screen.key, {
              header: event.target.checked ? undefined : false,
            })
          }
        />
        Header
      </label>
      <div className="hp-hint">
        Untick to remove the header from this screen only. Screens use the full
        720 px height. The padlock lives in the header, so auto-return cannot be
        locked on a screen without one.
      </div>
    </div>
  );
}

export function paletteComponents(registry: Registry): ComponentInfo[] {
  return registry.components.filter(
    (component) => component.placeable && !component.pinned,
  );
}

export function findComponent(
  registry: Registry | null,
  name: string | null,
): ComponentInfo | null {
  if (!registry || !name) {
    return null;
  }
  return componentMap(registry).get(name) ?? null;
}
