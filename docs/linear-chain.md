# Linear revision chain with dual candidates

Status: implemented (2026-11-28). `linear` is the ONLY supported shape. The old
`revision_chain: nested` escape was removed: a config that still records it is
refused at startup (the chain must be independent runs, not an in-place edit of
the revise attempt).

## What changed

The post-revise chain used to run *inside* the revise attempt: a failure at
verification failed the attempt, `register_failure()` rebuilt the sandbox and
re-ran the author, and the repair overwrote `revised/` so the un-repaired bytes
never reached the panel. The chain is now three runs:

```
a{k}  revise          produces a{k}      a candidate as soon as its postcheck passes
 └─ a{k}_audit        revision_audit     own sandbox; writes REPAIR_PLAN.json
     └─ a{k}r_repair  revision_repair    own sandbox; produces a{k}r
         └─ a{k}r_verify repair_verify   own sandbox; writes AUDIT.json
```

* The arm's `revised/` is never edited by the chain: `a{k}` and `a{k}r` are
  two candidates with two digests.
* Each step is a normal run: its own sandbox (a copy of its predecessor's
  package), its own `attempts/run` retry, its own archive and postcheck.
* The independent verification is **optional**: a step that ends without a
  product is `skipped` (recorded, with its error), never a `failed_hard` round
  blocker. When the chain is enabled, the audit and the bounded repair are
  **not** optional: an audit or repair that exhausts its attempts leaves the
  round `failed_hard`, because a decision that looks audited without an audit is
  exactly what rule 1 forbids. The whole chain has one documented opt-out,
  `--no-revision-audit` (`revision_audit_chain: off`), which records a named
  coverage gap instead (see `docs/agent-policy/roles-and-audits.md`).
  A **failed** step is different from a skipped one: a failed mandatory repair
  already leaves the round incomplete, so its dependent verification stays
  **blocked**, not skipped. A later retry that succeeds can therefore still
  produce and verify `a{k}r`; only a skipped repair closes the post-repair path.
  Settling the verification as skipped on the first repair failure made the
  repaired candidate permanently invisible to the judge field (fixed 2026-11-30).
* `deps_settled` lets integration wait for the chain to *settle* (done/failed/
  skipped) without requiring it to succeed; the produced repaired candidate is
  an extra donor.
* An evidenced failure on a confirmed plan row can spend the repair's content-retry budget.
  The retry starts from the same audited revision and plan, with a fresh verification. The original
  revision and audit remain separate accepted runs.

## Verification and retries

`repair_verify` reports unresolved planned rows or regressions as **warnings** and completes with
its own verdict. An adverse verdict withholds the repaired candidate `a{k}r` from the judge field.
Before integration or judging starts, an evidenced failure
on a confirmed row fails the repair attempt in automatic runs that include both stages. The
verifier's report is preserved. Remaining author warnings reach the author through

* the run's postcheck warnings (console + state),
* `reports/decision.json` → `final.revision_verify_warnings`,
* `reports/REVISION_VERIFY_WARNINGS.md`.

An empty audit plan skips the repair and the verification: the repaired
candidate would be identical to the arm and deduplicates away.

## Pool and ids

`a{k}r` is a **candidate but not a pool member**: the pool keeps its `1 + M + N`
shape, so `--integrators` bit positions and the `i1..iK` count do not change.
The repaired candidate is added to the candidate field (judged) when its
independent verification is clean (or a legacy verification records no rows or
blocked work), and to the integration donor set (integratable). Run ids: `r<r>_a{k}_audit`,
`r<r>_a{k}r_repair`, `r<r>_a{k}r_verify`; corpus of `a{k}r` is the accepted
repair run's `revised_postrepair/` (the pre-acceptance repair edits
`revised/`, and the postcheck renames it to `revised_postrepair/` on success).

## Gates

* `a{k}`: its own postcheck only (the chain is about the other candidate).
* `a{k}r`: repair done, verification done with no unresolved planned rows or
  blocked work (a clean or legacy verification), and the repaired package
  passes the revise package postcheck. An adverse verification with rows or
  blocked work withholds `a{k}r` from the judge field and records the unresolved reasons.
  A failed repair leaves the verification blocked
  and the round incomplete; it never admits `a{k}r`.
* A fresh verification postcheck (including a recheck) requires the recorded repaired package,
  base and revision-audit input manifests when hash checks are enabled. Pruning archives the
  finalized chain verdict so a later `decide` can replay it, including legacy finalized verdicts.

## Tests

`test_linear_chain_ids.py`, `test_linear_chain_steps.py`,
`test_revision_audit_2026_1026.py` (empty-plan skip, one-row repair, verification warnings,
resumed repair retry, and failed audit/repair), plus the journal-mode and write-audit suites.
