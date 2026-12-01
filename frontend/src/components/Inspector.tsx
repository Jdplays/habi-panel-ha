import {
  CARD_CONTROL_DOMAINS,
  CARD_ENTITY_DOMAINS,
  CARD_TITLES,
  componentMap,
  componentSupportsEntity,
  entityDomain,
  sanitizeScreenId,
} from "../model";
import type {
  BindingType,
  CardAction,
  ComponentInfo,
  DraftInstance,
  DraftScreen,
  EntityInfo,
  Rect,
  Registry,
} from "../types";

interface InspectorProps {
  registry: Registry;
  screen: DraftScreen | null;
  instance: DraftInstance | null;
  component: ComponentInfo | null;
  screens: DraftScreen[];
  entities: EntityInfo[];
  panelAreaId: string | null;
  overlaps: boolean;
  onUpdate: (key: string, rect: Rect) => void;
  onCardChange: (key: string, patch: Partial<DraftInstance>) => void;
  onBinding: (key: string, slot: string, subject: string | null) => void;
  onDelete: (key: string) => void;
  onDuplicate: (key: string) => void;
  onRenameScreen: (key: string, id: string) => void;
  onDuplicateScreen: (key: string) => void;
  onDeleteScreen: (key: string) => void;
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
  screens,
  entities,
  panelAreaId,
  overlaps,
  onUpdate,
  onCardChange,
  onBinding,
  onDelete,
  onDuplicate,
  onRenameScreen,
  onDuplicateScreen,
  onDeleteScreen,
  onPreset,
}: InspectorProps) {
  if (!screen) {
    return null;
  }

  if (!instance || !component) {
    return (
      <aside className="hp-inspector">
        <div className="hp-card">
          <h3>Screen</h3>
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
                disabled={screens.length >= registry.limits.max_screens}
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
        <div className="hp-card">
          <h3>Getting started</h3>
          <p className="hp-hint" style={{ marginTop: 0 }}>
            Select a card on the canvas to edit its position, size, and
            bindings. Pinned chrome is added automatically.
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
  const entityOptions = entities.filter((item) =>
    entityDomains.includes(item.domain),
  );
  const domain = entityDomain(instance.entity);
  const canControl = Boolean(domain && CARD_CONTROL_DOMAINS.has(domain));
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
    const keepAction =
      currentAction === "navigate" ||
      currentAction === "none" ||
      controllable;
    onCardChange(instance.key, {
      entity: entityId || undefined,
      action: keepAction ? currentAction : "none",
      action_target: keepAction ? instance.action_target : undefined,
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
            <div className="hp-field">
              <label htmlFor="hp-card-entity">Entity</label>
              <select
                id="hp-card-entity"
                className="hp-select"
                value={instance.entity ?? ""}
                onChange={(event) => setEntity(event.target.value)}
              >
                <option value="">No entity (demo bindings)</option>
                {entityOptions.map((item) => (
                  <option value={item.entity_id} key={item.entity_id}>
                    {item.name} ({item.entity_id})
                  </option>
                ))}
              </select>
              {entity ? (
                <div className="hp-hint">
                  {entity.state}
                  {entity.area_name ? ` · ${entity.area_name}` : ""}
                </div>
              ) : null}
            </div>
            <div className="hp-field" style={{ marginTop: 8 }}>
              <label htmlFor="hp-card-title">Title</label>
              <input
                id="hp-card-title"
                className="hp-input"
                maxLength={48}
                placeholder={entity?.name ?? CARD_TITLES[component.name] ?? ""}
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
                        ? (instance.action_target ??
                          screens.find((item) => item.id !== screen.id)?.id)
                        : undefined,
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
              </select>
            </div>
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
                  {screens
                    .filter((item) => item.id !== screen.id)
                    .map((item) => (
                      <option value={item.id} key={item.key}>
                        {item.id}
                      </option>
                    ))}
                </select>
              </div>
            ) : null}
            <div className="hp-hint" style={{ marginTop: 8 }}>
              Home Assistant sends this card's live values and runs its tap
              action. Bindings are ignored while an entity is set.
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

      {instance.entity ? null : (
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
