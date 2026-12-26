# Review coverage and delivery

The pipeline's hand-off marker has ONE spelling, `[AUTHOR_TO_COMPLETE: ...]`. The
legacy space-separated spelling is rewritten to it on read, so a package that carries
it is migrated rather than losing every marker; the pipeline writes only the
canonical form.

## Rule 8.

**Give each defect-seeking role access to every inspectable defect class within its mandate.
Record categorical gaps and their prerequisites.** A defect that a
finding-filing role finds is classified and evidenced the same way whichever of those roles found
it. Apply the full-corpus requirement to full-scope review. For a scoped run, identify the
selected review surface and preserve the recorded exclusions.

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
* In a full-scope review that has at least one revision arm and is not replaced by a journal mode,
  the two review roles are OPEN-ENDED and
  their object is the whole inspectable corpus, not a recorded checklist. The guided review
  surfaces every problem, including prose quality and every issue a rewrite could fix; a defect no
  recorded check owns is filed as an X-* finding, and its discovery round is an open-ended second
  sweep that reads the review's own artifacts as well as the corpus. The cold-start review is given
  no checklist, class list, seeded candidate inventory or scope restriction and files any problem
  on its own judgment. A scoped review surface narrows the object to the selected surface and
  records the exclusions (rule 8); a `formatting-writing` review scope runs no split review B and
  no cold-start review. A journal mode that replaces the general review uses the
  admitted concern ledger and records its gaps (rule 1). A round with no revision arm plans no
  guided, cold-start or review-finding-filtering stage. An audit that disposes those
  findings judges them against the producing role's mandate and never drops one merely because no
  recorded rule or check id names it. Every downstream consumer (review-finding filtering,
  revise, integrate, the revision audits and the champion audit) treats a free-form-class X-*
  finding as a first-class finding and reconciles it by id.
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
  chance in that run but stays in the role's mandate. Restoring the prerequisite allows inspection
  in a later run.
* For n independent attempts on a persistent defect, each with detection probability at least p,
  the chance of missing it every time is at most (1 − p)^n. Separate sessions alone establish
  neither independence nor a measured lower bound. In particular, the cold-start review and the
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
  session's detection list: detection lists may differ, and their variation alone does not establish independence. The auditor's agreement is a DISPOSITION (uphold, or drop with evidence), so
  a drop is a legitimate outcome; and a judge's object is the comparison it received, so a defect
  outside it is another role's object, a named gap, or a defect in the PROMPTS. Silence from a role
  whose object did not contain a defect is neither agreement nor contradiction.
* Report the limits of coverage: a session that runs, examines and reports nothing has not
  proven the package clean. No output may present a completed review, audit or panel as an
  exhaustiveness proof, or claim that a class is outside the sampling frame or permanently has
  probability zero.

## Rule 9.

**No submitted manuscript file points at content the submission does not carry.** A submitted
document may refer by path only to content the submission itself carries. The generated
`README-DIRECTORY-STRUCTURE.md` is not a submitted manuscript file: it is the required
bookkeeping manifest carried in every published submission folder and archive, and its rows
describe present and ABSENT special entries by design; those rows are not submitted-manuscript
references. A path into an area or file the submission leaves out — the
analysis code when it does not ship, the author's own `README*.md`/`README*.txt` files, the raw
data, the review feedback, the pipeline's own bookkeeping and scratch — is a reference the reader
can never resolve, so it is a defect in the submitted file, never a nuance of packaging. A citation
of external literature, a public dataset or a DOI is not such a path: it is named in the submission
itself, and rule 3 governs whether the venue requires it.

The areas are not one kind: raw data and review feedback stay read-only inputs under rule 2, never
revised and never submitted; the analysis code is revision content, revised and evaluated like any
other file but the TOP-LEVEL `code/` area is never part of the assembled submission (the path-prefix
policy governs; a directory named `Submit-code/` is ordinary package content and ships); the
author's README files
are carried by the corpus and never submitted. (`Submitted` means the assembled journal submission, not the
published corpus: the corpus's pre-increment content is the judged corpus under rule 5 and may
carry the analysis code and the read-only evidence areas the submission omits.) The rule binds one direction only — the
submitted side is aligned with what actually ships, and an excluded area is never widened, edited or
extended so that a dangling reference appears to resolve.

## Rule 10.

