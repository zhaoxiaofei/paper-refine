# Part 00/33 of the pipeline -- the shared prelude, executed by the loader
# before every other part.
from __future__ import annotations

import argparse
import ast
import copy
import contextlib
import csv
import difflib
import errno
import fnmatch
import gzip
import hashlib
import hmac
import io
import itertools
import json
import math
import os
import posixpath
import queue
import random
import re
import secrets
import shlex
import shutil
import signal
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote as url_quote, unquote as url_unquote
import zipfile
import zlib
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path


def _limit_stage_cpu(operation):
    def decorate(function):
        @wraps(function)
        def run(*args, **kwargs):
            with _stage_cpu_budget(operation(*args, **kwargs)):
                return function(*args, **kwargs)
        return run
    return decorate

# One heading-style predicate for every pipeline reader: the formatter already
# accepts `heading1`/`H1`/bare levels, but these readers used a case-sensitive
# `startswith("Heading")`, so a legal style id was not a heading and front
# matter/reference classification differed between readers (F13, 2026-11-23).
_DOCX_HEADING_STYLE_ID_RE = re.compile(r"(?i)^(?:heading[\s_-]*|h)[1-9]$|^[1-9]$")


def _style_id_is_heading(style) -> bool:
    """True when a `w:pStyle` id names a heading level (case-insensitive)."""
    return bool(_DOCX_HEADING_STYLE_ID_RE.match(str(style or "").strip()))

