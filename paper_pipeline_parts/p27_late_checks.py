# -*- coding: utf-8 -*-
# Part 27/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals. Imports and names defined by earlier parts are
# therefore in scope exactly as they were before the source-layout split.
#
# This part carries two late-bound pieces of the package-quality layer:
#   * the sandbox SELF-CHECK implementation (`sandbox_selfcheck` and its
#     helpers), reached through the `cmd_selfcheck` wrapper p07 defines; and
#   * PKG-1's internal-artifact patterns/scanner, called by p12 at runtime.
from __future__ import annotations

# Read-only input areas a materialized sandbox can carry. Used only when the
# enclosing root's run record is unavailable: the record's `inputs_manifest`
# is the authoritative list (F05).
_SELFCHECK_INPUT_AREAS = ("base", PRISTINE_DIR, "feedback", "concerns",
                          "prior_round", "prior_audit")


def _selfcheck_root_ctx(sb: Path):
    """A read-only Ctx-like object for policy helpers that read root config."""
    root = Path(sb).resolve().parent.parent
    if not (root / "state.json").is_file():
        return None
    try:
        state = _read_pipeline_registry(root / "state.json")
        cfg = read_json(root / "pipeline_config.json", revive=False) or {}
    except Exception:                                              # noqa: BLE001
        return None
    if not isinstance(state, dict) or not isinstance(cfg, dict):
        return None

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.root = root
    ctx.cfg = cfg
    ctx.state = state
    ctx.runs_dir = root / "runs"
    ctx.reports_dir = root / "reports"
    ctx.pins_dir = root / "pins"
    ctx.pristine = root / "non-revised"
    ctx.state_path = root / "state.json"
    ctx.cfg_path = root / "pipeline_config.json"
    ctx.sandbox_of = lambda rr: (
        Path(rr["sandbox"]) if Path(rr["sandbox"]).is_absolute()
        else root / rr["sandbox"])
    ctx.run = lambda rid: (state.get("runs") or {}).get(rid)
    return ctx


def _sandbox_run_record(sb: Path, run_id: str):
    """The run record of the enclosing pipeline root, or None.

    `selfcheck --sandbox <root>/runs/<run>` runs inside the root, and the
    pre-flight already reads other recorded policy from that enclosing root
    (F113). Using the record here makes the inherited-input exemption the
    POSTCHECK's own (`inputs_manifest` digests), not a `base/` path guess that
    failed an inherited file staged under another input area (F05).
    """
    if not run_id:
        return None
    # The registry has its own larger state cap and reader; the agent JSON cap
    # made a valid large state.json look absent and dropped the run record.
    state = _read_pipeline_registry(Path(sb).parent.parent / "state.json")
    runs = state.get("runs") if isinstance(state, dict) else None
    rec = runs.get(run_id) if isinstance(runs, dict) else None
    return rec if isinstance(rec, dict) else None


def _sandbox_input_digests(sb: Path, run_id: str = "") -> tuple:
    """(sha256 set, version-token-stripped basenames) of a sandbox's inputs.

    The record's `inputs_manifest` when the enclosing root has one; otherwise
    every file under the input areas the sandbox itself carries. The fallback
    is content-keyed exactly like the postcheck's, so a malformed inherited
    file is a note, never a false pre-flight failure (F05).
    """
    rec = _sandbox_run_record(sb, run_id)
    # A registered run whose `inputs_manifest` is null (never materialized, or
    # damaged) is NOT evidence that it inherited nothing: taking the record
    # branch returned empty digests and skipped the content-keyed fallback, so
    # a malformed file inherited from base/ was charged to this session.
    if rec is not None and isinstance(rec.get("inputs_manifest"), dict):
        return _input_digests(rec), _input_doc_keys(rec)
    digests, keys = set(), set()
    for area in _SELFCHECK_INPUT_AREAS:
        d = Path(sb) / area
        if not d.is_dir():
            continue
        for q in d.rglob("*"):
            try:
                if not q.is_file() or q.is_symlink():
                    continue
                digests.add(sha256_file(q))
                keys.add(_doc_key(q.name))
            except OSError:
                continue
    return digests, keys


def _sandbox_seed_pins(sb: Path):
    """(pins, counts) the materializer captured beside the seeded tables.

    `work/SEED_PINS.json` is SANDBOX-writable, so it is validated here: a
    malformed copy must degrade the PREVIEW (no identity preview; the postcheck
    still re-derives the pins from `base/` and gates exactly as before), never
    crash the pre-flight the session is told to trust. Returns (None, None) when
    nothing usable is there.
    """
    doc = read_json(sb / GUIDED_REVIEW_DIR / "work" / SEED_PINS_FILE,
                    revive=False, lenient=True)
    if not isinstance(doc, dict):
        return None, None
    pins = {}
    for rel, entries in doc.items():
        if not isinstance(rel, str) or not isinstance(entries, list):
            continue
        clean = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            # Validate the shape the comparison below consumes. A pin is DATA
            # the sandbox can write, so a malformed one must degrade the
            # PREVIEW (report it), never escape as a TypeError from the
            # selfcheck the session is told to trust.
            columns = e.get("columns")
            rows = e.get("rows")
            count = e.get("count")
            if columns is not None and not isinstance(columns, list):
                clean.append({"error": (f"{SEED_PINS_FILE}: the `{rel}` pin's columns are "
                                        f"malformed; the identity preview is unavailable")})
                continue
            if rows is not None and not (isinstance(rows, list)
                                         and all(isinstance(r, (list, tuple)) for r in rows)):
                clean.append({"error": (f"{SEED_PINS_FILE}: the `{rel}` pin's rows are "
                                        f"malformed; the identity preview is unavailable")})
                continue
            if count is not None and (isinstance(count, bool) or not isinstance(count, int)):
                clean.append({"error": (f"{SEED_PINS_FILE}: the `{rel}` pin's count is not "
                                        f"an integer; the identity preview is unavailable")})
                continue
            clean.append(e)
        if clean:
            pins[rel] = clean
    if not pins:
        return None, None
    counts = {}
    for rel, entries in pins.items():
        total = 0
        for entry in entries:
            try:
                total += int(entry.get("count") or 0)
            except (TypeError, ValueError, OverflowError):
                # An unreadable count leaves the table's seeded count UNKNOWN
                # (0 skips the header-only branch; the pin itself still gates).
                continue
        counts[rel] = total
    return pins, counts


def _selfcheck_consumed_findings(sb: Path, rec: dict, run_id: str = "") -> list:
    """The round's consumed findings for a pre-flight (sandbox-local or enclosing root).

    Rewrite/integration sandboxes carry no guided_review/ copy; read the
    enclosing run root's state and the review producer's frozen list exactly as
    `round_consumed_findings` does for the postcheck. A standalone fixture with
    no root degrades to its own guided_review/ if present, else [].
    """
    local = findings_from_sandbox(sb, sandbox_audit_record(sb))
    if local:
        return local
    root = Path(sb).resolve().parent.parent
    if not (root / "state.json").is_file():
        return []
    try:
        # The pipeline's own registry uses the 256 MiB state cap and the exact
        # parser; the 64 MiB agent JSON cap/lentient parser made a valid large
        # state.json look absent and silently emptied the frozen findings (F60).
        state = _read_pipeline_registry(root / "state.json")
        cfg = read_json(root / "pipeline_config.json", revive=False) or {}
    except Exception:                                              # noqa: BLE001
        return []
    if not isinstance(state, dict) or not isinstance(cfg, dict):
        return []
    rec_root = _sandbox_run_record(sb, run_id) or {}
    r = rec_root.get("round") if isinstance(rec_root, dict) else None
    if r is None:
        r = rec.get("round")
    if r is None:
        return []

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.root = root
    ctx.cfg = cfg
    ctx.state = state
    ctx.runs_dir = root / "runs"
    ctx.reports_dir = root / "reports"
    ctx.pins_dir = root / "pins"
    ctx.pristine = root / "non-revised"
    ctx.state_path = root / "state.json"
    ctx.cfg_path = root / "pipeline_config.json"
    ctx.sandbox_of = lambda rr: (
        Path(rr["sandbox"]) if Path(rr["sandbox"]).is_absolute()
        else root / rr["sandbox"])
    ctx.run = lambda rid: (state.get("runs") or {}).get(rid)
    try:
        return round_consumed_findings(ctx, r)
    except (Exception, SystemExit):                                # noqa: BLE001
        return []


