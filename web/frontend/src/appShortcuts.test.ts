import { describe, expect, it } from "vitest";
import type { DatasetMeta } from "./types";
import { viewerShortcut, steppedTimeResolutionMs } from "./appShortcuts";

const meta: DatasetMeta = {
  id: "fixture",
  name: "fixture.json",
  sourcePath: "/data/rfmapping/fixture.json",
  shape: [1, 1, 1, 4],
  unitPool: [17],
  xPositions: [0],
  yPositions: [0],
  timeBinEdges: [-0.005, -0.0025, 0, 0.0025, 0.005],
  occupancyTimeSec: [[1]],
  responseUnits: "spike_count",
  responseNormalization: "none",
  capabilities: { probe: false, hd: false, waveform: false, occupancy: true },
};

describe("viewer keyboard shortcut parity", () => {
  it("steps time resolution by one RF source bin", () => {
    expect(steppedTimeResolutionMs(meta, 5, -1)).toBeCloseTo(2.5);
    expect(steppedTimeResolutionMs(meta, 5, 1)).toBeCloseTo(7.5);
  });

  it("routes Command/Ctrl+Shift+E to displayed CSV export", () => {
    expect(viewerShortcut({ key: "E", altKey: false, metaKey: true, ctrlKey: false, shiftKey: true }))
      .toBe("export-csv");
    expect(viewerShortcut({ key: "e", altKey: false, metaKey: false, ctrlKey: true, shiftKey: true }))
      .toBe("export-csv");
  });

  it("keeps unshifted Command/Ctrl+E on the Figure Composer", () => {
    expect(viewerShortcut({ key: "e", altKey: false, metaKey: true, ctrlKey: false, shiftKey: false }))
      .toBe("export-figures");
    expect(viewerShortcut({ key: "e", altKey: false, metaKey: false, ctrlKey: false, shiftKey: true }))
      .toBeNull();
  });

  it("keeps AltGr, browser modifier chords and shifted navigation out of the viewer", () => {
    const plain = { metaKey: false, ctrlKey: false, altKey: false, shiftKey: false };
    expect(viewerShortcut({ ...plain, key: "e", ctrlKey: true, altKey: true })).toBeNull();
    expect(viewerShortcut({ ...plain, key: "O", metaKey: true, shiftKey: true })).toBeNull();
    expect(viewerShortcut({ ...plain, key: "ArrowLeft", shiftKey: true })).toBeNull();
    expect(viewerShortcut({ ...plain, key: "P", shiftKey: true })).toBe("palette");
  });
});
