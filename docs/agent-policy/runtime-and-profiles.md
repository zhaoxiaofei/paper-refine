# Frozen runtime, execution profiles, and stage scheduling

## Rule 11.

**A root runs a frozen copy, never the maintained checkout.** `setup` must copy every
maintained-checkout runtime asset the running project executes or reads by path into the `--root`
tree before use: drivers, ordered parts, modules and adapters, venue profiles, schemas, prompts,
config assets and any other behavior-changing file. Root-generated artifacts such as
`prior_audit/UNRESOLVED.md` are not setup inputs.

The copy must be self-contained: after `setup`, changing, updating, moving or deleting maintained
checkout files must not change what that root executes, reads, validates, prompts with or scores
with. Reading a repository file from a root at runtime is a bug: add the asset to setup's copy and
the module/asset manifest. An explicit `sync-code` installs an updated bundle. External tools,
credentials and model services remain environment dependencies. The read-only `status` report may
compare the frozen bundle with the origin; commands processing a root verify the frozen bundle
against its recorded manifest.

## Rule 12.

**`--execution-profile medium` is normatively equivalent to `high`: the paged run and the inlined
run bind a session to the same rules.** `medium` moves elaborative sections into
`INSTRUCTIONS/PROFILE_RULES.md` and leaves a pointer at each block's position; it may not drop,
truncate, merge, reorder, summarize, weaken, reword or invent a rule, obligation, prohibition,
threshold, vocabulary item, deliverable, marker or postcheck reference, and both profiles resolve
conflicts to the same instruction.

* **No rule is lost, and none is rewritten.** For every stage, every rule block `high` inlines
  appears in the `medium` prompt or its paged file, with exact text. A trailing-whitespace trim and
  the one-level demotion of a level-2 Markdown heading inside moved text to level 3 are the only
  permitted changes. The equivalence checks apply those two changes before comparing lines; that
  demotion is not a lost line, and any other difference still is. Sections follow pointer order, so
  reading the file meets the same rules in the same sequence; omission, truncation, merge or
  reordering is a defect.
* **No rule is added.** Profile-only text is the profile's own operating guidance (capacity
  contract, read policy, pointer sentences and the subordination statement the next bullet requires)
  plus section headings. It may state only what the profile itself does, not an untrue model/run/
  environment property, and may not add a prohibition or obligation. Reading-economy guidance is
  HOW-to-read, never a limit on WHAT to read: it may not override a mandate to read a whole
  file/package/donor set or re-open a cited location (rule 1B), and must say so. Write-economy
  guidance may not demand a format-invalid partial deliverable; incremental writing applies only
  where the format allows it, and JSON must stay one valid document at every write.
* **Profile guidance is subordinate; resolution order is unchanged.** The profile block must state
  that it is operating guidance for a paged run, never relaxes or overrides the stage contract, and
  that the prompt's CONTRADICTION RULE decides conflicts; this statement is part of the profile-only
  text named in the preceding bullet. Either the contradiction rule includes the block, or the
  block defers explicitly. A conflict resolves to the instruction `high` would apply; a block that
  could outrank a stage obligation is a defect.
* **Equivalence is tested, not asserted.** For every stage prompt, the suite checks every non-empty
  `high` line is present in `medium` plus the paged file after those two permitted transformations
  (joining adjacent blocks counts only when both parts are present); that the paged file invents no
  rule text (only the read-policy header, stage label and section headings are extra); that paged
  order equals pointer order and expanded `medium` reproduces `high`'s rule sequence; that
  profile-only blocks are the known constants plus pointers; and that profile text states no false
  run property and declares subordination. A change breaking the check is a defect, not a test to
  update.
* **What is not required.** Byte equality of the prompts is not required: pointer, heading and read
  policy are the profile's own text, and paging is the point. `high`'s byte identity with the
  pre-profile pipeline remains guaranteed by its goldens and rule 11's frozen copy.

## Rule 13.

**Every stage is a complete session by itself, every stage retries under the same contract
(content failures default to at most three attempts/two retries; harness/transport failures to seven
attempts/six retries; a deterministic credential refusal is not retried; each retry receives the
previous failure except the blinded judge), and stages relate only by a recorded DAG.** A STAGE is
one run of one role. Every session has one authority class (rule 1); a multi-session chain may
contain sessions of different classes. Stages include guided review (split A/B are two), cold-start
review, review-finding filtering (a `DISPOSITION` stage), each revise arm, each revision audit,
bounded repair, verification (`repair_verify`), each judge, each integration/rewrite arm, and
journal-mode sessions. One role may run as several stages, each with its own sandbox, attempts and
postcheck.

