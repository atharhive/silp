import { describe, expect, it } from "vitest";
import { parseAmount, validatePolicy } from "./policy";

describe("policy form rules", () => {
  it("reads rupee amounts however they are typed", () => {
    expect(parseAmount("5,00,000")).toBe(500000);
    expect(parseAmount("₹ 500000")).toBe(500000);
    expect(parseAmount("0")).toBeNull();
    expect(parseAmount("-5")).toBeNull();
    expect(parseAmount("12.5")).toBeNull();
    expect(parseAmount("")).toBeNull();
  });
  it("accepts a valid draft", () => {
    expect(validatePolicy({ project_manager: "5,00,000", finance: "50,00,000", hours: "24" }).value).toEqual({ pm: 500000, fin: 5000000, hours: 24 });
  });
  it("requires finance to be above the project manager, as the server does", () => {
    expect(validatePolicy({ project_manager: "100", finance: "100", hours: "24" }).errors.finance).toMatch(/higher/);
  });
  it("bounds the escalation time", () => {
    expect(validatePolicy({ project_manager: "1", finance: "2", hours: "0" }).errors.hours).toBeDefined();
    expect(validatePolicy({ project_manager: "1", finance: "2", hours: "721" }).errors.hours).toBeDefined();
  });
});
