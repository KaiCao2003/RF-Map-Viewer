import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright-core";
import { startViewer } from "./browserServer.mjs";

const temp = await mkdtemp(join(tmpdir(), "rf-web-addons-"));
const data = join(temp, "data");
let service, browser, page;
try {
  await mkdir(data);
  service = await startViewer(temp, data, "utility_browser_fixture:app");
  browser = await chromium.launch();
  page = await browser.newPage({ viewport: { width: 1260, height: 850 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(service.origin + "/rfmapping/");
  await page.locator("input[name=answer]").fill(service.answer);
  await page.getByRole("button", { name: "Continue" }).click();
  const button = (name) => page.getByRole("button", { name, exact: true });
  const byTool = (name) => page.getByRole("region", { name, exact: true });
  const openStore = () => button("Add-ons…").click();
  const back = () => button("‹ Add-ons").click();
  const ccg = "Cross-correlogram",
    roi = "Annotate ROI",
    companions = "Generate probe and waveforms";
  await openStore();
  for (const name of [ccg, roi, companions]) {
    const row = byTool(name);
    assert.equal(await row.getByRole("button", { name: "Open" }).count(), 0);
    await row.getByRole("button", { name: "Install" }).click();
    await row.getByRole("button", { name: "Open" }).waitFor();
  }
  await writeFile(join(temp, "publish-new"), "");
  await button("Check for updates").click();
  for (const name of [ccg, roi, companions]) {
    const row = byTool(name);
    await row.getByRole("button", { name: "Update" }).click();
    await row.getByText("Installed 1.1.0", { exact: true }).waitFor();
  }
  const session = join(data, "260702_1"),
    sorting = join(session, "kilosort/ProbeA/kilosort_1");
  await byTool(ccg).getByRole("button", { name: "Open" }).click();
  await button("Browse Session folder").click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /260702_1 Folder/ })
    .click();
  await button("Use this folder").click();
  assert.equal(await page.getByLabel("Session folder", { exact: true }).inputValue(), session);
  await button("Load units").click();
  await page.getByLabel("Third unit (optional)").selectOption("33");
  await button("Compute CCG").click();
  await page.getByRole("img", { name: /Unit 11 → unit 22/ }).waitFor();
  assert.equal(await page.getByRole("img", { name: /rate in Hz/ }).count(), 3);
  const downloading = page.waitForEvent("download");
  await button("Save Unit 11 → unit 22 as SVG").click();
  const svgDownload = await downloading;
  const svg = await readFile(await svgDownload.path(), "utf8");
  assert.ok(svg.includes("<svg") && svg.includes('fill="white"') && svg.includes("Lag (ms)"));

  await back();
  await byTool(companions).getByRole("button", { name: "Open" }).click();
  await page.getByLabel("Kilosort folder", { exact: true }).fill(sorting);
  await page.getByLabel("Raw AP binary", { exact: true }).fill(join(session, "recording.dat"));
  await page.getByLabel("Channels including sync").fill("3");
  await page.getByLabel("Sampling rate (Hz)").fill("10000");
  await page.getByLabel("AP gain (µV/count)").fill("0.25");
  await button("Generate files").click();
  const zipLink = page.getByRole("link", { name: "Download files (.zip)" });
  await zipLink.waitFor({ timeout: 60000 });
  const zip = await page.request.get(await zipLink.getAttribute("href"));
  assert.equal(zip.status(), 200);
  const zipBytes = await zip.body();
  for (const member of ["positions.probe", "channels.csv", "waveform/ProbeA/manifest.json", "units.csv"]) {
    assert.ok(zipBytes.includes(Buffer.from(member)), "Missing archive entry " + member);
  }
  await button("Close Add-ons").click();
  const rf = join(session, "data/rfmapping/good/window/ProbeA/utility.json");
  const pathInput = page.getByRole("textbox", { name: "Remote path" });
  await pathInput.fill(rf);
  await pathInput.press("Enter");
  await page.getByRole("combobox", { name: "Current unit" }).waitFor();
  await openStore();
  await byTool(roi).getByRole("button", { name: "Open" }).click();
  const name = page.getByLabel("ROI name", { exact: true });
  await page.getByRole("checkbox", { name: "Unit 11", exact: true }).waitFor();
  await name.fill("Anterior relay");
  await button("Load or create ROI").click();
  await page.getByRole("group", { name: /ProbeA · Anterior relay/ }).waitFor();
  await page.getByRole("checkbox", { name: "Unit 11", exact: true }).check();
  await button("Save ROI").click();
  const npy = page.getByRole("link", { name: "Download Anterior relay_unit.npy" });
  await npy.waitFor();
  const saved = await page.request.get(await npy.getAttribute("href"));
  assert.equal(saved.status(), 200);
  assert.equal((await saved.body()).subarray(0, 6).toString("latin1"), "\x93NUMPY");
  await back();
  await byTool(roi).getByRole("button", { name: "Open" }).click();
  await npy.waitFor();
  assert.equal(await name.inputValue(), "Anterior relay");
  assert.ok(await page.getByRole("checkbox", { name: "Unit 11", exact: true }).isChecked());
  await back();
  for (const tool of [ccg, roi, companions]) {
    await byTool(tool).getByRole("button", { name: "Remove" }).click();
    await byTool(tool).getByRole("button", { name: "Install" }).waitFor();
  }
  assert.deepEqual(errors, []);
  console.log(
    "Chromium verified install, update and removal of three utilities, CCG rates, named ROI save/reopen and probe/waveform ZIP downloads.",
  );
} catch (err) {
  if (page) console.error((await page.locator("body").innerText()).slice(-3200));
  throw err;
} finally {
  await browser?.close();
  await service?.close();
  await rm(temp, { recursive: true, force: true });
}
