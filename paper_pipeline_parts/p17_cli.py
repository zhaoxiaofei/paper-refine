# -*- coding: utf-8 -*-
# Part 17/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import traceback

# =====================================================================
# CLI
# =====================================================================

USAGE_EXAMPLES = """usage:
  SUBMISSION RULE. The path-prefix rule assembles a path when its BASENAME or
          any DIRECTORY on its path is a name starting with `submi` (case-insensitively)
          -- `submission/`, `submit-paper.pdf` and `Submit-code/` all count --
          and every other file is not submitted. The top-level evidence areas
          (`raw-data/`, the feedback areas), `code/`, a previous
          `journal_submission/`, a `work/` directory at any depth, the author's
          `README*.md`/`.txt` and the pipeline's bookkeeping never ship.
  (every command) [--fail-tier debug|info|warning|error|critical|0..4]
          diagnostic stop threshold (default CRITICAL = always continue); the
          recovery report is <resolved --root>/RECOVERY.md
  setup   --source <dir> [--root <dir>] [--rounds 3] [--judges 2] [--review-scope full,full,full]
          [--rewrites M] [--small-rewrites S] [--large-rewrites L]
          [--revises N] [--integrators MASK[,MASK…]]
          [--caption-limit N] [--venue ID] [--journal NAME] [--article-type ID]
          [--strict-venue]
          [--zotero off|read|edit|apply]
          [--enable-insertions] [--disable-insertions]
          [--enable-deletions] [--disable-deletions]   (default: both enabled)
          [--prefer-rewrite-over-deletion] [--no-prefer-rewrite-over-deletion]
          [--prefer-repair-over-manual] [--no-prefer-repair-over-manual]
          [--match-rewrites-by-content-retention]
          [--no-match-rewrites-by-content-retention]
          [--enable-soft-deletions] [--disable-soft-deletions]
          [--tolerate-fail] [--no-tolerate-fail]
          (default: insertions/deletions enabled, prefer-rewrite off,
          prefer-repair-over-manual ON, content-retention matching off,
          strict failures) copy the pristine corpus read-only,
          record its SHA-256 manifest, and
          create pipeline_config.json + state.json (no sandboxes are built yet).
          --venue selects the VENUE PROFILE whose submission rules every stage
          enforces (no built-in default: auto-infer from the source package's
          config/author guideline/LLM, else the `generic` profile with a warning;
          a legacy root with no recorded venue keeps the nature-biotechnology
          fallback, with a note). A venue is a RULE SET, not a journal: `--journal NAME`
          names the publication the manuscript goes to, as free text. Both are
          recorded in pipeline_config.json (with a snapshot of the resolved
          profile), can be changed later with `set-venue <id>` /
          `set-journal <name>`, and are reported by `status`. `set-venue
          --list` lists the profiles this pipeline can see; a profile is a JSON
          document under <root>/venue_profiles/ (or venue_profiles/ next to
          the script), installed with `set-venue <id> --profile FILE`. A root
          created before this feature keeps working: no `venue` key means the
          legacy nature-biotechnology fallback, with a note. `--strict-venue` refuses to start when
          the venue is unknown, the journal is missing, or the journal does not
          belong to the selected venue.
          --article-type selects WHICH of the venue's content types this
          submission is (Article, Brief Communication, Review, Resource,
          Analysis, Matters Arising, Letter to the Editor, ...), and the venue
          profile carries the table: each type has its own limits, and a type
          the profile states no numbers for is COUNTED and reported against the
          venue's own content-types table -- never measured against another
          type's caps. `setup` prints the selected type, `set-article-type
          --list` lists the table with the caps each type carries, and
          `set-article-type <id>` changes it later.
          --rewrites M, --small-rewrites S and --large-rewrites L plan each
          round's rewritten candidates: M = S + L, interleaved structural
          (large) then sentence-level (small), with any remaining arms taking
          the other level. --rewrites M is the compatibility alias for
          --small-rewrites (M//2) --large-rewrites (ceil(M/2)), so the prior
          odd/even arm order is unchanged. --revises N plans the
          REVIEWED-AND-THEN-REVISED candidates (one $paper-review pass per round
          feeding N $paper-revise sessions). Each flag takes either one integer
          (the same count every round) or a comma-separated list with one entry
          per round (--rewrites 2,0,0); a shorter list is extended by repeating
          its last element. Defaults: --small-rewrites 1,0,0 and
          --large-rewrites 1,0,0 (--rewrites 2,0,0), --revises 1,1,1 and the
          per-round review scope full,full,full. Every pool member (base,
          rewrites, revisions) is then reworked once by an INTEGRATION run that
          sees the WHOLE pool as donors -- in the default schedule rounds 1-2
          integrate, and round 3 is the review-audit-revise round with NO
          integration.
          --judges is a per-round list too (--judges 2,1): the number of
          independent judge sessions per version in each round, >= 1 per round
          (default 2 everywhere). A round that plans the revision-audit chain
          puts the repaired candidate a{k}r beside the arm's own a{k}; the two
          differ by a handful of characters, so --judges 1 is RECORDED as a
          panel-resolution gap (never refused: an explicit value wins).
          --review-scope is a per-round list with the
          same rules: "full" or "formatting-writing" (default
          full,full,full).
          --integrators is a per-round 32-BIT MASK (decimal or 0x…; --integrators
          0xF,0x5) selecting which agents of the round run that integration:
          bit (k-1) belongs to the k-th member of the round's pool
          [a1, wstruct1..wstructM/wsent1..wsentM, a2..a{1+N}], a set bit runs that member's integration arm
          i<k>, a clear bit skips it (no session, no judge panel row, no chance
          to win). The default is 0xFFFFFFFF,0xFFFFFFFF,0x0: rounds 1-2 select
          every applicable agent and round 3 stages no integration at all (0x0
          runs no integration in any round you point it at).
          --caption-limit sets the pipeline's PROXY cap for figure-legend
          length (check id M18; e.g. 300; default: the venue profile's own
          default, 0 for a venue that publishes no legend number). Every
          legend's word count is ALWAYS enumerated: with a cap an over-cap
          legend is a reported (never enforced) formatting item; with 0 the
          counts are recorded for you to compare with the venue's own limit.
          Legend length never makes a version ineligible, reorders a ranking or
          fails a decision.
          --zotero is the reference-tooling policy for every agent session
          (off|read|edit|apply; default edit). The prompts try the `zot` CLI
          (pyzotero-cli) first, then the Zotero MCP service, and use the
          Zotero skill only as the fallback when both are unavailable. off
          disables all three; read resolves and verifies references only; edit
          also lets the revision and integration stages add, remove or relink
          citations in their revised copy (the Zotero library stays read-only);
          apply additionally allows ONE field update of ONE existing library
          item through the `zot` CLI, after a written proposal and an
          independent re-fetch -- it writes to your remote Zotero account and
          is never the default. No mode creates or deletes library items, and
          the review, rewrite and judge sessions can never write.
          Abstract and main-text length are NOT exempt: the VENUE PROFILE's
          own limits apply in their relaxed form (for the default
          nature-biotechnology Article: abstract <= 150 words and main text
          <= 3,000 words excluding abstract, Methods, references and figure
          legends, relaxed by +10% -> <= 165 and +25% -> <= 3,750; another
          profile may count its main body differently, and its `counting` block
          states which sections its own limit leaves out), with words
          counted as runs of non-space characters and a newline treated as
          space. Check id M19 is always active: the review enumerates and
          reports, the revision/integration stages compress by removing
          redundancy only, and length is a formatting-tier item that never
          gates a version. A venue profile that states no limit (the shipped
          `generic` one) still enumerates the counts and names the limit the
          target journal's own guidelines give, and so does an article type the
          selected profile carries no numbers for (the shipped
          nature-biotechnology profile states numbers for its Article type
          only): declaring the type never borrows another type's caps.
  run     --root <dir> [--jobs N] [--timeout S] [--retries 2]
          [--champion-select judge|revise|integrate]
          [--enable-insertions] [--disable-insertions]
          [--enable-deletions] [--disable-deletions]
          [--prefer-rewrite-over-deletion] [--no-prefer-rewrite-over-deletion]
          [--prefer-repair-over-manual] [--no-prefer-repair-over-manual]
          [--match-rewrites-by-content-retention]
          [--no-match-rewrites-by-content-retention]
          [--enable-soft-deletions] [--disable-soft-deletions]
          [--tolerate-fail] [--no-tolerate-fail]
          (default: the root's recorded policy; both enabled unless `setup` disabled one;
           prefer-rewrite off; tolerate-fail off unless `setup` recorded it on or
           this invocation's flag sets it)
          [--retry-backoff 30] [--retry-backoff-max 600]
          [--agent-harness dsh|gpt-codex|claude-code] [--agent-model NAME_OR_URL]
          [--agent-model-api-key KEY] [--agent-model-name MODEL]
          [--agent-model-prep-json JSON] [--reasoning-effort LEVEL]
          [--judge-agent-harness dsh|gpt-codex|claude-code] [--judge-agent-model NAME_OR_URL]
          [--judge-agent-model-api-key KEY] [--judge-agent-model-name MODEL]
          [--judge-agent-model-prep-json JSON]
          [--manual] [--agent-cmd '<json argv>'] [--judge-manual]
          [--judge-agent-cmd '<json argv>']
          [--poll S] [--skip-hash]
          drive rounds 1..R as a DEPENDENCY GRAPH: every session starts as soon
          as its inputs exist (the M rewrites and the round's review start
          together; a revise starts when the review marker exists; an
          integration when the WHOLE pool is done; the judge wave when the
          field is complete), keeping up to --jobs sessions in flight.
          --champion-select revise|integrate skips the judge panel and promotes
          the revised (a2) or its integrated candidate (i<M+2>) directly; the
          result is PROVISIONAL / NOT JUDGED, requires exactly one revise arm,
          and is recorded per round in plan.champion_select.
          A failed run is retried --retries times (default 2 -> three attempts)
          with exponential backoff (--retry-backoff base seconds, doubled per
          attempt, capped by --retry-backoff-max; 0 = retry immediately). If the
          judge panel is still incomplete after the retries, the round is left
          pending (reports/round<r>_panel_gaps.json) instead of being decided on
          the reduced panel. --tolerate-fail keeps a failed stage from
          terminating the invocation: when all its retries are exhausted, the
          trial with the most required output files (ties: fewest FAIL
          messages) is used as that stage's result, printed as TOLERATED_FAIL,
          and the pipeline continues on it. The result is PROVISIONAL / NOT
          CERTIFIED (a panel round is never certified with a tolerated stage;
          an auto-promoted round promotes the trial it used), and `run` exits
          0. It is OFF by default and `run` can override the root's record.
          --judge-manual/--judge-agent-cmd select the judge backend without
          changing the production pair (it is the largest wave), e.g. to run
          judges on a cheaper CLI than the production stages.
          --only SELECTION runs a subset in this invocation; items are a UNION:
          a round ordinal or range (--only 1,2 = only rounds 1 and 2, every
          stage; --only 1-3), a stage name (--only audit = that stage in every
          round; guided_review, cold_start_review, rewrite, audit, revise,
          integrate, judge and the aliases w, a/a2, i, merge, j; `review` is the
          review STEP and selects both discovery passes), or ROUND:STAGE (--only 2:merge,3:judge
          = round 2's integration and round 3's judge; 'all' stands for every
          stage), or ONE AGENT SESSION instead of its whole stage: --only
          wstruct1 (the structural rewrite), --only wsent1 (the sentence
          rewrite), --only integrator1 (only i1), --only reviser1 (only a2, the
          first revise arm), --only r1_wstruct1 (that round's arm), --only
          wstruct1 (every round that has it), --only r1_a2_revise (the exact run
          id `agents` prints); one judge session is --only
          r1_judge_wstruct1_j1, --only wstruct1_j1, --only judge1 or the printed run id
          --only judge_t497f106d_j1. A session item runs ONLY that step: a judge
          SESSION therefore leaves the round UNDECIDED (no winner, no pin, the
          next round is not entered) -- the judge STEP (`--only judge`, a bare
          round, `all`) also selects the round decision, running the remaining
          panel (sessions already done are kept) before pinning. Nothing else is
          started in that invocation, and a round whose other stages are still
          pending stays incomplete for a later `run`.
  run-decide --root <dir> [same options as `run`] [same options as `decide`]
          run the pending rounds and then decide, in series (a non-`all` --only
          selection runs only the selection and does NOT start the decide
          phase; `--only all` is a plain run): the `run` phase
          holds the root lock and finishes first, then `decide` recomputes the
          decision and publishes <root>/corpus_<root name>/ -- the
          champion corpus byte-for-byte (no scratch, no auxiliaries, no
          self-written reports), ready to seed the NEXT pipeline run with
          `paper_refine_pipeline.py setup --source <root>/corpus_<root name>`.
  status  --root <dir> [--skip-hash]
          integrity, per-round progress and the per-run table.
          It also prints the venue, the journal and the resolved length limits.
  trend   [--root <dir>] [--roots <dir> ...] [--out FILE.md] [--csv FILE.csv]
          the improvement chain across several runs: one row per decided round
          with the champion, its paired margins (vs_input = the version that run
          started from; vs_incumbent = the previous round's champion) and the
          champion's per-tier/per-severity issue census, plus the panel-free
          deterministic counters. READ-ONLY (no lock, no writes into any root);
          the chain order comes from each root's recorded `source`.
  set-venue --root <dir> <venue-id> [--journal NAME] [--article-type ID] [--force]
          select the venue profile this root enforces (a RULE SET, not a
          journal) and, optionally, the journal and the article type: all are written to
          pipeline_config.json and mirrored into state.json. `set-venue --list`
          lists the venues this pipeline can see; `set-venue --profile FILE`
          installs a profile of your own into <root>/venue_profiles/ and
          selects it; `set-venue --show` prints the current setting. Changing
          the venue of a root that already has run records needs --force,
          because the recorded rounds were judged under the previous rule set.
  set-article-type --root <dir> [<id>] [--list] [--show] [--json] [--force]
          select WHICH of the venue's content types this submission is; the
          type drives the M19 caps, the caption default and the prompt prose
          ("a Nature Biotechnology Brief Communication"). `--list` prints the
          venue profile's table with the caps each type carries (a type whose
          numbers the profile does not carry is counted and named from the
          venue's own content-types table instead of inheriting the Article
          caps); `--show` prints the current selection. A change on a root that
          already has run records needs --force.
  set-journal --root <dir> <name> [--force]
          set the target journal (free text, e.g. "Nature Biotechnology" or
          "Cell"). The journal names the submission the prompts work on and is
          checked against the venue profile's own journal list; it selects no
          rule set by itself. `setup --venue/--journal` sets both at creation
          time.
  agents  --root <dir> [--only SELECTION] [--pending] [--json]
          list the AGENT SESSION NAMES every round will run, without starting
          anything: the base copy, each rewrite, the review (A and, with
          --review-split, B), the auditor, each revise arm and each integration
          arm the round's --integrators mask selected, then every judge session
          the round plans (id `judge_<token>_j<k>`, the salted per-version
          token). `--only` prints exactly the sessions the equivalent `run
          --only` invocation would drive, so `agents --only r1_wsent1` and `agents
          --only integrator2` double as a dry-run of a filtered run. Producing
          session names are exact, and every id it prints can be fed back to
          `run --only` as printed (`--only r1_a2_revise`, `--only
          judge_t497f106d_j1`; the base copy's `a1` line is not a session).
          Judge ids are exact too, EXCEPT that a
          pending round's judge field is deduplicated by DOCUMENT CONTENT once
          every arm exists: the listing marks the candidates, and `run` prints
          the members a content-identical package drops. Computing the list
          needs no document hashing (a few sha256 calls over the plan), so it
          takes well under a second on any root.
  decide  --root <dir> [--package-winner] [--require-complete]
          [--skip-hash]
          recompute every completed round in code, verify the pinned chain,
          write reports/DECISION_REPORT.md + decision.json + raw_scores.csv,
          and publish <root>/corpus_<root name>/ (the champion
          corpus without process scratch, auxiliaries or self-written reports)
          so a new pipeline can be seeded directly from it. The clean copy is
          ALWAYS written (2026-10-01), certified or not; the verdict and its
          blockers travel in the sibling corpus.readme.md, so an
          uncertified copy is never silent. Only a corpus that cannot be built
          at all is skipped, with the reason.
          The round-R champion is the final answer; each round's winner is also
          published at <root>/round<R>_winner/, and --package-winner copies the
          final one to <root>/final/ (refused when the pin/winner chain, the
          pristine reference or a judge's frozen inputs changed on disk).
          the suggested-length caption report for the final winner: caption
          length is advisory in this pipeline, so the flag deliberately no
          longer exits non-zero.
          exit codes: 2 nothing to decide | 4 a provisional answer under
          --require-complete (incomplete rounds, a tolerated stage failure and
          an auto-promoted unjudged winner are all provisional) |
          5 broken evidence / recomputed champion differs from the stored one /
          an incomplete judge panel (never certified).
  retry   --root <dir> --run <ID>
  retry   --root <dir> --runs <SELECTION>              (same grammar as --only)
  retry   --root <dir> --all-failed
          reset one run (the failed attempt's artifacts are archived under
          runs/<run>_try<N>_failed/ keeps its whole sandbox -- deliverables,
          transcript and record.json -- and the attempt's record stays in
          state.json). Resetting a run
          inside a completed round invalidates that round and every later round,
          persists the invalidation, and rebuilds sandboxes IN DEPENDENCY ORDER:
          a run whose upstream output is gone is left stale for the staging loop
          instead of being materialized out of order.
          --runs takes the SAME selection grammar as `run --only`, resolved to
          the runs it names: --runs 1:review,1:feedback resets round 1's review
          and feedback sessions, --runs 1:judge,2:feedback,2:review round 1's
          judge wave plus round 2's feedback and review, --runs r1_wsent1 one
          session, --runs 1 the whole round (its base, every planned session and
          its judge wave). Targets are reset in the plan's dependency order, a
          stage/session the root's plan has no runs for says so instead of
          silently resetting nothing, and --run, --runs and --all-failed are
          mutually exclusive.
  prune   --root <dir> [--keep-latest 1] [--yes]
          delete the SANDBOXES of completed rounds to reclaim disk (every judge
          session copies the whole field + original: a 2-round run can exceed
          10 GB). Pins, published winners, reports and state.json are never
          touched, and `decide` still works because the judge sheets live in
          state.json. Dry-run unless --yes is given.
  redline --root <dir> [--round R] [--version wstruct1,a2,i1|all] [--tool TOOL]
          write tracked-changes .docx files for every candidate version, once per
          source: non-revised/<doc>.docx -> revised/<doc>.docx AND the setup
          --source copy -> revised/<doc>.docx. TOOL is auto (default) and tries
          the docx-compare MCP tool (Word's own CompareDocuments engine, when
          configured), then python-redlines[docxodus], then docx-trackdiff, then
          the built-in OOXML diff; use --redline-cmd '<json argv with {base}
          {revised} {out}>' for any other CLI. Output: <root>/redlines/ +
          manifest.json, which records every attempt, the tool that produced each
          file, and anything skipped (use `--tool none` to only write that
          report). The docxodus bridge is the companion file
          paper_redlines_adapter.py: keep it next to this script to use that
          backend (the built-in writer needs nothing).
  track   --root <dir> [--round R] [--version wstruct1,a2,i1|all] [--tool TOOL] [--no-pdf]
          write the per-version DIFFERENCE-TRACKING copies -- beside each
          document and mirrored under <root>/tracking/ -- for .docx (the
          docx-compare MCP tool first, then the redline chain), .tex/.bib
          (latexdiff; every tracking .tex that is a compile root is also rewired
          to its tracked includes/bibliography and compiled into a sibling
          <name>.tracking-<token>.pdf -- an identical pair yields the clean
          PDF), against the pre-conformed original AND
          the version each arm was derived from, plus every published winner
          against the original and the previous round's winner. The copy's file
          name NAMES THE
          BASELINE it was compared against: <name>.tracking-<token>.<ext> with
          <token> = original / a1 / wstruct<k> / wsent<k> / a<k> / winner<r> (the manifest's
          baseline_note spells out what the token means for that row). A failed
          compare writes the readable <name>.logging-<token>.<ext> fallback
          instead, never a fake tracked copy. The same run compiles/converts the
          versions to PDF under
          <root>/pdfs/ (latexmk; the docx-converter chain for DOCX). Both passes
          start NO agent session and cannot change a corpus, a pin or a decision;
          a compile/conversion failure is a WARNING. `--no-pdf` skips the PDF
          pass, `run --no-track` skips both passes after each accepted stage and
          each round.

WORKED EXAMPLE — the default pipeline: THREE rounds, two from-scratch rewrites
in round 1, integration-and-judge in round 2, and a final
review-audit-revise-and-judge round 3 (full review, no rewrite, no integration)
------------------------------------------------------------------------------
  # 0. once: create the round root. Three rounds; 2 judge sessions per version;
  #    M=[2,0,0] rewrites, N=[1,1,1] revisions, review scope
  #    [full, full, full], integrators [0xFFFFFFFF, 0xFFFFFFFF, 0x0].
  #    SOURCE is your pristine submission;
  #    --root must be new or empty.
  python paper_refine_pipeline.py setup --source ./non-revised --root ./paper_rounds \\
      --rounds 3 --judges 2

  # 1. run ALL THREE rounds end to end. Each round is the same dependency graph; the
  #    arrows below are DEPENDENCIES, not a schedule, so independent runs
  #    overlap (up to --jobs sessions at once):
  #    M rewrites (round 1: wstruct1, wsent1) and ONE review start TOGETHER ->
  #    N revises (a2) start when the review is done ->
  #    ONE INTEGRATION RUN PER POOL MEMBER, each seeing the WHOLE pool:
  #      i1 = a1 <- (wstruct1, wsent1, a2)   i3 = wsent1 <- (a1, wstruct1, a2)
  #      i2 = wstruct1 <- (a1, wsent1, a2)   i4 = a2 <- (a1, wstruct1, wsent1)
  #    -> judge panel -> deterministic selection (every arm competes on the same
  #    ranking key and may win) -> content-addressed pin + published
  #    round<R>_winner/.
  python paper_refine_pipeline.py run --root ./paper_rounds --jobs 255
  #    Useful variants of that one command:
  #      --manual                        paste each PROMPT.md yourself (staged;
  #                                      --no-wait prints every ready prompt)
  #      --judge-agent-cmd '<json argv>' run the panel on a cheaper CLI
  #      --retries 2 --retry-backoff 30  two retries per failure, exponential
  #                                      backoff (30s, 60s, ... cap 600s); also
  #                                      covers MALFORMED JSON/XML output

  # 2. check progress, integrity and per-run status at any time:
  python paper_refine_pipeline.py status --root ./paper_rounds

  # 3. tracked-changes .docx for every round-2 candidate, one per source:
  #    non-revised/<doc>.docx -> revised/<doc>.docx and
  #    <setup --source>/<doc>.docx -> revised/<doc>.docx
  python paper_refine_pipeline.py redline --root ./paper_rounds --round 2

  # 4. final answer + human-facing report (the round-3 champion), optionally
  #    copying the winner into <root>/final/:
  python paper_refine_pipeline.py decide --root ./paper_rounds --package-winner

  # 5. after the human gate, run one more pass over a round if you want to:
  #    (resets that run; invalidates that round and every later round, then the
  #     next `run` rebuilds them in dependency order)
  python paper_refine_pipeline.py retry --root ./paper_rounds --run r2_a2_revise
  python paper_refine_pipeline.py retry --root ./paper_rounds --runs 1:judge,2:review
  python paper_refine_pipeline.py run   --root ./paper_rounds

  What the example produces:
    ./paper_rounds/non-revised/          pristine copy (never written)
    ./paper_rounds/round1_winner/        round-1 champion (documents at top level)
    ./paper_rounds/round2_winner/        round-2 champion
    ./paper_rounds/round3_winner/        round-3 champion = the final answer
    ./paper_rounds/pinned/               content-addressed pin of every champion
    ./paper_rounds/redlines/             tracked-changes docx + manifest.json
    ./paper_rounds/reports/              DECISION_REPORT.md, decision.json,
                                       raw_scores.csv, round<r>.json
    ./paper_rounds/final/                with --package-winner

integrity verification and --skip-hash:
  every root-verifying command (status/run/decide/...; `selfcheck` and
  `adopt-sweep` are not root-verifying and do not accept it) accepts
  --skip-hash. It skips the integrity VERIFICATION
  passes for THIS invocation -- the pristine copy, the pinned champions, the
  published winners, every completed run's frozen inputs, the judge-view
  digests and the a1 base digest -- which are usually the bulk of a big root's
  status/run/decide time. Digests are still RECORDED (state.json, the pins, the
  fingerprints and every run's own corpus_digest), so a later invocation
  WITHOUT the flag verifies the same chain, and the reports say the checks were
  SKIPPED: `status` prints "not verified (--skip-hash)", decision.json carries
  integrity.hash_checks + certification.hash_checks ("verified" | "skipped")
  with a note, and corpus.readme.md carries it too. NOT skipped:
  the within-invocation freshness checks that decide what an agent READS, and
  the raw-data/ + human-review-feedback/ read-only enforcement.

model/harness selection:
  --agent-harness dsh|gpt-codex|claude-code and --agent-model
  deepseek-flash|gpt-sol|gpt-terra|claude-opus|claude-sonnet|qwen38-27b|
  dots3-note-preview choose the two axes independently. The defaults are
  dsh + deepseek-flash. GPT models default to gpt-codex, Claude models to
  claude-code, and DeepSeek/Qwen/Dots to dsh when only the model is given.
  Unsupported wire-protocol pairs (GPT through claude-code, Claude through
  gpt-codex) are refused before any session starts.
  --judge-agent-harness/--judge-agent-model set the judge pair; both default
  to the producer's pair. The same `--agent-cmd`/`--judge-agent-cmd` overrides
  still win, and PAPER_AGENT_HARNESS/MODEL, PAPER_JUDGE_AGENT_HARNESS/MODEL
  supply the defaults when the CLI flags are absent.
  gpt-codex + deepseek-flash uses DeepSeek's documented Responses API
  (DEEPSEEK_API_KEY); claude-code + deepseek-flash uses its Anthropic API;
  dsh + any of the native models uses an `agent-default-model` patch.
  qwen38-27b and dots3-note-preview keep their provider adapters; both
  learned `--harness claude` for Claude Code (qwen needs a vLLM server that
  serves the Anthropic Messages API).
  --agent-model may instead be an http(s) OpenAI-compatible chat-completions
  endpoint URL (for example http://127.0.0.1:8000/v1/chat/completions or
  https://openrouter.ai/api/v1/chat/completions). A custom endpoint runs on
  dsh; pass --agent-model-api-key (or PAPER_AGENT_MODEL_API_KEY) for its key
  and --agent-model-name (or PAPER_AGENT_MODEL_NAME) when the endpoint lists
  more than one model. The key is exported to the adapter through the
  environment, never written into the generated provider config or the run
  record, and the option's value is redacted from the run log. A custom endpoint
  also accepts --agent-model-prep-json, a JSON object merged into each request
  (temperature, max_tokens, reasoning_effort, ...); it may be incomplete, and
  nested objects merge while omitted keys keep the harness defaults. EVERY
  --agent-* flag has a --judge-agent-* equivalent, including
  --judge-agent-model-api-key, --judge-agent-model-name,
  --judge-agent-model-prep-json and --judge-agent-cmd; the judge-side key uses
  the matching PAPER_JUDGE_AGENT_MODEL_* variables.

manual and custom backends:
  --manual: the orchestrator builds every sandbox + PROMPT.md and polls for
  each completion signal; you paste each prompt into your agent yourself, with
  cwd = that sandbox. --judge-manual stages the judge prompts the same way.
  Manual mode respects the same dependencies, and --no-wait prints EVERY prompt
  whose dependencies are already satisfied (a revise prompt is never printed
  before the round's review marker exists, and an integration prompt never
  before the whole pool is done).
  any other CLI: --agent-cmd '["your","cli","--flag"]' or PAPER_AGENT_CMD (JSON
  argv list in the environment); --judge-agent-cmd overrides the judge command.

completion signals (never a bare non-empty output directory):
  rewrite / review / revise / integrate -> _pipeline_done.json, matching stage
  judge -> a parseable scores.json with matching run_id/target_id/round and one
           comparison per issued opponent label (a short sheet FAILS the run;
           the judge marker alone is not a completion)
"""


