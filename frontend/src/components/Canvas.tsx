import { useEffect, useMemo, useRef, useState } from "react";
import type { DragEvent, PointerEvent as ReactPointerEvent } from "react";

import {
  chromeMetrics,
  chromeVisible,
  clamp,
  componentMap,
  instanceRect,
  snap,
} from "../model";
import type {
  ChromeConfig,
  ChromeSlot,
  ComponentInfo,
  DraftInstance,
  EntityInfo,
  Rect,
  Registry,
  ScreenChrome,
} from "../types";

type Handle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";

interface DragState {
  key: string;
  mode: "move" | "resize";
  handle?: Handle;
  startX: number;
  startY: number;
  origin: Rect;
  component: ComponentInfo;
}

interface CanvasProps {
  registry: Registry;
  chrome: ChromeConfig;
  screenChrome?: ScreenChrome;
  instances: DraftInstance[];
  entities: EntityInfo[];
  panelAreaId: string | null;
  selectedKey: string | null;
  selectedChrome: ChromeSlot | null;
  overlapKeys: Set<string>;
  zoom: number;
  showGrid: boolean;
  onSelect: (key: string | null) => void;
  onSelectChrome: (slot: ChromeSlot | null) => void;
  onUpdate: (key: string, rect: Rect) => void;
  onAdd: (component: string, x: number, y: number) => void;
  onDuplicate: (key: string) => void;
  readOnly?: boolean;
  relayEntities?: Array<string | null>;
}

const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

const PREVIEWS: Record<
  string,
  { title: string; subtitle: string; header: string }
> = {
  main_light_card: { title: "Lights", subtitle: "Ceiling", header: "Lights" },
  heating_card: { title: "Heating", subtitle: "Living room", header: "Heating" },
  blinds_card: { title: "Blinds", subtitle: "Living room", header: "Blinds" },
};

function resizeRect(
  origin: Rect,
  handle: Handle,
  dx: number,
  dy: number,
  component: ComponentInfo,
  limits: Registry["limits"],
  top: number,
  bottom: number,
): Rect {
  const min = component.min_size ?? [64, 64];
  const max = component.max_size ?? [limits.panel_width, limits.panel_height];
  let { x, y, w, h } = origin;
  const right = x + w;
  const lower = y + h;

  if (handle.includes("w")) {
    const nextX = clamp(snap(x + dx), 0, right - min[0]);
    w = right - nextX;
    x = nextX;
  }
  if (handle.includes("e")) {
    w = clamp(snap(w + dx), min[0], max[0]);
    w = Math.min(w, limits.panel_width - x);
  }
  if (handle.includes("n")) {
    const nextY = clamp(snap(y + dy), top, lower - min[1]);
    h = lower - nextY;
    y = nextY;
  }
  if (handle.includes("s")) {
    h = clamp(snap(h + dy), min[1], max[1]);
    h = Math.min(h, bottom - y);
  }

  w = Math.min(w, limits.panel_width - x);
  h = Math.min(h, bottom - y);
  return { x, y, w, h };
}

