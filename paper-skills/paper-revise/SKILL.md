---
name: paper-revise
description: Apply validated review findings to a manuscript package — targeted revisions in a
  revised/ copy while originals stay read-only. Re-verifies every finding against the source, plans
  and applies precise edits with cross-document consistency propagation, validates by diff and a
  full mechanical rescan, and reports precise manual steps for whatever cannot be safely automated.
  Use this skill whenever the user asks to fix, revise, address, apply, or correct the
  findings/issues/problems from a review — especially after the paper-review skill (identify_issues)
  produced findings.md / findings.json. Also trigger on "address the issues you found", "apply the
  findings", "make the revisions", "address_issues".
---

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
**STOP and ask the user to run paper-review (identify_issues) first.** When findings exist ONLY in
the conversation (or only in a Markdown list the user supplied), your first act is to write them to
a frozen canonical record — `guided_review/findings.json` with a stable id per finding — and then
build the ledger from that record; never let a conversational finding reach R0 without an id.
Explicit paths the user gives override defaults. All output in English. Length rules inherited from
the review (check id M19): the VENUE PROFILE the run resolved supplies the limits, relaxed by that
profile's own margins (the numbers are stated in the run's prompt and in `venue_profiles/<id>.json`;
the pipeline assumes no journal — a profile that declares no limit is counted with no cap); an
over-cap section is brought within the cap by removing redundancy, repeated statistics and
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
   or accession numbers. A value, measurement, count or identifier the base submitted sentence does
   not state is a NEW FACT even when the package's evidence areas carry it: do not append it to the
   manuscript. Correct an existing value in place, or carry the finding to the package's manual
   list with the exact value and its source; the content postcheck rejects an appended new fact.
   Missing mandatory items are scaffolded only with clearly marked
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
   affected occurrences (the review skill's `extract_occurrences.py` is bundled for this — invoke it
   in place, or copy it together with its sibling module `evidence_names.py`; copying the script
   alone fails on import), record every occurrence as a row (including rows later judged OK), act
   row by row, then verify row by row. Propagation by attention alone is forbidden.
