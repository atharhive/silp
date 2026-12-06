# Eval report: heldout

Date: 2026-12-06  
Commit: `79e5c5f`  
Profile: deterministic (no model called)

| Area | Metric | Value |
|---|---|---|
| BOM (15 cases) | line-item precision / recall / F1 | 1.000 / 1.000 / 1.000 |
| BOM | quantity exact match | 1.000 |
| BOM | unit match | 1.000 |
| Bid levelling (15 cases) | landed-cost error (MAPE) | 0.0000 % |
| Bid levelling | scope-gap recall / false gaps | 1.000 / 0 |
| Bid levelling | top-1 ranking accuracy (10 unambiguous cases) | 1.000 |
| Lead time (15 cases, 91 lines) | risk-level accuracy | 1.000 |
| Trust (194 claims) | claims with a real citation | 100.0 % |
| Trust | calibration error (ECE, 5 bins) | 0.006 (mean confidence 0.99, case accuracy 1.00) |
| Cost | model calls, spend | 0, ₹0.00 |

| Skill | latency p50 | latency p95 | runs |
|---|---|---|---|
| bom_extractor | 0.6 ms | 1.2 ms | 15 |
| bid_leveler | 4.0 ms | 5.5 ms | 15 |
| leadtime_risk | 0.1 ms | 0.2 ms | 15 |

## Not measured here

Model-dependent paths are not in this report: BOQ extraction from messy PDFs and scans, the planner, and cloud versus offline cost and latency. They need `OPENROUTER_API_KEY` (cloud) or Ollama (offline). No number for them is claimed anywhere in this repository.
