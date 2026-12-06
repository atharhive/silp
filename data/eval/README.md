# Eval data

Two generated sets, 15 cases each, for three deterministic skill paths. Regenerate with
`python scripts/make_eval_data.py`. Run with `make eval SPLIT=dev|heldout`.

| Folder | Case | Expected value comes from |
|---|---|---|
| `bom/NN.csv` + `NN.expected.json` | A BOQ with 3 to 7 items, thousands separators, a blank row and a "Total" footer | the items written into the file |
| `bids/NN.json` | BOM lines plus 2 to 4 vendor quotes | landed total = price x quantity x (1 + GST) + freight, worked out in the generator; gaps = lines the generator left out; a winner only when one vendor is cheapest and fastest on every line |
| `leadtime/NN.json` | 4 to 8 lines with a lead time and a site date | slack = site date - lead time - today, thresholds from PRD 8.5 |

- **dev** (seed 20261206) is what I looked at while building. **heldout** (seed 20270115) uses
  different vendors, items and quantities and was run once after the skills were frozen.
- Everything is **synthetic and fictional**. The expected values are computed by arithmetic
  written separately from the skills, but they test arithmetic and parsing, not how the skills
  cope with real vendors' paperwork. Near-perfect scores here say the maths is right. They do not
  say the agent is right on real documents.
- Not covered: BOQs as scanned PDFs or messy spreadsheets, quote parsing from PDFs, the planner,
  and any model-backed behaviour. Those need a model key and a labelled real-world set, which this
  repository does not have.
- Found by the first run: the unit table does not know `sheet` (it reports the line as a gap
  rather than guessing a price basis). The sets use `nos` for plywood instead. It is a real
  limitation, not hidden.
