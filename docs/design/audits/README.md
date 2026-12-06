# Unslop audits

One file per page, written with the [unslop](../../../.agents/skills/unslop/SKILL.md) method
(Damir Sokolovsky, CC BY 4.0): every group in its signs list was checked for the page, using the
source, the stored screenshots in `apps/web/e2e/__snapshots__/` (light and dark) and a scan of the
source for the mechanical signs.

## Direction

- **Product.** A console where site teams and finance watch an AI procurement agent work, and approve what it wants to send or order.
- **Character.** Exact, quiet, evidence-first.
- **World.** A site office and a ledger: paper-white and graphite, amber like safety tape.
- **Accent.** Construction amber, used for the primary action, the live dot and nothing else.
- **Moment.** The evidence: citation chips, the confidence meter and the bid-comparison table. These
  carry the richness; the chrome around them stays plain.

## The scan (whole app)

Run over `apps/web/src` (not tests): no gradient except the neutral loading shimmer, no glow or
coloured shadow (one popover shadow, tokenised), no uppercase or tracked labels, no emoji, no
exclamation marks, no hype words, no greeting headline, no weight above 500, no italics, no
`transition-all`, no `hover:scale`, no blur or glass, one arbitrary pixel value (a 1px radius on a
meter segment). Pulsing is used only on the live dot and on a running step.

## Found while auditing, fixed in e078d4d and after

- The `sm:` breakpoint does not exist in this theme, so those utilities did nothing: the top-bar
  search had no label, the signed-in name was hidden and the limits form stacked. Now `md:`.
- Acronyms read as "Issue po" and "Send rfq". Now "Issue PO", "Send RFQ", "BOM extractor".
- The logo was a round amber dot, the same shape as the live and status dots. Now a flat square.
- The job graph was too small to read and cropped on both sides. Now a readable zoom, anchored left.
- The Overview jobs table and activity feed were cramped at 1280 px.
- Form errors were not announced to screen readers. Now `role="alert"`.
- The simulated time on the Time machine page moved between screenshots and was not marked as time.

## Pages

- [Sign in](login.md)
- [Overview](overview.md)
- [Jobs](jobs.md)
- [Job detail](job-detail.md)
- [Approvals](approvals.md)
- [Bid comparison](bids.md)
- [Files](files.md)
- [Audit log](audit.md)
- [Team and roles](team.md)
- [Costs and performance](costs.md)
- [Time machine](time-machine.md)
