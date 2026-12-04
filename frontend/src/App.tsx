import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  errorMessage,
  fetchAreaRegistry,
  fetchDeviceRegistry,
  fetchEntityRegistry,
  fetchLayout,
  fetchLibrary,
  fetchRegistry,
  resetLibrary,
  saveLibrary,
  subscribeLayout,
  subscribeLibrary,
} from "./api";
import { Canvas } from "./components/Canvas";
import { Inspector, findComponent } from "./components/Inspector";
import { Palette } from "./components/Palette";
import {
  blankScreens,
  chromeMetrics,
  chromeVisible,
  clamp,
  componentSupportsEntity,
  createBlankScreen,
  defaultChrome,
  defaultDisplay,
  findFreeSpot,
  fromLibrary,
  instanceRect,
  makeInstance,
  maxDisplayScreens,
  newCardId,
  nextScreenId,
  overlaps,
  presetFor,
  sizeOf,
  toLibrary,
  uid,
  validateLibrary,
} from "./model";
import type {
  AreaRegistryEntry,
  ChromeConfig,
  ChromeSlot,
  DeviceRegistryEntry,
  DisplayConfig,
  DraftInstance,
  DraftScreen,
  EntityInfo,
  EntityRegistryEntry,
  Hass,
  LayoutGetResult,
  LayoutState,
  LibraryDocument,
  LibraryGetResult,
  PanelInfo,
  Rect,
  Registry,
  ScreenChrome,
} from "./types";

const DOMAIN = "habi_panel";

interface Notice {
  kind: "ok" | "warn" | "error";
  text: string;
}

function pickState(result: LayoutGetResult): LayoutState {
  return {
    connected: result.connected,
    applied_revision: result.applied_revision,
    registry_version: result.registry_version,
    health: result.health,
    last_validation_error: result.last_validation_error,
  };
}

function pickPanelState(panel: PanelInfo): LayoutState {
  return {
    connected: panel.connected,
    applied_revision: panel.applied_revision,
    registry_version: panel.registry_version,
    health: panel.health,
    last_validation_error: panel.last_validation_error,
  };
}