def sandbox_selfcheck(sb: Path, kind: str, run_id: str = "", r: int = 0,
                      prompt_text: str | None = None) -> tuple:
    """(ok, errors, warnings) for the paperwork of one sandbox (read-only).

    `kind` is the run's stage; `run_id`/`r` are only used to CHECK the marker.

    Every detector below is the POSTCHECK'S OWN (called, never re-implemented),
    so the two verdicts agree on every family a sandbox can decide on its own.
    The families that need the run ROOT's state -- the pristine-copy digests,
    the input freshness, the caption policy, the code-side evidence behind the
    judge's M20, the journal concern ledger and the split-review merge -- cannot
    run here by construction and stay in the postcheck. The package-producing
    previews use the run record when available for the content-edit policy, the
    fact-survival gate and its pipeline-removal exemptions; the candidate-local
    identity-typo gate always runs. Without a run record the fact/selfcheck
    findings are advisory, not blocking. A pass here is a PREVIEW, never a
    certification, and the prompt says so.
    """
    kind = str(kind or "")
    errs, warns = [], []
    strict = _selfcheck_artifact_policy(sb) != "off"
    if kind not in SELFCHECK_STAGES:
        return False, [f"unknown stage {kind!r} (known: {', '.join(SELFCHECK_STAGES)})"], []
    # `round` stays None when the caller did not supply one: the marker's own
    # round is then not checked (a wrong ROUND is a detail the operator can see
    # in the marker, and reporting a mismatch against a round nobody claimed
    # would be noise).
    rec = {"id": run_id, "kind": kind, "round": (int(r) if r else None)}
    if not sb.is_dir():
        return False, [f"the sandbox {sb} does not exist"], []
    # The REVIEW prompt is read BEFORE the deliverables loop: it states the
    # round's review scope and (for a split round) this session's half, and
    # both decide whether the discovery phase's deliverables are owed at all.
    # It used to be read inside the findings branch, so the pre-flight demanded
    # the full package's discovery round -- including its `findings_extra.json`
    # warning -- from a formatting-writing or split-A session whose own prompt
    # forbids that phase.
    _prompt, _scope, _split, _review_part_b = "", "full", "off", False
    _no_discovery = False
    if kind == "guided_review":
        _prompt = (str(prompt_text) if prompt_text is not None
                   else (read_text_bounded(sb / PROMPT_FILE) or ""))
        _scope, _split, _review_part_b = review_prompt_scope(_prompt, sb)
        _no_discovery = (_scope != "full"
                         or (_split != "off" and not _review_part_b))
    # 1. the completion signal: it must be at the ROOT and it must name THIS run
    marker = marker_json(sb, kind)
    # The two repair runs write the marker of the stage they repair (their own
    # prompts' contract, and their postchecks check that stage): a pre-flight
    # that demanded "concern_repair"/"response_repair" would reject a compliant
    # attempt.
    _marker_stage = {"concern_repair": "concerns",
                     "response_repair": "response",
                     # The bounded-repair prompt writes the deliverable stage's
                     # marker; the shared alias map accepts the run-kind
                     # spelling too, so this pre-flight and the postcheck agree.
                     "revision_repair": "revise",
                     # The review-audit prompt writes the marker's historical
                     # stage name (`audit`), which `postcheck_audit` checks; the
                     # run kind is `review_audit`. The selfcheck must expect the
                     # SAME value the postcheck does, or a compliant attempt is
                     # told to write a marker the postcheck then rejects.
                     "review_audit": "audit",
                     "review_finding_filtering": "audit",
                     "post_repair_judge": "judge"}.get(kind, kind)
    if kind in ("judge", "post_repair_judge") and not isinstance(marker, dict):
        # `postcheck_judge` treats scores.json as the judge's completion signal
        # and only WARNS about a missing marker; the pre-flight must not fail a
        # judge whose sheet the postcheck accepts (F187).
        warns.append(f"{MARKER_FILE} missing (scores.json alone is accepted as the "
                     f"judge signal)")
    elif kind == "response_draft":
        # Parity with postcheck_response_draft: validate the plan letter/map
        # against the sandbox's own concern ledger (F13). Only when the stage
        # artifacts exist, so a prompt-render/preview sandbox is unchanged.
        # The marker check still runs for this kind (R01): the new branch must
        # not bypass the completion-signal validation the fallthrough used to do.
        _marker_checks(rec, marker, _marker_stage, errs, warns, sb=sb,
                       allow_missing=True)
        if ((sb / JOURNAL_RESPONSE_MD_REL).is_file()
                or (sb / JOURNAL_RESPONSE_MAP_REL).is_file()
                or (sb / "response").is_dir()):
            errs.extend(response_draft_artifact_problems(
                sb, journal_concern_rows(sb)))
    elif kind == "concern_repair":
        # Parity with postcheck_concern_repair: the repaired ledger/finding list
        # and the repair ledger are validated before the marker (F13).
        _marker_checks(rec, marker, _marker_stage, errs, warns, sb=sb,
                       allow_missing=True)
        if ((sb / CONCERN_REPAIR_LEDGER_REL).is_file()
                or (sb / CONCERN_AUDIT_JSON_REL).is_file()):
            _caudit = read_json(sb / CONCERN_AUDIT_JSON_REL, revive=False, lenient=True)
            if not isinstance(_caudit, dict):
                errs.append(f"{CONCERN_AUDIT_JSON_REL} is missing or unreadable in this "
                            f"sandbox; the repair ledger cannot be re-validated")
            _cdata = journal_ledger_problems(None, sb, errs, warns, require_seed=True)
            # Parity with postcheck_concern_repair: the location and author
            # checks need only sandbox data (F09).
            errs.extend(_concern_location_problems(_cdata.get("concerns"), sb))
            for _row in (_cdata.get("concerns") or []):
                if isinstance(_row, dict) and not str(_row.get("author") or "").strip():
                    errs.append(f"concern {_row.get('id')!r}: the repaired ledger still "
                                f"has an empty `author`; the repair must dispose the "
                                f"attribution")
            if _cdata.get("unverified_authors"):
                errs.append("the repaired ledger still has an author the cited source "
                            "does not support: "
                            + ", ".join(str(x) for x in _cdata["unverified_authors"][:6]))
            _cferrs, _cfwarns, _ccounts = concerns_finding_list_problems(sb, _cdata)
            errs.extend(_cferrs)
            warns.extend(_cfwarns)
            errs.extend(concern_repair_ledger_problems(
                sb, _caudit, None, journal_concern_rows(sb)))
    elif kind == "response_repair":
        # Parity with postcheck_response_repair: ledger, scope/bounded changes
        # and the repaired letter's local contract (F13).
        _marker_checks(rec, marker, _marker_stage, errs, warns, sb=sb,
                       allow_missing=True)
        if ((sb / RESPONSE_REPAIR_LEDGER_REL).is_file()
                or (sb / RESPONSE_AUDIT_JSON_REL).is_file()):
            _raudit = read_json(sb / RESPONSE_AUDIT_JSON_REL, revive=False, lenient=True)
            if not isinstance(_raudit, dict):
                errs.append(f"{RESPONSE_AUDIT_JSON_REL} is missing or unreadable in this "
                            f"sandbox; the repair ledger cannot be re-validated")
            _ledger_ids = {str(c.get("id")) for c in journal_concern_rows(sb)
                           if str(c.get("id") or "")}
            errs.extend(response_repair_ledger_problems(sb, _raudit, _ledger_ids))
            _rdoc = read_json(sb / RESPONSE_REPAIR_LEDGER_REL, revive=False,
                              lenient=True) or {}
            if not isinstance(_rdoc, dict):
                _rdoc = {}
            _rrows = [r for r in _list_member(
                _rdoc, "rows", RESPONSE_REPAIR_LEDGER_REL)[0] if isinstance(r, dict)]
            errs.extend(response_repair_scope_problems(sb, _rrows))
            errs.extend(response_local_problems(sb, sb / "target"))
            # Parity with postcheck_response_repair -> postcheck_response: the
            # letter's Comment must be verbatim and each change span must
            # match the package (F10); all inputs are staged in this sandbox.
            _rletter = read_text_bounded(sb / JOURNAL_RESPONSE_MD_REL) or ""
            _rcomments = response_comment_quotes(_rletter)
            _rledger = {str(c.get("id")): c for c in journal_concern_rows(sb)}
            _rmap = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
            _rmap_rows = [r for r in (_rmap.get("rows") or [])
                          if isinstance(r, dict)] if (
                isinstance(_rmap, dict) and isinstance(_rmap.get("rows"), list)) else []
            for _row in _rmap_rows:
                _cid = str(_row.get("id") or "")
                _crow = _rledger.get(_cid) or {}
                _quote = " ".join(str(_crow.get("quote") or "").split())
                _comment = _rcomments.get(_cid)
                if not _quote or not _comment:
                    continue
                _cnorm = " ".join(_comment.split()).lower()
                _full = " ".join(_quote.split()).lower() == _cnorm
                if len(re.findall(r"\S+", _cnorm)) < 4 and not _full:
                    errs.append(
                        f"response {_cid!r}: the Comment quotation is shorter than 4 "
                        f"words ({_comment!r}); quote the reviewer's own wording, not "
                        f"a label")
                elif not response_comment_verifies(
                        None, sb, _crow, _comment, _quote):
                    errs.append(
                        f"response {_cid!r}: the Comment quotation is not verbatim from "
                        f"the reviewer feedback (preserve its typos and punctuation; it "
                        f"may be a shorter excerpt but must add no words)")
            if _rmap_rows:
                errs.extend(_response_change_span_problems(
                    sb, sb / "target", _rmap_rows))
    elif is_revision_audit_kind(kind):
        # The revision audit's contract is its plan, not a root completion
        # marker (the revise run owns that signal; the linear postcheck judges
        # REPAIR_PLAN.json). A pre-flight that demanded a
        # marker would reject a compliant sandbox and contradict PR151-013.
        warns.append(f"{MARKER_FILE} is not owed by this stage; its plan is the "
                     f"acceptance contract")
    else:
        _marker_checks(rec, marker, _marker_stage, errs, warns, sb=sb,
                       allow_missing=True)
    # 2. the stage's own deliverables: the REQUIRED ones fail an attempt in the
    #    postcheck, the EXPECTED ones are warnings there too.
    table = STAGE_DELIVERABLES.get(kind) or {}

    def _stage_rel(rel: str) -> str:
        """The post-repair package spelling when the repair has been finalized."""
        if (kind == "revision_repair"
                and (sb / REPAIR_POST_DIR).is_dir()
                and not (sb / REVISED_DIR).is_dir()
                and str(rel).startswith(REVISED_DIR + "/")):
            return REPAIR_POST_DIR + str(rel)[len(REVISED_DIR):]
        return rel

    def _adoptable_required(rel: str):
        """A stray copy `rescue_misplaced_deliverable` would move into place.

        Read-only preview of the postcheck's rescue: a required file written one
        level up is ADOPTED, not failed, so the pre-flight must say so instead
        of telling the session "the postcheck fails" (F189).
        """
        pkg = Path(rel).parent
        name = Path(rel).name
        cands = [sb / name]
        if str(pkg) != ".":
            cands.append(sb / pkg / "work" / name)
        cands.append(sb / "work" / name)
        return next((c for c in cands if _usable_deliverable(c)), None)
    for _rel0 in table.get("required", ()):
        rel = _stage_rel(_rel0)
        p = sb / rel
        if not p.is_file():
            src = _adoptable_required(rel)
            if src is not None:
                warns.append(f"{rel} is missing from its canonical path, but the postcheck "
                             f"ADOPTS `{src.relative_to(sb).as_posix()}` and moves it into "
                             f"place (`rescue_misplaced_deliverable`); do not duplicate it")
            else:
                errs.append(f"{rel} is missing (the postcheck fails an attempt without it)")
        elif p.stat().st_size == 0 and p.suffix.lower() in (".md", ".txt"):
            # A 0-byte report is not a deliverable: `postcheck_rewrite` rejects
            # it as EMPTY, so the pre-flight must not call it present (F186).
            errs.append(f"{rel} is EMPTY (structured output): the postcheck fails an "
                        f"attempt without its required content")
    # The manual list is the POLICY's file, not always MANUAL_STEPS.md (R01):
    # under `readme` (the default) C10/F16 rewrite the prompt to the README and
    # a compliant package carries no MANUAL_STEPS.md, which the postchecks
    # already accept (F21). The expectation must name the same file.
    _handoff_mode = _sandbox_handoff_mode(sb)
    _handoff_rel = handoff_target(_handoff_mode)
    for _rel0 in table.get("expected", ()):
        rel = _stage_rel(_rel0)
        expected = rel
        # The discovery round's extra-findings file belongs to a review pass
        # that OWES that phase. A formatting-writing round and a split-A
        # session are told not to run D0-D5, so warning that its file is
        # missing asks for work their own prompt forbids (the postcheck does
        # not warn either).
        if (kind == "guided_review" and _no_discovery
                and Path(expected).name == "findings_extra.json"):
            continue
        _is_manual_list = Path(rel).name == "MANUAL_STEPS.md"
        if _is_manual_list:
            expected = (Path(rel).parent / _handoff_rel).as_posix()
        if not (sb / expected).is_file():
            if _is_manual_list and _zero_item_handoff_package(_handoff_mode, marker):
                continue
            warns.append(f"{expected} is missing (reported by the postcheck as a warning)")
    # 3. any structured output that EXISTS must parse (the postcheck's own parse
    #    gate: a truncated sheet must never be reported as complete).
    _input_d = _input_k = None
    _contract = set(STRUCTURED_OUTPUT_JSON.get(kind, ()))
    _structured_gaps = []
    for rel, p in structured_output_files(sb, {"kind": kind}, gaps=_structured_gaps):
        problem = _structured_problem_for(rel, p)
        if problem:
            # The postcheck NEVER exempts a contract-named deliverable: an
            # inherited copy there is a missing output, not an inherited input.
            if rel in _contract or _contract_rel_for(kind, sb, rel) in _contract:
                errs.append(problem)
                continue
            # A malformed file the run inherited from ANY read-only input area
            # is exempt in the postcheck (by content digest). The pre-flight
            # used to guess `base/<rel minus its first component>`, so an
            # identical file staged under `prior_round/` (or any other input)
            # failed an attempt the postcheck accepts (F05).
            _inherited = False
            if _input_d is None:
                _input_d, _input_k = _sandbox_input_digests(sb, str(rec.get("id") or ""))
            try:
                _dig = sha256_file(p)
            except OSError:
                _dig = None
            if _dig is not None:
                if _dig == EMPTY_SHA256:
                    _inherited = _doc_key(Path(rel).name) in _input_k
                else:
                    _inherited = _dig in _input_d
            if _inherited:
                warns.append(problem + " (already like that in the run's read-only input; "
                                       "not the agent's fault)")
            else:
                errs.append(problem)
    for _gap in sorted(set(_structured_gaps)):
        errs.append(f"{_gap}: unreadable directory; structured deliverables under it "
                    f"could not be checked")
    # 4. the stage-specific contracts, each through the postcheck's own helper
    if kind == "repair_verify":
        _audit = read_json(sb / "AUDIT.json", revive=False, lenient=True)
        _rows = _audit.get("rows") if isinstance(_audit, dict) else None
        _blocked = _audit.get("blocked") if isinstance(_audit, dict) else None
        if not isinstance(_rows, list) or not isinstance(_blocked, list):
            errs.append("AUDIT.json is missing or malformed (the verifier must write "
                        '{"rows": [], "blocked": []} in the sandbox root)')
        elif any(not isinstance(_r, dict) for _r in _rows):
            errs.append("AUDIT.json rows must all be objects")
        elif any(not isinstance(_b, (str, dict)) for _b in _blocked):
            errs.append("AUDIT.json blocked entries must be strings or objects")
    elif kind == "guided_review":
        # The scope/split were read with the prompt above, BEFORE the findings
        # branch, so the state the preview starts from (no findings.json yet)
        # still knows a formatting-writing round and a split-A session owe no
        # discovery phase. `check_review_contract` verifies the corpus pointer,
        # the coverage table and the M1b long-form gate; it needs no pipeline
        # state, so the session gets the whole contract, not a summary of it.
        fj = read_json(sb / FINDINGS_REL, revive=False, lenient=True)
        if not isinstance(fj, dict):
            errs.append(f"{FINDINGS_REL} is missing or does not parse as a JSON object "
                        f"(it is the deliverable Phase 2 consumes)")
        elif not isinstance(fj.get("findings"), list):
            errs.append(f"{FINDINGS_REL} has no 'findings' list")
        else:
            check_review_contract(None, sb, fj, errs, warns, scope=_scope, split=_split)
        # The discovery round's D0-D5 contract, unless THIS session's own prompt
        # says the phase is not its job (the formatting-writing scope, or the
        # mechanical half of a split review).
        if not _no_discovery:
            _derrs, _dwarns = discovery_contract_problems(sb)
            errs.extend(f"discovery round: {d}" for d in _derrs)
            warns.extend(f"discovery round: {d}" for d in _dwarns)
        # Re-derive the M20 seed from the read-only base/ the review was given,
        # exactly as the postcheck does: a deleted or emptied
        # `work/FORMAT_SCAN.json` must not make the preview disagree with the
        # gate (R02). The scan is code-side, not root state, so the preview can
        # run it; only a failed scan falls back to the sandbox's own copy.
        m20_seed_rows = None
        if (sb / "base").is_dir():
            try:
                fpol = read_json(sb / "format_policy.json", revive=False, lenient=True)
                info = scan_format_in_sources(
                    [(sb / "base", "", CORPUS_EXCLUDE_TOP)],
                    policy=fpol if isinstance(fpol, dict) else None)
                m20_seed_rows = [r for r in (info.get("rows") or []) if isinstance(r, dict)]
            except Exception:                                      # noqa: BLE001 -- preview only
                m20_seed_rows = None
        # The seeded-row IDENTITY gate needs pins derived from `base/` with the
        # ROOT's config, so this pre-flight used to skip exactly the check that
        # failed two completed attempts (2026-12-11: rows present and
        # byte-identical, reported as "deleted"). The materializer captures the
        # same pins beside the seed; when they are absent (an older sandbox) the
        # preview is exactly what it was and the postcheck stays authoritative.
        seeded_pins, seeded_counts = _sandbox_seed_pins(sb)
        report = artifact_quality_report(sb / GUIDED_REVIEW_DIR,
                                         require_files=True,
                                         m20_seed_rows=m20_seed_rows,
                                         seeded_row_counts=seeded_counts,
                                         seeded_row_pins=seeded_pins)
        for rel, problems in sorted(report.items()):
            for p in problems:
                errs.append(f"decision artifact {rel}: {p}")
        for rel, notes in sorted(artifact_quality_notes(sb / GUIDED_REVIEW_DIR).items()):
            for n in notes:
                warns.append(f"decision artifact {rel}: {n}")
        errs.extend(lookup_evidence_problems(sb))
        if word_docs_present([sb / "base"]):
            check_visual_artifact(sb / VISUAL_ARTIFACT_REVIEW,
                                  f"the visual-inspection record {VISUAL_ARTIFACT_REVIEW}",
                                  errs, warns, sandbox=sb, render_roots=[sb / GUIDED_REVIEW_DIR])
    elif kind == "cold_start_review":
        # The cold-start session's own detectors, verbatim: the checked inventory and
        # the finding shapes AND the reproduction pass, so a computation that
        # does not reproduce is caught while the session is still live.
        perrs, pwarns, findings = _cold_start_contract_problems(sb)
        errs.extend(perrs)
        warns.extend(pwarns)
        errs.extend(cold_start_coverage_problems(sb))
        if findings:
            repro = cold_start_reproduction(sb, findings)
            for r in repro["results"]:
                if r["status"] == "mismatch":
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the re-run of `{r['script']}` "
                                f"printed {r['produced']!r} where the finding declares "
                                f"{r['declared']!r} -- the declared computation does not "
                                f"reproduce")
                elif r["status"] in ("missing", "timeout", "failed", "empty", "no-jail"):
                    _what = ("is missing" if r["status"] == "missing"
                             else "was NOT re-run because no verifier jail is available on this "
                                  "host (agent-written code is never run with host access)"
                             if r["status"] == "no-jail" else r["status"])
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` "
                                f"{_what}"
                                + (f" ({r['detail']})" if r["detail"] else ""))
                elif r["status"] == "skipped-over-budget":
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` "
                                "was NOT re-run because the aggregate verifier budget was "
                                "exhausted -- an unexecuted declared computation is not a verified "
                                "one; declare fewer or faster verifiers, or drop the verifier and "
                                "file the row as evidence")
    elif is_review_audit_kind(kind):
        aj = sb / "audit" / "audit.json"
        if not aj.is_file():
            errs.append("audit/audit.json is missing: the auditor's dispositions are the "
                        "deliverable the revisers consume")
        else:
            _audit = read_json(aj, revive=False, lenient=True)
            errs.extend(audit_artifact_problems(
                _audit,
                [str(f.get("id") or "").strip() for f in _frozen_review_findings(sb)
                 if str(f.get("id") or "").strip()],
                expected_round=rec.get("round"), base_dir=sb / "base"))
            # The coverage table is part of the contract the postcheck enforces:
            # `postcheck_audit` appends `audit_coverage_problems` to the same
            # disposition problems, so the pre-flight must run it too. It did
            # not, and the 2026-11-01 audit's first attempt wrote a 28-of-41
            # coverage table that this check called clean and the postcheck
            # then rejected 14 problems on -- the session had no way to see it
            # before writing the marker ("all requirements verified manually").
            errs.extend(audit_coverage_problems(
                _audit, _frozen_review_findings(sb), sb=sb))
            errs.extend(audit_drop_locator_problems(_audit, sb / "base"))
            errs.extend(lookup_evidence_problems(sb))
        if not (sb / "audit" / "AUDIT.md").is_file():
            warns.append("audit/AUDIT.md (the human-readable disposition record) is missing")
        errs.extend(probe_audit_problems(sb))
    elif kind in ("feedback", "concerns"):
        # The concern ledger (schema + verbatim quotes) and, for a scoped
        # ledger, the finding list it produces are ctx-free: the pre-flight calls
        # the postcheck's OWN detectors. What still needs the run root (the
        # staging of the original feedback against the evidence area, the
        # pristine copies) stays in `postcheck_feedback`/`postcheck_concerns`.
        data = journal_ledger_problems(None, sb, errs, warns,
                                       require_seed=(kind in ("feedback", "concerns")))
        if kind == "feedback":
            errs.extend(feedback_files_problems(sb))
        else:
            # The finding list the single revision session consumes: its own
            # ctx-free half of `postcheck_concerns`. The pre-flight used to check
            # only the ledger schema, so an unusable finding list passed it.
            ferrs, fwarns, _counts = concerns_finding_list_problems(sb, data)
            errs.extend(ferrs)
            warns.extend(fwarns)
    elif kind in ("concern_audit", "response_audit"):
        # These two stages were in SELFCHECK_STAGES, but the dispatcher only
        # checked their marker and "JSON parses": an audit artifact the
        # postcheck hard-fails (a `maybe` verdict, no coverage rows) passed the
        # pre-flight and the session was told the paperwork was ready.
        # Only validate the audit ARTIFACT when it exists: the prompt-render
        # preview calls the pre-flight on an empty sandbox, and adding
        # missing-seed/coverage lines there would change every frozen prompt
        # golden (rule 12). A genuinely missing artifact is already an error in
        # the deliverables loop above.
        if kind == "concern_audit":
            if (sb / CONCERN_AUDIT_JSON_REL).is_file():
                cdata = journal_ledger_problems(None, sb, errs, warns, require_seed=True)
                cids = [str(x.get("id")) for x in (cdata.get("concerns") or [])
                        if isinstance(x, dict) and str(x.get("id") or "")]
                caudit = read_json(sb / CONCERN_AUDIT_JSON_REL, revive=False, lenient=True)
                errs.extend(concern_audit_artifact_problems(caudit, cids, sb))
        else:
            if (sb / RESPONSE_AUDIT_JSON_REL).is_file():
                rdata = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
                rrows = []
                if isinstance(rdata, dict) and isinstance(rdata.get("rows"), list):
                    rrows = [x for x in rdata["rows"] if isinstance(x, dict)]
                rids = [str(x.get("id")) for x in rrows if str(x.get("id") or "")]
                raudit = read_json(sb / RESPONSE_AUDIT_JSON_REL, revive=False, lenient=True)
                errs.extend(response_audit_artifact_problems(raudit, rids, sb))
    elif kind == "response":
        # The same sandbox-local detectors the response postcheck runs (F184):
        # a missing concern block, an invented change file or a letter claim the
        # map does not carry is caught while the session can still fix it.
        errs.extend(response_local_problems(sb))
        # Parity with `postcheck_response`: the authoritative check also binds
        # every change's before/after span to the packages. Without it a
        # pre-flight PASS was followed by a postcheck FAIL.
        _resp_map = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
        if isinstance(_resp_map, dict):
            _raw_rows = _resp_map.get("rows")
            if _raw_rows is not None and not isinstance(_raw_rows, list):
                errs.append(f"{JOURNAL_RESPONSE_MAP_REL} `rows` is not a list of rows")
                _resp_rows = []
            else:
                _resp_rows = [x for x in (_raw_rows or []) if isinstance(x, dict)]
            errs.extend(_response_change_span_problems(sb, sb / "target", _resp_rows))
    elif is_revision_audit_kind(kind):
        # PRE-FLIGHT PARITY with `revision_audit_result`: the postcheck's own
        # deletion-audit detector (`deletion_audit_problems`) decides the
        # attempt, but this pre-flight used to check only the plan's structured
        # output and marker shape. The 2026-12-09 operator run wrote a
        # disposition the detector rejected AFTER `[ok]`, spending the attempt
        # (F08). The detector needs only sandbox-local data
        # (`revision_audit/DELETED_PARAGRAPHS.md`, `REPAIR_PLAN.json`).
        _rec = _sandbox_run_record(sb, str(rec.get("id") or "")) or {}
        _deleted = _rec.get("revision_deleted_rows")
        _plan_rows = _revision_plan_rows(sb)
        _plan_path = revision_audit_dir(sb) / "REPAIR_PLAN.json"
        _plan_ids = ([str(r.get("id") or "") for r in _plan_rows]
                     if _plan_rows is not None else None)
        if _plan_rows is None:
            # PLAN-SCHEMA PARITY: `revision_audit_result` rejects a plan whose
            # rows do not each carry a unique id and a package-relative file;
            # the pre-flight used to forward `plan_ids=None` and report [ok]
            # (review R03). Report the same verdict, but only when a plan file
            # exists: the prompt preview calls this on an empty sandbox, and a
            # missing artifact is already an error in the deliverables loop
            # above (rule 12 keeps the preview deterministic).
            if _plan_path.is_file():
                errs.append("no valid revision_audit/REPAIR_PLAN.json (every row "
                            "needs a unique id and a package-relative file)")
        else:
            # LITERAL/NESTING PARITY: the postcheck also rejects a plan whose
            # `wrong` is not literal text of the file it names, and a correction
            # that would introduce nested parentheses (review R03). The repair
            # session must see that before it writes its marker.
            errs.extend(f"repair plan: {p}"
                        for p in repair_plan_literal_problems(sb, _plan_rows))
            errs.extend(f"repair plan: {p}"
                        for p in repair_plan_nesting_problems(sb, _plan_rows))
        _kwargs = {"plan_ids": _plan_ids}
        if isinstance(_deleted, list):
            _kwargs.update(
                expected_rows=len(_deleted),
                expected_paragraphs=[r.get("paragraph") for r in _deleted
                                     if isinstance(r, dict)],
                expected_occurrences=_deleted)
        _dprobs = deletion_audit_problems(sb, **_kwargs)
        errs.extend(f"deletion audit: {p}" for p in _dprobs)
    elif kind == "revision_repair":
        # PRE-FLIGHT PARITY with `revision_repair_result`: the bounded repair is
        # judged by `_revised_repair_violations`, so the session must see that
        # verdict before it writes its marker. The 2026-12-09 operator run lost
        # all six attempts to this detector after `[ok]` (F08).
        _pkg = (REPAIR_POST_DIR
                if (sb / REPAIR_POST_DIR).is_dir() and not (sb / REVISED_DIR).is_dir()
                else REVISED_DIR)
        _plan_rows = _revision_plan_rows(sb) or []
        _problem, _counts, _confirmed = _revision_repair_ledger(
            sb, _plan_rows, with_ids=True, package_dir=_pkg)
        if _problem:
            errs.append(_problem)
        else:
            _pre = sb / "revised_prerepair"
            _cur = sb / _pkg
            if not _pre.is_dir():
                errs.append("the pre-repair snapshot revised_prerepair/ is missing; "
                            "the repair cannot be proven to touch only its plan")
            elif not _cur.is_dir():
                errs.append(f"{_pkg}/ is missing; the repaired package cannot be "
                            f"compared with its pre-repair baseline")
            else:
                _unplanned = _revised_repair_violations(
                    _pre, _cur, _plan_rows, _confirmed, with_reasons=True)
                _items = list(_unplanned.items())
                errs.extend(
                    f"the bounded repair changed file(s) outside what its CONFIRMED "
                    f"plan rows cover: {_rel} ({_why})" if _why else
                    f"the bounded repair changed file(s) outside what its CONFIRMED "
                    f"plan rows cover: {_rel}"
                    for _rel, _why in _items)
    elif kind in ("rewrite", "revise", "integrate"):
        pkg = output_dir_of(rec)
        d = sb / pkg
        try:
            _has_entries = d.is_dir() and bool(next(iter(d.iterdir()), None))
        except OSError as exc:
            # A mode-000 package directory made selfcheck raise PermissionError
            # instead of reporting the unreadable deliverable (F26).
            errs.append(f"{pkg}/ cannot be listed ({exc}); its deliverable is UNKNOWN")
            _has_entries = True          # do not also claim it is empty
        if not _has_entries:
            errs.append(f"{pkg}/ is empty: this stage's deliverable is the candidate package it "
                        f"writes there")
        # The classified TODO inventory is a postcheck ERROR family for EVERY
        # package-producing stage (`add_stage_quality_checks` runs
        # `manual_todo_gate` for rewrite, revise and integrate alike): the
        # 2026-11-01 revise arm was told "the paperwork checks passed" 23 seconds
        # before the postcheck failed it on thirteen duplicate ids.
        # `manual_todo_problems` is the gate's read-only half -- it does not
        # rewrite MANUAL_TODO.csv from a session that is only inspecting a
        # package.
        terr, twarn = manual_todo_problems(d)
        errs.extend(terr)
        warns.extend(twarn)
        # The other ctx-free postcheck gates of the same stage family: the e-mail
        # and identifier fact gates and the finding-tier regression scan. A
        # package that inferred an address or introduced a new finding-tier
        # family must not pass the pre-flight.
        sgerr, sgwarn = stage_source_gates(sb, kind, d)
        errs.extend(sgerr)
        warns.extend(sgwarn)
        # Fact-survival preview: the postcheck's own value/identifier gate
        # compares the base submitted package with the candidate. It is a
        # root-state family because the postcheck can exempt the orchestrator's
        # own removals; when the run record is available, use the SAME
        # exemptions. Without the record the preview is advisory, because an
        # appended value that the root would exempt must not block the live
        # session. The 2026-12-28 revise arm wrote a complete package whose six
        # appended numbers were invisible to this pre-flight and failed the
        # postcheck after the marker.
        _fact_base = sb / ("self" if kind == "integrate" else "base")
        _sctx = _selfcheck_root_ctx(sb)
        _run_rec = ((_sctx.state.get("runs") or {}).get(run_id)
                    if _sctx is not None else None)
        _run_rec = _run_rec if isinstance(_run_rec, dict) else None
        _exempt_removed = (pipeline_removed_sentences(_run_rec, with_document=True)
                           if isinstance(_run_rec, dict) else None)
        _fact_deletions = True
        if _sctx is not None and _run_rec is not None:
            # The run record is authoritative (the postcheck binds the prompt to
            # it); only fall back to the prompt when there is no record.
            try:
                _, _fact_deletions = content_edit_policy_allowed(_sctx, _run_rec)
            except Exception:                                      # noqa: BLE001
                _fact_deletions = True
        else:
            _fact_prompt = read_text_bounded(sb / PROMPT_FILE) or ""
            if _fact_prompt:
                try:
                    _fact_policy = content_edit_policy_from_prompt(_fact_prompt)
                    if _fact_policy is not None:
                        _fact_deletions = bool(_fact_policy[1])
                except Exception:                                  # noqa: BLE001
                    _fact_deletions = True
        if _fact_deletions and _fact_base.is_dir() and d.is_dir():
            for _fp in fact_preservation_problems(
                    _fact_base, d, kind, exempt_removed=_exempt_removed):
                _msg = (f"{_fp} [fact-survival preview; the root postcheck "
                        f"remains authoritative]")
                if "gained a value or identifier" in _fp and _run_rec is not None:
                    errs.append(_msg)
                else:
                    warns.append(_msg)
        # Identity-typo preview: candidate-local, the same detector the
        # postcheck runs. A manually recorded pair clears it exactly as at
        # postcheck time.
        if d.is_dir():
            errs.extend(f"{_p} [identity-typo preview]"
                        for _p in identity_typo_problems(d, kind))
        # Content-edit preview: only when the run record is available, because
        # the policy axes and orchestrator exemptions are root-state. The
        # default permissive mode returns [] from the detector itself.
        if _sctx is not None and _run_rec is not None and d.is_dir():
            try:
                _edit_ins, _edit_del = content_edit_policy_allowed(_sctx, _run_rec)
                _edit_prefer = prefer_rewrite_allowed(_sctx, _run_rec)
                _edit_removable = soft_deletions_allowed(_sctx, _run_rec)
                _edit_retention = match_rewrites_by_content_retention_allowed(
                    _sctx, _run_rec)
                for _cp in content_edit_problems(
                        _sctx, _fact_base, d, kind,
                        exempt_removed=pipeline_removed_sentences(
                            _run_rec, with_document=True),
                        insertions_allowed=_edit_ins,
                        deletions_allowed=_edit_del,
                        prefer_rewrite=_edit_prefer,
                        soft_deletions=_edit_removable,
                        content_retention_flag=_edit_retention):
                    errs.append(f"{_cp} [content-edit preview; the root postcheck "
                                f"remains authoritative]")
            except Exception as _ce:                              # noqa: BLE001
                warns.append(f"content-edit preview could not run "
                             f"({type(_ce).__name__}: {_ce}); the root postcheck "
                             f"still runs it")
        # Deliverable validation parity for EVERY package-producing kind and
        # for both declared and whole-directory (undeclared) packages (F14):
        # the postcheck validates DOCX, TeX and derived PDFs through
        # `_validate_stage_package`; the pre-flight used to skip non-DOCX
        # failures, undeclared packages and rewrite/integrate entirely.
        try:
            _vmod = _format_module()
            if _vmod is not None:
                _v_inp = sb / ("self" if kind == "integrate" else "base")
                _validate_stage_package(None, {}, d, _v_inp, errs, warns)
        except Exception as _ve:                                  # noqa: BLE001
            errs.append(f"VALIDATION: the deliverable check could not run "
                        f"({type(_ve).__name__}: {_ve}); the package is UNVALIDATED")
        if kind == "revise":
            # The ledger contract: one row per finding id the reviser had to
            # resolve. This is the check that failed every attempt of two real
            # revise sessions (their rows lived under a key the reader did not
            # know); it now runs BEFORE the marker too.
            frozen = findings_from_sandbox(sb, sandbox_audit_record(sb))
            # Coerce every id exactly like frozen_finding_ids(): a numeric
            # `{"id": 1}` used to be dropped here while the postcheck required
            # "1", so the pre-flight certified a ledger the postcheck rejected
            # (F075).
            ids = []
            for f in frozen:
                fid = str(f.get("id") or "").strip()
                if fid and fid not in ids:
                    ids.append(fid)
            total = len(ids) if (sb / FINDINGS_REL).exists() else None
            _frozen_error = None
            _findings_path = sb / FINDINGS_REL
            if _findings_path.exists():
                _frozen_doc = read_json(_findings_path, revive=False, lenient=True)
                if not isinstance(_frozen_doc, dict) \
                        or not isinstance(_frozen_doc.get("findings"), list):
                    # "Present but malformed" is NOT an all-clean review: the
                    # authoritative postcheck fails such a ledger, so the
                    # pre-flight must not certify it first.
                    total = None
                    _frozen_error = (f"{FINDINGS_REL} present but malformed; the revision "
                                     f"ledger cannot be accepted as all-clean")
            lerrs, lwarns = revision_ledger_problems(d, ids, total,
                                                     "revised/revision_report.json",
                                                     frozen_error=_frozen_error)
            errs.extend(lerrs)
            warns.extend(lwarns)
            # Pre-flight parity for the removal accounting: the postcheck fails
            # a ledger that reports a removed finding sentence as `fixed`. The
            # pre-flight reports the same verdict as a warning because it cannot
            # see the orchestrator's own dangling-reference removals (they live
            # in the run record, not in the sandbox); the postcheck is
            # authoritative.
            _removals = finding_removal_problems(
                sb / "base", d, frozen,
                final_status=revision_ledger_final_status(d))
            _rerr, _rwarn = finding_removal_messages(_removals, "revised/")
            warns.extend(_rerr + _rwarn)
            # PRE-FLIGHT PARITY for the two postcheck families that failed the
            # neohet reviser: deliverable validation and the "no new finding-tier
            # family" regression. The postcheck runs both; a selfcheck that omits
            # them reported "the paperwork checks passed" on a package the
            # postcheck then rejected. The pre-flight applies the same detectors
            # to the same declared submitted set, so the two verdicts agree.
            # The regression scan already ran in `stage_source_gates`, for
            # this stage and the other two package kinds alike.
            # PRE-FLIGHT PARITY, fourth family: the M30 source-hierarchy ledger.
            # `postcheck_revise` fails a package whose seeded M30 rows carry no
            # disposition, and the 2026-11-01 revise arm lost its second attempt
            # to exactly that while this pre-flight said "the paperwork checks
            # passed". `frozen` is this branch's own frozen list, read above.
            merr, mwarn = m30_hierarchy_problems(sb, frozen, pkg=pkg)
            errs.extend(merr)
            warns.extend(mwarn)
        if kind == "integrate":
            _frozen_int = _selfcheck_consumed_findings(sb, rec, str(rec.get("id") or ""))
            merr, mwarn = m30_hierarchy_problems(sb, _frozen_int, pkg=pkg)
            errs.extend(merr)
            warns.extend(mwarn)
            donors = []
            if (sb / "others").is_dir():
                try:
                    donors = [p.name for p in sorted((sb / "others").iterdir())
                              if p.is_dir()]
                except OSError as exc:
                    errs.append(f"integrate: others/ cannot be listed ({exc}); the "
                                f"donor set is UNKNOWN")
            led = integration_ledger_report(d, donors, expect_both_levels=False)
            if led["rows"] and led["donors_absent"]:
                errs.append(f"integrate: {INTEGRATION_LEDGER_REL} does not name donor(s) "
                            f"{', '.join(led['donors_absent'][:4])} in its `donor` column")
            if led["rows"] and led["missing_finding"]:
                errs.append(f"integrate: {len(led['missing_finding'])} ledger row(s) do not "
                            f"state their `finding effect` (preserves/undoes <id> or none)")
            if led["rows"] and led["missing_artifact"]:
                errs.append(f"integrate: {len(led['missing_artifact'])} ledger row(s) carry no "
                            f"`artifact` (a before/after pair for a small row, an outline diff "
                            f"for a large row) -- the row cannot be re-checked")
            # The postcheck's OWN Rule 1B detectors, verbatim: this pre-flight
            # used to check only the artifact and the parse, so a ledger the
            # postcheck hard-fails (an unverified port, a missing revalidated
            # verdict, a blank verdict) previewed as a pass (F127).
            if led["rows"]:
                if led["missing_verdict"]:
                    errs.append(f"integrate: {len(led['missing_verdict'])} ledger row(s) carry "
                                f"no `verdict` (port / keep-self / synthesize / "
                                f"ignore-cosmetic, or `dropped -- not in force`) -- without it no row is classified as an "
                                f"edit, so Rule 1B cannot be enforced")
                if led["invalid_verdict"]:
                    errs.append(f"integrate: {len(led['invalid_verdict'])} ledger row(s) carry a "
                                f"`verdict` outside port / keep-self / synthesize / "
                                f"ignore-cosmetic, or `dropped -- not in force` -- an unclassified row is not a disposed "
                                f"difference: " + "; ".join(led["invalid_verdict"][:4]))
                if led["invalid_size"]:
                    errs.append(f"integrate: {len(led['invalid_size'])} ledger row(s) carry a "
                                f"`size` outside small / large -- the size-class requirement "
                                f"cannot be read: " + "; ".join(led["invalid_size"][:4]))
                if led["legacy_ports"]:
                    errs.append("integrate: DIFF_LEDGER.md has no `revalidated` column but "
                                "carries port/synthesize row(s) -- Rule 1B forbids editing an "
                                "unverified item; record the column and the confirmed/rejected "
                                "verdict")
                elif led["legacy_no_revalidated"]:
                    errs.append("integrate: DIFF_LEDGER.md has no `revalidated` column; "
                                "new runs must record one (Rule 1B cannot be enforced)")
                elif led["missing_revalidated"]:
                    errs.append(f"integrate: {len(led['missing_revalidated'])} ledger row(s) "
                                f"carry no `revalidated` verdict (Rule 1B requires "
                                f"confirmed/rejected per item)")
                if led["invalid_revalidated"]:
                    errs.append(f"integrate: {len(led['invalid_revalidated'])} ledger row(s) "
                                f"carry a `revalidated` value other than confirmed/rejected: "
                                + "; ".join(led["invalid_revalidated"][:4]))
                if led["invalid_ports"]:
                    errs.append(f"integrate: {len(led['invalid_ports'])} port/synthesize row(s) "
                                f"lack `revalidated: confirmed` -- Rule 1B forbids editing an "
                                f"unverified item: " + "; ".join(led["invalid_ports"][:4]))
            if not led["rows"]:
                # SAME policy as `postcheck_integrate`: with donors the ledger
                # must account for each one, so a header-only/unparseable table
                # is an ERROR there and must not preview as a warning (F185).
                _msg = (f"{INTEGRATION_LEDGER_REL} carries no ledger row (a "
                        f"header-only or unparseable table cannot account for any "
                        f"difference; the per-difference artifacts, the size classes "
                        f"and the finding-effect column cannot be checked)")
                if donors:
                    errs.append(f"integrate: {_msg} -- every donor needs at least "
                                f"its no-difference row")
                else:
                    warns.append(_msg)
            # Contract: the round's frozen discovery list is reconciled by id --
            # a resolution cannot be lost between the revise arm and the
            # integrated package.
            seed_ids = ([str(f.get("id")) for f in
                         discovery_findings_of(sb / DISCOVERY_SEED_DIR)]
                        if (sb / DISCOVERY_SEED_DIR).is_dir() else [])
            errs.extend(discovery_ledger_reconciliation_problems(
                sb / INTEGRATION_LEDGER_REL, seed_ids))
        if kind == "rewrite":
            _frozen_rw = _selfcheck_consumed_findings(sb, rec, str(rec.get("id") or ""))
            merr, mwarn = m30_hierarchy_problems(sb, _frozen_rw, pkg=pkg)
            errs.extend(merr)
            warns.extend(mwarn)
            level = _prompt_rewrite_level(sb)
            if level and (sb / REWRITE_REPORT_REL).is_file():
                declared = None
                _report = read_text_bounded(sb / REWRITE_REPORT_REL)
                declared = (re.search(r"(?im)^\s*(?:[-*]\s*)?LEVEL\s*[:=]\s*"
                                      r"(structural|sentence)\b",
                                      _report[:4000]) if _report else None)
                if declared is None:
                    warns.append(f"rewrite: REWRITE_REPORT.md does not state the arm's level "
                                 f"({level!r}) on its own line (`Level: {level}`)")
                elif declared.group(1).lower() != level:
                    errs.append(f"rewrite: REWRITE_REPORT.md declares level "
                                f"{declared.group(1).lower()!r} but this arm is {level!r} -- "
                                f"write the level this arm's prompt declares")
        # W-12's language pass: one row per change plus one coverage row per step.
        # The postcheck routes both families through `strict_dispositions(ctx)`
        # (`check_language_pass`); the pre-flight has no Ctx, so it reads the
        # same recorded policy from the enclosing run root (F113).
        lp = language_pass_report(d)
        if not lp["present"]:
            (errs if strict else warns).append(
                f"{kind}: no work/R6_language.md -- the L1-L11 language pass is a "
                f"required artifact of every package-producing stage: one row per change "
                f"plus one coverage row per step (including the steps that changed "
                f"nothing)")
        elif lp["missing"]:
            (errs if strict else warns).append(
                f"{kind}: the language pass covers {11 - len(lp['missing'])}/11 steps; no "
                f"coverage row for {', '.join(lp['missing'])} (a step with no row is an "
                f"unaudited step)")
        visual = {REWRITTEN_DIR: VISUAL_ARTIFACT_REWRITTEN,
                  REVISED_DIR: VISUAL_ARTIFACT_REVISED,
                  INTEGRATED_DIR: VISUAL_ARTIFACT_INTEGRATED}.get(pkg)
        if visual and d.is_dir() and word_docs_present([d]):
            check_visual_artifact(sb / visual, f"the visual-inspection record {visual}",
                                  errs, warns, sandbox=sb, render_roots=[d])
    elif kind in ("judge", "post_repair_judge"):
        sj = scores_json_of(sb, kind)
        jr = sb / "judge_review"
        if not (jr.is_dir() and any(p.is_file() for p in jr.rglob("*"))):
            errs.append("judge_review/ is missing or empty: the corpus inventory and the sweep "
                        "artifacts are required there")
        if sj is None:
            errs.append("scores.json is missing from the sandbox root or does not parse as a "
                        "JSON object")
        else:
            # The sheet's own schema, ledger arithmetic and coverage map, through
            # the postcheck's validator. The issued labels ARE the sandbox's
            # `field/` directories, and the session's opaque token is the sheet's
            # own target_id (the postcheck holds the real value); what this
            # reproduces exactly is everything the session can get wrong.
            labels = {}
            if (sb / "field").is_dir():
                try:
                    labels = {p.name: p.name for p in sorted((sb / "field").iterdir())
                              if p.is_dir()}
                except OSError as exc:
                    errs.append(f"judge: field/ cannot be listed ({exc}); the issued "
                                f"label map is UNKNOWN")
            _prompt_text = (str(prompt_text) if prompt_text is not None
                            else (read_text_bounded(sb / PROMPT_FILE) or ""))
            _issued = re.search(r'"target_id"\s*:\s*"([^"]+)"', _prompt_text or "")
            if _issued:
                token = _issued.group(1)
            else:
                token = None
                warns.append(
                    "judge: the issued target_id token could not be read from this "
                    "sandbox's prompt; target_id verification stays a root-only "
                    "postcheck family")
            _sheet_tid = sj.get("target_id")
            jrec = {"id": run_id or sb.name, "kind": "judge",
                    "round": (int(r) if r else None), "label_map": labels,
                    "judge_target_token": token,
                    "target_id": token if token is not None else _sheet_tid,
                    "judge_index": sj.get("judge_index"),
                    "contract": JUDGE_CONTRACT_VERSION}
            verrs, vwarns = validate_judge_sheet(sj, jrec)
            errs.extend(verrs)
            warns.extend(vwarns)
            # Contract v5: the judge's OWN discovery pass (one disposed file per
            # side), reproduced from THIS sandbox so the session's pre-flight
            # reports exactly what the postcheck would reject.
            derrs, dwarns = judge_discovery_problems(sb, jrec)
            errs.extend(derrs)
            warns.extend(dwarns)
        if word_docs_present([sb / "target", sb / "field"]):
            check_visual_artifact(jr / "artifacts" / "VIS_visual.md",
                                  f"the visual-inspection record {VISUAL_ARTIFACT_JUDGE}",
                                  errs, warns, sandbox=sb, render_roots=[jr])
        # THE JUDGE'S OWN M20 MUST CATCH THE TARGET'S FMT-CL1. The postcheck
        # derives the rows from `code_side_evidence` (which needs the root's
        # caption/profile policy); the FORMAT scan needs only the policy file the
        # sandbox already carries, and `seed_format_policy_file` ships the
        # `cover_letter` block precisely so a session can reproduce FMT-CL1. The
        # FMT-CL1 detector reads nothing else from the policy.
        _fpol = read_json(sb / "format_policy.json", revive=False, lenient=True)
        _fmt = scan_format_in_sources([(sb / "target", "", CORPUS_EXCLUDE_TOP)],
                                      policy=_fpol if isinstance(_fpol, dict) else None)
        _cl_rows = [r for r in ((_fmt or {}).get("rows") or [])
                    if str(r.get("rule") or "").upper() in COVER_LETTER_STAMP_RULES]
        if _cl_rows:
            errs.extend(judge_cover_letter_artifact_problems(sb, _cl_rows))
    return (not errs), errs, warns
