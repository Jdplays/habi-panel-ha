import { componentMap, sanitizeScreenId } from "../model";
import type {
  BindingType,
  ComponentInfo,
  DraftInstance,
  DraftScreen,
  Rect,
  Registry,
} from "../types";

interface InspectorProps {
  registry: Registry;
  screen: DraftScreen | null;
  instance: DraftInstance | null;
  component: ComponentInfo | null;
  screens: DraftScreen[];
  overlaps: boolean;
  onUpdate: (key: string, rect: Rect) => void;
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
  overlaps,
  onUpdate,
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