# 3.0.0 -- pool/integration release: every round is planned with M REWRITTEN
# candidates (wstruct1..wstructM/wsent1..wsentM, staged first, before the review) and N
# REVIEWED-AND-THEN-REVISED candidates (a2..a{1+N}, one shared $paper-review pass
# feeding N $paper-revise sessions), and EVERY pool member is reworked once by an
# INTEGRATION run that takes it as the base and ALL the other pool members as
# donors (i1..iK) -- there are no pairwise "cross-pollination" arms any more.
# M and N are command-line parameters (`setup --rewrites`, `setup --revises`),
# each either a single integer or a per-round list; the DEFAULTS schedule below
# is rewrites [2, 0, 0] and revises [1, 1, 1]. Every prompt also documents the
# optional `docx` CLI (including
# `docx diff`), which the visual-tool probe includes; the cmd-line defaults are
# --rounds 3 and --jobs 255. state.json is version 3 (the arm set changed).
# Carried over from 2.1.0: the figure-caption rule is an opt-in SUGGESTION
# (default 0) that is never enforced, median ties are broken by the arithmetic
# mean of the same score list, MANUAL_STEPS.md is reported but not ranked on,
# the round's own base competes (so a round cannot move backwards), the
# pipeline's own hand-off placeholders and the difference-tracking auxiliaries
# ("*.tracking-<token>.<ext>" / "*.logging-<token>.<ext>") are
# neutralised everywhere they could be mistaken for manuscript defects, and
# copied-but-unchanged input files are exempted from structured-output
# validation by content instead of by path. (2.1.0 kept state.json at version 2.)
# 3.1.0: judge contract v2 (graded basis), panel de-duplication by
# (target, judge index), and the provenance-free digest tie-break. A round
# decided by an earlier version recomputes a champion only if its ranking key
# changed the outcome; `decide` reports that as a problem instead of silently
# re-deriving the stored chain.
# 3.2.0 -- Zotero reference tooling: `setup --zotero {off,read,edit,apply}`
# (default edit) and a `zot`-CLI block in every prompt. off keeps the old
# manual route; read adds read-only reference resolution; edit additionally lets
# the revision and integration stages add, remove or relink citations in their
# revised copy under the live-field validation rules; apply additionally lets
# those stages write ONE field of ONE existing library item, after a proposal
# row and an independent re-fetch (`--last-modified auto` makes a concurrent
# edit fail the write instead of being overwritten). Review, rewrite and judge
# sessions can never write, no mode creates or deletes items, and the library
# stays read-only unless the operator opted into apply.
# 3.3.0 -- the abstract/main-text length exemption is replaced by the journal's
# own limits relaxed by the operator's margins: abstract <= 150 words * 1.10
# (<= 165) and main text <= 3,000 words * 1.25 (<= 3,750) for a Nature
# Biotechnology Article, with words counted as runs of non-space characters
# (newline = space). The new sweep id is M19 (always active; M18 stays the
# opt-in caption sweep), an over-limit section is a formatting-tier item that
# the revision stages compress by removing redundancy only, and the
# orchestrator reports its own code-side counts for the source and the winner.
# 3.4.0 -- naming, judging and speed:
#   * the file rename is `paper_refine_pipeline.py` (was paper_round_pipeline.py), with a
#     new `run-decide` command (run, then decide, in series);
#   * `decide` publishes <root>/corpus_<root name>/: the champion corpus with
#     no scratch/auxiliaries/reports, byte-identical to the judged tree and
#     ready as the next run's --source (AGENTS.md rule 5: the file names are
#     PRESERVED; the early 3.4.0 generation-counter increment was removed);
#   * revision packages carry ONE 7-character content-hash version token
#     (paper-revise/scripts/revision_token.py) instead of letter/digit
#     increments; the orchestrator records it and reports the winner's token;
#   * judge views rewrite their internal file references so an anonymized LaTeX
#     package still compiles, and sanitize OOXML/PDF metadata (core/app/custom
#     properties, tracked-change authors, zip timestamps, PDF /Info //ID /XMP);
#   * `decide`/`status` hash each unchanged byte once (parallel, content-cached,
#     enabled only when no pipeline process holds the lock), keeping the
#     decision certificate byte-identical while cutting the audit's runtime.
# 3.4.1 -- the 2026-09-23 root's three paperwork failures (no behaviour change
# for a run that never failed a stage):
#   * EVERY run kind the plan can produce is now postcheckable AND rebuildable
#     (REBUILD_HANDLERS/POSTCHECK_HANDLERS, checked before a round launches):
#     the audit stage had no rebuilder, so a single failed audit attempt could
#     not be retried at all and took its round's revise and integration runs
#     with it;
#   * the completion signal is looked for in the run's OWN output directory as
#     well as the sandbox root, and an unambiguous one (same stage, same run id)
#     is ADOPTED there instead of failing the attempt -- every prompt now also
#     states the root explicitly, and a stray signal that names another
#     run/stage is reported with its path;
#   * the decision-table detectors measure each row against its own header, so
#     a row re-emitted one cell short (verdict in the neighbouring column) is
#     reported as a SHIFTED row rather than as an undisposed one, and every
#     session can run `paper_refine_pipeline.py selfcheck --sandbox . --stage <kind>`
#     before it writes the marker to get the postcheck's own verdict early.
#   * the same treatment for EVERY stage's own paperwork: a REQUIRED bookkeeping
#     deliverable written one directory up (a reviser's `revision_report.json`
#     in the sandbox root instead of `revised/`) is adopted into place exactly
#     like a misplaced marker; `selfcheck` now also previews the review
#     contract, the revision ledger's finding coverage (against the AUDITED
#     list the sandbox carries), the integration ledger's `artifact` rows, the
#     rewrite arm's declared level, the L1-L11 language pass, the visual record
#     and a judge sheet's ledger arithmetic and check-coverage map; an audit
#     sandbox whose process died after writing its sheet is re-verified instead
#     of re-run, and `audit/audit.json` joins the structured-output parse gate.
# 3.4.2 -- the judge panel's own contract no longer contradicts itself (the
# 2026-09-23 round-1 panel burned 3h20m and still finished incomplete):
#   * `WRITING_RUBRIC` told every judge "a row names its rubric item (Q7)" while
#     the validator REJECTED any ledger row whose `check` was not a frozen id:
#     8 of the 24 sessions failed on nothing but `check 'Q11' is not a frozen
#     check id`, three of them twice and one on all three attempts.
#     `_norm_check_id()` now maps the rubric's Q1-Q12 items onto J3 -- the check
#     that OWNS the rubric, exactly as the sweep's FMT-* ids map onto M20 -- and
#     the prompt says which cell carries the rubric item and which the frozen id;
#   * a ledger row's `check` cell is DESCRIPTIVE (the arithmetic reads
#     tier/severity/evidence only), so an id nobody recognizes is a WARNING that
#     names what to cite, never a failed 20-40 minute session; the coverage map
#     ("one disposition per frozen check id") stays the hard contract;
#   * judges get the same pre-marker pre-flight as every other stage, in wording
#     that leaks no provenance (`judge_selfcheck_block`), so a sheet whose
#     integer contradicts its own ledger is fixed in-session instead of costing
#     a re-judge.
# 3.4.3 -- the registry can no longer refuse the pipeline's own state:
#   * `load()` read state.json through `read_json`, which applies the 64 MiB
#     AGENT-OUTPUT cap: the 2026-09-24 root's VALID 78 MiB registry (both rounds
#     done, the champion pinned and published) was refused as "corrupt or has no
#     run registry" and every command died. The pipeline's own state is read with
#     its OWN cap (`load_state_file`, MAX_STATE_BYTES) and its own message, so
#     "over the limit" is never reported as "corrupt";
#   * `compact_state()` drops the redundant BULK before every save: the full
#     evidence packs stay where they are written (reports/judge_evidence_<id>.json,
#     runs/<id>/CODE_SCANS_after.json, runs/<id>/FORMAT_FIX_<id>.json -- 56 MB of the
#     offending registry was copies of those) while the record keeps the counts,
#     the corpus digest and the path; the registry of that root becomes ~6 MB on
#     its next save;
#   * every save keeps the previous registry as `state.json.prev` (a hard link:
#     no copy, no extra I/O), which is the backup the error message has always
#     told operators to restore from, and a registry over the state cap names the
#     way out (`prune --yes` / a fresh root) instead of the wrong diagnosis.
# 3.5.0 -- the rewrite-parity checks (M25-M29 + J5) on the review -> audit ->
# revise path. The 2026-09-27 root's panel credited the from-scratch rewrites
# (wstruct1/wsent1) with consistency/completeness rows the frozen review never filed
# (US/UK spelling conventions, SI-legend-vs-artwork term parity, claim->evidence
# pointer coverage, sibling definition order, scope-level organization), so the
# revision arm had nothing to fix. The review now enumerates those classes
# (M25 artwork/text parity, M26 house-style conventions via the new
# enumerate_conventions.py, M27 claim->evidence coverage, M28 sibling-definition
# symmetry, M29 caption-promise parity) and the J5 architecture pass writes one
# scope row per document (guided_review/ARCHITECTURE.md; J5 findings carry a `scope`).
# The auditor attacks the dispositions that used to close them; the reviser
# resolves M25-M29 by aligning the editable surface corpus-wide and J5 by E11
# scoped restructuring (content frozen, one RESTRUCTURE_<id>.md per finding).
# The judge panel's frozen coverage map stays M1-M24 + J1-J4 on purpose.
# 3.5.1 -- BOTH DIRECTIONS of every two-sided check. The checks were one-sided:
# J3 filed overclaims (unsupported first/novel claims, causal language, a
# generalization past the design) while an underclaim -- a supported result
# hedged into "may"/"could"/"suggests"/"a trend"/"preliminary" -- was never a
# finding, and the same asymmetry ran through the other paired classes
# (M5 items missing but not unneeded; M21/M22 claims in the letter and the
# availability statement read only in the "too strong" direction; M27 claim
# pointers but not the printed schema M29 never describes; a lost document but
# not an added one; length compression allowed to strip MEANING-BEARING
# hedging, which converts an accurate claim into an overclaim). The fix is
# symmetric, mechanical where it can be:
#   * a new code-side ledger (paper_docx_format.claim_strength_rows) enumerates
#     BOTH directions per claim-bearing paragraph, seeded as
#     work/CLAIM_STRENGTH.md and artifacts/CLAIM_STRENGTH.md with a disposition
#     per row (a decision table under the strict-artifacts policy);
#   * the shared decision rules (D1), the defect-class vocabulary (category 0
#     and category 2), the writing rubric (Q1) and the language pass (L1) name
#     the underclaim as a defect of the same class as the overclaim;
#   * the judge prompt states that a weakened supported claim is `introduced`
#     correctness, never neutral caution;
#   * M5, M21, M22, M27, M29 and the length rule (M18/M19) carry their own
#     reverse direction; `document_set_check` reports added documents as well
#     as lost ones; the revise prompt authorises a calibrated claim edit ONLY
#     where a calibration finding names it (in either direction).
# 3.6.0 -- M30, the SOURCE-HIERARCHY reconciliation. The hierarchy (github
# code > local raw-data > local raw-code > main figures > ... > supplementary text) was only
# a RESOLUTION rule: it decided which side wins once two sources already
# disagreed, and nothing enumerated the DETECTION side. A written number,
# Methods parameter, sample set or label that the shipped code or raw data
# contradicted was found only if a human happened to compare the two. The
# review -> audit -> revise path now carries M30:
#   * the review must enumerate the written-vs-producer pairs (the code-side
#     seed, paper_docx_format.hierarchy_seed_rows + code_literal_rows, pairs
#     every written number the shipped tables do not PROVE with its candidate
#     producer column and the check the code could make -- including a
#     cohort-size sentence against a table's own row count -- and lists the
#     module-level code/config literals), add the producers the seed cannot see
#     (figure <-> generating code, protocol step <-> implementation), file one
#     `M30` finding per incompatible instance with BOTH sides and the
#     authoritative one named, and record `unable -- the producer is not in the
#     corpus` instead of a silent clean;
#   * the auditor attacks the old closures ("the code is out of scope",
#     "raw-data/ is read-only"); the revision prompt resolves an M30 finding by
#     rule E12 (align the written side; rule C owns a code fix; raw-data/ is
#     read-only and stays manual); the rewrite/integrate prompts surface or
#     resolve the conflict under the hierarchy but never edit the code;
#   * the judge's frozen coverage map is unchanged; the comparison prompt states
#     explicitly that a claim the package's own code/data refutes is scoreable
#     correctness/completeness, never cosmetic.
# 3.7.0 -- the PACKAGE-INTEGRITY round: what a certified package still shipped.
# Five classes of defect survived 3.6.0 because nothing enumerated them. Each
# becomes either a code-side row (seeded for the session to dispose) or a
# package gate:
#   * M19 now reports the BAND between the venue's own number and the
#     pipeline's relaxation: a 164-word abstract passed a 150-word venue
#     silently because only the relaxed (165) cap was compared. The band rows
#     name the margin used and every M19 mandate says the venue's base number is
#     the one the submission is measured against;
#   * the reference-entry SHAPE (FMT-R1..R5): a malformed journal/volume field,
#     an entry with no venue at all, a repository/software citation with no
#     version or DOI, a bioRxiv-style identifier carrying a foreign DOI prefix,
#     and (profile-gated by `references.flag_preprints`) a preprint or
#     trial-in-progress reference;
#   * display-item ORDER (FMT-O1, profile-gated by `numbering: "citation"`),
#     front-matter GLUE (FMT-X2: an e-mail or label fused to its neighbour) and
#     another publisher's LEFTOVER boilerplate (FMT-L1, from the profile's
#     `leftover_phrases` list);
#   * AVAILABILITY finality (FMT-AV1: "not yet deposited" / "available from the
#     lead contact" / "on request") and one-revision pinning (FMT-AV2: the same
#     repository committed twice across the statements);
#   * the published PACKAGE: the pipeline's own by-products are stripped by name
#     with the version token included (`is_bookkeeping_name`), everything that
#     remains is scanned for internal working material (PKG-1: internal review
#     session URLs, the re-authoring ledger, stage notes) and every shipped PDF
#     for a form that renders BLANK (FMT-PDF1..3: an XFA/LiveCycle shell, an
#     unfilled form dataset, an export with no text). The readme, the decision
#     report and the decide output list them as author actions.
#   * M30 grew its NON-NUMERIC half: a written "could not be run / produced no
#     output" claim while a shipped table carries that method's rows
#     (`negative_claim_rows`, seed id M30-NC) is now a row.
#   * the review -> audit -> revise path carries the EVIDENCE-INTEGRITY sweeps
#     M31-M36 (artwork-versus-legend consistency, a headline statistic against
#     the correction the paper itself states, availability-locator finality,
#     figure-source-data coverage, disclosure/provenance completeness, and the
#     Zotero live-field refresh parity: a stale citation marker or bibliography
#     order that a Word/Zotero refresh rewrites -- FMT-Z1..Z5 -- with the
#     `zotero-check` CLI and a version-to-version parity gate), each with its own
#     coverage row and artifact; the judge's frozen map is unchanged.
# 3.11.7 -- A STAGE THE BACKEND CANNOT RESUME CONTINUES IN ITS OWN SANDBOX, AND
#   FAILURES ARE CLASSIFIED ON THE TRANSCRIPT TAIL. `resume_gate` returns a
#   SANDBOX continuation -- the stage's own command as a fresh process in the
#   SAME sandbox -- when the backend has no CLI resume form (a custom
#   `--agent-cmd`) and for `context_overflow`/`runaway`, where resending the CLI
#   session can only repeat the failure; the sandbox is neither rebuilt nor paid
#   for again. `_read_stream_capped` keeps a bounded TAIL as well as the 16 MiB
#   head, so the failure is classified from the end of the transcript. A repair
#   plan row naming `revised/<document>` is normalised to the manifest key, a
#   one-or-two-character correction of an e-mail DOMAIN (same local part) is a
#   correction rather than a removed contact fact, and the run banner names the
#   effective `--agent-cmd`. Later 3.11.7 fix waves add bounded reads for
#   agent-written files (the shared byte budget plus regular-file/no-follow
#   guards), UTF-16 DOCX part decoding, PKG-23 software-vs-numeric citation
#   handling (bracket citations included), the README cover-letter bound aligned
#   with the venue profile, resumed-session accounting, DOCX MCP containment and
#   process-tree kill safety, seeded-row identity pins, and removal/redline/
#   audit/ranking evidence repairs.
# 3.11.6 -- `--almost-fail` BECOMES `--tolerate-fail`, AND A TOLERATED STAGE USES
#   ITS BEST FAILED TRIAL. The policy now records the trial with the most
#   required-output files (then the fewest FAIL messages) as the one the round
#   proceeds on, names it on the round and in the decision, and keeps the
#   result PROVISIONAL: a tolerated same-sandbox continuation is not retried as
#   a fresh attempt, and a re-drive clears the stale record. Setup/retry/report
#   wording and the switch itself were renamed with it.
# 3.11.5 -- A NON-BLOCKING FAILURE POLICY FOR EXHAUSTED STAGES (`--almost-fail`,
#   renamed `--tolerate-fail` in 3.11.6). A stage that exhausted its retry budget
#   no longer leaves the whole round incomplete when a usable trial exists; the
#   close is recorded as a tolerated failure and is never certified as a clean
#   panel result.
# 3.11.4 -- THE SESSION TURN CAP IS 3000 BY DEFAULT, AND THE ORCHESTRATOR
#   ENFORCES IT. A long-horizon stage (a thesis revision) legitimately runs
#   thousands of model turns, but the pipeline itself had NO turn bound: the
#   only cap was the eval harness's proxy (1000 turns), so a standalone or
#   hand-run pipeline was bounded only by the stage timeout. `run --max-turns`
#   (default 3000, 0 = unlimited) is now the one source of truth; the value is
#   written to PAPER_PIPELINE_MAX_TURNS before any session starts, recorded on
#   every attempt (`max_turns`, `turn_cap_hit`, `turn_cap_enforced`) and in the
#   attempt header. The counter reads the harness's own `turn_end` events (the
#   default dsh agent streams NDJSON), so a varied loop stops at the cap instead
#   of running to the timeout; a harness with no per-turn signal records
#   `turn_cap_enforced=false` rather than claiming a bound it cannot count. The
#   1000-turn eval default is unchanged and still fires first when the harness
#   supplies it.
# 3.11.3 -- THE PRE-FLIGHT IS SERVED OUT OF PROCESS, AND THE CONTRACT IS
#   PRINTED. The 2026-11-13 brief-communication review never ran the pre-flight:
#   it read `paper_pipeline_parts/*` in 207 tool calls (~1 MB of context) to
#   predict what the postcheck would demand, compacted 27 times and died at the
#   1000-turn guard. Four changes remove the reason and the means:
#     * the sandbox carries ONLY `selfcheck/client.py`; it drops a request in the
#       sandbox mailbox and the orchestrator (`_serve_selfcheck`) answers it from
#       the frozen copy, so the implementation need not be readable in the
#       sandbox at all. A blinded judge sandbox still gets neither;
#       `PAPER_PIPELINE_SELFCHECK_COPY=1` restores the self-contained bundle for
#       a hand-run agent (no orchestrator waiting);
#     * every stage prompt prints the postcheck's own contract -- required and
#       expected deliverables, and for the review every check id and sweep
#       artifact -- generated from STAGE_DELIVERABLES/SWEEP_ARTIFACTS, so the
#       session does not have to discover it;
#     * the same block starts with the pre-flight's CURRENT verdict for the
#       sandbox, so a session begins knowing what it must not leave behind;
#     * the prompt states that the error list is the input and the implementation
#       is not. The text is identical in `high` and `medium` (rule 12); the
#       `high` shell golden is regenerated in the same commit.
# 3.11.2 -- A LOOPING SESSION IS NOT A PROVIDER 413. `agent_failure_kind` reads
#   stderr whole, and a review session that reads `paper_pipeline_parts/*` to
#   find out what the postcheck wants prints THIS file into its transcript. The
#   comments above `AGENT_CONTEXT_OVERFLOW_RE` quote every overflow spelling the
#   pattern matches, so the 2026-11-13 brief-communication guided review was
#   reported as "HTTP 413 / request too large" (and its continuation refused for
#   that reason) when the agent proxy had stopped it at the 1000-turn guard. The
#   scan now drops whole PYTHON SOURCE lines (comments, string literals,
#   assignments, statement keywords and calls -- a normal string continuation
#   and `why = (...)` quote the spelling too) from stderr and classifies the
#   proxy's own `runaway guard` sentence first, as `runaway`; `resume_gate`
#   refuses that class and the attempt keeps the guard's own sentence as its
#   error.
#   A real 413 still classifies: a provider error is never a source line.
# 3.11.1 -- THE COMPLETION MARKER IS A TOOL CALL, NOT A CLOSING MESSAGE. Every
#   stage prompt already stated WHERE the marker goes; on 2026-11-12 the last of
#   six revise attempts (three archived sandboxes) left a complete package
#   (revision_report.json, R6_language.md, a fully disposed M30) and failed on
#   the missing marker alone, because the session ended its last turn with
#   prose instead of the marker write. `marker_root_rule()` now states HOW:
#   the marker is written with the file-write tool, before any closing message,
#   and a final answer without it is an unfinished stage. The stage blocks keep
#   WHEN (after the self-check), so the change reorders nothing and relaxes no
#   gate; it is shared text, so `--execution-profile high` and `medium` stay
#   normatively identical (rule 12).
# 3.11.0 -- MODEL / HARNESS SPLIT (`--agent-model` + `--agent-harness`, and the
#   same pair for judges). The old `--agent` / `--judge-agent` names were
#   REPLACED by these axes and are no longer accepted as shortcuts; see
#   `docs/agent-harnesses.md` for the current spellings. The new axes are:
#     * harness: dsh (default), gpt-codex, claude-code;
#     * model: deepseek-flash (default), gpt-sol, gpt-terra, claude-opus,
#       claude-sonnet, qwen38-27b, dots3-note-preview, OR an arbitrary
#       OpenAI-compatible chat-completions URL. A custom URL runs on dsh, takes
#       --agent-model-api-key (exported through the environment, never written
#       into the provider patch or run record), --agent-model-name when the
#       endpoint lists several models, and --agent-model-prep-json, an
#       incomplete JSON object deep-merged into each request (a local loopback
#       proxy performs the merge after the harness builds the payload).
#   Every --agent-* option has a --judge-agent-* equivalent, including the
#   custom-endpoint key/name/prep-json. qwen/dots also learned Claude Code's
#   Anthropic route.
#   The default run is now dsh + deepseek-flash. `paper_model_agent.py` owns the
#   native-provider configuration: a DSH `agent-default-model` patch, Codex's
#   `-m`/DeepSeek Responses provider, and Claude Code's `--model`/DeepSeek
#   Anthropic environment. qwen/dots keep their adapters (the dots adapter also
#   learned Claude Code's `--harness claude`). Unsupported wire-protocol pairs
#   (GPT through Claude Code, Claude through Codex)
#   are refused before any session starts. The run record stores the effective
#   harness/model and, for the judge, its own pair.
# 3.10.0 -- THE DOTS BACKEND (`--agent dots`). The Dots API's OpenAI-compatible
#   route (https://dots.ai/platform/docs) serves `dots3-note-prev` at
#   https://note3-prev-api.askdiandian.com/v1. The new `paper_dots_agent.py`
#   keeps the operator's harness and points it at that route:
#     * PAPER_DOTS_HARNESS=codex (default) uses the platform's documented Codex
#       route (`model_provider=dots`, `wire_api=responses`, `DOTS_API_KEY`,
#       web search disabled) with the enforced 393,000-token context window
#       declared (512K is advertised, 393,000 is enforced);
#     * PAPER_DOTS_HARNESS=dsh generates the `llm-pi-ai` route over OpenAI Chat
#       Completions plus an `agent-default-model` override;
#     * PAPER_DOTS_HARNESS=chat is a text-only direct call.
#   `dots` joins every --agent/--judge-agent/--conflict-agent parser, the
#   adapter is frozen into new roots (Rule 11), and `effective_agent_model`
#   records the selected model/harness instead of guessing the CLI's config.
#   The dsh stream wrapper (used by the qwen and dots adapters) accepts both
#   turn-end event shapes the harness has emitted -- the older
#   `type=turn_end` record and the current `type=status, phase=turn_end`
#   record -- so a provider error can never pass as a completed turn.
# 3.9.0 -- CHAMPION SELECTION WITHOUT A PANEL (`--champion-select`). `judge`
#   (default) keeps the relative-judgment panel and deterministic ranking;
#   `revise` promotes the round's single review-audit-revised candidate (a2)
#   with no judge panel and no integration arm; `integrate` promotes that
#   candidate's integration arm i<M+2> with no judge panel. The no-judge modes
#   require N=1, are recorded per round, and their decision is PROVISIONAL /
#   NOT JUDGED (the pin/winner/final_clean chain still works). `setup` enables
#   the required integration arm when --integrators was omitted; an explicit
#   mask that omits it is refused. The pipeline and formatter are now thin
#   loaders over ordered `paper_pipeline_parts/` / `paper_docx_format_parts/`
#   (each file under 10,000 lines), and the backward-compatibility aliases
#   (legacy input-area spellings, the ATC shorthand flags, `--non-strict-
#   artifacts`, the boolean artifact-policy keys, the `none` revision-mode
#   alias and unsalted judge tokens) are removed. Facts are not a removal
#   surface: a wrong value is corrected, a misplaced/unused/structural fact is
#   relocated or connected, acronym definitions are kept, PKG-2 holds a
#   numeric fact instead of deleting its sentence, and M4 enumerates descending
#   unit-bearing ranges (not only decimal CIs).
# 3.8.0 -- THE COLD-START REVIEW (`setup --cold-start-review`, default on; `--no-cold-start-review`
#   or `set-cold-start-review off` is the off switch). One extra INDEPENDENT session
#   per full-scope round, launched IN PARALLEL with the GUIDED review and
#   given NOTHING but the corpus (the submission documents AND the evidence
#   areas, raw-data/ and code/ included) -- no review, no finding list, no
#   sweeps. It is GENERIC by design: any defect class may be filed, in the
#   standard six-category/four-rung vocabulary, and wherever a defect can be
#   shown by a computation it declares a small re-runnable verifier:
#     * the orchestrator RE-RUNS every declared verifier at postcheck time and
#       compares its last stdout line with the finding's `computed` value -- a
#       computation that does not reproduce FAILS the attempt (a computation
#       the cold-start review cannot reproduce is a correctness blocker, not a finding);
#       findings without a verifier are evidence rows like any other finding;
#     * its findings become X-9xx rows of the same standing as the discovery
#       round's X-* findings: merged into every downstream copy of
#       `guided_review/round2/findings_extra.json` (the source review sandbox is never
#       mutated), so the reviser must resolve them, the auditor may only drop
#       them with evidence, and the integration ledger must reconcile them
#       (`frozen_discovery/` carries the merged list, probe findings included);
#       the ARCHIVED discovery list is merged too, so a pruned root re-seeds the
#       same ids and the next round's prior_round/ reconciliation covers every
#       probe finding;
#     * the JUDGE panel stays completely blind and is NEVER handed the list: it
#       re-derives its own generic discovery pass, and an X-class difference it
#       proves is filed as a normal resolved/introduced row.
#   The stage exists because one review pass is a sample of the defect space:
#   a superlative claim whose sign the paper's own table contradicted, a stale
#   sidecar string and degenerate intervals in a shipped source table all
#   survived every layer in real runs -- and the discovery round's own probes
#   had read the very table and reported "no anomalies".
# 3.11.9 -- the manuscript revision token is `0x` + the first 12 lowercase hex
# digits of the existing normalized package SHA-256 digest, 14 characters in
# all. Leading zeros are preserved and an all-digit prefix is accepted (it is
# not a document identity). Only a trailing `-0x[0-9a-f]{12}` on a filename
# stem is recognised; the old seven-character hex grammar -- parsing,
# generation, validation and compatibility fallbacks -- is removed, so an old
# seven-character ending is ordinary filename text. The bundled
# `paper-revise/scripts/revision_token.py`, the document matchers, the rename
# pass, the reference repointing and `--verify` use the same format.
# 3.11.9 also makes the auxiliary LLM sessions share the run's ONE backend. The
# LLM defect triage (opt-in) defaults to the judge panel's own harness and
# model (`same_backend_cmd`) instead of a second `codex-lite` CLI; only an
# operator's explicit --defect-triage[-cmd] / PAPER_DEFECT_TRIAGE_CMD (which is
# remembered across commands) or, failing an agent-preset judge, the old
# lightweight fallback can select another one. An installed-but-unauthenticated
# CLI is refused at launch in the first second (`_agent_backend_problem` probes
# `codex login status`) instead of blocking for the whole stage budget, and the
# audit now prints its backend, row count and timeout before the session starts
# and a heartbeat line while it runs, so a long audit is no longer
# indistinguishable from a hang; `run` prints the backend it resolved before the
# first round. The legacy `--agent` default (conform, adopt-sweep, add-venue,
# build-venue-templates and their write-quality audits) is `dsh` instead of
# `codex`, so every auxiliary session runs the run's own harness too.
# 3.11.10 -- the direct chat adapters classify a completion with the shared
# `agent_common.chat.classify_answer` (agent-common >= 0.9.1) instead of the
# older `finish_reason_error` check. A completion that spends the whole budget
# on its reasoning channel and returns no answer (`finish_reason='length'` with
# empty `content` and a non-empty `reasoning_content`) is now retried ONCE with
# `enable_thinking=False`; that was the one retry that answered on more than
# 1,800 logged calls of the Qwen route, which previously failed the stage with
# "the response carried only a reasoning channel". A truncation is still a
# truncation and is never retried, and the reasoning channel is still never
# returned as the answer.
# 3.11.11 -- setup records the shared runtime's identity in the root's
# registry (`state.json`, key `agent_common`: version, source commit, dirty flag
# and where the commit came from, i.e. `agent_common.describe()`), and prints it
# on the `[setup] shared runtime:` line. The driver and `agent-common` are two
# repositories, and until this key existed a delivered root named the pipeline
# commit but not the runtime that picked its model route, retried its calls and
# wrote its recovery journal -- so two roots could claim the same pipeline
# version while executing different retry policies.
# 3.11.13 -- setup writes the component manifest (repo-commits.json): every
# repository's commit plus the copy's U-ID, beside state.json, never inside the
# digest-covered agent-common/ directory.
#
# 3.11.12 -- the frozen-bundle preflight lists the runtime files the
# agent-common split added (errors, endpoint, catalog, redaction,
# credential_names.json).  model_runtime imports all of them at module load, so
# a bundle trimmed to the 0.9.3 list passed the preflight and then died with
# ModuleNotFoundError instead of the named refusal.
VERSION = "3.12.0"
STATE_VERSION = 3
# The driver executes these siblings; a root freezes all of them. Recording only
# the driver let a root run new code with an old formatter (the round-2 case).
# The provider adapters are companion modules because their agent presets
# execute them from the same directory; a root without one could not run that
# preset.
# The operator-facing driver name. `LEGACY_DRIVER_BASENAME` is assembled rather
# than written literally: it is a compatibility constant, not a second current
# name, and the repository's "no stale old-name reference" check must stay
# meaningful. Existing roots froze the old file; a maintained driver reads that
# frozen copy (or `sync-code` installs this one) instead of refusing the root.
DRIVER_BASENAME = "paper_refine_pipeline.py"
LEGACY_DRIVER_BASENAME = "paper_pipeline" + ".py"


