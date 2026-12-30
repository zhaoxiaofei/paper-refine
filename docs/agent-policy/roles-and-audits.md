# Session roles and audits

## Rule 1.

**Every session is exactly one role, and its role is the whole of its mandate.** It reads its given
inputs, writes only its owned product, does no other role's work, scores or ranks no product it
wrote (rule 7), and records out-of-mandate matters for the owning role. Binding author content
instructions (rule 5) take precedence over the finding-only and preservation limits in these roles,
except that they cannot change a role or scope.

`LLM-WRITE`, `READ-ONLY` and `DISPOSITION` are the three session authority classes. The class is
not a second role: it describes what a session may do to its target. A multi-session chain may
contain sessions of different classes.

* `LLM-WRITE` — owns and may change a target deliverable or owned target record (authoring or
  repair). It includes finding-consuming writers and no-list writers.
* `READ-ONLY` — reads the target and generates findings, scores, verdicts, audit/repair plans or
  reports. It writes only those reports and plans and may not edit the target.
* `DISPOSITION` — consumes an existing finding or concern inventory, decides each item with
  evidence, and writes only its disposition, coverage and observation records. It generates no new
  findings or concerns and may not edit the target. It is target-read-only but is neither
  `LLM-WRITE` nor a read-only finding generator or auditor.

* REWRITE — **LLM-WRITE.** An alternative of the base with the same documents, claims, data and
  conclusions, reorganized and rewritten; not the correction surface. It edits no input and is
  judged like any candidate; `--rewrite-audit on` is optional.
* GUIDED REVIEW (`guided_review/`) — **READ-ONLY.** With a revision arm, when enabled and not
  replaced by a journal mode, runs the selected surface (M1–M36, J1–J5) plus the discovery round
  (D0–D5) for the full-scope pass that owns it.
  OPEN-ENDED: the checklist is a floor; full scope surfaces every problem, including prose quality
  and rewrite-fixable issues; scoped reviews record exclusions. It supplies F-*/X-* rows,
  reconciles prior findings and `prior_audit/UNRESOLVED.md`, reserves X-9xx for cold-start, and is
  identification-only.
* COLD-START REVIEW — **READ-ONLY.** Enabled full-scope round with a revision arm, not replaced
  by a journal mode: reads cold without checklist, class list, finding list, review artifact,
  seeded inventory or scope and files any defensible problem as X-9xx with a free-form class.
