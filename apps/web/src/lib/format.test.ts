import { describe, expect, it } from "vitest";
import { ago, plain, groupIndian, humanize, inr, inrShort, ms, percent, shortId } from "./format";

describe("inr", () => {
  it("groups digits the Indian way", () => {
    expect(inr(3840000)).toBe("₹38,40,000");
    expect(inr(3142146)).toBe("₹31,42,146");
    expect(inr(600000)).toBe("₹6,00,000");
    expect(inr(12345678)).toBe("₹1,23,45,678");
    expect(inr(999)).toBe("₹999");
    expect(inr(0)).toBe("₹0");
  });
  it("shows paise only when there are some", () => {
    expect(inr(1234.5)).toBe("₹1,234.50");
    expect(inr(1234)).toBe("₹1,234");
  });
  it("handles negatives and missing values", () => {
    expect(inr(-1500)).toBe("−₹1,500");
    expect(inr(null)).toBe("—");
    expect(inr(undefined)).toBe("—");
    expect(inr(Number.NaN)).toBe("—");
  });
  it("groups raw digits", () => {
    expect(groupIndian("1000")).toBe("1,000");
    expect(groupIndian("100000")).toBe("1,00,000");
  });
});

describe("inrShort", () => {
  it("uses lakh and crore for large amounts", () => {
    expect(inrShort(600000)).toBe("₹6 L");
    expect(inrShort(3142146)).toBe("₹31.42 L");
    expect(inrShort(12000000)).toBe("₹1.2 Cr");
    expect(inrShort(8500)).toBe("₹8,500");
  });
});

describe("small formatters", () => {
  it("formats percent and latency", () => {
    expect(percent(0.931)).toBe("93%");
    expect(ms(850)).toBe("850 ms");
    expect(ms(2400)).toBe("2.4 s");
    expect(ms(null)).toBe("—");
  });
  it("shortens ids and humanises names", () => {
    expect(shortId("01JOB00000000000000000000A")).toBe("00000A");
    expect(humanize("send_rfq")).toBe("Send RFQ");
    expect(humanize("task_status_changed")).toBe("Task status changed");
  });
  it("says how long ago, against a given clock", () => {
    const now = new Date("2026-12-06T10:00:00Z");
    expect(ago("2026-12-06T09:59:50Z", now)).toBe("just now");
    expect(ago("2026-12-06T09:50:00Z", now)).toBe("10 min ago");
    expect(ago("2026-12-06T07:00:00Z", now)).toBe("3 h ago");
    expect(ago("2026-12-04T10:00:00Z", now)).toBe("2 d ago");
  });
});

describe("acronyms", () => {
  it("stay upper case in titles and in the middle of a sentence", () => {
    expect(humanize("issue_po")).toBe("Issue PO");
    expect(humanize("bom_extractor")).toBe("BOM extractor");
    expect(plain("issue_po")).toBe("issue PO");
    expect(plain("project_manager")).toBe("project manager");
  });
});
