import { useEffect, useState } from "react";
import { utilityRequest } from "../api";
import { downloadLink, PathField, message, ProbeField, useOperation } from "./shared";

interface Job {
  id: string;
  status: "queued" | "running" | "complete" | "failed";
  message: string;
  downloadUrl: string | null;
}
const LAST_JOB = "rfmapping-companions-job-v1";

export default function CompanionsTool({ initialFolder }: { initialFolder: string }) {
  const [source, setSource] = useState(initialFolder),
    [probe, setProbe] = useState("ProbeA");
  const [positions, setPositions] = useState(true),
    [waveforms, setWaveforms] = useState(true);
  const [goodOnly, setGoodOnly] = useState(true),
    [singleShank, setSingleShank] = useState(false);
  const [rawFile, setRaw] = useState(""),
    [gain, setGain] = useState(""),
    [channels, setChannels] = useState(""),
    [rate, setRate] = useState("30000");
  const [job, setJob] = useState<Job | null>(null),
    [jobId, setJobId] = useState(() => sessionStorage.getItem(LAST_JOB) ?? "");
  const [pollError, setPollError] = useState(""),
    [retry, setRetry] = useState(0);
  const { busy, error, run } = useOperation();
  useEffect(() => {
    if (!jobId) return;
    const controller = new AbortController();
    let timer: number | undefined;
    async function poll() {
      try {
        const current = await utilityRequest<Job>(
          "companions/jobs/" + encodeURIComponent(jobId),
          "GET",
          undefined,
          controller.signal,
        );
        if (controller.signal.aborted) return;
        setJob(current);
        setPollError("");
        if (current.status === "queued" || current.status === "running") timer = window.setTimeout(poll, 900);
      } catch (caught) {
        if (!controller.signal.aborted) setPollError(message(caught));
      }
    }
    void poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [jobId, retry]);
  const inProgress =
    busy || Boolean(jobId && !pollError && (!job || job.status === "running" || job.status === "queued"));
  return (
    <div className="tool-body">
      <fieldset disabled={inProgress}>
        <legend>Recording</legend>
        <PathField label="Kilosort folder" value={source} onChange={setSource} />
        <ProbeField value={probe} onChange={setProbe} />
      </fieldset>
      <fieldset disabled={inProgress}>
        <legend>Outputs</legend>
        <div className="tool-checks">
          <label>
            <input type="checkbox" checked={positions} onChange={(e) => setPositions(e.target.checked)} />
            Probe positions
          </label>
          <label>
            <input type="checkbox" checked={waveforms} onChange={(e) => setWaveforms(e.target.checked)} />
            Waveforms
          </label>
          <label>
            <input type="checkbox" checked={goodOnly} onChange={(e) => setGoodOnly(e.target.checked)} />
            Good units only
          </label>
          <label>
            <input type="checkbox" checked={singleShank} onChange={(e) => setSingleShank(e.target.checked)} />
            Single shank (no channel_shanks.npy)
          </label>
        </div>
      </fieldset>
      {waveforms && (
        <fieldset disabled={inProgress}>
          <legend>Waveform recording</legend>
          <PathField kind="ap-binary" label="Raw AP binary" value={rawFile} onChange={setRaw} />
        </fieldset>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(
            (signal) =>
              utilityRequest<Job>(
                "companions/jobs",
                "POST",
                {
                  source,
                  probe,
                  positions,
                  waveforms,
                  goodOnly,
                  singleShank,
                  ...(waveforms
                    ? { rawFile, rawChannels: Number(channels), sampleRate: Number(rate), gain: Number(gain) }
                    : {}),
                },
                signal,
              ),
            (next) => {
              setJob(next);
              setJobId(next.id);
              setPollError("");
              sessionStorage.setItem(LAST_JOB, next.id);
            },
          );
        }}
      >
        {waveforms && (
          <fieldset disabled={inProgress}>
            <legend>AP calibration</legend>
            <div className="tool-grid">
              <label>
                Channels including sync
                <input
                  required
                  type="number"
                  min="1"
                  step="1"
                  value={channels}
                  onChange={(e) => setChannels(e.target.value)}
                />
              </label>
              <label>
                Sampling rate (Hz)
                <input
                  required
                  type="number"
                  min="0.000001"
                  step="any"
                  value={rate}
                  onChange={(e) => setRate(e.target.value)}
                />
              </label>
              <label>
                AP gain (µV/count)
                <input
                  required
                  type="number"
                  min="0.000001"
                  step="any"
                  value={gain}
                  onChange={(e) => setGain(e.target.value)}
                />
              </label>
            </div>
          </fieldset>
        )}
        <button
          className="primary"
          disabled={
            inProgress || !source.trim() || (!positions && !waveforms) || (waveforms && !rawFile.trim())
          }
        >
          Generate files
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {pollError && (
        <p role="alert">
          {pollError} <button onClick={() => setRetry((n) => n + 1)}>Check status</button>
        </p>
      )}
      {job && (
        <div className="tool-result" role="status">
          <strong>
            {job.status === "complete"
              ? "Files ready"
              : job.status === "failed"
                ? "Generation failed"
                : "Generating files…"}
          </strong>
          <span>{job.message}</span>
          {job.status === "complete" && job.downloadUrl && (
            <a href={downloadLink(job.downloadUrl)} download>
              Download files (.zip)
            </a>
          )}
        </div>
      )}
    </div>
  );
}
