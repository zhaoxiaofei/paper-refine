# Evidence and champion selection

## Rule 2.

**Facts are not a revision surface.** The operator's source, the pristine copy, raw data and
external review feedback are read-only. The working copy of the analysis code is revision content under rule 9. Its source and
pristine copies remain read-only. A read-only fact is never edited, dropped or extended so that the manuscript looks
right; it is never treated as the submission's prose, never a word-count surface, never a scored
improvement. External review feedback is not a producer in the hierarchy below: it stays read-only,
and a journal mode turns it into concerns rather than into a value that can win a disagreement.

The manuscript is not required to match every source at once. When two sources disagree about a
value, the higher producer wins and, where a session's mandate reaches the change, only a lower
surface that is editable changes. The producer hierarchy, highest to lowest, is code, then raw data,
then figures, then tables, then main text, then supplementary text; raw data is a read-only source,
so the editable manuscript surfaces are the levels below it, and a read-only source never changes.
Code outranks raw data and its working copy is separately revision content, so a disagreement
keeps the data byte-identical and brings the editable surfaces into agreement with the code; a
finding that the code itself is wrong is corrected in the code, and the lower surfaces then follow.
That is the agreement rule. It is not a second rule
that the manuscript also match the raw data, and not a licence to edit the data. It governs how a
change is made when a session's mandate reaches it; it is not an independent obligation to edit a
conflict outside a session's admitted scope — a concern-scoped reviser records such a conflict as
`unable — outside admitted concerns` and leaves it for a later unscoped revision. A rewrite is a
diversity arm, not the correction surface: it preserves the base's conclusions and records the
conflict in its problems-surfaced report; the revision chain corrects the findings it receives, not
that report.

## Rule 3.

**No rule the venue did not state.** A venue is a recorded rule set. A journal name is not itself a
rule set; a journal that uniquely matches a shipped profile reuses that profile (Stage 2 below);
more than one match refuses.
The pipeline carries NO default venue for a new resolution. Venue, journal and article type are resolved by
ONE chain -- command line, then environment (`PAPER_VENUE`/`PAPER_DEFAULT_VENUE`,
`PAPER_JOURNAL`, `PAPER_ARTICLE_TYPE`), then the `paper-refine.config.json` a published corpus
carries, then the author guideline, then the venue profile's own default journal/article type, then an LLM -- where
`auto-infer` at any level defers to the next one. When nothing
decides, it falls back to `generic` (no journal, no venue rules) and says so. A legacy root
whose `pipeline_config.json` carries NO recorded venue key at all is the one
backward-compatibility exception: it keeps the pre-venue `nature-biotechnology`
fallback and records a note; no new root or explicit selection assumes it. The resolved venue, journal and article type are recorded with their source
(`operator`, `env`, `corpus-config`, `guideline`, `profile-default`, `auto-infer`,
`generic-fallback`, `shipped-profile-match`, `setup-build`, `pending-build`, `run-build` or
`unset`), and an
inference that names an uninstalled profile or an unknown article type is a failed inference,
never a silent default.
An article type is measured only against its own limits. A conformance session may use general
academic conventions for presentation. Only recorded venue rules can establish a venue violation. If a limit, caption rule, section or
template requirement is absent, the pipeline counts and names the gap; it never hard-codes a
journal, borrows another type's numbers, copies exemplar prose or lets an agent invent a
requirement. A class a prompt does not name is not thereby excluded, and an invented rule is a
defect in the pipeline, not in the paper.