def frozen_driver_path(root: Path) -> Path:
    """The driver frozen into `root`, preferring the current name.

    A pre-rename root carries only `LEGACY_DRIVER_BASENAME`; it must stay
    runnable. A root that ran `sync-code` carries the current driver (the old
    file may remain) and the current one is what executes.
    """
    root = Path(root)
    for name in (DRIVER_BASENAME, LEGACY_DRIVER_BASENAME):
        candidate = root / name
        if candidate.is_file():
            return candidate
    return root / DRIVER_BASENAME


PIPELINE_MODULE_FILES = (DRIVER_BASENAME, "paper_docx_format.py",
                         "paper_redlines_adapter.py", "paper_qwen_agent.py",
                         "paper_dots_agent.py", "paper_model_agent.py", "paper_dsh_runtime.py",
                         # The render/track shims are read beside the running
                         # driver (`visual_renderer_choices`), so a root that
                         # lacks them silently loses the highest-fidelity
                         # renderer. They are frozen and manifest-recorded like
                         # the modules.
                         "docx2pdf.sh", "docxcompare.sh")
# The two loaders above are thin; their implementation lives in ordered parts
# directories. The copies of the shared runtime (`model_runtime.py`,
# `llm_retry.py`, `llm_policy.json`, `model_catalog.json`) live beside each
# other in `agent-common/agent_common/`, and `agent-common/` is a frozen asset
# directory like the parts trees.
# A root/stage is self-contained only when it carries all of them, and the
# module manifest records each directory as ONE digest (name + sha256 of every
# file), so a partial or stale bundle is visible to `status`/`sync-code`.
PIPELINE_ASSET_DIRS = ("paper_pipeline_parts", "paper_docx_format_parts", "agent-common")
MANUSCRIPT_WORDS_FILE = "paper-skills/paper-review/scripts/manuscript_words.py"
# Every ordered part is required: a directory-only preflight passed a parts tree
# missing p21 (or any other file) and the pipeline failed later with a NameError.
# Keep this list in step with `_load_parts`'s glob.
PIPELINE_REQUIRED_PARTS = (
    "paper_pipeline_parts/p00_prelude.py",
    "paper_pipeline_parts/p01_venues.py",
    "paper_pipeline_parts/p02_journal_modes.py",
    "paper_pipeline_parts/p03_prompts.py",
    "paper_pipeline_parts/p04_utils.py",
    "paper_pipeline_parts/p05_state_corpus.py",
    "paper_pipeline_parts/p06_postchecks.py",
    "paper_pipeline_parts/p07_stage_quality_journal.py",
    "paper_pipeline_parts/p08_selection_driver.py",
    "paper_pipeline_parts/p09_setup.py",
    "paper_pipeline_parts/p10_reports.py",
    "paper_pipeline_parts/p11_defect_triage.py",
    "paper_pipeline_parts/p12_conflicts_decide.py",
    "paper_pipeline_parts/p13_redlines.py",
    "paper_pipeline_parts/p14_tracking.py",
    "paper_pipeline_parts/p15_pdf.py",
    "paper_pipeline_parts/p16_retry.py",
    "paper_pipeline_parts/p17_cli.py",
    "paper_pipeline_parts/p18_helpers.py",
    "paper_pipeline_parts/p19_profiles.py",
    "paper_pipeline_parts/p20_judge_conflicts.py",
    "paper_pipeline_parts/p21_removal_accounting.py",
    "paper_pipeline_parts/p22_resume_continuation.py",
    "paper_pipeline_parts/p23_postchecks_mcp.py",
    "paper_pipeline_parts/p24_deliverable_audits.py",
    "paper_pipeline_parts/p25_write_quality.py",
    "paper_pipeline_parts/p26_recovery.py",
    # The late-bound self-check implementation and PKG-1 scanner (the
    # source-layout split): p07 and p12 call into it at runtime.
    "paper_pipeline_parts/p27_late_checks.py",
    # The manual-override file reader (and the final-clean/readiness helpers
    # split out of p04/p12 to keep every part under 10,000 lines).
    "paper_pipeline_parts/p28_guideline.py",
    # Overflow helpers split out of p04/p06/p12 to keep every ordered part
    # under the 10,000-line limit; loaded last so the earlier parts can still
    # define their own behaviour and call these at run time.
    "paper_pipeline_parts/p29_overflow_helpers.py",
    # The DECLARED document-role map: which file is the main manuscript, the
    # cover letter, the supplement and which are attachments. Split out of
    # p04/p05 (which sit at the 10,000-line ceiling) and loaded last so
    # `is_non_manuscript_rel` resolves `declared_document_role` at call time.
    "paper_pipeline_parts/p30_document_roles.py",
    # Champion audit -> bounded repair -> pre/post judge, loaded last so it can
    # register its new run kinds against the existing dispatch tables.
    "paper_pipeline_parts/p31_champion_audit.py",
    "paper_pipeline_parts/p32_extension_helpers.py",
    # The FORMATTER's ordered parts are a separate tree with the same
    # all-or-nothing requirement: `paper_docx_format.py` executes whatever
    # `p[0-9][0-9]_*.py` it finds and has no completeness check of its own, so a
    # root missing one passed this preflight and died later with a `NameError`
    # (`paper_docx_format.py --help` -> `name 'main' is not defined`) (F89).
    # `PIPELINE_ASSET_DIRS` carries the directory; every file below is checked
    # beside the loader by `_missing_bundle_assets`.
    "paper_docx_format_parts/p00_core.py",
    "paper_docx_format_parts/p01_text_rules.py",
    "paper_docx_format_parts/p02_layout_edit.py",
    "paper_docx_format_parts/p03_report_cli.py",
    "paper_docx_format_parts/ooxml_prefix.py",
    "paper_docx_format_parts/pdf_scan_rules.py",
)
PIPELINE_REQUIRED_ASSET_FILES = (
    # The adapters import these three unconditionally at module load; omitting
    # them let a trimmed bundle pass the freeze preflight and die later with
    # ModuleNotFoundError (F02).
    "agent-common/agent_common/__init__.py",
    "agent-common/agent_common/agent_cli.py",
    "agent-common/agent_common/chat.py",
    "agent-common/agent_common/model_runtime.py",
    "agent-common/agent_common/llm_retry.py",
    "agent-common/agent_common/llm_policy.json",
    "agent-common/agent_common/model_catalog.json",
    "agent-common/agent_common/dsh_events.py",
    "agent-common/agent_common/recovery.py",
    # 0.9.4-0.9.6 split these out of model_runtime; model_runtime imports all
    # five at module load, so a bundle trimmed to the older list passed this
    # preflight and then died with ModuleNotFoundError -- the failure this list
    # exists to prevent (F02, R03).
    "agent-common/agent_common/errors.py",
    "agent-common/agent_common/endpoint.py",
    "agent-common/agent_common/catalog.py",
    "agent-common/agent_common/redaction.py",
    "agent-common/agent_common/credential_names.json",
    # The agent-session and bounded-tool waits import this from p08/p18.
    "agent-common/agent_common/pausetime.py",
    "paper_pipeline_parts/ranking.py",
    "paper_pipeline_parts/decision_report.py",
    # p02 loads this shared bookkeeping-name module unconditionally at import;
    # unlike the pNN parts it does not match `_load_parts`'s glob, so an
    # unregistered copy passed this preflight and died later with
    # FileNotFoundError instead of the named refusal (R03).
    "paper_pipeline_parts/bookkeeping_names.py",
    MANUSCRIPT_WORDS_FILE,
    # The stage prompts tell every session to READ these skill documents and to
    # RUN the listed scripts. `copy_asset_dirs` silently skips a missing source
    # directory, so without these entries a trimmed checkout passed the
    # incomplete-bundle preflight and produced dangling prompt paths (F073,
    # AGENTS Rule 11).
    "paper-skills/paper-review/SKILL.md",
    "paper-skills/paper-review/references/sweeps.md",
    "paper-skills/paper-review/references/discovery.md",
    "paper-skills/paper-review/scripts/convert_corpus.py",
    "paper-skills/paper-review/scripts/enumerate_conventions.py",
    "paper-skills/paper-review/scripts/count_words.py",
    # The prompts tell the review session to RUN these five extractors and to
    # carry their shared companion; a trimmed checkout passed the bundle
    # preflight and then pointed at missing scripts (F070).
    "paper-skills/paper-review/scripts/extract_acronyms.py",
    "paper-skills/paper-review/scripts/extract_citations.py",
    "paper-skills/paper-review/scripts/extract_numbers.py",
    "paper-skills/paper-review/scripts/extract_occurrences.py",
    "paper-skills/paper-review/scripts/evidence_names.py",
    "paper-skills/paper-revise/SKILL.md",
    "paper-skills/paper-revise/references/ledger.md",
    "paper-skills/paper-revise/references/edit_rules.md",
    "paper-skills/paper-revise/scripts/revision_token.py",
)
# venue_profiles/ is a RUNTIME asset too (load_precedence reads the root's copy
# before the maintained one), but a trimmed checkout may legitimately omit it
# (the config snapshot is then authoritative). It is frozen and manifested when
# present -- recorded as None when absent -- exactly like the skills pack, so a
# root cannot silently diverge from the profiles its record claims.
PIPELINE_VENUE_ASSET_DIRS = ("venue_profiles",)
# Skills are read from beside the running driver too (adopt-sweep's default
# sweeps.md and the guided-review/revise prompt assets), so a root freezes them; a
# trimmed checkout may omit the prompt assets but needs the shared word rules.
PIPELINE_SKILL_ASSET_DIRS = ("paper-skills",)
# Development material that lives in the maintained skills checkout but is NOT
# a runtime asset. `README.md`/`CHANGELOG.md` describe the seeded-defect
# benchmark and `tests/` carries its probes; freezing them into the root put
# them in the agent's read-only /skills mount and disclosed the evaluation
# (F02). The review/revise skill files, references, scripts and prompts still
# ship.
PIPELINE_SKILL_DEV_NAMES = ("README.md", "CHANGELOG.md", "tests")
# The stage prompt's SELF-CHECK pre-flight runs the driver itself.  A jailed
# harness can hide both the run root and the origin snapshot, so every stage
# sandbox carries its own copy of the frozen driver and its ordered parts, at
# this sandbox-relative path (the prompt names it).  The copy is staged from
# the RUNNING root's frozen bundle (rule 11), never from a maintained checkout.
SELFCHECK_TOOL_DIR = "selfcheck"
SELFCHECK_DRIVER = "paper_refine_pipeline.py"
SELFCHECK_DRIVER_REL = f"{SELFCHECK_TOOL_DIR}/{SELFCHECK_DRIVER}"
# The eval harness mounts the same frozen bundle read-only at this neutral path
# after its results-tree mask (the /skills pattern); the prompt names it as the
# last fallback for a sandbox materialized before the staged copy existed.
HARNESS_PIPELINE_MOUNT = "/paper-pipeline"

