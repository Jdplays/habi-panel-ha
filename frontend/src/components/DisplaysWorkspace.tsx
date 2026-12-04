import { useEffect, useMemo, useState } from "react";

import {
  clamp,
  defaultReturnAfter,
  displayReachable,
  maxDisplayScreens,
  maxReturnAfter,
  screensForDisplay,
} from "../model";
import type {
  DisplayConfig,
  DraftScreen,
  EntityInfo,
  PanelInfo,
  Registry,
} from "../types";
import { ScopeBadge } from "./Badges";
import { ChromeSettings } from "./Inspector";

interface DisplaysWorkspaceProps {
  registry: Registry;
  entities: EntityInfo[];
  screens: DraftScreen[];
  displays: Record<string, DisplayConfig>;
  panels: PanelInfo[];
  selectedId: string | null;
  onSelect: (displayId: string) => void;
  onCreate: () => void;
  onDelete: (displayId: string) => void;
  onRename: (displayId: string, name: string) => void;
  onAssignPanel: (
    displayId: string,
    entryId: string | null,
  ) => boolean;
  onUpdate: (displayId: string, patch: Partial<DisplayConfig>) => void;
  onAddScreen: (displayId: string, screenId: string) => void;
  onRemoveScreen: (displayId: string, screenId: string) => void;
  onMoveScreen: (displayId: string, screenId: string, offset: number) => void;
  onSetHome: (displayId: string, screenId: string) => void;
  onOpenScreen: (displayId: string, screenKey: string) => void;
  onTailor: (displayId: string, screenId: string) => void;
  onCreateLocal: (displayId: string) => void;
  disabled: boolean;
}