6. **Zotero fields and the library (rule E2).** Reference resolution is read-only by default; a
   citation field may be edited ONLY in the `REVISED/` copy and only under the live-field rules
   (parent item keys, unique `citationID`s, preserved baseline, snapshot-then-validate with the
   bundled validator, no automatic Zotero Refresh). The library itself is never written unless the
   operator explicitly enabled writes: then ONE field of ONE existing item, after a written proposal
   and an independent re-fetch (`zot items update ... --last-modified auto`), never a
   create/delete/bulk edit. Preserve existing styles, numbering, equations, table layouts, and
   figure placement; no reflow, restyling, or "improving" untouched text — except inside a J5
   finding's declared scope, where E11 licenses exactly those operations under its content-freeze
   and artifact guards.

   **Field continuity (rule E2).** Every version carries the previous version's live fields forward:
   add, edit or delete-individually is allowed, but never delete every field, never leave a field
   malformed, and never replace a live field by its visible text (or any plain text). If the
   document you received — or a paragraph you rebuilt — carries citation or bibliography text where
   a live field is missing, then in `edit` or `apply` mode re-create the field from the baseline
   package's own `citationID`/`itemData`/item URIs with the same visible text — only when that data
   exists; an originally plain citation has none, so keep its plain text unchanged and record the
   gap. In `off`/`read` mode that rebuild is a field edit and is forbidden: record it as a manual
   step naming the paragraph and the baseline `citationID`/`itemData`/item URIs, and leave the text
   unchanged. Rebuilding a paragraph from its `w:t` text destroys every `fldChar`/`instrText` run in
   it. The pipeline re-checks the delivered package against its base and fails the attempt on a
   violation. **The deterministic refresh is AUTOMATIC (2026-10-11):** every package-producing
   stage's postcheck runs the formatter, which refreshes stale markers, rebuilds the bibliography
   order and reconciles the style stores offline (`zotero-refresh` stand-alone), so a session files
   a stale field as a hand-off ONLY when that refresh refuses it (an unrebuildable marker, an entry
   it cannot match with any item's embedded `itemData`) — the refusal is recorded in the formatter's
   `zotero_refresh.skip` report.
7. **The EVIDENCE areas (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`) are not
   submission documents.** They are carried byte-for-byte (an agent that drops one gets it restored
   by the pipeline's recovery layer, with a warning) and they are NEVER version-token-renamed — the
   content-hash token applies to the submission documents only, and evidence file names stay exactly
   as they are. Never edit, add, drop, rename or regenerate anything inside them. A finding whose
   quote lives only inside an evidence area — a data table, a figure source, an editor's decision
   letter, a reviewer's report or an LLM review — is not a finding about the submission: discard it
   in R1 with that recorded rationale, unless it is an M30 row whose WRITTEN side is quoted from a
   submission document and the evidence file appears only as the producer. The same applies to a
   feedback or response-to-reviewers document kept elsewhere in the corpus (it is skipped by name).
   Editors'/reviewers'/LLM-review feedback is external prose: use it as evidence of what the review
   requires — and, in a journal revision mode, as the source of the concerns the response letter
   answers — never as the authors' words and never as an editable surface. In a journal mode the
   corpus's `llm-review-feedback/` area (when supplied) is already false-positive-filtered: its
   findings join the concern ledger with the same standing as the human points, and a row is closed
   `not-applicable`/`disagree` only with the recorded rationale — never silently dropped.

## Steps (in order; each step's artifacts complete before the next)

- **R0 — Setup/safety.** Inventory + checksums; load both findings files; build the A1 ledger
  skeleton programmatically so no finding can be dropped; print the findings count as a checkpoint.
- **R1 — Re-verify every finding** against the sources; assign a verdict with a location-checked
  rationale (empty rationale = invalid).
  False positives → discard, but only with a recorded concrete rationale (misreading, correct
  cross-reference, guideline-version difference) — never
  silently. This is the mechanism that filters HUMAN-reviewer findings too: a concern raised by a
  real editor/reviewer (or by the pre-filtered LLM review) can be closed as a false positive, but
  only through a ledger disposition (`not-applicable`, or `disagree` for a judgement call) that
  records the concrete rationale — there is no silent-discard path. Ambiguous wording a reviewer
  could misread → verdict `clarification`. A quote that exists only in an EVIDENCE area
  (`raw-data/`, `human-review-feedback/`, `llm-review-feedback/`) — a data table, a figure source,
  an editor's or reviewer's feedback file, an LLM review — is not the submission's text: discard
  with that rationale (rule 7), unless the finding is M30 and the written side is quoted from a
  submission document. Unverifiable (unreadable Zotero field, number only inside a read-only figure)
  → `manual-required` — UNLESS the finding is an M25–M29 parity/convention finding whose EDITABLE
  side can be aligned (E11), or an M30 source-hierarchy finding whose editable WRITTEN side is the
  wrong side (E12): a read-only artwork file or a read-only `raw-data/` producer does not make the
  finding manual when the caption/main text/SI legend/table cell that carries the written claim can
  be aligned. not-found-in-source → discard, unless the text lives in a read-only/unparseable file →
  manual-required.
- **R2 — Editable copies into `REVISED/`, ONE content-hash version token per package**
  (doc/docx/tex/bib/md/txt/xlsx; plus a fillable dynamic XFA PDF only as a data-layer exception
  under E14; every other PDF and all PNGs are read-only). Copy every editable document into
  `REVISED/` and
  give the whole package **one version token**: the 14-character `0x` + first-12-lowercase-hex
  content-hash printed by the bundled `scripts/revision_token.py REVISED/` (`0x` followed by the
  first 12 lowercase hex digits of SHA-256 over the sorted content digests of the payload files;
  leading zeros are preserved and an all-digit prefix is a valid token, never a document identity;
  your own reports, the difference-tracking auxiliaries (`*.tracking-<baseline>.<ext>` /
  `*.logging-<baseline>.<ext>`) and `work/` are excluded; file NAMES do not enter the hash, and
  every exact `-0x`+12-lowercase-hex token inside file contents is REMOVED before hashing, wherever
  it appears except in an external URL, so applying the token does not change it — whether the token
  replaced a trailing token or was appended to a token-less name; legacy `-a`/`_v2` markers are
  normalized only in reference positions). A fillable dynamic XFA PDF edited under E14 is a binary
  payload exception to this rename pass: copy it to `REVISED/` but keep its submitted filename
  (including any source version token) and record that name; do not rename it with the text-document
  token. Apply the token to **every other editable document**: REPLACE a
  trailing `-0x[0-9a-f]{12}` token (`main-0x0123456789ab.docx` → `main-0x<new>.docx`) or a legacy
  trailing version token (`-a.docx` → `-<token>.docx`, `manuscript_v2.tex` →
  `manuscript-<token>.tex`, `refs02-o.bib` → `refs02-<token>.bib`) or APPEND it when the basename
  has none (`refs.bib` → `refs-<token>.bib`). Only a trailing `-0x[0-9a-f]{12}` on a filename stem
  is the token; an old seven-character hex ending is ordinary filename text. The legacy letter/digit
  **INCREMENT rule is WITHDRAWN**: never turn `-a.docx` into `-b.docx`, and never turn
  `manuscript_v2.tex` into `manuscript_v3.tex`. A trailing NUMBER that is part of a document's
  identity (`SI-Table-1.csv`, `Figure-3.xlsx`) is not a version token: it stays part of the name,
  and you never shift a numbered family or renumber its siblings. Never mutate individual characters
  of a name (`manuscript.md` must not become `manuscripu.md`). Run the tool **before** the rename,
  then re-run it with `--verify <token>` after the rename/repoint pass and require the `OK` line (if
  it does not match, the content changed after the token was computed — recompute and re-apply).
  This early token is PROVISIONAL: R3, E, P and C change payload bytes, so after the last payload
  edit (after P and C) recompute the final content token over the final payload and re-apply it to
  every R2 document name and every reference before V (the E14 XFA PDF keeps its submitted
  filename) — a package delivered with the pre-edit token names content it
  no longer carries. The only other rename allowed is the **collision fallback**: a same-named file
  already exists in `REVISED/` (re-run or two source versions) → the NEW copy gets `_rev2`, `_rev3`,
  … in the base part, keeping the new version token trailing (e.g. `main_rev2-<token>.tex`),
  recorded in A3 as `rename applied = yes`; leave the existing copy's name as it is. If (and only
  if) a revised path differs from the original basename (the token, the fallback, or a legacy
  package that already carries an incremented token), run the rename sweep: script-enumerate every
  reference to the **original (pre-rename) basename** (LaTeX
  `\input/\include/\includegraphics/\addbibresource/\bibliography`, build files, scripts) and
  repoint it to the new name; record each in A5. In the pure-collision case the original name still
  exists in `REVISED/` and keeps its references — nothing to repoint; the sweep then just verifies
  and records zero repoints. LaTeX compile check (pdflatex + bibtex/biber or the project's Makefile)
  if a toolchain exists; otherwise syntax/label sanity check, stated explicitly. Legacy `.doc` →
  convert to `.docx` inside REVISED/ (same basename, new extension; `_rev2` on collision), note the
  conversion and flag it for user confirmation in the final report — do not block the run on it.
  Findings whose text lives in a read-only file (any PNG, and any PDF that is not a fillable dynamic
  XFA form under E14) cannot be edited in this workflow: mark them `manual-required` in the ledger —
  UNLESS the finding is an M25–M29 rewrite-parity finding whose EDITABLE counterpart (caption, main
  text, SI legend) can be aligned instead (E11), or an M30 finding whose written side carries the
  wrong value (E12); the read-only file then gets a regeneration/author-decision step in
  MANUAL_STEPS.md, not the finding. A fillable XFA PDF is edited only under E14.
- **R3 — Edit plan (A4)**, sequenced: (i) Critical factual/ethical/completeness → (ii) consistency
  propagation → (iii) logic/clarity/repetition → (iv) grammar/terminology → (v) formatting. If you
  cannot quote the before-text exactly (or, for a pure insertion, quote its anchor), return to R1 —
  you have not located the finding.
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
  `./guided_review/round2/new_sweeps.md` that the user has validated (that file is a proposal list
  until then)`) · V4 checksum re-verification (artifact `WORK/checksums_after.txt`) · V5 final
  outputs.

Artifacts A1–A9 column specifications and status vocabularies: `references/ledger.md`.

## Final outputs (write incrementally throughout)

- `REVISED/CHANGELOG.md` — for every finding ID: document, exact before → after text, status.
  Generated from A1 + A7.
- `REVISED/MANUAL_STEPS.md` — for every manual-required finding: which file, which
  section/paragraph/field, what to check, exact tool steps (e.g., verifying a citation field in Word
  via the Zotero plugin; applying a proposed Zotero library correction with item key, field, current
  value and proposed value), and follow-ups (e.g., regenerate a figure from code/ and update every
  dependent number). Low-priority items are corrections already applied in `REVISED/` that the
  authors must re-verify: list them under `## Low-priority re-verification (corrected in text)` as
  detail, but EVERY manual item also gets one row in the classified TODO table
  (`TODO item ID | importance | author action | description`; importance critical/major/minor;
  author action exactly `CONFIRM/REJECT correction made by LLMs`,
  `MANUALLY DO/DO_NOT correct with LLMs-recommended corrections provided`, or
  `MANUALLY DO/DO_NOT correct without any LLMs-recommended corrections`; use `T-001`, `T-002`, ...
  and keep the legacy `priority=low` detail if useful). The orchestrator writes `MANUAL_TODO.csv`
  from that table (four columns, same values); a prose-only item is not classified. THE TABLE GOES
  IN THE RUN'S MANUAL-LIST FILE, ONCE: `README-AUTHOR-TO-COMPLETE.md` by default (the run's `readme`
  hand-off policy), and under the `document` or `off` policy the manual list is `MANUAL_STEPS.md`
  and the table lives THERE. The two files share ONE id space (`T-001`, `T-002`, ... are unique
  across both), so never copy the table into the other file and never reuse an id -- a repeated id
  fails the stage as a duplicate TODO item. Under the `document` hand-off policy a high-priority
  item is a `[AUTHOR_TO_COMPLETE: ...]` placeholder; under `readme`/`off` it is a high-importance
  TODO row in that manual-list file, never a marker in a document (hard rule 2). Grammar,
  punctuation and style edits are not manual items and are never listed.
  **E-MAIL ADDRESSES ARE NOT INFERABLE TYPOS:** an address is a contact fact, not an inferred
  domain; never infer a domain from an affiliation or a name; change an address only to one the
  input corpus already carries verbatim or to one a recorded web-search result verifies
  (`work/EMAIL_VERIFICATION.json` with query, source URL, checked date and verbatim quote),
  otherwise leave it byte-identical and add a high-priority author query. Never delete a real
  address (a reserved/example placeholder may be removed). **OPAQUE IDENTIFIERS ARE FACTS TOO:** a
  DOI, accession, ORCID, UUID/UID, git commit, funding/grant number, registry/protocol/version ID or
  domain-specific identifier may change only to a value the input corpus carries verbatim or an
  independent record (web search, public registry, Crossref/DataCite/ORCID, repository page)
  verifies in `work/FACT_VERIFICATION.json` (kind, before, after, query, real source URL, checked
  date, verbatim quote containing the value); otherwise leave it byte-identical and add a
  high-priority manual TODO with `suggested: <value> (unverified)`, the location, current value and
  exact check.
- `REVISED/work/REREAD_<finding-id>.md` — one short note per finding marked fixed or
  fixed-with-caveat (for example `REREAD_F-003.md`), naming the finding id and recording the
  whole-paragraph re-read of the edited sentence's containing paragraph and its neighbouring
  paragraph; a sentence-local edit can leave a contradiction behind.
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
   within the relaxed caps or listed in the active manual list (`MANUAL_STEPS.md`, or
   `README-AUTHOR-TO-COMPLETE.md` under the readme hand-off mode) with the reason, and the
   legend/cover-letter rows (M18/M19) are recorded (compressed only where a cap or the user's
   preference allows it without losing content).
7. Every M25–M29 finding has either a corpus-wide aligned edit (with the M26 re-run proving no
   deviating occurrence survives) or a recorded `unable —`/manual reason; every M30 finding has the
   written side aligned to the authoritative producer (or a code fix under rule C with its rerun
   note, or a recorded manual reason with the exact file/value); every J5 finding has a
   `WORK/RESTRUCTURE_<id>.md` artifact or a written manual reordering step. A parity/convention
   finding carried as `manual-required` while an editable occurrence still exists is a failed
   resolution.