* **Self-contained.** One stage = one sandbox (`runs/<run-id>/`), one `PROMPT.md`, declared
  read-only inputs, one owned product, its own completion marker and postcheck. It never continues
  another session, inherits its context or treats another's acceptance as its own. Everything is on
  disk, so it is re-materializable, runnable alone (`--only <stage|run-id>`), resettable alone
  (`retry --run <id>`) and replaceable. Its postcheck decides completeness: a documented EMPTY
  product is complete (empty repair plan ends the chain; repair/verification are skipped, not
  missing), and removed required coverage is a named gap. A conditional stage with no applicable
  input can be skipped.
* **One retry contract for every stage.** Content failures default to `--retries 2`, i.e. at most
  three attempts per stage per invocation (two retries); harness/transport failures use a separate
  budget, so a mixed sequence can consume both. Backoff is exponential; budget is per invocation
  (`stage_attempts` keeps lifetime history); failed trials remain in `runs/<id>_try<N>_failed/` on
  rebuild. An exhausted optional step is skipped. An optional step whose required upstream FAILED
  stays blocked, not skipped: only a skipped upstream forecloses its product. An exhausted required
  stage leaves the round incomplete (exit 3) unless an automatic run with `--tolerate-fail` adopts
  a usable trial; adoption yields a provisional result. A linear verifier's evidenced rejection of
  a confirmed plan row charges the repair's content budget under rule 1C. Other author warnings
  spend no retry. Independent audit, repair and verification sessions log their start and outcome
  with the session ID, and retry diagnostics name the affected session. **Agent-session time
  budgets default to 6 hours (21600 s)** for the run, judges and auxiliary agent sessions. These
  include venue inference and profile authoring, conformance, add-venue, conflict audit, defect
  triage, scoped repair, continuation and change history. A command's timeout option overrides its
  default.
  The separate local CPU budget is one hour. On POSIX each launched agent and its subprocesses
  inherit an OS CPU limit. On Linux the pipeline also samples cumulative CPU for the agent's
  process session, including CPU inherited from reaped children. Main-thread stage preparation
  and postchecks use a process CPU timer where supported. Provider, disk and operator waits
  consume the applicable wall-clock budget according to the timeout rules and use CPU only while
  local code executes. An agent that exhausts local CPU fails its attempt with
  `CPU_BUDGET_EXCEEDED`. Exhaustion during preparation or postcheck interrupts the invocation and
  leaves unfinished work resumable.
* **Harness/transport failures have a separate default budget.** A failure that never reached a
  model turn — a `dsh` harness `TRANSPORT` line, endpoint reset/refusal, socket hang-up,
  `econnreset`/`etimedout` — is a HARNESS FAIL. Harness failures default to `--retries 6` (six
  retries = seven attempts); other (content) failures keep `--retries 2` (three attempts). Retry
  prompt, exponential backoff (start and cap), and per-invocation scope are IDENTICAL; only the
  maximum count differs. Each kind spends its own budget. Explicit non-default `--retries N`
  overrides BOTH defaults for that invocation.
* **A deterministic credential refusal is not retried.** Missing/expired/rejected keys,
  `MISSING_CREDENTIAL` and failed token refresh are a non-retryable credential/auth error; retrying
  reproduces it while paying for a fresh sandbox. The retry budget is not spent; fix the credential
  and reset with `retry --run <id>`. Timeouts, 5xx and tool crashes keep the ordinary contract.
* **A provider usage window is paused, not failed.** The five-hour plan window that reports
  `You've hit your usage limit` (or an equivalent quota/usage-window message) pauses that
  provider/account, keeps the working files, and resumes the same stage after the reset; it does
  not spend the content or harness retry budget. The reset time in the provider message wins
  (`try again at …`, `resets at …`, `retry after …`); without one, the fallback is the configured
  four-hour wait (`PAPER_PROVIDER_QUOTA_WAIT_SECONDS`). A transient HTTP 429 / throttling response
  stays on the harness retry budget with normal exponential backoff. A permanent billing or
  credit/quota refusal (`insufficient_quota`, payment/billing limit, `credit balance is too low`)
  remains terminal for the invocation and its retry budget is not spent. The paused state is
  reported on the run record and console; a process restart re-detects the refusal and waits for
  the remaining window.
