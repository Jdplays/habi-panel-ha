import type {
  ChromeConfig,
  ChromeHeader,
  ChromeHeaderWidget,
  ChromeWidgets,
  ComponentInfo,
  DisplayConfig,
  DraftInstance,
  DraftScreen,
  LayoutDocument,
  LayoutInstance,
  LayoutScreen,
  LibraryDocument,
  Rect,
  Registry,
  ScreenChrome,
} from "./types";

export const DEFAULT_RETURN_AFTER = 30;
export const MAX_RETURN_AFTER = 3600;
export const DEFAULT_MAX_DISPLAY_SCREENS = 8;

let counter = 0;

export const CARD_ENTITY_DOMAINS: Record<string, string[]> = {
  main_light_card: ["light", "switch", "input_boolean", "fan"],
  heating_card: ["climate", "sensor"],
  blinds_card: ["cover"],
};

export const CARD_CONTROL_DOMAINS = new Set([
  "light",
  "switch",
  "input_boolean",
  "fan",
  "climate",
  "cover",
]);

export const CARD_TITLES: Record<string, string> = {
  main_light_card: "Lights",
  heating_card: "Heating",
  blinds_card: "Blinds",
};

export const CHROME_HEADER_WIDGETS: Array<{
  id: ChromeHeaderWidget;
  label: string;
}> = [
  { id: "title", label: "Date and room / title" },
  { id: "clock", label: "Time" },
  { id: "inside", label: "Indoor temperature" },
  { id: "weather", label: "Weather and outside" },
  { id: "notifications", label: "Notifications" },
  { id: "timers", label: "Timers" },
];

export function defaultChromeWidgets(): ChromeWidgets {
  return {
    title: true,
    clock: true,
    inside: true,
    weather: true,
    back: true,
    panel: true,
    notifications: true,
    timers: true,
  };
}

