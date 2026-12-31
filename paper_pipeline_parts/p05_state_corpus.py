# -*- coding: utf-8 -*-
# Part 05/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# =====================================================================
# RUN-ID / VERSION-ID HELPERS
# =====================================================================

def rid_a1(r: int) -> str:
    return f"r{r}_a1"

def rid_rewrite(r: int, vid: str) -> str:
    return f"r{r}_{vid}"

def rid_guided_review(r: int) -> str:
    """The round's SINGLE review run (its findings feed every revise session)."""
    return f"r{r}_guided_review"


def rid_guided_review_b(r: int) -> str:
    """The SECOND review run when `--review-split` is on (part B)."""
    return f"r{r}_guided_review_b"


def rid_feedback(r: int) -> str:
    """The round's JOURNAL-FEEDBACK enumeration run (modes 1-2: transfer/resubmit).

    It turns the editors'/reviewers' decision letter into the concern ledger the
    round's review reconciles and the revise/rewrite sessions answer.
    """
    return f"r{r}_feedback"


def rid_concerns(r: int) -> str:
    """The concern-scoped reconciliation run (modes 3-4: major/minor).

    It REPLACES the round's review: it enumerates the concerns and writes the
    finding list the single revision session consumes, so the general
    review-audit-revise workflow never runs in a major/minor revision.
    """
    return f"r{r}_concerns"


def rid_response(r: int) -> str:
    """The FINAL response-to-reviewers run (modes 2-4; option 1 writes no letter)."""
    return f"r{r}_response"


def rid_response_draft(r: int) -> str:
    """The point-by-point response PLAN, written BEFORE the manuscript revision.

    It fixes the authors' intended answer and the reviewer's verbatim quotation
    first; the reviser implements it, and `r<r>_response` later reconciles the
    same letter with the final package (actual changes/status).
    """
    return f"r{r}_response_draft"


def rid_concern_audit(r: int) -> str:
    """The independent audit of the generated concern ledger.

    It disposes every concern (confirmed / defective / dropped) against the
    human feedback and writes only `concern_audit/`; it generates no concern.
    """
    return f"r{r}_concern_audit"


def rid_concern_repair(r: int) -> str:
    """The repair of the generated concern ledger (one pass).

    It consumes `r<r>_concern_audit`, re-validates every row, corrects/removes
    only confirmed defects, regenerates the JF finding list, and writes the
    repaired ledger the revision and response sessions consume.
    """
    return f"r{r}_concern_repair"


def rid_response_audit(r: int) -> str:
    """The independent audit of the response-to-reviewers deliverable."""
    return f"r{r}_response_audit"


def rid_response_repair(r: int) -> str:
    """The one-pass repair of the response letter + response map."""
    return f"r{r}_response_repair"


def rid_audit_legacy(r: int) -> str:
    """The original pre-rename review-audit run id (kept for old roots)."""
    return f"r{r}_audit"


def rid_review_audit_legacy(r: int) -> str:
    """The intermediate review_audit spelling kept for roots on disk."""
    return f"r{r}_review_audit"


def review_audit_run(ctx, r: int) -> dict:
    """The review-finding-filtering run record, preferring the canonical id."""
    for rid in (rid_audit(r), rid_review_audit_legacy(r), rid_audit_legacy(r)):
        rec = ctx.run(rid)
        if rec is not None:
            return rec
    return {}


def rid_audit(r: int) -> str:
    """The round's review-finding-filtering run, when enabled.

    It is an independent session that never edits the corpus: it disposes the
    frozen review's findings (confirm / drop-with-evidence), attacks the
    reviewer's boilerplate "OK" closures without inventing defects, and hands
    the filtered list to the revisers. It is a finding filter, not an audit of
    the champion or revision.
    """
    return f"r{r}_review_finding_filtering"


def rid_cold_start_review(r: int) -> str:
    """The round's COLD-START REVIEW run (an INDEPENDENT discovery session).

    One extra session per round, launched IN PARALLEL with the review and
    feeding the same frozen finding list (its findings carry the reserved
    `X-9xx` ids). It is GENERIC: it never runs the checklist and is not
    restricted to any defect class -- it hunts whatever it can find in the
    corpus with a cold context, and wherever a defect can be shown by a
    computation it writes a small re-runnable script and declares the value it
    prints. The orchestrator re-runs every declared verifier at postcheck time:
    a computation that does not reproduce is a correctness blocker (the attempt
    fails); findings without a verifier are evidence rows like any other
    finding.
    """
    return f"r{r}_cold_start_review"


REVIEW_SPLIT_MODES = ("off", "phases", "aspects")
# The review's per-round SCOPE. "full" runs the whole frozen sweep set; the
# "formatting-writing" scope is the final polish pass: only the surface checks
# (acronyms, display items, hygiene, cross-references, terminology, naming,
# reference/SI/affiliation formatting, anomaly tokens, lengths, OOXML formatting,
# term families, house style) and the prose/architecture passes (J3/J5) run --
# every content/scientific check is recorded as out of scope for the round.
REVIEW_SCOPE_VALUES = ("full", "formatting-writing")
FORMATTING_WRITING_CHECKS = ("M1", "M3", "M6", "M7", "M8", "M9", "M10", "M11", "M12", "M17",
                             "M18", "M19", "M20", "M24", "M26", "J3", "J5")

REVIEW_SPLIT_SCOPES = {
    "phases": ("A: the MECHANICAL sweeps M1-M17 plus the pipeline-mandated M18/M19/M20 and the "
               "adopted M21-M36 (rewrite-parity, the source-hierarchy reconciliation, the "
               "evidence-integrity sweeps and the Zotero live-field parity included; "
               "enumerate, artifact, audit)",
               "B: the JUDGMENT passes J1-J5 and the discovery round D0-D5"),
    "aspects": ("A: the CONTENT/scientific checks -- M1-M8, M13-M16 and J1-J3",
                "B: the PACKAGING/compliance checks -- M9-M12, M17-M20, M21-M36, J4, J5 and the "
                "discovery round D0-D5"),
}


def review_split_of(ctx: Ctx) -> str:
    """The configured review split ('off' | 'phases' | 'aspects')."""
    raw = str((getattr(ctx, "cfg", None) or {}).get("review_split") or "off").strip().lower()
    if raw not in REVIEW_SPLIT_MODES:
        die(f"pipeline_config.json records review_split {raw!r}, which is not one of "
            f"{', '.join(REVIEW_SPLIT_MODES)}.")
    return raw


def review_split_for_round(ctx: Ctx, r: int) -> str:
    """The split MODE a round's review actually uses ('off' = one session).

    `--review-split` is planned only for a FULL-scope round: a formatting-
    writing round is ONE review pass, so `round_run_plan` plans no session B and
    the prompt carries no SPLIT REVIEW block. The prompt materializer and the
    postcheck must derive this from ONE predicate: before this helper the prompt
    applied the scope test but `postcheck_review` re-derived the split from the
    config alone, so the same session could pass one gate and fail the other
    (F01).
    """
    if review_split_of(ctx) == "off":
        return "off"
    return review_split_of(ctx) if round_review_scope(ctx, int(r)) == "full" else "off"


# --- the COLD-START REVIEW stage (`setup --cold-start-review`, default on) -------------
# A second, INDEPENDENT discovery channel -- generic by design. It is a
# cold-context session that is given the corpus (the submission documents AND
# the evidence areas, `raw-data/` and `code/` included) and NOTHING else: never
# the review, never a finding list, never a sweep artifact. It exists because
# one review pass is a sample of the defect space: a whole class of defects has
# survived every layer in real runs (a comparative claim the paper's own table
# contradicted in sign; a stale sidecar string; degenerate intervals shipped in
# a source table), and the discovery round's own probes had read the very table
# and reported "no anomalies". Its value is a second, unanchored read -- plus
# the pipeline's one hard lever: wherever a defect can be SHOWN BY A
# COMPUTATION, the finding declares a small re-runnable script and the value it
# prints, and the orchestrator re-runs it. A computation that does not
# reproduce is a hard failure; the findings (any class, category 0-5,
# Critical..Minor) become `X-9xx` rows of the same standing as the discovery
# round's `X-*` findings: the reviser must resolve them, the auditor may only
# drop them with evidence, the integrator must reconcile them, and the JUDGE
# panel stays blind to the list (it re-derives its own generic pass).
#
# The mode is recorded at setup (`cold_start_review`: "on"/"off"). A root that
# carries no such key -- everything created before this feature -- plans no
# probe run; `set-cold-start-review on` opts it in. `--only` can, of course, select
# or skip the session for one invocation, but the recorded policy is the off
# switch.
COLD_START_REVIEW_MODES = ("on", "off")
COLD_START_REVIEW_DEFAULT = "on"
COLD_START_DIR = "cold_start_review"
COLD_START_FINDINGS_REL = f"{COLD_START_DIR}/findings_cold_start_review.json"
COLD_START_FINDINGS_MD_REL = f"{COLD_START_DIR}/findings_cold_start_review.md"
COLD_START_COVERAGE_REL = f"{COLD_START_DIR}/coverage.md"
COLD_START_REPRO_REL = f"{COLD_START_DIR}/REPRODUCTION.md"
COLD_START_SURFACES_REL = f"{COLD_START_DIR}/CLAIM_SURFACES.md"
COLD_START_PRODUCERS_REL = f"{COLD_START_DIR}/PRODUCERS.md"
# The legacy third CANDIDATE list (2026-10-16), no longer seeded: what THIS submission promises,
# and whether each promise resolves. The two audits of the 2026-10-15b packages
# both found "the supplement the documents cite is not in the declared submitted
# set" and "the main text requires sections the manuscript does not carry" --
# structural-completeness defects, which a surface enumeration does not reach
# because nothing on the page is WRONG. The ledger turns that direction into a
# disposal task: every obligation is a row, and a row with no disposition is a
# hole in `coverage.md`.
COLD_START_OBLIGATIONS_REL = f"{COLD_START_DIR}/OBLIGATIONS.md"
COLD_START_SCRIPT_PREFIX = f"{COLD_START_DIR}/scripts/"
# The reserved finding-id block: probe findings are X-9xx, so a collision with the
# discovery round's own sequential X-0xx ids is impossible by construction (and
# the merge still remaps defensively if a session ignores the block).
# The block has TWO widths so the 100th independently evidenced finding still
# has a documented, lossless id: X-901..X-999 first, then the four-digit
# X-9001..X-9999 block (which can never collide with the discovery round's
# X-001.. ids). The old three-digit regex made the 100th finding an exhausted
# block and aborted a review that had done nothing wrong (PR151-078).
COLD_START_ID_RE = re.compile(
    r"^X-(?:9(?:0[1-9]|[1-9]\d)|9(?:0(?:0[1-9]|[1-9]\d)|[1-9]\d{2}))$")
# 901..999 then 9001..9999: X-900 and X-9000 are OUTSIDE both documented
# blocks and used to match the old `9\d{2}|9\d{3}` pattern.
COLD_START_FINDING_ID_BASE = 900
COLD_START_ID_WIDE_BASE = 9000
COLD_START_ID_MAX = 9999
# Every DECLARED verifier is re-run at postcheck time. The timeout is per
# script; the scripts are the session's own, offline and deterministic by
# contract. The count and the aggregate wall-clock are ALSO bounded: one probe
# could declare 99 verifiers (the reserved X-901..X-999 block) and make postcheck
# run for hours (the 2026-10-28 audit's F56).
COLD_START_REPRO_TIMEOUT = 120
COLD_START_REPRO_MAX_VERIFIERS = 50
COLD_START_REPRO_TOTAL_BUDGET = 600


def cold_start_review_of(ctx) -> str:
    """Is the round's cold-start-review stage part of the plan?

    The recorded policy wins; a root without the key (created before the
    feature) plans no cold-start session. An unknown value falls back to "off"
    rather than to the more expensive mode.
    """
    raw = str((getattr(ctx, "cfg", None) or {}).get("cold_start_review")
              or "").strip().lower()
    return raw if raw in COLD_START_REVIEW_MODES else "off"


def rid_revise(r: int, vid: str) -> str:
    return f"r{r}_{vid}_revise"


def rid_revision_audit(r: int, j: int) -> str:
    """The linear chain's audit run for revise arm a{j+1}."""
    return f"r{r}_{revise_vid(j)}_audit"


def rid_revision_repair(r: int, j: int) -> str:
    """The linear chain's repair run; it produces the repaired candidate."""
    return f"r{r}_{repaired_vid(j)}_repair"


def rid_repair_verify(r: int, j: int) -> str:
    """The linear chain's independent verification run for the repaired candidate."""
    return f"r{r}_{repaired_vid(j)}_verify"


def rid_integrate(r: int, k: int) -> str:
    return f"r{r}_{integrate_vid(k)}"


def rid_judge(r: int, vid: str, j: int) -> str:
    """A judge run id that carries NO round, arm or ordering information.

    The judge sees this id and its sandbox path (its cwd), so both must be
    opaque: `vid` is already the salted per-session token, and the round is
    deliberately absent. The round lives on the run RECORD (rec["round"]), which
    the judge never sees. `r` stays in the signature because callers pass it and
    the token's derivation is round-scoped.
    """
    return f"judge_{vid}_j{j}"


def pin_id_for(r: int, champ_id: str) -> str:
    return f"r{r}_{champ_id}"


def rid_for_fresh(r: int, vid: str) -> str:
    """The run that produces round-local version `vid`.

    Covers a1, the level-named rewrite ids, a>=2/a>=2r, i*, cr, and the
    pre-repair snapshot version ids used by the separate audit pair panels.
    """
    if vid == A1_ID:
        return rid_a1(r)
    if vid == CHAMPION_REPAIRED_ID:
        return rid_champion_repair(r)
    if is_audit_prerepair_vid(vid):
        return f"r{r}_{vid}"
    _rep = REPAIRED_VID_RE.match(str(vid))
    if _rep:
        return rid_revision_repair(r, int(_rep.group(1)) - 1)
    m = FRESH_VID_RE.match(str(vid))
    if not m:
        raise KeyError(f"{vid!r} is not a round-local version id")
    if m.group(1):
        return rid_rewrite(r, vid)
    if m.group(2):
        return rid_revise(r, vid)
    return rid_integrate(r, m.group(3))


class DepsNotMet(RuntimeError):
    """A sandbox cannot be (re)materialized because an upstream run is not done."""


def upstream_deps(rec: dict, ctx=None) -> list:
    """Run ids that must be 'done' before this sandbox can be (re)materialized.

    `ctx` is optional only because the dependency split is also exercised as a
    pure function in the tests; the retry/rebuild path always passes it, and
    the journal-modes branch needs it to see the configured revision mode.
    """
    kind, r = rec.get("kind"), int(rec.get("round") or 0)
    if kind == "rewrite":
        # In a real submission-attempt mode the materializer also copies the
        # concern ledger (`_journal_concern_source` -> `_require_done`), so the
        # feedback run is a dependency even though the base is the only
        # corpus input. Omitting it let `retry` reach that RuntimeError as an
        # unhandled traceback instead of deferring the run as stale.
        deps = [rid_a1(r)]
        if ctx is not None and journal_has_feedback(ctx) and not journal_is_scoped(ctx):
            # The materializer stages `concerns/` from the feedback run for ANY
            # unscoped journal mode (`llm` included), so the dependency must
            # follow the same predicate: a retry used to bypass unmet_deps and
            # raise inside materialize_rewrite instead of deferring.
            deps.append(rid_feedback(r))
        return deps
    if kind == "guided_review":
        deps = [rid_a1(r)]
        if rec.get("id") == rid_guided_review_b(r):
            # Part B's sandbox is cold (no copy of A's review), but the code-side
            # merge in B's postcheck reads A's finished findings.json; an A retry
            # must therefore still defer B, and B is rebuilt from the corpus only.
            deps.append(rid_guided_review(r))
        # `materialize_review` now stages the concern ledger for EVERY feedback
        # mode that is not scoped -- transfer/resubmit AND `llm` -- because the
        # llm review reconciles that ledger too. List it here as well, or a
        # retry with a pending feedback run bypasses the unmet-deps gate and
        # dies inside the materializer instead of deferring cleanly.
        if ctx is not None and journal_has_feedback(ctx) and not journal_is_scoped(ctx):
            deps.append(rid_feedback(r))
        return deps
    if kind == "cold_start_review":
        # The cold-start review is materialized from the round base, like every other
        # base-consuming kind. Without this branch `upstream_deps` returned []
        # for a probe, `unmet_deps` was empty, and a `retry`/`--only` on a probe
        # whose base was still pending bypassed the DepsNotMet defer path and
        # died inside materialize_cold_start_review's RuntimeError instead.
        return [rid_a1(r)]
    if is_review_audit_kind(kind):
        return [rec.get("upstream_run_id") or rid_guided_review(r)]
    if kind == "revise":
        # With the auditor enabled the reviser consumes the AUDITED list, so the
        # audit run (not the bare review) is the dependency that must be done.
        # A scoped (major/minor) revision consumes the CONCERNS run instead of a
        # general review; the materializer records which run that is, so the
        # retry/rebuild path never blocks on a run this root does not have.
        deps = [rid_a1(r), rec.get("upstream_run_id") or rid_guided_review(r)]
        if ctx is not None and journal_has_feedback(ctx) and journal_needs_response(ctx):
            # The reviser (scoped or resubmit) implements the point-by-point
            # response plan written before it.
            deps.append(rid_response_draft(r))
        # `register()` initializes inputs_manifest to None; `.get(k, {})` does
        # not cover an existing None, and the AttributeError used to break
        # retry/rebuild for a registered-but-unmaterialized revise run. A
        # damaged non-object value is treated the same way (the loader reports
        # it by name; a pure call must not crash) (F095).
        _im = rec.get("inputs_manifest")
        if isinstance(_im, dict) and _im.get("audit") is not None:
            deps.append(rid_audit(r))
        return deps
    if kind in ("feedback", "concerns"):
        return [rid_a1(r)]
    if kind == "concern_audit":
        return [rid_concerns(r)]
    if kind == "concern_repair":
        # The repair applies the audit's plan to the generated ledger.
        return [rid_concerns(r), rid_concern_audit(r)]
    if kind == "response":
        # The response letter consumes BOTH the concern ledger and the final
        # package: the ledger run is upstream_run_id, the scoped revision run is
        # package_run_id (a pin needs no dependency).
        deps = []
        if rec.get("upstream_run_id"):
            deps.append(rec["upstream_run_id"])
        if rec.get("package_run_id"):
            deps.append(rec["package_run_id"])
        if rec.get("draft_run_id"):
            deps.append(rec["draft_run_id"])
        return deps
    if kind == "response_draft":
        # The plan consumes the concern ledger of THIS mode: the repaired one
        # in major/minor, the FEEDBACK one in resubmit.
        if ctx is None:
            return [rid_concerns(r)]
        return [_concern_source_rid(ctx, r)]
    if kind == "response_audit":
        return [rid_response(r)]
    if kind == "response_repair":
        return [rid_response(r), rid_response_audit(r)]
    if kind == "integrate":
        # every pool member is a donor, so EVERY pool run must be done first
        pool = list(rec.get("pool_ids") or [])
        if not pool and rec.get("self_id"):
            pool = [rec["self_id"]]
        return [rid_for_fresh(r, v) for v in pool if is_fresh_vid(v)]
    if kind in ("revision_audit", "revision_repair", "repair_verify"):
        # The linear chain consumes its PREDECESSOR's package
        # (`_chain_sandbox` calls `_require_done`). Returning [] made
        # `unmet_deps` empty, so a retry/rebuild renamed the live sandbox to
        # `*_tryN_failed/` BEFORE the dependency gate could refuse it.
        if rec.get("upstream_run_id"):
            return [rec["upstream_run_id"]]
        r = int(rec.get("round") or 0)
        j = _chain_index(rec)
        if is_revision_audit_kind(kind):
            return [rid_for_fresh(r, revise_vid(j))]
        if kind == "revision_repair":
            return [rid_revision_audit(r, j)]
        return [rid_revision_repair(r, j)]
    if kind in ("judge", "post_repair_judge"):
        ids = [rec.get("target_id")] + list(rec.get("field_ids") or [])
        if ctx is not None:
            # `materialize_judges` requires EVERY round arm to be done (it
            # deduplicates content-identical arms only AFTER building the
            # field), so a deduplicated arm is absent from field_ids while
            # still required. Listing only target+field_ids let `unmet_deps`
            # pass and the rebuild die in the materializer's RuntimeError
            # instead of deferring the run.
            ids += list(round_produced_ids(ctx, r))
        return [rid_for_fresh(r, v) for v in dict.fromkeys(ids) if is_fresh_vid(v)]
    return []


def unmet_deps(ctx: Ctx, rec: dict) -> list:
    out = []
    for rid in upstream_deps(rec, ctx):
        r = ctx.run(rid)
        if r is None or r.get("status") != "done":
            out.append(f"{rid} ({(r or {}).get('status', 'missing')})")
    return out


def find_pin(ctx, pid: str):
    for pin in ctx.state.get("pinned") or []:
        if pin.get("id") == pid:
            return pin
    return None


def _safe_state_segment(value) -> bool:
    """True when `value` is one safe path component from the state registry.

    State records are data, not trusted paths. A pin id or run id of `../../x`
    or `/tmp/x` made `pinned_docs_dir`, `failed_sandbox_dir`, `stash_logs` and
    `prune` read, move or delete outside the pipeline root (the 2026-10-28
    audit's F22/F24).
    """
    text = str(value if value is not None else "")
    if not text or text in (".", ".."):
        return False
    return "/" not in text and "\\" not in text and "\x00" not in text \
        and Path(text).name == text


def pinned_docs_dir(ctx, pin: dict) -> Path:
    pin_id = str((pin or {}).get("id") or "")
    if not _safe_state_segment(pin_id):
        die(f"state.json records an unsafe pin id {pin_id!r}: a pin id must be one path "
            f"component under {ctx.pins_dir}. Refusing to read outside the pipeline root.")
    return ctx.pins_dir / pin_id / "documents"


def winner_dir_of(ctx: Ctx, r: int) -> Path:
    """The round's human-facing winner directory, directly under --root."""
    return ctx.root / WINNER_DIR_FMT.format(r=int(r))


def superseded_dir_of(ctx: Ctx) -> Path:
    """Displaced copies are archived here instead of being deleted (nothing the
    pipeline produced is ever destroyed by a retry or an invalidation)."""
    return ctx.root / SUPERSEDED_DIRNAME


# =====================================================================
# CONTEXT / STATE
# =====================================================================

# --- the registry (state.json): read it with its OWN limits ----------------
# `read_json` applies the AGENT-OUTPUT cap (MAX_JSON_BYTES), which exists so a
# runaway session cannot OOM the machine with a 2 GiB scores.json. Applying that
# cap to `state.json` turned a VALID 78 MiB registry into "state file is corrupt
# or has no run registry" and refused EVERY command on the 2026-09-24 root after
# a 2.5-hour run (both rounds had finished, the champion was pinned and
# published, and only the final decision was left). The file was valid JSON and
# 56 MiB of it was redundant copies of evidence packs that already live on disk:
#   * runs.<judge>.judge_evidence  -> reports/judge_evidence_<run>.json
#   * runs.<id>.evidence_after     -> runs/<id>/CODE_SCANS_after.json
#   * runs.<id>.format_fix         -> runs/<id>/FORMAT_FIX_<id>.json
# `judge_evidence` alone was 41.6 MiB across 45 judge sessions, 33 MiB of that
# the M4 number ledger of the judge's blinded target, replicated once per
# session. Three layers keep the registry small and its failures diagnosable:
#   1. the pipeline's own state is read with its own cap (MAX_STATE_BYTES) and
#      its own message, so "too big" is never reported as "corrupt";
#   2. `compact_state()` replaces that redundant bulk with the counts, the
#      digest and the path of the full file before every save;
#   3. every save keeps the previous registry as `state.json.prev` (a hard link,
#      so it costs no copy), which is the "backup" the error message has always
#      told operators to restore from.
MAX_STATE_BYTES = 256 * 1024 * 1024
# Above this the registry is reported (console + run log) with its biggest
# run-record fields, so a new bulk field cannot grow unnoticed.
STATE_SOFT_BYTES = 16 * 1024 * 1024
STATE_PREV_SUFFIX = ".prev"


def state_prev_path(path: Path) -> Path:
    """The rolling backup of a state file (same directory, same volume)."""
    return path.with_name(path.name + STATE_PREV_SUFFIX)


def load_state_file(path: Path) -> tuple:
    """(state, problem) for the pipeline's OWN registry (problem == "" when fine).

    Never uses the agent-output cap: `state.json` is written by this program.
    The problem string is what the caller prints, so "over the limit", "not
    valid JSON" and "not the expected shape" stay distinguishable.

    `state.json` sits in the operator's root and the stage sandboxes are
    writable, so this reader refuses anything but a regular, single-link file:
    a FIFO/device at the path used to block every command forever (size 0,
    then a blocking open) and a symlink redirected the read outside the root.
    ONE companion link is allowed: the canonical `state.json.prev` sibling with
    the same inode, which is what a save that dies between its link and its
    atomic replace leaves behind (F133).
    """
    try:
        st = path.lstat()
    except OSError as e:                                          # noqa: BLE001
        return None, f"could not be read ({type(e).__name__}: {e})"
    link_ok = True
    if st.st_nlink != 1:
        link_ok = False
        if st.st_nlink == 2 and stat.S_ISREG(st.st_mode):
            # The rolling save links the live registry to its `state.json.prev`
            # backup for the instant between the link and the atomic replace
            # (save_state). A crash/ENOSPC in that window must not turn a valid
            # registry into one every later command refuses: accept exactly that
            # one companion link, and only when it is this path's canonical
            # `.prev` sibling carrying the SAME inode (F133).
            prevp = state_prev_path(path)
            try:
                pst = prevp.lstat()
                link_ok = (not stat.S_ISLNK(pst.st_mode) and stat.S_ISREG(pst.st_mode)
                           and pst.st_ino == st.st_ino and pst.st_dev == st.st_dev)
            except OSError:
                link_ok = False
            if not link_ok:
                # A death between `os.link(state.json, tmp_prev)` and
                # `os.replace(tmp_prev, .prev)` leaves the companion at
                # save_state()'s unique temporary name. It is still exactly one
                # pipeline-generated sibling in the same directory carrying this
                # file's inode.
                tmp_re = re.compile(r"^\." + re.escape(prevp.name)
                                    + r"\.\d+\.[0-9a-f]+\.(?:tmp|repair)$")
                try:
                    for sib in path.parent.iterdir():
                        if sib.name == path.name or not tmp_re.match(sib.name):
                            continue
                        try:
                            sst = sib.lstat()
                        except OSError:
                            continue
                        if (stat.S_ISREG(sst.st_mode) and sst.st_ino == st.st_ino
                                and sst.st_dev == st.st_dev):
                            link_ok = True
                            break
                except OSError:
                    link_ok = False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or not link_ok:
        return None, ("is not a regular file (a symlink, FIFO, device or hard-linked "
                      "registry path is refused; state.json must be single-linked -- or "
                      "linked only to its state.json.prev backup -- and written by this "
                      "pipeline)")
    size = st.st_size
    if size > MAX_STATE_BYTES:
        def _mib(n):
            return (f"{n / (1024 * 1024):.1f} MiB" if n >= 1024 * 1024
                    else f"{n / 1024:.1f} KiB")
        return None, (f"is {_mib(size)}, over this pipeline's {_mib(MAX_STATE_BYTES)} registry "
                      f"limit -- prune the rounds (`prune --yes`) or start a fresh root")
    try:
        # O_NONBLOCK closes the remaining FIFO race (the file could be swapped
        # between lstat and open); O_NOFOLLOW refuses a planted link. The read is
        # capped at MAX_STATE_BYTES+1 so a file that grows after the stat cannot
        # exhaust memory.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        try:
            st2 = os.fstat(fd)
            if not stat.S_ISREG(st2.st_mode):
                return None, ("is not a regular file (a symlink, FIFO or device at the "
                              "registry path is refused)")
            chunks = []
            remaining = MAX_STATE_BYTES + 1
            while remaining > 0:
                chunk = os.read(fd, min(remaining, 1 << 20))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
        finally:
            os.close(fd)
        raw = b"".join(chunks)
        if len(raw) > MAX_STATE_BYTES:
            return None, ("grew past this pipeline's registry size limit while being read")
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:                    # noqa: BLE001
        return None, f"could not be read ({type(e).__name__}: {e})"
    try:
        # state.json is written by write_json_atomic, which serialises the inf/NaN
        # sentinels as strings and NUL-escapes legitimate "Infinity"/"NaN"
        # strings. Reading it with raw json.loads made a save/load cycle lose both
        # (inf became a string, a real string gained a NUL); read_json() is the
        # matching reader and every other pipeline-written JSON already uses it.
        return _json_revive(json.loads(text)), ""
    except (ValueError, RecursionError) as e:                     # noqa: BLE001
        # A deeply nested but valid JSON document raises RecursionError, not
        # ValueError; it must take the documented problem-string path instead of
        # crashing every command with a bare traceback (F066).
        return None, f"is not valid JSON ({e})"


def _evidence_counts(ev: dict) -> dict:
    """The small numeric face of one code-side evidence pack."""
    def n(*path):
        cur = ev
        for key in path:
            if not isinstance(cur, dict):
                return 0
            cur = cur.get(key)
        if isinstance(cur, (list, dict)):
            return len(cur)
        return cur if is_int(cur) else 0
    return {"numbers": n("numbers", "rows"), "format_rows": n("format", "rows"),
            "high_format_rows": n("format", "high"), "captions": n("captions", "captions"),
            "lengths": n("lengths", "rows"), "terms": n("terms", "rows"),
            "outline": n("outline", "rows"), "placeholders": n("placeholders", "count")}


def _evidence_summary(ev: dict, path_rel: str) -> dict:
    return {"compacted": True, "label": ev.get("label"),
            "generated_at": ev.get("generated_at"),
            "corpus_identity": ev.get("corpus_identity"),
            "counts": _evidence_counts(ev), "full": path_rel}


def _format_fix_summary(rep: dict, path_rel: str) -> dict:
    out = {k: v for k, v in rep.items() if k != "documents"}
    out["compacted"] = True
    out["documents"] = len(rep.get("documents") or [])
    out["full"] = path_rel
    return out


def compact_state(st: dict, root: Path = None) -> int:
    """Replace the registry's redundant BULK with summaries; return bytes freed.

    Only write-only fields whose full payload is already on disk are touched, and
    each keeps the values the reports read (counts, corpus digest, the normalizer's
    summary numbers) plus the path of the full file. Nothing a postcheck CONSUMES
    is compacted: `inputs_manifest`, `scores`, `evidence_delta`, `residual`,
    `attempts_log` and every verdict stay exactly as they were.
    """
    freed = 0
    for rid, rec in sorted((st.get("runs") or {}).items()):
        if not isinstance(rec, dict):
            continue
        sb = str(rec.get("sandbox") or f"runs/{rid}")
        # `normalize_formatting_in_dir` names its artifact after the record's own
        # label (`FORMAT_FIX_<label>.json`, p04_utils), so the compaction's
        # `full` pointer must use that name -- the old bare `FORMAT_FIX.json`
        # was written by nobody and left the dropped payload with no home.
        ff_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(rec.get("id") or rid)) or "format"
        for field, path_rel, summarize in (
                ("judge_evidence", f"reports/judge_evidence_{rid}.json", _evidence_summary),
                ("evidence_after", f"{sb}/CODE_SCANS_after.json", _evidence_summary),
                ("format_fix", f"{sb}/FORMAT_FIX_{ff_name}.json", _format_fix_summary)):
            payload = rec.get(field)
            if not isinstance(payload, dict) or payload.get("compacted"):
                continue
            if root is not None:
                # The summary REPLACES the only in-registry copy with a pointer.
                # A crash between assigning the payload and writing its artifact
                # (or a restored state.json whose reports/ was lost) would
                # otherwise destroy the evidence: compact only when the full
                # artifact really exists and is non-empty (F063).
                try:
                    # `path_rel` embeds the record's own sandbox string: an
                    # absolute/`..` value made the probe stat (and the pointer
                    # name) a file outside --root (F147). Compact only a
                    # contained artifact.
                    artifact = contained_under_or_none(root, path_rel)
                    if artifact is None or not artifact.is_file() \
                            or artifact.stat().st_size <= 0:
                        continue
                except OSError:
                    continue
            freed += len(json.dumps(payload, default=str))
            rec[field] = summarize(payload, path_rel)
    return freed


def biggest_run_fields(st: dict, limit: int = 5) -> list:
    """[(bytes, run id, field)] of the biggest run-record fields (for reports)."""
    out = []
    for rid, rec in (st.get("runs") or {}).items():
        if not isinstance(rec, dict):
            continue
        for field, value in rec.items():
            if isinstance(value, (dict, list)) and len(value) > 8:
                out.append((len(json.dumps(value, default=str)), rid, field))
    return sorted(out, reverse=True)[:limit]


# Run-record statuses the driver understands (plus the setup-owned "running"
# intermediate used by template-rewrite/add-venue records).
RUN_STATUSES = ("pending", "done", "failed", "stale", "running", "skipped")
# `skipped` is the terminal state of an OPTIONAL chain step (audit/repair/
# verify) that was not produced: the round still decides on the un-repaired
# arm, and the step's error stays recorded for the author.


class Ctx:
    """Pipeline root + crash-safe state.

    state.json (version 3: the pool/integration round model) holds:
      source_manifest, source, original_digest, config, runs{id: record},
      rounds{r: record}, pinned[{id, round, source_id, digest, ...}], log[].
    """

    def __init__(self, root: Path, strict_venue: bool = False):
        self.root = root
        # The atomic writers refuse a symlinked directory chain below a trusted
        # root (F07/R01); this root is that boundary. Registration is
        # best-effort: a writer called without a Ctx checks the whole chain.
        register_write_anchor(root)
        # `--strict-venue`: refuse to run on a missing/inconsistent
        # venue-journal configuration instead of only reporting it (see load).
        self.strict_venue = bool(strict_venue)
        self.venue_notes: list = []
        self.venue_problems: list = []
        # The pristine copy of `--source`: always `non-revised/`, the only
        # accepted name. The pipeline never moves or renames the directory.
        self.pristine = root / pristine_dirname(root)
        self.runs_dir = root / "runs"
        self.reports_dir = root / "reports"
        self.pins_dir = root / PIN_DIRNAME
        self.cfg_path = root / "pipeline_config.json"
        self.state_path = root / "state.json"
        self.cfg = {}
        self.state = {"version": STATE_VERSION, "runs": {}, "rounds": {},
                      "pinned": [], "log": []}

    # ---- lifecycle ----
    def _root_is_populated(self) -> bool:
        """A run/pin directory with content means this is not a fresh root."""
        for d in (self.runs_dir, self.pins_dir):
            try:
                if d.is_dir() and any(d.iterdir()):
                    return True
            except OSError:
                continue
        return False

    def load(self, need_cfg: bool = True, read_only: bool = False,
             allow_legacy_pristine: bool = False) -> None:
        """Read the root's config and state into this Ctx.

        `read_only` skips the two directory creations below: `status` and
        `agents` are documented to create no session and write nothing into the
        root they inspect, but the shared loader used to `mkdir` `runs/` and
        `reports/` on every load, so a read-only inspection mutated the artifact
        and a 0555 root without those directories died with a bare
        PermissionError (F01).

        `allow_legacy_pristine` is for the commands that MIGRATE a pre-rename
        root's feedback areas (`run`/`decide`/`retry`, `sync-code`, and their
        foreign-driver guard): they must load before the migration runs.
        Every other command refuses the un-migrated legacy area, matching the
        documented contract that it is otherwise refused.
        """
        if not self.root.is_dir():
            # A mistyped --root is a usage error, exactly like the sibling
            # unreadable-root refusal below; `die`'s default code 1 told a
            # wrapper script the run had failed (F09).
            die(f"pipeline root not found: {self.root}  (run `setup` first)", code=2)
        try:
            _legacy = legacy_input_area_problems(self.root, include_feedback=True)
            # The old root's feedback areas live under `non_revised/`, which the
            # root-level check cannot see. Inspect the resolved pristine tree
            # too: a read-only command cannot migrate, so it must refuse the
            # documented stale spelling instead of scanning it as manuscript.
            if not allow_legacy_pristine and self.pristine != self.root:
                for _prob in legacy_input_area_problems(self.pristine,
                                                       include_feedback=True):
                    if _prob not in _legacy:
                        _legacy.append(_prob)
        except OSError as _root_exc:
            # An unreadable root reaches this stat before the config read: the
            # CLI pre-flight already refuses it, and a direct caller must get
            # the same clean refusal instead of a PermissionError traceback
            # (F11).
            die(f"--root exists but cannot be read: {self.root} "
                f"({type(_root_exc).__name__}: {_root_exc}); "
                f"choose a readable --root", code=2)
        if _legacy:
            die("this root uses a removed input-area spelling:\n  - "
                + "\n  - ".join(_legacy)
                + "\n       Rename the directory once and re-run; the pipeline does not "
                  "resolve legacy aliases.")
        cfg = read_json(self.cfg_path)
        if cfg is not None and not isinstance(cfg, dict):
            # A hand-edited/truncated config can be valid JSON and not an
            # object. `self.cfg = cfg or {}` then reached `cfg.get(...)` and
            # died with an AttributeError traceback instead of the clean
            # damaged-config refusal this loader's other checks use.
            die(f"pipeline_config.json does not carry a JSON object: {self.cfg_path}\n"
                f"       (got {type(cfg).__name__}; restore it from a backup or re-run "
                f"`setup` with a fresh --root)")
        if cfg is None and need_cfg:
            die(f"missing/corrupt {self.cfg_path}  (run `setup` first)")
        self.cfg = cfg or {}
        if cfg is not None:
            _ver = str(cfg.get("version") or "").strip()
            if _ver and _ver != VERSION:
                _msg = (f"this root was created by pipeline v{_ver}; v{VERSION} no longer "
                        f"supports the retired severity/ranking schema; use the older "
                        f"pipeline version/commit or start a new root.")
                (print(f"[venue] WARNING: {_msg}") if read_only else die(_msg, code=2))
            # The 2026-10 review-role rename replaced these policy keys. Reading
            # only the new names silently ignored a root that still carried one:
            # `probe_review: off` ran the probe anyway and `targeted_review: off`
            # ran the guided review. Refuse the ambiguity; never migrate silently
            # (F22).
            _legacy_policies = [k for k in ("probe_review", "targeted_review")
                                if k in cfg]
            if _legacy_policies:
                _new = {"probe_review": "cold_start_review",
                        "targeted_review": "guided_review"}
                die("pipeline_config.json carries removed review policy key(s) "
                    + ", ".join(f"{k!r} (now {_new[k]!r})" for k in _legacy_policies)
                    + f".\n       {self.cfg_path}\n"
                    "       This root predates the review-role rename; rename the key(s) "
                    "explicitly (or re-run `setup`) rather than relying on a default.")
            # `setup` validates `--judges` (>= 1 per round), but a hand-edited
            # `pipeline_config.json` used to slip past that. With judges=[0]
            # every version's expected directed-score count is 0, so the panel
            # gate called an UNJUDGED round "complete" and `decide` certified
            # it with 0 scores/version and no judge session at all.
            # `rounds: 0` (or a missing key) means the DEFAULT round count,
            # which is what config_rounds() and every consumer use. Validating
            # against `max(1, rounds or 1)` truncated the judges list to one
            # entry, so judges [2,0] passed while rounds 2..3 had NO judge --
            # and expected_for=0 made an unjudged round "complete".
            _rounds = config_rounds(cfg=cfg)
            _judges = parse_round_counts(
                cfg.get("judges") if cfg.get("judges") is not None else DEFAULTS["judges"],
                _rounds, "--judges")
            if any(j < 1 for j in _judges):
                die(f"pipeline_config.json: --judges must be >= 1 per round, got {_judges}.\n"
                    f"       {self.cfg_path}\n"
                    f"       A round with no judge can never be certified; edit the config "
                    f"or re-run `setup` with --judges N (N >= 1).")
        if os.path.lexists(self.state_path):
            # `Path.exists()` is FALSE for a dangling symlink, so the deliberate
            # symlink/FIFO refusal in load_state_file was never reached and the
            # empty default registry survived (F007).
            st, problem = load_state_file(self.state_path)
            if st is None:
                prev = state_prev_path(self.state_path)
                hint = "\n       No previous registry is on disk yet (state.json.prev is written " \
                       "by every save)."
                if prev.is_file():
                    try:
                        when = time.strftime("%Y-%m-%d %H:%M:%S",
                                             time.localtime(prev.stat().st_mtime))
                    except OSError:
                        when = "an unknown time"
                    hint = (f"\n       The previous registry is on disk as {prev.name} (written "
                            f"{when}): check it, then `mv {prev.name} {self.state_path.name}` "
                            f"restores it.")
                die(f"state file {problem}: {self.state_path}{hint}\n"
                    f"       Deleting it and re-running `setup` requires a fresh --root: existing "
                    f"sandboxes are not auto-adopted.")
            if not isinstance(st, dict) or not isinstance(st.get("runs"), dict):
                die(f"state file carries no run registry: {self.state_path}\n"
                    f"       Restore it from a backup. Deleting it and re-running `setup` "
                    f"requires a fresh --root: existing sandboxes are not auto-adopted.")
            try:
                found = int(st.get("version") or 0)
            except (TypeError, ValueError, OverflowError):
                # int(float('inf')) raises OverflowError: a non-finite JSON
                # value revived from "Infinity" must be the named damage
                # refusal, not a traceback (F21).
                found = 0
            if found > STATE_VERSION:
                die(f"state.json records version {found}, but this script writes version "
                    f"{STATE_VERSION}: the root was created by a newer pipeline.\n"
                    f"       Refusing to touch {self.state_path}.")
            if found < STATE_VERSION and st.get("runs"):
                die(f"state.json records state version {found} but this script expects "
                    f"{STATE_VERSION} (the pool/integration round model) and the registry is "
                    f"not empty:\n"
                    f"       {self.state_path}\n"
                    f"       This root was created by a different/older pipeline (for example "
                    f"paper_orchestrator.py or a pre-3.0 round model with pairwise cross-pollination "
                    f"arms). Point --root at a root created by this script's `setup`, or start a "
                    f"fresh --root; existing sandboxes are never adopted.")
            # The registry's other two containers are validated BEFORE the run
            # loop: inside it, a root with `runs: {}` (a fresh/damaged registry)
            # skipped the shape check entirely, and every later command crashed
            # with AttributeError/TypeError/KeyError instead of this message.
            if not isinstance(st.get("rounds"), dict) or \
                    not isinstance(st.get("pinned"), list):
                die(f"state.json is damaged: 'rounds' must be an object and 'pinned' a list.\n"
                    f"       {self.state_path}")
            # `log` and `run_logs` are containers every command APPENDS to. A
            # hand-edited/truncated null survived `setdefault` and made
            # `ctx.log()` / `save_state()` die with a bare AttributeError
            # instead of the actionable message this loader promises.
            if not isinstance(st.setdefault("log", []), list):
                die(f"state.json is damaged: 'log' must be a list (got "
                    f"{type(st.get('log')).__name__}).\n       {self.state_path}\n"
                    f"       Restore state.json from a backup.")
            if "run_logs" in st and not isinstance(st["run_logs"], list):
                die(f"state.json is damaged: 'run_logs' must be a list (got "
                    f"{type(st.get('run_logs')).__name__}).\n       {self.state_path}\n"
                    f"       Restore state.json from a backup.")
            for rk, rr in st["rounds"].items():
                if not isinstance(rr, dict):
                    die(f"state.json is damaged: round record {rk!r} is not an object.\n"
                        f"       {self.state_path}")
            for i, pin in enumerate(st["pinned"]):
                if not isinstance(pin, dict) or \
                        not isinstance(pin.get("id"), str) or not pin["id"].strip():
                    die(f"state.json is damaged: pinned entry {i} carries no 'id'.\n"
                        f"       {self.state_path}\n"
                        f"       Restore state.json from a backup; the pipeline never adopts "
                        f"a partial pin chain automatically.")
                if not _safe_state_segment(pin["id"]):
                    die(f"state.json is damaged: pinned entry {i} has an unsafe id "
                        f"{pin['id']!r} (it must be ONE path component under "
                        f"{self.pins_dir}).\n       {self.state_path}\n"
                        f"       Restore state.json from a backup.")
                if "round" in pin and (not isinstance(pin.get("round"), int)
                                       or isinstance(pin.get("round"), bool)):
                    die(f"state.json is damaged: pinned entry {i} has a non-integer "
                        f"'round' ({pin.get('round')!r}).\n       {self.state_path}")
                # `produced_by_run` is consumed as a run-id dict key by
                # `revision_repair_record`/`unmet_deps`; a list/object reached
                # `.get()` and aborted decide/prune with an unhashable-key
                # TypeError instead of naming the damaged pin (F04).
                if pin.get("produced_by_run") is not None and not isinstance(
                        pin.get("produced_by_run"), str):
                    die(f"state.json is damaged: pinned entry {i} has a non-string "
                        f"'produced_by_run' ({pin.get('produced_by_run')!r}).\n"
                        f"       {self.state_path}")
            # A root created before the 2026-10 renames records `review`/`probe`
            # (and, after the intermediate rename, `targeted_review`). The current
            # vocabulary has no handler for those kinds, so say so once, here,
            # instead of failing later with "unknown run kind" over a root that
            # cannot be repaired in place.
            _PRIOR_KINDS = {"review": "guided_review", "review_b": "guided_review_b",
                            "targeted_review": "guided_review",
                            "targeted_review_b": "guided_review_b",
                            "probe": "cold_start_review"}
            _prior = sorted({str(r.get("kind")) for r in st["runs"].values()
                             if isinstance(r, dict) and str(r.get("kind")) in _PRIOR_KINDS})
            if _prior:
                die(f"this root predates the review-role rename: it records the run kind(s) "
                    f"{', '.join(_prior)} (now "
                    f"{', '.join(sorted({_PRIOR_KINDS[k] for k in _prior}))}). Existing roots are "
                    f"never migrated -- point --root at a fresh `setup` root and carry the "
                    f"corpus over.", code=2)
            for rid, rec in st["runs"].items():
                if not isinstance(rec, dict) or "kind" not in rec or "round" not in rec:
                    die(f"state.json is not a round-pipeline registry: run record {rid!r} "
                        f"carries no 'kind'/'round' field.\n"
                        f"       Point --root at a root created by this script's `setup`.")
                # `kind` was only checked for PRESENCE here; a list/dict/None
                # then reached `rec["kind"]:<10` in `status` (and direct
                # indexing in retry/prune) and aborted the read-only report with
                # a bare format TypeError. It is a string in every real record,
                # so a non-string is damage and is named here once.
                if not isinstance(rec.get("kind"), str) or not rec["kind"].strip():
                    die(f"state.json is damaged: run record {rid!r} has a non-string 'kind' "
                        f"({rec.get('kind')!r}).\n       {self.state_path}\n"
                        f"       Restore state.json from a backup.")
                # A record without a sandbox path crashed later with a bare
                # KeyError deep inside a command (e.g. status/retry) instead of
                # naming the damaged record. Validate the fields every command
                # relies on, here, once.
                if not isinstance(rec.get("sandbox"), str) or not rec["sandbox"]:
                    die(f"state.json is damaged: run record {rid!r} carries no 'sandbox' path.\n"
                        f"       {self.state_path}\n"
                        f"       Restore state.json from a backup (the sandboxes themselves are "
                        f"on disk under {self.runs_dir}); the pipeline never adopts a partial "
                        f"registry automatically.")
                # `upstream_run_id` is a run-id dict key in `unmet_deps`; a
                # list/object made `retry` abort with an unhashable-key
                # TypeError instead of the named damaged-state error (F05).
                if rec.get("upstream_run_id") is not None and not isinstance(
                        rec.get("upstream_run_id"), str):
                    die(f"state.json is damaged: run record {rid!r} has a non-string "
                        f"'upstream_run_id' ({rec.get('upstream_run_id')!r}).\n"
                        f"       {self.state_path}")
                if isinstance(rec["round"], bool):
                    die(f"state.json is damaged: run record {rid!r} has a non-numeric 'round' ({rec['round']!r}).\n       {self.state_path}")
                try:
                    _round_no = int(rec["round"])
                except (TypeError, ValueError, OverflowError):
                    die(f"state.json is damaged: run record {rid!r} has a non-numeric 'round' "
                        f"({rec['round']!r}).\n       {self.state_path}")
                # Validate AND normalise: a legacy/hand-edited JSON string "1"
                # passed the check above, but `Ctx.runs(round_no=…)` compares
                # `r.get("round") == int(round_no)`, so that record was invisible
                # to every round-scoped query and its judge session was never
                # revalidated (F109). Only the string spelling is coerced; a
                # non-integral numeric is refused below, because silently
                # truncating it would move the record into another round.
                if isinstance(rec["round"], float) and rec["round"] != _round_no:
                    # `int()` validated the value but the record kept `1.5`, so
                    # `Ctx.runs(round_no=1)` compared 1.5 == 1 and never returned
                    # it: the record was orphaned from every round-scoped query.
                    die(f"state.json is damaged: run record {rid!r} has a non-integral "
                        f"'round' ({rec['round']!r}); fix it to an integer.\n"
                        f"       {self.state_path}")
                if isinstance(rec["round"], str):
                    rec["round"] = _round_no
                if rec.get("status") not in RUN_STATUSES:
                    die(f"state.json is damaged: run record {rid!r} has unknown status "
                        f"{rec.get('status')!r} (expected one of "
                        f"{', '.join(RUN_STATUSES)}).\n       {self.state_path}")
                # `register()` initializes the field to None for a run that has
                # not been materialized yet; only a WRONG non-null value (a
                # list/string) is damage (F095).
                if rec.get("inputs_manifest") is not None and not isinstance(
                        rec.get("inputs_manifest"), dict):
                    die(f"state.json is damaged: run record {rid!r} has a non-object "
                        f"'inputs_manifest' ({type(rec.get('inputs_manifest')).__name__}).\n"
                        f"       {self.state_path}")
                if isinstance(rec.get("inputs_manifest"), dict):
                    _bad_area = next(
                        (str(k) for k, v in rec["inputs_manifest"].items()
                         if not isinstance(v, dict)), None)
                    if _bad_area is not None:
                        die(f"state.json is damaged: run record {rid!r} has a "
                            f"non-object manifest for input area {_bad_area!r} "
                            f"(value {rec['inputs_manifest'][_bad_area]!r}).\n"
                            f"       {self.state_path}")
                if rec.get("kind") in ("judge", "post_repair_judge"):
                    # Both judge kinds consume label_map/judge_index/target_id;
                    # validate them as REQUIRED typed fields, not only when a
                    # key happens to be present (F28). A damaged/missing
                    # metadata member was accepted here and later crashed
                    # validate_judge_sheet with KeyError / anonymity code with
                    # AttributeError instead of naming the damaged state.
                    _lm = rec.get("label_map")
                    if not (isinstance(_lm, dict)
                            and all(isinstance(k, str) and isinstance(v, str)
                                    for k, v in _lm.items())):
                        die(f"state.json is damaged: judge record {rid!r} "
                            f"({rec.get('kind')}) has a missing or malformed "
                            f"'label_map' (must be an object of string labels).\n"
                            f"       {self.state_path}")
                    _ji = rec.get("judge_index")
                    if not isinstance(_ji, int) or isinstance(_ji, bool):
                        die(f"state.json is damaged: judge record {rid!r} "
                            f"({rec.get('kind')}) has a missing or non-integer "
                            f"'judge_index' ({_ji!r}).\n"
                            f"       {self.state_path}")
                    _tid = rec.get("target_id")
                    if not isinstance(_tid, str) or not _tid.strip():
                        die(f"state.json is damaged: judge record {rid!r} "
                            f"({rec.get('kind')}) has a missing or non-string "
                            f"'target_id'.\n       {self.state_path}")
                # The run id is a PATH COMPONENT in failed_sandbox_dir,
                # stash_logs and prune: `../x` moved or deleted outside the root
                # (F24). Checked after the shape checks so the message still
                # names the first damage a legacy root has.
                if not isinstance(rec.get("id"), str) or not rec.get("id"):
                    # status/retry/prune index `rec['id']` directly; a record
                    # without one used to end in a bare KeyError deep inside the
                    # command instead of this named damage message (F001).
                    die(f"state.json is damaged: run record {rid!r} carries no string "
                        f"'id'.\n       {self.state_path}\n"
                        f"       Restore state.json from a backup.")
                _rid = rec.get("id") or rid
                if not _safe_state_segment(rid) or not _safe_state_segment(_rid):
                    die(f"state.json is damaged: run id {rid!r} is not one safe path "
                        f"component (the retry/prune paths are built from it).\n"
                        f"       {self.state_path}\n"
                        f"       Restore state.json from a backup.")
            st.setdefault("rounds", {})
            st.setdefault("pinned", [])
            st.setdefault("log", [])
            st["version"] = STATE_VERSION
            self.state = st
            try:
                size = self.state_path.stat().st_size
            except OSError:
                size = 0
            if size > STATE_SOFT_BYTES:
                heavy = ", ".join(f"{rid}.{field} ({n / 1e6:.1f} MB)"
                                  for n, rid, field in biggest_run_fields(st, 3))
                print(f"[warn] {self.state_path.name} is {size / (1024 * 1024):.1f} MiB"
                      + (f" (largest: {heavy})" if heavy else "")
                      + "; the deprecated evidence copies inside it are compacted to their "
                        "counts/paths on the next save, and the previous registry is kept as "
                        f"{state_prev_path(self.state_path).name}")
            note = pipeline_identity_note(self)
            if note:
                print(note)
        elif self._root_is_populated():
            die(f"state.json is missing from a populated root: {self.state_path}\n"
                f"       The run/pin registry is gone; this is not a fresh root. "
                f"Restore state.json (or state.json.prev) from a backup, or start a "
                f"fresh --root: existing sandboxes are never auto-adopted.")
        # The venue and the journal are configuration, not content: a root whose
        # venue id resolves to nothing, whose recorded profile snapshot
        # disagrees with the config, or whose journal does not belong to the
        # selected venue is reported HERE, once, for every command that loads
        # the root. `status` and `agents` still work (they need no prompt);
        # every command that renders a prompt resolves the profile strictly and
        # refuses to run (see venue_profile_of).
        self.venue_notes, self.venue_problems = venue_config_findings(self)
        for note in self.venue_notes:
            print(f"[venue] {note}")
        for problem in self.venue_problems:
            print(f"[{'ERROR' if self.strict_venue else 'warn'}] venue: {problem}")
        if self.strict_venue and self.venue_problems:
            die("--strict-venue: fix the venue/journal configuration above (set-venue / "
                "set-journal) or drop the flag to run with warnings only.")
        if not read_only:
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            self.reports_dir.mkdir(parents=True, exist_ok=True)
        if not self.state["runs"] and self.runs_dir.is_dir():
            orphans = sorted(p.name for p in self.runs_dir.iterdir()
                             if p.is_dir() and not p.name.startswith("_"))
            if orphans:
                shown = ", ".join(orphans[:6]) + ("..." if len(orphans) > 6 else "")
                print(f"[warn] {self.state_path.name} has no run registry but "
                      f"{len(orphans)} sandbox(es) exist under runs/ ({shown}). "
                      f"They will NOT be adopted automatically; restore state.json to resume.")

    def save_state(self) -> None:
        self.state["updated"] = utcnow()
        if CURRENT_RUN_LOG:
            try:
                rel = str(Path(CURRENT_RUN_LOG).resolve().relative_to(self.root.resolve()))
            except (ValueError, OSError):
                rel = str(CURRENT_RUN_LOG)
            logs = self.state.setdefault("run_logs", [])
            if rel not in logs:
                logs.append(rel)
            # Trim UNCONDITIONALLY: a registry that already carries more than
            # 20 logs and records a log it already has never entered the old
            # append-only branch, so it grew forever (F68).
            del logs[:-20]
        # COMPACT before writing: the fields `compact_state` drops are copies of
        # files that live on disk anyway, and keeping them here is what turned
        # the 2026-09-24 registry into 78 MiB (and then into a refused root).
        freed = compact_state(self.state, self.root)
        if freed:
            self.state.setdefault("log", []).append(
                {"ts": utcnow(), "event": "state-compacted", "run_id": None,
                 "detail": f"replaced {freed / 1e6:.1f} MB of redundant evidence copies "
                           f"(judge_evidence/evidence_after/format_fix) with their counts and "
                           f"the path of the full file"})
        # Keep the PREVIOUS registry as a hard link before the atomic replace: a
        # pointer, not a copy, so an 80 MB state costs no extra bytes and no I/O.
        # The link is made at a UNIQUE temporary name and renamed onto `.prev`:
        # unlink-then-link left no previous registry at all if the process died
        # between the two calls, exactly when the operator needs it (F20).
        prev = state_prev_path(self.state_path)
        tmp_prev = prev.with_name(
            f".{prev.name}.{os.getpid()}.{os.urandom(6).hex()}.tmp")
        try:
            if self.state_path.is_file():
                try:
                    os.link(self.state_path, tmp_prev)
                except OSError:
                    # Hardlinks unavailable (drvfs) or a concurrent save: fall
                    # back to a copy, never to a missing backup.
                    shutil.copy2(self.state_path, tmp_prev)
                # The registry carries `judge_salt`; keep the backup private
                # too. A hardlink shares the live inode, so this also tightens
                # an existing 0644 registry before the new bytes are written.
                with contextlib.suppress(OSError):
                    os.chmod(tmp_prev, 0o600)
                os.replace(tmp_prev, prev)
        except OSError:
            pass                        # best effort; the new state is written below
        finally:
            try:
                tmp_prev.unlink()
            except OSError:
                pass
        try:
            write_json_atomic(self.state_path, self.state, mode=0o600)
        except BaseException:
            # A failed/crashed write must not leave the LIVE registry hard-linked
            # to `.prev`: load_state_file() refuses a multiply-linked path, so an
            # ENOSPC/EIO here turned a readable registry into one every later
            # command rejected. Re-point `.prev` at a fresh copy of the same
            # bytes, which makes state.json single-linked again, then propagate
            # the original failure (F133).
            try:
                st = self.state_path.lstat()
                pst = prev.lstat()
                if (not stat.S_ISLNK(st.st_mode) and stat.S_ISREG(st.st_mode)
                        and stat.S_ISREG(pst.st_mode)
                        and st.st_ino == pst.st_ino and st.st_dev == pst.st_dev):
                    tmp_repair = prev.with_name(
                        f".{prev.name}.{os.getpid()}.{os.urandom(6).hex()}.repair")
                    try:
                        shutil.copy2(self.state_path, tmp_repair)
                        os.replace(tmp_repair, prev)
                    finally:
                        try:
                            tmp_repair.unlink()
                        except OSError:
                            pass
            except OSError:
                pass
            raise
        try:
            size = self.state_path.stat().st_size
        except OSError:
            size = 0
        if size > STATE_SOFT_BYTES and not self.state.get("state_size_warned"):
            self.state["state_size_warned"] = utcnow()
            heavy = ", ".join(f"{rid}.{field} ({n / 1e6:.1f} MB)"
                              for n, rid, field in biggest_run_fields(self.state, 3))
            print(f"[warn] {self.state_path.name} is {size / (1024 * 1024):.1f} MiB"
                  + (f" (largest: {heavy})" if heavy else "")
                  + "; a growing registry slows every command -- report it, and `prune --yes` "
                    "reclaims the records' sandboxes when the run is decided")

    # ---- cross-process exclusion ----
    @contextlib.contextmanager
    def lock(self, what: str):
        """Hold the root's advisory lock while a MUTATING command runs.

        Nothing else guards the root: two `run` processes (a double start, a
        forgotten second terminal, a cron job) both see the same pending runs,
        both launch agents into the SAME sandbox -- two sessions writing one
        deliverable -- and both save their own state.json copy, so the second
        save silently drops the first one's run records. `run`, `decide`, `retry`,
        `prune` and `redline` therefore take this lock for the whole command
        (`decide` writes decision.json, the round reports and corpus_<root>/).

        The lock is a plain file holding the owner's pid. A lock whose pid is
        gone (crashed/killed pipeline) is reclaimed with a warning instead of
        blocking the operator forever.
        """
        lock_path = self.root / LOCK_FILE
        info = {"pid": os.getpid(), "what": what, "since": utcnow(),
                "root": str(self.root)}
        acquired = False
        # Publish the owner JSON ATOMICALLY with the lock: creating an empty
        # lock and then writing its JSON leaves a window where a second process
        # reads "no pid" and declares the LIVE lock stale. A staged file linked
        # into place appears complete or not at all.
        staged = tmp_path_for(lock_path)
        with _open_reserved_tmp(staged, "w") as f:
            f.write(json.dumps(info, indent=2))
        try:
            acquired = self._claim_lock(lock_path, staged, info, what)
        finally:
            try:
                staged.unlink()
            except OSError:
                pass
        if not acquired:
            die(f"could not acquire the pipeline lock {lock_path}; remove it by hand if no other "
                f"pipeline process is running")
        try:
            yield
        finally:
            try:
                holder = read_json(lock_path, revive=False) or {}
                if isinstance(holder, dict) and holder.get("pid") == os.getpid():
                    lock_path.unlink()
            except OSError:
                pass

    def _reclaim_stale_lock(self, lock_path: Path, holder: dict, what: str) -> bool:
        """Reclaim ONE stale lock; True means retry the create.

        A LIVE owner dies with the actionable message. The reclaim moves the
        stale file aside with an atomic rename: of two processes reclaiming the
        same lock exactly one rename succeeds, so the loser can never unlink a
        lock the winner has just created. This is deliberately shared by the
        hardlink path and the O_EXCL fallback: on a no-hardlink filesystem
        (drvfs) `os.link` raises plain OSError, and the old placement inside
        the `FileExistsError` branch made every later command die "remove the
        lock by hand" after a crash.
        """
        # A malformed lock (a JSON list/string) is a FOREIGN lock, not a reason
        # to crash every mutating command: treat it like an unowned stale file
        # so the documented reclaim path can move it aside.
        if not isinstance(holder, dict):
            holder = {}
        pid = holder.get("pid")
        if pid is None:
            # A lock written by a creator that is not (yet) atomic: give it a
            # moment to finish writing before calling it stale.
            for _ in range(20):
                time.sleep(0.05)
                holder = read_json(lock_path, revive=False) or {}
                if isinstance(holder, dict) and holder.get("pid") is not None:
                    break
            pid = holder.get("pid") if isinstance(holder, dict) else None
        try:
            _pid_n = int(pid) if pid is not None else None
        except (TypeError, ValueError):
            _pid_n = None
        if _pid_n is None:
            # No owner identity after the grace wait: the creator may still be
            # between O_EXCL-create and its JSON write. Never declare that lock
            # stale on age zero -- only a lock old enough that no initializing
            # writer can still own it is reclaimable.
            try:
                _age = time.time() - lock_path.stat().st_mtime
            except OSError:
                return False
            if _age < 30:
                return False
        if _pid_n is not None and pid_alive(_pid_n):
            die(f"another pipeline process is already working on this root "
                f"(pid {pid}, {holder.get('what')!r} since {holder.get('since')}).\n"
                f"       Refusing to run {what!r} concurrently: two writers would "
                f"double-execute agent sessions and overwrite each other's state.json.\n"
                f"       Wait for it to finish, or -- if you are sure it is gone -- delete "
                f"{lock_path} and re-run.")
        print(f"[warn] reclaiming a STALE pipeline lock {lock_path} "
              f"(owner pid {pid!r} is not running)")
        stale = lock_path.with_name(f"{LOCK_FILE}.stale.{os.getpid()}")
        try:
            os.rename(lock_path, stale)
        except FileNotFoundError:
            return True               # another process reclaimed it first
        except OSError:
            return True
        captured = read_json(stale, revive=False) or {}
        if captured != holder:
            # The file changed between our read and the rename: another process
            # had already reclaimed the stale lock and created its own. Put the
            # live lock back (link never clobbers a newer one) and refuse
            # instead of running beside it.
            restored = False
            try:
                os.link(stale, lock_path)
                restored = True
            except OSError:
                # No hardlink support (drvfs): restore with an exclusive
                # create and a byte copy, never `os.replace` (which would
                # clobber a newer live lock).
                try:
                    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                except OSError:
                    pass
                else:
                    with os.fdopen(fd, "wb") as f:
                        f.write(stale.read_bytes())
                    restored = True
            if restored:
                try:
                    stale.unlink()
                except OSError:
                    pass
            die(f"the pipeline lock {lock_path} was reclaimed by another process while "
                f"this command was starting; re-run it (moved copy: {stale})")
        try:
            stale.unlink()
        except OSError:
            pass
        return True

    def _claim_lock(self, lock_path: Path, staged: Path, info: dict, what: str) -> bool:
        """Create the lock from `staged`, reclaiming a stale one at most once.

        Returns True when this process owns the lock. Reclaim moves the stale
        lock aside with an atomic rename: of two processes reclaiming the same
        stale lock exactly one rename succeeds, so the loser can never unlink a
        lock the winner has just created (the old unlink-then-create sequence
        let both processes believe they held it).
        """
        acquired = False
        for attempt in (1, 2):
            try:
                os.link(staged, lock_path)
            except FileExistsError:
                self._reclaim_stale_lock(lock_path,
                                         read_json(lock_path, revive=False) or {}, what)
                continue
            except OSError:
                # No hardlink support on this filesystem: fall back to the
                # exclusive create (the content window returns, but the lock
                # still excludes). The fallback reclaims a stale lock too --
                # otherwise crash recovery is dead code on exactly the
                # filesystems that need it.
                try:
                    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                except FileExistsError:
                    self._reclaim_stale_lock(lock_path,
                                             read_json(lock_path, revive=False) or {}, what)
                    continue
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2)
            else:
                pass
            acquired = True
            break
        return acquired

    def rounds_count(self) -> int:
        # The SAME clamp `config_rounds` applies, and for the same reason: a
        # hand-edited `"rounds": 0` made this accessor return 0 (every other
        # caller clamps, but `pinned_integrity`'s range(1, 1), the r0_a2
        # final-version id and prune's keep_from do not), silently disabling
        # winner verification instead of failing.
        return config_rounds(self)

    def judges_count(self, r: int = None) -> int:
        """Judge sessions per version.

        With `r`, the round's own count (`--judges` is a per-round list; a
        decided round's recorded plan wins -- see round_judges()). Without it,
        the count of the first configured round, which is what a caller that has
        no round at hand (a config summary) should print.
        """
        if r is None:
            return int(counts_of(self.cfg, "judges", self.rounds_count())[0])
        return int(round_judges(self, r))

    # ---- run records ----
    def run(self, rid: str):
        # A run id is a registry KEY. A damaged state value (a round-embedded
        # pin's `produced_by_run`, a response's `package_run_id`, ...) or a
        # programmatic caller must get the named damaged-state error here, not
        # an unhashable-key TypeError from dict.get (F04/F05). `None` is the
        # ordinary "no run recorded yet" spelling used by decide/publish
        # (`ctx.run(open_items.get("run"))`) and must keep returning None.
        if rid is not None and not isinstance(rid, str):
            die(f"state.json is damaged: run id {rid!r} is not a string "
                f"(the run registry is keyed by string run ids).\n"
                f"       {self.state_path}")
        return self.state["runs"].get(rid)

    def runs(self, kind: str = None, round_no: int = None) -> list:
        recs = list(self.state["runs"].values())
        if kind:
            recs = [r for r in recs if r.get("kind") == kind]
        if round_no is not None:
            recs = [r for r in recs if r.get("round") == int(round_no)]
        recs.sort(key=lambda r: nat_key(r.get("id", "")))
        return recs

    def sandbox_of(self, rec: dict) -> Path:
        raw = Path(rec["sandbox"])
        root = self.root.resolve()
        # An absolute spelling is tolerated only when it points INSIDE this root
        # (a legacy/hand-edited record); `Path.__truediv__` would otherwise
        # silently discard the root and let `prune` delete an outside tree.
        full = (raw if raw.is_absolute() else self.root / raw).resolve()
        try:
            full.relative_to(root)
        except ValueError:
            die(f"state.json is damaged: run record {rec.get('id')!r} points OUTSIDE the root "
                f"({raw} -> {full}).\n       {self.state_path}\n"
                f"       A sandbox must stay below {root}; refusing to use it.")
        # `sandbox: "."` made the whole pipeline root, and `non-revised` the
        # pristine source, a move/rmtree target (F023). Bare-id sandboxes
        # (`r1_x`, the shape older roots and many fixtures use) stay legal, so
        # reject the ROOT itself and the pipeline's protected trees rather than
        # requiring a strict runs/ child.
        # Fake/legacy Ctx objects in tests may carry only the three historic
        # paths; fall back to the root-relative locations.
        reports_dir = getattr(self, "reports_dir", root / "reports")
        state_path = getattr(self, "state_path", root / "state.json")
        cfg_path = getattr(self, "cfg_path", root / "pipeline_config.json")
        venue_profiles = root / "venue_profiles"
        protected = [self.runs_dir.resolve(), self.pristine.resolve(),
                     self.pins_dir.resolve(), reports_dir.resolve(),
                     venue_profiles.resolve(),
                     state_path.resolve(), cfg_path.resolve()]
        try:
            if full == root or full in protected:
                raise ValueError("the root or a protected tree is not a run sandbox")
            full.relative_to(root)
            for tree in (self.pristine.resolve(), self.pins_dir.resolve(),
                         reports_dir.resolve(), venue_profiles.resolve()):
                if full.is_relative_to(tree):
                    # reports/ and venue_profiles/ are pipeline-owned
                    # bookkeeping: a damaged state record must not point
                    # prune/retry at them (F046).
                    raise ValueError("the pristine/pin/reports/venue_profiles tree is not "
                                     "a run sandbox")
        except ValueError:
            die(f"state.json is damaged: run record {rec.get('id')!r} names {raw!r} as its "
                f"sandbox, which is the root or a protected read-only tree; refusing to "
                f"use (or move/remove) it.")
        return full

    def round_rec(self, r: int) -> dict:
        key = str(int(r))
        rounds = self.state.get("rounds")
        if not isinstance(rounds, dict):
            rounds = self.state["rounds"] = {}
        rec = rounds.get(key)
        if rec is None:
            rec = {"round": int(r), "status": "pending", "created": utcnow()}
            rounds[key] = rec
        return rec

    def round_get(self, r: int) -> dict:
        """Read-only view of a round record (never creates one).

        Reporting commands (`status`, decision reports) use this so that
        inspecting a pipeline cannot mutate its state.
        """
        return (self.state.get("rounds") or {}).get(str(int(r))) or {}

    def register(self, rid: str, kind: str, round_no: int, sandbox_rel: str, **extra) -> dict:
        rec = self.state["runs"].get(rid)
        if rec is None:
            rec = {"id": rid, "kind": kind, "round": int(round_no), "sandbox": sandbox_rel,
                   "status": "pending", "attempts": 0, "stage_attempts": 0,
                   "created": utcnow(), "started": None,
                   "finished": None, "last_error": None, "last_duration": None,
                   "postcheck": None, "inputs_manifest": None, "upstream_run_id": None,
                   "source_id": None, "self_id": None, "other_id": None, "target_id": None,
                   "judge_index": None, "label_map": None, "field_ids": None,
                   "corpus_digest": None, "summary": None, "scores": None}
            self.state["runs"][rid] = rec
            self.log("registered", rid, kind)
        for k, v in extra.items():
            if v is not None and rec.get(k) != v:
                rec[k] = v
        return rec

    def log(self, event: str, run_id: str = None, detail: str = None) -> None:
        self.state["log"].append({"ts": utcnow(), "event": event,
                                  "run_id": run_id, "detail": detail})
        if len(self.state["log"]) > 800:
            self.state["log"] = self.state["log"][-500:]

    @property
    def source_manifest(self):
        return self.state.get("source_manifest")


# =====================================================================
# INTEGRITY
# =====================================================================

def pristine_integrity(ctx: Ctx) -> tuple:
    """(ok, detail) for the master copy of the original corpus."""
    if hash_checks_skipped():
        # `--skip-hash`: the copy is NOT verified. Report that as such -- never
        # as "ok" (see the block comment on SKIP_HASH_CHECKS).
        return True, "not verified (--skip-hash)"
    stored = ctx.source_manifest
    if not isinstance(stored, dict):
        return False, "no setup-time manifest recorded in state.json"
    if not ctx.pristine.is_dir():
        return False, f"pristine copy missing: {ctx.pristine}"
    _gl_oversized = guideline_oversized_problem(ctx)
    if _gl_oversized:
        return False, _gl_oversized
    # Unreadable pristine files are reported, never a PermissionError traceback.
    cur = hash_manifest(ctx.pristine, on_error="<unreadable>")
    # The guideline is recorded in the manifest, so a changed/deleted/added copy
    # fails this check (F02: it used to be excluded and an edit was adopted).
    if manifests_equal(cur, stored):
        return True, f"{cur['count']} file(s) match the setup-time manifest"
    a, b = cur.get("files", {}), stored.get("files", {})
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    return False, ("pristine original changed: "
                   f"{len(changed)} modified, {len(set(a) - set(b))} added, "
                   f"{len(set(b) - set(a))} removed")


def pinned_integrity(ctx: Ctx) -> list:
    """Content-addressed chain check.

    Verifies every pinned champion AND every published winner directory
    (<root>/round<R>_winner/): both must still hash to the digest the round
    recorded, otherwise the chain the decision rests on is broken.
    """
    if hash_checks_skipped():
        return []               # not verified; the reports say so (hash_skip_note)
    errs = []
    for pin in ctx.state.get("pinned") or []:
        docs = pinned_docs_dir(ctx, pin)
        if not docs.is_dir():
            errs.append(f"pinned/{pin['id']}/documents is missing")
            continue
        cur = corpus_tree_digest(docs)
        if cur != pin.get("digest"):
            errs.append(f"pinned/{pin['id']} content changed (digest {cur[:12]} != recorded "
                        f"{str(pin.get('digest'))[:12]})")
    for r in range(1, ctx.rounds_count() + 1):
        rrec = ctx.state.get("rounds", {}).get(str(int(r))) or {}
        if rrec.get("status") != "done":
            continue
        name = rrec.get("winner_dir")
        if not name:
            errs.append(f"round {r} is complete but records no published winner directory")
            continue
        # `winner_dir` is only checked for truthiness: a non-zero int/object
        # reached `ctx.root / name` and aborted the very command whose job is
        # to REPORT a damaged chain with TypeError. Name the bad field instead.
        if not isinstance(name, str):
            errs.append(f"round {r} records a non-string winner directory ({name!r}); "
                        f"refusing to verify it")
            continue
        d = ctx.root / name
        # `winner_dir` is state data: an absolute or `../outside` value used to
        # make this READ-ONLY integrity command hash a tree outside --root (and
        # report a misleading CHANGED result instead of the escape). The sibling
        # `invalidate_from_round`/publish paths already apply containment.
        if not is_within(d, ctx.root):
            errs.append(f"round {r} records a winner directory {name!r} outside --root; "
                        f"refusing to verify outside content")
            continue
        d = d.resolve()
        if not d.is_dir():
            errs.append(f"{name}/ is missing (every completed round publishes its winner under "
                        f"--root)")
            continue
        pin_id = rrec.get("pin_id")
        pin = find_pin(ctx, pin_id) if pin_id else None
        pin_docs = pinned_docs_dir(ctx, pin) if pin else None
        if pin is None:
            # A round record without a pin (a minimal/legacy root) has nothing to
            # compare against; a RECORDED pin that is gone is a real error.
            if pin_id:
                errs.append(f"{name}/ cannot be verified: its pin {pin_id!r} is missing")
            continue
        if pin_docs is None or not pin_docs.is_dir():
            errs.append(f"{name}/ cannot be verified: pinned/{pin_id}/documents is missing")
            continue
        # Compared against the PIN rather than against a stored digest, so the
        # READ-ONLY raw-data area can be left out of both sides: that directory
        # is an INPUT whose content is verified against the pristine original
        # (see enforce_readonly_raw_data), not something the round produced, and
        # a normalised copy of it must not read as "the champion changed".
        want = manifest_digest(without_raw_data(corpus_tree_manifest(pin_docs)))
        cur = manifest_digest(without_raw_data(corpus_tree_manifest(d)))
        if cur != want:
            errs.append(f"{name}/ no longer matches its pinned champion "
                        f"(digest {cur[:12]} != {want[:12]})")
    return errs


# =====================================================================
# VERSION CORPUS (one shape for digesting, judging and pinning)
#
# A "version" (field member) is represented everywhere by its CORPUS: the
# documents at the top level of the directory handed to a judge as target/.
#   original          -> the pristine tree itself
#   a1 (round base)   -> runs/r<R>_a1/base/
#   wstruct1..wstructM/wsent1..wsentM            -> the rewrite run's rewritten/ contents, code/ folded in
#   a2..a{1+N}        -> the revise run's revised/ contents, code/ folded in
#   i1..iK            -> the integration run's integrated/ contents, code/ in
#   pinned champion   -> pinned/<r>_<id>/documents/
# Deduplication, pinning and judging all use this one shape, so a copy of a
# pinned champion (the next round's base) hashes identically to its pin and is
# deduplicated -- that is how "pinned content equal to the original appears
# once" falls out of content hashing instead of label bookkeeping.
# =====================================================================

def _symlinked_source_root_refused(src: Path, owner_root: Path = None) -> bool:
    """True for a source ROOT that copy_into()/build_corpus_dir() will refuse.

    A package DIRECTORY that is a symlink is not package content: build_corpus_dir()
    -> copy_into() already refuses it (only the canonical
    `<root>/non-revised/<area>` evidence store may be a link). The digest and
    judge-view walkers used to descend through the link anyway, so the recorded
    corpus identity and the blinded view named outside files the pin could never
    contain and pin_champion then died on "internal inconsistency" (F134).
    """
    if not src.is_symlink():
        return False
    return not (owner_root is not None and is_canonical_evidence_link(src, owner_root))


def corpus_sources(ctx: Ctx, r: int, vid: str) -> list:
    """Ordered [(source_dir, prefix_in_corpus, excluded_top_level_names)].

    Later sources override earlier ones with the same relative path. The
    exclusion set is what keeps the stage's own process scratch
    (revised/work/, rewritten/work/, integrated/work/) out of the submission
    corpus; see CORPUS_EXCLUDE_TOP.
    """
    if vid == ORIGINAL_ID:
        return [(working_original_dir(ctx), "", CORPUS_EXCLUDE_TOP)]
    if vid == CHAMPION_REPAIRED_ID:
        rec = ctx.run(rid_champion_repair(r))
        return ([(ctx.sandbox_of(rec) / CHAMPION_POST_DIR, "", CORPUS_EXCLUDE_TOP)]
                if rec is not None else [])
    if is_fresh_vid(vid):
        rec = ctx.run(rid_for_fresh(r, vid))
        if rec is None:
            return []
        sb = ctx.sandbox_of(rec)
        if vid == A1_ID:
            return [(sb / "base", "", CORPUS_EXCLUDE_TOP)]
        srcs = []
        code_dir = sb / CODE_DIR
        if code_dir.is_dir() and not _symlinked_source_root_refused(code_dir, ctx.root):
            srcs.append((code_dir, "code/", ()))
        pkg = sb / output_dir_for_vid(vid)
        if not pkg.is_dir() and is_repaired_vid(vid) and (sb / REVISED_DIR).is_dir():
            # A root written before the post-repair split has the a{k}r package
            # in revised/; keep such a root readable without renaming it.
            pkg = sb / REVISED_DIR
        srcs.append((pkg, "", CORPUS_EXCLUDE_TOP))
        return srcs
    pin = find_pin(ctx, vid)
    if pin is None:
        return []
    return [(pinned_docs_dir(ctx, pin), "", ())]


def output_dir_for_vid(vid: str) -> str:
    """The sandbox directory a fresh arm writes its candidate package into."""
    if is_audit_prerepair_vid(vid):
        return PREREPAIR_DIR
    if vid == CHAMPION_REPAIRED_ID:
        return CHAMPION_POST_DIR
    if is_repaired_vid(vid):
        # The repaired candidate is the linear repair stage's post-repair
        # package, kept apart from the pre-repair snapshot.
        return REPAIR_POST_DIR
    arm = arm_of_vid(vid)
    return {"rewrite": REWRITTEN_DIR, "integrate": INTEGRATED_DIR}.get(arm, REVISED_DIR)


def output_dir_for_kind(kind: str) -> str:
    """The sandbox directory a run KIND writes its candidate package into."""
    if kind == "repair_verify":
        return REPAIR_POST_DIR
    if kind == AUDIT_PREREPAIR_KIND:
        return PREREPAIR_DIR
    return {"rewrite": REWRITTEN_DIR, "integrate": INTEGRATED_DIR}.get(kind, REVISED_DIR)


def output_dir_of(rec: dict) -> str:
    """The sandbox directory a run writes its candidate package into."""
    # `revision_repair` uses `revised/` while it works (the audit/postcheck need
    # that path) and `REPAIR_POST_DIR` once its postcheck accepts the bytes.
    if (str(rec.get("kind") or "") == "revision_repair"
            and rec.get("repair_package")):
        return REPAIR_POST_DIR
    return output_dir_for_kind(rec.get("kind"))


def publish_audit_prerepair(ctx: Ctx, writer_rec: dict, snapshot_dir: Path,
                            *, snapshot_digest: str = None) -> dict:
    """Publish a writer's pre-repair bytes as a judgeable derived version.

    The accepted repaired candidate stays the writer's own version. The pre-
    repair snapshot is a separate `audit_prerepair` run, used only by the
    report-only pre/post pair panel. Rewrite/integrate pre snapshots carry the
    writer's `code/` too; the conform snapshot is the package itself.
    """
    kind = str(writer_rec.get("kind") or "")
    if kind == "template-rewrite":
        r = 1
        post_vid = A1_ID
    elif kind in ("rewrite", "integrate"):
        r = int(writer_rec.get("round") or 0)
        post_vid = str(writer_rec.get("produces") or "")
    else:
        raise ValueError(f"audit pair snapshots do not apply to kind {kind!r}")
    if not post_vid and kind != "template-rewrite":
        raise ValueError(f"writer run {writer_rec.get('id')!r} records no produced version id")
    pre_vid = audit_prerepair_vid(post_vid)
    rid = rid_for_fresh(r, pre_vid)
    sb = ctx.runs_dir / rid
    if sb.is_symlink() or (sb.exists() and not sb.is_dir()):
        raise ValueError(f"pre-repair derived-run path {sb} is not a regular directory")
    sb.mkdir(parents=True, exist_ok=True)
    # Refresh only the derived run's OWN two payload areas. The run sandbox
    # itself is never deleted here (only `prune` and `conform --force` may
    # remove a whole sandbox); a re-audit replaces these payload areas.
    for _payload in (PREREPAIR_DIR, CODE_DIR):
        _old = sb / _payload
        if _old.exists() or _old.is_symlink():
            rmtree_force(_old, ignore_errors=True)
    if not snapshot_dir.is_dir():
        raise ValueError(f"pre-repair snapshot {snapshot_dir} is not a directory")
    shutil.copytree(snapshot_dir, sb / PREREPAIR_DIR)
    if kind in ("rewrite", "integrate"):
        _code = ctx.sandbox_of(writer_rec) / CODE_DIR
        if _code.is_dir() and not _code.is_symlink():
            shutil.copytree(_code, sb / CODE_DIR)
    sources = []
    if (sb / CODE_DIR).is_dir():
        sources.append((sb / CODE_DIR, "code/", ()))
    sources.append((sb / PREREPAIR_DIR, "", CORPUS_EXCLUDE_TOP))
    digest = manifest_digest(manifest_for_sources(sources, owner_root=ctx.root))
    fingerprint = corpus_content_set_fingerprint(sources, owner_root=ctx.root)
    rec = ctx.register(rid, AUDIT_PREREPAIR_KIND, r, f"runs/{rid}",
                       produces=pre_vid, source_id=post_vid,
                       upstream_run_id=str(writer_rec.get("id") or "") or None)
    _now = utcnow()
    rec.update(status="done", started=rec.get("started") or _now, finished=_now,
               last_error=None, last_duration=0.0,
               corpus_digest=digest, content_fingerprint=fingerprint,
               corpus_rule_version=BOOKKEEPING_RULE_VERSION,
               source_id=post_vid)
    rec["postcheck"] = {"ok": True, "errors": [], "warnings": [],
                        "checked_at": _now}
    rec["audit_prerepair"] = {
        "writer_run": str(writer_rec.get("id") or ""),
        "post_vid": post_vid,
        "pre_vid": pre_vid,
        "snapshot": f"runs/{rid}/{PREREPAIR_DIR}",
        "snapshot_digest": snapshot_digest,
        "written_at": _now,
    }
    return rec


def manifest_for_sources(sources: list, owner_root: Path = None,
                         bookkeeping_rule_version: int = None) -> dict:
    """{rel path: sha256} for ordered [(dir, prefix, excluded)] corpus sources.

    ONE definition of a version corpus, shared by the digest the pipeline
    records (`corpus_manifest`) and by every code-side scan that claims to
    describe the same corpus (`code_side_evidence`): the revision auxiliaries
    and the pipeline's own mandated bookkeeping (which build_corpus_dir() strips
    from every materialized copy) are dropped, the sources' own scratch
    exclusions (`work/` at ANY depth, the same rule build_corpus_dir() and the
    revision token apply) apply, and later sources override earlier ones with
    the same relative path.

    `owner_root` is the run root that owns the copy; passing it makes an
    evidence-area link follow only when it is THIS root's canonical
    `<root>/non-revised/<area>` link (F27). Callers that hold the run root
    (`corpus_manifest`, `code_side_evidence`) pass it.
    """
    entries, gaps = [], []
    if bookkeeping_rule_version is None:
        _is_bk = is_bookkeeping_name
    else:
        _is_bk = (lambda _name, _ver=bookkeeping_rule_version:
                  is_bookkeeping_name_version(_name, _ver))
    for src, prefix, excluded in sources:
        if not src.is_dir() or _symlinked_source_root_refused(src, owner_root):
            continue
        # follow_dir_links: a sandbox package may carry an evidence area
        # (raw-data/, human-review-feedback/) as a symlink to the
        # root's canonical copy (see ensure_pristine_input). The digest a run
        # records must see the SAME files the pin materializes, or pin_champion
        # dies on its own "internal inconsistency" check.
        _gap_mark = len(gaps)
        for p in _iter_tree_files(src, follow_dir_links=True, owner_root=owner_root,
                                  gaps=gaps):
            if not p.is_file() or _is_aux_doc(p.name):
                continue
            if _is_bk(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if is_disabled_evidence_rel(rel):
                continue
            entries.append((prefix + rel, p))
        # A gap is a corpus-relative path, like every file entry: unprefixed,
        # `code/sub` and package `sub` collapsed to one identity (F077).
        for _i in range(_gap_mark, len(gaps)):
            gaps[_i] = prefix + gaps[_i]
    # One unreadable file (chmod 000) must not abort pin/decide: it is REPORTED
    # as changed via the sentinel instead of raising PermissionError (F22).
    digs = sha256_files([p for _k, p in entries], on_error="<unreadable>")
    files = {k: d for (k, _p), d in zip(entries, digs)}
    # Unreadable directories are part of the IDENTITY: a partial corpus must not
    # share a digest with one that never contained the subtree (F059). The key
    # is added ONLY when there is a gap, so an undamaged manifest keeps exactly
    # the shape every recorded digest/`dir_matches` comparison already uses.
    out = {"files": files, "count": len(files)}
    if gaps:
        out["unreadable_dirs"] = sorted(set(gaps))
    return out


def corpus_manifest(ctx: Ctx, r: int, vid: str,
                    bookkeeping_rule_version: int = None) -> dict:
    """{rel path: sha256} for a version corpus -- the corpus IDENTITY."""
    return manifest_for_sources(corpus_sources(ctx, r, vid), owner_root=ctx.root,
                                bookkeeping_rule_version=bookkeeping_rule_version)


def recompute_corpus_digest(ctx: Ctx, r: int, vid: str,
                            bookkeeping_rule_version: int = None) -> str:
    return manifest_digest(corpus_manifest(
        ctx, r, vid, bookkeeping_rule_version=bookkeeping_rule_version))


# ---------------------------------------------------------------------
# Content fingerprint: the identity of a version's DOCUMENTS, independent of
# their names and of the pipeline's own bookkeeping files.
#
# The field is documented as "content is the only identity", but the integrity
# digest hashes RELATIVE PATHS as well. Two consequences were measured on a real
# run: a package that renames files without changing them, or a package whose
# only difference is a regenerated CHANGELOG/MANUAL_STEPS/REVISION_REPORT, is a
# distinct field member and gets its own judge panel. The fingerprint closes
# that gap while the integrity digest keeps doing its own job (pin/winner
# verification, tamper detection). It is a MULTISET of file content digests, so
# duplicated documents still count twice and a lost file is still visible.
# ---------------------------------------------------------------------

def corpus_content_set_fingerprint(sources: list, owner_root: Path = None,
                                   bookkeeping_rule_version: int = None) -> str:
    """Name- and bookkeeping-insensitive fingerprint of a version corpus.

    `owner_root` is threaded to the walker so an evidence-area link is followed
    only when it is THIS root's canonical `<root>/non-revised/<area>` link (F27).
    """
    paths = []
    names = []
    gaps = []
    if bookkeeping_rule_version is None:
        _is_bk = is_bookkeeping_name
    else:
        _is_bk = (lambda _name, _ver=bookkeeping_rule_version:
                  is_bookkeeping_name_version(_name, _ver))
    # A source the fingerprint refuses must not contribute override keys: a
    # symlinked later source used to suppress the real earlier file and leave
    # an empty fingerprint (F101).
    usable = [s if (s[0].is_dir() and not _symlinked_source_root_refused(s[0], owner_root))
              else (Path("/nonexistent-corpus-source"), s[1], s[2]) for s in sources]
    overrides = corpus_source_overrides(usable)
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir() or _symlinked_source_root_refused(src, owner_root):
            continue
        _gap_mark = len(gaps)
        for p in _iter_tree_files(src, follow_dir_links=True, owner_root=owner_root,
                                  gaps=gaps):
            if not p.is_file() or _is_aux_doc(p.name) or _is_bk(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded and excluded_corpus_component(rel, excluded):
                continue
            if is_disabled_evidence_rel(rel):
                # An inert `<evidence>.disabled/` area is not corpus content:
                # manifest_for_sources() already skips it, and the fingerprint
                # must describe the same files or a copy cannot reproduce it.
                continue
            if (prefix + rel) in overrides[i]:
                continue                      # a later source provides this path
            paths.append(p)
            names.append(prefix + rel)
        for _i in range(_gap_mark, len(gaps)):
            gaps[_i] = prefix + gaps[_i]
    if not paths and not gaps:
        # No files at all: the corpus is MISSING (a pruned or unmaterialized
        # sandbox), not empty. Returning "" lets the callers fall back to the
        # recorded integrity digest instead of treating every missing corpus as
        # the same empty-content member.
        return ""
    digs = []
    for p, name in zip(paths, names):
        try:
            digs.append(sha256_file(p))
        except OSError:
            # No content is knowable, but the marker must still distinguish
            # DIFFERENT unreadable file sets: the old single "<unreadable>"
            # literal made two different corrupt corpora (x.docx vs y.png)
            # content-identical, so the field could deduplicate one away (F08).
            # The package-relative path is stable across copies, so a copy of
            # the same corpus still reproduces the same fingerprint; it is a
            # path-qualified marker, never a content-independent digest.
            digs.append("unreadable:" + name)
    # An unreadable DIRECTORY changes the identity too (F059).
    digs.extend("unreadable-dir:" + g for g in sorted(set(gaps)))
    return hashlib.sha256("\n".join(sorted(digs)).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------
# Revision token: the 14-character content-hash version ID of a package.
#
# The revision stages name every editable document with ONE token derived from
# the package's content (replacing the legacy letter/digit increments): `0x`
# followed by the FIRST 12 lowercase hexadecimal digits of SHA-256 over the
# sorted content digests of the payload files. Leading zeros are preserved and
# an all-digit prefix is a valid token (it is not a document identity), with the
# payload defined exactly like a version corpus (no
# work/ scratch, no difference-tracking auxiliaries -- see TRACKING_AUX_NAME_RE
# -- and no self-written reports) and with NAMES ignored. Every exact
# `-0x[0-9a-f]{12}` token inside file CONTENTS is REMOVED before hashing (any
# position except an external URL), so applying it does not change the token in
# BOTH apply paths: the replaced trailing token and the token-less APPEND;
# legacy `-a`/`_v2` markers are stripped only in reference positions. The same
# algorithm is shipped to the agents as paper-revise/scripts/revision_token.py,
# and the test suite asserts the two implementations agree.
#
# Only a trailing `-0x[0-9a-f]{12}` on a filename stem is the token. An old
# seven-character hex ending is ordinary filename text now: it is neither
# stripped in document matching nor rewritten in content references.
# ---------------------------------------------------------------------
# ---------------------------------------------------------------------
# A payload file larger than this is skipped by BOTH token implementations
# (paper-revise/scripts/revision_token.py carries the same constant): a package
# may contain data files, and hashing one whole into memory was unbounded (F10).
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024

DOCHASH_TOKEN_RE = re.compile(r"^0x[0-9a-f]{12}$")


def _payload_files_of_dir(dirp: Path) -> list:
    out = []
    if not dirp.is_dir() or dirp.is_symlink():
        # A package DIRECTORY that is a symlink is not package content: walking
        # it certified outside files as this package's payload (F11).
        return out
    for p in _iter_tree_files(dirp, follow_dir_links=True):
        if not p.is_file():
            continue
        rel = p.relative_to(dirp)
        if any(part == "work" for part in rel.parts[:-1]):
            # `work/` at ANY depth is stage scratch; only the top-level check
            # let `supp/work/render.png` change the content-hash token while
            # being invisible to the scans.
            continue
        if is_author_to_complete_readme_name(p.name):
            # The hand-off checklist is not a manuscript payload document: it
            # appears, changes and disappears as the author disposes items, and
            # must not invalidate the package's content-hash version token (the
            # postcheck may generate it AFTER the stage applied the token).
            continue
        if is_bookkeeping_name(p.name) or _is_aux_doc(p.name):
            continue
        out.append(p)
    return out


def _normalize_version_refs(data: bytes, tokens) -> bytes:
    """Version-token markings in file bytes, removed so hashing is a fixed point.

    The NEW token (`-0x` + exactly 12 lowercase hex digits) is removed
    EVERYWHERE, with its separator: the apply pass can insert it into any text
    file (LaTeX command, custom macro, JSON ledger, build file), and names are
    not hashed, so this makes `normalize(apply(P)) == normalize(P)` independent
    of the reference syntax. A boundary keeps a longer hex run/identifier
    intact. A remote URL is preserved (external identifier, F77).
    LEGACY `-a`/`_v2` tokens are too generic to strip from prose: they are
    removed only before a file extension or inside a LaTeX reference command's
    brace-group arguments. A seven-character hex ending stays ordinary text.
    """
    alts = [re.escape(str(t).encode()) for t in sorted(set(tokens), key=len, reverse=True)
            if t and not DOCHASH_TOKEN_RE.match(str(t))]
    legacy = (rb"[-_](?:" + b"|".join(alts) + rb")") if alts else None
    # A remote URL is not a version-tokenized package file: its path segment
    # may happen to look like a token, and erasing it changed a distinct
    # external identifier (F77). Stash URLs, normalize local references, then
    # restore them byte-identically.
    # URLs may carry balanced parentheses (e.g. `Foo_(x)`): stash the whole URL
    # plus any trailing token, stopping at an unmatched `)` (F07).
    _urls, _chunks, _pos, _i = [], [], 0, 0
    _start_re = re.compile(rb"[A-Za-z][A-Za-z0-9+.-]*://")
    while True:
        _m = _start_re.search(data, _i)
        if _m is None:
            _chunks.append(data[_pos:]); break
        _j, _depth = _m.end(), 0
        while _j < len(data) and data[_j] not in b" \t\r\n\f\v\"'<>":
            if data[_j] == 40: _depth += 1
            elif data[_j] == 41:
                if _depth == 0: break
                _depth -= 1
            _j += 1
        if _j == _m.end(): _i = _m.end(); continue
        _chunks.append(data[_pos:_m.start()]); _urls.append(data[_m.start():_j])
        _chunks.append(b"\x00VIEWURL%d\x00" % (len(_urls) - 1)); _pos = _i = _j
    data = b"".join(_chunks)
    # The exact `-0x`+12-lowerhex spelling is unambiguous; an underscore,
    # upper-case X, 11/13-digit run or a longer hex run is not a token.
    data = re.sub(rb"-0x[0-9a-f]{12}(?![0-9A-Za-z_])", rb"", data)
    if legacy:
        data = re.sub(legacy + rb"(?=\.[A-Za-z][A-Za-z0-9]{0,9}\b)", rb"", data)
        cmd = re.compile(  # grammar = _TOKEN_REF_CMD_RE; optional args may brace
            rb"(\\(?:input|include|subfile|bibliography|bibliographystyle|addbibresource|"
            rb"includegraphics|lstinputlisting|inputminted|externaldocument|subimport|import)\b"
            rb"(?:[^{}\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*?)((?:\s*\{[^{}]*\})+)")

        def _args(m):
            inner = re.sub(legacy + rb"(?![0-9A-Za-z_])", rb"", m.group(2))
            return m.group(1) + inner

        data = cmd.sub(_args, data)
    for _i, _url in enumerate(_urls):
        data = data.replace(b"\x00VIEWURL%d\x00" % _i, _url)
    return data


def _content_token_from_digest(digest: str) -> str:
    """The 14-character content token: '0x' + the digest's first 12 hex digits.

    There is no a-f window rule any more: an all-digit prefix is a valid token,
    and leading zeros are preserved. Keep this algorithm identical to
    `paper-skills/paper-revise/scripts/revision_token.content_token_from_digest`
    -- the two implementations must derive the same token for the same package.
    """
    text = str(digest or "").strip().lower()
    if not text:
        return ""
    return "0x" + text[:12]


def revision_token_for_dir(dirp: Path) -> dict:
    """{'token','files','tokens_seen','consistent','notes'} for one package dir."""
    files = _payload_files_of_dir(dirp)
    tokens = []
    named = []                                  # (rel path, filename token or None)
    for p in files:
        rel = p.relative_to(dirp).as_posix()
        m = DOC_TOKEN_RE.search(p.stem)
        token = m.group(0)[1:] if m else None
        if token:
            tokens.append(token)
        named.append((rel, token))
    digs = []
    unreadable = []
    for p in files:
        try:
            if p.stat().st_size > MAX_PAYLOAD_BYTES:
                # A multi-gigabyte payload file must fail cheaply, not be read
                # whole (twice) by the hash/normalizer (F10).
                unreadable.append(f"{p.relative_to(dirp).as_posix()}: over the "
                                  f"{MAX_PAYLOAD_BYTES // (1024 * 1024)} MiB payload budget")
                continue
            digs.append(hashlib.sha256(_normalize_version_refs(
                read_regular_file(p), tokens)).hexdigest())
        except OSError as e:
            unreadable.append(f"{p.relative_to(dirp).as_posix()}: {e.strerror or e}")
            continue
    if not digs:
        notes = ["no payload file could be read"]
        if unreadable:
            # Distinguish an EMPTY package from a fully unreadable one: the old
            # return discarded the per-file detail, so both hashed the same (F059).
            notes.append(f"{len(unreadable)} payload file(s) could not be read: "
                         + "; ".join(unreadable[:5])
                         + (f" (+{len(unreadable) - 5} more)" if len(unreadable) > 5 else ""))
        return {"token": "", "files": 0, "tokens_seen": [], "consistent": False,
                "unreadable": list(unreadable), "notes": notes}
    token = _content_token_from_digest(
        hashlib.sha256("\n".join(sorted(digs)).encode("utf-8")).hexdigest())
    # The READ-ONLY raw-data directory keeps the ORIGINAL file names: any version
    # token a name inside it carries belongs to the run that produced the source
    # corpus, never to this package, so it is not this package's naming evidence.
    # The token VALUE above is deliberately still computed over every payload
    # file (the raw data included), so it stays equal to what the agents compute
    # with paper-revise/scripts/revision_token.py.
    _submitted_only = _package_carries_submitted_docs(dirp)
    hex_tokens = sorted({t for rel, t in named
                         if t and DOCHASH_TOKEN_RE.match(t) and not is_evidence_rel(rel)})
    doc_hex_tokens = sorted({t for rel, t in named
                             if t and DOCHASH_TOKEN_RE.match(t)
                             and not is_evidence_rel(rel)
                             and Path(rel).suffix.lower() in EDITABLE_DOC_EXTS
                             and Path(rel).suffix.lower() != ".csv"
                             and not any(part in ("code", "figures")
                                         for part in Path(rel).parts[:-1])
                             and _token_doc_in_scope(dirp, rel, _submitted_only)})
    # The naming rule is about editable manuscript DOCUMENTS, not data files:
    # a CSV measurement table may legitimately carry a token-looking row id.
    # `doc_hex_tokens` is therefore the naming evidence; `hex_tokens` remains
    # the diagnostic list of every token-looking payload name.
    consistent = bool(doc_hex_tokens) and all(t == token for t in doc_hex_tokens)
    notes = []
    if unreadable:
        notes.append(f"{len(unreadable)} payload file(s) could not be read and are EXCLUDED "
                     f"from the content hash: {'; '.join(unreadable[:3])}"
                     + (f" (+{len(unreadable) - 3} more)" if len(unreadable) > 3 else ""))
    if not hex_tokens:
        notes.append("no 0x+12-hex token in any payload filename (legacy letter tokens, "
                     "or none applied yet)")
    elif not consistent:
        notes.append(f"filename token(s) {hex_tokens} do not match the content-derived token "
                     f"{token}")
    return {"token": token, "files": len(files),
            "tokens_seen": sorted({t for rel, t in named if t and not is_evidence_rel(rel)}),
            "hex_tokens": hex_tokens, "doc_hex_tokens": doc_hex_tokens,
            "consistent": consistent, "notes": notes}


TOKENABLE_DOC_EXTS = tuple(e for e in EDITABLE_DOC_EXTS if e != ".csv")
_TOKEN_TEXT_EXTS = (".tex", ".ltx", ".bib", ".md", ".txt", ".json", ".csv")
_TOKEN_PACKAGE_READMES = {"readme.md", "readme.txt", "readme",
                             "requirements.txt", "license.txt", "notice.txt",
                             "license.md", "notice.md", "contributing.md",
                             "code_of_conduct.md", "security.md", "authors.md",
                             "contributors.md", "authors.txt", "contributors.txt"}


def _tokenized_doc_name(name: str, token: str) -> str:
    """A document basename carrying `token` in its one trailing version slot."""
    p = Path(name)
    m = DOC_TOKEN_RE.search(p.stem)
    stem = (p.stem[:m.start()] if m else p.stem) + "-" + token
    return stem + p.suffix


def _tokenized_aux_name(name: str, token: str) -> str:
    """A tracking auxiliary whose document stem carries `token`."""
    m = TRACKING_AUX_NAME_RE.search(name)
    if not m:
        return name
    base, suffix = name[:m.start()], name[m.start():]
    tm = DOC_TOKEN_RE.search(base)
    new_base = (base[:tm.start()] if tm else base) + "-" + token
    return new_base + suffix


def _token_path_has_shared_inode(p: Path) -> bool:
    """True when `p` has another hard link (possibly outside the package).

    Renaming the package entry is harmless, but rewriting a text file would
    write through the shared inode; evidence must stay read-only.
    """
    try:
        return p.stat().st_nlink > 1
    except OSError:
        return True


def _token_path_has_symlink_parent(dirp: Path, p: Path) -> bool:
    """True when `p` is reached through a symlinked directory below `dirp`.

    The token pass RENAMES and REWRITES package files. `_iter_tree_files` can
    follow directory links (the read-only token hash does), so without this
    guard a package containing a link to an evidence area or any outside
    directory could have files renamed/written through it.
    """
    try:
        rel = p.relative_to(dirp)
    except ValueError:
        return True
    cur = dirp
    for part in rel.parts[:-1]:
        cur = cur / part
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
    try:
        root_real = dirp.resolve()
        path_real = p.resolve()
    except (OSError, RuntimeError):
        return True
    # Windows junctions are not always reported by `is_symlink`; the resolved
    # path check also closes that gap and any other link spellings.
    return path_real == root_real or root_real not in path_real.parents


_TOKEN_REF_COMMANDS = (
    "input|include|subfile|bibliography|bibliographystyle|addbibresource|"
    "includegraphics|lstinputlisting|inputminted|externaldocument|subimport|import")
# The extension a reference command's base name may omit. An extensionless
# argument is only matched against a renamed file with one of these suffixes,
# so `\input{main}` can never be repointed at a renamed `main.md`.
_TOKEN_REF_EXTS = {
    "input": (".tex", ".ltx"), "include": (".tex", ".ltx"),
    "subfile": (".tex", ".ltx"), "import": (".tex", ".ltx"),
    "subimport": (".tex", ".ltx"), "externaldocument": (".tex", ".ltx"),
    "bibliography": (".bib",), "addbibresource": (".bib",),
    "bibliographystyle": (".bst",),
    "includegraphics": (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg",
                        ".tif", ".tiff"),
    "lstinputlisting": (".tex", ".ltx", ".txt", ".py", ".r", ".m", ".csv"),
    "inputminted": (".py", ".r", ".m", ".tex", ".txt", ".json", ".csv"),
}
_TOKEN_REF_CMD_RE = re.compile(
    # Optional [...] arguments are part of the command PREFIX, not of the
    # brace-group list: `\addbibresource[location={local}]{refs}` used to make
    # `{local}` group 0, so the real `{refs}` was never rewritten (F36). One
    # level of nested brackets is allowed (`language={[LaTeX]TeX}`).
    r"(\\(?P<cmd>" + _TOKEN_REF_COMMANDS + r")\b"
    r"(?:[^{}\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*?)"
    r"(?P<args>(?:\s*\{[^{}]*\})+)")
_TOKEN_REF_GROUP_RE = re.compile(r"\{([^{}]*)\}")


def _token_pkg_rel(value) -> str:
    """A package-relative POSIX path, normalised ('' for the root)."""
    text = str(value or "").replace("\\", "/").strip()
    if not text:
        return ""
    text = posixpath.normpath(text)
    while text.startswith("./"):
        text = text[2:]
    return "" if text == "." else text


def _token_text_payload_files(dirp: Path):
    """(path, package-relative path) for every text file the pass may rewrite."""
    dirp = Path(dirp)
    for p in _iter_tree_files(dirp, follow_dir_links=True):
        if (p.is_symlink() or not p.is_file()
                or _token_path_has_symlink_parent(dirp, p)
                or _token_path_has_shared_inode(p)
                or p.suffix.lower() not in _TOKEN_TEXT_EXTS):
            continue
        rel = p.relative_to(dirp).as_posix()
        if is_evidence_rel(rel) or any(part == "work" for part in Path(rel).parts[:-1]):
            continue
        yield p, rel


def _snapshot_token_text_files(dirp: Path) -> dict:
    """Byte images of every text file the reference pass may rewrite.

    The rollback path used to restore names only; a rewrite that ran before a
    failed content-token check left the rewritten bytes on disk (F05/F06).
    """
    snap = {}
    for p, rel in _token_text_payload_files(dirp):
        try:
            snap[rel] = (read_regular_file(p, max_bytes=MAX_JSON_BYTES),
                         stat.S_IMODE(p.stat().st_mode))
        except OSError:
            continue
    return snap


def _restore_token_text_files(dirp: Path, snapshot: dict) -> None:
    """Put back the snapshotted bytes and modes after their names rolled back."""
    for rel, snap_val in snapshot.items():
        if isinstance(snap_val, tuple) and len(snap_val) == 2:
            data, _mode = snap_val
        else:
            data, _mode = snap_val, None
        p = Path(dirp) / rel
        try:
            if (p.is_file() and not p.is_symlink()
                    and read_regular_file(p, max_bytes=MAX_JSON_BYTES) == data):
                if _mode is not None:
                    with contextlib.suppress(OSError):
                        p.chmod(_mode)
                continue
            with contextlib.suppress(OSError):
                p.chmod(p.stat().st_mode | 0o200)
            write_bytes_atomic(p, data)
            if _mode is not None:
                with contextlib.suppress(OSError):
                    p.chmod(_mode)
        except OSError:
            continue


def _rewrite_token_refs(dirp: Path, renames: dict) -> None:
    r"""Repoint text references from the old names to the tokenized names.

    The naming pass is only useful if `\input{}`/`\includegraphics{}`/
    `\addbibresource{}` and the stage's own JSON ledgers name the files that
    actually exist. Binary documents are never re-read; only text files.

    A reference is rewritten only when its resolved PATH is one of the files
    that was actually renamed. Replacing a bare stem as an unbounded substring
    used to corrupt `main-supp` into `main-<T>-supp-<T>`, repoint
    `\input{code/main.tex}` although `code/main.tex` had not been renamed, and
    invent a new name for an unrenamed `main-fig.pdf` (F02). Both the command
    argument pass and the whole-text pass therefore split the directory prefix
    from the base and match complete paths.
    """
    dirp = Path(dirp)
    old_exact = {}
    old_noext = {}
    old_basename = {}
    for old, new in renames.items():
        old_rel = _token_pkg_rel(old)
        new_rel = _token_pkg_rel(new)
        if not old_rel or not new_rel or old_rel == new_rel:
            continue
        old_exact[old_rel] = new_rel
        old_path = Path(old_rel)
        if old_path.suffix:
            old_noext.setdefault(old_path.with_suffix("").as_posix(), []).append(
                (old_rel, new_rel))
        old_basename.setdefault(old_path.name, []).append((old_rel, new_rel))
    if not old_exact:
        return

    def _find(arg: str, tf_rel: str, cmd: str, dir_prefix: str = ""):
        """(old_rel, new_rel) when `arg` names a renamed file from `tf_rel`."""
        raw = (dir_prefix or "") + str(arg or "")
        raw = raw.replace("\\", "/").strip()
        if not raw or raw.startswith("/") or "://" in raw:
            return None
        raw = posixpath.normpath(raw)
        if raw in ("", "."):
            return None
        tf_dir = Path(tf_rel).parent.as_posix()
        candidates = []
        for base in ("", "" if tf_dir in ("", ".") else tf_dir):
            cand = posixpath.normpath(posixpath.join(base, raw)) if base else raw
            while cand.startswith("./"):
                cand = cand[2:]
            if cand and cand not in candidates:
                candidates.append(cand)
        exts = _TOKEN_REF_EXTS.get(cmd, ())
        for cand in candidates:
            if cand in old_exact:
                return cand, old_exact[cand]
            if Path(cand).suffix:
                # An explicit extension that did not match exactly is a
                # different file, not a rename candidate.
                continue
            for old_rel, new_rel in old_noext.get(cand, ()):
                if not exts or Path(old_rel).suffix.lower() in exts:
                    return old_rel, new_rel
        return None

    def _rewrite_arg(arg: str, tf_rel: str, cmd: str, dir_prefix: str = "") -> str:
        found = _find(arg, tf_rel, cmd, dir_prefix)
        stripped = str(arg or "").strip()
        if not found or not stripped:
            return arg
        old_rel, new_rel = found
        prefix, sep, base = stripped.replace("\\", "/").rpartition("/")
        new_base = Path(new_rel).name
        if not Path(base).suffix:
            new_base = Path(new_base).stem
        return prefix + sep + new_base

    def _rewrite_comma_list(text: str, tf_rel: str, cmd: str) -> str:
        out = []
        for part in str(text or "").split(","):
            token = part.strip()
            if not token:
                out.append(part)
                continue
            new = _rewrite_arg(token, tf_rel, cmd)
            if new == token:
                out.append(part)
                continue
            lead = part[:len(part) - len(part.lstrip())]
            trail = part[len(part.rstrip()):]
            out.append(lead + new + trail)
        return ",".join(out)

    def _command_pass(text: str, tf_rel: str) -> str:
        def _repl(m):
            cmd = m.group("cmd").lower()
            groups = _TOKEN_REF_GROUP_RE.findall(m.group("args"))
            if not groups:
                return m.group(0)
            first = groups[0]
            rewritten = []
            for idx, group in enumerate(groups):
                if cmd in ("import", "subimport", "inputminted"):
                    # The FILE is the second brace group; the first is the
                    # directory (import) or the language (inputminted).
                    if idx == 1:
                        rewritten.append(_rewrite_arg(
                            group, tf_rel, cmd,
                            dir_prefix=first if cmd in ("import", "subimport") else ""))
                    else:
                        rewritten.append(group)
                elif cmd in ("bibliography", "addbibresource"):
                    rewritten.append(_rewrite_comma_list(group, tf_rel, cmd))
                elif idx == 0:
                    rewritten.append(_rewrite_arg(group, tf_rel, cmd))
                else:
                    rewritten.append(group)
            it = iter(rewritten)
            args = _TOKEN_REF_GROUP_RE.sub(
                lambda mm: "{" + next(it) + "}", m.group("args"))
            return m.group(1) + args
        return _TOKEN_REF_CMD_RE.sub(_repl, text)

    def _whole_text_pass(text: str, tf_rel: str) -> str:
        # Replace the longest basename first; the boundaries and the resolved
        # path check keep a sibling (`main-supp.tex`) and a same-named file in
        # another directory (`code/main.tex`) out of the rewrite.
        _tf_dir = posixpath.dirname(tf_rel)
        for old_rel, new_rel in sorted(
                old_exact.items(), key=lambda item: len(Path(item[0]).name),
                reverse=True):
            old_name = Path(old_rel).name
            new_name = Path(new_rel).name
            if old_name == new_name or old_name not in text:
                continue
            pattern = re.compile(
                r"(?<![A-Za-z0-9_.-])((?:[A-Za-z0-9_.\-]+/)*)"
                + re.escape(old_name) + r"(?![A-Za-z0-9_.-])")

            def _repl(m):
                prefix = m.group(1)
                candidate = _token_pkg_rel(prefix + old_name)
                if not prefix:
                    # A bare reference resolves against the referring file's
                    # own directory first. If that directory carries its own
                    # same-named (unrenamed) file, do not rewrite it to the
                    # renamed file in another directory (F49).
                    _sibling = posixpath.normpath(
                        posixpath.join(_tf_dir, old_name)
                        if _tf_dir else old_name)
                    if _sibling in old_exact:
                        return Path(old_exact[_sibling]).name
                    if _sibling != old_name:
                        try:
                            _sib_path = dirp / _sibling
                            if _sib_path.exists() and _sib_path.name == old_name:
                                return m.group(0)
                        except OSError:
                            pass
                if candidate in old_exact:
                    return prefix + new_name
                if not prefix and len(old_basename.get(old_name) or []) == 1:
                    return new_name
                return m.group(0)

            text = pattern.sub(_repl, text)
        return text

    for p, rel in _token_text_payload_files(dirp):
        try:
            raw = read_regular_file(p, max_bytes=MAX_JSON_BYTES)
        except OSError:
            continue
        # surrogateescape round-trips arbitrary bytes: a Latin-1 byte is never
        # replaced by U+FFFD, so a file we do not actually rewrite stays
        # byte-identical even when its reference is repointed (F05).
        text = raw.decode("utf-8", "surrogateescape")
        # External URLs are identifiers, not package paths: the name pass used
        # to rewrite `https://example.org/pkg/main.tex` and thereby change the
        # content token (F005). Hold every URL out of all replacements.
        work, urls = _stash_view_urls(text)
        # Rewrite the COMMAND ARGUMENTS first: a full-name pass before this one
        # produced `main-<token>-<token>.tex`, because the already-tokenized
        # argument still contained the old stem (F005).
        work = _command_pass(work, rel)
        work = _whole_text_pass(work, rel)
        work = _restore_view_markers(work, urls, "\ue000", "\ue001", _VIEW_URL_MARKER_RE)
        try:
            new_raw = work.encode("utf-8", "surrogateescape")
        except UnicodeEncodeError:
            continue
        if new_raw != raw:
            # A tracking/staged package may inherit 0444 from its source; the
            # orchestrator owns this auxiliary and must be able to repoint it,
            # then restore its original mode (F58).
            try:
                _orig_mode = stat.S_IMODE(p.stat().st_mode)
            except OSError:
                _orig_mode = None
            with contextlib.suppress(OSError):
                p.chmod(p.stat().st_mode | 0o200)
            write_bytes_atomic(p, new_raw)
            if _orig_mode is not None:
                with contextlib.suppress(OSError):
                    p.chmod(_orig_mode)


def apply_revision_token_to_dir(dirp: Path) -> dict:
    """Re-apply the content-derived 0x+12-hex token to an accepted package.

    The revision/revision-repair agents are asked to apply the token, but a
    bounded repair that edits bytes in place often leaves the PRE-repair token
    on every filename: the `neohet-to18` 2026-11-29 repair had
    `revised_prerepair/` and `revised/` both carrying an old token while the
    post-repair content token had changed. A stale token is not a content
    edit, but it makes the pre/post packages look identical and lets a stale
    name travel into the judged candidate. This pass makes the post-repair
    package's naming truthful.

    Only editable manuscript documents and their tracking auxiliaries are
    renamed; the package README, code/artwork, data tables, evidence areas and
    `work/` scratch are not. The original token is replaced or the content
    token appended, then text references and the repair ledger are repointed.
    A document that needs a rename but is reached through a symlinked directory
    or shares a hard-linked inode is refused instead of being written through.
    The result is verified: the post-rename content token must equal the token
    that was applied and every editable document must carry it. Returns
    `{ok, token, renames, error}`.
    """
    dirp = Path(dirp)
    if not dirp.is_dir() or dirp.is_symlink():
        return {"ok": False, "token": "", "renames": {}, "error": "the package directory is missing or a symlink"}
    info = revision_token_for_dir(dirp)
    token = str(info.get("token") or "")
    if not token:
        return {"ok": False, "token": "", "renames": {},
                "error": "the package has no content-derived revision token"}
    renames = {}
    blocked = []
    # Scope the naming to what a person actually hands over: every path with a
    # `submi*` component (a `submission/` directory selects its whole subtree)
    # and their tracking auxiliaries. Non-submitted content keeps its stable
    # name -- the corpus digest already identifies the bytes, and a token on it
    # only churns the evidence areas a reviewer reads.
    _submitted_only = _package_carries_submitted_docs(dirp)

    def _in_scope(rel: str) -> bool:
        return _token_doc_in_scope(dirp, rel, _submitted_only)

    for p in _payload_files_of_dir(dirp):
        rel = p.relative_to(dirp).as_posix()
        if is_evidence_rel(rel) or not is_tokenizable_package_doc(rel):
            continue
        if not _in_scope(rel):
            continue
        new_name = _tokenized_doc_name(p.name, token)
        if new_name == p.name:
            continue
        if (p.is_symlink() or not p.is_file()
                or _token_path_has_symlink_parent(dirp, p)
                or _token_path_has_shared_inode(p)):
            blocked.append(rel)
            continue
        renames[rel] = (p.parent / new_name).relative_to(dirp).as_posix()
    for p in _iter_tree_files(dirp, follow_dir_links=True):
        rel = p.relative_to(dirp).as_posix()
        if is_evidence_rel(rel) or any(part == "work" for part in Path(rel).parts[:-1]):
            continue
        if any(part in ("code", "figures") for part in Path(rel).parts[:-1]):
            # The auxiliary loop applies the SAME naming boundary as
            # is_tokenizable_package_doc: a `.tracking-*`/`.logging-*` file
            # under code/ or figures/ is package content, not a manuscript
            # auxiliary, and must keep its name (F07).
            continue
        if (not _in_scope(rel)
                or not TRACKING_AUX_NAME_RE.search(p.name)
                or p.name.lower() in _TOKEN_PACKAGE_READMES
                or is_bookkeeping_name(p.name)
                or is_author_to_complete_readme_name(p.name)):
            continue
        new_name = _tokenized_aux_name(p.name, token)
        if new_name == p.name:
            continue
        if (p.is_symlink() or not p.is_file()
                or _token_path_has_symlink_parent(dirp, p)
                or _token_path_has_shared_inode(p)):
            blocked.append(rel)
            continue
        renames[rel] = (p.parent / new_name).relative_to(dirp).as_posix()
    if blocked:
        return {"ok": False, "token": token, "renames": {},
                "error": ("the naming pass refuses to rename linked or hard-linked "
                          "package files: " + ", ".join(sorted(blocked)[:6]))}
    if not renames:
        return {"ok": True, "token": token, "renames": {}, "error": ""}
    sources = set(renames)
    destinations = list(renames.values())
    if len(set(destinations)) != len(destinations):
        return {"ok": False, "token": token, "renames": {},
                "error": "two documents would receive the same tokenized name"}
    for rel in destinations:
        if (dirp / rel).exists() and rel not in sources:
            return {"ok": False, "token": token, "renames": {},
                    "error": f"the tokenized name {rel} already exists"}
    # Two-phase rename: a destination may itself be another source name.
    staged = {}
    moved = []
    # The rollback contract covers BYTES as well as names: the reference pass
    # may rewrite several files before a failure or a changed content token is
    # detected, and restoring only the names left the rewritten bytes behind
    # (F05/F06).
    snapshot = _snapshot_token_text_files(dirp)

    def _rollback_renames() -> None:
        """Undo a failed naming pass (names AND text-reference bytes)."""
        for rel, new_rel in reversed(moved):
            with contextlib.suppress(OSError):
                os.replace(dirp / new_rel, dirp / rel)
        _restore_token_text_files(dirp, snapshot)

    try:
        for i, rel in enumerate(sorted(sources)):
            src = dirp / rel
            tmp = src.with_name(f".token-tmp-{i}-{src.name}")
            if tmp.exists():
                raise OSError(f"temporary token name already exists: {tmp.name}")
            os.replace(src, tmp)
            staged[rel] = tmp
        for rel, new_rel in renames.items():
            # Do NOT pop before the replace succeeds: a failed move would lose
            # the staged entry and the restore loop below could not put it back.
            os.replace(staged[rel], dirp / new_rel)
            del staged[rel]
            moved.append((rel, new_rel))
    except OSError as e:
        # Put back anything still staged AND every destination already moved:
        # leaving those renamed while returning `ok=False, renames:{}` claimed
        # nothing was applied (F63).
        for rel, new_rel in reversed(moved):
            with contextlib.suppress(OSError):
                os.replace(dirp / new_rel, dirp / rel)
        for rel, tmp in staged.items():
            with contextlib.suppress(OSError):
                os.replace(tmp, dirp / rel)
        return {"ok": False, "token": token, "renames": {},
                "error": f"token rename failed: {e}"}
    try:
        _rewrite_token_refs(dirp, renames)
    except (OSError, RuntimeError) as e:
        # A read-only directory/full disk must not escape the documented
        # `{ok, token, renames, error}` contract after the names were moved:
        # restore the names and the pre-pass bytes, then report the failure
        # (F06).
        _rollback_renames()
        return {"ok": False, "token": token, "renames": {},
                "error": f"token reference rewrite failed: {e}"}

    after = revision_token_for_dir(dirp)
    if str(after.get("token") or "") != token:
        # The renames are already on disk: returning `renames: {}` while
        # leaving the package renamed made the caller believe nothing was
        # applied (F005). Restore the pre-pass names and references.
        _rollback_renames()
        return {"ok": False, "token": token, "renames": {},
                "error": (f"the content token changed during the naming pass "
                          f"({token} -> {after.get('token')}); the names were applied to "
                          f"a package whose bytes changed")}
    if after.get("doc_hex_tokens") and set(after["doc_hex_tokens"]) != {token}:
        _rollback_renames()
        return {"ok": False, "token": token, "renames": {},
                "error": (f"not every editable document carries {token}: "
                          f"{after.get('doc_hex_tokens')}")}
    return {"ok": True, "token": token, "renames": renames, "error": ""}


def _record_revision_token(rec: dict, dirp: Path, warns: list,
                           errs: list = None, pipeline_changed: bool = False) -> None:
    """Record a package's content-hash version token.

    A package that carries no 0x+12-hex token (a legacy letter/digit name, or
    an agent that has not applied the naming rule) is recorded as-is WITHOUT a
    warning: older conventions stay readable. A filename token that CONTRADICTS
    the content-derived token is a real inconsistency; it is a stage ERROR when
    the caller can fail and more than one editable-document token survived (a
    stale pre-revision copy), otherwise a warning.
    """
    try:
        info = revision_token_for_dir(dirp)
    except OSError as e:                                          # noqa: BLE001
        warns.append(f"revision token could not be computed: {e}")
        return
    rec["revision_token"] = info
    if info.get("token") and info.get("doc_hex_tokens") and not info.get("consistent"):
        if pipeline_changed:
            msg = (f"revision token: filename token(s) {info['tokens_seen']} vs the "
                   f"content-derived token {info['token']} -- the orchestrator's OWN format "
                   f"normalization rewrote a document after the token was applied (see the "
                   f"run's FORMAT_FIX artifact); the delivered bytes are the ones with token "
                   f"{info['token']}. Re-apply the token after normalization, or treat this "
                   f"as a pipeline-side naming note")
        else:
            msg = (f"revision token mismatch: filename token(s) {info['tokens_seen']} vs the "
                   f"content-derived token {info['token']} -- the package was edited after its "
                   f"token was applied, or a token was copied from another package")
        # More than one revision token on EDITABLE DOCUMENTS is never a naming
        # nuisance: it means the same document family travelled twice (a stale
        # pre-revision copy plus the renamed copy). That is exactly the
        # NeoHeteroclitic 2026-10-17 package: two name families matched the
        # submitted set and would both reach the journal. A warning let the
        # stage pass; the naming contract says ONE copy of each document, so
        # this is a stage error whenever the caller can fail.
        if errs is not None and len(info.get("doc_hex_tokens") or []) > 1:
            errs.append(msg + "; the package carries more than one revision token on editable "
                        "documents, so at least one stale copy survived -- keep the current "
                        "copy and remove the old one")
        else:
            warns.append(msg)


def recorded_content_fingerprint(ctx: Ctx, r: int, vid: str):
    """The fingerprint recorded when the version was produced (no I/O)."""
    if vid == ORIGINAL_ID:
        return working_original_fingerprint(ctx)
    if is_fresh_vid(vid):
        return _resolved_fresh_fingerprint(
            ctx, r, vid, (ctx.run(rid_for_fresh(r, vid)) or {}).get("content_fingerprint"))
    return _resolved_pin_fingerprint(ctx, r, find_pin(ctx, vid))


def effective_content_fingerprint(ctx: Ctx, r: int, vid: str) -> str:
    """Recorded fingerprint, or a live one for roots created before this field."""
    fp = recorded_content_fingerprint(ctx, r, vid)
    if fp:
        return fp
    try:
        return corpus_content_fingerprint(ctx, r, vid)
    except OSError:
        return ""


def recorded_version_digest(ctx: Ctx, r: int, vid: str):
    """The digest recorded when the version's run/pin completed.

    `original` is the one exception: `working_original_digest` resolves it under
    the corpus rule (live when the working original is on disk, recorded
    otherwise). Every other version answers from its run or pin record.
    """
    if vid == ORIGINAL_ID:
        return working_original_digest(ctx)
    if vid == CHAMPION_REPAIRED_ID:
        rec = ctx.run(rid_champion_repair(r)) or {}
        return resolve_recorded_corpus_digest(
            ctx, r, vid, rec.get("corpus_digest"), rec.get("corpus_rule_version"))
    if is_fresh_vid(vid):
        rec = ctx.run(rid_for_fresh(r, vid))
        return _resolved_fresh_digest(ctx, r, vid, (rec or {}).get("corpus_digest"))
    return _resolved_pin_digest(ctx, r, find_pin(ctx, vid))


def build_corpus_dir(ctx: Ctx, r: int, vid: str, dst: Path) -> None:
    """Materialize a version's corpus into dst (same order as corpus_manifest).

    Pinned/published copies are stripped of the pipeline's own bookkeeping: the
    agent that wrote the version also wrote those reports, so they are not
    evidence a judge may weigh and their presence differs between labels (see
    CORPORA_STRIP_BOOKKEEPING). The run's own sandbox keeps them.

    Metadata (mtimes, modes, attributes) is PRESERVED: these copies are not
    handed to a judge -- the judge gets an anonymized view instead
    (build_judge_view) -- so nothing here needs equalizing, and the author's/
    agent's own file metadata survives into the pin, the published winner and
    the next round's base.
    """
    manifest = corpus_manifest(ctx, r, vid)
    _unreadable = sorted(k for k, d in (manifest.get("files") or {}).items()
                         if d == "<unreadable>")
    _gaps = list(manifest.get("unreadable_dirs") or [])
    if _unreadable or _gaps:
        # copy_into would raise a raw PermissionError mid-copy (and leave a
        # partial destination): report the damaged corpus by name and leave no
        # half-materialized tree (F086).
        _what = (("unreadable file(s): " + ", ".join(_unreadable[:5])) if _unreadable
                 else "") + (("; " if _unreadable and _gaps else "")
                             + ("unreadable directory(s): " + ", ".join(_gaps[:5]))
                             if _gaps else "")
        raise RuntimeError(f"cannot materialize corpus {vid} (round {r}): {_what}; "
                           f"repair permissions on the source and retry")
    try:
        for src, prefix, excluded in corpus_sources(ctx, r, vid):
            if not src.is_dir():
                continue
            target = dst / prefix.rstrip("/") if prefix else dst
            copy_into(src, target, exclude_top=excluded, skip_aux=True,
                      strip_bookkeeping=True, root=ctx.root)
    except OSError as e:
        rmtree_force(dst, ignore_errors=True)
        raise RuntimeError(f"cannot materialize corpus {vid} (round {r}): {e}; the "
                           f"partial destination was removed") from e


def corpus_files_for_view(ctx: Ctx, r: int, vid: str) -> list:
    """[(corpus-relative path, source path)] of a version, judge-view rules.

    Applies the filters build_corpus_dir() applies (auxiliaries and the pipeline's
    bookkeeping are dropped, the process scratch is excluded, and a later source
    overrides an earlier one for the same relative path) PLUS the judge-only rule
    of corpus_dir_view_files(): every derived output whose editable source is in
    the package goes as well -- the build by-products (a view is the one place
    where even READING a build log, with its absolute paths, build date, tool and
    machine names, would be a provenance leak) and the renderings the judge can
    compile itself (a .bbl of a shipped .bib, a PDF of a shipped .docx/.tex), so
    the judge compares sources. Every DOCUMENT of the pin is still in the view.
    """
    sources = corpus_sources(ctx, r, vid)
    overrides = corpus_source_overrides(sources)
    out, seen = [], set()
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir():
            continue
        for rel, p in corpus_dir_view_files(src, owner_root=ctx.root,
                                            exclude_top=excluded):
            if excluded and rel.split("/", 1)[0] in excluded:
                continue
            key = prefix + rel
            if key in overrides[i] or key in seen:
                continue
            seen.add(key)
            out.append((key, p))
    return out


def corpus_dir_view_files(dirp: Path, owner_root: Path = None,
                          exclude_top=CORPUS_EXCLUDE_TOP) -> list:
    """[(relative path, path)] for one directory under the judge-view rules.

    Slightly narrower than the corpus `build_corpus_dir()` materializes, because
    the judge is the one party that may not even READ what the corpus carries:
    difference-tracking auxiliaries (see TRACKING_AUX_NAME_RE), the pipeline's
    own bookkeeping/report files (`CORPORA_STRIP_BOOKKEEPING`), the SOURCE's own
    process-scratch exclusion set (`exclude_top`, `CORPUS_EXCLUDE_TOP` --
    `work/` -- by default) and every derived output whose editable source is in
    the package (see `_is_view_excluded_file()`: a
    `.log`/`.fls` records the build machine's paths and dates in its CONTENT, a
    version an agent went over loses the whole by-product set so its PRESENCE
    would say which package was worked on, and a `.bbl`/`.pdf` that can be
    compiled from a shipped `.bib`/`.docx`/`.tex` is redundant next to its
    source) never reach a judge view -- so a judge cannot score or infer anything
    from an auxiliary file, a changelog, a ledger, a build log or a rendering.

    `exclude_top` is threaded from the SOURCE (`corpus_sources`): a source with
    no scratch set (the original, the a1 base, a pin) must not lose a file the
    digest and the pin carry, or the judged corpus is a strict subset of the
    scored one (F108).

    `owner_root` is the run root that owns the copy. Passing it makes an
    evidence-area link follow only when it is THIS root's canonical
    `<root>/non-revised/<area>` link; without it an outside tree shaped like
    `.../non-revised/raw-data` was followed into the judge view (F27).
    """
    out = []
    if _symlinked_source_root_refused(dirp, owner_root):
        return out
    gaps = []
    entries = _iter_tree_files(dirp, follow_dir_links=True, owner_root=owner_root,
                               gaps=gaps)
    if gaps:
        # Fail closed for judge materialization: a partial view must never be
        # built and scored as if the unreadable subtree did not exist (F059).
        raise RuntimeError(
            f"cannot materialize a judge view of {dirp}: {len(set(gaps))} "
            f"unreadable director{'y' if len(set(gaps)) == 1 else 'ies'} "
            f"({', '.join(sorted(set(gaps))[:4])})")
    siblings = {}
    for p in entries:
        siblings.setdefault(p.parent, []).append(p.name)
    for p in entries:
        if _is_view_excluded_file(p.name, siblings.get(p.parent, ())):
            continue
        if is_bookkeeping_name(p.name):
            continue
        rel = p.relative_to(dirp).as_posix()
        if excluded_corpus_component(rel, exclude_top):
            continue
        if is_disabled_evidence_rel(rel):
            # An inert `<evidence>.disabled/` area is neither submission content
            # nor readable evidence: it must never reach a judge view.
            continue
        out.append((rel, p))
    return out


def content_multiset(paths) -> list:
    """Sorted multiset of file-content digests under the given directories."""
    files = []
    for root in paths:
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if p.is_file():
                files.append(p)
    return sorted(sha256_files(files, on_error="<unreadable>"))


def judge_view_digest(judge_view: Path) -> list:
    """(relative path, content digest) for every file of a materialized view.

    A content MULTISET is path-blind: two files swapped between anonymous names
    kept the same digest, so a tampered view could be reused (F-015). The
    relative path is part of the identity.
    """
    out = []
    if judge_view.is_symlink():
        # A symlinked view root is not a materialized view; a sentinel keeps it
        # from comparing EQUAL to an empty real view.
        return [(".", "<symlink-view>")]
    if not judge_view.is_dir():
        return out
    for p in sorted(judge_view.rglob("*")):
        # A derived view is disposable: a planted file symlink or a chmod-000
        # entry must make the view compare UNEQUAL (so ensure_judge_view rebuilds
        # it), never raise out of run/decide/retry (F140). The sentinel is
        # impossible as a real hex digest, so a damaged entry can never match.
        if p.is_symlink():
            out.append((p.relative_to(judge_view).as_posix(), "<symlink>"))
            continue
        if p.is_dir():
            continue                      # a real directory is view structure
        if not p.is_file():
            out.append((p.relative_to(judge_view).as_posix(), "<non-regular>"))
            continue
        out.append((p.relative_to(judge_view).as_posix(),
                    sha256_files([p], on_error="<unreadable>")[0]))
    return sorted(out)


# ---- judge views: anonymous names, REWRITTEN references, SANITIZED metadata --
#
# Two things the raw rename pass got wrong, both fixed here:
#
#  1. A LaTeX package must stay COMPILABLE in the judge's sandbox. The view
#     renames every file and directory, so the text files that reference them
#     (\input/\include/\includegraphics/\addbibresource/\bibliography, build
#     scripts and \graphicspath entries) are rewritten to the anonymous names,
#     preserving the tree shape and therefore the relative paths.
#  2. Metadata is a bias channel: OOXML core/app/custom properties carry
#     author, company, application and creation/modification dates, tracked
#     changes and comments carry author/date attributes, zip entries carry
#     timestamps, and a PDF carries /Info (Producer, Creator, dates) and XMP.
#     The view strips/neutralizes all of those (PDF values are blanked in place,
#     keeping every byte offset valid; if a PDF's metadata is compressed or
#     unparsable the notes say so and the judge prompt still forbids using it).
VIEW_TEXT_EXTS = (".tex", ".ltx", ".bib", ".md", ".txt", ".rst", ".sh", ".py",
                  ".r", ".mk", ".cmake", ".toml", ".yml", ".yaml", ".json",
                  ".csv", ".tsv", ".cfg", ".ini",
                  # LaTeX support text: the view rewriter already sanitizes
                  # these and rewrites every command that names them, so they
                  # must take the text transform. Leaving them out made the
                  # unknown-container branch omit a custom class/package/style
                  # from the judge view and delete \documentclass/\usepackage/
                  # \bibliographystyle, so the view no longer built (F62).
                  ".sty", ".cls", ".bst",
                  # derived build text: they reference the same filenames, and a
                  # stale .bcf/.aux would break the next LaTeX build
                  ".aux", ".bcf", ".blg", ".out", ".log", ".bbl", ".toc",
                  ".lof", ".lot", ".nav", ".snm", ".vrb", ".xml",
                  # Plain-text evidence the neohet run lost from every judge
                  # view (F11): HTML reports and captured stdout/stderr.
                  ".html", ".htm", ".stdout", ".stderr", ".text")
VIEW_TEXT_NAMES = ("makefile", "gnumakefile", "cmakelists.txt", "latexmkrc")
VIEW_OOXML_EXTS = (".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".pptm")
VIEW_PDF_EXTS = (".pdf",)
# Some raster/vector formats need a separate anonymous export.
VIEW_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif",
                   ".webp", ".emf", ".wmf", ".heic", ".avif")
# RTF is a recognised editable manuscript source (VIEW_DERIVED_SOURCE_EXTS), so
# its `{\info ...}` author/company/title block must be neutralized too; a legacy
# binary `.doc` cannot be sanitized here and is a RECORDED anonymity gap instead
# of being copied silently (F135).
VIEW_RTF_EXTS = (".rtf",)
VIEW_LEGACY_DOC_EXTS = (".doc",)
VIEW_LATEX_TARGET_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".ps", ".svg")
# LaTeX source files are addressed WITHOUT their extension by \input,
# \include, \bibliography, \addbibresource and \subfile. Their stems must be
# rewritten too, or the renamed view cannot compile.
VIEW_LATEX_SOURCE_EXTS = (".tex", ".ltx", ".bib", ".sty", ".cls")
VIEW_FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
VIEW_FIXED_DATE = "2020-01-01T00:00:00Z"
_VIEW_EXPECT_CACHE = {}
_VIEW_EXPECT_LOCK = threading.Lock()
_VIEW_SANITIZE_CACHE = {}
_VIEW_SANITIZE_TOTAL = {"bytes": 0}
_VIEW_SANITIZE_MAX_ENTRIES = 256
_VIEW_SANITIZE_MAX_TOTAL = 256 * 1024 * 1024
# 64 MiB (the payload budget) keeps large raw-data plots PDFs cacheable: an
# 18-20 MiB PDF is sanitized once per process, not for every pass and view.
_VIEW_SANITIZE_MAX_FILE = 64 * 1024 * 1024


def _view_is_text(rel: str) -> bool:
    name = Path(rel).name
    return (Path(rel).suffix.lower() in VIEW_TEXT_EXTS
            or name.lower() in VIEW_TEXT_NAMES)


def _view_layout(files: list, r: int, vid: str, view_seed: str) -> tuple:
    """(dir_names, file_map) with the ORIGINAL random draws (same seed logic).

    The EVIDENCE areas are the one exception to the anonymous layout: their
    files keep an anonymized NAME but live under a stable, labeled directory
    (`evidence/raw-data/…`, `evidence/human-review-feedback/…`,
    `evidence/llm-review-feedback/…`) so a judge can tell producer evidence and
    review feedback from submission documents. The
    `human-review-feedback/original_submission/` child keeps its name too (it is
    the reviewer-visible manuscript, an input where present), while every
    other/deeper directory and every file name stays salted per view. The
    labels are identical in every view -- the areas are byte-identical inputs,
    so they carry no signal about which version is which.
    """
    rng = random.Random(f"judge-view|{view_seed}|{int(r)}|{vid}".encode("utf-8"))
    dirs = sorted({str(Path(rel).parent.as_posix()) for rel, _p in files
                   if str(Path(rel).parent.as_posix()) not in (".", "")})
    evidence_dirs = [d for d in dirs if evidence_area_of(d)]
    normal_dirs = [d for d in dirs if not evidence_area_of(d)]
    shuffled = normal_dirs[:]
    rng.shuffle(shuffled)
    dir_names = {d: f"d{i:02d}" for i, d in enumerate(shuffled, 1)}
    # A same-depth sibling must not get the same anonymous name: two evidence
    # subdirectories otherwise collapse to one view directory, and their files
    # (numbered per parent) overwrite each other. Index each anonymous segment
    # among the siblings under its real parent; ancestors are included even
    # when they hold no file directly, so an intermediate segment has an index
    # too. The labels stay identical in every view (evidence areas are
    # byte-identical inputs), so this leaks no cross-view correlation.
    evidence_tree = set(evidence_dirs)
    for d in evidence_dirs:
        segs = d.split("/")
        for i in range(2, len(segs)):
            evidence_tree.add("/".join(segs[:i]))
    siblings = {}
    for d in sorted(evidence_tree):
        siblings.setdefault(str(Path(d).parent.as_posix()), []).append(d)
    sibling_index = {d: i for kids in siblings.values()
                     for i, d in enumerate(kids, 1)}
    for d in evidence_dirs:
        top = evidence_area_of(d)
        area = RAW_DATA_DIR if top in RAW_DATA_DIRNAMES else top
        rest = d.split("/")[1:]
        parts = []
        cur = top
        for i, seg in enumerate(rest, 1):
            cur = f"{cur}/{seg}" if cur else seg
            if (i == 1 and top == HUMAN_FEEDBACK_DIR
                    and seg == ORIGINAL_SUBMISSION_DIRNAME):
                # Fixed, identical in every view: the judge must be able to tell
                # the reviewer-visible manuscript from a submission document.
                parts.append(ORIGINAL_SUBMISSION_DIRNAME)
            else:
                parts.append(f"s{sibling_index.get(cur, 1):02d}")
        dir_names[d] = "/".join([EVIDENCE_VIEW_ROOT, area] + parts)
    by_dir = {}
    for rel, src in files:
        parent = str(Path(rel).parent.as_posix())
        by_dir.setdefault(parent if parent != "." else "", []).append((rel, src))
    file_map = {}
    for parent, entries in sorted(by_dir.items()):
        order = entries[:]
        rng.shuffle(order)
        for i, (rel, _src) in enumerate(order, 1):
            new_dir = dir_names[parent] if parent else ""
            name = f"f{i:04d}{Path(rel).suffix}"
            file_map[rel] = f"{new_dir}/{name}" if new_dir else name
    return dir_names, file_map


def _latex_stem(rel: str) -> str:
    suffix = Path(rel).suffix
    return rel[:-len(suffix)] if suffix else rel


LATEX_REF_CMDS = ("input", "include", "subfile", "bibliography", "bibliographystyle",
                  "addbibresource", "includegraphics", "lstinputlisting", "inputminted",
                  "externaldocument", "subimport", "import", "usepackage", "documentclass")




def _blank_xml_elements(data: bytes, tags, value: bytes = b"") -> bytes:
    # A namespace is bound to a PREFIX, and any prefix (or the default
    # namespace) is legal: `<d:creator xmlns:d="http://purl.org/dc/elements/
    # 1.1/">` and `<p:Company xmlns:p="...extended-properties">` are the same
    # properties as `<dc:creator>`/`<Company>`. Matching the literal spelling
    # leaked author/company from a legal part with no note (F76), so the LOCAL
    # name is the contract and any (or no) prefix is accepted.
    for tag in tags:
        local = tag.rsplit(b":", 1)[-1]
        _pfx = rb"(?:[A-Za-z_][A-Za-z0-9_.-]*:)?"
        # XML permits whitespace before `>` in a closing tag (`</dc:creator >`);
        # an exact close left the author value in a blinded judge view.
        pat = re.compile(rb"(<" + _pfx + re.escape(local) + rb"\b[^>]*>)(.*?)(</"
                         + _pfx + re.escape(local) + rb"\s*>)", re.S | re.I)
        data = pat.sub(lambda m: m.group(1) + value + m.group(3), data)
    return data


# XML permits an EMPTY element written with a start and an end tag
# (`<Override ...></Override>`) as well as the self-closing spelling. Matching
# only `<.../>` left the pointer at a part the sanitizer removed, so the judge
# view was an invalid OPC package (F47).
_REL_PFX = rb"(?:[A-Za-z_][A-Za-z0-9_.-]*:)?"
_RELS_ENTRY_RE = re.compile(
    rb"<" + _REL_PFX + rb"Relationship\b(?:[^>]*/>|[^>]*>.*?</"
    + _REL_PFX + rb"Relationship\s*>)", re.S)
_CONTENT_TYPE_OVERRIDE_RE = re.compile(
    rb"<" + _REL_PFX + rb"Override\b(?:[^>]*/>|[^>]*>.*?</"
    + _REL_PFX + rb"Override\s*>)", re.S)


def _rels_part_base_dir(name: str) -> str:
    """The directory a `.rels` part's relative targets resolve against.

    `_rels/.rels` targets are package-absolute; `word/_rels/document.xml.rels`
    targets resolve inside `word/` (the part's own `_rels` directory's parent).
    """
    head, _sep, _tail = name.rpartition("_rels/")
    return head


_WORD_NS = b"http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _ooxml_xml_utf8(payload: bytes) -> bytes:
    """Decode an OOXML part that declares/uses UTF-16 into UTF-8 bytes.

    ASCII regexes cannot see `<w:del>` in UTF-16 XML, so a UTF-16
    word/document.xml kept its revisions and author names (F22). Re-emitting
    UTF-8 (with a matching declaration) is a valid OOXML part.
    """
    text = None
    if payload[:2] == b"\xff\xfe":
        text = payload.decode("utf-16", "replace")
    elif payload[:2] == b"\xfe\xff":
        text = payload.decode("utf-16", "replace")
    elif b"\x00" in payload[:200] and payload[:4].lower() == b"<\x00?\x00":
        # UTF-16LE without BOM: the XML declaration is NUL-interleaved.
        text = payload.decode("utf-16-le", "replace")
    elif b"\x00" in payload[:200] and payload[:4].lower() == b"\x00<\x00?":
        text = payload.decode("utf-16-be", "replace")
    if text is None:
        return payload
    text = re.sub(r'(<\?xml[^>]*encoding=")[^"]+(")',
                  r"\1UTF-8\2", text, count=1, flags=re.I)
    return text.encode("utf-8", "replace")


if "_load_pipeline_module" in globals():
    _ooxml_prefix_rules = _load_pipeline_module(
        "paper_docx_format_parts/ooxml_prefix.py")
else:
    import importlib.util as _importlib_util
    _op_path = (Path(__file__).resolve().parent.parent
                / "paper_docx_format_parts" / "ooxml_prefix.py")
    _op_spec = _importlib_util.spec_from_file_location(
        "_ooxml_prefix_rules", _op_path)
    _ooxml_prefix_rules = _importlib_util.module_from_spec(_op_spec)
    _op_spec.loader.exec_module(_ooxml_prefix_rules)


def _canonicalize_word_prefix(payload: bytes) -> bytes:
    """Bind the Word namespace to `w` with the ONE token-aware canonicalizer.

    OOXML binds the Word namespace by URI, not by prefix spelling; the shared
    canonicalizer (ooxml_prefix.py) rewrites only element/attribute QNames,
    preserves text nodes and attribute values, scopes the default namespace per
    element, and qualifies `author`/`initials`/`date` ATTRIBUTES inside tags
    for the sanitizer (F13/F14/F47).
    """
    text = payload.decode("utf-8", "surrogateescape")
    out = _ooxml_prefix_rules.canonicalize_ooxml_prefixes(
        text, qualify_word_attrs=True)
    return out.encode("utf-8", "surrogateescape")


def _qualify_default_word_ns(payload: bytes) -> bytes:
    """Compatibility wrapper: default-namespace qualification is shared."""
    return _normalize_word_prefix(payload)


def _rewrite_rels_package_targets(payload: bytes, name: str, file_map: dict) -> bytes:
    """Rewrite an OPC relationship that names a renamed PACKAGE file.

    A DOCX hyperlink/linked file to `supplement.docx` must follow the renamed
    package member; a remote URL must stay byte-identical (F18).
    """
    if not file_map or not name.lower().endswith(".rels"):
        return payload
    base_dir = _rels_part_base_dir(name.lower())

    def _rel(m):
        el = m.group(0)
        t = re.search(rb'Target=(["\'])([^"\']*)\1', el)
        if not t:
            return el
        target = url_unquote(t.group(2).decode("utf-8", "replace"))
        if re.match(r"(?i)^(?:[a-z][a-z0-9+.-]*:|#|\\\\|/)", target):
            return el
        new = file_map.get(target)
        if new is None:
            resolved = posixpath.normpath(posixpath.join(base_dir, target)).lstrip("/")
            if resolved in file_map:
                new = posixpath.relpath(file_map[resolved], base_dir or ".")
        if new is None:
            return el
        encoded = url_quote(new, safe="/._-~")
        return el[:t.start(2)] + encoded.encode("utf-8") + el[t.end(2):]

    return _RELS_ENTRY_RE.sub(_rel, payload)


def _prune_dropped_part_references(payload: bytes, name: str, dropped: set,
                                   notes: list) -> bytes:
    """Drop the relationships and content-type Overrides that name a removed part.

    A sanitizer that deletes a part but leaves the package's pointers at it
    hands the judge a package Word answers with "unreadable content"/repair: an
    internal relationship whose Target is not in the archive (and an Override
    for a part that does not exist) is an OPC integrity violation. The
    pointer-free `[Content_Types].xml` Default entries stay: a Default for an
    extension with no part is legal.
    """
    low = name.lower()
    if not dropped:
        return payload
    if low == "[content_types].xml":
        # UTF-16 content types need decoding before the ASCII byte regex scan.
        text, codec, had_bom = _decode_ooxml_xml(payload)
        override_re = re.compile(_CONTENT_TYPE_OVERRIDE_RE.pattern.decode("utf-8"), re.S)
        def _override(m):
            pm = re.search(r'PartName\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', m.group(0))
            raw = (pm.group(1) if pm.group(1) is not None else pm.group(2)) if pm else ""
            # A PartName is percent-encoded; compare the decoded spelling.
            part = url_unquote(raw).lstrip("/")
            if part and part.lower() in dropped:
                notes.append(f"dropped the [Content_Types].xml Override for {part}")
                return ""
            return m.group(0)
        return _encode_ooxml_xml(override_re.sub(_override, text), codec, had_bom)
    if not low.endswith(".rels"):
        return payload
    base_dir = _rels_part_base_dir(low)

    def _rel(m):
        el = m.group(0)
        tm = re.search(rb'TargetMode=(["\'])([^"\']*)\1', el)
        if tm and tm.group(2).lower() == b"external":
            return el
        t = re.search(rb'Target=(["\'])([^"\']*)\1', el)
        if not t:
            return el
        target = url_unquote(t.group(2).decode("utf-8", "replace"))
        resolved = posixpath.normpath(posixpath.join(base_dir, target)).lstrip("/")
        if resolved.lower() in dropped:
            notes.append(f"dropped the {name} relationship to the removed part {resolved}")
            return b""
        return el
    return _RELS_ENTRY_RE.sub(_rel, payload)


def _sanitize_ooxml_bytes(data: bytes, file_map: dict = None, old_rel: str = "") -> tuple:
    """(bytes, notes): strip provenance metadata and CANONICALIZE the archive.

    A judge must see submission CONTENT only. This removes, in order:

      * the archive fingerprint -- every entry is re-written in sorted order with
        one compression method, one timestamp, no extra field/comment and a fixed
        external attribute, so "produced by Word" vs "re-written by a script"
        (or by the pipeline's own formatter) is not observable;
      * Word's per-save edit metadata -- `w:rsid*` attributes and the
        `<w:rsids>` block, `w14:paraId`/`w14:textId` and the durable comment ids
        (`w16cid:durableId`), `w:proofErr` spell/grammar markers and
        `w:lastRenderedPageBreak` caches: these persist across saves and would
        let a judge correlate or date versions;
      * tracked changes -- `w:ins` is unwrapped and `w:del`/`w:delText`,
        `w:*PrChange`, `w:cellIns`/`w:cellDel`/`w:cellMerge` and move markers are
        dropped, so the view is the ACCEPTED document (whether a package carries
        revision marks is not a scoring input);
      * document properties -- author/lastModifiedBy/title/subject/description,
        revision number, application/company/manager/template, the Word
        statistics block (stale word/page counts reveal an edit after the last
        Word save) and the thumbnail part (together with the package
        relationship and any content-type Override that named it: a dangling
        internal relationship is a package Word answers with "unreadable
        content"/repair);
      * settings.xml edit state -- `w:proofState`, `w:attachedTemplate`,
        `w:docVars` and `w:trackChanges`;
      * `customXml/**` payloads (a generic metadata carrier) are blanked while
        the parts stay present so the package keeps opening;
      * the pipeline's own hand-off marker prefix is neutralised in text (the
        payload the author must fill in is untouched): a judge cannot tell that
        a package passed through the revision pipeline from the marker syntax.
    """
    notes = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zin:
            # The judge view reads every part of an untrusted package: a small
            # compressed entry may declare/expand to gigabytes. Refuse rather
            # than decompress it (the caller reports the note).
            oversized = [i.filename for i in zin.infolist()
                         if i.file_size > MAX_DOCX_PART_BYTES]
            if oversized:
                return data, [f"not stripped: part {oversized[0]!r} expands over the "
                              f"OOXML size budget; metadata left as is"]
            infos = zin.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                return data, [f"not stripped: package carries {len(infos)} parts, over the "
                              f"OOXML entry-count budget ({MAX_DOCX_ENTRIES}); "
                              f"metadata left as is"]
            total = sum(i.file_size for i in infos)
            if total > MAX_DOCX_TOTAL_BYTES:
                return data, [f"not stripped: package expands to {total} bytes, over the "
                              f"OOXML total size budget ({MAX_DOCX_TOTAL_BYTES}); "
                              f"metadata left as is"]
            # `file_size` is attacker-controlled central-directory metadata:
            # inflate through a bounded stream and count the REAL bytes, so a
            # part that declares small and expands large is refused instead of
            # materialized whole (F04).
            items = []
            actual_total = 0
            for info in infos:
                with zin.open(info) as fh:
                    payload = fh.read(MAX_DOCX_PART_BYTES + 1)
                if len(payload) > MAX_DOCX_PART_BYTES:
                    return data, [f"not stripped: part {info.filename!r} expands over the "
                                  f"OOXML size budget; metadata left as is"]
                actual_total += len(payload)
                if actual_total > MAX_DOCX_TOTAL_BYTES:
                    return data, [f"not stripped: package expands to over "
                                  f"{MAX_DOCX_TOTAL_BYTES} bytes; metadata left as is"]
                items.append((info.filename, payload))
    except (zipfile.BadZipFile, OSError, KeyError, RuntimeError,
            NotImplementedError) as e:                            # noqa: BLE001
        return data, [f"not a readable OOXML zip ({e}); metadata left as is"]
    stripped = 0
    accepted = 0
    fixed_date = VIEW_FIXED_DATE.encode()

    def _accept_changes(payload: bytes) -> bytes:
        """Drop revision marks / edit ids; return the accepted document XML."""
        nonlocal accepted
        new = re.sub(rb"<w:rsids\b[^>]*>.*?</w:rsids\s*>", b"", payload, flags=re.S)
        new = re.sub(rb"<w:rsids\b[^>]*/>", b"", new)
        new = re.sub(rb"\s(?:[\w]+:)?(?:rsid\w*|paraId|textId|durableId)=([\"'])[^\"']*\1",
                     b"", new)
        new = re.sub(rb"<w:proofErr\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:lastRenderedPageBreak\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:proofState\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:attachedTemplate\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:docVars\b[^>]*>.*?</w:docVars\s*>", b"", new, flags=re.S)
        new = re.sub(rb"<w:trackChanges\b[^>]*/>", b"", new)
        def _drop_nested(tag: bytes) -> None:
            """Remove a nested revision wrapper innermost-first.

            A single non-greedy pass pairs the OUTER open with the INNER close
            and leaves the rest of the outer element (including its close tag)
            behind: text that should have been deleted is resurrected and the
            XML can stop being well-formed. Repeat on the innermost match
            until the tag is gone. A SELF-CLOSING mark (`<w:del .../>`) is
            removed on its own and never consumes the enclosing element's close
            tag, which would leave the outer mark open.
            """
            nonlocal new
            pat = re.compile(
                rb"<w:" + tag + rb"\b[^>]*/>"
                rb"|<w:" + tag + rb"\b[^>]*>(?:(?!<w:" + tag
                + rb"\b(?![^>]*/>)).)*?</w:" + tag + rb"\s*>", re.S)
            for _ in range(64):
                stripped = pat.sub(b"", new)
                if stripped == new:
                    return
                new = stripped

        # A deleted TABLE ROW is marked by `<w:trPr><w:del/></w:trPr>`, not by a
        # `<w:del>` wrapper around its cells. Stripping only the marker kept
        # every cell's text, resurrecting the row as accepted content (F19).
        if b"<w:del" in new:
            new = re.sub(
                rb"<w:tr\b[^>]*>(?:(?!</w:tr\s*>).)*?<w:trPr\b[^>]*>"
                rb"(?:(?!</w:trPr\s*>).)*?<w:del\b[^>]*/>"
                rb"(?:(?!</w:trPr\s*>).)*?</w:trPr\s*>(?:(?!</w:tr\s*>).)*?</w:tr\s*>",
                b"", new, flags=re.S)
        _drop_nested(b"del")
        _drop_nested(b"cellDel")
        _drop_nested(b"moveFrom")
        new = re.sub(rb"<w:del\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:delText\b[^>]*>.*?</w:delText\s*>", b"", new, flags=re.S)
        new = re.sub(rb"<w:(rPrChange|pPrChange|tblPrChange|trPrChange|tcPrChange|"
                     rb"sectPrChange|numberingChange)\b[^>]*>.*?</w:\1\s*>", b"", new,
                     flags=re.S)
        new = re.sub(rb"<w:(cellIns|cellDel|cellMerge|moveFrom)\b[^>]*>.*?</w:\1\s*>",
                     b"", new, flags=re.S)
        new = re.sub(rb"<w:(?:cellIns|cellDel|cellMerge|moveFrom)\b[^>]*/>", b"", new)
        new = re.sub(rb"<w:moveTo\b[^>]*>(.*?)</w:moveTo\s*>", rb"\1", new, flags=re.S)
        # Word nests `w:ins` inside `w:ins` (a later insertion inside an
        # earlier one). One non-greedy pass pairs the OUTER open tag with the
        # INNER close tag, so it unwraps the outer mark and leaves the inner
        # one live -- the view is then not the accepted document the docstring
        # (and the judge's read) promises. Re-apply until no `w:ins` survives;
        # each pass removes at least one mark, so this terminates.
        for _ in range(64):
            unwrapped = re.sub(rb"<w:ins\b[^>]*>(.*?)</w:ins\s*>", rb"\1", new, flags=re.S)
            if unwrapped == new:
                break
            new = unwrapped
        if new != payload:
            accepted += 1
        return new

    # Parts this sanitizer REMOVES are known before the archive is rewritten, so
    # every pointer at them can be pruned in the same pass: a `.rels` Target or
    # a `[Content_Types].xml` Override that names a part no longer present makes
    # the view a corrupt OPC package (Word: "unreadable content"/repair).
    dropped = {name.lower() for name, _payload in items
               if name.lower().startswith("docprops/thumbnail.")}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, payload in sorted(items, key=lambda kv: kv[0]):
            low = name.lower()
            if low in dropped:
                stripped += 1
                continue                              # a stale rendered page + Word setting
            payload = _prune_dropped_part_references(payload, name, dropped, notes)
            # Embedded parts (word/media images, PDFs/workbooks under
            # word/embeddings) are NESTED payloads: the container's own XML
            # properties say nothing about the EXIF//Author metadata inside
            # them, and the old code only recursed into a nested ZIP. A judge
            # could extract the author from an embedded image or PDF while the
            # container looked sanitized (F16). Every nested part now gets the
            # standalone transform; one that cannot be made anonymous is
            # BLANKED (the relationship stays resolvable, no metadata leaks)
            # and named as a gap instead of being copied.
            if ("/media/" in low or "/embeddings/" in low) \
                    and not low.endswith((".xml", ".rels")) \
                    and not (low.endswith("/") and not payload):
                _nested_ext = Path(low).suffix
                _nested_notes = []
                _nested_blanked = False
                if payload[:2] == b"PK":
                    _nested, _nested_notes = _sanitize_ooxml_bytes(payload)
                elif payload[:5] == b"%PDF-":
                    _nested, _nested_notes = _sanitize_pdf_bytes(payload)
                elif _nested_ext in VIEW_IMAGE_EXTS:
                    _nested, _nested_notes = _judge_image_bytes(payload, _nested_ext)
                elif _nested_ext == ".svg":
                    # Word stores modern SVG pictures as word/media/*.svg. The
                    # same standalone transform used for a top-level SVG can
                    # anonymize it, so blanking the figure was a silent content
                    # loss (F123).
                    _nested, _nested_notes = _sanitize_svg_bytes(payload)
                else:
                    _nested = None
                    _nested_notes = ["no anonymizing transform for this embedded "
                                     "part"]
                if _nested is None or _judge_view_omission(_nested_notes):
                    # Do not repeat the sanitizer's omission wording here. Every
                    # unsanitizable embedded part (including EMF/WMF images,
                    # whose vector metadata cannot be stripped remotely) is
                    # BLANKED: copying its original bytes preserved the author
                    # metadata in the judge view (F06).
                    notes.append(f"embedded part {name!r} could not be made anonymous; it was blanked in the judge view")
                    _nested, _nested_blanked = b"", True
                if _nested != payload:
                    stripped += 1
                if not _nested_blanked:
                    notes.extend(f"embedded object {name}: {n}"
                                 for n in _nested_notes if n and "blanked" not in n)
                payload = _nested
            if low == "docprops/core.xml":
                # A legal UTF-16 core part is invisible to the byte regexes; the
                # word/xl/ppt branch normalized it, this branch did not (F004).
                payload = _ooxml_xml_utf8(payload)
                payload = _blank_xml_elements(payload, (b"dc:creator", b"cp:lastModifiedBy"),
                                              b"author")
                payload = _blank_xml_elements(payload, (b"dc:title", b"dc:subject",
                                                        b"dc:description", b"cp:keywords",
                                                        b"cp:category", b"cp:contentStatus"))
                payload = _blank_xml_elements(payload, (b"dcterms:created", b"dcterms:modified",
                                                        b"cp:lastPrinted"),
                                              fixed_date)
                payload = _blank_xml_elements(payload, (b"cp:revision",), b"1")
                stripped += 1
            elif low == "docprops/app.xml":
                payload = _ooxml_xml_utf8(payload)
                payload = _blank_xml_elements(payload, (b"Company", b"Manager", b"Application",
                                                        b"AppVersion", b"Template",
                                                        b"HyperlinkBase", b"TitlesOfParts"))
                payload = _blank_xml_elements(payload, (b"TotalTime", b"LastPrinted"), b"0")
                # Word's cached statistics go stale the moment a script rewrites
                # the document -- a judge could read "this was edited after the
                # last Word save" straight out of them.
                payload = _blank_xml_elements(
                    payload, (b"Pages", b"Words", b"Characters", b"CharactersWithSpaces",
                              b"Lines", b"Paragraphs", b"Slides", b"Notes",
                              b"HiddenSlides", b"MMClips", b"HyperlinksChanged",
                              b"LinksUpToDate", b"SharedDoc", b"ScaleCrop", b"DocSecurity"),
                    b"0")
                stripped += 1
            elif low == "docprops/custom.xml":
                payload = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                           b'<Properties xmlns="http://schemas.openxmlformats.org/'
                           b'officeDocument/2006/custom-properties"/>')
                stripped += 1
            elif low.startswith("customxml/") and low.endswith(".xml"):
                payload = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                           b"<root/>")
                stripped += 1
            elif low.startswith(("word/", "xl/", "ppt/")) and low.endswith(".xml"):
                # UTF-16 and a non-`w` namespace prefix are both legal OOXML;
                # normalize them so the byte transforms see the elements (F21,
                # F22).
                payload = _ooxml_xml_utf8(payload)
                payload = _normalize_word_prefix(payload)
                payload = _accept_changes(payload)
                new = re.sub(rb'((?:w|w15|w16):(?:author|initials))=([\"\'])[^\"\']*\2',
                             rb'\1=\2author\2', payload)
                new = re.sub(rb"((?:w|w15|w16):date)=([\"\'])[^\"\']*\2",
                             rb"\1=\2" + fixed_date + rb"\2", new)
                # Presence info carries the author's account id/provider even
                # when every w:author attribute is neutralized; remove it and
                # its identity attributes (F136).
                new = re.sub(rb"<w15:presenceInfo\b[^>]*/>", b"", new)
                new = re.sub(
                    rb"\s((?:w15|w16):(?:userId|providerId|principalId|mainAuthorName|"
                    rb"authorName))=([\"\'])[^\"\']*\2", b"", new)
                if new != payload:
                    stripped += 1
                payload = new
                # Spreadsheet comments/persons carry an `<author>` ELEMENT,
                # not a w:author attribute; blank it too (F20).
                if low.startswith(("xl/comments", "xl/threadedcomments", "xl/persons/")):
                    payload = _blank_xml_elements(
                        payload, (b"author", b"personDisplayName"), b"author")
                    stripped += 1
                if low.startswith("word/comments") and low.endswith(".xml"):
                    # `w:author` was neutralized, but the comment BODY (its
                    # w:t text) can name a person or lab; a comment is not part
                    # of the accepted document (F024).
                    new_c = re.sub(rb"(<w:t\b[^>]*>)(.*?)(</w:t\s*>)", rb"\1\3",
                                   payload, flags=re.S)
                    if new_c != payload:
                        stripped += 1
                    payload = new_c
                # the pipeline's own hand-off marker prefix must not identify a
                # package as "revised by the pipeline"; the payload stays.
                payload = normalize_handoff_marker_bytes(payload).replace(PLACEHOLDER_TOKEN.encode(), b"[TO BE COMPLETED")
            elif low.endswith((".xml", ".rels")):
                payload = _ooxml_xml_utf8(payload)
                payload = _normalize_word_prefix(payload)
                payload = _accept_changes(payload)
                if low.endswith(".rels"):
                    # A DOCX hyperlink/linked file that names a renamed package
                    # member must follow the rename; a remote URL must not
                    # (F18).
                    payload = _rewrite_rels_package_targets(payload, name, file_map or {})
                    # A relationship TARGET that names an absolute local path
                    # (the venue's Word template attaches
                    # `file:///C:\Users\<someone>\...\*.dotx`, and a package may
                    # link a local file in any other way): the blind view must
                    # not carry a machine/user name, and no judge can open the
                    # path anyway. The relationship itself stays -- an element
                    # may reference it, and a dropped relationship is a
                    # dangling `r:id` -- so only the target is neutralized, and
                    # only inside a `.rels` part (a document's own text may
                    # legitimately quote such an attribute).
                    new = re.sub(
                        rb'(Target=")(?:file:|[A-Za-z]:[\\/]|\\\\[^"/]*[\\/])[^"]*"',
                        rb'\1about:blank"', payload)
                    if new != payload:
                        stripped += 1
                    payload = new
            info = zipfile.ZipInfo(name, date_time=VIEW_FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0o644 << 16
            info.internal_attr = 0
            zout.writestr(info, payload)
    if not stripped:
        notes.append("no OOXML property part was found to sanitize")
    if accepted:
        notes.append(f"revision marks accepted in {accepted} part(s) "
                     f"(the view is the accepted document)")
    return out.getvalue(), notes


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


_PNG_MAX_FILE_BYTES = 32 * 1024 * 1024
_PNG_MAX_RAW_BYTES = 64 * 1024 * 1024


def _png_is_a_real_image(p: Path) -> bool:
    """True only for a structurally valid PNG with decodable image data.

    The 8-byte signature is not a page: a stage that never rendered the DOCX can
    write the magic, a header and a one-byte IDAT and satisfy the visual gate
    (F049/F084). The chunk walk verifies every CRC, requires IEND, and
    decompresses the concatenated IDAT stream with the standard library (the
    pipeline ships no PIL).

    The decode is BOUNDED (F04): `p.read_bytes()` and a whole-stream
    `zlib.decompress` let a 65 KB agent-written PNG expand to a multi-gigabyte
    allocation, and checking only a LOWER bound accepted a 1x1 header whose
    payload was 64 MiB. The file has a render-size cap, the decoder stops at the
    expected scanline length + 1, and the payload must equal that length
    exactly (extra compressed data is rejected too).
    """
    import struct
    import zlib
    try:
        size = p.stat().st_size
        if size < 8 or size > _PNG_MAX_FILE_BYTES:
            return False
        data = p.read_bytes()
        if data[:8] != _PNG_SIGNATURE:
            return False
        pos = 8
        seen_ihdr = False
        seen_iend = False
        idat = []
        width = height = 0
        bit_depth = color_type = interlace = 0
        while pos + 12 <= len(data):
            length = int.from_bytes(data[pos:pos + 4], "big")
            kind = data[pos + 4:pos + 8]
            if pos + 12 + length > len(data):
                return False
            payload = data[pos + 8:pos + 8 + length]
            crc = int.from_bytes(data[pos + 8 + length:pos + 12 + length], "big")
            if zlib.crc32(kind + payload) & 0xffffffff != crc:
                return False
            if kind == b"IHDR":
                # IHDR is the FIRST chunk by specification; accepting it after
                # IDAT let a decoder-invalid file pass the visual gate (F032).
                if pos != 8 or length != 13 or seen_ihdr:
                    return False
                width, height = struct.unpack(">II", payload[:8])
                bit_depth, color_type = payload[8], payload[9]
                interlace = payload[12]
                if width <= 0 or height <= 0:
                    return False
                seen_ihdr = True
            elif kind == b"IDAT":
                if not seen_ihdr:
                    return False
                idat.append(payload)
            elif kind == b"IEND":
                seen_iend = True
                break
            pos += 12 + length
        if not (seen_ihdr and seen_iend and idat):
            return False
        stream = b"".join(idat)
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
        expected = None
        if channels and bit_depth in (1, 2, 4, 8, 16) and not interlace:
            row_bits = width * channels * bit_depth
            row_bytes = (row_bits + 7) // 8
            expected = height * (row_bytes + 1)
        if expected is not None:
            if expected <= 0 or expected > _PNG_MAX_RAW_BYTES:
                return False
            dec = zlib.decompressobj()
            raw = dec.decompress(stream, expected + 1)
            # A payload LONGER than the header's shape is the bomb; a shorter
            # one is a truncated/absent image. Either way it is not a render.
            if len(raw) != expected:
                return False
            if not dec.eof or dec.unconsumed_tail or dec.unused_data:
                return False
            # The first byte of every scanline is its filter type 0-4.
            stride = row_bytes + 1
            if any(raw[i * stride] > 4 for i in range(height)):
                return False
            return True
        # An unknown/interlaced layout still needs a bounded, complete,
        # non-empty decode.
        dec = zlib.decompressobj()
        raw = dec.decompress(stream, _PNG_MAX_RAW_BYTES + 1)
        if not raw or len(raw) > _PNG_MAX_RAW_BYTES or not dec.eof:
            return False
        if dec.unconsumed_tail or dec.unused_data:
            return False
        return True
    except (OSError, ValueError, zlib.error, struct.error):
        return False


def _jpeg_render_is_real(data: bytes) -> bool:
    """True only when `data` is a structurally plausible JPEG page render.

    Marker presence is not structure: the 8-byte stub
    `ff d8 ff da 00 00 ff d9` carries both a scan marker and an EOI trailer and
    used to pass. Walk the marker segments and require a SOF frame header with
    sane precision/dimensions and at least one SOS scan before the EOI (F04).
    """
    if not data.startswith(b"\xff\xd8\xff"):
        return False
    n = len(data)
    i = 2
    seen_sof = False
    while i < n:
        if data[i] != 0xFF:
            return False
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return False
        marker = data[i]
        i += 1
        if marker == 0xD9:  # EOI before any scan: not a render
            return False
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if i + 2 > n:
            return False
        seglen = int.from_bytes(data[i:i + 2], "big")
        if seglen < 2 or i + seglen > n:
            return False
        if (0xC0 <= marker <= 0xCF) and marker not in (0xC4, 0xC8, 0xCC):
            # SOFn: precision, height, width, component count.
            if seglen < 8:
                return False
            precision = data[i + 2]
            height = int.from_bytes(data[i + 3:i + 5], "big")
            width = int.from_bytes(data[i + 5:i + 7], "big")
            components = data[i + 7]
            if (precision not in (8, 12, 16) or not (0 < width <= 65535)
                    or not (0 < height <= 65535) or not (1 <= components <= 4)):
                return False
            seen_sof = True
        i += seglen
        if marker == 0xDA:  # SOS: the entropy-coded scan follows.
            return seen_sof and data.rfind(b"\xff\xd9") > i
    return False


def _tiff_render_is_real(p, head: bytes) -> bool:
    """True only when a classic TIFF's first IFD carries image DATA.

    One arbitrary IFD entry that fits in the file is not an image: a 26-byte
    header with a single empty entry passed. Require ImageWidth/ImageLength
    with sane values, a StripOffsets/TileOffsets entry AND its matching
    StripByteCounts/TileByteCounts, and require every declared strip/tile byte
    range to lie inside the file, beyond the 8-byte header, and outside the
    first IFD. A 62-byte file whose StripOffsets=8 pointed at its own IFD was
    accepted by an offset-only range check (F04/R02).
    """
    if head[:4] not in (b"II*\x00", b"MM\x00*"):
        return False
    endian = "little" if head[:2] == b"II" else "big"

    def u(raw: bytes) -> int:
        return int.from_bytes(raw, endian)

    try:
        size = p.stat().st_size
        off = u(head[4:8])
        if off < 8 or off + 2 > size:
            return False
        with open(p, "rb") as fh:
            fh.seek(off)
            count_bytes = fh.read(2)
            if len(count_bytes) != 2:
                return False
            count = u(count_bytes)
            if count <= 0 or off + 2 + count * 12 + 4 > size:
                return False
            tags = {}
            for k in range(count):
                fh.seek(off + 2 + k * 12)
                ent = fh.read(12)
                if len(ent) != 12:
                    return False
                tags.setdefault(u(ent[0:2]), (u(ent[2:4]), u(ent[4:8]), ent[8:12]))
    except OSError:
        return False

    def values(typ: int, cnt: int, raw: bytes):
        # A single SHORT/LONG value is stored left-justified in the value
        # field; a longer array is a file offset to `cnt` values.
        if cnt < 1 or typ not in (3, 4):
            return None
        if cnt == 1:
            return [u(raw[:2])] if typ == 3 else [u(raw[:4])]
        arr = u(raw[:4])
        width = 2 if typ == 3 else 4
        need = cnt * width
        if arr < 8 or arr + need > size:
            return None
        try:
            with open(p, "rb") as fh:
                fh.seek(arr)
                blob = fh.read(need)
        except OSError:
            return None
        if len(blob) != need:
            return None
        return [u(blob[k * width:(k + 1) * width]) for k in range(cnt)]

    def one(tag: int):
        vals = values(*tags[tag]) if tag in tags else None
        return vals[0] if vals else None

    width = one(256)
    height = one(257)
    if 273 in tags:
        strip, counts = tags[273], tags.get(279)
    else:
        strip, counts = tags.get(324), tags.get(325)
    if width is None or height is None or strip is None or counts is None:
        return False
    if not (0 < width <= 100000 and 0 < height <= 100000):
        return False
    typ, cnt, raw = strip
    offs = values(typ, cnt, raw)
    lens = values(*counts)
    if offs is None or lens is None or len(offs) != len(lens):
        return False
    ifd_start = off
    ifd_end = off + 2 + count * 12 + 4
    for data_off, data_len in zip(offs, lens):
        if data_len <= 0 or data_off < 8:
            return False
        if data_off + data_len > size:
            return False
        # The strip/tile bytes must be image data, not the header or the IFD
        # that describes them.
        if data_off < ifd_end and data_off + data_len > ifd_start:
            return False
    return True


def raster_render_is_real(p, head: bytes, suf: str):
    """True/False for a JPEG/TIFF render, or None when `suf` is another format.

    Moved here from p06 so that part stays under its documented 10,000-line
    ceiling. `head` is the 8-byte magic the caller already read. Magic alone is
    an 8-byte stub; the JPEG/TIFF helpers above validate real frame/image
    structure, not just marker presence (F031/F04).
    """
    if suf in (".jpg", ".jpeg"):
        if not head.startswith(b"\xff\xd8\xff"):
            return False
        try:
            # Bound the read: a render is a page image, not a multi-GB
            # agent-written blob.
            with open(p, "rb") as fh:
                data = fh.read(64 * 1024 * 1024)
        except OSError:
            return False
        return _jpeg_render_is_real(data)
    if suf in (".tif", ".tiff"):
        return _tiff_render_is_real(p, head)
    return None


def _blank_pdf_value(value: bytes) -> bytes:
    """A same-length neutral PDF value (offsets must not move)."""
    if value.startswith(b"(") and value.endswith(b")"):
        return b"(" + b" " * max(0, len(value) - 2) + b")"
    if value.startswith(b"<") and value.endswith(b">"):
        return b"<" + b"0" * max(0, len(value) - 2) + b">"
    return value


_XMP_IDENTITY_URIS = (
    b"http://purl.org/dc/elements/1.1/",
    b"http://purl.org/dc/terms/",
    b"http://ns.adobe.com/xap/1.0/",
    b"http://ns.adobe.com/xap/1.0/mm/",
    b"http://ns.adobe.com/pdf/1.3/",
    b"http://ns.adobe.com/photoshop/1.0/",
    b"http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
    b"http://www.w3.org/1999/02/22-rdf-syntax-ns#",
)
_XMP_STANDARD_PREFIXES = frozenset((
    b"rdf", b"xmp", b"pdf", b"dc", b"xmpMM", b"photoshop", b"Iptc4xmpCore"))


def _blank_xmp_fields(stream: bytes) -> bytes:
    for tag in (b"rdf:li", b"xmp:CreateDate", b"xmp:ModifyDate", b"xmp:MetadataDate",
                b"xmp:CreatorTool", b"pdf:Producer", b"dc:title", b"dc:description",
                b"dc:creator", b"dc:contributor", b"dc:publisher", b"dc:rights",
                b"xmpMM:DocumentID", b"xmpMM:InstanceID", b"xmpMM:OriginalDocumentID",
                b"xmpMM:DerivedFrom", b"pdf:Keywords", b"dc:subject",
                # The ELEMENT form of the same identity-bearing properties the
                # attribute pass below already blanks; only the attribute form
                # was listed, so `<photoshop:City>`/`<Iptc4xmpCore:...>` survived
                # a "clean" sanitize (F009).
                b"photoshop:Credit", b"photoshop:AuthorsPosition",
                b"photoshop:CaptionWriter", b"photoshop:City",
                b"photoshop:Country", b"photoshop:Headline", b"photoshop:Source",
                b"photoshop:State", b"photoshop:TransmissionReference",
                b"Iptc4xmpCore:CreatorContactInfo", b"Iptc4xmpCore:CountryCode",
                b"Iptc4xmpCore:Location"):
        pat = re.compile(rb"(<" + tag + rb"\b[^>]*>)(.*?)(</" + tag + rb"\s*>)", re.S)
        stream = pat.sub(lambda m: m.group(1) + b" " * len(m.group(2)) + m.group(3), stream)
    # The same properties are also written as rdf:Description ATTRIBUTES; the
    # element loop cannot see those, so the document id/derived-from filename
    # survived a blinded PDF (F029).
    for attr in (b"xmpMM:DocumentID", b"xmpMM:InstanceID", b"xmpMM:OriginalDocumentID",
                 b"pdf:Keywords",
                 # The SAME author-identifying properties in attribute form:
                 # blanking only the element form left xmp:CreatorTool,
                 # pdf:Producer, dc:title and dc:description in the judge view
                 # (F098).
                 b"xmp:CreatorTool", b"xmp:CreateDate", b"xmp:ModifyDate",
                 b"xmp:MetadataDate", b"pdf:Producer", b"dc:title",
                 b"dc:description", b"dc:subject", b"xmpMM:DerivedFrom",
                 # RDF also permits the author/affiliation properties as
                 # rdf:Description ATTRIBUTES; the element spelling was blanked
                 # but the attribute spelling survived (F119).
                 b"dc:creator", b"dc:contributor", b"dc:publisher", b"dc:rights",
                 b"photoshop:Credit", b"photoshop:AuthorsPosition",
                 b"photoshop:CaptionWriter", b"photoshop:City",
                 b"photoshop:Country", b"photoshop:Headline", b"photoshop:Source",
                 b"photoshop:State", b"photoshop:TransmissionReference"):
        apat = re.compile(rb"(\b" + attr + rb"\s*=\s*)([\"'])(.*?)\2", re.S)
        stream = apat.sub(
            lambda m: m.group(1) + m.group(2) + b" " * len(m.group(3)) + m.group(2),
            stream)
    # XML binds a property vocabulary to ANY prefix (xmlns:d=...), so a legal
    # alias packet bypassed the literal standard-prefix patterns above. Resolve
    # every prefix bound to an identity namespace and blank its elements/
    # attributes too (same-length replacements keep PDF stream offsets valid).
    aliases = {}
    for _m in re.finditer(rb"xmlns(?::([A-Za-z_][\w.-]*))?\s*=\s*[\"']"
                          rb"([^\"']+)[\"']", stream):
        _prefix = _m.group(1) or b""
        _uri = _m.group(2)
        if _uri in _XMP_IDENTITY_URIS and _prefix not in _XMP_STANDARD_PREFIXES:
            aliases.setdefault(_prefix, set()).add(_uri)
    for _prefix in aliases:
        if _prefix:
            q = re.escape(_prefix)
            stream = re.sub(
                rb"(?is)<" + q + rb":[A-Za-z_][\w.-]*\b[^>]*?>.*?</" + q
                + rb":[A-Za-z_][\w.-]*\s*>",
                lambda m: b" " * len(m.group(0)), stream)
            stream = re.sub(
                rb"(?is)<" + q + rb":[A-Za-z_][\w.-]*\b[^>]*?/>",
                lambda m: b" " * len(m.group(0)), stream)
            stream = re.sub(
                rb"(\b" + q + rb":[A-Za-z_][\w.-]*\s*=\s*)([\"'])(.*?)\2",
                lambda m: m.group(1) + m.group(2) + b" " * len(m.group(3)) + m.group(2),
                stream)
        else:
            stream = re.sub(
                rb"(?is)<([A-Za-z_][\w.-]*)\b[^>]*?>.*?</\1\s*>",
                lambda m: b" " * len(m.group(0)), stream)
            stream = re.sub(
                rb"(?is)<([A-Za-z_][\w.-]*)\b[^>]*?/>",
                lambda m: b" " * len(m.group(0)), stream)
    return stream


_PDF_INFO_KEYS = (b"Author", b"Creator", b"Producer", b"Title", b"Subject", b"Keywords",
                  b"CreationDate", b"ModDate", b"Trapped", b"GTS_PDFXVersion")

# A PDF name object is an arbitrary sequence after `/`; any character may be
# written as `#` + two hex digits (ISO 32000-1 7.3.5), so `/Auth#6Fr` is the
# key /Author. Matching only the literal spelling left the author and an
# escaped attachment undetected (F118).
_PDF_NAME_TOKEN_RE = re.compile(
    rb"/((?:#[0-9A-Fa-f]{2}|[^\s()<>\[\]{}/%#])*)")


def _pdf_unescape_name(raw: bytes) -> bytes:
    """Decode the `#xx` escapes of a PDF name token (invalid escapes kept)."""
    def _one(m):
        return bytes((int(m.group(1), 16),))
    return re.sub(rb"#([0-9A-Fa-f]{2})", _one, raw)


def _pdf_info_key_search(buf: bytes, pos: int):
    """The next /Info-key name token in `buf` at/after `pos` (decoded match)."""
    for m in _PDF_NAME_TOKEN_RE.finditer(buf, pos):
        if _pdf_unescape_name(m.group(1)) in _PDF_INFO_KEYS:
            return m
    return None


def _pdf_attachment_named(buf: bytes) -> bool:
    """Does a PDF byte string name a file attachment (literal or #xx-escaped)?

    `/EmbeddedFiles`/`/Filespec` are the PDF file-attachment structures. A
    standalone `/Type /EmbeddedFile` stream is how XFA forms store their own
    template/datasets parts (the Reporting Summary PDF): that is document
    content, not a file attachment, and must not make the whole PDF an
    omission (F10).
    """
    if _PDF_ATTACHMENT_RE.search(buf):
        return True
    if b"#" not in buf:
        return False
    for m in _PDF_NAME_TOKEN_RE.finditer(buf):
        name = m.group(1)
        if b"#" in name and _pdf_unescape_name(name) in (b"EmbeddedFiles", b"Filespec"):
            return True
    return False


def _pdf_literal_end(buf: bytes, start: int) -> int:
    """Index just past the balanced `)` of the literal starting at `start`.

    A PDF literal string may contain BALANCED nested parentheses and `\\)`
    escapes; the old regex could not span them, so `< /Author (Jane (J.)
    Author) >` survived the blanking with no note (F78). -1 = not closed.
    """
    depth, i, n = 0, start, len(buf)
    while i < n:
        ch = buf[i:i + 1]
        if ch == b"\\":
            i += 2
            continue
        if ch == b"(":
            depth += 1
        elif ch == b")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _pdf_blank_object_value(data: bytes, num: bytes) -> tuple:
    """(bytes, changed): blank the string value(s) of an indirect `num 0 obj`.

    `/Author 3 0 R` is a legal PDF Info value, so blanking only the reference
    token left the author in object 3 (F10). Resolve the reference and blank
    the string/hex values of that object IN PLACE (equal length, offsets hold).
    """
    m = re.search(rb"(?<![\w.])" + re.escape(num) + rb"\s+0\s+obj\b", data)
    if not m:
        return data, False
    end = data.find(b"endobj", m.end())
    if end < 0:
        return data, False
    body = data[m.end():end]
    out, i, changed = [], 0, False
    while i < len(body):
        ch = body[i:i + 1]
        if ch == b"\\":
            out.append(body[i:i + 2])
            i += 2
            continue
        if ch == b"(":
            close = _pdf_literal_end(body, i)
            if close < 0:
                return data, False
            out.append(_blank_pdf_value(body[i:close]))
            i = close
            changed = True
            continue
        if ch == b"<" and body[i:i + 2] != b"<<":
            close = body.find(b">", i)
            if close < 0:
                return data, False
            out.append(_blank_pdf_value(body[i:close + 1]))
            i = close + 1
            changed = True
            continue
        out.append(ch)
        i += 1
    new_body = b"".join(out)
    if new_body == body:
        return data, True              # resolved, and already blank
    return data[:m.end()] + new_body + data[end:], True


_PDF_ATTACHMENT_RE = re.compile(rb"/(?:EmbeddedFiles|Filespec)\b")
_PDF_STREAM_KEYWORD_RE = re.compile(rb"\bstream\r?\n")
# A stream dictionary sits immediately before `stream`; the backward search
# never needs to reach further than this (R02).
_PDF_STREAM_DICT_LOOKBACK = 65536
_PDF_STREAM_DICT_MAX_CANDIDATES = 512


def _pdf_dict_end(data: bytes, start: int, limit: int = None) -> int:
    """Index just past the `>>` closing the `<<` at `start`, or -1.

    Balanced scanning so a nested dictionary (`/DecodeParms << ... >>`) does
    not terminate the outer one early (R02). Literal strings, hex strings and
    comments are skipped so their brackets cannot shift the depth.

    `limit` (exclusive) bounds the forward scan: a candidate that has not
    balanced by the known dictionary end cannot be the one, and scanning to
    EOF for every `<<` made a crafted 1 MB PDF quadratic (F124).
    """
    depth, i = 0, start
    n = len(data) if limit is None else min(len(data), max(start, limit))
    while i < n:
        two = data[i:i + 2]
        if two == b"<<":
            depth += 1
            i += 2
        elif two == b">>":
            depth -= 1
            i += 2
            if depth == 0:
                return i
        elif data[i:i + 1] == b"%":
            newline = data.find(b"\n", i, n)
            i = n if newline < 0 else newline + 1
        elif data[i:i + 1] == b"(":
            close = _pdf_literal_end(data, i)
            i = close if close > 0 else i + 1
        elif data[i:i + 1] == b"<":
            close = data.find(b">", i + 1, n)
            i = n if close < 0 else close + 1
        else:
            i += 1
    return -1


def _pdf_stream_dict_start(data: bytes, keyword_start: int):
    """Start of the balanced dictionary that ends immediately before `stream`.

    Returns `None` when the keyword is not preceded by a `>>` (so it is not a
    stream object: a bare `stream` token must not make the whole PDF
    uninspectable), and `False` when a `>>` is there but its matching `<<`
    cannot be found (a genuinely unparseable stream dictionary).
    """
    head = keyword_start
    while head > 0 and data[head - 1] in b"\x00\t\n\x0c\r ":
        head -= 1
    if head < 2 or data[head - 2:head] != b">>":
        return None
    close = head
    lower = max(0, keyword_start - _PDF_STREAM_DICT_LOOKBACK)
    idx = keyword_start
    # At most this many `<<` candidates are examined; a stream dictionary with
    # deeper nesting than this is reported uninspectable (the PDF is omitted
    # with a named gap) instead of doing unbounded work (F124).
    for _ in range(_PDF_STREAM_DICT_MAX_CANDIDATES):
        idx = data.rfind(b"<<", lower, idx)
        if idx < 0:
            return False
        if _pdf_dict_end(data, idx, close) == close:
            return idx
    return False


def _pdf_stream_bounds_for_keyword(data: bytes, m, object_offsets=None):
    """(dict_start, payload_start, payload_end, header, kw_start, endstream).

    Uses /Length (including an indirect length) to find the real `endstream`;
    when the declared length is absent or inconsistent, locates an `endstream`
    that terminates the object (followed by `endobj`), never an earlier
    `endstream` literal inside the payload.
    """
    kw_start = m.start()
    payload_start = m.end()
    start = _pdf_stream_dict_start(data, kw_start)
    if start is None:
        return None

    def _locate(length):
        endstream = None
        if length is not None and length >= 0:
            de = payload_start + length
            if de <= len(data):
                if data.startswith(b"endstream", de):
                    endstream = de
                elif data.startswith(b"\r\n", de) and data.startswith(b"endstream", de + 2):
                    endstream = de + 2
                elif data[de:de + 1] in (b"\n", b"\r") and data.startswith(b"endstream", de + 1):
                    endstream = de + 1
        if endstream is None:
            # Bound the fallback scan at the next PDF object header (or the
            # trailer/xref/EOF) so a later object's `endstream` cannot be
            # mistaken for this stream's terminator.
            if object_offsets is None:
                limit = _LazyPdfObjectOffsets(data).next_boundary(payload_start)
            else:
                limit = object_offsets.next_boundary(payload_start)
            count, object_count = 0, 0
            search = payload_start
            while search < limit:
                es = data.find(b"endstream", search, limit)
                if es < 0:
                    break
                after = es + len(b"endstream")
                rest = data[after:min(after + 128, limit)].lstrip(
                    b"\x00\t\r\n ")
                count += 1
                object_count += rest.startswith(b"endobj")
                search = after
            if count == 1 or (object_count == 1 and rest.startswith(b"endobj")):
                # A literal `endstream` inside the payload may precede the
                # real object terminator; anything AFTER it is ambiguous.
                endstream = search - len(b"endstream")
            elif count:
                # Ambiguous boundary (for example a payload-internal
                # `endstream endobj`): fail closed instead of guessing.
                return -1
        return endstream

    if start is False:
        endstream = _locate(None)
        return (False, payload_start, payload_start, b"", kw_start, endstream)
    dict_bytes = data[start:kw_start]
    length = _pdf_stream_declared_length(data, dict_bytes, object_offsets)
    endstream = _locate(length)
    if endstream is None:
        return (start, payload_start, None, dict_bytes, kw_start, None)
    if endstream < 0:
        return (start, payload_start, None, dict_bytes, kw_start, -1)
    payload_end = endstream
    if data[payload_end - 2:payload_end] == b"\r\n":
        payload_end -= 2
    elif data[payload_end - 1:payload_end] in (b"\n", b"\r"):
        payload_end -= 1
    return (start, payload_start, payload_end, dict_bytes, kw_start, endstream)


def _pdf_stream_objects(data: bytes):
    """Yield `(dictionary, payload)` for every PDF stream object.

    The dictionary is delimited by balanced `<<`/`>>` scanning instead of a
    `[^>]*` regex capture, which stopped at the first `>` of a nested
    `/DecodeParms` dictionary and hid the whole stream from the attachment
    scan (R02). A stream keyword whose dictionary cannot be delimited yields
    `None` for the dictionary so the caller treats it as uninspectable.
    """
    pos = 0
    object_offsets = _LazyPdfObjectOffsets(data)
    while True:
        m = _PDF_STREAM_KEYWORD_RE.search(data, pos)
        if not m:
            return
        bounds = _pdf_stream_bounds_for_keyword(data, m, object_offsets)
        if bounds is None:
            pos = m.end()
            continue
        start, ps, pe, header, _ks, endstream = bounds
        if endstream is None:
            pos = m.end()
            continue
        if endstream < 0:
            # Ambiguous stream boundary: uninspectable, so callers fail closed.
            yield None, b""
            pos = m.end()
            continue
        if start is False:
            yield None, b""
        elif pe is None:
            yield None, b""
        else:
            yield header, data[ps:pe]
        pos = endstream + len(b"endstream")


def _pdf_attachment_problem(data: bytes) -> str:
    """'found', 'uninspectable' or '' for a PDF's embedded-file attachments.

    A PDF 1.5 object stream stores the catalog's `/EmbeddedFiles` name tree and
    the `/Filespec` dictionaries Flate-compressed, so the raw byte regex missed
    the attachment entirely and the judge view kept it with its `/UF` filename
    and `/Desc` (F28). Every Flate stream is inflated (bounded) and searched;
    a stream we cannot decode is reported rather than assumed clean.
    """
    if _pdf_attachment_named(data):
        return "found"
    import zlib

    uninspectable = False
    for header, payload in _pdf_stream_objects(data):
        if header is None:
            # A stream dictionary we cannot delimit unambiguously.
            uninspectable = True
            continue
        if b"/EmbeddedFile" in header:
            # XFA form parts are stored as standalone `/Type /EmbeddedFile`
            # streams; they are document CONTENT, not PDF file-attachment
            # structures, and their compressed payload need not be a PDF
            # object stream (F10). Leave them uninspected here.
            continue
        if b"/FlateDecode" in header:
            try:
                dec = zlib.decompressobj()
                out = dec.decompress(payload, 4_000_000)
                while dec.unconsumed_tail and len(out) < 64_000_000:
                    out += dec.decompress(dec.unconsumed_tail, 4_000_000)
            except zlib.error:
                uninspectable = True
                continue
            if _pdf_attachment_named(out):
                return "found"
            if dec.unconsumed_tail:
                # Over the inspection budget: do not claim the stream clean.
                uninspectable = True
        elif b"/ObjStm" in header and b"/Filter" in header:
            # An object stream compressed with a filter we do not decode.
            uninspectable = True
    return "uninspectable" if uninspectable else ""


def _sanitize_pdf_bytes(data: bytes) -> tuple:
    """(bytes|None, notes): blank PDF Info/XMP/ID values in place.

    None is the OMISSION sentinel: the file cannot be made anonymous and must
    not be copied into a blinded judge view.
    """
    # An attachment is a document inside the document. Sanitize it in place
    # (blank embedded payloads, rename /EmbeddedFiles//Filespec tokens, blank
    # /UF /Desc strings) instead of omitting the whole submitted document
    # (F10). XFA's standalone /Type /EmbeddedFile streams are document content,
    # not a file attachment, and stay intact. Compressed object streams are
    # sanitized and recompressed into their original /Length slot; an
    # uninspectable or unfittable compressed stream still fails closed.
    _att = _pdf_attachment_problem(data)
    if _att == "uninspectable":
        return None, ["PDF carries compressed object stream(s) that could not be "
                      "inspected for embedded file attachments "
                      "(/EmbeddedFiles//Filespec); metadata left as is"]
    notes = []
    changed = 0
    _compressed_ok = False
    if _att == "found" or b"/ObjStm" in data:
        _sdata, _sch, _snotes, _compressed_ok = _pdf_sanitize_attachments(
            data, attachment=(_att == "found"))
        if _sdata is None:
            return None, (_snotes or [
                "PDF carries an embedded file attachment (/EmbeddedFiles//Filespec) "
                "that could not be sanitized; metadata left as is"])
        if _sch:
            data = _sdata
            changed += 1
        notes.extend(_snotes)
        if _att == "found":
            notes.append("PDF embedded file attachment(s) were sanitized in place")
    # A linearized PDF carries a trailer at the HEAD and the real /Info in the
    # FINAL trailer: `re.search` blanked only the first, leaving the author and
    # title visible in the judge view.
    _info_ids = _pdf_trailer_info_ids(data)
    if _info_ids:
        for _iid in _info_ids:
            om = re.search(rb"(?m)^\s*" + _iid + rb"\s+0\s+obj.*?endobj", data, re.S)
            if not om:
                notes.append("PDF /Info object is compressed/unparsable; its metadata was "
                             "left as is")
                continue
            obj = om.group(0)
            new_obj = obj
            indirect = []
            pos = 0
            # Skip to the END of each value so a key name quoted inside another
            # value cannot be mistaken for a dictionary key.
            while True:
                km = _pdf_info_key_search(new_obj, pos)
                if km is None:
                    break
                start = km.end()
                # The old key regex consumed the whitespace after the name; the
                # token scanner stops at it, so skip it here or the value is
                # never blanked.
                while start < len(new_obj) and new_obj[start:start + 1] in b" \t\r\n":
                    start += 1
                key = _pdf_unescape_name(km.group(1))
                pos = start + 1
                if new_obj[start:start + 1] == b"(":
                    close = _pdf_literal_end(new_obj, start)
                    if close < 0:
                        notes.append(f"PDF /{key.decode()} value is not a delimited "
                                     f"literal string; that metadata was left as is")
                        continue
                    new_obj = (new_obj[:start] + _blank_pdf_value(new_obj[start:close])
                               + new_obj[close:])
                    pos = close
                elif new_obj[start:start + 1] == b"<" and new_obj[start:start + 2] != b"<<":
                    close = new_obj.find(b">", start)
                    if close < 0 or not re.fullmatch(
                            rb"[0-9A-Fa-f\s]*", new_obj[start + 1:close]):
                        continue
                    new_obj = (new_obj[:start] + _blank_pdf_value(new_obj[start:close + 1])
                               + new_obj[close + 1:])
                    pos = close + 1
                elif new_obj[start:start + 1] == b"/":
                    nm = re.match(rb"/[^\s/<>\[\]()%]*", new_obj[start:])
                    if nm and nm.end() > 1:       # a name value carries identity too
                        new_obj = (new_obj[:start + 1] + b" " * (nm.end() - 1)
                                   + new_obj[start + nm.end():])
                        pos = start + nm.end()
                else:
                    rm = re.match(rb"(\d+)\s+(\d+)\s+R\b", new_obj[start:])
                    if rm:
                        indirect.append((rm.group(1), key))
                        pos = start + rm.end()
            if new_obj != obj:
                data = data[:om.start()] + new_obj + data[om.end():]
                changed += 1
            for num, key in indirect:
                new_data, ok = _pdf_blank_object_value(data, num)
                if not ok:
                    notes.append(f"PDF /{key.decode()} is the indirect reference "
                                 f"{num.decode()} 0 R, which could not be resolved; "
                                 f"that metadata was left as is")
                    continue
                if new_data != data:
                    data = new_data
                    changed += 1
    else:
        # A PDF 1.5+ file keeps its /Info in a compressed object stream; there
        # is no in-place value to blank. Only a file that actually carries
        # metadata-looking bytes (or an object stream that could hide them) is
        # unsafe: a genuinely metadata-free PDF must stay in the view instead of
        # being dropped for the absence of a dictionary it never had.
        _meta_like = re.search(
            rb"/(?:Author|Creator|Producer|Title|Subject|Keywords|Metadata)\b", data)
        if _compressed_ok:
            pass  # compressed object-stream metadata was blanked above
        elif _meta_like or b"/ObjStm" in data:
            notes.append("no uncompressed PDF /Info dictionary found (compressed/unparsable "
                         "object stream); metadata could not be blanked in place")
        else:
            notes.append("no PDF /Info dictionary found; the file carries no document "
                         "metadata")
    # /ID is in the trailer/xref at the END of the file, but a LINEARIZED PDF
    # also carries its ID in the first-page hint at the head. Blank every /ID
    # array outside a stream body (a literal in a content stream is text, not
    # the document ID), so the blind view cannot be correlated by file ID.
    # Both the hex `<...>` and the string `(...)` spellings are accepted.
    stream_starts, stream_ends = [], []
    _spos = 0
    _object_offsets = _LazyPdfObjectOffsets(data)
    while True:
        _sm = _PDF_STREAM_KEYWORD_RE.search(data, _spos)
        if not _sm:
            break
        _bounds = _pdf_stream_bounds_for_keyword(data, _sm, _object_offsets)
        _es = (_bounds[5] if _bounds is not None else None)
        if _es is None or _es < 0:
            _es = data.find(b"endstream", _sm.end())
        if _es >= 0:
            stream_starts.append(_sm.start())
            _spos = _es + len(b"endstream")
            stream_ends.append(_spos)
        else:
            _spos = _sm.end()

    def _not_in_stream(pos: int) -> bool:
        index = bisect_right(stream_starts, pos) - 1
        return index < 0 or pos >= stream_ends[index]

    def _blank_id(mm):
        if not _not_in_stream(mm.start()):
            return mm.group(0)
        return (mm.group(1) + _blank_pdf_value(mm.group(2)) + mm.group(3)
                + _blank_pdf_value(mm.group(4)))

    new_data = re.sub(
        rb"(/ID\s*\[\s*)(<[0-9A-Fa-f\s]*>|\((?:\\.|[^()\\])*\))"
        rb"(\s*)(<[0-9A-Fa-f\s]*>|\((?:\\.|[^()\\])*\))",
        _blank_id, data)
    if new_data != data:
        data = new_data
        changed += 1
    # A document may carry a metadata stream per document, PAGE and form
    # XObject (ISO 32000-1 14.3.2). Resolving only the first `/Metadata`
    # reference blanked the document packet and left a page-level one with the
    # author in place, while `changed > 0` made the result look sanitized
    # (F120). Process every reference and every /Type /Metadata object.
    _xm_ids = {}
    for m in re.finditer(rb"/Metadata\s+(\d+)\s+0\s+R", data):
        _xm_ids.setdefault(m[1], None)
    for om in _pdf_uncompressed_objects(data):
        body = om.group(0)
        if re.search(rb"/Type\s*/Metadata\b", body):
            _xm_ids.setdefault(om[1], None)
    _xm_bad = False
    for _xid in _xm_ids:
        om = re.search(rb"(?m)^\s*" + _xid + rb"\s+0\s+obj.*?endobj", data, re.S)
        if not om or b"/Filter" in om.group(0):
            _xm_bad = True
            continue
        block = om.group(0)
        sm = re.search(rb"(stream\r?\n)(.*?)(endstream)", block, re.S)
        if not sm:
            _xm_bad = True
            continue
        _blanked = _blank_xmp_fields(sm.group(2))
        if _blanked != sm.group(2):
            new_block = block[:sm.start(2)] + _blanked + block[sm.end(2):]
            data = data[:om.start()] + new_block + data[om.end():]
            changed += 1
    if _xm_bad:
        notes.append("a PDF XMP object is compressed/unparsable; its metadata was "
                     "left as is")
    if not changed:
        notes.append("no PDF metadata value could be blanked")
    return data, notes


_RTF_IDENTITY_RE = re.compile(
    rb"\\(?:\*\\)?(?:author|company|title|operator|manager|subject|keywords|doccomm|"
    rb"category|hlinkbase|template|staticval)(?=[^A-Za-z])", re.I)


def _sanitize_rtf_bytes(data: bytes) -> tuple:
    """(bytes, notes): blank the identity fields of an RTF `{\\info ...}` block.

    RTF is a plain-text format whose `{\\info {\\author ...}{\\company ...}}`
    block carries the same provenance an OOXML core/app part does. The view used
    to copy it byte-for-byte, so the blind judge could read the author and the
    company straight out of the submitted manuscript (F135). Values are blanked
    IN PLACE (same length), so the document stays valid RTF.
    """
    if not data.lstrip()[:5].lower().startswith(b"{\\rtf"):
        return data, ["not a readable RTF document; metadata left as is"]
    pos = 0
    while True:
        m = _RTF_IDENTITY_RE.search(data, pos)
        if m is None:
            break
        start = m.end()
        # Find the closing brace of THIS group, honoring \{ \} escapes and
        # nested groups (an RTF value may contain formatting runs). The match
        # no longer requires a brace directly before the keyword: Word writes
        # `{\info\author Jane}` and userprops/template destinations, which
        # the old `\{\author` pattern never saw (F007).
        depth, j = 1, start
        while j < len(data) and depth:
            ch = data[j:j + 1]
            if ch == b"\\":
                j += 2
                continue
            if ch == b"{":
                depth += 1
            elif ch == b"}":
                depth -= 1
            j += 1
        if depth:
            return data, ["unbalanced RTF group; metadata left as is"]
        close = j - 1
        if data[start:close].strip(b" \t\r\n"):
            # Keep the group BRACES so the RTF stays structurally valid; blank
            # everything else (nested value groups included).
            blank = bytes((c if c in (ord("{"), ord("}"), 10, 13) else 32)
                          for c in data[start:close])
            data = data[:start] + blank + data[close:]
        pos = close + 1
    return data, []


_SVG_METADATA_RE = re.compile(rb"(?is)<metadata\b[^>]*>.*?</metadata\s*>")
_SVG_COMMENT_RE = re.compile(rb"(?s)<!--.*?-->")
_SVG_TOOL_ATTR_RE = re.compile(
    rb"(?i)\s+(?:inkscape|sodipodi|adobe|dc|cc|rdf|i):[\w:-]+\s*=\s*"
    rb"(?:\"[^\"]*\"|'[^']*')")

_SVG_DC_NS = b"http://purl.org/dc/elements/1.1/"
_SVG_DCTERMS_NS = b"http://purl.org/dc/terms/"
_SVG_IPTC_NS = b"http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"
_SVG_RDF_NS = b"http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_SVG_DC_LOCALS = (b"contributor", b"coverage", b"creator", b"date", b"description",
                  b"format", b"identifier", b"language", b"publisher", b"relation",
                  b"rights", b"source", b"subject", b"title", b"type")


def _svg_bound_prefixes(raw: bytes, uri: bytes) -> list:
    """Every prefix bound to `uri` (b"" for the DEFAULT namespace)."""
    out = []
    pat = re.compile(rb"xmlns(?::([A-Za-z_][\w.-]*))?\s*=\s*(?P<q>[\"'])"
                     + re.escape(uri) + rb"(?P=q)")
    for m in pat.finditer(raw):
        prefix = m.group(1) or b""
        if prefix not in out:
            out.append(prefix)
    return out


def _sanitize_svg_bytes(raw: bytes) -> tuple:
    """Strip SVG metadata/comments/tool attributes; record an unparsable gap.

    An SVG is XML and can carry dc:creator/date, RDF metadata and
    inkscape/sodipodi tool attributes into a judge view byte-for-byte (F164).

    XML binds Dublin Core to a PREFIX, so `<d:creator>` under
    `xmlns:d="http://purl.org/dc/elements/1.1/"` is the same metadata as
    `<dc:creator>`; matching the literal `dc:` spelling leaked the author from
    a legal figure with no note (F84). Resolve the prefixes bound to the DC/RDF
    URIs and strip by namespace.
    """
    if b"</svg" not in raw.lower():
        return raw, ["not a readable SVG document; metadata left as is"]
    dc_prefixes = _svg_bound_prefixes(raw, _SVG_DC_NS)
    rdf_prefixes = _svg_bound_prefixes(raw, _SVG_RDF_NS)
    # Dublin Core TERMS and IPTC XMP are DIFFERENT namespaces from dc: and
    # survived the prefix pass, so a legal `<dcterms:creator>` reached the blind
    # view with no note (F008).
    dcterms_prefixes = _svg_bound_prefixes(raw, _SVG_DCTERMS_NS)
    iptc_prefixes = _svg_bound_prefixes(raw, _SVG_IPTC_NS)
    meta_prefixes = list(dict.fromkeys(dc_prefixes + dcterms_prefixes + iptc_prefixes + [p for _u in _XMP_IDENTITY_URIS if b"adobe.com" in _u for p in _svg_bound_prefixes(raw, _u)]))
    out = _SVG_METADATA_RE.sub(b"", raw)
    out = _SVG_COMMENT_RE.sub(b"", out)
    out = _SVG_TOOL_ATTR_RE.sub(b"", out)
    # RDF is not the only carrier: a direct `<dc:creator>` child, an
    # `<rdf:RDF>` block outside `<metadata>`, and `<title>`/`<desc>` text all
    # reach the judge view byte-for-byte (F027).
    out = re.sub(rb"(?is)<dc:[A-Za-z_][\w.-]*\b[^>]*>.*?</dc:[A-Za-z_][\w.-]*\s*>",
                 b"", out)
    for prefix in meta_prefixes:
        if prefix:
            q = re.escape(prefix)
            out = re.sub(rb"(?is)<" + q + rb":[A-Za-z_][\w.-]*\b[^>]*>.*?</" + q
                         + rb":[A-Za-z_][\w.-]*\s*>", b"", out)
            out = re.sub(rb"(?is)<" + q + rb":[A-Za-z_][\w.-]*\b[^>]*/>", b"", out)
        else:
            names = b"|".join(_SVG_DC_LOCALS)
            out = re.sub(rb"(?is)<(" + names + rb")\b[^>]*>.*?</\1\s*>", b"", out)
            out = re.sub(rb"(?is)<(?:" + names + rb")\b[^>]*/>", b"", out)
    out = re.sub(rb"(?is)<rdf:RDF\b[^>]*>.*?</rdf:RDF\s*>", b"", out)
    for prefix in rdf_prefixes:
        if prefix:
            q = re.escape(prefix)
            out = re.sub(rb"(?is)<" + q + rb":RDF\b[^>]*>.*?</" + q
                         + rb":RDF\s*>", b"", out)
    # A default-namespace binding to an identity vocabulary (e.g.
    # `<g xmlns="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">`) puts every
    # unprefixed descendant in that namespace. Remove the declaring element's
    # whole subtree rather than only the Dublin Core local names.
    _default_identity_uris = (_SVG_DC_NS, _SVG_DCTERMS_NS, _SVG_IPTC_NS) + tuple(u for u in _XMP_IDENTITY_URIS if b"adobe.com" in u)
    for _uri in _default_identity_uris:
        _q = re.escape(_uri)
        for _ in range(8):
            _new = re.sub(
                rb"(?is)<([A-Za-z_][\w.-]*)\b[^>]*?\bxmlns\s*=\s*[\"']"
                + _q + rb"[\"'][^>]*>.*?</\1\s*>", b"", out)
            _new = re.sub(
                rb"(?is)<([A-Za-z_][\w.-]*)\b[^>]*?\bxmlns\s*=\s*[\"']"
                + _q + rb"[\"'][^>]*?/>", b"", _new)
            if _new == out:
                break
            out = _new
    out = re.sub(rb"(?is)<(title|desc)\b[^>]*>.*?</\1\s*>", b"", out)
    # A metadata ATTRIBUTE in the same namespace (`d:creator="Alice"`) is not
    # an element and survives the element pass.
    for prefix in meta_prefixes + rdf_prefixes:
        if prefix:
            out = re.sub(rb"(?i)\s+" + re.escape(prefix)
                         + rb":[\w:-]+\s*=\s*(?:\"[^\"]*\"|'[^']*')", b"", out)
    notes = []
    residual = bool(re.search(
        rb"(?is)<metadata\b|<dc:[A-Za-z_]|<dcterms:[A-Za-z_]|<Iptc4xmpCore:[A-Za-z_]",
        out))
    for prefix in meta_prefixes + rdf_prefixes:
        if prefix and re.search(rb"(?is)<" + re.escape(prefix) + rb":[A-Za-z_]", out):
            residual = True
    for _uri in (_SVG_DC_NS, _SVG_DCTERMS_NS, _SVG_IPTC_NS) + tuple(u for u in _XMP_IDENTITY_URIS if b"adobe.com" in u):
        if re.search(rb"(?is)xmlns\s*=\s*[\"']" + re.escape(_uri) + rb"[\"']", out):
            residual = True
    if residual:
        notes.append("an SVG metadata element could not be stripped; inspect the "
                     "judge view for author metadata")
        # Return the OMISSION sentinel: copied bytes would carry the author
        # metadata into the blinded view. `_view_plan` drops a None payload
        # whose note names a metadata gap (F50).
        return None, notes
    return out, notes


def _sanitize_emf_bytes(raw: bytes):
    """(bytes|None, notes): strip EMF identity fields while keeping all graphics.

    The EMF header carries an optional UTF-16 description (often an author or
    application string) and EMR_COMMENT records can carry arbitrary metadata.
    Blank the description and non-EMF+ comment payloads IN PLACE so record sizes
    and offsets stay valid and the drawing renders unchanged (F09). An invalid or
    unrecognizable payload is not copied.
    """
    if len(raw) < 88:
        return None, [".emf image is not a recognizable EMF header; the file was "
                      "omitted from the judge view"]
    try:
        itype = int.from_bytes(raw[0:4], "little")
        hsize = int.from_bytes(raw[4:8], "little")
        sig = int.from_bytes(raw[40:44], "little")
    except Exception:                                              # noqa: BLE001
        return None, [".emf image is not a recognizable EMF header"]
    if itype != 1 or sig != 0x464D4520 or hsize < 88 or hsize > len(raw):
        return None, [".emf image is not a recognizable EMF header; the file was "
                      "omitted from the judge view"]
    out = bytearray(raw)
    try:
        ndesc = int.from_bytes(raw[60:64], "little")
        odesc = int.from_bytes(raw[64:68], "little")
        if ndesc and 0 < odesc < len(raw):
            end = min(len(raw), odesc + ndesc * 2)
            out[odesc:end] = b"\x00" * (end - odesc)
        out[60:64] = b"\x00" * 4
        out[64:68] = b"\x00" * 4
        # Walk the EMF record stream; EMF+ rendering lives in EMR_COMMENT
        # records whose payload starts with "EMF+" and must be preserved.
        off = 0
        for _ in range(1_000_000):
            if off + 8 > len(raw):
                break
            rtype = int.from_bytes(raw[off:off + 4], "little")
            rsize = int.from_bytes(raw[off + 4:off + 8], "little")
            if rsize < 8 or off + rsize > len(raw):
                break
            if rtype == 70 and rsize >= 12:
                dsize = int.from_bytes(raw[off + 8:off + 12], "little")
                dstart = off + 12
                dend = min(off + rsize, dstart + dsize)
                if raw[dstart:dstart + 4] != b"EMF+":
                    out[dstart:dend] = b"\x00" * (dend - dstart)
            if rtype == 14:                          # EMR_EOF
                break
            off += rsize
    except Exception:                                              # noqa: BLE001
        return None, [".emf image metadata could not be sanitized"]
    return bytes(out), []


def _judge_image_bytes(raw: bytes, ext: str):
    """Strip identifying image metadata while preserving the image pixels.

    PNG text/tIME/eXIf chunks and JPEG APP1 (EXIF/XMP), APP13 (IPTC) and COM
    segments are removed in place; the image data is kept. EMF identity fields
    are blanked in place. A zero-byte media placeholder is never produced for a
    readable image (F09).
    """
    if ext == ".png" and raw.startswith(b"\x89PNG\r\n\x1a\n"):
        pos, chunks = 8, [raw[:8]]
        while pos + 12 <= len(raw):
            end = pos + 12 + int.from_bytes(raw[pos:pos + 4], "big")
            if end > len(raw):
                break
            kind = raw[pos + 4:pos + 8]
            if kind in (b"tEXt", b"zTXt", b"iTXt", b"tIME", b"eXIf"):
                pos = end
                continue
            chunks.append(raw[pos:end])
            if kind == b"IEND":
                return b"".join(chunks), []
            pos = end
        if len(chunks) > 1:
            # A synthetic/truncated PNG without IEND still carries valid image
            # chunks; keep them instead of blanking the whole picture.
            return b"".join(chunks), []
    if ext in (".jpg", ".jpeg") and raw.startswith(b"\xff\xd8"):
        out = bytearray(raw[:2])
        pos = 2
        while pos + 2 <= len(raw) and raw[pos] == 0xFF:
            marker = raw[pos + 1]
            if marker == 0xDA:                       # SOS: keep compressed data
                out.extend(raw[pos:])
                return bytes(out), []
            if marker == 0xD8 or marker == 0x01 or 0xD0 <= marker <= 0xD7:
                out.extend(raw[pos:pos + 2])
                pos += 2
                continue
            if pos + 4 > len(raw):
                # Truncated tail: preserve whatever remains after this marker.
                out.extend(raw[pos:])
                return bytes(out), []
            size = int.from_bytes(raw[pos + 2:pos + 4], "big")
            if size < 2 or pos + 2 + size > len(raw):
                # Malformed/truncated segment (common in synthetic test
                # fixtures): drop the segment payload by skipping to the next
                # JPEG marker instead of blanking the whole image.
                nxt = re.search(rb"\xff(?![\x00\xff])", raw[pos + 2:])
                if nxt:
                    pos = pos + 2 + nxt.start()
                    # the marker's own 0xFF is at pos; skip the current marker
                    continue
                out.extend(raw[pos + 2:])
                return bytes(out), []
            end = pos + 2 + size
            # EXIF/XMP, IPTC and comments can identify the candidate.
            if marker not in (0xE1, 0xED, 0xFE):
                out.extend(raw[pos:end])
            pos = end
        if pos >= len(raw):
            return bytes(out), []
        return None, [f"{ext} image metadata could not be safely anonymized; "
                      "provide a metadata-free PNG or JPEG export"]
    if ext in (".emf",):
        return _sanitize_emf_bytes(raw)
    return None, [f"{ext} image metadata could not be safely anonymized; "
                  "provide a metadata-free PNG or JPEG export"]


def _judge_view_omission(notes) -> bool:
    # "metadata left as is" / "not sanitized" is a NAMED anonymity gap: the
    # sanitizer could not remove the metadata, so the file must be omitted
    # instead of copied into a blinded view (F076). EPS was the case that
    # reached this path and is now omitted like an unreadable SVG/RTF.
    return any("unreadable source" in note or "provide a metadata-free" in note
               or "no anonymizing transform" in note
               or "omitted from the judge view" in note
               or "omitted from the view" in note
               or "metadata left as is" in note or "metadata left as-is" in note
               or "is not sanitized" in note
               # The SVG sanitizer names this residual-metadata gap when it
               # returns the omission sentinel; the wording was not recognized,
               # so the raw SVG was written into the blinded view with only a
               # warning (F50).
               or "could not be stripped" in note
               or "inspect the judge view" in note for note in notes)


def _transform_view_file(old_rel: str, src: Path, file_map: dict, omitted=None,
                         reference_tables=None):
    """(transformed bytes | None, notes) for one view file (None = omit/copy gap).

    `omitted` is the view plan's set of source files that cannot be made
    anonymous. References to such a file must be neutralized instead of being
    rewritten onto a name the view does not carry (F01).
    """
    ext = src.suffix.lower()

    def _read() -> tuple:
        try:
            st = src.stat()
        except OSError as e:
            return None, [f"unreadable source ({e}); the file is omitted from the view"]
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PAYLOAD_BYTES:
            # A multi-gigabyte agent-written payload must fail cheaply: stat the
            # source and omit an over-budget/irregular one instead of calling
            # read_bytes() on it (F46). The "unreadable source" wording routes
            # the omission through the caller's named-gap path.
            return None, [f"unreadable source (not a regular file within the "
                          f"{MAX_PAYLOAD_BYTES // (1024 * 1024)} MiB payload budget); "
                          f"the file is omitted from the view"]
        try:
            return src.read_bytes(), []
        except OSError as e:
            # One unreadable payload must not abort judge materialization
            # (F105): the caller omits it and records a named gap.
            return None, [f"unreadable source ({e}); the file is omitted from the view"]

    def _named_gap_is_omission(data, notes) -> tuple:
        """A sanitizer result that NAMES a metadata gap is an omission.

        `_sanitize_ooxml_bytes`/`_sanitize_rtf_bytes`/`_sanitize_svg_bytes`
        return the ORIGINAL bytes together with "metadata left as is" when they
        cannot parse a payload. `_view_plan` only omits a file whose bytes are
        None, so those files used to survive into the blinded view byte-for-byte
        with their author metadata (F12). Recognize the same words the planner
        itself uses and drop the bytes here, before the plan is drawn.
        """
        if data is not None and _judge_view_omission(notes):
            return None, list(notes)
        return data, list(notes)

    if ext in VIEW_IMAGE_EXTS:
        raw, notes = _read()
        return (None, notes) if raw is None else _judge_image_bytes(raw, ext)
    if ext in VIEW_LEGACY_DOC_EXTS:
        return None, ["legacy .doc metadata is unsupported; provide a metadata-free "
                      "DOCX or PDF export"]
    if ext == ".svg":
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        return _named_gap_is_omission(*_sanitize_svg_bytes(raw))
    if ext == ".eps":
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        # EPS is PostScript, not XML: its %%Creator/%%CreationDate/
        # %%DocumentData comments cannot be stripped safely here, so the file
        # is OMITTED like an unreadable SVG/RTF and the gap is named (F164/F35).
        return None, ["EPS vector metadata (creator/date/document data) is not "
                      "sanitized; metadata left as is in the judge view"]
    if ext == ".gz":
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        inner_rel = str(old_rel)[:-3]
        if not _view_is_text(inner_rel):
            return None, [f".gz payload wraps a non-text member "
                          f"({Path(inner_rel).suffix or 'no extension'}); it has no "
                          f"anonymizing transform and is omitted from the judge view"]
        data, note = _gunzip_text_bounded(raw, _VIEW_SANITIZE_MAX_FILE)
        if data is None:
            return None, [f"{note}; the file is omitted from the judge view"]
        text = data.decode("utf-8", "surrogateescape")
        if Path(inner_rel).suffix.lower() in (".html", ".htm"):
            text = _sanitize_html_text(text)
        text = _rewrite_view_references(text, old_rel, file_map[old_rel], file_map,
                                        omitted, reference_tables)
        text = normalize_handoff_markers(text).replace(PLACEHOLDER_TOKEN, "[TO BE COMPLETED")
        return _gzip_view_payload(text.encode("utf-8", "surrogateescape")), []
    if _view_is_text(old_rel):
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        text = raw.decode("utf-8", "surrogateescape")
        if ext in (".html", ".htm"):
            text = _sanitize_html_text(text)
        text = _rewrite_view_references(text, old_rel, file_map[old_rel], file_map,
                                        omitted, reference_tables)
        # The pipeline's hand-off marker prefix must not identify a package as
        # "revised by the pipeline"; the payload the author fills in stays.
        text = normalize_handoff_markers(text).replace(PLACEHOLDER_TOKEN, "[TO BE COMPLETED")
        return text.encode("utf-8", "surrogateescape"), []
    if ext in VIEW_RTF_EXTS:
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        return _named_gap_is_omission(*_sanitize_rtf_bytes(raw))
    if ext in VIEW_OOXML_EXTS or ext in VIEW_PDF_EXTS:
        raw, _bad = _read()
        if raw is None:
            return None, _bad
        # The sanitized bytes do not depend on the view seed: the same figure or
        # document appears in many views, so cache by content (bounded).
        kind = "ooxml" if ext in VIEW_OOXML_EXTS else "pdf"
        # The sanitized OOXML bytes depend on the package's rename map (a
        # relationship target follows it), so content alone is not the cache
        # key (F18).
        _map_key = (hashlib.sha256(repr(sorted(file_map.items())).encode("utf-8")).hexdigest()
                    if kind == "ooxml" else "")
        key = (kind, hashlib.sha256(raw).hexdigest(), _map_key)
        with _VIEW_EXPECT_LOCK:
            hit = _VIEW_SANITIZE_CACHE.get(key)
        if hit is not None:
            return hit[0], hit[1]
        if kind == "ooxml" and ext in (".docx", ".docm"):
            # A readable ZIP is not a Word document. The judge view must not
            # carry an unopenable `.docx` (or an arbitrary zip) with no named
            # gap; require the OPC minimum the repo's own docx gate enforces
            # (F127). The lower-level sanitizer stays usable on partial parts.
            _bad = _ooxml_word_readability(raw)
            if _bad:
                return None, [f"not a readable OOXML package ({_bad}); "
                              f"metadata left as is"]
        data, notes = (_sanitize_ooxml_bytes(raw, file_map=file_map, old_rel=old_rel)
                       if kind == "ooxml" else _sanitize_pdf_bytes(raw))
        if kind == "pdf" and any("compressed/unparsable" in note
                                 or "could not be resolved" in note
                                 or "not a delimited" in note for note in notes):
            return None, [*notes, "PDF metadata could not be safely anonymized; "
                          "provide a metadata-free PDF export"]
        data, notes = _named_gap_is_omission(data, notes)
        if data is None:
            # F12/F18: malformed or attachment-carrying payloads are omitted,
            # not written into the judge view with their metadata.
            return None, notes
        if (len(raw) <= _VIEW_SANITIZE_MAX_FILE
                and len(_VIEW_SANITIZE_CACHE) < _VIEW_SANITIZE_MAX_ENTRIES
                and _VIEW_SANITIZE_TOTAL["bytes"] + len(data) <= _VIEW_SANITIZE_MAX_TOTAL):
            with _VIEW_EXPECT_LOCK:
                _VIEW_SANITIZE_CACHE[key] = (data, notes)
                _VIEW_SANITIZE_TOTAL["bytes"] += len(data)
        return data, notes
    # An extension with no anonymizing transform (.odt/.epub/legacy .xls/.ppt,
    # a zip, ...) would otherwise be copied byte-for-byte and carry its author
    # metadata into the blinded view (F62). It is omitted instead; the view plan
    # also neutralizes references to it.
    return None, [f"{ext or 'no extension'} payload has no anonymizing transform; "
                  "it cannot be made anonymous (provide a metadata-free PDF/PNG "
                  "or a plain-text source)"]


_PDF_SOURCE_EXTS = (".tex", ".ltx", ".docx", ".doc", ".md", ".rst", ".txt")


def _doc_content_key(rel: str) -> str:
    """Document identity ignoring the version token AND the file extension."""
    key = _doc_rename_key(rel)
    p = Path(key)
    parent = p.parent.as_posix()
    prefix = "" if parent in (".", "") else parent + "/"
    return prefix + p.stem.lower()


def _pdf_regeneration_sources(files: list, omitted: dict) -> dict:
    """{omitted PDF rel: editable source rel} for the judge to re-render.

    A PDF whose identifying metadata cannot be blanked is omitted from the
    judge view (its bytes cannot be made anonymous). The judge is told to
    regenerate a compiled PDF from its editable source rather than score its
    absence, so record the source when the same document is still in the view.
    A PDF with no source is omitted with the ordinary named gap: nothing can
    regenerate it.
    """
    by_key = {}
    for rel, _src in files or ():
        if rel in (omitted or {}):
            continue
        if Path(rel).suffix.lower() not in _PDF_SOURCE_EXTS:
            continue
        by_key.setdefault(_doc_content_key(rel), rel)
    out = {}
    for rel, notes in (omitted or {}).items():
        if Path(rel).suffix.lower() != ".pdf":
            continue
        # Only a metadata-sanitization failure is regenerable. A PDF omitted
        # because its source was unreadable or over the payload budget has no
        # readable source to re-render; calling it "regenerated" suppressed the
        # named gap for a file the judge never receives.
        _meta_reason = re.compile(
            r"(?i)metadata|/Info dictionary|object stream|compressed/unparsable|"
            r"not sanitized|not anonym")
        if not any(_meta_reason.search(str(n)) for n in (notes or ())):
            continue
        source = by_key.get(_doc_content_key(rel))
        if source:
            out[rel] = source
    return out


def _view_plan(files: list, r: int, vid: str, view_seed: str,
               memo: dict = None) -> tuple:
    """(file_map, surviving_files, omitted) for one judge view.

    The anonymous layout used to be drawn over EVERY corpus file and a later
    sanitizer decision could omit a file, leaving its already-rewritten name in
    the view with no bytes behind it (F01).  Omission is therefore decided
    first; the layout is drawn again from the survivors only, so every name the
    view writes is a name the view carries.  `expected_view_digest()` and
    `build_judge_view()` both use this one plan and share one transform memo.
    """
    _dir_names, full_map = _view_layout(files, r, vid, view_seed)
    map_key = _view_map_fingerprint(full_map, None) if memo is not None else None
    omitted = {}
    for rel, src in files:
        data, notes = _transform_view_cached(rel, src, full_map, None,
                                             memo, map_key)
        if data is None and _judge_view_omission(notes):
            omitted[rel] = list(notes or [])
    if not omitted:
        return full_map, list(files), omitted
    survivors = [(rel, src) for rel, src in files if rel not in omitted]
    _dir_names, file_map = _view_layout(survivors, r, vid, view_seed)
    return file_map, survivors, omitted


@_limit_stage_cpu(lambda ctx, r, vid, *args, **kwargs: f"round {r} judge view for {vid}")
def expected_view_digest(ctx: Ctx, r: int, vid: str, view_seed: str,
                         memo: dict = None) -> list:
    """The content multiset a judge view of `vid` with `view_seed` must have.

    The view is NOT byte-identical to its source corpus: references are rewritten
    to the anonymous names and document metadata is sanitized. This computes the
    expected digests with exactly the same transform, and caches the result keyed
    by the SOURCE content (so a corpus change is still detected).
    """
    if memo is None:
        memo = {}
    files = corpus_files_for_view(ctx, r, vid)
    # The transform depends on each file's RELATIVE PATH (reference rewriting
    # resolves against it), not only on its bytes: a rename with identical
    # content must not reuse the old expected view (F10).
    # A chmod-000 payload must not abort judge materialization: the sentinel
    # makes the view compare as stale (and the build records the gap) instead
    # of raising PermissionError out of this function.
    src_key = tuple(sorted((rel, sha256_files([p], on_error="<unreadable>")[0])
                           for rel, p in files))
    key = (int(r), str(vid), str(view_seed), src_key)
    with _VIEW_EXPECT_LOCK:
        hit = _VIEW_EXPECT_CACHE.get(key)
    if hit is not None:
        return hit
    file_map, survivors, omitted = _view_plan(files, r, vid, view_seed, memo=memo)
    map_key = _view_map_fingerprint(file_map, omitted) if memo is not None else None
    digs = []
    for old_rel, src in survivors:
        data, _notes = _transform_view_cached(old_rel, src, file_map, omitted,
                                              memo, map_key)
        if data is None and _judge_view_omission(_notes):
            # _view_plan already omitted this file; a source that became
            # unreadable between the plan and here is omitted by the build too.
            continue
        digest = (hashlib.sha256(data).hexdigest() if data is not None
                  else sha256_files([src], on_error="<unreadable>")[0])
        # The anonymous NAME is part of the expected identity (F-015): a view
        # whose files carry the right bytes under the wrong names is not the
        # view this corpus materializes.
        digs.append((file_map[old_rel], digest))
    digs = sorted(digs)
    with _VIEW_EXPECT_LOCK:
        if len(_VIEW_EXPECT_CACHE) > 5000:
            _VIEW_EXPECT_CACHE.clear()
        _VIEW_EXPECT_CACHE[key] = digs
    return digs


@_limit_stage_cpu(lambda ctx, r, vid, *args, **kwargs: f"round {r} judge view for {vid}")
def build_judge_view(ctx: Ctx, r: int, vid: str, dst: Path, stamp: float,
                     view_seed: str, memo: dict = None) -> None:
    r"""Materialize a version as an ANONYMOUS judge view.

    What a judge can see must not carry information that could bias a
    comparison, so this is deliberately NOT a copy of the package's own names:

      * ONLY SUBMISSION CONTENT IS IN THE VIEW: the version's corpus minus its
        revision auxiliaries, its bookkeeping/report files, its process scratch
        and every derived output whose editable source is in the package
        (corpus_dir_view_files() / _is_view_excluded_file()), so neither the
        file SET (a package an agent went over loses the by-products the
        untouched original keeps) nor a file's CONTENT (a build log names
        absolute paths and the build date) can say whether -- or by what -- a
        package was worked on. The judge gets the SOURCES (a .bib rather than
        its .bbl, a .docx/.tex rather than its PDF) and can compile or render
        them itself;
      * every directory becomes "d01", "d02", ... and every file becomes
        "f0001<ext>", "f0002<ext>", ... -- the assignment is a salted random
        permutation PER VIEW, so the same document gets a DIFFERENT anonymous
        name in the target and in every opponent (no cross-view correlation),
        while the file extension (the file type the judge needs to read it) and
        the tree SHAPE (which files sit together) are preserved;
      * REFERENCES ARE REWRITTEN: text files that point at other files
        (\input/\include/\includegraphics/\addbibresource/\bibliography, build
        scripts, \graphicspath entries) are rewritten to the anonymous names, so
        a LaTeX/Word package stays COMPILABLE inside the sandbox (the relative
        tree shape is preserved);
      * METADATA IS SANITIZED: OOXML (docx/xlsx/pptx) core/app/custom
        properties and tracked-change/comment author+date attributes are
        neutralized and every zip entry gets one fixed timestamp; a PDF's
        /Info, /ID and uncompressed XMP values are blanked IN PLACE (equal
        length, so the xref stays valid). Where a PDF stores its metadata in a
        compressed/unparsable object, the sanitizer says so and leaves it; the
        judge prompt still forbids using any metadata as evidence;
      * no source mtimes, modes, ownership, ACLs, xattrs or other attributes
        survive (files are written by content only);
      * the whole view is then stamped with one mtime and one mode (0o644 for
        files, 0o755 for directories, then 0o444/0o555 for the judge's
        materialized target/ and field/ views so the documented read-only
        input contract is enforced), so no timestamp or permission bit can
        order the packages or reveal provenance.

    Files that NO judge sees (sandboxes, pins, published winners, integration
    views) keep their names, timestamps, modes and attributes -- see
    build_corpus_dir.
    """
    if memo is None:
        memo = {}
    files = corpus_files_for_view(ctx, r, vid)
    file_map, survivors, omitted = _view_plan(files, r, vid, view_seed, memo=memo)
    map_key = _view_map_fingerprint(file_map, omitted) if memo is not None else None
    # The low-level builder records the named gaps for every omitted file and
    # may legitimately produce an empty directory for an all-omitted corpus;
    # the PIPELINE entry point (`ensure_judge_view`) refuses that view.
    dst.mkdir(parents=True, exist_ok=True)
    _transform_warnings = []
    # An un-anonymizable PDF whose editable source is still in the view is a
    # REGENERATION target, not a lost file: the judge renders the PDF itself
    # (the judge prompt says so) and the source carries every byte that is
    # scored. Only a PDF with no source remains an ordinary named gap.
    _regen = _pdf_regeneration_sources(files, omitted)
    _regen_notes = {}
    for rel in sorted(_regen):
        _regen_notes[rel] = (
            f"{rel}: metadata could not be blanked; omitted from the judge view -- "
            f"the judge regenerates it from the editable source {_regen[rel]}"[:400])
    for rel, _omitted_notes in sorted(omitted.items()):
        # A file the plan omitted is a named gap. It is not in file_map, so no
        # reference was rewritten to a name the view does not carry (F01/F62).
        if rel in _regen:
            continue
        _why = (_omitted_notes[-1] if _omitted_notes
                else "the file cannot be made anonymous")
        _transform_warnings.append(
            f"{rel}: {_why}; omitted from the judge view"[:400])
    for rel, src in survivors:
        out = dst / file_map[rel]
        out.parent.mkdir(parents=True, exist_ok=True)
        data, _notes = _transform_view_cached(rel, src, file_map, omitted,
                                              memo, map_key)
        for _note in _notes or []:
            # A sanitizer note that says metadata was LEFT IN PLACE is an
            # unresolved anonymity gap. It used to be discarded here, so the
            # documented limitation never reached the stage/decision record
            # (F23).
            _low = str(_note).lower()
            if any(_m in _low for _m in ("left as is", "left as-is", "uncompressed",
                                         "compressed/unparsable", "not stripped",
                                         "could not be blanked", "budget", "could not be made anonymous", "could not be sanitized")):
                _transform_warnings.append(
                    f"{rel} (judge view {file_map[rel]}): {_note}"[:400])
        if data is None and _judge_view_omission(_notes):
            # The plan already decided survival; a source that became
            # unreadable in between is still a named gap.
            _transform_warnings.append(
                f"{rel}: {_notes[-1]}; omitted from the judge view"[:400])
            continue
        if data is None:
            # Every payload whose transform returned None is an omission: the
            # plan already excluded such files, and a source that changed to
            # unreadable between plan and write must be omitted too. There is
            # no copy-as-is survivor (F35); never copy raw bytes into the view.
            _transform_warnings.append(
                f"{rel}: {(_notes[-1] if _notes else 'the file cannot be made anonymous')}; "
                f"omitted from the judge view"[:400])
            continue
        # Atomic no-follow writer: a planted symlink entry is replaced, not
        # written through, and an interrupted write cannot leave a
        # truncated judge-view file that still affects later digests (F48).
        write_bytes_atomic(out, data)
        try:
            os.chmod(out, 0o644)
        except OSError:
            pass
    # Persist outside the judge view so the decision can identify each gap.
    key = "%d:%s:%s" % (int(r), vid,
                        hashlib.sha256(str(view_seed).encode("utf-8")).hexdigest()[:12])
    state = getattr(ctx, "state", None)
    if isinstance(state, dict):
        gaps = state.get("view_transform_warnings") or {}
        _regen_state = state.get("view_regenerate_pdfs") or {}
        changed = key in gaps or bool(_transform_warnings) or key in _regen_state or bool(_regen_notes)
        if _transform_warnings:
            gaps[key] = _transform_warnings
            state["view_transform_warnings"] = gaps
        else:
            gaps.pop(key, None)
        if _regen_notes:
            _regen_state[key] = dict(_regen_notes)
            state["view_regenerate_pdfs"] = _regen_state
        else:
            _regen_state.pop(key, None)
        if changed and hasattr(ctx, "save_state"):
            ctx.save_state()
    if _transform_warnings:
        print("  [judge-view] WARNING: %d file(s) could not be fully sanitized in %s/%s "
              "(recorded in state.json view_transform_warnings)"
              % (len(_transform_warnings), vid, key))
    if _regen_notes:
        print("  [judge-view] %d un-anonymizable PDF(s) omitted in %s/%s; their editable "
              "source stays in the view and the judge regenerates them"
              % (len(_regen_notes), vid, key))
    for sub in [dst, *sorted(dst.rglob("*"))]:
        if sub.is_dir():
            try:
                os.chmod(sub, 0o755)
            except OSError:
                pass
    stamp_tree(dst, stamp)


@_limit_stage_cpu(lambda ctx, r, vid, *args, **kwargs: f"round {r} judge view for {vid}")
def ensure_judge_view(ctx: Ctx, r: int, vid: str, dst: Path, stamp: float,
                      view_seed: str) -> bool:
    """build_judge_view() with the partial-copy repair of ensure_copy().

    A judge view is compared by the CONTENT MULTISET of its TRANSFORMED files
    (anonymous names, rewritten references, sanitized metadata) and rebuilt when
    it does not match the current corpus.
    """
    memo = {}
    want = expected_view_digest(ctx, r, vid, view_seed, memo=memo)
    if not want:
        raise RuntimeError(
            f"the judge view for {vid!r} has no files: an empty view cannot be "
            f"accepted as fresh")
    if dst.is_dir() and judge_view_digest(dst) == want:
        return False
    if dst.exists() or dst.is_symlink():
        # A dangling symlink at `dst` makes exists() False; mkdir then raises
        # FileExistsError and the derived view can never be rebuilt (F188).
        rmtree_force(dst, ignore_errors=True)
    build_judge_view(ctx, r, vid, dst, stamp, view_seed, memo=memo)
    return True


def judge_view_seed_for(ctx: Ctx, r: int, target_vid, judge_index) -> str:
    """The per-session view seed, reconstructible from a judge run record.

    `materialize_judges` derives it as salt|opaque-token|judge-index; storing
    nothing extra is enough for the postcheck and the freshness revalidation to
    recompute the expected (transformed) digests of every view.
    """
    return (f"{judge_salt_of(ctx)}|{judge_token_for(ctx, r, target_vid)}|"
            f"{int(judge_index)}")


def sample_labels(r: int, vid: str, j: int, k: int, salt: str = "") -> list:
    """Randomized opponent labels for one judge session.

    Seeded from (round, target version, judge index) AND the per-root secret, so
    a re-run of the same root is reproducible while the label -> version map
    cannot be recomputed inside the sandbox. Round, version id and judge index
    are all small, enumerable values that the judge is partly TOLD (the prompt
    states the round and the judge index), so without the salt a judge that
    knows this pipeline could brute-force which label is the previous champion
    or the later arm. The salt is the same per-root secret that keeps the
    session token opaque (see judge_token_for); the map itself still lives only
    in the run record.
    """
    seed = int(hashlib.sha256(f"paper-round-field|{r}|{vid}|{j}|{salt}".encode("utf-8"))
               .hexdigest()[:16], 16)
    labels = [f"v{i}" for i in range(1, k + 1)]
    random.Random(seed).shuffle(labels)
    return labels


def freshness_vid(rec: dict):
    """The round-local version id a run produces (None for guided-review/judge runs).

    The run record carries `produces` for every content-producing arm, which is
    what keeps the mapping correct for any M/N plan instead of re-deriving it
    from the run id.
    """
    if rec.get("kind") == "a1":
        return A1_ID
    vid = rec.get("produces")
    if vid and is_fresh_vid(vid):
        return str(vid)
    legacy = _vid_from_run_id(rec.get("id"))
    if legacy:
        return legacy
    return None


def _vid_from_run_id(run_id) -> str:
    """The round-local version a run id names ("r2_a3_revise" -> "a3"), or None."""
    m = re.match(r"^r\d+_([a-z]+\d+?)(?:_revise)?$", str(run_id or ""))
    if m and is_fresh_vid(m.group(1)) and m.group(1) != A1_ID:
        return m.group(1)
    return None


# =====================================================================
# SANDBOX MATERIALIZATION (staged + idempotent)
# =====================================================================

def stash_logs(sb: Path, logs_dir: Path, rid: str, attempt: int = None) -> list:
    """Preserve agent logs before a sandbox is removed (rebuild/retry).

    Returns the archived paths, so the attempt record can POINT at the
    transcript of the attempt it belongs to: a bare `<run>._agent.log` is unique
    but does not say which attempt wrote it (the 2026-09-22 root kept attempt 1's
    15 MB transcript as `r1_guided_review._agent.log` with nothing referring to it).
    """
    moved = []
    if not _safe_state_segment(rid):
        die(f"refusing to archive logs for unsafe run id {rid!r} (it must be one path "
            f"component); repair state.json")
    if sb.is_dir():
        logs_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(sb.glob("_agent.log*")):
            try:
                # A run can be retried several times per second-resolution stamp;
                # a fixed name would overwrite the earlier attempt's log, which is
                # the only evidence of what that attempt actually did.
                name = (f"{rid}.attempt-{int(attempt)}.{f.name}" if attempt
                        else f"{rid}.{f.name}")
                dest = unique_path(logs_dir / name)
                shutil.move(str(f), str(dest))
                moved.append(dest)
            except OSError:
                pass
    return moved


def _state_counter(rec: dict, name: str) -> int:
    """One non-negative integer counter from a run record, 0 when unreadable.

    `attempts`/`attempts_done`/`stage_attempts` and the auxiliary counters are
    schema-accepted as arbitrary JSON and `Ctx.load` does not normalize them.
    A hand-edited `Infinity` (or any non-numeric value) must read as 0, never
    abort a status report or a bump (F01).
    """
    v = rec.get(name)
    if not is_int(v):
        return 0
    return int(v)


def bump_attempt(rec: dict) -> int:
    """Number one session that wrote into the run: since-reset count + total.

    `attempts` numbers the RECORDED sessions since the last reset (`retry
    --run`, a revalidation reset); `attempts_done` never goes back, so the
    attempt that wrote a sandbox keeps its number (and therefore its archive
    directory and its log name) across a reset.

    This is an IDENTITY counter, not the retry budget: a CONTINUATION, a scoped
    ARTIFACT-REPAIR session and a re-verify all need a number (two records must
    never share one), but none of them is a retry of the stage. The driver's
    retry budget is a separate, per-invocation counter (and `stage_attempts`
    is the cumulative full-launch history); mixing the record count with the
    budget made a run report "[attempt 5/3]" (2026-11-12, r1_a2_revise: two
    re-verifies between three launches), which reads as if the retry policy had
    overrun.
    """
    # `attempts`/`attempts_done` are schema-accepted as arbitrary JSON and
    # `Ctx.load` does not normalize them; a hand-edited non-numeric counter
    # aborted run/retry before the attempt was recorded (F055).
    rec["attempts"] = _state_counter(rec, "attempts") + 1
    rec["attempts_done"] = _state_counter(rec, "attempts_done") + 1
    return rec["attempts_done"]


def bump_stage_attempt(rec: dict) -> int:
    """Count one FULL stage attempt -- a fresh agent session for the stage.

    This is the run's cumulative full-launch count (the `full` half of the status
    table's `FULL+AUX` cell and the history). The retry budget itself is tracked
    per invocation by the driver (`attempts/run`, a live `attempts_left`
    counter): one FAILED attempt cycle spends one slot, and a scoped repair or a
    CONTINUATION that fails spends the slot of the attempt it serves, not an
    extra one. Auxiliary sessions are counted separately (`bump_scoped_repair`,
    `bump_continuation`, `bump_reverification`) so that neither the console nor
    the status table can present them as retries of the stage.
    """
    rec["stage_attempts"] = _state_counter(rec, "stage_attempts") + 1
    return rec["stage_attempts"]


def _bump_aux(rec: dict, key: str) -> int:
    rec[key] = _state_counter(rec, key) + 1
    return rec[key]


def bump_scoped_repair(rec: dict) -> int:
    """Count one scoped artifact-repair session (its own count, never a retry)."""
    return _bump_aux(rec, "scoped_repairs")


def bump_continuation(rec: dict) -> int:
    """Count one CONTINUATION session (its own count, never a retry)."""
    return _bump_aux(rec, "continuation_sessions")


def bump_reverification(rec: dict) -> int:
    """Count one re-postcheck of a failed process's complete artifacts.

    A re-verify runs no agent at all; it only gives the same attempt a second
    look, so it is recorded here instead of being charged to the retry budget.
    """
    return _bump_aux(rec, "reverifications")


def stage_attempts(rec: dict) -> int:
    """The number of FULL stage attempts recorded for the run (cumulative)."""
    return _state_counter(rec, "stage_attempts")


def stage_attempt_count(rec: dict) -> int:
    """The full-attempt count for a report, with a pre-split record's fallback.

    A record written before the split (or built by hand in a test) counted every
    session as an attempt; it must never be reported as "0 attempt(s)".
    """
    n = stage_attempts(rec)
    if n:
        return n
    return _state_counter(rec, "attempts")


def auxiliary_sessions(rec: dict) -> int:
    """How many sessions ran for this run WITHOUT being a full stage retry."""
    return sum(_state_counter(rec, key) for key in
               ("scoped_repairs", "continuation_sessions", "reverifications"))


def auxiliary_session_summary(rec: dict) -> str:
    """`N scoped repair(s), M continuation(s), K re-verification(s)` (empty if none)."""
    parts = []
    for key, noun in (("scoped_repairs", "scoped repair"),
                      ("continuation_sessions", "continuation"),
                      ("reverifications", "re-verification")):
        n = _state_counter(rec, key)
        if n:
            parts.append(f"{n} {noun}{'' if n == 1 else 's'}")
    return ", ".join(parts)


def attempt_split_cell(rec: dict) -> str:
    """`2+1` -- full stage attempts plus the auxiliary sessions, for the run table.

    The `+` part is shown only when an auxiliary session ran, so an ordinary
    run's cell stays a plain number. The two numbers are the run's LIFETIME
    history (the retry budget itself is per invocation and is reported on the
    console); keeping them apart is what stops the table from reading a scoped
    repair or a re-verify as a retry.
    """
    full, aux = stage_attempt_count(rec), auxiliary_sessions(rec)
    return f"{full}+{aux}" if aux else str(full)


def attempt_number(rec: dict) -> int:
    """The 1-based number of the attempt the record's live sandbox belongs to."""
    v = rec.get("attempts_done")
    if not is_int(v):
        # `_json_revive` turns "Infinity"/"NaN" into non-finite floats, and a
        # hand-edited JSON true is a bool (an int subclass), never a count
        # (F39).
        return 1
    return max(1, int(v))


def next_attempt_number(rec: dict) -> int:
    """The number the NEXT attempt of this run will carry (see `attempt_number`)."""
    v = rec.get("attempts_done")
    if not is_int(v):
        return 1
    return max(1, int(v) + 1)


def sandbox_attempts(rec: dict) -> list:
    """The attempt numbers whose work lives in the CURRENT sandbox of `rec`.

    Every entry whose sandbox was already kept starts a new group, so with the
    scoped repair in play a kept sandbox may hold a stage attempt AND the repair
    session that followed it in the same directory (both are attempts of the run).
    """
    out = []
    for e in (rec.get("attempts_log") if isinstance(rec.get("attempts_log"), list) else []):
        # `attempts_log` is schema-accepted as any JSON value: a string member
        # or a non-numeric `attempt` must be ignored, never crash the archive
        # of a failed sandbox (F053).
        if not isinstance(e, dict):
            continue
        if e.get("sandbox_moved_to") or (e.get("archive") and e.get("archived")):
            out = []
            continue
        try:
            n = int(e.get("attempt") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if n:
            out.append(n)
    return out


def failed_sandbox_dir(ctx: Ctx, rec: dict, attempt: int = None) -> Path:
    """`runs/<run>_try<N>_failed/` -- `N` counts the run's FAILED TRIES (1-based).

    The number is the failure ordinal, not the attempt ordinal: the operator's
    handle on the evidence is "the sandbox of try 1 / try 2", and the attempts
    inside a kept sandbox (a stage attempt plus the repair session that ran in it)
    are recorded in its `record.json` and in `attempts_log`.
    """
    rid = str(rec.get("id"))
    if not _safe_state_segment(rid):
        die(f"refusing a failed-sandbox path for unsafe run id {rid!r} (it must be one "
            f"path component); repair state.json")
    # The run id is a filename component from state.json: escape glob
    # metacharacters or a tampered id (`*`) makes this count other runs'
    # archives (F060).
    try:
        n = int(attempt or 0)
    except (TypeError, ValueError, OverflowError):
        # A non-finite/`1e400` attempt ordinal has no integer spelling; fall
        # back to the directory count instead of aborting the archive (F19).
        n = 0
    n = n or (len(list(ctx.runs_dir.glob(
        f"{glob.escape(rid)}_try*_failed"))) + 1)
    return ctx.runs_dir / (rid + FAILED_SUFFIX_FMT.format(n=n))


def _attempt_messages(msgs) -> list:
    """The COMPLETE message list of one attempt, for the run record.

    No message-count cap: every error and every warning of every attempt (the
    first one, the first retry, the second retry, ...) is recorded, because a
    truncated list is how two of attempt 1's three problems disappeared on the
    2026-09-22 root. Only a pathological total size is cut (512 KB per list), and
    then the note says exactly how many messages were left out -- they are still
    in the attempt's archive and in the run log.
    """
    msgs = [str(m) for m in list(msgs or [])]
    out, used = [], 0
    for i, m in enumerate(msgs):
        text = m[:ATTEMPT_MESSAGE_LIMIT]
        if used + len(text) > ATTEMPT_LIST_BYTES_LIMIT:
            out.append(f"... {len(msgs) - i} further message(s) were NOT copied into "
                       f"state.json (this attempt's list exceeds "
                       f"{ATTEMPT_LIST_BYTES_LIMIT // 1024} KiB); the complete list is in the "
                       f"attempt's archived record.json and in the run log under reports/")
            break
        out.append(text)
        used += len(text)
    return out


def record_attempt(ctx: Ctx, rec: dict, ok: bool, errors=None, warnings=None,
                   source: str = "postcheck") -> dict:
    """Append ONE attempt's diagnostics to the run record (never overwritten).

    `postcheck`/`last_error` describe the LAST attempt only, so a run that failed
    twice reported one failure and lost the other. This is the history: which
    gates fired in which attempt, in order, with the timing, the decision-artifact
    quality report, the marker's own summary, and where that attempt's artifacts
    and transcript were kept.
    """
    entry = {
        "attempt": attempt_number(rec),
        "source": source,
        # The ATTEMPT's own start, not the run's first one: `rec["started"]` is
        # set once and kept, so a run retried an hour later used to report the
        # original start for every attempt.
        **_attempt_history_timing(rec),
        "status": rec.get("status"),
        "ok": bool(ok),
        # The attempt's own diagnostic when the process died with an EMPTY
        # error list: `attempt_history_lines` reads this key from the entry,
        # but the entry never carried it, so such an attempt always printed
        # "agent process failed: no message".
        "last_error": rec.get("last_error"),
        # The TRUE totals, next to the (complete, but size-capped) lists: an
        # operator can see at a glance how many problems an attempt carried even
        # if a pathological list was cut.
        "n_errors": len(list(errors or [])),
        "n_warnings": len(list(warnings or [])),
        "errors": _attempt_messages(errors),
        "warnings": _attempt_messages(warnings),
        "artifact_quality": rec.get("artifact_quality") or None,
        "summary": rec.get("summary") or None,
        "sandbox": rec.get("sandbox"),
        "prompt": PROMPT_FILE,
        # Which CLI session produced this attempt (used by the CONTINUATION).
        "agent_session_id": rec.get("agent_session_id"),
        # The turn cap THIS attempt ran under, and whether it was enforceable
        # and hit. `rec` keeps only the current attempt's values, so a history
        # entry without them lost a cap-hit verdict as soon as the run was
        # retried; the per-attempt record is where the operator reads it.
        "max_turns": rec.get("max_turns"),
        "turn_cap_hit": rec.get("turn_cap_hit"),
        "turn_cap_enforced": rec.get("turn_cap_enforced"),
        # `postcheck` is schema-accepted as any JSON value (p08:1459): a list
        # or scalar made the FAILURE path raise AttributeError and lost the
        # attempt record instead of recording the malformed shape (F03).
        "checked_at": ((rec.get("postcheck") or {}).get("checked_at")
                       if isinstance(rec.get("postcheck"), dict) else None),
        # Filled in when the failed sandbox is actually kept (moved): the attempt
        # record must not claim a path that does not exist yet (`sandbox_attempts`
        # reads this field to tell which attempts share the live sandbox).
        "archive": None,
        "sandbox_moved_to": None,
        "agent_log": None,
    }
    # `attempts_log` is schema-accepted as any JSON value: a string/scalar
    # made `history[-1].get` (or `.append`) raise, so a damaged/legacy state
    # could not record its next attempt (F04). Replace a malformed container;
    # keep a malformed MEMBER so the history renderer still counts it.
    history = rec.get("attempts_log")
    if not isinstance(history, list):
        history = []
        rec["attempts_log"] = history
    if (history and isinstance(history[-1], dict)
            and history[-1].get("attempt") == entry["attempt"]):
        history[-1] = entry                  # the same attempt, re-postchecked
    else:
        history.append(entry)
    if len(history) > ATTEMPTS_LOG_LIMIT:
        del history[:-ATTEMPTS_LOG_LIMIT]
    return entry


def _inputs_generation(rec: dict):
    """One digest of the inputs a run was materialized from, or None.

    Used to tie an archived failed trial to the input generation it was built
    from: after `revalidate_round_inputs` replaces the upstream bytes, an old
    archive must not be promoted as the current attempt's result (F98).
    """
    man = rec.get("inputs_manifest") if isinstance(rec, dict) else None
    if not isinstance(man, dict) or not man:
        return None
    try:
        blob = json.dumps(man, sort_keys=True, default=str).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(blob).hexdigest()


def _trial_output_dirs(kind: str) -> tuple:
    """The stage's own output area(s), from the shared signal-directory map."""
    return tuple(SIGNAL_ALT_DIRS.get(str(kind or ""), ()))


# The materializer seeds the stage's output directory with its inputs and
# scratch (the revise package's base copies, `work/`, the corpus/evidence
# areas, ...). Those are not deliverables the agent produced. `artifacts/` is
# NOT excluded: the review's M-sweep artifacts are required output, and every
# trial starts with the same seeded templates, so counting the agent's disposed
# files there is a completeness signal. A trial is usable only when it reached
# the stage's completion signal.
_TRIAL_SEEDED_DIRS = set(ATTEMPT_ARCHIVE_SKIP_DIRS) | {
    "work", "selfcheck", "paper_docx_format_parts", *RAW_DATA_DIRNAMES,
    HUMAN_FEEDBACK_DIR, LLM_FEEDBACK_DIR, BYTECODE_DIRNAME, SUPERSEDED_DIRNAME,
}


def _trial_marker_names_this_run(data, rec: dict) -> bool:
    """Does a trial's completion marker belong to THIS run and stage?

    A marker copied from another stage/run is not this trial's completion
    signal: `relocate_stray_signal` already validates the same fields, but the
    trial-selection path accepted any regular file with the marker name (F97).
    An EMPTY object is not a completion signal either: a failed trial whose
    only output was `{}` counted as one usable deliverable (F18). The historical
    `kind` spelling some fixture markers use is tolerated; the prompted field is
    `stage`, and a marker that states it must match this run's kind.
    """
    if not isinstance(data, dict) or not data:
        return False
    named_stage = data.get("stage")
    if named_stage is not None:
        # The prompted contract carries BOTH fields, so a marker that names a
        # stage is held to the run identity too.
        if named_stage != rec.get("kind"):
            return False
        return data.get("run_id") in (None, rec.get("id"))
    # A legacy/older-schema marker that names no stage is still a completion
    # signal when it is non-empty, but a run_id it DOES name must be this run's:
    # a copied marker from another run is not this trial's signal.
    return data.get("run_id") in (None, rec.get("id"))


def _trial_signal_paths(sandbox: Path, kind: str, rec: dict = None) -> set:
    """The completion-signal files this trial wrote (empty when it did not).

    `rec` (when given) validates a marker against this run/stage; without it the
    helper only enumerates signal-shaped files.
    """
    found = set()
    try:
        dirs = signal_search_dirs(sandbox, kind)
        names = signal_names_of(kind)
    except Exception:                                # noqa: BLE001
        dirs, names = [sandbox], (MARKER_FILE,)
    for d in dirs:
        for name in names:
            p = d / name
            try:
                if not (p.is_file() and not p.is_symlink()):
                    continue
                if rec is not None and name == MARKER_FILE:
                    if not _trial_marker_names_this_run(
                            read_json(p, revive=False, lenient=True), rec):
                        continue
                found.add(p.resolve())
            except (OSError, RuntimeError):
                continue
    return found


def _trial_output_count(sandbox: Path, kind: str, rec: dict = None) -> int:
    """How many required output files this trial produced, 0 when unusable.

    A trial is usable only if it wrote the stage's completion signal (the
    marker, or the judge's scores file): an attempt that stopped before the
    signal is not a candidate, even when the materializer had already seeded its
    output directory. The count then covers the stage's primary output package,
    excluding the seeded input/template subdirectories, bytecode caches and the
    attempt's record. It is the completeness proxy the operator asked for.
    """
    signals = _trial_signal_paths(sandbox, kind, rec)
    if not signals:
        return 0
    total = 0
    for dirname in _trial_output_dirs(kind):
        root = sandbox / dirname
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            try:
                if not p.is_file() or p.is_symlink():
                    continue
                if p.resolve() in signals:
                    # The completion signal is counted once below, wherever the
                    # stage placed it; counting it in the package loop too would
                    # prefer identical output merely because its marker sits in
                    # the stage directory instead of the sandbox root.
                    continue
            except (OSError, RuntimeError):
                continue
            rel = p.relative_to(root)
            if rel.parts and rel.parts[0] in _TRIAL_SEEDED_DIRS:
                continue
            if BYTECODE_DIRNAME in p.parts or p.suffix.lower() in BYTECODE_SUFFIXES:
                continue
            if p.name == "record.json":
                continue
            total += 1
    if total <= 0:
        # The signal alone is not a deliverable: a trial whose only output is a
        # (valid) completion marker produced no required output file and is not
        # usable (F18). The judge's scores sheet IS its deliverable and is
        # counted as the signal, so that stage keeps the one output.
        return 1 if str(kind or "") == "judge" else 0
    return total + 1                                  # the completion signal itself


def best_failed_trial(ctx: Ctx, rec: dict):
    """The most complete failed trial of `rec`, or None.

    Trials are the kept `runs/<run>_try<N>_failed/` sandboxes plus the run's
    current (last) sandbox. The score is (required output files produced, fewest
    FAIL messages, latest failure ordinal); a trial that produced no required
    output is not usable.
    """
    rid = str(rec.get("id") or "")
    kind = rec.get("kind")
    current_generation = _inputs_generation(rec)
    candidates = []
    try:
        # A collision-suffixed archive (`..._try3_failed-2`, produced by
        # unique_path when the destination already exists) is still this run's
        # trial; the old suffix-free glob and ordinal regex missed it (F108).
        # Same escape as prune: the id comes from state.json (F060).
        kept = sorted(ctx.runs_dir.glob(f"{glob.escape(rid)}_try*_failed*"))
    except OSError:
        kept = []
    for p in kept:
        if not p.is_dir():
            continue
        m = re.search(r"_try(\d+)_failed(?:-\d+)?$", p.name)
        ordinal = int(m.group(1)) if m else 0
        record = read_json(p / "record.json")
        # A trial built from a superseded input generation must not be
        # promoted after the round's inputs were revalidated (F98). A legacy
        # archive without a generation cannot be compared; it stays eligible.
        archived_generation = (record or {}).get("inputs_generation") \
            if isinstance(record, dict) else None
        if (current_generation and archived_generation
                and archived_generation != current_generation):
            continue
        candidates.append((p, record, ordinal))
    active = ctx.sandbox_of(rec)
    if active.is_dir():
        history = rec.get("attempts_log") if isinstance(rec.get("attempts_log"), list) else []
        last = history[-1] if history else {}
        candidates.append((active, last, 10 ** 9))
    scored = []
    for sandbox, record, ordinal in candidates:
        if isinstance(record, dict) and record.get("source") == "repair verification rejected":
            continue
        outputs = _trial_output_count(sandbox, kind, rec)
        if outputs <= 0:
            continue
        # A known record must carry the diagnostics `record_attempt()` writes.
        # A truncated record.json that still parses (`{"attempt": 1}`) has no
        # `errors` key: reading that as an empty list gave it 0 FAIL messages,
        # so it beat a real attempt with errors on the tie-break (F021).
        known_record = (isinstance(record, dict) and bool(record)
                        and isinstance(record.get("errors"), list))
        errors = (record.get("errors") if known_record else []) or []
        # A missing/corrupt record.json is UNKNOWN, never "zero FAIL messages":
        # scoring it as 0 made an interrupted archive win the tie-break over a
        # real attempt with errors (F107).
        error_score = -len(errors) if known_record else float("-inf")
        scored.append((outputs, error_score, ordinal, sandbox, record))
    if not scored:
        return None
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    outputs, error_score, ordinal, sandbox, record = scored[-1]
    fail_messages = -error_score if error_score != float("-inf") else 0
    return {"sandbox": sandbox, "record": record, "outputs": outputs,
            "fail_messages": int(fail_messages), "ordinal": ordinal,
            "record_known": error_score != float("-inf")}


def use_best_failed_trial(ctx: Ctx, rec: dict) -> bool:
    """Use an exhausted run's best failed trial; True when it was promoted.

    Only `--tolerate-fail` runs reach here. The chosen trial is moved into the
    run's active sandbox and the run is marked `done` with a `tolerated_fail`
    record (its postcheck errors are kept as evidence), so the stages that
    depend on it continue on the most complete attempt instead of the whole
    invocation terminating. The result is PROVISIONAL and is never certified.
    With the policy off, or no usable trial, nothing changes and the caller
    takes the strict FAIL path.
    """
    if not tolerate_fail_of(ctx):
        return False
    if rec.get("status") == "done" and rec.get("tolerated_fail"):
        return True
    if rec.get("status") != "done" and rec.get("tolerated_fail"):
        # A marker is only meaningful on a run that is still using the promoted
        # trial. A stale marker from an earlier tolerated result must not make a
        # fresh hard failure look tolerated; the new decision is made from this
        # invocation's trials below.
        rec.pop("tolerated_fail", None)
        _post = dict(rec.get("postcheck")) if isinstance(rec.get("postcheck"), dict) else {}
        _post.pop("tolerated", None)
        rec["postcheck"] = _post
    best = best_failed_trial(ctx, rec)
    if best is None:
        return False
    active = ctx.sandbox_of(rec)
    chosen = Path(best["sandbox"])
    trial_name = chosen.name
    try:
        same = chosen.resolve() == active.resolve()
    except (OSError, RuntimeError):
        same = False
    _old_abs_p = _new_abs_p = _old_rel_p = _new_rel_p = ""
    _remap_promoted = None
    if not same:
        # Keep the last attempt as evidence, then put the chosen trial in the
        # active path. If the evidence move fails, do not lose either copy:
        # leave the run strict for the caller to report.
        if active.is_dir():
            try:
                move_failed_sandbox(ctx, rec)
            except (OSError, ValueError):
                return False
        try:
            if active.exists() or active.is_symlink():
                rmtree_force(active)
            chosen.rename(active)
        except OSError:
            return False
        # The chosen archive was RENAMED into the run's active path; its own
        # record.json (and the attempts_log entry) still named the archive that
        # no longer exists, so prior_failure_block/sandbox_attempts pointed at a
        # dead path (F111). Record the path the trial actually occupies now.
        try:
            active_rel = active.resolve().relative_to(ctx.root.resolve())
        except (OSError, ValueError):
            active_rel = active
        promoted = dict(best.get("record") or {})
        promoted["moved_to"] = str(active_rel)
        promoted["promoted"] = True
        try:
            write_json_atomic(active / "record.json", promoted)
        except OSError:
            pass
        # The chosen archive was renamed into the active path, but nested
        # path-bearing fields (write_quality session logs, residual paths, ...)
        # still point at the archive name that no longer exists (F50). Remap
        # them back to the active sandbox prefix, and reverse it in _unpromote.
        try:
            _old_abs_p = str(chosen.resolve())
            _new_abs_p = str(active.resolve())
            _old_rel_p = str(chosen.resolve().relative_to(ctx.root.resolve()))
            _new_rel_p = str(active_rel).strip("/")
        except (OSError, ValueError):
            _old_abs_p = _new_abs_p = _old_rel_p = _new_rel_p = ""

        def _remap_promoted(obj, old_a, new_a, old_r, new_r):
            if isinstance(obj, str):
                out = obj
                for old, new in ((old_a, new_a), (old_r, new_r)):
                    if old and new and old != new:
                        if out == old or out.startswith(old + "/"):
                            out = new + out[len(old):]
                        elif old in out:
                            pat = (r"(?<![A-Za-z0-9_./-])" + re.escape(old)
                                   + r"(?![A-Za-z0-9_.-])")
                            out = re.sub(pat, lambda _m, _new=new: _new, out)
                return out
            if isinstance(obj, list):
                return [_remap_promoted(v, old_a, new_a, old_r, new_r)
                        for v in obj]
            if isinstance(obj, dict):
                return {_remap_promoted(k, old_a, new_a, old_r, new_r):
                        _remap_promoted(v, old_a, new_a, old_r, new_r)
                        for k, v in obj.items()}
            return obj

        if _old_rel_p and _old_rel_p != _new_rel_p:
            for _k, _v in list(rec.items()):
                if _k in ("id", "sandbox"):
                    continue
                rec[_k] = _remap_promoted(_v, _old_abs_p, _new_abs_p,
                                          _old_rel_p, _new_rel_p)
        _active_name = Path(str(active_rel)).name
        for entry in (rec.get("attempts_log") if isinstance(rec.get("attempts_log"), list) else []):
            # move_failed_sandbox stores these as ROOT-RELATIVE paths
            # ("runs/<name>"), not basenames. Comparing them to trial_name never
            # matched, so the promoted entry kept naming the archive that had
            # just been renamed into the active path (F111). The broad remap
            # above may already have rewritten the archive path to the active
            # name, so match either spelling and still stamp the promotion.
            if isinstance(entry, dict) and any(
                    Path(str(entry.get(key) or "")).name in (trial_name, _active_name)
                    for key in ("archive", "sandbox_moved_to")):
                entry["archive"] = str(active_rel)
                entry["sandbox_moved_to"] = str(active_rel)
                entry["promoted"] = True
    digest = None
    if rec.get("kind") in ("rewrite", "revise", "integrate"):
        # A tolerated candidate must still be pinnable: record the digest of the
        # package the trial actually left on disk. Without it the round close
        # refuses to pin the version (and the collection run loses the row).
        def _unpromote() -> None:
            """Put the trial back where it came from after a failed promotion."""
            try:
                if active.exists() or active.is_symlink():
                    active.rename(chosen)
                write_json_atomic(chosen / "record.json",
                                  dict(best.get("record") or {}))
                if _old_rel_p and _old_rel_p != _new_rel_p:
                    for _k, _v in list(rec.items()):
                        if _k in ("id", "sandbox"):
                            continue
                        rec[_k] = _remap_promoted(_v, _new_abs_p, _old_abs_p,
                                                  _new_rel_p, _old_rel_p)
            except OSError:
                pass

        vid = freshness_vid(rec)
        if not vid:
            _unpromote()
            return False
        try:
            digest = recompute_corpus_digest(ctx, rec["round"], vid)
        except Exception:                            # noqa: BLE001
            _unpromote()
            return False
        if not digest:
            _unpromote()
            return False
    rec["tolerated_fail"] = {
        "mode": "on",
        "trial": trial_name,
        "outputs": int(best["outputs"]),
        "fail_messages": int(best["fail_messages"]),
        "recorded": utcnow(),
        "note": ("every retry failed; the best failed trial (most required output files, "
                 "then fewest FAIL messages) is used as the stage result -- PROVISIONAL, "
                 "never certified"),
    }
    rec["status"] = "done"
    if digest:
        rec["corpus_digest"] = digest
        rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
    post = dict(rec.get("postcheck")) if isinstance(rec.get("postcheck"), dict) else {}
    post["tolerated"] = True
    rec["postcheck"] = post
    ctx.save_state()
    print(f"  [{TOLERATED_FAIL_STATUS}] {rec['id']}: retries exhausted; using the best "
          f"failed trial {trial_name} ({best['outputs']} output file(s), "
          f"{best['fail_messages']} FAIL message(s)) -- PROVISIONAL, never certified")
    return True


def keep_failed_sandboxes(ctx: Ctx, manual: bool = False) -> list:
    """Rename every still-failed run's sandbox to `runs/<run>_try<N>_failed/`.

    Called when an invocation ends with failures: the retry path already keeps the
    sandbox it is about to rebuild (`move_failed_sandbox`), and this covers the
    run that failed for good -- so `runs/<run>/` never lingers as an
    indistinguishable mix of attempts, and `runs/<run>_try<N>_failed/` always
    carries the deliverables exactly as the postcheck judged them.

    Manual mode is exempt: the operator owns that sandbox, the flow re-issues its
    prompt, and `move_failed_sandbox` would take the prompt away.
    """
    if manual:
        return []
    kept = []
    for rec in ctx.runs():
        if rec.get("status") != "failed":
            continue
        sb = ctx.sandbox_of(rec)
        if not sb.is_dir():
            continue
        try:
            kept.append(move_failed_sandbox(ctx, rec))
        except (OSError, ValueError) as e:                          # noqa: BLE001
            print(f"  [warn] {rec['id']}: could not keep the failed sandbox ({e}); its "
                  f"diagnostics stay in state.json's attempts_log")
            recover_stage_incident(
                "ARTIFACT_INCOMPLETE", f"{rec['id']} failed sandbox archive", e,
                action="retain the failed sandbox and its recorded attempt messages",
                effect="the failed attempt is unavailable at the archive path",
            )
    if kept:
        ctx.save_state()
    return kept


def failed_attempt_total(ctx: Ctx) -> int:
    """How many FAILED attempts the runs retain (an attempt count, not lines).

    `attempt_history_lines` returns several LINES per attempt (a header, the
    attempt row, and a kept/transcript row), so `len(...)` counted lines and a
    report with two retried stages said "6 recorded" (this run). The count is
    the number of `attempts_log` entries whose `ok` is false.
    """
    total = 0
    for rec in ctx.runs():
        # `attempts_log` is schema-accepted as any JSON value; the history
        # renderer already coerces it to a list. An integer here used to raise
        # TypeError instead of counting as an empty history (F008/F06).
        history = rec.get("attempts_log")
        history = history if isinstance(history, list) else []
        total += sum(1 for h in history
                     if isinstance(h, dict) and not h.get("ok"))
    return total


def attempt_history_lines(ctx: Ctx, indent: str = "  ", limit: int = 40) -> list:
    """One line per retained FAILED attempt, for `status` and DECISION_REPORT.md.

    The run table can only show the last attempt (that is what the run record's
    `postcheck`/`last_error` describe); this is the part that says what the other
    attempts died of and where their evidence is.
    """
    out = []
    for rec in ctx.runs():
        history = rec.get("attempts_log")
        # `attempts_log`/`repairs` are schema-accepted as any JSON value; the
        # history renderer assumed a list of dicts and crashed on a string, an
        # int or a list of strings (F008).
        history = history if isinstance(history, list) else []
        failed = [h for h in history if isinstance(h, dict) and not h.get("ok")]
        malformed = sum(1 for h in history if not isinstance(h, dict))
        repairs = rec.get("repairs")
        repairs = repairs if isinstance(repairs, list) else []
        malformed_repairs = sum(1 for r in repairs if not isinstance(r, dict))
        repairs = [r for r in repairs if isinstance(r, dict)]
        if not failed and not repairs and not malformed and not malformed_repairs:
            continue
        out.append(f"{indent}{rec['id']} ({rec.get('kind')}, round {rec.get('round')}): "
                   f"{len(history)} attempt(s), {len(failed)} failed"
                   + (f", {len(repairs)} artifact repair(s)" if repairs else ""))
        if malformed or malformed_repairs:
            out.append(f"{indent}  malformed history member(s) ignored: "
                       f"{malformed} attempt(s), {malformed_repairs} repair(s)")
        for h in failed[:limit]:
            raw_errors = h.get("errors")
            # `errors` is schema-accepted as any JSON value: an object or a
            # list of non-strings raised KeyError/TypeError while `status`
            # rendered a damaged-but-legal state.
            if isinstance(raw_errors, dict):
                raw_errors = list(raw_errors.values())
            elif not isinstance(raw_errors, list):
                raw_errors = [] if raw_errors is None else [raw_errors]
            errors = [str(x) for x in raw_errors if x is not None and str(x)]
            first = (errors[0] if errors
                     else f"agent process failed: {h.get('last_error') or 'no message'}")
            # `source` already names a reconstruction when there is one; the flag is
            # only for records written by hand (see backfill_attempts-style repairs).
            origin = (" (reconstructed)" if h.get("reconstructed")
                      and "reconstruct" not in str(h.get("source") or "").lower() else "")
            out.append(f"{indent}  attempt {h.get('attempt')} "
                       f"({fmt_dur(h.get('duration'))}, "
                       f"{len(errors)} problem(s), "
                       f"{h.get('source', 'postcheck')}{origin}): {first[:240]}")
            kept = h.get("sandbox_moved_to") or h.get("archive") or ""
            if h.get("archive_pruned"):
                out.append(f"{indent}    kept: {kept} (archive pruned; the attempt's record "
                           f"stays in state.json)")
            elif h.get("artifacts_lost"):
                # `agent_log` has been stored as a STRING since the record was
                # introduced (`entry["agent_log"] = str(log.relative_to(...))`);
                # `[0]` on it printed the first CHARACTER ("| transcript: r").
                # The sibling branch below already normalizes the older list
                # shape, so this one does the same.
                log = h.get("agent_log")
                if isinstance(log, list):        # older records stored a list
                    log = log[0] if log else None
                out.append(f"{indent}    artifacts: NOT preserved (the attempt's sandbox was "
                           f"rebuilt before the pipeline archived attempts)"
                           + (f" | transcript: {log}" if log else ""))
            elif kept and (ctx.root / kept).is_dir():
                log = h.get("agent_log")
                if isinstance(log, list):        # older records stored a list
                    log = log[0] if log else None
                out.append(f"{indent}    kept: {kept}/" + (f" | transcript: {log}" if log else ""))
            elif h.get("ok") is False:
                out.append(f"{indent}    the failed sandbox is renamed to "
                           f"runs/{rec.get('id')}_try<N>_failed/ when the retry rebuilds it")
        for rep in repairs[:limit]:
            out.append(f"{indent}  artifact repair (attempt {rep.get('attempt')}, "
                       f"{fmt_dur(rep.get('duration'))}): {len(rep.get('problems') or [])} "
                       f"decision-artifact problem(s) -> "
                       f"{'cleared' if rep.get('ok') else 'NOT cleared'}; changed: "
                       f"{', '.join(rep.get('changed') or []) or 'nothing'}")
            if rep.get("error"):
                out.append(f"{indent}    {str(rep['error'])[:240]}")
            if rep.get("transcript"):
                out.append(f"{indent}    transcript: {rep['transcript']}")
    return out


def archive_stale_marker(sb: Path, rid: str, kind: str = "") -> list:
    """Move any pre-existing completion signal aside before a fresh attempt, so
    a crashed retry can never be scored on the previous attempt's marker.

    Both the agent marker and (for judge runs) scores.json are archived: a
    half-written sheet from an earlier attempt must not be able to masquerade
    as the new attempt's result. `kind` extends the sweep to the stage's own
    OUTPUT directory (`revised/`, `audit/`, ...): a marker written there by the
    previous attempt was adopted as the new attempt's completion (F085).
    """
    logs = sb.parent / LOGS_DIRNAME
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    failures = []
    dirs = signal_search_dirs(sb, kind) if kind else [sb]
    names = signal_names_of(kind) if kind else (MARKER_FILE, SCORES_FILE)
    for rel in names:
        tag = "prev_marker" if rel == MARKER_FILE else "prev_scores"
        for d in dirs:
            p = d / rel
            if not p.exists():
                continue
            _tag = tag if d == sb else tag + "_" + d.name
            logs.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(p), str(unique_path(
                    logs / f"{rid}.{_tag}.{stamp}.json")))
            except OSError:
                try:
                    p.unlink()
                except OSError as e:
                    failures.append(f"{rel}: {e}")
    return failures


def materialize_a1(ctx: Ctx, r: int) -> dict:
    """(i) A1_r: a byte-identical copy of the pristine original (r=1) or of the
    previous round's pinned champion (r>1). No agent run."""
    rid = rid_a1(r)
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    base, nr = sb / "base", sb / PRISTINE_DIR
    src_id, src_dir = ORIGINAL_ID, working_original_dir(ctx)
    if r > 1:
        prev = ctx.round_rec(r - 1)
        pin = find_pin(ctx, prev.get("pin_id"))
        if pin is None:
            if prev.get("status") != "done":
                # `run --only R` can ask for a later round while an EARLIER round
                # is still pending. That is an unsatisfied dependency, not a
                # corrupt root: report it as such so the operator is told to run
                # the earlier round instead of "repair the upstream output".
                raise DepsNotMet(
                    f"round {r} needs round {r - 1}'s pinned champion, but round {r - 1} is "
                    f"{prev.get('status', 'pending')}; finish it first "
                    f"(e.g. `run --only {r - 1}`, or a plain `run`)")
            raise RuntimeError(f"cannot materialize round {r} base: round {r - 1} has no pinned "
                               f"champion though it is marked done (the pin record is missing; "
                               f"restore it from a state.json backup)")
        src_id, src_dir = pin["id"], pinned_docs_dir(ctx, pin)
    if not src_dir.is_dir():
        # A recorded digest is not a source: accepting an existing base without
        # the bytes it must match silently certifies whatever is there (F110).
        raise RuntimeError(
            f"cannot materialize round {r} base: the source corpus {src_dir} is "
            f"missing, so base/ cannot be verified against it")
    want = (working_original_digest(ctx) if src_id == ORIGINAL_ID
            else _resolved_pin_digest(ctx, r, find_pin(ctx, src_id)))
    if not want:
        # A legacy/damaged registry (or a pin with no recorded digest) used to
        # make BOTH the stale-base guard and the post-copy check no-ops, so an
        # existing base/ was trusted even when it was not the source. Derive
        # the source digest from the SOURCE so the guard compares against what
        # the round must start from, and record a real verified digest.
        want = manifest_digest(manifest_for_sources([(src_dir, "", CORPUS_EXCLUDE_TOP)]))
    if not want:
        raise RuntimeError(
            f"cannot materialize round {r} base: the source {src_dir} has no "
            f"verifiable digest, so base/ identity cannot be checked")
    if (base.exists() and want
            and manifest_digest(manifest_for_sources([(base, "", CORPUS_EXCLUDE_TOP)])) != want):
        # An earlier round was re-run and its champion changed: a stale base copy
        # must never silently become this round's base (the digest would say one
        # thing and the documents another). The comparison uses the SAME corpus
        # rule as `want` and as the re-computation below -- comparing the
        # whole-tree digest here rebuilt an intact base on EVERY invocation as
        # soon as the package carried a bookkeeping-named file (the ledger or
        # CHANGELOG the corpus rule strips).
        rmtree_force(base)
    if not base.exists():
        # The manual-override file is DATA at the source root, not manuscript
        # content: it is read from non-revised/ but must never enter a version
        # package (a stage could otherwise edit it as if it were a document).
        # The generated README-DIRECTORY-STRUCTURE.md describes every special
        # entry, including the ones that are absent. It is pipeline metadata, so
        # it stays out of the JUDGED corpus (base/); every sandbox still gets it
        # in non-revised/, and every published corpus regenerates it.
        copy_into(src_dir, base, exclude_top=(
            README_AUTHOR_INSTRUCTION_NAME, *PAPER_REFINE_GUIDELINE_LEGACY_NAMES,
            DIRECTORY_README_NAME, *DIRECTORY_README_LEGACY_NAMES,
            *CORPUS_EXCLUDE_TOP), root=ctx.root)
    # The pristine input is materialized with the read-only evidence areas
    # SYMLINKED to the root's canonical copy (see ensure_pristine_input); the
    # helper is idempotent and repairs a partial or tampered copy itself.
    ensure_pristine_input(ctx, nr)
    rec = ctx.register(rid, "a1", r, f"runs/{rid}", source_id=src_id)
    rec["inputs_manifest"] = {
        "base": hash_manifest(base, follow_dir_links=True),
        PRISTINE_DIR: hash_manifest(nr, follow_dir_links=True)}
    rec["corpus_digest"] = recompute_corpus_digest(ctx, r, A1_ID)
    rec["content_fingerprint"] = corpus_content_fingerprint(ctx, r, A1_ID)
    rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
    rec["base_source_digest"] = want
    if want and rec["corpus_digest"] != want:
        raise RuntimeError(f"A1_{r} base/ does not match its source {src_id!r} "
                           f"({rec['corpus_digest'][:12]} != {str(want)[:12]})")
    rec["status"] = "done"
    rec["started"] = rec.get("started") or utcnow()
    rec["finished"] = rec.get("finished") or utcnow()
    rec["last_error"] = None
    # No warning for "this base has no agent session": the round base IS a
    # byte-for-byte copy of its source by construction (kind "a1"), and saying so
    # in every root's state.json buries the warnings that do point at something.
    rec["postcheck"] = {"ok": True, "errors": [], "warnings": [], "checked_at": utcnow()}
    return rec


def _require_done(ctx: Ctx, rid: str, why: str) -> dict:
    rec = ctx.run(rid)
    if rec is None or rec.get("status") != "done":
        raise RuntimeError(f"refusing to materialize downstream sandbox: {why} "
                           f"({rid} is {(rec or {}).get('status', 'missing')})")
    if rec.get("kind") in ("revise", "response"):
        problem = required_writer_problem(ctx, rec)
        if problem:
            raise RuntimeError(f"refusing downstream use of {rid}: {problem}")
    return rec


def materialize_rewrite(ctx: Ctx, r: int, k: int) -> dict:
    """The k-th REWRITTEN candidate W<k>_r: base + non-revised/ + rewritten/.

    All M rewrites are staged FIRST in the round -- before the review -- because
    the order the round asks for is "create the rewritten candidates, add them
    to the pool, then guided-review/revise and integrate". A rewrite sandbox consumes
    nothing but the round's own base, so retrying one never invalidates the
    guided-review/revise arm, and retrying the review never invalidates a rewrite (see
    revalidate_round_inputs).
    """
    vid = round_rewrite_vid(ctx, r, k)
    rid = rid_for_fresh(r, vid)
    m, _n = round_counts(ctx, r)
    sb = ctx.runs_dir / rid
    a1 = ctx.run(rid_a1(r))
    if a1 is None or a1.get("status") != "done":
        raise RuntimeError(f"cannot materialize {rid}: the round's base {rid_a1(r)} is "
                           f"{(a1 or {}).get('status', 'missing')}")
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    extra_inputs = {}
    if journal_has_feedback(ctx) and not journal_is_scoped(ctx):
        # A rewrite for a real submission attempt must answer the decision
        # letter (or the pre-filtered LLM review, in `llm` mode): the concern
        # ledger travels beside the corpus for EVERY feedback mode, exactly as
        # materialize_review() stages it.
        fb = _journal_concern_source(ctx, r)
        ensure_copy(fb / "concerns", sb / "concerns")
        extra_inputs["concerns"] = hash_manifest(sb / "concerns")
        if (fb / "feedback").is_dir():
            ensure_copy(fb / "feedback", sb / "feedback")
            extra_inputs["feedback"] = hash_manifest(sb / "feedback", follow_dir_links=True)
    safe_mkdir(sb / REWRITTEN_DIR)
    stage_venue_template(ctx, sb)
    seed_template_visuals(ctx, sb)
    seed_evidence_pack(ctx, sb, sb / "base", "stage")
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    # Bind the sandbox to the policy its OWN prompt states: a resumed/retried
    # package is judged under the policy it was produced under, never under a
    # different invocation's override.
    _ins_ok, _del_ok = content_edit_policy_for_sandbox(ctx, ctx.run(rid), prompt)
    _prefer_ok = prefer_rewrite_for_sandbox(ctx, ctx.run(rid), prompt)
    _rem_ok = soft_deletions_for_sandbox(ctx, ctx.run(rid), prompt)
    # The postcheck flag has no prompt text of its own: a resumed stage keeps
    # the value its record carries, and a fresh stage takes the invocation's.
    _retention_ok = match_rewrites_by_content_retention_allowed(ctx, ctx.run(rid))
    if (not prompt.is_file()
            or not prompt_content_edit_policy_matches(prompt, _ins_ok, _del_ok,
                                                      _prefer_ok, _rem_ok)):
        _copy_session_tools(sb)
        # write_text_atomic: a crash mid-write must never leave a truncated
        # PROMPT.md behind for a later invocation to trust.
        write_text_atomic(prompt, rewrite_prompt(sb, rid, r, index=int(k), total=m,
                                                caption_limit=caption_limit_of(ctx),
                                                zotero=zotero_mode_of(ctx),
                                                prior_failure=note,
                                                level=round_rewrite_level(ctx, r, k),
                                                venue=venue_profile_of(ctx),
                                                author_to_complete=author_to_complete_mode_of(ctx),
                                                journal_block=(journal_rewrite_block(ctx)
                                                               if journal_has_feedback(ctx)
                                                               and not journal_is_scoped(ctx)
                                                               else ""),
                                                venue_norm=venue_norm_for(ctx),
                                                execution_profile=execution_profile_of(ctx),
                                                insertions_allowed=_ins_ok,
                                                deletions_allowed=_del_ok,
                                                prefer_rewrite=_prefer_ok,
                                                soft_deletions=_rem_ok))
    rec = ctx.register(rid, "rewrite", r, f"runs/{rid}", upstream_run_id=rid_a1(r),
                       source_id=A1_ID, produces=vid)
    rec["write_audit"] = write_audit_policy(ctx, None, "rewrite_audit")
    _policy_rec = content_edit_policy_record(ctx, _ins_ok, _del_ok, _prefer_ok, _rem_ok,
                                             _retention_ok)
    if _policy_rec is None:
        rec.pop("content_edit_policy", None)
    else:
        # Record an explicitly DEFAULT policy too when it differs from this
        # invocation: the postcheck must judge the package under the policy its
        # prompt stated, not under a later override.
        rec["content_edit_policy"] = _policy_rec
    rec["rewrite_level"] = round_rewrite_level(ctx, r, k)
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True)}
    rec["inputs_manifest"].update(extra_inputs)
    return rec


def prior_audit_observations(ctx: Ctx, r_prior: int):
    """The prior round's accepted audit observations, or None.

    ONE predicate shared by `materialize_review` (which COPIES the file into
    the next review's `prior_audit/`) and `_input_freshness_problems` (which
    requires the copy to equal it). The materializer only carries observations
    of a `done` audit; the freshness check used to accept ANY audit record, so
    a failed/pending audit that had already written UNRESOLVED.md could never
    match -- every invocation reset the completed review and its dependents.
    """
    audit_rec = review_audit_run(ctx, r_prior)
    if audit_rec is None or audit_rec.get("status") != "done":
        return None
    audit_obs = ctx.sandbox_of(audit_rec) / "audit" / "UNRESOLVED.md"
    # `is_file()` follows a symlink, and copy2 then imports the target's bytes
    # into the next review as if the accepted audit had written them. Only a
    # regular observation file is a prior-audit artifact.
    archived = ctx.reports_dir / f"round{int(r_prior)}_review" / "audit_observations.md"
    for candidate in (audit_obs, archived):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def materialize_review(ctx: Ctx, r: int, part: str = "a") -> dict:
    """(ii) Phase-1 sandbox: base/ + non-revised/ + prior_round/ (r>1) + guided_review/ (OUT)."""
    rid = rid_guided_review(r) if part == "a" else rid_guided_review_b(r)
    sb = ctx.runs_dir / rid
    a1 = ctx.run(rid_a1(r))
    if a1 is None:
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} does not exist")
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    if journal_has_feedback(ctx) and not journal_is_scoped(ctx):
        # The review reconciles the feedback ledger (a decision letter, or the
        # false-positive-filtered LLM review in `llm` mode): it travels beside
        # the corpus (never inside it). Staging only transfer/resubmit told an
        # llm-mode reviewer to read `concerns/` files that did not exist.
        fb = _journal_concern_source(ctx, r)
        ensure_copy(fb / "concerns", sb / "concerns")
        if (fb / "feedback").is_dir():
            ensure_copy(fb / "feedback", sb / "feedback")
    prior = prior_review_dir(ctx, r)
    inputs = {"base": hash_manifest(sb / "base"),
              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True)}
    if (sb / "feedback").is_dir():
        inputs["feedback"] = hash_manifest(sb / "feedback", follow_dir_links=True)
    if (sb / "concerns").is_dir():
        inputs["concerns"] = hash_manifest(sb / "concerns")
    prior_files = prior_round_file_sources(prior) if prior is not None else {}
    prior_gaps = []
    if not prior_files:
        # No current prior review (or it carries no files): a prior_round/ left
        # by an earlier materialization is STALE and must not be recorded or
        # shown to this round's reviewer (F139).
        if (sb / "prior_round").exists() or (sb / "prior_round").is_symlink():
            rmtree_force(sb / "prior_round", ignore_errors=True)
    else:
        # An unreadable archived prior-round file is a NAMED gap, not an
        # exception out of materialization (F058).
        want_prior = {}
        for name, src in prior_files.items():
            try:
                want_prior[name] = sha256_file(src)
            except OSError as e:
                prior_gaps.append(f"{name}: {e}")
        if not want_prior:
            # `prior_files` was non-empty but EVERY source is unreadable: the
            # carry-over is empty, so a `prior_round/` left by an earlier
            # materialization is STALE and must not be recorded or shown to
            # this round's reviewer (same invariant as the branch above).
            if (sb / "prior_round").exists() or (sb / "prior_round").is_symlink():
                rmtree_force(sb / "prior_round", ignore_errors=True)
        elif not dir_matches(sb / "prior_round", want_prior):
            # A partial carry-over copy is rebuilt, not trusted: the review must
            # reconcile EVERY prior finding, and a silently truncated
            # prior_round/ would make that reconciliation vacuous.
            if (sb / "prior_round").exists():
                rmtree_force(sb / "prior_round", ignore_errors=True)
            (sb / "prior_round").mkdir(parents=True, exist_ok=True)
            for name in want_prior:
                src = prior_files[name]
                try:
                    shutil.copy2(src, sb / "prior_round" / name)
                except OSError as e:
                    prior_gaps.append(f"{name}: {e}")
        if prior_gaps:
            print("[warn] prior_round: unreadable file(s) omitted from the carry-over: "
                  + "; ".join(prior_gaps[:4]), file=sys.stderr)
            recover_stage_incident(
                "INPUT_UNREADABLE", "prior-round review carry-over", prior_gaps,
                action="omit the unreadable file and record the coverage gap",
                effect="the prior-round review input is incomplete")
    if (sb / "prior_round").is_dir():
        inputs["prior_round"] = hash_manifest(sb / "prior_round")
    # The previous round's auditor leaves unresolved observations for the next
    # review (AGENTS.md rule 1/8). Carry them as a separate, read-only input so
    # the review can file the real ones without touching the prior-round
    # finding list.
    prior_audit_dir = sb / "prior_audit"
    if prior_audit_dir.exists() or prior_audit_dir.is_symlink():
        rmtree_force(prior_audit_dir, ignore_errors=True)
    if r > 1:
        audit_obs = prior_audit_observations(ctx, r - 1)
        if audit_obs is not None:
            prior_audit_dir.mkdir(parents=True, exist_ok=True)
            _copy_ok = True
            try:
                shutil.copy2(audit_obs, prior_audit_dir / "UNRESOLVED.md")
            except OSError:
                # An unreadable observation source must become an explicit gap
                # row below, not abort or stage an empty table (F187).
                _copy_ok = False
            # The observations are prose lines with no ids, so a review could
            # not name the one it disposed. Stage the SAME lines with stable
            # ids (an indexed READ-ONLY view; UNRESOLVED.md stays verbatim)
            # and let the postcheck require one disposition per id.
            _obs_text = (read_text_bounded(prior_audit_dir / "UNRESOLVED.md")
                         if _copy_ok else None)
            if _obs_text is None:
                # An unreadable prior-audit file must not become an EMPTY id
                # table: the next review would dispose nothing and the audit's
                # observations would vanish silently (F187). Stage one explicit
                # gap row, which the postcheck then requires a disposition for.
                _obs_lines = [
                    f"UNREADABLE prior-audit observations: {audit_obs} could not be "
                    f"read; restore the file and retry so this observation can be "
                    f"disposed"]
            else:
                _obs_lines = prior_audit_observation_lines(_obs_text)
            write_text_atomic(
                prior_audit_dir / "OBSERVATIONS.md",
                "\n".join([
                    "# PRIOR-AUDIT OBSERVATIONS — stable ids (read-only)",
                    "",
                    "One row per observation line of `UNRESOLVED.md`, in the same order.",
                    "Cite the id in the disposition: a finding's explanation says",
                    "`from prior audit observation <id>`; a not-reproducible note says",
                    "`prior <id>: not reproducible in base/`.",
                    "",
                    "| id | observation |",
                    "|---|---|",
                    *[f"| {oid} | {md_table_cell(line)} |"
                      for oid, line in (
                          (f"AU-OBS-{i:03d}", line)
                          for i, line in enumerate(_obs_lines, 1))],
                ]) + "\n")
            inputs["prior_audit"] = hash_manifest(prior_audit_dir)
    split_mode = review_split_of(ctx)
    review_a_findings = None
    if part == "b" and split_mode != "off":
        # B reads the corpus cold: A's output is never copied into B's sandbox.
        # Record only a DIGEST of A's findings, so the postcheck can still detect
        # an A retry that happened after B's merge inputs were frozen. The digest
        # travels on the run record, NOT in inputs_manifest: every consumer of
        # that map walks it as {area: directory-manifest}.
        a_rec = ctx.run(rid_guided_review(r))
        a_findings = (ctx.sandbox_of(a_rec) / GUIDED_REVIEW_DIR / "findings.json"
                      if a_rec is not None else None)
        if a_findings is not None and a_findings.is_file():
            review_a_findings = sha256_file(a_findings)
    safe_mkdir(sb / GUIDED_REVIEW_DIR)
    stage_venue_template(ctx, sb)
    seed_template_visuals(ctx, sb)
    # Seed the M20 formatting sweep: the code-side OOXML scan IS the enumeration
    # (text-only converters cannot see layout/character formatting), so the
    # orchestrator writes the rows before the agent starts and the prompt asks
    # the agent to dispose every row and add the classes the scan cannot see.
    seed_evidence_pack(ctx, sb, sb / "base", "review")
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        scope = round_review_scope(ctx, r)
        write_text_atomic(prompt, review_prompt(sb, rid, r,
                                               caption_limit=caption_limit_of(ctx),
                                               zotero=zotero_mode_of(ctx),
                                               prior_round=(sb / "prior_round").is_dir(),
                                               prior_audit=(sb / "prior_audit").is_dir(),
                                               prior_failure=note,
                                               author_to_complete=author_to_complete_mode_of(ctx),
                                               journal_block=(journal_review_block(ctx, sb)
                                                              if journal_has_feedback(ctx)
                                                              and not journal_is_scoped(ctx)
                                                              else ""),
                                               # A scoped round is ONE review pass by
                                               # definition; the complementary-split
                                               # machinery would contradict its scope.
                                               # The postcheck derives the same value
                                               # from review_split_for_round().
                                               split=(part if review_split_for_round(ctx, r)
                                                      != "off" else None),
                                               split_mode=split_mode,
                                               scope=scope,
                                               venue=venue_profile_of(ctx),
                                               venue_norm=venue_norm_for(ctx),
                                               execution_profile=execution_profile_of(ctx)))
    rec = ctx.register(rid, "guided_review", r, f"runs/{rid}",
                       upstream_run_id=rid_a1(r), source_id=a1.get("source_id"))
    rec["inputs_manifest"] = inputs
    rec["review_a_findings"] = review_a_findings
    if prior_gaps:
        rec["prior_round_gaps"] = list(prior_gaps)
    return rec


def _frozen_review_copy_problem(dirp: Path) -> str:
    """Why a materialized frozen-review copy cannot be trusted ("" when fine).

    A symlinked/absent/empty copy used to read as an empty finding list for the
    audit and revise stages, silently disabling their finding gates (F011).
    """
    if dirp.is_symlink():
        return f"{dirp} is a symlink"
    if not dirp.is_dir():
        return f"{dirp} is missing"
    found = False
    for rel in ("findings.json", "round2/findings_extra.json"):
        p = dirp / rel
        if p.is_symlink():
            return f"{rel} is a symlink"
        if not p.exists():
            continue
        found = True
        doc = read_json(p, revive=False, lenient=True)
        # The frozen review's own postcheck owns the row contract; this copy
        # check must only refuse a symlinked/absent/EMPTY file, not a shape the
        # consumers already handle (a bare list or a metadata object).
        if not isinstance(doc, (dict, list)):
            return f"{rel} is not a readable finding document"
    return "" if found else "it carries no findings.json/findings_extra.json"


def materialize_audit(ctx: Ctx, r: int, rid: str = None) -> dict:
    """The AUDITOR sandbox: base/ + non-revised/ + the FROZEN guided_review/, read-only.

    The audit stage only exists when `setup --review-finding-filtering on` was given. It is a
    decision session, not an editing session: it writes `audit/` and nothing
    else, and every frozen finding it drops has to carry evidence the revisers
    and the human can re-check.

    `rid` is the run id to (re)materialize. It defaults to the canonical
    `r<r>_review_audit`; the legacy `r<r>_audit` builder passes its own id so a
    retry rebuilds the run it was asked for instead of creating a second one.
    """
    rid = str(rid or rid_audit(r))
    sb = ctx.runs_dir / rid
    a1 = ctx.run(rid_a1(r))
    if a1 is None:
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} does not exist")
    # With `--no-guided-review` there is no review sandbox: the frozen review
    # view is synthesized from the cold-start review's X-9xx rows, with the guided
    # review's classes recorded as a named gap (see p19_profiles.py).
    merge_rid = review_producer_rid(ctx, r)
    rev_rec = _require_done(ctx, merge_rid,
                            "the auditor consumes the round's frozen guided_review/ output")
    _stage_frozen_review = (None if frozen_review_is_synthesized(ctx)
                            else ctx.sandbox_of(rev_rec) / GUIDED_REVIEW_DIR)
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    if _stage_frozen_review is not None:
        ensure_copy(_stage_frozen_review, sb / GUIDED_REVIEW_DIR)
    else:
        synthesize_frozen_review(ctx, r, sb)
    _frozen_problem = _frozen_review_copy_problem(sb / GUIDED_REVIEW_DIR)
    if _frozen_problem:
        raise RuntimeError(f"cannot materialize {rid}: the frozen review copy is not "
                           f"usable ({_frozen_problem}); the audit cannot dispose an "
                           f"unknown finding list")
    # The COLD-START REVIEW session is an independent producer of X-9xx rows: merge them
    # into THIS sandbox's frozen review copy (never into the source review), so
    # the auditor disposes them beside every other frozen id.
    # A concern-scoped revision has no cold-start session and must never absorb
    # general X-9xx discovery rows: they are not reviewer concerns.
    cold_start_merge = ({} if journal_is_scoped(ctx) or _stage_frozen_review is None
                        else merge_cold_start_into_review_copy(ctx, r, sb))
    if journal_has_feedback(ctx) and merge_rid is not None:
        # The auditor disposes JF findings against the real letter, and a
        # concern the reviewers raised against the earlier version can only be
        # classified with that version in view: carry the ledger and the
        # labeled feedback/ area (original_submission included) beside the
        # frozen review, exactly like the revise sandbox does.
        if (ctx.sandbox_of(rev_rec) / "concerns").is_dir():
            ensure_copy(ctx.sandbox_of(rev_rec) / "concerns", sb / "concerns")
        if (ctx.sandbox_of(rev_rec) / "feedback").is_dir():
            ensure_copy(ctx.sandbox_of(rev_rec) / "feedback", sb / "feedback")
    safe_mkdir(sb / "audit")
    stage_venue_template(ctx, sb)
    seed_template_visuals(ctx, sb)
    seed_evidence_pack(ctx, sb, sb / "base", "audit")
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt, audit_prompt(sb, rid, r, prior_failure=note,
                                              zotero=zotero_mode_of(ctx),
                                              venue=venue_profile_of(ctx),
                                              author_to_complete=author_to_complete_mode_of(ctx),
                                              venue_norm=venue_norm_for(ctx),
                                              execution_profile=execution_profile_of(ctx),
                                              guided_review_off=not guided_review_enabled(ctx)))
    rec = ctx.register(rid, "review_finding_filtering", r, f"runs/{rid}",
                       upstream_run_id=merge_rid, source_id=a1.get("source_id"))
    rec["cold_start_merge"] = cold_start_merge
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True),
                              "guided_review": hash_manifest(sb / GUIDED_REVIEW_DIR)}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True)
    if (sb / "concerns").is_dir():
        rec["inputs_manifest"]["concerns"] = hash_manifest(sb / "concerns")
    return rec


# =====================================================================
# THE COLD-START REVIEW (see `rid_cold_start_review` / `COLD_START_REVIEW_MODES`)
#
#   cold_start_review/          — the ONLY output directory (see COLD_START_DIR)
#     (no candidate inventory is seeded: the cold-start review is open-ended)
#     findings_cold_start_review.json/md — the findings (any class; X-9xx ids) + `checked`
#     coverage.md          — the areas examined, counts and honest limits
#     scripts/*.py         — every declared verifier, re-runnable
#     REPRODUCTION.md      — code-written by the postcheck (NOT the session)
#
# The orchestrator RE-RUNS every DECLARED verifier at postcheck time and
# compares the last stdout line with its `computed` value: equal -> the
# computation is trustworthy; different -> the attempt FAILS (a computation the
# probe cannot reproduce is a correctness blocker, not a finding). The findings
# (X-9xx) ride in the round's discovery list
# (`guided_review/round2/findings_extra.json` in every downstream copy), so the
# reviser must resolve them, the auditor may only drop them with evidence, and
# the integrator must reconcile them.
# =====================================================================

# The probe is GENERIC on purpose: any defect class may be reported, in the
# same six-category / four-rung vocabulary every session uses. A computation (a
# script whose last stdout line is compared by the orchestrator) is a TOOL for
# the rows that can be verified that way, not a restriction on what the session
# may look at or report: a stale sidecar string, a missing deliverable, an
# inconsistent number, an unreadable figure or a broken pointer is just as
# reportable as a claim its own producer contradicts.


def seeded_cold_start_paths(sb: Path) -> set:
    """Files a cold-start materializer wrote before the agent starts.

    Current materializations seed no candidate inventory (the review is
    open-ended), so on a fresh sandbox this is empty. Older roots may still
    carry the three legacy candidate lists: report the ones that actually
    exist so `leftovers_present` keeps treating them as INPUTS rather than
    agent work.
    """
    legacy = (sb / COLD_START_SURFACES_REL, sb / COLD_START_PRODUCERS_REL,
              sb / COLD_START_OBLIGATIONS_REL)
    return {p for p in legacy if p.is_file()}


def cold_start_obligation_rows(root: Path, limit: int = 200, area_names=None) -> list:
    """Rows for `COLD_START_OBLIGATIONS_REL`: what the submission promises, resolved.

    Three families, each derived from the corpus's own declarations -- nothing
    here reads a checklist or a rule the venue did not state:
      * `submitted set` -- the path-prefix rule (a `submi*` file, or every file
        under a `submi*` directory), or a
        legacy package's README glob (when it
        does); every other carried file is named as NOT submitted, so a
        document that cites one is a completeness defect rather than a nuance;
      * `cited display item` -- a figure/table label a submitted document cites,
        with whether the declared set (or the corpus) carries a matching file;
      * `written pointer` -- a file name a submitted document names, with where
        (if anywhere) the package carries it.

    This is a CANDIDATE list like the other two: the session still decides what
    each row means, and an obligation it cannot resolve is a finding or a
    recorded limitation, never a silent skip.
    """
    rows = []
    root = Path(root)
    if not root.is_dir():
        return rows
    try:
        decl = declared_submission_set(root)
    except Exception:                                             # noqa: BLE001
        decl = {}
    submitted = list(decl.get("files") or [])
    carried = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    if decl.get("declared"):
        for rel in submitted[:60]:
            rows.append({"family": "submitted set", "obligation": rel,
                         "resolves": "yes (declared as submitted)", "where": rel})
        if len(submitted) > 60:
            # The row budget is a display bound, not permission to claim a
            # complete set: name the omitted count (F15).
            rows.append({"family": "coverage",
                         "obligation": f"{len(submitted) - 60} submitted-set entr(ies) "
                                       f"are not listed (row budget 60)",
                         "resolves": "gap",
                         "where": "the submitted-set family is INCOMPLETE"})
        _carried_ns = list(decl.get("carried_not_submitted") or [])
        for rel in _carried_ns[:40]:
            rows.append({"family": "submitted set", "obligation": rel,
                         "resolves": "no (carried, NOT submitted)",
                         "where": f"corpus only: {rel}"})
        if len(_carried_ns) > 40:
            rows.append({"family": "coverage",
                         "obligation": f"{len(_carried_ns) - 40} carried-not-submitted "
                                       f"entr(ies) are not listed (row budget 40)",
                         "resolves": "gap",
                         "where": "the carried-not-submitted family is INCOMPLETE"})
    else:
        rows.append({"family": "submitted set",
                     "obligation": "the package declares no submitted set",
                     "resolves": "unknown",
                     "where": decl.get("ignored_reason") or "no README declares a glob"})
    # Written pointers and cited display items: the two shapes the submission
    # itself creates, resolved against what the package actually carries.
    try:
        for r in non_submitted_reference_rows(
                root, area_names if area_names is not None
                else submission_not_carried_areas_plain()):
            if r.get("coverage_gap") or r.get("gap"):
                # A coverage gap (the DOCX/PDF/text could not be read) has no
                # `reference`: formatting it as one rendered "None (in f:1)"
                # and claimed a dangling reference that was never scanned
                # (F247/F089). Render the recorded reason instead.
                rows.append({"family": "written pointer",
                             "obligation": str(r.get("detail")
                                               or f"{r.get('file')}: NOT checked"),
                             "resolves": "gap",
                             "where": (f"{r.get('file')}: the written-pointer scan did "
                                       f"not inspect this file")})
                continue
            rows.append({"family": "written pointer",
                         "obligation": f"{r.get('reference')} (in {r.get('file')}:{r.get('line')})",
                         "resolves": "no (the submission does not carry it)",
                         "where": str(r.get("detail") or "")[:120]})
    except Exception as e:                                        # noqa: BLE001
        # A crashed scanner must not silently drop a whole obligation family:
        # record the coverage gap the reviewer has to work around (F064).
        rows.append({"family": "coverage",
                     "obligation": f"the written-pointer scan failed: "
                                   f"{type(e).__name__}: {str(e)[:160]}",
                     "resolves": "gap",
                     "where": "the 'written pointer' family is INCOMPLETE"})
    try:
        for r in package_display_item_rows(root):
            if r.get("gap") or r.get("coverage_gap"):
                rows.append({"family": "cited display item", "resolves": "gap",
                             "obligation": str(r.get("detail") or
                                               f"{r.get('file') or 'the package'}: NOT checked"),
                             "where": (f"{r.get('file') or 'the package'}: the display-item "
                                       f"scan did not inspect it")})
                continue
            rows.append({"family": "cited display item",
                         "obligation": f"{r.get('reference')} (cited in {r.get('file')})",
                         "resolves": "no (no matching file)",
                         "where": str(r.get("detail") or "")[:120]})
    except Exception as e:                                        # noqa: BLE001
        rows.append({"family": "coverage",
                     "obligation": f"the display-item scan failed: "
                                   f"{type(e).__name__}: {str(e)[:160]}",
                     "resolves": "gap",
                     "where": "the 'cited display item' family is INCOMPLETE"})
    coverage = {"family": "coverage",
                "obligation": f"the corpus carries {len(carried)} file(s); "
                              f"{len(submitted)} declared as submitted",
                "resolves": "context", "where": ""}
    if limit <= 0:
        return []
    # Never slice the coverage row away, and never truncate silently: the
    # inventory is a CANDIDATE list the reviewer relies on, so a prefix says
    # how many entries it omitted (F099).
    if len(rows) > limit - 1:
        # The branch keeps `limit - 2` original rows and spends the other two
        # slots on the truncation row and the coverage row, so the omitted
        # count is what `rows[:limit - 2]` dropped (R03). With `limit == 1`
        # there is no truncation row and every original row is omitted.
        kept = max(0, limit - 2)
        omitted = len(rows) - kept
        coverage["obligation"] += f"; {omitted} inventory row(s) omitted by the {limit}-row limit"
        if limit >= 2:
            rows = rows[:kept] + [{
                "family": "truncation",
                "obligation": f"{omitted} row(s) omitted from this inventory by the "
                              f"{limit}-row limit",
                "resolves": "gap", "where": "raise the limit to see them"}]
        else:
            rows = []
    rows.append(coverage)
    return rows[:limit]


def cold_start_table_inventory(corpus: Path, limit: int = 400) -> list:
    """Rows for `COLD_START_PRODUCERS_REL`: the corpus's own data tables + code files.

    Deterministic and cheap: tabular files get their header columns and data-row
    count, everything else is listed by path. This is the producer CANDIDATE
    list the prompt requires the session to go beyond, never the enumeration.
    """
    rows = []
    for area in RAW_DATA_DIRNAMES:
        root = corpus / area
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if len(rows) >= limit or not p.is_file():
                continue
            suffix = p.suffix.lower()
            if suffix not in (".tsv", ".csv", ".json", ".md", ".txt"):
                continue
            rel = p.relative_to(corpus).as_posix()
            columns, count = "(non-tabular)", ""
            if suffix in (".tsv", ".csv"):
                # An agent-writable package file: read through the shared
                # no-follow/bounded reader, never a plain open that follows a
                # symlink or blocks on a FIFO (F020).
                try:
                    data = read_regular_file(p, PACKAGE_TEXT_BYTES_LIMIT)
                    lines = data.decode("utf-8", "replace").splitlines()
                    header = lines[0] if lines else ""
                    count = max(0, len(lines) - 1)
                    cells = header.split("\t" if suffix == ".tsv" else ",")
                    columns = " | ".join(str(c).strip()[:40] for c in cells[:14]) or "(empty)"
                except OSError:
                    columns = "(unreadable)"
            rows.append({"file": rel, "data rows": count, "columns (first 14)": columns})
    code = corpus / CODE_DIR
    if code.is_dir():
        for p in sorted(code.rglob("*")):
            if len(rows) >= limit or not p.is_file():
                continue
            if p.suffix.lower() in (".py", ".r", ".sh", ".ipynb", ".json", ".yaml", ".yml",
                                    ".toml", ".cfg", ".ini"):
                rows.append({"file": p.relative_to(corpus).as_posix(), "data rows": "",
                             "columns (first 14)": "(producer code/config)"})
    return rows


def seed_cold_start_surfaces(ctx: Ctx, sb: Path, r: int) -> dict:
    """LEGACY helper: write the old cold-start candidate inventories (no longer called).

    The cold-start review is OPEN-ENDED and is handed the corpus only, with no
    seed inventory, class list or scope restriction. This function is retained
    for older roots and for the seed-robustness regression tests; the
    materializer no longer invokes it.
    """
    corpus = sb / "base"
    try:
        ev = code_side_evidence(ctx, corpus, f"{rid_cold_start_review(r)}:probe")
    except Exception as e:                                        # noqa: BLE001
        ev = {"error": f"{type(e).__name__}: {e}"}
    # A failed scan must not read as "the model found no claim": the cold-start
    # review would then be told a clean empty list where the model never ran
    # (a hidden coverage gap). Record the failure in the artifact itself.
    claim_error = ""
    if not isinstance(ev, dict):
        claim_error = "the code-side evidence call returned no mapping"
    else:
        if ev.get("error"):
            claim_error = str(ev["error"])
        claims_ev = ev.get("claims")
        if isinstance(claims_ev, dict) and claims_ev.get("error"):
            claim_error = claim_error or str(claims_ev["error"])
        if not isinstance(claims_ev, dict):
            # The claim ledger shares the one guarded block with the number
            # ledger; a failure there is recorded on `numbers`, never `claims`.
            numbers_ev = ev.get("numbers")
            if not claim_error and isinstance(numbers_ev, dict) and numbers_ev.get("error"):
                claim_error = str(numbers_ev["error"])
            claim_error = claim_error or "the code-side evidence carried no claim ledger"
    claim_rows = []
    for c in ((ev.get("claims") or {}).get("rows") or []):
        markers = c.get("markers")
        claim_rows.append({
            "document": c.get("document"), "paragraph": c.get("paragraph"),
            "kind": c.get("kind"), "direction": c.get("direction"),
            "marker(s)": ", ".join(markers) if isinstance(markers, (list, tuple))
            else str(markers or ""),
            "sentence": (c.get("sentence") or "")[:160]})
    write_text_atomic(sb / COLD_START_SURFACES_REL, (
        "# CLAIM SURFACES — seeded CANDIDATE list (the enumeration is YOURS)\n\n"
        "Every claim-bearing sentence the orchestrator's paragraph model found (the same model the "
        "review's J3 claim-strength ledger uses). `direction` = the polarity the model saw: `over` "
        "= a maximal claim, `under` = a hedge. This list is NOT the enumeration: read the surfaces "
        "themselves — the abstract, every figure legend, the cover letter, the Results and "
        "statistics paragraphs — and account for each surface in `coverage.md`.\n\n"
        + (("> **COVERAGE GAP** — the code-side claim scan did not produce a ledger: "
            + claim_error + ". An empty table below means the scan FAILED, not that the corpus "
            "carries no claim. Enumerate the claim surfaces yourself and record this gap in "
            "`coverage.md`.\n\n") if claim_error else "")
        + _evidence_artifact_table(
            claim_rows, ["document", "paragraph", "kind", "direction", "marker(s)", "sentence"],
            "no claim-bearing sentence was found by the code-side model")
        + "\n"))
    write_text_atomic(sb / COLD_START_PRODUCERS_REL, (
        "# PRODUCERS — seeded CANDIDATE list (data tables and code in the corpus)\n\n"
        "The corpus's own `" + "/`, `".join(RAW_DATA_DIRNAMES) + "/` files and its `code/` "
        "directory. Tabular files show their header columns and data-row count so a claim can be "
        "paired with the column that must support it. This list is NOT the enumeration: read the "
        "files you need, and use a producer the corpus carries even when it is not listed here.\n\n"
        + _evidence_artifact_table(
            cold_start_table_inventory(corpus),
            ["file", "data rows", "columns (first 14)"],
            "no producer file (data table or code) was found in the corpus")
        + "\n"))
    write_text_atomic(sb / COLD_START_OBLIGATIONS_REL, (
        "# OBLIGATIONS — seeded CANDIDATE list (what THIS submission promises)\n\n"
        "Completeness runs in TWO directions. The other two lists point at what the corpus SAYS "
        "(claims, producers); this one points at what the corpus OWES its own reader — the "
        "submitted set (every path selected by a `submi*` component), the display items the "
        "documents cite, and the file "
        "names they write. A row whose `resolves` column is 'no' is not automatically a finding "
        "(the author may have decided deliberately), but it MUST be disposed in `coverage.md`: "
        "either a finding, or a one-line statement of why the omission is intended. A submission "
        "that ships less than it says it ships is a defect a reviewer sees on first read.\n\n"
        "ALSO CHECK, and account for each in coverage.md: does the manuscript carry the structure "
        "its OWN venue requires (every section the venue's recorded rule set names, every "
        "deliverable the submission's own cross-references assume, every display item whose label "
        "appears in the text)? A missing section or a cited-but-absent item belongs to this "
        "family even though nothing on the page is wrong.\n\n"
        + _evidence_artifact_table(
            cold_start_obligation_rows(
                corpus, area_names=submission_not_carried_areas(ctx)),
            ["family", "obligation", "resolves", "where"],
            "no obligation could be derived (no README declaration, no pointer, no display item)")
        + "\n"))
    return {"claims": len(claim_rows), "error": claim_error}


def materialize_cold_start_review(ctx: Ctx, r: int) -> dict:
    """The COLD-START REVIEW sandbox (see `rid_cold_start_review`): a cold-context discovery pass.

    Materialized from the round base ONLY. Deliberately absent: `guided_review/`,
    `prior_round/`, any finding list, any sweep artifact. The session's value
    is that it re-derives its own read of the corpus -- and its own
    computations -- in a context that has not just disposed the checklist's
    rows. No checklist, class list, finding list or seed inventory is staged: the
    session receives the corpus only and is free to find any problem.
    """
    rid = rid_cold_start_review(r)
    a1 = ctx.run(rid_a1(r))
    if a1 is None:
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} does not exist")
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    safe_mkdir(sb / COLD_START_DIR)
    # The cold-start prompt tells the session to check the structure the venue's
    # own recorded rule set requires, and the prompt appends `venue_norm_for(ctx)`
    # like every other role. Both are actionable only when the venue template is
    # actually inside the sandbox: this materializer was the one producer that
    # never staged `venue_template/`, so the class it was told to inspect was
    # uninspectable (and the omission was not recorded as a gap).
    stage_venue_template(ctx, sb)
    # The cold-start review is OPEN-ENDED: the sandbox is handed the corpus and the
    # pristine reference only. No checklist, class list, finding list or seeded
    # candidate inventory is staged (the seed helper below is retained for older
    # roots/tools but no longer runs here).
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / PROMPT_FILE
    if not prompt.is_file():
        # The cold-start prompt carries the SELF-CHECK block, whose FIRST
        # command runs the sandbox-local `selfcheck/` copy. Without this call
        # that path is dead in every cold-start sandbox (the one stage that was
        # missed when the staged bundle was added), so a jailed harness hid
        # BOTH the first command and its absolute-path fallbacks.
        _copy_session_tools(sb)
        write_text_atomic(prompt, cold_start_review_prompt(sb, rid, r, prior_failure=note,
                                               venue=venue_profile_of(ctx),
                                               venue_norm=venue_norm_for(ctx),
                                               author_to_complete=author_to_complete_mode_of(ctx),
                                               execution_profile=execution_profile_of(ctx),
                                               guided_review_off=not guided_review_enabled(ctx)))
    rec = ctx.register(rid, "cold_start_review", r, f"runs/{rid}",
                       upstream_run_id=rid_a1(r), source_id=a1.get("source_id"))
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR,
                                                          follow_dir_links=True)}
    return rec


def _cold_start_value_equal(declared, produced) -> bool:
    """Is the declared `computed` value equal to what the script re-printed?

    Whitespace-insensitive; two numbers compare NUMERICALLY (0.912 == 0.9120,
    3.1e-2 == 0.031); any other value compares as a canonical string. "Close"
    is not enough: the row's claim is that the script prints THIS value.
    """
    a = " ".join(str(declared or "").split())
    b = " ".join(str(produced or "").split())
    if a == b:
        return True
    if not a or not b:
        return False
    try:
        # float() collapses 9007199254740993 to 9007199254740992 and turns
        # 1e999 into inf: a one-ulp error would be "reproduced". Decimal keeps
        # the written value exact.
        from decimal import Decimal, InvalidOperation
        return Decimal(a) == Decimal(b)
    except (TypeError, ValueError, InvalidOperation):
        return False


def _cold_start_contract_problems(sb: Path) -> tuple:
    """(errors, warnings, findings) for `cold_start_review/findings_cold_start_review.json`.

    Sandbox-local and pure, exactly like the review's contract helpers, so the
    session's pre-flight (`sandbox_selfcheck`) applies the detectors the
    postcheck will apply -- never a different verdict.

    The probe is GENERIC: a finding may be any defect class anywhere in the
    corpus (documents, raw-data/, code/, figures, references), in the same
    six-category / four-rung vocabulary every session uses, and a finding MAY
    carry a `verifier` -- a re-runnable script plus the exact value it prints --
    when the defect can be shown by computation. What is checked here:

      * `checked`: every AREA the cold-start review examined, with its candidate and finding
        counts, so a zero-finding outcome is an examined corpus and not an
        unrun pass;
      * every finding's standard shape, unique id in the reserved X-9xx block;
      * every declared verifier: a relative script under `cold_start_review/scripts/`
        that exists, plus the non-empty `computed` value it must print (the
        orchestrator re-runs it -- see `cold_start_reproduction`).
    """
    errs, warns = [], []
    p = sb / COLD_START_FINDINGS_REL
    if not p.is_file():
        return ([f"{COLD_START_FINDINGS_REL} is missing: the cold-start review's findings (an EMPTY list is "
                 f"legal) and its `checked` inventory are the deliverable, and that artifact is "
                 f"what distinguishes an examined corpus from an unrun pass"], [], [])
    doc = read_json(p, revive=False, lenient=True)               # agent-written
    if not isinstance(doc, dict):
        return ([f"{COLD_START_FINDINGS_REL} does not parse as a JSON object"], [], [])
    checked = doc.get("checked")
    if not isinstance(checked, list) or not checked:
        errs.append(f"{COLD_START_FINDINGS_REL} carries no 'checked' list: every area the probe "
                    f"examined (documents and sections, raw-data/, code/, figures, references, "
                    f"cross-document consistency, ...) is listed with the number of candidates "
                    f"examined and the findings filed, so a zero-finding outcome is an examined "
                    f"corpus and not an unrun pass")
        checked = []
    _claimed = 0
    _seen_areas = set()
    for c in checked:
        if not isinstance(c, dict) or not str(c.get("area") or "").strip():
            errs.append(f"{COLD_START_FINDINGS_REL}: a `checked` row has no 'area' name")
            continue
        area = str(c["area"]).strip()
        _area_key = " ".join(area.split()).lower()
        if _area_key in _seen_areas:
            # The loop used to keep no area names at all, so the same area could
            # be listed repeatedly and its findings count added each time: the
            # coverage totals were then decided by duplicated rows.
            errs.append(f"{COLD_START_FINDINGS_REL}: checked area {area!r} is listed more "
                        f"than once; every examined area is ONE row (duplicates double-count "
                        f"the coverage totals)")
            continue
        _seen_areas.add(_area_key)
        _counts = {}
        for key in ("examined", "findings"):
            value = c.get(key)
            # The artifact is agent-written JSON: a fraction, a string or a
            # boolean is not a count. int(1.5) would silently truncate and
            # int(True) would turn a malformed count into 1.
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                errs.append(f"{COLD_START_FINDINGS_REL}: checked area {area!r} carries no usable "
                            f"{key!r} count (a non-negative integer is required)")
                continue
            _counts[key] = value
        if len(_counts) == 2:
            # One examined candidate may yield several independent findings,
            # so `findings` is not capped by `examined`. A count of findings
            # from ZERO examined candidates is still impossible, and the count
            # is a claim about the findings list (checked below). A zero in
            # BOTH cells is not an examined area either: it is an area the
            # session did not look at, and `checked` is the proof of
            # examination.
            if _counts["examined"] == 0:
                if _counts["findings"] > 0:
                    errs.append(f"{COLD_START_FINDINGS_REL}: checked area {area!r} reports "
                                f"{_counts['findings']} findings from 0 examined candidates")
                else:
                    errs.append(f"{COLD_START_FINDINGS_REL}: checked area {area!r} reports "
                                f"0 examined candidates; list only an area that was actually "
                                f"examined (a zero-finding outcome still needs a non-zero "
                                f"candidate count)")
            _claimed += _counts["findings"]
    raw = doc.get("findings")
    _raw_ok = isinstance(raw, list)
    if not _raw_ok:
        errs.append(f"{COLD_START_FINDINGS_REL} carries no 'findings' list (an empty list is legal "
                    f"when `checked` documents the examination)")
        raw = []
    if not raw:
        if _claimed:
            errs.append(f"{COLD_START_FINDINGS_REL}: the `checked` rows report {_claimed} "
                        f"finding(s) but the findings list is empty")
    elif _claimed < len(raw):
        # A finding may be counted in more than one examined area (a claim in
        # the abstract checked against raw-data/ is one finding in two areas),
        # so only an UNDER-count is inconsistent: it means a filed finding was
        # never counted anywhere.
        errs.append(f"{COLD_START_FINDINGS_REL}: the `checked` rows report {_claimed} "
                    f"finding(s) but the findings list carries {len(raw)}; every filed "
                    f"finding must be counted in at least one examined area")
    findings, seen = [], set()
    for i, f in enumerate(raw):
        if not isinstance(f, dict):
            errs.append(f"{COLD_START_FINDINGS_REL}: finding {i} is not an object")
            continue
        fid = str(f.get("id") or "").strip()
        if not COLD_START_ID_RE.match(fid):
            errs.append(f"{COLD_START_FINDINGS_REL}: id {fid or '(none)'!r} is outside the reserved "
                        f"probe block X-901...X-999 and X-9001...X-9999")
            continue
        if fid in seen:
            errs.append(f"{COLD_START_FINDINGS_REL}: duplicate id {fid}")
        seen.add(fid)
        for key in ("location", "evidence", "explanation"):
            if not str(f.get(key) or "").strip():
                errs.append(f"{COLD_START_FINDINGS_REL} {fid}: no {key}")
        if not str(f.get("check") or "").strip():
            # The documented shape carries a short class label; the downstream
            # disposition needs it to say WHICH check the observation belongs to.
            errs.append(f"{COLD_START_FINDINGS_REL} {fid}: no check (the short class label "
                        f"the prompt's shape requires)")
        status = str(f.get("status") or "").strip().lower()
        if status not in ("resolvable", "unresolvable"):
            errs.append(f"{COLD_START_FINDINGS_REL} {fid}: status {f.get('status')!r} is not "
                        f"`resolvable` or `unresolvable`")
        if str(f.get("severity") or "").strip().lower() not in DISCOVERY_SEVERITIES:
            errs.append(f"{COLD_START_FINDINGS_REL} {fid}: severity {f.get('severity')!r} is not one "
                        f"of {'/'.join(s.capitalize() for s in DISCOVERY_SEVERITIES)}")
        _cat = f.get("category")
        ok_cat = (isinstance(_cat, int) and not isinstance(_cat, bool)
                  and 0 <= _cat <= 5)
        if not ok_cat:
            errs.append(f"{COLD_START_FINDINGS_REL} {fid}: category {f.get('category')!r} is not an "
                        f"integer 0-5")
        verifier = f.get("verifier")
        if verifier is not None:
            if not isinstance(verifier, dict):
                errs.append(f"{COLD_START_FINDINGS_REL} {fid}: `verifier` is not an object "
                            f"({{script, computed, shows}}) -- omit it when no computation can "
                            f"show the defect")
            else:
                script = str(verifier.get("script") or "").strip()
                if not script:
                    errs.append(f"{COLD_START_FINDINGS_REL} {fid}: the verifier carries no `script`")
                else:
                    sp = Path(script)
                    if sp.is_absolute() or ".." in sp.parts \
                            or not script.startswith(COLD_START_SCRIPT_PREFIX):
                        errs.append(f"{COLD_START_FINDINGS_REL} {fid}: verifier script {script!r} "
                                    f"must be a relative path under {COLD_START_SCRIPT_PREFIX}")
                    elif not (sb / sp).is_file():
                        errs.append(f"{COLD_START_FINDINGS_REL} {fid}: verifier script {script!r} "
                                    f"does not exist")
                if not str(verifier.get("computed") or "").strip():
                    errs.append(f"{COLD_START_FINDINGS_REL} {fid}: the verifier carries no `computed` "
                                f"value (EXACTLY the last non-empty stdout line the script "
                                f"prints)")
        findings.append(f)
    verifier_count = sum(1 for f in findings if isinstance(f.get("verifier"), dict))
    if verifier_count > COLD_START_REPRO_MAX_VERIFIERS:
        errs.append(f"{COLD_START_FINDINGS_REL}: {verifier_count} verifier(s) declared but at most "
                    f"{COLD_START_REPRO_MAX_VERIFIERS} are re-run per attempt; a verifier is a "
                    f"computation the orchestrator must be able to re-run within its budget")
    return errs, warns, findings


def _verifier_jail_command(sb: Path, script: str):
    """The argv that re-runs `script` inside a read-only bubblewrap jail, or None.

    A verifier is agent-authored code, so it is never executed with the
    orchestrator's filesystem, environment or network (F76: a verifier escaped
    with `Path('../ESCAPED.txt')` and could read `~/.ssh` or benchmark ground
    truth). The jail gives it:

      * private user/PID/network/IPC/UTS/cgroup namespaces and a cleared
        environment (no secrets, no network);
      * the interpreter, its system libraries and /etc read-only;
      * the sandbox READ-ONLY at `/sandbox` (the script's cwd) and a writable
        tmpfs at `/tmp` only -- `$HOME` and every other host path stay unmounted.

    None means this host cannot build the jail (no bubblewrap, not Linux, or
    bwrap unable to create a namespace). The caller then REFUSES to run the
    script: an optional verifier is better omitted than run with host access.
    """
    if not sys.platform.startswith("linux"):
        return None
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return None
    # Bind the TOP-LEVEL paths (not their realpaths): /bin, /lib and /lib64
    # are usually symlinks into /usr, and the kernel looks for the ELF
    # interpreter at the literal /lib64/... path, so the symlink NAME must
    # exist in the jail too. A nested path such as /usr/bin is NOT bound on
    # top of /usr -- that recursive over-mount made the tree unreachable.
    roots = []
    for rel in ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc"):
        if Path(rel).exists() and rel not in roots:
            roots.append(rel)
    # A virtualenv/conda interpreter lives outside the system roots; expose
    # ONLY that prefix (never the rest of $HOME) so `sys.executable` resolves.
    covered = {os.path.realpath(r) for r in roots}
    for prefix in (sys.prefix, sys.base_prefix):
        try:
            real = str(Path(prefix).resolve())
        except OSError:
            continue
        if real in ("", "/") or any(real == r or real.startswith(r + "/") for r in covered):
            continue
        if str(prefix) not in roots:
            roots.append(str(prefix))
            covered.add(real)
    exe = os.path.abspath(sys.executable)
    argv = [bwrap, "--unshare-all", "--die-with-parent", "--new-session",
            "--clearenv",
            "--setenv", "PATH", f"{os.path.dirname(exe)}:/usr/bin:/bin",
            "--setenv", "HOME", "/tmp",
            "--setenv", "TMPDIR", "/tmp",
            "--setenv", "PYTHONUTF8", "1",
            "--setenv", "PYTHONIOENCODING", "utf-8",
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1"]
    for root in roots:
        argv += ["--ro-bind", root, root]
    # The sandbox is bound at /sandbox AFTER the system roots and BEFORE the
    # /tmp tmpfs, so a sandbox that itself lives under /tmp is not shadowed.
    argv += ["--ro-bind", str(sb), "/sandbox", "--tmpfs", "/tmp",
             "--proc", "/proc", "--dev", "/dev", "--chdir", "/sandbox",
             exe, "/sandbox/" + script.lstrip("/")]
    return argv


def cold_start_reproduction(sb: Path, findings: list) -> dict:
    """Re-run every DECLARED verifier and record what it printed.

    A finding's `verifier` is {script, computed, shows}: the script's last
    non-empty stdout line must equal `computed`. The orchestrator runs it itself
    inside a read-only jail (see `_verifier_jail_command`) with cwd = the
    sandbox root; a mismatch, a missing script, a non-zero exit, an empty
    output, a timeout or an unavailable jail is an error the caller turns into
    a failed attempt -- a computation the cold-start review cannot reproduce is
    a correctness blocker, not a finding. Findings WITHOUT a verifier are
    evidence/quotation rows: they are not re-run (their evidence is the quoted
    text or file:line reference), and they carry status `no-verifier` in the
    record.
    """
    results = []
    ran = 0
    started = time.monotonic()
    for f in findings or ():
        fid = str(f.get("id") or "")
        verifier = f.get("verifier")
        if not isinstance(verifier, dict):
            results.append({"row": fid, "script": "", "declared": "", "produced": "",
                            "status": "no-verifier", "detail": ""})
            continue
        if (ran >= COLD_START_REPRO_MAX_VERIFIERS
                or time.monotonic() - started > COLD_START_REPRO_TOTAL_BUDGET):
            results.append({"row": fid, "script": str(verifier.get("script") or ""),
                            "declared": "", "produced": "",
                            "status": "skipped-over-budget",
                            "detail": (f"only {COLD_START_REPRO_MAX_VERIFIERS} verifier(s) and "
                                       f"{COLD_START_REPRO_TOTAL_BUDGET}s of aggregate postcheck "
                                       f"time are run per attempt")})
            continue
        ran += 1
        script = str(verifier.get("script") or "").strip()
        entry = {"row": fid, "script": script,
                 "declared": " ".join(str(verifier.get("computed") or "").split()),
                 "produced": "", "status": "", "detail": ""}
        target = sb / script if script else None
        # The verifier must live under `cold_start_review/scripts/`, by REAL path:
        # `is_within(target, sb / COLD_START_DIR)` resolved both sides, so replacing
        # `cold_start_review` with a symlink to /tmp/outside made the outside script
        # and the anchor agree and the orchestrator executed it.
        try:
            root = sb.resolve() / COLD_START_SCRIPT_PREFIX
            scripts_dir = sb / COLD_START_DIR / "scripts"
            safe = (target is not None and not (sb / COLD_START_DIR).is_symlink()
                    and not scripts_dir.is_symlink()
                    and target.is_file()
                    and target.resolve().is_relative_to(root))
        except OSError:
            safe = False
        if not safe:
            entry.update(status="missing")
            results.append(entry)
            continue
        # The verifier is agent code: execute it only inside the jail. A host
        # that cannot build one fails the verifier instead of running it with
        # the orchestrator's filesystem/network/environment (F76).
        jail = _verifier_jail_command(sb, script)
        if jail is None:
            entry.update(status="no-jail",
                         detail="no verifier jail available (install bubblewrap; agent code "
                                "is never run with host access)")
            results.append(entry)
            continue
        # Enforce the AGGREGATE budget on this run too: checking elapsed only
        # BEFORE each verifier let one started just under the total run its
        # full per-script timeout, so the enforced wall clock exceeded
        # COLD_START_REPRO_TOTAL_BUDGET by up to COLD_START_REPRO_TIMEOUT.
        remaining = COLD_START_REPRO_TOTAL_BUDGET - (time.monotonic() - started)
        timeout = max(0.0, min(COLD_START_REPRO_TIMEOUT, remaining))
        try:
            # The WHOLE stdout, not its final 8192 bytes: a correct last line
            # longer than that failed, and a long line whose suffix happened to
            # float-equal the claim passed. Output goes to files and is capped:
            # a verifier that floods stdout is an over-budget failure, never
            # unbounded memory in the orchestrator (F61).
            rc, out, err = run_bounded(jail, timeout, cwd=str(sb))
            if rc != 0 and (err or b"").startswith(b"bwrap:"):
                entry.update(status="no-jail",
                             detail=("bubblewrap could not build the jail: "
                                     + (err or b"").decode("utf-8", "replace").strip())[:200])
                results.append(entry)
                continue
            text = (out or b"").decode("utf-8", "replace")
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            produced = lines[-1] if lines else ""
            entry["produced"] = " ".join(produced.split())[:200]
            if rc != 0:
                entry.update(status="failed", detail=f"exit {rc}")
            elif not produced:
                entry.update(status="empty")
            elif _cold_start_value_equal(entry["declared"], produced):
                entry.update(status="reproduced")
            else:
                entry.update(status="mismatch")
        except subprocess.TimeoutExpired:
            entry.update(status="timeout", detail=f"over {timeout:.0f}s")
        except ToolOutputOverBudget as e:
            entry.update(status="failed", detail=str(e)[:120])
        except OSError as e:                                     # noqa: BLE001
            entry.update(status="failed", detail=f"{type(e).__name__}: {e}"[:120])
        results.append(entry)
    # A verifier skipped because the aggregate budget ran out was never re-run:
    # it is NOT a verified computation (the old code counted it while its status
    # was absent from `broken`, so an unexecuted declared computation passed).
    verified = [r for r in results if r["status"] not in ("no-verifier",
                                                          "skipped-over-budget",
                                                          "no-jail")]
    skipped = [r["row"] for r in results if r["status"] == "skipped-over-budget"]
    no_jail = [r["row"] for r in results if r["status"] == "no-jail"]
    mismatches = [r["row"] for r in verified if r["status"] == "mismatch"]
    broken = [r["row"] for r in verified
              if r["status"] in ("missing", "timeout", "failed", "empty")]
    broken += skipped + no_jail
    return {"rows": len(results), "verified": len(verified),
            "reproduced": sum(1 for r in verified if r["status"] == "reproduced"),
            "skipped": skipped,
            "mismatches": mismatches, "broken": broken, "results": results}


def _write_cold_start_reproduction(sb: Path, repro: dict) -> None:
    """The code-written reproduction record (`cold_start_review/REPRODUCTION.md`)."""
    lines = ["# COLD-START REVIEW REPRODUCTION — the orchestrator re-ran every declared verifier", "",
             "| finding | script | declared | re-run printed | status |",
             "|---|---|---|---|---|"]
    for r in repro.get("results") or ():
        lines.append("| {row} | `{script}` | {declared} | {produced} | {status}{detail} |".format(
            row=r.get("row"), script=r.get("script"), declared=r.get("declared") or "(none)",
            produced=r.get("produced") or "(none)", status=r.get("status"),
            detail=(f" ({r['detail']})" if r.get("detail") else "")))
    lines += ["", f"{repro.get('reproduced', 0)} of {repro.get('verified', 0)} declared "
                  f"verifier(s) reproduced exactly; {len(repro.get('mismatches') or [])} "
                  f"mismatch(es), {len(repro.get('broken') or [])} broken/skipped script(s). "
                  "A mismatch, a broken script or a verifier the budget skipped fails the "
                  "attempt: a computation the cold-start review cannot reproduce is a "
                  "correctness blocker, not a finding.", ""]
    write_text_atomic(sb / COLD_START_REPRO_REL, "\n".join(lines))


def cold_start_coverage_problems(sb: Path) -> list:
    errs = []
    coverage = sb / COLD_START_COVERAGE_REL
    if coverage.is_symlink() or not coverage.is_file():
        errs.append(f"{COLD_START_COVERAGE_REL} is missing: the areas examined, the counts and the "
                    f"round's honest limits are part of the deliverable")
    else:
        # Agent-written prose: use the shared regular-file/no-follow/byte-budget
        # reader. A huge or blocking COVERAGE.md could hang/OOM postcheck (F57).
        coverage_text = read_text_bounded(coverage)
        if coverage_text is None:
            errs.append(f"{COLD_START_COVERAGE_REL} could not be read (it is a symlink/"
                        f"non-regular file or over the byte budget)")
        elif not coverage_text.strip():
            errs.append(f"{COLD_START_COVERAGE_REL} is EMPTY: account for the areas examined, the "
                        f"findings they produced and what could not be checked")
    return errs


def postcheck_cold_start_review(ctx: Ctx, rec: dict):
    """The cold-start session's contract: the checked inventory, the findings, and
    every DECLARED verifier RE-RUN.

    Structural plus computational. The findings are generic (any category, any
    severity, any location in the corpus); the `checked` inventory is what makes
    a zero-finding outcome distinguishable from an unrun pass; and for every
    finding that carries a verifier, the orchestrator re-runs the script and
    compares its last stdout line with the declared `computed` value. A mismatch
    is a hard error (the attempt fails and is retried), never a warning --
    a computation the cold-start review cannot reproduce is a correctness blocker.
    """
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "cold_start_review", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    perrs, pwarns, findings = _cold_start_contract_problems(sb)
    errs.extend(perrs)
    warns.extend(pwarns)
    errs.extend(cold_start_coverage_problems(sb))
    repro = cold_start_reproduction(sb, findings)
    if findings:
        _write_cold_start_reproduction(sb, repro)
    findings_ids = sorted(str(f.get("id") or "").strip() for f in findings)
    repro["findings"] = findings_ids
    rec["cold_start_review"] = repro
    for r in repro["results"]:
        if r["status"] == "mismatch":
            errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the re-run of `{r['script']}` printed "
                        f"{r['produced']!r} where the finding declares {r['declared']!r} -- the "
                        f"declared computation does not reproduce (a correctness blocker: fix "
                        f"the script or the declared value)")
        elif r["status"] in ("missing", "timeout", "failed", "empty", "no-jail"):
            if r["status"] == "missing":
                _what = "is missing"
            elif r["status"] == "no-jail":
                _what = ("was NOT re-run because no verifier jail is available on this host "
                         "(agent-written code is never run with host access)")
            else:
                _what = r["status"]
            errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` "
                        f"{_what}"
                        + (f" ({r['detail']})" if r["detail"] else "")
                        + " -- a declared verifier must be a re-runnable script that prints its "
                          "`computed` value as the last stdout line (omit the verifier when no "
                          "computation can show the defect)")
        elif r["status"] == "skipped-over-budget":
            errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` was "
                        "NOT re-run because the aggregate verifier budget was exhausted -- an "
                        "unexecuted declared computation is not a verified one; declare fewer or "
                        "faster verifiers, or drop the verifier and file the row as evidence")
    _check_pristine_copy(ctx, rec, pristine_dirname(ctx.sandbox_of(rec)), errs)
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def cold_start_findings_rows(ctx: Ctx, r: int) -> list:
    """The cold-start session's X-9xx findings ([] when the round ran none).

    A FINISHED cold-start run wins, even when its list is empty -- falling back
    to the archive could resurrect a superseded list. A root whose cold-start
    sandbox is gone (pruned, or a decision re-derived later) reads the archived
    copy under `reports/round<r>_review/`, so the frozen list stays reproducible.
    """
    try:
        r = int(r)
    except (TypeError, ValueError):
        return []
    rec = ctx.run(rid_cold_start_review(r))
    if rec is not None and str(rec.get("status") or "") == "done":
        live = ctx.sandbox_of(rec) / COLD_START_FINDINGS_REL
        if live.is_file():
            doc = read_json(live, revive=False, lenient=True)
            found = doc.get("findings") if isinstance(doc, dict) else None
            if isinstance(found, list):
                return [f for f in (found or ()) if isinstance(f, dict)
                        and str(f.get("id") or "").strip()]
            # The live probe file EXISTS but cannot be read as a findings
            # document (damaged, oversized, symlinked or corrupt). That is not
            # the same as a genuinely empty list: fall through to the archive and
            # SAY SO, instead of silently dropping every X-9xx row (F142).
            print(f"[warn] {live} is unreadable; reading the archived cold-start "
                  f"findings for round {r}", file=sys.stderr)
            recover_stage_incident(
                "INPUT_UNREADABLE", f"round {r} live cold-start findings", live,
                action="read the archived findings for the same round",
                effect="the live file was unusable and the archive is needed for reconciliation",
            )
        # The sandbox was pruned: a DONE record must read the archive, not
        # silently return an empty discovery list.
    # The ARCHIVED round keeps the probe findings MERGED into its
    # findings_extra.json (see archive_review_outputs): they are already part of
    # the archived discovery list, so re-adding them here would double-seed the
    # same defects under remapped ids.
    archived = read_json(ctx.reports_dir / f"round{r}_review" / "findings_extra.json",
                         revive=False, lenient=True)
    if isinstance(archived, dict) and isinstance(archived.get("cold_start_merge"), dict):
        return []
    _p = ctx.reports_dir / f"round{r}_review" / "findings_cold_start_review.json"
    doc = read_json(_p, revive=False, lenient=True)
    found = doc.get("findings") if isinstance(doc, dict) else None
    if not isinstance(found, list):
        if doc is not None:
            print(f"[warn] {_p} is malformed (`findings` is not a list); "
                  f"treating the archived probe list as unavailable", file=sys.stderr)
        return []
    return [f for f in found if isinstance(f, dict) and str(f.get("id") or "").strip()]


def cold_start_review_upstream_doc(ctx: Ctx, r: int) -> dict:
    """The UNMERGED review `round2/findings_extra.json` doc ({} when none).

    Resolved like every other downstream consumer: the concerns run in a scoped
    (major/minor) revision, session B under a split review, the single review
    run otherwise, then the archived copy -- so a pruned root still yields the
    base the merge is computed from.
    """
    if journal_is_scoped(ctx):
        rid, archive = rid_concerns(r), f"round{int(r)}_concerns"
    elif review_split_of(ctx) != "off":
        rid, archive = rid_guided_review_b(r), f"round{int(r)}_review"
    else:
        rid, archive = rid_guided_review(r), f"round{int(r)}_review"
    rec = ctx.run(rid)
    if rec is not None and str(rec.get("status") or "") == "done":
        doc = read_json(ctx.sandbox_of(rec) / GUIDED_REVIEW_DIR / "round2" / "findings_extra.json",
                        revive=False, lenient=True)
        if isinstance(doc, dict):
            return doc
    doc = read_json(ctx.reports_dir / archive / "findings_extra.json",
                    revive=False, lenient=True)
    if isinstance(doc, list):
        # A bare list is a documented accepted shape (see
        # `_frozen_review_copy_problem`); normalizing it here keeps its frozen
        # rows in the cold-start merge instead of replacing them (F057).
        doc = {"findings": [f for f in doc if isinstance(f, dict)]}
    return doc if isinstance(doc, dict) else {}


def cold_start_findings_for_merge(existing_ids, rows) -> tuple:
    """(findings with collision-free ids, remap) against the ids already in a list.

    Deterministic, in row order: a probe row whose id is already used (or that
    is outside the reserved X-9xx block) moves to the first free X-9xx slot.
    Every consumer that applies this rule to the same inputs (the merged review
    copies, the integration seed) reaches the same ids.
    """
    used = {str(i) for i in (existing_ids or ()) if str(i).strip()}
    out, remap = [], {}
    for row in rows or ():
        row = dict(row)
        fid = str(row.get("id") or "").strip()
        new = fid
        # The docstring's invariant is the RESERVED X-9xx block, not the
        # discovery pattern (^X-\d+$): `DISCOVERY_X_ID_RE` accepted an
        # out-of-block id such as X-101 and passed it into the merged frozen
        # list, where every later probe-id check rejects it.
        if not COLD_START_ID_RE.match(new) or new in used:
            k = COLD_START_FINDING_ID_BASE + 1
            while True:
                cand = f"X-{k:03d}"
                if COLD_START_ID_RE.match(cand) and cand not in used:
                    break
                k += 1
                if k == 1000:
                    k = COLD_START_ID_WIDE_BASE + 1
                if k > COLD_START_ID_MAX:
                    # Fail closed at the END of the extended block: an id
                    # outside it would not match COLD_START_ID_RE, so every
                    # downstream probe-id check would misclassify it.
                    raise RuntimeError(
                        "the reserved probe id blocks X-901..X-999 and "
                        "X-9001..X-9999 are exhausted: refusing to emit an id "
                        "outside the probe blocks")
            new = f"X-{k:03d}"
            remap[fid] = new
        used.add(new)
        row["id"] = new
        out.append(row)
    return out, remap


def cold_start_merged_review_doc(ctx: Ctx, r: int, base_doc) -> tuple:
    """(merged doc or None, rows added, remap) for one review-copy merge.

    The ONE place that computes what `merge_cold_start_into_review_copy` writes, so
    the materializer and the input-freshness check (`_review_copy_mismatch`)
    cannot disagree about the expected content. `None` means the probe carried
    no findings and the copy is the upstream bytes, unchanged.
    """
    rows = cold_start_findings_rows(ctx, r)
    if not rows:
        return None, [], {}
    if isinstance(base_doc, list):
        base_doc = {"findings": [f for f in base_doc if isinstance(f, dict)]}
    doc = base_doc if isinstance(base_doc, dict) else {}
    block = doc.get("cold_start_merge")
    if isinstance(block, dict) and str(block.get("source") or "") == rid_cold_start_review(r):
        # The base is ALREADY the merged doc (only reachable through the archive
        # fallback of cold_start_review_upstream_doc): merging again would duplicate
        # every row under remapped ids.
        return doc, [], block.get("id_remap") or {}
    _existing = doc.get("findings") if isinstance(doc.get("findings"), list) else []
    existing = [f for f in _existing if isinstance(f, dict)]
    merged_rows, remap = cold_start_findings_for_merge([f.get("id") for f in existing], rows)
    merged = dict(doc)
    merged["findings"] = existing + merged_rows
    merged["cold_start_merge"] = {"source": rid_cold_start_review(r), "rows": len(merged_rows),
                             "id_remap": remap}
    return merged, merged_rows, remap


def merge_cold_start_into_review_copy(ctx: Ctx, r: int, sb: Path) -> dict:
    """Merge the cold-start session's X-9xx findings into THIS sandbox's review copy.

    The probe findings have the same standing as the discovery round's X-* rows,
    so they travel in the ONE file every downstream contract reads
    (`guided_review/round2/findings_extra.json`). The SOURCE review sandbox is never
    mutated -- it is frozen and byte-verified -- and every consumer (auditor,
    each reviser) gets the same merged copy. Colliding ids are remapped
    deterministically (see `cold_start_findings_for_merge`) and the merge block records
    the remap.
    """
    rows = cold_start_findings_rows(ctx, r)
    if not rows:
        return {"rows": 0, "remap": {}}
    target = sb / GUIDED_REVIEW_DIR / "round2" / "findings_extra.json"
    # Compute the expected merge from the UNMERGED upstream review (never from
    # the copy, which may already carry a merge block): writing the expected doc
    # is idempotent, replaces a stale merge after a probe retry, and cannot
    # duplicate rows under remapped ids.
    merged, merged_rows, remap = cold_start_merged_review_doc(
        ctx, r, cold_start_review_upstream_doc(ctx, r))
    if merged is None:
        return {"rows": 0, "remap": {}}
    # PIPELINE-written (write_json_atomic above): revive the NUL-escaped
    # "NaN"/"Infinity" sentinels, or a finding value that happens to be one of
    # those exact strings never compares equal and every call rewrites the file.
    current = read_json(target, revive=True, lenient=True)
    if isinstance(current, dict) and current == merged:
        return {"rows": len(merged_rows), "remap": remap, "skipped": True}
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(target, merged)
    lines = ["# Cold-start review findings (X-9xx) — merged into this sandbox's frozen review", "",
             "| id | location | severity | category | explanation |", "|---|---|---|---|---|"]
    for f in merged_rows:
        lines.append("| {i} | {loc} | {sev} | {cat} | {expl} |".format(
            i=f.get("id"), loc=str(f.get("location") or "").replace("|", "/"),
            sev=f.get("severity"), cat=f.get("category"),
            expl=str(f.get("explanation") or "").replace("|", "/")[:160]))
    if remap:
        lines += ["", "id remap (collision with an existing finding): "
                      + ", ".join(f"{k} -> {v}" for k, v in sorted(remap.items())), ""]
    write_text_atomic(sb / COLD_START_FINDINGS_MD_REL, "\n".join(lines) + "\n")
    return {"rows": len(merged_rows), "remap": remap}


# =====================================================================
# THE TWO LATE DELIVERABLES ARE SEEDED EMPTY-BUT-SHAPED
# =====================================================================
# A weak model tends to spend its whole session on the manuscript and stop
# before the two files that carry the EVIDENCE of the revision: the per-finding
# ledger and the L1-L11 language-pass coverage table. A stage that stops before
# writing a file loses a two-hour attempt to a "missing deliverable" error that
# is really a one-line omission (the 2026-11-13 qwen arm wrote the revised
# brief and stopped three bookkeeping files short).
#
# Seeding is a HEAD START, never a pass: the rows exist, the judgement does not.
# An empty verdict / an empty coverage cell is still a postcheck ERROR, and the
# scoped repair (`--strict-artifacts fix`) may complete the cells from the
# package's own evidence. The completion marker is deliberately NOT seeded: it
# is the signal that the stage finished, so a stage that never wrote it is
# UNFINISHED and is continued (RESUME_PROMPT.md), not completed by paperwork.
def _revise_frozen_finding_ids(sb: Path) -> list:
    """The ids this revise session must resolve (frozen review + audit, X-* included)."""
    ids = []
    for row in findings_from_sandbox(sb, sandbox_audit_record(sb)):
        fid = str((row or {}).get("id") or "").strip()
        if fid and fid not in ids:
            ids.append(fid)
    return ids


def _revise_frozen_review_readable(sb: Path) -> bool:
    """True when the frozen review file exists and parses as a findings object.

    A zero-finding review is a legitimately CLEAN review, not an unreadable one:
    the ledger is seeded `[]` for it (the postcheck accepts an empty ledger only
    when the frozen total is zero), while a missing/unreadable file gets no seed.
    """
    data = read_json(sb / FINDINGS_REL, revive=False, lenient=True)
    return isinstance(data, dict) and isinstance(data.get("findings"), list)


def revise_ledger_skeleton(ids: list) -> str:
    """The machine-readable ledger with one EMPTY row per frozen finding id."""
    return json.dumps(
        [{"id": fid, "verdict": "", "rationale": "", "evidence": "",
          "final_status": ""} for fid in ids],
        indent=2, ensure_ascii=False) + "\n"


def revise_language_skeleton() -> str:
    """The L1-L11 coverage table with one EMPTY row per step."""
    lines = [
        "# Language pass — L1–L11 (seeded empty by the pipeline)",
        "",
        "The pipeline seeded this coverage table with one row per step so the pass",
        "cannot be silently skipped. Fill `rows changed` with an integer and `note`",
        "for EVERY row, including the steps that changed nothing",
        "(`L3 | 0 | no logic jumps found`). Record each edit above the table as",
        "`step | location | before | after | reason`.",
        "",
        "| step | rows changed | note |",
        "|---|---|---|",
    ]
    lines += [f"| L{i} |  |  |" for i in range(1, 12)]
    return "\n".join(lines) + "\n"


def seed_revise_deliverable_skeletons(sb: Path) -> dict:
    """Write the ledger and language-pass skeletons when absent (never overwrite).

    Returns ``{"ledger": bool, "language": bool}`` naming what this call created.
    The ledger is seeded when the frozen review is READABLE: a zero-finding
    review is legitimately clean and gets ``[]``, while a missing/unreadable
    list gets NO seed -- an empty skeleton must not satisfy the all-clean branch
    of a review whose findings could not be read.
    """
    rev = sb / REVISED_DIR
    rev.mkdir(parents=True, exist_ok=True)
    seeded = {"ledger": False, "language": False}
    ids = _revise_frozen_finding_ids(sb)
    if ids or _revise_frozen_review_readable(sb):
        ledger = rev / "revision_report.json"
        if not ledger.is_file():
            write_text_atomic(ledger, revise_ledger_skeleton(ids))
            seeded["ledger"] = True
    lang = rev / "work" / "R6_language.md"
    if not lang.is_file():
        lang.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(lang, revise_language_skeleton())
        seeded["language"] = True
    return seeded


def untouched_revise_seed_paths(sb: Path) -> set:
    """The seeded files that are STILL byte-identical to the seed (inputs).

    `leftovers_present` must not mistake a fresh sandbox for a partial package:
    a materialized revise sandbox already carries the ledger and language-pass
    seeds, so a plain "any file?" probe would never launch its first agent.
    Comparing CONTENT is what keeps the guard honest the other way too: a seed
    the agent has edited is the agent's own work, and a crashed session is then
    "dirty" rather than silently re-entered.
    """
    rev = sb / REVISED_DIR
    expected = {}
    ids = _revise_frozen_finding_ids(sb)
    if ids or _revise_frozen_review_readable(sb):
        expected[rev / "revision_report.json"] = revise_ledger_skeleton(ids)
    expected[rev / "work" / "R6_language.md"] = revise_language_skeleton()
    untouched = set()
    for path, text in expected.items():
        try:
            # The seeded files live in the agent-writable sandbox: never read a
            # multi-GB file (or a planted symlink) whole just to compare it.
            if read_text_bounded(path) == text:
                untouched.add(path)
        except (OSError, UnicodeError):
            continue
    return untouched


def materialize_revise(ctx: Ctx, r: int, vid: str) -> dict:
    """Phase-2 sandbox for ONE reviewed-and-then-revised candidate.

    Created ONLY once the round's review marker exists. Each of the round's N
    revise sessions receives its OWN read-only copy of the SAME frozen guided_review/,
    so the N candidates are independent revisions of one finding list.

    A4 rationale for the split: Phase 1's context (sweep artifacts, coverage
    table, discovery output) is the largest in the pipeline, while Phase 2 needs
    bounded context for targeted edits; a failure in either phase is retryable
    without re-paying the other; and the two skills already communicate through
    findings.json, so the split exposes an interface that already exists. The
    handoff is between SESSIONS, not within one prompt -- a single prompt that
    asks the agent to "review, then revise" defeats the purpose.

    The guided_review/ directory is handed over as a READ-ONLY copy. Read-only-ness is
    enforced by the prompt plus the byte-identity postcheck, which is a HARD
    failure. The alternative we did not pick is chmod 0444/0555 hardening: this
    pipeline may run on Windows/drvfs roots where read-only files break
    sandbox rebuilds (`retry`) and shutil.rmtree, and a permission bit is not
    what makes the freeze meaningful -- the hash comparison is.
    """
    _m, n = round_counts(ctx, r)
    rid = rid_for_fresh(r, vid)
    sb = ctx.runs_dir / rid
    if journal_is_scoped(ctx):
        # A major/minor revision consumes the CONCERN-REPAIRED ledger and
        # finding list, not a general review: that is what keeps the edits
        # concern-scoped AND human-grounded. When the concern audit/repair
        # chain is off, the generated concerns are consumed unaudited (the
        # skip is recorded by the scheduler).
        _crepair = ctx.run(rid_concern_repair(r))
        # A done repair is the ledger. A non-done repair BLOCKS when the
        # concern audit/repair policy is on; only a policy-off round falls back
        # to the generated (unaudited) ledger (F018). `_require_done` below then
        # names the failed/pending repair instead of consuming the wrong one.
        if (_crepair is not None and _crepair.get("status") == "done"):
            merge_rid = rid_concern_repair(r)
        elif _crepair is not None and concern_audit_of(ctx) == "on":
            merge_rid = rid_concern_repair(r)
        else:
            merge_rid = rid_concerns(r)
        review_only = False
    else:
        # ONE policy for "which run defines the round's frozen review" (p19),
        # shared with the auditor: the guided review (or its split session B)
        # when the policy plans it, and the cold-start review when it does not.
        review_only = frozen_review_is_synthesized(ctx)
        merge_rid = review_producer_rid(ctx, r)
    rev_rec = _require_done(ctx, merge_rid,
                            "every revise session consumes the round's frozen guided_review/ output")
    _require_done(ctx, rid_a1(r), "every revise session edits a copy of the round's base")
    src_sb = ctx.sandbox_of(rev_rec)
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(ctx.run(rid_a1(r))) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    # The frozen guided_review/ is the authoritative finding list: a partial copy must
    # never be trusted (the revision ledger keys on every finding id).
    if review_only:
        synthesize_frozen_review(ctx, r, sb)
    else:
        ensure_copy(src_sb / GUIDED_REVIEW_DIR, sb / GUIDED_REVIEW_DIR)
    _frozen_problem = _frozen_review_copy_problem(sb / GUIDED_REVIEW_DIR)
    if _frozen_problem:
        raise RuntimeError(f"cannot materialize {rid}: the frozen review copy is not "
                           f"usable ({_frozen_problem}); the revision cannot resolve an "
                           f"unknown finding list")
    # The COLD-START REVIEW session's X-9xx findings are part of the frozen list this
    # reviser must resolve: merge them into THIS sandbox's review copy (the
    # source review sandbox is never touched; every consumer gets the same
    # merged list -- see merge_cold_start_into_review_copy).
    # A concern-scoped revision has no cold-start session and must never absorb
    # general X-9xx discovery rows: they are not reviewer concerns.
    cold_start_merge = ({} if journal_is_scoped(ctx) or review_only
                   else merge_cold_start_into_review_copy(ctx, r, sb))
    if journal_has_feedback(ctx) and not review_only:
        if (src_sb / "concerns").is_dir():
            ensure_copy(src_sb / "concerns", sb / "concerns")
        if (src_sb / "feedback").is_dir():
            ensure_copy(src_sb / "feedback", sb / "feedback")
    draft_manifest = None
    if journal_has_feedback(ctx) and journal_needs_response(ctx):
        _draft = _require_done(ctx, rid_response_draft(r),
                               "the reviser implements the point-by-point response plan")
        ensure_copy(ctx.sandbox_of(_draft) / "response", sb / "response_plan")
        draft_manifest = hash_manifest(sb / "response_plan")
    aud_manifest = None
    if audit_enabled(ctx) and not journal_is_scoped(ctx):
        # The reviser acts on the AUDITED list: the auditor's drops (with their
        # evidence) and its `AU-` additions travel beside the frozen guided_review/.
        aud_rec = _require_done(
            ctx, (review_audit_run(ctx, r) or {}).get("id") or rid_audit(r),
            "the reviser consumes the AUDITED finding list (--review-finding-filtering on)")
        ensure_copy(ctx.sandbox_of(aud_rec) / "audit", sb / "audit")
        aud_manifest = hash_manifest(sb / "audit")
    safe_mkdir(sb / REVISED_DIR)
    # Seed the ledger and the language-pass coverage table EMPTY-BUT-SHAPED (a
    # head start, not a pass: the empty cells are still postcheck errors; the
    # completion marker is not seeded, so a stopped stage stays unfinished).
    skeleton_seed = seed_revise_deliverable_skeletons(sb)
    # A retry used to start from base/ with only the failure TEXT, while the
    # prompt told the agent to read a sibling sandbox it was forbidden to open.
    # Copy the rejected package INTO this sandbox so the retry can inspect (and
    # repair) exactly what the postcheck judged.
    try:
        prev_dirs = _failed_trial_archive_dirs(ctx, rid)
        if prev_dirs and (prev_dirs[0] / REVISED_DIR).is_dir():
            ensure_copy(prev_dirs[0] / REVISED_DIR,
                        sb / "previous_attempt" / REVISED_DIR)
            # A retry of a retry would otherwise nest one previous_attempt/
            # inside the next, growing without bound.
            nested = sb / "previous_attempt" / REVISED_DIR / "previous_attempt"
            if nested.exists():
                rmtree_force(nested, ignore_errors=True)
    except OSError:
        pass
    stage_venue_template(ctx, sb)
    seed_template_visuals(ctx, sb)
    seed_evidence_pack(ctx, sb, sb / "base", "stage")
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    _ins_ok, _del_ok = content_edit_policy_for_sandbox(ctx, ctx.run(rid), prompt)
    _prefer_ok = prefer_rewrite_for_sandbox(ctx, ctx.run(rid), prompt)
    _rem_ok = soft_deletions_for_sandbox(ctx, ctx.run(rid), prompt)
    # The postcheck flag has no prompt text of its own: a resumed stage keeps
    # the value its record carries, and a fresh stage takes the invocation's.
    _retention_ok = match_rewrites_by_content_retention_allowed(ctx, ctx.run(rid))
    if (not prompt.is_file()
            or not prompt_content_edit_policy_matches(prompt, _ins_ok, _del_ok,
                                                      _prefer_ok, _rem_ok)):
        _copy_session_tools(sb)
        write_text_atomic(prompt, revise_prompt(sb, rid, r, index=int(str(vid)[1:]) - 1,
                                               total=n,
                                               caption_limit=caption_limit_of(ctx),
                                               zotero=zotero_mode_of(ctx),
                                               prior_failure=note,
                                               audit=audit_enabled(ctx),
                                               venue=venue_profile_of(ctx),
                                               author_to_complete=author_to_complete_mode_of(ctx),
                                               journal_block=(journal_revise_block(ctx)
                                                              if journal_has_feedback(ctx)
                                                              else ""),
                                               venue_norm=venue_norm_for(ctx),
                                               execution_profile=execution_profile_of(ctx),
                                               guided_review_off=not guided_review_enabled(ctx),
                                               insertions_allowed=_ins_ok,
                                               deletions_allowed=_del_ok,
                                               prefer_rewrite=_prefer_ok,
                                               soft_deletions=_rem_ok))
    rec = ctx.register(rid, "revise", r, f"runs/{rid}",
                       upstream_run_id=merge_rid, source_id=A1_ID, produces=vid)
    if journal_is_scoped(ctx) and _crepair is None:
        rec["concern_audit"] = {
            "status": "skipped",
            "reason": ("the concern audit/repair chain is off (--concerns-audit off); "
                       "the scoped revision consumed the generated ledger unaudited"),
        }
    rec["seeded_skeletons"] = skeleton_seed
    _policy_rec = content_edit_policy_record(ctx, _ins_ok, _del_ok, _prefer_ok, _rem_ok,
                                             _retention_ok)
    if _policy_rec is None:
        rec.pop("content_edit_policy", None)
    else:
        # Record an explicitly DEFAULT policy too when it differs from this
        # invocation: the postcheck must judge the package under the policy its
        # prompt stated, not under a later override.
        rec["content_edit_policy"] = _policy_rec
    rec["cold_start_merge"] = cold_start_merge
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True),
                              "guided_review": hash_manifest(sb / GUIDED_REVIEW_DIR)}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True)
    if (sb / "concerns").is_dir():
        rec["inputs_manifest"]["concerns"] = hash_manifest(sb / "concerns")
    if draft_manifest is not None:
        rec["inputs_manifest"]["response_plan"] = draft_manifest
    if aud_manifest is not None:
        rec["inputs_manifest"]["audit"] = aud_manifest
    return rec


def materialize_integrate(ctx: Ctx, r: int, k: int) -> dict:
    """The k-th INTEGRATION sandbox: self/ = one pool member, others/<id>/ = ALL
    the other members of the round's pool.

    This replaces the old pairwise "cross-pollination" arms. There is exactly
    ONE integration run per pool member (K = 1 + M + N per round), and each of
    them sees the whole pool at once: with M=2, N=1 the four runs are
    a1 <- (wstruct1, wsent1, a2), wstruct1 <- (a1, wsent1, a2), wsent1 <- (a1, wstruct1, a2) and
    a2 <- (a1, wstruct1, wsent1). Every donor is a read-only package of its own; the
    result keeps its own member as the base and incorporates what the others
    demonstrably do better.
    """
    m, n = round_counts(ctx, r)
    pool = round_pool_ids_for(ctx, r)
    vid = integrate_vid(k)
    if not (1 <= int(k) <= len(pool)):
        raise RuntimeError(f"round {r} has {len(pool)} pool member(s); integration "
                           f"invocation {k} is out of range")
    self_id = pool[int(k) - 1]
    # A repaired candidate is a donor even though it owns no integration arm:
    # the integrator may merge the repaired and the un-repaired version of the
    # same arm (each ported item is re-validated under Rule 1A/1B).
    donors = list(pool)
    for v in round_repaired_ids_run(ctx, r):
        if v not in donors:
            donors.append(v)
    other_ids = [v for v in donors if v != self_id]
    rid = rid_for_fresh(r, vid)
    sb = ctx.runs_dir / rid
    for v in donors:
        _require_done(ctx, rid_for_fresh(r, v),
                      f"an integration run consumes the WHOLE pool (member {v!r} is not done)")
    # The sandbox is reused across attempts and is agent-writable, so a previous
    # attempt can leave `sb` or `sb/others` as a symlink to an outside directory.
    # A bare mkdir follows it, and ensure_corpus_dir's repair then deletes and
    # rebuilds the OUTSIDE tree. Create both through the guarded helper (F006).
    safe_mkdir(sb)
    # Every view is verified against the CURRENT pool member and rebuilt when it
    # does not match, so a sandbox killed mid-copy can never hand the agent a
    # truncated base or a truncated donor set.
    ensure_corpus_dir(ctx, r, self_id, sb / "self")
    others_dir = sb / "others"
    safe_mkdir(others_dir)
    for other in other_ids:
        ensure_corpus_dir(ctx, r, other, others_dir / other)
    # Drop donor directories that do not belong to this run's pool (a leftover
    # from an interrupted materialization of a different plan would otherwise be
    # read as if it were a member of this round).
    if others_dir.is_dir():
        # EVERY entry that is not a current donor is removed, not only
        # directories: a leftover regular file/symlink survived, entered the
        # inputs manifest and was visible to the integrator (F071).
        for stale in list(others_dir.iterdir()):
            if stale.name in other_ids:
                continue
            try:
                if stale.is_symlink() or not stale.is_dir():
                    stale.unlink()
                else:
                    rmtree_force(stale, ignore_errors=True)
            except OSError as e:
                print(f"[run] WARNING: could not remove stale donor entry {stale}: {e}",
                      file=sys.stderr)
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    safe_mkdir(sb / INTEGRATED_DIR)
    stage_venue_template(ctx, sb)
    seed_template_visuals(ctx, sb)
    seed_evidence_pack(ctx, sb, sb / "self", "stage")
    # The round's frozen discovery list (X-*, see DISCOVERY_SEED_DIR): the ONE
    # review artifact this stage consumes. The revision arms resolved it, so a
    # donor may carry its fix; the ledger must reconcile every id (ported /
    # kept-base / no-donor-fix) or the round's revision work can be lost here.
    disc = seed_discovery_findings(ctx, r, sb)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    _ins_ok, _del_ok = content_edit_policy_for_sandbox(ctx, ctx.run(rid), prompt)
    _prefer_ok = prefer_rewrite_for_sandbox(ctx, ctx.run(rid), prompt)
    _rem_ok = soft_deletions_for_sandbox(ctx, ctx.run(rid), prompt)
    # The postcheck flag has no prompt text of its own: a resumed stage keeps
    # the value its record carries, and a fresh stage takes the invocation's.
    _retention_ok = match_rewrites_by_content_retention_allowed(ctx, ctx.run(rid))
    if (not prompt.is_file()
            or not prompt_content_edit_policy_matches(prompt, _ins_ok, _del_ok,
                                                      _prefer_ok, _rem_ok)):
        _copy_session_tools(sb)
        write_text_atomic(prompt, integrate_prompt(sb, rid, r, self_id, other_ids,
                                                  caption_limit=caption_limit_of(ctx),
                                                  zotero=zotero_mode_of(ctx),
                                                  prior_failure=note,
                                                  venue=venue_profile_of(ctx),
                                                  author_to_complete=author_to_complete_mode_of(ctx),
                                                  venue_norm=venue_norm_for(ctx),
                                                  discovery_ids=disc["ids"],
                                                  discovery_dropped=disc["dropped"],
                                                  execution_profile=execution_profile_of(ctx),
                                                  insertions_allowed=_ins_ok,
                                                  deletions_allowed=_del_ok,
                                                  prefer_rewrite=_prefer_ok,
                                                  soft_deletions=_rem_ok))
    rec = ctx.register(rid, "integrate", r, f"runs/{rid}", self_id=self_id,
                       other_ids=other_ids, pool_ids=pool, produces=vid,
                       field_ids=other_ids, discovery_ids=list(disc["ids"]))
    rec["write_audit"] = write_audit_policy(ctx, None, "integrate_audit")
    _policy_rec = content_edit_policy_record(ctx, _ins_ok, _del_ok, _prefer_ok, _rem_ok,
                                             _retention_ok)
    if _policy_rec is None:
        rec.pop("content_edit_policy", None)
    else:
        # Record an explicitly DEFAULT policy too when it differs from this
        # invocation: the postcheck must judge the package under the policy its
        # prompt stated, not under a later override.
        rec["content_edit_policy"] = _policy_rec
    rec["inputs_manifest"] = {"self": hash_manifest(sb / "self"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True),
                              "others": hash_manifest(sb / "others")}
    if disc["dir"] is not None:
        rec["inputs_manifest"][DISCOVERY_SEED_DIR] = hash_manifest(sb / DISCOVERY_SEED_DIR)
    return rec


def producing_run_id(r: int, vid: str):
    if vid == ORIGINAL_ID:
        return None
    if vid == CHAMPION_REPAIRED_ID:
        return rid_champion_repair(r)
    if is_fresh_vid(vid):
        return rid_for_fresh(r, vid)
    return None   # a pinned champion's provenance lives in its pin record


def drop_legacy_judge_original(sandbox: Path, rec: dict = None) -> bool:
    """Remove an old openly named ``original/`` view from a judge sandbox.

    Roots materialized before the 2026-10-17 blinding fix still carry it.
    Reusing such a sandbox would hand the judge the pristine original again
    even though the prompt no longer names it. The directory is a derived,
    anonymized view, not agent work, so removing it preserves the session's
    own output while restoring the blind layout.
    """
    legacy = Path(sandbox) / "original"
    if not legacy.exists() and not legacy.is_symlink():
        return False
    if legacy.is_symlink():
        legacy.unlink()
    else:
        rmtree_force(legacy)
    if isinstance(rec, dict):
        manifest = rec.get("inputs_manifest")
        if isinstance(manifest, dict):
            manifest.pop("original", None)
    return True


def materialize_judges(ctx: Ctx, r: int, field: list) -> list:
    """Judge sandboxes: target/ and field/<random labels>.

    The label -> version map is written to the run record only; the sandbox
    gets the labels and nothing else about them.
    """
    judges = round_judges(ctx, r)
    k_opp = len(field) - 1
    if k_opp < 1:
        raise RuntimeError(f"round {r}: field has {len(field)} member(s); no opponents to judge")
    for vid in round_produced_ids(ctx, r):
        _require_done(ctx, rid_for_fresh(r, vid),
                      "a judge field needs every arm of the round (the base, every rewrite, every "
                      "reviewed-and-revised candidate and every integration run the round's "
                      "integrator mask selected)")
    # The token names the run AND its sandbox directory, so two versions that
    # hashed to the same token would silently share one sandbox (the second
    # materialization would reuse the first's target/ and prompt): the panel
    # would be scoring the wrong corpus. Detect it and refuse instead of
    # merging two sessions.
    seen_tokens = {}
    for v in field:
        tok = judge_token_for(ctx, r, v["id"])
        if tok in seen_tokens and seen_tokens[tok] != v["id"]:
            raise RuntimeError(
                f"judge session token collision: versions {seen_tokens[tok]!r} and {v['id']!r} "
                f"both map to {tok!r}; the panel would score one corpus under two labels. "
                f"Re-run `setup` for a fresh per-root salt (the salt is what makes the tokens "
                f"unpredictable), then re-run the judge wave.")
        seen_tokens[tok] = v["id"]
    out = []
    for v in field:
        vid = v["id"]
        others = sorted([w for w in field if w["id"] != vid], key=lambda w: w["id"])
        # The judge's own bookkeeping (run id + sheet target_id) must not reveal
        # the version's provenance, so both use an opaque token mixed with the
        # root's random salt (a bare hash of (round, version id) is brute-forceable
        # over the handful of candidate ids); the run record keeps the token ->
        # version-id mapping.
        token = judge_token_for(ctx, r, vid)
        # One timestamp for this target's views (target/ + every field label), so
        # a judge cannot order the packages by "when the file was written".
        view_stamp = time.time()
        for j in range(1, judges + 1):
            if not judge_enabled(ctx, r, vid, j):
                # `run --only r1_judge_wsent1_j1` selected other sessions: this one is not
                # planned at all (no sandbox, no session, no sheet), and the
                # aggregation's per-version expectation is adjusted to match.
                continue
            rid = rid_judge(r, token, j)
            with _stage_cpu_budget(f"{rid} preparation"):
                sb = ctx.runs_dir / rid
                existing = ctx.run(rid)
                if existing is not None and sb.is_dir() and (sb / "PROMPT.md").is_file():
                    drop_legacy_judge_original(sb, existing)
                    # The sandbox was fully materialized once. Never rebuild it
                    # blindly (it may hold an agent's partial work), but do not hand
                    # a DAMAGED read-only view to an agent either: a truncated
                    # target/field would be judged as if it were the whole corpus.
                    # An untouched damaged sandbox is marked stale, so the staging
                    # loop rebuilds it from the current corpora before any session
                    # starts; a damaged sandbox that already holds agent output is
                    # left alone for the postcheck/operator to dispose of.
                    view_seed = judge_view_seed_for(ctx, r, vid, j)
                    problems = []
                    if not hash_checks_skipped():
                        if judge_view_digest(sb / "target") != expected_view_digest(
                                ctx, r, vid, f"{view_seed}|target"):
                            problems.append("target/")
                        for label, w in (existing.get("label_map") or {}).items():
                            if judge_view_digest(sb / "field" / label) != expected_view_digest(
                                    ctx, r, w, f"{view_seed}|{label}"):
                                problems.append(f"field/{label}/")
                                break
                    # A judge session is bound to the prompt/config/code that
                    # produced it. After sync-code (or a prompt-builder change) an
                    # old session must not keep judging with its stale prompt (F27).
                    _prompt_build_failed = False
                    try:
                        _lm_existing = existing.get("label_map") or {}
                        _labels_existing = list(_lm_existing)
                        _expected_prompt = judge_prompt(
                            sb, rid, r, token, j, judges, _labels_existing,
                            field_first=(judges > 1 and j % 2 == 0),
                            caption_limit=caption_limit_of(ctx),
                            zotero=zotero_mode_of(ctx),
                            venue=venue_profile_of(ctx),
                            dedup_mode=dedup_mode_of(ctx),
                            author_to_complete=author_to_complete_mode_of(ctx),
                            venue_norm=venue_norm_for(ctx),
                            execution_profile=execution_profile_of(ctx),
                            judge_view_note=judge_view_omission_note(
                                ctx, r, vid, j, _lm_existing))
                        _expected_prompt_sha = hashlib.sha256(
                            _expected_prompt.encode("utf-8")).hexdigest()
                        _prompt_build_failed = False
                    except Exception:                                  # noqa: BLE001
                        _expected_prompt_sha = ""
                        _prompt_build_failed = True
                    _cur_code = (champion_code_digest()
                                 if "champion_code_digest" in globals() else "")
                    _prompt_changed = bool(
                        existing.get("contract") != JUDGE_CONTRACT_VERSION
                        or not existing.get("prompt_sha256")
                        or _prompt_build_failed
                        or (_expected_prompt_sha
                            and existing.get("prompt_sha256") != _expected_prompt_sha)
                        or (_cur_code
                            and existing.get("pipeline_code_digest") != _cur_code))
                    if _prompt_changed:
                        problems.append("prompt/config")
                    if problems and (_prompt_changed
                                      or not leftovers_present(ctx, existing)):
                        print(f"[warn] {rid}: read-only view(s) {', '.join(problems)} do not match "
                              f"their corpora (interrupted copy?); rebuilding the sandbox instead of "
                              f"judging a truncated corpus")
                        ctx.log("judge-view-damaged", rid, ", ".join(problems))
                        existing["status"] = "stale"
                        existing["stale_reason"] = ("read-only judge view damaged: "
                                                    + ", ".join(problems))
                        existing["last_error"] = f"stale: {existing['stale_reason']}"
                    out.append(rid)
                    continue
                sb.mkdir(parents=True, exist_ok=True)
                drop_legacy_judge_original(sb)
                # The seed mixes the per-root salt, THIS session's opaque token and
                # the judge index, so every view in every session is permuted
                # independently (and a rebuild of the same session reproduces it).
                view_seed = judge_view_seed_for(ctx, r, vid, j)
                ensure_judge_view(ctx, r, vid, sb / "target", view_stamp, f"{view_seed}|target")
                labels = sample_labels(r, vid, j, k_opp, salt=judge_salt_of(ctx))
                # This branch runs when the sandbox exists WITHOUT a PROMPT.md (an
                # interrupted first materialization). Delete every field/<label>
                # directory this attempt does not name: a leftover opponent is an
                # unlisted, possibly superseded version the judge can read, and the
                # inputs_manifest recorded below then protects the stale view.
                field_root = sb / "field"
                if field_root.is_symlink():
                    field_root.unlink()
                elif field_root.is_dir():
                    keep = set(labels)
                    for stale in list(field_root.iterdir()):
                        if stale.name in keep:
                            continue
                        if stale.is_symlink() or stale.is_file():
                            stale.unlink()
                        else:
                            rmtree_force(stale, ignore_errors=True)
                label_map = {}
                for label, w in zip(labels, others):
                    ensure_judge_view(ctx, r, w["id"], sb / "field" / label, view_stamp,
                                      f"{view_seed}|{label}")
                    label_map[label] = w["id"]
                # ONE timestamp and one mode for every view this session can see.
                for rel in ("target", "field"):
                    stamp_tree(sb / rel, view_stamp)
                # BLINDING: the judge gets NO orchestrator artifact. Even a scan
                # computed from its own target/ would hand it a pre-digested view of
                # the content (and a digest/token/path it could correlate across
                # sessions). The judge derives its own M18/M19/M20 rows from the
                # blinded packages with the same public tool; the orchestrator only
                # verifies those rows afterwards (postcheck_judge), never seeds them.
                # The judge gets the venue's template RULES as prompt text and the
                # venue's own template RENDER (both identical for every session and
                # every target/opponent). That is the one venue-level exception to
                # "no orchestrator artifact": nothing derived from target/field is
                # seeded, so provenance stays blinded.
                seed_template_visuals(ctx, sb)
                # The venue's TABLE rule (venue-level, identical for every session,
                # nothing derived from target/field) so the judge can derive its own
                # M20 table rows with the public scanner: `scan <dir> --policy
                # format_policy.json`.
                seed_format_policy_file(ctx, sb)
                # NO discovery list is seeded into a judge sandbox: the judge must
                # be COMPLETELY blind to where any package came from (no other
                # session's findings, no round, no producing agent), so the
                # discovery classes are RE-DERIVED by the judge itself -- one
                # bounded pass per side, identical for the target and every
                # opponent (see `judge_discovery_block` and `judge_discovery_-
                # problems`). The integration stage still receives the review's
                # frozen list, because it is not a blind stage (see
                # DISCOVERY_SEED_DIR).
                prompt = sb / "PROMPT.md"
                _judge_prompt_sha = ""
                if not prompt.is_file():
                    _copy_session_tools(sb, stamp=view_stamp, include_driver=False)
                    _judge_prompt_text = judge_prompt(
                        sb, rid, r, token, j, judges, labels,
                        # C26: the panel balances the reading order
                        # (half of it reads the field before the
                        # target) so no first-read anchor can
                        # decide a pair on its own; a single
                        # judge keeps the target-first order.
                        field_first=(judges > 1 and j % 2 == 0),
                        caption_limit=caption_limit_of(ctx),
                        zotero=zotero_mode_of(ctx),
                        venue=venue_profile_of(ctx),
                        dedup_mode=dedup_mode_of(ctx),
                        author_to_complete=author_to_complete_mode_of(ctx),
                        venue_norm=venue_norm_for(ctx),
                        execution_profile=execution_profile_of(ctx),
                        judge_view_note=judge_view_omission_note(
                            ctx, r, vid, j, label_map))
                    write_text_atomic(prompt, _judge_prompt_text)
                    _judge_prompt_sha = hashlib.sha256(
                        _judge_prompt_text.encode("utf-8")).hexdigest()
                # The judge prompt deliberately carries NO previous-attempt block,
                # even on a retry: rule 4 blinds the panel, and the failure messages
                # it would be handed can name the round and point at an archive whose
                # record.json carries it. A rejected sheet is re-derived from the
                # contract, not from a description of the last attempt.
                # One timestamp for the WHOLE judge sandbox (views, prompt and the
                # public tool alike): a listing must not be able to order the
                # session's own files, and the "whole wave is equalized" guarantee
                # has to hold at the sandbox level, not only inside the views.
                stamp_tree(sb, view_stamp)
                # The prompt and the postcheck already say target/ and field/ are
                # READ-ONLY inputs, but stamp_tree leaves them 0755/0644: a judge
                # that extracted a file beside a document changed the hashed set,
                # FAILed the attempt 19 minutes in and retried (2026-12-09 operator
                # run). Enforce the contract on disk; rmtree_force and the view
                # rebuild already cope with read-only trees.
                make_tree_readonly(sb / "target")
                make_tree_readonly(sb / "field")
                rec = ctx.register(rid, "judge", r, f"runs/{rid}", target_id=vid, judge_index=j,
                                   judge_order=("field-first" if (judges > 1 and j % 2 == 0)
                                                else "target-first"),
                                   label_map=label_map, field_ids=[w["id"] for w in others],
                                   upstream_run_id=producing_run_id(r, vid),
                                   judge_target_token=token,
                                   # The contract the PROMPT asks for: a sheet from this sandbox
                                   # must carry the graded basis (tier + ledger), and
                                   # validate_judge_sheet enforces it. Legacy records without this
                                   # key are tolerated with a warning and counted as uncalibrated
                                   # in the decision record.
                                   contract=JUDGE_CONTRACT_VERSION)
                rec["target_digest"] = recorded_version_digest(ctx, r, vid)
                rec["field_digests"] = [{"id": w["id"], "digest": recorded_version_digest(ctx, r, w["id"])}
                                        for w in others]
                rec["corpus_rule_version"] = BOOKKEEPING_RULE_VERSION
                if not _judge_prompt_sha:
                    try:
                        _judge_prompt_sha = hashlib.sha256(
                            (sb / "PROMPT.md").read_bytes()).hexdigest()
                    except OSError:
                        _judge_prompt_sha = ""
                if _judge_prompt_sha:
                    rec["prompt_sha256"] = _judge_prompt_sha
                    rec["prompt_contract"] = JUDGE_CONTRACT_VERSION
                if "champion_code_digest" in globals():
                    rec["pipeline_code_digest"] = champion_code_digest()
                rec["inputs_manifest"] = {"target": hash_manifest(sb / "target"),
                                          "field": hash_manifest(sb / "field")}
                out.append(rid)
    return out


def build_field(ctx: Ctx, r: int) -> tuple:
    """field_r = {original} U {pins from rounds < r} U the round's fresh arms
    (base, M rewrites, N revisions, and the integrated candidates the round's
    integrator mask selected -- every pool member when the mask is the default
    0xFFFFFFFF),
    deduplicated by the DOCUMENT content fingerprint (first occurrence wins; see
    corpus_content_set_fingerprint for why the name/bookkeeping-sensitive
    integrity digest is not used here). Returns (entries, dropped) where each
    entry is {"id", "digest", "fingerprint", "kind", ...}."""
    entries = [{"id": ORIGINAL_ID, "digest": working_original_digest(ctx),
                "kind": "original"}]
    for pin in sorted(ctx.state.get("pinned") or [], key=lambda p: int(p.get("round") or 0)):
        if int(pin.get("round") or 0) < int(r):
            entries.append({"id": pin["id"], "digest": _resolved_pin_digest(ctx, r, pin),
                            "kind": "pinned",
                            "from_round": pin.get("round"), "source_id": pin.get("source_id")})
    for vid in round_produced_ids(ctx, r):
        rec = ctx.run(rid_for_fresh(r, vid)) or {}
        entries.append({"id": vid, "digest": rec.get("corpus_digest"), "kind": "fresh",
                        "run": rid_for_fresh(r, vid), "arm": arm_of_vid(vid)})
    seen, out, dropped = {}, [], []
    for e in entries:
        d = e.get("digest")
        if not d:
            dropped.append({"id": e["id"], "reason": "no content digest recorded yet"})
            continue
        fp = effective_content_fingerprint(ctx, r, e["id"]) or d
        e["fingerprint"] = fp
        if fp in seen:
            dropped.append({"id": e["id"],
                            # The representative lets a caller resolve a
                            # deduplicated CANDIDATE to the field member whose
                            # panel row judges the same content (F005).
                            "representative": seen[fp],
                            "reason": f"content-identical (same documents, ignoring file names "
                                      f"and bookkeeping text) to '{seen[fp]}' -- deduplicated"})
            continue
        seen[fp] = e["id"]
        out.append(e)
    return out, dropped


# --- the rebuild dispatch ---------------------------------------------------
# `postcheck()` has one handler per run kind (POSTCHECK_HANDLERS) and this table
# carries the materializer that re-creates that kind's sandbox. The two tables
# are the pipeline's contract with itself, and they had drifted: the AUDIT stage
# was added to the plan and to the postchecks but NOT to `rebuild_sandbox`'s
# if/elif chain, so the FIRST retry of an audit attempt died with "cannot
# rebuild unknown run kind 'audit'" and the run was abandoned after 1 of its 3
# attempts -- which also took that round's `a2` revision and all four
# integration runs down with it (root cnb-13to14-0923-1040-2482bdf, 2026-09-23).
# A dict keyed by kind removes the silent-drift failure mode: a kind that is in
# the plan but in neither table is refused BEFORE any agent is launched
# (see `run_kind_support_problems`).
# --- the LINEAR revision chain's step sandboxes ----------------------------
# Each step is an ordinary run: its own sandbox (a copy of its predecessor's
# package), its own prompt, its own postcheck and its own retry. The arm's
# `revised/` is never edited by a later step, so the un-repaired package stays
# a candidate. The old in-place `nested` chain was removed.
def _chain_index(rec: dict) -> int:
    """The revise-arm index j a chain run serves (from its run id)."""
    m = re.search(r"_a(\d+)(?:r)?_(?:audit|repair|verify)$", str(rec.get("id") or ""))
    return max(1, int(m.group(1)) - 1) if m else 1


def _chain_parent_rec(ctx: Ctx, r: int, j: int) -> dict:
    return ctx.run(rid_for_fresh(r, revise_vid(j))) or {}


# What a chain step inherits from its predecessor. The parent's OWN prompt and
# completion marker are not payload: the materializer writes this step's prompt
# itself, and inheriting the parent's marker made a fresh sandbox read as an
# already-finished attempt. Keeping them out of the copy ALSO keeps them out of
# the idempotence comparison below, which they would otherwise fail forever.
CHAIN_COPY_EXCLUDE = ("write_quality", "previous_attempt", "revised_prerepair",
                      PRISTINE_DIR, PROMPT_FILE, MARKER_FILE)


def _chain_tree_is_built(src: Path, dst: Path, exclude_top) -> bool:
    """Does `dst` already carry every file of `src`'s chain payload?

    Extra entries in `dst` (the materializer's own `revision_audit/`, its
    prompt) are ignored: only the predecessor's payload has to be present and
    byte-identical. A partial copy, a modified file or an empty destination
    returns False, so the caller re-copies and `copy_into` self-heals it.
    """
    try:
        if not dst.is_dir() or not any(dst.iterdir()):
            return False
    except OSError:
        return False
    manifest = hash_manifest(src, exclude_top=exclude_top)
    # A source whose walk had gaps cannot define "already built": the missing
    # subtree is absent from the manifest, so a destination that lacks it would
    # compare as complete and the chain step would work from a truncated
    # package. Refuse instead (see unreadable_source_problem).
    _gap = unreadable_source_problem(manifest, src)
    if _gap:
        raise RuntimeError(_gap)
    want = manifest.get("files") or {}
    if not want:
        return False
    have = hash_manifest(dst).get("files") or {}
    return all(have.get(rel) == dig for rel, dig in want.items())


def _chain_sandbox(ctx: Ctx, src_rid: str, dst_rid: str, why: str) -> Path:
    """Build one chain step's sandbox from its predecessor's package.

    IDEMPOTENT: a retry rebuilds the sandbox, and the scheduler's next
    `prepare()` runs the materializer once more over the tree it just built.
    `copy_into` overwrites by name, and the predecessor's `base/` carries the
    read-only evidence modes (0444 files in 0555 directories), so that second
    pass failed with `EACCES` on every evidence file and `prepare()` turned the
    collected `shutil.Error` into a `die()` -- it aborted the whole
    `run-decide` at `cannot materialize r1_a2_audit` (2026-11-29). The copy now
    runs only when the destination does not already carry the payload; a
    damaged or partial destination still takes the copy path.
    """
    _require_done(ctx, src_rid, why)
    src = ctx.sandbox_of(ctx.run(src_rid))
    dst = ctx.runs_dir / dst_rid
    safe_mkdir(dst)
    if not _chain_tree_is_built(src, dst, CHAIN_COPY_EXCLUDE):
        copy_into(src, dst,
                  exclude_top=CHAIN_COPY_EXCLUDE,
                  root=ctx.root)
    # A copied marker is the PARENT's completion claim. `_marker_checks` accepts
    # a marker with no `stage`, and `_own_completion_signal` would then treat a
    # fresh chain sandbox as this step's finished attempt -- the scheduler would
    # postcheck it without launching an agent (and for the verifier, accept it
    # with no AUDIT.json). Remove it; the step writes its own.
    try:
        (dst / MARKER_FILE).unlink(missing_ok=True)
    except OSError:
        pass
    ensure_pristine_input(ctx, dst / PRISTINE_DIR)
    # The parent's completion marker is deliberately NOT copied: a pending step
    # sandbox holding it would read as "this step is already finished" and the
    # scheduler would postcheck it without launching the agent. The repaired
    # package's own marker is written when the repair's postcheck judges it.
    return dst


def materialize_revision_audit(ctx: Ctx, r: int, j: int) -> dict:
    """The audit step: a copy of the arm's package plus the seeded plan inputs."""
    rid = rid_revision_audit(r, j)
    ctx.register(rid, "revision_audit", r, f"runs/{rid}")
    ctx.save_state()
    parent = _chain_parent_rec(ctx, r, j)
    sb = _chain_sandbox(ctx, rid_for_fresh(r, revise_vid(j)), rid,
                        "the revision audit consumes the reviewed-and-revised package")
    (sb / "revision_audit").mkdir(parents=True, exist_ok=True)
    for rel in ("revision_audit/REPAIR_PLAN.json", "revision_audit/REPAIR_PLAN.md",
                "revision_audit/DELETED_PARAGRAPHS.md",
                "revised/REPAIR_LEDGER.json", "revised/REPAIR_LEDGER.md"):
        (sb / rel).unlink(missing_ok=True)
    rmtree_force(sb / "revised_prerepair")
    skipped = []
    rows = deletion_audit_rows(
        sb / "base", sb / REVISED_DIR,
        exempt_removed=pipeline_removed_sentences(parent, with_document=True),
        skipped=skipped)
    if skipped:
        raise ValueError("the deletion audit could not read submitted file(s): "
                         + ", ".join(sorted(set(skipped))[:6]))
    write_text_atomic(sb / "revision_audit" / "DELETED_PARAGRAPHS.md",
                      deletion_audit_markdown(rows))
    _ins, _del = content_edit_policy_allowed(ctx, parent)
    # A retried audit must be told what its previous attempt was rejected for.
    # Without this block the auditor re-disposed the same rows with the same
    # templated closure until the retry budget was spent.
    _note = (prior_failure_block(ctx.run(rid) or {}, sb)
             if ctx.run(rid) else PRIOR_FAILURE_NONE)
    write_text_atomic(sb / PROMPT_FILE,
                      revision_audit_prompt(sb, rid, r,
                                            execution_profile=execution_profile_of(ctx),
                                            insertions_allowed=_ins,
                                            deletions_allowed=_del,
                                            prefer_rewrite=prefer_rewrite_allowed(ctx, parent),
                                            soft_deletions=soft_deletions_allowed(ctx, parent),
                                            author_to_complete=author_to_complete_mode_of(ctx),
                                            journal_block=(journal_revision_audit_block(ctx)
                                                           if journal_is_scoped(ctx) else ""),
                                            prior_failure=_note))
    if journal_is_scoped(ctx):
        prompt_path = sb / PROMPT_FILE
        scope = ("\nMANDATORY CONCERN-SCOPED AUDIT: this is a major/minor revision. "
                 "Read concerns/JF_concerns.json and the JF findings. Verify every admitted "
                 "concern's resolution, authorized edit scope, factual preservation and "
                 "regressions introduced by those edits. Do not re-review unrelated content, "
                 "expand the admitted concerns or plan an unrelated repair.\n")
        write_text_atomic(prompt_path, scope + prompt_path.read_text(encoding="utf-8"))
    rec = ctx.run(rid)
    if rec is not None:
        rec["revision_audit_readonly"] = revision_audit_readonly_snapshot(sb)
        rec["revision_deleted_rows"] = rows
        ctx.save_state()
    return {"id": rid, "sandbox": str(sb)}


def clone_m30_seed_pin(src_sb: Path, dst_sb: Path):
    """Give a chain step its OWN M30 identity pin, copied from its ancestor.

    `_chain_sandbox` copies the predecessor's sandbox TREE; the pin lives
    BESIDE the predecessor (`runs/<id>.m30_seed.json`), so a chain step
    inherits the M30 ledger but not the row-identity reference its postcheck
    requires. The repair is the case that matters: its materializer builds from
    the audit sandbox (whose evidence pack was seeded with `where="audit"`, so
    it never pinned) and the postcheck fails closed on the missing pin once the
    applied-change audit passes. A pin this sandbox already has is never
    overwritten.

    It lives here, beside its only callers (`materialize_revision_repair` and
    the verify materializer below), because the sandbox materialization domain
    owns the pin; `pin_m30_seed`/`m30_seed_pin_path` stay in `p04_utils.py` and
    are resolved at call time. (Moved out of `p04_utils.py` so that part stays
    under the 10,000-line limit.)
    """
    src = m30_seed_pin_path(Path(src_sb))
    dst = m30_seed_pin_path(Path(dst_sb))
    if dst.is_file():
        return dst
    if not src.is_file():
        return None
    try:
        data = src.read_bytes()
    except OSError:
        return None
    tmp = tmp_path_for(dst)
    try:
        _atomic_write_bytes(tmp, dst, lambda f: f.write(data), fsync=False,
                            binary=True)
    except OSError:
        return None
    return dst


def materialize_revision_repair(ctx: Ctx, r: int, j: int) -> dict:
    """The repair step: the audited package, the plan, and a frozen baseline."""
    rid = rid_revision_repair(r, j)
    ctx.register(rid, "revision_repair", r, f"runs/{rid}",
                 produces=repaired_vid(j), upstream_run_id=rid_revision_audit(r, j))
    ctx.save_state()
    parent = _chain_parent_rec(ctx, r, j)
    sb = _chain_sandbox(ctx, rid_revision_audit(r, j), rid,
                        "the bounded repair consumes the revision audit's plan")
    # `_chain_sandbox` copies the predecessor's TREE; the M30 identity pin is a
    # sibling file. The repair inherits the ledger but not its reference, and
    # its postcheck fails closed on the missing pin once the applied-change
    # audit passes. Clone the revise stage's pin to this sandbox's own name.
    _parent_sb = ctx.sandbox_of(parent) if parent else None
    if _parent_sb is not None:
        clone_m30_seed_pin(_parent_sb, sb)
    pre = sb / "revised_prerepair"
    # Freeze the baseline through the ONE guarded snapshot helper (F12/F43):
    # a raw copytree here followed a planted `revised -> /outside` root and, now
    # that the restore is live, made those outside bytes the rollback source
    # (F39). A helper refusal is a root-integrity failure, never a silent
    # unguarded snapshot.
    _snapshot_problem = _snapshot_revised_prerepair(sb)
    if _snapshot_problem:
        raise RuntimeError("cannot freeze the pre-repair snapshot: "
                           + _snapshot_problem)
    rows = _revision_plan_rows(sb) or []
    rec = ctx.run(rid)
    if rec is not None:
        # A rebuilt attempt writes its ledger in revised/ until it passes.
        if not (sb / REPAIR_POST_DIR).is_dir():
            rec.pop("repair_package", None)
        rec["revision_prerepair_digest"] = manifest_digest(
            hash_manifest(pre, on_error="<unreadable>", follow_dir_links=True))
        ctx.save_state()
    _ins, _del = content_edit_policy_allowed(ctx, parent)
    _note = prior_failure_block(rec, sb) if rec is not None else PRIOR_FAILURE_NONE
    write_text_atomic(sb / PROMPT_FILE,
                      revision_repair_prompt(sb, rid, r, len(rows),
                                             execution_profile=execution_profile_of(ctx),
                                             insertions_allowed=_ins,
                                             deletions_allowed=_del,
                                             prefer_rewrite=prefer_rewrite_allowed(ctx, parent),
                                             soft_deletions=soft_deletions_allowed(ctx, parent),
                                             author_to_complete=author_to_complete_mode_of(ctx),
                                             prior_failure=_note))
    if journal_is_scoped(ctx):
        prompt_path = sb / PROMPT_FILE
        write_text_atomic(prompt_path,
                          "MANDATORY SCOPE: repair only admitted JF concern resolutions and "
                          "regressions introduced by their edits; never expand the concern "
                          "ledger or edit unrelated content.\n" +
                          prompt_path.read_text(encoding="utf-8"))
    return {"id": rid, "sandbox": str(sb)}


def materialize_repair_verify(ctx: Ctx, r: int, j: int) -> dict:
    """The independent verification step: a copy of the repaired package."""
    rid = rid_repair_verify(r, j)
    rec = ctx.register(rid, "repair_verify", r, f"runs/{rid}",
                       upstream_run_id=rid_revision_repair(r, j))
    ctx.save_state()
    sb = ctx.sandbox_of(rec)
    if not sb.is_dir() or not rec.get("inputs_manifest"):
        sb = _chain_sandbox(ctx, rid_revision_repair(r, j), rid,
                            "the independent verification consumes the repaired package")
        rec["inputs_manifest"] = {
            path.name: hash_manifest(path, follow_dir_links=True)
            for path in (sb / REPAIR_POST_DIR, sb / "base", revision_audit_dir(sb)) if path.is_dir()
        }
        ctx.save_state()
    # The verify step inherits the repaired M30 ledger too; give it its own
    # identity pin so its postcheck does not fail closed on a sibling file a
    # tree copy cannot carry.
    _repair_rec = ctx.run(rid_revision_repair(r, j))
    _repair_sb = ctx.sandbox_of(_repair_rec) if _repair_rec else None
    if _repair_sb is not None:
        clone_m30_seed_pin(_repair_sb, sb)
    rows = _revision_plan_rows(sb, package_dir=REPAIR_POST_DIR) or []
    _confirmed_ids, _rejected_rows = None, []
    if _repair_sb is not None:
        try:
            _ledger = _repair_ledger_entries(_repair_sb / REPAIR_POST_DIR)
        except Exception:                                         # noqa: BLE001
            _ledger = {}
        if isinstance(_ledger, dict) and _ledger:
            _confirmed_ids = []
            for _row in rows:
                _rid = str(_row.get("id") or "")
                _entry = _ledger.get(_rid)
                if not isinstance(_entry, dict):
                    continue
                _verdict = str(_entry.get("verdict") or "").strip().lower()
                if _verdict == "confirmed":
                    _confirmed_ids.append(_rid)
                elif _verdict == "rejected":
                    _rejected_rows.append({"id": _rid,
                                           "reason": str(_entry.get("reason") or "")})
    write_text_atomic(sb / PROMPT_FILE,
                      revision_verify_prompt(sb, rid, r, len(rows),
                                             execution_profile=execution_profile_of(ctx),
                                             artifact_rel=REPAIR_POST_DIR,
                                             prior_failure=(
                                                 prior_failure_block(ctx.run(rid) or {}, sb)
                                                 if ctx.run(rid) else PRIOR_FAILURE_NONE),
                                             confirmed_ids=_confirmed_ids,
                                             rejected_rows=_rejected_rows))
    return {"id": rid, "sandbox": str(sb)}


def _rebuild_review(ctx: Ctx, rec: dict) -> None:
    """Rebuild session A or B of a split review (the run id names the part)."""
    r = int(rec["round"])
    part = "b" if str(rec.get("id")) == rid_guided_review_b(r) else "a"
    materialize_review(ctx, r, part)


def _rebuild_judge(ctx: Ctx, rec: dict) -> None:
    r = int(rec["round"])
    field, _dropped = build_field(ctx, r)
    materialize_judges(ctx, r, field)


def _rebuild_template_stage(ctx: Ctx, rec: dict) -> None:
    """Reset the template-first (CONFORM) stage so the next invocation re-stages it.

    The stage needs the venue templates and the submission source, which only
    `run`/`conform` hold; a retry therefore clears the record and leaves an EMPTY
    sandbox that the next invocation stages afresh. An empty directory is not a
    session (no PROMPT.md, no out/), so nothing downstream mistakes it for work.
    """
    sb = ctx.root / TEMPLATE_REWRITE_DIRNAME
    sb.mkdir(parents=True, exist_ok=True)


REBUILD_HANDLERS = {
    "a1": lambda ctx, rec: materialize_a1(ctx, int(rec["round"])),
    "review_finding_filtering": lambda ctx, rec: materialize_audit(
        ctx, int(rec["round"]), str(rec["id"])),
    "review_audit": lambda ctx, rec: materialize_audit(ctx, int(rec["round"]),
                                                       str(rec["id"])),
    "revision_audit": lambda ctx, rec: materialize_revision_audit(
        ctx, int(rec["round"]), _chain_index(rec)),
    "revision_repair": lambda ctx, rec: materialize_revision_repair(
        ctx, int(rec["round"]), _chain_index(rec)),
    "repair_verify": lambda ctx, rec: materialize_repair_verify(
        ctx, int(rec["round"]), _chain_index(rec)),
    # The CONFORM stage is a registered run (rule 13's retry contract); without a
    # rebuilder `retry --run template_rewrite` raised "PIPELINE BUG".
    "template-rewrite": _rebuild_template_stage,
    "rewrite": lambda ctx, rec: materialize_rewrite(
        ctx, int(rec["round"]), _rewrite_arm_index(ctx, rec)),
    "guided_review": _rebuild_review,
    "cold_start_review": lambda ctx, rec: materialize_cold_start_review(ctx, int(rec["round"])),
    "audit": lambda ctx, rec: materialize_audit(ctx, int(rec["round"]),
                                                str(rec["id"])),
    "revise": lambda ctx, rec: materialize_revise(ctx, int(rec["round"]), _rec_vid(rec)),
    "integrate": lambda ctx, rec: materialize_integrate(ctx, int(rec["round"]), _vid_index(rec)),
    "judge": _rebuild_judge,
}


def rebuild_sandbox(ctx: Ctx, rec: dict) -> None:
    """Remove and re-materialize one sandbox (logs are stashed first).

    Refuses cleanly while an upstream run is not done: a Phase-2/3/4 sandbox is
    built FROM its upstream output, so materializing it early would either crash
    mid-way or (worse) rebuild it from content that is about to be replaced.
    `run` rebuilds each stage in dependency order; `retry` only rebuilds when the
    dependencies are already satisfied.
    """
    blocked = unmet_deps(ctx, rec)
    if blocked:
        raise DepsNotMet(f"cannot rebuild {rec['id']} yet: upstream run(s) not done: "
                         f"{', '.join(blocked)}")
    sb = ctx.sandbox_of(rec)
    if sb.exists():
        # The failed attempt's WHOLE sandbox is renamed to
        # `runs/<run>_try<N>_failed/` (it keeps the deliverables the postcheck
        # judged, its transcript and a record.json); the materializer below then
        # builds a fresh sandbox at the original path.
        try:
            move_failed_sandbox(ctx, rec)
        except (OSError, ValueError) as e:                      # noqa: BLE001
            # NEVER delete the attempt: the archive is the whole point, and the
            # tree the postcheck judged must survive. Without the rename the
            # retry cannot build a fresh sandbox at this path, so refuse and
            # leave the tree exactly as it is (nothing in a sandbox is removed).
            raise RuntimeError(
                f"cannot archive {rec['id']}'s failed sandbox: {e}; the sandbox {sb} was "
                f"left INTACT (nothing was deleted) -- repair the rename failure and "
                f"retry") from e
    kind = rec["kind"]
    handler = REBUILD_HANDLERS.get(kind)
    if handler is None:
        # A PIPELINE BUG, not a property of this run: the operator's only way
        # out is a fixed pipeline, so the message says exactly that (and names
        # the archive that holds the attempt, which is already safely renamed).
        raise RuntimeError(
            f"cannot rebuild unknown run kind {kind!r} (this build knows "
            f"{', '.join(sorted(REBUILD_HANDLERS))}) -- PIPELINE BUG: no materializer is "
            f"registered for that kind, so `retry --run {rec.get('id')}` cannot work either "
            f"until it is fixed; the attempt's sandbox is preserved under "
            f"runs/{rec.get('id')}_try<N>_failed/")
    handler(ctx, rec)
    # The sandbox this record's post-revise chain described is GONE (it was
    # renamed to the attempt archive and a fresh tree materialized). Keeping
    # the audit/repair records would make the next accepted revision look
    # audited and suppress the chain on bytes that were never audited.
    rec.pop("write_quality", None); rec.pop("blocked_author_work", None)
    rec.pop("write_audit_advisory", None)
    rec.pop("revision_audit", None)
    rec.pop("revision_repair", None)
    rec.pop("revision_chain", None)
    # The archived attempt's CLI session id names a conversation about the OLD
    # sandbox. A continuation that adopted it would resume a superseded
    # conversation inside the new tree; the no-session continuation budget must
    # not survive the sandbox replacement either. reset_run_record documents
    # both for exactly this reason.
    rec.pop("agent_session_id", None)
    _resume_attempts = rec.get("resume_attempts")
    if isinstance(_resume_attempts, dict):
        _resume_attempts.pop("__continue__", None)
    rec["postcheck"] = None
    rec["last_error"] = None
    rec.pop("stale_reason", None)  # a rebuilt run is no longer stale (F17)


def _rec_vid(rec: dict) -> str:
    """The round-local version a content-producing run creates.

    `produces` is written by the materializer; the run-id parse is the fallback
    for records written by hand (the test harnesses) or by an older tree.
    """
    vid = rec.get("produces")
    if vid:
        return str(vid)
    legacy = _vid_from_run_id(rec.get("id"))
    if legacy:
        return legacy
    raise RuntimeError(f"run {rec.get('id')!r} records no 'produces' version id and its id does "
                       f"not name one; it cannot be rebuilt (was the root created by an older "
                       f"pipeline?)")


def _vid_index(rec: dict) -> int:
    """The 1-based arm index encoded in a produced version id (i<k>/a<k>)."""
    vid = _rec_vid(rec)
    m = FRESH_VID_RE.match(vid)
    if not m or not (m.group(1) or m.group(2) or m.group(3)):
        raise RuntimeError(f"run {rec.get('id')!r} produces {vid!r}, which carries no arm index")
    return int(m.group(3) or m.group(2) or m.group(1))


def _rewrite_arm_index(ctx, rec: dict) -> int:
    """The 1-based PLAN position of a rewrite run's level-named version id."""
    vid = _rec_vid(rec)
    ids = round_rewrite_vids(ctx, int(rec.get("round") or 0))
    if vid not in ids:
        raise RuntimeError(f"run {rec.get('id')!r} produces {vid!r}, which is not a rewrite "
                           f"arm of round {rec.get('round')}")
    return ids.index(vid) + 1


def reset_run_record(rec: dict) -> None:
    """Clear per-attempt bookkeeping (`stage_attempts` is lifetime history, F16)."""
    rec.update({"status": "pending", "attempts": 0,
                "scoped_repairs": 0, "continuation_sessions": 0, "reverifications": 0,
                "last_error": None, "postcheck": None,
                "scores": None, "summary": None})
    rec.setdefault("stage_attempts", 0)
    for k in ("stale_reason", "corpus_digest", "content_fingerprint", "captions",
              "document_set", "placeholders", "critical_findings_input",
              "target_digest", "field_digests",
              # The post-revise chain's records describe the package the
              # previous attempt produced. Every caller of this reset replaces
              # that package (a rebuilt sandbox, a revalidation reset), so the
              # chain must run again on the new one -- inheriting these keys
              # made a retried revise run look audited when it was not.
              "write_quality", "blocked_author_work", "blocked_author_kind",
              "write_audit_advisory", "repair_regression",
              "author_work_advisory", "champion_audit_result",
              "champion_pre", "champion_pre_digest",
              "champion_post_champion", "champion_post_changed",
              "champion_post_run", "champion_post_digest", "champion_withheld",
              "pipeline_code_digest", "last_attempt_started", "last_duration",
              "finished",
              "revision_audit", "revision_repair", "revision_chain",
              # The CLI session id names the attempt whose transcript is in THIS
              # sandbox (see capture_agent_session_id) -- and every caller of this
              # reset replaces that sandbox: `rebuild_sandbox` moves the old one
              # to `runs/<id>_try<N>_failed/` and materializes a fresh tree, and
              # the revalidation reset archives it the same way. A continuation that
              # adopted the id would resume a superseded round's conversation
              # inside the NEW sandbox, which is exactly the "the agent runs on
              # content the round no longer contains" failure the reset exists to
              # stop. `resume_attempts` stays: its keys are session ids, so an
              # entry can never be charged to a session that is not running.
              # `repair_package` names the PREVIOUS attempt's post-repair
              # directory; a fresh sandbox has `revised/`, so keeping it made
              # every retried repair read a ledger that no longer exists.
              "agent_session_id", "repair_package"):
        rec.pop(k, None)
    # A no-session-id continuation is keyed `__continue__`; the reset replaces
    # the sandbox, so the old continuation budget must not survive `retry --run`.
    _ra = rec.get("resume_attempts")
    if isinstance(_ra, dict):
        _ra.pop("__continue__", None)


# ---------------------------------------------------------------------
# Input-freshness revalidation (in-round retries).
#
# materialize_a1() digest-checks the round base before reusing it, but the
# rewrite/guided-review/revise/integrate/judge materializers only ever CREATE an input
# when it is missing. `retry` invalidates COMPLETED rounds only, so after an
# upstream run of the current round is retried, a downstream sandbox keeps the
# superseded input bytes -- and the next materialization re-hashes those bytes
# into a fresh, self-consistent inputs_manifest, so no postcheck sees it either.
# An agent would then run on content the round no longer contains. These
# helpers re-derive each input area from the CURRENT upstream and reset the runs
# that drifted (together with their dependents).
# ---------------------------------------------------------------------

PRIOR_ROUND_FILES = ("findings.json", "findings.md", "findings_extra.json",
                     "findings_extra.md", "new_sweeps.md", "round2_summary.md")


def prior_round_file_sources(prior: Path) -> dict:
    """{flat prior_round/ name: actual source path} for one prior review dir.

    The ARCHIVED layout is flat, but `prior_review_dir()` falls back to the LIVE
    review sandbox, whose layout is `guided_review/<name>` with the discovery
    deliverables under `guided_review/round2/`. The carry-over used to look only
    at the top level, so `prior_round/findings_extra.json` -- the file the review
    prompt and its postcheck name -- was silently absent on the fallback path
    (F145). Resolve each of the six names against both layouts and hand the
    caller one flat name, exactly as the prompt states.
    """
    out = {}
    if prior is None:
        return out
    for name in PRIOR_ROUND_FILES:
        for cand in (prior / name,
                     prior / "round2" / name,
                     prior / GUIDED_REVIEW_DIR / name,
                     prior / GUIDED_REVIEW_DIR / "round2" / name):
            if cand.is_file() and not cand.is_symlink():
                out[name] = cand
                break
    return out


def _synthesized_review_problems(ctx: Ctx, r: int, sb: Path) -> list:
    """Drift of a `--no-guided-review` sandbox's SYNTHESIZED frozen view.

    There is no upstream review directory to hash, so compare the discovery
    file the sandbox carries with what the current cold-start run would
    synthesize: a probe retry that changes its findings must reset the auditor
    and every reviser, exactly like a review retry (F01).
    """
    rel = f"{GUIDED_REVIEW_DIR}/round2/findings_extra.json"
    # synthesize_frozen_review() writes this with write_json_atomic, so the
    # matching read must revive its sentinel strings (see read_json's docstring).
    doc = read_json(sb / rel, revive=True, lenient=True)
    actual = doc.get("findings") if isinstance(doc, dict) else None
    want = list(cold_start_findings_rows(ctx, r) or [])
    if actual != want:
        return [f"{GUIDED_REVIEW_DIR}/round2/findings_extra.json no longer matches the "
                f"current cold-start review (the probe findings changed)"]
    return []


def _review_copy_mismatch(ctx: Ctx, r: int, sb: Path, upstream_dir: Path):
    """None when the sandbox's frozen review copy is what this round must hold.

    The audit and revision sandboxes receive the review WITH the probe findings
    merged into `round2/findings_extra.json` (`merge_cold_start_into_review_copy`),
    so comparing the whole area against the raw upstream review marked every
    such sandbox stale as soon as the probe filed anything -- each new
    invocation reset the audit and blocked the revisers. Compare the area
    file-by-file and allow EXACTLY that one file to differ, provided it equals
    the merge this build computes from the CURRENT probe run: a probe retry that
    changes the list still drifts (and resets the downstream sandboxes, which is
    the point), and a probe run that is not done means the copy is out of date.
    """
    prec = ctx.run(rid_cold_start_review(r))
    if cold_start_review_of(ctx) != "off" and prec is not None \
            and str(prec.get("status") or "") != "done":
        return (f"the probe run {rid_cold_start_review(r)} is not done: the findings this round's auditor "
                f"and revisers consume will change")
    cur = hash_manifest(sb / GUIDED_REVIEW_DIR).get("files") or {}
    want = hash_manifest(upstream_dir).get("files") or {}
    rel = "round2/findings_extra.json"
    differing = sorted({k for k in set(cur) | set(want) if cur.get(k) != want.get(k)})
    if not differing:
        # Byte-identical to the upstream review: nothing to explain.
        return None
    others = [k for k in differing if k != rel]
    if others:
        return (f"{GUIDED_REVIEW_DIR}/ no longer matches its current upstream source "
                f"({', '.join(others[:3])})")
    expected, _rows, _remap = cold_start_merged_review_doc(ctx, r, cold_start_review_upstream_doc(ctx, r))
    # PIPELINE-written merged view (merge_cold_start_into_review_copy /
    # synthesize_frozen_review use write_json_atomic): read it back the same way.
    actual = read_json(sb / GUIDED_REVIEW_DIR / rel, revive=True, lenient=True)
    if expected is None or actual != expected:
        return (f"{GUIDED_REVIEW_DIR}/{rel} no longer matches the frozen list this round's auditor "
                f"and revisers must consume (the probe findings changed)")
    return None


def _journal_staged_freshness_problems(ctx: Ctx, r: int, sb: Path) -> list:
    """Drift of a sandbox's `feedback/` and `concerns/` copies.

    Those areas are read-only evidence copied from the feedback/concerns run.
    A feedback retry re-stages them from the canonical source, but a downstream
    sandbox keeps the copy it was born with and its own recorded manifest still
    matches that stale copy -- so nothing marked it stale. Compare the areas
    against the CURRENT ledger run, exactly like the guided_review/base checks above.
    """
    try:
        src_sb = _journal_concern_source(ctx, r)
    except RuntimeError:
        return ["the journal feedback/concerns run is not done"]
    probs = []
    for area in ("feedback", "concerns"):
        src = src_sb / area
        if not src.is_dir():
            continue
        dst = sb / area
        if not dst.is_dir():
            probs.append(f"{area}/ is missing (the feedback/concerns run carries it)")
        elif not manifests_equal(hash_manifest(dst, follow_dir_links=True),
                                  hash_manifest(src, follow_dir_links=True)):
            probs.append(f"{area}/ no longer matches the current feedback/concerns ledger")
    return probs


def _discovery_seed_problems(ctx: Ctx, r: int, rec: dict, sb: Path) -> list:
    """Drift of an integration sandbox's frozen discovery seed (F138).

    materialize_integrate() records `frozen_discovery/` in inputs_manifest and
    the integrator's ledger must reconcile every X-* id in it. Rebuild the seed
    the CURRENT producers would write (in a throwaway directory) and compare it
    with the sandbox copy, so a retried review/cold-start/audit cannot leave a
    done integrator reconciling a superseded id set.
    """
    seed_sb = sb / DISCOVERY_SEED_DIR
    recorded = (rec.get("inputs_manifest") or {}).get(DISCOVERY_SEED_DIR)
    tmp = Path(tempfile.mkdtemp(prefix="pr-discovery-seed-check-"))
    try:
        want = seed_discovery_findings(ctx, r, tmp)
        if want.get("dir") is None:
            if recorded is not None or seed_sb.exists():
                return [f"{DISCOVERY_SEED_DIR}/ no longer has an X-* row to reconcile "
                        f"(the round's discovery list changed)"]
            return []
        expected = hash_manifest(tmp / DISCOVERY_SEED_DIR)
        if not seed_sb.is_dir():
            return [f"{DISCOVERY_SEED_DIR}/ is missing (the round's discovery list grew)"]
        if not manifests_equal(hash_manifest(seed_sb), expected):
            return [f"{DISCOVERY_SEED_DIR}/ no longer matches the round's discovery list"]
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _input_freshness_problems(ctx: Ctx, rec: dict) -> list:
    """Input-area drift for ONE run, measured against its CURRENT upstream."""
    kind, r = rec["kind"], int(rec["round"])
    sb = ctx.sandbox_of(rec)
    src_ok = bool(ctx.source_manifest)

    def mismatch(area: str, expected: dict):
        p = area_dir(sb, area)
        if not p.is_dir():
            return f"{area}/ is missing (upstream content changed)"
        # follow_dir_links: a sandbox's evidence areas are symlinks to the
        # root's canonical copy (see ensure_pristine_input).
        if not manifests_equal(hash_manifest(p, follow_dir_links=True), expected):
            return f"{area}/ no longer matches its current upstream source"
        return None

    a1 = ctx.run(rid_a1(r))
    probs = []
    # A session that carries the staged feedback/ledger must see the CURRENT
    # letter, not the copy frozen before a feedback retry.
    if (journal_has_feedback(ctx) and kind not in ("feedback", "concerns")
            and ((sb / "feedback").is_dir() or (sb / "concerns").is_dir())):
        probs.extend(_journal_staged_freshness_problems(ctx, r, sb))
    if kind == "rewrite":
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
    elif kind == "guided_review":
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
        prior = prior_review_dir(ctx, r)
        if prior is not None and (sb / "prior_round").is_dir():
            # An unreadable previous-round source has no digest to compare; the
            # materializer omitted it with a recorded gap, so comparing the
            # readable subset is the honest check (F058).
            expected = {}
            for name, src in prior_round_file_sources(prior).items():
                try:
                    expected[name] = sha256_file(src)
                except OSError:
                    continue
            if expected and hash_manifest(sb / "prior_round").get("files") != expected:
                probs.append("prior_round/ no longer matches the archived prior review")
        # The SAME predicate the materializer copies with (one source of truth).
        prior_audit_obs = prior_audit_observations(ctx, r - 1) if r > 1 else None
        prior_audit_copy = sb / "prior_audit" / "UNRESOLVED.md"
        if prior_audit_obs is not None:
            _src_readable = True
            try:
                with open(prior_audit_obs, "rb") as _fh:
                    _fh.read(1)
            except OSError:
                _src_readable = False
            if not _src_readable:
                # The materializer stages an explicit UNREADABLE gap row
                # instead of the verbatim copy; accept that shape, or every
                # invocation resets the completed review (F056).
                _staged = sb / "prior_audit" / "OBSERVATIONS.md"
                _staged_text = read_text_bounded(_staged) if _staged.is_file() else None
                if _staged_text is None or "UNREADABLE prior-audit" not in _staged_text:
                    probs.append("prior_audit/OBSERVATIONS.md does not record the "
                                 "unreadable prior audit")
            elif (not prior_audit_copy.is_file()
                    or sha256_file(prior_audit_copy) != sha256_file(prior_audit_obs)):
                probs.append("prior_audit/UNRESOLVED.md no longer matches the prior audit")
        elif (sb / "prior_audit").is_dir():
            probs.append("prior_audit/ is present but the prior audit no longer has observations")
        # Split review B reads the corpus COLD (A's output is never in B's
        # sandbox), but B's code-side merge freezes A's findings. A retry of A
        # after B was built would leave that merge stale; the digest recorded at
        # materialization detects it without handing B any of A's content.
        want_a = rec.get("review_a_findings")
        if review_split_of(ctx) != "off" and rec.get("id") == rid_guided_review_b(r) and want_a:
            a_rec = ctx.run(rid_guided_review(r))
            a_path = (ctx.sandbox_of(a_rec) / GUIDED_REVIEW_DIR / "findings.json"
                      if a_rec is not None else None)
            if a_path is None or not a_path.is_file():
                probs.append("session A's guided_review/findings.json is missing (B's merge "
                             "cannot be re-derived)")
            elif sha256_file(a_path) != want_a:
                probs.append("session A's findings changed after B was built (B's merge is "
                             "stale): rebuild B")
    elif kind == "revise":
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
        # A scoped (major/minor) revision consumes the CONCERNS run's finding
        # list, not a general review: pointing this check at the review run
        # would mark every scoped revision stale on every re-run.
        # With --review-split the revise sandbox holds SESSION B's frozen review
        # (materialize_revise copies rid_guided_review_b), so hashing session A's dir
        # made every revise arm look stale on every re-entry.
        rev_rid = (rid_concerns(r) if journal_is_scoped(ctx)
                   else review_producer_rid(ctx, r))
        rev_rec = ctx.run(rev_rid)
        if rev_rec is None or rev_rec.get("status") != "done":
            probs.append("upstream guided_review/concerns run is not done")
        else:
            # BOTH revise paths receive the probe merge (materialize_revise
            # calls merge_cold_start_into_review_copy): a scoped revise on the
            # concerns review, a general revise on the review. Compare against
            # the merged copy in either case -- the old scoped-only branch left
            # the general path with no review check at all after F004.
            # `--no-guided-review`: the sandbox's guided_review/ is the
            # SYNTHESIZED view (`synthesize_frozen_review`), not a copy of the
            # producer's directory, so comparing the trees would mark every
            # revise sandbox stale on re-entry (F01).
            if frozen_review_is_synthesized(ctx):
                probs.extend(_synthesized_review_problems(ctx, r, sb))
            else:
                probs.append(_review_copy_mismatch(ctx, r, sb,
                                                   ctx.sandbox_of(rev_rec) / GUIDED_REVIEW_DIR))
        # materialize_revise records the AUDITOR'S audit/ copy as an input. A
        # retried auditor rebuilds that directory, so a done reviser must be
        # revalidated against the CURRENT dispositions -- otherwise it keeps
        # implementing the superseded drops/adds while the round records the new
        # audit (F137).
        if (rec.get("inputs_manifest") or {}).get("audit") is not None:
            # A pre-rename root has only `r<r>_audit`; looking up the canonical
            # id alone marked every legacy reviser stale on every re-entry.
            aud_rec = review_audit_run(ctx, r)
            if not aud_rec or aud_rec.get("status") != "done":
                probs.append("upstream audit run is not done")
            else:
                probs.append(mismatch("audit",
                                      hash_manifest(ctx.sandbox_of(aud_rec) / "audit")))
    elif kind == "cold_start_review":
        # The probe reads the round base and the pristine original, like every
        # other round-family session; its own provenance record is written by
        # the postcheck, so only the INPUT areas are drift-checked here.
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
    elif kind in ("feedback", "concerns"):
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
    elif kind == "response":
        tgt_rel = str(rec.get("target_dir") or "").strip()
        if tgt_rel:
            # A recorded path is DATA: an absolute value would discard the root
            # and `../` would escape it, so the revalidation hashed outside
            # content (F064).
            tgt = contained_under(ctx.root, tgt_rel)
            if tgt.is_dir() and (sb / "target").is_dir():
                # The sandbox target/ is copied with exclude_top=("work",) and
                # skip_aux=True; comparing it with the FULL source manifest made
                # the mismatch permanent, so every re-entry reset a completed
                # response run.
                want = hash_manifest(tgt, exclude_top=("work",))
                files = {rel: dig for rel, dig in (want.get("files") or {}).items()
                         if not _is_aux_doc(Path(rel).name)}
                probs.append(mismatch("target", {"files": files, "count": len(files)}))
        src_rec = ctx.run(rid_concerns(r) if journal_is_scoped(ctx) else rid_feedback(r))
        if src_rec is not None and src_rec.get("status") == "done" \
                and (sb / "concerns").is_dir():
            probs.append(mismatch("concerns",
                                  hash_manifest(ctx.sandbox_of(src_rec) / "concerns")))
    elif kind in ("concern_audit", "concern_repair", "response_draft",
                  "response_audit", "response_repair"):
        # These journal-derived runs consume copies of an upstream sandbox and
        # were absent from the freshness DAG, so a retried concerns/feedback/
        # response session left them `done` with superseded inputs (F14). Compare
        # every staged area against the run that produces it NOW.
        def _same_area(area: str, producer_sb: Path, follow: bool = False) -> None:
            dst = sb / area
            if not dst.is_dir():
                return
            if not producer_sb.is_dir():
                probs.append(f"{area}/ upstream run is missing (the input changed)")
                return
            if not manifests_equal(
                    hash_manifest(dst, follow_dir_links=follow),
                    hash_manifest(producer_sb, follow_dir_links=follow)):
                probs.append(f"{area}/ no longer matches its current upstream source")

        if kind in ("concern_audit", "concern_repair", "response_draft"):
            try:
                con_sb = _journal_concern_source(ctx, r)
            except RuntimeError:
                probs.append("the journal feedback/concerns ledger run is not done")
                con_sb = None
            if con_sb is not None:
                # A concern REPAIR edits `concerns/` (it is its output), so its
                # copy cannot be compared with the upstream ledger; its recorded
                # `concern_repair_source` is the materialization-time input instead.
                if kind != "concern_repair":
                    _same_area("concerns", con_sb / "concerns")
                if (sb / "feedback").is_dir():
                    _same_area("feedback", con_sb / "feedback", follow=True)
                if kind in ("concern_audit", "concern_repair"):
                    _same_area("guided_review", con_sb / GUIDED_REVIEW_DIR)
                if kind == "concern_repair":
                    # A damaged/legacy record can carry a list/string here; the
                    # old `or {}` kept it and `.get` raised out of revalidation
                    # instead of naming the malformed record (F08).
                    _src = rec.get("concern_repair_source")
                    if not isinstance(_src, dict):
                        if _src:
                            probs.append("concern_repair_source is malformed (not an "
                                         "object); the repair's input snapshot cannot be "
                                         "re-checked")
                        _src = {}
                    for _area, _want in (("concerns", _src.get("concerns")),
                                         ("guided_review", _src.get("guided_review"))):
                        if not _want:
                            continue
                        _now = hash_manifest(con_sb / ("guided_review"
                                                       if _area == "guided_review"
                                                       else _area))
                        if not manifests_equal(_now, _want):
                            probs.append(f"the concern ledger's {_area}/ changed after "
                                         f"this repair was built")
        if kind in ("concern_repair", "response_audit", "response_repair"):
            aud_rid = (rid_concern_audit(r) if kind == "concern_repair"
                       else rid_response_audit(r))
            aud_rec = ctx.run(aud_rid)
            if aud_rec is None or aud_rec.get("status") != "done":
                probs.append(f"the upstream audit run {aud_rid} is not done")
            else:
                _same_area(("concern_audit" if kind == "concern_repair"
                            else "response_audit"),
                           ctx.sandbox_of(aud_rec), follow=True)
        if kind in ("response_audit", "response_repair"):
            resp_rec = ctx.run(rid_response(r))
            if resp_rec is None or resp_rec.get("status") != "done":
                probs.append("the upstream response run is not done")
            else:
                resp_sb = ctx.sandbox_of(resp_rec)
                if kind == "response_audit":
                    for area in ("target", "previous_package", "feedback", "response",
                                 "concerns"):
                        if (sb / area).is_dir():
                            _same_area(area, resp_sb / area, follow=True)
                else:
                    # response/ is the repair's EDITED output; response_prerepair
                    # is its frozen copy of the upstream response and detects a
                    # re-authored letter.
                    for area in ("target", "previous_package", "feedback",
                                 "response_plan", "concerns"):
                        if (sb / area).is_dir():
                            _same_area(area, resp_sb / area, follow=True)
                    if (sb / "response_prerepair").is_dir():
                        _same_area("response_prerepair", resp_sb / "response",
                                   follow=True)
        if kind in ("concern_audit", "concern_repair", "response_draft"):
            _im = rec.get("inputs_manifest")
            if _im is None:
                _im = {}
            elif not isinstance(_im, dict):
                # Same malformed-record class as concern_repair_source: a
                # non-empty list/string survived `or {}` and `.get` raised
                # (F08). Treat it as absent and name the damage.
                probs.append("inputs_manifest is malformed (not an object); the run's "
                             "staged-input claims cannot be re-checked")
                _im = {}
            # Compare only the areas this run's producer actually staged. A
            # hand-built/legacy record with no inputs_manifest never claimed the
            # area, so a missing sandbox copy is not drift; treating it as
            # drift reset a healthy response_draft and its dependent letter
            # (R6 regression). The real materializers record both keys.
            if (a1 is not None and a1.get("status") == "done"
                    and _im.get("base") is not None):
                probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
            if src_ok and _im.get(pristine_dirname(sb)) is not None:
                probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
    elif is_review_audit_kind(kind):
        # The auditor consumes the round's base AND the frozen review, and its
        # whole product is a disposition OF that review. If the review (or the
        # base) is retried while an audit sandbox already exists, the sandbox
        # would be judged against -- and re-hash -- a review the revisers will
        # never see; both areas are re-derived here like the revise arm's.
        if a1 is not None and a1.get("status") == "done":
            probs.append(mismatch("base", hash_manifest(ctx.sandbox_of(a1) / "base")))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
        merge_rid = (rid_concerns(r) if journal_is_scoped(ctx)
                     else review_producer_rid(ctx, r))
        rv = ctx.run(merge_rid)
        if rv is None or rv.get("status") != "done":
            probs.append("upstream review run is not done")
        elif frozen_review_is_synthesized(ctx):
            probs.extend(_synthesized_review_problems(ctx, r, sb))
        else:
            probs.append(_review_copy_mismatch(ctx, r, sb,
                                               ctx.sandbox_of(rv) / GUIDED_REVIEW_DIR))
    elif kind == "integrate":
        self_id = rec.get("self_id")
        others = list(rec.get("other_ids") or [])
        if not self_id or not others:
            probs.append(f"{rec['id']} does not record the pool it integrates "
                         f"(self_id/other_ids); it cannot be revalidated")
            return [p for p in probs if p]
        probs.append(mismatch("self", corpus_manifest(ctx, r, self_id)))
        if src_ok:
            probs.append(mismatch(pristine_dirname(sb), ctx.source_manifest))
        others_dir = sb / "others"
        if not others_dir.is_dir():
            probs.append("others/ is missing (upstream content changed)")
        else:
            expected = {}
            for vid in others:
                for rel, dig in (corpus_manifest(ctx, r, vid).get("files") or {}).items():
                    expected[f"{vid}/{rel}"] = dig
            if hash_manifest(others_dir).get("files") != expected:
                probs.append("others/ no longer matches the current pool corpora")
        probs.extend(_discovery_seed_problems(ctx, r, rec, sb))
    elif kind in ("judge", "post_repair_judge"):
        if rec.get("judge_index") is None:
            # Ctx.load now REQUIRES judge_index (F28); this defensive branch
            # only serves records handed directly to freshness checking, where
            # the seed and view freshness check cannot be reconstructed.
            probs.append(f"{rec.get('id', 'judge')} does not record judge_index, so its "
                         f"judge-view freshness cannot be revalidated")
            return [p for p in probs if p]
        # A judge view is ANONYMIZED (build_judge_view), so it cannot be
        # compared by path: the invariant is the CONTENT multiset of each view
        # AFTER the view transform (rewritten references, sanitized metadata).
        # A tampered view still differs here (and the path-keyed
        # inputs_manifest snapshot catches any later edit as well).
        _judge_tok = str(rec.get("judge_target_token") or "")
        if _judge_tok:
            _seed = (f"{judge_salt_of(ctx)}|{_judge_tok}|"
                     f"{int(rec.get('judge_index'))}")
        elif str(rec.get("kind") or "") == "post_repair_judge":
            _judge_tok = judge_token_for(
                ctx, r, f"post_repair|{rec.get('target_id')}")
            _seed = (f"{judge_salt_of(ctx)}|{_judge_tok}|"
                     f"{int(rec.get('judge_index'))}")
        else:
            _seed = judge_view_seed_for(ctx, r, rec.get("target_id"),
                                        rec.get("judge_index"))

        def view_mismatch(area: str, vid: str):
            p = sb / area
            if not p.is_dir():
                return f"{area}/ is missing (upstream content changed)"
            suffix = area.split("/", 1)[1] if area.startswith("field/") else area
            if judge_view_digest(p) != expected_view_digest(ctx, r, vid, f"{_seed}|{suffix}"):
                return f"{area}/ no longer carries the current corpus of '{vid}'"
            return None

        tid = rec.get("target_id")
        if tid:
            probs.append(view_mismatch("target", tid))
        labels = rec.get("label_map") or {}
        for label, vid in sorted(labels.items()):
            probs.append(view_mismatch(f"field/{label}", vid))
    return [p for p in probs if p]


def revalidate_round_inputs(ctx: Ctx, r: int) -> list:
    """Reset this round's runs whose frozen inputs drifted from their upstream.

    Called by `run` before a round is staged. A reset run is marked stale so the
    staging loop rebuilds it in dependency order; the reset also invalidates its
    DEPENDENTS structurally, because their inputs are derived from it. Failed
    runs are left to the retry policy.
    """
    m, n = round_counts(ctx, r)
    pool = round_pool_ids_for(ctx, r)
    rewrite_ids = [rid_for_fresh(r, v) for v in pool if arm_of_vid(v) == "rewrite"]
    revise_ids = [rid_for_fresh(r, v) for v in pool if arm_of_vid(v) == "revise"]
    integrate_ids = [rid_for_fresh(r, v) for v in round_integrated_run_ids(ctx, r, m, n)]
    jmode = journal_mode_of(ctx)
    j_feedback = rid_feedback(r) if journal_has_feedback(ctx) and not journal_is_scoped(ctx) \
        else None
    j_concerns = rid_concerns(r) if journal_is_scoped(ctx) else None
    j_response = rid_response(r) if ctx.run(rid_response(r)) is not None else None
    # The journal-derived runs (F14): they consume the concerns/feedback/
    # response runs and each other, so they belong in BOTH the revalidation
    # order and the dependent DAG. Without them a retried concerns/feedback/
    # response run left its audit/repair/draft `done` on superseded inputs.
    j_concern_audit = (rid_concern_audit(r)
                       if ctx.run(rid_concern_audit(r)) is not None else None)
    j_concern_repair = (rid_concern_repair(r)
                        if ctx.run(rid_concern_repair(r)) is not None else None)
    j_response_draft = (rid_response_draft(r)
                        if ctx.run(rid_response_draft(r)) is not None else None)
    j_response_audit = (rid_response_audit(r)
                        if ctx.run(rid_response_audit(r)) is not None else None)
    j_response_repair = (rid_response_repair(r)
                         if ctx.run(rid_response_repair(r)) is not None else None)
    journal_tail = ([j_feedback] if j_feedback else []) \
        + ([j_concerns] if j_concerns else []) \
        + ([j_concern_audit] if j_concern_audit else []) \
        + ([j_concern_repair] if j_concern_repair else []) \
        + ([j_response_draft] if j_response_draft else []) \
        + ([j_response] if j_response else []) \
        + ([j_response_audit] if j_response_audit else []) \
        + ([j_response_repair] if j_response_repair else [])
    # review -> AUDIT -> revise: the auditor freezes a COPY of the review and
    # every reviser consumes the auditor's disposition, so a reset upstream must
    # reach the audit sandbox too (it is not an arm of the pool, so nothing else
    # in this function would ever look at it).
    audit_ids = ([review_audit_run(ctx, r).get("id")]
                 if review_audit_run(ctx, r) else [])
    cold_start_ids = ([rid_cold_start_review(r)]
                       if ctx.run(rid_cold_start_review(r)) is not None else [])
    # The linear chain's three runs per revise arm are ordinary runs with their
    # own sandboxes; a stale arm must reset them too, or a rebuilt a{k} keeps a
    # repaired candidate derived from superseded bytes.
    chain_ids = []
    for _j in range(1, n + 1):
        for _crid in (rid_revision_audit(r, _j), rid_revision_repair(r, _j),
                      rid_repair_verify(r, _j)):
            if ctx.run(_crid) is not None:
                chain_ids.append(_crid)
    order = ((rewrite_ids + ([rid_guided_review(r)] if n else []) + cold_start_ids + audit_ids
              + revise_ids + chain_ids + integrate_ids) + journal_tail)
    if n and review_split_of(ctx) != "off":
        # INSERT session B; keep the journal stages in the order. The previous
        # assignment REPLACED the whole list, so a `--review-split` run in a
        # journal mode never revalidated a stale feedback/concerns/response
        # sandbox: the drift survived and the response letter stayed "done".
        order = (rewrite_ids + [rid_guided_review(r), rid_guided_review_b(r)] + cold_start_ids + audit_ids
                 + revise_ids + chain_ids + integrate_ids + journal_tail)
    judge_ids = [rec["id"] for rec in ctx.runs(kind="judge", round_no=r)]
    # Any arm's content change invalidates every judge session of the round (the
    # panel scores the whole field), and every pool member feeds every
    # integration run that takes it as a donor.
    dependents = {rid_a1(r): rewrite_ids + ([rid_guided_review(r)] if n else []) + cold_start_ids,
                  rid_guided_review(r): list(audit_ids) + list(revise_ids)
                  + list(integrate_ids)}
    for _pid in cold_start_ids:
        # The auditor and every reviser consume the merged review copy, so a
        # reset probe must reach them (their frozen list is derived from it).
        # The integration runs consume the same X-* rows through their
        # `frozen_discovery/` seed (F138).
        dependents[_pid] = list(audit_ids) + list(revise_ids) + list(integrate_ids)
    for _aid in audit_ids:
        # The revisers' sandboxes carry the auditor's `audit/` copy, and an
        # auditor DROP changes the integration seed's `dropped` rows.
        dependents[_aid] = list(revise_ids) + list(integrate_ids)
    # The post-revise chain is a dependency chain: a reset revise arm resets its
    # audit, the audit resets the repair, and the repair resets the verification.
    # A verified repaired candidate is itself a donor to every integration run
    # and a field member of the judge panel, so a reset verification reaches
    # those too.
    for _j in range(1, n + 1):
        _arec = ctx.run(rid_revision_audit(r, _j))
        _rrec = ctx.run(rid_revision_repair(r, _j))
        _vrec = ctx.run(rid_repair_verify(r, _j))
        if _arec is None and _rrec is None and _vrec is None:
            continue
        _rev_rid = rid_for_fresh(r, revise_vid(_j))
        if _arec is not None:
            dependents.setdefault(_rev_rid, []).append(rid_revision_audit(r, _j))
        if _rrec is not None:
            dependents.setdefault(rid_revision_audit(r, _j), []).append(
                rid_revision_repair(r, _j))
        if _vrec is not None:
            dependents.setdefault(rid_revision_repair(r, _j), []).append(
                rid_repair_verify(r, _j))
            dependents[rid_repair_verify(r, _j)] = (
                list(integrate_ids) + list(judge_ids))
    if j_feedback:
        dependents.setdefault(rid_a1(r), []).append(j_feedback)
        dependents[j_feedback] = (list(rewrite_ids) + ([rid_guided_review(r)] if n else []))
    if j_concerns:
        dependents.setdefault(rid_a1(r), []).append(j_concerns)
        dependents[j_concerns] = list(revise_ids)
        for rid in revise_ids:
            dependents.setdefault(rid, [])
            if j_response:
                dependents[rid].append(j_response)
    # The journal-derived runs are a dependency chain of their own (F14):
    # concerns -> concern_audit -> concern_repair -> revise; concerns/feedback
    # -> response_draft -> response -> response_audit -> response_repair.
    if j_concern_audit:
        dependents.setdefault(j_concerns, []).append(j_concern_audit)
    if j_concern_repair:
        if j_concern_audit:
            dependents.setdefault(j_concern_audit, []).append(j_concern_repair)
        else:
            dependents.setdefault(j_concerns, []).append(j_concern_repair)
        dependents.setdefault(j_concern_repair, []).extend(revise_ids)
    if j_response_draft:
        for _src in (j_concerns, j_feedback):
            if _src:
                dependents.setdefault(_src, []).append(j_response_draft)
        if j_response:
            dependents.setdefault(j_response_draft, []).append(j_response)
    if j_response_audit:
        dependents.setdefault(j_response, []).append(j_response_audit)
    if j_response_repair:
        dependents.setdefault(j_response_audit, []).append(j_response_repair)
    if j_response and jmode in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_RESUBMIT):
        # The post-round response describes the final package: any pool member
        # changing invalidates it.
        for vid in pool:
            if vid != A1_ID:
                dependents.setdefault(rid_for_fresh(r, vid), []).append(j_response)
        for iid in integrate_ids:
            dependents.setdefault(iid, []).append(j_response)
        if j_feedback:
            dependents.setdefault(j_feedback, []).append(j_response)
    if n and review_split_of(ctx) != "off":
        # B's frozen input is A's guided_review/ output, so resetting A resets B too.
        dependents[rid_guided_review(r)] = [rid_guided_review_b(r)] + dependents[rid_guided_review(r)]
        dependents[rid_guided_review_b(r)] = (list(audit_ids) + list(revise_ids)
                                              + list(integrate_ids))
    for k_idx, vid in enumerate(pool):
        if vid == A1_ID:
            continue
        rid = rid_for_fresh(r, vid)
        # EVERY integration run consumes this member: the one whose self/ IS this
        # member, and every run that takes it as a donor. The old `src != vid`
        # filter omitted the self consumer, so a rebuilt pool member left its own
        # integration base on the superseded corpus (F139).
        consumers = [rid_for_fresh(r, integrate_vid(j + 1)) for j in range(len(pool))]
        # APPEND, never overwrite: the resubmit-mode branch above already
        # declared the response letter a dependent of every pool member (it
        # describes the final package), and a plain assignment would discard it
        # so a retried arm left a stale letter behind.
        dependents[rid] = dependents.get(rid, []) + consumers + judge_ids
    for iid in integrate_ids:
        # APPEND, never overwrite: the resubmit/transfer branch above already
        # declared the response letter a dependent of every integration run
        # (the letter describes the package the integrators produced), and a
        # plain assignment discarded that edge, so a retried integration run
        # left a stale response letter behind. Same bug the pool-member loop
        # below documents.
        dependents[iid] = dependents.get(iid, []) + list(judge_ids)
    reset_ids = []

    def reset(rid: str, why: str) -> None:
        if rid in reset_ids:
            return
        rec = ctx.run(rid)
        if rec is None or rec.get("kind") == "a1":
            return
        reset_ids.append(rid)
        sb = ctx.sandbox_of(rec)
        if sb.is_dir():
            stash_logs(sb, ctx.runs_dir / LOGS_DIRNAME, rid, attempt=attempt_number(rec))
            try:
                # A sandbox is NEVER deleted: an invalidated attempt is kept
                # under the same `_tryN_failed/` archive a failed one gets, so
                # its deliverables and transcript stay on disk.
                move_failed_sandbox(ctx, rec)
            except (OSError, ValueError) as e:                  # noqa: BLE001
                # An unarchived stale tree must not be re-materialized over: the
                # materializers are idempotent, so the next attempt would build
                # ON TOP of bytes the round no longer contains -- the exact
                # failure this reset exists to prevent. Refuse, like
                # `rebuild_sandbox`, and leave the tree intact.
                raise RuntimeError(
                    f"cannot archive {rid}'s stale sandbox: {e}; it was left INTACT "
                    f"(nothing was deleted) -- repair the archive failure and retry") from e
        reset_run_record(rec)
        rec["status"] = "stale"
        rec["stale_reason"] = why
        rec["last_error"] = f"stale: {why}"
        ctx.log("revalidate-reset", rid, why[:200])
        print(f"[run] r{r} revalidate: {rid} reset ({why})")
        for dep in dependents.get(rid, []):
            reset(dep, f"upstream {rid} was reset")

    for rid in order + judge_ids:
        rec = ctx.run(rid)
        if rec is None or rid in reset_ids:
            continue
        if rec.get("status") not in ("done", "pending"):
            continue                    # failed/stale runs are rebuilt by the staging loop
        if not ctx.sandbox_of(rec).is_dir():
            continue                    # nothing on disk to go stale
        probs = _input_freshness_problems(ctx, rec)
        if probs:
            reset(rid, "; ".join(probs)[:300])
    if reset_ids:
        ctx.save_state()
    return reset_ids

# ---------------------------------------------------------------------
# SHARED STATISTICS-CELL + READINESS HELPERS (2026-11-30)
#
# These live here, not in p12, because p12 is at the 10,000-line cap the
# source-layout suite enforces; they are plain functions used by the PKG-12
# scan and the readiness verdict in p12.
# ---------------------------------------------------------------------
def scientific_cell_value(text: str):
    """The number a statistics cell states, including a `\\times10^{-n}` tail.

    `$2.00\\times10^{-4}$` is 2e-4 and `<2.2\\times10^{-16}` is 2.2e-16, not the
    mantissas 2.0 and 2.2. Reading only the mantissa turned a consistent p/CI
    row into a PKG-12 conflict (17 false rows on the 2026-11-30 run). A plain
    `2.2e-16` is already one token for `NUMBER_CELL_RE`. A bare `10^{-4}` (no
    `\\times`) and a typographic minus in the exponent are the same number; both
    used to fall back to the mantissa (10.0 / 2.2). A leading math `$` is
    stripped so the documented spelling reaches the number (F133).
    """
    s = str(text or "").strip()
    if s.startswith("$"):
        s = s[1:].lstrip()
    m = re.match(NUMBER_CELL_RE, s)
    if not m:
        return None
    try:
        value = float(m.group(0))
    except ValueError:
        return None
    tail = m.group(0)
    exponent = None
    bare_base = False
    exp = re.match(r"\s*(?:\\times|×)\s*10\s*\^?\s*\{?\s*([+-]?\d+)\s*\}?",
                   _normalize_math_minus(s[m.end():]))
    try:
        if exp:
            exponent = int(exp.group(1))
        elif tail.strip() == "10":
            # `10^{-4}`: the exponent attaches to the base without `\times`, so
            # the cell is 10**-4, not 10*10**-4 (F010).
            bare = re.match(r"\s*\^\s*\{?\s*([+-]?\d+)\s*\}?",
                            _normalize_math_minus(s[m.end():]))
            if bare:
                exponent = int(bare.group(1))
                bare_base = True
        if exponent is not None:
            value = (10.0 ** exponent) if bare_base else value * (10.0 ** exponent)
    except (OverflowError, ValueError):
        # A hostile/typo'd exponent must fail the ROW, not the whole scan. The
        # `int()` conversion itself is inside this guard: Python 3.11+ refuses
        # an integer STRING over 4300 digits with ValueError, and the old
        # conversion sat outside the try so one cell aborted every scan (F07).
        return None
    return value


def _normalize_math_minus(text: str) -> str:
    """Map the Unicode minus/dash variants in an exponent to ASCII `-`."""
    return str(text).replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")


def p_cell_upper_bound(text: str):
    """The bound of an upper-tail p cell (`< 0.05`, `<= 2e-4`, `≤ 1e-3`), or None.

    The FULL token is read, including the `\\times10^{-n}` tail, so `p < 0.10`
    stays 0.10 while `p < 5e-4` is 0.0005.
    """
    m = re.search(r"(?:<=|≤|<|\\le(?:q)?)\s*\$?\s*"
                  r"((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
                  r"(?:\s*(?:\\times|×)\s*10\s*)?"
                  r"(?:\s*\^\s*\{?\s*[+-]?\d+\s*\}?)?)",
                  _normalize_math_minus(str(text or "")))
    return scientific_cell_value(m.group(1)) if m else None


# The package self-consistency scans that ASSESS the file they name. Only
# these may be downgraded when the file is evidence-only: a row from another
# family (REV-2, say) merely POINTS at a finding's location, and the fact that
# the finding is about a `raw-data/` row does not make the row itself an
# evidence-only defect.
EVIDENCE_AREA_SCAN_RULES = frozenset({
    # PKG-11 assesses the sibling header it names, exactly like PKG-12/15;
    # omitting it left a raw-data/ header finding blocking readiness (F039).
    "PKG-11", "PKG-12", "PKG-14", "PKG-15", "PKG-16", "PKG-25",
})


def mark_evidence_only_advisory(findings: list) -> int:
    """Downgrade scan findings that name a READ-ONLY EVIDENCE-area file.

    The evidence areas (`raw-data/`, the review-feedback dirs) are not in the
    submitted set: the path-prefix rule selects only a `submi*` file or a path
    under a `submi*` directory (a legacy package may still declare its globs in
    its README).
    A defect there can still matter, so the row is KEPT and reported among the
    advisory items; it is not a package-level blocker, because nothing in that
    tree is uploaded. On the cnb-to36 2026-11-30 run 41 of 80 blockers pointed
    into `raw-data/` alone, drowning the 39 that named a submitted file.
    Only `EVIDENCE_AREA_SCAN_RULES` qualifies (see above). Returns how many
    rows were downgraded.
    """
    n = 0
    for f in findings or []:
        if str(f.get("rule") or "") not in EVIDENCE_AREA_SCAN_RULES:
            continue
        doc = str(f.get("document") or "")
        if not (doc and is_evidence_rel(doc)):
            continue
        # Count the row even when a coverage-gap builder already marked it
        # advisory: `evidence_only_findings` must not report 0 for an
        # evidence-area gap (F129). The advisory flag itself is unchanged.
        f["evidence_only"] = True
        n += 1
        if not f.get("advisory"):
            f["advisory"] = True
            f["detail"] = ("evidence-only (not part of the submission set): "
                           + str(f.get("detail") or ""))
    return n


def parse_p_cell(cell: str):
    """The number a p-value CELL states (label/inequality stripped), or None.

    Moved beside `scientific_cell_value` for the same 10,000-line reason.
    """
    t = re.sub(r"\\textbf\{|\\emph\{|\}", "", str(cell or "")).strip()
    # The prefix may spell the label out (`p-value`, `P value`); stripping only
    # a bare p/P left the remainder unparsed, so the whole PKG-12 check skipped
    # every table that used the standard p-value spelling (F12).
    # `\le`/`\leq`/`\ge`/`\geq` are the LaTeX spellings of the same bounds
    # (F050); without them the whole cell yielded None and PKG-12 skipped it.
    t = re.sub(r"^\$?(?:p|P)?\$?(?:[- ]?[Vv]alue)?\s*"
               r"(?:=|<=|>=|<|>|≤|≥|\\le(?:q)?|\\ge(?:q)?)?\s*", "", t)
    return scientific_cell_value(t)
