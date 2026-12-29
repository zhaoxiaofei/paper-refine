# Evidence and champion selection

## Rule 2.

**Facts are not a revision surface.** The operator's source, pristine copy, raw data and external
review feedback are read-only evidence; the working analysis code is revision content under rule 9,
and its source/pristine copies stay read-only. A read-only fact is never edited, dropped or extended
to make the manuscript look right, treated as prose, used as a word-count surface or scored as an
improvement. A value, measurement, count or identifier the base submitted sentence does not state
is a new fact, even when a read-only evidence area or a donor candidate carries it: the manuscript
does not append it, and an integration port does not turn it into a replacement. A donor's
author hand-off record is not part of the donor package, so it cannot clear the integration gate.
Either an existing value is corrected in place or the finding is carried to the package's manual
list with the exact value and its source; the content postcheck rejects an appended new fact.
External feedback stays read-only; a journal mode turns it into concerns, not a value
that can win a disagreement.

When sources disagree, the higher producer wins and, where a session's mandate reaches the change,
only a lower surface that is editable changes. The hierarchy, highest to lowest, is github/gitlab
code, local raw-data, local raw-code, figures, tables, main text, supplementary text; raw data is
a read-only source, so the editable manuscript surfaces are the levels below it, and a read-only
source never changes. GitHub/GitLab code outranks local raw-data; local raw-data outranks local
raw-code. A remote-code/local-data disagreement keeps data byte-identical and brings local raw-code
and the lower editable surfaces to the remote code; a local-raw-code/local-raw-data disagreement
keeps data byte-identical and brings local raw-code to the data, with lower surfaces following.
This is not an independent obligation to edit a conflict outside a session's admitted
scope: a concern-scoped reviser records it as `unable — outside admitted concerns`. A rewrite is a
diversity arm, not the correction surface: it preserves the base's conclusions and reports the
conflict.

## Rule 3.

**No rule the venue did not state.** A venue is a recorded rule set; a journal name alone is not. A
journal uniquely matching a shipped profile reuses it; multiple matches refuse. The pipeline has no
default venue for a new resolution. Venue, journal and article type resolve through ONE chain:
command line, environment (`PAPER_VENUE`/`PAPER_DEFAULT_VENUE`, `PAPER_JOURNAL`,
`PAPER_ARTICLE_TYPE`), the carried `paper-refine.config.json`, author guideline, profile default,
then an LLM, with `auto-infer` deferring to the next level. If nothing decides, fall back to
`generic` (no journal or venue rules) and say so. A profile-default value that the profile declares
is a source at its chain position; it is not a post-failure fallback. A legacy root whose
`pipeline_config.json` has no recorded venue key is the one backward-compatibility exception: it
keeps the pre-venue `nature-biotechnology` fallback and records a note; no new root assumes it.
Record the resolved venue, journal and type with source (`operator`, `env`, `corpus-config`,
`guideline`, `profile-default`, `auto-infer`, `generic-fallback`, `shipped-profile-match`,
`setup-build`, `pending-build`, `run-build` or `unset`). An uninstalled profile or unknown article
type is a failed inference, never a silent default.

An article type is measured only against its own limits. A conformance session may use general
academic conventions for presentation; only recorded venue rules can establish a venue violation.
An absent limit, caption rule, section or template requirement is a named gap; never hard-code a
journal, borrow another type's numbers, copy exemplar prose or invent a requirement. A class a
prompt does not name is not thereby excluded; an invented rule is a pipeline defect.

Configuration filling is three stages, each with an independent audit/repair gate that is OFF by
default: venue-mode `config-fill` infers venue/journal
only; add-venue resolves or authors the profile; article-type-mode `config-fill` then selects from
the FINAL profile's real types, with document roles filled separately when not already all
specified. Post-venue fills run after add-venue, or at `run`/`run-decide` for a deferred build. A
failed article-type fill refuses the command that runs it (setup, or `run`/`run-decide` for a
deferred build) rather than accepting an unaudited `profile-default`.
Champion audit, revision audit and review-finding filtering are on by default where staged
(`on-with-both-judged` for champion/revision); every other configurable write-stage audit uses
`--<stage>-audit on|off|on-with-both-judged`; explicit off is a named gap.

## Rule 4.