# The Zotero tooling policy carried in pipeline_config.json (`setup --zotero`).
# The stage prompts try the `zot` CLI first, then the Zotero MCP service, and
# use the Zotero skill only as the FALLBACK when both are unavailable:
#   off   -- no Zotero tooling (`zot` CLI, MCP service or skill); live fields stay on
#            the skills' manual route
#   read  -- read-only reference resolution/verification, no field edits
#   edit  -- + add/remove/relink citations in the revision/integration copies
#   apply -- + ONE guarded field update of ONE existing library item per change
# DEFAULT_ZOTERO_MODE is deliberately `edit`: the manuscript copies may be
# revised (the point of the pipeline), while the operator's remote library stays
# read-only unless `apply` was chosen explicitly at setup.
ZOTERO_MODES = ("off", "read", "edit", "apply")
DEFAULT_ZOTERO_MODE = "edit"

# `setup --integrators`: a per-round 32-BIT bitmask that selects which agents of
# the round run an INTEGRATION session. Bit (k-1) belongs to the k-th member of
# the round's pool [a1, wstruct1..wstructM/wsent1..wsentM, a2..a{1+N}]: with the bit set, that member's
# integration arm i<k> runs ("this agent integrates what the other members do
# better"); with the bit clear, the arm is not planned at all, so the round pays
# no session for it and, because the arm never exists, it cannot enter the field
# the judges score or the ranking that crowns the round's champion. The default
# 0xFFFFFFFF means "every applicable agent runs its integration" (bits beyond
# the pool size are ignored, so the default keeps selecting the whole pool
# whatever M and N are). Bit 0x0 is legal and means "no integration at all".
INTEGRATOR_ALL = 0xFFFFFFFF
INTEGRATOR_BITS = 32