class ContentEditPolicyAction(argparse.Action):
    """A store-const flag that also records that the operator SAID it.

    `run` must distinguish "not passed" (use the root's recorded policy) from
    an explicit `--enable-…` (relax a strict root for this invocation), while
    the parser-level default still reads as ENABLED, as the CLI contract says.
    The marker attribute is private and only `_cmd_run_locked` reads it.
    """

    def __init__(self, option_strings, dest, const=None, **kwargs):
        super().__init__(option_strings, dest, nargs=0, const=const, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, self.const)
        setattr(namespace, f"_{self.dest}_explicit", True)


def add_content_edit_policy_opts(parser: argparse.ArgumentParser,
                                 *, default: bool = True) -> None:
    """Add the ENABLE/DISABLE pairs for insertions and deletions.

    One destination each (`insertions`, `deletions`), True = allowed, False =
    forbidden. Both parser defaults are True, the historical behaviour. The
    spellings are NOT mutually exclusive: the LAST one on the command line wins,
    so a harness that always passes the two default `--enable-…` options can
    still append one `--disable-…` without a usage error. A marker records an
    explicit flag; `run` uses it to override the root's recorded policy only
    when the operator actually asked.
    """
    for noun, dest in (("insertions", "insertions"), ("deletions", "deletions")):
        parser.add_argument(f"--enable-{noun}", dest=dest, action=ContentEditPolicyAction,
                            const=True, default=default,
                            help=f"allow {noun} (the default; the historical behaviour)")
        parser.add_argument(f"--disable-{noun}", dest=dest, action=ContentEditPolicyAction,
                            const=False, default=default,
                            help=f"forbid {noun}; an in-place rewrite is still allowed "
                                 f"(benchmark-only strict mode)")
    # The soft companion of --disable-deletions: keep the forbidden direction
    # forbidden, but make the agent try an in-place rewrite before it records a
    # deletion-only finding as manual-required. A pair (not a single
    # store_true) so `run --no-prefer-…` can turn it off for one invocation
    # without rewriting the root's pipeline_config.json.
    parser.add_argument("--prefer-rewrite-over-deletion",
                        dest="prefer_rewrite_over_deletion",
                        action=ContentEditPolicyAction, const=True, default=None,
                        help="before recording a deletion-only finding as "
                             "manual-required, rewrite the same content unit in place "
                             "(benchmark-only soft policy; does not itself permit a "
                             "deletion)")
    parser.add_argument("--no-prefer-rewrite-over-deletion",
                        dest="prefer_rewrite_over_deletion",
                        action=ContentEditPolicyAction, const=False, default=None,
                        help="use the historical deletion-only manual-required fallback "
                             "(the default)")
    # A GRANULARITY policy, not a stage switch: the deferral decision is made in
    # every stage that can record a finding `manual-required` (revise, rewrite,
    # integrate, revision audit and bounded repair), so the rule is carried by
    # the shared content-edit policy block those stages already get. The name
    # deliberately does not mention `bounded repair`: that stage is only one of
    # the places the rule applies.
    parser.add_argument("--prefer-repair-over-manual",
                        dest="prefer_repair_over_manual",
                        action=ContentEditPolicyAction, const=True, default=None,
                        help="when a defect's correct form is determinable from the "
                             "package, common knowledge or a public source, repair it in "
                             "place instead of recording it manual-required; identifiers "
                             "and addresses the package does not carry, dates, "
                             "consent/funding and new facts stay author-only "
                             "(the default production policy)")
    parser.add_argument("--no-prefer-repair-over-manual",
                        dest="prefer_repair_over_manual",
                        action=ContentEditPolicyAction, const=False, default=None,
                        help="restore the historical behaviour: record a resolved "
                             "finding manual-required and leave the unit unchanged")
    # A POSTCHECK policy: how a delivered sentence is paired with its base
    # unit. It never permits a deletion -- a lost number or fact still fails.
    parser.add_argument("--match-rewrites-by-content-retention",
                        dest="match_rewrites_by_content_retention",
                        action=ContentEditPolicyAction, const=True, default=None,
                        help="POSTCHECK sentence pairing: count a delivered sentence as "
                             "the in-place rewrite of a base sentence when it keeps ALL "
                             "of that sentence's numbers and at least half of its content "
                             "words, even if the wording changed too much for the "
                             "similarity floor. Without it a faithful heavy rewrite is "
                             "reported as a deletion and fails the attempt. It does NOT "
                             "permit a deletion (a lost number, a table row that changed "
                             "its cell count, or a sentence far from the base still "
                             "fails). SCOPE: this flag feeds the content-edit postcheck, "
                             "which runs when the deletion policy is restricted "
                             "(--enable-soft-deletions or --disable-deletions), or when "
                             "insertions are disabled. Under the fully permissive default "
                             "(both kinds enabled, soft deletions off) that check is "
                             "skipped, so the flag has no effect there -- in practice it "
                             "is a soft-deletion option. It never changes a prompt. Off by "
                             "default")
    parser.add_argument("--no-match-rewrites-by-content-retention",
                        dest="match_rewrites_by_content_retention",
                        action=ContentEditPolicyAction, const=False, default=None,
                        help="pair a delivered sentence with a base sentence only by the "
                             "similarity matcher (the default)")
    # THE MIDDLE POLICY: between --disable-deletions (nothing may go) and the
    # permissive default (any unit may go). Both kinds stay enabled, so a
    # duplicate, a leaked prompt or a placeholder can still be removed; a unit
    # that carries a claim, value, definition or citation may not.
    parser.add_argument("--enable-soft-deletions",
                        dest="soft_deletions",
                        action=ContentEditPolicyAction, const=True, default=None,
                        help="allow deletions only of the documented removable units "
                             "(a duplicate whose other copy survives, a leaked "
                             "prompt/instruction, a placeholder, an internal artifact); a "
                             "claim-bearing unit must be corrected in place or recorded "
                             "manual-required (benchmark-only middle policy)")
    parser.add_argument("--disable-soft-deletions",
                        dest="soft_deletions",
                        action=ContentEditPolicyAction, const=False, default=None,
                        help="allow any content unit to be deleted, as before (the default)")


CHAMPION_SELECT_HELP = (
    "how a round's champion is chosen. judge (default): the relative-judgment panel "
    "scores the field and the deterministic ranking selects the winner. revise: NO "
    "judge panel -- the round's single review-audit-revised candidate (a2) is promoted "
    "directly (integration arms are not run). integrate: NO judge panel -- that "
    "candidate's integration arm i<M+2> is promoted (rounds must plan that arm). Both "
    "no-judge modes need exactly one revise arm per round, and their result is marked "
    "AUTO-PROMOTED / PROVISIONAL, never certified. The flag overrides the root's "
    "persisted champion_select for this invocation only; `setup` records it as the "
    "default")



