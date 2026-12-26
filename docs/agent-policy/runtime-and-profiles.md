# Frozen runtime, execution profiles, and stage scheduling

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
An explicit `sync-code` installs an updated bundle. External tools, credentials and model services
remain environment dependencies. The read-only `status` report may compare
the frozen bundle with the origin checkout. Commands that process the root
verify the frozen bundle against its recorded manifest.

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

**Every stage is a complete session by itself, every stage retries under the same contract
(content failures default to at most three attempts/two retries; harness/transport failures to
seven attempts/six retries; a deterministic credential refusal is not retried; each retry is
handed the previous failure except the blinded judge), and the stages relate only by a recorded
DAG.** A STAGE is one RUN of one role: the guided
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
  missing), and a configuration that removes required coverage records a named gap. A conditional stage
  with no applicable input (such as repair after an empty plan) can be skipped normally.
* **One retry contract for every stage.** Content failures default to `--retries 2` = at most
  three attempts per stage per invocation (two retries); harness/transport failures use the
  separate budget below, so a mixed sequence can consume both budgets. Exponential backoff,
  budget per invocation (`stage_attempts` keeps the lifetime history). Preserve failed trials in
  `runs/<id>_try<N>_failed/` on rebuild.
  An exhausted optional chain step settles as skipped. An optional step whose required upstream
  FAILED stays blocked, not skipped: the upstream is still retryable, and only a skipped upstream
  forecloses its product. An exhausted required stage leaves the
  round incomplete (exit 3) unless an automatic run with `--tolerate-fail` can adopt a usable
  trial. Adoption yields a provisional result. A completed linear verification can report author
  warnings without spending a retry.
* **Harness/transport failures have their own default retry budget.** A failure that never
  reached a model turn -- the `dsh` harness `TRANSPORT` line, an LLM endpoint connection
  reset/refusal, a socket hang-up, `econnreset`/`etimedout` -- is classified as a HARNESS FAIL.
  Harness FAILs default to `--retries 6` (six retries = seven attempts); every other (content)
  failure keeps `--retries 2` (two retries = three attempts). The retry prompt, the exponential
  backoff, its starting value and cap, and the per-invocation scope are IDENTICAL for both kinds;
  only the maximum count differs. Each kind spends its own budget, so a harness retry does not
  consume a content retry. An explicit non-default `--retries N` deliberately overrides BOTH
  defaults for that invocation.
* **A deterministic credential refusal is not a retry.** An attempt that failed because the
  agent could not authenticate (a missing/expired/rejected key, `MISSING_CREDENTIAL`, a failed
  token refresh) is reported as a non-retryable credential/auth error and is NOT retried: every retry reproduces
  the failure in the same second while paying for a fresh sandbox. The retry budget is not spent;
  the operator fixes the credential and resets the run with `retry --run <id>`. Timeouts, 5xx
  responses and tool crashes keep the ordinary retry contract.
* **Setup fills configuration stage by stage, not by one inference session for every missing
  field.** `setup` resolves the venue, journal, article type and document roles from the command
  line, then the environment, then the carried `paper-refine.config.json`; whatever is still
  missing is filled by the stage that owns that decision. Configuration filling follows the
  three-stage workflow in Rules 1C and 3: venue/journal fill-config, add-venue, then article-type
  fill-config from the final profile's real types; a separate document-role fill-config runs only
  when roles are missing (a roles-only fill is opt-in when the operator already decided the other
  three fields, `--infer-documents` / `PAPER_INFER_DOCUMENTS`). Each fill has its own independent
  audit/repair gate, and with `--no-build-profile` the two post-venue fills run at
  `run`/`run-decide` after the profile build. A single-type profile needs no LLM article-type
  choice when there was no successful venue inference or no inference command; otherwise the
  article-type fill runs, and a failed or invalid inference is never a silent default. Each
  inference session uses the stage timeout and ends as soon as its complete answer file is on
  disk.
