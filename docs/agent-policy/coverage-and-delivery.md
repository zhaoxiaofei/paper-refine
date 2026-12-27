# Review coverage and delivery

The hand-off marker has ONE spelling, `[AUTHOR_TO_COMPLETE: ...]`. The legacy
space-separated spelling is migrated on read; the pipeline writes only the canonical form.

## Rule 8.

**Give each defect-seeking role access to every inspectable defect class within its mandate.
Record categorical gaps and their prerequisites.** A finding is classified and evidenced the same
way whichever role found it. Apply full corpus scope to full-scope review; identify and preserve
exclusions for scoped runs.

* Full-scope review and enabled cold-start review take the ENTIRE round corpus as their object:
  every file the base carries (submitted documents/files, the analysis code when the corpus
  carries it, every assigned evidence area), their relationships, and packaging. A carried file the
  submission omits is still in that object. A journal mode replacing general review uses the
  admitted concern ledger and records every uncovered class as a gap. Other roles own the objects
  their design gives them; no rule, scan scope, prompt or gate may narrow those objects to hide a
  class. A class outside one role's object is inside another's, is a recorded gap, or (when no
  role/gap reaches it) is a defect in the PROMPTS.
* In a full-scope review with a revision arm not replaced by a journal mode, guided and cold-start
  review are OPEN-ENDED: the guided review surfaces every problem, including prose quality and
  rewrite-fixable issues; uncovered defects are X-* and discovery is an open-ended second sweep.
  Cold-start gets no checklist, class list, seeded inventory or scope restriction. A scoped surface
  narrows the object and records exclusions; a `formatting-writing` scope runs no split review B or
  cold-start review. A journal mode uses the admitted concern ledger and records gaps. A round with
  no revision arm plans no guided, cold-start or review-finding-filtering stage. Audits judge
  findings against the producer's mandate and never drop one for lacking a check id. Every
  downstream consumer (the `DISPOSITION` filtering stage, revise, integrate, revision audits,
  champion audit) treats a free-form-class X-* finding as first-class and reconciles it by id.
* No rule may hide a defect by construction: a partial scan, trimmed reach or a filter that drops a
  class before review without recording it is a pipeline defect. An instruction may be PAGED (the
  `medium` profile writes it into `INSTRUCTIONS/PROFILE_RULES.md` in the session sandbox and points
  at it) without narrowing reach; an instruction that is DROPPED is a narrowing. A journal
  pre-filter with silent exclusions is that defect; one with every excluded class recorded as a gap
  is not. This forbids shrinking reach, never fixing precision. Scoping to a legitimate surface
  (formatting over submitted documents, word count over submitted prose, never read-only evidence)
  is not narrowing while skipped-area classes stay covered by other passes or are recorded gaps.
* An unclosable categorical gap (missing tool, unopenable rendering, missing dataset) is recorded
  with the unexamined classes and the condition that restores inspection. The gap is a fact about
  that run, not a licence to narrow the object; a blocked class remains in the mandate.
* For n independent attempts each with detection probability at least p, the miss chance is at most
  `(1 − p)^n`. Separate sessions alone prove neither independence nor a lower bound. Cold-start and
  the judge's discovery pass read their object cold; the round's review reads cold toward
  current-round sessions but reconciles the prior frozen list, a dependent input. External feedback
  turned into concerns is that review's object, not another session's findings. Successive sessions
  vary entry points, orderings and enumerations. A role acting on another's rows receives them as
  rows to dispose, fix or reconcile, never as a substitute for examining its mandate.
* A finding travels with the same tier and severity (rule 6) and evidence another session can
  re-run: location, verbatim quote or repeatable computation. A finding no other role can verify is
  not yet a finding. An audit observation travels only as a read-only `prior_audit/UNRESOLVED.md`
  input.
* Deterministic agreement between roles is required of the scale and evidence, NEVER of one
  session's detection list. An auditor's agreement is a decision (uphold or drop with evidence),
  so a drop is legitimate; a judge's object is the comparison received. Silence from a role whose
  object lacked a defect is neither agreement nor contradiction. A session that reports nothing has
  not proven the package clean; no output may present a completed review, audit or panel as an
  exhaustiveness proof.

## Rule 9.

**No submitted manuscript file points at content the submission does not carry.** A submitted
document may refer by path only to content the submission itself carries. The generated
`README-DIRECTORY-STRUCTURE.md` is the required bookkeeping manifest in every published submission
folder and archive; its present/absent rows are bookkeeping, not submitted-manuscript references. A
path into an excluded area or file — analysis code when not shipped, author README files, raw data,
feedback, pipeline bookkeeping or scratch — is an unresolvable reference and a defect in the
submitted file. A citation of external literature, a public dataset or a DOI is not such a path;
rule 3 governs venue requirements for it.