**Output is not certification.** `corpus_<root name>-0x<digest12>/` is written whenever a
publishable champion corpus exists — a champion or pin on disk, a non-empty corpus, and, when the
pin records a digest, a corpus digest that matches it — and its sibling
`corpus.readme.md` records, when publication reporting completes, the certification verdict or the reason
no package was published. Neither means the decision passed. `decide` refuses
`--unlink-zotero-fields`: the corpus copy's pre-increment judged content must match the champion
pin, and a post-pin flatten would publish different content (that refusal names the reason and the
pre-run route). The only permitted post-pin step for the judged payload is the generation-counter
rename and its reference repointing: the first positive integer among the second and third
dash-separated words advances by one (leading-zero width preserved), unless that integer belongs to
a date run (`YYYY-MM-DD` or `YY-MM-DD`), the references are repointed,
and the pre-increment digest is the judged identity. Figures, tables, data files and `raw-data/` keep their numbers. Request field flattening
before `run` with
`format_policy.unlink_zotero_fields` (or its compatibility key
`format_policy.unlink_zotero_fields_at_publish`), so every candidate is flattened before it is
scored.

When there is no publishable champion corpus the directory is not written, the sibling readme says
why, and no unjudged bytes are presented as the champion. Certified means the panel was complete,
the champion re-derives from the panel's raw ledger, anti-regression rule, digests and incumbent
identity under rule 6, the
evidence is unchanged, and the enabled gates are clean. Certification is a verdict on the integrity
of that decision, not a claim that the package is clean: a certified round whose guided review was
replaced by a named gap is reported with that gap in the verdict and the report, and no output calls
such a round clean. The delivered label says so on two lines: `Decision: VERIFIED` (or
`PROVISIONAL` / `BLOCKED`) beside `Submission: READY` / `NOT READY` / `NOT ASSESSED`, so neither
word has to carry both meanings. The JSON key `certification` and its `certified` field keep their
historical names for one release; `certification.integrity` carries the same verdict under its
2026-12-13 name. A post-repair verification record that leaves an unrepaired defect withholds the repaired candidate and is reported with the round's decision on the pre-repair candidate, as an author warning/advisory; on the champion-audit chain, author-work blockers are advisory and do not withhold a repaired champion (rule 1C). A separate failed acceptance or certification
gate retains its own effect. A skipped integrity check is reported as skipped. Provisional and blocked results stay
labelled and are never presented as a signed answer. The report and the run/decide logs carry the
raw pairwise defect matrix (target-vs-opponent rows, judge columns, one cell per judge) and, when a
champion/audit pair panel ran, its separate pre/post table and pairwise matrix. Those separate
panels are not merged into the main field's tables; their scores are pair-relative.

**Readiness is judged on what is submitted.** `corpus.readme.md` lists the
package-level findings the submission still owes, and the submitted set is every carried path
whose OWN file name or ANY directory on its path, RELATIVE TO THE FOLDER THAT HOLDS
`README-DIRECTORY-STRUCTURE.md`, starts with `submi` (the path-prefix policy: a
`submission/` directory ships its whole subtree; a README declaration cannot widen or narrow it,
and a package with no such path has an empty submission that the assembly refuses). The machinery
exclusions below take precedence: a `submi*` path component inside a top-level evidence or `code/`
area, inside a previous `journal_submission/` tree, or in any `work/` directory does not make
that path submitted. Top-level
`raw-data/`, the feedback areas (including a renamed `.disabled`/`.off` area), `code/` and a
previous `journal_submission/` tree, a `work/` directory at ANY depth (stage scratch), the
pipeline's bookkeeping and every `README*.md`/`.txt` are machinery and never ship
as submitted manuscript content; the generated `README-DIRECTORY-STRUCTURE.md`
directory manifest is the one required bookkeeping file every published
submission folder must carry (AGENTS.md), excluded from the submitted manuscript
set but present in the folder and its archive as that read-only manifest.
For a pre-migration package with no `submi*` path the internal scans keep the legacy
README-declaration fallback (or every carried file when no README declares a set), but the
assembly never does. A package self-consistency finding that names a file in a READ-ONLY EVIDENCE area (the pristine
`raw-data/` or a review-feedback directory) is real and stays in the report, but it is ADVISORY:
that file is not uploaded, so it cannot gate "submission-ready" beside the findings that name a
submitted document. The count of evidence-only findings is recorded (`readiness.evidence_only_findings`)
so the advisory class cannot be mistaken for a clean scan.
