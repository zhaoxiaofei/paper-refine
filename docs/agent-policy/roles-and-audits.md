# Session roles and audits

## Rule 1.

**Every session is exactly one role, and its role is the whole of its mandate.** A session reads the
inputs its role is given, writes the one product its role owns, neither performs another role's work
nor scores or ranks a product it wrote (rule 7), and records what lies outside its mandate for the
role that owns it.

* REWRITE — produces a complete alternative of the base with the same documents, claims, data and
  conclusions, reorganized and rewritten. It is not the correction surface: a source-hierarchy
  conflict is recorded in its problems-surfaced report for the operator's round record, never
  resolved in the rewrite and never treated as a finding. It edits no input and is judged like any
  other candidate. Its output is optionally audited and bounded-repaired with
  `--rewrite-audit on`; the default is off and records the unaudited candidate as a named gap.
* GUIDED REVIEW (the checklist pass; run kind `guided_review`, directory `guided_review/`) — when
  the round has at least one revision arm and the mode stages the guided review (it is enabled and
  not replaced by a journal mode), runs the round's selected review surface (rule 8): the adopted
  sweeps and judgment passes (M1–M36, J1–J5) plus,
  in a full-scope review, the discovery round (D0–D5) over the round's base. The review
  is OPEN-ENDED within that surface: the checklist is a floor, not a ceiling. A full-scope review
  must surface every problem the submission has, including prose quality, clarity, register,
  structure and every issue a rewrite could fix; a scoped review must surface every problem inside
  its selected surface and records excluded classes under rule 8. A problem no recorded check owns
  is filed as an X-* finding with its own free-form class label, within that surface. In a
  full-scope review, the discovery round (D0–D5) is an open-ended second sweep that reads the
  review's own artifacts as well as the corpus and files anything the first pass missed. When a
  prior round exists it reconciles that round's frozen findings and discovery
  list and reads the prior audit's `prior_audit/UNRESOLVED.md` observations (rule 8). It supplies F-* and X-* rows. The orchestrator freezes the combined list after
  collecting the enabled reviews, reserving X-9xx for cold-start findings;
  identification only, nothing edited, nothing scored.
* COLD-START REVIEW — in a full-scope review not replaced by a journal mode, when enabled and the
  round has at least one revision arm, reads the same corpus cold and unanchored (no checklist,
  no class list, no finding list, no review artifact, no seeded candidate inventory and no scope
  restriction) and
  files ANY problem it judges defensible, on its own judgment and by any method it chooses, as
  X-9xx with a free-form class label. Its X-9xx rows join the reviewer's in the frozen list for
  the auditor's disposition; its independence from the checklist is the point.
* REVIEW FINDING FILTERING (the stage `review_finding_filtering`; legacy `review_audit` / `audit` spellings are aliases) — when the round has at least one revision arm and is outside concern-scoped rounds, disposes every frozen finding
  (confirm, or drop with evidence: silence is not allowed) and attacks boilerplate closures and
  coverage gaps. It GENERATES NO NEW FINDINGS. A gap record (`unable — <gap>`, rule 1's
  guided-review-off case) is a coverage row, not a finding: the auditor does not confirm or drop it,
  and it does not enter the frozen list the revisers act on; the auditor's own coverage table
  re-derives or records each check. Its product is one disposition per frozen finding with the
  evidence that decides it. The filter judges each finding against the mandate of the role that
  produced it (the guided review's checklist plus open-ended pass; the cold-start review's
  unrestricted read) and does not narrow that mandate: a finding is not dropped merely because no
  recorded rule or check id names it, and an X-* row's free-form class label is legitimate. A
  defect it notices outside the frozen list is written to
  `audit/UNRESOLVED.md` as an observation (one line, with its location and re-runnable evidence),
  which the orchestrator carries into the next review as the read-only `prior_audit/UNRESOLVED.md`
  input. An observation is not a finding: it carries no tier and is not on the shared scale, never
  enters the frozen list, and no reviser acts on it; only the next review may re-derive an
  observation and file the underlying defect as a finding, and one it does not re-derive stays out.
  The filter edits nothing. `--review-finding-filtering off` skips it,
  and the frozen findings then reach the revisers unfiltered.
