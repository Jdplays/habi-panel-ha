import type {
  AreaRegistryEntry,
  DeviceRegistryEntry,
  EntityRegistryEntry,
  Hass,
  LayoutDocument,
  LayoutGetResult,
  LibraryDocument,
  LibraryGetResult,
  LibraryOperationResult,
  LibraryResetResult,
  LibrarySaveResult,
  PanelsResult,
  Registry,
  ScreenScope,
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
  libraryTailor: "habi_panel/library/tailor",
  libraryPromote: "habi_panel/library/promote",
  libraryRestore: "habi_panel/library/restore",
  libraryDuplicate: "habi_panel/library/duplicate",
  libraryDeleteScreen: "habi_panel/library/delete_screen",
  dynamicsGet: "habi_panel/dynamics/get",
  dynamicsTest: "habi_panel/dynamics/test",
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
  displayId?: string,
): Promise<LibraryResetResult> {
  return hass.connection.sendMessagePromise<LibraryResetResult>({
    type: WS.libraryReset,
    ...(displayId ? { display_id: displayId } : {}),
  });
}

export function tailorScreen(
  hass: Hass,
  displayId: string,
  screenId: string,
): Promise<LibraryOperationResult> {
  return hass.connection.sendMessagePromise<LibraryOperationResult>({
    type: WS.libraryTailor,
    display_id: displayId,
    screen_id: screenId,
  });
}

export function promoteScreen(
  hass: Hass,
  screenId: string,
): Promise<LibraryOperationResult> {
  return hass.connection.sendMessagePromise<LibraryOperationResult>({
    type: WS.libraryPromote,
    screen_id: screenId,
  });
}

export function restoreScreen(
  hass: Hass,
  screenId: string,
  displayId: string,
): Promise<LibraryOperationResult> {
  return hass.connection.sendMessagePromise<LibraryOperationResult>({
    type: WS.libraryRestore,
    screen_id: screenId,
    display_id: displayId,
  });
}

export function duplicateScreen(
  hass: Hass,
  screenId: string,
  scope: ScreenScope = "global",
  displayId?: string,
): Promise<LibraryOperationResult> {
  return hass.connection.sendMessagePromise<LibraryOperationResult>({
    type: WS.libraryDuplicate,
    screen_id: screenId,
    scope,
    ...(displayId ? { display_id: displayId } : {}),
  });
}

export function deleteScreen(
  hass: Hass,
  screenId: string,
): Promise<LibraryOperationResult> {
  return hass.connection.sendMessagePromise<LibraryOperationResult>({
    type: WS.libraryDeleteScreen,
    screen_id: screenId,
  });
}

export function subscribeLibrary(
  hass: Hass,
  callback: () => void,
): Promise<() => void> {
  return hass.connection.subscribeEvents(() => callback(), "habi_panel_library_updated");
}

export interface DynamicsGetResult {
  /** Active mode per screen, keyed by config entry id. */
  panels: Record<string, Record<string, string>>;
}

export interface DynamicsTestResult {
  pushed: boolean;
  screen: string;
  mode: string;
}

export function fetchDynamics(hass: Hass): Promise<DynamicsGetResult> {
  return hass.connection.sendMessagePromise<DynamicsGetResult>({
    type: WS.dynamicsGet,
  });
}

/** Preview a screen mode on a live panel through the dynamics runtime. */
export function testMode(
  hass: Hass,
  entryId: string,
  screen: string,
  mode: string,
  hold = 0,
): Promise<DynamicsTestResult> {
  return hass.connection.sendMessagePromise<DynamicsTestResult>({
    type: WS.dynamicsTest,
    entry_id: entryId,
    screen,
    mode,
    hold,
  });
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