def _agent_model_arg(value):
    """argparse wrapper: a known model name or an http(s) endpoint URL."""
    try:
        return agent_model_choice(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


AUDIT_SWITCH_CHOICES = ("on", "off", "on-with-both-judged",
                        "ON", "OFF", "ON-WITH-BOTH-JUDGED")
ALL_AUDIT_CHOICES = AUDIT_SWITCH_CHOICES + ("auto",)
_AUDIT_STATE_OF = {
    "on": "on", "ON": "on",
    "off": "off", "OFF": "off",
    "on-with-both-judged": "on-with-both-judged",
    "ON-WITH-BOTH-JUDGED": "on-with-both-judged",
}


def _audit_state(value) -> str:
    """Normalize one case-sensitive audit-switch value to its state."""
    raw = str(value)
    if raw in _AUDIT_STATE_OF:
        return _AUDIT_STATE_OF[raw]
    return "off"
_AUDIT_SWITCH_DESTS = ("champion_audit", "revision_audit_chain", "concern_audit",
                       "response_audit", "config_audit", "add_venue_audit",
                       "template_audit", "response_draft_audit", "feedback_audit",
                       "rewrite_audit", "integrate_audit")


def _record_audit_switch(namespace, dest, value):
    """Record one audit switch and re-resolve the final values.

    Lowercase values are applied in argument order first; uppercase values are
    applied afterwards, also in argument order. Thus an uppercase choice wins
    over any lowercase conflict, including a stage flag over --all-audit (or an
    uppercase --all-audit over a lowercase stage flag).
    """
    if not hasattr(namespace, "_audit_switch_base"):
        setattr(namespace, "_audit_switch_base",
                {d: getattr(namespace, d, None) for d in _AUDIT_SWITCH_DESTS})
        setattr(namespace, "_audit_switch_log", [])
    if dest == "all_audit" and value == "auto":
        # Back to the stage-specific decisions: forget every earlier global
        # value but keep the explicit per-stage choices already recorded.
        setattr(namespace, "_audit_switch_log",
                [(d, v) for d, v in namespace._audit_switch_log
                 if d != "all_audit"])
        log = namespace._audit_switch_log
        for d, v in namespace._audit_switch_base.items():
            setattr(namespace, d, v)
        for phase in ("lower", "upper"):
            for d, raw in log:
                upper = raw in ("ON", "OFF", "ON-WITH-BOTH-JUDGED")
                if (phase == "upper") != upper:
                    continue
                resolved = _audit_state(raw)
                setattr(namespace, d, resolved)
        setattr(namespace, "all_audit", "auto")
        return
    namespace._audit_switch_log.append((dest, value))
    for d, v in namespace._audit_switch_base.items():
        setattr(namespace, d, v)
    log = namespace._audit_switch_log
    for phase in ("lower", "upper"):
        for d, raw in log:
            upper = raw in ("ON", "OFF", "ON-WITH-BOTH-JUDGED")
            if (phase == "upper") != upper:
                continue
            resolved = _audit_state(raw)
            if d == "all_audit":
                for dest in _AUDIT_SWITCH_DESTS:
                    setattr(namespace, dest, resolved)
            else:
                setattr(namespace, d, resolved)
    globals_ = [v for d, v in log if d == "all_audit"]
    if globals_:
        setattr(namespace, "all_audit", globals_[-1])


class _AuditSwitchAction(argparse.Action):
    """Capture an audit switch so ON/OFF can override lowercase choices."""

    def __call__(self, parser, namespace, values, option_string=None):
        _record_audit_switch(namespace, self.dest, values)


class _AuditOffAction(argparse.Action):
    """A --no-*-audit alias: equivalent to the lowercase ``off`` value."""

    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(option_strings, dest, nargs=0, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        _record_audit_switch(namespace, self.dest, "off")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="paper_refine_pipeline.py",
        description="Round-based iterative revision pipeline for a manuscript submitted to ANY "
                    "venue or journal: the rule set comes from a configurable VENUE PROFILE "
                    "(`set-venue`, `setup --venue`), the target journal is the free-text "
                    "`set-journal` value, and no stage hard-codes Nature Biotechnology. R fixed "
                    f"rounds (default {DEFAULTS['rounds']}), M REWRITTEN candidates staged first "
                    "in every round, N "
                    "reviewed-and-then-revised candidates from one shared review pass, one "
                    "INTEGRATION run per pool member (each reworking it with the whole pool as "
                    "donors), a "
                    "relative-judgment panel (2*judges*(|field|-1) directed scores per version, "
                    "eligible only when complete) and deterministic code selection with "
                    "content-addressed pinning.",
        epilog=USAGE_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}",
                   help="print the pipeline version and exit")
    # Shared diagnostic failure policy. On the root parser the default is
    # suppressed so the subcommand's default (CRITICAL) applies; an explicit
    # value before the command name still wins.
    p.add_argument("--fail-tier", type=recovery_fail_tier_arg,
                   default=argparse.SUPPRESS, metavar="TIER",
                   help=_shared.fail_tier_help()
                   + " Accepted before or after the command name.")
    # The parser-wide default lives HERE (a `set_defaults` value the subparser's
    # SUPPRESS cannot overwrite), so a bare parse carries CRITICAL while either
    # explicit placement still wins.
    p.set_defaults(fail_tier=_shared.DEFAULT_FAIL_TIER)
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=DEFAULTS["root"],
                        help=f"pipeline root directory (default: {DEFAULTS['root']})")
    # SUPPRESS, not the default: a subparser default is written into the SAME
    # namespace and overwrote an explicit value given BEFORE the command name
    # (F090). main() applies the default after parsing, so both placements work.
    common.add_argument("--fail-tier", type=recovery_fail_tier_arg,
                        default=argparse.SUPPRESS, metavar="TIER",
                        help=_shared.fail_tier_help())
    common.add_argument("--strict-venue", action="store_true",
                        help="refuse to run when the root's venue/journal configuration is "
                             "missing or inconsistent (default: report it and continue). An "
                             "unknown venue id is always an error")
    common.add_argument("--skip-hash", action="store_true",
                        help="skip the integrity VERIFICATION passes for this invocation (the "
                             "pristine copy, pinned champions, published winners, frozen run "
                             "inputs, judge-view digests and the a1 base digest) -- usually the "
                             "bulk of a big root's status/run/decide time. Digests are still "
                             "RECORDED (state.json, pins, fingerprints and every run's own "
                             "corpus_digest), a later invocation without the flag verifies the "
                             "same chain, and every report says the checks were SKIPPED. NOT "
                             "skipped: the within-invocation freshness checks that decide what "
                             "an agent reads, and the raw-data/human-review-feedback read-only "
                             "enforcement")

    ps = sub.add_parser("setup", parents=[common], help="initialize the pipeline root")
    ps.add_argument("--source", required=True,
                    help="path to your pristine 'non-revised' manuscript directory")
    add_content_edit_policy_opts(ps, default=True)
    ps.add_argument("--champion-select", choices=list(CHAMPION_SELECT_MODES),
                    default=None, metavar="MODE", help=CHAMPION_SELECT_HELP)
    ps.add_argument("--infer-agent-cmd", default=None, metavar="JSON",
                    help="argv (JSON list) used to INFER the venue/journal/article type "
                         "when they are not given and the source corpus carries no "
                         "paper-refine.config.json. Default: PAPER_INFER_AGENT_CMD, then "
                         "PAPER_AGENT_CMD, then the default agent preset")
    ps.add_argument("--infer-timeout", type=int, default=DEFAULTS["timeout"],
                    metavar="SECONDS",
                    help="timeout for the venue-inference session (default: the run timeout, "
                         f"{DEFAULTS['timeout']}s). The session ends early as soon as it has "
                         "written a complete config/venue.json, so the full budget is only a "
                         "safety cap")
    ps.add_argument("--auto-journal",
                    nargs="?", const="on", default="on", metavar="{on,off}",
                    type=lambda value: str(value).strip().lower(),
                    choices=("on", "off"),
                    help="automatically author and install the venue profile for the journal "
                         "the inference session identifies when no shipped profile covers it "
                         "(default: on). `--auto-journal off` disables the automatic build; "
                         "`--no-build-profile` still postpones it instead. The journal must "
                         "already be decided or be inferred from the manuscript")
    ps.add_argument("--profile-agent-cmd", default=None, metavar="JSON",
                    help="argv (JSON list) for the venue-profile AUTHORING session setup runs "
                         "when no shipped venue_profiles/*.json matches the requested venue or "
                         "--journal. Default: --infer-agent-cmd, then PAPER_PROFILE_AGENT_CMD, "
                         "then PAPER_AGENT_CMD, then the default agent preset. The session is "
                         "the same audited `add-venue` authoring, limited to the JSON profile "
                         "(--no-download)")
    ps.add_argument("--profile-timeout", type=int, default=6 * 3600, metavar="SECONDS",
                    help="timeout for the venue-profile authoring session (default 6h / 21600s)")
    ps.add_argument("--tolerate-author-tokens", "--author-placeholder",
                    dest="tolerate_author_tokens", nargs="?", default=None,
                    const=",".join(DEFAULT_AUTHOR_TOKENS), metavar="TOKENS",
                    help="tolerate author-supplied-value markers in the package and let the "
                         "stages PASS: the bare flag tolerates "
                         + ", ".join(DEFAULT_AUTHOR_TOKENS)
                         + "; pass a comma-separated list to choose. A writer fills an "
                         "author-only item with the FIRST token. Omitting the flag (or passing "
                         "an EMPTY value) is the default: the stage FAILS with a message and "
                         "retries while attempts remain. Recorded in pipeline_config.json and "
                         "reported as a named gap")
    ps.add_argument("--no-build-profile", "--defer-profile-build",
                    dest="no_build_profile", action="store_true",
                    help="POSTPONE the venue-profile build when no shipped profile matches: "
                         "record the request as `venue_pending`, keep generic placeholder rules, "
                         "and let `run`/`run-decide` author and install the profile before the "
                         "first stage. Without it setup builds the profile immediately")
    ps.add_argument("--force-rebuild-profile", dest="force_rebuild_profile",
                    action="store_true",
                    help="always RE-AUTHOR the JSON profile, even when exactly one shipped "
                         "venue_profiles/*.json matches the request (or the id is already "
                         "installed). Without it a unique match is used as-is")
    ps.add_argument("--venue", default=None, metavar="ID",
                    help=f"the venue profile whose submission rules every stage enforces "
                         f"(`set-venue --list` shows the shipped and installed ids; "
                         f"{', '.join(sorted(BUILTIN_VENUE_PROFILES))} are always available). "
                         f"Default: auto-infer -- the venue, journal and article type carried by "
                         f"the source corpus' `paper-refine.config.json`, else chosen by an LLM "
                         f"(`--infer-agent-cmd`), else `generic` with a warning. A legacy root "
                         f"with no RECORDED venue keeps the `nature-biotechnology` fallback. "
                         f"Pass `--venue auto-infer` to "
                         f"force the inference. A venue is a RULE SET, not a journal: "
                         f"`--journal` names the publication the manuscript goes to")
    ps.add_argument("--venue-profile", default=None, metavar="FILE",
                    help="install and use a NEW venue profile from a JSON file on a FRESH root "
                         "(no prior root needed): the file is validated, its `id` selects the "
                         "venue, it is copied into <root>/venue_profiles/, and the resolved "
                         "profile is recorded in pipeline_config.json. On an existing root use "
                         "`set-venue <id> --profile FILE` instead")
    ps.add_argument("--journal", default=None, metavar="NAME",
                    help="the target journal as free text (e.g. \"Nature Biotechnology\", "
                         "\"Cell\"); the prompts name it and the venue profile is checked "
                         "against it. Default: the venue profile's own default journal, or "
                         "unset (the prompts then say \"the target journal\")")
    ps.add_argument("--article-type", default=None, metavar="ID",
                    help="the venue's article type this submission is (e.g. article, "
                         "brief-communication, review, resource, analysis, matters-arising, "
                         "letter-to-the-editor -- the ids the selected venue profile carries; "
                         "`setup` prints the selected id and the profile's type count, and "
                         "`set-article-type --list` shows every id with its caps). Each type "
                         "carries its own M19 limits: a type the profile has no numbers for is "
                         "counted and reported against the venue's own table, never against "
                         "another type's caps. Default: the venue profile's default type")
    ps.add_argument("--document", action="append", default=None, metavar="ROLE=PATH",
                    help="declare ONE document's role (repeatable), e.g. "
                         "--document main_manuscript=upload/main.docx "
                         "--document cover_letter=upload/cover.docx. Roles: "
                         + ", ".join(document_role_vocabulary()) +
                         ". A declared role outranks the file-name heuristics, so a "
                         "manuscript whose name contains 'feedback' is still measured. "
                         "The stored path has its `-0x…` revision token removed. "
                         "Default: PAPER_DOCUMENTS (JSON), then the source's "
                         "paper-refine.config.json, then the inference session")
    ps.add_argument("--infer-documents", action="store_true", default=None,
                    help="ask the inference session for the document roles even when "
                         "--venue/--journal/--article-type already decided everything else. "
                         "The roles are ALWAYS filled by the same session when it runs for "
                         "another field; this flag makes it run for the roles alone. Default: "
                         "PAPER_INFER_DOCUMENTS, else off (a warning names the undeclared roles). "
                         "Declare them directly with --document ROLE=PATH instead")
    ps.add_argument("--rounds", type=int, default=DEFAULTS["rounds"],
                    help=f"number of fixed rounds (default: {DEFAULTS['rounds']}); the round-R "
                        f"champion is the answer")
    ps.add_argument("--round-indices", type=int, nargs="+", default=None, metavar="R",
                    help="run a SUBSET of the built-in round schedule instead of its first "
                         "entries: --round-indices 2 3 implies --rounds 2 and makes pipeline "
                         "rounds 1-2 adopt the schedule's rounds 2 and 3 (no rewrites, round 2 "
                         "with and round 3 without an integration pass); --round-indices 3 (or "
                         "-1) runs only the final schedule round (no rewrites, no integrations). "
                         "Positive values are 1-based positions in the built-in schedule, "
                         "negative values count from its end (-1 = the last). The per-round "
                         "rewrites (including --small-rewrites/--large-rewrites)/revises/"
                         "integrators/review-scope values come from the selected schedule entries "
                         "-- do not pass those flags with it; --judges still applies")
    ps.add_argument("--pipeline-snapshot-ok", action="store_true",
                    help="allow freezing another pipeline root's SNAPSHOT of the script into "
                         "the new root. `setup` normally refuses this: running a root's own "
                         "`paper_refine_pipeline.py` freezes THAT copy, so every later `run` in the new "
                         "root executes code that may predate the fixes in the tree you "
                         "maintain. Pass this flag only when the snapshot is what you intend to "
                         "run, then read `status` for the staleness note")
    ps.add_argument("--judges", default=None,
                    help=f"independent judge sessions per version: an integer (--judges 3 "
                         f"applies it to every round) or a comma-separated list with one entry "
                         f"per round (--judges 3,1; default: "
                         f"{brief_list(DEFAULTS['judges'])}). A shorter list is extended by "
                         f"repeating its last element, a longer one is truncated to --rounds "
                         f"entries; every entry must be >= 1. The panel of a round is complete "
                         f"only when every field member carries its own round's 2*judges*(|field|"
                         f"-1) directed scores. With the revision-audit chain ON (the default) "
                         f"the repaired candidate joins the field, so every round needs >= 2 "
                         f"judges: one session cannot resolve a package that differs by a "
                         f"handful of characters; setup records the resolution gap")
    ps.add_argument("--post-repair-judge", dest="post_repair_judges", default=None,
                    metavar="N[,N…]",
                    help="independent judges per side for the pre-repaired vs post-repaired "
                         "champion comparison: an integer or a per-round list with the same "
                         "rules as --judges. Default: the round's --judges value (for every "
                         "round); each side receives this many judges.")
    ps.add_argument("--integrators", default=None, metavar="MASK[,MASK…]",
                    help=f"which agents of each round run an INTEGRATION session, as a bitmask "
                         f"per round: an integer (--integrators 0x5 applies it to every round) "
                         f"or a comma-separated list with one entry per round (--integrators "
                         f"0xF,0x5; decimal, 0x…/0o…/0b… all accepted; default: "
                         f"0x{INTEGRATOR_ALL:X},0x{INTEGRATOR_ALL:X},0x0 -- rounds 1-2 integrate "
                         f"every applicable agent, round 3 stages no integration). Bit (k-1) belongs "
                         f"to the k-th member of the round's pool [a1, wstruct1..wstructM/wsent1..wsentM, a2..a{{1+N}}]: "
                         f"set = that member's integration arm i<k> runs (the base arm i1 with "
                         f"bit 0, wstruct1 with bit 1, …); clear = the arm is not planned, never "
                         f"judged and can never win. Bits beyond the pool size are ignored, so "
                         f"0x{INTEGRATOR_ALL:X} always selects the whole pool; 0x0 runs no "
                         f"integration at all. A shorter list is extended by repeating its last "
                         f"element")
    ps.add_argument("--rewrites", default=None,
                    help=f"the compatibility alias for --small-rewrites + --large-rewrites: the "
                         f"total number M of REWRITTEN candidates per round. An integer or a "
                         f"comma-separated list with the --revises list rules (default: "
                         f"{','.join(str(x) for x in DEFAULTS['rewrites'])}). "
                         f"--rewrites N splits as --small-rewrites floor(N/2) and "
                         f"--large-rewrites ceil(N/2), preserving the old odd=structural, "
                         f"even=sentence arm order. Do not combine it with the two split flags. "
                         f"Each round stages its M rewrites first, from the round's base, before "
                         f"the review")
    ps.add_argument("--small-rewrites", default=None,
                    help=f"the number S of sentence-level (small) REWRITTEN candidates per round: "
                         f"an integer or a comma-separated list with the --revises list rules "
                         f"(default: {','.join(str(x) for x in DEFAULTS['small_rewrites'])}). "
                         f"The round's total rewrite count is S + L; when both levels are present "
                         f"the arms interleave structural first, then sentence-level, and any "
                         f"remaining arms take the other level")
    ps.add_argument("--large-rewrites", default=None,
                    help=f"the number L of structural (large, organization-level) REWRITTEN "
                         f"candidates per round: an integer or a comma-separated list with the "
                         f"--revises list rules (default: "
                         f"{','.join(str(x) for x in DEFAULTS['large_rewrites'])}). "
                         f"See --small-rewrites for the interleaving rule")
    ps.add_argument("--review-scope", default=None, metavar="SCOPE[,SCOPE…]",
                    help=f"the review's scope per round: {('|'.join(REVIEW_SCOPE_VALUES))} -- "
                         f"'full' runs the whole frozen sweep set, 'formatting-writing' runs only "
                         f"the surface checks (M1/M3/M6-M12/M17-M20/M24/M26) and the prose/"
                         f"architecture passes J3/J5 and records every other check as out of "
                         f"scope. A per-round list of the same enum strings, same list rules as "
                         f"--rewrites (default: "
                         f"{','.join(DEFAULTS['review_scope'])}). Use it (e.g. "
                         f"--review-scope full,full,formatting-writing) to make a later round a "
                         f"polish pass instead of another full review")
    ps.add_argument("--revision-mode", default=None, metavar="MODE",
                    help="revise against a REAL journal decision letter instead of the "
                         "pipeline's own review rounds. One of: continue (default; the "
                         "historical workflow, unchanged), "
                         "init (start a NEW submission: the venue's own Word template is filled "
                         "by the conform stage BEFORE round 1 -- or, when no template ships, "
                         "the journal's author guidelines and then academic convention -- "
                         "the `run` option `--no-template-stage` opts out; then the "
                         "pipeline's own rounds run "
                         "with no journal feedback and no response letter), transfer (option 1: "
                         "revise for a NEW journal; no response to reviewers; rewrites "
                         "allowed), resubmit (option 2: new submission to the SAME journal; "
                         "response to reviewers required; rewrites allowed), major (option 3: "
                         "major revision at the same journal; response required; "
                         "concern-scoped edits ONLY, no rewrites, no general "
                         "review-audit-revise), minor (option 4: as major, for a minor "
                         "revision), llm (option 5: revise against the false-positive-"
                         "filtered llm-review-feedback/ area ONLY; no journal letter, no "
                         "response letter; select it explicitly -- a non-empty area does "
                         "not select a mode by itself). The human feedback file(s) are auto-detected in "
                         "--source by name (feedback/referee/reviewer/editor/decision), or "
                         "named with --journal-feedback")
    ps.add_argument("--fetch-templates", action="store_true",
                    help="force a re-download of the declared official Word/LaTeX "
                         "templates even when they are already present. Setup fills "
                         "MISSING templates by default for the selected profile: the "
                         "declared URLs are fetched into the repository's venue_profiles/, "
                         "then copied into the new "
                         "root with the rest of that store (the same operation is "
                         "available as fetch-venue-templates)")
    ps.add_argument("--journal-feedback", action="append", default=None, metavar="FILE",
                    help="the decision letter / reviewer report file the revision modes read "
                         "(repeatable; a path relative to --root is resolved against it). "
                         "Without this flag the feedback is auto-detected in --source, "
                         "typically under raw-data/")
    ps.add_argument("--journal-feedback-from", default=None, metavar="JOURNAL",
                    help="the journal the feedback came from (free text, e.g. \"iScience\"); "
                         "the response letter names it. The TARGET journal is still --journal")
    ps.add_argument("--author-to-complete", dest="author_to_complete",
                    choices=list(AUTHOR_TO_COMPLETE_MODES),
                    default=DEFAULT_AUTHOR_TO_COMPLETE,
                    help="where the revision stages put a missing mandatory item (default: "
                         "readme). `readme` forbids the literal \"[AUTHOR_TO_COMPLETE: ...]\" "
                         "marker in every document and records each item in ONE "
                         "`README-AUTHOR-TO-COMPLETE.md` in the package root, beside the cover "
                         "letter and main text (the README is never submitted; README*.md is "
                         "dropped from the submission copy). `document` keeps the old "
                         "in-document marker convention. `off` forbids the token in every file "
                         "the stages write: the item is left out of the document -- a whole "
                         "missing mandatory file is not scaffolded as a document of "
                         "instructions -- and recorded in the package's own MANUAL_STEPS.md / "
                         "CHANGELOG.md instead. Outside `document`, a marker still present in a "
                         "delivered package is a defect rather than a neutral hand-off "
                         "(`set-author-to-complete readme|document|off` flips an existing "
                         "root)")
    ps.add_argument("--placeholder-file", dest="placeholder_files", action="append",
                    default=None, metavar="GLOB",
                    help="declare a corpus file (package-relative path or glob, matched against "
                         "the path and the bare file name) that is a PLACEHOLDER standing in "
                         "for data it does not contain -- e.g. a haplotype file that is really "
                         "another sample's. Placeholder files are IGNORED as evidence: the "
                         "evidence pack lists them, no role may cite one as a producer, and a "
                         "claim resting only on one is reported as unverified. Repeatable; "
                         "`set-placeholder-file` adds or clears declarations on an existing "
                         "root. A package's own README may declare them too (a line reading "
                         "'Placeholder files: <path-or-glob>'), and identical bytes under two different "
                         "sample names are detected as placeholder copies")
    ps.add_argument("--revises", default=None,
                    help=f"the number N of REVIEWED-AND-THEN-REVISED candidates per round: an "
                         f"integer or a comma-separated list, with the same rules as --rewrites "
                         f"(default: {','.join(str(x) for x in DEFAULTS['revises'])}). One "
                         f"$paper-review pass per round feeds all N $paper-revise sessions")
    ps.add_argument("--caption-limit", type=int, default=None,
                    help=f"the pipeline's PROXY cap for figure-legend length (check id M18; "
                         f"default: the venue profile's own default -- {DEFAULT_CAPTION_LIMIT} = "
                         f"no cap for a venue that publishes no legend number, or the venue's "
                         f"published limit when its profile carries one; e.g. "
                         f"{FIGURE_CAPTION_WORD_LIMIT}). Every legend's word count is ALWAYS "
                         f"enumerated; with a cap an over-cap legend is a reported (never "
                         f"enforced) formatting item, and with 0 the counts are recorded for "
                         f"you to compare with the venue's own limit. Legend length can never "
                         f"make a version ineligible or fail a decision")
    ps.add_argument("--vs-original-rule", choices=("median", "sign"), default=VS_ORIGINAL_RULE,
                    help="the anti-regression gate's decision rule: 'median' (default) makes a "
                         "fresh arm with a negative vs_original median ineligible; 'sign' fails "
                         "only when the exact one-sided sign test over that pair's directed "
                         "scores is significant at 0.05. The pair is 2*judges scores, so both "
                         "rules are coarse -- the sign counts and p are reported either way. "
                         "The sign rule needs >= 3 judges: at 2 judges the pair has 4 scores "
                         "and the smallest attainable one-sided p (4/4 losses) is 0.0625, so "
                         "setup refuses that combination instead of shipping a gate that can "
                         "never reject")
    ps.add_argument("--stop-after-no-progress", type=int, default=0, metavar="K",
                    help="adaptive stop (default 0 = off): once K CONSECUTIVE rounds pin the "
                         "round's own base (no demonstrable, non-regressing progress), `run` "
                         "stops before the next round instead of paying for another pool and "
                         "judge wave; `decide` treats the last completed round as the answer and "
                         "records the stop in decision.json. The fixed --rounds count remains the "
                         "hard cap")
    ps.add_argument("--format-policy", metavar="FILE",
                    help="JSON overrides for the code-side OOXML style/formatting scan "
                         "(paper_docx_format.py). Keys: journal_italics, quote_style, caption_line, "
                         "caption_space, title_page_header, url_style, max_em_dashes_per_1000, "
                         "unlink_zotero_fields, align_heading_sizes, blank_page_tolerance. The "
                         "scan is advisory; `decide --format-gate` promotes its high-severity "
                         "findings to decision problems")
    ps.add_argument("--format-fix", choices=list(FORMAT_FIX_MODES), default=DEFAULT_FORMAT_FIX,
                    help="auto (default) repairs the mechanical OOXML formatting defects "
                         "(break-only paragraph / blank page, legend spacing, heading keepNext, "
                         "running head on the title page, unintended italics outside Zotero "
                         "fields, hyperlink-vs-plain URL treatments, proofing markers) of the "
                         "pristine copy and of every stage package BEFORE it is fingerprinted "
                         "and judged, and records a FORMAT_FIX_*.json artifact next to each run; "
                         "text identity is verified by the fixer. off keeps the copy "
                         "byte-identical to --source and reports formatting only")
    ps.add_argument("--zotero", choices=list(ZOTERO_MODES), default=DEFAULT_ZOTERO_MODE,
                    help="Zotero reference-tooling policy for every agent session. The stage "
                         "prompts try the `zot` CLI (pyzotero-cli) first, then the Zotero MCP "
                         "service, and use the Zotero skill only as the fallback when both are "
                         "unavailable. "
                         "off = the run policy forbids all Zotero tooling (`zot` CLI, "
                         "MCP service or skill) and every stage prompt says so; the pipeline "
                         "does not uninstall the harness's MCP registration or skill, so "
                         "install with --no-zotero-mcp --no-external to remove them. Live "
                         "fields stay on the skills' manual route. "
                         "read = agents may resolve/verify references through the first "
                         "available route but never edit a citation field and never write to "
                         "the library. "
                         "edit (default) = also lets the revision and integration stages add, "
                         "remove or relink citations in their revised copy under the live-field "
                         "validation rules; the library itself stays read-only. "
                         "apply = also lets those stages apply ONE field update to ONE existing "
                         "library item, only after a written proposal and an independent re-fetch "
                         "(`--last-modified auto` makes a concurrent edit fail the write instead "
                         "of being overwritten); this writes to your remote Zotero account, so "
                         "choose it deliberately. No mode ever creates or deletes library items, "
                         "and guided-review/rewrite/judge sessions can never write")
    ps.set_defaults(func=cmd_setup)
    ps.add_argument("--review-split", choices=list(REVIEW_SPLIT_MODES), default="off",
                    help="run TWO review sessions per round on complementary scopes and merge "
                         "their findings ('phases': mechanical sweeps vs judgment+discovery; "
                         "'aspects': content/scientific vs packaging/compliance); off by default")
    ps.add_argument("--all-audit", action=_AuditSwitchAction,
                    choices=list(ALL_AUDIT_CHOICES), default="auto",
                    help="set EVERY stage-audit switch together (champion, revision, "
                         "concerns, response, config-fill, add-venue, conform/template-first, "
                         "response draft, feedback, rewrite and integrate). Each "
                         "canonical switch is the stage name plus -audit. This does not "
                         "toggle review-finding filtering (it is finding disposition, not "
                         "an audit) or the separate diagnostic defect/conflict passes. A "
                         "specific --*-audit flag after this option overrides it for that stage. "
                         "Values: on, off, on-with-both-judged (audit/repair and judge both the "
                         "pre- and post-repaired versions where applicable). Uppercase "
                         "ON/OFF/ON-WITH-BOTH-JUDGED override lowercase values in a conflict. "
                         "Values are case-sensitive. "
                         "`auto` (the default) leaves each stage-specific decision in force")
    ps.add_argument("--review-finding-filtering", dest="audit",
                    choices=list(REVIEW_FINDING_FILTERING_MODES),
                    default=DEFAULT_REVIEW_FINDING_FILTERING,
                    help="run the REVIEW-FINDING FILTER between the reviewer and the revisers: "
                         "one session that disposes every frozen finding (confirm, or drop WITH "
                         "evidence), attacks the reviewer's boilerplate 'OK' closures WITHOUT "
                         "filing new findings, and hands the filtered list to the revision arms. "
                         "This is finding disposition, not an audit of the champion. ON by "
                         "default; `--no-review-finding-filtering` skips it.")
    ps.add_argument("--no-review-finding-filtering", dest="audit",
                    action="store_const", const="off",
                    help="skip the review-finding filter (same as "
                         "--review-finding-filtering off)")
    ps.add_argument("--champion-audit", dest="champion_audit",
                    action=_AuditSwitchAction,
                    choices=list(AUDIT_SWITCH_CHOICES), default="on-with-both-judged",
                    help="audit and bounded-repair each round's selected champion before the "
                         "pre/post comparison. Default: on-with-both-judged (audit/repair and "
                         "judge both pre- and post-repaired versions). `on` audits/repairs; "
                         "`off` records the omitted check.")
    ps.add_argument("--no-champion-audit", dest="champion_audit",
                    action=_AuditOffAction,
                    help="disable the champion audit and its bounded repair")
    ps.add_argument("--revision-audit", dest="revision_audit_chain",
                    action=_AuditSwitchAction,
                    choices=list(AUDIT_SWITCH_CHOICES),
                    default="on-with-both-judged",
                    help="the independent post-revise chain (audit -> one bounded repair -> "
                         "verification) in every mode, including major/minor. Default: "
                         "on-with-both-judged (audit/repair plus the separate pre/post pair "
                         "panel in judged rounds); --no-revision-audit disables the audit AND "
                         "every run after it, so only the revised candidate competes (the skip "
                         "is recorded and the round is never reported clean). "
                         "--no-review-finding-filtering controls only the earlier "
                         "review-disposition stage")
    ps.add_argument("--no-revision-audit", dest="revision_audit_chain",
                    action=_AuditOffAction,
                    help="disable the post-revise audit and all subsequent runs")
    ps.add_argument("--concerns-audit", dest="concern_audit", action=_AuditSwitchAction,
                    choices=list(AUDIT_SWITCH_CHOICES), default="off",
                    help="audit the GENERATED concern ledger (and its JF finding list) with an "
                         "independent session, then apply its dispositions in ONE repair pass. "
                         "OFF by default for major/minor revisions. The audit disposes every "
                         "concern (confirmed / defective / dropped) against the HUMAN feedback; "
                         "the repair corrects/removes only confirmed rows and regenerates the "
                         "finding list. OFF records the skip and the scoped revision consumes "
                         "the generated ledger unaudited.")
    ps.add_argument("--no-concerns-audit", dest="concern_audit",
                    action=_AuditOffAction, help="same as --concerns-audit off")
    ps.add_argument("--response-audit", action=_AuditSwitchAction,
                    choices=list(AUDIT_SWITCH_CHOICES), default="off",
                    help="audit the RESPONSE-TO-REVIEWERS letter + response_map.json with an "
                         "independent session, then repair only confirmed defects in a second "
                         "session. OFF by default in every mode that writes a response. The "
                         "repair edits only response/ and never the manuscript; a claim the "
                         "final package does not support is corrected or downgraded, never "
                         "invented.")
    ps.add_argument("--no-response-audit", dest="response_audit",
                    action=_AuditOffAction, help="same as --response-audit off")
    audit_help = {
        "config_audit": ("config-fill", "the setup inference writer that fills "
                         "config/venue.json (venue, journal, article type, document roles)",
                         "--config-fill-audit"),
        "add_venue_audit": ("add-venue", "the venue-profile author (profile, README and "
                            "downloaded exemplars)", "--add-venue-audit"),
        "template_audit": ("conform", "the conform/template writer that builds out/",
                           "--conform-audit"),
        "response_draft_audit": ("response draft", "the pre-revision response plan writer",
                                 "--response-draft-audit"),
        "feedback_audit": ("feedback", "the non-scoped concern-ledger enumeration writer",
                           "--feedback-audit"),
        "rewrite_audit": ("rewrite", "each rewritten candidate", "--rewrite-audit"),
        "integrate_audit": ("integrate", "each integrated candidate", "--integrate-audit"),
    }
    for _dest, (_agent, _what, _flag) in audit_help.items():
        ps.add_argument(_flag, dest=_dest, action=_AuditSwitchAction,
                        choices=list(AUDIT_SWITCH_CHOICES), default="off",
                        help=f"audit/repair {_what} ({_agent}); OFF by default; on enables "
                             f"the independent write audit/repair chain")
        ps.add_argument("--no-" + _flag[2:], dest=_dest,
                        action=_AuditOffAction, default=argparse.SUPPRESS,
                        help=f"same as {_flag} off")
    ps.add_argument("--guided-review",
                    dest="guided_review", choices=list(GUIDED_REVIEW_MODES),
                    default=GUIDED_REVIEW_DEFAULT,
                    help="run the round's GUIDED review -- the general checklist pass "
                         "(M1-M36 / J1-J5 and its D0-D5 discovery round) -- beside the "
                         "COLD-START review. ON by default, which is the pipeline's documented plan. OFF "
                         "(`--no-guided-review`) runs the COLD-START REVIEW ALONE: its X-9xx rows "
                         "become the round's frozen finding list, and every class the guided "
                         "review owns is recorded as a NAMED GAP (in the frozen review view, in "
                         "the audit/revise prompts and in state.json) -- never as a clean "
                         "result. When the stage runs, the round records it as the run kind "
                         "`guided_review`, the run id `r<r>_guided_review` and the area "
                         "`guided_review/`. Refused with a concern-scoped revision mode, "
                         "with --review-split, "
                         "with `--cold-start-review off` ONLY when the schedule also has no "
                         "rewrite arm (otherwise setup plans zero revisions and records a "
                         "NAMED GAP: both review sources are off), "
                         "and outside a "
                         "full-scope round")
    ps.add_argument("--no-guided-review",
                    dest="guided_review", action="store_const",
                    const="off",
                    help="run the cold-start review alone (same as --guided-review off); the "
                         "guided review's classes are recorded as a named gap")
    ps.add_argument("--execution-profile", choices=list(EXECUTION_PROFILES),
                    default=EXECUTION_PROFILE_DEFAULT,
                    help="the instruction profile the stages run under. `high` (default) is "
                         "the pipeline exactly as it has always been: every rule inlined in "
                         "every session prompt, byte for byte. `medium` keeps every rule but "
                         "stops INLINING the elaborative ones: each stage prompt carries the "
                         "contract, the finding schema and the completion marker, and the long "
                         "rule sections are written to INSTRUCTIONS/PROFILE_RULES.md in the "
                         "session sandbox and referenced for a bounded read. It is a payload "
                         "choice, not a model-class claim: it is valid for any harness whose "
                         "per-call instruction budget makes inlining expensive, and it asserts "
                         "nothing about the model or its context window. The "
                         "postchecks, the coverage table and every deliverable are UNCHANGED. "
                         "Not to be confused with the model's reasoning effort (see "
                         "PAPER_AGENT_REASONING_EFFORT), which this flag does not touch")
    ps.add_argument("--cold-start-review",
                    dest="cold_start_review", choices=list(COLD_START_REVIEW_MODES),
                    default=COLD_START_REVIEW_DEFAULT,
                    help="run an INDEPENDENT COLD-START REVIEW session in parallel with every full-scope "
                         "round's review: a cold-context INDEPENDENT discovery pass that is "
                         "given ONLY the corpus (the submission documents and the evidence "
                         "areas, raw-data/ and code/ included) -- never a finding list. It is "
                         "GENERIC on purpose: any defect class may be filed, in the standard "
                         "categories and severities, and wherever a defect can be shown by a "
                         "computation the finding declares a small re-runnable script and the "
                         "value it prints. The orchestrator re-runs every declared verifier and "
                         "FAILS the attempt when the computation does not reproduce. Its "
                         "findings are X-9xx rows of the same standing as the discovery round's "
                         "X-* findings (the reviser must resolve them, the auditor may only drop "
                         "them with evidence, the integrator must reconcile them). ON by default "
                         "(`--no-cold-start-review` turns it off; `set-cold-start-review off` does the "
                         "same on an existing root); it adds `r<r>_cold_start_review` beside "
                         "`r<r>_guided_review`, "
                         "and the audit/revision sessions wait for it. Skipped in a "
                         "formatting-writing polish round")
    ps.add_argument("--no-cold-start-review",
                    dest="cold_start_review", action="store_const",
                    const="off", help="turn the cold-start review off (same as --cold-start-review off)")
    ps.add_argument("--placeholder-lookup", choices=list(PLACEHOLDER_LOOKUP_MODES),
                    default=DEFAULT_PLACEHOLDER_LOOKUP,
                    help="online (default) = the orchestrator resolves searchable hand-off "
                         "markers itself (`[AUTHOR_TO_COMPLETE: state whether this work has been "
                         "posted to a preprint server ...]`) through public APIs (Europe PMC / "
                         "OpenAlex / Crossref, NCBI E-utilities, GitHub, Zenodo, ORCID), writes "
                         "the verdicts (`found` / `absent` = a verified negative / `error`) into "
                         "work/PLACEHOLDER_LOOKUP.md and work/IDENTIFIERS.md, and requires the "
                         "package-producing stages to dispose them -- an answerable marker may "
                         "not ship. off = record the questions and check nothing (useful offline)")
    ps.add_argument("--no-placeholder-lookup", dest="placeholder_lookup",
                    action="store_const", const="off",
                    help="turn the identifier/placeholder lookups off (same as "
                         "--placeholder-lookup off)")
    ps.add_argument("--strict-artifacts", dest="artifact_policy", nargs="?", const="on",
                    choices=list(ARTIFACT_POLICIES), default=None,
                    help="what a boilerplate/unfilled decision artifact does to a stage attempt: "
                         "`on` (default) fails it; `fix` first spends ONE scoped repair session "
                         "on the failed attempt's decision tables -- it may only fill cells, from "
                         "evidence already in the rows, and may only CHANGE files the stage wrote "
                         "(a missing ledger/report/marker is never authored: that attempt fails "
                         "and the stage is re-run) -- and the SAME postcheck then judges it -- "
                         "and a repair that does not clear the problem is a failed attempt like "
                         "any other; `off` records the detector's report as a warning. The "
                         "detectors always RUN and are recorded either way. Bare "
                         "`--strict-artifacts` means `on`")
    ps.add_argument("--fix-artifacts", dest="artifact_policy", action="store_const", const="fix",
                    help="same as --strict-artifacts fix")
    ps.add_argument("--tolerate-fail", dest="tolerate_fail",
                    action="store_const", const=True, default=None,
                    help="keep a stage that exhausts its retries from terminating the "
                         "invocation: use that run's BEST FAILED TRIAL (most required output "
                         "files produced, then fewest FAIL messages), print it as "
                         "TOLERATED_FAIL, and continue with its output. The result stays "
                         "PROVISIONAL and is never certified. OFF by default (a failed stage "
                         "leaves the round incomplete and `run` exits 3). `setup` records it; "
                         "`run` can override it for one invocation")
    ps.add_argument("--no-tolerate-fail", dest="tolerate_fail",
                    action="store_const", const=False,
                    help="use the strict failure path (the default; same as omitting the pair)")
    # The previous spelling of the same policy; kept as a hidden alias.
    ps.add_argument("--almost-fail", dest="tolerate_fail",
                    action="store_const", const=True, help=argparse.SUPPRESS)
    ps.add_argument("--no-almost-fail", dest="tolerate_fail",
                    action="store_const", const=False, help=argparse.SUPPRESS)

    decide_opts = argparse.ArgumentParser(add_help=False)  # shared by decide / run-decide
    decide_opts.add_argument("--package-winner", action="store_true",
                             help="copy the final champion's pinned corpus into <root>/final/; "
                                  "REFUSED when the champion cannot be re-derived, the "
                                  "content-addressed chain is broken, an enabled gate fails, the "
                                  "final round is incomplete or a ranked panel is incomplete. An "
                                  "auto-promoted (unjudged) winner IS packaged, but it is "
                                  "labelled PROVISIONAL -- never a certified panel result")
    decide_opts.add_argument("--require-complete", action="store_true",
                             help="exit 4 unless the answer is a complete, non-provisional "
                                  "decision: an incomplete round, a tolerated stage failure and "
                                  "an auto-promoted (unjudged) winner also exit 4")
    decide_opts.add_argument("--format-gate", action="store_true",
                             help="turn the code-side OOXML style/formatting scan's HIGH-severity "
                                  "findings for the final winner (break-only paragraph / blank "
                                  "page, tracked changes, unreadable package) into decision "
                                  "problems (exit 5). Off by default: the scan is reported only, "
                                  "and `python paper_docx_format.py fix FILE --out OUT` repairs the "
                                  "mechanical ones")
    decide_opts.add_argument("--residual-gate", action="store_true",
                             default=DEFAULT_RESIDUAL_GATE,
                             help="refuse to CERTIFY a champion that still carries a residual the "
                                  "pipeline itself can see: a `searchable` hand-off marker the "
                                  "lookup engine answered (`found`/`absent`), a review whose "
                                  "decision artifacts were boilerplate or unfilled, or an "
                                  "integration ledger row that would undo a resolved finding. ON "
                                  "by default (`--non-residual-gate` records them as advisory): "
                                  "the residuals are always recorded in decision.json / the "
                                  "decision report, and this gate turns the GATING ones into "
                                  "problems (exit 5). Unsourced numbers stay advisory")
    decide_opts.add_argument("--non-residual-gate", dest="residual_gate", action="store_false",
                             help="record the residual items instead of failing the decision")
    decide_opts.add_argument("--require-ready", action="store_true",
                             help="turn the published package's own findings into blockers: a "
                                  "form that renders as the Adobe shell, an unfilled required "
                                  "document, or internal working material shipped in the package "
                                  "makes the decision NOT CERTIFIED (exit 5) instead of merely "
                                  "recorded. The readiness verdict and the findings are always "
                                  "written to decision.json and the status readme; this flag only "
                                  "turns them into a gate.")
    decide_opts.add_argument("--unlink-zotero-fields", action="store_true",
                             help="OFF BY DEFAULT. Refuse rather than silently ignore a "
                                  "post-pin flatten: the "
                                  "published copy must remain the judged pin. To flatten, set "
                                  "format_policy.unlink_zotero_fields (or "
                                  "unlink_zotero_fields_at_publish) before `run`, so every "
                                  "candidate is flattened before it is scored; otherwise the "
                                  "author unlinks fields manually.")
    decide_opts.add_argument("--change-history", dest="change_history",
                             action="store_const", const=True, default=None,
                             help="append a git-commit-style summary of submission-file "
                                  "changes to the sibling corpus.change_history.md outside "
                                  "the published corpus (ON by default; `decide`/`run-decide`)")
    decide_opts.add_argument("--no-change-history", dest="change_history",
                             action="store_const", const=False,
                             help="do not run the change-history agent; leave any existing "
                                  "corpus.change_history.md content unchanged")
    decide_opts.add_argument("--change-history-agent-cmd", default=None, metavar="JSON",
                             help="JSON argv list for the lightweight change-history agent; "
                                  "otherwise PAPER_CHANGE_HISTORY_CMD, then the recorded "
                                  "judge/producer agent backend")
    decide_opts.add_argument("--change-history-timeout", type=int, default=None,
                             metavar="SECONDS",
                             help="timeout for the change-history agent (default: 6h / 21600 seconds; 0 = no timeout)")
    # Shared by run / run-decide / decide: the optional LLM cross-judge conflict
    # audit (the deterministic pass and the manual TODO files always run).  The
    # LLM pass itself is OFF by default -- the LLM defect triage covers the same
    # ground -- and runs only when asked for here or via PAPER_CONFLICT_AGENT_CMD.
    conflict_opts = argparse.ArgumentParser(add_help=False)
    conflict_opts.add_argument("--conflict-agent", choices=list(CONFLICT_AGENT_CHOICES),
                               default=None,
                               help="backend for the cross-judge conflict audit; the LLM pass "
                                    "is OFF by default (only the mechanical conflicts are "
                                    "written) and this flag (or PAPER_CONFLICT_AGENT_CMD) turns "
                                    "it on; 'manual' keeps the deterministic check only")
    conflict_opts.add_argument("--conflict-agent-cmd", default=None,
                               help="JSON argv list for the conflict audit only (wins over "
                                    "--conflict-agent)")
    conflict_opts.add_argument("--no-conflict-agent", action="store_true",
                               help="skip the LLM cross-judge conflict audit; the deterministic "
                                    "conflict check and the manual TODO files are still written")
    # Shared by run / run-decide / decide: the LLM defect triage (diagnostic).
    # OFF by default; explicit --defect-triage[-cmd] / PAPER_DEFECT_TRIAGE_CMD
    # enables it. It labels every round<N>_defects.csv row TP/FP and writes the
    # triageTP_* report family. It never feeds the champion selection.
    defect_triage_opts = argparse.ArgumentParser(add_help=False)
    defect_triage_opts.add_argument("--defect-triage", choices=list(CONFLICT_AGENT_CHOICES),
                                   default=None,
                                   help="backend for the diagnostic LLM defect triage (OFF by "
                                        "default; 'manual' skips it)")
    defect_triage_opts.add_argument("--defect-triage-cmd", default=None,
                                   help="JSON argv list for the defect triage only (wins over "
                                        "--defect-triage)")
    defect_triage_opts.add_argument("--no-defect-triage", action="store_true",
                                   help="skip the LLM defect triage (no triageTP_* files are "
                                        "written; the non-triaged reports are unchanged)")
    run_opts = argparse.ArgumentParser(add_help=False)   # shared by run / run-decide
    add_content_edit_policy_opts(run_opts, default=True)   # config unless explicitly passed
    run_opts.add_argument("--champion-select", choices=list(CHAMPION_SELECT_MODES),
                          default=None, metavar="MODE", help=CHAMPION_SELECT_HELP)
    run_opts.add_argument("--tolerate-fail", dest="tolerate_fail",
                          action="store_const", const=True, default=None,
                          help="override the root's failure policy for this invocation: when a "
                               "run exhausts its retries, use its BEST FAILED TRIAL (most "
                               "required output files, then fewest FAIL messages) as the stage's "
                               "result and continue with it. The stage prints TOLERATED_FAIL; "
                               "the decision stays PROVISIONAL and is never certified. Default: "
                               "the root's policy (strict FAIL unless setup recorded it)")
    run_opts.add_argument("--no-tolerate-fail", dest="tolerate_fail",
                          action="store_const", const=False,
                          help="use the strict failure path for this invocation (overrides a "
                               "root that recorded --tolerate-fail)")
    run_opts.add_argument("--almost-fail", dest="tolerate_fail",
                          action="store_const", const=True, help=argparse.SUPPRESS)
    run_opts.add_argument("--no-almost-fail", dest="tolerate_fail",
                          action="store_const", const=False, help=argparse.SUPPRESS)
    run_opts.add_argument("--jobs", type=int, default=DEFAULTS["jobs"],
                    help=f"concurrent agent sessions (default: {DEFAULTS['jobs']})")
    run_opts.add_argument("--timeout", type=int, default=None,
                    help="per-run timeout seconds (default: 6h; manual mode: none)")
    run_opts.add_argument("--max-turns", type=int, default=DEFAULTS["max_turns"],
                    help=f"model-turn cap for one agent session (default: "
                         f"{DEFAULTS['max_turns']}; 0 = unlimited). A long-horizon stage "
                         f"needs hundreds of turns, but a looping session must still stop: "
                         f"the orchestrator counts the harness's own turn-end events and "
                         f"kills the session at the cap")
    run_opts.add_argument("--retries", type=int, default=DEFAULTS["retries"],
                    help=f"automatic retries after a CONTENT failure (default: "
                         f"{DEFAULTS['retries']} -> three attempts); a harness/LLM-transport "
                         f"failure defaults to {DEFAULTS['harness_retries']} retries "
                         f"(seven attempts). An explicit non-default value overrides BOTH "
                         f"budgets; each retry waits "
                         f"base*2^(n-1) seconds so a transient LLM/CLI failure does not shrink "
                         f"the judge panel")
    run_opts.add_argument("--retry-backoff", type=int, default=DEFAULTS["retry_backoff"],
                    help=f"base seconds of the exponential retry backoff (default: "
                         f"{DEFAULTS['retry_backoff']}, 0 = retry immediately)")
    run_opts.add_argument("--retry-backoff-max", type=int, default=DEFAULTS["retry_backoff_max"],
                    help=f"cap on a single backoff wait in seconds (default: "
                         f"{DEFAULTS['retry_backoff_max']})")
    run_opts.add_argument(
        "--manual", action="store_true",
        help="stage every session prompt for manual completion instead of launching an "
             "agent (the former `--agent manual`)")
    run_opts.add_argument("--agent-harness", choices=list(AGENT_HARNESS_CHOICES),
                    type=agent_choice, default=None, metavar="NAME",
                    help="the CLI that runs the sessions: dsh (DeepSeek Harness, the default), "
                         "gpt-codex (OpenAI Codex), claude-code (Claude Code). Combine with "
                         "--agent-model; when only this is given, the harness's default model "
                         "is used (dsh->deepseek-flash, gpt-codex->gpt-sol, "
                         "claude-code->claude-sonnet)")
    run_opts.add_argument("--agent-model", type=_agent_model_arg, default=None,
                    metavar="NAME_OR_URL",
                    help="the model the harness runs: deepseek-flash (default), gpt-sol, "
                         "gpt-terra, claude-opus, claude-sonnet, qwen38-27b, "
                         "dots3-note-preview, OR an http(s) OpenAI-compatible "
                         "chat-completions endpoint URL (e.g. "
                         "http://127.0.0.1:8000/v1/chat/completions). A URL requires "
                         "dsh (the default harness) and --agent-model-api-key (or "
                         "PAPER_AGENT_MODEL_API_KEY) when the endpoint needs a key; "
                         "--agent-model-name names "
                         "the model when the endpoint serves more than one. When only "
                         "this is given, the model's default harness is used "
                         "(GPT->gpt-codex, Claude->claude-code, DeepSeek/Qwen/Dots/URL->dsh)")
    run_opts.add_argument("--agent-model-api-key", default=None, metavar="KEY",
                    help="API key for a custom --agent-model endpoint URL; it is exported "
                         "to the adapter through PAPER_AGENT_MODEL_API_KEY, never written "
                         "into the generated provider config or the run record. Prefer the "
                         "environment variable when the process list must not show it")
    run_opts.add_argument("--agent-model-name", default=None, metavar="MODEL",
                    help="the provider's model id for a custom --agent-model endpoint URL "
                         "that serves more than one model (e.g. an OpenRouter model id); "
                         "when omitted, a single model listed by /v1/models is used")
    run_opts.add_argument("--agent-model-prep-json", default=None, metavar="JSON",
                    help="a JSON object merged into each request to a custom "
                         "--agent-model endpoint (temperature, max_tokens, "
                         "reasoning_effort, ...). It may be incomplete: keys it omits keep "
                         "the harness defaults, and nested objects merge key by key. "
                         "Applies only to a custom endpoint URL")
    run_opts.add_argument("--reasoning-effort", type=str.lower, default=None,
                    choices=list(_model_runtime.REASONING_EFFORT_LEVELS),
                    metavar="LEVEL",
                    help="reasoning level every session requests from the selected model: "
                         "off, minimal, low, medium, high, xhigh or max. It overrides the "
                         "model's shared default and the per-family overrides, and it also "
                         "reaches GPT/Claude, whose default is otherwise the model's own. "
                         "A level the model's wire does not document maps to its nearest one "
                         "(deepseek medium->high; qwen high/max->xhigh). Also "
                         "$PAPER_AGENT_REASONING_EFFORT")
    run_opts.add_argument("--no-template-stage", action="store_true",
                          help="do NOT author the package inside the journal's Word templates "
                               "before the round (the default is to run that stage first in "
                               "the `init` AND `transfer` journal modes, since it defines the "
                               "submission the round starts from)")
    run_opts.add_argument("--agent-cmd", default=None,
                    help="JSON argv list overriding the agent command")
    run_opts.add_argument(
        "--judge-manual", action="store_true",
        help="stage the judge session prompts for manual completion (the former "
             "`--judge-agent manual`)")
    run_opts.add_argument("--judge-agent-harness", choices=list(AGENT_HARNESS_CHOICES),
                    type=agent_choice, default=None, metavar="NAME",
                    help="the CLI for judge sessions only. When neither judge option is "
                         "given, the producer's pair is inherited; a lone judge option "
                         "fills its counterpart from the harness/model default")
    run_opts.add_argument("--judge-agent-model", type=_agent_model_arg, default=None,
                    metavar="NAME_OR_URL",
                    help="the model for judge sessions only (same choices and custom-URL "
                         "rules as --agent-model). When neither judge option is given, the "
                         "producer's pair is inherited. The judge still sees only the "
                         "anonymized comparison")
    run_opts.add_argument("--judge-agent-model-api-key", default=None, metavar="KEY",
                    help="API key for a custom --judge-agent-model endpoint URL (exported "
                         "through PAPER_JUDGE_AGENT_MODEL_API_KEY; prefer the environment "
                         "variable when the process list must not show it)")
    run_opts.add_argument("--judge-agent-model-name", default=None, metavar="MODEL",
                    help="the provider's model id for a custom --judge-agent-model "
                         "endpoint URL that serves more than one model")
    run_opts.add_argument("--judge-agent-model-prep-json", default=None, metavar="JSON",
                    help="the judge-side --agent-model-prep-json (same merge contract; "
                         "applies only to a custom judge endpoint URL)")
    run_opts.add_argument("--judge-agent-cmd", default=None,
                    help="JSON argv list for judge sessions only (default: --agent-cmd)")
    run_opts.add_argument("--profile-agent-cmd", default=None, metavar="JSON",
                          help="JSON argv for a deferred venue-profile authoring session; "
                               "defaults to --infer-agent-cmd, then PAPER_PROFILE_AGENT_CMD")
    run_opts.add_argument("--profile-timeout", type=int, default=None, metavar="SECONDS",
                          help="timeout for a deferred venue-profile authoring session "
                               "(default: 6h / 21600s)")
    run_opts.add_argument("--infer-agent-cmd", default=None, metavar="JSON",
                          help="JSON argv for deferred setup inference/document roles")
    run_opts.add_argument("--poll", type=int, default=DEFAULTS["poll"],
                    help="manual-mode completion poll interval seconds (default: 10)")
    run_opts.add_argument("--only", metavar="SELECTION",
                    help="run only a subset of the pipeline in this invocation. Items are "
                         "comma-separated and combine as a UNION: a ROUND ordinal or range "
                         "(--only 1,2 = only rounds 1 and 2, every stage; --only 1-3), a STAGE "
                         "name (--only audit = that stage in every round; guided_review, "
                         "cold_start_review, rewrite, audit, revise, integrate, judge, and the "
                         "journal modes' feedback, concerns, concern_audit, concern_repair, "
                         "response_draft, response, response_audit, response_repair; `review` "
                         "selects BOTH discovery passes; aliases w, a/a2, i, merge, j, fb, ca, "
                         "cr, rd, resp, ra, rr), "
                         "ROUND:STAGE (--only 2:merge,3:judge = round 2's integration and round "
                         "3's judge; '.' and '/' also separate, 'all' stands for every stage), or "
                         "ONE AGENT SESSION instead of its whole stage: --only wstruct1 runs only "
                         "the structural rewrite, --only wsent1 the sentence rewrite, --only "
                         "integrator1 only i1, --only reviser1 only a2 (the first revise arm), "
                         "--only r1_wstruct1 only round 1's structural rewrite, --only wstruct1 "
                         "that session in every round that has it, --only guided_review / --only "
                         "audit the review / audit session. One JUDGE session is --only "
                         "r1_judge_wstruct1_j1 (round 1's structural rewrite, judge 1), --only "
                         "wstruct1_j1 (no round) or --only judge1 (judge 1 of every version). "
                         "A session item runs ONLY that step and then stops: it never continues into "
                         "a step it did not select, so a judge SESSION runs its sessions and leaves "
                         "the round UNDECIDED (no winner, no pin, the next round is not entered) -- "
                         "the judge STEP (`--only judge`, a bare round, `all`) is what also selects "
                         "the round decision, and it runs the remaining panel (sessions already done "
                         "are kept) before pinning. "
                         "Nothing else is started in this invocation; a round whose other stages are "
                         "still pending stays incomplete and is resumed by a later `run` (or "
                         "another `--only`). Use `retry --run <ID>` first when you want a "
                         "completed stage to run again. Examples: --only 1,2  |  --only review  |  "
                         "--only review,revise  |  --only 2:merge  |  --only merge  |  "
                         "--only judge  |  --only wstruct1  |  --only integrator2. "
                         "`agents --root <dir> --only <selection>` prints the session names a "
                         "selection would run without starting anything")
    run_opts.add_argument("--no-redline", action="store_true",
                    help="skip the automatic tracked-changes generation after each round "
                         "(the `redline` command still works)")
    run_opts.add_argument("--no-track", action="store_true",
                    help="skip the automatic difference-tracking copies (the stage-time hook "
                         "and the round-close pass) and the persistent PDF renders (the "
                         "`track` command still works)")
    run_opts.add_argument("--tolerate-author-tokens", "--author-placeholder",
                          dest="tolerate_author_tokens", nargs="?", default=None,
                          const=",".join(DEFAULT_AUTHOR_TOKENS), metavar="TOKENS",
                          help="tolerate author-supplied-value markers in the package and let "
                               "the stage PASS: the bare flag tolerates "
                               + ", ".join(DEFAULT_AUTHOR_TOKENS)
                               + "; pass a comma-separated list to choose. A writer fills an "
                               "author-only item with the FIRST token. Omitting the flag (or "
                               "passing an EMPTY value) is the default: the stage FAILS with a "
                               "message and retries while attempts remain. Recorded in "
                               "pipeline_config.json and reported as a named gap")
    run_opts.add_argument("--no-wait", action="store_true",
                    help="manual mode: print the prompts for runs whose dependencies are "
                         "satisfied and exit without waiting")
    pr = sub.add_parser("run", parents=[common, run_opts, conflict_opts, defect_triage_opts],
                        help="execute pending rounds")
    pr.set_defaults(func=cmd_run)

    prd = sub.add_parser("run-decide",
                         parents=[common, run_opts, decide_opts, conflict_opts, defect_triage_opts],
                         help="run the pending rounds, then decide in series")
    # The only storage-compaction trigger: the END of a run-decide. Linking
    # while stages are still writing would make one chmod/write corrupt every
    # copy, so there is no --compact on `run` or `decide` (2026-12-13).
    prd.add_argument("--compact", choices=list(COMPACT_MODES), default="auto",
                     help="reclaim `runs/` space after the run-decide finishes: auto "
                          "(default) = reflink when the filesystem supports copy-on-write, "
                          "else a full copy (hardlink is a deprecated alias for copy: the "
                          "integrity checks reject multiply-linked files); prune-only "
                          "deletes failed-attempt sandboxes; off disables. The exact "
                          "command is printed and logged to reports/compaction.json")
    prd.add_argument("--compact-keep-latest", type=int, default=None, metavar="N",
                     help="prune the failed-attempt sandboxes, keeping only the N newest "
                          "(0 prunes them all). Not given: nothing is pruned unless "
                          "--compact prune-only is selected")
    prd.set_defaults(func=cmd_run_decide)

    prl = sub.add_parser("redline", parents=[common],
                         help="write tracked-changes .docx (non-revised -> revised and "
                              "setup --source -> revised) for every candidate")
    prl.add_argument("--round", type=int, default=None, help="only this round (default: all)")
    prl.add_argument("--version", default="all",
                     help="one candidate version id (a1/wstruct1/wsent1/a2/i1/...), a comma-separated list "
                          "of them, or all (default: every candidate of each requested round, "
                          "i.e. the round's rewrites, revisions and integrated candidates)")
    prl.add_argument("--tool", choices=list(REDLINE_TOOLS), default="auto",
                     help="auto (default): the docx-compare MCP tool (Word's own compare engine) "
                          "first, then python-redlines[docxodus], docx-trackdiff and the built-in "
                          "OOXML diff -- under auto a backend whose markup overstates the change "
                          "(see redline_fidelity) is passed over for the next, and the "
                          "least-marked result is kept; or force one backend (its result is kept "
                          "and the fidelity caveat reported); `none` writes only the "
                          "manifest/report")
    prl.add_argument("--redline-cmd", default=None,
                     help="JSON argv list for any other tool, with {base} {revised} {out} "
                          "placeholders")
    prl.set_defaults(func=cmd_redline)

    ptrk = sub.add_parser("track", parents=[common],
                          help="write the per-version difference-tracking copies "
                               "(<name>.tracking-<baseline>.<ext>, or their "
                               "logging-<baseline>.<ext> fallbacks) and the persistent "
                               "PDF renders")
    ptrk.add_argument("--round", type=int, default=None, help="only this round (default: all)")
    ptrk.add_argument("--version", default="all",
                      help="one version id (a1/wstruct1/wsent1/a2/i1/...), a comma-separated list of them, "
                           "or all (default: every version of each requested round, plus that "
                           "round's published winner)")
    ptrk.add_argument("--tool", choices=list(REDLINE_TOOLS), default="auto",
                      help="the .docx backend(s) to try: auto (default) uses the docx-compare "
                           "MCP tool (Word's own compare engine) first, then the redline chain; "
                           "`none` writes NO .docx copy at all (not even a logging "
                           "fallback); a skipped comparison row records the reason")
    ptrk.add_argument("--redline-cmd", default=None,
                      help="JSON argv list for any other .docx differ, with {base} {revised} "
                           "{out} placeholders")
    ptrk.add_argument("--no-pdf", action="store_true",
                      help="skip the PDF compile/convert pass (tracking only)")
    ptrk.set_defaults(func=cmd_track)

    pst = sub.add_parser("status", parents=[common], help="show round/run status")
    pst.set_defaults(func=cmd_status)

    psync = sub.add_parser(
        "sync-code", parents=[common],
        help="copy the maintained module bundle (paper_refine_pipeline.py, "
             "paper_docx_format.py, paper_redlines_adapter.py, the "
             "qwen/dots/model adapters, the agent-common/agent_common/ runtime files "
             "(model_runtime.py, llm_retry.py, llm_policy.json, "
             "model_catalog.json), and the docx shims) into a "
             "root and record their digests")
    psync.set_defaults(func=cmd_sync_code)

    ptr = sub.add_parser("trend", parents=[common],
                         help="report the improvement chain across several pipeline roots "
                              "(per round: champion, its paired margins, and the per-tier issue "
                              "census). Read-only: no root is modified, no lock is taken")
    ptr.add_argument("--roots", nargs="+", default=None, metavar="ROOT",
                     help="the roots to report; the ORDER is inferred from each root's recorded "
                          "`source` (the chain of corpus inputs) when it can be, "
                          "otherwise the order given here is kept. Default: --root alone")
    ptr.add_argument("--out", default=None, metavar="FILE",
                     help="also write the markdown report to FILE")
    ptr.add_argument("--csv", default=None, metavar="FILE",
                     help="also write the per-round rows to FILE as CSV (for plotting)")
    ptr.set_defaults(func=cmd_trend)

    # The sessions' own pre-flight (see `sandbox_selfcheck`): the stage prompts
    # tell every session to run it in the sandbox BEFORE it writes the marker.
    # Deliberately root-free and read-only, so a session (or the operator) can
    # ask "what would the postcheck say about this sandbox?" at any time.
    psc = sub.add_parser("selfcheck",
                         help="print the postcheck's own paperwork verdict for one sandbox "
                              "(the marker and its location, the deliverables, the decision "
                              "tables, the audit sheet); read-only, needs no --root")
    psc.add_argument("--sandbox", required=True,
                     help="the run's sandbox (the directory holding PROMPT.md)")
    psc.add_argument("--stage", required=True, choices=list(SELFCHECK_STAGES),
                     help="the run's stage/kind")
    psc.add_argument("--run-id", default=None,
                     help="the run id the marker must name (default: the sandbox's own name)")
    psc.add_argument("--round", type=int, default=0,
                     help="the round the marker must name (0 = do not check the round)")
    psc.add_argument("--fail-tier", type=recovery_fail_tier_arg,
                     default=argparse.SUPPRESS, metavar="TIER",
                     help=_shared.fail_tier_help())
    psc.set_defaults(func=cmd_selfcheck)

    psw2 = sub.add_parser("adopt-sweep",
                          help="validate a guided_review/round2/new_sweeps.md proposal file and, with "
                               "--yes, append its proposals to the skill's references/sweeps.md "
                               "(re-syncing the standalone prompt's appendix)")
    psw2.add_argument("--proposals", required=True, metavar="PATH",
                      help="the proposal file, or a review sandbox carrying "
                           "guided_review/round2/new_sweeps.md")
    psw2.add_argument("--sweeps", default=None, metavar="PATH",
                      help="target sweeps.md (default: paper-skills/paper-review/references/"
                           "sweeps.md beside this script)")
    psw2.add_argument("--yes", action="store_true",
                      help="append the validated proposal(s); without it this is a dry run")
    psw2.add_argument("--fail-tier", type=recovery_fail_tier_arg,
                      default=argparse.SUPPRESS, metavar="TIER",
                      help=_shared.fail_tier_help())
    psw2.set_defaults(func=cmd_adopt_sweep, root=None)

    pag = sub.add_parser("agents", parents=[common],
                         help="list the agent session names each round will run (a dry plan)")
    pag.add_argument("--only", metavar="SELECTION",
                     help="preview the sessions an equivalent `run --only SELECTION` invocation "
                          "would drive (the same grammar, including single agents such as "
                          "`wstruct1`, `r1_wstruct1` or `r1_judge_wstruct1_j1`)")
    pag.add_argument("--pending", action="store_true",
                     help="hide the sessions that already finished (only what may still run)")
    pag.add_argument("--json", action="store_true",
                     help="machine-readable output: {root, only, rounds:[{round, producing:[…], "
                          "judge:[…], …]}")
    pag.set_defaults(func=cmd_agents)

    pcf = sub.add_parser("conflicts", parents=[common],
                         help="audit each round's judge panel for cross-judge conflicts and "
                              "write the manual TODO list")
    pcf.add_argument("--round", type=int, default=None, metavar="R",
                     help="audit only this round (default: every round that has judge sheets)")
    pcf.add_argument("--agent", choices=list(CONFLICT_AGENT_CHOICES), default="manual",
                     help="backend for the LLM conflict audit (default: manual = the "
                          "deterministic check only; pass codex-lite/codex/claude/dsh, or "
                          "set PAPER_CONFLICT_AGENT_CMD, to add the LLM pass)")
    pcf.add_argument("--agent-cmd", default=None,
                     help="JSON argv list overriding the agent command")
    pcf.add_argument("--conflict-agent", choices=list(CONFLICT_AGENT_CHOICES), default=None,
                     help="override --agent for the conflict audit only")
    pcf.add_argument("--conflict-agent-cmd", default=None,
                     help="JSON argv list for the conflict audit only")
    pcf.add_argument("--timeout", type=int, default=None,
                     help="LLM conflict-audit timeout seconds (default: 6h, capped at 6h)")
    pcf.add_argument("--no-agent", action="store_true",
                     help="skip the LLM audit; run only the deterministic conflict check")
    pcf.add_argument("--force", action="store_true",
                     help="re-run the LLM audit even when the judge sheets are unchanged")
    pcf.set_defaults(func=cmd_conflicts)

    pd = sub.add_parser("decide",
                        parents=[common, decide_opts, conflict_opts, defect_triage_opts],
                        help="recompute rounds, verify pins, write the decision report and "
                             "publish <root>/corpus_<root name>/")
    # `--champion-select` was accepted here but cmd_decide never read it: a
    # completed round keeps the mode recorded in its plan, so the flag could
    # not change anything while its help promised a per-invocation override
    # (F39). Champion selection belongs to setup/run; the dedicated
    # `set-champion-select` command changes a root's persisted default.
    pd.set_defaults(func=cmd_decide)

    psv = sub.add_parser("set-venue", parents=[common],
                         help="select the venue profile this root enforces (a rule set, not a "
                              "journal) and optionally the journal")
    psv.add_argument("venue", nargs="?", default=None, metavar="VENUE",
                     help="venue profile id, e.g. nature-biotechnology, generic, or an id you "
                          "installed with --profile (`set-venue --list` shows them)")
    psv.add_argument("--journal", default=None, metavar="NAME",
                     help="also set the target journal, atomically with the venue change")
    psv.add_argument("--article-type", default=None, metavar="ID",
                     help="also select the article type (see `set-article-type`); a type the "
                          "new venue's profile does not carry is rejected, while a type "
                          "recorded from the old profile falls back to the new profile's "
                          "default with a note")
    psv.add_argument("--profile", default=None, metavar="FILE",
                     help=f"install a venue profile JSON into "
                          f"<root>/{VENUE_PROFILES_DIRNAME}/<id>{VENUE_PROFILE_SUFFIX} and select "
                          f"it; the profile's own 'id' must match <VENUE>")
    psv.add_argument("--list", action="store_true",
                     help="list every venue this pipeline can see (root-local, shipped, "
                          "built-in) and exit")
    psv.add_argument("--show", action="store_true",
                     help="print the root's current venue, journal and resolved limits and exit")
    psv.add_argument("--json", action="store_true",
                     help="with --list/--show: machine-readable output")
    psv.add_argument("--force", action="store_true",
                     help="change the venue although this root already has run records (the "
                          "recorded rounds were judged under the previous rule set)")
    psv.set_defaults(func=cmd_set_venue)

    psj = sub.add_parser("set-journal", parents=[common],
                         help="set the target journal (free text; selects no rule set by itself)")
    psj.add_argument("journal", nargs="?", default=None, metavar="NAME",
                     help="the target journal, e.g. \"Nature Biotechnology\" or \"Cell\"")
    psj.add_argument("--show", action="store_true",
                     help="print the root's current venue, journal and resolved limits and exit")
    psj.add_argument("--json", action="store_true",
                     help="with --show: machine-readable output")
    psj.add_argument("--force", action="store_true",
                     help="change the journal although this root already has run records")
    psj.set_defaults(func=cmd_set_journal)

    psm = sub.add_parser("set-revision-mode", parents=[common],
                         help="select the revision mode (continue / init / option 1 transfer / "
                              "2 resubmit / 3 major / 4 minor / 5 llm), or show the current one")
    psm.add_argument("mode", nargs="?", default=None, metavar="MODE",
                     help="continue (the pipeline's own guided-review/revise rounds) | init "
                          "(conform into the venue's own "
                          "Word template before round 1, then the pipeline's own rounds; no "
                          "journal feedback) | transfer (option 1: new journal, no response "
                         "letter) | resubmit (option 2: same journal, response letter) | "
                         "major (option 3: scoped major revision + response letter) | "
                         "minor (option 4: scoped minor revision + response letter) | "
                         "llm (option 5: the false-positive-filtered llm-review-feedback/ "
                         "area only; no journal letter, no response letter). "
                          "Omit (or pass --show) to print the current mode")
    psm.add_argument("--journal-feedback", action="append", default=None, metavar="FILE",
                     help="the decision letter / reviewer report file (repeatable; relative "
                          "paths resolve against the root)")
    psm.add_argument("--journal-feedback-from", default=None, metavar="JOURNAL",
                     help="the journal the feedback came from (free text, e.g. iScience)")
    psm.add_argument("--show", action="store_true",
                     help="print the current revision mode and its feedback files")
    psm.add_argument("--force", action="store_true",
                     help="change the mode although this root already has run records")
    psm.set_defaults(func=cmd_set_revision_mode)

    pac = sub.add_parser("set-author-to-complete", parents=[common],
                         help="set (or show) where the revision stages put a missing mandatory "
                              "item: readme (default -- no document carries the marker; each "
                              "item goes to README-AUTHOR-TO-COMPLETE.md beside the cover letter "
                              "and main text, never submitted), document (the literal "
                              "\"[AUTHOR_TO_COMPLETE: ...]\" marker inside the document), or "
                              "off (no marker anywhere: the item goes to the package's "
                              "MANUAL_STEPS.md, and a shipped marker is a defect)")
    pac.add_argument("mode", nargs="?", default=None,
                     choices=list(AUTHOR_TO_COMPLETE_MODES),
                     metavar="MODE",
                     help="readme, document, or off. Omit, or pass --show, "
                          "to print the current policy")
    pac.add_argument("--show", action="store_true",
                     help="print where hand-off items go and exit")
    pac.set_defaults(func=cmd_set_author_to_complete)

    phf = sub.add_parser("set-placeholder-file", parents=[common],
                         help="add, clear or show the PLACEHOLDER-FILE declarations of an "
                              "existing root: a declared file stands in for data it does not "
                              "contain (e.g. ACT haplotypes that are really HG008's) and is "
                              "IGNORED as evidence by every session")
    phf.add_argument("patterns", nargs="*", default=None, metavar="GLOB",
                     help="package-relative path(s) or glob(s) to declare (matched against the "
                          "path and the bare file name). With no operand, prints the current "
                          "declarations and the files they resolve to")
    phf.add_argument("--show", action="store_true",
                     help="print the current declarations and the files they resolve to")
    phf.add_argument("--clear", action="store_true",
                     help="remove every placeholder-file declaration and exit")
    phf.add_argument("--force", action="store_true",
                     help="change the evidence policy although this root already has run records")
    phf.set_defaults(func=cmd_set_placeholder_file)

    pcs = sub.add_parser("set-champion-select", parents=[common],
                         help="set (or show) how future round champions are chosen: judge "
                              "(the default relative-judgment panel), revise (no panel: promote "
                              "the review-audit-revised a2) or integrate (no panel: promote the "
                              "integration arm i<M+2> of that revised candidate)")
    pcs.add_argument("mode", nargs="?", default=None, choices=list(CHAMPION_SELECT_MODES),
                     metavar="MODE",
                     help="judge, revise or integrate. The no-judge modes are PROVISIONAL and "
                          "need exactly one revise arm (--revises 1). Omit, or pass --show, to "
                          "print the current mode")
    pcs.add_argument("--show", action="store_true",
                     help="print the root's current champion-selection mode and exit")
    pcs.add_argument("--force", action="store_true",
                     help="change the mode although this root already has run records")
    pcs.set_defaults(func=cmd_set_champion_select)

    ppr = sub.add_parser("set-cold-start-review", parents=[common],
                         help="set (or show) the COLD-START REVIEW policy: on (one independent, "
                              "cold-context discovery session beside each full-scope round's "
                              "review; every declared verifier is re-run by the orchestrator) "
                              "or off (the documented off switch)")
    ppr.add_argument("mode", nargs="?", default=None, choices=list(COLD_START_REVIEW_MODES),
                     metavar="MODE",
                     help="on or off. Omit, or pass --show, to print the current policy")
    ppr.add_argument("--show", action="store_true",
                     help="print the root's current cold-start-review policy and exit")
    ppr.add_argument("--force", action="store_true",
                     help="change the policy although this root already has run records")
    ppr.set_defaults(func=cmd_set_cold_start_review)

    pav = sub.add_parser("add-venue", parents=[common],
                         help="create/update ONE venue profile (JSON + venue_profiles/README.md) "
                              "and download its recent OA exemplars with an agent, then derive "
                              "the structure-only word/latex template pack")
    pav.add_argument("venue", metavar="ID",
                     help="the venue id (slug) whose profile and exemplars are created/updated")
    pav.add_argument("--journal", default=None, metavar="NAME",
                     help="the target journal name for the profile's `journals` list")
    pav.add_argument("--article-type", default=None, metavar="ID",
                     help="the article type the exemplar download should target (e.g. "
                          "original-research); the profile itself still carries the whole table")
    pav.add_argument("--agent", choices=list(AGENT_CHOICES),
                     default=DEFAULTS["agent"], help="the agent that writes the profile and "
                                                     "downloads the exemplars (default: "
                                                     f"{DEFAULTS['agent']})")
    pav.add_argument("--agent-cmd", default=None, metavar="JSON",
                     help="a custom agent argv (JSON list); overrides --agent")
    pav.add_argument("--profiles-dir", default=None, metavar="DIR",
                     help="the venue store to write (default: the venue_profiles/ directory "
                          "next to this script)")
    pav.add_argument("--retries", type=int, default=DEFAULTS["retries"],
                     help="automatic retries for failed authoring attempts")
    pav.add_argument("--retry-backoff", type=int, default=DEFAULTS["retry_backoff"],
                     help="initial delay in seconds between automatic attempts (0 disables waiting)")
    pav.add_argument("--retry-backoff-max", type=int, default=DEFAULTS["retry_backoff_max"],
                     help="maximum delay in seconds between automatic attempts")
    pav.add_argument("--timeout", type=int, default=6 * 3600, metavar="S",
                     help="the agent session's timeout in seconds (default 6h / 21600s)")
    pav.add_argument("--no-download", action="store_true",
                     help="keep the prompt unchanged but skip the download section when the "
                          "agent prompt is staged for a manual operator")
    pav.add_argument("--force-rebuild-profile", action="store_true",
                     help="rebuild/update the profile even when an existing profile matches the "
                          "requested id or --journal under the case/punctuation-blind, "
                          "one-edit-tolerant match (FrontiersInGenetics, frontiers_in_genetics, "
                          "Frontier_In_Genetics ... all mean one venue). Without this flag a "
                          "matching profile is reused read-only: nothing is downloaded, "
                          "rewritten or staged, and the command prints the id to select")
    pav.add_argument("--add-venue-audit", dest="add_venue_audit",
                     action=_AuditSwitchAction,
                     choices=list(AUDIT_SWITCH_CHOICES), default=None,
                     help="audit/repair the staged venue profile author (OFF by default; "
                          "uppercase ON/OFF overrides lowercase conflicts)")
    pav.add_argument("--no-add-venue-audit", dest="add_venue_audit",
                     action=_AuditOffAction, default=argparse.SUPPRESS,
                     help="same as --add-venue-audit off")
    pav.add_argument("--execution-profile", choices=list(EXECUTION_PROFILES),
                     default=EXECUTION_PROFILE_DEFAULT,
                     help="stage prompt instruction profile for the add-venue session "
                          "(high|medium; default high)")
    pav.add_argument("--publish-only", action="store_true",
                     help="skip the agent: publish a COMPLETED sandbox's staged `store/` tree "
                          "into the shared store, then validate and derive the pack (use after "
                          "an agent run that could only stage its work)")
    pav.add_argument("--from-sandbox", default=None, metavar="DIR",
                     help="the staging sandbox for --publish-only (default: the newest "
                          "<profiles-dir>/.add-venue/<venue>-*)")
    pav.set_defaults(func=cmd_add_venue)

    pbt = sub.add_parser("build-venue-templates", parents=[common],
                         help="derive the pinned structure-only template pack for a venue from "
                              "the OA exemplars in <venue_profiles>/<venue-id>.manuscripts/")
    pbt.add_argument("--venue", required=True, metavar="ID",
                     help="the venue id whose exemplars are summarised")
    pbt.add_argument("--profiles-dir", default=None, metavar="DIR",
                     help="the venue store holding <id>.manuscripts/ (default: search the root's "
                          "venue_profiles/, then the shipped one)")
    pbt.add_argument("--exemplars", default=None, metavar="DIR",
                     help="use this exemplar directory instead of the discovered one")
    pbt.set_defaults(func=cmd_build_venue_templates)

    pft = sub.add_parser("fetch-venue-templates", parents=[common],
                         help="download the official Word/LaTeX template archives a venue "
                              "profile declares (sources.word_templates / latex_templates), "
                              "extract them safely into <venue>.official/, and derive the "
                              "structure-only pack")
    pft.add_argument("--venue", required=True, metavar="ID",
                     help="the venue id whose profile declares the template URL(s)")
    pft.add_argument("--profiles-dir", default=None, metavar="DIR",
                     help="the venue store to write (default: the root's or script's "
                          "venue_profiles/)")
    pft.add_argument("--refresh", action="store_true",
                     help="re-download even when a readable .official/ already exists")
    pft.add_argument("--offline", action="store_true",
                     help="do not download; report what is missing (use with an existing cache)")
    pft.add_argument("--no-cache", action="store_true",
                     help="ignore the user-level template archive cache")
    pft.add_argument("--timeout", type=int, default=40, metavar="S",
                     help="per-archive download timeout in seconds (default 40)")
    pft.set_defaults(func=cmd_fetch_venue_templates)

    pst = sub.add_parser("set-article-type", parents=[common],
                         help="select the venue's article type (Article, Brief Communication, "
                              "Review, ...), which drives the M19 caps and the prompts")
    pst.add_argument("article_type", nargs="?", default=None, metavar="ID",
                     help="the article-type id the venue profile carries (e.g. article, "
                          "brief-communication); `set-article-type --list` shows them")
    pst.add_argument("--list", action="store_true",
                     help="list the article types of this root's venue, with the caps each "
                          "one carries, and exit")
    pst.add_argument("--show", action="store_true",
                     help="print the root's current venue, article type, journal and limits")
    pst.add_argument("--json", action="store_true",
                     help="with --list/--show: machine-readable output")
    pst.add_argument("--force", action="store_true",
                     help="change the type although this root already has run records (its "
                          "prompts, caps and judgments belong to the previous type)")
    pst.set_defaults(func=cmd_set_article_type)

    prt = sub.add_parser("retry", parents=[common],
                         help="rebuild a failed/stale run's sandbox and reset it")
    # argparse enforces the documented mutual exclusion and exits with the
    # usage code 2 (the manual check in p16 remains as a defence in depth).
    prt_excl = prt.add_mutually_exclusive_group()
    prt_excl.add_argument("--run", default=None, help="specific run id, e.g. r2_a2_revise")
    prt_excl.add_argument("--runs", metavar="SELECTION", default=None,
                     help="reset the runs an equivalent `run --only SELECTION` invocation "
                          "selects: the SAME grammar (rounds, stages, ROUND:STAGE, single "
                          "sessions, judge selectors and judge run ids), e.g. "
                          "`--runs 1:review,1:feedback` or `--runs 1:judge,2:feedback,2:review`. "
                          "Mutually exclusive with --run and --all-failed; a selection that "
                          "names no existing run says so and resets nothing")
    prt_excl.add_argument("--all-failed", action="store_true",
                     help="reset every failed or stale run")
    prt.set_defaults(func=cmd_retry)

    pp = sub.add_parser("prune", parents=[common],
                        help="delete completed rounds' sandboxes to reclaim disk "
                             "(pins, winners, reports, state, redlines/, tracking/ and "
                             "pdfs/ are never touched)")
    pp.add_argument("--keep-latest", type=int, default=1,
                    help="keep the sandboxes of the last N rounds (default 1)")
    pp.add_argument("--yes", action="store_true",
                    help="actually delete; without it prune only reports what it would remove")
    pp.set_defaults(func=cmd_prune)

    pat = sub.add_parser("conform", parents=[common],
                         help="AUTHOR the WHOLE submission inside the venue's official Word "
                              "templates: with --agent the LLM copies the templates and "
                              "replaces their placeholders with the real content (keeping "
                              "every template style, header, footer and bullet); without "
                              "--agent the same job is done by the code-side pass")
    pat.add_argument("--source", default=None, metavar="DIR",
                     help="the package to rebuild (default: "
                          "<root>/corpus_<root name>/, else "
                          "the last complete round's round<r>_winner/)")
    pat.add_argument("--dest", default=None, metavar="DIR",
                     help=f"destination package directory (default: "
                          f"<root>/{TEMPLATE_PACKAGE_DIRNAME}/)")
    pat.add_argument("--force", action="store_true",
                     help="replace a non-empty destination")
    pat.add_argument("--agent", nargs="?", const="dsh", default=None, metavar="NAME",
                     help="TEMPLATE-FIRST REWRITE: stage the journal's templates read-only + the "
                          "source package + a prompt that says 'copy the template, replace its "
                          "placeholders with the source content' and run one agent session "
                          "(default name: dsh, the run's own harness; `manual` stages the prompt "
                          "only). Without --agent the command does the deterministic code-side "
                          "rebuild instead")
    pat.add_argument("--agent-cmd", default=None,
                     help="JSON argv for the agent command, e.g. '[\"codex\",\"exec\"]'")
    # The template-first stage now runs under rule 13's ONE retry contract, so
    # its budget is the same operator knob every other stage has.
    pat.add_argument("--conform-audit", dest="template_audit",
                     action=_AuditSwitchAction,
                     choices=list(AUDIT_SWITCH_CHOICES), default=None,
                     help="audit/repair the conform/template-first writer (OFF by default; "
                          "uppercase ON/OFF overrides lowercase conflicts).")
    pat.add_argument("--no-conform-audit", dest="template_audit",
                     action=_AuditOffAction, default=argparse.SUPPRESS,
                     help="same as --conform-audit off")
    pat.add_argument("--retries", type=int, default=DEFAULTS["retries"],
                     help=f"automatic retries for a failed conform session (default: "
                          f"{DEFAULTS['retries']} -> three attempts)")
    pat.add_argument("--retry-backoff", type=int, default=DEFAULTS["retry_backoff"],
                     help="initial delay in seconds between automatic attempts (0 disables waiting)")
    pat.add_argument("--retry-backoff-max", type=int, default=DEFAULTS["retry_backoff_max"],
                     help="maximum delay in seconds between automatic attempts")
    pat.add_argument("--timeout", type=int, default=None,
                     help="agent session timeout in seconds (default: the run's timeout, 6h)")
    pat.set_defaults(func=cmd_apply_template)
    return p