# The venue/journal default (see the VENUES AND JOURNALS section). `setup`
# records both in pipeline_config.json; a root created before this feature
# carries neither key and keeps behaving exactly as it did, because the default
# venue is the requirement set this pipeline was originally written for.
DEFAULT_VENUE = "nature-biotechnology"

DEFAULTS = {
    "root": "./paper_rounds",
    "rounds": 3,            # fixed-length pipeline; the round-R champion wins
    "judges": [2],          # independent judge sessions per version, per round list
    "jobs": 255,            # concurrent agent sessions
    # The per-session model-turn cap. A long-horizon stage legitimately runs
    # hundreds of turns (a thesis revision can need thousands), but an
    # unbounded loop must still stop; the eval harness used 1000, which is too
    # tight for the long-document stages. 0 disables the cap.
    "max_turns": 3000,
    "venue": DEFAULT_VENUE, # the submission-requirement set the stages enforce
    "journal": "",          # the target journal (free text; "" = profile default)
    "zotero": DEFAULT_ZOTERO_MODE,   # Zotero tooling policy: off|read|edit|apply
    # The default three-round SCHEDULE (2026-10-06): round 1 stages the two
    # from-scratch rewrites; rounds 2 and 3 have none (M = 0). Rounds 1-2 run the
    # FULL review and every pool member's integration arm; round 3 is the final
    # REVIEW-AUDIT-REVISE round: full review scope, no rewrite and NO integration
    # arm (integrators mask 0), so the panel judges the incumbents plus the
    # revised candidate without a submission-version merge pass.
    "rewrites": [2, 0, 0],  # M per round: total rewritten candidates (list or one int)
    # The legacy `--rewrites M` splits as small=floor(M/2) (sentence-level) and
    # large=ceil(M/2) (structural), preserving the pre-split odd/even arm order.
    # A new setup writes both keys; `--small-rewrites`/`--large-rewrites` set them
    # independently. `rewrites` remains the authoritative legacy total when it is
    # present: a split is used only when it sums to that total; an inconsistent
    # split falls back to this legacy arrangement.
    "small_rewrites": [1, 0, 0],
    "large_rewrites": [1, 0, 0],
    "revises": [1, 1, 1],   # N per round: reviewed-and-then-revised candidates
    "review_scope": ["full", "full", "full"],  # per-round review scope
    # Bitmask per round: which pool members integrate. Rounds 1-2 integrate the
    # whole pool; round 3 stages no integration run at all.
    "integrators": [INTEGRATOR_ALL, INTEGRATOR_ALL, 0],
    "timeout": 6 * 3600,    # per-run timeout (manual mode: none)
    "retries": 2,           # automatic retries per CONTENT-failed run (2 = three attempts)
    # Harness/LLM-endpoint failures never reached a model turn, so they get a
    # larger default budget; an explicit non-default --retries overrides both.
    "harness_retries": 6,   # automatic retries per harness/transport failure
    "retry_backoff": 30,    # base seconds for the exponential retry backoff (0 = no wait)
    "retry_backoff_max": 600,   # cap on a single backoff wait
    # Legacy --agent default for the non-run commands that still expose the old
    # name (conform, adopt-sweep, add-venue, build-venue-templates) and for the
    # write-quality audits they launch.  It used to be `codex`, which left those
    # auxiliary sessions as the only ones running a different harness from the
    # run's own; `run`/`run-decide` default to dsh + deepseek-flash, so they do
    # too (the dsh headless profile selects the DeepSeek model).
    "agent": "dsh",
    "agent_harness": "dsh",
    "agent_model": "deepseek-flash",
    "poll": 10,             # manual-mode completion poll interval
}