def _cmd_selfcheck_impl(args) -> None:
    """`selfcheck`: print the postcheck's paperwork verdict for one sandbox."""
    sb = Path(args.sandbox).expanduser().resolve()
    ok, errs, warns = sandbox_selfcheck(sb, args.stage, args.run_id or sb.name,
                                        args.round or 0)
    print(f"SELF-CHECK  stage={args.stage}  sandbox={sb}")
    for w in warns:
        print(f"  [warn] {w}")
    for e in errs:
        print(f"  [FAIL] {e}")
    if ok:
        print(f"  [ok]   the paperwork checks passed: the postcheck's own detectors found "
              f"nothing to reject"
              + (" (the seeds that need the run's own state -- M2 references, "
                 "IDENTIFIERS, GENE_LEDGER -- and the checks that read the root still "
                 "run at postcheck time)" if not warns else ""))
        raise SystemExit(0)
    print(f"  {len(errs)} problem(s): fix them, re-run this check, and write the completion "
          f"marker LAST (the postcheck reads the same files)")
    raise SystemExit(1)


INTERNAL_ARTIFACT_RES = (
    ("an internal AI-review session URL",
     re.compile(r"https?://(?:chat\.z\.ai|sorryios\.ai|chatgpt\.com/share|poe\.com|"
                r"claude\.ai/chat|gemini\.google\.com|chat\.deepseek\.com|"
                r"aistudio\.google\.com|chatglm\.[a-z]+)[^\s)\]}>\"']*", re.I)),
    ("the pipeline's re-authoring ledger",
     re.compile(r"(?i)\bREPLACEMENT\s+LEDGER\b|\bmachine[- ]readable\s+exceptions\b")),
    # The pipeline's stage artifacts are named with UNDERSCORES (the published
    # copy may carry a version token): matching the prose spellings ("revision
    # report") would flag an author's own words, so the identifiers are
    # required, while "machine-readable exceptions" above already catches the
    # ledger's own vocabulary in running text.
    ("the pipeline's own stage report",
     re.compile(r"(?i)\b(?:REWRITE_REPORT|REWRITE-REPORT|DIFF_LEDGER|DIFF-LEDGER|"
                r"REVISION_REPORT|REVISION-REPORT|VISUAL_CHECK|VISUAL-CHECK|"
                r"MANUAL_STEPS|MANUAL-STEPS)\b")),
    # `CHANGELOG.md` is ALSO an ordinary code-project artifact: a software paper
    # may legitimately name its own changelog, even in a "revision history"
    # sentence. Only a pipeline-specific path or bookkeeping phrase makes it
    # internal material.
    ("the pipeline's own stage report",
     re.compile(r"(?i)(?:\brevised[/\\]CHANGELOG\.md\b"
                r"|\bthe pipeline'?s\b[^.\n]*\bCHANGELOG\.md\b"
                r"|\b(?:stage report|round ledger|revision ledger|hand-?off)\b"
                r"[^.\n]*\bCHANGELOG\.md\b"
                r"|\bCHANGELOG\.md\b[^.\n]*\b(?:stage report|round ledger|"
                r"revision ledger|hand-?off)\b)")),
    ("an internal working note that names this pipeline's stages",
     re.compile(r"(?i)\b(?:round\s*\d+\s*winner|a1\s*/\s*base|judge (?:sheet|wave)|"
                r"stage postcheck)\b")),
    # The 2026-10-15 neohet package shipped these two shapes in `code/README.md`
    # -- the file the code stage writes beside the code -- and neither the
    # identifier list above nor the stage-name pattern caught them:
    #   * "No frozen finding asks for a code change." / "The 31 effective
    #     findings of this round (17 F-*, 13 X-*, 1 AU-*)";
    #   * "the pipeline's own ledger/report", "this run", "the decision".
    # The SPELLINGS are quoted from that run's own hand-off records, so they
    # identify the pipeline's vocabulary rather than an author's. `\bthis run\b`
    # is deliberately NOT here: "in this run we used X" is ordinary Methods
    # prose; the self-referential note always says which pass wrote it
    # ("this run's ...", "in this run,"), and the phrases below are the ones the
    # real notes use.
    # "the 31 effective findings of this round" is the pipeline's own count of a
    # review round; "the effective findings were summarized" is ordinary Methods
    # prose, so the COUNT phrase requires the round, and the bare noun phrase is
    # read as a finding id only in the pipeline's `F-012`/`X-907` shapes.
    ("the pipeline's finding ledger (a review round's own item vocabulary)",
     re.compile(r"(?i)\b\d[\d,\s]*\s+(?:effective|frozen|admitted)\s+"
                r"(?:findings?|concerns?)\b"
                r"|\b(?:the|its)\s+(?:effective|frozen|admitted)\s+"
                r"(?:findings?|concerns?)\s+of\s+(?:this|the)\s+round\b"
                r"|\bfindings? of this round\b"
                # A bare `F-12` is ALSO an ordinary reagent/cell-line label
                # ("the F-12 antibody labelled X-12 cells"). The pipeline's
                # finding ids are zero-padded to at least three digits AND occur
                # in a ledger-specific context ("a frozen finding", a findings
                # table/row, a disposition) -- the bare word "finding" in
                # ordinary scientific prose is not that context, or "confirm the
                # finding" about the F-012 antibody would be a blocking row.
                r"|^(?=.*\b(?:(?:frozen|admitted|effective|review)\s+finding|"
                r"finding\s+(?:ledger|table|list|row|id)|review\s+round|"
                r"dispositions?|ledger|audit|severity|category)\b)"
                r".*\b(?:F|X|AU)-\d{3,4}\b")),
    ("a stage note that narrates HOW this package was produced",
     re.compile(r"(?i)\bthe pipeline'?s own (?:ledger|report|bookkeeping|hand-?off)\b"
                # A bare "this run's" / "a review session" is ordinary Methods
                # prose ("this run's temperature was 37 C", "a review session was
                # held"). Require the pipeline-specific collocation the real
                # stage notes use (F037).
                r"|\bthis run'?s (?:ledger|report|bookkeeping|hand-?off|findings?|"
                r"round record|stage record|sessions?)\b"
                r"|\b(?:review|judge|audit|integration|revise|rewrite) "
                r"(?:session|pass|wave) (?:filed|recorded|wrote|written|produced|"
                r"reported|generated|ran|run|found|created|closed|says|notes?|listed)\b"
                r"|\bthe decision, with its evidence\b"
                r"|\bwhat the author must do\b")),
)
PACKAGE_TEXT_EXTS = (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst", ".json", ".csv",
                     ".tsv", ".bib", ".html", ".htm", ".xml", ".yml", ".yaml", ".ini",
                     ".cfg", ".log", ".py", ".sh", ".r", ".m", ".jl")