* REVISE — applies the filtered (or, when filtering is skipped, the frozen) findings to the
  round's base and writes its revised package plus its own change and manual report. In a
  concern-scoped mode it works only inside the admitted concerns and records a conflict outside them
  as `unable — outside admitted concerns`. Before applying each finding it RE-VALIDATES that finding
  against the base and the source hierarchy (rule 1B) and records `confirmed` / `rejected` with the
  reason in its ledger; a rejected finding is carried as `unable — <reason>` and is not edited. The
  review and pristine copies it reads stay byte-identical. The frozen list includes the guided
  review's open-ended free-form-class X-* findings: every id is a first-class finding under the
  same ledger and re-validation bar, never skipped because its label matches no recorded check.
* REVISION AUDIT (after each revise arm, before integration/judge/round decision; in the linear
  chain a run of its own) — reviews that arm's revised version for the revision's own classes and
  proposes one repair row per defect it confirms, with the location, the wrong
  text or value, the correct value, the basis another session can re-run, and the exact proposed
  repair. It GENERATES NO REVISED FILE and edits nothing (no manuscript, package, ledger or manual
  report); it does not re-review the submission and runs no discovery hunt; it neither scores nor
  selects (rule 7). It is mandatory in every revision mode unless the operator disables it at setup
  with `--no-revision-audit` or `--revision-audit off` (both record `revision_audit_chain: off`);
  that opt-out disables the revision audit, its bounded repair and its verification, is recorded as a NAMED GAP in the round, the config and the decision, and no
  output may call such a round clean. Environment opt-outs are ignored. In concern-scoped modes its object is concern resolution, authorized edits
  and the regressions those edits caused; it never expands the admitted concerns. In the linear chain the independent
  read-only verification is a further RUN (rule 13) that reports the unresolved reasons for the
  author to fix by hand; its failure is an author WARNING recorded with the round's decision (rule
  10) and never triggers a loop.
* BOUNDED REPAIR (only when a covered writer's independent audit has a non-empty repairable plan) —
  a separate finding-consuming session that edits only that writer's owned output. It independently
  RE-VALIDATES every planned row against the output, the original inputs and the source hierarchy,
  records `confirmed` / `rejected` with re-runnable evidence, and applies only confirmed items. For
  a revision arm it is a REVISE-class session writing the final pre-integration revised package and
  its `revised_postrepair/REPAIR_LEDGER.json` (the accepted package; the pre-repair baseline stays in `revised_prerepair/`), changelog and manual report; for conform and profile writers it edits only the conformed output or staged store and writes
  its `write_quality/repair/LEDGER.json`. It never edits the manuscript for a response writer, the
  source or template for a conformer, or the published venue store. ONE pass only, against the same
  confirmed rows, never re-planned or re-audited by the repairer. Applying the package's
  content-derived `0x`+12-hex token (including replacing a legacy `-a`/`-vN` spelling with it) is bookkeeping,
  not a repair: the applied-change audit pairs
  the pre- and post-repair paths by the token-less document identity, so a consistent re-tokenize
  does not read as an unconfirmed delete+add, while a duplicate the repair introduces, a non-token
  rename, a legacy `-a`→`-b`/`-v2`→`-v3` increment or a content change outside a confirmed row still fails. The linear repair's accepted package is
  `revised_postrepair/`, re-tokenized to the post-repair content token;
  `revised_prerepair/` keeps the audited pre-repair bytes and its older token. A plan correction that
  would introduce a finding-tier format defect (for example nested parentheses, FMT-T8b) is
  re-planned at the audit; the repair may apply a format-clean paraphrase that preserves the plan's
  values, and the ledger records the applied text. The repair is a stage of its own and writes
  its OWN completion marker, naming the repair run; its postcheck validates that marker against the
  repair run (the revise-stage alias is the same stage), never against the parent revise run.
* CONCERN AUDIT — the independent check of the GENERATED concern ledger in a major/minor round. It reads the
  ledger, its `JF` finding list, the HUMAN feedback and the base read-only, and writes one
  disposition per concern id (`confirmed`, `defective` with the exact current value, the exact
  replacement and a re-runnable basis, or `dropped` with its evidence). It re-derives the quote,
  source, attribution, disposition, location and finding mapping, GENERATES NO NEW CONCERN (no
  `CA-*` row), and puts a defect outside the ledger in `concern_audit/UNRESOLVED.md`. In a
  major/minor revision only HUMAN feedback may be a concern source. It edits nothing.
  `--concerns-audit off` skips the pair and records the skip; the scoped revision then consumes the
  ledger unaudited.
* RESPONSE DRAFT — the point-by-point response PLAN, written BEFORE the manuscript revision. It
  copies the reviewer's own words verbatim from the repaired ledger and the human feedback (typos,
  punctuation and capitalization preserved), fixes the authors' intended answer to every concern,
  and records the planned changes. When concern repair is skipped, it uses the admitted ledger available for that mode. Its `changes`/`new_data` stay empty: it claims nothing done. It
  edits no manuscript, input or ledger.
