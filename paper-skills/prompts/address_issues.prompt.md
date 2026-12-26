# address_issues (targeted revision) — standalone prompt fallback
Paste this entire file as the prompt for a revision task when you cannot install Codex skills. It consumes guided_review/findings.md + findings.json produced by the identify_issues prompt (or the paper-review skill). Replace placeholder paths (FINDINGS_MD/FINDINGS_JSON, ORIGINALS, ZOTERO_SKILL) with your own. The paper-review scripts are reused for propagation and rescans.
---
## PROMPT BODY (SKILL.md)
# Targeted Revision — address_issues

**Target venue, article type and journal (configurable).** The rule set comes from the pipeline's
venue profile (`venue_profiles/<id>.json`, selected with `set-venue`), the venue's content type
from `set-article-type` (each type carries its own limits; a type the profile has no numbers for
is counted and named from the venue's own table) and the journal from `set-journal`; Nature
Biotechnology is only the default profile. Numbers quoted below are that default's Article
type -- use the profile and type of the run you are in.

## Paths

- `FINDINGS_MD` = `./guided_review/findings.md` — human-readable report from paper-review
- `FINDINGS_JSON` = `./guided_review/findings.json` — machine-readable;
  **CANONICAL list of finding IDs**
- `EXTRA_JSON` = `./guided_review/round2/findings_extra.json` — discovery-round findings; merge if
  present
- `ORIGINALS` = the reviewed submission directory (default `./non-revised`; use the directory
  recorded in the findings report if present). **READ-ONLY, always.**
- `REVISED` = `./revised` · `WORK` = `./revised/work` · `CODE` = `./code`
- `ZOTERO_SKILL` = the path in the `$ZOTERO_SKILL` environment variable (set by
  `./install_dependencies.sh`, normally
  `external/openai-plugins/plugins/zotero/skills/zotero/scripts/zotero.py` relative to that
  checkout; override or absent → manual instructions)
- `ZOT_CLI` = `zot` (pyzotero-cli) and the `$zotero-use` skill — reference resolution and, under the
  operator's Zotero policy, guarded citation-field edits (rule E2)
- `XFA_EDIT` = the bundled `scripts/xfa_edit.py` — the only permitted editor for the datasets packet
  of a fillable dynamic XFA PDF (rule E14)

If both findings files are missing AND no findings are in the current conversation:
**STOP and ask the user to run paper-review (identify_issues) first.** Explicit paths the user gives
override defaults. All output in English. Length rules inherited from the review (check id M19): the
VENUE PROFILE's limits apply relaxed by the profile's own margins — the profile the run resolved
states the numbers (run prompt and `venue_profiles/<id>.json`; the pipeline assumes no journal — a
profile that declares no limit is counted with no cap; e.g. the shipped default profile's Article
type sets abstract ≤ 150 words +10% (≤ 165) and main text ≤ 3,000 +25% (≤ 3,750)): an over-cap
section is brought within the cap by removing redundancy, repeated statistics and
non-meaning-bearing hedging ONLY, never by deleting scientific content and never by stripping a
hedge that carries the claim's own strength (that is an overclaim, not a shortening), and text
within the cap is never cut for length. An incompressible section goes to MANUAL_STEPS.md. The cover
letter's persuading part is measured against the venue profile's configured `cover_letter` bound — a
range, or a one-sided `at most N words` / `at least N words`; the built-in 300-500-word preference
applies only when the profile configures no cover-letter block — and is a Minor formatting item; an
over-length part is compressed only by removing redundancy and an under-length part is not padded or
invented (it is recorded for the author; the preference is not a journal rule); the letter's TOTAL
content (salutation, body, disclosures and signature) is compared with the profile's
`cover_letter.total_max` when one is configured; the shipped profiles set none, so that count is
reported without a cap (also a Minor formatting item, never a gate); figure-legend word counts (M18)
are recorded but never cut when no proxy cap is configured.

## Mission

Apply every validated finding. Originals are never modified; every edit lands in `REVISED/`
(documents) or `code/` (analysis code). Every failure mode of a revision task is enumerable too — so
this skill runs on the same devices as the review: a ledger where every finding ID must get a row
(no silent skip), an edit plan where every edit maps to a finding ID, a propagation map for
long-range consistency, a diff log proving locality, a rescan proving no new errors, and a coverage
table as the acceptance gate.

The review's **rewrite-parity findings (M25–M29)**, **source-hierarchy findings (M30)** and
**architecture findings (J5)** are part of that list. They report what a from-scratch rewrite fixes
as a side-effect (artwork/text term parity, house-style conventions, claim→evidence coverage,
sibling-definition symmetry, caption-promise parity, and scope-level organization), so this stage
must resolve them the way a rewrite would where the finding allows it: align the editable surface
corpus-wide for M25–M29, align the WRITTEN side with the producer the hierarchy names for M30 (rule
E12; rule C owns a code fix, `raw-data/` stays read-only), and use the
**E11 scoped-restructuring licence** for J5 (reorder/split/merge/transition edits inside the
finding's declared scope, content frozen, one `WORK/RESTRUCTURE_<id>.md` per finding).
`manual-required` is the last resort, not the default: it applies only when no editable surface can
be aligned without inventing or deleting content.

## Hard rules

1. **Originals read-only.** Record sha256 of EVERY original file BEFORE any edit
   (`WORK/checksums_before.txt`); never modify anything outside `REVISED/` and `code/`; re-verify
   byte-identity at the end (V4) and confirm it in the final report.
2. **Never invent, and never repair by deletion.** No fabricated content, citations, data, results,
   or accession numbers. Missing mandatory items are scaffolded only with clearly marked
   `[AUTHOR_TO_COMPLETE: ...]` placeholders, every one listed in the final report -- UNLESS the
   run's hand-off policy (`author_to_complete`) says otherwise: under `readme` the marker must NOT
   appear in a document and the item goes to `README-AUTHOR-TO-COMPLETE.md` instead, and under `off`
   it goes to `MANUAL_STEPS.md`. The run's policy outranks this default. Scientific claims,
   interpretations, and the strength of conclusions are never altered on your own initiative (rule
   E6). An error is corrected, not removed: a wrong value, number, unit, definition, p-value or
   significance word gets the correct fact; a sentence called orphaned, misplaced, unused, redundant
   or structurally awkward is relocated, merged or connected. A structural/packaging/style/length
   finding never authorizes deleting the fact it quotes, and a true duplicate may go only when the
   finding names it and one copy survives. If no non-destructive repair exists, use
   `manual-required` and leave the fact in the package.
3. **No silent skip.** EVERY finding ID — `F-*` from findings.json and `X-*` from
   findings_extra.json (kept as separate ID namespaces) — appears exactly once in the REVISION
   LEDGER with a final status. "Not addressed" is not an allowed status. Every mechanical step must
   produce its artifact in `WORK/`; a step without its artifact is not done.
4. **One edit per finding instance.** Never aggregate edits. Every edit maps to a finding ID, or to
   a rescan ID `R-xxx` for issues introduced or discovered during revision.
5. **ENUMERATE → ARTIFACT → APPLY → VERIFY for every mechanical step.** Script-enumerate all
   affected occurrences (the review skill's `extract_occurrences.py` is bundled for this — copy it
   into `WORK/`), record every occurrence as a row (including rows later judged OK), act row by row,
   then verify row by row. Propagation by attention alone is forbidden.
6. **Zotero fields and the library (rule E2).** Reference resolution is read-only by default; a
   citation field may be edited ONLY in the `REVISED/` copy and only under the live-field rules
   (parent item keys, unique `citationID`s, preserved baseline, snapshot-then-validate with the
   bundled validator, no automatic Zotero Refresh). The library itself is never written unless the
   operator explicitly enabled writes: then ONE field of ONE existing item, after a written proposal
   and an independent re-fetch (`zot items update ... --last-modified auto`), never a
   create/delete/bulk edit. Preserve existing styles, numbering, equations, table layouts, and
   figure placement; no reflow, restyling, or "improving" untouched text — except inside a J5
   architecture finding's declared scope, where E11 licenses exactly those operations under its
   content-freeze and artifact guards.
7. **The EVIDENCE areas (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`) are not
   submission documents.** They are carried byte-for-byte (an agent that drops one gets it restored
   by the pipeline's recovery layer, with a warning) and they are NEVER version-token-renamed — the
   content-hash token applies to the submission documents only, and evidence file names stay exactly
   as they are. Never edit, add, drop, rename or regenerate anything inside them. A finding whose
   quote lives only inside an evidence area — a data table, a figure source, an editor's decision
   letter or a reviewer's report or an LLM review — is not a finding about the submission: discard
   it in R1 with that recorded rationale, unless it is an M30 row whose WRITTEN side is quoted from
   a submission document and the evidence file appears only as the producer. The same applies to a
   feedback or response-to-reviewers document kept elsewhere in the corpus (it is skipped by name).
   Editors'/reviewers'/LLM-review feedback is external prose: use it as evidence of what the review
   requires — and, in a journal revision mode, as the source of the concerns the response letter
   answers — never as the authors' words and never as an editable surface. The child
   `human-review-feedback/original_submission/`, when present, is the manuscript version the
   previous journal's reviewers actually saw — evidence for resolving what a concern refers to and
   whether the current submission already answers it, never a submission document, a sweep surface,
   a quotation source or a candidate version. In a journal mode the corpus's `llm-review-feedback/`
   area (when supplied) is already false-positive-filtered: its findings join the concern ledger
   with the same standing as the human points, and a row is closed `not-applicable`/`disagree` only
   with the recorded rationale — never silently dropped.

## Steps (in order; each step's artifacts complete before the next)

- **R0 — Setup/safety.** Inventory + checksums; load both findings files; build the A1 ledger
  skeleton programmatically so no finding can be dropped; print the findings count as a checkpoint.
- **R1 — Re-verify every finding** against the sources; assign a verdict with a location-checked
  rationale (empty rationale = invalid). False positives → discard, but only with a recorded
  concrete rationale (misreading, correct cross-reference, guideline-version difference) — never
  silently. Ambiguous wording a reviewer could misread → verdict `clarification`. A quote that
  exists only in an EVIDENCE area (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`) —
  a data table, a figure source, an editor's or reviewer's feedback file or an LLM review — is not
  the submission's text: discard with that rationale (rule 7), unless the finding is M30 and the
  written side is quoted from a submission document. Unverifiable (unreadable Zotero field, number
  only inside a read-only figure) → `manual-required` — UNLESS the finding is an M25–M29
  parity/convention finding whose EDITABLE side can be aligned (E11), or an M30 source-hierarchy
  finding whose editable WRITTEN side is the wrong side (E12): a read-only artwork file or a
  read-only `raw-data/` producer does not make the finding manual when the caption/main text/SI
  legend/table cell that carries the written claim can be aligned. not-found-in-source → discard,
  unless the text lives in a read-only/unparseable file → manual-required.
- **R2 — Editable copies into `REVISED/`, ONE content-hash version token per package**
  (doc/docx/tex/bib/md/txt/xlsx; plus a fillable dynamic XFA PDF only as a data-layer exception
  under E14; every other PDF and all PNGs are read-only). Copy every editable document into
  `REVISED/` and
  give the whole package **one version token**: the 14-character `0x` + first-12-lowercase-hex
  content-hash printed by the bundled `scripts/revision_token.py REVISED/` (`0x` followed by the
  first 12 lowercase hex digits of SHA-256 over the sorted content digests of the payload files;
  leading zeros are preserved and an all-digit prefix is a valid token, never a document identity;
  your own reports, the difference-tracking auxiliaries (`*.tracking-<baseline>.<ext>` /
  `*.logging-<baseline>.<ext>`) and `work/` are excluded; file names do not enter the hash, and
  every exact `-0x`+12-lowercase-hex token inside contents is removed before hashing (anywhere
  except in an external URL), so applying the token does not change it; legacy `-a`/`_v2` markers
  are normalized only in reference positions). A fillable dynamic XFA PDF edited under E14 is a
  binary payload exception to this rename pass: copy it to `REVISED/` but keep its submitted
  filename (including any source version token) and record that name; do not rename it with the
  text-document token. Apply the token to **every other editable document**:
  REPLACE a trailing `-0x[0-9a-f]{12}` token (`main-0x0123456789ab.docx` → `main-0x<new>.docx`) or a
  legacy trailing version token (`-a.docx` → `-<token>.docx`, `manuscript_v2.tex` →
  `manuscript-<token>.tex`, `refs02-o.bib` → `refs02-<token>.bib`) or APPEND it when the basename
  has none (`refs.bib` → `refs-<token>.bib`). Only a trailing `-0x[0-9a-f]{12}` on a filename stem
  is the token; an old seven-character hex ending is ordinary filename text. The legacy letter/digit
  **INCREMENT rule is WITHDRAWN**: never turn `-a.docx` into `-b.docx`, and never turn
  `manuscript_v2.tex` into `manuscript_v3.tex`. A trailing NUMBER that is part of a document's
  identity (`SI-Table-1.csv`, `Figure-3.xlsx`) is not a version token: it stays part of the name,
  and you never shift a numbered family or renumber its siblings. Never mutate individual characters
  of a name (`manuscript.md` must not become `manuscripu.md`). Run the tool **before** the rename,
  then re-run it with `--verify <token>` after the rename/repoint pass and require the `OK` line.
  The only other rename allowed is the **collision fallback**: a same-named file already exists in
  `REVISED/` (re-run or two source versions) → the NEW copy gets `_rev2`, `_rev3`, … in the base
  part, keeping the new version token trailing (e.g. `main_rev2-<token>.tex`), recorded in A3 as
  `rename applied = yes`; leave the existing copy's name as it is. If (and only if) a revised path
  differs from the original basename (the token, the fallback, or a legacy package that already
  carries an incremented token), run the rename sweep: script-enumerate every reference to the
  **original (pre-rename) basename** (LaTeX
  `\input/\include/\includegraphics/\addbibresource/\bibliography`, build files, scripts) and
  repoint it to the new name; record each in A5. In the pure-collision case nothing needs repointing
  — the sweep just verifies and records zero repoints. LaTeX compile check (pdflatex + bibtex/biber
  or the project's Makefile) if a toolchain exists; otherwise syntax/label sanity check, stated
  explicitly. Legacy `.doc` → convert to `.docx` inside REVISED/ (same basename, new extension;
  `_rev2` on collision), note the conversion and flag it for user confirmation in the final report —
  do not block the run on it. Findings whose text lives in a read-only file (any PNG, and any PDF
  that is not a fillable dynamic XFA form under E14) cannot be edited in this workflow: mark them
  `manual-required` in the ledger — UNLESS the finding is an M25–M29 rewrite-parity finding whose
  EDITABLE counterpart (caption, main text, SI legend) can be aligned instead (E11), or an M30
  finding whose written side carries the wrong value (E12); the read-only file then gets a
  regeneration/author-decision step in MANUAL_STEPS.md, not the finding. A fillable XFA PDF is
  edited only under E14.
- **R3 — Edit plan (A4)**, sequenced: (i) Critical factual/ethical/completeness → (ii) consistency
  propagation → (iii) logic/clarity/repetition → (iv) grammar/terminology → (v) formatting. If you
  cannot quote the before-text exactly, return to R1 — you have not located the finding.
- **E — Apply edits** one at a time in plan order, under rules E1–E14 in `references/edit_rules.md`
  (precision, Zotero fields, missing items, plagiarism/AI content, difference-tracking auxiliary
  `.tracking-<baseline>.<ext>` / `.logging-<baseline>.<ext>`, scientific-judgement guard, **E11** —
  rewrite-parity findings: align the editable surface for M25–M29, scoped restructuring for J5 with
  one `WORK/RESTRUCTURE_<id>.md` per finding — **E12** — source-hierarchy findings: align the
  WRITTEN side with the authoritative producer, rule C for a code fix, `raw-data/` read-only — and
  **E14** — the narrow datasets-only edit exception for a fillable dynamic XFA PDF; every other PDF
  remains read-only).
- **P — Propagation (A6).** Propagation order when a mismatched number/label/term/claim is corrected
  (it orders which occurrence you update first; the standing source hierarchy in E12 decides which
  value wins): supplementary tables > supplementary figures/notes > main figures & legends >
  Methods > main text > abstract > cover letter. For EVERY correction: script-extract all
  occurrences of the old AND new values across the whole revised corpus; update every occurrence;
  verify each row. Cross-check A6 against the A2 baseline — a baseline occurrence missing from A6 is
  a missed propagation; fix it.
- **C — Code revisions** (only if analysis code is in scope). Scientific integrity rule: never
  change analysis code merely to make outputs match manuscript numbers — details in
  `references/edit_rules.md`.
- **V — Validate.** V0 final content token: recompute it over the FINAL payload after P and C,
  re-apply it to every R2 document name (not the E14 XFA PDF) and every reference (A3/A5), and run
  `revision_token.py --verify <token>` again. V1 round-trip integrity (artifact
  `WORK/roundtrip_check.md`) · V2 locality via diff log (A7: hunks inside a J5 scope are mapped
  through the finding id + `WORK/RESTRUCTURE_<id>.md`; every other hunk must map to a finding id) ·
  V3 full mechanical rescan of the revised corpus (A8: the M1–M36 sweeps from paper-review —
  including the M26 convention re-run and the J5 scope check — PLUS only the sweep definitions in
  `./guided_review/round2/new_sweeps.md` that the user has VALIDATED; that file is a proposal list
  until then) · V4 checksum re-verification (artifact `WORK/checksums_after.txt`) · V5 final
  outputs.

Artifacts A1–A9 column specifications and status vocabularies: `references/ledger.md`.

## Final outputs (write incrementally throughout)

- `REVISED/CHANGELOG.md` — for every finding ID: document, exact before → after text, status.
  Generated from A1 + A7.
- The mode's manual list — `REVISED/MANUAL_STEPS.md`,
  or `REVISED/README-AUTHOR-TO-COMPLETE.md` under the readme hand-off mode (the policy in E3b
  selects the file) — for every manual-required
  finding: which file, which section/paragraph/field, what to check, exact tool steps (e.g.,
  verifying a citation field in Word via the Zotero plugin; applying a proposed Zotero library
  correction with item key, field, current value and proposed value), and follow-ups (e.g.,
  regenerate a figure from code/ and update every dependent number). Low-priority items are
  corrections already applied in `REVISED/` that the authors must re-verify: list them under
  `## Low-priority re-verification (corrected in text)` with one row per correction
  (`priority=low | file/location | before -> after | basis | what to re-verify`). High priority is a
  `[AUTHOR_TO_COMPLETE: ...]` placeholder. Grammar, punctuation and style edits are not manual items
  and are never listed.
- `REVISED/REVISION_REPORT.md` + `REVISED/revision_report.json` — the ledger, the coverage table
  (one row per finding ID — F-* and X-* — plus each R-xxx: id | final status | edit IDs | evidence
  of completion (diff hunk / artifact row); a finding ID without a coverage row, or a row without
  evidence, means the task is not finished), counts by status, the placeholder list, pending
  scientific-judgement decisions with proposed alternative wordings, the checksum confirmation, and
  guideline-version uncertainties to re-check against the current author guide.

## Execution discipline

- Prefer scripts over attention for every enumeration; keep scripts in `WORK/` (re-runnable). The
  paper-review scripts (`convert_corpus.py`, `extract_occurrences.py`, `extract_acronyms.py`,
  `extract_citations.py`, `extract_numbers.py`) can be reused — run them against `WORK/corpus` built
  from `REVISED/`.
- Batch file by file to bound context, but every artifact spans the whole corpus; merge before
  verifying.
- Long sessions: maintain `WORK/STATE.md` (current step, pending edit IDs, open questions) so the
  workflow resumes without loss.

## Acceptance checks (for the human, after the run)

1. The coverage table has a row with evidence for every finding ID (F-* and X-*).
2. `revised/work/` contains the A1–A9 artifacts (A9 only when analysis code is in scope).
3. The diff log shows no unmapped hunks.
4. The checksum statement appears in REVISION_REPORT.md.
5. Every `[AUTHOR_TO_COMPLETE: ...]` in the revised files appears in the placeholder list.
6. Every citation-field edit is recorded in CHANGELOG.md with the item key and validated against the
   pre-edit snapshot (`validate_zotero_docx.py`); every over-cap abstract/main text (M19) is either
   within the relaxed caps or listed in MANUAL_STEPS.md with the reason, and the legend/cover-letter
   rows (M18/M19) are recorded (compressed only where a cap or the user's preference allows it
   without losing content).
7. Every M25–M29 finding has either a corpus-wide aligned edit (with the M26 re-run proving no
   deviating occurrence survives) or a recorded `unable —`/manual reason; every M30 finding has the
   written side aligned to the authoritative producer (or a code fix under rule C with its rerun
   note, or a recorded manual reason with the exact file/value); every J5 finding has a
   `WORK/RESTRUCTURE_<id>.md` artifact or a written manual reordering step. A parity/convention
   finding carried as `manual-required` while an editable occurrence still exists is a failed
   resolution.


## APPENDIX: Ledger A1–A9 specifications (references/ledger.md)

# Revision Ledger & Artifacts A1–A9 — paper-revise

All artifacts live in `WORK/` (i.e. `revised/work/`) unless noted, and are
mirrored into the final report. A mechanical step without its artifact is not
done — that is the acceptance gate, not a flourish.

## A1 — REVISION LEDGER (the backbone)

One row per finding ID (BOTH namespaces: `F-*` and `X-*`). Built
programmatically in R0 so no finding can be dropped.

Columns:
`id | category | severity | location | evidence | verdict | rationale | edit IDs | final status`

- `category` keeps the review's category number. The defect CLASS it maps to is the judge panel's
  vocabulary (highest priority first:
  `correctness > preservation > completeness > consistency > writing > formatting`; the mapping
  table is in `paper-review/references/sweeps.md` → CLASSIFICATION). State the class in the
  rationale whenever a row is disputed or resolved by a wording-only edit: an edit the panel cannot
  name in that vocabulary reads as cosmetic, and the reviewer's finding then never becomes an
  improvement a judge can see.
- **verdict** (from R1): `confirmed` / `false-positive` / `clarification` / `manual-required` /
  `not-found-in-source` / `dropped-by-audit` (the last is the auditor-dropped exception in E7: the
  row carries the auditor's evidence in its rationale instead of a re-verification)
- **final status** (after edits): `fixed` / `fixed-with-caveat` / `clarification` /
  `placeholder-inserted` / `discarded` / `manual-required`

**Completeness check: ledger row count == total findings count across both
files.** This is what prevents the revision analogue of the original bug:
quietly handling "most" findings.

Rationale must reference the re-checked location (quote or file:line). An
empty rationale makes the row invalid.

## A2 — BASELINE ARTIFACTS

Load the artifacts stored in the findings files (M1 acronym inventory,
M2 citation inventory, M4 numbers…). If absent, extract BEFORE editing the
occurrence lists needed for propagation into `WORK/baseline/`: numbers,
labels, terms, claims (via `extract_numbers.py`, `extract_occurrences.py`,
`extract_acronyms.py`). Used by A6 and the V3 rescan comparison — every
difference between baseline and rescan must be explained by a logged edit or
flagged.

## A3 — FILE-COPY REGISTER

Columns: `original path | revised path | action | rename applied | notes`

- action: `copied-for-editing` / `new scaffold` / `not copied — read-only`
- notes: format conversions (`.doc`→`.docx`), the tracked-changes fallback
  path taken (see E5), anything unusual. The register is where conversions
  and fallbacks become visible instead of silent.

## A4 — EDIT PLAN

Columns:
`edit ID (E-001…) | finding ID(s) | file | location | verbatim before text | intended after text | type (fix / clarification / scaffold) | propagation required Y/N`

A pure INSERTION (including a `scaffold`) has no replaced text: leave the
before-text cell empty and quote the exact insertion ANCHOR (the neighbouring
text the new content goes before/after). Every other edit still quotes the
before-text exactly.

Sequenced per R3: (i) Critical factual/ethical/completeness → (ii)
consistency propagation → (iii) logic/clarity/repetition → (iv)
grammar/terminology → (v) formatting. If the before-text cannot be quoted
exactly, the finding has not been located — back to R1.

## A5 — RENAME CROSS-REF MAP

Every reference to every renamed basename across the revised set:
`renamed file | referring file | line/element | updated? | verified?`
Script-enumerated (LaTeX `\input/\include/\includegraphics/\addbibresource/
\bibliography`, build files, scripts, prose mentions). Every row must end
`updated: Y, verified: Y` or carry a reason.

## A6 — PROPAGATION MAP

Per corrected value/label/term/claim:
`authoritative value + basis (priority rule) | every corpus occurrence (script-extracted) | updated? | verified?`

Built with `extract_occurrences.py` (bundled in the paper-review skill) over
the revised corpus — enumerate occurrences of BOTH the old and the new value.
A baseline occurrence (A2) missing from A6 is a missed propagation; fix it
before validation.

## A7 — DIFF LOG

Per revised file: hunks vs original (unified diff), each hunk mapped to an
edit ID. A mechanical converter/format/rename hunk that no finding names gets
a `MECHANICAL-<n>` id in the same log, with its operation named. **An unmapped
hunk is a violation: map it (finding id or `MECHANICAL-<n>`) or revert it.**
This is the locality proof — "only the intended sentences changed".

**Improvement rows (`I-xxx`).** An edit that repairs a defect the frozen review did NOT name is
legal when it is recorded, not hidden: give it an `I-xxx` id, the check id it belongs to
(M1–M36 / J1–J5), or the free-form class label of an open-ended X-* finding, the tier
(`correctness|preservation|completeness|consistency|writing|formatting`), a severity
(`minor|major|critical`, a distance from correct that applies to every tier -- see the review
skill's sweeps.md), one line of evidence with a location, and the diff hunk that carries it. E6
still governs *claims* (see edit_rules.md: rigor repairs are legal; claims, interpretations and
conclusion strength are not). Record ONE row per instance: five fixed instances are five `I-` rows,
never one summary row, because the panel scores per instance. `I-` rows are not a substitute for the
frozen findings — every `F-*`/`X-*` id still needs its own row.

## A8 — RESCAN ARTIFACTS + RESCAN FINDINGS

V3 output: the M-sweep artifacts re-run over the ENTIRE revised corpus (using
the paper-review scripts where applicable) PLUS only the sweep definitions from
`./guided_review/round2/new_sweeps.md` that the user has VALIDATED. That file is
a PROPOSAL list (D5): a proposal that was not validated is not an active rule and
is not a diagnostic probe this stage may execute.
Every rescan finding is classified:
- (a) residual manual-required item — must map to an existing ledger row;
- (b) NEW issue introduced or revealed by revision — fix immediately, assign `R-xxx`, add to the
  change log;
- (c) false alarm — discard with rationale.
None left undisposed.

## A9 — CODE CHANGE LOG

Only if analysis code is in scope (Step C). Columns:
`file | change | finding/rescan ID | rationale | tests run | downstream numbers affected`.

## Checksum and round-trip artifacts (V1 / V4)

- `WORK/checksums_before.txt` — sha256 of every original file, written BEFORE
  any edit (hard rule 1).
- `WORK/checksums_after.txt` — the same list re-computed at the end (V4); every
  original must be byte-identical, and the comparison is quoted in
  REVISION_REPORT.md.
- `WORK/roundtrip_check.md` — V1: per revised file, that it re-opens and
  re-reads (docx/xlsx as zip + XML, `.tex` compiled or syntax-checked when a
  toolchain exists), with the method used and any file that failed.

## Coverage table (final report)

One row per finding ID (F-* and X-*) plus each R-xxx:

`id | final status | edit IDs | evidence of completion (diff hunk / artifact row)`

A finding ID without a coverage row, or a row without evidence, means the
task is not finished.

## APPENDIX: Edit rules (references/edit_rules.md)

# Edit Rules E1–E14, Propagation P1, Code C — paper-revise

Applied during Step E (one edit at a time, in A4 plan order). Each rule
exists because its violation is a documented failure mode of LLM-driven
revision — the constraint is the countermeasure, not bureaucracy.

## E1 — Precision

Edit the exact sentence/field only. No reflow, no restyle, no length-driven
cuts — EXCEPT the scoped M19 compression below. Preserve existing styles,
numbering, equations, table layouts, figure placement. Do not "improve"
untouched text. The A7 diff log must show this — unmapped hunks get reverted.

**Run formatting is part of what E1 preserves.** Do not rebuild a paragraph
from its text using ONE run's `w:rPr` (least of all the first run's): that
flattens the paragraph and can spread a bold caption label over the whole
legend, or an italic term over its sentence. Edit text inside the existing runs,
or restore the base's per-run formatting. In a caption, the label may be bold
while the legend body is roman; keep deliberate panel labels and term emphasis
bold/italic, and keep live Zotero field runs byte-identical (E2). The
formatter's FMT-T2e scan reports a caption body that inherited its label's bold
weight, and the stage postcheck restores it from the base when it can. All
character properties count — bold, italic, underline, font, size, superscript/
subscript and character style — not just weight. A text round-trip can also
drop hyperlinks, drawings, bookmarks, footnotes, endnotes and comment anchors
(the field fence covers only Zotero fields): preserve every such paragraph
child rather than rebuilding the paragraph around its visible text. The guided
review's M20 inventory can report accidental formatting at any scale — a
character or punctuation mark, a word, a sentence or a whole paragraph
(`FMT-T10g`/`FMT-T10h`/`FMT-T10i`), as well as uneven direct line/paragraph
spacing, indentation or alignment values (`FMT-T10j`) and a wrong paragraph
font family/size (`FMT-T10k`). Remove the accidental emphasis in place, use one
spacing/indent/alignment value per style, and restore the style's font/size; do
not change the text to "fix" a formatting row.

Two scoped exceptions lift this rule, and only them: the M19/M18 length
compression below, and **E11's scoped restructuring** for the review's
architecture findings (J5), plus E11's in-place parity edits for the
rewrite-parity findings (M25–M29). Every other
"it would read better" edit is out of scope for this stage.

**E12's source-hierarchy alignment (M30) is NOT a reflow exception**: it edits a
value, label or parameter in place, inside the sentence that carries it, so E1
governs it like any other precision edit; it never licenses restructuring
around the corrected value.

**Scoped exception — M19 length compression.** An abstract or main text over the run's venue-profile
caps (the profile the pipeline resolved states the numbers: run prompt and
`venue_profiles/<id>.json`; the pipeline assumes no journal, and a profile that declares no limit is
counted with no cap) is brought within the cap by removing redundancy, repeated statistics and
hedging that carries no meaning ONLY. A hedge that carries the claim's own strength — a limitation,
an uncertainty the evidence supports, a result reported as uncertain because it is — is CONTENT:
stripping it turns an accurate claim into an overclaim (a `correctness` defect), which is never a
shortening. Never delete scientific content, claims, limitations, data, accession numbers or needed
methodological detail, never strengthen a claim to save words, and never cut text that is already
within the cap for length reasons. Words are maximal runs of non-space characters with a newline
treated as space; count with `count_words.py` (bundled with paper-review), never by eye. Record
every compression in the A7 diff log and in CHANGELOG.md under check id M19. A section that cannot
be brought within the cap without losing content is left as it is and handed to MANUAL_STEPS.md. The
cover letter's PERSUADING part follows the venue profile's configured `cover_letter` bound (a range,
or a one-sided `at most N words` / `at least N words`; the built-in 300-500-word preference applies
only when the profile configures no cover-letter block): bring an OVER-length part into the range by
removing redundancy only, label it as the user's preference rather than a journal requirement, and
never delete content to reach it. An UNDER-length part is not padded or invented: leave it as it is
and record the shortfall in MANUAL_STEPS.md as an author item (the preference is not a journal
rule). Figure legends (check id M18) are always counted: with no proxy cap configured, record the
counts and never cut a legend for length; when the operator configured a cap, the same
redundancy-only compression applies.

## E2 — Zotero live fields and the Zotero library

The operator's Zotero policy (`paper_refine_pipeline.py setup --zotero`) has four
modes; follow the mode you were given, and default to `read` when running
standalone without an explicit instruction:

- **off** — do not run the `zot` CLI. An unreadable or unverifiable field goes
  to MANUAL_STEPS.md.
- **read** — resolve and verify references read-only (`zot --local ...
  items list|get|children`, `zot items get`, `zot items citation|bib`,
  `zot fulltext get`); never edit a field; never write to the library. A
  suspected metadata error (wrong year, DOI, item, author) becomes a proposal
  in MANUAL_STEPS.md: item key, field, current value, proposed value, evidence.
- **edit** — additionally, citations may be edited in the `REVISED/` copy under
  the live-field rules below.
- **apply** — only when the operator explicitly enabled writes: additionally,
  ONE field of ONE existing library item may be corrected under the
  propose-then-verify protocol below.

**Live-field rules for any citation edit.** Read the `$zotero-use` skill's
`references/word-docx-citations.md` first — it is the authority on the OOXML
field sequence. Cite PARENT bibliographic item keys, never attachment keys;
use the URI namespace of the item's OWN library (never copy a document-wide
namespace onto a new key); give every insertion location a unique
`citationID`; put several sources cited at one location into ONE field with
several `citationItems`; never synthesize `formattedCitation`/`plainCitation`
(the visible text you insert is provisional — Zotero Refresh replaces it);
preserve every existing citation ID, item ID, URI and embedded `itemData`; add
or remove a citation by operating on the WHOLE complex field (begin →
instrText → separate → result → end) and keep the surrounding sentence
grammatical; never edit the bibliography field itself; a field you cannot fully
read or parse (foreign namespace, missing `itemData`, unreadable XML) stays
untouched and goes to MANUAL_STEPS.md; never trigger the Word/Zotero Refresh
yourself — the author refreshes in Word. The pipeline's OFFLINE
`zotero-refresh` (below) is the sanctioned deterministic path, not that
interactive refresh.

**The pipeline's formatter performs the deterministic refresh OFFLINE
(2026-10-11).** Every package-producing stage's postcheck runs `fix_package`,
which refreshes stale markers from the document's own citation order, rebuilds a
library-order bibliography and reconciles the style stores (`zotero-refresh`
does the same stand-alone). A session therefore never needs to file a stale
marker as a hand-off: file `manual-required` for a citation/problem ONLY when
that offline refresh refuses it (a marker shape it cannot rebuild, a
bibliography entry it cannot match to any item's embedded `itemData`) — those
refusals are listed in the formatter's report under `zotero_refresh.skip`.

**Snapshot first, prove the edit.** Keep an untouched copy of every `.docx`
whose live fields you edit. After saving, validate the edited copy against that
snapshot with the bundled read-only validator
(`$zotero-use/scripts/validate_zotero_docx.py`, e.g. `--baseline <copy>
--preserve-baseline-citations`). If the baseline genuinely has no live Zotero
fields, the validator's
`ERROR: baseline contains no valid Zotero citation fields` and nonzero exit
are N/A (nothing to preserve), not a failed edit: record the zero-field
baseline and validate the output without `--baseline`; never invent a field
for an originally plain citation. If the check fails, restore the snapshot
and record a manual step instead of shipping a possibly corrupted field.
Record every citation edit in CHANGELOG.md with the item key and the
validation result.

**Continuity — never unlink, never drop the set.** Every version carries the
previous version's live fields forward. You may ADD a field, EDIT a field
(rewriting the whole complex field around the same `citationID`) and DELETE a
field together with its visible citation text; you may never delete every
field at once, leave a field malformed (an unterminated begin, a missing
separate/end, a stray `fldChar`/`instrText`, unparseable citation JSON, a
missing or duplicate `citationID`) or replace a field by its visible text.
If the document you received -- or a paragraph you rebuilt -- carries citation
or bibliography TEXT where a live field is missing, then in `edit` or `apply` mode
RE-CREATE the field from
the baseline package's own `citationID`/`itemData`/item URIs with the same
visible text. In `off`/`read` mode that rebuild is a field edit and is forbidden:
record it as a manual step naming the paragraph and the baseline
`citationID`/`itemData`/item URIs, and leave the text unchanged. Rebuilding a
paragraph from its `w:t` text (python-docx, a text
round-trip, any regex that keeps only text runs) destroys every
`fldChar`/`instrText` run inside it: use a field-preserving edit, or re-insert
the whole field afterwards. The pipeline re-checks the delivered package
against its base and fails the attempt on any violation.

**Library writes (mode `apply` only, on an explicit user request).** Never
create or delete library items, attachments, collections or tags; never
bulk-edit; never touch an item the manuscript does not cite; never write when
the change would alter a scientific claim. For one field of one existing item:
(P1) write the proposal row BEFORE any write — item key, version read, field,
current value, proposed value, evidence, and the manuscript location that
depends on it; (P2) re-fetch the item and confirm key, item type, title,
creators, year and DOI match what the manuscript cites, and that the change is
unambiguous and touches nothing else. Then apply exactly
`zot items update <KEY> --field <FIELD> "<VALUE>" --last-modified auto`
(the version guard turns a concurrent edit into a clean failure instead of an
overwrite), re-read the item, and append the outcome and the new version to the
ledger. Any doubt → do not write: downgrade to a proposal plus a manual step.

## E3 — Missing mandatory items

Never fabricate content. Where a skeleton can legitimately be scaffolded
(cover letter structure, data availability statement frame, author
contributions list), create the file in REVISED/ with clearly marked
`[AUTHOR_TO_COMPLETE: ...]` placeholders and list every placeholder in the
final report. The run's hand-off policy outranks this default: under
`author_to_complete: readme` the marker must NOT appear in a document and the
item is recorded in `README-AUTHOR-TO-COMPLETE.md` instead; under `off` it
goes to `MANUAL_STEPS.md`. Otherwise just report the gap. A data-availability statement
is not something to invent — it is something to scaffold.

A data/code-availability statement is corrected in BOTH directions, and
`work/IDENTIFIERS.md` is one input: when the pipeline's lookup RESOLVED the
deposit (`found`) AND the record is verifiably open (no embargo/access control)
AND its deposited version covers the data the statement claims, a statement
weaker than that is an inaccurate claim — "available upon request" / "not yet
deposited" is fixed by naming the verified locator, exactly as a "permanent
archive" claim on a bare URL is fixed by softening it to what the locator
supports. A resolving record alone does not prove either access or coverage.
An `absent`/`error`/`skipped` verdict, or an unresolved access/version check,
leaves the weaker wording in place (with the search evidence recorded).

## E4 — Plagiarism and AI-content findings

Plagiarism findings: rewrite the flagged passage with proper paraphrase and
attribution (or direct quote + citation). AI-generated-content findings:
revise flagged text for accuracy and internal consistency, but do NOT attempt
to conceal AI use — if generative AI was actually used anywhere, ensure
disclosure complies with the ACTIVE venue's policy (the default profile's
Springer Nature rule is one such policy, not a universal one); when the resolved
venue profile records no policy, record the policy gap and ask the user to check
the target journal's own author guide. Ask the user to confirm
actual usage; never assume.

## E5 — Difference-tracking auxiliary files

For every edited `.docx`, ALSO emit `<name>.tracking-<baseline>.<ext>` with real
Word tracked changes (`w:ins`/`w:del` in the OOXML) covering every edit, where
`<baseline>` NAMES THE VERSION the copy was revised FROM: `a1` for a rewrite or
revision arm (the round base) and the id of your own `self/<version-id>` member
for an integration (`wstruct1`, `wsent1`, `a2`, … — the id is named in your prompt). Produce it
with the Word-native compare engine when you can reach it: call the
`docxcompare.sh` script (or the `docx-compare` MCP tool, which wraps that script
through `CompareDocuments` under Word COM automation) with the baseline and the
revised copy; that is the pipeline's FIRST choice. Raw-OOXML tracked changes are
fragile to hand-write — if neither the Word compare engine nor the available
libraries can produce them reliably, fall back to
`<name>.logging-<baseline>.<ext>`: a copy whose changed paragraphs carry clearly
bracketed `[BEFORE: ...]` / `[AFTER: ...]` markers, with a first-paragraph note
that it is a marker file, not a tracked-changes document. Never publish a marker
file under the `.tracking-` name — the author would send a reviewer something
that only looks like tracked changes. Record the fallback in A3 and in
REVISION_REPORT.md. For `.tex`/`.bib`: run `latexdiff` baseline vs revised if
available (writing `<name>.tracking-<baseline>.tex`/`.bib`); otherwise emit the
`<name>.logging-<baseline>.tex`/`.bib` fallback log and note the absence. The
orchestrator writes the same copies itself after every round — including the
copies against the pristine submission, whose token is `original` — so never
diff an auxiliary name yourself.

## E6 — Scientific-judgement guard

Do not alter scientific claims, interpretations, or the strength of
conclusions on your own initiative. Where a fix requires such judgement
(e.g., "is this really the first demonstration?"), leave the document
unchanged, provide 2–3 alternative wordings in the final report, and set the
ledger status to `manual-required` (reason: scientific judgement). The model
chooses wordings; the author chooses claims.

**CLAIM-CALIBRATION FINDINGS ARE THE EXCEPTION, and they run in BOTH
directions.** A frozen J3 finding (or the `work/CLAIM_STRENGTH.md` row it came
from) that names an OVERCLAIM authorises that one edit: lower the claim to
exactly the strength the finding's evidence supports. A finding that names an
UNDERCLAIM authorises the mirror edit: raise the claim to exactly the strength
the finding's evidence supports — an underclaim is a real defect of the same
class, not a safe place to leave the text. In both cases the finding must quote
the evidence that fixes the calibration, and the edit must not overshoot into
the other direction (an overclaim "fixed" into a vague hedge is a new
underclaim; a hedge "fixed" into a bare claim is a new overclaim). A claim edit
with no calibration finding behind it stays `manual-required` under this rule.

**RIGOR REPAIRS ARE LEGAL (2026-09-21).** The guard above covers claims,
interpretations and conclusion strength — not the *supporting detail* behind
them. An edit that ADDS what the paper already owes its reader is allowed
without a scientific judgement call and is recorded as an improvement row
(`I-xxx`, check id, tier, severity, evidence):
  * n, error-bar definition, sample size, or which comparison a p-value refers to;
  * a missing seed / software version / accession / data-availability pointer that
    the package already implies;
  * a leakage, baseline or validation statement the Methods already support;
  * a cross-reference, number or label brought in line with the value the review's
    hierarchy names as authoritative.
If the added detail would CHANGE what the paper claims (a new comparison, a
stronger causal word, a different population), it is still a judgement call:
leave it, propose wordings, `manual-required`.

## P1 — Consistency propagation

When a mismatched number/label/term/claim is corrected, this propagation order
decides which OCCURRENCE you update first — it never decides which VALUE wins:

**supplementary tables > supplementary figures/notes > main figures &
legends > Methods > main text (Results/Discussion) > abstract > cover letter**

When two sources disagree about a VALUE, the standing source hierarchy in E12
decides which value is authoritative (`github/gitlab code > local raw-data > local raw-code > main
figures > supplementary figures > main tables > supplementary tables > main
text > supplementary text`); this list only orders the occurrences you update.

For EVERY correction (not just the convenient ones):
1. script-extract all occurrences of the old value AND the new value across the whole revised corpus
   (`extract_occurrences.py --value ...` / `--term ...`);
2. update every occurrence (each becomes an A6 row; each verified);
3. re-scan the whole revised set for newly introduced contradictions (V3).

Propagation by attention alone is forbidden — that is the acronym problem in
reverse: an edit applied in the abstract but forgotten in Figure 3's legend.

## P1a — Acronym long-form repetition (review check M1, rule (k))

When a finding says the un-abbreviated long form was used again after the
acronym's first use (an M1b instance row), the fix is to SUBSTITUTE THE ACRONYM
for that occurrence — never the reverse. Before substituting, verify from the
text (or a defining source) that the phrase and the acronym name the same
measured quantity: a phrase naming a different quantity or unit (an aberration
burden versus a copy-number measurement, or `M` versus `mM`) is a different
term of art, not a long-form repetition — leave it verbatim and record the
reason in the ledger row.

- edit exactly the occurrences the finding lists (one A6 row each; the script's
  M1b table gives the exact file:line), never expand a short form that is
  already correct, and never delete the acronym's definition;
- match the grammar of the long form: pluralize the acronym to the long form's
  number (`copy numbers` → `CNs`; `copy-number gains` → `CN gains`), and
  substitute inside compound modifiers (`copy-number-driven` → `CN-driven`);
- keep each context's own first long-form occurrence (that is where the term is
  introduced), and leave quoted titles, proper names and genuinely different
  terms of art verbatim: mark those rows `manual-required` with that reason
  instead of editing;
- a row whose text lives in a generated rendering (figure PDF, build output) is
  fixed at its source when that source is in the corpus; otherwise record the
  manual step (which source file, which tool, the exact substitution);
- propagate per P1 across the whole revised set, then RE-RUN the sweep on the
  revised corpus: the M1b table must show ZERO rows for the contexts you
  edited, or carry a ledger reason for each residual row (V3). The re-scan is
  the proof that the convention is consistent now — a revision that leaves the
  M1b table unchanged has not fixed the finding.

## C — Code revisions (run whenever the corpus carries analysis code)

Analysis code is revision content like any other file: it is revised and
evaluated whether or not the submission ships it (under the filename-prefix
policy it never does). What ships never decides whether an identified code bug
may be fixed.

Locate the relevant repository (path in the submission directory, the corpus's
`code/` area, or a URL supplied by the user); copy it to `code/` and edit only
the copy.

**Scientific integrity rule: never change analysis code merely to make
outputs match manuscript numbers.** First determine the ground-truth value
using the review's resolution priority (P1). If the CODE is wrong: fix it
minimally and flag that ALL downstream numbers/figures must be regenerated —
the dependent manuscript numbers become `manual-required` with rerun
instructions; never guess their new values. If the MANUSCRIPT is wrong: fix
the manuscript instead.

Make minimal, guided changes; run available tests/linters if the
environment can be set up; otherwise perform a static review and say so.
Record changes in A9.

Write `code/README_RERUN.md`: environment setup (language, package manager,
exact dependency versions, random seeds), data locations/accessions, the
exact commands in order, expected outputs mapped to the manuscript
figure/table/number each one feeds, approximate runtime, and post-run
verification steps.

## E3a — Searchable placeholders: a VERIFIED NEGATIVE is not invention

`[AUTHOR_TO_COMPLETE: ...]` markers that ask for a findable fact (preprint
status/DOI, archived-copy DOI, accession, database id, repository commit,
ORCID) are classified `searchable`, and the orchestrator answers them BEFORE the
session with its own public-API lookups:

* `work/PLACEHOLDER_LOOKUP.md` — one row per lookup with its verdict
  (`found` / `absent` / `error` / `skipped`), the endpoint's own title/date and
  the query;
* `work/IDENTIFIERS.md` — every DOI/accession/repository/ORCID in the corpus with
  the same verification verdict.

Dispose every row:

* **`found`** → replace the marker with the fact and name the identifier
  (server + DOI/accession/commit).
* **`absent`** → replace the marker with the verified negative, in the author's
  voice and with the date of the search: `Preprints: not posted.`, `not yet
  deposited (checked <date>)`. This is NOT invention — a recorded, reproducible
  search that returned nothing is evidence, and it is strictly better than
  shipping the question. A marker the table answers and that still ships is a
  FAILED run (the postcheck cites the exact lookup row).
* **`error` / `skipped`** → the lookup could not run (offline). Leave the marker
  and put the failed query in `MANUAL_STEPS.md`.
* **`author-only`** (funding, consent, a decision the author owns, an identity
  you cannot confirm) → keep the marker and the manual step.
  - INFERABLE TYPOS ARE CORRECTED, NOT DEFERRED: a typographical
    error whose correct form is determinable from publicly available information or
    from manuscript-associated data (the printed author list and affiliations,
    `raw-data/`, the deposited tables, the reference list, a DOI resolver) is NOT
    `author-only` -- EXCEPT an e-mail address, which the next bullet governs.
    Correct it, record the basis in CHANGELOG.md,
    and add ONE `priority=low` re-verification item to MANUAL_STEPS.md naming the
    corrected value and its basis. Low priority asks the authors to re-verify; it
    never blocks and never replaces the correction. That correction ALSO gets one
    row in the classified TODO table (importance minor or the defect's rung; author
    action `CONFIRM/REJECT correction made by LLMs`); the `priority=low` line is
    detail only. High priority is a
    `[AUTHOR_TO_COMPLETE: ...]` placeholder. Grammar, punctuation and style errors are
    corrected in text and are NEVER listed in MANUAL_STEPS.md. If no basis exists,
    keep the `author-only` treatment.
  - E-MAIL ADDRESSES ARE NOT INFERABLE TYPOS: an address is a contact FACT, not
    prose. Its domain is not inferable from an affiliation, a printed name, a
    journal, a DOI or a reference list. Correct an address ONLY to a string the
    input corpus already carries verbatim (another submission document,
    `raw-data/`, the analysis code), or to the exact address a recorded web-search
    result verifies: write the query, a real source URL (not a reserved/example
    host), the checked date and a verbatim quote to `work/EMAIL_VERIFICATION.json`
    in the package, with `after` matching the corrected address exactly. Otherwise
    keep it byte-identical and add a HIGH-PRIORITY manual query; never replace it
    with a plausible domain, never delete a real address (a reserved/example
    placeholder may be removed), and never propose a replacement address in a
    guided-review/audit/probe finding. The orchestrator fails a package that adds an
    address with neither an in-corpus match nor a matching verification row.
  - OPAQUE IDENTIFIERS AND EXTERNALLY-ASSIGNED FACTS FOLLOW THE SAME RULE: a DOI,
    accession (GEO/SRA/BioProject/BioSample/...), ORCID, UUID/UID, git commit
    hash, funding/grant number, registry/protocol/version ID, reagent/cell-line/
    strain/domain-specific identifier, or any other externally-assigned value is a
    FACT. Do not infer a correction from a name, pattern, edit distance, plausible
    repository or "standard" format. Correct only to a value the input
    corpus already carries verbatim (another submission document, `raw-data/`, the
    analysis code) or an independent record verifies (a web-search result, a public
    registry, Crossref/DataCite/ORCID, a repository commit page): write `kind`,
    `before`, `after`, `query`, a real `source_url`, `checked_at` and a verbatim
    quote containing the exact `after` value to `work/FACT_VERIFICATION.json` in
    the package. Otherwise keep the value byte-identical and add a HIGH-PRIORITY
    manual TODO row with the location, current value,
    `suggested: <value> (unverified)`, why it is suspected and the exact check.
    A pure ADDITION for new content (a new reference's DOI) is not a correction;
    a replacement, shortening or renumbering is. The orchestrator fails an
    unverified identifier change.

Never fill a marker from your own knowledge, and never invent an identifier:
`absent` + the search record is the answer when nothing exists.

## E3b — The classified manual TODO table

Every actionable item the author must handle is ONE row in the classified TODO
table in the manual list (`MANUAL_STEPS.md`, or `README-AUTHOR-TO-COMPLETE.md`
under the readme hand-off mode), with these four columns in order:

| TODO item ID | importance | author action | description |
|---|---|---|---|
| T-001 | minor | CONFIRM/REJECT correction made by LLMs | one line, escape a literal pipe |

`importance` is exactly `critical`, `major` or `minor`.
`author action` is exactly one of:

- `CONFIRM/REJECT correction made by LLMs` — a correction was already applied;
  the author confirms or rejects it;
- `MANUALLY DO/DO_NOT correct with LLMs-recommended corrections provided` — the
  LLM has a recommended correction but did not apply it;
- `MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections` — no
  reliable recommendation exists.

Use unique `T-001`, `T-002`, … ids; put the location, current value, the
`suggested: <value> (unverified)` when action 2, and the exact check in the
description or a detail line below the table. Action 3 has no reliable
recommendation by definition, so it carries the precise check or decision the
author must make, never an invented suggested value. Every legacy `priority=low`
re-verification detail must also have a table row; prose-only items are not
classified. The orchestrator writes `MANUAL_TODO.csv` from the table (four
columns, same values) — the markdown is the source; do not hand-write a different
CSV.

## E7 — Acting on the auditor's dispositions (`--audit on`)

When the round ran an auditor, the reviser consumes the AUDITED list: the
auditor's `audit/audit.json` disposes every frozen finding (confirm, or drop
with evidence). The auditor GENERATES NO NEW FINDING: it does not add `AU-*`
rows. Rules:

* the ledger still gets one row for EVERY frozen finding id, including the ones
  the audit dropped: a dropped id gets a non-editing row whose `verdict` is
  `dropped-by-audit` (with the auditor's evidence in the rationale) AND whose
  final status is `discarded`, so the F-080 gate sees the R1 verdict and
  `audit/audit.json` is never used to shrink the ledger;
* a DROPPED finding is not yours to re-litigate or to apply in this run. If new
  evidence shows the reviewer was right, record that evidence in the ledger
  row's rationale (a quote, a file:line, or a re-derivation) AND in the manual
  list for the NEXT round's review — never silently reinstate the finding and
  never edit for it here, because this session may not generate and patch a
  finding in one run (AGENTS.md rule 1A);
* an observation the auditor records outside the frozen list is NOT a finding
  and is not yours to resolve: route it to the next finding-generating review,
  or record it as a manual item when it needs an author decision;
* the auditor never edits the package, so any edit a confirmed finding requires
  is yours, and it goes through the same E1/E5 rules (guided, tracked auxiliary,
  ledgered).

## E9 — The L1–L11 language pass (every package-producing stage)

After the finding-led edits, SCAN every sentence of every document in the
package you produced — including documents the finding-led edits did not touch,
and including legends, tables, footnotes and the cover letter — and edit only
what each step's own rule permits. An unchanged document is scanned, not
exempt. Write `work/R6_language.md` in the package you produced:

* ONE row per change: `step | location | before | after | reason`;
* a COVERAGE table at the end with ONE row per step, including the steps that
  changed nothing (`L3 | 0 | no logic jumps found`). A step with no row is an
  UNAUDITED step, and the orchestrator records which steps are missing (it fails
  the attempt by default; with `setup --strict-artifacts off` the same detector
  is recorded as a warning);
* after EACH step, re-run the code-side scan of the package
  (`python paper_docx_format.py scan <package dir>`): a step that introduces a
  finding-tier row (a long sentence over a bar the venue profile declares in
  `style_limits.sentence_words`, a new paragraph over its declared
  `style_limits.paragraph_words` cap, a new one-sentence paragraph FMT-T9k, a
  nested parenthesis, a value+unit outside siunitx, a caption split into
  paragraphs FMT-T2c) is fixed before the next step runs. Limits the profile
  does not declare are advisory policy gaps, not findings. Each step must leave
  the package no worse than it found it.

The steps, in order: L1 premise/factual errors · L2 formal-logic slips ·
L3 logic jumps · L4 coherence · L5 unexplained prerequisites · L6 redundancy ·
L7 non-academic wording · L8 non-written register · L9 stiff/translated phrasing ·
L10 grammar · L11 typos/punctuation. Iterate at most twice, then stop and report.

GATED SUBSTANTIVE STEPS: L1, L2, L3, L5 and L6 are not self-authorising. Apply one only when a
frozen finding authorises that EXACT change (a J3/CLAIM_STRENGTH, factual or correctness row in
revise; a frozen X-* row in integrate; or another frozen finding whose location/evidence names
that exact change). A rewrite surfaces the observation in PROBLEMS SURFACED; any other stage
records it for the finding-generating role or as a manual item and does not edit it in this pass.
L4 and L7-L11 are the language/format steps this pass owns.

PARAGRAPH AND SECTION SHAPE — the same rule at two levels of the outline: a container that
  divides at all divides into more than one part. A paragraph built from ONE sentence reads as
  an accident (FMT-T9k, finding-tier): merge the sentence into the paragraph it belongs to when
  the surrounding text already carries its support; if the support would have to be NEW content,
  do not invent it — record the gap for the finding-generating role (or the manual list) and
  leave the sentence. A section holding exactly ONE subsection is FMT-T10f: promote the lone
  subsection into its parent. Adding a sibling subsection is a structural addition: apply it
  only when a frozen finding authorises that exact change; otherwise record the gap and do not
  add content. End-matter statements, acronym lists, captions and table cells are exempt by
  construction.

## E9b — The whitespace/grammar/typography sweep (every package-producing stage)

The mechanical half of this pass is repaired by the orchestrator's normalizer
when the package is fingerprinted; do NOT fight it and do NOT re-introduce it:

* a stray empty paragraph that the venue's own template does NOT prescribe
  (`FMT-S8` a blank line attached to a heading, `FMT-S6` a run beyond the cap).
  TEMPLATE-PRESCRIBED BLANKS STAY: the spacer the journal's Word template
  carries above the title, and every slot named in `format_policy.json`, is
  intended — never delete one and never "normalize" it away;
* a space that renders at the start or end of a visual line (`FMT-P4`: the
  correspondence e-mail one space to the right, a dangling trailing space);
* a doubled article/preposition (`FMT-G1`);
* an embedded image delivered off its own width-to-height ratio (`FMT-IM1`) —
  the orchestrator restores the ratio from the image's own pixels; never
  hand-resize an image, your extent would be overwritten.

The half the orchestrator reports but does not edit is YOURS — one guided
edit per instance, ledgered under the M20 row, never a blanket replacement:

* doubled spaces, space-before-punctuation and bracket spacing where the
  review did NOT record an equation/notation exception (an intentional
  alignment like `G(y)  =  ...` stays);
* zero-width/bidi marks the review marked safe to remove;
* a possible lowercase sentence start (`FMT-G2`) the review confirmed — unless
  the token is a unit, gene, chemical or species name, which the review
  records as its disposition;
* a missing space after punctuation (`FMT-G3`) where the token is not a
  subscript/notation;
* mixed direct fonts (`FMT-T10a`) and spacing/indentation/alignment drift
  inside one paragraph style (`FMT-T10b..T10d`): align the outlier to the
  paragraph style (remove the direct override) or apply the convention
  consistently, and a heading-level jump (`FMT-T10e`): demote/restore the
  missing level.

Two LAYOUT families now have a verifier and a repairer. `FMT-TB4` (a table's
`w:tblGrid` disagrees with its cells' `w:tcW`) and `FMT-TB5` (an identifier
cannot fit its column) are repaired together with:

`python paper_docx_format.py repair-layout <file.docx> --out <file.fixed.docx>`

which rewrites the grid from the cells, widens a column only where an
identifier would break, verifies the visible text is unchanged, and refuses a
merged/nested table. The same command removes duplicate plain-paragraph PAGE
fields (`FMT-S10`); a page number inside a floating text box is left to you
(delete that box in Word). `FMT-IM4` (effective image dpi), `FMT-IM5` (a figure
label spelling a term differently from the text) and `FMT-AV3` (a "shipped" or
"deposited" claim with no locator) are reported, never edited: fix the artwork,
the dpi export, or the availability sentence.

TWO SCAN GATES, NOT ONE — the sweep has a pre-normalization and a
post-normalization form, and a row reserved for the orchestrator is not a
failure at the first gate:
  * PRE-NORMALIZATION (your own scan, before fingerprinting): every mechanical
    row this pass OWNS must be gone and no new editorial instance may appear.
    The NORMALIZER-DEFERRED rows are EXPECTED here: `FMT-S8`, `FMT-S6`,
    `FMT-P4`, `FMT-G1`, `FMT-IM1`, and any row the scanner marks as repaired by
    normalization. Record them in `work/R6_language.md` as deferred (one line
    each, rule id + location) instead of editing them — editing one is what the
    first list above forbids.
  * POST-NORMALIZATION (the fingerprinted/delivered package): every deferred
    row must now be GONE (the normalizer ran) and no editorial instance may
    remain. A deferred row still present at this gate is the defect; report it,
    never hand-fix it.
Re-run `python paper_docx_format.py scan <package dir> --policy
format_policy.json` at the PRE gate after the edits and use the orchestrator's
post-normalization scan at the POST gate; the delivered package must show no
mechanical row outside the named deferred set before normalization, and none at
all after it. Record the pass in `work/R6_language.md` as its own steps
(`W1 whitespace`, `W2 fonts/paragraphs`, `W3 headings`) with ONE row per edit,
the deferred rows, and the usual coverage table.

## E10 — The integration difference ledger (one row per difference, both levels)

When merging donors into a copy, `integrated/DIFF_LEDGER.md` carries:

`file | donor | location | size (small = wording/sentence, large = section/organization) |
donor says | self says | verdict (port / keep-self / synthesize / ignore-cosmetic) | why |
effect on a claim/number/figure (or "none") | artifact (a path under integrated/work/) |
finding effect (preserves <id> / undoes <id> / none)`

* read each donor whole (no sampling); a donor with no useful difference still
  gets an explicit no-difference row;
* EVERY row carries its ARTIFACT under `integrated/work/diffs/`: a before/after
  pair for a `small` row (self sentence, donor sentence, shipped sentence) or the
  outline diff for a `large` row (self outline, donor outline, merged outline). A
  row without its artifact cannot be re-checked and is treated as unfilled;
* EVERY row states what it does to a resolved finding: `preserves F-00x`,
  `undoes F-00x` (say why in `why`, and keep the self wording unless the author
  decided otherwise), or `none`;
* the pool contains both rewrite levels (one structural arm, one sentence-level
  arm, when more than one rewrite was staged), so the ledger must contain BOTH
  `size` classes — that is what makes the integration stage a weighing of a
  reorganization against a prose improvement rather than a taste contest.

## E11 — Rewrite-parity findings: conventions, parity, coverage, and scoped restructuring

The review's rewrite-parity checks (**M25–M29**) and architecture pass (**J5**)
report the issue classes a from-scratch rewrite fixes as part of its ordinary
work. They are normal findings in the R0/R1 ledger — one row per id, a verdict
with evidence — but their FIX rules differ from E1's precision rule.

**M25–M29 (instance findings): align the EDITABLE surface, one edit per finding
instance, never one blanket edit.**

* **M25 (artwork/text parity).** The artwork file is usually read-only. Align the
  editable main text / caption / SI legend with the authoritative form the
  review recorded, and put the artwork regeneration (the exact label and the
  code file that prints it) in `MANUAL_STEPS.md` as a follow-up. This is NOT
  `manual-required`: a finding is manual-required only when NO editable surface
  can be aligned. Record which side was authoritative and why.
* **M26 (house-style conventions).** Substitute the authoritative form for every
  deviating occurrence — never re-word the sentence around it. Copy/extend the
  review's `STYLE_CONVENTIONS.md` decision into `WORK/STYLE_CONVENTIONS.md`, then
  re-run `enumerate_conventions.py --work revised/work --corpus revised/work/corpus`
  and require every edited occurrence to be gone (or to carry a ledger reason).
  A convention is completed across the WHOLE corpus (main text, SI, legends,
  cover letter, table notes), exactly as a rewrite would — a fix in one document
  that leaves the sibling documents mixed is not a resolution.
* **M27 (claim→evidence coverage).** Add the missing pointer the finding names
  (citation, figure/table call-out, `(Methods)` pointer, SI note), and nothing
  else. Never invent a source: a pointer set that cannot be completed without new
  content is `manual-required` with the exact pointer the author must add.
* **M28 (sibling symmetry).** Make the list symmetric exactly as the M28 row
  specifies (expand the unexpanded siblings, or put each sibling's long form
  before its short form at first use). An expansion that exists nowhere in the
  corpus is `manual-required`, never invented.
* **M29 (caption-promise parity).** Align the editable side with what the print
  actually delivers — the caption wording, or the printed source when that source
  is in the corpus and editable — one promised item per edit. The pairing runs in
  BOTH directions: a printed column/panel/encoding the caption never describes is
  the same finding class, fixed by ADDING the missing description to the editable
  caption (or by regenerating a generated print). A generated print's
  regeneration step is a manual follow-up, not a reason to carry the finding.

**J5 (scope findings): the scoped restructuring licence.** A J5 finding names a
SCOPE (`document/section/paragraph-range`), not a sentence, so E1's "no reflow"
prohibition is LIFTED INSIDE THAT SCOPE — the one restructuring exception this
skill allows. Inside the declared scope you may reorder sentences and paragraphs,
move a paragraph within its section, split or merge paragraphs, add or rewrite a
transition sentence, and rewrite a passage for cohesion. All of these guards
apply without exception:

1. **Content is frozen.** The same claims, numbers, citations, accessions,
   limitations and conclusions; nothing deleted except a redundancy the finding
   itself names, nothing invented (E6 still governs). If the "fix" needs a
   content change, it is `manual-required`, not an edit.
2. **Stay inside the scope.** Never move content between documents, sections or
   the scope's paragraph range; a change that needs to cross that boundary is
   `manual-required` with the proposed move written out.
3. **Numbering and references stay coherent.** Figure/table numbering, call-outs,
   equations and cross-references keep pointing at what they pointed at (this is
   the rewrite's own hard rule 3/8 — a reorganization must not change what
   "Figure 3b" means).
4. **One artifact per J5 finding**: `WORK/RESTRUCTURE_<finding-id>.md` with the
   scope, the BEFORE outline, the AFTER outline, every moved/split/merged
   paragraph as before → after, the A7 diff hunk ids, and the preservation check
   (claim by claim: same content, new location).
5. **Re-run the mechanical scans (V3) after each scope**, then the M1/M8/M24/M26
   ledgers on the revised corpus; a restructuring that re-introduces a
   long-form/acronym or term inconsistency is not finished.
6. **A scope that cannot be restructured without content loss is
   `manual-required`**, with the proposed reordering written out step by step in
   `MANUAL_STEPS.md`.

The V2 locality check does not flag hunks inside a J5 scope when the ledger row
names the finding id and the RESTRUCTURE artifact exists. A reordering hunk
outside every declared scope is still an unmapped hunk, and it is reverted.

## E12 — Source-hierarchy findings (M30): align the WRITTEN side

An **M30** finding (the review's source-hierarchy reconciliation) says a written
value, label, sample set or parameter disagrees with the artifact that produced
it — the analysis code, the raw-data snapshot, or the figure/table source. The
fix is never "make the two look alike": the finding must name the AUTHORITATIVE
side, and the authority is the standing hierarchy
(`github/gitlab code > local raw-data > local raw-code > main figures > supplementary figures > main
tables > supplementary tables > main text > supplementary text`).

* **The written side is wrong** (the common case): edit the text/legend/table
  cell to the producer's value, exactly as the hierarchy dictates, and propagate
  the value to every occurrence (P1). Record the before → after and the producer
  (`file:symbol/row`) in the ledger row.
* **The CODE is the wrong side**: rule C owns the fix — a minimal, guided code
  edit under `code/`, a `code/README_RERUN.md`, and the dependent numbers,
  figures and tables become `manual-required` with the rerun instructions (never
  guess a new value, never regenerate a figure here). Say so in the ledger row
  and in `MANUAL_STEPS.md`.
* **`raw-data/` is READ-ONLY by contract** (enforced code-side), and so are its
  siblings `human-review-feedback/` and `llm-review-feedback/` (when the corpus
  carries the latter): a finding whose only fix is inside one is
  `manual-required` with the exact file, row and value the author must decide
  on — never an edit, never a delete, never a "cleanup". They are EVIDENCE, not
  submission content: carried byte-for-byte and never version-token-renamed
  (their file names stay as they are). The
  LLM-review area's findings were already filtered for false positives in a
  journal mode, so its rows have the same standing as human concerns; closing
  one as `not-applicable`/`disagree` still needs the recorded rationale.
* **The editors'/reviewers' feedback inside the evidence areas is never the
  written side.** It is external prose that documents what the review requires
  (in a journal revision mode, it is the concern source the response letter
  answers); a finding that quotes it as the submission's text is a review-side
  misclassification (discard under R1/rule 7), and it is never an editable
  surface and never a "fix" target. Use it only as the requirement the authored
  text is checked against.
* **A reconciling difference is not a defect**: a stated unit conversion,
  rounding convention or run-time override the Methods documents is recorded as
  `OK — <the reconciling reason>` in the M30 artifact, and the revision changes
  nothing. Ambiguity about which side is right is a scientific-judgement call
  under E6 (`manual-required`, with the proposed wordings).
* **Never** rewrite the text away from an authoritative producer to match a
  downstream rendering (a figure's label, an abstract's rounded number), and
  never touch the code to make a number in the text true — both directions of
  the comparison keep the hierarchy's direction.

## E8 — Provenance the code already proved

`work/NUMBERS_LEDGER.md` fills the `source` column whenever a shipped data table
PROVES a value (a column sum/min/max, or a single cell — e.g. `45,365` = the sum
of `n_cells_total`). A row whose source is still empty is yours: find the
analysis output, the cited value or the Methods parameter, or record why it
cannot be sourced. A number in the abstract, a legend or the cover letter may
not stay unsourced — it is proved, cited, or a declared parameter. A number that
a finding identifies as a factual claim is CORRECTED, never removed; only a
genuinely decorative number with no claim or data behind it may be removed, and
removing it is a `preservation`-tier change recorded in CHANGELOG.md. Never
delete a number to make a finding disappear.

## E13 — A to-be-submitted document may not point at what the submission does not carry

The submission ships a FIXED set of files (the documents, the figures and whatever the operator
explicitly submits); everything else in the corpus — the analysis code under `code/`, the
`raw-data/` evidence (and the feedback areas), and every `README*.md` / `README*.txt` file — is
left out, so a pointer at one of them is a reference no reader, editor or reviewer can resolve.
The orchestrator seeds the rows (`work/EVIDENCE_PACK.md`, "Submission-surface references",
PKG-2: an area-prefixed path AND a plain file name the package carries only outside the
submission) and REMOVES a POINTER-ONLY sentence mechanically if it is still there when the
package is published — a sentence carrying a numeric fact is held and reported, never deleted.
That removal is a last-resort packaging repair, never a finding resolution: REWRITE the sentence
so it keeps the fact (shared rule D8), or carry it to `MANUAL_STEPS.md` when no honest rewrite
exists.

* name where the material really is — a shipped supplementary file, a public repository with a
  pinned commit, a statement the Data availability block already carries — or carry the fact
  itself (`Figure S3 was computed from the per-candidate tables of the benchmark, which ship as
  Supplementary Data S1`);
* never invent a locator, never deposit anything, and never cite a file the submission does not
  carry "because the reviewers have the package";
* it is NEVER a reason to edit, delete or extend the excluded area (`raw-data/`, the feedback
  areas and the author's README files are read-only evidence; `code/` is revised under rule C
  whether or not the operator exports it in the submission) — the MANUSCRIPT is the side that
  changes;
* a pointer inside a live Zotero field, or inside a structural file (`.csv`, `.json`, `.bib`),
  is not removed mechanically: record it in `MANUAL_STEPS.md` with the sentence quoted, or, when
  the file is prose and your own edit can carry it, rewrite it in the revision.

Removing a pointing sentence that carries a scientific fact is a preservation defect, not an
acceptable repair: keep the fact and rewrite the pointer; if no honest rewrite exists, carry the
sentence to `MANUAL_STEPS.md`. Record any pointer-only deletion in CHANGELOG.md.

## E14 — Fillable dynamic XFA forms: a datasets-only exception

A fillable **dynamic XFA PDF** is the only PDF this workflow may edit, and only in its live
`datasets` packet. It is eligible only when the submission PDF's `/AcroForm` has an `/XFA` packet
array whose live `datasets` stream exists (for example a Nature Portfolio Reporting
Summary). Ordinary/static PDFs, PDF/A, AcroForm-only forms, figures and plots, compiled or
tracking PDFs, and anything under `raw-data/` or another read-only area are **never** editable. A
`.pdf` suffix or the presence of the string `XFA` is not enough. If the structure is uncertain, fail
closed and record `manual-required`.

* Copy the source PDF into `REVISED/` before editing; the original stays byte-identical. This is a
  data-layer edit: do not flatten the form, rewrite pages, change AcroForm `/V` values, or run a
  renderer/converter over it. Leave the submitted filename unchanged as the R2 PDF-payload rule
  requires, and record that name in the report.
* The answers are the leaves under `/Root` → `/AcroForm` → `/XFA` → `datasets`, not the `form` or
  `template` packet and not a stale duplicate dataset packet. Use the bundled stdlib helper
  `scripts/xfa_edit.py`: `list --nonempty` for exact paths, `set` for one logical edit per finding
  (`--edits` JSON for long or multi-line values), and `diff` to audit. The helper only updates the
  live dataset stream and refuses plain, figure, AcroForm-only, single-XDP and encrypted PDFs.
* Preserve every untouched leaf and every other XFA packet. Run `diff before after`: only the
  intended leaves under `datasets` may change; `template`, `config`, `form`, `localeSet`, `xmpmeta`,
  `xfdf` and the XDP wrapper streams must be byte-identical. Require the physical page count to stay
  unchanged and the PDF header to be at least 1.7.
* A changed PDF invalidates any existing digital or Reader Extensions signature even though its
  signature dictionary remains; record that author-visible consequence in the report rather than
  stripping the signature to hide it.
* One logical edit per finding, with the finding ID carried into the ledger and the edit log. Do not
  fold an XFA edit into an E11/E12 restructuring; those rules concern authored prose.
* A browser, office viewer, Poppler, or the DSH sidebar preview shows the static fallback text for
  **any** dynamic XFA form, whether it is valid or not. That is not evidence the edit failed. The
  only visual check is Adobe Acrobat Reader/Pro. If Acrobat is unavailable, record the visual check
  as a manual step; do not revert or skip a structurally verified edit for that reason.
* If a single-XDP `/XFA` stream, an encrypted file, a hybrid form whose answers need AcroForm field
  updates, or any packet/diff/page invariant blocks a safe edit, stop and record
  `manual-required` with the exact file and field/path.