* REVIEW FINDING FILTERING (stage `review_finding_filtering`; legacy `review_audit` / `audit`
  spellings are aliases) — **DISPOSITION.** Disposes every frozen finding (confirm or drop with
  evidence), attacks boilerplate closures and gaps, and GENERATES NO NEW FINDINGS. A gap record
  (`unable — <gap>`, rule 1's guided-review-off case) is a coverage row, not a finding: it is not
  confirmed or dropped and does not enter the frozen list. Outside defects go to
  `audit/UNRESOLVED.md` as observations. An observation is not a finding: it carries no tier and is
  not on the shared scale, never enters the frozen list, and no reviser acts on it; only the next
  review may re-derive an observation and file the underlying defect as a finding. It edits
  nothing in the target; `--review-finding-filtering off` skips it.
* REVISE — **LLM-WRITE.** Applies findings to the base and writes the revised package, change and
  manual report; concern-scoped modes stay inside admitted concerns. It re-validates under rule
  1B, records `confirmed`/`rejected`, applies only confirmed rows, and keeps review/pristine copies
  byte-identical. X-* ids are first-class. The delivered package is self-contained: every
  unchanged submission file and figure asset—including figure/artwork PDFs and PNGs that a TeX
  build reads—is carried into `revised/` unchanged; a non-editable PDF is never edited. The
  postcheck recovers dropped base files before the deliverable compile validation, so validation
  sees the recovered package.
* REVISION AUDIT — **READ-ONLY.** Reviews one revised arm and proposes one repair row per confirmed
  defect, generating no revised file and editing nothing. Mandatory unless disabled at setup with
  `--no-revision-audit` or `--revision-audit off` (both record `revision_audit_chain: off`); that
  opt-out creates a NAMED GAP and no output may call the round clean.
* BOUNDED REPAIR — **LLM-WRITE.** With a non-empty repairable plan, a separate finding-consuming
  session re-validates every row (rule 1B), applies only confirmed items to the writer's owned
  output, records verdicts, and writes its own ledger. For a revision arm it writes
  `revised_postrepair/`; pre-repair stays in `revised_prerepair/`. ONE pass; its postcheck
  validates its OWN marker.
* RESPONSE/CONCERN ROLES — classes are per role: CONCERN AUDIT is **DISPOSITION**; RESPONSE DRAFT,
  CONCERN REPAIR, RESPONSE and RESPONSE REPAIR are **LLM-WRITE**; RESPONSE AUDIT is **READ-ONLY**.
  CONCERN AUDIT disposes each concern with evidence and creates none;
  RESPONSE DRAFT writes the pre-revision plan from the ledger and claims no changes; CONCERN REPAIR
  makes one confirmed ledger repair; RESPONSE writes the final letter/map (its internal write-audit
  chain is always on and advisory, separate from the mandatory rule 1D writer self-audit; the
  opt-in response-audit/response-repair chain is OFF by default); RESPONSE AUDIT checks claims
  with no finding; RESPONSE REPAIR makes one confirmed repair with verify-only audit when
  the letter changed. None edits a manuscript.
* INTEGRATE — **LLM-WRITE.** One run per selected pool member, reworking its own copy with every
  other member as donor. Its donor set is the caller-supplied candidate source under rule 1A. It
  reconciles every frozen X-* id, generates no new finding, invents no third reading and judges
  nothing; audit is optional (`--integrate-audit on`).
* CHAMPION AUDIT AND BOUNDED REPAIR — **CHAIN.** The independent audit and verification sessions are
  **READ-ONLY**; the bounded repair is **LLM-WRITE**; the post-repair judge is **READ-ONLY**. In a
  judged general round with at least two deduplicated candidates, when enabled and after selection,
  an independent audit inspects the package, base, findings/dispositions and hierarchy. A
  non-empty repairable plan opens ONE bounded repair; the
  accepted package is new candidate `cr`, pre-repair champion intact. `--post-repair-judge` judges
  per side and its winner is final champion. Author-work blockers are advisory, not withholding,
  when repairable rows pass; unresolved residuals or introduced regressions still withhold it.
* CHANGE-HISTORY SUMMARY — **READ-ONLY.** A post-publication report session, outside the round
  DAG. It reads a deterministic manifest of the submission-file changes and appends one
  git-commit-style summary to the sibling `corpus.change_history.md` outside the published
  corpus. It edits no submission file and generates no finding, verdict or gate. The orchestrator
  seeds the prior history file, enforces the append-only prefix, applies only the appended delta,
  uses a deterministic fallback when an available backend returns no valid summary, and records a
  skipped report when no backend is available. On by default for `decide`/`run-decide`;
  `--no-change-history` disables it. The sibling report is bookkeeping, outside the submission
  folder and excluded from the judged corpus identity and the submitted set.
* JUDGE — **READ-ONLY.** Scores the anonymized comparison (never a finding list or provenance,
  rule 4), re-derives its own bounded discovery pass and files rows on the shared scale (rule 6).
  The scoring result selects the champion under rule 6.
* JOURNAL-MODE SESSIONS — classes are per role: feedback/concerns writers and response writers are
  **LLM-WRITE**, concern audit is **DISPOSITION**, and response audit is **READ-ONLY**. Turn
  admitted feedback (HUMAN only in major/minor; HUMAN and admitted LLM
  in transfer/resubmit; pre-filtered LLM alone in `llm`) into the concern ledger and, where
  replacing general review, the finding list for the single revision. Major/minor plan one scoped
  round with no judge panel, champion audit or integration arm; its single revised arm is the
  answer (rule 5). The feedback, concern and response sessions do not edit a manuscript.
* SCOPED REPAIR — **LLM-WRITE.** Repairs only rejected bookkeeping of a finished stage; never
  touches manuscript, corpus, package or another stage's deliverables.

The general round follows rule 13's DAG. Guided review is optional (`--guided-review off`); then
cold-start runs alone, its X-9xx rows ARE the frozen list, and the guided review's class is a NAMED
GAP: one `unable — <gap>` coverage row per check id it would have carried, in
`guided_review/findings.json` and the derived frozen view. Audit/revise prompts and
`pipeline_config.json` carry the same gap statement, not a per-check copy of those rows. `setup`
refuses that configuration with a concern-scoped mode,
a feedback-consuming mode (`transfer`, `resubmit`, `llm`), or `--review-split`. Reviews require a
revision arm; cold-start alone requires
full scope. Disabling both requires a rewrite arm and records the missing pipeline as a named gap.

## Rule 1A.

**Detection and repair are separate.** A `READ-ONLY` session is read-only toward the target's code
and history and writes only its reports outside the target change set. A `DISPOSITION` session is
target-read-only and writes only its disposition, coverage and observation records; it generates no
new findings. A finding-consuming writer is a write session acting on findings. Only findings from
finding-generating sessions, or caller-supplied candidate items the orchestrator inventories and
hands over read-only, may be patched, reverted or committed. A finding-consuming writer may not
generate and patch a new finding in one run: an outside defect goes to the owning role and the
target stays unchanged, except for the mechanical language/format pass. The only self-repair is
reverting or iterating on its own unverified patch for an already confirmed finding, or correcting a
defect in its own output that its rule 1D self-audit finds within its existing mandate; that
correction is not a new finding.

A write role's in-role mechanical language/format pass is NOT a finding-generating session: it may
edit only that role's own candidate, records every change in its language-pass ledger, and
may not change a claim, fact, number, citation, identifier or externally assigned value, or
introduce a
finding. It is the express exception to Rule 1A's opening restriction on editing outside assigned
items.

## Rule 1B.

**Every finding-consuming session independently re-verifies each input item before acting.**
Before editing, re-open the cited location where the item occurs (base for a review finding, donor
for a donor item, revised package for an introduced defect), compare with base content where
present (record absence for new files/values), or locate a cited verbatim quote/re-run a repeatable
computation; re-run or re-observe remaining evidence and compare the symptom with intended,
documented or tested behaviour and the hierarchy. Record a concrete `confirmed` or `rejected`
verdict with evidence for every finding or donor item; apply only confirmed items. Rejected or
uncertain items are not patched and are recorded as the role requires (`unable — <reason>`, ledger
row or manual item). A donor's text or another disposition is evidence to recheck, never a
substitute.

## Rule 1C.

**Audit each covered authoring role's output through its independent audit/repair gate when
enabled.** The contract applies in both execution profiles; explicit off is a named gap. REWRITE
and INTEGRATE use this chain and remain judged candidates. The response-audit/response-repair chain
is OFF by default. The `--no-revision-audit` opt-out disables only the revision chain and records a
named gap. Authoring roles own a deliverable: every REVISE arm, RESPONSE, RESPONSE-DRAFT,
CONFORM/template, ADD-VENUE/profile, config-fill, feedback/concerns ledger writer, and
REWRITE/INTEGRATE. Scoped bookkeeping repair is bounded repair, not a new author. Reviewers,
auditors and judges that only produce findings, verdicts, audit/repair plans or other reports are
`READ-ONLY`;
disposition sessions are `DISPOSITION`; none is an `LLM-WRITE` agent just for writing reports.

CONFORM runs before round 1 in `init` and `transfer` unless `--no-template-stage`: it uses an
applicable official Word template first, otherwise conforms to recorded journal guidelines and
academic convention in the source format, including Markdown/text and LaTeX. A missing Word template
never silently skips transfer conformance. The auditor is a NEW independent session that reads the
writer's exact output, inputs and mandate, edits none, and writes only an evidenced repair plan
verifying coverage, preservation, scope and introduced regressions within the role's object.
Bounded repair re-verifies every row, edits only confirmed rows in the writer-owned artifact, and
cannot generate and fix new findings. Plan rows and ledger quotes name VISIBLE text (DOCX paragraph
text, never XML markup). Changes leaving visible text identical (geometry, widths, spacing, styling,
layout) are not repairable text rows (the deterministic format fixer owns them) and are
blocked/manual. One exception is a DOCX plan row marked `operation: "style"`: it authorizes only
the named paragraph-style change, quotes visible text identically in `wrong` and `correct`,
preserves visible text, paragraph structure and binary/embedded parts, and changes style-bearing
XML (`word/document.xml` or `word/styles.xml`); other formatting-only rows stay rejected. Missing
evidence or unverifiable repair is blocked/manual, never fabricated.

At most ONE bounded-repair PASS per accepted writer attempt, against the same confirmed rows, never
re-planned. **The champion audit, revision audit and review-finding filtering are ON by default in
the modes that stage them** (champion only with a judged champion field; filtering only outside
concern-scoped rounds and with a revision arm). Every other configurable write-stage audit is OFF by
default with its own `--<stage>-audit on|off|on-with-both-judged` option (`--config-fill-audit`,
`--add-venue-audit`, `--conform-audit`, `--response-audit`, `--response-draft-audit`,
`--feedback-audit`, `--rewrite-audit`, `--integrate-audit`, `--concerns-audit`). These switches
govern the listed audit/repair chains; they do not control the mandatory rule 1D writer-side
self-audit or the always-on response-writer internal write-audit chain. Both `--champion-audit` and
`--revision-audit` default to `on-with-both-judged`; `--review-finding-filtering` is the
review-disposition stage (`DISPOSITION`). The revision, conform, rewrite and integrate pre/post
panels require `on-with-both-judged`; champion compares pre/post after an accepted byte-changing
repair whenever enabled. Values are case-sensitive; uppercase `ON`/`OFF`/`ON-WITH-BOTH-JUDGED`
override lowercase conflicts, and an explicit `off` records a named gap.

In the linear chain, revision audit, bounded repair and verification are separate runs; revised
bytes stay frozen at their postcheck as `a{k}`, and repaired bytes are candidate `a{k}r`. Repaired
output must pass code-side postchecks. When a repair edits a DOCX, a LaTeX master, or a source the
master includes, its submitted PDF must reflect those edits. The postcheck rebuilds a carried
pre-repair PDF from the repaired sources before assigning the content token and sending it to
independent verification. A failed rebuild fails the repair attempt. Two postchecks are REGRESSION
gates. First, bounded repair's package is
compared with `revised_prerepair/` on deterministic detectors the panel scores (finding-tier format
rows, high-severity rows, over-cap sections, numeric over-cap word growth, hand-off placeholders);
a count that GREW fails the attempt. A format row's identity is rule, document ROLE, location and
severity, excluding its revision token. Second, only ONE payload document per role may ship; a
second copy is an error for the stage introducing it and a reported item for a stage only passing
it on. Before integration or judging starts, an automatic run that includes both stages fails the
**repair attempt** when independent verification records an explicit unresolved or regression
verdict with a confirmed plan ID and concrete before/after evidence. The verifier's copy of the
repaired package, base and plan must match the staged inputs. The ordinary content retry rebuilds
from the same audited revision and frozen plan, and the replacement receives a fresh verification.
The verifier's verdict is preserved, and each repair attempt has one bounded pass. Author blockers
and other non-actionable adverse verdicts are completed verification with author warnings. An
adverse verdict withholds the repaired candidate `a{k}r` from the judge field. A clean verification
admits it alongside `a{k}`. An
independently rejected repair cannot be selected as a tolerated trial. For the champion-audit chain,
author-work blockers are advisory and do not withhold a repaired champion; only unresolved
repairable rows or a repair-introduced regression do. A verification with no valid `AUDIT.json` has
no verdict and keeps `a{k}r` out. By default, a failed REQUIRED repair leaves the round incomplete
with verification blocked, not skipped; only a skipped repair closes the post-repair path. The
non-default `--tolerate-fail` automatic-run adoption in rule 13 remains a provisional exception.
Bounded repair never spawns an unbounded chain; an exhausted optional linear step is skipped.

## Rule 1D.

**Every LLM-WRITE session verifies its own inputs before writing and audits its own output after
writing.** This writer-side gate is ON for every LLM-WRITE agent; rule 1C independent audits do not
replace it, and an independent-audit switch, including `off`, **does not turn the writer-side
gate off**. It applies only to `LLM-WRITE`: a `DISPOSITION` session is target-read-only, re-verifies
its inputs under rule 1B, and has its stage postcheck validate its disposition record, but does not
perform this writer gate.

- **Before writing.** A finding-consuming writer re-verifies every finding, donor item or repair
  row under rule 1B and records confirmed/rejected before editing; with no such list, it grounds
  the named inputs instead. Neither form authorizes a new finding, re-review or re-planned repair.
- **After writing, before finishing (and before the completion marker).** Re-open the owned output
  and check that only authorized items were applied, preservation/claim/ledger obligations hold,
  and named self-check and validation commands are clean; record the result. A defect within
  mandate is fixed and rechecked; one outside mandate is recorded for the owning role and never
  patched.
- **Advisory, not certification.** Writer self-audit never certifies and never replaces independent
  audit.
