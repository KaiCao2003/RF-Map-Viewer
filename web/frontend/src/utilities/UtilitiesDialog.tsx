import { useEffect, useRef, useState } from "react";
import { utilityRequest } from "../api";
import { parentDirectory } from "../jsonChoices";
import type { DatasetMeta } from "../types";
import CcgTool from "./CcgTool";
import RoiTool from "./RoiTool";
import CompanionsTool from "./CompanionsTool";
import { type ToolItem, type ToolId, useOperation } from "./shared";
import "./utilities.css";

export default function UtilitiesDialog({
  meta,
  positionsPath,
  onClose,
}: {
  meta: DatasetMeta | null;
  positionsPath: string | null;
  onClose: () => void;
}) {
  const [items, setItems] = useState<ToolItem[]>([]),
    [tool, setTool] = useState<ToolId | null>(null);
  const [action, setAction] = useState(""),
    [notice, setNotice] = useState("");
  const owner = useRef<HTMLDialogElement>(null);
  const { busy, error, run } = useOperation();
  const source = meta ? parentDirectory(meta.sourcePath) : "";
  const active = items.find((item) => item.id === tool);
  function catalog(signal: AbortSignal, refresh = false) {
    return utilityRequest<{ items: ToolItem[] }>(
      "catalog" + (refresh ? "?refresh=true" : ""),
      "GET",
      undefined,
      signal,
    );
  }
  function refresh(explicit = false) {
    setAction(explicit ? "Checking GitHub releases…" : "Loading add-ons…");
    setNotice("");
    void run(
      (signal) => catalog(signal, explicit),
      (data) => {
        setItems(data.items);
        if (explicit) setNotice("Catalog refreshed.");
      },
    );
  }
  useEffect(() => {
    refresh();
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = owner.current;
    dialog?.showModal();
    return () => {
      dialog?.close();
      previous?.focus();
    };
  }, []);
  useEffect(() => {
    owner.current?.querySelector<HTMLElement>("header button")?.focus();
  }, [tool]);
  function change(item: ToolItem, remove = false) {
    setAction(remove ? "Removing " + item.name + "…" : "Installing " + item.name + "…");
    setNotice("");
    void run(
      async (signal) => {
        await utilityRequest(
          remove ? item.id : item.id + "/install",
          remove ? "DELETE" : "POST",
          undefined,
          signal,
        );
        return catalog(signal);
      },
      (data) => {
        setItems(data.items);
        setNotice((remove ? "Removed " : "Installed ") + item.name + ".");
      },
    );
  }
  return (
    <dialog
      className="utility-dialog"
      ref={owner}
      aria-label={active?.name ?? "Add-ons"}
      onCancel={(event) => {
        event.preventDefault();
        if (tool) setTool(null);
        else onClose();
      }}
    >
      <header>
        {tool && (
          <button type="button" onClick={() => setTool(null)}>
            ‹ Add-ons
          </button>
        )}
        <h2>{active?.name ?? "Add-ons"}</h2>
        <button type="button" className="tool-close" aria-label="Close Add-ons" onClick={onClose}>
          ×
        </button>
      </header>
      {!tool && (
        <div className="tool-body">
          <div className="tool-line catalog-heading">
            <p>Install the tools you use in this browser.</p>
            <button disabled={busy} onClick={() => refresh(true)}>
              Check for updates
            </button>
          </div>
          <div className="addon-list">
            {items.map((item) => (
              <section key={item.id} aria-label={item.name}>
                <div>
                  <h3>{item.name}</h3>
                  <p>{item.description}</p>
                  <small>
                    {item.installedVersion
                      ? "Installed " +
                        item.installedVersion +
                        (item.updateAvailable ? " · Available " + item.version : "")
                      : "Version " + item.version}
                  </small>
                </div>
                <div className="addon-actions">
                  {item.installedVersion && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() => {
                        setTool(item.id);
                        setNotice("");
                      }}
                    >
                      Open
                    </button>
                  )}
                  {(!item.installedVersion || item.updateAvailable) && (
                    <button disabled={busy} onClick={() => change(item)}>
                      {item.installedVersion ? "Update" : "Install"}
                    </button>
                  )}
                  {item.installedVersion && (
                    <button disabled={busy} onClick={() => change(item, true)}>
                      Remove
                    </button>
                  )}
                </div>
              </section>
            ))}
          </div>
          {busy && <p role="status">{action}</p>}
          {error && <p role="alert">{error}</p>}
          {!busy && notice && <p role="status">{notice}</p>}
        </div>
      )}
      {tool === "ccg" && <CcgTool initialFolder={source} />}
      {tool === "roi" && <RoiTool meta={meta} positionsPath={positionsPath} />}
      {tool === "companions" && <CompanionsTool initialFolder={source} />}
    </dialog>
  );
}
