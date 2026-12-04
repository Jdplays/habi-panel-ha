export type BindingType = "int" | "string" | "float";

export type ScreenScope = "global" | "local";

export type Size = [number, number];

export interface BindingSlot {
  slot: string;
  type: BindingType;
  default?: string;
}

export interface ComponentInfo {
  name: string;
  factory: string;
  placeable: boolean;
  pinned: boolean;
  icon: string;
  bindings: BindingSlot[];
  default_size?: Size;
  min_size?: Size;
  max_size?: Size;
}

export interface Subject {
  name: string;
  type: BindingType;
}

export interface Limits {
  panel_width: number;
  panel_height: number;
  max_screens: number;
  max_instances: number;
  max_bytes: number;
  max_screen_id: number;
  max_chrome_tabs: number;
  max_chrome_tab_label: number;
  max_chrome_title: number;
  max_chrome_icon: number;
  chrome_header_widgets: string[];
  /** Library/display limits; optional for older registries. */
  default_return_after?: number;
  max_return_after?: number;
  max_library_screens?: number;
}

export interface Registry {
  schema_version: number;
  registry_version: string;
  components: ComponentInfo[];
  subjects: Subject[];
  limits: Limits;
}

export type CardAction =
  | "none"
  | "toggle"
  | "turn_on"
  | "turn_off"
  | "navigate"
  | "popup";

export interface LayoutInstance {
  component: string;
  pinned?: boolean;
  id?: string;
  entity?: string;
  /** Built-in panel relay index; only valid on main_light_card. */
  relay?: 1 | 2;
  title?: string;
  subtitle?: string;
  action?: CardAction;
  action_target?: string;
  popup?: string;
  popup_entity?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  bindings?: Record<string, string>;
}

export type ChromeHeaderWidget =
  | "title"
  | "clock"
  | "inside"
  | "weather"
  | "back"
  | "panel"
  | "notifications"
  | "timers";

export type ChromeWidgets = Record<ChromeHeaderWidget, boolean>;

export interface ChromeHeader {
  enabled: boolean;
  title: string;
  widgets: ChromeWidgets;
  weather_entity?: string;
  indoor_entity?: string;
  outdoor_entity?: string;
}

export interface ChromeConfig {
  header: ChromeHeader;
}

/** Per-screen removals; an omitted flag means “use the global setting”. */
export interface ScreenChrome {
  header?: boolean;
}

/** One logical display's composition inside the shared library. */
export interface DisplayConfig {
  /** Stable display id; also the key in `LibraryDocument.displays`. */
  id: string;
  name: string;
  /** Soft link to a paired panel entry; null when unassigned. */
  panel_entry_id: string | null;
  order: string[];
  home: string;
  return_after: number;
  header: ChromeHeader;
}

/** The subset of a display that travels to a panel. */
export interface PanelDisplay {
  order: string[];
  home: string;
  return_after: number;
}

/** A screen as it travels to the panel (no library-only scope fields). */
export interface PanelScreen {
  id: string;
  instances: LayoutInstance[];
  chrome?: ScreenChrome;
}

export interface LayoutScreen extends PanelScreen {
  scope: ScreenScope;
  owner_display_id?: string;
  archived?: boolean;
  archived_from?: string;
  modes?: Record<string, ScreenMode>;
  rules?: DynamicRule[];
}

/** One mode's overrides for a screen's cards, keyed by card id. */
export interface ScreenMode {
  /** 100–2000 ms; omitted uses the panel default. */
  transition_ms?: number;
  cards: Record<string, ModeCardRect>;
}

export interface ModeCardRect {
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  /** False animates the card out while the mode is active. */
  visible?: boolean;
}

export type Trigger =
  | {
      type: "state";
      entity: string;
      to: string | string[];
      from?: string;
      /** Seconds the condition must hold before firing. */
      for?: number;
    }
  | {
      type: "numeric";
      entity: string;
      above?: number;
      below?: number;
      for?: number;
    }
  | {
      type: "time";
      at: string;
      days?: string[];
    }
  | {
      type: "event";
      event: string;
    }
  | { type: "manual" };