def main() -> None:
    parser = build_parser()
    # Usage output (`-h`/`--help` and an argparse error) is NOT a run log: it is
    # something an operator reads, pipes into documentation or diffs, so it stays
    # un-stamped. Everything a COMMAND prints afterwards is the run's own console
    # and keeps its datetime prefix (year-month-day hour-minute-second) so a long
    # run's log is readable.
    args = parser.parse_args()
    # Neither placement supplied one: apply the documented always-continue
    # default. (A subparser default would have overwritten the root value.)
    if not hasattr(args, "fail_tier"):
        args.fail_tier = _shared.DEFAULT_FAIL_TIER
    install_timestamped_streams()
    _ABORT_AGENT_LAUNCHES.clear()
    # Agent sessions are started in their own process session (so a timeout can
    # kill their descendants). That also means a terminal Ctrl-C does not reach
    # them: without this handler the orchestrator exits and the agent keeps
    # writing into a sandbox the next run will rebuild. Install once, before any
    # command can launch a session; the handler terminates the registered trees
    # and then re-raises the interrupt.
    install_agent_interrupt_handlers()
    cmd = getattr(args, "cmd", "")
    # A path is a pipeline root only when it is an existing directory carrying
    # one of the root's OWN files. `Ctx.load` creates `runs/` and `reports/` on
    # success, and `start_run_log` creates `reports/` with parents=True, so any
    # code that opens/loads a path BEFORE this check manufactures a root out of a
    # typo: `redline`/`track` then wrote empty manifests and exited 0. Both the
    # foreign-driver guard (which calls `load`) and the run log are therefore
    # gated on this test; a command's own validation still sees the path as the
    # operator wrote it.
    _root_arg = getattr(args, "root", None)
    _log_root = Path(_root_arg) if _root_arg else None
    if _log_root is not None:
        # An unreadable `--root` (stat succeeds, `is_file()` under it raises
        # PermissionError) escaped main as a traceback instead of the
        # documented refusal (F11).
        try:
            _is_root = (_log_root.is_dir()
                        and ((_log_root / "pipeline_config.json").is_file()
                             or (_log_root / "state.json").is_file()))
        except OSError as _root_exc:
            # An EXISTING but unreadable root is not "not a root": every command
            # that loads it dies on the same stat, so refuse it here with the
            # same exit-2 diagnostic setup uses (F11). `status`/`run`/`decide`
            # used to reach Ctx.load and exit 1 with a traceback.
            die(f"--root exists but cannot be read: {_log_root} "
                f"({type(_root_exc).__name__}: {_root_exc}); "
                f"choose a readable --root", code=2)
        if not _is_root:
            _log_root = None
    if _log_root is not None and cmd in ("run", "run-decide", "decide"):
        maybe_reexec_frozen_driver(_log_root, cmd)
    # Recovery session: one journal per invocation, one RECOVERY.md section
    # in the resolved --root. Read-only commands intentionally get no session.
    # `LAST_REFUSAL` is process-global; clear it so an embedded/repeated main()
    # cannot attribute an earlier command's refusal to this one.
    globals()["LAST_REFUSAL"] = None
    globals()["LAST_VERDICT"] = None
    try:
        recovery_session = begin_recovery(args, bind=False)
    except _shared.ThresholdExceeded as exc:
        # A diagnostic emitted while STARTING the session (SKIP_HASH's
        # CHECKS_SKIPPED under a low --fail-tier) must stop the invocation; the
        # generic handler below turned it into a warning and ran the command
        # anyway (F57). The controller already persisted the record.
        print("failure: %s\nA lower --fail-tier deliberately stops the run; the default "
              "CRITICAL continues through every diagnostic." % exc, file=sys.stderr)
        sys.exit(exc.exit_code)
    except Exception as exc:  # a recovery-start failure must not hide the command
        print(
            "[recovery] could not start the recovery journal: %s: %s"
            % (type(exc).__name__, exc),
            file=sys.stderr,
        )
        recovery_session = None
    recovery_status = "in_progress"
    recovery_code = None
    try:
        # A root freezes the pipeline script that produced it. Refuse EVERY mutator
        # driven by a different copy before even opening its run log; otherwise the
        # same stale driver that corrupted a root through `run` can still change it
        # through `retry`, `conform`, `prune`, or a `set-*` command.
        if cmd in FOREIGN_GUARD_COMMANDS and _log_root is not None:
            guard_ctx = Ctx(
                Path(args.root).resolve(),
                strict_venue=bool(getattr(args, "strict_venue", False)),
            )
            # Loading a root can print informational notes. Keep the guard silent
            # and JSON-safe; it speaks only when it refuses the command.
            with contextlib.redirect_stdout(io.StringIO()):
                guard_ctx.load(need_cfg=False, read_only=True,
                               allow_legacy_pristine=cmd in ("run", "run-decide", "decide", "retry"))
            try:
                refuse_foreign_pipeline(guard_ctx, cmd)
            except SystemExit:
                if recovery_session is not None:
                    recovery_session.persist = False
                raise
        # The commands that drive or mutate a root keep their console in the root
        # (`reports/<cmd>-<stamp>.log`, and `state.json` -> `run_logs`): the attempt
        # history holds each attempt's diagnostics, this holds the INVOCATION --
        # retry/backoff decisions, judge advisories, repair decisions, panel news.
        # (`setup` starts its own log once the root exists -- see cmd_setup: writing
        # into a not-yet-created root would make it non-empty and fail its own check.)
        if getattr(args, "cmd", "") in LOGGING_COMMANDS \
                and getattr(args, "cmd", "") != "setup" and _log_root is not None:
            begin_run_log(args.cmd, _root_arg, sys.argv)
        # The digest cache is enabled only for a quiescent READ-ONLY audit (and only
        # when no other pipeline process holds the root lock); see the block comment
        # above sha256_file(). The emitted note warns when a live run forced it off.
        note = configure_hash_cache_for_command(getattr(args, "cmd", ""),
                                                getattr(args, "root", None))
        if note:
            print(f"[{args.cmd}] note: {note}")
        # `--skip-hash`: the verification passes are per INVOCATION (the global is
        # process-wide, so `run-decide` keeps it across both phases).
        skip_note = configure_hash_checks(bool(getattr(args, "skip_hash", False)))
        if skip_note:
            # An ADVISORY, not part of the command's output: on stdout it preceded
            # the JSON document of every `--json` command, so a consumer's json.load
            # failed on a valid flag combination (F020). stderr keeps it visible.
            print(f"[{args.cmd}] WARNING: {skip_note}", file=sys.stderr)
        if recovery_session is not None and cmd != "setup":
            recovery_session.bind_root()
        result = args.func(args)
        # `run` returns True only when every configured round is complete; a
        # False is an honest partial result, not a clean completion.
        if result is False:
            recovery_status = "partial (not every configured round is complete)"
            already_recorded = bool(
                recovery_session is not None
                and any(
                    item.code in ("PARTIAL_RESULT", "RETRY_EXHAUSTED")
                    for item in recovery_session.controller.records
                )
            )
            if recovery_session is not None and not already_recorded:
                try:
                    record_recovery(
                        "PARTIAL_RESULT",
                        "%s" % getattr(args, "cmd", "run"),
                        "the run finished with one or more configured rounds incomplete",
                        recovery_action="keep every completed round and its pinned outputs; "
                        "record the unfinished rounds and resume them explicitly",
                        outcome="degraded",
                        omissions=["one or more configured rounds are not complete"],
                        affected_outputs=[str(recovery_session.root)],
                        validation="the completed rounds' own records are authoritative; this "
                        "run did not validate the unfinished rounds",
                        remaining_uncertainty="what the unfinished rounds would have produced",
                        human_review=True,
                        output_effects="the root contains every completed round's outputs; the "
                        "manuscript is not the final answer for this configuration",
                        failure="the run did not finish every configured round",
                    )
                except _shared.ThresholdExceeded as exc:
                    print(f"failure: {exc}", file=sys.stderr)
                    recovery_status = "terminated"
                    recovery_code = exc.exit_code
                    sys.exit(exc.exit_code)
        else:
            recovery_status = "completed"
    except _shared.ThresholdExceeded as exc:
        # emit() already persisted the diagnostic, its recovery record, and the
        # in-progress report; this is the deliberate threshold stop.
        _threshold_msg = str(exc)
        if recovery_session is None:
            # A read-only command has no recovery session: nothing was written.
            # Do not repeat the engine's "records were preserved" claim.
            _threshold_msg = _threshold_msg.replace(
                "The diagnostic and its recovery record were preserved before the stop;",
                "This read-only command has no recovery session, so the diagnostic could "
                "not be persisted;")
        print(
            "failure: %s\nA lower --fail-tier deliberately stops the run; the default "
            "CRITICAL continues through every diagnostic."
            % _threshold_msg,
            file=sys.stderr,
        )
        recovery_status = "terminated"
        recovery_code = exc.exit_code
        sys.exit(exc.exit_code)
    except _StageCpuBudgetExceeded as exc:
        recovery_status = "failed (local CPU budget exhausted)"
        recovery_code = 3
        try:
            record_recovery(
                "CPU_BUDGET_EXCEEDED", exc.operation, str(exc), fail_tier=args.fail_tier,
                recovery_action="stop the local work and preserve the previous checkpoints",
                outcome="failed", failure=str(exc), human_review=True,
                affected_outputs=[str(recovery_session.root)] if recovery_session else [],
                omissions=[exc.operation],
                validation="the interrupted stage did not finish its local processing",
                output_effects="completed checkpoints remain available",
                remaining_uncertainty="whether re-running the interrupted stage will finish",
            )
        except _shared.ThresholdExceeded as threshold:
            recovery_status = "terminated"
            recovery_code = threshold.exit_code
            print(f"failure: {threshold}", file=sys.stderr)
        else:
            print(f"failure: {exc}", file=sys.stderr)
        sys.exit(recovery_code)
    except KeyboardInterrupt:
        # Ctrl-C is an operator action, not a crash. The owning command saves
        # its checkpoint before re-raising (see run_phase/drive_round), and the
        # signal handler has already terminated the agent process groups; exit
        # with the shell's interrupt status instead of a traceback.
        recovery_status = "interrupted (operator)"
        recovery_code = 130
        sys.exit(130)
    except SystemExit as exc:
        # A refusal surfaced through die() still carries a message; record it
        # before the original exit status is preserved.
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        recovery_code = code
        if code:
            if code == 130:
                # A signal path may call sys.exit(130) directly; that is an
                # operator interrupt, not a diagnostic refusal.
                recovery_status = "interrupted (operator)"
                raise
            verdict = globals().get("LAST_VERDICT") or {}
            if verdict and int(verdict.get("code", code)) == code:
                # A deliberate `run --manual --no-wait` pause already recorded
                # its own INFO event and stays resumable: do not recast it as a
                # non-certified WARNING verdict (which a stricter --fail-tier
                # would turn into exit 6).
                if verdict.get("manual_pause"):
                    recovery_status = "degraded"
                    raise
                # The command FINISHED and wrote its outputs; this is a
                # non-certified verdict (for example `decide` with no completed
                # round), not a refusal (F67).
                note_run_verdict(verdict.get("command") or str(getattr(args, "cmd", "command")),
                                 code, message=verdict.get("message"),
                                 outputs=verdict.get("outputs"))
                recovery_status = "degraded"
                raise
            refusal = globals().get("LAST_REFUSAL") or {}
            if not refusal and code == 3:
                # Exit 3 is the run's own "incomplete round" verdict; the
                # incomplete-round recovery event was already recorded where
                # the verdict was produced. Do not duplicate it as a refusal.
                recovery_status = "failed"
                raise
            try:
                if refusal.get("message"):
                    # A refusal retains its own documented exit semantics (the
                    # first sentence of the diagnostics policy); only a
                    # diagnostic failure is threshold-controlled.
                    note_command_refusal(refusal["message"], code)
                elif code in (4, 5):
                    # Decide/redline/track verdicts: the command finished and
                    # wrote outputs, but the result is not certified.
                    note_run_verdict(str(getattr(args, "cmd", "command")), code)
                else:
                    note_command_refusal(
                        "the command stopped with exit status %s" % code, code,
                        fail_tier=getattr(args, "fail_tier", None)
                    )
            except _shared.ThresholdExceeded as threshold:
                print(f"failure: {threshold}", file=sys.stderr)
                recovery_status = "terminated"
                recovery_code = threshold.exit_code
                raise SystemExit(threshold.exit_code)
            except Exception:
                pass
            recovery_status = "blocked"
        else:
            recovery_status = "completed"
        raise
    except BrokenPipeError:
        # A closed stdout consumer (`... | head`) is a normal consumer
        # termination, not an unexpected pipeline failure. Do not record a
        # TIER-CRITICAL UNEXPECTED_EXCEPTION / human-review incident, print a
        # traceback, or let Python's shutdown flush raise BrokenPipeError again.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
            os.close(devnull)
        except (OSError, ValueError, AttributeError):
            pass
        recovery_status = "completed"
        recovery_code = 0
        sys.exit(0)
    except Exception as exc:
        # Unexpected exception at the command boundary: preserve intermediate
        # work and the journal, mark the run failed, and report the traceback.
        try:
            record_recovery(
                "UNEXPECTED_EXCEPTION",
                str(getattr(args, "cmd", "command")),
                "unexpected %s: %s"
                % (type(exc).__name__, _shared.redact_text(str(exc))),
                recovery_action="preserve intermediate work and the incremental journal, "
                "mark the affected stage and outputs incomplete, and require human review",
                outcome="failed",
                human_review=True,
                affected_outputs=[str(recovery_session.root)] if recovery_session else [],
                output_effects="the command stopped at this boundary; earlier outputs were "
                "preserved and later work did not run",
                fail_tier=args.fail_tier,
                failure="%s: %s"
                % (type(exc).__name__, _shared.redact_text(str(exc))),
            )
        except _shared.ThresholdExceeded as threshold:
            print(f"failure: {threshold}", file=sys.stderr)
            recovery_status = "terminated"
            recovery_code = threshold.exit_code
            raise SystemExit(threshold.exit_code)
        except Exception:
            pass
        recovery_status = "failed"
        recovery_code = 1
        traceback.print_exc()
        raise
    finally:
        try:
            finish_recovery(
                recovery_status,
                exit_code=recovery_code,
                quiet=bool(getattr(args, "json", False)),
            )
        except Exception:
            # Reporting must never replace the command's own result.
            pass