**Judgment is blind to provenance.** A judge sees the manuscript as an artifact, not a product: not
its agent, arm, round, prompt or prior session, and not another session's findings or discovery
list. It refers to a version only by an opaque content token. Raw data, code and admitted reviewer
concerns may appear only as anonymized evidence, never as a candidate label. The judge is the one
stage whose retry prompt carries no previous-attempt record (rule 13).

## Rule 5.

**The thing that was scored is the thing that wins.** A candidate's identity is its content digest;
the champion pin and next round's base are that digest's bytes, not a later cousin.
Content-identical candidates are one. The candidate digest covers the judged corpus: every judged
payload file the package carries, including analysis code when carried and carried read-only
evidence areas. Bookkeeping/instruction files excluded by the corpus rule (generated directory
manifest, carried `paper-refine.config.json`, read-only author guideline) are outside identity. The
published corpus's judged payload is produced by verifying its pre-increment bytes against the pin
and applying the one allowed post-pin generation-counter rename and reference repointing; the
pre-increment digest remains judged identity. The assembled journal submission is a derived,
narrower view; its file set is not a candidate and cannot win, and omitting a non-submitted area
does not change the digest. A panel win requires a judged version.

For a competitive round, operator `--champion-select` auto-promotion is a provisional hand-off, not
a judged win. It may pin and publish selected bytes as the next round's provisional base, but the
decision must say `provisional: true` and `certified: false`, its label must read
`AUTO-PROMOTED — PROVISIONAL (NOT JUDGED)`, and it is never reported, ranked or certified as a panel
result. Auto-promotion plans no judge panel or champion audit; `revise` plans no integration arm,
while `integrate` promotes that round's integration arm. A concern-scoped round records that its
champion was not judged and why, never presenting the revision as a panel result.

## Rule 6.

**There is one ranking function, and it is pure.** Every scored defect uses six tiers (correctness,
preservation, completeness, consistency, writing, formatting) and three severities (critical, major,
minor); a newly noticed phenomenon is mapped onto that scale, never a seventh class. Given the panel
ledger, recorded `--vs-original-rule`, digests and incumbent identity, the champion is a pure
function of those inputs. Self-reported totals, conflict notes and triage annotate; they never
replace inputs.

Before the order key, a fresh non-incumbent arm failing the recorded anti-regression rule is
ineligible and ranks below every eligible arm; the incumbent is exempt and its identity comes from
the orchestrator, not a judge label. The champion decision applies retention only when the full
numeric key ties: with an incumbent, a non-incumbent leader and exactly equal (median, mean, burden,
IQR), keep the incumbent; otherwise the order-key leader wins. The order key for every candidate
including the incumbent is median descending, mean descending, raw severity burden ascending, IQR
ascending, then content digest. Burden is `#critical + (1/4 + eps) * #major + (1/16 + eps) * #minor`
from non-deduped judge-authored rows. Missing census evidence is worse than measured evidence, never
zero. The old `defects@K` comparator and defect floor are retired; other reported metrics are never
ranked.

A comparison's `introduced` row names the TARGET version's defect and its `resolved` row names the
OPPONENT version's defect. Every row is counted against the version whose defect it names, never
against the other side: `own` is such a row filed where that version was the comparison's target,
`peer` is such a row filed where that version was the comparison's opponent. The orchestrator
assigns the label after sheets exist; it is not provenance shown to the judge, and the judge never
sees another session's findings.

## Rule 7.

**No role grades its own homework.** The writer does not score; audits and `DISPOSITION` sessions
neither score nor select; the bounded repair is a revision role and never selects; the scoring
result selects the champion under rule 6. A candidate changed by bounded repair is a new artifact.

In a judged general round with at least two deduplicated candidates, one judge role is exercised by
one or more independent judge sessions. The panel runs after bounded repair when a bounded repair
runs, and after integration when staged, and scores the field. Concern-scoped and auto-promoted
rounds stage no panel; fewer than two candidates is not judged. In the linear chain, original
revision `a{k}` and accepted repair `a{k}r` both enter the field. Each distinct digest gets an
opaque label. When no bounded repair runs, or the plan is empty, the arm’s revised version is its
only candidate. A verification failure with unresolved planned rows or blocked work
withholds the repaired candidate; the reasons are author warnings, and verification neither
re-plans nor reopens repair. For the champion-audit chain, author-work blockers are advisory and do
not withhold a repaired champion (rule 1C); only unresolved repairable rows or a repair-introduced
regression do. A clean verification leaves it on the panel. Content-identical bytes are one
candidate, even across arms. Bookkeeping repair does not edit the manuscript. A concern-scoped
revision stays inside admitted concerns; an unscoped rewrite is a different mode. Adding a journal
mode must not change a root's behavior when no journal mode is on.

