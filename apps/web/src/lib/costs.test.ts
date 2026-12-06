import { describe, expect, it } from "vitest";
import { jumpTarget, shares, speedLabel } from "./costs";

describe("cost helpers", () => {
  it("scales bars to the largest value", () => {
    expect(shares([5, 10, 0])).toEqual([0.5, 1, 0]);
    expect(shares([0, 0])).toEqual([0, 0]);
    expect(shares([])).toEqual([]);
  });
  it("jumps from the simulated now", () => {
    expect(jumpTarget("2026-12-06T10:00:00+00:00", 3_600_000)).toBe("2026-12-06T11:00:00.000Z");
  });
  it("names speeds", () => {
    expect(speedLabel(1)).toBe("Real time");
    expect(speedLabel(1440)).toBe("1440x");
  });
});