# --- trend/agents reporting views (moved here from p12 to keep every part
#     under the 10,000-line structural limit; the loader defines them before
#     main() dispatches) ---------------------------------------------------
def trend_read_decision(root: Path) -> dict:
    """One root's reports/decision.json, or None when absent/unreadable."""
    p = Path(root) / "reports" / "decision.json"
    if not p.is_file():
        return None
    try:
        dj = read_json(p, revive=False, lenient=True)
    except Exception:                                            # noqa: BLE001
        return None
    return dj if isinstance(dj, dict) else None


def trend_order(roots: list) -> list:
    """Order roots into the chain each one's recorded `source` implies.

    A root whose `config.source` lies inside another root's tree consumed that
    root (usually its corpus), so it comes AFTER it. Roots that
    cannot be linked keep the order they were given; a cycle is also kept in the
    given order rather than guessed at. A repeated root is listed once.
    """
    items = []
    _seen = set()
    for r in roots:
        rp = str(Path(r).resolve())
        if rp in _seen:
            continue                      # the same root must not be listed twice (F245)
        _seen.add(rp)
        items.append((rp, Path(r), trend_read_decision(Path(r))))
    known = {rp: (r, dj) for rp, r, dj in items}
    pending = [rp for rp, _r, _dj in items]
    order, guard = [], 0
    while pending and guard <= len(pending) ** 2 + 1:
        progressed = False
        for rp in list(pending):
            _r, dj = known[rp]
            _cfg = (dj or {}).get("config")
            _cfg = _cfg if isinstance(_cfg, dict) else {}
            src = str(_cfg.get("source") or "")
            parents = [op for op in pending
                       if op != rp and src
                       and (src == op or src.startswith(op.rstrip("/") + "/"))]
            if not parents:
                order.append(rp)
                pending.remove(rp)
                progressed = True
        if not progressed:
            # A cycle (or several unlinked roots): report it, keep the given order.
            order.extend(pending)
            break
        guard += 1
    return [known[rp][0] for rp in order]