# The BUILT-IN round schedule `--round-indices` selects from: one entry per
# round of the default plan, carrying that round's rewrites / revises /
# review scope / integration mask. The pipeline's internal rounds stay 1..K;
# `--round-indices 2 3` makes pipeline round 1 adopt schedule entry 2 and
# pipeline round 2 adopt entry 3 (so a run can start at a later revision round).
# THE EXECUTION PROFILE (see p19_profiles.py). `high` is the pipeline as it has
# always been: every rule inlined in every session. `medium` keeps every rule but
# pages the elaborative ones out of the prompts into
# `INSTRUCTIONS/PROFILE_RULES.md`, to bound the per-call instruction payload; it
# is a payload choice, not a claim about the model (AGENTS.md rule 12).
# The constants live here because the CLI (p17) resolves its defaults at load
# time, before the profile module's own part is executed.
EXECUTION_PROFILES = ("high", "medium")
EXECUTION_PROFILE_DEFAULT = "high"
#: The GUIDED review is the round's general checklist pass (M1-M36/J1-J5). It is
#: the counterpart of the COLD-START REVIEW (`--cold-start-review`), and `--no-guided-review`
#: runs the cold-start review alone, recording the guided classes as a named gap.
GUIDED_REVIEW_MODES = ("on", "off")
GUIDED_REVIEW_DEFAULT = "on"

