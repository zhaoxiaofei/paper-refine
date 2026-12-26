---
name: paper-review
description: Pre-submission diagnostic review of a manuscript package for ANY venue or journal. The
  rules come from the pipeline's VENUE PROFILE (the profile the RUN resolved; the pipeline is
  venue-agnostic and ships its profiles as data, so no journal is assumed); the target JOURNAL is
  free text. Identifies and reports problems ONLY — never fixes them. Three phases — exhaustive
  mechanical sweeps (M1–M36, including the rewrite-parity checks and the source-hierarchy
  reconciliation), judgment passes (J1–J5, including the architecture pass), and a discovery round
  that hunts issue classes the checklist itself misses. Use this skill whenever the user asks to
  review, audit, check, proof, pre-screen, or diagnose a manuscript/submission/paper draft, mentions
  identify_issues, wants "find issues before submission", or asks to hunt for issues the standard
  checklist missed (discover mode). Even a casual "look over my paper before I submit" should
  trigger this skill.
---

# Pre-Submission Review — identify_issues

**Target venue, article type and journal (configurable).** This skill is venue-agnostic: the
pipeline that runs it selects a VENUE PROFILE (`set-venue <id>`, `setup --venue`), the ARTICLE
TYPE the submission is (`set-article-type`, `setup --article-type` — the profile carries the
venue's content types and each type's own limits) and a JOURNAL (`set-journal`), and records all
three in `pipeline_config.json`. Wherever this file quotes a number, a name or a
submission requirement, it is the **profile the run resolved**; the profile the
run was configured with is authoritative, and the prompt states it. Run standalone, use the
target journal's own author guide and say which source you used.

## Paths

- `SUBMISSION_DIR` = `./non-revised` (override: any explicit path or argument from the user)
- `OUT` = `./guided_review` — create it; ALL outputs land here
- `WORK` = `./guided_review/work` — corpus, scripts, state
- `raw-data/` (the raw-data area) — when SUBMISSION_DIR carries it: the **evidence
  area**, not submission content (see below)
- `ZOTERO_SKILL` = the path in the `$ZOTERO_SKILL` environment variable (set by
  `./install_dependencies.sh`, normally
  `external/openai-plugins/plugins/zotero/skills/zotero/scripts/zotero.py` relative to that
  checkout; override if the user provides one; if absent → fall back to manual-verification)
- `ZOT_CLI` = `zot` (pyzotero-cli) and the `$zotero-use` skill — the reference route for resolving
  citations read-only (`zot --local ... items list|get|citation|bib`, `zot fulltext get`). This
  skill never edits a citation field and never writes to the Zotero library (see M2 and Phase 1).

If `SUBMISSION_DIR` does not exist or is empty: **STOP and ask the user.**

`OUT` and `WORK` must stay **outside SUBMISSION_DIR** — never write review
artifacts into the package being reviewed. If the user's SUBMISSION_DIR is the
working directory (or contains it), put `OUT`/`WORK` in a sibling directory and
say where they went.

**The EVIDENCE areas are not the submission.** A corpus carries
`raw-data/` with the data tables,
figure/table sources and the analysis snapshot the author's own scripts
regenerate, and `human-review-feedback/` (its sibling) with the REAL
editors'/reviewers' comments from the previous submission — decision letters,
referee reports — and possibly a previous response-to-reviewers as context. A
third optional sibling, `llm-review-feedback/`, carries a machine-generated
review whose false-positive findings were filtered out upstream, so every
remaining finding is a real concern with the same standing as a human
reviewer's point (never dismissed merely because a model wrote it).
When it carries a child `original_submission/`, that child is the manuscript
version those reviewers actually saw — still evidence, never the submission:
use it only to resolve what a raised concern refers to and whether the current
corpus already answers it, and never sweep, count or quote it as the authors'
prose.
Both are the authors' INPUT and the review's evidence; neither is submitted to
the journal and no file inside either is a submission document. Their files
therefore get no document role (never "main text", "cover letter", "title page"
or "supplementary", whatever their names suggest), are never marked editable,
and are never swept, counted or quoted as the authors' prose: the converter
writes their text to `WORK/evidence/`, not `WORK/corpus/`, so M1–M29 run over
the submission only — and a feedback/response document kept *outside* the areas
is skipped by name for the same reason. Reviewer/editor feedback is *external*
prose — read it as evidence of what the review requires, never attribute its
sentences to the authors, and never treat it as a written surface to align.
`raw-data/` stays available for fact-checking and as the producer tier of M30;
`human-review-feedback/` and (when present) `llm-review-feedback/` are what the
journal modes' concern reconciliation and response letter are built from.