def _trend_cell(value):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def trend_rows(roots: list) -> tuple:
    """(per-round rows, per-run rows) for the trend tables, in chain order."""
    round_rows, run_rows = [], []

    def _d(value):
        return value if isinstance(value, dict) else {}

    for root in trend_order([str(r) for r in roots]):
        dj = trend_read_decision(root)
        if not dj:
            run_rows.append({"run": root.name, "rounds": 0, "champion": None,
                             "format_rows": None, "format_high": None, "format_medium": None,
                             "format_low": None, "over_length": None, "placeholders": None,
                             "generated": None,
                             # None = the decision predates the certification block.
                             "certified": None})
            continue
        src = _d(dj.get("config")).get("source")
        rounds = dj.get("rounds") or []
        if not isinstance(rounds, list):
            # A structurally malformed decision must be a named gap, not an
            # AttributeError out of the read-only report (F52).
            rounds = []
        for r in rounds:
            if not isinstance(r, dict):
                continue
            sel = _d(r.get("selection"))
            rep = sel.get("champion_rep") or sel.get("champion") or r.get("stored_champion")
            # A malformed decision can carry a list/dict here; using it as a
            # dict key raised TypeError out of the read-only trend (F42).
            try:
                hash(rep)
            except TypeError:
                rep = None
            st = _d(_d(r.get("stats")).get(rep))
            census = _d(_d(r.get("issue_census")).get(rep))
            tiers = _d(census.get("tiers"))
            sevs = _d(census.get("severities"))
            row = {"run": root.name, "round": r.get("round"),
                   "champion": sel.get("champion") or r.get("stored_champion"),
                   "median": st.get("median"), "mean": st.get("mean"), "n": st.get("n"),
                   # `vs_input` is the champion against the version THIS RUN
                   # started from: the root's pristine original (`vs_original`).
                   # `vs_incumbent` is the round's base (`vs_base`). The two are
                   # distinct from round 2 on and are deliberately NOT collapsed:
                   # the first is the run-level input margin, the second the
                   # previous champion's.
                   "vs_input": st.get("vs_original"), "vs_incumbent": st.get("vs_base")}
            for tier in BASIS_TIERS:
                row[tier] = _d(tiers.get(tier)).get("total")
            for sev in SEVERITIES:
                row[sev] = _d(sevs.get(sev)).get("total")
            round_rows.append(row)
        fin = _d(dj.get("final"))
        fmt = _d(fin.get("format"))
        lengths = _d(fin.get("lengths"))
        last = rounds[-1] if rounds and isinstance(rounds[-1], dict) else {}
        last_rep = (_d(last.get("selection")).get("champion_rep")
                    or _d(last.get("selection")).get("champion")
                    or last.get("stored_champion"))
        try:
            hash(last_rep)
        except TypeError:
            last_rep = None
        last_stat = _d(_d(last.get("stats")).get(last_rep))
        run_rows.append({
            "run": root.name, "rounds": len(rounds),
            "champion": fin.get("champion") or last.get("stored_champion"),
            # `final.format.rows` / `final.lengths.over_limit` are lists; a
            # malformed string/value must show `-`, not a fabricated length
            # (F042).
            "format_rows": (len(fmt.get("rows"))
                            if fmt and isinstance(fmt.get("rows"), list) else None),
            "format_high": fmt.get("high"), "format_medium": fmt.get("medium"),
            "format_low": fmt.get("low"),
            "over_length": (len(lengths.get("over_limit"))
                            if lengths and isinstance(lengths.get("over_limit"), list)
                            else None),
            "placeholders": last_stat.get("author_placeholders"),
            "generated": dj.get("generated"),
            # `-` for decisions written before the certification block existed:
            # the old files carry no explicit verdict, so do not imply one.
            "certified": (_d(dj.get("certification")).get("certified")
                          if isinstance(dj.get("certification"), dict) else None)})
    return round_rows, run_rows


