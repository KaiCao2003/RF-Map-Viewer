import { useEffect, useMemo, useState } from "react";
import { utilityRequest } from "../api";
import ProbeLayout, { type ProbeSelection } from "../components/ProbeLayout";
import type { DatasetMeta, ProbeGeometry } from "../types";
import { downloadLink, useOperation } from "./shared";

interface Annotation {
  name: string;
  probe: string;
  unitIds: number[];
  filename: string;
  downloadUrl: string | null;
  geometry: ProbeGeometry;
}

export default function RoiTool({
  meta,
  positionsPath,
}: {
  meta: DatasetMeta | null;
  positionsPath: string | null;
}) {
  const [name, setName] = useState(""),
    [data, setData] = useState<Annotation | null>(null);
  const [picked, setPicked] = useState(new Set<number>()),
    [region, setRegion] = useState<ProbeSelection | null>(null);
  const [regionIds, setRegionIds] = useState<number[]>([]),
    [filter, setFilter] = useState("");
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useOperation();
  const ids = useMemo(() => data?.geometry.units.map((u) => u.unitId) ?? [], [data]);
  const endpoint = "roi/" + encodeURIComponent(meta?.id ?? "");
  function url(label?: string) {
    const query = new URLSearchParams();
    if (positionsPath) query.set("positionsPath", positionsPath);
    if (label) query.set("name", label);
    return endpoint + "?" + query;
  }
  function apply(record: Annotation) {
    setName(record.name);
    setData(record);
    setPicked(new Set(record.unitIds));
    setRegion(null);
    setRegionIds([]);
    setNotice("");
  }
  useEffect(() => {
    if (meta) void run((signal) => utilityRequest<Annotation>(url(), "GET", undefined, signal), apply);
  }, [meta?.id, positionsPath]);
  function toggle(id: number) {
    setNotice("");
    setPicked((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  function applyRegion(add: boolean) {
    setNotice("");
    setPicked((old) => {
      const next = new Set(old);
      for (const id of regionIds) {
        if (add) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }
  if (!meta)
    return (
      <div className="tool-body">
        <p>
          Open an RF map with probe positions to annotate its units. You can attach positions in the viewer’s
          Probe panel.
        </p>
      </div>
    );
  const editable = data && name.trim() === data.name && !busy;
  return (
    <div className="tool-body">
      <form
        className="tool-line"
        onSubmit={(e) => {
          e.preventDefault();
          void run((signal) => utilityRequest<Annotation>(url(name.trim()), "GET", undefined, signal), apply);
        }}
      >
        <label>
          ROI name
          <input value={name} required onChange={(e) => setName(e.target.value)} />
        </label>
        <button disabled={busy || !name.trim()}>Load or create ROI</button>
      </form>
      {busy && <p role="status">Reading annotation…</p>}
      {error && <p role="alert">{error}</p>}
      {data && (
        <fieldset disabled={!editable}>
          <legend>
            {data.probe} · {data.name}
          </legend>
          <div className="roi-view">
            <ProbeLayout
              geometry={data.geometry}
              availableUnitIds={ids}
              currentClusterId={-1}
              annotatedUnitIds={picked}
              selection={region}
              onSelection={(s, units) => {
                setRegion(s);
                setRegionIds(s ? units : []);
              }}
              onCluster={(id) => {
                if (editable) toggle(id);
              }}
            />
            <div className="roi-unit-picker">
              <label>
                Find unit
                <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} />
              </label>
              <div className="roi-units">
                {ids
                  .filter((id) => String(id).includes(filter.trim()))
                  .map((id) => (
                    <label key={id}>
                      <input type="checkbox" checked={picked.has(id)} onChange={() => toggle(id)} />
                      Unit {id}
                    </label>
                  ))}
              </div>
            </div>
          </div>
          <div className="tool-line">
            <button disabled={!regionIds.length} onClick={() => applyRegion(true)}>
              Add region
            </button>
            <button disabled={!regionIds.length} onClick={() => applyRegion(false)}>
              Remove region
            </button>
            <span>{picked.size} selected</span>
          </div>
          <div className="tool-actions">
            <button
              className="primary"
              onClick={() =>
                void run(
                  (signal) =>
                    utilityRequest<Annotation>(
                      url(),
                      "PUT",
                      { name: data.name, unitIds: [...picked].sort((a, b) => a - b) },
                      signal,
                    ),
                  (saved) => {
                    apply({ ...data, ...saved });
                    setNotice("Saved " + saved.filename);
                  },
                )
              }
            >
              Save ROI
            </button>
            {data.downloadUrl && (
              <a href={downloadLink(data.downloadUrl)} download>
                Download {data.filename}
              </a>
            )}
          </div>
        </fieldset>
      )}
      {notice && <p role="status">{notice}</p>}
    </div>
  );
}
