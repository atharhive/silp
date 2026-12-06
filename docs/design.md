# Design system

The Command Center is a working tool for people who read it for hours, so it is quiet, dense and
exact. This page is the contract; `apps/web/src/design/` is the implementation.

## Principles

1. **Chrome is quiet, content carries the weight.** Neutral surfaces, hairline borders, almost no
   shadow. The only rich things on a screen are the numbers, the evidence and the status.
2. **One accent, used rarely.** Construction amber (`#E8A33D`) marks the primary action and live
   states. It is never a background wash, a gradient or a border glow.
3. **State is shown with a dot and a word.** Never a coloured block, and never colour alone.
4. **Every AI output shows its evidence.** Claims carry numbered citation chips that open the exact
   source text, and every result has a confidence meter that opens the four parts it is built from.
5. **Money is typeset, not decorated.** Mono, tabular, right-aligned, Indian grouping: ₹38,40,000.
6. **Words are plain.** Sentence case, no exclamation marks, no hype, no emoji. A change says what
   it compares to.

## Tokens (`src/design/tokens.css`)

| Group | Names | Notes |
|---|---|---|
| Surface | `bg`, `surface`, `surface-2` | page, panels, hover and wells |
| Line | `line`, `line-strong` | 1 px hairlines. `line-strong` for inputs |
| Text | `fg`, `fg-2`, `fg-3` | primary, secondary, muted. Three roles only |
| Accent | `accent`, `accent-hover`, `accent-fg`, `accent-text`, `accent-soft` | `accent-text` is the readable form on a light surface |
| Meaning | `success`, `warning`, `danger`, `info` and `*-soft` | strong tone for text and dots, soft for a background |

- **Themes:** light and dark. The theme follows the system and can be set in the top bar; the
  choice is remembered. `tokens.test.ts` checks WCAG AA (4.5:1) for every text and background pair
  in both themes.
- **Type:** Inter for text, JetBrains Mono for identifiers, figures and code. Six sizes: 11, 13,
  14, 16, 20 and 24 px. Weights 400 and 500. Tabular numbers everywhere a figure appears.
- **Space:** a 4 px grid (Tailwind's default step). **Radius:** 6 px, one value.
- **Depth:** borders, not shadows. One shadow exists, for menus and dialogs.
- **Icons:** Lucide only, 16 px (20 px at page level), stroke 1.5, never coloured on their own.
- **Motion:** only to show state: a pulsing dot for something running, a shimmer while loading.
  Nothing moves under `prefers-reduced-motion`.

`scripts/check-tokens.mjs` (run by `pnpm lint` and CI) fails on a hex or `rgb()` colour, a Tailwind
palette colour, an arbitrary pixel value, or an off-scale radius or shadow anywhere outside the
two token files. Tailwind itself is configured with no default palette, so `bg-red-500` does not
exist.

## Component inventory

| Component | Use | Notes |
|---|---|---|
| `Button` | actions | `primary` (amber, one per view), `secondary`, `ghost`, `danger`; 28 or 32 px high; `loading` state |
| `Badge` | roles, kinds | small, soft tone background |
| `StatusPill` | job, task and approval state | dot and word; only the running state pulses |
| `DataTable` | every list | right-aligned mono numbers, sortable headers (`aria-sort`), keyboard-openable rows, built-in loading and empty states |
| `MoneyCell` | any rupee amount | `short` gives ₹6 L / ₹1.2 Cr with the full figure on hover |
| `CitationChip` / `Claims` | evidence | numbered, opens the verbatim source snippet, kind, reference and read time |
| `ConfidenceMeter` | trust | ten ticks and a percentage; click for source coverage, grounding, self-consistency, parse quality |
| `ApprovalCard` | the approvals inbox | amount, who must decide, step, evidence; reject needs a reason; later steps wait for earlier ones |
| `EventRow` | timelines and the audit log | one plain line, expands to the full payload |
| `EmptyState` / `ErrorState` | no data, failed load | says what to do next |
| `Skeleton` | loading | shimmer, shaped like the content |
| `Field`, `Input`, `Select`, `Textarea` | forms | visible labels, hint and error text tied with `aria-describedby` |
| `Dialog` | short forms | Radix, focus-trapped |
| `PageHeader`, `Section`, `Kbd` | layout | one h1 per page, hairline sections, no cards inside cards |

## Banned

Purple or blue gradients, glass, glow, emoji as icons, hero sections inside the app, cards nested in
cards, a drop shadow on everything, decorative blobs, sparkle icons for AI, marketing words such as
seamless, supercharge or unlock, centred text in data views, a second accent colour, and animation
that does not communicate state.

## Review

Each page gets an unslop audit (see `docs/adr/0005-design-skills.md`); the report is saved in
`docs/design/audits/` with what was found and what was fixed.

Audits: [docs/design/audits/](design/audits/README.md), one file per page.

## Checks that guard it

| Check | Command | What it catches |
|---|---|---|
| Token lint | `pnpm lint` | a hex or `rgb()` colour, a default Tailwind palette class, an arbitrary radius |
| Contrast | `pnpm test` (`tokens.test.ts`) | any text and background pair under 4.5:1, in both themes |
| Unit tests | `pnpm test` | every page and component, with the API mocked |
| Browser flows | `make web-e2e` | the real app against a seeded server in Chromium |
| Visual baselines | `make web-e2e` | each page in light and dark against `apps/web/e2e/__snapshots__/` (Linux Chromium; times and ids are masked) |
| Accessibility | `cd apps/web && pnpm a11y` (server running) | Lighthouse accessibility under 95 on any page, both themes |

Refresh baselines after an intended visual change with
`pnpm exec playwright test 1-visual --update-snapshots=all`, and look at the pictures.