ROUND_SCHEDULE_LEN = max(len(DEFAULTS[k]) for k in
                         ("rewrites", "revises", "review_scope", "integrators"))


def _schedule_entry(i: int) -> dict:
    """Schedule entry `i` (1-based); a short default list extends by its last value."""
    def val(key):
        seq = DEFAULTS[key]
        return seq[min(i - 1, len(seq) - 1)]
    return {"rewrites": int(val("rewrites")), "revises": int(val("revises")),
            "review_scope": str(val("review_scope")), "integrators": int(val("integrators"))}


ROUND_SCHEDULE = tuple(_schedule_entry(i) for i in range(1, ROUND_SCHEDULE_LEN + 1))


# Consumed by p04's `_iter_tree_files` (defined before p01 assigns PRISTINE_DIR;
# the name is looked up when the walker RUNS, after every part is loaded).
def _enclosing_run_root(path: Path):
    """The nearest ancestor of `path` that is a pipeline RUN ROOT, or None.

    A run root holds its registry (`state.json`, or `pipeline_config.json` on a
    pre-state root) beside the canonical `non-revised/<area>` evidence store.
    Sandboxes and corpora live under `<root>/runs/...`, so walking up from the
    tree being read finds the root that OWNS the copy. This is what lets a
    walker prove an evidence link is canonical even when the caller did not
    pass `owner_root`; a tree under no run root returns None and keeps the
    documented target-shape fallback.
    """
    try:
        cur = Path(path).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if cur.is_file():
        cur = cur.parent
    for anc in (cur, *cur.parents):
        if ((anc / "state.json").is_file() or (anc / "pipeline_config.json").is_file()) \
                and any((anc / name).is_dir() for name in PRISTINE_RESOLVE_DIRNAMES):
            return anc
    return None


def author_tokens_at(path) -> list:
    """The `--tolerate-author-tokens` recorded for the run root enclosing `path`.

    An empty list is the default: the mode is OFF (author-only items are author
    work and the stage refuses). Read from the root's `pipeline_config.json`,
    never from an agent-writable sandbox. A root written by the earlier
    single-string form (`author_placeholder`) still reads.
    """
    try:
        root = _enclosing_run_root(Path(path))
    except Exception:                                                 # noqa: BLE001
        root = None
    if root is None:
        return []
    try:
        data = read_json(Path(root) / "pipeline_config.json", revive=False, lenient=True)
    except Exception:                                                 # noqa: BLE001
        return []
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("author_tokens"), list):
        return normalize_author_tokens(data["author_tokens"])
    return normalize_author_tokens(data.get("author_placeholder"))