export function App({ hass }: { hass?: Hass }) {
  const connection = hass?.connection;
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [entryId, setEntryId] = useState<string | null>(null);
  const [status, setStatus] = useState<LayoutState | null>(null);
  const [screens, setScreens] = useState<DraftScreen[]>([]);
  const [displays, setDisplays] = useState<Record<string, DisplayConfig>>({});
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [selectedChrome, setSelectedChrome] = useState<ChromeSlot | null>(null);
  const [saved, setSaved] = useState<LibraryDocument | null>(null);
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [entityRegistry, setEntityRegistry] = useState<EntityRegistryEntry[]>([]);
  const [deviceRegistry, setDeviceRegistry] = useState<DeviceRegistryEntry[]>([]);
  const [areaRegistry, setAreaRegistry] = useState<AreaRegistryEntry[]>([]);
  const [zoom, setZoom] = useState(() => {
    const width = typeof window === "undefined" ? 1280 : window.innerWidth;
    const fitted = Math.round(((width - 120) / 720) * 20) / 20;
    return Math.min(0.9, Math.max(0.5, fitted));
  });
  const [showGrid, setShowGrid] = useState(true);

  const registryRef = useRef<Registry | null>(null);
  const entryRef = useRef<string | null>(null);
  const activeIdRef = useRef<string | null>(null);
  const dirtyRef = useRef(false);
  const libraryLoadSeq = useRef(0);
  const screenIdHistory = useRef<Record<string, string>>({});
  const hassRef = useRef<Hass | undefined>(hass);

  useEffect(() => {
    hassRef.current = hass;
  }, [hass]);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);
  useEffect(() => {
    entryRef.current = entryId;
  }, [entryId]);

  const panel = panels.find((item) => item.entry_id === entryId) ?? null;
  const areaNames = useMemo(
    () => new Map(areaRegistry.map((area) => [area.area_id, area.name])),
    [areaRegistry],
  );
  const devicesById = useMemo(
    () => new Map(deviceRegistry.map((device) => [device.id, device])),
    [deviceRegistry],
  );
  const entities = useMemo<EntityInfo[]>(() => {
    const rows: Array<{
      entity_id: string;
      area_id: string | null;
      device_id: string | null;
      name: string | null;
      original_name: string | null;
      device_class: string | null;
      unit: string | null;
      disabled: boolean;
    }> =
      entityRegistry.length > 0
        ? entityRegistry.map((entry) => ({
            entity_id: entry.entity_id,
            area_id: entry.area_id ?? null,
            device_id: entry.device_id ?? null,
            name: entry.name ?? null,
            original_name: entry.original_name ?? null,
            device_class:
              entry.device_class ?? entry.original_device_class ?? null,
            unit: entry.unit_of_measurement ?? null,
            disabled: Boolean(entry.disabled_by || entry.hidden_by),
          }))
        : Object.keys(hass?.states ?? {}).map((entity_id) => ({
            entity_id,
            area_id: null,
            device_id: null,
            name: null,
            original_name: null,
            device_class: null,
            unit: null,
            disabled: false,
          }));
    return rows
      .filter((row) => !row.disabled && row.entity_id.includes("."))
      .map((row) => {
        const state = hass?.states?.[row.entity_id];
        const device = row.device_id ? devicesById.get(row.device_id) : undefined;
        const areaId = row.area_id ?? device?.area_id ?? null;
        const friendly = state?.attributes?.friendly_name;
        const name =
          (typeof friendly === "string" && friendly) ||
          row.name ||
          row.original_name ||
          row.entity_id;
        return {
          entity_id: row.entity_id,
          name,
          domain: row.entity_id.split(".", 1)[0],
          state: state?.state ?? "unavailable",
          area_id: areaId,
          area_name: areaId ? (areaNames.get(areaId) ?? null) : null,
          device_class:
            row.device_class ??
            (typeof state?.attributes?.device_class === "string"
              ? state.attributes.device_class
              : null),
          unit:
            row.unit ??
            (typeof state?.attributes?.unit_of_measurement === "string"
              ? state.attributes.unit_of_measurement
              : null),
        };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [areaNames, devicesById, entityRegistry, hass?.states]);
  const panelAreaId = useMemo(() => {
    if (!panel?.device_id) {
      return null;
    }
    const device = deviceRegistry.find((candidate) =>
      candidate.identifiers?.some(
        ([domain, identifier]) =>
          domain === DOMAIN && identifier === panel.device_id,
      ),
    );
    return device?.area_id ?? null;
  }, [deviceRegistry, panel?.device_id]);
  const activeScreen =
    screens.find((screen) => screen.key === activeKey) ?? screens[0] ?? null;
  const selectedDisplay = entryId ? (displays[entryId] ?? null) : null;
  const chrome = useMemo<ChromeConfig>(
    () =>
      selectedDisplay
        ? { header: selectedDisplay.header }
        : defaultChrome(),
    [selectedDisplay],
  );
  const visibleChrome = useMemo(
    () => chromeVisible(chrome, activeScreen),
    [chrome, activeScreen],
  );
  const selectedInstance =
    activeScreen?.instances.find((instance) => instance.key === selectedKey) ??
    null;
  const selectedComponent = findComponent(
    registry,
    selectedInstance?.component ?? null,
  );
  const overlapKeys = useMemo(
    () => overlaps(activeScreen?.instances ?? []),
    [activeScreen],
  );
  const registryMismatch = Boolean(
    status?.connected &&
      status.registry_version &&
      registry &&
      status.registry_version !== registry.registry_version,
  );

  useEffect(() => {
    activeIdRef.current = activeScreen?.id ?? null;
  }, [activeScreen?.id]);

  const applyLibraryDocument = useCallback(
    (library: LibraryDocument, nextPanels?: PanelInfo[]) => {
      const parsed = fromLibrary(library, registryRef.current);
      const nextScreens =
        parsed.screens.length > 0 ? parsed.screens : blankScreens();
      screenIdHistory.current = {};
      setSaved(parsed.screens.length > 0 ? library : null);
      setScreens(nextScreens);
      setDisplays(parsed.displays);
      setActiveKey(
        nextScreens.find((screen) => screen.id === activeIdRef.current)?.key ??
          nextScreens[0]?.key ??
          null,
      );
      setSelectedKey(null);
      setSelectedChrome(null);
      if (nextPanels) {
        setPanels(nextPanels);
      }
    },
    [],
  );

  const applyLibraryResult = useCallback(
    (data: LibraryGetResult, preferred: string | null) => {
      applyLibraryDocument(data.library, data.panels);
      const target =
        preferred && data.panels.some((item) => item.entry_id === preferred)
          ? preferred
          : (data.panels[0]?.entry_id ?? null);
      entryRef.current = target;
      setEntryId(target);
      const targetPanel = data.panels.find((item) => item.entry_id === target);
      setStatus(targetPanel ? pickPanelState(targetPanel) : null);
    },
    [applyLibraryDocument],
  );

  const loadLibrary = useCallback(async () => {
    const client = hassRef.current;
    if (!client) {
      return;
    }
    const sequence = ++libraryLoadSeq.current;
    const data = await fetchLibrary(client);
    // An edit may have happened while the request was in flight, or a newer
    // refresh may have started; do not clobber the draft with a stale copy.
    if (sequence !== libraryLoadSeq.current || dirtyRef.current) {
      return;
    }
    applyLibraryResult(data, entryRef.current);
  }, [applyLibraryResult]);

  const refreshStatus = useCallback(async (target: string) => {
    const client = hassRef.current;
    if (!client) {
      return;
    }
    const data = await fetchLayout(client, target);
    if (entryRef.current === target) {
      setStatus(pickState(data));
    }
    setPanels((current) =>
      current.map((item) =>
        item.entry_id === target
          ? {
              ...item,
              ...pickState(data),
              has_layout: data.layout !== null,
            }
          : item,
      ),
    );
  }, []);

  useEffect(() => {
    const client = hassRef.current;
    if (!connection || !client) {
      return;
    }
    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const cachedRegistry = registryRef.current;
        const [
          libraryResult,
          registryResult,
          entityRows,
          deviceRows,
          areaRows,
        ] = await Promise.all([
          fetchLibrary(client),
          cachedRegistry
            ? Promise.resolve(cachedRegistry)
            : fetchRegistry(client),
          fetchEntityRegistry(client).catch(() => []),
          fetchDeviceRegistry(client).catch(() => []),
          fetchAreaRegistry(client).catch(() => []),
        ]);
        if (cancelled) {
          return;
        }
        registryRef.current = registryResult;
        setRegistry(registryResult);
        setEntityRegistry(entityRows);
        setDeviceRegistry(deviceRows);
        setAreaRegistry(areaRows);
        applyLibraryResult(libraryResult, entryRef.current);
      } catch (error) {
        if (!cancelled) {
          setNotice({ kind: "error", text: errorMessage(error) });
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [connection, applyLibraryResult]);

  useEffect(() => {
    const client = hassRef.current;
    if (!connection || !client) {
      return;
    }
    let unsubscribe: (() => void) | undefined;
    void subscribeLayout(client, (changed) => {
      void refreshStatus(changed);
    })
      .then((cleanup) => {
        unsubscribe = cleanup;
      })
      .catch((error: unknown) => {
        setNotice({ kind: "error", text: errorMessage(error) });
      });
    return () => unsubscribe?.();
  }, [connection, refreshStatus]);

  useEffect(() => {
    const client = hassRef.current;
    if (!connection || !client) {
      return;
    }
    let unsubscribe: (() => void) | undefined;
    void subscribeLibrary(client, () => {
      if (dirtyRef.current) {
        return;
      }
      void loadLibrary().catch((error: unknown) => {
        setNotice({ kind: "error", text: errorMessage(error) });
      });
    })
      .then((cleanup) => {
        unsubscribe = cleanup;
      })
      .catch((error: unknown) => {
        setNotice({ kind: "error", text: errorMessage(error) });
      });
    return () => unsubscribe?.();
  }, [connection, loadLibrary]);

  useEffect(() => {
    if (!dirty) {
      return;
    }
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const mutateActive = useCallback(
    (transform: (screen: DraftScreen) => DraftScreen) => {
      setScreens((current) =>
        current.map((screen) =>
          screen.key === activeScreen?.key ? transform(screen) : screen,
        ),
      );
      setDirty(true);
    },
    [activeScreen?.key],
  );

  const selectInstance = useCallback((key: string | null) => {
    setSelectedKey(key);
    setSelectedChrome(null);
  }, []);

  const selectChrome = useCallback(
    (slot: ChromeSlot | null) => {
      // The header is per-display; without a display there is nothing to
      // persist yet. The Palette offers "Create display" instead.
      if (slot === "header" && entryId && !displays[entryId]) {
        return;
      }
      setSelectedChrome(slot);
      setSelectedKey(null);
    },
    [displays, entryId],
  );

  const updateChrome = useCallback(
    (next: ChromeConfig) => {
      if (!entryId) {
        return;
      }
      setDisplays((current) => {
        const display = current[entryId];
        if (!display) {
          return current;
        }
        return {
          ...current,
          [entryId]: { ...display, header: next.header },
        };
      });
      setPanels((current) =>
        current.map((item) =>
          item.entry_id === entryId && item.display
            ? { ...item, display: { ...item.display, header: next.header } }
            : item,
        ),
      );
      setDirty(true);
    },
    [entryId],
  );

  const updateDisplay = useCallback(
    (next: DisplayConfig) => {
      if (!entryId) {
        return;
      }
      setDisplays((current) => ({ ...current, [entryId]: next }));
      setPanels((current) =>
        current.map((item) =>
          item.entry_id === entryId ? { ...item, display: next } : item,
        ),
      );
      setDirty(true);
    },
    [entryId],
  );

  const createDisplay = useCallback(() => {
    if (!entryId || !registry) {
      return;
    }
    const display = defaultDisplay(screens, registry);
    setDisplays((current) => ({ ...current, [entryId]: display }));
    setPanels((current) =>
      current.map((item) =>
        item.entry_id === entryId ? { ...item, display } : item,
      ),
    );
    setSelectedChrome("display");
    setDirty(true);
    setNotice({
      kind: "ok",
      text: "Created a display for this panel. Publish to send it.",
    });
  }, [entryId, registry, screens]);

  const removeDisplay = useCallback(async () => {
    const client = hassRef.current;
    if (!client || !entryId || saving) {
      return;
    }
    const target = entryId;
    const wasDirty = dirty;
    setSaving(true);
    setNotice(null);
    try {
      const result = await resetLibrary(client, target);
      setDisplays((current) => {
        const next = { ...current };
        delete next[target];
        return next;
      });
      if (result.panels) {
        setPanels(result.panels);
      } else {
        setPanels((current) =>
          current.map((item) =>
            item.entry_id === target
              ? { ...item, display: null, has_layout: false, is_reset: true }
              : item,
          ),
        );
      }
      if (result.library) {
        setSaved(result.library);
      }
      setDirty(wasDirty);
      setSelectedChrome(null);
      setSelectedKey(null);
      await refreshStatus(target);
      setNotice({
        kind: "ok",
        text: "Removed the display. The panel is back on its compiled-in layout until the next publish.",
      });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [dirty, entryId, refreshStatus, saving]);

  const updateScreenChrome = useCallback((key: string, patch: ScreenChrome) => {
    setScreens((current) =>
      current.map((screen) => {
        if (screen.key !== key) {
          return screen;
        }
        const next: ScreenChrome = { ...screen.chrome, ...patch };
        if (next.header === undefined) {
          delete next.header;
        }
        const clean: DraftScreen = { ...screen };
        if (next.header === undefined) {
          delete clean.chrome;
        } else {
          clean.chrome = next;
        }
        return clean;
      }),
    );
    setDirty(true);
  }, []);

  const updateInstance = useCallback(
    (key: string, rect: Rect) => {
      mutateActive((screen) => ({
        ...screen,
        instances: screen.instances.map((instance) =>
          instance.key === key ? { ...instance, ...rect } : instance,
        ),
      }));
    },
    [mutateActive],
  );

  const updateBinding = useCallback(
    (key: string, slot: string, subject: string | null) => {
      mutateActive((screen) => ({
        ...screen,
        instances: screen.instances.map((instance) => {
          if (instance.key !== key) {
            return instance;
          }
          const bindings = { ...(instance.bindings ?? {}) };
          if (subject) {
            bindings[slot] = subject;
          } else {
            delete bindings[slot];
          }
          return { ...instance, bindings };
        }),
      }));
    },
    [mutateActive],
  );

  const updateCard = useCallback(
    (key: string, patch: Partial<DraftInstance>) => {
      mutateActive((screen) => ({
        ...screen,
        instances: screen.instances.map((instance) =>
          instance.key === key ? { ...instance, ...patch } : instance,
        ),
      }));
    },
    [mutateActive],
  );

  const addComponent = useCallback(
    (name: string, atX?: number, atY?: number) => {
      if (!registry || !activeScreen) {
        return;
      }
      const component = registry.components.find((item) => item.name === name);
      if (!component || component.pinned || !component.placeable) {
        return;
      }
      const size = sizeOf(component);
      const rect =
        atX !== undefined && atY !== undefined
          ? { x: atX, y: atY, ...size }
          : findFreeSpot(component, activeScreen.instances, registry, visibleChrome);
      const instance = makeInstance(component, registry, rect);
      mutateActive((screen) => ({
        ...screen,
        instances: [...screen.instances, instance],
      }));
      setSelectedKey(instance.key);
    },
    [registry, activeScreen, mutateActive, visibleChrome],
  );

  const addPreset = useCallback(() => {
    if (!registry || !activeScreen) {
      return;
    }
    const additions = presetFor(
      registry,
      activeScreen.instances,
      visibleChrome,
    );
    if (additions.length === 0) {
      setNotice({
        kind: "warn",
        text: "The home cards are unavailable or there is no room left on this screen.",
      });
      return;
    }
    mutateActive((screen) => ({
      ...screen,
      instances: [...screen.instances, ...additions],
    }));
    setNotice({
      kind: "ok",
      text: `Added ${additions.length} home card${additions.length === 1 ? "" : "s"}.`,
    });
  }, [registry, activeScreen, mutateActive, visibleChrome]);

  const deleteInstance = useCallback(
    (key: string) => {
      mutateActive((screen) => ({
        ...screen,
        instances: screen.instances.filter((instance) => instance.key !== key),
      }));
      setSelectedKey(null);
    },
    [mutateActive],
  );

  const duplicateInstance = useCallback(
    (key: string) => {
      if (!registry || !activeScreen) {
        return;
      }
      const original = activeScreen.instances.find(
        (instance) => instance.key === key,
      );
      if (!original || original.pinned) {
        return;
      }
      const metrics = chromeMetrics(registry, visibleChrome);
      const rect = instanceRect(original);
      const bottom = registry.limits.panel_height - metrics.bottom;
      const copy: DraftInstance = {
        ...original,
        key: uid("instance"),
        ...(componentSupportsEntity(original.component)
          ? { id: newCardId() }
          : {}),
        x: clamp(rect.x + 16, 0, registry.limits.panel_width - rect.w),
        y: clamp(rect.y + 16, metrics.top, bottom - rect.h),
        bindings: { ...(original.bindings ?? {}) },
      };
      mutateActive((screen) => ({
        ...screen,
        instances: [...screen.instances, copy],
      }));
      setSelectedKey(copy.key);
      setSelectedChrome(null);
    },
    [registry, activeScreen, mutateActive, visibleChrome],
  );

  const nudge = useCallback(
    (dx: number, dy: number) => {
      if (!registry || !activeScreen || !selectedKey) {
        return;
      }
      const instance = activeScreen.instances.find(
        (item) => item.key === selectedKey,
      );
      if (!instance || instance.pinned) {
        return;
      }
      const metrics = chromeMetrics(registry, visibleChrome);
      const rect = instanceRect(instance);
      const bottom = registry.limits.panel_height - metrics.bottom;
      updateInstance(selectedKey, {
        ...rect,
        x: clamp(rect.x + dx, 0, registry.limits.panel_width - rect.w),
        y: clamp(rect.y + dy, metrics.top, bottom - rect.h),
      });
    },
    [registry, activeScreen, selectedKey, updateInstance, visibleChrome],
  );

  const addScreen = useCallback(() => {
    if (!registry || screens.length >= maxDisplayScreens(registry)) {
      return;
    }
    const screen = createBlankScreen(nextScreenId(screens));
    setScreens((current) => [...current, screen]);
    if (entryId) {
      setDisplays((current) => {
        const display = current[entryId];
        if (!display || display.order.length >= maxDisplayScreens(registry)) {
          return current;
        }
        return {
          ...current,
          [entryId]: { ...display, order: [...display.order, screen.id] },
        };
      });
    }
    setActiveKey(screen.key);
    setSelectedKey(null);
    setSelectedChrome(null);
    setDirty(true);
  }, [registry, screens, entryId]);

  const renameScreen = useCallback(
    (key: string, id: string) => {
      const currentId = screens.find((screen) => screen.key === key)?.id;
      // Keep the last non-empty id so clearing the field while typing does
      // not lose the remap source for the eventual new id.
      const previous = screenIdHistory.current[key] ?? currentId;
      if (id) {
        screenIdHistory.current[key] = id;
      }
      setScreens((current) =>
        current.map((screen) => {
          const renamed =
            screen.key === key ? { ...screen, id } : screen;
          if (!previous || !id || previous === id) {
            return renamed;
          }
          return {
            ...renamed,
            instances: renamed.instances.map((instance) =>
              instance.action_target === previous
                ? { ...instance, action_target: id }
                : instance,
            ),
          };
        }),
      );
      if (previous && id && previous !== id) {
        setDisplays((current) => {
          let changed = false;
          const next: Record<string, DisplayConfig> = {};
          for (const [panelId, display] of Object.entries(current)) {
            const order = display.order.map((item) =>
              item === previous ? id : item,
            );
            const home = display.home === previous ? id : display.home;
            if (
              home !== display.home ||
              order.some((item, index) => item !== display.order[index])
            ) {
              next[panelId] = { ...display, order, home };
              changed = true;
            } else {
              next[panelId] = display;
            }
          }
          return changed ? next : current;
        });
      }
      setDirty(true);
    },
    [screens],
  );

  const deleteScreen = useCallback(
    (key: string) => {
      if (screens.length <= 1) {
        return;
      }
      if (!window.confirm("Delete this screen and its cards?")) {
        return;
      }
      const index = screens.findIndex((screen) => screen.key === key);
      const removed = screens[index];
      delete screenIdHistory.current[key];
      const remaining = screens.filter((screen) => screen.key !== key);
      setScreens(
        remaining.map((screen) => ({
          ...screen,
          instances: screen.instances.map((instance) =>
            removed && instance.action_target === removed.id
              ? {
                  ...instance,
                  action:
                    instance.action === "navigate"
                      ? undefined
                      : instance.action,
                  action_target: undefined,
                }
              : instance,
          ),
        })),
      );
      if (removed) {
        setDisplays((current) => {
          const next: Record<string, DisplayConfig> = {};
          for (const [panelId, display] of Object.entries(current)) {
            const order = display.order.filter((id) => id !== removed.id);
            if (order.length === 0) {
              const fallback = remaining[0]?.id;
              if (fallback) {
                order.push(fallback);
              }
            }
            const home = order.includes(display.home)
              ? display.home
              : order.includes("home")
                ? "home"
                : (order[0] ?? "");
            next[panelId] = { ...display, order, home };
          }
          return next;
        });
      }
      if (activeKey === key) {
        const next = remaining[Math.max(0, index - 1)];
        setActiveKey(next?.key ?? null);
        setSelectedKey(null);
        setSelectedChrome(null);
      }
      setDirty(true);
    },
    [screens, activeKey],
  );

  const duplicateScreen = useCallback(
    (key: string) => {
      if (!registry || screens.length >= maxDisplayScreens(registry)) {
        return;
      }
      const source = screens.find((screen) => screen.key === key);
      if (!source) {
        return;
      }
      const copy: DraftScreen = {
        key: uid("screen"),
        id: nextScreenId(screens),
        instances: source.instances.map((instance) => ({
          ...instance,
          key: uid("instance"),
          ...(componentSupportsEntity(instance.component)
            ? { id: newCardId() }
            : {}),
          bindings: { ...(instance.bindings ?? {}) },
        })),
        ...(source.chrome ? { chrome: { ...source.chrome } } : {}),
      };
      screenIdHistory.current[copy.key] = copy.id;
      const index = screens.findIndex((screen) => screen.key === key);
      setScreens((current) => [
        ...current.slice(0, index + 1),
        copy,
        ...current.slice(index + 1),
      ]);
      if (entryId) {
        setDisplays((current) => {
          const display = current[entryId];
          if (!display || display.order.length >= maxDisplayScreens(registry)) {
            return current;
          }
          return {
            ...current,
            [entryId]: { ...display, order: [...display.order, copy.id] },
          };
        });
      }
      setActiveKey(copy.key);
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
    },
    [registry, screens, entryId],
  );

  const publish = useCallback(async () => {
    const client = hassRef.current;
    if (!client || !registry || !entryId || !panel || saving) {
      return;
    }
    if (registryMismatch) {
      setNotice({
        kind: "error",
        text:
          "The panel runs a different component set. Update the panel " +
          "firmware before publishing this layout.",
      });
      return;
    }
    const errors = validateLibrary(screens, displays, registry);
    if (errors.length > 0) {
      setNotice({ kind: "error", text: errors[0] });
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const library = toLibrary(
        screens,
        displays,
        saved?.revision ?? 0,
        registry,
      );
      const result = await saveLibrary(client, library);
      applyLibraryDocument(result.library, result.panels);
      setDirty(false);
      await refreshStatus(entryId);
      const assigned = result.panels.filter((item) =>
        Boolean(result.library.displays[item.entry_id]),
      );
      const pushed = assigned
        .filter((item) => result.results[item.entry_id]?.pushed)
        .map((item) => item.name);
      const stored = assigned
        .filter((item) => !result.results[item.entry_id]?.pushed)
        .map((item) => item.name);
      const unassigned = result.panels
        .filter((item) => !result.library.displays[item.entry_id])
        .map((item) => item.name);
      const parts = [`Published library revision ${result.library.revision}.`];
      if (pushed.length > 0) {
        parts.push(`Pushed to ${pushed.join(", ")}.`);
      }
      if (stored.length > 0) {
        parts.push(`Stored for ${stored.join(", ")} (offline).`);
      }
      if (unassigned.length > 0) {
        parts.push(
          `${unassigned.join(", ")} reset to the compiled-in layout (no display).`,
        );
      }
      if (pushed.length + stored.length + unassigned.length === 0) {
        parts.push("No paired panels to update.");
      }
      setNotice({ kind: "ok", text: parts.join(" ") });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [
    registry,
    entryId,
    panel,
    saving,
    registryMismatch,
    screens,
    displays,
    saved?.revision,
    applyLibraryDocument,
    refreshStatus,
  ]);

  const resetAll = useCallback(async () => {
    const client = hassRef.current;
    if (!client || saving) {
      return;
    }
    if (
      !window.confirm(
        "Reset the shared library? Every panel returns to its compiled-in layout and all screens and display assignments are discarded.",
      )
    ) {
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const result = await resetLibrary(client);
      const fresh = blankScreens();
      setScreens(fresh);
      setDisplays({});
      setActiveKey(fresh[0]?.key ?? null);
      setSelectedKey(null);
      setSelectedChrome(null);
      setSaved(
        result.library && (result.library.screens?.length ?? 0) > 0
          ? result.library
          : null,
      );
      if (result.panels) {
        setPanels(result.panels);
      } else {
        setPanels((current) =>
          current.map((item) => ({
            ...item,
            display: null,
            has_layout: false,
            is_reset: true,
          })),
        );
      }
      setDirty(false);
      const target = entryRef.current;
      if (target) {
        await refreshStatus(target);
      }
      setNotice({
        kind: "ok",
        text: "Library cleared. Every panel is back on its compiled-in layout.",
      });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [refreshStatus, saving]);

  const choosePanel = useCallback(
    (next: string) => {
      if (next === entryId || !registry) {
        return;
      }
      setEntryId(next);
      entryRef.current = next;
      setSelectedKey(null);
      setSelectedChrome(null);
      setNotice(null);
      const target = panels.find((item) => item.entry_id === next);
      setStatus(target ? pickPanelState(target) : null);
    },
    [entryId, registry, panels],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void publish();
        return;
      }
      const target = event.target as HTMLElement | null;
      const path =
        typeof event.composedPath === "function" ? event.composedPath() : [];
      const editing =
        path.some(
          (node) =>
            node instanceof HTMLElement &&
            ["INPUT", "SELECT", "TEXTAREA"].includes(node.tagName),
        ) ||
        Boolean(
          target &&
            ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName),
        );
      if (editing || saving) {
        return;
      }
      if (event.key === "Escape") {
        setSelectedKey(null);
        setSelectedChrome(null);
        return;
      }
      if (!selectedKey) {
        return;
      }
      if (event.key === "Delete") {
        event.preventDefault();
        deleteInstance(selectedKey);
        return;
      }
      const step = event.shiftKey ? 1 : 8;
      const moves: Record<string, [number, number]> = {
        ArrowLeft: [-step, 0],
        ArrowRight: [step, 0],
        ArrowUp: [0, -step],
        ArrowDown: [0, step],
      };
      const move = moves[event.key];
      if (move) {
        event.preventDefault();
        nudge(move[0], move[1]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [publish, selectedKey, deleteInstance, nudge, saving]);

  if (!hass) {
    return (
      <div className="hp-app">
        <div className="hp-empty">
          <ha-icon icon="mdi:loading" />
          <h2>Connecting to Home Assistant…</h2>
        </div>
      </div>
    );
  }

  if (loading && !registry) {
    return (
      <div className="hp-app">
        <div className="hp-empty">
          <ha-icon icon="mdi:view-dashboard-edit" />
          <h2>Loading the panel editor…</h2>
        </div>
      </div>
    );
  }

  if (panels.length === 0) {
    return (
      <div className="hp-app">
        <div className="hp-empty">
          <ha-icon icon="mdi:tablet-dashboard" />
          <h2>No paired panels</h2>
          <p>
            Pair a Habi Panel first, then return here to compose its screens.
          </p>
        </div>
      </div>
    );
  }

  const instances = activeScreen?.instances.filter((item) => !item.pinned) ?? [];
  const overlapCount = overlapKeys.size;
  const registryLabel = registry?.registry_version ?? "…";
  const maxScreens = registry ? maxDisplayScreens(registry) : 8;
  const mismatchText =
    "This panel reports registry " +
    `${status?.registry_version ?? "unknown"} but the editor uses ${registryLabel}. ` +
    "Update the panel firmware before publishing.";

  return (
    <div className="hp-app">
      <header className="hp-toolbar">
        <div className="hp-brand">
          <ha-icon icon="mdi:view-dashboard-edit" />
          <div>
            <div className="hp-brand-title">Panel layout</div>
            <div className="hp-brand-sub">
              {panel?.name ?? "Habi Panel"}
              {panels.length > 1 ? "" : " · WYSIWYG editor"}
            </div>
          </div>
        </div>

        {panels.length > 1 ? (
          <select
            className="hp-select"
            value={entryId ?? ""}
            onChange={(event) => choosePanel(event.target.value)}
            aria-label="Panel"
            disabled={saving}
          >
            {panels.map((item) => (
              <option value={item.entry_id} key={item.entry_id}>
                {item.name}
                {item.connected ? "" : " (offline)"}
              </option>
            ))}
          </select>
        ) : null}

        <span className="hp-status">
          <span
            className={`hp-dot ${
              status?.connected ? "online" : "offline"
            }`}
          />
          {status?.connected ? "Panel online" : "Panel offline"}
        </span>
        {dirty ? (
          <span className="hp-status">
            <span className="hp-dot dirty" />
            Unsaved changes
          </span>
        ) : null}

        <span className="hp-spacer" />

        <label className="hp-zoom">
          Zoom
          <input
            type="range"
            min={50}
            max={125}
            step={5}
            value={Math.round(zoom * 100)}
            onChange={(event) => setZoom(Number(event.target.value) / 100)}
          />
          <span>{Math.round(zoom * 100)}%</span>
        </label>
        <button
          className={`hp-button small ${showGrid ? "" : "ghost"}`}
          onClick={() => setShowGrid((value) => !value)}
          title="Toggle the 8 px grid"
        >
          Grid
        </button>
        <button
          className="hp-button small danger"
          onClick={() => void resetAll()}
          disabled={saving || !registry}
        >
          Reset library
        </button>
        <button
          className="hp-button primary"
          onClick={() => void publish()}
          disabled={saving || !activeScreen || registryMismatch}
        >
          {saving ? "Publishing…" : "Publish"}
        </button>
      </header>

      {notice ? (
        <div className={`hp-banner ${notice.kind}`}>
          <ha-icon
            icon={
              notice.kind === "error"
                ? "mdi:alert-circle"
                : notice.kind === "warn"
                  ? "mdi:alert"
                  : "mdi:check-circle"
            }
          />
          <span>{notice.text}</span>
          <button
            className="hp-button small ghost"
            onClick={() => setNotice(null)}
          >
            Dismiss
          </button>
        </div>
      ) : null}

      {registryMismatch ? (
        <div className="hp-banner warn">
          <ha-icon icon="mdi:alert" />
          <span>{mismatchText}</span>
        </div>
      ) : null}

      {registry && activeScreen ? (
        <div className={`hp-workspace${saving ? " saving" : ""}`} inert={saving}>
          <Palette
            registry={registry}
            chrome={chrome}
            display={selectedDisplay}
            selectedChrome={selectedChrome}
            onChromeChange={updateChrome}
            onSelectChrome={selectChrome}
            onCreateDisplay={createDisplay}
            onAdd={(name) => addComponent(name)}
            onPreset={addPreset}
            disabled={saving}
          />

          <section className="hp-center">
            <div className="hp-screenbar">
              {screens.map((screen) => {
                const inDisplay =
                  !selectedDisplay || selectedDisplay.order.includes(screen.id);
                const isHome = selectedDisplay?.home === screen.id;
                return (
                  <button
                    key={screen.key}
                    className={`hp-tab ${
                      screen.key === activeScreen.key ? "active" : ""
                    } ${inDisplay ? "" : "off-display"}`}
                    title={
                      inDisplay
                        ? isHome
                          ? "Home screen in this display"
                          : "In this panel's display"
                        : "Not in this panel's display; reachable through card actions"
                    }
                    onClick={() => {
                      setActiveKey(screen.key);
                      setSelectedKey(null);
                      setSelectedChrome(null);
                    }}
                  >
                    {screen.id}
                    {isHome ? " ★" : ""}
                  </button>
                );
              })}
              <button
                className="hp-button small ghost"
                onClick={addScreen}
                disabled={saving || screens.length >= maxScreens}
              >
                + Screen
              </button>
            </div>

            <Canvas
              registry={registry}
              chrome={chrome}
              screenChrome={activeScreen.chrome}
              instances={activeScreen.instances}
              entities={entities}
              panelAreaId={panelAreaId}
              selectedKey={selectedKey}
              selectedChrome={selectedChrome}
              overlapKeys={overlapKeys}
              zoom={zoom}
              showGrid={showGrid}
              onSelect={selectInstance}
              onSelectChrome={selectChrome}
              onUpdate={updateInstance}
              onAdd={addComponent}
              onDuplicate={duplicateInstance}
            />
          </section>

          <Inspector
            registry={registry}
            screen={activeScreen}
            instance={selectedInstance}
            component={selectedComponent}
            chrome={chrome}
            display={selectedDisplay}
            selectedChrome={selectedChrome}
            screens={screens}
            entities={entities}
            panelAreaId={panelAreaId}
            overlaps={selectedKey !== null && overlapKeys.has(selectedKey)}
            onUpdate={updateInstance}
            onCardChange={updateCard}
            onBinding={updateBinding}
            onChromeChange={updateChrome}
            onDisplayChange={updateDisplay}
            onCreateDisplay={createDisplay}
            onRemoveDisplay={() => void removeDisplay()}
            onScreenChromeChange={updateScreenChrome}
            onSelectChrome={selectChrome}
            onDelete={deleteInstance}
            onDuplicate={duplicateInstance}
            onRenameScreen={renameScreen}
            onDuplicateScreen={duplicateScreen}
            onDeleteScreen={deleteScreen}
            onPreset={addPreset}
          />
        </div>
      ) : (
        <div className="hp-empty">
          <ha-icon icon="mdi:view-dashboard-edit" />
          <h2>{loading ? "Loading library…" : "No screen selected"}</h2>
        </div>
      )}

      <footer className="hp-footer">
        <span>
          Registry <strong>{registryLabel}</strong>
        </span>
        <span>
          Panel registry{" "}
          <strong>{status?.registry_version ?? "not reported"}</strong>
        </span>
        <span>
          Library <strong>{saved ? `r${saved.revision}` : "none"}</strong>
        </span>
        <span>
          Screens <strong>{screens.length}</strong>
        </span>
        <span>
          Displays <strong>{Object.keys(displays).length}</strong>
        </span>
        <span>
          Display{" "}
          <strong>
            {selectedDisplay
              ? `${selectedDisplay.order.length} screens · home ${selectedDisplay.home}`
              : "none"}
          </strong>
        </span>
        <span>
          Applied{" "}
          <strong>
            {status?.applied_revision != null
              ? `r${status.applied_revision}`
              : "not reported"}
          </strong>
        </span>
        <span>
          Cards <strong>{instances.length}</strong>
        </span>
        <span>
          Overlaps <strong>{overlapCount > 0 ? overlapCount : "none"}</strong>
        </span>
        {status?.health ? (
          <span>
            Health <strong>{status.health}</strong>
          </span>
        ) : null}
        {!saved && !dirty ? (
          <span>
            No library stored — publish to replace the panel's compiled-in
            layout.
          </span>
        ) : null}
        {status?.last_validation_error ? (
          <span style={{ color: "var(--error-color, #e07a6a)" }}>
            Last error: {status.last_validation_error}
          </span>
        ) : null}
      </footer>
    </div>
  );
}
