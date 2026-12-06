import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { Approval, Citation } from "@/lib/types";
import { ApprovalCard, ConfidenceMeter, Claims, DataTable, MoneyCell, StatusPill } from "./index";

const citation: Citation = {
  id: "c1",
  kind: "document",
  ref: "boq.csv row 4",
  snippet: "TMT Fe500D, 40 MT",
  retrieved_at: "2026-12-06T10:00:00Z",
};

describe("StatusPill", () => {
  it("shows a word, not just a colour", () => {
    render(<StatusPill status="awaiting_approval" />);
    expect(screen.getByText("Awaiting approval")).toBeInTheDocument();
  });
  it("falls back to a readable label for unknown states", () => {
    render(<StatusPill status="some_new_state" />);
    expect(screen.getByText("some new state")).toBeInTheDocument();
  });
});

describe("MoneyCell", () => {
  it("formats rupees in the Indian system", () => {
    render(<MoneyCell value={3840000} />);
    expect(screen.getByText("₹38,40,000")).toBeInTheDocument();
  });
  it("offers the full figure when shortened", () => {
    render(<MoneyCell value={3840000} short />);
    expect(screen.getByText("₹38.4 L")).toHaveAttribute("title", "₹38,40,000");
  });
});

describe("ConfidenceMeter", () => {
  it("is announced with its percentage", () => {
    render(<ConfidenceMeter value={0.93} />);
    expect(screen.getByRole("img", { name: "Confidence 93%" })).toBeInTheDocument();
  });
  it("opens the four parts of the score on click", async () => {
    render(
      <ConfidenceMeter
        value={0.8}
        breakdown={{ source_coverage: 1, grounding: 0.9, self_consistency: 0.7, parse_quality: 0.6 }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Confidence 80%/ }));
    expect(await screen.findByText("Self-consistency")).toBeInTheDocument();
    expect(screen.getByText("60%")).toBeInTheDocument();
  });
});

describe("Claims and citation chips", () => {
  it("numbers the chips and shows the source text on click", async () => {
    render(
      <Claims
        claims={[{ id: "k1", path: "$.x", text: "40 MT of TMT bars", citation_ids: ["c1"] }]}
        citations={[citation]}
      />,
    );
    expect(screen.getByText("40 MT of TMT bars")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Source 1: boq.csv row 4" }));
    expect(await screen.findByText("TMT Fe500D, 40 MT")).toBeInTheDocument();
  });
});

describe("DataTable", () => {
  const rows = [
    { id: "a", name: "Beta", total: 20 },
    { id: "b", name: "Alpha", total: 30 },
    { id: "c", name: "Gamma", total: 10 },
  ];
  const columns = [
    { key: "name", header: "Vendor", render: (r: (typeof rows)[0]) => r.name, sortValue: (r: (typeof rows)[0]) => r.name },
    { key: "total", header: "Total", align: "right" as const, render: (r: (typeof rows)[0]) => r.total, sortValue: (r: (typeof rows)[0]) => r.total },
  ];
  const names = () => screen.getAllByRole("row").slice(1).map((r) => r.textContent);

  it("sorts by a header, then reverses, then clears", async () => {
    render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} label="Vendors" />);
    expect(names()).toEqual(["Beta20", "Alpha30", "Gamma10"]);
    await userEvent.click(screen.getByRole("button", { name: "Vendor" }));
    expect(names()).toEqual(["Alpha30", "Beta20", "Gamma10"]);
    expect(screen.getByRole("columnheader", { name: "Vendor" })).toHaveAttribute("aria-sort", "ascending");
    await userEvent.click(screen.getByRole("button", { name: "Vendor" }));
    expect(names()).toEqual(["Gamma10", "Beta20", "Alpha30"]);
    await userEvent.click(screen.getByRole("button", { name: "Vendor" }));
    expect(names()).toEqual(["Beta20", "Alpha30", "Gamma10"]);
  });
  it("opens a row with the keyboard", async () => {
    const open = vi.fn();
    render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} label="Vendors" onRowClick={open} />);
    screen.getAllByRole("row")[1]!.focus();
    await userEvent.keyboard("{Enter}");
    expect(open).toHaveBeenCalledWith(rows[0]);
  });
  it("shows an empty state and a loading state", () => {
    const { rerender } = render(
      <DataTable columns={columns} rows={[]} rowKey={(r) => r.id} label="Vendors" empty={<p>No vendors</p>} />,
    );
    expect(screen.getByText("No vendors")).toBeInTheDocument();
    rerender(<DataTable columns={columns} rows={undefined} loading rowKey={(r) => r.id} label="Vendors" />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  });
});

describe("ApprovalCard", () => {
  const approval: Approval = {
    id: "a1",
    job_id: "01JOB00000000000000000000A",
    task_id: "t1",
    action: "issue_po",
    required_role: "finance",
    amount_inr: 600000,
    status: "pending",
    step_index: 1,
    decided_by: null,
    amount_limited: true,
    can_decide: true,
  };
  const card = (extra: Partial<Parameters<typeof ApprovalCard>[0]> = {}) => {
    const onDecide = vi.fn();
    render(
      <MemoryRouter>
        <ApprovalCard approval={approval} stepCount={2} onDecide={onDecide} {...extra} />
      </MemoryRouter>,
    );
    return onDecide;
  };

  it("shows the amount, who must decide and which step", () => {
    card();
    expect(screen.getByText("₹6,00,000")).toBeInTheDocument();
    expect(screen.getByText("Finance")).toBeInTheDocument();
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
  });
  it("approves in one click", async () => {
    const onDecide = card();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecide).toHaveBeenCalledWith(true, "");
  });
  it("will not reject without a reason", async () => {
    const onDecide = card();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    const submit = screen.getByRole("button", { name: "Reject" });
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason for rejecting"), "Price is above budget");
    await userEvent.click(submit);
    expect(onDecide).toHaveBeenCalledWith(false, "Price is above budget");
  });
  it("hides the buttons from someone who may not decide", () => {
    card({ approval: { ...approval, can_decide: false } });
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByText(/You cannot decide this one/)).toBeInTheDocument();
  });
  it("makes a later step wait for the earlier one", () => {
    card({ waiting: true });
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByText(/Waiting for the earlier step/)).toBeInTheDocument();
  });
  it("shows the server's refusal", () => {
    card({ error: "amount exceeds the project_manager limit" });
    expect(screen.getByRole("alert")).toHaveTextContent("amount exceeds the project_manager limit");
  });
});