def format_trend(round_rows: list, run_rows: list) -> str:
    """The markdown trend report (both tables plus the reading rules)."""
    L = ["# Cross-run trend (read-only)", ""]
    L.append("One row per decided round, in the chain order the recorded `source` implies "
             "(`vs_input` = the champion against the version THAT run started from; "
             "`vs_incumbent` = the champion against the previous round's champion). The two "
             "margins come from different panels, so read them as PER-STEP statements: the run "
             "that wins each step is improving on its own input, which is exactly what the "
             "reference-moving design measures. The tier/severity columns are the champion's "
             "ISSUE CENSUS (issues the panel attributed to it, from the judges' own ledger rows) "
             "-- the absolute \"what is left\" number, comparable across runs, and `-` for rounds "
             "decided before the census existed. A shrinking census with a stable margin is "
             "progress; a stable census with a stable margin is noise-limited repetition.")
    L.append("")
    L.append(_tbl([[_trend_cell(r.get(k)) for k in TREND_ROUND_FIELDS] for r in round_rows],
                  list(TREND_ROUND_FIELDS)))
    L.append("")
    L.append("Per-run deterministic counters (code-side, no panel; `-` when the run predates "
             "them): the OOXML formatting rows, the over-cap section count and the champion's "
             "hand-off placeholder count at the end of the run. `certified` is the run's own "
             "decision.json verdict (`true`/`false`; `-` when the decision predates the "
             "certification block) -- a `false` row is a recorded, refused decision, not a "
             "certified answer.")
    L.append("")
    L.append(_tbl([[_trend_cell(r.get(k)) for k in TREND_RUN_FIELDS] for r in run_rows],
                  list(TREND_RUN_FIELDS)))
    L.append("")
    return "\n".join(L)


