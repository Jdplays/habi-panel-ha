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
  testMode,
} from "./api";
import { ScopeBadge } from "./components/Badges";
import { Canvas } from "./components/Canvas";
import { DisplaysWorkspace } from "./components/DisplaysWorkspace";
import { Inspector, findComponent } from "./components/Inspector";
import { Palette } from "./components/Palette";
import { ScreensWorkspace } from "./components/ScreensWorkspace";
import {
  blankScreens,
  chromeMetrics,
  chromeVisible,
  clamp,
  cloneDraftScreen,
  componentSupportsEntity,
  createBlankScreen,
  createModeFromBase,
  createRule as createScreenRule,
  defaultChrome,
  defaultDisplay,
  deleteMode as removeScreenMode,
  deleteRule as removeScreenRule,
  displayReachable,
  duplicateMode as cloneScreenMode,
  ensureCardId,
  findFreeSpot,
  fromLibrary,
  instanceRect,
  makeInstance,
  maxDisplayScreens,
  maxLibraryScreens,
  MAX_MODE_TRANSITION_MS,
  MAX_SCREEN_MODES,
  MAX_SCREEN_RULES,
  MIN_MODE_TRANSITION_MS,
  modeCardRect,
  navTargetAllowed,
  navTargets,
  newCardId,
  overlaps,
  presetFor,
  pruneDisplayRules,
  pruneScreenModeCard,
  resetModeCard,
  sanitizeModeId,
  screenUsage,
  setModeRect,
  setModeVisibility,
  sizeOf,
  toLibrary,
  uid,
  uniqueDisplayId,
  uniqueModeId,
  uniqueScreenId,
  updateRule as patchScreenRule,
  validateLibrary,
  type ScreenFilter,
} from "./model";
import type {
  AreaRegistryEntry,
  ChromeConfig,
  ChromeSlot,
  DeviceRegistryEntry,
  DisplayConfig,
  DraftInstance,
  DraftScreen,
  DynamicRule,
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
  ScreenScope,
} from "./types";

const DOMAIN = "habi_panel";

type Workspace = "screens" | "displays";

interface EditorState {
  screenKey: string;
  displayId: string | null;
}

interface Notice {
  kind: "ok" | "warn" | "error";
  text: string;
}

function pickLayoutState(result: LayoutGetResult): LayoutState {
  return {
    connected: result.connected,
    applied_revision: result.applied_revision,
    registry_version: result.registry_version,
    health: result.health,
    last_validation_error: result.last_validation_error,
  };
}

function cloneScopeError(
  source: DraftScreen,
  scope: ScreenScope,
  ownerDisplayId: string | undefined,
  screens: DraftScreen[],
): string | null {
  const byId = new Map(screens.map((screen) => [screen.id, screen]));
  const pseudo: Pick<DraftScreen, "scope" | "owner_display_id"> = {
    scope,
    owner_display_id: ownerDisplayId,
  };
  for (const targetId of navTargets(source)) {
    const target = byId.get(targetId);
    if (!target || target.archived) {
      return `"${source.id}" navigates to a screen that is no longer available.`;
    }
    if (!navTargetAllowed(pseudo, target)) {
      return scope === "global"
        ? `"${source.id}" navigates to local screen "${target.id}", so it cannot become global.`
        : `"${source.id}" navigates to a screen outside this display.`;
    }
  }
  return null;
}

function restoreScopeError(
  source: DraftScreen,
  displayId: string,
  screens: DraftScreen[],
): string | null {
  const byId = new Map(screens.map((screen) => [screen.id, screen]));
  for (const targetId of navTargets(source)) {
    const target = byId.get(targetId);
    if (!target || target.archived) {
      return `"${source.id}" navigates to a screen that is no longer available.`;
    }
    if (
      target.scope === "local" &&
      target.owner_display_id !== displayId
    ) {
      return `"${source.id}" navigates to local screen "${target.id}" owned by another display.`;
    }
  }
  return null;
}