## Manual overrides (`README-AUTHOR-PROVIDED-INSTRUCTION.xml`)

The source package (top level, parent of `raw-data/`, or inside `raw-data/`) may carry this
READ-ONLY XML data file, the author's submission decision, gate-override and content-policy file.
XML comments are documentation, never policy. The root is
`<paper-refine-author-instruction version="1">`; active children are `<venue>`, `<journal>`,
`<article-type>`, `<override>` and zero or one `<instructions>`. All children are optional:
omitting `<venue>`, `<journal>` or `<article-type>` leaves that field to the next resolution level
(auto-infer), and omitting overrides or the instructions block applies nothing. A present setting
element with no text still fails; unknown elements/attributes, duplicate ids, invalid scopes,
DOCTYPE/ENTITY declarations and malformed XML refuse the file and make `setup` fail.

`<override action="ignore|tolerate" target="..."/>` disposes a reported item: `tolerate` keeps it
advisory, `ignore` removes it from the gate. A target is a finding id, check/rule code or named
class (`conflict-of-interest`, `anonymity`, `word-count`, `formatting`, `statistics`). Unrecognised
targets are recorded, never silent. This applies to residual, readiness and gate-blocker lists and
is recorded on the decision.

`<instructions>` carries binding content policy: zero or more
`<instruction id="..." scope="..."><text>...</text><rationale>...</rationale></instruction>` items.
`scope` is `manuscript`, `supplementary`, `cover_letter`, `submission` or `all`; `id` is unique;
`rationale` is optional. Overlapping conflicting instructions use the later one. They are injected
into review, revision, repair, integration, rewrite, audit, disposition and journal-response
prompts, never blinded judges. Binding content instructions take precedence over every other
instruction in these policies, including finding-only edit limits and preservation mandates; where
one conflicts with a finding, reviewer comment or general recommendation, the author instruction
controls. They may direct disclosure, emphasis or omission, but cannot authorize fabrication,
source-data alteration, role/scope change, secret exposure or output-schema change. Every applied
id is recorded in stage and decision reports.

`<venue>`, `<journal>` and `<article-type>` are the author's own submission decision: read before
inference and outranking the LLM choice, while CLI, environment and carried config precede them.
The file is READ-ONLY evidence: `setup` creates the default template only when no guideline exists
(new or legacy spelling, package root or `raw-data/`) and sets mode 0444. No command rewrites an
existing file, adopts an edited digest or replaces a symlink; a changed, added, deleted or oversized
copy is refused with bytes intact and fails `pristine_integrity`. The older
`README-AUTHOR-PROVIDED-INSTRUCTION.md` and `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`,
`README-REVISION-GUIDELINE.md` and `PAPER-REFINE-GUIDELINE.md` names are read-only legacy aliases.
The file never directly edits the source, raw data, judge view, recorded finding, ranking key, pin
or past round. A content instruction changes the manuscript only through stages, so the candidate
digest changes with the bytes. Every applied override or instruction is named in `decision.json`
and the decision report.

`setup` guarantees documented source areas: absent `raw-data/`, `human-review-feedback/`,
`llm-review-feedback/`, `code/` and `figures/` are created EMPTY. No marker file is written beside
them: `setup` generates `README-DIRECTORY-STRUCTURE.md` into the pristine root, describing each
entry including ABSENT ones and opening with a DO NOT MODIFY warning. It is bookkeeping (outside
corpus identity, not a submitted manuscript file, but the required read-only manifest in every
published submission folder) and travels with `non-revised/` into every run; published corpora and
submission folders regenerate it. These directories propagate; a populated area is carried into the
judged corpus under rule 5 and is subject to the submission rules in rules 9–10. An empty
placeholder adds no judged content.