export function uid(prefix: string): string {
  counter += 1;
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${counter}`;
  return `${prefix}-${random}`;
}

export function newCardId(): string {
  counter += 1;
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID().replace(/-/g, "").slice(0, 12)
      : `${Date.now().toString(36)}${counter}`;
  return `card_${random}`;
}

export function componentSupportsEntity(name: string): boolean {
  return name in CARD_ENTITY_DOMAINS;
}

export function entityDomain(entityId: string | undefined): string | null {
  if (!entityId || !entityId.includes(".")) {
    return null;
  }
  return entityId.split(".", 1)[0];
}

export function componentMap(registry: Registry): Map<string, ComponentInfo> {
  return new Map(registry.components.map((component) => [component.name, component]));
}

export const HEADER_COMPONENT = "context_header";
/** Legacy pinned dock; parsed out of old documents but never emitted. */
export const LEGACY_DOCK_COMPONENT = "navigation_dock";

export function isChromeComponent(name: string): boolean {
  return name === HEADER_COMPONENT || name === LEGACY_DOCK_COMPONENT;
}

export interface ChromeVisibility {
  header: boolean;
}

export interface ChromeMetrics {
  top: number;
  bottom: number;
  topComponents: ComponentInfo[];
}

export function chromeVisible(
  chrome: ChromeConfig,
  screen: { chrome?: ScreenChrome } | null | undefined,
): ChromeVisibility {
  return {
    header: chrome.header.enabled && screen?.chrome?.header !== false,
  };
}

export function chromeMetrics(
  registry: Registry,
  visible: ChromeVisibility = { header: true },
): ChromeMetrics {
  const pinned = registry.components.filter(
    (component) => component.placeable && component.pinned,
  );
  const topComponents = pinned.filter(
    (component) => component.name === HEADER_COMPONENT,
  );
  return {
    top: visible.header
      ? Math.max(0, ...topComponents.map((c) => c.default_size?.[1] ?? 0))
      : 0,
    // Screens are full height: there is no bottom chrome band.
    bottom: 0,
    topComponents,
  };
}

export function defaultChromeHeader(): ChromeHeader {
  return { enabled: true, title: "", widgets: defaultChromeWidgets() };
}

export function defaultChrome(): ChromeConfig {
  return { header: defaultChromeHeader() };
}

export function normalizeHeader(
  raw: Partial<ChromeHeader> | null | undefined,
): ChromeHeader {
  const source = raw ?? {};
  return {
    enabled: typeof source.enabled === "boolean" ? source.enabled : true,
    title: typeof source.title === "string" ? source.title : "",
    widgets: { ...defaultChromeWidgets(), ...(source.widgets ?? {}) },
    ...(source.weather_entity
      ? { weather_entity: source.weather_entity }
      : {}),
    ...(source.indoor_entity ? { indoor_entity: source.indoor_entity } : {}),
    ...(source.outdoor_entity ? { outdoor_entity: source.outdoor_entity } : {}),
  };
}

export function normalizeChrome(
  chrome: Partial<ChromeConfig> | null | undefined,
): ChromeConfig {
  return { header: normalizeHeader(chrome?.header) };
}

export function maxDisplayScreens(registry?: Registry | null): number {
  return (
    registry?.limits.max_library_screens ??
    registry?.limits.max_screens ??
    DEFAULT_MAX_DISPLAY_SCREENS
  );
}

export function maxReturnAfter(registry?: Registry | null): number {
  return registry?.limits.max_return_after ?? MAX_RETURN_AFTER;
}

export function defaultReturnAfter(registry?: Registry | null): number {
  return registry?.limits.default_return_after ?? DEFAULT_RETURN_AFTER;
}

export function defaultDisplayOrder(
  screens: Array<{ id: string }>,
  registry?: Registry | null,
): string[] {
  return screens
    .slice(0, maxDisplayScreens(registry))
    .map((screen) => screen.id);
}

export function defaultDisplayHome(order: string[]): string {
  return order.includes("home") ? "home" : (order[0] ?? "");
}

export function defaultDisplay(
  screens: Array<{ id: string }>,
  registry?: Registry | null,
  header?: ChromeHeader,
): DisplayConfig {
  const order = defaultDisplayOrder(screens, registry);
  return {
    order,
    home: defaultDisplayHome(order),
    return_after: defaultReturnAfter(registry),
    header: header ?? defaultChromeHeader(),
  };
}

export function normalizeDisplay(
  display: Partial<DisplayConfig> | null | undefined,
  screens: Array<{ id: string }>,
  registry?: Registry | null,
): DisplayConfig {
  const known = new Set(screens.map((screen) => screen.id));
  const maxScreens = maxDisplayScreens(registry);
  const seen = new Set<string>();
  const order: string[] = [];
  for (const id of display?.order ?? []) {
    if (typeof id === "string" && known.has(id) && !seen.has(id)) {
      seen.add(id);
      order.push(id);
      if (order.length >= maxScreens) {
        break;
      }
    }
  }
  if (order.length === 0) {
    order.push(
      ...screens.slice(0, maxScreens).map((screen) => screen.id),
    );
  }
  const home =
    display?.home && order.includes(display.home)
      ? display.home
      : defaultDisplayHome(order);
  const rawReturn = Number(display?.return_after);
  const returnAfter = Number.isFinite(rawReturn)
    ? clamp(Math.round(rawReturn), 0, maxReturnAfter(registry))
    : defaultReturnAfter(registry);
  return {
    order,
    home,
    return_after: returnAfter,
    header: normalizeHeader(display?.header),
  };
}

export function defaultBindings(
  component: ComponentInfo,
  registry: Registry,
): Record<string, string> {
  const subjects = new Set(registry.subjects.map((subject) => subject.name));
  const bindings: Record<string, string> = {};
  for (const slot of component.bindings) {
    if (slot.default && subjects.has(slot.default)) {
      bindings[slot.slot] = slot.default;
    }
  }
  return bindings;
}

export function instanceRect(instance: LayoutInstance): Rect {
  return {
    x: instance.x ?? 0,
    y: instance.y ?? 0,
    w: instance.w ?? 0,
    h: instance.h ?? 0,
  };
}

export function makeInstance(
  component: ComponentInfo,
  registry: Registry,
  rect: Rect,
): DraftInstance {
  return {
    key: uid("instance"),
    component: component.name,
    ...(componentSupportsEntity(component.name) ? { id: newCardId() } : {}),
    x: Math.round(rect.x),
    y: Math.round(rect.y),
    w: Math.round(rect.w),
    h: Math.round(rect.h),
    bindings: defaultBindings(component, registry),
  };
}

export function createBlankScreen(id: string): DraftScreen {
  return { key: uid("screen"), id, instances: [] };
}

export function blankScreens(): DraftScreen[] {
  return [createBlankScreen("home")];
}

export function nextScreenId(screens: DraftScreen[]): string {
  const used = new Set(screens.map((screen) => screen.id));
  for (let index = 2; index < 100; index += 1) {
    const candidate = `screen_${index}`;
    if (!used.has(candidate)) {
      return candidate;
    }
  }
  return `screen_${uid("x").slice(-4)}`;
}

export function sanitizeScreenId(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 32);
}

export interface ParsedDocument {
  screens: DraftScreen[];
  chrome: ChromeConfig;
  display: DisplayConfig;
}

export interface ParsedLibrary {
  screens: DraftScreen[];
  displays: Record<string, DisplayConfig>;
}

type RawScreen = LayoutScreen & {
  chrome?: { header?: boolean };
};

function parseScreens(rawScreens: LayoutScreen[], legacy: boolean): DraftScreen[] {
  const used = new Set(
    rawScreens.flatMap((screen) =>
      screen.instances
        .map((instance) => instance.id)
        .filter((id): id is string => Boolean(id)),
    ),
  );
  const legacyHeader =
    legacy &&
    rawScreens.some((screen) =>
      screen.instances.some(
        (instance) => instance.component === HEADER_COMPONENT,
      ),
    );
  return rawScreens.map((screen) => {
    const raw = screen as RawScreen;
    const draft: DraftScreen = {
      key: uid("screen"),
      id: screen.id,
      instances: screen.instances
        .filter((instance) => !isChromeComponent(instance.component))
        .map((instance) => {
          let id = instance.id;
          if (!id && componentSupportsEntity(instance.component)) {
            id = newCardId();
            while (used.has(id)) {
              id = newCardId();
            }
            used.add(id);
          }
          return {
            ...instance,
            ...(id ? { id } : {}),
            key: uid("instance"),
          };
        }),
    };
    if (typeof raw.chrome?.header === "boolean") {
      draft.chrome = { header: raw.chrome.header };
    } else if (
      legacy &&
      legacyHeader &&
      !screen.instances.some(
        (instance) => instance.component === HEADER_COMPONENT,
      )
    ) {
      // Old documents pinned the header on the screens that had it.
      draft.chrome = { header: false };
    }
    return draft;
  });
}

function cleanScreens(screens: DraftScreen[]): LayoutScreen[] {
  return screens.map((screen) => {
    const clean: LayoutScreen = {
      id: screen.id,
      instances: screen.instances
        .filter(
          (instance) =>
            !instance.pinned && !isChromeComponent(instance.component),
        )
        .map(stripDraft),
    };
    if (screen.chrome?.header === false) {
      clean.chrome = { header: false };
    }
    return clean;
  });
}

export function fromDocument(document: LayoutDocument): ParsedDocument {
  const screens = parseScreens(document.screens, !document.chrome);
  const chrome = document.chrome
    ? normalizeChrome(document.chrome)
    : {
        header: {
          ...defaultChromeHeader(),
          enabled: document.screens.some((screen) =>
            screen.instances.some(
              (instance) => instance.component === HEADER_COMPONENT,
            ),
          ),
        },
      };
  const rawDisplay = document.display;
  const display: DisplayConfig = rawDisplay
    ? {
        order: rawDisplay.order,
        home: rawDisplay.home,
        return_after: rawDisplay.return_after,
        header: chrome.header,
      }
    : defaultDisplay(screens, null, chrome.header);
  return {
    screens,
    chrome,
    display: normalizeDisplay(display, screens),
  };
}

export function fromLibrary(
  document: LibraryDocument,
  registry?: Registry | null,
): ParsedLibrary {
  const screens = parseScreens(document.screens ?? [], false);
  const displays: Record<string, DisplayConfig> = {};
  for (const [entryId, raw] of Object.entries(document.displays ?? {})) {
    displays[entryId] = normalizeDisplay(raw, screens, registry);
  }
  return { screens, displays };
}

function cleanDisplays(
  displays: Record<string, DisplayConfig>,
  screens: DraftScreen[],
  registry?: Registry | null,
): Record<string, DisplayConfig> {
  const known = new Set(screens.map((screen) => screen.id));
  const maxScreens = maxDisplayScreens(registry);
  const maxReturn = maxReturnAfter(registry);
  const clean: Record<string, DisplayConfig> = {};
  for (const [entryId, display] of Object.entries(displays)) {
    const seen = new Set<string>();
    const order: string[] = [];
    for (const id of display.order) {
      if (known.has(id) && !seen.has(id)) {
        seen.add(id);
        order.push(id);
        if (order.length >= maxScreens) {
          break;
        }
      }
    }
    if (order.length === 0) {
      continue;
    }
    const home = order.includes(display.home)
      ? display.home
      : order.includes("home")
        ? "home"
        : order[0];
    clean[entryId] = {
      order,
      home,
      return_after: clamp(Math.round(display.return_after), 0, maxReturn),
      header: normalizeHeader(display.header),
    };
  }
  return clean;
}

export function toLibrary(
  screens: DraftScreen[],
  displays: Record<string, DisplayConfig>,
  revision = 0,
  registry?: Registry | null,
): LibraryDocument {
  return {
    schema_version: 1,
    revision,
    screens: cleanScreens(screens),
    displays: cleanDisplays(displays, screens, registry),
  };
}

export function toDocument(
  screens: DraftScreen[],
  base: LayoutDocument | null,
  device: string,
  display: DisplayConfig,
): LayoutDocument {
  return {
    schema_version: base?.schema_version ?? 1,
    revision: base?.revision ?? 1,
    device,
    chrome: { header: normalizeHeader(display.header) },
    display: {
      order: display.order,
      home: display.home,
      return_after: display.return_after,
    },
    screens: cleanScreens(screens),
  };
}

export function stripDraft(instance: LayoutInstance): LayoutInstance {
  const clean: LayoutInstance = { component: instance.component };
  if (instance.pinned) {
    clean.pinned = true;
    return clean;
  }
  clean.x = instance.x;
  clean.y = instance.y;
  clean.w = instance.w;
  clean.h = instance.h;
  if (instance.id !== undefined) {
    clean.id = instance.id;
  }
  if (instance.entity) {
    clean.entity = instance.entity;
  }
  if (instance.title !== undefined) {
    clean.title = instance.title;
  }
  if (instance.subtitle !== undefined) {
    clean.subtitle = instance.subtitle;
  }
  if (instance.action !== undefined) {
    clean.action = instance.action;
  }
  if (instance.action_target !== undefined) {
    clean.action_target = instance.action_target;
  }
  if (instance.popup !== undefined) {
    clean.popup = instance.popup;
  }
  if (instance.popup_entity !== undefined) {
    clean.popup_entity = instance.popup_entity;
  }
  if (instance.bindings && Object.keys(instance.bindings).length > 0) {
    clean.bindings = { ...instance.bindings };
  }
  return clean;
}

export function documentSignature(document: LayoutDocument): string {
  return JSON.stringify(document.screens);
}

export function overlaps(instances: DraftInstance[]): Set<string> {
  const placed = instances.filter((instance) => !instance.pinned);
  const flagged = new Set<string>();
  for (let first = 0; first < placed.length; first += 1) {
    for (let second = first + 1; second < placed.length; second += 1) {
      const a = placed[first];
      const b = placed[second];
      const ar = instanceRect(a);
      const br = instanceRect(b);
      if (
        ar.x < br.x + br.w &&
        br.x < ar.x + ar.w &&
        ar.y < br.y + br.h &&
        br.y < ar.y + ar.h
      ) {
        flagged.add(a.key);
        flagged.add(b.key);
      }
    }
  }
  return flagged;
}

export function snap(value: number, grid = 8): number {
  return Math.round(value / grid) * grid;
}

export function clamp(value: number, low: number, high: number): number {
  if (high < low) {
    return low;
  }
  return Math.min(Math.max(value, low), high);
}

export function sizeOf(component: ComponentInfo): { w: number; h: number } {
  const [w, h] = component.default_size ?? [320, 160];
  return { w, h };
}

export function findFreeSpot(
  component: ComponentInfo,
  instances: DraftInstance[],
  registry: Registry,
  visible?: ChromeVisibility,
): Rect {
  const { w, h } = sizeOf(component);
  const chrome = chromeMetrics(registry, visible);
  const minX = 8;
  const minY = chrome.top + 8;
  const maxX = Math.max(minX, registry.limits.panel_width - w - 8);
  const maxY = Math.max(minY, registry.limits.panel_height - chrome.bottom - h - 8);
  const placed = instances.filter((instance) => !instance.pinned);

  const collides = (x: number, y: number): boolean =>
    placed.some((instance) => {
      const rect = instanceRect(instance);
      return (
        x < rect.x + rect.w &&
        rect.x < x + w &&
        y < rect.y + rect.h &&
        rect.y < y + h
      );
    });

  for (let y = minY; y <= maxY; y += 8) {
    for (let x = minX; x <= maxX; x += 8) {
      if (!collides(x, y)) {
        return { x: snap(x), y: snap(y), w, h };
      }
    }
  }
  return {
    x: snap(clamp(minX, minX, maxX)),
    y: snap(clamp(minY, minY, maxY)),
    w,
    h,
  };
}

export function validateLibrary(
  screens: DraftScreen[],
  displays: Record<string, DisplayConfig>,
  registry: Registry,
): string[] {
  const errors: string[] = [];
  const maxScreens = maxDisplayScreens(registry);
  if (screens.length === 0) {
    errors.push("The library needs at least one screen.");
  }
  if (screens.length > maxScreens) {
    errors.push(`At most ${maxScreens} screens are allowed.`);
  }
  const ids = new Set<string>();
  const screenIds = new Set(screens.map((screen) => screen.id));
  const cardIds = new Set<string>();
  const components = componentMap(registry);
  for (const screen of screens) {
    if (!screen.id || screen.id.length > 32) {
      errors.push("Every screen needs an id of at most 32 characters.");
    }
    if (ids.has(screen.id)) {
      errors.push(`Duplicate screen id "${screen.id}".`);
    }
    ids.add(screen.id);
    if (screen.instances.length > registry.limits.max_instances) {
      errors.push(
        `"${screen.id}" has more than ${registry.limits.max_instances} instances.`,
      );
    }
    for (const instance of screen.instances) {
      const component = components.get(instance.component);
      if (!component) {
        errors.push(`"${screen.id}" uses unknown component "${instance.component}".`);
        continue;
      }
      if (!component.placeable) {
        errors.push(`"${component.name}" is not placeable.`);
      }
      if (component.pinned) {
        continue;
      }
      const rect = instanceRect(instance);
      if (rect.x < 0 || rect.y < 0) {
        errors.push(`${component.name} is placed outside the screen.`);
      }
      if (rect.x + rect.w > registry.limits.panel_width) {
        errors.push(`${component.name} extends past the right edge.`);
      }
      if (rect.y + rect.h > registry.limits.panel_height) {
        errors.push(`${component.name} extends past the bottom edge.`);
      }
      const min = component.min_size;
      const max = component.max_size;
      if (
        min &&
        max &&
        (rect.w < min[0] ||
          rect.h < min[1] ||
          rect.w > max[0] ||
          rect.h > max[1])
      ) {
        errors.push(`${component.name} is outside its allowed size range.`);
      }

      const hasCard =
        instance.id !== undefined ||
        instance.entity !== undefined ||
        instance.title !== undefined ||
        instance.subtitle !== undefined ||
        instance.action !== undefined ||
        instance.action_target !== undefined ||
        instance.popup !== undefined ||
        instance.popup_entity !== undefined;
      if (hasCard) {
        if (!componentSupportsEntity(component.name)) {
          errors.push(`${component.name} does not support card data.`);
        }
        if (!instance.id || !/^[a-z0-9_-]+$/i.test(instance.id)) {
          errors.push(`${component.name} needs a valid card id.`);
        } else if (instance.id.length > 32) {
          errors.push(`${component.name} card id is too long.`);
        } else if (cardIds.has(instance.id)) {
          errors.push(`Duplicate card id "${instance.id}".`);
        } else {
          cardIds.add(instance.id);
        }
        const domain = entityDomain(instance.entity);
        if (instance.entity) {
          const allowed = CARD_ENTITY_DOMAINS[component.name] ?? [];
          if (!/^[a-z][a-z0-9_]*\.[a-z0-9_]+$/.test(instance.entity)) {
            errors.push(`${component.name} has an invalid entity id.`);
          } else if (!allowed.includes(domain ?? "")) {
            errors.push(
              `${component.name} cannot show a ${domain ?? "unknown"} entity.`,
            );
          }
        }
        if ((instance.title?.length ?? 0) > 48) {
          errors.push(`${component.name} title is too long.`);
        }
        if ((instance.subtitle?.length ?? 0) > 48) {
          errors.push(`${component.name} subtitle is too long.`);
        }
        const action = instance.action ?? "none";
        if (
          ![
            "none",
            "toggle",
            "turn_on",
            "turn_off",
            "navigate",
            "popup",
          ].includes(action)
        ) {
          errors.push(`${component.name} has an invalid action.`);
        } else if (action === "navigate") {
          if (!instance.action_target || !screenIds.has(instance.action_target)) {
            errors.push(`${component.name} navigates to an unknown screen.`);
          }
        } else if (action === "popup") {
          if (component.name !== "heating_card") {
            errors.push(`${component.name} cannot open the heating popup.`);
          }
          if (instance.popup !== "heating") {
            errors.push(`${component.name} has an invalid popup.`);
          }
          if (instance.action_target !== undefined) {
            errors.push(`${component.name} has an action target with a popup.`);
          }
          if (
            instance.popup_entity !== undefined &&
            (!/^[a-z][a-z0-9_]*\.[a-z0-9_]+$/.test(instance.popup_entity) ||
              entityDomain(instance.popup_entity) !== "climate")
          ) {
            errors.push(`${component.name} needs a climate control entity.`);
          }

        } else if (action !== "none") {
          if (!instance.entity) {
            errors.push(`${component.name} needs an entity for ${action}.`);
          } else if (!CARD_CONTROL_DOMAINS.has(domain ?? "")) {
            errors.push(`${component.name} cannot control a ${domain} entity.`);
          }
        } else if (instance.action_target !== undefined) {
          errors.push(`${component.name} has an action target without navigate.`);
        }
        if (action !== "popup" && instance.popup !== undefined) {
          errors.push(`${component.name} has a popup without a popup action.`);
        }
        if (action !== "popup" && instance.popup_entity !== undefined) {
          errors.push(
            `${component.name} has a control entity without a popup action.`,
          );
        }
      }

      for (const [slot, subject] of Object.entries(instance.bindings ?? {})) {
        const slotInfo = component.bindings.find((item) => item.slot === slot);
        const subjectInfo = registry.subjects.find((item) => item.name === subject);
        if (!slotInfo) {
          errors.push(`${component.name} has no slot "${slot}".`);
        } else if (!subjectInfo) {
          errors.push(`${component.name}.${slot} binds unknown subject "${subject}".`);
        } else if (subjectInfo.type !== slotInfo.type) {
          errors.push(
            `${component.name}.${slot} expects ${slotInfo.type}, not ${subjectInfo.type}.`,
          );
        }
      }
    }
  }

  const maxReturn = maxReturnAfter(registry);
  for (const [entryId, display] of Object.entries(displays)) {
    const label = `Display "${entryId}"`;
    if (display.header.title.length > registry.limits.max_chrome_title) {
      errors.push(`${label} has a header title that is too long.`);
    }
    if (display.order.length === 0) {
      errors.push(`${label} needs at least one screen.`);
    }
    if (display.order.length > maxScreens) {
      errors.push(`${label} can have at most ${maxScreens} screens.`);
    }
    const seen = new Set<string>();
    for (const id of display.order) {
      if (!screenIds.has(id)) {
        errors.push(`${label} includes unknown screen "${id}".`);
      } else if (seen.has(id)) {
        errors.push(`${label} includes "${id}" more than once.`);
      }
      seen.add(id);
    }
    if (!display.order.includes(display.home)) {
      errors.push(`${label} must use one of its screens as home.`);
    }
    if (
      !Number.isInteger(display.return_after) ||
      display.return_after < 0 ||
      display.return_after > maxReturn
    ) {
      errors.push(
        `${label} return timeout must be a whole number from 0 to ${maxReturn} seconds.`,
      );
    }
  }
  return errors;
}

export function presetFor(
  registry: Registry,
  instances: DraftInstance[],
  visible?: ChromeVisibility,
): DraftInstance[] {
  const components = componentMap(registry);
  const chrome = chromeMetrics(registry, visible);
  const width = registry.limits.panel_width;
  const top = chrome.top + 12;
  const preset: Array<{ name: string; x: number; y: number; w?: number; h?: number }> = [
    { name: "main_light_card", x: 24, y: top },
    { name: "heating_card", x: 24, y: top + 168 },
    { name: "blinds_card", x: 364, y: top + 168 },
  ];

  const added: DraftInstance[] = [];
  for (const item of preset) {
    const component = components.get(item.name);
    if (!component || !component.placeable || component.pinned) {
      continue;
    }
    const { w, h } = sizeOf(component);
    const rect = {
      x: clamp(item.x, 0, width - (item.w ?? w)),
      y: clamp(item.y, chrome.top, registry.limits.panel_height - chrome.bottom - h),
      w: item.w ?? w,
      h: item.h ?? h,
    };
    if (
      instances.some((instance) => {
        const existing = instanceRect(instance);
        return (
          rect.x < existing.x + existing.w &&
          existing.x < rect.x + rect.w &&
          rect.y < existing.y + existing.h &&
          existing.y < rect.y + rect.h
        );
      })
    ) {
      continue;
    }
    added.push(makeInstance(component, registry, rect));
  }
  return added;
}