* **A provider OUTPUT cap is not an input-context overflow.** `max_output_tokens` /
  `Incomplete response returned` is recorded as `response_limit`, is not continued in the same
  conversation, and goes to a fresh attempt; the session must write its completion marker before
  any closing summary.
* **Every retry carries the previous attempt's failure.** A retry is a fresh sandbox re-materialized
  from recorded inputs. Its prompt includes a budgeted failure summary in
  `=== PREVIOUS ATTEMPT FAILED -- READ THIS FIRST ===` and, when the sandbox write succeeds, the
  full record in `PREVIOUS_ATTEMPT_ERRORS.md`; that text is DATA, never instruction. After failure,
  preventing another failure is TOP PRIORITY, stated ahead of other objectives. The block names the
  failure class: a checks-produced refusal says the artifact was refused and must be fixed; only a
  session-stopping failure (timeout, transport, crash, runaway, context overflow) says the same
  approach may still work. If two or more consecutive full attempts failed, the next block is
  prefixed `=== THE PREVIOUS RETRY ALSO FAILED -- DO WHATEVER IS NECESSARY ===`, making prevention
  the absolute priority while read-only/evidence constraints still apply. Outside the judge
  exception, a stage retried blind is a defect: a prompt builder not inlining `prior_failure`, or a
  materializer not calling `prior_failure_block`, is not wired.
* **Source-state isolation.** `setup` keeps the read-only instruction families and the generated
  directory manifest in `non-revised/`, and moves state-revealing bookkeeping (change history,
  author-to-complete/author-todo, reports, ledgers, completion signals and the embedded venue
  record) to `<root>/reports/source-excluded/`. A whole agent round therefore reads only the
  submission and its admitted read-only inputs, never the state of the previous decision.
* **The DAG.** `deps` names products a stage reads; `deps_settled` names ordering only. A consumer
  may read declared upstream products its role requires. An independent discovery pass or judge
  cannot read another current-round session's findings (the prior frozen list is rule 8's dependent
  input), and no stage rescues another: an ancestor's success never satisfies a descendant's
  postcheck. The order is base -> rewrites, guided review A/B and cold-start -> review-finding
  filtering -> revise -> revision audit -> bounded repair -> verification -> integration -> judge
  wave -> champion audit -> champion bounded repair -> pre/post-repair champion judge -> decision ->
  next base from this round's pin. After the final corpus is published, the report-only
  change-history session may append its summary to the sibling `corpus.change_history.md`, outside
  the submission folder; it is outside the round DAG and cannot feed a round, ranking, gate or
  decision. Concern-scoped and `--champion-select revise|integrate` rounds plan no judge panel or
  champion audit; concern-scoped and `revise` also plan no integration arm.
  Fewer than two deduplicated candidates skips judge and champion audit. The optional feedback
  stage depends on the base and feeds rewrites and, where planned, guided review and response
  draft. Cold-start starts from the base. Guided review, cold-start and filtering require a
  revision arm. `deps_settled` into integration lets it use available repaired donors once the
  chain settles. Only `linear` revision chains are accepted; another value is refused at startup.
* **Compaction is the last step of `run-decide`, never a stage setting.** Linking during a run is
  unsafe: a shared inode lets one `chmod` or write corrupt the canonical copy and sibling sandboxes
  (rule 14). After decide, `run-decide` may reclaim `runs/` by reflink (default when CoW is
  supported), copy (`cp -a`; selectable `--compact copy`; `hardlink` is a deprecated copy alias
  because integrity checks reject multi-linked files), or pruning failed attempts; identical
  `base/`/`non-revised/` subtrees are grouped by digest and re-materialized from the first copy.
  Commands are printed and written to `reports/compaction.json` and `compaction.log`; canonical
  trees keep their bytes; `retry` re-materializes a compacted sandbox before writing. `--compact
  off` disables it; `--compact-keep-latest N` keeps the N newest failed attempts.
* **One blinded stage.** The judge is the exception to the previous-failure block: rule 4 blinds
  it, so its retry is told nothing about a previous attempt, arm or round; messages could name the
  round and the archive records it. Other retries carry the block; a judge's failure is re-derived
  from the sheet contract in a fresh sandbox.