PACKAGE_TEXT_BYTES_LIMIT = 2_000_000


def internal_artifact_rows(root: Path, limit: int = 40) -> list:
    """PKG-1: shipped files that carry the pipeline's/author's internal material.

    Evidence areas (`raw-data/`, the feedback areas) are the author's own
    provenance and are never read as prose, so they are skipped -- the rule is
    about the SUBMISSION surface (and the case that prompted it sat at the
    corpus top level as `raw-data.README.md`). Rows never delete anything: the
    author decides whether a file is removed or rewritten.

    The scan covers every text file the package calls manuscript-side content
    (`code/` included: a revision session writes `code/README.md` there, and the
    2026-10-15 neohet package shipped one naming its review round's own item
    ids). It is NOT scoped to the declared submitted set -- a file the package
    carries, that a READER can open, is part of what the package hands over,
    whichever glob its name matches.
    """
    rows, seen = [], set()
    root = Path(root)
    if not root.is_dir():
        return rows
    # `rglob` silently skips an unreadable subdirectory, so a package that hides
    # internal material there looked CLEAN. The shared walker records the gap;
    # turn it into a named coverage row instead of a partial clean result (F19).
    _gaps: list = []
    for p in _iter_tree_files(root, gaps=_gaps):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        # `limit` bounds the WHOLE result, gap rows included: the size-cap and
        # unreadable branches used to append without a check, so N damaged files
        # produced an unbounded report (F106).
        if len(rows) >= limit:
            return rows
        if is_evidence_rel(rel):
            continue
        if is_author_to_complete_readme_name(p.name) \
                or (is_non_submitted_readme_name(p.name) and "/" not in rel):
            # The author's TOP-LEVEL README*.md/.txt is package documentation and
            # is dropped from the submission, so PKG-1 does not gate it. A README
            # inside a shipped directory (`code/README.md`) is exactly the file
            # this scan exists for: the docstring below names that motivating
            # case, and the basename-only predicate used to exempt it too.
            continue
        if p.suffix.lower() not in PACKAGE_TEXT_EXTS:
            continue
        try:
            if p.stat().st_size > PACKAGE_TEXT_BYTES_LIMIT:
                # A file too large to scan is a COVERAGE GAP, never a clean
                # result: the bare `continue` let a 2.4 MB notes file carry the
                # pipeline's own ledger through the blocking PKG-1 gate unseen
                # (F11). The PKG-2 scan records its own gap the same way.
                rows.append({
                    "rule": "PKG-1", "severity": "low", "fix": "none", "file": rel,
                    "line": 0, "gap": True, "advisory": True,
                    "detail": (f"{rel}: the file is too large to scan "
                               f"({p.stat().st_size} bytes > {PACKAGE_TEXT_BYTES_LIMIT}), so "
                               f"its internal working material was NOT checked; inspect it by "
                               f"hand")})
                continue
            text = p.read_text("utf-8", "replace")
        except OSError as e:
            # An unreadable text file is the same coverage gap the size cap
            # already records: the bare `continue` delivered an empty PKG-1 list
            # for a file nobody read, which reads as "no internal material"
            # (F092).
            rows.append({
                "rule": "PKG-1", "severity": "low", "fix": "none", "file": rel,
                "line": 0, "gap": True, "advisory": True,
                "detail": (f"{rel}: the file could not be read "
                           f"({type(e).__name__}: {e}), so its internal working material "
                           f"was NOT checked; inspect it by hand")})
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for label, pattern in INTERNAL_ARTIFACT_RES:
                m = pattern.search(line)
                if not m:
                    continue
                key = (rel, label)
                if key in seen:
                    continue
                seen.add(key)
                rows.append({
                    "rule": "PKG-1", "severity": "high", "file": rel, "line": i,
                    "evidence": f"{line.strip()[:160]!r}: {label}",
                    "detail": "this file is part of the submission package but carries "
                              "internal working material (an internal review session, the "
                              "pipeline's own ledger/report, or a stage note); a reviewer "
                              "reading it sees how the package was produced instead of the "
                              "science -- remove the file or strip the internal text",
                    "fix": "manual"})
                if len(rows) >= limit:
                    return rows
    for _gap in sorted(set(_gaps)):
        if len(rows) >= limit:
            break
        rows.append({
            "rule": "PKG-1", "severity": "low", "fix": "none",
            "file": str(_gap), "line": 0, "gap": True, "advisory": True,
            "detail": (f"{_gap}: the directory could not be listed, so the files it "
                       f"hides were NOT scanned for internal working material; inspect "
                       f"it by hand")})
    return rows
