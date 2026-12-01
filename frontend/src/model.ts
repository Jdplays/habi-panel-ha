import type {
  ChromeConfig,
  ChromeHeaderWidget,
  ChromeSlot,
  ChromeTab,
  ChromeWidgets,
  ComponentInfo,
  DraftInstance,
  DraftScreen,
  LayoutDocument,
  LayoutInstance,
  LayoutScreen,
  Rect,
  Registry,
  ScreenChrome,
} from "./types";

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
  { id: "title", label: "Room / title" },
  { id: "clock", label: "Clock and date" },
  { id: "inside", label: "Indoor temperature" },
  { id: "weather", label: "Weather and outside" },
  { id: "back", label: "Back button" },
  { id: "panel", label: "Panel settings button" },
  { id: "notifications", label: "Notifications" },
  { id: "timers", label: "Timers" },
];

export const CHROME_ICONS: Array<{ id: string; label: string; mdi: string }> = [
  { id: "home", label: "Home", mdi: "mdi:home" },
  { id: "rooms", label: "Rooms / grid", mdi: "mdi:view-grid" },
  { id: "scenes", label: "Scenes / layers", mdi: "mdi:layers" },
  { id: "cameras", label: "Camera", mdi: "mdi:video" },
  { id: "lights", label: "Light", mdi: "mdi:lightbulb" },
  { id: "climate", label: "Heating", mdi: "mdi:fire" },
  { id: "blinds", label: "Blinds", mdi: "mdi:blinds" },
  { id: "settings", label: "Settings", mdi: "mdi:cog" },
  { id: "star", label: "Star", mdi: "mdi:star" },
  { id: "music", label: "Music", mdi: "mdi:music" },
  { id: "lock", label: "Lock", mdi: "mdi:lock" },
  { id: "power", label: "Power", mdi: "mdi:power" },
  { id: "clock", label: "Clock", mdi: "mdi:clock-outline" },
  { id: "calendar", label: "Calendar", mdi: "mdi:calendar" },
  { id: "dashboard", label: "Dashboard", mdi: "mdi:view-dashboard" },
  { id: "user", label: "User", mdi: "mdi:account" },
];

const CHROME_ICON_IDS = new Set(CHROME_ICONS.map((icon) => icon.id));

export function chromeIconMdi(icon: string): string {
  return CHROME_ICONS.find((item) => item.id === icon)?.mdi ?? "mdi:circle";
}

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

