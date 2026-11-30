import { createRoot, type Root } from "react-dom/client";

import { App } from "./App";
import { EDITOR_CSS } from "./styles";
import type { Hass } from "./types";

const ELEMENT_NAME = "habi-panel-editor";

class HabiPanelEditor extends HTMLElement {
  private _hass?: Hass;
  private readonly mount: HTMLDivElement;
  private root?: Root;

  constructor() {
    super();
    const shadow = this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = EDITOR_CSS;
    shadow.append(style);
    this.mount = document.createElement("div");
    this.mount.style.minHeight = "100vh";
    shadow.append(this.mount);
  }

  connectedCallback(): void {
    this.root ??= createRoot(this.mount);
    this.render();
  }

  disconnectedCallback(): void {
    this.root?.unmount();
    this.root = undefined;
  }

  set hass(value: Hass | undefined) {
    this._hass = value;
    this.render();
  }

  get hass(): Hass | undefined {
    return this._hass;
  }

  private render(): void {
    this.root?.render(<App hass={this._hass} />);
  }
}

if (!customElements.get(ELEMENT_NAME)) {
  customElements.define(ELEMENT_NAME, HabiPanelEditor);
}
