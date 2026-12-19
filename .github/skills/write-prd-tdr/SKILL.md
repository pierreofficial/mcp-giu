---
name: write-prd-tdr
description: Use when writing or updating a product requirements document (PRD, docs/prd/Pnn-*.md) or a technical decision record (TDR, docs/tdr/Dnn-*.md), including numbering, templates, statuses, superseding an old decision, and keeping the indexes and links in sync.
---

# Write a PRD or TDR

PRDs say **what** students get and why. TDRs say **how** we build it and why that choice. Read [docs/README.md](../../../docs/README.md) first: it defines numbering and statuses.

## Which one?

| You are… | Write |
|---|---|
| Adding or changing something a student can do or see (a tool, an output, a page, a privacy promise) | PRD |
| Choosing a technology, architecture, storage, security mechanism, or anything with real alternatives | TDR |
| Both (a new capability that needs a new technical choice) | A PRD, then a TDR, linked both ways |
| Fixing a typo or clarifying without changing meaning | Edit in place, update `last_updated` |

## Steps for a new document

1. **Pick the next number.** List `docs/prd/` or `docs/tdr/` and take the next free two-digit number (`P09`, `D12`). Numbers are never reused, even if a document is dropped or superseded.
2. **Copy the template:** [docs/prd/_template.md](../../../docs/prd/_template.md) or [docs/tdr/_template.md](../../../docs/tdr/_template.md). File name: `Pnn-short-kebab-title.md` / `Dnn-short-kebab-title.md`.
3. **Fill in the front matter:** `id`, `title`, `status` (start as `Draft` for PRDs, `Proposed` for TDRs), the date (`last_updated` for PRDs, `date` for TDRs, as `YYYY-MM-DD`), owner or deciders, and `related_tdrs` / `related_prds`.
4. **Write the body:**
   - PRD: problem, users, user stories with concrete GIU examples (for example "the quiz moved from Sunday to Tuesday", a TA office-hours table), numbered requirements (`R1`…), non-goals, acceptance criteria as checkboxes with their milestone, open questions, related TDRs.
   - TDR: context, decision, options considered (each with pros and cons), consequences and trade-offs, evidence (what was measured or verified, with the date), open points, related PRDs.
   - Mark anything undecided as **open** with an owner or milestone. Don't invent decisions.
   - No personal data: no student IDs, real names, real CMS HTML or credentials. Course and season IDs and URL patterns are fine.
   - Diagrams in Mermaid, at most about 15 nodes each.
5. **Link it:** add a row to the index in [docs/README.md](../../../docs/README.md); add links from related PRDs/TDRs and engineering docs.
6. **Get it agreed** in the PR. When agreed, set the status to `Approved` (PRD) or `Accepted` (TDR).

## Changing a decision

- PRDs can be updated in place as the product changes: update `last_updated` and explain in the PR. A PRD replaced as a whole is superseded like a TDR.
- **Accepted TDRs are history.** Only fix typos and broken links in place. To change a decision, write a **new** TDR with `supersedes: Dnn`; in the old one set `status: Superseded by Dmm` and `superseded_by: Dmm`. Don't delete the old one.
- Dropping a PRD: set `status: Dropped` with a one-line reason.
- Update every doc that relied on the old decision (grep for its ID).

## Checklist

- [ ] Next free number; file name matches `Pnn-`/`Dnn-` pattern
- [ ] Template sections all present; front matter complete
- [ ] Consistent with existing PRDs/TDRs and the engineering docs (or supersedes them explicitly)
- [ ] Open points marked open, not guessed
- [ ] No personal data or real CMS HTML
- [ ] Index in `docs/README.md` and cross-links updated
- [ ] Relative links resolve