export function DisplaysWorkspace({
  registry,
  entities,
  screens,
  displays,
  panels,
  selectedId,
  onSelect,
  onCreate,
  onDelete,
  onRename,
  onAssignPanel,
  onUpdate,
  onAddScreen,
  onRemoveScreen,
  onMoveScreen,
  onSetHome,
  onOpenScreen,
  onTailor,
  onCreateLocal,
  disabled,
}: DisplaysWorkspaceProps) {
  const displayList = useMemo(
    () =>
      Object.values(displays).sort((a, b) => a.name.localeCompare(b.name)),
    [displays],
  );
  const display =
    (selectedId ? displays[selectedId] : undefined) ??
    displayList[0] ??
    null;
  const [addId, setAddId] = useState("");

  useEffect(() => {
    setAddId("");
  }, [display?.id]);

  const maxScreens = maxDisplayScreens(registry);
  const maxReturn = maxReturnAfter(registry);
  const defaultReturn = defaultReturnAfter(registry);
  const panelFor = (entryId: string | null | undefined) =>
    entryId ? panels.find((panel) => panel.entry_id === entryId) : undefined;

  const displayScreens = display
    ? display.order
        .map((id) => screens.find((screen) => screen.id === id))
        .filter((screen): screen is DraftScreen => Boolean(screen))
    : [];
  const available = display
    ? screensForDisplay(display.id, screens).filter(
        (screen) => !display.order.includes(screen.id),
      )
    : [];
  const globalAvailable = available.filter(
    (screen) => screen.scope === "global",
  );
  const localAvailable = available.filter(
    (screen) => screen.scope === "local",
  );
  const chosenAdd =
    addId && available.some((screen) => screen.id === addId)
      ? addId
      : (available[0]?.id ?? "");
  const reachable = display ? displayReachable(display, screens) : [];
  const closureOver =
    display !== null && reachable.length > maxScreens;
  const assignedPanel = display ? panelFor(display.panel_entry_id) : undefined;

  return (
    <section className="hp-display-workspace">
      <aside className="hp-display-rail">
        <div className="hp-library-head compact">
          <div>
            <h2>Displays</h2>
            <p className="hp-hint">Logical rooms and panel assignments.</p>
          </div>
        </div>
        <button
          className="hp-button small"
          onClick={onCreate}
          disabled={disabled}
        >
          + New display
        </button>
        <div className="hp-display-rail-list">
          {displayList.length === 0 ? (
            <div className="hp-hint">No displays yet.</div>
          ) : (
            displayList.map((item) => {
              const panel = panelFor(item.panel_entry_id);
              const online = Boolean(panel?.online ?? panel?.connected);
              return (
                <button
                  key={item.id}
                  className={`hp-display-rail-item ${
                    display?.id === item.id ? "active" : ""
                  }`}
                  onClick={() => onSelect(item.id)}
                  disabled={disabled}
                >
                  <span className="hp-display-rail-name">
                    <span
                      className={`hp-dot ${
                        panel ? (online ? "online" : "offline") : ""
                      }`}
                    />
                    {item.name}
                  </span>
                  <span className="hp-display-rail-meta">
                    {panel ? (
                      `${panel.name}${online ? "" : " · offline"}`
                    ) : (
                      <span className="hp-unassigned-badge">Unassigned</span>
                    )}
                  </span>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {display ? (
        <div className="hp-display-detail">
          <div className="hp-detail-head">
            <div>
              <h2>
                {display.name}{" "}
                <span
                  className={`hp-scope-badge ${
                    assignedPanel ? "global" : "archived"
                  }`}
                >
                  {assignedPanel ? "Assigned" : "Unassigned"}
                </span>
              </h2>
              <p className="hp-hint">
                Display id <strong>{display.id}</strong> ·{" "}
                {assignedPanel
                  ? `${assignedPanel.name} ${
                      (assignedPanel.online ?? assignedPanel.connected)
                        ? "(online)"
                        : "(offline)"
                    } · applied ${
                      assignedPanel.applied_revision != null
                        ? `r${assignedPanel.applied_revision}`
                        : "not reported"
                    }`
                  : "No panel assigned"}
              </p>
            </div>
            <button
              className="hp-button small danger"
              onClick={() => onDelete(display.id)}
              disabled={disabled}
            >
              Delete display
            </button>
          </div>

          <div className="hp-card">
            <div className="hp-field-grid two">
              <div className="hp-field">
                <label htmlFor="hp-display-name">Display name</label>
                <input
                  id="hp-display-name"
                  className="hp-input"
                  maxLength={48}
                  value={display.name}
                  onChange={(event) =>
                    onRename(display.id, event.target.value)
                  }
                />
              </div>
              <div className="hp-field">
                <label htmlFor="hp-display-panel">Assigned panel</label>
                <select
                  id="hp-display-panel"
                  className="hp-select"
                  value={display.panel_entry_id ?? ""}
                  onChange={(event) => {
                    const accepted = onAssignPanel(
                      display.id,
                      event.target.value || null,
                    );
                    if (!accepted) {
                      // The controlled value did not change; reset the native
                      // select so a cancelled reassignment is not shown.
                      event.target.value = display.panel_entry_id ?? "";
                    }
                  }}
                >
                  <option value="">Unassigned</option>
                  {panels.map((panel) => {
                    const other = Object.values(displays).find(
                      (candidate) =>
                        candidate.id !== display.id &&
                        candidate.panel_entry_id === panel.entry_id,
                    );
                    return (
                      <option value={panel.entry_id} key={panel.entry_id}>
                        {panel.name}
                        {other ? ` — assigned to ${other.name}` : ""}
                        {(panel.online ?? panel.connected) ? "" : " (offline)"}
                      </option>
                    );
                  })}
                </select>
                <div className="hp-hint">
                  {display.panel_entry_id
                    ? "This display publishes to the selected panel."
                    : "The display can be composed and published once a panel is assigned."}
                </div>
              </div>
              <div className="hp-field">
                <label htmlFor="hp-display-home">Home screen</label>
                <select
                  id="hp-display-home"
                  className="hp-select"
                  value={display.home}
                  onChange={(event) =>
                    onSetHome(display.id, event.target.value)
                  }
                  disabled={display.order.length === 0}
                >
                  {display.order.map((id) => (
                    <option value={id} key={id}>
                      {id}
                    </option>
                  ))}
                </select>
              </div>
              <div className="hp-field">
                <label htmlFor="hp-display-timeout">
                  Return to home (seconds)
                </label>
                <div className="hp-timeout-row">
                  <input
                    id="hp-display-timeout"
                    className="hp-input"
                    type="number"
                    min={0}
                    max={maxReturn}
                    step={1}
                    value={display.return_after}
                    onChange={(event) => {
                      const value = Number.parseInt(event.target.value, 10);
                      if (!Number.isNaN(value)) {
                        onUpdate(display.id, {
                          return_after: clamp(
                            Math.trunc(value),
                            0,
                            maxReturn,
                          ),
                        });
                      }
                    }}
                  />
                  <button
                    className="hp-button small ghost"
                    onClick={() =>
                      onUpdate(display.id, { return_after: defaultReturn })
                    }
                  >
                    Default
                  </button>
                </div>
                <div className="hp-hint">
                  0 turns auto-return off. Any touch restarts the countdown.
                </div>
              </div>
            </div>
          </div>

          <div className="hp-card">
            <div className="hp-carousel-head">
              <div>
                <h3>Carousel</h3>
                <div className="hp-hint">
                  {display.order.length} of {maxScreens} carousel screens ·
                  reachable set {reachable.length} of {maxScreens}
                </div>
              </div>
              <button
                className="hp-button small ghost"
                onClick={() => onCreateLocal(display.id)}
                disabled={disabled}
              >
                + Local screen
              </button>
            </div>

            {closureOver ? (
              <div className="hp-banner warn inline">
                <ha-icon icon="mdi:alert" />
                <span>
                  This display's carousel plus linked screens exceeds the panel
                  limit of {maxScreens}. Remove a screen or a navigation target
                  before publishing.
                </span>
              </div>
            ) : null}

            <div className="hp-carousel-list">
              {displayScreens.length === 0 ? (
                <div className="hp-hint">
                  No screens yet. Add a global screen below or create a local
                  one.
                </div>
              ) : (
                displayScreens.map((screen, index) => (
                  <div className="hp-carousel-row" key={screen.key}>
                    <label className="hp-home-pick" title="Use as home screen">
                      <input
                        type="radio"
                        name={`hp-display-home-${display.id}`}
                        checked={display.home === screen.id}
                        onChange={() => onSetHome(display.id, screen.id)}
                        aria-label={`Use ${screen.id} as the home screen`}
                      />
                      <span className="hp-display-index">{index + 1}</span>
                    </label>
                    <span className="hp-carousel-name">
                      {screen.id}
                      {display.home === screen.id ? (
                        <span className="hp-home-badge">Home</span>
                      ) : null}
                      <ScopeBadge
                        screen={screen}
                        displayName={
                          screen.scope === "local" ? display.name : undefined
                        }
                      />
                    </span>
                    <span className="hp-carousel-actions">
                      {screen.scope === "global" && !screen.archived ? (
                        <button
                          className="hp-button small ghost"
                          onClick={() => onTailor(display.id, screen.id)}
                          disabled={disabled}
                          title="Create a local copy for this display"
                        >
                          Tailor
                        </button>
                      ) : null}
                      <button
                        className="hp-button small ghost"
                        onClick={() => onOpenScreen(display.id, screen.key)}
                        disabled={disabled}
                      >
                        Edit
                      </button>
                      <button
                        className="hp-button small ghost"
                        aria-label={`Move ${screen.id} up`}
                        onClick={() => onMoveScreen(display.id, screen.id, -1)}
                        disabled={disabled || index === 0}
                      >
                        ↑
                      </button>
                      <button
                        className="hp-button small ghost"
                        aria-label={`Move ${screen.id} down`}
                        onClick={() => onMoveScreen(display.id, screen.id, 1)}
                        disabled={
                          disabled || index === displayScreens.length - 1
                        }
                      >
                        ↓
                      </button>
                      <button
                        className="hp-button small danger"
                        onClick={() => onRemoveScreen(display.id, screen.id)}
                        disabled={disabled || displayScreens.length <= 1}
                      >
                        Remove
                      </button>
                    </span>
                  </div>
                ))
              )}
            </div>

            <div className="hp-display-add">
              <select
                className="hp-select"
                aria-label="Screen to add to the display"
                value={chosenAdd}
                onChange={(event) => setAddId(event.target.value)}
                disabled={available.length === 0}
              >
                {available.length === 0 ? (
                  <option value="">All available screens are in this display</option>
                ) : (
                  <>
                    {globalAvailable.length > 0 ? (
                      <optgroup label="Global screens">
                        {globalAvailable.map((screen) => (
                          <option value={screen.id} key={screen.key}>
                            {screen.id}
                          </option>
                        ))}
                      </optgroup>
                    ) : null}
                    {localAvailable.length > 0 ? (
                      <optgroup label={`${display.name} local screens`}>
                        {localAvailable.map((screen) => (
                          <option value={screen.id} key={screen.key}>
                            {screen.id}
                          </option>
                        ))}
                      </optgroup>
                    ) : null}
                  </>
                )}
              </select>
              <button
                className="hp-button small"
                onClick={() => {
                  if (chosenAdd) {
                    onAddScreen(display.id, chosenAdd);
                    setAddId("");
                  }
                }}
                disabled={
                  disabled ||
                  !chosenAdd ||
                  display.order.length >= maxScreens
                }
              >
                Add screen
              </button>
            </div>
            <div className="hp-hint" style={{ marginTop: 8 }}>
              Only global screens and this display's local screens are offered.
              Archived screens are excluded.
            </div>
          </div>

          <ChromeSettings
            chrome={{ header: display.header }}
            registry={registry}
            entities={entities}
            onChromeChange={(next) =>
              onUpdate(display.id, { header: next.header })
            }
          />
        </div>
      ) : (
        <div className="hp-card hp-empty-library">
          <ha-icon icon="mdi:monitor-dashboard" />
          <div>
            <strong>No display selected</strong>
            <p className="hp-hint">
              Create a logical display to compose a carousel and assign a
              panel.
            </p>
            <button
              className="hp-button small"
              onClick={onCreate}
              disabled={disabled}
            >
              Create display
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
