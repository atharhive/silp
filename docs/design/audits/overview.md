# Audit: Overview

Screenshots: `apps/web/e2e/__snapshots__/` (light and dark).

## Result

Four plain numbers, no sparklines or mini bars. Alerts and approvals are text with a dot. Fixed: the active-jobs table overflowed its panel and the activity rows were truncated by a type column that repeated the summary.

## Signs checked

- Surfaces and color: none found
- Type: none found
- Icons: none found
- Spacing: none found
- Copy: none found
- Components: none found
- Motion: none found

## Changed

- Activity rows now drop the type column in narrow panels (`compact`).
- Job text width reduced so the age column is visible at 1280 px.

## Left as is, or a suggestion

A chart of spend over days would fit here once real cloud spend exists; the demo has none, so nothing was invented.
