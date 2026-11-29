This repository MUST satisfy these rules (i.e., constraints). These rules are binding on every code,
command, stage, prompt, test and documentation change. A violation of any rule is a bug, not an
acceptable trade-off; a change that needs an exception must amend this file first.

**Contents.** [Rule 1](#rule-1) · [Rule 1A](#rule-1a) · [Rule 1B](#rule-1b) · [Rule 1C](#rule-1c) ·
[Rule 2](#rule-2) · [Rule 3](#rule-3) · [Rule 4](#rule-4) · [Rule 5](#rule-5) · [Rule 6](#rule-6) ·
[Rule 7](#rule-7) · [Rule 8](#rule-8) · [Rule 9](#rule-9) · [Rule 10](#rule-10) ·
[Rule 11](#rule-11) · [Rule 12](#rule-12) · [Rule 13](#rule-13) ·
[Diagnostics](#diagnostic-severity-recovery-and---fail-tier) · [Rule 14](#rule-14) ·
[Last rule](#last-rule)

## Rule 1.

**Every session is exactly one role, and its role is the whole of its mandate.** A session reads the
inputs its role is given, writes the one product its role owns, neither performs another role's work
nor scores or ranks a product it wrote (rule 7), and records what lies outside its mandate for the
role that owns it.

* REWRITE — produces a complete alternative of the base with the same documents, claims, data and
  conclusions, reorganized and rewritten. It is not the correction surface: a source-hierarchy
  conflict is recorded in its problems-surfaced report for the operator's round record, never
  resolved in the rewrite and never treated as a finding. It edits no input and is judged like any
  other candidate.
* GUIDED REVIEW (the checklist pass; run kind `guided_review`, directory `guided_review/`) — runs
  the adopted sweeps and judgment passes (M1–M36, J1–J5) and the discovery round (D0–D5) over the
  round's base. When a prior round exists it reconciles that round's frozen findings and discovery
  list and reads the prior audit's `prior_audit/UNRESOLVED.md` observations (rule 8). It writes its
  F-* and X-* rows (X-9xx reserved for the cold-start review) into the frozen finding list;
  identification only, nothing edited, nothing scored.
* COLD-START REVIEW — reads the same corpus cold and unanchored (no checklist, no finding list, no
  review artifact) and files any defensible defect class under the recorded rules (rule 3) as X-9xx.
  Its X-9xx rows join the reviewer's in the frozen list for the auditor's disposition; its
  independence from the checklist is the point.
* REVIEW AUDIT (the stage `review-audit`; formerly `audit`) — disposes every frozen finding
  (confirm, or drop with evidence: silence is not allowed) and attacks boilerplate closures and
  coverage gaps. It GENERATES NO NEW FINDINGS. A gap record (`unable — <gap>`, rule 1's
  guided-review-off case) is a coverage row, not a finding: the auditor does not confirm or drop it,
  and it does not enter the frozen list the revisers act on; the auditor's own coverage table
  re-derives or records each check. Its product is one disposition per frozen finding with the
  evidence that decides it. A defect it notices outside the frozen list is written to
  `audit/UNRESOLVED.md` as an observation (one line, with its location and re-runnable evidence),
  which the orchestrator carries into the next review as the read-only `prior_audit/UNRESOLVED.md`
  input. An observation is not a finding: it carries no tier and is not on the shared scale, never
  enters the frozen list, and no reviser acts on it; only the next review may re-derive an
  observation and file the underlying defect as a finding, and one it does not re-derive stays out.
  The audit edits nothing. `--audit off` / `--no-audit` skips it, and the frozen findings then reach
  the revisers unaudited.
* REVISE — applies the audited (or, when the review audit is skipped, the frozen) findings to the
  round's base and writes its revised package plus its own change and manual report. In a
  concern-scoped mode it works only inside the admitted concerns and records a conflict outside them
  as `unable — outside admitted concerns`. Before applying each finding it RE-VALIDATES that finding
  against the base and the source hierarchy (rule 1B) and records `confirmed` / `rejected` with the
  reason in its ledger; a rejected finding is carried as `unable — <reason>` and is not edited. The
  review and pristine copies it reads stay byte-identical.
* REVISION AUDIT (after each revise arm, before integration/judge/round decision; in the linear
  chain a run of its own) — audits that arm's revised version for the revision's own classes and
  writes the arm's BOUNDED-REPAIR PLAN: one row per defect it confirms, with the location, the wrong
  text or value, the correct value, the basis another session can re-run, and the exact proposed
  repair. It GENERATES NO REVISED FILE and edits nothing (no manuscript, package, ledger or manual
  report); it does not re-review the submission and runs no discovery hunt; it neither scores nor
  selects (rule 7). It is mandatory in every revision mode unless the operator disables it at setup
  with `--no-revision-audit` (`revision_audit_chain: off`); that opt-out disables this audit AND
  every run after it, is recorded as a NAMED GAP in the round, the config and the decision, and no
  output may call such a round clean. The legacy `revision_audit: off` key and the environment
  opt-outs are ignored. In concern-scoped modes its object is concern resolution, authorized edits
  and the regressions those edits caused; it never expands the admitted concerns. The independent
  read-only verification is a further RUN (rule 13) that reports the unresolved reasons for the
  author to fix by hand; its failure is an author WARNING recorded with the round's decision (rule
  10) and never triggers a loop.
* BOUNDED REPAIR (only when a covered writer's independent audit has a non-empty repairable plan) —
  a separate finding-consuming session that edits only that writer's owned output. It independently
  RE-VALIDATES every planned row against the output, the original inputs and the source hierarchy,
  records `confirmed` / `rejected` with re-runnable evidence, and applies only confirmed items. For
  a revision arm it is a REVISE-class session writing the final pre-integration revised package and
  its `revised/REPAIR_LEDGER.json`, changelog and manual report; for the response, conform and
  profile writers it edits only the owned letter/map, conformed output or staged store and writes
  its `write_quality/repair/LEDGER.json`. It never edits the manuscript for a response writer, the
  source or template for a conformer, or the published venue store. ONE pass only, against the same
  confirmed rows, never re-planned or re-audited by the repairer.
* CONCERN AUDIT — the independent check of a journal round's GENERATED concern ledger. It reads the
  ledger, its `JF` finding list, the HUMAN feedback and the base read-only, and writes one
  disposition per concern id (`confirmed`, `defective` with the exact current value, the exact
  replacement and a re-runnable basis, or `dropped` with its evidence). It re-derives the quote,
  source, attribution, disposition, location and finding mapping, GENERATES NO NEW CONCERN (no
  `CA-*` row), and puts a defect outside the ledger in `concern_audit/UNRESOLVED.md`. In a
  major/minor revision only HUMAN feedback may be a concern source. It edits nothing.
  `--concern-audit off` skips the pair and records the skip; the scoped revision then consumes the
  ledger unaudited.
* RESPONSE DRAFT — the point-by-point response PLAN, written BEFORE the manuscript revision. It
  copies the reviewer's own words verbatim from the repaired ledger and the human feedback (typos,
  punctuation and capitalization preserved), fixes the authors' intended answer to every concern,
  and records the planned changes. Its `changes`/`new_data` stay empty: it claims nothing done. It
  edits no manuscript, input or ledger.
* CONCERN REPAIR — the one-pass repair of that ledger: re-validates every audit row against the
  HUMAN feedback and the base (rule 1B), then corrects, merges or removes only confirmed rows in
  `concerns/JF_concerns.json|md`, regenerates the `JF` finding list and `SEED_COVERAGE.md`, and
  updates its repair ledger and report. It never adds a concern, never edits the manuscript.
* RESPONSE AUDIT — the independent check of the RESPONSE-TO-REVIEWERS deliverable and the letter's
  claims, against the repaired ledger, the final package, the revision ledger and the feedback:
  every quote, citation and status supported, no non-human concern answered. It generates no finding
  and puts a manuscript observation in `response_audit/UNRESOLVED.md`. It edits nothing.
* RESPONSE REPAIR — the one-pass repair of `response/RESPONSE_TO_REVIEWERS.md` and
  `response_map.json`: re-validates every audit row (rule 1B), applies only confirmed defects, edits
  ONLY `response/` and never the manuscript. A claim the package does not support is corrected or
  downgraded to `planned`/`manual` with the exact author steps; a missing answer is added only when
  the package supports it. Residuals are recorded for the round decision.
* INTEGRATE — one run per pool member, reworking its own copy with every other member as donor. Its
  donor set is the caller-supplied candidate source under rule 1A, and it ports or mechanically
  merges a donor item only after the independent re-verification rule 1B requires and only where the
  source hierarchy allows it. It reconciles every frozen X-* id in its difference ledger, a dropped
  id included; it authors no discovery hunt, generates no new finding, invents no third reading and
  judges nothing. Its exception from the audit-and-repair gate does not exempt its output from the
  downstream checks and judging.
* DIVERSITY CANDIDATES ARE JUDGED, NOT AUDITED — REWRITE and INTEGRATE supply diversity and donor
  material. They are not finding consumers, do not enter the audit-and-repair chain, and the panel
  judges their bytes on equal terms; a consumer that ports or merges them re-validates the item
  under rule 1B.
* JUDGE OUTPUT IS CHECKED BY THE PANEL, NOT BY A SEPARATE AUDIT — a judge is read-only and writes
  only its score sheet; multiple independent judges (and the cross-judge conflict audit) are the
  independent check of the scores, which stay a pure function of the panel's recorded ledger (rule
  6). No separate audit or repair stage is added for a score sheet.
* JUDGE — scores the anonymized comparison it received, never a finding list and never provenance
  (rule 4); it re-derives its own bounded discovery pass over every side and files its rows on the
  shared scale (rule 6).
* JOURNAL-MODE SESSIONS — the feedback and concerns sessions turn the HUMAN feedback (and the
  pre-filtered LLM feedback only in the modes that admit it: `transfer`, `resubmit`, `llm`, never
  major/minor) into the complete enumerated concern ledger and, where the mode replaces the general
  review, into the finding list the single revision session follows. The concerns session reads that
  feedback as its object; it does not read the current round's general-review or cold-start
  findings. Where the mode replaces the general review (rule 8), the concerns review also reconciles
  the prior round's frozen findings and discovery list and reads the prior audit's
  `prior_audit/UNRESOLVED.md` observations; every class the pre-filter dropped, and every class the
  ledger does not cover, is a named gap, never a silent zero (rule 8). The response session writes
  the point-by-point letter: every concern id exactly once, quotes verbatim, only shipped targets
  cited. None of these sessions edits a manuscript.
* SCOPED REPAIR (after a rejected postcheck) — repairs only the rejected bookkeeping of a stage that
  already finished. It never creates a new deliverable, never fabricates a missing record, and never
  touches the manuscript, the corpus, a package or another stage's deliverables.

The general round's order is rule 13's DAG. The guided review is optional (`--guided-review off`):
the cold-start review then runs alone, its X-9xx rows ARE the frozen list, and the guided review's
whole class is a NAMED GAP — one `unable — <gap>` coverage row per check id it would have carried,
in the synthesized `guided_review/findings.json`, the frozen view derived from it, the audit and
revise prompts and `pipeline_config.json`. Those rows are gap records, not findings. Nothing may
report such a round as clean. `setup` refuses that configuration with a concern-scoped revision mode
(which replaces the guided review with the concerns ledger), with a revision mode that consumes
review feedback (the guided review reconciles every concern), with `--review-split`, and outside a
`full` review scope; and it refuses the cold-start review off unless the operator accepts that both
review sources are off — in which case it stages NO review, NO review audit and NO revision arm
(N=0), records the missing revision pipeline as a NAMED GAP, and only rewrite and integration
candidates compete. Each refusal names the review or capability that configuration requires.

## Rule 1A.

**Detection and repair are separate.** A finding-generating or disposition-only session is read-only
with respect to the target's code and history; it may write its own report artifacts outside the
target change set. A finding-consuming session is a write session that acts on findings. Only
findings produced by a finding-generating session, or by a caller-supplied candidate source the
orchestrator inventories and hands over read-only, may be patched, reverted or committed. A
finding-consuming session may not generate a new finding and patch it in the same run: a defect it
notices outside its inputs is recorded for the role that owns it (observation, manual item, report)
and the target is left unchanged, except for a change the in-role mechanical language/format pass
below expressly permits. The only self-repair allowed is reverting or iterating on its own
unverified patch for a finding it already confirmed; that is restoration of the pre-attempt state,
not a new finding.

The roles are classified by what they consume and produce, not by whether they write a file:

* finding-generating or disposition-only: REVIEW, COLD-START REVIEW, REVIEW AUDIT (dispositions
  only), REVISION AUDIT (the repair plan), CONCERN AUDIT, RESPONSE AUDIT, JUDGE, and the journal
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
  produces no new finding. It is the express exception to the previous paragraph's
  leave-the-target-unchanged sentence: it may edit only that role's own candidate, must record every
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

**Every LLM-WRITE agent, except bounded repair, rewriter and integrator, MUST be independently
audited, and bounded repaired when the audit identifies anything repairable.** This is mandatory,
not an optional execution profile: the only exception is rule 1's recorded `--no-revision-audit`
setup opt-out, which disables the chain and is a named gap. A write agent authors or changes a
product rather than only identifying, disposing or scoring findings. Covered roles include every
REVISE arm (general, major and minor), the RESPONSE writer, the CONFORM/template author, and the
ADD-VENUE/profile author. A scoped bookkeeping repair is a bounded-repair role, not a new authoring
role. Read/report-only reviewer, auditor, concern-enumeration and judge sessions are not LLM-WRITE
agents merely because they write reports. Any future authoring role must register its owned output
and use the same mandatory gate before it can be accepted or published.

CONFORM runs before round 1 in `init` and `transfer` (unless the operator opts out with
`--no-template-stage`). It uses an applicable official Word template first; otherwise it conforms
the submission to the destination journal's recorded author guidelines and academic convention in
the source format, including Markdown/text and LaTeX. A missing Word template never silently skips
transfer conformance.

The auditor is a NEW, independent session. It reads the writer's exact output, original inputs and
mandate, edits none of them, and writes only an evidenced repair plan. It verifies
requirement/concern coverage, preservation, scope and introduced regressions within that role's
object and never silently turns a scoped revision into a general review. A non-empty repairable plan
MUST trigger a separate bounded-repair session, which re-verifies EVERY row, records
confirmed/rejected with evidence, edits only confirmed rows and only the writer's owned artifact,
and may not generate and fix new findings. Response repair changes only the response letter/map,
never the manuscript; conform repair changes only the conformed output, never the source, template
or venue rules; profile repair changes only the staged store, never the published store. Missing
scientific evidence or an unverifiable repair is recorded as blocked/manual work, never fabricated.

There is at most ONE bounded-repair PASS per accepted writer attempt: one bounded plan, re-executed
against the same confirmed rows at most a fixed number of times, never re-planned by the repairer.
In the linear chain the revision audit, the bounded repair and the independent verification are
separate runs; the arm's revised bytes stay frozen at its own postcheck and remain one candidate
(`a{k}`), and the repaired bytes are a second candidate (`a{k}r`). The repaired output must pass the
original code-side checks (the stage postchecks) before it is consumed, published, pinned or
certified — that gate is hard; the separate independent verification is advisory, so its failure is
an AUTHOR WARNING with its reasons, is never a failed attempt (rule 1) and never withholds the
candidate, and no step loops back into an earlier one. Failed, malformed, skipped or stale audits
and repairs block acceptance; an audit report is bound to the digests of the artifact, mandate and
evidence it checked. Conformance acceptance also binds the source package and the destination
journal rules, so changing either requires a new conformance stage. A valid registered early stop
still owes journal finalization and its audited response where the mode requires one. Bounded repair
never spawns another repair chain; unresolved post-repair defects stay blocked/manual rather than
looping.

## Rule 2.

**Facts are not a revision surface.** The operator's source, the pristine copy, raw data and
external review feedback are read-only. The analysis code is not one of them: rule 9 makes it
revision content. A read-only fact is never edited, dropped or extended so that the manuscript looks
right; it is never treated as the submission's prose, never a word-count surface, never a scored
improvement. External review feedback is not a producer in the hierarchy below: it stays read-only,
and a journal mode turns it into concerns rather than into a value that can win a disagreement.

The manuscript is not required to match every source at once. When two sources disagree about a
value, the higher producer wins and, where a session's mandate reaches the change, only a lower
surface that is editable changes. The producer hierarchy, highest to lowest, is code, then raw data,
then figures, then tables, then main text, then supplementary text; raw data is a read-only source,
so the editable surfaces are the levels below it, and a read-only source never changes. Code
outranks raw data, so a disagreement between them keeps the data byte-identical and brings the
editable surfaces into agreement with the code; a finding that the code itself is wrong is corrected
in the code, and the lower surfaces then follow. That is the agreement rule. It is not a second rule
that the manuscript also match the raw data, and not a licence to edit the data. It governs how a
change is made when a session's mandate reaches it; it is not an independent obligation to edit a
conflict outside a session's admitted scope — a concern-scoped reviser records such a conflict as
`unable — outside admitted concerns` and leaves it for a later unscoped revision. A rewrite is a
diversity arm, not the correction surface: it preserves the base's conclusions and records the
conflict in its problems-surfaced report; the revision chain corrects the findings it receives, not
that report.

## Rule 3.

**No rule the venue did not state.** A venue is a recorded rule set. A journal name selects nothing.
An article type is measured only against its own limits. If a limit, caption rule, section or
template requirement is absent, the pipeline counts and names the gap; it never hard-codes a
journal, borrows another type's numbers, copies exemplar prose or lets an agent invent a
requirement. A class a prompt does not name is not thereby excluded, and an invented rule is a
defect in the pipeline, not in the paper.

## Rule 4.

**Judgment is blind to provenance.** A judge sees the manuscript as an artifact, not as a product.
It must not see which agent, arm, round, prompt or prior session produced a version, and it must not
see another session's findings or discovery list. The panel refers to a version only by an opaque
content token. External material needed to score the paper — raw data, code, admitted reviewer
concerns — may appear only as anonymized evidence, never as a label of which candidate is which. A
judge is also the one stage whose retry prompt carries no previous-attempt record (rule 13): its
failure messages can name the round.

## Rule 5.

**The thing that was scored is the thing that wins.** A candidate's identity is its content digest.
The champion pin, the next round's base and the published package are that digest's bytes, not a
later "cleaned up" cousin. Content-identical candidates are one candidate. The candidate digest
covers the judged corpus: every file the package carries, including the analysis code when the
corpus carries it and the read-only evidence areas it carries. The published package is that corpus.
The assembled journal submission is a derived, narrower view; its file set is not a candidate and
cannot win, and omitting a non-submitted area from it does not change the digest. A version that was
not judged cannot win.

The ONE exception is the operator's explicit `--champion-select` auto-promotion: a provisional
hand-off, not a judged win. It may pin the selected bytes as the next round's provisional base and
publish them, but the decision must say `provisional: true` and `certified: false`, its label must
read `AUTO-PROMOTED — PROVISIONAL (NOT JUDGED)`, and it may never be reported, ranked or certified
as a panel result. A mode that has no panel by rule 1 (a concern-scoped revision) records that its
champion was not judged and why; it never presents the revision as a panel result.

Tracking, redlines, PDF renders and post-hoc relabelling of the ledger do not move a pin, a score or
an input manifest.

## Rule 6.

**There is one ranking function, and it is pure.** Every scored defect lands in the same six tiers —
correctness, preservation, completeness, consistency, writing, formatting — and the same four
severities: fatal, critical, major, minor. A newly noticed phenomenon is mapped into that scale; it
never becomes a seventh ranked class. Given the panel's own ledger (the score sheets and the defect
rows they contain), the operator's recorded defect floor, the recorded `--vs-original-rule`, the
content digests and which digest is the incumbent base, the champion is a pure function of those
inputs and of nothing else. Self-reported totals, conflict notes and a defect audit may annotate
that result; they never replace its inputs.

Before the order key applies, a fresh (non-incumbent) arm whose original-only result fails the
recorded anti-regression rule is ineligible and ranks below every eligible arm; the incumbent is
exempt from that gate, and its identity is the orchestrator's input, not a label on a judge's sheet.
The champion decision applies retention before the order key: when the field has an incumbent, the
order key's leader is not that incumbent, and their (median, mean, IQR) are exactly equal, the
incumbent is kept; when they differ, the leader wins; with no incumbent, the key stands.

The order key, applied to every candidate including the incumbent, is the panel's defect census at
the adaptive prefix: counted per severity, tier and source (peer, then own), the prefix being the
shortest leading run of that ordered census at which the smallest cumulative defect count carried by
any ranked candidate reaches the operator's recorded floor, or the whole census when no run reaches
it. Severities compare fatal, critical, major, minor; within a severity the tier order above; within
a tier peer before own; a smaller count in the first position that differs is better; and the census
is never collapsed to one total, which would tie one fatal defect with one minor one. Then the
panel's median, mean and IQR of its per-version scores (median and mean higher better, IQR lower
better), then the digest (lexicographic).

A comparison's `introduced` row names the TARGET version's defect and its `resolved` row names the
OPPONENT version's defect. Every row is counted against the version whose defect it names, never
against the other side: `own` is such a row filed where that version was the comparison's target
(its own sweep session), `peer` is such a row filed where that version was the comparison's opponent
(the other version's comparison session). The orchestrator assigns the label from those roles after
the sheets exist; the label is not provenance shown to the judge, and the judge never sees another
session's findings. That key orders the field; content-identical candidates remain one candidate.

## Rule 7.

**No role grades its own homework.** The session that writes a version does not score it. The audit
neither scores nor selects; the revision audit neither edits nor selects; the bounded repair is a
revision role and never selects; the session that scores does not select the champion. A candidate
changed by the bounded repair is a new artifact.

The round has one judge role, exercised by one or more independent judge sessions (the panel). The
panel runs after bounded repair when a bounded repair runs, and after integration when integration
is staged, so the bytes it scores are the arm's final bytes — repaired when a bounded repair ran,
otherwise the revised bytes whose mandatory revision audit had an empty plan — or the integrated
bytes when integration changes them. The arm's revised bytes (`a{k}`) and its repaired bytes
(`a{k}r`) are TWO candidates under rule 5: both are judged and each appears as an opaque label. When
no bounded repair runs, or the plan is empty, the arm’s revised version is its only candidate. A
verification failure leaves the repaired candidate on the panel with the author warning recorded; it
neither removes the candidate nor re-runs the repair. Content-identical bytes are one candidate, so
if another arm independently finishes on those bytes, that arm's final candidate is judged and the
replaced arm's entry is not resurrected. A repair of bookkeeping does not edit the manuscript. A
concern-scoped revision keeps every change inside the admitted concerns; an unscoped rewrite is a
different mode, not a quiet upgrade. Adding a journal mode must not change what a root does when no
journal mode is on.

## Rule 8.

**Every defect-seeking role has a non-zero probability of finding every real defect in the part of
its object that a run can inspect; no rule may quietly set that probability to zero, and a
categorical gap that blocks a class is recorded rather than allowed to hide it.** A defect that a
finding-filing role finds is classified and evidenced the same way whichever of those roles found
it.

* The full defect-seeking passes — the cold-start review (when enabled) and the round's review,
  except a review a journal mode has replaced — take the ENTIRE round corpus as their object: every
  file the round's base carries (every submitted document and file, the analysis code when the
  corpus carries it, every evidence area the operator assigned as input), the relationships between
  them, and the packaging itself. A file the corpus carries but the assembled submission omits is
  inside that object too, read as revision content or as read-only evidence under rules 2 and 9.
  Where a journal mode replaces the general review, the round's review object is the admitted
  concern ledger, and every class the ledger does not cover is a recorded gap, not a silent
  exclusion. The other roles own the objects their design gives them (rule 1): the audit the frozen
  findings plus the states it must re-derive, the integration arm the candidate pool it merges plus
  the frozen X-* ids it reconciles, the revision audit the revision's own classes, the audits their
  own deliverable and ledger, the judge the comparison it received. No rule, scan scope, prompt or
  gate may narrow any of those objects to hide a class, and no class of real defect may be declared
  out of scope, exempt or permanently unreviewable beyond the object the rule assigns that role. A
  class outside one role's object is inside another's, is a recorded gap, or — when no role and no
  gap can reach it — is a defect in the PROMPTS; it is never silently hidden.
* No rule may make a defect invisible by construction: a scan that reaches only part of the package
  while instances of the class live outside its reach, a check whose reach is trimmed so the class
  falls out of it, or a filter that drops a class before any reviewer sees it and does not record
  that drop is zero-probability coverage for that class, and therefore a pipeline defect. The same
  holds for a rule or checklist: an instruction may be PAGED (the `medium` profile writes it to
  `INSTRUCTIONS/PROFILE_RULES.md` in the session's own sandbox and points at it) and is not narrowed
  while the same text ships, the prompt states it is mandatory and the postchecks are unchanged; an
  instruction that is DROPPED is a narrowing. A journal mode's pre-filter is that defect when its
  exclusions are silent, and is not that defect when every excluded class is a recorded gap. This
  forbids shrinking reach, never fixing precision. Scoping a scan to its own legitimate surface — a
  formatting sweep over the submitted documents, a word count over the submission's own prose, never
  the read-only evidence areas — is not such a narrowing while the classes that apply to the skipped
  area stay covered by the passes that read it, or are recorded as gaps.
* A categorical gap a run cannot close (a tool missing in this environment, a rendering the sandbox
  cannot open, a dataset the operator did not supply) is never a silent cap: it is recorded with the
  classes it leaves unexamined and the condition that would make them inspectable again. The gap is
  a fact about that run, not a licence to narrow the role's object: a blocked class has no per-run
  chance in that run but stays in the object and in the sampling frame, and a later run in which the
  prerequisite is available restores the positive per-run probability. A hidden gap sets the class's
  probability to zero.
* Independence and variation are what make the probability accumulate: the cold-start review and the
  judge's own discovery pass read their object cold, without another current-round session's
  findings or discovery list; the round's review reads cold with respect to current-round sessions
  but reconciles the prior round's frozen findings and discovery list, which is a dependent input
  rather than an independent run for the `(1 − p)^n` bound; external review feedback that a journal
  mode turns into concerns is that review's object, not another session's findings. Successive
  sessions vary their entry points, orderings and enumerations rather than repeating one route. A
  role that adjudicates or acts on another session's rows receives them as rows to dispose of, fix
  or reconcile, never as a substitute for examining what its own mandate covers. Sampling breadth is
  a correctness requirement, never a stylistic preference.
* What a finding-filing role finds travels: the same tier and severity (rule 6's scale) whichever
  role found it, and evidence a different session can re-run — a location, a verbatim quote, or a
  computation another role can repeat; any of the three is enough. A finding no other role can
  verify is not yet a finding. An audit observation does not travel as a scored defect; it travels
  through rule 1's read-only `prior_audit/UNRESOLVED.md` input to the next review.
* Deterministic agreement between roles is required of the scale and the evidence, NEVER of a single
  session's detection list: detection lists may differ, and that variation is the sampling the
  probability rests on. The auditor's agreement is a DISPOSITION (uphold, or drop with evidence), so
  a drop is a legitimate outcome; and a judge's object is the comparison it received, so a defect
  outside it is another role's object, a named gap, or a defect in the PROMPTS. Silence from a role
  whose object did not contain a defect is neither agreement nor contradiction.
* The guarantee stays probabilistic: a session that runs, examines and reports nothing has not
  proven the package clean, and no output may present a completed review, audit or panel as an
  exhaustiveness proof. Only the stronger claim — that a class is outside the sampling frame or
  permanently has probability zero — is forbidden outright.

## Rule 9.

**Nothing that ships points at what does not ship.** A submitted document may refer by path only to
content the submission itself carries. A path into an area or file the submission leaves out — the
analysis code when it does not ship, the author's own `README*.md`/`README*.txt` files, the raw
data, the review feedback, the pipeline's own bookkeeping and scratch — is a reference the reader
can never resolve, so it is a defect in the submitted file, never a nuance of packaging. A citation
of external literature, a public dataset or a DOI is not such a path: it is named in the submission
itself, and rule 3 governs whether the venue requires it.

The areas are not one kind: raw data and review feedback stay read-only inputs under rule 2, never
revised and never submitted; the analysis code is revision content, revised and evaluated like any
other file and submitted only when the operator asks for it; the author's README files are carried
by the corpus and never submitted. (`Submitted` means the assembled journal submission, not the
published corpus: the corpus is the judged corpus under rule 5 and may carry the analysis code and
the read-only evidence areas the submission omits.) The rule binds one direction only — the
submitted side is aligned with what actually ships, and an excluded area is never widened, edited or
extended so that a dangling reference appears to resolve.

## Rule 10.

**Output is not certification.** `final_clean_version_<root name>/` is written whenever a
publishable champion corpus exists — a champion or pin on disk, a non-empty corpus, and, when the
pin records a digest, a corpus digest that matches it — and its sibling
`final_clean_version.readme.md` is always written, recording the certification verdict or the reason
no package was published. Neither means the decision passed.

When there is no publishable champion corpus the directory is not written, the sibling readme says
why, and no unjudged bytes are presented as the champion. Certified means the panel was complete,
the champion re-derives from the panel's ledger, the operator's recorded defect floor (replayed from
the round's recorded configuration), the digests and which digest is the incumbent base, the
evidence is unchanged, and the enabled gates are clean. Certification is a verdict on the integrity
of that decision, not a claim that the package is clean: a certified round whose guided review was
replaced by a named gap is reported with that gap in the verdict and the report, and no output calls
such a round clean. A post-repair verification record that leaves an unrepaired defect is reported
with the round's decision, and when the enabled gates treat it as a blocker the decision is not
certified. A skipped integrity check is reported as skipped. Provisional and blocked results stay
labelled and are never presented as a signed answer.

## Rule 11.

**A root runs a frozen copy, never the maintained checkout.** `setup` must copy every
maintained-checkout runtime asset the running project executes or reads by path into the `--root`
tree before the root is used: the driver(s), their ordered parts, companion modules and adapters,
venue profiles, schemas, prompt and config assets, and any other file whose content can change a
stage's behaviour. Root-generated artifacts such as `prior_audit/UNRESOLVED.md` are not setup
inputs; they are produced and read inside the root.

The copy must be self-contained: after `setup`, modifying, updating, moving or deleting files in the
maintained checkout must not change what that root executes, reads, validates, prompts with or
scores with. Reading a repository file from a root at run time instead of using the root's frozen
copy is a bug: add the asset to the setup copy and to the module/asset manifest. A feature that adds
a maintained-checkout runtime file without freezing it into new roots violates this rule.

## Rule 12.

**`--execution-profile medium` is normatively equivalent to `high`: the paged run and the inlined
run bind a session to the same rules.** `medium` moves the elaborative rule sections out of the
stage prompt into `INSTRUCTIONS/PROFILE_RULES.md` and leaves a pointer in each block's own position;
it may not drop, truncate, merge, reorder, summarise, weaken, reword or invent a rule, an
obligation, a prohibition, a threshold, a vocabulary item, a deliverable, a marker or a postcheck
reference, and the two profiles must resolve a conflict to the same instruction.

* **No rule is lost, and none is rewritten.** For every stage, every rule block `high` inlines
  appears in that stage's `medium` prompt or its paged file, and the paged file carries the block's
  exact text; a trailing-whitespace trim, and the one-level demotion of a level-2 Markdown heading
  inside the moved text to level 3 so it cannot end the section, are the only permitted changes. The
  equivalence checks apply those two changes before comparing lines: that demotion is not a lost
  line, and any other difference, including a heading change that is not that demotion, still is.
  Sections appear in the order their pointers occur in the prompt, so a session that reads the file
  in full meets the same rules in the same sequence; a paged file that omits, truncates, merges or
  reorders a block is a defect, not a formatting choice.
* **No rule is added.** The profile-only text is exactly the profile's own operating guidance — the
  capacity contract, the read policy, the pointer sentences and the subordination statement the next
  bullet requires — plus section headings. Apart from that subordination statement it may state only
  what the profile itself does: it may not assert a property of the model, the run or the
  environment that is not true by construction, and it may not add a prohibition or obligation of
  its own. Reading-economy guidance is HOW-to-read guidance, never a limit on WHAT to read: it may
  not override a stage mandate to read a whole file, package or donor set or to re-open a cited
  location before editing (rule 1B), and it must say so. Write-economy guidance may not demand a
  format-invalid partial deliverable: incremental writing applies only where the deliverable's own
  format allows it, and a JSON document must stay one valid document at every write.
* **Profile guidance is subordinate, and the resolution order is unchanged.** The profile block must
  state that it is operating guidance for a paged run, that it never relaxes or overrides the stage
  contract, and that the prompt's CONTRADICTION RULE decides a conflict; this statement is part of
  the profile-only text named in the preceding bullet. Either the contradiction rule is placed so
  that the block is inside its scope, or the block defers to it explicitly. In both cases a conflict
  resolves to the instruction `high` would apply; a profile block a session could read as outranking
  a stage obligation is a defect.
* **Equivalence is tested, not asserted.** For every stage prompt the suite checks that every
  non-empty line of the `high` prompt is present in `medium` plus the paged file after those two
  permitted transformations (a join of two adjacent blocks counts only when both parts are present);
  that the paged file invents no rule text (its only extra lines are the read-policy header, the
  stage label and section headings); that the paged section order equals the pointer order and the
  expanded `medium` reproduces `high`'s rule sequence with each section at its pointer's position;
  that the profile-only blocks are the known constants plus the pointers; and that the profile text
  carries no false run property and declares its subordination. A change that breaks the check is a
  defect in the change, not a test to update.
* **What is not required.** Byte equality of the two prompts is not required: a pointer, a heading
  and the read policy are the profile's own text, and paging is the point. `high`'s byte-identity
  with the pre-profile pipeline stays a separate guarantee, pinned by its goldens and by rule 11's
  frozen copy.

## Rule 13.

**Every stage is a complete session by itself, every stage retries under the same contract (three
attempts by default, two retries, each handed the previous attempt's failure except the blinded
judge), and the stages relate only by a recorded DAG.** A STAGE is one RUN of one role: the guided
review (a split review's A and B are two), the cold-start review, the review audit, each revise arm
with its revision audit, bounded repair and verification (`repair_verify`), each judge, each
integration and rewrite arm, and the journal-mode sessions. Two stages may exercise one role; each
still has its own sandbox, attempts and postcheck.

* **Self-contained.** One stage = one sandbox (`runs/<run-id>/`), one `PROMPT.md`, declared
  read-only inputs, one owned product, its own completion marker and postcheck. It never continues
  another session, inherits its context or treats another's acceptance as its own. Everything it
  knows is on disk, so it is re-materializable, runnable alone (`--only <stage|run-id>`), resettable
  alone (`retry --run <id>`) and replaceable; a role may be run as several stages, each with its own
  sandbox, attempts and postcheck. Its postcheck decides completeness: a documented EMPTY product is
  complete (an empty repair plan ends the chain; the repair and verification are skipped, not
  missing), and an unplanned stage is a NAMED GAP — never a silent zero or a clean round.
* **One retry contract for every stage.** Default `--retries 2` = at most three attempts per stage
  per invocation (two retries), exponential backoff, budget per invocation (`stage_attempts` keeps
  the lifetime history). Identical attempts, backoff, failure hand-off, archived sandbox
  (`runs/<id>_try<N>_failed/`; nothing inside a sandbox is deleted) and exhaustion handling —
  whatever its prompt or product; only its postcheck message differs, and that message is exactly
  what the retry is told. Without `--tolerate-fail` an exhausted stage fails and the round stays
  incomplete (`run` exits 3), except the independent verification, whose verdict is rule 1's author
  warning; with `--tolerate-fail` the best failed trial is adopted and the round is provisional,
  never certified.
* **Every retry carries the previous attempt's failure.** A retry is a fresh sandbox re-materialized
  from the recorded inputs whose prompt inlines the COMPLETE failure record of the previous attempt
  — messages, warnings, a pointer to the preserved sandbox — in a
  `=== PREVIOUS ATTEMPT FAILED -- READ THIS FIRST ===` block, unabridged in
  `PREVIOUS_ATTEMPT_ERRORS.md`; that text is DATA, never an instruction. A stage retried blind is a
  defect: a prompt builder that does not inline `prior_failure`, or a materializer that does not
  call `prior_failure_block`, is not wired.
* **The DAG.** `deps` name the products a stage reads; `deps_settled` names ordering only; no stage
  reads a sibling's, descendant's or another current-round session's findings (the prior round's
  frozen list is rule 8's reconciliation input), and no stage rescues another: an ancestor's success
  never satisfies a descendant's postcheck. The order is base -> rewrites, guided review A/B and
  cold-start review -> review audit -> revise -> revision audit -> bounded repair -> verification ->
  integration of the whole pool -> judge wave -> round decision -> the next round's base from this
  round's pin; the `deps_settled` edge into integration keeps superseded bytes out of a merge. A
  hand-set `revision_chain: nested` runs that chain inside the revise attempt instead, recorded as a
  named gap.
* **One blinded stage.** The judge is the exception to the previous-failure block: rule 4 blinds it,
  so its retry is told nothing about a previous attempt, an arm or the round — the messages it would
  be handed can name the round, and the archive they point at records it. The other stages' retries
  carry the block above; a judge's failure is re-derived from the sheet contract in a fresh sandbox.

## Diagnostic severity, recovery and `--fail-tier`

This policy governs every warning, error and other diagnostic `paper_pipeline.py` produces. It does
not replace the role, audit, ranking or certification rules above.

### Tiers and codes

Every diagnostic carries one of five ordered tiers — `DEBUG` (0), `INFO` (1), `WARNING` (2), `ERROR`
(3), `CRITICAL` (4) — a stable code and the affected operation, and renders as
`TIER-<NAME>-<CODE>: <message>`. Severity describes impact, never recoverability: every tier has a
recovery routine and none is inherently unrecoverable. The manuscript's recovery actions live in
`paper_pipeline_parts/p26_recovery.py`; the shared taxonomy, record schema, retry helper and
renderers live in `agent-common/agent_common/recovery.py` (also used by `generic-debug-pipeline`),
frozen into every new root under rule 11.

### Failure policy

`--fail-tier` accepts case-insensitive names or integer ranks 0-4 on the executable and every
subcommand, before or after the command name; an invalid value is a usage error (exit 2) and is
never replaced by another threshold. The default is `CRITICAL`, which no diagnostic exceeds, so the
default always continues and every diagnostic follows recovery. The comparison is strict,
`diagnostic_rank > configured_fail_tier_rank`: strictly above the threshold, emit and record the
diagnostic, preserve the available outputs and audit records, print the failure message (code,
severity, threshold, affected operation) and stop with exit 6; at or below it, including equality,
invoke recovery and continue. Evaluation happens when each diagnostic is emitted, including
transient failures; it is never deferred until retries are exhausted and severity is never
downgraded to dodge the policy.

### Recovery coverage

Bounded retries, lenient input decoding, fallback outputs, skipping an affected item, marked partial
results, disabling an optional capability, preserved intermediate work and a documented paused state
are used; each records its attempt limit, fallback, effect on outputs and behaviour after
exhaustion. Exhaustion never terminates an always-continue run: the affected work is marked
incomplete or blocked, completed rounds and pinned outputs are preserved and independent work
continues; when nothing can proceed the run records a blocked or paused state without busy-looping.
Skipped, substituted, omitted or incomplete content is labelled as such, and a skipped integrity
check is never reported as verified. An unexpected exception at the command boundary is recorded as
a CRITICAL diagnostic, then reported; a `die()` refusal is `COMMAND_REFUSED`; a completed command
stopped on a non-certified verdict is `RUN_VERDICT`; `SAFETY_GUARD_TRIPPED` is reserved for an
explicit safety guard.

### Audit destination

Each invocation's recovery records go incrementally to `<resolved --root>/.recovery/recovery.jsonl`,
with `.recovery/run.json` distinguishing an in-progress run from a finalized one; the readable
report is `<resolved --root>/RECOVERY.md`, directly in that root (never in `reports/` or a stage
directory) and its location is printed as `[recovery] report: <path>`. The root is never created
merely to hold a report: a mistyped `--root` stays missing and the report goes to the documented
fallback location, which is printed.

### History

Each run's section is delimited by `<!-- recovery-run:<id> -->` markers, a later run replaces only
its own, and a previous in-progress section becomes `INTERRUPTED`. Each section records the run id,
timestamps, command, configuration, status, a summary, affected outputs, review needs and the
detailed events; a run with no recovery says so and never implies every check ran. Read-only
commands (`status`, `trend`, `agents`, `selfcheck`) write nothing into the root they inspect;
report-writing failures have their own recovery and obey the same failure policy.

### Future changes

Every new diagnostic and every new entry point must choose a tier, a stable code and a recovery
routine from this policy and must honour `--fail-tier`. A new diagnostic-driven
`sys.exit`/`raise SystemExit` outside the shared policy is a bug, and recovery-result reporting must
not recursively emit diagnostics or recover in an unbounded loop.

## Rule 14.

**The read-only directories are a hard, OS-enforced boundary.** This file lists them exhaustively:
the directories whose write bit is UNSET (the operating system forbids the write, not a convention),
plus the root entry that must never be moved or removed.

The read-only directories (directories `r-xr-xr-x`, their files `r--r--r--`), exactly the set the
pipeline records as `EVIDENCE_DIRNAMES` and applies with `make_tree_readonly`:

* `<root>/non_revised/raw_data/`, `<root>/non_revised/human_review_feedback/` and
  `<root>/non_revised/llm_review_feedback/` — the canonical evidence areas of the root's pristine
  copy (`PRISTINE_DIR`). Only the areas the corpus actually carries exist; an `<area>.disabled` or
  `<area>.off` directory is inert and outside this list.
* The same names inside EVERY stage sandbox. Each is a SYMLINK to the canonical tree, so a write
  through the sandbox path writes the canonical file: treat the sandbox entry as the canonical path,
  never as a private copy.
* A staged `<sandbox>/feedback/original_submission/` copy (the reviewer-visible manuscript).
* `<root>` itself, as a directory entry. Its write bit stays SET — it is the working directory whose
  children change — but the entry is protected by the same prohibition: it is never deleted, renamed
  or moved while it is a root. Its mutable children (packages, published copies, `runs/`, reports)
  are outside this list and keep their own rules.

**Strict rule.** On those paths and on anything inside them, no write, modify, delete or move is
allowed — not by a command, a stage script, a test, an agent session, a hook, a helper library or an
operator shortcut. The prohibition covers the directory entry itself as well as its contents: an
`rmdir`, a rename or a replace of the area is a violation even when the files would survive.

**Forbidden actions** — the list is illustrative, not exhaustive:

* delete or remove: `rm`, `rm -rf`, `rmdir`, `unlink`, `find … -delete`, `git clean`, `git rm`;
* move or rename: `mv`, `rename`, `shutil.move`, or any rename of the area or of an entry in it;
* write, append or truncate: `echo >`, `echo >>`, `>`, `tee`, `dd`, `truncate`, `sed -i`, `perl -i`,
  `cp` or `rsync` ONTO them, `Path.write_text`/`write_bytes`, `open(..., "w" | "a" | "x")`, a
  DOCX/XLSX save that targets a file there, or a stage writing its output into an evidence area;
* change metadata or mode: `chmod`, `chown`, `chgrp`, `setfacl`, `touch`, `cp -p`, `rsync -a`, or
  `ln -sf` over an entry;
* anything applied through a symlink, hard link or mount whose target is one of them — a link never
  launders this rule.

**Allowed actions.** Anything that only READS is permitted and must keep working: `ls`, `find`
(without a mutating action), `stat`, `file`, `cat`, `head`, `tail`, `wc`, `sort`, `uniq`, `grep`,
`awk`, `sha256sum`, opening a file read-only, copying FROM them to a writable destination, and
`ln -s` TO them. The pipeline itself may apply the read-only bit (`make_tree_readonly`) from
`setup`, from the pristine/sandbox materializers and from the journal staging: that is the ONE chmod
these paths accept, it only ever REMOVES write permission, and it re-establishes the boundary after
a rebuild.

**Enforcement.** The boundary is the filesystem, not a convention. The write bit is unset at setup
and re-applied after every rebuild, so a violating operation raises `PermissionError`/`OSError`
(`EACCES`) instead of succeeding; the recovery policy records it as a CRITICAL diagnostic and the
stage attempt fails, an exhausted retry budget fails the round (rule 13), and the task is reported
as failed rather than completed. `chmod`-ing an area back to writable, running as root to bypass the
bit, or staging a writable copy over a sandbox link are themselves violations of this rule and of
rule 2: a write into an evidence area is never acceptable, whether or not the filesystem would allow
it.

The rule binds the instruction as much as the shell: a prompt, a document or a script that hands a
session a writable path into one of these areas breaks it exactly as an `rm` would.

## Last rule.

**On a contradiction, the earlier text wins.** If two rules contradict each other, the rule that
appears first in this file — the lower number — prevails, and the later rule is read as narrowed to
what the earlier one allows. If two sentences contradict each other — in one rule or in two — the
sentence that appears first prevails, and the later sentence is read as narrowed to what the earlier
one allows. A contradiction remains a defect in this file, to be repaired by editing; precedence is
the default reading until the repair is made.