/** A trigger that selects one of its screen's modes. */
export interface DynamicRule {
  id: string;
  mode: string;
  when: Trigger;
  /** 0–100; higher wins when several rules are active. */
  priority?: number;
  /** Seconds to stay active. For state/numeric, 0 means while the trigger
   * holds; for time/event/manual, 0 means until dismissed or superseded. */
  hold?: number;
  /** Switch to this screen when the rule fires. */
  navigate?: boolean;
  dismissible?: boolean;
  /** Optional display scope; omitted means every display reaching the screen. */
  displays?: string[];
}

export interface LayoutDocument {
  schema_version: number;
  revision: number;
  device: string;
  chrome?: ChromeConfig;
  display?: PanelDisplay;
  screens: PanelScreen[];
}

/** The integration's shared screen library and logical displays (schema 3). */
export interface LibraryDocument {
  schema_version: number;
  revision: number;
  screens: LayoutScreen[];
  displays: Record<string, DisplayConfig>;
}

export interface LibraryGetResult {
  library: LibraryDocument;
  panels: PanelInfo[];
}

export interface LibrarySaveResult extends LibraryGetResult {
  results: Record<string, { pushed: boolean; revision: number }>;
}

/** `library/reset` uses the same envelope as save, with optional results. */
export interface LibraryResetResult extends LibrarySaveResult {}

/** Result of a library operation that may create a screen. */
export interface LibraryOperationResult extends LibrarySaveResult {
  screen_id?: string;
}

export interface RelayInfo {
  index: 1 | 2;
  entity_id: string;
}

export interface LayoutState {
  connected: boolean;
  applied_revision: number | null;
  registry_version: string | null;
  health: string | null;
  last_validation_error: string | null;
}

export interface PanelInfo extends LayoutState {
  entry_id: string;
  name: string;
  device_id: string;
  has_layout: boolean;
  is_reset: boolean;
  /** Library panel rows carry the display assignment and relay entities. */
  online?: boolean;
  assigned_display_id?: string | null;
  display?: DisplayConfig | null;
  relays?: RelayInfo[];
}

export interface PanelsResult {
  entries: PanelInfo[];
}

export interface LayoutGetResult extends LayoutState {
  layout: LayoutDocument | null;
}

export interface DraftInstance extends LayoutInstance {
  key: string;
}

export interface DraftScreen {
  key: string;
  id: string;
  scope: ScreenScope;
  owner_display_id?: string;
  archived?: boolean;
  archived_from?: string;
  instances: DraftInstance[];
  chrome?: ScreenChrome;
  modes?: Record<string, ScreenMode>;
  rules?: DynamicRule[];
}

export type ChromeSlot = "header" | "display";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** The subset of the HA frontend object this panel uses. */
export interface HassConnection {
  sendMessagePromise<T = unknown>(message: Record<string, unknown>): Promise<T>;
  subscribeEvents(
    callback: (event: { event_type: string; data: Record<string, unknown> }) => void,
    eventType: string,
  ): Promise<() => void>;
}

export interface HassState {
  state: string;
  attributes: Record<string, unknown>;
}

export interface Hass {
  connection: HassConnection;
  language?: string;
  states: Record<string, HassState>;
}

export interface EntityInfo {
  entity_id: string;
  name: string;
  domain: string;
  state: string;
  area_id: string | null;
  area_name: string | null;
  device_class: string | null;
  unit: string | null;
}

export interface EntityRegistryEntry {
  entity_id: string;
  area_id?: string | null;
  device_id?: string | null;
  name?: string | null;
  original_name?: string | null;
  disabled_by?: string | null;
  hidden_by?: string | null;
  device_class?: string | null;
  original_device_class?: string | null;
  unit_of_measurement?: string | null;
}

export interface DeviceRegistryEntry {
  id: string;
  area_id?: string | null;
  identifiers?: string[][];
  name?: string | null;
  name_by_user?: string | null;
}

export interface AreaRegistryEntry {
  area_id: string;
  name: string;
}

export interface PanelConfig {
  config?: Record<string, unknown>;
}