## Mission

Diagnose, do not fix. Produce a findings report + artifacts that the revision skill (`paper-revise`)
can consume mechanically. Length rule (replaces the former blanket exemption):
**the venue profile's abstract/main-text limits apply, relaxed by the profile's own margins** — the
numbers come from the run's venue profile (they are stated verbatim in the run's prompt and in
`venue_profiles/<id>.json`; the pipeline assumes no journal) — e.g. a profile may set abstract ≤ 150
words +10% and main text ≤ 3,000 words +25%, excluding abstract, Methods, references and figure
legends — the profile's `counting.main_text.excludes` states the venue's own span (the default
leaves those four out; Frontiers counts Methods); another content type uses its own caps with the
same margins. Words are maximal runs of non-space characters with a newline treated as space. Sweep
**M19** reports over-cap sections as formatting findings; never cut content to meet a limit, never
flag under-length abstract or main text (the limits are upper bounds and invent no minimum; the
cover-letter preference is the one configured floor), and never strengthen or weaken a claim (in
either direction) to reach one — a hedge the evidence requires is content, and stripping it is an
overclaim. Sweep **M18** always enumerates every figure legend's word count (the venue profile
requires legends to respect the article type's limit but publishes no number; an optional proxy cap
only changes the disposition). The cover letter's persuading part is
measured against the venue profile's own `cover_letter` bound — a range, or a one-sided
`at most N words` / `at least N words`
when the profile states only one side (`venue_profiles/README.md`); the built-in 300-500-word
preference applies only when the profile configures no cover-letter block — and is a Minor
formatting item, never a journal requirement; the letter's TOTAL content (salutation, body,
disclosures and signature) is compared with the profile's `cover_letter.total_max` when one is
configured; the shipped profiles set none, so that count is reported without a cap (also a Minor
formatting item, never a gate). All output in English.

**The review is OPEN-ENDED.** The M1–M36 sweeps and J1–J5 passes are a floor, not a ceiling.
After them, surface every problem the submission has — including prose quality (clarity,
register, grammar, logic, cohesion, redundancy, presentation, segmentation) and every issue a
rewrite of the text could fix — plus any defect no recorded check owns. Do not withhold a
finding because no journal rule or recorded check names it. File each instance under the check
that owns it (J3 for prose quality, J5 for architecture, the matching M-check for its class);
for anything no check owns, file an X-* finding with its own free-form class label in the
discovery round's `round2/findings_extra.json`. A review that reports only what a recorded
check names has not met this mandate. The discovery round is the same open-ended second sweep:
it reads the review's own artifacts as well as the corpus and files anything the first pass
missed.