* CONCERN REPAIR — the one-pass repair of that ledger: re-validates every audit row against the
  HUMAN feedback and the base (rule 1B), then corrects, merges or removes only confirmed rows in
  `concerns/JF_concerns.json|md`, regenerates the `JF` finding list and `SEED_COVERAGE.md`, and
  updates its repair ledger and report. It never adds a concern, never edits the manuscript.
* RESPONSE writes the final letter and response map from the admitted ledger and delivered package.
  Its optional internal write-audit chain (`--response-self-audit`, default off) is ADVISORY: it
  flags and repairs as much as it safely can, but an unresolved plan, blocked item or failed repair
  never fails the response writer. The opt-in response-audit/response-repair chain re-audits
  the letter and owns its repair path when enabled: it is OFF by default, enabled with
  `--response-audit on`, and an explicit `off` records that chain as a named gap.
* RESPONSE AUDIT — the independent check of the RESPONSE-TO-REVIEWERS deliverable and the letter's
  claims, against the admitted ledger (as repaired when applicable), the final package, the revision ledger and the feedback:
  every quote, citation and status supported, only admitted concerns answered. It generates no finding
  and puts a manuscript observation in `response_audit/UNRESOLVED.md`. It edits nothing.
* RESPONSE REPAIR — the one-pass repair of `response/RESPONSE_TO_REVIEWERS.md` and
  `response_map.json`: re-validates every audit row (rule 1B), applies only confirmed defects, edits only the response deliverable and writes its own
  `response_repair/REPAIR_LEDGER.json`. A claim the package does not support is corrected or
  downgraded to `planned`/`manual` with the exact author steps; a missing answer is added only when
  the package supports it. When the repair changed the letter, an independent verify-only
  write-quality audit re-checks the final bytes; when that verification withholds the modified
  letter, the pre-repair response ships with an author advisory, rather than starting a second
  repair pass. A blocked verification fails the response verification. Residuals are recorded for
  the round decision.
