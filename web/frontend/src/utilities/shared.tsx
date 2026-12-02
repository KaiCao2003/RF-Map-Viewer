import { useEffect, useRef, useState } from "react";
import { apiUrl } from "../api";
import RemoteBrowser from "../components/RemoteBrowser";

export type ToolId = "ccg" | "roi" | "companions";
export interface ToolItem {
  id: ToolId;
  name: string;
  description: string;
  version: string;
  installedVersion: string | null;
  updateAvailable: boolean;
}
export function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function downloadLink(path: string) {
  const start = "/api/utilities/";
  return path.startsWith(start) ? apiUrl("utilities/" + path.slice(start.length)) : undefined;
}

export function useOperation() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function run<T>(work: (signal: AbortSignal) => Promise<T>, apply: (result: T) => void) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setError("");
    setBusy(true);
    try {
      const result = await work(controller.signal);
      if (!controller.signal.aborted) apply(result);
    } catch (caught) {
      if (!controller.signal.aborted) setError(message(caught));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return { run, busy, error };
}

export function PathField({
  label,
  value,
  onChange,
  kind = "directory",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  kind?: "directory" | "ap-binary";
}) {
  const [browse, setBrowse] = useState(false);
  return (
    <div className="tool-field">
      <label>
        {label}
        <input required value={value} onChange={(e) => onChange(e.target.value)} />
      </label>
      <button
        type="button"
        aria-label={"Browse " + label}
        aria-expanded={browse}
        onClick={() => setBrowse(!browse)}
      >
        Browse…
      </button>
      {browse && (
        <RemoteBrowser
          kind={kind}
          initialPath={kind === "directory" || !value ? value : value.slice(0, value.lastIndexOf("/"))}
          title={label}
          onOpen={(path) => {
            onChange(path);
            setBrowse(false);
          }}
        />
      )}
    </div>
  );
}

export function ProbeField({ value, onChange }: { value: string; onChange: (probe: string) => void }) {
  return (
    <label>
      Probe
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option>ProbeA</option>
        <option>ProbeB</option>
      </select>
    </label>
  );
}
