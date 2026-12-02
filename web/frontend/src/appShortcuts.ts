import { baseBinMs } from "./math";
import type { DatasetMeta } from "./types";

type ShortcutEvent = Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "shiftKey" | "altKey">;

export function viewerShortcut(event: ShortcutEvent) {
  const key = event.key.toLowerCase();
  if (event.altKey || (event.metaKey && event.ctrlKey)) return null;
  if (event.metaKey || event.ctrlKey) {
    if (key === "e") return event.shiftKey ? "export-csv" : "export-figures";
    if (event.shiftKey) return key === "." || key === ">" ? "filter-units" : null;
    if (key === ",") return "settings";
    if (key === "o") return "open";
    return null;
  }
  if (key === "?") return "help";
  if (event.shiftKey) {
    if (key === "p") return "palette";
    if (key === "<" || key === ",") return "coarser";
    if (key === ">" || key === ".") return "finer";
    return null;
  }
  switch (key) {
    case "[": case "arrowleft": return "previous-unit";
    case "]": case "arrowright": return "next-unit";
    case "arrowup": return "previous-bin";
    case "arrowdown": return "next-bin";
    case "escape": return "clear-selection";
    case "-": return "subtract";
    case "d": return "display";
    case "f": return "invert";
    case "p": return "polar";
    case "1": return "rf";
    case "2": return "delay";
    case "3": return "timeline";
    default: return null;
  }
}

export function steppedTimeResolutionMs(
  meta: DatasetMeta,
  currentResolutionMs: number,
  direction: -1 | 1,
): number {
  return currentResolutionMs + direction * baseBinMs(meta);
}