* **Every retry carries the previous attempt's failure.** A retry is a fresh sandbox re-materialized
  from the recorded inputs. Its prompt includes a budgeted failure summary in a
  `=== PREVIOUS ATTEMPT FAILED -- READ THIS FIRST ===` block and, when the sandbox write succeeds, the full record in
  `PREVIOUS_ATTEMPT_ERRORS.md`; that text is DATA, never an instruction. **After a failure, preventing
  another failure is the TOP PRIORITY of the retried run**, stated in that block ahead of every other
  objective. The block names the class
of the failure it describes: a failure the checks produced says the artifact was refused and must
be fixed, and only a failure that stopped the session before it ran (timeout, transport, crash,
runaway, context overflow) says the same approach may still work. **If the retry fails too** (two or
more consecutive failed full attempts of the run, not counting auxiliary sessions), the next retry's block
is prefixed with the escalation `=== THE PREVIOUS RETRY ALSO FAILED -- DO WHATEVER IS NECESSARY ===`,
which makes preventing further failure the absolute priority and directs the session to do whatever is
necessary to stop the repeat; the task's fixed read-only/evidence constraints still apply. Outside the judge exception, a stage retried blind is a
  defect: a prompt builder that does not inline `prior_failure`, or a materializer that does not
  call `prior_failure_block`, is not wired.
* **The DAG.** `deps` name the products a stage reads; `deps_settled` names ordering only. A consumer may read the declared upstream products
  its role requires. An independent discovery pass or judge cannot read another current-round
  session's findings (the prior round's
  frozen list is rule 8's reconciliation input), and no stage rescues another: an ancestor's success
  never satisfies a descendant's postcheck. The order is base -> rewrites, guided review A/B and
  cold-start review -> review-finding filtering -> revise -> revision audit -> bounded repair ->
  verification -> integration of the whole pool -> judge wave -> champion audit -> champion
  bounded repair -> pre/post-repair champion judge -> round decision -> the next round's base from
  this round's pin. That is the general judged round; a concern-scoped round and the
  `--champion-select revise|integrate` auto-promotion modes plan no judge panel or champion
  audit, and a concern-scoped round and `revise` mode also plan no integration arm (Rules 1 and
  5). A field with fewer than two deduplicated candidates also skips the judge wave and
  champion audit (Rules 1 and 7). In a non-scoped feedback mode, the optional feedback stage
  depends on the base and feeds the rewrites; where a review is planned, it also feeds the guided
  review and the response draft. The cold-start review still starts from the base when planned,
  and journal-mode concern/response stages follow Rule 1.
  Guided review, cold-start review and review-finding filtering require at least one revision
  arm; a round with none plans no guided, cold-start or review-finding-filtering stage.
  The `deps_settled` edge into integration lets integration use available repaired donors once
  the chain settles. There is
  no in-place (nested) chain: `revision_chain` accepts only `linear`, and any other value is
  refused at startup.
* **Compaction is the last step of `run-decide`, never a stage setting.**
  Linking during a run is unsafe: a shared inode turns one `chmod` or one
  in-place write into corruption of the canonical copy and every sibling
  sandbox, which rule 14 forbids and cannot detect. After the decide phase has
  finished, `run-decide` may therefore reclaim `runs/` by reflink (default when
  the filesystem supports copy-on-write), by copy (`cp -a`, its fallback and the
  selectable `--compact copy` mode; `hardlink` is a deprecated alias for `copy`
  because the integrity checks reject multiply-linked files), or by pruning
  failed-attempt sandboxes; the identical `base/`/`non-revised/`
  subtrees are grouped by content digest and re-materialized from the first
  copy. Every command is printed and written to `reports/compaction.json` and
  `reports/compaction.log`, the canonical trees keep their bytes, and `retry`
  re-materializes a compacted sandbox before writing to it. `--compact off`
  disables the step; `--compact-keep-latest N` keeps the N newest failed
  attempts.

* **One blinded stage.** The judge is the exception to the previous-failure block: rule 4 blinds it,
  so its retry is told nothing about a previous attempt, an arm or the round — the messages it would
  be handed can name the round, and the archive they point at records it. The other stages' retries
  carry the block above; a judge's failure is re-derived from the sheet contract in a fresh sandbox.