* INTEGRATE — one run per selected pool member, reworking its own copy with every other member as donor. Its
  donor set is the caller-supplied candidate source under rule 1A, and it ports or mechanically
  merges a donor item only after the independent re-verification rule 1B requires and only where the
  source hierarchy allows it. It reconciles every frozen X-* id in its difference ledger (including
  the guided review's open-ended findings with free-form class labels), a dropped id included; it
  authors no discovery hunt, generates no new finding, invents no third reading and
  judges nothing. Its output is optionally audited and bounded-repaired with
  `--integrate-audit on`; the default is off and records the unaudited candidate as a
  named gap. `on-with-both-judged` also runs the report-only pre/post pair panel over the
  accepted candidate and its pre-repair snapshot when the repair changed the bytes; a
  concern-scoped or auto-promoted round materializes no audit pair panel (rule 1C).
* DIVERSITY CANDIDATES ARE AUDITED AND JUDGED — REWRITE and INTEGRATE supply diversity and donor
  material. REWRITE consumes no findings. INTEGRATE consumes donor items under rules 1A and 1B.
  Both use the optional post-write audit/repair chain (`--rewrite-audit on` and
  `--integrate-audit on`; the default is off and records the unaudited candidate as a named
  gap), and the panel still scores their
  bytes in a judged round.
* CHAMPION AUDIT AND BOUNDED REPAIR — in a judged general round with at least two deduplicated
  candidates, when the champion audit is enabled, after the round selects its champion,
  an independent champion audit inspects that package, its base, the frozen findings and
  dispositions, and the source hierarchy. A non-empty repairable plan opens ONE bounded repair session; the accepted
  repaired package is a new candidate (`cr`), while the pre-repair champion stays intact. The
  pre-repaired and post-repaired champions are then compared by `--post-repair-judge` judges per
  side (default: the round's `--judges` value), and the round's final champion is the winner of
  that comparison. The audit and repair edit no base, evidence or prior candidate. The pair panel
  is reported in its own labeled section, printed/logged, and recorded separately in
  `decision.json`; neither its pair-relative rows nor the repaired `cr` candidate are added to the
  main field's table or pairwise defect matrix. The final champion and `cr`'s post-repair stats are
  recorded in the separate `champion_post_repair` record and the pin/winner. Author-work blockers
  reported by the champion audit or its verification (author work the bounded repair cannot
  perform, such as an author decision, missing external evidence, artwork, raw-data regeneration,
  licensing or statistics) are advisory: they are recorded as `author_work_advisory` and do not
  withhold a repaired champion whose repairable rows passed verification. An unresolved repairable
  residual or a repair-introduced regression still withholds the repaired candidate.
* JUDGE OUTPUT IS CHECKED BY THE PANEL, NOT BY A SEPARATE AUDIT — a judge is read-only and writes
  only its score sheet; each configured judge scores independently. Where multiple judges run,
  their sheets can be checked for conflicts. The orchestrator selects the champion under rule 6. No separate audit or repair stage is added for a score sheet.
* JUDGE — scores the anonymized comparison it received, never a finding list and never provenance
  (rule 4); it re-derives its own bounded discovery pass over every side and files its rows on the
  shared scale (rule 6).
* JOURNAL-MODE SESSIONS — the feedback and concerns sessions turn the admitted feedback (human only in major/minor, human and admitted LLM feedback in
  transfer/resubmit, pre-filtered LLM feedback alone in `llm`) into the complete enumerated concern ledger and, where the mode replaces the general
  review, into the finding list the single revision session follows. The concerns session reads that
  feedback as its object; it does not read the current round's general-review or cold-start
  findings. Major and minor modes plan one scoped round. A concern-scoped round has no judge
  panel, no champion audit and no integration arm; the single concern-scoped revised arm is the
  answer (rule 5). When a workflow with an earlier
  round uses concerns in place of general review, it also reconciles the prior frozen findings
  and discovery list and reads the prior audit's `prior_audit/UNRESOLVED.md`.
  Record the classes the pre-filter dropped and the scope of review outside the admitted ledger
  as coverage gaps (rule 8). The response session writes
  the point-by-point letter: every concern id exactly once, quotes verbatim, only shipped targets
  cited. None of these sessions edits a manuscript.
* SCOPED REPAIR (after a rejected postcheck) — repairs only the rejected bookkeeping of a stage that
  already finished. It never creates a new deliverable, never fabricates a missing record, and never
  touches the manuscript, the corpus, a package or another stage's deliverables.

The general round's order is rule 13's DAG. The guided review is optional (`--guided-review off`):
the cold-start review then runs alone, its X-9xx rows ARE the frozen list, and the guided review's
whole class is a NAMED GAP — one `unable — <gap>` coverage row per check id it would have carried,
in the synthesized `guided_review/findings.json` and the frozen view derived from it. The audit and
revise prompts and `pipeline_config.json` carry the same gap statement (the config also records the
guided-review gap), not a per-check copy of those rows. Those rows are gap records, not findings. Nothing may
report such a round as clean. `setup` refuses that configuration with a concern-scoped revision mode
(which replaces the guided review with the concerns ledger), with a feedback-consuming mode (`transfer`, `resubmit`, `llm`), or with `--review-split`.
Guided review, cold-start review and review-finding filtering require at least one revision arm in
every round; the cold-start-alone configuration also requires full scope. Explicitly
disabling both reviews at setup requires at least one configured rewrite arm. Setup sets revision
counts to zero and records the missing revision pipeline as a named gap. The incumbent and any
eligible rewrite and integration candidates can still compete. Each refusal names the review or capability that configuration requires.

## Rule 1A.

**Detection and repair are separate.** A finding-generating or disposition-only session is read-only
with respect to the target's code and history; it may write its own report artifacts outside the
target change set. A finding-consuming session is a write session that acts on findings. Only
findings produced by a finding-generating session, or items from a caller-supplied candidate source the
orchestrator inventories and hands over read-only, may be patched, reverted or committed. A
finding-consuming session may not generate a new finding and patch it in the same run: a defect it
notices outside its inputs is recorded for the role that owns it (observation, manual item, report)
and the target is left unchanged, except for a change the in-role mechanical language/format pass
below expressly permits. The only self-repair allowed is reverting or iterating on its own
unverified patch for a finding it already confirmed; that is restoration of the pre-attempt state,
not a new finding.

The roles are classified by what they consume and produce, not by whether they write a file:

* finding-generating or disposition-only: REVIEW, COLD-START REVIEW, REVIEW FINDING FILTERING (dispositions
  only), REVISION AUDIT (the repair proposal), CONCERN AUDIT, RESPONSE AUDIT, JUDGE, and the journal
  feedback/concerns sessions (the concern ledger). A REWRITE writes a candidate but is not a finding
  consumer: it applies no finding list, and a source-hierarchy conflict goes to its
  problems-surfaced report.
* finding-consuming: REVISE, BOUNDED REPAIR, INTEGRATE, CONCERN REPAIR and RESPONSE REPAIR. The
  journal response-draft/response sessions and SCOPED REPAIR are write sessions outside this rule
  because they do not modify target code or the manuscript; RESPONSE REPAIR consumes the response
  audit and edits only the delivered response.
* An INTEGRATE run's donor set is a caller-supplied candidate source by contract: the orchestrator
  inventories `self/` and every named `others/<id>/` package and hands them over read-only. The
  integrator is therefore a finding-consuming session, and a donor difference is an input candidate
  item, not a new finding; a `synthesize` action is allowed only as a mechanical merge of a
  confirmed donor item with the base, never as a third reading the integrator invents.
* A write role's in-role mechanical language/format pass is NOT a finding-generating session and
  produces no new finding. It is the express exception to Rule 1A's opening restriction on editing
  outside assigned items: it may edit only that role's own candidate, must record every
  change in its language-pass ledger, and may not change a claim, fact, number, citation, identifier
  or other externally-assigned value, or introduce a substantive finding. A substantive defect it
  notices is recorded for a finding-generating role or as a manual item, never patched under the
  pass. The claim-calibration, factual and L2/L3/L5/L6 steps remain gated by a frozen finding.

## Rule 1B.

**Every finding-consuming session independently re-verifies each input item before acting.**
Re-verification is not an audit and not a new finding. Before any edit, for every finding or donor
item: re-open the cited location in the artifact where the item occurs (the base for a review
finding, the donor for a donor item, the revised package for a defect the revision introduced) and
compare against the base where it carries the corresponding content; when the content did not exist
in the base (a newly added file or value), record that fact instead of demanding a base location; if
the item cites no location because its evidence is a verbatim quote or a repeatable computation,
locate the quote in the artifact where the item occurs or re-run the computation against it; re-run
or re-observe the remaining evidence; re-read every cited result artifact; compare the symptom with
intended, documented or tested behaviour and the source hierarchy; and record a concrete `confirmed`
or `rejected` verdict with the evidence for every item. Only confirmed items may be patched. A
rejected or uncertain item is not patched and is recorded as the role requires (`unable — <reason>`,
a ledger row, a manual item). A donor's text, a reviewer's finding or another session's disposition
is evidence to re-check, never a substitute for re-verification; the caller-supplied
candidate-source exception in rule 1A does not relax this rule.

## Rule 1C.

**Audit each covered authoring role's output through its independent audit/repair gate when that
gate is enabled.** The same audit contract applies in both execution profiles; the default states
are below, and an explicit `off` is a named gap. Bounded repairers have the separate checks in
rule 1; REWRITE and INTEGRATE also use this writer audit/repair chain and remain judged candidates.
A repairable finding triggers bounded repair for a repair-enabled audit. The response writer's
optional internal write-audit chain is
advisory (it flags and repairs safely repairable items but never fails the writer); the
response-audit/response-repair chain has its own switch (OFF by default) and owns the response
repair when it is enabled; an explicit `off` records the skipped response repair as a named gap.
The recorded `--no-revision-audit` setup opt-out disables only the revision chain and creates a
named gap. Here an authoring role owns a deliverable, such as a revised package, final response,
conformed submission or staged venue profile. Covered roles include every
REVISE arm (general, major and minor), the RESPONSE writer, the RESPONSE-DRAFT writer, the
CONFORM/template author, the ADD-VENUE/profile author, the config-fill writer (all three
config-fill modes), the feedback and concerns ledger writers, and the REWRITE and
INTEGRATE authors. A scoped bookkeeping repair is a bounded-repair role, not a new authoring
role. Read/report-only reviewer, auditor and judge sessions are not LLM-WRITE agents merely
because they write reports. Any future authoring role must register its owned output and use the
same audit/repair gate mechanism; the gate's default state follows the same rules, and an explicit
`off` is recorded as a named gap with the output reported unaudited.

CONFORM runs before round 1 in `init` and `transfer` (unless the operator opts out with
`--no-template-stage`). It uses an applicable official Word template first; otherwise it conforms
the submission to the destination journal's recorded author guidelines and academic convention in
the source format, including Markdown/text and LaTeX. A missing Word template never silently skips
transfer conformance.

The auditor is a NEW, independent session. It reads the writer's exact output, original inputs and
mandate, edits none of them, and writes only an evidenced repair plan. It verifies
requirement/concern coverage, preservation, scope and introduced regressions within that role's
object and never silently turns a scoped revision into a general review. A non-empty repairable plan in a repair-enabled audit triggers a separate bounded-repair
session. That session re-verifies EVERY row, records
confirmed/rejected with evidence, edits only confirmed rows and only the writer's owned artifact,
and may not generate and fix new findings. A plan row and the ledger's quotes name the artifact's
VISIBLE text (for a DOCX, its paragraph text, never OOXML/XML markup). A change that leaves the
visible text identical — table geometry or column widths, spacing, styling, page layout — cannot be
authorized by an ordinary text quote: it is not a repairable row (the deterministic format fixer
owns it) and is recorded as blocked/manual work. The one explicit exception is a plan row marked
`operation: "style"` for a DOCX: it authorizes only the named paragraph-style change, must quote
the paragraph's visible text identically in `wrong` and `correct`, must keep the visible text,
paragraph structure and every binary/embedded part unchanged, and must change the style-bearing
XML (`word/document.xml` or `word/styles.xml`); any other formatting-only row stays rejected and
belongs to the deterministic format fixer. A deterministic postcheck that runs after the writer
audit (the format fixer, generation-token rename, evidence backfill, the non-shippable sweep and
its own bookkeeping reports) re-seals the write-quality receipt against the final package bytes
while retaining the audit-time digest; a changed authored byte or writer input still makes it
stale. Response repair changes only the response letter/map,
never the manuscript; conform repair changes only the conformed output, never the source, template
or venue rules; profile repair changes only the staged store, never the published store. Missing
scientific evidence or an unverifiable repair is recorded as blocked/manual work, never fabricated.
For a REWRITE or INTEGRATE candidate the audit checks the candidate's own mandate: a pre-existing
author decision, missing external evidence or unrepairable scientific defect that the candidate
correctly records in its problems-surfaced report/ledger is carried as an advisory author-work
item, not as a failed candidate. They are the author's or the review-finding-filtering-revise
chain's to resolve, never a diversity arm's (rule 2). The candidate still fails on its own mandate
violation or an unresolved repairable row.
The champion audit applies the same advisory treatment to its author-work blockers (see
CHAMPION AUDIT AND BOUNDED REPAIR): they are recorded as `author_work_advisory` and do not withhold
a repaired champion whose repairable rows passed verification.
An operator-recorded author marker (`--tolerate-author-tokens`) is ACCEPTED for an author-only
item: the audit may not file it as a defect, a repair row or a blocked item, and the decision
records the tolerated markers as a named gap. Without that record the strict refusal stands.

There is at most ONE bounded-repair PASS per accepted writer attempt: one bounded plan, re-executed
against the same confirmed rows at most a fixed number of times, never re-planned by the repairer.
**The champion audit, the revision audit and review-finding filtering are ON by default in the
modes that stage them (the champion audit only where the round has a judged champion field;
review-finding filtering only outside a concern-scoped round and only when the round has at least
one revision arm); every other write-stage audit is OFF by
default with its own
`--<stage>-audit on|off|on-with-both-judged` option**
(`--config-fill-audit`, `--add-venue-audit`, `--conform-audit`,
`--response-self-audit`, `--response-audit`, `--response-draft-audit`, `--feedback-audit`,
`--rewrite-audit`, `--integrate-audit`, `--concerns-audit`). Both `--champion-audit` and
`--revision-audit` default to `on-with-both-judged`;
`--review-finding-filtering` is the review-disposition stage. `on-with-both-judged` performs the
audit and repair when that stage runs. For the revision, conform, rewrite and integrate audits the
pre/post pair panel requires `on-with-both-judged`; the champion audit's pre/post comparison runs
after an accepted byte-changing repair whenever the champion audit is enabled (`on` or
`on-with-both-judged`) and the judged field has at least two candidates. A report-only conform, rewrite or integrate pair panel is
built from its accepted audit snapshot whenever the repair changed the bytes, even when the main
field has fewer than two deduplicated candidates; the champion pair requires a judged field with
at least two candidates, and the revision pair requires both `a{k}` and `a{k}r` in the main
field. Concern-scoped and auto-promoted rounds materialize no audit pair panel. It is applicable
only where both artifacts are judgeable manuscript/package versions
(champion, revision, conform, rewrite, integrate). The pair panel is implemented for every
applicable stage: the champion audit's panel can decide the final champion, the revision
audit's derived panel is report-only because both a{k} and a{k}r already compete in the main
field, and the conform, rewrite and integrate audits get their own report-only pre/post panels
that never change the main field or champion. For those panels, the pre-repair bytes are held as
a derived version id with a `pre` suffix (`wstruct1pre`, `wsent1pre`, `i1pre`, `a1pre`); it is
judgeable only by the pair panel and never joins the main field. Audits whose artifacts cannot carry a judgeable
pair record a named gap. Uppercase
`ON`/`OFF`/`ON-WITH-BOTH-JUDGED` override lowercase conflicts. An `off` value records a named
gap and the affected output is reported unaudited.

The session that fills the run's configuration record (`config/venue.json`) is a WRITER and is
audited on the same terms as the other write roles. **Configuration filling is three stages**:
(1) fill-config in venue mode infers the venue and journal ONLY (never the article type or
document roles); (2) add-venue resolves a shipped profile or authors and installs the new
profile (or postpones the build); (3) fill-config in article-type mode selects the best article
type from the FINAL profile's real types, and a separate fill-config in document mode assigns
file roles only when roles are not already all specified by a higher level. Both post-venue
fills run after add-venue, never before it. For a deferred build they run at `run`/`run-decide`
after the profile is built. When the config-fill audit is enabled, each fill is independently
audited: the auditor checks the venue id
against the catalogue, the article type's suitability against the manuscript evidence and the
final profile's real types (never a placeholder from another profile's vocabulary), and every
document role against that file's own content. A failed or refused article-type fill refuses
setup with an actionable error; it never accepts an unaudited profile-default type such as
`research-article` for a review (a single-type profile with no successful venue inference or no
inference command may select its sole type deterministically). A refused venue/journal fill is
treated as an inference failure and continues through the documented resolution chain (including
its generic fallback when nothing else decides); a refused document-role fill proceeds with no
declared roles and says so.

In the linear chain the revision audit, the bounded repair and the independent verification are
separate runs; the arm's revised bytes stay frozen at its own postcheck and remain one candidate
(`a{k}`), and the repaired bytes are a second candidate (`a{k}r`). The repaired output must pass the
original code-side checks (the stage postchecks) before it is consumed, published, pinned or
certified — that gate is hard. Two of those code-side checks are REGRESSION gates. First, the
bounded repair's package is compared with its `revised_prerepair/` baseline on the deterministic
detectors the panel scores (finding-tier format rows, high-severity rows, over-cap sections,
numeric over-cap word growth, hand-off placeholders), and a count that GREW fails the attempt
(the repair can still record the row `rejected`). A format row's identity is its rule, its document ROLE, its location and its
severity: the document's revision token is not part of it, so a repair that re-saves its output
under a new token does not re-key the rows it inherited, while a row it genuinely introduced (a
new severity at the same location, or the same rule at a new location) is still a regression. Second, a package may ship only ONE payload document per role: a second copy
(two token generations of one role) is an error for the stage that INTRODUCED it and a reported
item for a stage that only passed it on. Any other stage-level code check keeps its own contract.
The separate independent verification never loops back into an earlier step. An adverse verdict
(unresolved planned rows or blocked work) is a completed verification whose reasons are AUTHOR
WARNINGS, not a failed attempt (rule 1). Such an ADVERSE
VERIFICATION VERDICT withholds the repaired candidate
`a{k}r` from the judge field (the un-repaired `a{k}` stays the candidate); a clean verification
admits it, and the warnings remain recorded for the author. A verification stage that
produced no valid `AUDIT.json` has not recorded a verdict: that missing required record fails the
verification attempt and keeps `a{k}r` out of the judge field until a valid record exists. A
missing or invalid required audit or repair blocks acceptance of the output that depends on it.
An optional linear-chain step that exhausts its attempts is recorded as skipped. The round can
continue with the original revision and other eligible candidates. A failed **required** repair is
different: it leaves the round incomplete and keeps its dependent verification blocked, not
skipped, so a later successful retry can still produce and verify `a{k}r`; only a skipped repair
closes the post-repair path. For audited outputs, an audit report is bound to the digests of the artifact, mandate and
evidence it checked. Conformance acceptance also binds the source package and the destination
journal rules, so changing either requires a new conformance stage. A valid registered early stop
still owes journal finalization and its audited response where the mode requires one. Bounded repair
never spawns an unbounded repair chain; a repair-introduced residual is withheld (with the
pre-repair candidate decided and an author advisory) or handled by a bounded trim/follow-up,
rather than staying terminal blocked/manual. Only true author-only work stays blocked, except
where this policy makes author work advisory: REWRITE and INTEGRATE candidate producers, the
champion-audit chain, and the response writer's optional `--response-self-audit` chain (see above
and CHAMPION AUDIT AND BOUNDED REPAIR).

