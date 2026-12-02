import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const temporary = await mkdtemp(join(tmpdir(), "rf-web-keys-"));
const data = join(temporary, "data");
const answer = randomUUID();
let server;
let browser;
try {
  await mkdir(data);
  const fixture = join(data, "keyboard.json");
  const unit = [[[1, 2, 3], [2, 3, 4]]];
  await writeFile(fixture, JSON.stringify({
    unitsSpikeCounts: [unit, unit], unitsSpikeCountsSize: [2, 1, 2, 3],
    unitPool: [11, 22], xPositions: [-5, 5], yPositions: [0],
    timeBinEdges: [-0.1, 0, 0.1, 0.2],
    responseUnits: "spike_count", responseNormalization: "none",
    spikeCountDefinition: "each_qualifying_trial_contributes_once_per_final_spatial_bin",
    occupancyTimeSec: [[0.2, 0.4]], occupancyTimeSecSize: [1, 2],
    occupancyTimeDefinition: "sum_of_qualifying_trial_durations_per_final_spatial_bin",
  }));

  server = spawn(process.env.PYTHON || "python", [
    "-m", "uvicorn", "rfmapping_web.app:app", "--host", "127.0.0.1", "--port", "0",
  ], {
    cwd: join(web, "backend"),
    env: {
      ...process.env, RFMAPPING_RF_ROOT: data, RFMAPPING_STATIC_ROOT: join(web, "frontend/dist"),
      RFMAPPING_CACHE_ROOT: join(temporary, "cache"), RFMAPPING_GATE_DB: join(temporary, "gate.sqlite3"),
      RFMAPPING_OUTPUT_ROOT: temporary, RFMAPPING_FIGURE_EXPORT_ROOT: temporary,
      MOUSELINE_LOGIN_ANSWER: answer, MOUSELINE_AUTH_GENERATION: "browser-test",
    },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let origin;
  const logs = createInterface({ input: server.stderr });
  for await (const line of logs) {
    const match = line.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
    if (match) { origin = match[1]; break; }
    if (!line.startsWith("INFO:")) process.stderr.write(line + "\n");
  }
  assert.ok(origin, "The temporary Web backend must start");
  browser = await chromium.launch();
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(origin + "/rfmapping/");
  await page.locator("input[name=answer]").fill(answer);
  await page.getByRole("button", { name: "Continue" }).click();
  const path = page.getByRole("textbox", { name: "Remote path" });
  await page.getByRole("button", { name: "keyboard.json" }).waitFor();
  await path.fill(fixture);
  await path.press("Enter");
  const unitPicker = page.getByRole("combobox", { name: "Current unit" });
  const polar = page.getByRole("checkbox", { name: "Polar layout" });
  const tab = page.locator(".view-tabs .active");
  const press = (key) => page.keyboard.press(key);
  const dialog = (name) => page.getByRole("dialog", { name });

  await page.getByRole("button", { name: "Compose figures…" }).waitFor();
  await page.waitForFunction(() => !document.querySelector(".figure-button")?.disabled);
  assert.equal(await unitPicker.inputValue(), "11");
  await press("ArrowRight");
  assert.equal(await unitPicker.inputValue(), "22");
  await press("[");
  assert.equal(await unitPicker.inputValue(), "11");
  const initialTab = await tab.innerText();
  await press("3");
  assert.match(await tab.innerText(), /Timeline/);
  await press("1");
  assert.equal(await tab.innerText(), initialTab);
  const initialPolar = await polar.isChecked();
  await press("p");
  assert.equal(await polar.isChecked(), !initialPolar);

  await unitPicker.focus();
  await press("p");
  assert.equal(await polar.isChecked(), !initialPolar);
  const input = page.getByRole("textbox", { name: "RF range start" });
  const initialRange = await input.inputValue();
  await input.fill("100");
  await input.press("End");
  await input.press("Shift+ArrowLeft");
  assert.deepEqual(await input.evaluate((node) => [node.selectionStart, node.selectionEnd]), [2, 3]);
  await input.press("2");
  assert.equal(await input.inputValue(), "102");
  await input.press("Control+e");
  assert.equal(await page.getByRole("dialog").count(), 0);
  await input.fill(initialRange);
  await input.press("Enter");
  await press("Control+Alt+e");
  assert.equal(await page.getByRole("dialog").count(), 0);

  await press("?");
  await dialog("Keyboard Shortcuts").waitFor();
  await press("ArrowRight");
  await press("3");
  await press("Escape");
  await dialog("Keyboard Shortcuts").waitFor({ state: "hidden" });
  assert.equal(await unitPicker.inputValue(), "11");
  assert.equal(await tab.innerText(), initialTab);

  for (const modifier of ["Control", "Meta"]) {
    for (const [key, name] of [[",", "Settings"], ["o", /Open RF mapping file/],
      ["e", "Figure Export Composer"], ["Shift+e", "Export Displayed"]]) {
      await press(modifier + "+" + key);
      await dialog(name).waitFor();
      await press("ArrowRight");
      await press("Escape");
      await dialog(name).waitFor({ state: "hidden" });
      assert.equal(await unitPicker.inputValue(), "11");
    }
  }
  assert.deepEqual(errors, []);
  console.log("Chromium passed viewer navigation, editable controls, modal isolation and Control/Meta commands.");
} finally {
  await browser?.close();
  if (server && server.exitCode === null && server.signalCode === null) {
    const stopped = once(server, "exit");
    server.kill();
    await stopped;
  }
  await rm(temporary, { recursive: true, force: true });
}
