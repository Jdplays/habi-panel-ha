import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  errorMessage,
  fetchAreaRegistry,
  fetchDeviceRegistry,
  fetchEntityRegistry,
  fetchLayout,
  fetchPanels,
  fetchRegistry,
  resetLayout,
  saveLayout,
  subscribeLayout,
} from "./api";
import { Canvas } from "./components/Canvas";
import { Inspector, findComponent } from "./components/Inspector";
import { Palette } from "./components/Palette";
import {
  blankScreens,
  chromeMetrics,
  chromeTabLabel,
  chromeVisible,
  clamp,
  createBlankScreen,
  defaultChrome,
  defaultTabIcon,
  findFreeSpot,
  fromDocument,
  instanceRect,
  makeInstance,
  nextScreenId,
  overlaps,
  presetFor,
  sizeOf,
  toDocument,
  uid,
  validateDraft,
} from "./model";
import type {
  AreaRegistryEntry,
  ChromeConfig,
  ChromeSlot,
  DeviceRegistryEntry,
  DraftInstance,
  DraftScreen,
  EntityInfo,
  EntityRegistryEntry,
  Hass,
  LayoutDocument,
  LayoutGetResult,
  LayoutState,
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

export function App({ hass }: { hass?: Hass }) {
  const connection = hass?.connection;
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [entryId, setEntryId] = useState<string | null>(null);
  const [status, setStatus] = useState<LayoutState | null>(null);
  const [screens, setScreens] = useState<DraftScreen[]>([]);
  const [chrome, setChrome] = useState<ChromeConfig>(() => defaultChrome());
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [selectedChrome, setSelectedChrome] = useState<ChromeSlot | null>(null);
  const [saved, setSaved] = useState<LayoutDocument | null>(null);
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
  const dirtyRef = useRef(false);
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

  const loadPanel = useCallback(async (target: string) => {
    const client = hassRef.current;
    if (!client) {
      return;
    }
    const data = await fetchLayout(client, target);
    const emptyScreens = blankScreens();
    const parsed = data.layout
      ? fromDocument(data.layout)
      : { screens: emptyScreens, chrome: defaultChrome(emptyScreens) };
    setSaved(data.layout);
    setStatus(pickState(data));
    setScreens(parsed.screens);
    setChrome(parsed.chrome);
    setActiveKey(parsed.screens[0]?.key ?? null);
    setSelectedKey(null);
    setSelectedChrome(null);
    setDirty(false);
  }, []);

  const refreshStatus = useCallback(async (target: string) => {
    const client = hassRef.current;
    if (!client) {
      return;
    }
    const data = await fetchLayout(client, target);
    setStatus(pickState(data));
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
          panelResult,
          registryResult,
          entityRows,
          deviceRows,
          areaRows,
        ] = await Promise.all([
          fetchPanels(client),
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
        setPanels(panelResult.entries);
        setEntityRegistry(entityRows);
        setDeviceRegistry(deviceRows);
        setAreaRegistry(areaRows);
        const target =
          entryRef.current ?? panelResult.entries[0]?.entry_id ?? null;
        entryRef.current = target;
        setEntryId(target);
        if (target) {
          await loadPanel(target);
        } else {
          setScreens([]);
          setActiveKey(null);
        }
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
  }, [connection, loadPanel]);

  useEffect(() => {
    const client = hassRef.current;
    if (!connection || !client || !entryId) {
      return;
    }
    let unsubscribe: (() => void) | undefined;
    void subscribeLayout(client, (changed) => {
      if (changed !== entryRef.current) {
        return;
      }
      if (dirtyRef.current) {
        void refreshStatus(changed);
      } else if (registryRef.current) {
        void loadPanel(changed);
      }
    })
      .then((cleanup) => {
        unsubscribe = cleanup;
      })
      .catch((error: unknown) => {
        setNotice({ kind: "error", text: errorMessage(error) });
      });
    return () => unsubscribe?.();
  }, [connection, entryId, loadPanel, refreshStatus]);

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

  const selectChrome = useCallback((slot: ChromeSlot | null) => {
    setSelectedChrome(slot);
    setSelectedKey(null);
  }, []);

  const updateChrome = useCallback((next: ChromeConfig) => {
    setChrome(next);
    setDirty(true);
  }, []);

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
        if (next.footer === undefined) {
          delete next.footer;
        }
        const clean: DraftScreen = { ...screen };
        if (next.header === undefined && next.footer === undefined) {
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
    if (!registry || screens.length >= registry.limits.max_screens) {
      return;
    }
    const screen = createBlankScreen(nextScreenId(screens));
    setScreens((current) => [...current, screen]);
    if (
      chrome.footer.enabled &&
      chrome.footer.tabs.length < registry.limits.max_chrome_tabs
    ) {
      updateChrome({
        ...chrome,
        footer: {
          ...chrome.footer,
          tabs: [
            ...chrome.footer.tabs,
            {
              label: chromeTabLabel(screen.id),
              target: screen.id,
              icon: defaultTabIcon(screen.id),
            },
          ],
        },
      });
    }
    setActiveKey(screen.key);
    setSelectedKey(null);
    setSelectedChrome(null);
    setDirty(true);
  }, [registry, screens, chrome, updateChrome]);

  const renameScreen = useCallback(
    (key: string, id: string) => {
      const previous = screens.find((screen) => screen.key === key)?.id;
      setScreens((current) =>
        current.map((screen) => (screen.key === key ? { ...screen, id } : screen)),
      );
      if (previous && id && previous !== id) {
        updateChrome({
          ...chrome,
          footer: {
            ...chrome.footer,
            tabs: chrome.footer.tabs.map((tab) =>
              tab.target === previous ? { ...tab, target: id } : tab,
            ),
          },
        });
      }
      setDirty(true);
    },
    [screens, chrome, updateChrome],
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
      const remaining = screens.filter((screen) => screen.key !== key);
      setScreens(remaining);
      if (removed) {
        updateChrome({
          ...chrome,
          footer: {
            ...chrome.footer,
            tabs: chrome.footer.tabs.filter(
              (tab) => tab.target !== removed.id,
            ),
          },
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
    [screens, activeKey, chrome, updateChrome],
  );

  const duplicateScreen = useCallback(
    (key: string) => {
      if (!registry || screens.length >= registry.limits.max_screens) {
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
          bindings: { ...(instance.bindings ?? {}) },
        })),
        ...(source.chrome ? { chrome: { ...source.chrome } } : {}),
      };
      const index = screens.findIndex((screen) => screen.key === key);
      setScreens((current) => [
        ...current.slice(0, index + 1),
        copy,
        ...current.slice(index + 1),
      ]);
      setActiveKey(copy.key);
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
    },
    [registry, screens],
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
    const errors = validateDraft(screens, registry, chrome);
    if (errors.length > 0) {
      setNotice({ kind: "error", text: errors[0] });
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const document = toDocument(screens, saved, panel.device_id, chrome);
      const result = await saveLayout(client, entryId, document);
      setSaved(result.layout);
      setDirty(false);
      const data = await fetchLayout(client, entryId);
      setStatus(pickState(data));
      setPanels((current) =>
        current.map((item) =>
          item.entry_id === entryId
            ? { ...item, ...pickState(data), has_layout: true, is_reset: false }
            : item,
        ),
      );
      setNotice({
        kind: "ok",
        text: result.pushed
          ? `Published revision ${result.layout.revision} to the panel.`
          : `Stored revision ${result.layout.revision}. The panel is offline (or on another registry) and will receive it when it connects.`,
      });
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
    saved,
    chrome,
  ]);

  const reset = useCallback(async () => {
    const client = hassRef.current;
    if (!client || !registry || !entryId || saving) {
      return;
    }
    if (
      !window.confirm(
        "Reset this panel to its compiled-in default layout? The stored document will be discarded.",
      )
    ) {
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const result = await resetLayout(client, entryId);
      const fresh = blankScreens();
      setScreens(fresh);
      setChrome(defaultChrome(fresh));
      setActiveKey(fresh[0]?.key ?? null);
      setSelectedKey(null);
      setSelectedChrome(null);
      setSaved(null);
      setDirty(false);
      const data = await fetchLayout(client, entryId);
      setStatus(pickState(data));
      setPanels((current) =>
        current.map((item) =>
          item.entry_id === entryId
            ? { ...item, ...pickState(data), has_layout: false, is_reset: true }
            : item,
        ),
      );
      setNotice({
        kind: "ok",
        text: result.pushed
          ? "Reset sent. The panel is back on its compiled-in layout."
          : "Reset stored. The panel will return to its compiled-in layout when it connects.",
      });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [registry, entryId, saving]);

  const choosePanel = useCallback(
    async (next: string) => {
      if (next === entryId || !registry) {
        return;
      }
      if (dirty && !window.confirm("Discard unsaved changes?")) {
        return;
      }
      setEntryId(next);
      entryRef.current = next;
      setLoading(true);
      setNotice(null);
      try {
        await loadPanel(next);
      } catch (error) {
        setNotice({ kind: "error", text: errorMessage(error) });
      } finally {
        setLoading(false);
      }
    },
    [entryId, registry, dirty, loadPanel],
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
      if (editing) {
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
  }, [publish, selectedKey, deleteInstance, nudge]);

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
            onChange={(event) => void choosePanel(event.target.value)}
            aria-label="Panel"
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
          onClick={() => void reset()}
          disabled={saving || !registry}
        >
          Reset to default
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
        <div className="hp-workspace">
          <Palette
            registry={registry}
            chrome={chrome}
            selectedChrome={selectedChrome}
            onChromeChange={updateChrome}
            onSelectChrome={selectChrome}
            onAdd={(name) => addComponent(name)}
            onPreset={addPreset}
            disabled={saving}
          />

          <section className="hp-center">
            <div className="hp-screenbar">
              {screens.map((screen) => (
                <button
                  key={screen.key}
                  className={`hp-tab ${
                    screen.key === activeScreen.key ? "active" : ""
                  }`}
                  onClick={() => {
                    setActiveKey(screen.key);
                    setSelectedKey(null);
                    setSelectedChrome(null);
                  }}
                >
                  {screen.id}
                </button>
              ))}
              <button
                className="hp-button small ghost"
                onClick={addScreen}
                disabled={
                  saving || screens.length >= registry.limits.max_screens
                }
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
            selectedChrome={selectedChrome}
            screens={screens}
            entities={entities}
            panelAreaId={panelAreaId}
            overlaps={selectedKey !== null && overlapKeys.has(selectedKey)}
            onUpdate={updateInstance}
            onCardChange={updateCard}
            onBinding={updateBinding}
            onChromeChange={updateChrome}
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
          <h2>{loading ? "Loading layout…" : "No screen selected"}</h2>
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
          Saved <strong>{saved ? `r${saved.revision}` : "none"}</strong>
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
            No document stored — publish to replace the panel's compiled-in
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