Raw data and review feedback remain read-only inputs under rule 2, never revised or submitted. The
analysis code is revision content, but the TOP-LEVEL `code/` area is
never part of the assembled submission (the path-prefix policy governs; a directory named
`Submit-code/` is ordinary package
content and ships). Author README files are carried by the corpus and never submitted. The rule is
one-directional: align the submitted side with what ships; never widen, edit or extend an excluded
area to resolve a reference.

## Rule 10.

**Output is not certification.** `corpus_<root name>-0x<digest12>/` is written whenever a
publishable champion corpus exists (champion or pin on disk, non-empty corpus, and a matching
digest when the pin records one); its sibling `corpus.readme.md` records the certification verdict
or why no package was published when reporting completes. Neither means the decision passed. The
published directory carries just its read-only author guideline, the required
`README-DIRECTORY-STRUCTURE.md` and the embedded venue record; state-revealing files such as change
history and author-to-complete/author-todo stay out of it. `setup` moves state-revealing bookkeeping
out of `non-revised/` into `<root>/reports/source-excluded/` (and change history is a sibling), so a
later round's agents do not read submission state. Bookkeeping is excluded from the judged corpus
identity and from the submitted set.
`decide` refuses `--unlink-zotero-fields`: the corpus copy's pre-increment judged content must match
the pin, and a post-pin flatten would publish different content (the refusal names the reason and
pre-run route). The only permitted post-pin step for judged payload is the generation-counter
rename (first positive integer among the second and third dash-separated words advances by one,
leading-zero width preserved, unless it is a date run `YYYY-MM-DD`/`YY-MM-DD`) and reference
repointing; publication also compiles a PDF that is absent from the pin for an editable source it
carries. That render is a new derived deliverable, not judged content: the source and every judged
byte stay unchanged, and the pre-increment digest remains the judged identity. Figures, tables, data
files and `raw-data/` keep their numbers. Request flattening before `run` with
`format_policy.unlink_zotero_fields` (or compatibility key
`format_policy.unlink_zotero_fields_at_publish`) so every candidate is flattened before scoring.

When there is no publishable champion corpus, the directory is not written, the readme says why,
and no unjudged bytes are presented as champion. Certified means the panel was complete, the
champion re-derives from the raw ledger, anti-regression rule, digests and incumbent identity under
rule 6, evidence is unchanged, and enabled gates are clean. Certification is a verdict on the
integrity of that decision, not a claim that the package is clean: a certified round with a named
gap reports that gap, and no output calls such a round clean. The delivered label uses two lines:
`Decision: VERIFIED` (or `PROVISIONAL`/`BLOCKED`) beside `Submission: READY`/`NOT READY`/
`NOT ASSESSED`. The JSON `certification`/`certified` names remain for one release;
`certification.integrity` carries the same verdict. A post-repair verification record that leaves an
unrepaired defect withholds the repaired candidate and is reported on the pre-repair candidate as
an author warning; on the champion-audit chain, author-work blockers are advisory (rule 1C). A
separate failed acceptance or certification gate keeps its effect; skipped integrity checks are
reported as skipped. Provisional and blocked results stay labelled, never signed. Reports and logs
carry the raw pairwise defect matrix and each separate pre/post panel's table and matrix. Pre/post
pair panels compare an audit's pre-repair and post-repair bytes after an accepted byte-changing
repair: revision, conform, rewrite and integrate panels require `on-with-both-judged` and are
report-only (revision reuses main-field judges; the others judge the pair separately), while the
champion panel is the post-repair champion judge that can decide the repaired champion. Panel rows
never enter the main field's tables.

**Readiness is judged on what is submitted.** `corpus.readme.md` lists package-level findings the
submission still owes. The submitted set is every carried path whose OWN file name or ANY directory
on its path, RELATIVE TO THE FOLDER HOLDING `README-DIRECTORY-STRUCTURE.md`, starts with `submi`
case-insensitively (a `submission/` directory ships its whole subtree, including a `Submit-code/`
directory; a README declaration cannot widen or narrow it, and no such path means an empty
submission the assembly refuses). Machinery exclusions take precedence: a `submi*` component inside
a top-level evidence or `code/` area, a previous `journal_submission/` tree, or any `work/`
directory does not submit that path. Top-level `raw-data/`, feedback areas (including renamed
`.disabled`/`.off`), `code/`, a previous `journal_submission/` tree, any `work/`, pipeline
bookkeeping and every `README*.md`/`.txt` are machinery. The generated
`README-DIRECTORY-STRUCTURE.md` directory manifest is the ONE required bookkeeping file every
published submission folder carries; it is excluded from the submitted manuscript set but present in
folder and archive as that read-only manifest. A pre-migration package with no `submi*` path keeps
the legacy README-declaration fallback internally, but assembly never does. A self-consistency
finding naming a file in a READ-ONLY EVIDENCE area is real but ADVISORY: that file is not uploaded,
so it cannot gate "submission-ready" beside submitted-document findings. The advisory count is
recorded (`readiness.evidence_only_findings`) so it cannot be mistaken for a clean scan.