## Rule 1D.

**Every LLM-WRITE session verifies its own inputs before writing and audits its own output after
writing.** This writer-side gate is ON for every LLM-WRITE agent; the independent audits in rule 1C
do not replace it, and their `--<stage>-audit` switches do not control it. It applies to every
authoring role listed in rule 1C and to every bounded or scoped repair session that writes an
artifact or record.

- **Before writing.** A finding-consuming session re-verifies every finding, donor item, or repair
  row under rule 1B and records its confirmed/rejected verdict before editing. A session with no
  such list grounds every fact, quote, path, identifier, role, limit, or selection in the inputs its
  prompt names. Finding re-verification is NOT APPLICABLE where no finding/donor/repair list is an
  input; the prompt says so and the grounding check still applies. Neither form authorizes a new
  finding, a re-review, or a re-planned repair.
- **After writing, before finishing (and before the completion marker where the stage uses one).**
  The session re-opens its owned output and checks
  that only authorized items were applied, that the role's preservation/claim/ledger obligations
  hold, and that the self-check and validation commands its prompt names are clean. It records the
  result. A defect within its mandate is fixed and re-checked; a defect outside the mandate is
  recorded for the owning role and never patched. For a repair session the self-audit is
  consistency-only: it checks that only confirmed rows were applied and that the ledger quotes the
  applied text; it does not re-review the package, re-audit the plan, or re-plan the repair.
- **Advisory, not certification.** The writer self-audit never certifies the output and never
  replaces the independent audit. When an independent audit is enabled, it remains the acceptance
  gate and binds to the exact artifact bytes. An independent-audit `off` value is a named gap and
  does not turn the writer-side gate off. The deterministic `selfcheck`/validation commands remain
  mandatory; these writer-side gates add the scoped semantic check and do not weaken the postcheck.
