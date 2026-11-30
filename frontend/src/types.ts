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
}

export interface Registry {
  schema_version: number;
  registry_version: string;
  components: ComponentInfo[];
  subjects: Subject[];
  limits: Limits;
}

export interface LayoutInstance {
  component: string;
  pinned?: boolean;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  bindings?: Record<string, string>;
}

export interface LayoutScreen {
  id: string;
  instances: LayoutInstance[];
}

export interface LayoutDocument {
  schema_version: number;
  revision: number;
  device: string;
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
}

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

export interface Hass {
  connection: HassConnection;
  language?: string;
}

export interface PanelConfig {
  config?: Record<string, unknown>;
}