def _trend_output_path(label: str, dest, roots: list) -> Path:
    """Resolve a `trend` output path, refusing anything inside a pipeline root.

    `trend` is documented as READ-ONLY (no lock, no writes into any root). The
    old writer happily replaced `<root>/state.json` with the markdown report,
    destroying the root.
    """
    q = Path(dest).expanduser().resolve()
    for r in roots:
        try:
            q.relative_to(Path(r).resolve())
        except ValueError:
            continue
        die(f"[trend] {label} {str(dest)!r} is inside the pipeline root {r} that trend just "
            f"read; trend is READ-ONLY and never writes into a root. Pick a destination "
            f"outside every root.", code=2)
    # Also refuse a destination inside ANY pipeline root, even one not named on
    # this invocation: an ancestor carrying pipeline_config.json/state.json is a
    # root whose state must never be overwritten.
    cur = q.parent
    while True:
        if (cur / "pipeline_config.json").is_file() or (cur / "state.json").is_file():
            die(f"[trend] {label} {str(dest)!r} is inside pipeline root {cur}; trend is "
                f"READ-ONLY and never writes into a root. Pick a destination outside every "
                f"root.", code=2)
        if cur.parent == cur:
            break
        cur = cur.parent
    return q


def cmd_trend(args) -> None:
    """`trend`: read several roots' decision.json files and print the chain."""
    roots = list(getattr(args, "roots", None) or [])
    if not roots:
        roots = [getattr(args, "root", None) or DEFAULTS["root"]]
    roots = [str(Path(r).expanduser().resolve()) for r in roots]
    if getattr(args, "strict_venue", False):
        # `--strict-venue` is on the common parser; `trend` used to accept it
        # and never read the configuration. Validate every existing root the
        # same read-only way `status` does (a missing/unrecognised venue is a
        # refusal under this flag), without creating any directory.
        for r in roots:
            p = Path(r)
            if (p / "pipeline_config.json").is_file():
                Ctx(p, strict_venue=True).load(read_only=True)
    missing = [r for r in roots if trend_read_decision(Path(r)) is None]
    for r in missing:
        print(f"[trend] note: {r} has no readable reports/decision.json "
              f"(undecided, pruned or not a pipeline root) -- it is reported as an empty run")
    round_rows, run_rows = trend_rows(roots)
    text = format_trend(round_rows, run_rows)
    print(text)
    out = getattr(args, "out", None)
    csvp = getattr(args, "csv", None)
    out_path = _trend_output_path("--out", out, roots) if out else None
    csv_path = _trend_output_path("--csv", csvp, roots) if csvp else None
    if out_path is not None and csv_path is not None and out_path == csv_path:
        # The markdown report was written first and immediately overwritten by
        # the CSV, with the command claiming both outputs exist (F35).
        die(f"[trend] --out and --csv name the same destination {out_path}; they are "
            f"different formats, so one would destroy the other. Pick two paths.", code=2)
    if out_path is not None:
        try:
            write_text_atomic(out_path, text)
        except OSError as exc:
            # A destination that is a directory, a read-only mount or /dev/null
            # raised out of cmd_trend as an UNEXPECTED_EXCEPTION traceback with
            # no diagnostic naming the flag (F34).
            die(f"[trend] could not write --out {out_path}: {exc}", code=2)
        print(f"[trend] written: {out_path}")
    if csv_path is not None:
        try:
            p = write_csv_atomic(
                csv_path, TREND_ROUND_FIELDS,
                [{k: r.get(k) for k in TREND_ROUND_FIELDS} for r in round_rows])
        except OSError as exc:
            die(f"[trend] could not write --csv {csv_path}: {exc}", code=2)
        print(f"[trend] written: {p}")


def agent_session_plan(ctx: Ctx, only=None) -> list:
    """Every AGENT session each round plans, without touching the corpus.

    Producing sessions come straight from `round_run_plan()`: the rewrite
    sessions the round's `--rewrites` count gives, its review (A, and B with
    `--review-split`), its auditor and its revise arms, plus the integration arms
    the round's `--integrators` mask selected. Judge session ids are the salted
    per-version tokens of `judge_token_for()` -- a few sha256 calls over
    (round, version id), never a document hash, so the whole listing costs
    milliseconds on any root.

    The judge FIELD, though, is the one thing that cannot be known before the
    arms exist: it is deduplicated by CONTENT (a member whose documents are
    content-identical to another member's is dropped), so a pending round lists
    the candidate judge sessions and says `field_exact: false`.

    `--champion-select revise`/`integrate` runs NO judge panel (see
    round_champion_select), so those rounds list no judge session -- the same
    rule drive_round applies at run time.
    """
    rows = []
    # The template-first session runs ONCE, before any round, and only in the
    # transfer/init modes (`run` calls _ensure_template_stage_for_run for those
    # modes regardless of --only). A continue root must never list it, and a
    # `--only 2` preview on init/transfer must list it even though round 1 is
    # filtered out -- the old per-round block got both wrong.
    _tpl_entry = None
    if journal_mode_of(ctx) in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_INIT) \
            and not template_stage_record(ctx):
        # `run` calls _ensure_template_stage_for_run for BOTH modes regardless
        # of --only, and the stage also runs without an official template or a
        # .docx source (guideline/convention fallback). Listing it only for a
        # .docx + template undercounted the dry run (F50).
        _tpl_entry = {
            "id": TEMPLATE_REWRITE_DIRNAME,
            "session": "conform",
            "stage": "conform",
            "label": "template-first stage",
            "agent": True,
            "status": (ctx.run(TEMPLATE_REWRITE_DIRNAME) or {}).get(
                "status") or "planned",
            "deps": [],
        }
    for r in range(1, ctx.rounds_count() + 1):
        rec = ctx.round_rec(r)
        if only is not None and (not only.covers_round(r) or not only.selects_round(ctx, r)):
            continue
        producing = []
        if int(r) == 1 and _tpl_entry is not None:
            producing.append(dict(_tpl_entry))
        # The round's base copy (a1) is not an agent session -- it is the
        # orchestrator's copy of the previous round's pin -- but the run table
        # carries it, so list it first and label it.
        base = {"id": rid_a1(r), "vid": A1_ID, "stage": "base", "deps": [],
                "label": "base copy (no agent session)"}
        for e in [base] + round_run_plan(ctx, r):
            if only is not None and not only.entry_selected(r, e):
                continue
            run_rec = ctx.run(e["id"]) or {}
            producing.append({
                "id": e["id"],
                "session": session_id_of_entry(e),
                "stage": plan_stage_of(e),
                "label": str(e.get("stage") or ""),
                "agent": e["id"] != rid_a1(r),     # a1 is the orchestrator's copy
                "status": run_rec.get("status") or "planned",
                "deps": [str(d) for d in (e.get("deps") or [])],
            })
        _field_raw = rec.get("field")
        if isinstance(_field_raw, str):
            _field_raw = [_field_raw]
        field = ([str(v) for v in _field_raw]
                 if isinstance(_field_raw, (list, tuple)) else [])
        # A pending round's candidates are the judgeable ids (see judgeable_ids):
        # the original, the earlier rounds' pins and the fresh arms.
        candidates = field or judgeable_ids(ctx, r)
        # A concern-scoped major/minor round has NO judge panel: `run` forces
        # champion_select to `revise` for it regardless of the configured
        # default, so the preview must use the same override or it lists a
        # panel that never runs.
        csel = "revise" if journal_is_scoped(ctx) else round_champion_select(ctx, r)
        # Champion audit -> bounded repair -> post-repair judge are real agent
        # sessions driven inline by `run` and by `run --only champion_audit` /
        # `champion_repair` / `post_repair_judge`; list them so `agents --only`
        # previews exactly those sessions too (F53).
        if (csel == "judge" and champion_audit_of(ctx) != "off"
                and len(candidates) >= 2):
            _caudit = ctx.run(rid_champion_audit(r)) or {}
            _no_repair = (_caudit.get("status") == "done"
                          and _caudit.get("champion_post_champion")
                          != CHAMPION_REPAIRED_ID)
            _champ_specs = [
                ("champion_audit", rid_champion_audit(r),
                 "champion audit", True),
                ("champion_repair", rid_champion_repair(r),
                 "champion repair (if audit plans a repair)", True),
            ]
            for _ck, _crid, _clabel, _cagent in _champ_specs:
                if _ck == "champion_repair" and _no_repair:
                    continue
                if only is not None and not only.entry_selected(
                        r, {"id": _crid, "stage": _ck}):
                    continue
                _cr = ctx.run(_crid) or {}
                producing.append({
                    "id": _crid, "session": _ck, "stage": _ck,
                    "label": _clabel, "agent": _cagent,
                    "status": _cr.get("status") or "planned",
                    "deps": [],
                })
            if not _no_repair:
                _pre_id = str((ctx.round_rec(r) or {}).get("pre_repair_champion")
                              or candidates[0])
                _pj = int(round_post_repair_judges(ctx, r))
                for _side_vid in (_pre_id, CHAMPION_REPAIRED_ID):
                    _tok = judge_token_for(ctx, r, f"post_repair|{_side_vid}")
                    for _j in range(1, _pj + 1):
                        _pjid = rid_post_repair_judge(r, _tok, _j)
                        if only is not None and not only.entry_selected(
                                r, {"id": _pjid, "stage": "post_repair_judge"}):
                            continue
                        _pr = ctx.run(_pjid) or {}
                        producing.append({
                            "id": _pjid, "session": f"post_repair_judge_{_side_vid}_{_j}",
                            "stage": "post_repair_judge",
                            "label": f"post-repair judge {_j}/{_pj} ({_side_vid})",
                            "agent": True,
                            "status": _pr.get("status") or "planned",
                            "deps": [],
                        })
        if csel == "judge" and not journal_is_scoped(ctx):
            _pjudges = int(round_judges(ctx, r))
            for _spec in audit_pair_specs(ctx, r):
                for _side_vid in (_spec["pre_vid"], _spec["post_vid"]):
                    _tok = judge_token_for(
                        ctx, r, f"audit_pair|{_spec['key']}|{_side_vid}")
                    for _j in range(1, _pjudges + 1):
                        _pjid = rid_post_repair_judge(r, _tok, _j)
                        if only is not None and not only.entry_selected(
                                r, {"id": _pjid, "stage": "post_repair_judge"}):
                            continue
                        _pr = ctx.run(_pjid) or {}
                        producing.append({
                            "id": _pjid,
                            "session": f"audit_pair_judge_{_spec['key']}_{_side_vid}_{_j}",
                            "stage": "post_repair_judge",
                            "label": (f"audit pair judge {_j}/{_pjudges} "
                                      f"({_side_vid}, {_spec['key']})"),
                            "agent": True,
                            "status": _pr.get("status") or "planned",
                            "deps": [],
                        })
        judge_selected = (only is None or only.stage_selected(r, "judge")) \
            and csel == "judge"
        # WHICH judge sessions of the round run: the selector the `--only` items
        # give (a preview of `run --only`), else the panel recorded by an earlier
        # invocation on the pending round (see judges_enabled_spec).
        spec = (only.judge_spec_for(r) if (only is not None and judge_selected) else "") \
            or judges_enabled_spec(ctx, r)
        enabled = set()
        if spec:
            try:
                triples = parse_judges_enabled(spec, config_rounds(ctx),
                                               lambda rr: judgeable_ids(ctx, rr),
                                               lambda rr: round_judges(ctx, rr))
                enabled = {(str(v), int(k)) for rr, v, k in triples if int(rr) == int(r)}
            except ValueError:              # a hand-edited state/config: list the full panel
                enabled = set()
        judges = []
        if judge_selected:
            for vid in candidates:
                token = judge_token_for(ctx, r, vid)
                for j in range(1, round_judges(ctx, r) + 1):
                    if enabled and (str(vid), int(j)) not in enabled:
                        continue
                    rid = rid_judge(r, token, j)
                    judges.append({
                        "id": rid,
                        "target": str(vid),
                        "judge_index": int(j),
                        "status": (ctx.run(rid) or {}).get("status") or "planned",
                    })
        rows.append({
            "round": int(r),
            "status": rec.get("status") or "pending",
            "champion": rec.get("champion"),
            "champion_select": csel,
            "judge_panel": csel == "judge",
            "judges_per_version": int(round_judges(ctx, r)),
            "judges_enabled": spec or JUDGES_ENABLED_ALL,
            "integrators": f"0x{round_integrators(ctx, r):X}",
            "field": field,
            "field_exact": bool(field),
            "judges_selected": bool(judge_selected),
            "producing": producing,
            "judge": judges,
        })
    # Round 1 filtered out by --only (e.g. `--only 2`), but `run` still starts
    # the template-first stage first: attach the session to the first listed
    # round so the preview's session count is truthful.
    if _tpl_entry is not None and rows \
            and not any(s.get("id") == TEMPLATE_REWRITE_DIRNAME
                        for s in rows[0]["producing"]):
        rows[0]["producing"].insert(0, dict(_tpl_entry))
    if _tpl_entry is not None and not rows:
        # `--only conform` on a transfer/init root selects the ONE-SHOT
        # template stage, which is not a round-plan entry: every round failed
        # `selects_round`, `rows` stayed empty, and the dry plan reported zero
        # sessions although `run --only conform` stages one (F26). Attach it to
        # a round-less pseudo row so the count is truthful.
        rows.append({
            "round": 0, "status": "planned", "champion": None,
            "champion_select": "revise", "judge_panel": False,
            "judges_per_version": 0, "judges_enabled": JUDGES_ENABLED_ALL,
            "integrators": "0x0", "field": [], "field_exact": True,
            "judges_selected": False, "producing": [dict(_tpl_entry)], "judge": [],
        })
    return rows


def session_is_pending(status) -> bool:
    """True when a planned session may still run.

    `skipped` is terminal (empty audit plan / disabled chain step), exactly like
    `done`; counting it as pending disagreed with the already-finished round
    status (F37).
    """
    return str(status) not in ("done", "skipped")


def cmd_agents(args) -> None:
    """`agents`: list the agent-session names every round plans.

    A DRY plan: no sandbox is materialized, no agent is launched, no document is
    hashed (see agent_session_plan). `--only` previews exactly the sessions the
    equivalent `run --only` invocation would drive.
    """
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    # `--json` must stay parseable: keep everything `load()` prints (the
    # pipeline-identity note) out of the JSON body and hand it back as a field.
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        # `agents` is read-only: it must not create runs/ or reports/ in the
        # root it inspects (F01).
        ctx.load(read_only=True)
    notes = [ln for ln in captured.getvalue().splitlines() if ln.strip()]
    only = parse_only_spec(getattr(args, "only", None))
    if only is not None and only.is_everything():
        only = None
    if only is not None:
        resolve_judge_run_ids(ctx, only, label="[agents]", sink=notes)
        only.validate(ctx.rounds_count())
        validate_only_selectors(ctx, only)
        # The SAME template-first-mode guard `run` applies: `agents --only
        # 1:conform` reported a successful empty plan where `run` refuses the
        # selection (F34).
        if (only_is_template_stage_only(only)
                or only_names_explicit_stage(only, "conform")) \
                and journal_mode_of(ctx) not in (JOURNAL_MODE_TRANSFER,
                                                 JOURNAL_MODE_INIT):
            die("--only conform is the template-first stage of the transfer and init "
                f"revision modes: this root's revision mode is {journal_mode_of(ctx)!r}",
                code=2)
    rows = agent_session_plan(ctx, only)
    if getattr(args, "pending", False):
        for row in rows:
            # `skipped` is terminal (empty audit plan / disabled chain step):
            # listing it as work that may still run overstated the pending set
            # and disagreed with the round's already-done status (F37).
            row["producing"] = [s for s in row["producing"]
                                if session_is_pending(s["status"])]
            row["judge"] = [s for s in row["judge"]
                            if session_is_pending(s["status"])]
    if getattr(args, "json", False):
        print_raw(json.dumps({"root": str(ctx.root),
                              "only": (only.label() if only is not None else None),
                              "notes": notes,
                              "rounds": rows}, indent=2))
        return
    for note in notes:
        print(note)
    np_ = sum(len(x["producing"]) for x in rows)
    nj = sum(len(x["judge"]) for x in rows)
    # A round-less row carries the one-shot template stage; it is a session, not
    # a round (F26).
    round_rows = [x for x in rows if int(x.get("round") or 0) > 0]
    what = (f"--only {only.label()}" if only is not None else
            "every planned session")
    print(f"[agents] root: {ctx.root}")
    print(f"[agents] {what}: {np_} producing + {nj} judge session(s) over "
          f"{len(round_rows)} of {ctx.rounds_count()} round(s)"
          + ("  [--pending: finished sessions hidden]" if getattr(args, "pending", False) else ""))
    candidates = []
    for row in rows:
        print()
        if int(row.get("round") or 0) > 0:
            print(f"round {row['round']}/{ctx.rounds_count()}  status={row['status']}  "
                  f"champion={row['champion'] or '-'}  integrators={row['integrators']}")
        else:
            print(f"template-first stage (before round 1)  status={row['status']}")
        for s in row["producing"]:
            note = "" if s["agent"] else "   (no agent: the round's base copy)"
            print(f"  {s['id']:<26} {s['label'] or s['stage']:<22} {s['status']}{note}")
        if row["judge"]:
            head = (f"judge sessions ({row['judges_per_version']} per version; --only judge "
                    f"sessions: {row['judges_enabled']}):")
            print(f"  {head:<64} {len(row['judge'])}")
            for s in row["judge"]:
                label = f"-> {s['target']}  (judge {s['judge_index']}/{row['judges_per_version']})"
                print(f"  {s['id']:<26} {label:<22} {s['status']}")
            if not row["field_exact"]:
                candidates.append(row["round"])
        elif not row.get("judge_panel", True):
            print(f"  judge sessions: none -- --champion-select {row.get('champion_select')} "
                  f"runs NO judge panel (the decision is PROVISIONAL)")
        elif not row["judges_selected"]:
            print("  judge sessions: NOT selected by this invocation's --only")
    if candidates:
        print()
        print(f"[agents] round(s) {', '.join(str(r) for r in candidates)}: the judge ids above "
              f"are the CANDIDATES. The judge "
              f"field keeps one member per distinct document set, so a candidate whose package is "
              f"content-identical to another member's is dropped before judging and its sessions "
              f"never start (`run` prints the dropped members). Everything else is exact: no "
              f"document was hashed to produce this listing.")
    else:
        print()
        print("[agents] every id above is exact: the rounds' fields are already deduplicated, so "
              "no session here is a candidate whose membership can still change.")
    print("[agents] every id above can be fed back to `run --only` as printed: the producing ids "
          "(`--only r1_a2_revise`, `--only r1_wstruct1`) and the judge ids (`--only "
          "judge_t497f106d_j1`, or `--only judge_1` for judge 1 of every version). The base copy's "
          "`a1` line is the only exception: it is not an agent session.")


