// Build the existing Track info menu item for rows with a catalog path.
export function trackInfoAction(target, { path, kind = "music", disabledReason = "" } = {}) {
  const reason = disabledReason || (!path ? "Track info is unavailable for this item."
    : !["music", "liner", "bed"].includes(kind) ? "Track info is unavailable for this kind of audio." : "");
  return {
    id: "info",
    label: "Track info",
    primary: true,
    disabledReason: reason,
    run: (button, originatingCell) => target.dispatchEvent(new CustomEvent("autodj:edit-points", {
      bubbles: true,
      detail: { path, kind, opener: originatingCell || button?.closest?.("td") || button },
    })),
  };
}
