import { useRef, useState } from "react";
import { utilityRequest } from "../api";
import { PathField, ProbeField, useOperation } from "./shared";

interface CcgResult {
  lagsMs: number[];
  pairs: { reference: number; target: number; ratesHz: number[] }[];
}

function RateChart({ lags, rates, title }: { lags: number[]; rates: number[]; title: string }) {
  const chart = useRef<SVGSVGElement>(null);
  const width = 540,
    height = 162,
    left = 44,
    right = 12,
    top = 12,
    bottom = 36;
  const xmax = lags.at(-1) ?? 0,
    xmin = lags[0] ?? 0;
  const ymax = rates.reduce((max, x) => Math.max(max, x), 1);
  const halfBin = lags.length > 1 ? (lags[1] - lags[0]) / 2 : 0.5;
  const xAt = (v: number) => left + ((v - xmin + halfBin) / (xmax - xmin + 2 * halfBin)) * (width - left - right);
  const yAt = (v: number) => height - bottom - (v / ymax) * (height - top - bottom);
  // Adjacent bars share their edges; one path also handles long lag windows.
  const bars = rates.map((r, i) => `V${yAt(r).toFixed(2)}H${xAt(lags[i] + halfBin).toFixed(2)}`).join("");
  return (
    <figure className="ccg-chart">
      <figcaption>{title}</figcaption>
      <svg
        ref={chart}
        xmlns="http://www.w3.org/2000/svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={title + ", rate in Hz by lag in milliseconds"}
      >
        <title>{title}</title>
        <rect width={width} height={height} fill="white" />
        <path d={`M${left},${top} V${height - bottom} H${width - right}`} fill="none" stroke="#354252" />
        <path d={`M${xAt(0)},${top} V${height - bottom}`} stroke="#a7adb5" strokeDasharray="3 3" />
        <path d={`M${left},${yAt(0)}${bars}V${yAt(0)}Z`} fill="#23598a" />
        <g fill="#293440" fontFamily="Arial, sans-serif" fontSize="10">
          <text x={left - 4} y={top + 3} textAnchor="end">
            {+ymax.toPrecision(3)}
          </text>
          <text x={left - 4} y={height - bottom} textAnchor="end">
            0
          </text>
          <text x="4" y={height / 2}>
            Hz
          </text>
          {[xmin, 0, xmax].map((v, i) => (
            <text key={i} x={xAt(v)} y={height - bottom + 15} textAnchor="middle">
              {+v.toPrecision(3)}
            </text>
          ))}
          <text x={width / 2} y={height - 3} textAnchor="middle">
            Lag (ms)
          </text>
        </g>
      </svg>
      <button
        type="button"
        aria-label={`Save ${title} as SVG`}
        onClick={() => {
          if (!chart.current) return;
          const text = new XMLSerializer().serializeToString(chart.current);
          const link = document.createElement("a");
          link.href = URL.createObjectURL(new Blob([text], { type: "image/svg+xml" }));
          link.download = title.replaceAll(" → ", "-").replaceAll(" ", "-") + "-CCG.svg";
          link.click();
          window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        }}
      >
        Save SVG
      </button>
    </figure>
  );
}

export default function CcgTool({ initialFolder }: { initialFolder: string }) {
  const [session, setSession] = useState(initialFolder),
    [probe, setProbe] = useState("ProbeA");
  const [unitsLoaded, setUnitsLoaded] = useState(false);
  const [units, setUnits] = useState<number[]>([]),
    [chosen, setChosen] = useState<string[]>(["", "", ""]);
  const [bin, setBin] = useState("1"),
    [windowMs, setWindow] = useState("50");
  const [result, setResult] = useState<CcgResult | null>(null);
  const { run, busy, error } = useOperation();
  function changeSource(change: () => void) {
    change();
    setUnitsLoaded(false);
    setUnits([]);
    setChosen(["", "", ""]);
    setResult(null);
  }
  const ids = chosen.filter((v) => v !== "").map(Number);
  return (
    <div className="tool-body">
      <fieldset disabled={busy}>
        <legend>Recording</legend>
        <PathField
          label="Session folder"
          value={session}
          onChange={(v) => changeSource(() => setSession(v))}
        />
        <div className="tool-line">
          <ProbeField value={probe} onChange={(v) => changeSource(() => setProbe(v))} />
          <button
            disabled={!session.trim()}
            onClick={() =>
              void run(
                (signal) =>
                  utilityRequest<{ unitIds: number[] }>(
                    "ccg/units?" + new URLSearchParams({ session, probe }),
                    "GET",
                    undefined,
                    signal,
                  ),
                (data) => {
                  setUnitsLoaded(true);
                  setUnits(data.unitIds);
                  setChosen([String(data.unitIds[0] ?? ""), String(data.unitIds[1] ?? ""), ""]);
                  setResult(null);
                },
              )
            }
          >
            Load units
          </button>
        </div>
      </fieldset>
      {unitsLoaded && units.length < 2 && (
        <p role="status">
          Computing a CCG requires at least two sorted units. This probe has {units.length}.
        </p>
      )}
      {units.length >= 2 && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run(
              (signal) =>
                utilityRequest<CcgResult>(
                  "ccg/compute",
                  "POST",
                  { session, probe, unitIds: ids, binMs: Number(bin), windowMs: Number(windowMs) },
                  signal,
                ),
              setResult,
            );
          }}
        >
          <fieldset disabled={busy}>
            <legend>Spike timing</legend>
            <div className="tool-grid">
              {["Reference unit", "Target unit", "Third unit (optional)"].map((label, i) => (
                <label key={label}>
                  {label}
                  <select
                    required={i < 2}
                    value={chosen[i]}
                    onChange={(e) => {
                      setChosen(chosen.map((v, j) => (i === j ? e.target.value : v)));
                      setResult(null);
                    }}
                  >
                    <option value="">{i === 2 ? "None" : "Choose unit"}</option>
                    {units.map((id) => (
                      <option key={id} disabled={chosen.some((v, j) => j !== i && v === String(id))}>
                        {id}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <div className="tool-line">
              <label>
                Bin width (ms)
                <input
                  type="number"
                  min="0.000001"
                  step="any"
                  required
                  value={bin}
                  onChange={(e) => {
                    setBin(e.target.value);
                    setResult(null);
                  }}
                />
              </label>
              <label>
                Window (± ms)
                <input
                  type="number"
                  min="0.000001"
                  step="any"
                  required
                  value={windowMs}
                  onChange={(e) => {
                    setWindow(e.target.value);
                    setResult(null);
                  }}
                />
              </label>
              <button className="primary" disabled={ids.length < 2 || new Set(ids).size !== ids.length}>
                Compute CCG
              </button>
            </div>
          </fieldset>
        </form>
      )}
      {busy && <p role="status">Reading spike data…</p>}
      {error && <p role="alert">{error}</p>}
      {result?.pairs.map((pair) => (
        <RateChart
          key={pair.reference + "-" + pair.target}
          title={`Unit ${pair.reference} → unit ${pair.target}`}
          lags={result.lagsMs}
          rates={pair.ratesHz}
        />
      ))}
    </div>
  );
}