At `setup`, configuration filling is three separate stages and never selects the article
type from the `generic` placeholder vocabulary. Stage 1 (`config-fill` in venue mode) infers
the venue and journal only. Stage 2 resolves the venue profile: a journal that uniquely matches
a shipped profile is reused rather than rebuilt (unless the operator passes
`--force-rebuild-profile`), more than one match refuses, and a journal that no installed profile
covers is authored and installed through the audited add-venue flow. That automatic authoring
applies to an inferred journal with `--auto-journal on` (the default); `--auto-journal off` leaves
that inferred journal's venue at `generic`. An explicitly selected journal follows the normal
add-venue resolution, and `--no-build-profile` postpones the build instead of guessing rules. Stage 3 (`config-fill` in article-type mode) selects the best article type from the FINAL
profile's real `article_types` using the manuscript excerpt. A separate document-role config-fill
runs only when roles are not all already specified; it also runs after add-venue, and with
`--no-build-profile` both post-venue fills run at `run`/`run-decide` after the build. Each fill
has an independent audit/repair gate, including its article-type suitability against the
manuscript evidence. A failed or invalid article-type fill refuses setup with an actionable error
rather than accepting an unaudited `profile-default` such as `research-article` for a review; a
single-type profile with no successful venue inference (or no inference command) may select its
sole type deterministically. An operator-supplied article type is never reconciled and an
invalid one remains refused. The champion audit, revision audit and review-finding filtering are
on by default in the modes that stage them (the champion audit and revision audit default to
`on-with-both-judged`); every other write-stage audit is opt-in with its own
`--<stage>-audit on|off|on-with-both-judged` option. An explicit `off` is a named gap.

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
The champion pin and the next round's base are that digest's bytes, not a later "cleaned up" cousin.
Content-identical candidates are one candidate. The candidate digest covers the judged corpus:
every judged payload file the package carries, including the analysis code when the corpus carries
it and the read-only evidence areas it carries. Pipeline bookkeeping and instruction files excluded
by the corpus rule (for example the generated directory manifest, the carried
`paper-refine.config.json`, and the read-only author guideline) are outside the identity. The
judged payload of the published corpus is produced by verifying that corpus's pre-increment bytes
against the pin and then applying the one allowed post-pin generation-counter rename and reference
repointing; the pre-increment digest remains the judged identity. The assembled journal submission
is a derived, narrower view; its file set is not a candidate and cannot win, and
omitting a non-submitted area from it does not change the digest. A panel win requires a judged
version.

For a competitive round, the exception is the operator's explicit `--champion-select` auto-promotion: a provisional
hand-off, not a judged win. It may pin the selected bytes as the next round's provisional base and
publish them, but the decision must say `provisional: true` and `certified: false`, its label must
read `AUTO-PROMOTED — PROVISIONAL (NOT JUDGED)`, and it may never be reported, ranked or certified
as a panel result. Auto-promotion plans no judge panel and no champion audit; `revise` plans no
integration arm, while `integrate` promotes that round's integration arm. A mode that has no panel
by rule 1 (a concern-scoped revision) records that its champion was not judged and why; it never
presents the revision as a panel result.

Tracking, redlines, PDF renders and post-hoc relabelling of the ledger do not move a pin, a score or
an input manifest.

## Rule 6.

**There is one ranking function, and it is pure.** Every scored defect lands in the same six tiers —
correctness, preservation, completeness, consistency, writing, formatting — and the same three
severities: critical, major, minor. A newly noticed phenomenon is mapped into that scale; it never
becomes a seventh ranked class. Given the panel's own ledger (the score sheets and the defect rows
they contain), the recorded `--vs-original-rule`, the content digests and which digest is the
incumbent base, the champion is a pure function of those inputs and of nothing else. Self-reported
totals, conflict notes and a defect triage may annotate that result; they never replace its inputs.

Before the order key applies, a fresh (non-incumbent) arm whose original-only result fails the
recorded anti-regression rule is ineligible and ranks below every eligible arm; the incumbent is
exempt from that gate, and its identity is the orchestrator's input, not a label on a judge's sheet.
The champion decision applies retention only when the full numeric key ties: when the field has an
incumbent, the order key's leader is not that incumbent, and their (median, mean, burden, IQR) are
exactly equal, the incumbent is kept; otherwise the order key's leader wins.

The order key, applied to every candidate including the incumbent, is: median descending, mean
descending, the raw severity burden ascending, IQR ascending, then the content digest (lexicographic).
The burden is `#critical + (1/4 + eps) * #major + (1/16 + eps) * #minor`, computed from the
non-deduped judge-authored defect rows; one critical beats four majors and one major beats four
minors. Missing census evidence is worse than measured evidence, never a zero. The old
`defects@K` comparator and the defect floor are retired. `critical_remaining`, `writing_remaining`,
`manual_steps`, caption length and hand-off placeholders are reported, never ranked.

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

