import type { DraftScreen } from "../types";

export function ScopeBadge({
  screen,
  displayName,
}: {
  screen: Pick<DraftScreen, "scope" | "archived">;
  displayName?: string;
}) {
  if (screen.archived) {
    return <span className="hp-scope-badge archived">Archived</span>;
  }
  if (screen.scope === "global") {
    return <span className="hp-scope-badge global">Global</span>;
  }
  return (
    <span className="hp-scope-badge local">
      Local{displayName ? ` · ${displayName}` : ""}
    </span>
  );
}