export function Canvas({
  registry,
  chrome: chromeConfig,
  screenChrome,
  instances,
  entities,
  panelAreaId,
  selectedKey,
  selectedChrome,
  overlapKeys,
  zoom,
  showGrid,
  onSelect,
  onSelectChrome,
  onUpdate,
  onAdd,
  onDuplicate,
  readOnly = false,
  relayEntities = [],
}: CanvasProps) {
  const [drag, setDrag] = useState<DragState | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const components = useMemo(() => componentMap(registry), [registry]);
  const entitiesById = useMemo(
    () => new Map(entities.map((entity) => [entity.entity_id, entity])),
    [entities],
  );
  const visible = useMemo(
    () => chromeVisible(chromeConfig, { chrome: screenChrome }),
    [chromeConfig, screenChrome],
  );
  const chrome = useMemo(
    () => chromeMetrics(registry, visible),
    [registry, visible],
  );
  const contentBottom = registry.limits.panel_height;

  useEffect(() => {
    if (!drag) {
      return;
    }
    const move = (event: PointerEvent) => {
      const dx = (event.clientX - drag.startX) / zoom;
      const dy = (event.clientY - drag.startY) / zoom;
      if (drag.mode === "move") {
        const x = snap(
          clamp(drag.origin.x + dx, 0, registry.limits.panel_width - drag.origin.w),
        );
        const y = snap(
          clamp(
            drag.origin.y + dy,
            chrome.top,
            contentBottom - drag.origin.h,
          ),
        );
        onUpdate(drag.key, { ...drag.origin, x, y });
        return;
      }
      onUpdate(
        drag.key,
        resizeRect(
          drag.origin,
          drag.handle ?? "se",
          dx,
          dy,
          drag.component,
          registry.limits,
          chrome.top,
          contentBottom,
        ),
      );
    };
    const up = () => setDrag(null);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, [drag, zoom, registry.limits, chrome.top, contentBottom, onUpdate]);

  const startDrag = (
    event: ReactPointerEvent,
    instance: DraftInstance,
    mode: "move" | "resize",
    handle?: Handle,
  ) => {
    if (event.button !== 0) {
      return;
    }
    event.stopPropagation();
    event.preventDefault();
    onSelect(instance.key);
    const component = components.get(instance.component);
    if (readOnly || !component || component.pinned) {
      return;
    }
    setDrag({
      key: instance.key,
      mode,
      handle,
      startX: event.clientX,
      startY: event.clientY,
      origin: instanceRect(instance),
      component,
    });
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    if (readOnly) {
      return;
    }
    const name =
      event.dataTransfer.getData("application/x-habi-component") ||
      event.dataTransfer.getData("text/plain");
    const component = components.get(name);
    const box = stage.current?.getBoundingClientRect();
    if (!component || component.pinned || !box) {
      return;
    }
    const width = component.default_size?.[0] ?? 320;
    const height = component.default_size?.[1] ?? 160;
    const x = snap(
      clamp((event.clientX - box.left) / zoom - width / 2, 0, 720 - width),
    );
    const y = snap(
      clamp(
        (event.clientY - box.top) / zoom - height / 2,
        chrome.top,
        contentBottom - height,
      ),
    );
    onAdd(name, x, y);
  };

  const placed = instances.filter((instance) => !instance.pinned);

  return (
    <div className="hp-canvas-wrap" onPointerDown={() => onSelect(null)}>
      <div
        className="hp-canvas-shell"
        style={{
          width: `${registry.limits.panel_width * zoom}px`,
          height: `${registry.limits.panel_height * zoom}px`,
        }}
      >
        <div
          className="hp-canvas"
          ref={stage}
          style={{
            transform: `scale(${zoom})`,
            width: `${registry.limits.panel_width}px`,
            height: `${registry.limits.panel_height}px`,
          }}
          onDragOver={(event) => event.preventDefault()}
          onDrop={drop}
          role="application"
          aria-label="Panel layout canvas"
        >
          <div
            className="hp-content-band"
            style={{ top: `${chrome.top}px`, height: `${contentBottom - chrome.top}px` }}
          />
          {showGrid ? <div className="hp-grid" /> : null}

          {visible.header
            ? chrome.topComponents.map((component) => (
                <ChromeBand
                  key={component.name}
                  component={component}
                  height={component.default_size?.[1] ?? 0}
                  chrome={chromeConfig}
                  selected={selectedChrome === "header"}
                  onSelect={() => onSelectChrome("header")}
                />
              ))
            : null}

          {placed.length === 0 ? (
            <div className="hp-empty-card">
              {readOnly
                ? "This archived screen has no cards."
                : "Drag a card from the palette onto the canvas, or add the home preset."}
            </div>
          ) : null}

          {placed.map((instance) => {
            const component = components.get(instance.component);
            if (!component) {
              return null;
            }
            const rect = instanceRect(instance);
            const selected = instance.key === selectedKey;
            const preview = PREVIEWS[component.name] ?? {
              title: component.name,
              subtitle: "Placeable component",
              header: component.name,
            };
            const relayEntityId = instance.relay
              ? (relayEntities[instance.relay - 1] ?? null)
              : null;
            const entity = instance.entity
              ? entitiesById.get(instance.entity)
              : relayEntityId
                ? entitiesById.get(relayEntityId)
                : undefined;
            const autoSubtitle =
              entity?.area_id && entity.area_id !== panelAreaId
                ? (entity.area_name ?? "")
                : "";
            const title =
              instance.title?.trim() ||
              entity?.name ||
              (instance.relay ? `Relay ${instance.relay}` : preview.header);
            const subtitle =
              instance.subtitle !== undefined
                ? instance.subtitle
                : entity
                  ? autoSubtitle
                  : instance.relay
                    ? relayEntityId ?? "Built-in relay"
                    : preview.subtitle;
            return (
              <div
                key={instance.key}
                className={[
                  "hp-instance",
                  selected ? "selected" : "",
                  overlapKeys.has(instance.key) ? "overlap" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                style={{
                  left: `${rect.x}px`,
                  top: `${rect.y}px`,
                  width: `${rect.w}px`,
                  height: `${rect.h}px`,
                }}
                onPointerDown={(event) => startDrag(event, instance, "move")}
                onDoubleClick={(event) => {
                  event.stopPropagation();
                  if (!readOnly) {
                    onDuplicate(instance.key);
                  }
                }}
                aria-selected={selected}
                role="button"
                tabIndex={0}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onSelect(instance.key);
                  }
                }}
              >
                <div className="hp-instance-body">
                  <div className="hp-instance-head">
                    <ha-icon icon={component.icon} />
                    <span>{title}</span>
                  </div>
                  {subtitle ? (
                    <div className="hp-instance-sub">{subtitle}</div>
                  ) : null}
                  <div className="hp-binding-chips">
                    {instance.relay ? (
                      <span className="hp-chip">
                        <b>relay</b> {instance.relay}
                      </span>
                    ) : null}
                    {!entity && !instance.relay && PREVIEWS[component.name] ? (
                      <span className="hp-chip">
                        <b>state</b> unavailable
                      </span>
                    ) : null}
                    {entity ? (
                      <span className="hp-chip">
                        <b>state</b> {entity.state}
                      </span>
                    ) : null}
                    {entity || instance.relay ? (
                      instance.action && instance.action !== "none" ? (
                        <span className="hp-chip">
                          <b>tap</b>{" "}
                          {instance.action === "popup"
                            ? `popup ${instance.popup ?? "heating"}`
                            : instance.action.replace("_", " ")}
                        </span>
                      ) : null
                    ) : (
                      Object.entries(instance.bindings ?? {}).map(
                        ([slot, subject]) => (
                          <span className="hp-chip" key={slot}>
                            <b>{slot}</b> {subject}
                          </span>
                        ),
                      )
                    )}
                  </div>
                </div>
                {selected && !readOnly
                  ? HANDLES.map((handle) => (
                      <span
                        key={handle}
                        className={`hp-handle ${handle}`}
                        onPointerDown={(event) =>
                          startDrag(event, instance, "resize", handle)
                        }
                      />
                    ))
                  : null}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function ChromeBand({
  component,
  height,
  chrome,
  selected,
  onSelect,
}: {
  component: ComponentInfo;
  height: number;
  chrome: ChromeConfig;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <div
      className={`hp-pinned top ${selected ? "selected" : ""}`}
      style={{ height: `${height}px` }}
      aria-label={`${component.name} (shared header)`}
      role="button"
      tabIndex={0}
      onPointerDown={(event) => {
        event.stopPropagation();
        onSelect();
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
    >
      <div className="hp-pinned-head">
        <ha-icon icon={component.icon} />
        <span className="hp-pinned-name">Header</span>
        <span className="hp-locked">Shared</span>
      </div>
      <div className="hp-pinned-preview">
        {chrome.header.widgets.title ? (
          <strong>{chrome.header.title.trim() || "Date + room"}</strong>
        ) : null}
        {[
          chrome.header.widgets.clock ? "Time" : "",
          chrome.header.widgets.inside ? "Inside" : "",
          chrome.header.widgets.weather ? "Weather + outside" : "",
          chrome.header.widgets.notifications ? "Notifications" : "",
          chrome.header.widgets.timers ? "Timers" : "",
        ]
          .filter(Boolean)
          .map((label) => (
            <span className="hp-pinned-meta" key={label}>
              {label}
            </span>
          ))}
      </div>
    </div>
  );
}
