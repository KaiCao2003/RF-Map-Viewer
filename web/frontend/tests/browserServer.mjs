import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { delimiter, dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

export async function startViewer(temporary, data, module = "rfmapping_web.app:app") {
  const answer = randomUUID();
  const server = spawn(
    process.env.PYTHON || "python",
    ["-m", "uvicorn", module, "--host", "127.0.0.1", "--port", "0"],
    {
      cwd: join(web, "backend"),
      env: {
        ...process.env,
        PYTHONPATH: [join(web, "backend"), join(web, "frontend/tests")].join(delimiter),
        RFMAPPING_RF_ROOT: data,
        RFMAPPING_STATIC_ROOT: join(web, "frontend/dist"),
        RFMAPPING_CACHE_ROOT: join(temporary, "cache"),
        RFMAPPING_GATE_DB: join(temporary, "gate.sqlite3"),
        RFMAPPING_OUTPUT_ROOT: temporary,
        RFMAPPING_FIGURE_EXPORT_ROOT: temporary,
        MOUSELINE_LOGIN_ANSWER: answer,
        MOUSELINE_AUTH_GENERATION: "browser-test",
      },
      stdio: ["ignore", "ignore", "pipe"],
    },
  );
  let origin;
  const logs = createInterface({ input: server.stderr });
  for await (const line of logs) {
    const match = line.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
    if (match) {
      origin = match[1];
      break;
    }
    if (!line.startsWith("INFO:")) process.stderr.write(line + "\n");
  }
  assert.ok(origin, "The temporary Web backend must start");
  return {
    origin,
    answer,
    async close() {
      if (server.exitCode === null && server.signalCode === null) {
        const stopped = once(server, "exit");
        server.kill();
        await stopped;
      }
    },
  };
}
