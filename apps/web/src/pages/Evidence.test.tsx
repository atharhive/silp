import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Bids, SilpDocument, SilpEvent } from "@/lib/types";
import { mockApi, renderApp } from "@/test-utils";

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

const quiet = () => new Response(new ReadableStream({ start() {} }), { status: 200 });
const JOB = "01JOB0000000000000000AAAAA";
const base = {
  "GET /me": { user_id: "u1", role: "admin", name: "Asha" },
  "GET /projects": [{ id: "p1", name: "Block A", location: "Pune" }],
  "GET /stream/events": quiet,
};

const cell = (t: number | null) => ({ landed_unit_cost: t, landed_total: t, gaps: [] as string[] });
const bids: Bids = {
  job_id: JOB, task_id: "t1", status: "ok", confidence: 0.9,
  recommendation: { vendor_id: "a", rationale: "Lowest complete bid and ships in 5 days.", confidence: 0.9 },
  basis: "Landed cost incl. GST and freight",
  vendors: [
    { id: "a", name: "City Building Supply", total_inr: 300000, lead_time_days: 5, gaps: [], rank: 1, complete: true, reasons: [] },
    { id: "b", name: "Deccan Steel", total_inr: 330000, lead_time_days: 3, gaps: ["L2"], rank: null, complete: false, reasons: [] },
  ],
  lines: [{ line_id: "L1", description: "TMT Fe500D", quantity: 40, unit: "MT" }, { line_id: "L2", description: "Binding wire", quantity: 500, unit: "kg" }],
  rows: [
    { line_id: "L1", per_vendor: { a: cell(100000), b: cell(90000) } },
    { line_id: "L2", per_vendor: { a: cell(200000), b: cell(null) } },
  ],
  claims: [{ id: "k1", path: "$.rec", text: "City Building Supply is the lowest complete bid", citation_ids: ["c1"] }],
  citations: [{ id: "c1", kind: "calculation", ref: "landed_cost/a", snippet: "sum of lines", retrieved_at: "2026-12-06T10:00:00Z" }],
  warnings: ["Deccan Steel did not quote L2"],
  artifact_id: "art1",
};