Guidelines source: when the run resolved a venue profile (the pipeline case — the prompt names it
and `pipeline_config.json` records the `venue` and `article_type`), the PROFILE is authoritative. A
local copy of the author guidelines in the directory is used only when it names the SAME journal and
article type as the recorded profile: record the file and the date/version it states, and when it
names another journal or article type use the profile and name the local copy as ignored — a guide
left over from a previous submission must never supply the requirements. Run standalone (no resolved
profile), prefer a local copy when present; otherwise use the TARGET VENUE's own author guide -- the
pipeline's venue profile names it (`venue_profiles/<id>.json`; the profile's own `sources` field
names where its numbers come from — e.g. "Information for Authors" / Nature Portfolio author guide);
**name the source/version you relied on in the summary.** Label every guideline-dependent finding
`[required at initial submission]`, `[required at revised-submission stage — prepare now]`, or
`[recommended]`. Never present convenience conventions as blocking requirements: when the venue's
guide says initial submissions are format-flexible (Nature Portfolio's do), say so explicitly.

## Why this skill is built this way (read once)

A plain "review my manuscript" prompt reliably misses low-salience mechanical issues (undefined
acronyms, citation mismatches, inconsistent numbers), because LLM attention aggregates and skips
when a single read spans thousands of tokens. The countermeasure is procedure, not intent: every
mechanical check must
**ENUMERATE every instance into an artifact table, then audit the table row by row**. Coverage comes
from the artifact, not from attention. A sweep that reports zero findings without an artifact proves
nothing — it is indistinguishable from "didn't check".

## Hard rules

1. **Identification only** — findings, never edits. Never modify any file in SUBMISSION_DIR.
2. **Never invent.** Unresolvable value → status exactly `unresolvable`, and add the manual
   verification it needs to the manual-verification list (the status cell is an enum: `resolvable` /
   `unresolvable` / `guideline-dependent`; the instruction text lives beside it, never in it).
   Guideline rule you cannot verify → `guideline-dependent`. Missing data → note a placeholder may
   be needed; never fabricate.
3. **No silent skips.** Every check ID must end up in the coverage table with a real disposition
   (`N findings` / `clean — basis: <artifact/locations>` / `unable — <reason>`), and the verdict
   goes in the row's `disposition` cell: `detail` is free text and is read only to accept a bare
   verdict whose `Basis:`/`Reason:` is written there, so a zero-finding row is
   `clean — basis: <artifact>` in `disposition`, not a bare `clean`. "Not checked" is not an allowed
   value.
4. **Mechanical sweeps M1–M17 are EXHAUSTIVE and MANDATORY, and M18 (figure-legend lengths), M19
   (abstract/main-text length plus the cover-letter preference) and M20 (OOXML style/formatting
   uniformity, enumerated by the pipeline's code-side scan) always run with them, together with the
   adopted sweeps M21–M24 (correspondence policy, data/code-availability integrity, supplementary
   parity, concept/term families), the REWRITE-PARITY checks M25–M29 (figure-artwork/text parity,
   house-style/orthographic conventions, claim→evidence coverage, sibling-definition symmetry,
   caption-promise vs printed-schema parity), the SOURCE-HIERARCHY reconciliation M30 (a written
   claim against the code/raw data that produced it) and the EVIDENCE-INTEGRITY sweeps M31–M36
   (artwork-versus-legend consistency, a headline statistic against the correction the paper itself
   states, availability-locator finality, figure-source-data coverage, disclosure/provenance
   completeness, and M36's Zotero live-field refresh parity).** M18's optional proxy cap only
   changes whether an over-count legend is reported as an over-cap item. Only judgment passes J1–J5
   may be prioritized; J5 (architecture & rewrite-class) produces scope-level rows in
   `OUT/ARCHITECTURE.md`, not per-sentence findings. The word "non-exhaustive" never applies to a
   mechanical sweep.
5. **One finding per instance.** "Several acronyms are undefined" is not a finding; each undefined
   acronym is its own finding with its own ID, quote, and location.
6. **Sweep pattern for every mechanical check:** ENUMERATE (script preferred; scripts live in
   `WORK/`) → ARTIFACT (`OUT/artifacts/<ID>.md` for the M1/M2/M4–M17 tables; term/value occurrence
   enumerations are written to `WORK/occurrences_<slug>.md`; for M8 those are the RAW enumerations,
   and the required consolidated M8 artifact is `OUT/artifacts/M8_terms.md` (entity | variant
   forms | counts | locations | consistent?) — pass `--out OUT/artifacts` if you prefer the raw
   files alongside the others; every instance gets a row, including rows later judged OK; the
   artifact spans the whole submission corpus, not one file) → AUDIT (each row gets: a finding ID,
   `OK — <reason>`, or `unable — <reason>`) → REPORT (findings derived only from artifact rows,
   never from general impression).
7. **A sweep with zero findings is INVALID unless its artifact exists and every row is disposed.**
8. **The evidence areas (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`) are
   EVIDENCE, not submission content.** Their text never feeds a written-surface sweep (M1–M29), a
   word count (M18/M19), a file-hygiene row (M9) or a finding's evidence quote; the same holds for a
   feedback/response document kept elsewhere in the corpus, by name. M30 alone reads `raw-data/`, as
   the producer side of a written claim; the human feedback (and, when supplied, the pre-filtered
   LLM review) drives the concern reconciliation. Editors'/reviewers'/LLM-review feedback is
   external prose and is never attributed to the authors. The child
   `human-review-feedback/original_submission/`, when present, is the manuscript version the
   previous journal's reviewers actually saw — evidence for resolving what a concern refers to and
   whether the current submission already answers it, never a submission document, a sweep surface,
   a quotation source or a candidate version.

## Bundled scripts (use them — they exist so enumeration is deterministic)

All stdlib-only Python, runnable anywhere Python 3.9+ exists. Copy them into `WORK/`
**together with every sibling module they import** (`evidence_names.py`, `manuscript_words.py` — a
lone script copy fails on import) or invoke them in place; keep any adaptations in `WORK/` so runs
are reproducible.

| script | purpose |
|---|---|
| `scripts/convert_corpus.py` | Phase 1: recursive inventory + docx/xlsx/tex/bib/md/txt → plain-text corpus in `WORK/corpus/` (+ `inventory.md`/`inventory.json`); the `raw-data/` evidence area is inventoried with `area: raw-data`, is never editable, and its text goes to `WORK/evidence/` — never `WORK/corpus/` — so no submission sweep reads it |
| `scripts/extract_acronyms.py` | M1: full acronym inventory with expansions, first-use-per-context, consistency flags, PLUS the M1b long-form audit (every use of a defined acronym's un-abbreviated long form after its first use in a context — case/hyphen/plural-tolerant — as an instance table of finding rows; see sweeps.md rule (k)). Reads optional `WORK/extra_acronyms.txt` (one token per line, case-insensitive) for project-specific terms — the way to add digit-free lowercase symbols such as `tnf` |
| `scripts/extract_citations.py` | M2: every call-out vs every reference entry; orphans, uncited, duplicates, order |
| `scripts/extract_numbers.py` | M4: labeled metrics, accessions, versions; auto-flags same-label conflicts |
| `scripts/extract_occurrences.py` | M8 term variants; also reused by paper-revise for propagation. Writes `WORK/occurrences_<slug>.md` (multi-target runs get a hash suffix so runs cannot overwrite each other). `--term`, `--value` and `--variants-file` are repeatable, so every corrected number can be enumerated in one run: `--value 0.021 --value 0.031` |
| `scripts/enumerate_conventions.py` | M26 house-style/orthographic convention sweep: every occurrence of a US/UK spelling, hyphenation or preverb variant, from a built-in family list plus data-driven candidate pairs, one row per occurrence. Also reused by paper-revise for the convention propagation pass. |
| `scripts/count_words.py` | M19: counts a document's abstract, main text and cover letter with the pipeline's word rule (maximal runs of non-space characters, newline = space); `--section cover-letter` counts the persuading part (salutation/signature/disclosures excluded) against the venue profile's own `cover_letter` bound (a range, or a one-sided `at most N`/`at least N`; the built-in 300-500 preference only when the profile configures no cover-letter block) AND, when the profile sets `cover_letter.total_max`, the letter's TOTAL content against that operator cap. `--json` for the artifact rows and `--base-abstract`/`--base-main-text` for another content type. It also LOCATES figure/table captions to subtract them from the main-text count, but it has no per-caption enumeration mode: M18 enumerates each legend from the corpus and applies the same word rule, recording `document | caption id | word count`. Deterministic counting, never estimation |
| `scripts/evidence_names.py` | required companion, not a standalone tool: the shared filename rules (`is_evidence`, the evidence-area names) imported by the five extractors, `count_words.py` and `enumerate_conventions.py` from their own directory, so a copy must carry it too |
| `scripts/manuscript_words.py` | required companion, not a standalone tool: the shared word/token, LaTeX-source and reference-entry helpers imported by `count_words.py`, the five extractors and `enumerate_conventions.py` from its own directory, so a copy must carry it too |

If a script misses a case class (e.g., a citation style it can't parse), **extend it in `WORK/`**
rather than falling back to eyeballing.

## Phases (in order; each completes before the next)

**Phase 1 — Setup.** Run `convert_corpus.py` on SUBMISSION_DIR. Review the inventory: `area`
(submission vs raw-data evidence), role classification, editable vs read-only, conversion status.
Every conversion failure is recorded, never skipped. The `area: raw-data` rows are EVIDENCE: they
are read for facts and M30, never swept or counted, and a feedback file there is the
editors'/reviewers' prose, not the authors'. Images are marked `visually unverifiable` unless
OCR/VLM is available; when a PDF/Word renderer exists, render them and LOOK instead of marking them
unverifiable. Zotero live fields: the converter marks them `[[FIELD: ...]]`; check the rendered
text; an unreadable or incomplete field goes to the manual-verification list (tell the user to
verify it in Word). Resolve citations READ-ONLY with `ZOT_CLI` / `$ZOTERO_SKILL` / `$zotero-use`
(parent bibliographic item keys, never attachment keys; confirm title, creators, year, DOI;
`zot fulltext get` for the abstract/full text). This skill never edits a field and never writes to
the library: a suspected metadata error becomes a finding with the proposed correction for
paper-revise or the user to apply under their Zotero policy.

A citation that **carried a live field in the base package** and now shows only plain
number/author-year text (unlinked or rebuilt from plain text), and a field left malformed
(unterminated, a stray `fldChar`/`instrText`, unparseable citation JSON, a missing/duplicate
`citationID`), is a finding in its own right — a preservation/field-continuity defect at its exact
location, never `OK`. An **originally plain** citation — a LaTeX/plain-text source, or any citation
that never had a live field in the base — is NOT a field-continuity defect: do not demand a field
the source never carried.

**Phase 2 — Sweeps.** Mechanical sweeps M1–M17 plus M18 (legend lengths, always enumerated), M19
(abstract/main-text length plus the cover-letter preference) and M20 (OOXML style/formatting
uniformity; the pipeline seeds `guided_review/work/FORMAT_SCAN.json` and
`guided_review/artifacts/M20_formatting.md`, and every row must be disposed), the adopted sweeps
M21–M24 (see `references/sweeps.md` §M21–M24), the rewrite-parity checks M25–M29 (artwork/text
parity, house-style/orthographic conventions, claim→evidence coverage, sibling-definition symmetry,
caption-promise parity), the source-hierarchy reconciliation M30 (the seeded
`guided_review/artifacts/M30_hierarchy_reconciliation.md` rows, disposed, plus the producers the
code cannot see),
the evidence-integrity sweeps M31–M36 (the seeded `guided_review/artifacts/M31_artwork_legend.md`
through
`guided_review/artifacts/M36_zotero_parity.md` artifacts, every row disposed) and judgment passes
J1–J5 (J5 writes `OUT/ARCHITECTURE.md`, one row per scope): procedures, artifact columns, finding
rules, classification, and the finding format are specified in `references/sweeps.md` — follow it
exactly. One sweep at a time; finish one artifact before starting the next. For long documents,
sweep file by file, then merge so every artifact spans the whole corpus.
**Then run the OPEN-ENDED pass** (`references/sweeps.md`, §OPEN-ENDED PASS): the checklist is a
floor; surface every remaining problem, including prose quality and every rewrite-fixable issue,
filing anything no check owns as an X-* finding with its own free-form class label.

**Phase 3 — Discovery round.** D0–D5 per `references/discovery.md`: this is the OPEN-ENDED second
sweep — it reads the review's own findings and artifacts and hunts ANY problem the first pass
missed, including prose quality and every rewrite-fixable issue, not only issue classes outside the
checklist; outputs `OUT/round2/` — `known_index.md`, `gap_table.md`, `probes.md`,
`probe_results.md`, `findings_extra.{md,json}`, `new_sweeps.md` and `round2_summary.md`. The
pipeline verifies this phase's deliverables as a contract: ≥25 gap rows each marked
COVERED/UNCOVERED, a probe (or a recorded analysis limitation) for every uncovered row, an executed
disposition for every probe, sweeps.md-shaped proposals numbered from M37 (or an explicit
no-proposal statement), and a summary with the counts and the round's honest limits. If the user
passes `discover` as the argument, run ONLY this phase against existing findings and stop.

## Output (write incrementally — never assemble only at the end)

Truncation silently drops exactly the tail-end mechanical findings, so append each artifact and
finding block to the files as it is produced.

`OUT/findings.md`:
1. File inventory (from Phase 1).
2. All sweep artifacts as titled appendix tables (or pointers to `OUT/artifacts/`).
3. Findings grouped by category 0–5, each entry: ID (`F-001`…), location
   (document/section/paragraph/line/figure/table; a J5 architecture finding names its
   paragraph-range scope instead and records it in a `scope` key), category, check ID (M1–M36,
   J1–J5, and any adopted sweep IDs M37+), severity, short verbatim evidence quote (J5: the current
   → proposed outline), concise explanation, status (`resolvable` / `unresolvable` /
   `guideline-dependent`).
4. Per-document index of finding IDs.
5. Coverage table: every check ID (M1–M17, J1–J5,
   M18 (legend counts), M19 (abstract/main-text/cover-letter lengths) and M20
   (OOXML style/formatting rows from the pipeline's scan), plus the adopted sweeps M21–M24, the
   rewrite-parity checks M25–M29, the
   source-hierarchy reconciliation M30, the evidence-integrity sweeps M31–M36 and any further
   adopted sweep IDs M37+) → `N findings` / `clean — basis` / `unable — <reason>`.
6. Summary note: counts by category/severity; unresolved gaps; missing-citation issues; ambiguous
   context; unresolvable contradictions; the manual-verification list (incl. Zotero fields);
   guidelines source/version; items to re-check against the current author guide.

`OUT/findings.json` (machine-readable, consumed by paper-revise):
```json
{"submission_dir": "<path>", "guidelines_source": "<string>",
 "findings": [{"id": "F-001", "location": "...", "category": 0, "check": "M1",
               "severity": "Major", "evidence": "...", "explanation": "...",
               "status": "resolvable"}],
 "artifacts": {"M1_acronyms": [...], "M2_citations": {...}},
 "coverage": [{"check": "M1", "disposition": "N findings", "detail": "free text"},
              {"check": "M2", "disposition": "clean -- basis: artifacts/M2_references.md",
               "detail": "free text"}]}
```

The `disposition` cell carries the verdict; `detail` is free text and is not read as the
disposition.

**Verification pass before finalizing:** confirm every artifact row has a disposition; confirm every
check ID is present in the coverage table; add any missed findings with new IDs; state in the
summary that the pass was performed.

## Execution discipline

- One sweep at a time; artifact complete before the next begins.
- Prefer scripts over attention for all enumeration; judgment only classifies rows.
- Long sessions: maintain `WORK/STATE.md` (current sweep, pending steps, open questions) so the
  workflow resumes without loss.
- Grow the skill: after the discovery round, validate the proposals in `OUT/round2/new_sweeps.md`
  with the user and append them to `references/sweeps.md` as M37, M38… (M18–M20 are reserved by the
  pipeline; M21–M36 were adopted from earlier discovery rounds, the rewrite-parity work, the
  source-hierarchy reconciliation and the package-integrity audits — see `references/sweeps.md`) —
  the checklist converges toward exhaustiveness over successive runs instead of pretending to be
  exhaustive on day one. The pipeline's `adopt-sweep` command does this mechanically: it validates
  the proposal blocks, refuses non-continuing numbering or collisions, appends them (with `--yes`)
  and re-syncs the standalone prompt's appendix
  (`python paper_refine_pipeline.py adopt-sweep --proposals guided_review/round2/new_sweeps.md`). If
  the skill directory is read-only (common for an installed skill), do not fight it: keep the
  accepted text in `OUT/round2/new_sweeps.md` and hand the user the exact block to append.

## Acceptance checks (for the human, after the run)

1. `findings.md` coverage table lists every defined check ID: M1–M17, J1–J5, M18 (legend counts),
   M19 (abstract/main-text/cover-letter lengths), M20 (OOXML style/formatting rows), M21–M24 (the
   earlier adopted sweeps), M25–M29 (the rewrite-parity checks), M30 (the source-hierarchy
   reconciliation), M31–M36 (the evidence-integrity sweeps, including M36's Zotero live-field
   refresh parity) and any further adopted sweep IDs from M37 upward.
2. Every sweep with findings has a matching artifact file in `guided_review/artifacts/` (for M8, the
   consolidated `guided_review/artifacts/M8_terms.md` is the artifact; its raw occurrence
   enumerations live in `guided_review/work/occurrences_*.md`). A sweep with findings but no
   artifact means it worked from impression — re-run that sweep.
3. Each finding points to a specific word/number/phrase with a verbatim quote, not a whole passage.
4. `findings.json` exists and every finding has all eight fields.
5. `guided_review/round2/` carries the D0–D5 deliverables as the contract requires: ≥25 gap rows
   each marked COVERED/UNCOVERED, a probe or recorded limitation per uncovered row, an executed
   disposition per probe, the `X-*` findings in the standard shape, sweeps.md-shaped proposals from
   M37 (or an explicit no-proposal statement) and the summary's counts + honest limits.