export function defaultTabIcon(target: string): string {
  const key = target.toLowerCase();
  if (key.includes("home")) return "home";
  if (key.includes("room")) return "rooms";
  if (key.includes("scene")) return "scenes";
  if (key.includes("camera")) return "cameras";
  if (key.includes("light")) return "lights";
  if (key.includes("heat") || key.includes("climate")) return "climate";
  if (key.includes("blind") || key.includes("cover")) return "blinds";
  if (key.includes("setting")) return "settings";
  return "dashboard";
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
export const FOOTER_COMPONENT = "navigation_dock";

export function chromeSlotForComponent(name: string): ChromeSlot | null {
  if (name === HEADER_COMPONENT) {
    return "header";
  }
  if (name === FOOTER_COMPONENT) {
    return "footer";
  }
  return null;
}

export function isChromeComponent(name: string): boolean {
  return chromeSlotForComponent(name) !== null;
}

export interface ChromeVisibility {
  header: boolean;
  footer: boolean;
}

export interface ChromeMetrics {
  top: number;
  bottom: number;
  topComponents: ComponentInfo[];
  bottomComponents: ComponentInfo[];
}

export function chromeVisible(
  chrome: ChromeConfig,
  screen: { chrome?: ScreenChrome } | null | undefined,
): ChromeVisibility {
  return {
    header: chrome.header.enabled && screen?.chrome?.header !== false,
    footer: chrome.footer.enabled && screen?.chrome?.footer !== false,
  };
}

export function chromeMetrics(
  registry: Registry,
  visible: ChromeVisibility = { header: true, footer: true },
): ChromeMetrics {
  const pinned = registry.components.filter(
    (component) => component.placeable && component.pinned,
  );
  const topComponents = pinned.filter(
    (component) => chromeSlotForComponent(component.name) === "header",
  );
  const bottomComponents = pinned.filter(
    (component) => chromeSlotForComponent(component.name) === "footer",
  );
  return {
    top: visible.header
      ? Math.max(0, ...topComponents.map((c) => c.default_size?.[1] ?? 0))
      : 0,
    bottom: visible.footer
      ? Math.max(0, ...bottomComponents.map((c) => c.default_size?.[1] ?? 0))
      : 0,
    topComponents,
    bottomComponents,
  };
}

export function chromeTabLabel(id: string): string {
  const label = id
    .replace(/[_-]+/g, " ")
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
  return (label || "Screen").slice(0, 24);
}

export function defaultChrome(screens: Array<{ id: string }> = []): ChromeConfig {
  return {
    header: { enabled: true, title: "", widgets: defaultChromeWidgets() },
    footer: {
      enabled: true,
      tabs: screens.slice(0, 4).map((screen) => ({
        label: chromeTabLabel(screen.id),
        target: screen.id,
        icon: defaultTabIcon(screen.id),
      })),
    },
  };
}

function sanitizeTabs(tabs: ChromeTab[], screens: Array<{ id: string }>): ChromeTab[] {
  const ids = new Set(screens.map((screen) => screen.id));
  const seen = new Set<string>();
  const clean: ChromeTab[] = [];
  for (const tab of tabs) {
    if (!tab || !ids.has(tab.target) || seen.has(tab.target)) {
      continue;
    }
    seen.add(tab.target);
    clean.push({
      label: (tab.label || chromeTabLabel(tab.target)).slice(0, 24),
      target: tab.target,
      icon: CHROME_ICON_IDS.has(tab.icon)
        ? tab.icon
        : defaultTabIcon(tab.target),
    });
    if (clean.length >= 4) {
      break;
    }
  }
  return clean;
}

function normalizeChrome(chrome: ChromeConfig | undefined, screens: Array<{ id: string }>): ChromeConfig {
  const fallback = defaultChrome(screens);
  const widgets = { ...defaultChromeWidgets(), ...(chrome?.header?.widgets ?? {}) };
  return {
    header: {
      enabled: chrome?.header?.enabled ?? fallback.header.enabled,
      title: chrome?.header?.title ?? "",
      widgets,
      ...(chrome?.header?.weather_entity
        ? { weather_entity: chrome.header.weather_entity }
        : {}),
      ...(chrome?.header?.indoor_entity
        ? { indoor_entity: chrome.header.indoor_entity }
        : {}),
      ...(chrome?.header?.outdoor_entity
        ? { outdoor_entity: chrome.header.outdoor_entity }
        : {}),
    },
    footer: {
      enabled: chrome?.footer?.enabled ?? fallback.footer.enabled,
      tabs: sanitizeTabs(chrome?.footer?.tabs ?? fallback.footer.tabs, screens),
    },
  };
}

function legacyChrome(
  rawScreens: LayoutScreen[],
  screens: Array<{ id: string }>,
): ChromeConfig {
  const header = rawScreens.some((screen) =>
    screen.instances.some((instance) => instance.component === HEADER_COMPONENT),
  );
  const footer = rawScreens.some((screen) =>
    screen.instances.some((instance) => instance.component === FOOTER_COMPONENT),
  );
  return {
    header: { enabled: header, title: "", widgets: defaultChromeWidgets() },
    footer: {
      enabled: footer,
      tabs: footer ? defaultChrome(screens).footer.tabs : [],
    },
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
}

export function fromDocument(document: LayoutDocument): ParsedDocument {
  const used = new Set(
    document.screens.flatMap((screen) =>
      screen.instances
        .map((instance) => instance.id)
        .filter((id): id is string => Boolean(id)),
    ),
  );
  const legacy = !document.chrome;
  const legacyHeader =
    legacy &&
    document.screens.some((screen) =>
      screen.instances.some(
        (instance) => instance.component === HEADER_COMPONENT,
      ),
    );
  const legacyFooter =
    legacy &&
    document.screens.some((screen) =>
      screen.instances.some(
        (instance) => instance.component === FOOTER_COMPONENT,
      ),
    );
  const screens = document.screens.map((screen) => {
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
    if (screen.chrome) {
      draft.chrome = { ...screen.chrome };
    } else if (legacy) {
      const override: ScreenChrome = {};
      if (
        legacyHeader &&
        !screen.instances.some(
          (instance) => instance.component === HEADER_COMPONENT,
        )
      ) {
        override.header = false;
      }
      if (
        legacyFooter &&
        !screen.instances.some(
          (instance) => instance.component === FOOTER_COMPONENT,
        )
      ) {
        override.footer = false;
      }
      if (override.header !== undefined || override.footer !== undefined) {
        draft.chrome = override;
      }
    }
    return draft;
  });
  const chrome = document.chrome
    ? normalizeChrome(document.chrome, screens)
    : legacyChrome(document.screens, screens);
  return { screens, chrome };
}

export function toDocument(
  screens: DraftScreen[],
  base: LayoutDocument | null,
  device: string,
  chrome: ChromeConfig,
): LayoutDocument {
  const cleanScreens: LayoutScreen[] = screens.map((screen) => {
    const clean: LayoutScreen = {
      id: screen.id,
      instances: screen.instances
        .filter(
          (instance) => !instance.pinned && !isChromeComponent(instance.component),
        )
        .map(stripDraft),
    };
    if (screen.chrome?.header === false || screen.chrome?.footer === false) {
      clean.chrome = {};
      if (screen.chrome.header === false) {
        clean.chrome.header = false;
      }
      if (screen.chrome.footer === false) {
        clean.chrome.footer = false;
      }
    }
    return clean;
  });
  return {
    schema_version: base?.schema_version ?? 1,
    revision: base?.revision ?? 1,
    device,
    chrome: normalizeChrome(chrome, screens),
    screens: cleanScreens,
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

export function validateDraft(
  screens: DraftScreen[],
  registry: Registry,
  chrome: ChromeConfig,
): string[] {
  const errors: string[] = [];
  if (screens.length === 0) {
    errors.push("The document needs at least one screen.");
  }
  if (screens.length > registry.limits.max_screens) {
    errors.push(`At most ${registry.limits.max_screens} screens are allowed.`);
  }
  const ids = new Set<string>();
  const screenIds = new Set(screens.map((screen) => screen.id));
  if (chrome.header.title.length > registry.limits.max_chrome_title) {
    errors.push("The header title is too long.");
  }
  if (chrome.footer.tabs.length > registry.limits.max_chrome_tabs) {
    errors.push(
      `The footer can have at most ${registry.limits.max_chrome_tabs} tabs.`,
    );
  }
  const tabTargets = new Set<string>();
  for (const tab of chrome.footer.tabs) {
    if (!tab.label.trim()) {
      errors.push("Every footer tab needs a label.");
    } else if (tab.label.length > registry.limits.max_chrome_tab_label) {
      errors.push(`The footer tab label "${tab.label}" is too long.`);
    }
    if (!screenIds.has(tab.target)) {
      errors.push(`The footer tab "${tab.label}" targets an unknown screen.`);
    } else if (tabTargets.has(tab.target)) {
      errors.push(`The footer has more than one tab for "${tab.target}".`);
    }
    tabTargets.add(tab.target);
    if (!/^[a-z][a-z0-9_]*$/.test(tab.icon)) {
      errors.push(`The footer tab "${tab.label}" needs a valid icon.`);
    } else if (tab.icon.length > registry.limits.max_chrome_icon) {
      errors.push(`The footer tab icon "${tab.icon}" is too long.`);
    }
  }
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
