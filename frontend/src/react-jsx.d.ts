import type { HTMLAttributes } from "react";

declare module "react" {
  namespace JSX {
    interface IntrinsicElements {
      "ha-icon": HTMLAttributes<HTMLElement> & { icon?: string };
    }
  }
}