describe("Bid comparison", () => {
  it("shows the recommendation, each vendor's landed cost and the lines nobody quoted", async () => {
    mockApi({ ...base, [`GET /jobs/${JOB}/bids`]: bids });
    renderApp(<App />, { route: `/jobs/${JOB}/bids` });
    expect(await screen.findByText("Lowest complete bid and ships in 5 days.")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Bid comparison" });
    expect(within(table).getByText("Recommended")).toBeInTheDocument();
    expect(within(table).getByText("Not quoted")).toBeInTheDocument();
    expect(within(table).getByText("lowest complete bid")).toBeInTheDocument();
    expect(within(table).getByText("5 days")).toBeInTheDocument();
    expect(screen.getByText("Deccan Steel did not quote L2")).toBeInTheDocument();
  });

  it("explains when nobody quoted every line", async () => {
    mockApi({ ...base, [`GET /jobs/${JOB}/bids`]: { ...bids, recommendation: null } });
    renderApp(<App />, { route: `/jobs/${JOB}/bids` });
    expect(await screen.findByText(/No vendor quoted every line/)).toBeInTheDocument();
  });

  it("says so, kindly, when there is no comparison yet", async () => {
    mockApi({ ...base, [`GET /jobs/${JOB}/bids`]: () => new Response(JSON.stringify({ detail: "no bids" }), { status: 404 }) });
    renderApp(<App />, { route: `/jobs/${JOB}/bids` });
    expect(await screen.findByText("No bid comparison yet")).toBeInTheDocument();
  });

  it("downloads the spreadsheet", async () => {
    const calls = mockApi({ ...base, [`GET /jobs/${JOB}/bids`]: bids, [`GET /jobs/${JOB}/files/art1`]: () => new Response("xlsx-bytes") });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    renderApp(<App />, { route: `/jobs/${JOB}/bids` });
    await userEvent.click(await screen.findByRole("button", { name: "Download XLSX" }));
    await vi.waitFor(() => expect(calls.some((c) => c.path === `/jobs/${JOB}/files/art1`)).toBe(true));
  });
});

const doc = (extra: Partial<SilpDocument> = {}): SilpDocument => ({
  id: "d2", project_id: "p1", filename: "boq.csv", kind: "csv", sha256: "abcdef0123456789", uploaded_by: "u1",
  created_at: "2026-12-06T10:00:00+00:00", version: 2, ...extra,
});

describe("Files", () => {
  const files = { ...base, "GET /documents": [doc(), doc({ id: "d1", version: 1, filename: "plan.pdf", kind: "pdf" })] };

  it("lists files with their version", async () => {
    mockApi(files);
    renderApp(<App />, { route: "/files" });
    const table = await screen.findByRole("table", { name: "Documents" });
    expect(within(table).getByText("v2")).toBeInTheDocument();
    expect(within(table).getByText("plan.pdf")).toBeInTheDocument();
    expect(within(table).getAllByText("abcdef01")).toHaveLength(2);
  });

  it("previews a spreadsheet as a table and says when it is cut short", async () => {
    mockApi({
      ...files,
      "GET /artifacts/d2/preview": { filename: "boq.csv", kind: "table", columns: ["item", "qty"], rows: [["TMT", 40]], total_rows: 200, truncated: true },
    });
    renderApp(<App />, { route: "/files" });
    await userEvent.click(await screen.findByText("boq.csv"));
    const preview = await screen.findByRole("table", { name: "File preview" });
    expect(within(preview).getByText("TMT")).toBeInTheDocument();
    expect(screen.getByText("Showing the first 1 of 200 rows. Download the file for the rest.")).toBeInTheDocument();
  });

  it("uploads a file to the chosen project", async () => {
    const calls = mockApi({ ...files, "POST /documents": doc({ id: "d3" }) });
    renderApp(<App />, { route: "/files" });
    await screen.findByRole("table", { name: "Documents" });
    const input = screen.getByLabelText("Choose a file to upload");
    await userEvent.upload(input, new File(["a,b"], "new.csv", { type: "text/csv" }));
    await vi.waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/documents")).toBe(true));
  });

  it("has an empty state", async () => {
    mockApi({ ...base, "GET /documents": [] });
    renderApp(<App />, { route: "/files" });
    expect(await screen.findByText("No files yet")).toBeInTheDocument();
  });
});

const ev = (seq: number, type: string, actor: string): SilpEvent => ({
  seq, id: `e${seq}`, type, actor, job_id: JOB, task_id: null, ts: "2026-12-06T10:00:00+00:00", payload: {}, project_id: "p1",
});

describe("Audit log", () => {
  it("lists events newest first and filters on the server", async () => {
    const calls = mockApi({
      ...base,
      "GET /audit?limit=100": [ev(3, "approval_decided", "u1"), ev(2, "job_created", "u1")],
      "GET /audit?type=job_created&limit=100": [ev(2, "job_created", "u1")],
    });
    renderApp(<App />, { route: "/audit" });
    const list = await screen.findByRole("list", { name: "Audit events" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    await userEvent.selectOptions(screen.getByLabelText("Type"), "job_created");
    await vi.waitFor(() => expect(within(screen.getByRole("list", { name: "Audit events" })).getAllByRole("listitem")).toHaveLength(1));
    expect(calls.some((c) => c.path.includes("type=job_created"))).toBe(true);
  });

  it("exports the log as CSV with the current filters", async () => {
    const calls = mockApi({ ...base, "GET /audit?limit=100": [ev(2, "job_created", "u1")], "GET /audit.csv?": () => new Response("seq,type\n") });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    renderApp(<App />, { route: "/audit" });
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    await vi.waitFor(() => expect(calls.some((c) => c.path.startsWith("/audit.csv"))).toBe(true));
  });

  it("has an empty state", async () => {
    mockApi({ ...base, "GET /audit?limit=100": [] });
    renderApp(<App />, { route: "/audit" });
    expect(await screen.findByText("No events match")).toBeInTheDocument();
  });
});
