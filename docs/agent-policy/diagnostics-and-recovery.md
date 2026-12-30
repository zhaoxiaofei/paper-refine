# Diagnostics and recovery

## Diagnostic severity, recovery and `--fail-tier`

This policy governs structured application diagnostics from `paper_refine_pipeline.py`; it does not
replace role, audit, ranking or certification rules.

### Tiers and codes

Each diagnostic has one of five ordered tiers — `DEBUG` (0), `INFO` (1), `WARNING` (2), `ERROR` (3),
`CRITICAL` (4) — a stable code and affected operation, and renders as
`TIER-<NAME>-<CODE>: <message>`. Severity describes impact, not recoverability: every tier has a
recovery routine. Manuscript recovery lives in `paper_pipeline_parts/p26_recovery.py`; the shared
taxonomy, record schema, retry helper and renderers live in `agent-common/agent_common/recovery.py`,
frozen into every root under rule 11.

### Failure policy

`--fail-tier` accepts case-insensitive names or integer ranks 0-4, on the executable and every
subcommand, before or after the command name; invalid values are usage errors (exit 2), never
replaced by another threshold. Default is `CRITICAL`, which no diagnostic exceeds, so the threshold
itself never forces exit 6. Usage errors, refusals, exceptions and command verdicts retain their own
semantics. Comparison is strict, `diagnostic_rank > configured_fail_tier_rank`: strictly above,
emit/record the diagnostic, preserve outputs and audit records, print the failure message (code,
severity, threshold, operation) and stop with exit 6; at or below, including equality, invoke
recovery and continue. Evaluate at emission, including transient failures; never defer until retries
are exhausted, and never downgrade severity to dodge policy.

### Recovery coverage

Bounded retries, lenient input decoding, fallback outputs, skipping an item, marked partial results,
disabling an optional capability, preserved work and a documented paused state each record attempt
limit, fallback, effect on outputs and post-exhaustion behavior. On exhaustion, affected work is
incomplete/blocked, completed rounds and pins are preserved, independent work continues, and when
nothing can proceed the run records blocked/paused without busy-looping. Skipped, substituted,
omitted or incomplete content is labelled; a skipped integrity check is never reported as verified.
An unexpected command-boundary exception is a CRITICAL diagnostic, then reported; a `die()` refusal
is `COMMAND_REFUSED`; a completed command stopped on a non-certified verdict is `RUN_VERDICT`;
`SAFETY_GUARD_TRIPPED` is reserved for an explicit safety guard. A provider usage-window pause is a
documented paused state, not a failed attempt: it records the reset time (or configured fallback)
on the run record and console, preserves the sandbox, spends no retry budget, and resumes the same
stage; a restarted process re-detects and waits for the remaining window.
`CPU_BUDGET_EXCEEDED` is an ERROR. An agent stopped for local CPU exhaustion follows the stage's
attempt policy. An interrupted preparation or postcheck preserves checkpoints and leaves the
invocation incomplete, with exit 3 at the default threshold.

### Audit destination

With a recovery session and usable, bound root, records go incrementally to
`<resolved --root>/.recovery/recovery.jsonl`, with `.recovery/run.json` distinguishing in-progress
from finalized. The readable report is `<resolved --root>/RECOVERY.md` directly in that root (never
in `reports/` or a stage directory), printed as `[recovery] report: <path>`. Never create a root
just for a report: a mistyped `--root` stays missing and the printed fallback location is used.

### History

Each run's section is delimited by `<!-- recovery-run:<id> -->`; a later run replaces only its own
section, and a previous in-progress section becomes `INTERRUPTED`. Sections record run id,
timestamps, command, configuration, status, summary, affected outputs, review needs and detailed
events; a run with no recovery says so and never implies every check ran. Read-only commands
(`status`, `trend`, `agents`, `selfcheck`) write nothing into the inspected root and create no
session. Commands without a root argument have no session. The command boundary can emit a
threshold-checked console diagnostic without a journal. The reporter attempts a fallback on write
failure and can report that no report file was writable.

### Future changes

Every new diagnostic and entry point must choose a tier, stable code and recovery routine from this
policy and honor `--fail-tier`. A new diagnostic-driven `sys.exit`/`raise SystemExit` outside the
shared policy is a bug, and recovery reporting must not recursively emit diagnostics or recover in
an unbounded loop.
