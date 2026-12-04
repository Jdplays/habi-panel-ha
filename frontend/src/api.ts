import type {
  AreaRegistryEntry,
  DeviceRegistryEntry,
  EntityRegistryEntry,
  Hass,
  LayoutDocument,
  LayoutGetResult,
  LibraryDocument,
  LibraryGetResult,
  LibrarySaveResult,
  PanelsResult,
  Registry,
} from "./types";

export const WS = {
  panels: "habi_panel/layout/panels",
  registry: "habi_panel/registry/get",
  get: "habi_panel/layout/get",
  save: "habi_panel/layout/save",
  reset: "habi_panel/layout/reset",
  libraryGet: "habi_panel/library/get",
  librarySave: "habi_panel/library/save",
  libraryReset: "habi_panel/library/reset",
} as const;

export function fetchPanels(hass: Hass): Promise<PanelsResult> {
  return hass.connection.sendMessagePromise<PanelsResult>({
    type: WS.panels,
  });
}

export function fetchRegistry(hass: Hass): Promise<Registry> {
  return hass.connection.sendMessagePromise<Registry>({
    type: WS.registry,
  });
}

export function fetchEntityRegistry(hass: Hass): Promise<EntityRegistryEntry[]> {
  return hass.connection.sendMessagePromise<EntityRegistryEntry[]>({
    type: "config/entity_registry/list",
  });
}

export function fetchDeviceRegistry(hass: Hass): Promise<DeviceRegistryEntry[]> {
  return hass.connection.sendMessagePromise<DeviceRegistryEntry[]>({
    type: "config/device_registry/list",
  });
}

export function fetchAreaRegistry(hass: Hass): Promise<AreaRegistryEntry[]> {
  return hass.connection.sendMessagePromise<AreaRegistryEntry[]>({
    type: "config/area_registry/list",
  });
}

export function fetchLayout(
  hass: Hass,
  entryId: string,
): Promise<LayoutGetResult> {
  return hass.connection.sendMessagePromise<LayoutGetResult>({
    type: WS.get,
    entry_id: entryId,
  });
}

export function saveLayout(
  hass: Hass,
  entryId: string,
  layout: LayoutDocument,
): Promise<{ layout: LayoutDocument; pushed: boolean }> {
  return hass.connection.sendMessagePromise({
    type: WS.save,
    entry_id: entryId,
    layout,
  });
}

export function resetLayout(
  hass: Hass,
  entryId: string,
): Promise<{ pushed: boolean }> {
  return hass.connection.sendMessagePromise({
    type: WS.reset,
    entry_id: entryId,
  });
}

export function subscribeLayout(
  hass: Hass,
  callback: (entryId: string) => void,
): Promise<() => void> {
  return hass.connection.subscribeEvents((event) => {
    const entryId = event.data.entry_id;
    if (typeof entryId === "string") {
      callback(entryId);
    }
  }, "habi_panel_layout_updated");
}

export function fetchLibrary(hass: Hass): Promise<LibraryGetResult> {
  return hass.connection.sendMessagePromise<LibraryGetResult>({
    type: WS.libraryGet,
  });
}

export function saveLibrary(
  hass: Hass,
  library: LibraryDocument,
): Promise<LibrarySaveResult> {
  return hass.connection.sendMessagePromise<LibrarySaveResult>({
    type: WS.librarySave,
    library,
  });
}

export function resetLibrary(
  hass: Hass,
  entryId?: string,
): Promise<LibraryGetResult> {
  return hass.connection.sendMessagePromise<LibraryGetResult>({
    type: WS.libraryReset,
    ...(entryId ? { entry_id: entryId } : {}),
  });
}

export function subscribeLibrary(
  hass: Hass,
  callback: () => void,
): Promise<() => void> {
  return hass.connection.subscribeEvents(() => callback(), "habi_panel_library_updated");
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  if (typeof error === "object" && error !== null) {
    const record = error as Record<string, unknown>;
    if (typeof record.message === "string") {
      return record.message;
    }
    if (typeof record.code === "string") {
      return record.code;
    }
  }
  return String(error);
}
