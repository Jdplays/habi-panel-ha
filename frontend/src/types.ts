export type BindingType = "int" | "string" | "float";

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

export interface ChromeTab {
  label: string;
  target: string;
  icon: string;
}

export interface ChromeHeader {
  enabled: boolean;
  title: string;
  widgets: ChromeWidgets;
  weather_entity?: string;
  indoor_entity?: string;
  outdoor_entity?: string;
}

export interface ChromeFooter {
  enabled: boolean;
  tabs: ChromeTab[];
}

export interface ChromeConfig {
  header: ChromeHeader;
  footer: ChromeFooter;
}

/** Per-screen removals; an omitted flag means “use the global setting”. */
export interface ScreenChrome {
  header?: boolean;
  footer?: boolean;
}

export interface LayoutScreen {
  id: string;
  instances: LayoutInstance[];
  chrome?: ScreenChrome;
}

export interface LayoutDocument {
  schema_version: number;
  revision: number;
  device: string;
  chrome?: ChromeConfig;
  screens: LayoutScreen[];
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
  instances: DraftInstance[];
  chrome?: ScreenChrome;
}

export type ChromeSlot = "header" | "footer";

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