export function App({ hass }: { hass?: Hass }) {
  const connection = hass?.connection;
  const [registry, setRegistry] = useState<Registry | null>(null);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [screens, setScreens] = useState<DraftScreen[]>([]);
  const [displays, setDisplays] = useState<Record<string, DisplayConfig>>({});
  const [saved, setSaved] = useState<LibraryDocument | null>(null);
  const [workspace, setWorkspace] = useState<Workspace>("screens");
  const [filter, setFilter] = useState<ScreenFilter>("all");
  const [selectedDisplayId, setSelectedDisplayId] = useState<string | null>(
    null,
  );
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [selectedChrome, setSelectedChrome] = useState<ChromeSlot | null>(null);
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
  const [activeMode, setActiveMode] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState(false);
  const [testingMode, setTestingMode] = useState<string | null>(null);

  const registryRef = useRef<Registry | null>(null);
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

  const activeScreen =
    screens.find((screen) => screen.key === editor?.screenKey) ?? null;
  const contextDisplay =
    editor?.displayId && displays[editor.displayId]
      ? displays[editor.displayId]
      : null;
  const contextPanel = contextDisplay?.panel_entry_id
    ? (panels.find(
        (item) => item.entry_id === contextDisplay.panel_entry_id,
      ) ?? null)
    : null;
  const panelAreaId = useMemo(() => {
    if (!contextPanel?.device_id) {
      return null;
    }
    const device = deviceRegistry.find((candidate) =>
      candidate.identifiers?.some(
        ([domain, identifier]) =>
          domain === DOMAIN && identifier === contextPanel.device_id,
      ),
    );
    return device?.area_id ?? null;
  }, [deviceRegistry, contextPanel?.device_id]);
  const usage = useMemo(
    () => screenUsage(displays, screens),
    [displays, screens],
  );
  const chrome = useMemo<ChromeConfig>(
    () =>
      contextDisplay ? { header: contextDisplay.header } : defaultChrome(),
    [contextDisplay],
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
  const overlapKeys = useMemo(() => {
    const instances = activeScreen?.instances ?? [];
    const mode = activeMode
      ? activeScreen?.modes?.[activeMode]
      : undefined;
    if (!mode) {
      return overlaps(instances);
    }
    // Hidden cards are not part of the visible composition. Exclude them
    // entirely; a zero-sized rect still counts as a point inside another
    // card and would otherwise produce a false overlap warning.
    const displayed = instances
      .filter((instance) => {
        const override = instance.id ? mode.cards[instance.id] : undefined;
        return override?.visible !== false;
      })
      .map((instance) => {
        const override = instance.id ? mode.cards[instance.id] : undefined;
        return { ...instance, ...modeCardRect(instance, override) };
      });
    return overlaps(displayed);
  }, [activeScreen, activeMode]);
  const usageDisplayIds = activeScreen
    ? (usage.get(activeScreen.id) ?? [])
    : [];
  const relayEntities = useMemo<Array<string | null>>(() => {
    const rows = contextPanel?.relays ?? [];
    return [1, 2].map(
      (index) =>
        rows.find((relay) => relay.index === index)?.entity_id ?? null,
    );
  }, [contextPanel]);
  const registryMismatch = Boolean(
    contextPanel?.registry_version &&
      registry &&
      contextPanel.registry_version !== registry.registry_version,
  );
  const activeScreenIdRef = useRef<string | null>(null);

  useEffect(() => {
    activeScreenIdRef.current = activeScreen?.id ?? null;
  }, [activeScreen?.id]);

  useEffect(() => {
    setActiveMode(null);
    setPreviewMode(false);
  }, [activeScreen?.id]);

  useEffect(() => {
    if (!activeMode) {
      return;
    }
    if (!activeScreen?.modes?.[activeMode]) {
      setActiveMode(null);
      setPreviewMode(false);
    }
  }, [activeScreen, activeMode]);

  const applyLibraryDocument = useCallback(
    (library: LibraryDocument, nextPanels?: PanelInfo[]) => {
      const parsed = fromLibrary(library, registryRef.current);
      const nextScreens =
        parsed.screens.length > 0 ? parsed.screens : blankScreens();
      const nextDisplays = { ...parsed.displays };
      if (nextPanels) {
        // The backend drops assignments to config entries that no longer
        // exist when saving; mirror that here so the dropdown and validation
        // do not get stuck on a stale panel link.
        const knownEntries = new Set(
          nextPanels.map((item) => item.entry_id),
        );
        for (const [id, display] of Object.entries(nextDisplays)) {
          if (
            display.panel_entry_id &&
            !knownEntries.has(display.panel_entry_id)
          ) {
            nextDisplays[id] = { ...display, panel_entry_id: null };
          }
        }
      }
      const previousId = activeScreenIdRef.current;
      screenIdHistory.current = {};
      setSaved((library.screens?.length ?? 0) > 0 ? library : null);
      setScreens(nextScreens);
      setDisplays(nextDisplays);
      setEditor((current) => {
        if (!current) {
          return null;
        }
        const match = nextScreens.find(
          (screen) => screen.id === previousId,
        );
        return match ? { ...current, screenKey: match.key } : null;
      });
      setSelectedDisplayId((current) =>
        current && nextDisplays[current]
          ? current
          : (Object.keys(nextDisplays)[0] ?? null),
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
    (data: LibraryGetResult) => {
      applyLibraryDocument(data.library, data.panels);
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
    applyLibraryResult(data);
  }, [applyLibraryResult]);

  const refreshPanelState = useCallback(async (target: string) => {
    const client = hassRef.current;
    if (!client) {
      return;
    }
    const data = await fetchLayout(client, target);
    // Only refresh hardware/live state. The library draft (screens,
    // displays, unsaved edits) is never replaced by this path.
    setPanels((current) =>
      current.map((item) =>
        item.entry_id === target
          ? {
              ...item,
              ...pickLayoutState(data),
              online: data.connected,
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
          cachedRegistry ? Promise.resolve(cachedRegistry) : fetchRegistry(client),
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
        applyLibraryResult(libraryResult);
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
    const client = hassRef.current;
    if (!connection || !client) {
      return;
    }
    let unsubscribe: (() => void) | undefined;
    void subscribeLayout(client, (changed) => {
      void refreshPanelState(changed).catch((error: unknown) => {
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
  }, [connection, refreshPanelState]);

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
      const key = editor?.screenKey;
      if (!key) {
        return;
      }
      setScreens((current) =>
        current.map((screen) =>
          screen.key === key ? transform(screen) : screen,
        ),
      );
      setDirty(true);
    },
    [editor?.screenKey],
  );

  const selectInstance = useCallback((key: string | null) => {
    setSelectedKey(key);
    setSelectedChrome(null);
  }, []);

  const selectChrome = useCallback(
    (slot: ChromeSlot | null) => {
      if (slot === "header" && !contextDisplay) {
        return;
      }
      setSelectedChrome(slot);
      setSelectedKey(null);
    },
    [contextDisplay],
  );

  const updateChrome = useCallback(
    (next: ChromeConfig) => {
      if (!contextDisplay) {
        return;
      }
      setDisplays((current) => {
        const display = current[contextDisplay.id];
        if (!display) {
          return current;
        }
        return {
          ...current,
          [display.id]: { ...display, header: next.header },
        };
      });
      setDirty(true);
    },
    [contextDisplay],
  );

  const updateInstance = useCallback(
    (key: string, rect: Rect) => {
      mutateActive((screen) => {
        if (!activeMode) {
          return {
            ...screen,
            instances: screen.instances.map((instance) =>
              instance.key === key ? { ...instance, ...rect } : instance,
            ),
          };
        }
        if (!screen.modes?.[activeMode]) {
          return screen;
        }
        const instances = ensureCardId(screen.instances, key);
        const cardId = instances.find((instance) => instance.key === key)?.id;
        if (!cardId) {
          return screen;
        }
        // A full rect replacement also clears a hidden flag: moving a card in
        // a mode always makes it visible in that mode.
        return setModeRect(
          { ...screen, instances },
          activeMode,
          cardId,
          rect,
        );
      });
    },
    [mutateActive, activeMode],
  );

  const setMode = useCallback(
    (id: string | null) => {
      if (!id) {
        setActiveMode(null);
        setPreviewMode(false);
        return;
      }
      const screen = screens.find(
        (item) => item.key === editor?.screenKey,
      );
      if (!screen?.modes?.[id]) {
        return;
      }
      setActiveMode(id);
      setSelectedChrome(null);
    },
    [screens, editor?.screenKey],
  );

  const addMode = useCallback(
    (requested?: string) => {
      const screen = activeScreen;
      if (!screen) {
        return;
      }
      const modes = screen.modes ?? {};
      if (Object.keys(modes).length >= MAX_SCREEN_MODES) {
        setNotice({
          kind: "warn",
          text: `A screen can have at most ${MAX_SCREEN_MODES} modes.`,
        });
        return;
      }
      const wanted = sanitizeModeId(requested ?? "");
      if (requested && !wanted) {
        setNotice({
          kind: "error",
          text: "Mode ids need at least one letter or digit.",
        });
        return;
      }
      if (requested && (wanted === "default" || modes[wanted])) {
        setNotice({
          kind: "error",
          text:
            wanted === "default"
              ? "“default” is reserved for the base layout."
              : `Mode “${wanted}” already exists.`,
        });
        return;
      }
      const id = requested
        ? wanted
        : uniqueModeId(screen, "mode");
      const mode = createModeFromBase(screen, id);
      if (Object.keys(mode.cards).length === 0) {
        setNotice({
          kind: "warn",
          text: "Add a card and move it once so it has a card id before creating a mode.",
        });
        return;
      }
      mutateActive((current) => ({
        ...current,
        modes: { ...(current.modes ?? {}), [id]: mode },
      }));
      setActiveMode(id);
      setPreviewMode(false);
    },
    [activeScreen, mutateActive],
  );

  const duplicateMode = useCallback(
    (sourceId: string) => {
      const screen = activeScreen;
      const source = screen?.modes?.[sourceId];
      if (!screen || !source) {
        return;
      }
      if (Object.keys(screen.modes ?? {}).length >= MAX_SCREEN_MODES) {
        setNotice({
          kind: "warn",
          text: `A screen can have at most ${MAX_SCREEN_MODES} modes.`,
        });
        return;
      }
      const id = uniqueModeId(screen, `${sourceId}_copy`);
      mutateActive((current) => cloneScreenMode(current, sourceId, id));
      setActiveMode(id);
      setPreviewMode(false);
    },
    [activeScreen, mutateActive],
  );

  const deleteMode = useCallback(
    (id: string) => {
      mutateActive((screen) => removeScreenMode(screen, id));
      if (activeMode === id) {
        setActiveMode(null);
        setPreviewMode(false);
      }
    },
    [mutateActive, activeMode],
  );

  const setModeTransition = useCallback(
    (id: string, ms: number) => {
      const value = clamp(
        Math.round(ms),
        MIN_MODE_TRANSITION_MS,
        MAX_MODE_TRANSITION_MS,
      );
      mutateActive((screen) => {
        const mode = screen.modes?.[id];
        if (!mode) {
          return screen;
        }
        return {
          ...screen,
          modes: {
            ...screen.modes,
            [id]: { ...mode, transition_ms: value },
          },
        };
      });
    },
    [mutateActive],
  );

  const addRule = useCallback(
    (modeId: string) => {
      const screen = activeScreen;
      if (!screen) {
        return;
      }
      if (!screen.modes?.[modeId]) {
        setNotice({
          kind: "error",
          text: "Choose an existing mode before adding a rule.",
        });
        return;
      }
      if ((screen.rules?.length ?? 0) >= MAX_SCREEN_RULES) {
        setNotice({
          kind: "warn",
          text: `A screen can have at most ${MAX_SCREEN_RULES} rules.`,
        });
        return;
      }
      const rule = createScreenRule(screen, modeId);
      mutateActive((current) => ({
        ...current,
        rules: [...(current.rules ?? []), rule],
      }));
      setNotice({
        kind: "ok",
        text: `Added rule “${rule.id}” — pick a trigger entity and states.`,
      });
    },
    [activeScreen, mutateActive],
  );

  const updateRule = useCallback(
    (ruleId: string, patch: Partial<DynamicRule>) => {
      mutateActive((screen) => patchScreenRule(screen, ruleId, patch));
    },
    [mutateActive],
  );

  const deleteRule = useCallback(
    (ruleId: string) => {
      mutateActive((screen) => removeScreenRule(screen, ruleId));
      setNotice({ kind: "ok", text: `Deleted rule “${ruleId}”.` });
    },
    [mutateActive],
  );

  const simulateRule = useCallback(
    (rule: DynamicRule) => {
      if (!activeScreen?.modes?.[rule.mode]) {
        setNotice({
          kind: "error",
          text: `Rule “${rule.id}” selects the missing mode “${rule.mode}”.`,
        });
        return;
      }
      setActiveMode(rule.mode);
      setPreviewMode(true);
      setSelectedKey(null);
      setSelectedChrome(null);
    },
    [activeScreen],
  );

  const testModeOnPanel = useCallback(async (modeId: string) => {
    const client = hassRef.current;
    const panelEntryId = contextDisplay?.panel_entry_id;
    const screen = activeScreen;
    if (!client || !panelEntryId || !screen) {
      setNotice({
        kind: "warn",
        text: "Assign a panel to this display before testing a mode.",
      });
      return;
    }
    setTestingMode(modeId);
    try {
      const result = await testMode(
        client,
        panelEntryId,
        screen.id,
        modeId,
        10,
      );
      setNotice({
        kind: result.pushed ? "ok" : "warn",
        text: result.pushed
          ? `Previewing “${modeId}” on ${contextPanel?.name ?? "the panel"} for 10 seconds.`
          : `The panel accepted the test but did not push a presentation for “${modeId}”.`,
      });
    } catch (error) {
      setNotice({
        kind: "error",
        text: `Could not preview “${modeId}”: ${errorMessage(error)}`,
      });
    } finally {
      setTestingMode(null);
    }
  }, [activeScreen, contextDisplay?.panel_entry_id, contextPanel?.name]);

  const setModeCardVisibility = useCallback(
    (key: string, visible: boolean) => {
      mutateActive((screen) => {
        if (!activeMode) {
          return screen;
        }
        const instances = ensureCardId(screen.instances, key);
        const cardId = instances.find((instance) => instance.key === key)?.id;
        if (!cardId) {
          return screen;
        }
        return setModeVisibility(
          { ...screen, instances },
          activeMode,
          cardId,
          visible,
        );
      });
    },
    [mutateActive, activeMode],
  );

  const resetModeCardOverride = useCallback(
    (key: string) => {
      mutateActive((screen) => {
        if (!activeMode) {
          return screen;
        }
        const cardId = screen.instances.find(
          (instance) => instance.key === key,
        )?.id;
        if (!cardId) {
          return screen;
        }
        return resetModeCard(screen, activeMode, cardId);
      });
    },
    [mutateActive, activeMode],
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

  const addComponent = useCallback(
    (name: string, atX?: number, atY?: number) => {
      if (
        !registry ||
        !activeScreen ||
        activeScreen.archived
      ) {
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
    if (!registry || !activeScreen || activeScreen.archived) {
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
      mutateActive((screen) => {
        const removed = screen.instances.find((instance) => instance.key === key);
        const next: DraftScreen = {
          ...screen,
          instances: screen.instances.filter((instance) => instance.key !== key),
        };
        return removed?.id ? pruneScreenModeCard(next, removed.id) : next;
      });
      setSelectedKey(null);
    },
    [mutateActive],
  );

  const duplicateInstance = useCallback(
    (key: string) => {
      if (!registry || !activeScreen || activeScreen.archived) {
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
      if (
        !registry ||
        !activeScreen ||
        !selectedKey ||
        activeScreen.archived
      ) {
        return;
      }
      const instance = activeScreen.instances.find(
        (item) => item.key === selectedKey,
      );
      if (!instance || instance.pinned) {
        return;
      }
      const metrics = chromeMetrics(registry, visibleChrome);
      const modeEntry = activeMode
        ? activeScreen.modes?.[activeMode]
        : undefined;
      const override =
        modeEntry && instance.id ? modeEntry.cards[instance.id] : undefined;
      const rect = activeMode
        ? modeCardRect(instance, override)
        : instanceRect(instance);
      const bottom = registry.limits.panel_height - metrics.bottom;
      updateInstance(selectedKey, {
        ...rect,
        x: clamp(rect.x + dx, 0, registry.limits.panel_width - rect.w),
        y: clamp(rect.y + dy, metrics.top, bottom - rect.h),
      });
    },
    [
      registry,
      activeScreen,
      selectedKey,
      activeMode,
      updateInstance,
      visibleChrome,
    ],
  );

  const openScreen = useCallback(
    (screenKey: string, displayId: string | null, target: Workspace) => {
      setWorkspace(target);
      setEditor({ screenKey, displayId });
      if (displayId) {
        setSelectedDisplayId(displayId);
      }
      setSelectedKey(null);
      setSelectedChrome(null);
    },
    [],
  );

  const closeEditor = useCallback(() => {
    setEditor(null);
    setSelectedKey(null);
    setSelectedChrome(null);
  }, []);

  const createGlobalScreen = useCallback(() => {
    if (!registry) {
      return;
    }
    if (screens.length >= maxLibraryScreens(registry)) {
      setNotice({
        kind: "warn",
        text: `The library is limited to ${maxLibraryScreens(registry)} screens.`,
      });
      return;
    }
    const screen = createBlankScreen(
      uniqueScreenId("screen", screens),
      "global",
    );
    setScreens((current) => [...current, screen]);
    setWorkspace("screens");
    setEditor({ screenKey: screen.key, displayId: null });
    setSelectedKey(null);
    setSelectedChrome(null);
    setDirty(true);
  }, [registry, screens]);

  const createLocalScreen = useCallback(
    (displayId: string) => {
      if (!registry) {
        return;
      }
      const display = displays[displayId];
      if (!display) {
        return;
      }
      if (screens.length >= maxLibraryScreens(registry)) {
        setNotice({
          kind: "warn",
          text: `The library is limited to ${maxLibraryScreens(registry)} screens.`,
        });
        return;
      }
      const screen = createBlankScreen(
        uniqueScreenId(`${displayId}_screen`, screens),
        "local",
        displayId,
      );
      const canAdd =
        display.order.length < maxDisplayScreens(registry);
      setScreens((current) => [...current, screen]);
      if (canAdd) {
        setDisplays((current) => {
          const target = current[displayId];
          if (!target) {
            return current;
          }
          return {
            ...current,
            [displayId]: {
              ...target,
              order: [...target.order, screen.id],
              home: target.home || screen.id,
            },
          };
        });
      }
      setWorkspace("displays");
      setSelectedDisplayId(displayId);
      setEditor({ screenKey: screen.key, displayId });
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
      setNotice({
        kind: canAdd ? "ok" : "warn",
        text: canAdd
          ? `Created local screen "${screen.id}" for ${display.name}.`
          : `Created local screen "${screen.id}". The carousel is full, so add it after removing another screen.`,
      });
    },
    [registry, displays, screens],
  );

  const addScreenFromEditor = useCallback(() => {
    if (contextDisplay) {
      createLocalScreen(contextDisplay.id);
    } else {
      createGlobalScreen();
    }
  }, [contextDisplay, createLocalScreen, createGlobalScreen]);

  const duplicateScreen = useCallback(
    (key: string) => {
      if (!registry) {
        return;
      }
      const source = screens.find((screen) => screen.key === key);
      if (!source) {
        return;
      }
      if (screens.length >= maxLibraryScreens(registry)) {
        setNotice({
          kind: "warn",
          text: `The library is limited to ${maxLibraryScreens(registry)} screens.`,
        });
        return;
      }
      const inOwnerContext =
        Boolean(editor?.displayId) &&
        source.scope === "local" &&
        source.owner_display_id === editor?.displayId &&
        !source.archived;
      const scope: ScreenScope = inOwnerContext ? "local" : "global";
      const owner = scope === "local" ? source.owner_display_id : undefined;
      const problem = cloneScopeError(source, scope, owner, screens);
      if (problem) {
        setNotice({ kind: "error", text: problem });
        return;
      }
      const base =
        scope === "local" && owner
          ? `${owner}_${source.id}`
          : `${source.id}_copy`;
      const copy = cloneDraftScreen(
        source,
        uniqueScreenId(base, screens),
        scope,
        owner,
      );
      const index = screens.findIndex((screen) => screen.key === key);
      setScreens((current) => [
        ...current.slice(0, index + 1),
        copy,
        ...current.slice(index + 1),
      ]);
      setWorkspace(scope === "local" ? "displays" : "screens");
      setEditor({
        screenKey: copy.key,
        displayId: scope === "local" ? (owner ?? null) : null,
      });
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
      setNotice({ kind: "ok", text: `Duplicated as "${copy.id}".` });
    },
    [registry, screens, editor?.displayId],
  );

  const tailorScreen = useCallback(
    (displayId: string, screenId: string) => {
      if (!registry) {
        return;
      }
      const display = displays[displayId];
      const source = screens.find((screen) => screen.id === screenId);
      if (!display || !source || source.scope !== "global" || source.archived) {
        return;
      }
      if (!display.order.includes(screenId)) {
        setNotice({
          kind: "error",
          text: `Add "${source.id}" to ${display.name}'s carousel before tailoring it.`,
        });
        return;
      }
      if (screens.length >= maxLibraryScreens(registry)) {
        setNotice({
          kind: "warn",
          text: `The library is limited to ${maxLibraryScreens(registry)} screens.`,
        });
        return;
      }
      if (
        !window.confirm(
          `Tailor "${source.id}" for ${display.name}? This creates a local copy. Other displays keep using the global screen.`,
        )
      ) {
        return;
      }
      const newId = uniqueScreenId(
        `${displayId}_${source.id}`,
        screens,
      );
      const copy = cloneDraftScreen(source, newId, "local", displayId);
      copy.instances = copy.instances.map((instance) =>
        instance.action === "navigate" && instance.action_target === source.id
          ? { ...instance, action_target: newId }
          : instance,
      );
      const remapped = screens.map((screen) =>
        screen.scope === "local" &&
        screen.owner_display_id === displayId
          ? {
              ...screen,
              instances: screen.instances.map((instance) =>
                instance.action === "navigate" &&
                instance.action_target === source.id
                  ? { ...instance, action_target: newId }
                  : instance,
              ),
            }
          : screen,
      );
      setScreens([...remapped, copy]);
      setDisplays((current) => {
        const target = current[displayId];
        if (!target) {
          return current;
        }
        const order = target.order.map((id) =>
          id === source.id ? newId : id,
        );
        return {
          ...current,
          [displayId]: {
            ...target,
            order,
            home: target.home === source.id ? newId : target.home,
          },
        };
      });
      setWorkspace("displays");
      setSelectedDisplayId(displayId);
      setEditor({ screenKey: copy.key, displayId });
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
      setNotice({
        kind: "ok",
        text: `Tailored "${source.id}" into "${newId}" for ${display.name}.`,
      });
    },
    [registry, displays, screens],
  );

  const promoteScreen = useCallback(
    (key: string) => {
      const screen = screens.find((item) => item.key === key);
      if (!screen) {
        return;
      }
      const problem = cloneScopeError(screen, "global", undefined, screens);
      if (problem) {
        setNotice({ kind: "error", text: problem });
        return;
      }
      setScreens((current) =>
        current.map((item) =>
          item.key === key
            ? {
                ...item,
                scope: "global",
                owner_display_id: undefined,
                archived: undefined,
                archived_from: undefined,
              }
            : item,
        ),
      );
      setDirty(true);
      setNotice({
        kind: "ok",
        text: `Promoted "${screen.id}" to a global screen.`,
      });
    },
    [screens],
  );

  const restoreScreen = useCallback(
    (key: string, displayId: string) => {
      const screen = screens.find((item) => item.key === key);
      const display = displays[displayId];
      if (!screen || !display) {
        return;
      }
      const problem = restoreScopeError(screen, displayId, screens);
      if (problem) {
        setNotice({ kind: "error", text: problem });
        return;
      }
      setScreens((current) =>
        current.map((item) =>
          item.key === key
            ? {
                ...item,
                scope: "local",
                owner_display_id: displayId,
                archived: undefined,
                archived_from: undefined,
              }
            : item,
        ),
      );
      setDirty(true);
      setNotice({
        kind: "ok",
        text: `Restored "${screen.id}" as a local screen of ${display.name}. Add it to the carousel when ready.`,
      });
    },
    [screens, displays],
  );

  const deleteDisplay = useCallback(
    (displayId: string) => {
      const display = displays[displayId];
      if (!display) {
        return;
      }
      if (
        !window.confirm(
          `Delete the display "${display.name}"? Its local screens are archived and kept in the library.`,
        )
      ) {
        return;
      }
      setScreens((current) =>
        pruneDisplayRules(
          current.map((screen) =>
            screen.scope === "local" &&
            screen.owner_display_id === displayId &&
            !screen.archived
              ? {
                  ...screen,
                  archived: true,
                  archived_from: display.name,
                }
              : screen,
          ),
          displayId,
        ),
      );
      setDisplays((current) => {
        const next = { ...current };
        delete next[displayId];
        return next;
      });
      setSelectedDisplayId((current) => {
        if (current && current !== displayId) {
          return current;
        }
        return (
          Object.keys(displays).find((id) => id !== displayId) ?? null
        );
      });
      setEditor((current) =>
        current?.displayId === displayId ? null : current,
      );
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
      setNotice({
        kind: "ok",
        text: `Deleted ${display.name}. Its local screens are archived.`,
      });
    },
    [displays],
  );

  const deleteScreen = useCallback(
    (key: string) => {
      const screen = screens.find((item) => item.key === key);
      if (!screen) {
        return;
      }
      if (screens.length <= 1) {
        setNotice({
          kind: "warn",
          text: "The library needs at least one screen.",
        });
        return;
      }
      const usedBy = usage.get(screen.id) ?? [];
      const warning =
        screen.scope === "global" && usedBy.length > 0
          ? ` "${screen.id}" is used by ${usedBy.length} display${
              usedBy.length === 1 ? "" : "s"
            } and will be removed from their carousels.`
          : "";
      const archivedNote = screen.archived
        ? " This archived screen will be permanently deleted."
        : "";
      if (
        !window.confirm(
          `Delete the screen "${screen.id}" and its cards?${warning}${archivedNote}`,
        )
      ) {
        return;
      }

      let nextScreens = screens
        .filter((item) => item.key !== key)
        .map((item) => ({
          ...item,
          instances: item.instances.map((instance) =>
            instance.action_target === screen.id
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
        }));
      const nextDisplays: Record<string, DisplayConfig> = {};
      const removedDisplayIds: string[] = [];
      for (const display of Object.values(displays)) {
        const order = display.order.filter((id) => id !== screen.id);
        if (order.length === 0) {
          // Match the backend delete_screen rule: a display left with no
          // carousel is removed and its remaining local screens archived.
          nextScreens = nextScreens.map((item) =>
            item.scope === "local" &&
            item.owner_display_id === display.id &&
            !item.archived
              ? {
                  ...item,
                  archived: true,
                  archived_from: display.name,
                }
              : item,
          );
          removedDisplayIds.push(display.id);
          continue;
        }
        nextDisplays[display.id] = {
          ...display,
          order,
          home: order.includes(display.home)
            ? display.home
            : order.includes("home")
              ? "home"
              : order[0],
        };
      }
      for (const displayId of removedDisplayIds) {
        nextScreens = pruneDisplayRules(nextScreens, displayId);
      }
      setScreens(nextScreens);
      setDisplays(nextDisplays);
      setSelectedDisplayId((current) =>
        current && nextDisplays[current]
          ? current
          : (Object.keys(nextDisplays)[0] ?? null),
      );
      setEditor((current) => {
        if (!current) {
          return null;
        }
        if (current.screenKey === key) {
          return null;
        }
        if (current.displayId && !nextDisplays[current.displayId]) {
          return { ...current, displayId: null };
        }
        return current;
      });
      setSelectedKey(null);
      setSelectedChrome(null);
      setDirty(true);
      setNotice({ kind: "ok", text: `Deleted "${screen.id}".` });
    },
    [screens, displays, usage],
  );

  const renameScreen = useCallback(
    (key: string, id: string) => {
      const currentScreen = screens.find((screen) => screen.key === key);
      if (!currentScreen || currentScreen.archived) {
        return;
      }
      const currentId = currentScreen.id;
      // Keep the last non-empty id so clearing the field while typing does
      // not lose the remap source for the eventual new id.
      const previous = screenIdHistory.current[key] ?? currentId;
      if (id) {
        screenIdHistory.current[key] = id;
      }
      setScreens((current) =>
        current.map((screen) => {
          const renamed = screen.key === key ? { ...screen, id } : screen;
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
          for (const [displayId, display] of Object.entries(current)) {
            const order = display.order.map((item) =>
              item === previous ? id : item,
            );
            const home = display.home === previous ? id : display.home;
            if (
              home !== display.home ||
              order.some((item, index) => item !== display.order[index])
            ) {
              next[displayId] = { ...display, order, home };
              changed = true;
            } else {
              next[displayId] = display;
            }
          }
          return changed ? next : current;
        });
      }
      setDirty(true);
    },
    [screens],
  );

  const renameDisplay = useCallback((displayId: string, name: string) => {
    setDisplays((current) => {
      const display = current[displayId];
      if (!display) {
        return current;
      }
      return {
        ...current,
        [displayId]: { ...display, name: name.slice(0, 48) },
      };
    });
    setDirty(true);
  }, []);

  const updateDisplay = useCallback(
    (displayId: string, patch: Partial<DisplayConfig>) => {
      setDisplays((current) => {
        const display = current[displayId];
        if (!display) {
          return current;
        }
        return {
          ...current,
          [displayId]: { ...display, ...patch },
        };
      });
      setDirty(true);
    },
    [],
  );

  const assignPanel = useCallback(
    (displayId: string, entryId: string | null): boolean => {
      const display = displays[displayId];
      if (!display) {
        return false;
      }
      if (entryId) {
        const other = Object.values(displays).find(
          (item) =>
            item.id !== displayId && item.panel_entry_id === entryId,
        );
        if (other) {
          const panelName =
            panels.find((panel) => panel.entry_id === entryId)?.name ??
            entryId;
          if (
            !window.confirm(
              `Panel "${panelName}" is currently assigned to "${other.name}". Reassign it to "${display.name}"?`,
            )
          ) {
            return false;
          }
        }
      }
      setDisplays((current) => {
        const target = current[displayId];
        if (!target) {
          return current;
        }
        const next: Record<string, DisplayConfig> = {};
        for (const [id, item] of Object.entries(current)) {
          if (
            entryId &&
            id !== displayId &&
            item.panel_entry_id === entryId
          ) {
            next[id] = { ...item, panel_entry_id: null };
          } else {
            next[id] = item;
          }
        }
        next[displayId] = { ...target, panel_entry_id: entryId };
        return next;
      });
      setDirty(true);
      return true;
    },
    [displays, panels],
  );

  const createDisplay = useCallback(() => {
    if (!registry) {
      return;
    }
    const suggested = `Display ${Object.keys(displays).length + 1}`;
    const raw = window.prompt("Display name", suggested);
    if (raw === null) {
      return;
    }
    const name = raw.trim().slice(0, 48) || suggested;
    const id = uniqueDisplayId(name, displays);
    const first = screens.find(
      (screen) => screen.scope === "global" && !screen.archived,
    );
    const display = defaultDisplay(
      id,
      name,
      null,
      first ? [first] : [],
      registry,
    );
    setDisplays((current) => ({ ...current, [id]: display }));
    setWorkspace("displays");
    setSelectedDisplayId(id);
    setEditor(null);
    setSelectedKey(null);
    setSelectedChrome(null);
    setDirty(true);
    setNotice({
      kind: "ok",
      text: first
        ? `Created ${name}. Assign a panel and add screens.`
        : `Created ${name}. Create or add a screen to its carousel.`,
    });
  }, [registry, displays, screens]);

  const addScreenToDisplay = useCallback(
    (displayId: string, screenId: string) => {
      if (!registry) {
        return;
      }
      const display = displays[displayId];
      const screen = screens.find((item) => item.id === screenId);
      if (
        !display ||
        !screen ||
        screen.archived ||
        display.order.includes(screenId) ||
        display.order.length >= maxDisplayScreens(registry)
      ) {
        return;
      }
      const allowed =
        screen.scope === "global" ||
        screen.owner_display_id === displayId;
      if (!allowed) {
        setNotice({
          kind: "error",
          text: "That local screen belongs to another display.",
        });
        return;
      }
      updateDisplay(displayId, {
        order: [...display.order, screenId],
        home: display.home || screenId,
      });
    },
    [registry, displays, screens, updateDisplay],
  );

  const removeScreenFromDisplay = useCallback(
    (displayId: string, screenId: string) => {
      const display = displays[displayId];
      if (!display || display.order.length <= 1) {
        return;
      }
      const order = display.order.filter((id) => id !== screenId);
      updateDisplay(displayId, {
        order,
        home: order.includes(display.home)
          ? display.home
          : order.includes("home")
            ? "home"
            : order[0],
      });
    },
    [displays, updateDisplay],
  );

  const moveScreenInDisplay = useCallback(
    (displayId: string, screenId: string, offset: number) => {
      const display = displays[displayId];
      if (!display) {
        return;
      }
      const index = display.order.indexOf(screenId);
      const next = index + offset;
      if (index < 0 || next < 0 || next >= display.order.length) {
        return;
      }
      const order = [...display.order];
      [order[index], order[next]] = [order[next], order[index]];
      updateDisplay(displayId, { order });
    },
    [displays, updateDisplay],
  );

  const setHomeScreen = useCallback(
    (displayId: string, screenId: string) => {
      const display = displays[displayId];
      if (!display || !display.order.includes(screenId)) {
        return;
      }
      updateDisplay(displayId, { home: screenId });
    },
    [displays, updateDisplay],
  );

  const publish = useCallback(async () => {
    const client = hassRef.current;
    if (!client || !registry || saving) {
      return;
    }
    const entryIds = new Set(panels.map((item) => item.entry_id));
    const errors = validateLibrary(screens, displays, registry, entryIds);
    if (errors.length > 0) {
      setNotice({
        kind: "error",
        text:
          errors.length === 1
            ? errors[0]
            : `${errors[0]} (${errors.length - 1} more validation issue${
                errors.length === 2 ? "" : "s"
              }.)`,
      });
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
      const panelName = (entryId: string) =>
        result.panels.find((item) => item.entry_id === entryId)?.name ??
        panels.find((item) => item.entry_id === entryId)?.name ??
        entryId;
      const assignedEntries = new Set(
        Object.values(result.library.displays)
          .map((display) => display.panel_entry_id)
          .filter((entryId): entryId is string => Boolean(entryId)),
      );
      const entries = Object.entries(result.results ?? {});
      const pushed = entries
        .filter(([entryId, value]) => assignedEntries.has(entryId) && value.pushed)
        .map(([entryId]) => panelName(entryId));
      const stored = entries
        .filter(([entryId, value]) => assignedEntries.has(entryId) && !value.pushed)
        .map(([entryId]) => panelName(entryId));
      const reset = entries
        .filter(([entryId]) => !assignedEntries.has(entryId))
        .map(([entryId]) => panelName(entryId));
      const unassigned = result.panels
        .filter((item) => !item.display && !item.assigned_display_id)
        .map((item) => item.name);
      const parts = [`Published library revision ${result.library.revision}.`];
      if (pushed.length > 0) {
        parts.push(`Pushed to ${pushed.join(", ")}.`);
      }
      if (stored.length > 0) {
        parts.push(
          `Stored for ${stored.join(", ")} (offline or firmware mismatch).`,
        );
      }
      if (reset.length > 0) {
        parts.push(`${reset.join(", ")} reset to the compiled-in layout.`);
      }
      if (unassigned.length > 0) {
        parts.push(`${unassigned.join(", ")} have no display.`);
      }
      if (pushed.length + stored.length === 0) {
        parts.push("No assigned panels needed a push.");
      }
      setNotice({ kind: "ok", text: parts.join(" ") });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [
    registry,
    saving,
    panels,
    screens,
    displays,
    saved?.revision,
    applyLibraryDocument,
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
      applyLibraryDocument(result.library, result.panels);
      setDirty(false);
      setEditor(null);
      setSelectedKey(null);
      setSelectedChrome(null);
      setNotice({
        kind: "ok",
        text: "Library cleared. Every panel is back on its compiled-in layout.",
      });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally {
      setSaving(false);
    }
  }, [saving, applyLibraryDocument]);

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
      if (!selectedKey || !activeScreen || activeScreen.archived) {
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
  }, [publish, selectedKey, activeScreen, deleteInstance, nudge, saving]);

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

  const registryLabel = registry?.registry_version ?? "…";
  const onlinePanels = panels.filter(
    (item) => item.online ?? item.connected,
  ).length;
  const instances =
    activeScreen?.instances.filter((item) => !item.pinned) ?? [];
  const maxScreens = registry
    ? maxDisplayScreens(registry)
    : 8;
  const mismatchText =
    "This display's panel reports registry " +
    `${contextPanel?.registry_version ?? "unknown"} but the editor uses ${registryLabel}. ` +
    "Update the panel firmware before publishing to it.";

  return (
    <div className="hp-app">
      <header className="hp-toolbar">
        <div className="hp-brand">
          <ha-icon icon="mdi:view-dashboard-edit" />
          <div>
            <div className="hp-brand-title">Habi Panel</div>
            <div className="hp-brand-sub">
              Screens are content · Displays are composition
            </div>
          </div>
        </div>

        <div className="hp-workspace-tabs" role="tablist">
          <button
            role="tab"
            aria-selected={workspace === "screens"}
            className={`hp-workspace-tab ${
              workspace === "screens" ? "active" : ""
            }`}
            onClick={() => {
              setWorkspace("screens");
              setEditor(null);
              setSelectedKey(null);
              setSelectedChrome(null);
            }}
          >
            <ha-icon icon="mdi:view-dashboard-outline" />
            Screens
          </button>
          <button
            role="tab"
            aria-selected={workspace === "displays"}
            className={`hp-workspace-tab ${
              workspace === "displays" ? "active" : ""
            }`}
            onClick={() => {
              setWorkspace("displays");
              setEditor(null);
              setSelectedKey(null);
              setSelectedChrome(null);
            }}
          >
            <ha-icon icon="mdi:monitor-dashboard" />
            Displays
          </button>
        </div>

        {dirty ? (
          <span className="hp-status">
            <span className="hp-dot dirty" />
            Unsaved changes
          </span>
        ) : null}

        <span className="hp-spacer" />

        {editor ? (
          <>
            <label className="hp-zoom">
              Zoom
              <input
                type="range"
                min={50}
                max={125}
                step={5}
                value={Math.round(zoom * 100)}
                onChange={(event) =>
                  setZoom(Number(event.target.value) / 100)
                }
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
          </>
        ) : (
          <span className="hp-status">
            <span className="hp-dot online" />
            {onlinePanels} of {panels.length} panels online
          </span>
        )}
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
          disabled={saving || !registry}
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

      {editor && registry && activeScreen ? (
        <>
          <div className="hp-editor-head">
            <div className="hp-breadcrumb">
              <button
                onClick={() => {
                  setWorkspace("screens");
                  closeEditor();
                }}
              >
                Screens
              </button>
              {contextDisplay ? (
                <>
                  <span>/</span>
                  <button
                    onClick={() => {
                      setWorkspace("displays");
                      setSelectedDisplayId(contextDisplay.id);
                      closeEditor();
                    }}
                  >
                    {contextDisplay.name}
                  </button>
                </>
              ) : null}
              <span>/</span>
              <strong>{activeScreen.id}</strong>
            </div>
            <div className="hp-editor-context">
              <ScopeBadge
                screen={activeScreen}
                displayName={
                  activeScreen.owner_display_id
                    ? (displays[activeScreen.owner_display_id]?.name ??
                      activeScreen.owner_display_id)
                    : undefined
                }
              />
              <span className="hp-hint">
                {activeScreen.archived
                  ? `Archived${
                      activeScreen.archived_from
                        ? ` from ${activeScreen.archived_from}`
                        : ""
                    } · read-only`
                  : activeScreen.scope === "global"
                    ? usageDisplayIds.length > 0
                      ? `Used by ${usageDisplayIds.length} display${
                          usageDisplayIds.length === 1 ? "" : "s"
                        }`
                      : "Not used by any display"
                    : contextDisplay
                      ? `Local to ${contextDisplay.name}`
                      : "Local screen"}
              </span>
              {activeScreen.scope === "global" &&
              !activeScreen.archived &&
              contextDisplay &&
              contextDisplay.order.includes(activeScreen.id) ? (
                <button
                  className="hp-button small"
                  onClick={() =>
                    tailorScreen(contextDisplay.id, activeScreen.id)
                  }
                  disabled={saving}
                >
                  Tailor for {contextDisplay.name}
                </button>
              ) : null}
              <button
                className="hp-button small ghost"
                onClick={closeEditor}
              >
                Close editor
              </button>
            </div>
          </div>

          {registryMismatch ? (
            <div className="hp-banner warn">
              <ha-icon icon="mdi:alert" />
              <span>{mismatchText}</span>
            </div>
          ) : null}

          <div
            className={`hp-workspace${saving ? " saving" : ""}`}
            inert={saving}
          >
            <Palette
              registry={registry}
              chrome={chrome}
              display={contextDisplay}
              selectedChrome={selectedChrome}
              onChromeChange={updateChrome}
              onSelectChrome={selectChrome}
              onAdd={(name) => addComponent(name)}
              onPreset={addPreset}
              disabled={saving}
              readOnly={activeScreen.archived}
            />

            <section className="hp-center">
              <div className="hp-screenbar">
                {screens.map((screen) => {
                  const inDisplay =
                    !contextDisplay ||
                    contextDisplay.order.includes(screen.id);
                  const isHome = contextDisplay?.home === screen.id;
                  return (
                    <button
                      key={screen.key}
                      className={`hp-tab ${
                        screen.key === activeScreen.key ? "active" : ""
                      } ${inDisplay ? "" : "off-display"} ${
                        screen.archived ? "archived" : ""
                      }`}
                      title={
                        screen.archived
                          ? "Archived screen"
                          : inDisplay
                            ? isHome
                              ? "Home screen in this display"
                              : "In this display's carousel"
                            : "Not in this display; reachable through navigation"
                      }
                      onClick={() => {
                        setEditor({
                          screenKey: screen.key,
                          displayId: editor.displayId,
                        });
                        setSelectedKey(null);
                        setSelectedChrome(null);
                      }}
                    >
                      {screen.id}
                      {isHome ? " ★" : ""}
                      {screen.archived ? " ▣" : ""}
                    </button>
                  );
                })}
                <button
                  className="hp-button small ghost"
                  onClick={addScreenFromEditor}
                  disabled={
                    saving ||
                    !registry ||
                    screens.length >= maxLibraryScreens(registry)
                  }
                >
                  {contextDisplay ? "+ Local screen" : "+ Screen"}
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
                mode={activeMode}
                modeCards={
                  activeMode
                    ? (activeScreen.modes?.[activeMode]?.cards ?? {})
                    : undefined
                }
                preview={previewMode}
                onTogglePreview={() => setPreviewMode((value) => !value)}
                onExitMode={() => setMode(null)}
                onToggleVisible={(key) => setModeCardVisibility(key, true)}
                onSelect={selectInstance}
                onSelectChrome={selectChrome}
                onUpdate={updateInstance}
                onAdd={addComponent}
                onDuplicate={duplicateInstance}
                readOnly={activeScreen.archived}
                relayEntities={relayEntities}
              />
            </section>

            <Inspector
              registry={registry}
              screen={activeScreen}
              instance={selectedInstance}
              component={selectedComponent}
              chrome={chrome}
              display={contextDisplay}
              selectedChrome={selectedChrome}
              screens={screens}
              displays={displays}
              entities={entities}
              panelAreaId={panelAreaId}
              overlaps={
                selectedKey !== null && overlapKeys.has(selectedKey)
              }
              usageDisplayIds={usageDisplayIds}
              relayEntities={relayEntities}
              mode={activeMode}
              onSelectMode={setMode}
              onAddMode={addMode}
              onDuplicateMode={duplicateMode}
              onDeleteMode={deleteMode}
              onModeTransition={setModeTransition}
              onAddRule={addRule}
              onUpdateRule={updateRule}
              onDeleteRule={deleteRule}
              onSimulateRule={simulateRule}
              onTestMode={testModeOnPanel}
              panelName={contextPanel?.name}
              panelOnline={contextPanel?.connected === true}
              testingMode={testingMode}
              onSetModeVisibility={setModeCardVisibility}
              onResetModeCard={resetModeCardOverride}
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
              onPromoteScreen={promoteScreen}
              onRestoreScreen={restoreScreen}
              onPreset={addPreset}
            />
          </div>
        </>
      ) : editor && !activeScreen ? (
        <div className="hp-empty">
          <ha-icon icon="mdi:view-dashboard-edit" />
          <h2>This screen is no longer in the library</h2>
          <button className="hp-button small" onClick={closeEditor}>
            Back to screens
          </button>
        </div>
      ) : workspace === "screens" ? (
        <ScreensWorkspace
          screens={screens}
          displays={displays}
          usage={usage}
          filter={filter}
          onFilter={setFilter}
          onNew={createGlobalScreen}
          onOpen={(key) => {
            const screen = screens.find((item) => item.key === key);
            // A local screen previews with its owner display's header/chrome,
            // even when opened from the Screens library.
            const displayId =
              screen?.scope === "local"
                ? (screen.owner_display_id ?? null)
                : null;
            openScreen(key, displayId, "screens");
          }}
          onDuplicate={duplicateScreen}
          onDelete={deleteScreen}
          onPromote={promoteScreen}
          onRestore={restoreScreen}
          disabled={saving}
        />
      ) : registry ? (
        <DisplaysWorkspace
          registry={registry}
          entities={entities}
          screens={screens}
          displays={displays}
          panels={panels}
          selectedId={selectedDisplayId}
          onSelect={(displayId) => setSelectedDisplayId(displayId)}
          onCreate={createDisplay}
          onDelete={deleteDisplay}
          onRename={renameDisplay}
          onAssignPanel={assignPanel}
          onUpdate={updateDisplay}
          onAddScreen={addScreenToDisplay}
          onRemoveScreen={removeScreenFromDisplay}
          onMoveScreen={moveScreenInDisplay}
          onSetHome={setHomeScreen}
          onOpenScreen={(displayId, key) =>
            openScreen(key, displayId, "displays")
          }
          onTailor={tailorScreen}
          onCreateLocal={createLocalScreen}
          disabled={saving}
        />
      ) : (
        <div className="hp-empty">
          <ha-icon icon="mdi:monitor-dashboard" />
          <h2>{loading ? "Loading library…" : "No display selected"}</h2>
        </div>
      )}

      <footer className="hp-footer">
        <span>
          Registry <strong>{registryLabel}</strong>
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
          Panels <strong>{panels.length}</strong>
        </span>
        {contextDisplay ? (
          <span>
            Display <strong>{contextDisplay.name}</strong> ·{" "}
            {displayReachable(contextDisplay, screens).length} reachable of{" "}
            {maxScreens}
          </span>
        ) : null}
        {contextPanel ? (
          <span>
            Panel <strong>{contextPanel.name}</strong> · applied{" "}
            <strong>
              {contextPanel.applied_revision != null
                ? `r${contextPanel.applied_revision}`
                : "not reported"}
            </strong>
            {contextPanel.registry_version
              ? ` · registry ${contextPanel.registry_version}`
              : ""}
          </span>
        ) : null}
        <span>
          Cards <strong>{instances.length}</strong>
        </span>
        <span>
          Overlaps{" "}
          <strong>{overlapKeys.size > 0 ? overlapKeys.size : "none"}</strong>
        </span>
        {!saved && !dirty ? (
          <span>
            No library stored — publish to replace the panel's compiled-in
            layout.
          </span>
        ) : null}
        {contextPanel?.last_validation_error ? (
          <span style={{ color: "var(--error-color, #e07a6a)" }}>
            Last error: {contextPanel.last_validation_error}
          </span>
        ) : null}
      </footer>
    </div>
  );
}
