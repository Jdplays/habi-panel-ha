import { useMemo, useState } from "react";

import { SCREEN_FILTERS, type ScreenFilter } from "../model";
import type { DisplayConfig, DraftScreen } from "../types";
import { ScopeBadge } from "./Badges";

interface ScreensWorkspaceProps {
  screens: DraftScreen[];
  displays: Record<string, DisplayConfig>;
  usage: Map<string, string[]>;
  filter: ScreenFilter;
  onFilter: (filter: ScreenFilter) => void;
  onNew: () => void;
  onOpen: (screenKey: string) => void;
  onDuplicate: (screenKey: string) => void;
  onDelete: (screenKey: string) => void;
  onPromote: (screenKey: string) => void;
  onRestore: (screenKey: string, displayId: string) => void;
  disabled: boolean;
}

export function ScreensWorkspace({
  screens,
  displays,
  usage,
  filter,
  onFilter,
  onNew,
  onOpen,
  onDuplicate,
  onDelete,
  onPromote,
  onRestore,
  disabled,
}: ScreensWorkspaceProps) {
  const [restoreTargets, setRestoreTargets] = useState<Record<string, string>>(
    {},
  );
  const displayList = useMemo(
    () =>
      Object.values(displays).sort((a, b) => a.name.localeCompare(b.name)),
    [displays],
  );
  const usableDisplays = useMemo(
    () => displayList.map((display) => display.id),
    [displayList],
  );

  const counts = useMemo(() => {
    const result: Record<ScreenFilter, number> = {
      all: screens.length,
      global: 0,
      local: 0,
      archived: 0,
      unused: 0,
    };
    for (const screen of screens) {
      if (screen.archived) {
        result.archived += 1;
        continue;
      }
      if (screen.scope === "global") {
        result.global += 1;
      } else {
        result.local += 1;
      }
      if ((usage.get(screen.id) ?? []).length === 0) {
        result.unused += 1;
      }
    }
    return result;
  }, [screens, usage]);

  const filtered = useMemo(
    () =>
      screens.filter((screen) => {
        if (filter === "archived") {
          return Boolean(screen.archived);
        }
        if (filter === "global") {
          return !screen.archived && screen.scope === "global";
        }
        if (filter === "local") {
          return !screen.archived && screen.scope === "local";
        }
        if (filter === "unused") {
          return (
            !screen.archived && (usage.get(screen.id) ?? []).length === 0
          );
        }
        return true;
      }),
    [screens, filter, usage],
  );

  const displayName = (id: string | undefined): string =>
    id ? (displays[id]?.name ?? id) : "a deleted display";

  return (
    <section className="hp-library">
      <div className="hp-library-head">
        <div>
          <h2>Screens</h2>
          <p className="hp-hint">
            {screens.length} screen{screens.length === 1 ? "" : "s"} in the
            shared library. Global screens are reusable; local screens belong
            to one display.
          </p>
        </div>
        <button
          className="hp-button primary"
          onClick={onNew}
          disabled={disabled}
        >
          + New screen
        </button>
      </div>

      <div className="hp-filter-row" role="tablist" aria-label="Screen filters">
        {SCREEN_FILTERS.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={filter === item.id}
            className={`hp-filter-chip ${filter === item.id ? "active" : ""}`}
            onClick={() => onFilter(item.id)}
          >
            {item.label}
            <span className="hp-filter-count">{counts[item.id]}</span>
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="hp-card hp-empty-library">
          <ha-icon icon="mdi:view-dashboard-outline" />
          <div>
            <strong>No screens in this filter</strong>
            <p className="hp-hint">
              {filter === "unused"
                ? "Every screen is used by at least one display."
                : "Create a global screen or open a display to add local screens."}
            </p>
          </div>
        </div>
      ) : (
        <div className="hp-screen-grid">
          {filtered.map((screen) => {
            const usedBy = usage.get(screen.id) ?? [];
            const ownerName = screen.owner_display_id
              ? displayName(screen.owner_display_id)
              : undefined;
            const preferredRestore = restoreTargets[screen.id];
            const restoreTarget =
              preferredRestore && usableDisplays.includes(preferredRestore)
                ? preferredRestore
                : (usableDisplays[0] ?? "");
            return (
              <article
                className={`hp-screen-card ${
                  screen.archived ? "archived" : ""
                }`}
                key={screen.key}
              >
                <button
                  className="hp-screen-open"
                  onClick={() => onOpen(screen.key)}
                  disabled={disabled}
                >
                  <span className="hp-screen-card-head">
                    <ha-icon
                      icon={
                        screen.archived
                          ? "mdi:archive-outline"
                          : screen.scope === "global"
                            ? "mdi:earth"
                            : "mdi:home-outline"
                      }
                    />
                    <span className="hp-screen-name">{screen.id}</span>
                    <ScopeBadge
                      screen={screen}
                      displayName={
                        screen.scope === "local" && !screen.archived
                          ? ownerName
                          : undefined
                      }
                    />
                  </span>
                  <span className="hp-screen-meta">
                    {screen.archived
                      ? `Archived from ${
                          screen.archived_from ||
                          ownerName ||
                          "a deleted display"
                        }`
                      : screen.scope === "global"
                        ? usedBy.length > 0
                          ? `Used by ${usedBy.length} display${
                              usedBy.length === 1 ? "" : "s"
                            }`
                          : "Not used by any display"
                        : `Local to ${ownerName ?? "unknown display"}`}
                  </span>
                  <span className="hp-screen-meta">
                    {screen.instances.length} card
                    {screen.instances.length === 1 ? "" : "s"}
                    {screen.archived
                      ? " · read-only until restored or promoted"
                      : ""}
                  </span>
                </button>

                <div className="hp-screen-actions">
                  {screen.archived ? (
                    <>
                      <select
                        className="hp-select hp-restore-select"
                        aria-label={`Display for restoring ${screen.id}`}
                        value={restoreTarget}
                        onChange={(event) =>
                          setRestoreTargets((current) => ({
                            ...current,
                            [screen.id]: event.target.value,
                          }))
                        }
                        disabled={disabled || displayList.length === 0}
                      >
                        {displayList.length === 0 ? (
                          <option value="">No displays</option>
                        ) : (
                          displayList.map((display) => (
                            <option value={display.id} key={display.id}>
                              {display.name}
                            </option>
                          ))
                        )}
                      </select>
                      <button
                        className="hp-button small"
                        onClick={() => onRestore(screen.key, restoreTarget)}
                        disabled={disabled || !restoreTarget}
                      >
                        Restore
                      </button>
                      <button
                        className="hp-button small"
                        onClick={() => onPromote(screen.key)}
                        disabled={disabled}
                      >
                        Promote
                      </button>
                    </>
                  ) : null}
                  <button
                    className="hp-button small ghost"
                    onClick={() => onDuplicate(screen.key)}
                    disabled={disabled}
                  >
                    Duplicate
                  </button>
                  <button
                    className="hp-button small danger"
                    onClick={() => onDelete(screen.key)}
                    disabled={disabled}
                  >
                    Delete
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