**In a judged general round with at least two deduplicated candidates, the round has one
judge role, exercised by one or more independent judge sessions (the panel). The panel runs after
bounded repair when a bounded repair runs, and after integration when integration is staged, and
scores the field.** Concern-scoped and auto-promoted rounds stage no panel (Rules 1 and
5); a field with fewer than two deduplicated candidates is not judged. In the default linear chain the
original revision (`a{k}`)
and the accepted repair (`a{k}r`) both enter that field. Each distinct digest receives an opaque
label. When no bounded repair runs, or the plan is empty, the arm’s revised version is its only candidate. A
verification failure with unresolved planned rows or blocked work withholds the repaired candidate
from the judge field (recording the reasons as author warnings/advisory; a bounded trim/follow-up
may resolve a repair-introduced residual); it does not loop unbounded repairs. For the
champion-audit chain, author-work blockers are advisory and do not withhold the repaired champion
(rule 1C); only unresolved repairable rows or a repair-introduced regression do. A
clean verification leaves the repaired candidate on the panel. Content-identical bytes are one candidate, including when separate arms finish on the same digest. A repair of bookkeeping does not edit the manuscript. A
concern-scoped revision keeps every change inside the admitted concerns; an unscoped rewrite is a
different mode, not a quiet upgrade. Adding a journal mode must not change what a root does when no
journal mode is on.

## Manual overrides (`README-AUTHOR-PROVIDED-INSTRUCTION.xml`)

The source package (the top level, the parent of `raw-data/`, or inside
`raw-data/`) may carry one special READ-ONLY XML data file, `README-AUTHOR-PROVIDED-INSTRUCTION.xml`. It is
the author's submission decision, gate-override and content-policy file. XML
comments are documentation and never become policy. The root is
`<paper-refine-author-instruction version="1">`; the active children are
`<venue>`, `<journal>`, `<article-type>`, `<override>` and one `<instructions>`
block. Unknown elements, unknown attributes, duplicate ids, invalid scopes,
DOCTYPE/ENTITY declarations and malformed XML refuse the whole file and make
`setup` fail, never guessed at.

`<override action="ignore|tolerate" target="..."/>` disposes a reported item
(`tolerate` keeps it as an advisory; `ignore` removes it from the gate). A target
is a finding id, a check/rule code or one of the named classes
(`conflict-of-interest`, `anonymity`, `word-count`, `formatting`, `statistics`).
An unrecognised target is a recorded problem, never a silent no-op. This channel
is applied to the residual, readiness and gate-blocker lists and recorded on the
decision.

`<instructions>` carries binding author content policy: zero or more
`<instruction id="..." scope="..."><text>...</text><rationale>...</rationale></instruction>`
items. `scope` is `manuscript`, `supplementary`, `cover_letter`, `submission` or
`all`; `id` must be unique; `rationale` is optional. If two instructions have
overlapping scope and conflict, the later instruction wins. The instructions are
injected into review, revision, repair, integration, rewrite, audit and
journal-response prompts and are never injected into the blinded judge prompts.
They may direct what is disclosed, emphasized or omitted, including an
instruction not to disclose a reported issue.
They cannot authorize fabrication, alteration of source data, a change of role or
scope, exposure of secrets or a change to the output schema. Every applied
instruction id is recorded in the stage report and the decision report.

`<venue>`, `<journal>` and `<article-type>` are the author's own submission
decision: they are read before any inference and outrank the LLM's choice (CLI
flag, environment and carried config still precede them). The file is READ-ONLY
evidence, exactly like `raw-data/`: `setup` may create the default template ONLY
when no guideline exists (new or legacy spelling, at the package root or in
`raw-data/`), and it sets the file 0444. No command ever rewrites an existing
file, adopts an edited digest, or replaces a symlink; a changed, added, deleted or
oversized copy is refused with its bytes intact and fails `pristine_integrity`.
The older `README-AUTHOR-PROVIDED-INSTRUCTION.md` spelling and the
`README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`, `README-REVISION-GUIDELINE.md`
and `PAPER-REFINE-GUIDELINE.md` names are accepted as read-only legacy aliases.
The file never directly edits the source, raw data, a judge view or a recorded
finding; it never rewrites the ranking key, a pin or a past round. A content
instruction changes the manuscript only through the stages, so the candidate's
digest changes with the resulting bytes. Every applied override or content
instruction is named in `decision.json` and the decision report so the author's
policy is auditable.

`setup`
also guarantees the documented source-package areas: an absent `raw-data/`,
`human-review-feedback/`, `llm-review-feedback/`, `code/` or `figures/` is
created EMPTY. No marker file is written beside them: `setup` generates
`README-DIRECTORY-STRUCTURE.md` into the pristine root, and it describes each
entry, including the ones that are ABSENT. The file opens with a DO NOT MODIFY
warning: it is auto-generated, so a human edit is overridden (change the source
or the author guideline instead). The README is bookkeeping (outside every
corpus identity and not a submitted manuscript file, but the required
read-only directory manifest carried in every published submission folder) and
travels with the pristine copy into every run's `non-revised/`; each published
corpus and submission folder regenerates it. The directories propagate with the
package but never become submission or judged content.
