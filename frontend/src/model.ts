import type {
  ComponentInfo,
  DraftInstance,
  DraftScreen,
  LayoutDocument,
  LayoutInstance,
  LayoutScreen,
  Rect,
  Registry,
} from "./types";

let counter = 0;

export function uid(prefix: string): string {
  counter += 1;
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${counter}`;
  return `${prefix}-${random}`;
}

export function componentMap(registry: Registry): Map<string, ComponentInfo> {
  return new Map(registry.components.map((component) => [component.name, component]));
}

export function isBottomPinned(name: string): boolean {
  return name.includes("dock") || name.includes("navigation");
}

export interface ChromeMetrics {
  top: number;
  bottom: number;
  topComponents: ComponentInfo[];
  bottomComponents: ComponentInfo[];
}

export function chromeMetrics(registry: Registry): ChromeMetrics {
  const pinned = registry.components.filter(
    (component) => component.placeable && component.pinned,
  );
  const topComponents = pinned.filter(
    (component) => !isBottomPinned(component.name),
  );
  const bottomComponents = pinned.filter((component) =>
    isBottomPinned(component.name),
  );
  return {
    top: Math.max(0, ...topComponents.map((c) => c.default_size?.[1] ?? 0)),
    bottom: Math.max(0, ...bottomComponents.map((c) => c.default_size?.[1] ?? 0)),
    topComponents,
    bottomComponents,
  };
}

export function pinnedInstances(registry: Registry): LayoutInstance[] {
  return registry.components
    .filter((component) => component.placeable && component.pinned)
    .map((component) => ({ component: component.name, pinned: true }));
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
    x: Math.round(rect.x),
    y: Math.round(rect.y),
    w: Math.round(rect.w),
    h: Math.round(rect.h),
    bindings: defaultBindings(component, registry),
  };
}

export function createBlankScreen(
  registry: Registry,
  id: string,
): DraftScreen {
  return {
    key: uid("screen"),
    id,
    instances: pinnedInstances(registry).map((instance) => ({
      ...instance,
      key: uid("instance"),
    })),
  };
}

export function blankScreens(registry: Registry): DraftScreen[] {
  return [createBlankScreen(registry, "home")];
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

export function fromDocument(
  document: LayoutDocument,
  registry: Registry,
): DraftScreen[] {
  return document.screens.map((screen) => ({
    key: uid("screen"),
    id: screen.id,
    instances: ensurePinned(screen.instances, registry).map((instance) => ({
      ...instance,
      key: uid("instance"),
    })),
  }));
}

export function ensurePinned(
  instances: LayoutInstance[],
  registry: Registry,
): LayoutInstance[] {
  const present = new Set(instances.map((instance) => instance.component));
  const missing = pinnedInstances(registry).filter(
    (instance) => !present.has(instance.component),
  );
  return [...instances, ...missing];
}

export function toDocument(
  screens: DraftScreen[],
  registry: Registry,
  base: LayoutDocument | null,
  device: string,
): LayoutDocument {
  const cleanScreens: LayoutScreen[] = screens.map((screen) => ({
    id: screen.id,
    instances: ensurePinned(screen.instances, registry).map(stripDraft),
  }));
  return {
    schema_version: base?.schema_version ?? 1,
    revision: base?.revision ?? 1,
    device,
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
): Rect {
  const { w, h } = sizeOf(component);
  const chrome = chromeMetrics(registry);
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
): string[] {
  const errors: string[] = [];
  if (screens.length === 0) {
    errors.push("The document needs at least one screen.");
  }
  if (screens.length > registry.limits.max_screens) {
    errors.push(`At most ${registry.limits.max_screens} screens are allowed.`);
  }
  const ids = new Set<string>();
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
): DraftInstance[] {
  const components = componentMap(registry);
  const chrome = chromeMetrics(registry);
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
