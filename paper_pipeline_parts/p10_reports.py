# -*- coding: utf-8 -*-
# Part 10/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

from pathlib import PurePosixPath


def lookup_network_available(kind=None, timeout: float = None) -> bool:
    """Cached per-kind probe: can this lookup kind reach a public API?

    A transient failure at one endpoint family must not disable every lookup
    class. An HTTP answer (including 404) means the API is reachable.
    """
    if isinstance(kind, (int, float)) and timeout is None:
        timeout, kind = kind, None
    kind_key = str(kind or "default").strip().lower()
    if kind_key not in LOOKUP_PROBE_URLS:
        kind_key = "default"
    if kind_key in _LOOKUP_PROBE:
        return bool(_LOOKUP_PROBE[kind_key])
    ok = False
    try:
        import urllib.error
        import urllib.request
        for url in LOOKUP_PROBE_URLS.get(kind_key) or LOOKUP_PROBE_URLS["default"]:
            try:
                rq = urllib.request.Request(
                    url, headers={"User-Agent": "paper-pipeline/3.5 (probe)"})
                try:
                    with urllib.request.urlopen(
                            rq, timeout=timeout or LOOKUP_PROBE_TIMEOUT) as r:
                        if int(getattr(r, "status", 200)) == 200:
                            ok = True
                            break
                except urllib.error.HTTPError:
                    ok = True
                    break
            except Exception:                                         # noqa: BLE001
                continue
    except Exception:                                                 # noqa: BLE001
        ok = False
    _LOOKUP_PROBE[kind_key] = ok
    return ok

# =====================================================================
# REPORTS / STATUS
# =====================================================================

# `write_text_atomic` is defined ONCE, in p04_utils. The parts are executed in
# order into one module namespace, so a second definition here (the old
# `write_text_atomic(path, text)` with no `encoding=` argument and no Path
# conversion) silently shadowed the tested p04 implementation for every caller
# (F16). Do not add a duplicate in this part.

# ---------------------------------------------------------------- lookup evidence
# A lookup row's verdict is the orchestrator's budgeted lookup.  The review
# session may legitimately re-derive an identifier in its sandbox (the review
# skill's M22 instruction says so) and record that lookup in the disposition.
# Commit 47682ef made `not checked` + `OK` a failure without reading that
# evidence; a row `OK — verified in sandbox (NCBI eutils): ... returns 1 record
# hit(s)` was a real lookup and must not be rejected as "without a lookup".
# The check below therefore rejects only a positive closure that is NOT backed
# by either the orchestrator's conclusive verdict OR a recorded re-derivation
# (method + concrete result).  A bare `OK` over an unprobed row still fails.
_LOOKUP_EVIDENCE_TABLES = {
    "IDENTIFIERS.md": {"verdict": "verification", "absent_is_finding": True},
    "M2_references.md": {"verdict": "resolver", "absent_is_finding": True},
    "PLACEHOLDER_LOOKUP.md": {"verdict": "verdict", "absent_is_finding": False},
    "GENE_LEDGER.md": {"verdict": "verification", "absent_is_finding": True},
}
_LOOKUP_NONANSWER_PREFIXES = (
    "skipped", "not selected", "error", "not checked", "not verified",
    "unchecked", "not tested", "not run", "not looked up", "no network",
    "unable",
)
_LOOKUP_POSITIVE_RE = re.compile(
    r"^\s*(?:ok|okay|clean|pass|passed|verified|resolves?|resolved|valid|"
    r"present|correct|complete|done|yes)\b", re.I)
# The disposition must name HOW the sandbox re-derived the identifier and WHAT
# concrete result it got.  `verified in sandbox` alone is not enough: the
# commit's concern was a disposition asserting a lookup that never happened.
_LOOKUP_REDERIVATION_METHOD_RE = re.compile(
    r"(?i)\b(?:sandbox|re-?deriv(?:e|ed|ation)?|crossref|datacite|ncbi|eutils|"
    r"github(?:\s+api)?|orcid(?:\s+public\s+api)?|doi\.org|handle\s+registry|"
    r"openalex|europe\s*pmc|zenodo|hgnc|manual(?:ly)?)\b")
_LOOKUP_REDERIVATION_RESULT_RE = re.compile(
    r"(?i)(?:\breturns?\s+(?:count\s+)?[\d,]+|\bcount\s+[\d,]+|"
    r"\b\d+\s+(?:record|hit|result)s?\b|"
    r"\bid\s+\d+\s+(?:is|=)\s+\S+|"
    r"\bis\s+(?:GSE|GSM|SRP|SRR|PRJNA|PRJEB|PRJDB|SAMN|SAMD|ERP|ERS|ERR)[A-Za-z0-9]+\b|"
    r"\brecords?\b|\bhits?\b|\bresolves?\b|\bresolved\b|\bregistered\b|"
    r"\bmatches?\b|\bfound\b|\baccessible\b|\bpublic\b|\bexists?\b)")
_LOOKUP_DUPLICATE_CLOSURE_RE = re.compile(
    r"(?i)\b(?:not\s+a\s+second\s+(?:reference\s+)?entry|parse\s+artifact|"
    r"same\s+(?:work|entry|reference|article)|"
    r"already\s+(?:cited|listed|present|appears)|duplicate\s+of)\b")


def _lookup_disposition_documents_duplicate(value) -> bool:
    """True when a positive M2 closure explains a duplicate/parse-artifact row.

    The M2 seed's duplicate-DOI signal is emitted only when the SAME DOI occurs
    in two parsed entries; a table row glued onto the last reference entry can
    carry a DOI that occurs nowhere else, so its seeded code signal is blank.
    A truthful disposition naming the duplicate occurrence / Table-1 parse
    artifact is a valid closure and must not demand a lookup verdict.
    """
    text = str(value or "")
    return bool(_lookup_disposition_is_positive(text)
                and re.search(r"(?i)\bduplicat(?:e|ed|ion)\b", text)
                and _LOOKUP_DUPLICATE_CLOSURE_RE.search(text))


def _lookup_verdict_state(value) -> str:
    """Classify one seeded lookup verdict without trusting a bare `OK`."""
    text = str(value or "").strip().lower()
    if not text:
        return "empty"
    head = re.split(r"[:—–-]", text, 1)[0].strip()
    if head.startswith("found") and not head.startswith("not found"):
        return "found"
    if head.startswith("absent") and not head.startswith("not absent"):
        return "absent"
    if any(head.startswith(p) for p in _LOOKUP_NONANSWER_PREFIXES):
        return "non_answer"
    if head.startswith(("not ", "no ")):
        return "non_answer"
    return "unknown"


def _lookup_disposition_is_positive(value) -> bool:
    return bool(_LOOKUP_POSITIVE_RE.match(str(value or "")))


def _lookup_has_rederivation_evidence(value) -> bool:
    """True when the disposition records a concrete re-derived lookup.

    Both the method/source (sandbox, Crossref, NCBI eutils, GitHub API, …) and a
    concrete result (hits, records, resolves, matches, found, …) are required.
    This accepts the rows that commit 47682ef wrongly rejected while still
    rejecting `OK — verified` with no evidence of a performed lookup.
    """
    text = str(value or "")
    return bool(_LOOKUP_REDERIVATION_METHOD_RE.search(text)
                and _LOOKUP_REDERIVATION_RESULT_RE.search(text))


def lookup_evidence_problems(sb: Path, root=None, snapshot_stage=None) -> list:
    """Rows whose positive closure has no conclusive verdict and no re-derivation.

    The 2026-12-13 commit 47682ef added a check that treated the seeded
    `verification` cell as the only possible evidence.  The review sessions
    legitimately re-derived identifiers in their sandbox and wrote the method
    and result in the disposition; those closures are valid and are accepted
    here.  A disposition that merely says `OK` (or `verified`) without recording
    either an orchestrator verdict or a concrete re-derivation is still not
    evidence.
    """
    parser = globals().get("parse_markdown_blocks")
    if parser is None:
        return []
    roots = [Path(sb) / GUIDED_REVIEW_DIR / "artifacts", Path(sb) / "audit"]
    problems = []
    snapshot_tables, snapshot_identities, snapshot_m2_evidence = {}, {}, []
    # In an audit sandbox, guided_review/artifacts is the upstream review's
    # frozen table, so its pin snapshot is the review's, not the audit's.
    # `snapshot_stage=""` explicitly disables the pin (e.g. synthesized review).
    stage_name = (Path(sb).name if snapshot_stage is None
                  else str(snapshot_stage or ""))
    if root is not None and stage_name:
        snap = None
        for _snap_name in seed_evidence_stage_names(stage_name):
            snap = read_json(Path(root) / "reports" / "seed_evidence"
                             / f"{_snap_name}.json", revive=False, lenient=True)
            if isinstance(snap, dict):
                break
        if isinstance(snap, dict) and isinstance(snap.get("tables"), dict):
            snapshot_tables = snap["tables"]
        if isinstance(snap, dict) and isinstance(snap.get("identities"), dict):
            snapshot_identities = snap["identities"]
        if isinstance(snap, dict) and isinstance(snap.get("m2_evidence"), list):
            snapshot_m2_evidence = snap["m2_evidence"]
    for table, spec in _LOOKUP_EVIDENCE_TABLES.items():
        verdict_col = spec["verdict"]
        for dirp in roots:
            path = dirp / table
            if not path.is_file():
                continue
            blocks = parser(path)
            headers = [[str(h or "").strip().lower()
                        for h in block.get("header") or []] for block in blocks]
            _companions = {
                "IDENTIFIERS.md": {"document", "kind", "value"},
                "M2_references.md": {"document", "entry", "identifier",
                                     "code signal", "resolved work"},
                "PLACEHOLDER_LOOKUP.md": {"source", "kind", "query"},
                "GENE_LEDGER.md": {"document", "symbol"},
            }.get(table, set())
            _seeded_shape = any(set(h) & (_companions | {verdict_col}) for h in headers)
            if blocks and _seeded_shape \
                    and not any(verdict_col in header for header in headers):
                problems.append(
                    f"{path.relative_to(sb).as_posix()}: the seeded lookup table {table} "
                    f"is missing its {verdict_col!r} column; a session may not rename or "
                    f"delete an orchestrator-owned lookup column")
            if blocks and _seeded_shape and not any(
                    any("disposition" in h or h in ("resolution",) for h in header)
                    for header in headers):
                problems.append(
                    f"{path.relative_to(sb).as_posix()}: the seeded lookup table {table} "
                    f"is missing its disposition/resolution column; a session may not "
                    f"rename or delete it")
            expected_verdicts = snapshot_tables.get(table)
            if isinstance(expected_verdicts, list):
                actual_verdicts = []
                for block, header in zip(blocks, headers):
                    if verdict_col not in header:
                        continue
                    v_i = header.index(verdict_col)
                    for row in block.get("rows") or []:
                        cells = [row.get(h, "") for h in header]
                        actual_verdicts.append(cells[v_i] if v_i < len(cells) else "")
                for i, expected in enumerate(expected_verdicts):
                    if i >= len(actual_verdicts):
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: seeded lookup row "
                            f"{i + 1} is missing from the {table}; a session may not "
                            f"delete an orchestrator-seeded row")
                        break
                    actual = actual_verdicts[i]
                    if " ".join(str(actual).split()) != " ".join(str(expected).split()):
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: the orchestrator-owned "
                            f"{verdict_col} cell was changed from {expected!r} to "
                            f"{actual!r}; a session may not edit a seeded lookup "
                            f"verdict -- record a concrete sandbox re-derivation in the "
                            f"disposition instead")
            if table == "M2_references.md" and snapshot_m2_evidence:
                m2_cells = []
                for block in blocks:
                    header = [str(h or "").strip().lower()
                              for h in block.get("header") or []]
                    if not all(c in header for c in ("code signal", "resolved work")):
                        continue
                    for row in block.get("rows") or []:
                        m2_cells.append([row.get("code signal"), row.get("resolved work")])
                for i, expected in enumerate(snapshot_m2_evidence):
                    if i >= len(m2_cells):
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: seeded M2 row "
                            f"{i + 1} is missing from the {table}")
                        break
                    actual = m2_cells[i]
                    if [" ".join(str(v or "").split()) for v in actual] != [
                            " ".join(str(v or "").split()) for v in expected]:
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: the seeded M2 "
                            f"code signal/resolved work was changed from {expected!r} "
                            f"to {actual!r}; those are the orchestrator's lookup "
                            f"evidence, not session-editable cells")
            expected_identities = snapshot_identities.get(table)
            if table == "PLACEHOLDER_LOOKUP.md" \
                    and isinstance(expected_identities, list):
                marker_rows = []
                for block in blocks:
                    header = [str(h or "").strip().lower()
                              for h in block.get("header") or []]
                    if not all(c in header for c in ("source", "kind", "query")):
                        continue
                    for row in block.get("rows") or []:
                        if str(row.get("source") or "").strip().lower() == "placeholder":
                            marker_rows.append([row.get("source"), row.get("kind"),
                                                row.get("query")])
                for i, expected in enumerate(expected_identities):
                    if i >= len(marker_rows):
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: seeded marker row "
                            f"{i + 1} is missing from the {table}")
                        break
                    actual = marker_rows[i]
                    if [" ".join(str(v or "").split()) for v in actual] != [
                            " ".join(str(v or "").split()) for v in expected]:
                        problems.append(
                            f"{path.relative_to(sb).as_posix()}: the seeded marker "
                            f"identity was changed from {expected!r} to {actual!r}; "
                            f"a session may not rewrite the query/kind/source of a "
                            f"seeded lookup row")
            for block in blocks:
                header = [str(h or "").strip().lower() for h in block.get("header") or []]
                if verdict_col not in header:
                    continue
                disposition_col = next(
                    (h for h in header if "disposition" in h or h in ("resolution",)),
                    None)
                if not disposition_col:
                    continue
                v_i = header.index(verdict_col)
                d_i = header.index(disposition_col)
                for row in block.get("rows") or []:
                    cells = [row.get(h, "") for h in header]
                    if len(cells) <= max(v_i, d_i):
                        continue
                    verdict = str(cells[v_i] or "").strip()
                    disposition = str(cells[d_i] or "").strip()
                    if table == "PLACEHOLDER_LOOKUP.md" and "source" in header:
                        # Legacy seeds wrote EVERY lookup kind here; only the
                        # marker rows are this table's decision rows.
                        if str(cells[header.index("source")] or "").strip().lower() \
                                != "placeholder":
                            continue
                    if table == "M2_references.md" and "code signal" in header:
                        # A duplicate-DOI/year-token row closes on the seeded
                        # CODE signal, not on a lookup verdict; the M2 seed
                        # explicitly asks for that closure. A parse-artifact
                        # row whose DOI occurs only once (a Table-1 row glued
                        # onto the last reference entry) has no seeded signal;
                        # accept a disposition that names the duplicate /
                        # parse-artifact closure without demanding a lookup.
                        if str(cells[header.index("code signal")] or "").strip():
                            continue
                        if _lookup_disposition_documents_duplicate(disposition):
                            continue
                    if not _lookup_disposition_is_positive(disposition):
                        continue
                    state = _lookup_verdict_state(verdict)
                    unsupported = (state in ("non_answer", "empty", "unknown")
                                   or (state == "absent" and spec["absent_is_finding"]))
                    if state == "found" or not unsupported:
                        continue
                    if _lookup_has_rederivation_evidence(disposition):
                        continue
                    problems.append(
                        f"{path.relative_to(sb).as_posix()}: the row closes as "
                        f"{disposition[:45]!r} while its own {verdict_col} cell says "
                        f"{verdict!r}; a positive closure needs the orchestrator's "
                        f"conclusive verdict or a recorded re-derivation method and "
                        f"result (e.g. `verified in sandbox (NCBI eutils): ... returns "
                        f"N record hit(s)`), not a bare closure")
    return problems


def audit_lookup_evidence_problems(sb: Path, ctx, rec: dict) -> list:
    """The audit sees the review's frozen tables: pin them against the review seed.

    A synthesized review has no review lookup snapshot; disable the pin there
    rather than comparing the frozen copy with the audit's own lookup budget.
    """
    stage = ("" if frozen_review_is_synthesized(ctx)
             else (rec.get("upstream_run_id") or ""))
    return lookup_evidence_problems(sb, root=getattr(ctx, "root", None),
                                    snapshot_stage=stage)


def _tbl(rows: list, header: list) -> str:
    # A cell carrying a pipe or a newline (an agent error, a warning) used to
    # split the Markdown row/table. `md_table_cell` is the repository's one
    # cell encoder; apply it BEFORE measuring widths so the borders match.
    rows = [[md_table_cell(c) for c in r] for r in rows]
    header = [md_table_cell(h) for h in header]
    widths = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    sep = "-+-".join("-" * w for w in widths)
    lines = [" | ".join(h.ljust(w) for h, w in zip(header, widths)), sep]
    lines += [" | ".join(r[i].ljust(w) for i, w in enumerate(widths)) for r in rows]
    return "\n".join(lines)


def _ledger_cell(items) -> str:
    """One CSV cell for a comparison's ledger side ('tier/severity: evidence')."""
    if not isinstance(items, list):
        return ""
    parts = []
    for it in items:
        if not isinstance(it, dict):
            continue
        tier = str(it.get("tier") or "?").strip()
        sev = str(it.get("severity") or "?").strip()
        ev = " ".join(str(it.get("evidence") or "").split())
        parts.append(f"{tier}/{sev}: {ev[:120]}")
    return " | ".join(parts)


def write_raw_scores(ctx: Ctx, rounds_data: list) -> Path:
    """Every directed score, exactly as collected (audit trail)."""
    p = ctx.reports_dir / "raw_scores.csv"
    rows = []
    for rd in rounds_data:
        for rec in ctx.runs(kind="judge", round_no=rd["round"]):
            sj = rec.get("scores")
            # A judge record's `scores` is schema-accepted as any JSON value;
            # `.get` on a list/string aborted the whole audit writer (F013).
            sj = sj if isinstance(sj, dict) else {}
            # A judge record's `label_map` is schema-accepted as any JSON
            # value; a truthy list/string aborted the whole audit writer with
            # AttributeError at `lm.get(...)`.
            lm = rec.get("label_map") or {}
            lm = lm if isinstance(lm, dict) else {}
            # `comparisons` is agent-written and only the object wrapper is
            # guarded: a scalar here used to abort the raw-score audit write.
            _comparisons = sj.get("comparisons")
            _comparisons = _comparisons if isinstance(_comparisons, list) else []
            for comp in _comparisons:
                if not isinstance(comp, dict):
                    continue
                label = comp.get("opponent_label")
                rows.append({"round": rd["round"], "judge_run": rec["id"],
                             "judge_index": rec.get("judge_index"),
                             "target_id": rec.get("target_id"),
                             "opponent_label": label,
                             "opponent_id": lm.get(_norm_opponent_label(label)),
                             "score": comp.get("score"),
                             # Judge contract v2: the graded basis and the ledger
                             # behind the integer, kept in the audit trail so the
                             # calibration of every score is inspectable.
                             "basis": comp.get("basis"),
                             "resolved": _ledger_cell(comp.get("resolved")),
                             "introduced": _ledger_cell(comp.get("introduced")),
                             # str() on purpose: agent-written JSON is revived by
                             # read_json, so a literal "Infinity" note would come
                             # back as a float and break slicing.
                             "reason": (str(comp.get("reason")) if comp.get("reason")
                                        else "")[:200]})
    fields = ["round", "judge_run", "judge_index", "target_id", "opponent_label",
              "opponent_id", "score", "basis", "resolved", "introduced", "reason"]
    return write_csv_atomic(p, fields, rows)


# The columns of a round's own raw-score file. The first block is the FLAT LIST
# every statistic is computed from (`member` + `credited`), the second the sheet
# the entry came from (the same provenance the whole-pipeline raw_scores.csv
# keeps), so a reader can recompute the median/mean AND see which session moved
# them.
ROUND_RAW_SCORE_FIELDS = ("round", "member", "credited", "direction", "opponent_id",
                          "opponent_label", "source_judge_run", "source_judge_index",
                          "sheet_target", "score_as_written", "basis", "resolved",
                          "introduced", "reason", "member_n", "member_median",
                          "member_mean")


def write_round_raw_scores(ctx: Ctx, r: int, agg: dict = None, name: str = None) -> Path:
    """`reports/round<r>_raw_scores.csv`: the exact flat lists behind median/mean.

    ONE row per directed score in the member's own frame:

      * `direction = own`      the member's own judge session scored it against
                               `opponent_id`; `credited` is that integer;
      * `direction = received` another member's session scored THAT member against
                               this one; the entry in this member's list is the
                               negation, so `credited = -score_as_written`. Here
                               `opponent_id` is the SOURCE sheet's target, so
                               `opponent_label` names that target
                               (`sheet_target`), never the label the source sheet
                               used for this member: copying the latter made the
                               (opponent_id, opponent_label) pair identify a
                               different version (F166).

    `member_n` / `member_median` / `member_mean` repeat the RECORDED statistic for
    the member on every one of its rows, so the file answers "why do the median
    and the mean disagree?" without a join: the two statistics are computed from
    exactly the `credited` column of the rows below them. `run` writes this as soon
    as a round is aggregated (decided or not -- an incomplete panel's scores are
    just as inspectable) and `decide` back-fills any round that predates the file.
    """
    r = int(r)
    if agg is None:
        field = [str(v) for v in (ctx.round_rec(r).get("field") or [])]
        agg = aggregate_round(ctx, r, field) if field else {"score_rows": [], "stats": {},
                                                            "field": []}
    stats = agg.get("stats") or {}
    order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    rows = []
    for row in agg.get("score_rows") or []:
        st = stats.get(row["member"]) or {}
        out = dict(row)
        if str(out.get("direction") or "") == "received":
            # The row's opponent is the SOURCE sheet's target; in that sheet the
            # target is identified by its version id, not by an issued label.
            # Copying the sheet's `opponent_label` here named this row's MEMBER,
            # so (opponent_id, opponent_label) pointed at a different version
            # (F166). Only relabel when the two columns really are the same
            # version, so a hand-built row is never rewritten on a guess.
            _target = str(out.get("sheet_target") or "")
            if _target and _target == str(out.get("opponent_id") or ""):
                out["opponent_label"] = _target
        out["member_n"] = st.get("n")
        out["member_median"] = st.get("median")
        # The docstring promises the RECORDED statistic, and the ranking
        # compared aggregate_round's unrounded fmean; rounding to 6 dp made the
        # file unable to reproduce that value (F137).
        out["member_mean"] = (st["mean"]
                              if isinstance(st.get("mean"), (int, float)) else None)
        rows.append(out)
    rows.sort(key=lambda x: (order.get(str(x["member"]), 10 ** 6), str(x["member"]),
                             str(x["direction"]) != "own", str(x["source_judge_run"] or ""),
                             str(x["opponent_id"] or "")))
    # `name` lets the diagnostic LLM defect triage write its TP-only counterpart
    # (`round<r>_triageTP_raw_scores.csv`) with the same writer; the default
    # keeps every existing caller byte-identical.
    p = ctx.reports_dir / (name or f"round{r}_raw_scores.csv")
    return write_csv_atomic(p, ROUND_RAW_SCORE_FIELDS, rows)


# The columns of a round's issue-census file: ONE row per (version, tier,
# severity), so a chain of runs concatenates into a trend table without parsing
# the report. `own`/`peer` keep the two ledger sources apart (see
# build_issue_census), `per_session` is the field-size-stable rate, and `run` is
# the pipeline root's name so rows from several runs can be told apart.
ISSUE_CENSUS_FIELDS = ("run", "round", "version", "tier", "severity", "own", "peer",
                       "total", "per_session",
                       # The counts are raw per-session mentions (no
                       # cross-sheet or per-session deduplication); the rates
                       # divide them by the opportunities.
                       "own_rate", "peer_rate",
                       # `own`/`peer` are the raw counts; the *_raw columns are
                       # retained as compatibility aliases and the *_merged
                       # columns stay zero because no dedup mode is active.
                       "raw_own", "raw_peer", "merged_own", "merged_peer",
                       "dedup_mode",
                       "own_sessions", "peer_sessions", "own_opps", "peer_opps",
                       "sessions_expected")


def issue_census_rows(ctx: Ctx, r: int, agg: dict) -> list:
    """The flat (version, tier, severity) rows of one round's issue census."""
    rows = []
    run = ctx.root.name
    order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    for vid, c in (agg.get("issue_census") or {}).items():
        for tier in BASIS_TIERS:
            t = (c.get("tiers") or {}).get(tier) or {}
            for sev in SEVERITIES:
                s = (t.get("severities") or {}).get(sev) or {}
                rows.append({"run": run, "round": int(r), "version": vid, "tier": tier,
                             "severity": sev, "own": int(s.get("own") or 0),
                             "peer": int(s.get("peer") or 0),
                             "total": int(s.get("total") or 0),
                             "per_session": s.get("per_session"),
                             "own_rate": s.get("own_rate"),
                             "peer_rate": s.get("peer_rate"),
                             "raw_own": int(s.get("raw_own") or 0),
                             "raw_peer": int(s.get("raw_peer") or 0),
                             "merged_own": int(s.get("merged_own") or 0),
                             "merged_peer": int(s.get("merged_peer") or 0),
                             "dedup_mode": c.get("dedup_mode") or "off",
                             "own_sessions": c.get("own_sessions"),
                             "peer_sessions": c.get("peer_sessions"),
                             "own_opps": c.get("own_opps"),
                             "peer_opps": c.get("peer_opps"),
                             "sessions_expected": c.get("sessions_expected")})
    rows.sort(key=lambda x: (order.get(str(x["version"]), 10 ** 6), str(x["version"]),
                             BASIS_TIERS.index(x["tier"]), SEVERITIES.index(x["severity"])))
    return rows


def write_round_issue_census(ctx: Ctx, r: int, agg: dict = None,
                             name: str = None) -> Path:
    """`reports/round<r>_issue_census.csv`: issues per version, tier and severity.

    It answers "how many issues of each tier does each version carry, and who
    found them (own sweep vs peer comparison)" -- the number a chain of runs
    compares across rounds. The census feeds the raw severity burden of the
    median-first ranking key; the sibling `round<r>_issue_matrix.csv` and
    `round<r>_issue_cumulative.csv` are report diagnostics over the raw counts.
    ONE row per (version, tier, severity), zeros included, so the file's shape
    is stable across rounds and runs even when a round's sheets carry no ledger
    rows.
    """
    r, agg = _issue_file_agg(ctx, r, agg)
    p = ctx.reports_dir / (name or f"round{r}_issue_census.csv")
    return write_csv_atomic(p, ISSUE_CENSUS_FIELDS, issue_census_rows(ctx, r, agg))


def _issue_file_agg(ctx: Ctx, r: int, agg: dict = None) -> tuple:
    """(round, aggregation) for the census/matrix/cumulative writers."""
    r = int(r)
    if agg is None:
        rec = ctx.round_rec(r)
        field = [str(v) for v in (rec.get("field") or [])]
        # Re-aggregate the recorded field. The census is raw: there is no
        # dedup mode to read from today's configuration, and no legacy round
        # is re-ranked under a mode it was never decided with.
        agg = (aggregate_round(ctx, r, field)
               if field else {"issue_census": {}, "field": []})
    return r, agg


# The columns of the round's DEFECT LIST (the census's long form): one row per
# defect mention the panel filed, carrying the meta an operator asks about
# per defect -- the version it belongs to, who found it (own sweep vs peer
# comparison), the sheet it came from and the target/opponent of that
# comparison, the frozen check id, the defect class (`tier`), the severity rung,
# and the sheet's own evidence sentence as the verbal description. `counted`/
# `merged_into` are compatibility columns: every row is counted (`yes`) and no
# row is merged, so the two files stay consistent with the no-dedup contract.
DEFECT_LIST_FIELDS = ("run", "round", "defect_id", "version", "source", "side",
                      "target_version", "peer_version", "session", "judge_index",
                      "check", "tier", "severity", "evidence",
                      "dedup_mode", "counted", "merged_into",
                      "comparison_score", "comparison_basis")


def defect_list_rows(ctx: Ctx, r: int, agg: dict) -> list:
    """The flat rows of one round's defect list (see DEFECT_LIST_FIELDS)."""
    rows = agg.get("issue_rows")
    if rows is None:
        # A round aggregated by a pipeline OLDER than this report carries no
        # row list; re-deriving it from the round's judge sheets (the same
        # observations the census uses) keeps the file available for it.
        rows = _defect_rows_by_reaggregation(ctx, r)
    field_order = {str(v): i for i, v in enumerate(agg.get("field") or [])}
    session_index = {}
    for rec in ctx.runs(kind="judge", round_no=int(r)):
        session_index[str(rec.get("id"))] = rec.get("judge_index")
    out = []
    for i, row in enumerate(rows, 1):
        out.append({
            "run": ctx.root.name, "round": int(r),
            "defect_id": f"r{int(r)}-D{i:04d}",
            "version": row.get("version"), "source": row.get("source"),
            "side": row.get("side"), "target_version": row.get("target_version"),
            "peer_version": row.get("peer_version"),
            "session": row.get("session"),
            "judge_index": session_index.get(str(row.get("session"))),
            "check": row.get("check"), "tier": row.get("tier"),
            "severity": row.get("severity"), "evidence": row.get("evidence"),
            "dedup_mode": row.get("dedup_mode"),
            "counted": row.get("counted"), "merged_into": row.get("merged_into"),
            "comparison_score": row.get("comparison_score"),
            "comparison_basis": row.get("comparison_basis")})
    out.sort(key=lambda x: (field_order.get(str(x["version"]), 10 ** 6),
                            str(x["version"]),
                            -SEVERITIES.index(str(x["severity"]))
                            if str(x["severity"]) in SEVERITIES else 0,
                            BASIS_TIERS.index(str(x["tier"]))
                            if str(x["tier"]) in BASIS_TIERS else len(BASIS_TIERS),
                            str(x["target_version"]), str(x["peer_version"]),
                            str(x["session"])))
    for i, row in enumerate(out, 1):
        row["defect_id"] = f"r{int(r)}-D{i:04d}"
    return out


def _defect_rows_by_reaggregation(ctx: Ctx, r: int) -> list:
    """Re-derive one round's defect rows from its judge sheets (never invents)."""
    rec = ctx.round_rec(int(r))
    field = [str(v) for v in (rec.get("field") or [])]
    if not field:
        return []
    # The defect list is the census's raw long form; there is no dedup mode to
    # preserve across a re-decision.
    return list(aggregate_round(ctx, int(r), field).get("issue_rows") or [])


def write_round_defects(ctx: Ctx, r: int, agg: dict = None, name: str = None) -> Path:
    """`reports/round<r>_defects.csv`: EVERY defect the round's panel filed.

    The issue census answers "how many issues of each class does each version
    still carry"; this file answers "WHICH ones, on which version, found against
    which comparison, and what does the sheet say about it" -- one row per
    defect mention, with the version it is attributed to, its source (own/peer),
    the comparison's target and opponent, the frozen check id, the defect class
    (`tier`), the severity rung, and the sheet's own evidence sentence as the
    verbal description. `counted`/`merged_into` are retained as compatibility
    columns; every row is counted and no row is merged. Rows are ordered by
    the version (field order), then severity (critical first), then defect class in
    the scoring priority order.
    """
    r, agg = _issue_file_agg(ctx, r, agg)
    rows = defect_list_rows(ctx, r, agg)
    p = ctx.reports_dir / (name or f"round{r}_defects.csv")
    return write_csv_atomic(p, DEFECT_LIST_FIELDS, rows)


PAIRWISE_DEFECT_FIELDS = ("run", "round", "target", "opponent", "judge", "side",
                          "severity", "tier", "check", "evidence", "comparison_score",
                          "comparison_basis")


def _pairwise_judged_cells(agg: dict) -> set:
    """(target, opponent, judge) triples that actually received a score."""
    out = set()
    for row in (agg or {}).get("score_rows") or []:
        target = str(row.get("sheet_target") or "")
        if str(row.get("direction") or "") == "received":
            opponent = str(row.get("member") or "")
        else:
            opponent = str(row.get("opponent_id") or "")
        judge = str(row.get("source_judge_run") or "")
        if target and opponent and judge and target != opponent:
            out.add((target, opponent, judge))
    return out


def pairwise_defect_matrix(agg: dict, r: int) -> dict:
    """Build the target-vs-opponent / judge / defects matrix from RAW rows."""
    field = [str(v) for v in (agg or {}).get("field") or []]
    issues = list((agg or {}).get("issue_rows") or [])
    judged = _pairwise_judged_cells(agg)
    judges = sorted({str(x.get("session") or "") for x in issues} |
                    {j for _t, _o, j in judged})
    judges = [j for j in judges if j]
    by_cell = {}
    for row in issues:
        key = (str(row.get("target_version") or ""), str(row.get("peer_version") or ""),
               str(row.get("session") or ""))
        by_cell.setdefault(key, []).append(row)
    matrix = {}
    markdown_rows = []
    for target in field:
        matrix[str(target)] = {}
        for opponent in field:
            if opponent == target:
                continue
            cells = {}
            md_cells = []
            for judge in judges:
                key = (str(target), str(opponent), judge)
                got = by_cell.get(key) or []
                is_judged = key in judged
                cells[judge] = {
                    "judged": is_judged,
                    "defects": [
                        {"side": str(x.get("side") or ""),
                         "severity": str(x.get("severity") or ""),
                         "tier": str(x.get("tier") or ""),
                         "check": str(x.get("check") or ""),
                         "evidence": str(x.get("evidence") or "")}
                        for x in got],
                }
                md_cells.append(_pairwise_md_cell(got, is_judged))
            matrix[str(target)][str(opponent)] = cells
            markdown_rows.append((target, opponent, md_cells))
    summary = []
    for vid in field:
        counts = severity_counts_from_census(vid, (agg or {}).get("issue_census") or {})
        summary.append({"version": vid,
                        "critical": (counts or {}).get("critical"),
                        "major": (counts or {}).get("major"),
                        "minor": (counts or {}).get("minor"),
                        "burden": burden_int_from_counts(counts)})
    return {"run": None, "round": int(r), "field": field, "judges": judges,
            "matrix": matrix, "rows": [{"target": t, "opponent": o, "cells": c}
                                       for t, o, c in markdown_rows],
            "summary": summary}


def _pairwise_md_cell(defects, judged: bool) -> str:
    if not judged:
        return "—"
    if not defects:
        return ""
    parts = []
    for d in defects:
        side = "T" if str(d.get("side")) == "introduced" else "O"
        text = (f"{side}: {d.get('severity')}/{d.get('tier')} "
                f"{d.get('check')} — {d.get('evidence')}")
        parts.append(md_table_cell(text))
    return "<br>".join(parts)


def pairwise_defect_markdown(matrix: dict) -> str:
    judges = matrix.get("judges") or []
    lines = ["| target vs opponent | " + " | ".join(judges) + " |",
             "|---|" + "|".join("---" for _ in judges) + "|"]
    for row in matrix.get("rows") or []:
        label = f"{row['target']} vs {row['opponent']}"
        lines.append("| " + label + " | " + " | ".join(row.get("cells") or []) + " |")
    if matrix.get("summary"):
        lines += ["", "| version | #critical | #major | #minor | burden |",
                  "|---|---|---|---|---|"]
        for s in matrix["summary"]:
            lines.append("| {version} | {critical} | {major} | {minor} | {burden} |".format(
                **{k: ("-" if s.get(k) is None else s.get(k))
                   for k in ("version", "critical", "major", "minor", "burden")}))
    return "\n".join(lines) + "\n"


def write_round_pairwise_defects(ctx: Ctx, r: int, agg: dict = None,
                                 name_prefix: str = None) -> dict:
    """Write the raw pairwise defect matrix (Markdown, CSV, JSON)."""
    r, agg = _issue_file_agg(ctx, r, agg)
    matrix = pairwise_defect_matrix(agg, r)
    matrix["run"] = getattr(getattr(ctx, "root", None), "name", "unknown")
    prefix = name_prefix or f"round{r}"
    reports_dir = getattr(ctx, "reports_dir", None)
    if reports_dir is None:
        root = getattr(ctx, "root", None)
        if root is None:
            return {"matrix": matrix, "markdown": None, "csv": None, "json": None}
        reports_dir = Path(root) / "reports"
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    md_path = reports_dir / f"{prefix}_pairwise_defects.md"
    write_text_atomic(md_path, pairwise_defect_markdown(matrix))
    csv_rows = []
    _run_name = matrix.get("run") or getattr(getattr(ctx, "root", None), "name", "unknown")
    for x in (agg or {}).get("issue_rows") or []:
        csv_rows.append({"run": _run_name, "round": int(r),
                         "target": x.get("target_version"),
                         "opponent": x.get("peer_version"),
                         "judge": x.get("session"),
                         "side": x.get("side"), "severity": x.get("severity"),
                         "tier": x.get("tier"), "check": x.get("check"),
                         "evidence": x.get("evidence"),
                         "comparison_score": x.get("comparison_score"),
                         "comparison_basis": x.get("comparison_basis")})
    csv_path = reports_dir / f"{prefix}_pairwise_defects.csv"
    write_csv_atomic(csv_path, PAIRWISE_DEFECT_FIELDS, csv_rows)
    json_path = reports_dir / f"{prefix}_pairwise_defects.json"
    write_json_atomic(json_path, matrix)
    return {"matrix": matrix, "markdown": md_path, "csv": csv_path, "json": json_path}


def _panel_num(value, fmt: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    try:
        return format(value, fmt)
    except (TypeError, ValueError):
        return "-"


def post_repair_panel_lines(r: int, rrec: dict) -> list:
    """Markdown lines for the separate pre/post-repair panel, if recorded."""
    pr = rrec.get("post_repair") if isinstance(rrec, dict) else None
    if not isinstance(pr, dict) or not (
            pr.get("used") or pr.get("aggregate") or pr.get("withheld")
            or pr.get("author_work_advisory")):
        return []
    raw_agg = pr.get("aggregate")
    agg = raw_agg if isinstance(raw_agg, dict) else {}
    stats = agg.get("stats") if isinstance(agg.get("stats"), dict) else {}
    census = agg.get("issue_census") if isinstance(agg.get("issue_census"), dict) else {}
    pre, post = str(pr.get("pre_champion") or ""), str(pr.get("post_champion") or "")
    final = str(pr.get("final_champion") or pre)
    L = ["#### Champion pre/post-repair panel (separate from the main field)", "",
         f"- audit mode: `{pr.get('audit_mode') or 'on-with-both-judged'}`; "
         f"panel: `{pre}` (pre-repair)"
         + (f" vs `{post}` (post-repair)" if post else "")
         + f"; judges per side: {pr.get('judges_per_side')}",
         f"- final champion: **{final}**"
         + (f"; reason: {pr.get('reason')}" if pr.get("reason") else ""),
         "- the scores below are **pair-relative** and are not comparable with the main "
         "field's medians.", ""]
    _wh = pr.get("withheld")
    if isinstance(_wh, dict) and _wh:
        L.append(f"- withheld repaired candidate: {str(_wh.get('reason') or '')[:400]}"
                 + (f"; candidate kept: `{_wh.get('candidate_kept')}`"
                    if _wh.get("candidate_kept") else ""))
        L.append("")
    _adv = pr.get("author_work_advisory")
    if isinstance(_adv, list) and _adv:
        L.append(f"- author-work advisory: {len(_adv)} item(s) recorded with the "
                 "decision (full list in the decision JSON and the champion run "
                 "record).")
        for item in _adv[:12]:
            if isinstance(item, dict):
                L.append(f"  - `{item.get('id') or '?'}`: "
                         f"{str(item.get('issue') or item.get('wrong') or '')[:200]}")
        if len(_adv) > 12:
            L.append(f"  - ... (+{len(_adv) - 12} more)")
        L.append("")
    if raw_agg is not None and not isinstance(raw_agg, dict):
        L.append(f"- WARNING: the post-repair aggregate is malformed "
                 f"({type(raw_agg).__name__}); the panel table is omitted.")
        L.append("")
        return L
    raw_stats = agg.get("stats")
    if raw_stats is not None and not isinstance(raw_stats, dict):
        L.append(f"- WARNING: the post-repair aggregate stats are malformed "
                 f"({type(raw_stats).__name__}); the panel table is omitted.")
        L.append("")
        return L
    if not (stats and pre and post
            and any(isinstance(stats.get(v), dict) for v in (pre, post))):
        if pr.get("applied"):
            L.append("- WARNING: the post-repair panel aggregate is missing or incomplete; "
                     "the table is omitted.")
            L.append("")
        return L
    rows = []
    for vid in (pre, post):
        st = stats.get(vid) if isinstance(stats.get(vid), dict) else {}
        counts = severity_counts_from_census(vid, census) or {}
        rows.append([vid,
                     _panel_num(st.get("median"), "g"),
                     _panel_num(st.get("mean"), ".2f"),
                     _panel_num(st.get("iqr"), "g"),
                     str(counts.get("critical")) if counts else "-",
                     str(counts.get("major")) if counts else "-",
                     str(counts.get("minor")) if counts else "-",
                     str(burden_int_from_counts(counts)) if counts else "-",
                     "pre-repair champion" if vid == pre else "post-repair champion"])
    L.append(_tbl(rows, ["member", "median", "mean", "IQR", "#critical", "#major", "#minor",
                         "burden", "note"]))
    L.append("")
    sel = pr.get("selection") if isinstance(pr.get("selection"), dict) else {}
    for line in (sel.get("trace") or []):
        L.append(f"- {line}")
    L.append("")
    L.append(f"Pairwise defects for this panel: "
             f"`reports/round{int(r)}_post_repair_pairwise_defects.md`; "
             f"raw data: `reports/round{int(r)}_post_repair_pairwise_defects.csv`.")
    L.append("")
    L.append(pairwise_defect_markdown(pairwise_defect_matrix(agg, int(r))))
    return L


def audit_panel_lines(r: int, sel: dict) -> list:
    """Markdown lines for the separate audit pre/post pair panels."""
    out = []
    panels = (sel or {}).get("audit_panels") if isinstance(sel, dict) else None
    if not isinstance(panels, dict):
        return out
    for key, panel in panels.items():
        if not isinstance(panel, dict):
            out += ["", f"#### Audit pair panel `{key}` (malformed)", "",
                    f"- WARNING: panel record is not an object "
                    f"({type(panel).__name__}); panel omitted.", ""]
            continue
        raw_agg = panel.get("aggregate")
        if raw_agg is not None and not isinstance(raw_agg, dict):
            out += ["", f"#### Audit pair panel `{key}` (malformed)", "",
                    f"- WARNING: panel aggregate is not an object "
                    f"({type(raw_agg).__name__}); panel table omitted.", ""]
            continue
        agg = raw_agg if isinstance(raw_agg, dict) else {}
        raw_stats = agg.get("stats")
        stats = raw_stats if isinstance(raw_stats, dict) else {}
        census = agg.get("issue_census") if isinstance(agg.get("issue_census"), dict) else {}
        if raw_stats is not None and not isinstance(raw_stats, dict):
            out += ["", f"#### Audit pair panel `{key}` (malformed)", "",
                    f"- WARNING: panel aggregate stats are not an object "
                    f"({type(raw_stats).__name__}); panel table omitted.", ""]
            continue
        pre, post = str(panel.get("pre_champion") or ""), str(panel.get("post_champion") or "")
        if not pre or not post:
            continue
        out += ["", f"#### Audit pair panel `{key}` (separate from the main field)", "",
                f"- panel: `{pre}` (pre-repair) vs `{post}` (post-repair); "
                f"final panel verdict: **{panel.get('final_champion')}**",
                "- report-only; pair-relative scores, not comparable with the main field.", ""]
        rows = []
        for vid in (pre, post):
            st = stats.get(vid) if isinstance(stats.get(vid), dict) else {}
            counts = severity_counts_from_census(vid, census) or {}
            rows.append([vid,
                         _panel_num(st.get("median"), "g"),
                         _panel_num(st.get("mean"), ".2f"),
                         _panel_num(st.get("iqr"), "g"),
                         str(counts.get("critical")) if counts else "-",
                         str(counts.get("major")) if counts else "-",
                         str(counts.get("minor")) if counts else "-",
                         str(burden_int_from_counts(counts)) if counts else "-"])
        out.append(_tbl(rows, ["member", "median", "mean", "IQR", "#critical",
                               "#major", "#minor", "burden"]))
        out.append("")
        _sel2 = panel.get("selection") if isinstance(panel.get("selection"), dict) else {}
        for line in (_sel2.get("trace") or []):
            out.append(f"- {line}")
        out.append("")
        prefix = panel.get("artifact_prefix") or f"round{int(r)}_{key}"
        out.append(f"Pairwise defects: `reports/{prefix}_pairwise_defects.md`.")
        out.append("")
        out.append(pairwise_defect_markdown(pairwise_defect_matrix(agg, int(r))))
    return out


def archive_review_outputs(ctx: Ctx, r: int) -> Path:
    """Copy a round's review deliverables into reports/round<r>_review/.

    The next round's reviewer gets them as its carry-over reference, and the
    operator keeps the frozen finding list even after the sandbox is pruned.
    Archive independent outputs even when one copy fails. Surface any loss to
    the round record so a later review can identify missing prerequisites.

    Under a `--review-split` round the MERGED finding list and the whole
    discovery round live in part B (`merge_review_parts` writes them there), so
    B is the archive source when it exists: reading only part A dropped every
    `X-*` finding and every `M37+` proposal from the next round's
    `prior_round/`, which made the convergence gate vacuous.
    """
    dst = ctx.reports_dir / f"round{int(r)}_review"
    # `mkdir(exist_ok=True)` accepts a symlink to an EXISTING directory and
    # `shutil.copy2` follows the parent, so a planted link redirected the
    # round's review deliverables outside the root. The atomic writers already
    # refuse a symlinked parent; this branch must too (F041).
    if dst.is_symlink():
        raise OSError(f"review archive incomplete: {dst} is a symlink; refusing to write "
                      f"the round's review deliverables through it")
    failures = []
    audit = review_audit_run(ctx, r)
    if audit is not None and audit.get("status") == "done":
        observations = ctx.sandbox_of(audit) / "audit" / "UNRESOLVED.md"
        if observations.is_file() and not observations.is_symlink():
            try:
                dst.mkdir(parents=True, exist_ok=True)
                write_text_atomic(dst / "audit_observations.md",
                                  observations.read_text(encoding="utf-8"))
            except (OSError, UnicodeError) as exc:
                failures.append(f"audit observations: {exc}")
    rec = ctx.run(rid_guided_review(r)) if guided_review_enabled(ctx) else None
    sb = ctx.sandbox_of(rec) if rec is not None else None
    b_sb = None
    if rec is not None:
        try:
            if review_split_of(ctx) != "off":
                rec_b = ctx.run(rid_guided_review_b(r))
                b_sb = ctx.sandbox_of(rec_b) if rec_b is not None else None
        except Exception:                                        # noqa: BLE001
            b_sb = None

        def _src(rel: str) -> Path:
            if b_sb is not None and (b_sb / rel).is_file():
                return b_sb / rel
            return sb / rel

        mapping = ((FINDINGS_REL, "findings.json"),
                   (FINDINGS_MD_REL, "findings.md"),
                   ("guided_review/round2/findings_extra.json", "findings_extra.json"),
                   ("guided_review/round2/findings_extra.md", "findings_extra.md"),
                   ("guided_review/round2/new_sweeps.md", "new_sweeps.md"),
                   ("guided_review/round2/round2_summary.md", "round2_summary.md"))
        for rel, name in mapping:
            p = _src(rel)
            # A FILE symlink is not a review deliverable: `copy2` would archive
            # the link target's bytes (outside content) as the round's frozen
            # finding list (F50/F51).
            if not p.is_file() or p.is_symlink():
                continue
            try:
                dst.mkdir(parents=True, exist_ok=True)
                if name == "findings_extra.json":
                    # Archive the MERGED list (the review's X-* rows plus the probe
                    # session's X-9xx rows), exactly as every downstream copy holds
                    # it. The next round's prior_round/ copy and its reconciliation
                    # gate then cover probe findings with no extra machinery -- a
                    # defect the probe found cannot vanish between rounds.
                    base = read_json(p, revive=False, lenient=True)
                    if isinstance(base, list):
                        # A list-form source is still the review's rows: normalize
                        # it so the merge KEEPS them instead of replacing the
                        # file with a probe-only document.
                        base = {"findings": [x for x in base if isinstance(x, dict)]}
                    elif not isinstance(base, dict):
                        base = None
                    merged, _rows, _remap = (
                        cold_start_merged_review_doc(ctx, r, base)
                        if base is not None else (None, [], {}))
                    if merged is not None:
                        write_json_atomic(dst / name, merged)
                        continue
                shutil.copy2(p, dst / name)
            except OSError as exc:
                failures.append(f"{p}: {exc}")
    # `--no-guided-review`: there is no guided-review sandbox, but the round's
    # frozen list is still the synthesized view the auditor/revisers read. Write
    # it where `review_findings_rows()` looks, or the archive (and the
    # decision report's finding list) silently loses every X-9xx row (F03).
    if frozen_review_is_synthesized(ctx):
        try:
            dst.mkdir(parents=True, exist_ok=True)
            _gap = (BOTH_REVIEWS_OFF_GAP if cold_start_review_of(ctx) == "off"
                    else GUIDED_REVIEW_GAP)
            write_json_atomic(dst / "findings.json", _frozen_review_doc(r, _gap))
            write_json_atomic(dst / "findings_extra.json",
                              {"findings": list(cold_start_findings_rows(ctx, r) or []),
                               "source": "cold_start_review", "guided_review": "off",
                               "named_gap": _gap})
        except OSError as exc:
            failures.append(f"synthesized review: {exc}")
    # The COLD-START REVIEW session's deliverables are archived beside the review's, so a
    # pruned root can still re-seed the same frozen list (`findings_cold_start_review.json`)
    # and the operator keeps the reproduction record with the round's review.
    cold_start_rec = ctx.run(rid_cold_start_review(r))
    if cold_start_rec is not None and str(cold_start_rec.get("status") or "") == "done":
        psb = ctx.sandbox_of(cold_start_rec)
        for rel, name in ((COLD_START_FINDINGS_REL, "findings_cold_start_review.json"),
                          (COLD_START_FINDINGS_MD_REL, "findings_cold_start_review.md"),
                          (COLD_START_COVERAGE_REL, "cold_start_coverage.md"),
                          (COLD_START_REPRO_REL, "cold_start_reproduction.md")):
            p = psb / rel
            if not p.is_file() or p.is_symlink():
                continue
            try:
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst / name)
            except OSError as exc:
                failures.append(f"{p}: {exc}")
    # A concern-scoped round's producer is the CONCERNS run: archive the ledger
    # and its coverage beside the review deliverables, so a pruned root keeps
    # the round's finding source (F03).
    if journal_is_scoped(ctx):
        con = ctx.run(rid_concerns(r))
        if con is not None and str(con.get("status") or "") == "done":
            csrc = ctx.sandbox_of(con) / "concerns"
            if csrc.is_dir():
                for p in sorted(csrc.iterdir()):
                    if not p.is_file() or p.is_symlink():
                        continue
                    try:
                        dst.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(p, dst / p.name)
                    except OSError as exc:
                        failures.append(f"{p}: {exc}")
    # The CSV export of the same findings rides beside the archive (one row per
    # finding, with the review's own evidence/explanation as the verbal
    # description), so an operator gets the round's defect list without parsing
    # JSON. Best-effort, like the archive itself.
    try:
        if any((dst / name).is_file() for name, _src in REVIEW_FINDINGS_SOURCES):
            write_round_review_findings(ctx, r)
    except OSError as exc:
        failures.append(f"review findings export: {exc}")
    if failures:
        raise OSError("review archive incomplete: " + "; ".join(failures))
    return dst


def named_gaps(ctx: Ctx) -> list:
    """Operator-chosen gaps that must travel with the decision (Rule 10).

    `--no-revision-audit` and the both-review-off plan are explicit opt-outs,
    not silent zeroes: the decision records them and never claims the round is
    clean.
    """
    gaps = []
    if not revision_chain_enabled(ctx):
        gaps.append("post-revise chain disabled at setup (--no-revision-audit): revision "
                    "arms were accepted without the independent audit/repair/verification")
    # The PLAN's scope, not the raw config list: a recorded round's contract wins
    # over a later config edit (see round_review_scope).
    if (not journal_is_scoped(ctx) and cold_start_review_of(ctx) == "off"
            and any(round_review_scope(ctx, _r) == "formatting-writing"
                    for _r in range(1, int(ctx.rounds_count()) + 1))):
        # The polish scope narrows the round's only review to M1/M3/M6-M12/M17-M20/
        # M24/M26/J3/J5, and its postcheck requires the rest to be disposed "out of
        # scope". With no cold-start review, NOTHING examines the content/scientific
        # classes that round: rule 8 forbids that being a silent zero.
        gaps.append("review scope formatting-writing with the cold-start review off: the "
                    "content/scientific classes (M2, M4, M5, M13-M16, M21-M23, M25, M27-M36, "
                    "J1, J2, J4) and the discovery round were out of scope and no other "
                    "review source examined them")
    if (not journal_is_scoped(ctx)
            # The PLANNER's own predicates: a legacy root with no
            # `cold_start_review` key plans NO probe, so reading `cfg.get(...,
            # "on")` here recorded no gap exactly when both sources were off.
            and not guided_review_enabled(ctx)
            and cold_start_review_of(ctx) == "off"):
        gaps.append("no review source was staged (--no-guided-review --no-cold-start-review): "
                    "the round ran rewrite/integration candidates only, with no revision pipeline")
    elif (not journal_is_scoped(ctx) and not guided_review_enabled(ctx)
            and cold_start_review_of(ctx) != "off"):
        # The guided review is the round's general checklist pass. With only the
        # cold-start review on, that class coverage is still a NAMED gap: the
        # decision must not read as if both review sources ran.
        gaps.append(GUIDED_REVIEW_GAP)
    _ph = normalize_author_tokens(ctx.cfg.get("author_tokens"))
    if _ph:
        # The operator tolerated author markers; the decision must say so
        # instead of reading as if the authors had supplied the information.
        gaps.append("author-only information carries tolerated placeholder marker(s) "
                    + ", ".join(repr(t) for t in _ph)
                    + "; the authors must supply the real values before submission")
    if isinstance(ctx.cfg.get("venue_pending"), dict):
        # setup postponed the venue-profile build: a root that never ran the
        # build cannot claim the venue's rules were applied.
        gaps.append("venue profile build postponed at setup (--no-build-profile): the "
                    "venue's rules were not authored when the root was created")
    gaps.extend(deliverable_audit_gaps(ctx))
    return gaps


def revision_token_status_label(revision_token: dict) -> str:
    """The human label for a package's revision-token state.

    A filename token that contradicts the content-derived token is a
    MISMATCH, not "legacy/not applied" (F28): "legacy/not applied" is reserved
    for a package whose filenames carry no token at all.
    """
    rt = revision_token if isinstance(revision_token, dict) else {}
    seen = [str(x) for x in (rt.get("tokens_seen") or []) if str(x).strip()]
    if rt.get("consistent"):
        return "consistent"
    if seen and rt.get("token"):
        return ("MISMATCH -- filename token(s) " + ", ".join(seen)
                + " do not match the content-derived token "
                + str(rt.get("token")))
    return "legacy/not applied"


def revision_verify_warnings(ctx: Ctx, round_no=None) -> list:
    """Unresolved post-repair verification reasons, for the AUTHOR to fix.

    The linear chain never loops back: these are warnings, not a failed
    attempt, and they must reach the person who can act on them. `round_no`
    restricts the report to the DECIDED round: a superseded round's warning is
    not a warning on the final package (F130).
    """
    out = []
    for rec in ctx.runs():
        if rec.get("kind") != "repair_verify":
            continue
        if round_no is not None and int(rec.get("round") or 0) != int(round_no):
            continue
        _rv = rec.get("repair_verify")
        _reasons = _as_list_of_text(
            _rv.get("warnings") if isinstance(_rv, dict) else None)
        # Rebuild from the verification AUDIT.json when available so a legacy
        # stored warning still names each row's kind (regressions were once
        # reported as unresolved plan defects).
        try:
            _asb = ctx.sandbox_of(rec) if hasattr(ctx, "sandbox_of") else (
                Path(getattr(ctx, "root", "")) / str(rec.get("sandbox") or ""))
            _aud = read_json(Path(_asb) / "AUDIT.json", revive=False, lenient=True)
            if isinstance(_aud, dict) and isinstance(_aud.get("rows"), list):
                _rows = _aud.get("rows") or []
                if _rows or _aud.get("blocked"):
                    _reasons = repair_verify_reason_lines(_rows,
                                                          _aud.get("blocked") or [])
        except Exception:                                         # noqa: BLE001
            pass
        if not _reasons:
            continue
        # Say whether the repaired candidate was actually admitted to the judge
        # field: unresolved verification rows now WITHHOLD it (F22/F25), so the
        # old "was still judged" wording contradicted the decision's field.
        _admit = "admitted to the judge field"
        try:
            _m = re.match(r"^r(\d+)_a(\d+)r_verify$", str(rec.get("id") or ""))
            _rn = int(rec.get("round") or (_m.group(1) if _m else 0) or 0)
            _admitted_ids = round_repaired_ids_run(ctx, _rn) if _m else []
            _vid = repaired_vid(int(_m.group(2)) - 1) if _m else ""
            if _m and _vid in _admitted_ids:
                _admit = "admitted to the judge field"
            else:
                _admit = "WITHHELD from the judge field"
        except Exception:                                            # noqa: BLE001
            if isinstance(_rv, dict):
                try:
                    if int(_rv.get("rows") or 0) > 0 or int(_rv.get("blocked") or 0) > 0:
                        _admit = "WITHHELD from the judge field"
                except (TypeError, ValueError):
                    pass
        for w in _reasons:
            out.append(f"{rec.get('id')} [{_admit}]: {w}")
    return out


# ---------------------------------------------------------------------
# Readiness / hand-off helpers
# Moved out of p12 (2026-12-01) so no maintained part exceeds the
# 10,000-line cap; they are part of the same loaded module.
# ---------------------------------------------------------------------

def submitted_filename_tokens(root: Path) -> dict:
    """{revision token: [submitted rel paths]} for the package's submitted set.

    The submitted set is the path-prefix rule (a `submi*` file or directory); a legacy
    package may still declare its set with a README glob. Any submitted file
    type can ship, so every submitted name is scanned for the 0x+12-hex token. A
    rebuilt derived PDF must carry the package token, but a read-only file the
    revision did not regenerate keeps its source token -- the readiness row
    names both instead of pretending the set is uniformly named.
    """
    # `Path("")` is `.`: an empty/absent package path must return nothing, or
    # the scan walks the operator's whole CWD (the 2026-12-01 handoff test hung
    # on exactly that).
    if not str(root or "").strip():
        return {}
    root = Path(root)
    if not root.is_dir():
        return {}
    decl, is_submitted = declared_submission_filter(root)
    if not decl.get("declared"):
        # Without a declared submitted set "every carried file" is a scan
        # convention, not the journal package: a raw-data/figure PDF's old
        # token would be reported as a mixed submission that does not exist.
        return {}
    out = {}
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if not is_submitted(rel):
            continue
        m = DOC_TOKEN_RE.search(p.stem)
        if m and DOCHASH_TOKEN_RE.match(m.group(0)[1:]):
            tok = m.group(0)[1:]
            out.setdefault(tok, []).append(rel)
    return out


def defect_triage_failure_note(r, res) -> str:
    """The decision problem for a defect triage that produced no verdict.

    The audit never feeds the ranking, so this is a REPORTED skipped check (the
    issue census is unconfirmed), not a certification blocker.
    """
    res = res if isinstance(res, dict) else {}
    rows = res.get("rows") or res.get("unverified") or 0
    return (f"round {r}: the LLM defect triage produced no verdict "
            f"({res.get('reason') or 'no reason recorded'}); {rows} defect row(s) were "
            f"NOT independently verified (TP/FP), so the issue census is unconfirmed")


def review_finding_index(ctx: Ctx, r) -> dict:
    """{finding id: frozen finding} from the round's archived review.

    The revision ledger records the verdict and the evidence, but not the
    finding's own severity/category/location. Those are frozen in
    `reports/round<r>_review/findings.json` (+ the cold-start `findings_extra`),
    so the delivered open items must join them here instead of reporting
    `severity: None` for every author item (the 2026-12-01 run did exactly
    that).
    """
    out = {}
    try:
        rn = int(r)
    except (TypeError, ValueError):
        return out
    d = ctx.reports_dir / f"round{rn}_review"
    for name in ("findings.json", "findings_extra.json"):
        doc = read_json(d / name, revive=False, lenient=True)
        if isinstance(doc, dict):
            rows = doc.get("findings")
            if not isinstance(rows, list):
                # A present archive with a non-list findings member is malformed,
                # not an iterable; skip it instead of crashing report generation.
                continue
        elif isinstance(doc, list):
            rows = doc
        else:
            continue
        for f in rows:
            if isinstance(f, dict) and f.get("id"):
                out.setdefault(str(f["id"]), f)
    return out


def carried_repair_items(ctx: Ctx, r, champion: str, frozen: dict = None) -> list:
    """Bounded-repair plan rows the pre-repair CHAMPION still carries.

    When `a{k}` wins and `a{k}r` is the repaired arm, a row the revision audit
    confirmed (and the repair applied only to `a{k}r`) is a defect the delivered
    package still has. `collect_open_review_items` reads only the champion's own
    ledger, so that row vanished from the author list -- the 2026-12-01 champion
    shipped the confirmed `dataset` singular with no RP-002 row anywhere. The
    plan/ledger are the repair chain's own records; a missing one is skipped
    (the repair may not have run), never invented.
    """
    if not champion or is_repaired_vid(champion):
        return []
    repaired = f"{champion}r"
    if not is_repaired_vid(repaired):
        return []
    try:
        # `rid_revision_audit` is 1-based over revise arms: a2 -> j=1.
        j = int(str(champion)[1:]) - 1
    except (TypeError, ValueError):
        return []
    try:
        rn = int(r)
    except (TypeError, ValueError):
        return []
    audit_sb = ctx.runs_dir / rid_revision_audit(rn, j)
    repair_sb = ctx.runs_dir / rid_revision_repair(rn, j)
    plan = read_json(revision_audit_dir(audit_sb) / "REPAIR_PLAN.json",
                     revive=False, lenient=True)
    ledger = None
    for rel in (REPAIR_POST_DIR, REVISED_DIR):
        ledger = read_json(repair_sb / rel / "REPAIR_LEDGER.json",
                           revive=False, lenient=True)
        if isinstance(ledger, dict):
            break
    plan_rows = (plan.get("rows") if isinstance(plan, dict) else None) or []
    ledger_rows = (ledger.get("rows") if isinstance(ledger, dict) else None) or []
    confirmed = {str(x.get("id")) for x in ledger_rows
                 if isinstance(x, dict) and str(x.get("verdict") or "").lower() == "confirmed"}
    out = []
    for row in plan_rows:
        if not isinstance(row, dict) or str(row.get("id")) not in confirmed:
            continue
        rel = str(row.get("file") or "")
        if not rel or _repair_bookkeeping_rel(rel):
            continue
        # A repair row that edits the package's own hand-off/declaration file
        # is bookkeeping, not a manuscript fix: the author's checklist already
        # describes that work, and re-adding it as a defect would be circular.
        if rel.rsplit("/", 1)[-1].lower() in (AUTHOR_TO_COMPLETE_README.lower(),
                                             "readme.md"):
            continue
        fids = [x for x in re.split(r"[|,\s]+", str(row.get("finding") or ""))
                if FINDING_ID_RE.fullmatch(str(x or ""))]
        sev = next((str((frozen or {}).get(fid, {}).get("severity") or "").strip()
                    for fid in fids if (frozen or {}).get(fid, {}).get("severity")), "")
        out.append({
            "id": str(row["id"]), "status": "manual-required",
            "check": f"confirmed repair row ({', '.join(fids) or 'no finding id'})",
            "severity": sev or None,
            "category": None, "location": rel,
            "evidence": (f"the revision audit confirmed this row and the bounded repair "
                         f"applied it only in `{repaired}`; the champion `{champion}` "
                         f"still carries the pre-repair text: "
                         f"{str(row.get('wrong') or '')!r} -> "
                         f"{str(row.get('correct') or '')!r}"
                         + (f" ({fids[0]})" if fids else "")),
        })
    return out


def write_final_manual_csv(ctx: Ctx, readme_path: Path, findings: dict = None) -> dict:
    """Write the DELIVERED CSV beside the author checklist (same rows, +2 columns).

    The checklist is the ONE classified inventory: `corpus.
    author_to_complete.md` after the publisher merged the stage rows and the
    revision-ledger items (de-duplicated by finding id). This reads THAT table
    and writes the sibling CSV with the authoritative severity and the scope of
    each item, so the two files cannot describe different work. The package's
    own four-column `MANUAL_TODO.csv` stays the in-package record; this sibling
    is the delivered index and is never submitted.
    """
    readme_path = Path(readme_path)
    csv_path = ctx.root / FINAL_CLEAN_TODO_CSV_NAME
    rows = []
    problems = []
    _readme_exists = readme_path.is_file()
    text = read_text_bounded(readme_path) if _readme_exists else None
    if text:
        rows, problems = manual_todo_rows_from_text(text)
    if not rows:
        # The README is the authoritative inventory and it carries no classified
        # table. The earlier `write_open_items_sibling` already wrote a valid CSV
        # from the package's own MANUAL_TODO.csv; deleting it here destroyed that
        # inventory. Keep it and record why it could not be refreshed. An
        # EXISTING but unreadable/over-budget README is not an empty checklist:
        # report the read failure, not "no classified table".
        _problem = (
            "the author checklist could not be read (it is a symlink/non-regular "
            "file, unreadable, or over the byte budget); the existing sibling CSV "
            "was kept unchanged"
            if (_readme_exists and text is None) else
            "the author checklist carries no classified TODO table; the existing "
            "sibling CSV was kept unchanged")
        problems = list(problems) + [_problem]
        return {"path": str(csv_path) if csv_path.is_file() else None,
                "rows": 0, "problems": problems}
    out = manual_todo_csv_rows(rows, findings or {})
    write_csv_atomic(csv_path, list(MANUAL_TODO_CSV_COLUMNS), out)
    # Keep the sibling manual-steps header's classified-row count in step with
    # the CSV this call just rewrote: the header was written by
    # `write_open_items_sibling` BEFORE the README merge added ledger rows.
    try:
        steps = ctx.root / FINAL_CLEAN_STEPS_NAME
        if steps.is_file():
            current = read_text_bounded(steps)
            if current:
                # `Open item(s)` is the ledger/open-items count written by
                # `write_open_items_sibling` and recorded in the manifest; do
                # not overwrite it with the classified-row count (F47). Only
                # the classified TODO count/table follow the final README.
                line = f"Classified TODO row(s): {len(out)}"
                # Rebuild the Markdown table from the SAME final README rows
                # the CSV was just written from (F37): updating only the header
                # left corpus.manual_steps.md showing fewer rows than its own
                # header, the README and the sibling CSV.
                updated = _replace_manual_todo_table(
                    current, rows,
                    source_table_lines=_manual_todo_table_lines(text))
                new_text, n = re.subn(
                    r"(?m)^Classified TODO row\(s\):.*$", line, updated, count=1)
                if not n:
                    new_text = updated
                if new_text != current:
                    write_text_atomic(steps, new_text)
    except (OSError, ValueError):
        pass
    # The README must name its machine-readable twin, or an author reading the
    # checklist never learns the CSV exists.
    try:
        pointer = (f"\nThe machine-readable index of this checklist is the sibling "
                   f"`{FINAL_CLEAN_TODO_CSV_NAME}` (same `T-` ids; adds the authoritative "
                   f"`severity` and the `scope` of each item).\n")
        current = read_text_bounded(readme_path) or ""
        if FINAL_CLEAN_TODO_CSV_NAME not in current:
            append_text_no_follow(readme_path, pointer)
    except OSError:
        pass
    return {"path": str(csv_path), "rows": len(out), "problems": problems}


def open_items_rows(open_items, key: str) -> list:
    """The object rows of one `open_items` member (items/discarded).

    A missing or non-list member yields [] instead of crashing a reader or
    iterating a scalar character-by-character; non-object entries are skipped.
    `open_items_member_problems` names the malformed member (F18).
    """
    if not isinstance(open_items, dict):
        return []
    raw = open_items.get(key)
    if not isinstance(raw, (list, tuple)):
        return []
    return [it for it in raw if isinstance(it, dict)]


def open_items_member_problems(open_items) -> list:
    """Named problems for malformed `open_items.items`/`discarded` members."""
    problems = []
    if not isinstance(open_items, dict):
        return problems
    for key in ("items", "discarded"):
        raw = open_items.get(key)
        if raw is None:
            continue
        if not isinstance(raw, (list, tuple)):
            problems.append(
                f"final_clean.open_items.{key} is not a list (it is a "
                f"{type(raw).__name__}); its open items could not be counted")
            continue
        bad = sum(1 for it in raw if not isinstance(it, dict))
        if bad:
            problems.append(
                f"final_clean.open_items.{key} contains {bad} non-object "
                f"item(s) that could not be read")
    return problems


def open_items_text(open_items: dict, limit: int = None) -> str:
    """The hand-off list as one text block (the MANUAL_STEPS file, else the rows).

    The sibling file is a STATUS document, not a console excerpt: it carries
    EVERY open item. A fixed 40-item cap silently dropped the tail while the
    header still reported the full count.
    """
    oi = open_items if isinstance(open_items, dict) else {}
    if oi.get("manual_steps_text"):
        return oi["manual_steps_text"].rstrip() + "\n"
    L = []
    _items = open_items_rows(oi, "items")
    _discarded = open_items_rows(oi, "discarded")
    for it in (_items[:limit] if limit else _items):
        L.append(f"* {it.get('id')} [{it.get('status')}] "
                 f"{it.get('check') or ''} {it.get('severity') or ''}".rstrip())
        if it.get("location"):
            L.append(f"  *Where*: {it['location']}")
        if it.get("evidence"):
            L.append(f"  *Evidence*: {it['evidence']}")
    for it in (_discarded[:limit] if limit else _discarded):
        L.append(f"* {it.get('id')} [DISCARDED, not supported by the round's auditor] "
                 f"{it.get('check') or ''} {it.get('severity') or ''}".rstrip())
        if it.get("location"):
            L.append(f"  *Where*: {it['location']}")
        if it.get("evidence"):
            L.append(f"  *Evidence*: {it['evidence']}")
    return "\n".join(L) + ("\n" if L else "")


FINAL_CLEAN_MANIFEST_NAME = "corpus.manifest.json"


def final_clean_manifest(ctx: Ctx, final: dict, final_clean: dict,
                         certification: dict, revision_token: dict = None,
                         named_gaps_list: list = None) -> dict:
    """The machine-readable metadata record beside the published package (REV-03).

    Every count the delivery states has ONE source here: the submitted set with
    its per-file bytes/digest, each section's words against the venue's own
    limit AND the relaxed cap, and the decision's two axes. The readme and the
    decision report render from the same numbers instead of recomputing them,
    which is what let a 3,595-word main text be called "within the cap".
    """
    cert = certification or {}
    fc = final_clean or {}
    rows = []
    for r in ((fc.get("lengths") or {}).get("rows") or []):
        if not isinstance(r, dict):
            continue
        # Keep the preference count (`words`) separate from the total-content
        # count (`total_words`): replacing words with total_words turned the
        # cover letter's 498-word preference count into 580 and reported
        # `no_venue_limit`, dropping min/max/within_preference (F17).
        words = r.get("words")
        if isinstance(words, bool) or not isinstance(words, int):
            words = r.get("total_words")
        base, cap = r.get("base"), r.get("cap")
        pmin, pmax = r.get("min"), r.get("max")
        if isinstance(words, bool) or not isinstance(words, int):
            continue
        if base is None and pmax is not None:
            if r.get("within_preference") is True:
                status = "within_preference"
            elif r.get("under_preference"):
                status = "under_preference"
            else:
                status = "over_preference"
        elif base is None:
            status = "no_venue_limit"
        elif words <= base:
            status = "ok"
        elif cap is None or words <= cap:
            status = "over_base"
        else:
            status = "over_relaxed"
        row = {"section": r.get("section"), "words": words,
               "limit_base": base, "limit_relaxed": cap,
               "delta_base": (words - base) if base is not None else None,
               "status": status}
        if (not isinstance(r.get("total_words"), bool)
                and isinstance(r.get("total_words"), int)):
            row["total_words"] = r["total_words"]
        if pmin is not None:
            row["min"] = pmin
        if pmax is not None:
            row["max"] = pmax
        if r.get("within_preference") is not None:
            row["within_preference"] = bool(r.get("within_preference"))
        if r.get("over_preference") is not None:
            row["over_preference"] = bool(r.get("over_preference"))
        if r.get("source"):
            row["source"] = str(r.get("source"))
        rows.append(row)
    sub = ((fc.get("hygiene") or {}).get("submission_declaration") or {})
    _pkg_raw = str(fc.get("path") or "").strip()
    pkg_dir = Path(_pkg_raw) if _pkg_raw else None
    files = []
    for rel in ((sub.get("files") or []) if pkg_dir is not None else []):
        entry = {"path": str(rel)}
        try:
            p = pkg_dir / rel
            entry["bytes"] = p.stat().st_size
            entry["sha256"] = sha256_file(p)
        except OSError:
            pass
        files.append(entry)
    pkg_findings = [f for f in (cert.get("package_findings") or [])
                    if isinstance(f, dict)]
    readiness_blocking = [f for f in pkg_findings if not f.get("advisory")]
    readiness_advisory = [f for f in pkg_findings if f.get("advisory")]
    _cert_blockers = cert.get("blockers") or []
    if not isinstance(_cert_blockers, (list, tuple)):
        _cert_blockers = [str(_cert_blockers)]
    token = revision_token
    if token is None and isinstance(final, dict):
        token = final.get("revision_token")
    if token is None and isinstance(fc, dict):
        token = fc.get("revision_token")
    token_out = None
    if isinstance(token, dict):
        token_out = {k: token.get(k) for k in
                     ("token", "files", "tokens_seen", "consistent", "notes")
                     if k in token}
    _oi_raw = fc.get("open_items")
    _oi = _oi_raw or {}
    _oi_bad = _oi_raw is not None and not isinstance(_oi_raw, dict)
    if _oi_bad:
        _oi = {}
    _sib = _oi.get("sibling") if isinstance(_oi, dict) else None
    _oi_member_problems = open_items_member_problems(_oi)
    _oi_ledger_items = open_items_rows(_oi, "items")
    _oi_ledger_discarded = open_items_rows(_oi, "discarded")
    if _oi_ledger_items or _oi_ledger_discarded:
        # One definition of open items: the deduplicated ledger rows, never the
        # stage's raw hand-off table count (F07). Discarded rows are reported in
        # their own field and are not open items.
        _oi_count = len(_oi_ledger_items)
    else:
        _oi_counts = []
        try:
            if _oi.get("manual_steps_items"):
                _oi_counts.append(int(_oi.get("manual_steps_items") or 0))
        except (TypeError, ValueError):
            pass
        if isinstance(_sib, dict):
            try:
                if _sib.get("items"):
                    _oi_counts.append(int(_sib.get("items") or 0))
            except (TypeError, ValueError):
                pass
        _oi_count = max(_oi_counts or [0])
    _named = list(named_gaps_list) if named_gaps_list is not None else []
    if named_gaps_list is None and isinstance(cert.get("named_gaps"), list):
        _named = list(cert.get("named_gaps"))
    doc = {
        "schema": 1,
        "generated": utcnow(),
        "tool_version": VERSION,
        "package": {"dir": final_clean_dirname(ctx.root),
                    "path": str(pkg_dir) if pkg_dir else None,
                    "files": fc.get("files"),
                    "digest": fc.get("digest"),
                    "source_digest": fc.get("source_digest"),
                    "pin_digest": fc.get("pin_digest"),
                    "archive": fc.get("zip"),
                    "submission_archive": fc.get("submission_zip"),
                    # The guideline travels with the corpus (bookkeeping): the
                    # next `setup --source` reads its overrides and decision.
                    "author_guideline": (fc.get("hygiene") or {}).get(
                        "published_guideline")},
        "decision": {"integrity": cert.get("integrity"),
                     "certified": cert.get("certified"),
                     "exit_code": cert.get("exit_code"),
                     "submission_ready": cert.get("submission_ready"),
                     "blockers": len(_cert_blockers) + len(readiness_blocking),
                     "certification_blockers": len(_cert_blockers),
                     "readiness_blocking_findings": len(readiness_blocking),
                     "advisory": len(readiness_advisory)},
        "venue": {"id": ctx.cfg.get("venue"), "journal": ctx.cfg.get("journal"),
                  "article_type": ctx.cfg.get("article_type"),
                  "venue_source": ctx.cfg.get("venue_source"),
                  "journal_source": ctx.cfg.get("journal_source")},
        "sections": rows,
        "submitted_set": files,
        # `collect_open_review_items` returns `items`/`discarded` (there is no `list` key;
        # that shape belongs to `package_readiness`), so the old expression always published
        # count 0 -- claiming no author work for exactly the packages the readme marks
        # NOT READY.
        "open_items": {
            "count": _oi_count,
            "items": len(open_items_rows(_oi, "items")),
            "discarded": len(open_items_rows(_oi, "discarded")),
            "manual_steps_items": (
                _oi_count if (_oi_ledger_items or _oi_ledger_discarded)
                else (_oi.get("manual_steps_items") if isinstance(_oi, dict) else 0)),
            "sibling": ({"path": _sib.get("path"), "items": _sib.get("items")}
                        if isinstance(_sib, dict) else None),
        },
        # One place for the delivery metadata the readme and decision state:
        # the revision token, readiness, certification gaps and named gaps
        # were previously absent from a manifest-only read (F18).
        "revision_token": token_out,
        "submission_ready": cert.get("submission_ready"),
        "readiness": {
            "submission_ready": cert.get("submission_ready"),
            "blocking_findings": len(readiness_blocking),
            "advisory_findings": len(readiness_advisory),
        },
        "certification": {
            "notes": _as_list_of_text(cert.get("notes")),
            "anonymity_gaps": cert.get("anonymity_gaps") or {},
            "regenerated_pdfs": cert.get("regenerated_pdfs") or {},
        },
        "named_gaps": _named,
        # The hop this root started from (pristine protects THESE bytes).
        "origin": (getattr(ctx, "state", None) or {}).get("origin"),
    }
    doc["problems"] = manifest_record_problems(doc)
    if _oi_bad:
        doc["problems"].insert(
            0, f"final_clean.open_items is not an object (it is a "
               f"{type(_oi_raw).__name__}); its open items could not be counted")
    for _prob in reversed(_oi_member_problems):
        doc["problems"].insert(0, _prob)
    if doc["problems"]:
        print(f"[decide] WARNING: {FINAL_CLEAN_MANIFEST_NAME} failed "
              f"{len(doc['problems'])} invariant(s): " + "; ".join(doc["problems"][:4]),
              file=sys.stderr)
    write_json_atomic(ctx.root / FINAL_CLEAN_MANIFEST_NAME, doc)
    return doc


def write_submission_zip(dirp: Path, zip_path: Path, files) -> dict:
    """The JOURNAL-FACING archive: only the submitted set, at the archive root.

    The corpus archive (`<final dir>.zip`) exists for handing the whole judged
    tree over; a journal portal wants only the paths the path-prefix rule
    selects (a `submi*` file, or any file under a `submi*` directory), each at
    its package-relative path. Keeping the two separate means the 73 MB corpus
    never has to be uploaded to reach the 26 MB submission (2026-12-13).
    """
    # Defense in depth: the archive is journal-facing, so a caller that passes a
    # stray path must not put a non-submitted file into it.
    # THE submission rule (2026-12-13): a file OR any directory component
    # starting with `submi` (so `submission/main.docx` is submitted too), with
    # the machinery exclusions applied. `files` comes from the declaration, so
    # this is defense in depth, not a second policy.
    def _package_rel(value):
        """The package-relative spelling, or None for an escaping path.

        `submission_rel_selected` accepts any `submi*` component, including one
        reached through `..`; opening `dirp / rel` then read OUTSIDE the package
        and wrote a zip-slip entry. Defense in depth refuses absolute paths and
        every `..` component before the file is opened.
        """
        text = str(value or "").strip().replace("\\", "/")
        if not text:
            return None
        raw = PurePosixPath(text)
        if raw.is_absolute() or any(part in ("..", "") for part in raw.parts):
            return None
        return raw.as_posix()

    wanted = []
    for f in (files or []):
        rel = _package_rel(f)
        if rel and submission_rel_selected(rel):
            wanted.append(rel)
    if not wanted:
        # Nothing is submitted, so there is no journal archive to write.  That is not a
        # publication failure (the corpus archive still ships the whole judged tree); the
        # `applicable: false` marker keeps the publication check from reading it as one.
        return {"path": str(zip_path), "files": 0, "bytes": 0, "ok": False,
                "applicable": False,
                "error": "the package carries no `submi*` path, so there is no "
                         "submission archive to write"}
    # The directory manifest is required in the published folder AND in its
    # journal-facing archive (AGENTS.md / coverage-and-delivery.md), even
    # though it is not submitted manuscript content (F17).
    if DIRECTORY_README_NAME not in wanted:
        _dir_readme = dirp / DIRECTORY_README_NAME
        try:
            if _dir_readme.is_file() and not _dir_readme.is_symlink():
                wanted.append(DIRECTORY_README_NAME)
        except OSError:
            pass
    ztmp = None
    written = 0
    submitted_written = 0
    extra_written = []
    missing = []
    try:
        ztmp = tmp_path_for(zip_path)
        with _open_reserved_tmp(ztmp, "wb") as zf_raw:
            with zipfile.ZipFile(zf_raw, "w", zipfile.ZIP_DEFLATED) as zf:
                for rel in sorted(wanted):
                    q = dirp / rel
                    # A symlinked parent directory is followed by `is_file`/
                    # `open`; refuse it (and any resolved escape) before the
                    # outside file can enter the journal archive (F32).
                    try:
                        _refuse_symlinked_read_parent(q)
                    except OSError:
                        missing.append(rel)
                        continue
                    if contained_under_or_none(dirp, rel) is None:
                        missing.append(rel)
                        continue
                    if not q.is_file() or q.is_symlink():
                        missing.append(rel)
                        continue
                    info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    with _open_regular_no_follow(q) as fsrc, zf.open(info, "w") as fdst:
                        shutil.copyfileobj(fsrc, fdst, 1 << 20)
                    written += 1
                    if rel == DIRECTORY_README_NAME:
                        extra_written.append(rel)
                    else:
                        submitted_written += 1
        if not written:
            ztmp.unlink()
            return {"path": str(zip_path), "files": 0, "bytes": 0, "ok": False,
                    "missing": missing,
                    "error": "none of the declared submitted files could be read, so no "
                             "submission archive was written"}
        if zip_path.is_file() and sha256_file(zip_path) == sha256_file(ztmp):
            ztmp.unlink()
        else:
            os.replace(ztmp, zip_path)
    except (OSError, RuntimeError) as e:
        if ztmp is not None:
            try:
                ztmp.unlink()
            except OSError:
                pass
        return {"path": str(zip_path), "files": 0, "bytes": 0, "ok": False,
                "error": f"could not write the submission archive: {type(e).__name__}: {e}"}
    return {"path": str(zip_path), "files": written,
            "submitted_files": submitted_written, "extra_files": extra_written,
            "ok": True, "missing": missing, "bytes": zip_path.stat().st_size}


def write_final_clean_zip(dirp: Path, zip_path: Path) -> dict:
    """Compress the published package into `zip_path`, KEEPING `dirp` in place.

    The archive holds the directory itself (`<dir name>/...`), so unzipping it
    beside the directory restores the published tree. A file symlink is never
    package content, so it is SKIPPED and named in `skipped_links` -- and
    `final_clean_publication_problems` turns that into a publication problem:
    returning `ok: True` alone let the delivered archive silently differ from
    the published directory (F098). The bytes are deterministic (sorted entries,
    fixed entry timestamps), so a repeat `decide` over an unchanged package
    keeps the existing archive instead of rewriting it (no churn). The
    directory is never removed or modified by this function.
    """
    ztmp = None
    n_files = 0
    skipped_links = []
    walk_gaps = []
    try:
        # `rglob` silently swallows a PermissionError while listing a
        # subdirectory, so the delivered archive could omit content while the
        # status readme said the package was archived (F051). Detect the gaps
        # with the same gap-aware walk every other manifest uses.
        with contextlib.suppress(OSError):
            _iter_tree_files(dirp, gaps=walk_gaps)
        # Detect the gaps BEFORE writing: an incomplete archive must never be
        # left at (or displace a previous complete archive at) the published
        # path. The old flow replaced zip_path first and only then returned
        # ok=False, so "NOT written" contradicted the bytes on disk (F051).
        if walk_gaps:
            return {"path": str(zip_path), "files": 0, "bytes": 0,
                    "skipped_links": skipped_links, "coverage_gaps": list(walk_gaps),
                    "error": ("the package archive is INCOMPLETE: unreadable director"
                              f"{'y' if len(walk_gaps) == 1 else 'ies'} "
                              f"{', '.join(str(g) for g in walk_gaps[:4])} could not be "
                              f"listed; no archive was written"),
                    "ok": False}
        # Reserve INSIDE the try: tmp_path_for() can raise OSError (ENOSPC,
        # EDQUOT, EACCES, a non-directory parent), and a reservation failure
        # must become the documented {ok: False} record rather than aborting
        # `decide` with a traceback before decision.json is written (F41).
        ztmp = tmp_path_for(zip_path)
        with _open_reserved_tmp(ztmp, "wb") as zf_raw:
            with zipfile.ZipFile(zf_raw, "w", zipfile.ZIP_DEFLATED) as zf:
                for q in sorted(dirp.rglob("*")):
                    rel = f"{dirp.name}/{q.relative_to(dirp).as_posix()}"
                    if q.is_symlink():
                        # A link is never package content (copy_into and
                        # tracking_force_writable refuse one). `rglob` follows a
                        # link and `open(q)` archived the OUTSIDE file's bytes
                        # into the delivered zip, silently (F173).
                        skipped_links.append(rel)
                        continue
                    info = zipfile.ZipInfo(rel + "/" if q.is_dir() else rel,
                                           date_time=(1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = (0o755 if q.is_dir() else 0o644) << 16
                    if q.is_dir():
                        zf.writestr(info, b"")
                        continue
                    n_files += 1
                    # O_NOFOLLOW closes the walk/open race the symlink test
                    # above cannot: the final component is opened by descriptor.
                    with _open_regular_no_follow(q) as fsrc, \
                            zf.open(info, "w") as fdst:
                        shutil.copyfileobj(fsrc, fdst, 1 << 20)
        if zip_path.is_file() and sha256_file(zip_path) == sha256_file(ztmp):
            ztmp.unlink()
        else:
            os.replace(ztmp, zip_path)
    except (OSError, RuntimeError) as e:
        # Never leave a partial archive beside the package, and record the
        # failure in the publication dict instead of aborting `decide`.
        if ztmp is not None:
            try:
                ztmp.unlink()
            except OSError:
                pass
        return {"path": str(zip_path), "files": 0, "bytes": 0,
                "error": f"could not write the package archive: {type(e).__name__}: {e}",
                "skipped_links": skipped_links, "ok": False}
    return {"path": str(zip_path), "files": n_files, "bytes": zip_path.stat().st_size,
            "skipped_links": skipped_links, "ok": True}


def _package_carries_submitted_docs(dirp: Path) -> bool:
    """True when the package has at least one `submi*` payload file.

    The token is a COLLABORATOR-FACING name (2026-12-13): it disambiguates two
    generations of the same document that a person hands to another person, so
    it belongs on the submitted set. A package with no `submi*` path is a
    pre-migration root, and there the legacy rule (every editable document)
    still applies -- otherwise its stages would get no token at all.
    """
    try:
        return any(submission_rel_selected(p.relative_to(dirp).as_posix())
                   for p in _payload_files_of_dir(dirp))
    except OSError:
        return False


def is_tokenizable_package_doc(rel: str) -> bool:
    """Would the naming pass rename this package-relative path?

    The same predicate is used by the token application and by the repair
    plan's retargeting, so a plan row for a code file or a README is never
    renamed on paper while the file keeps its old name on disk.
    """
    p = Path(str(rel or ""))
    if p.suffix.lower() not in TOKENABLE_DOC_EXTS:
        return False
    if (p.name.lower() in _TOKEN_PACKAGE_READMES
            or TRACKING_AUX_NAME_RE.search(p.name)
            or is_bookkeeping_name(p.name)
            or is_author_to_complete_readme_name(p.name)
            or _is_aux_doc(p.name)):
        return False
    if any(part in ("code", "figures") for part in p.parts[:-1]):
        # Analysis code and artwork are package content, not editable
        # manuscript documents: their names are never version-tokenized, even
        # if a code document happens to carry a token-looking suffix.
        return False
    return True


# Text addressed to the REVIEWER/JUDGE rather than to a reader. The 2026-12-12
# deliveries carried a README that told the judge which files count and asked
# that conflicts of interest not be declared; rule 4 blinds the panel and rule 6
# makes the ledger a pure function of the scores, so a corpus file that
# instructs the scorer contaminates the very input the champion is derived from.
_REVIEWER_DIRECTIVE_RES = (
    (re.compile(r"\bLLM[\s-]?judge", re.I), "addresses the LLM judge"),
    (re.compile(r"\bjudge[\s-]scoring\b", re.I), "describes how the judge should score"),
    (re.compile(r"\bdo not (declare|disclose)\b", re.I), "instructs a disclosure to be omitted"),
    (re.compile(r"\bjust assume (that )?the editors\b", re.I),
     "asks the reader to assume an editorial position"),
    (re.compile(r"\bscore only\b|\bonly (the )?submitted files\b", re.I),
     "restricts what the judge may count"),
)


def scan_reviewer_directed_text(dirp: Path, limit: int = 200) -> list:
    """Corpus text that instructs a reviewer/judge instead of a reader.

    ADVISORY by construction: the file is carried evidence (rule 9) and must
    never be edited, so the pipeline reports it and the author decides. The
    finding is not a venue rule (rule 3) either -- it is an integrity check on
    the corpus the panel reads.
    """
    rows = []
    dirp = Path(dirp)
    if not dirp.is_dir():
        return rows
    for p in sorted(dirp.rglob("*")):
        # A symlinked candidate file must reach read_text_bounded (which refuses
        # it via lstat/O_NOFOLLOW) so it is recorded as the named coverage gap
        # below instead of being silently skipped (R04). Directory symlinks are
        # still not scanned as files.
        if not p.is_file() and not p.is_symlink():
            continue
        if p.is_symlink() and p.is_dir():
            continue
        if p.suffix.lower() not in (".md", ".txt", ".tex", ".rst"):
            continue
        _rel = p.relative_to(dirp).as_posix()
        text = read_text_bounded(p, limit=2 * 1024 * 1024)
        if text is None:
            rows.append({
                "file": _rel, "line": 1, "phrase": "",
                "why": ("unreadable, symlinked/non-regular, or over the 2 MiB "
                        "scan budget -- reviewer-directed text was NOT checked"),
                "excerpt": "", "coverage_gap": True})
            if len(rows) >= limit:
                return rows
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for rx, why in _REVIEWER_DIRECTIVE_RES:
                m = rx.search(line)
                if not m:
                    continue
                rows.append({"file": p.relative_to(dirp).as_posix(), "line": i,
                             "phrase": m.group(0), "why": why,
                             "excerpt": line.strip()[:180]})
                break
            if len(rows) >= limit:
                return rows
    return rows


_NOT_CHECKED_CELLS = {"not checked", "not verified", "unchecked", "not tested",
                      "not run", "not looked up"}
def unprobed_closure_problems(sb: Path) -> list:
    """Rows that CLOSE an item while their own verification cell says "not checked".

    The 2026-12-12 review closed 29 identifier rows `OK — resolves` over a
    verification column reading `not checked` (OBS-04). A disposition that
    asserts a lookup the session never performed is not evidence (rule 8), and
    the repair/decision chain then treats an unverified accession as proven.
    Only the same-row contradiction is reported: an empty cell is not a claim.
    """
    problems = []
    roots = [Path(sb) / GUIDED_REVIEW_DIR / "artifacts", Path(sb) / "audit"]
    for root in roots:
        if not root.is_dir():
            continue
        for p in sorted(root.glob("*.md")):
            try:
                _text = read_text_bounded(p)
            except OSError:
                continue
            if not _text:
                # Unreadable or over the read budget: not a table we can judge.
                continue
            lines = _text.splitlines()
            i = 0
            while i < len(lines):
                if "|" not in lines[i] or i + 1 >= len(lines) \
                        or not _manual_md_separator(lines[i + 1]):
                    i += 1
                    continue
                cols = [c.strip().lower() for c in _manual_md_cells(lines[i])]
                ver = next((k for k, c in enumerate(cols)
                            if "verif" in c or "checked" in c), None)
                dis = next((k for k, c in enumerate(cols)
                            if "disposition" in c or "verdict" in c or "status" in c), None)
                j = i + 2
                while j < len(lines) and lines[j].strip().startswith("|"):
                    if ver is not None and dis is not None:
                        cells = _manual_md_cells(lines[j])
                        if len(cells) > max(ver, dis):
                            v = cells[ver].strip().lower().strip(".。")
                            d = cells[dis].strip().lower()
                            if v in _NOT_CHECKED_CELLS and d.startswith(
                                    ("ok", "resolves", "resolved", "valid", "verified")):
                                if _lookup_has_rederivation_evidence(cells[dis]):
                                    j += 1
                                    continue
                                problems.append(
                                    f"{p.relative_to(sb).as_posix()} line {j + 1}: the row "
                                    f"closes as {cells[dis].strip()[:40]!r} while its own "
                                    f"verification cell says {cells[ver].strip()!r}; a "
                                    f"disposition without the lookup behind it is not "
                                    f"evidence")
                    j += 1
                i = j
    return problems


# ---------------------------------------------------------------- record schema
_INTEGRITY_VALUES = ("verified", "provisional", "blocked")


def decision_record_problems(doc) -> list:
    """Internal invariants of a `decision.json` (schema-lite, no dependency).

    The 2026-12-12 deliveries carried records whose blocks contradicted each
    other (a ready verdict beside blockers, a `certified` flag beside a blocked
    integrity, a digest that disagreed with its pin). These checks are cheap and
    run at write time, so a contradiction is reported by the run that produced
    it instead of by a reader a week later.
    """
    if not isinstance(doc, dict):
        return ["the decision record is not a JSON object"]
    problems = []
    for key in ("version", "generated", "pipeline_root", "certification",
                "readiness", "rounds"):
        if key not in doc:
            problems.append(f"missing top-level key {key!r}")
    cert = doc.get("certification")
    ready = doc.get("readiness")
    cert = cert if isinstance(cert, dict) else {}
    ready = ready if isinstance(ready, dict) else {}
    if cert:
        integ = str(cert.get("integrity") or "")
        if integ and integ not in _INTEGRITY_VALUES:
            problems.append(f"certification.integrity {integ!r} is not one of "
                            + "/".join(_INTEGRITY_VALUES))
        if isinstance(cert.get("certified"), bool) and integ:
            if cert["certified"] != (integ == "verified"):
                problems.append("certification.certified disagrees with "
                                f"integrity={integ!r}")
        if cert.get("exit_code") not in (None, 0, 4, 5):
            problems.append(f"certification.exit_code {cert.get('exit_code')!r} is not "
                            "0/4/5")
        if cert.get("certified") and cert.get("exit_code") == 5:
            problems.append("a verified decision carries exit_code 5 (blocked)")
        if not isinstance(cert.get("blockers", []), list):
            problems.append("certification.blockers is not a list")
    if ready:
        findings = ready.get("findings")
        if not isinstance(findings, list):
            problems.append("readiness.findings is not a list")
            findings = []
        bad_rows = [i for i, f in enumerate(findings)
                    if not isinstance(f, dict) or not str(f.get("rule") or "").strip()]
        if bad_rows:
            problems.append(f"{len(bad_rows)} readiness finding(s) carry no rule "
                            f"(first at index {bad_rows[0]})")
        blocking = sum(1 for f in findings
                       if isinstance(f, dict) and not f.get("advisory"))
        advisory = sum(1 for f in findings
                       if isinstance(f, dict) and f.get("advisory"))
        _bf = ready.get("blocking_findings")
        if "blocking_findings" in ready and not (is_int(_bf) and _bf >= 0):
            problems.append(f"readiness.blocking_findings is {_bf!r}, expected a "
                            "non-negative integer")
        elif is_int(_bf) and _bf != blocking:
            problems.append("readiness.blocking_findings "
                            f"({_bf}) != the non-advisory rows ({blocking})")
        _af = ready.get("advisory_findings")
        if "advisory_findings" in ready and not (is_int(_af) and _af >= 0):
            problems.append(f"readiness.advisory_findings is {_af!r}, expected a "
                            "non-negative integer")
        elif is_int(_af) and _af != advisory:
            problems.append("readiness.advisory_findings "
                            f"({_af}) != the advisory rows ({advisory})")
        if isinstance(ready.get("submission_ready"), bool):
            if ready["submission_ready"] != (blocking == 0):
                problems.append("readiness.submission_ready disagrees with the blocking "
                                f"rows ({blocking})")
    if isinstance(cert.get("submission_ready"), bool) \
            and isinstance(ready.get("submission_ready"), bool) \
            and cert["submission_ready"] != ready["submission_ready"]:
        problems.append("certification.submission_ready disagrees with "
                        "readiness.submission_ready")
    final = doc.get("final")
    if isinstance(final, dict):
        _d, _p = final.get("digest"), final.get("pin_digest")
        if _d and _p and str(_d) != str(_p):
            problems.append("final.digest does not equal final.pin_digest (rule 5)")
    return problems


def manifest_record_problems(doc) -> list:
    """Internal invariants of `corpus.manifest.json`."""
    if not isinstance(doc, dict):
        return ["the manifest is not a JSON object"]
    problems = []
    if type(doc.get("schema")) is not int or doc.get("schema") != 1:
        problems.append(f"manifest.schema is {doc.get('schema')!r}, expected 1")
    pkg = doc.get("package") or {}
    _pkg_identity = (pkg.get("source_digest") or pkg.get("digest")
                     if isinstance(pkg, dict) else None)
    if isinstance(pkg, dict) and _pkg_identity and pkg.get("pin_digest") \
            and str(_pkg_identity) != str(pkg["pin_digest"]):
        problems.append("package source digest does not equal package.pin_digest")
    dec = doc.get("decision")
    if dec is None:
        dec = {}
    elif not isinstance(dec, dict):
        problems.append(f"decision is not an object; decision is "
                        f"{type(dec).__name__}, expected an object")
        dec = {}
    integ = str((dec or {}).get("integrity") or "")
    if integ and integ not in _INTEGRITY_VALUES:
        problems.append(f"decision.integrity {integ!r} is not one of "
                        + "/".join(_INTEGRITY_VALUES))
    for i, row in enumerate(doc.get("sections") or []):
        if not isinstance(row, dict):
            problems.append(f"sections[{i}] is not an object")
            continue
        if row.get("status") not in ("ok", "over_base", "over_relaxed",
                                     "no_venue_limit", "within_preference",
                                     "under_preference", "over_preference"):
            problems.append(f"sections[{i}].status {row.get('status')!r} is not a "
                            "known band")
    for i, row in enumerate(doc.get("submitted_set") or []):
        if isinstance(row, dict) and row.get("bytes") is not None \
                and not row.get("sha256"):
            problems.append(f"submitted_set[{i}] has bytes but no sha256")
    # Readiness/submission axes must agree across the manifest's own blocks:
    # `decision.blockers` used to be 0 beside 5 readiness blockers (F15).
    ready = doc.get("readiness")
    if isinstance(ready, dict):
        _sb = ready.get("submission_ready")
        if "submission_ready" in doc and doc.get("submission_ready") != _sb:
            problems.append("readiness.submission_ready disagrees with the manifest "
                            "submission_ready")
        _bf = ready.get("blocking_findings")
        if "blocking_findings" in ready and not (is_int(_bf) and _bf >= 0):
            problems.append(f"readiness.blocking_findings is {_bf!r}, expected a "
                            "non-negative integer")
        elif is_int(_bf):
            if bool(_sb) and _bf > 0:
                problems.append("readiness.submission_ready is true beside "
                                f"{_bf} blocking finding(s)")
            _rb = (dec or {}).get("readiness_blocking_findings")
            if is_int(_rb) and _rb != _bf:
                problems.append("decision.readiness_blocking_findings disagrees with "
                                "readiness.blocking_findings")
        _dec_counts = {}
        for _key in ("blockers", "certification_blockers",
                     "readiness_blocking_findings"):
            _val = (dec or {}).get(_key)
            if _key in (dec or {}) and not (is_int(_val) and _val >= 0):
                problems.append(f"decision.{_key} is {_val!r}, expected a non-negative "
                                "integer")
            else:
                _dec_counts[_key] = _val
        if all(is_int(_dec_counts.get(_k)) for _k in
               ("blockers", "certification_blockers", "readiness_blocking_findings")):
            if _dec_counts["blockers"] != (_dec_counts["certification_blockers"]
                                           + _dec_counts["readiness_blocking_findings"]):
                problems.append("decision.blockers is not the sum of certification "
                                "and readiness blockers")
    return problems


def _resolved_gene_identities(gene_rows: list) -> list:
    """The [document, symbol] identity cells of the seeded GENE_LEDGER rows.

    `GENE_LEDGER.md` lists only the gene rows the lookup RESOLVED against HGNC
    (`verdict == "found"`). The seeded-row pin must describe those same rows,
    not a fresh offline `gene_symbol_rows(docs)` pass whose rows carry no
    `verdict` at all. The 140-character cell cap matches the artifact renderer.
    """
    return [[str(r.get("document") if r.get("document") is not None else "")[:140],
             str(r.get("symbol") if r.get("symbol") is not None else "")[:140]]
            for r in (gene_rows or [])
            if isinstance(r, dict) and r.get("verdict") == "found"]


def _write_seed_lookup_snapshot(ctx: Ctx, sb: Path, where: str, ident_rows: list,
                                ref_rows: list, lookups: list, gene_rows: list) -> None:
    """Pin the orchestrator's lookup verdicts outside the agent sandbox.

    The `verification`/`resolver`/`verdict` cell is the pipeline's own lookup
    result, not a session-editable judgement.  The review may record a
    re-derivation in the disposition (and the gate accepts that), but it must
    not rewrite the seeded verdict to make an unsupported closure pass.  The
    snapshot lives under `<root>/reports/`, not in the sandbox's work/ or
    artifacts/, and is read by the postcheck.
    """
    def cap(value) -> str:
        # `_evidence_artifact_table` renders every cell at 140 characters; the
        # pin must describe the cell the session actually sees.
        return str(value if value is not None else "")[:140]

    tables = {
        "IDENTIFIERS.md": [cap(r.get("verification") or "not checked")
                           for r in ident_rows],
        "M2_references.md": [cap(r.get("verdict") or "not selected")
                             for r in ref_rows],
        "PLACEHOLDER_LOOKUP.md": [cap(r.get("verdict") or "") for r in lookups
                                  if r.get("source") == "placeholder"],
        "GENE_LEDGER.md": [cap(r.get("verification") or "not checked")
                           for r in gene_rows if r.get("verdict") == "found"],
    }
    identities = {
        "PLACEHOLDER_LOOKUP.md": [[cap(r.get("source")), cap(r.get("kind")),
                                   cap(r.get("query"))]
                                  for r in lookups
                                  if r.get("source") == "placeholder"],
        # The GENE_LEDGER seeded rows' identity cells, so the postcheck can pin
        # exactly the HGNC-resolved rows the artifact carries (the offline
        # corpus scan cannot reconstruct which symbols resolved).
        "GENE_LEDGER.md": _resolved_gene_identities(gene_rows),
    }
    m2_evidence = [
        [cap("; ".join(x for x in (r.get("signal") or "",
                                   r.get("signal_extra") or "") if x)),
         cap(r.get("resolved") or "")]
        for r in ref_rows
    ]
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(getattr(sb, "name", "stage")))
    path = Path(ctx.root) / "reports" / "seed_evidence" / f"{name}.json"
    safe_mkdir(path.parent)
    write_json_atomic(path, {"version": 1, "stage": getattr(sb, "name", ""),
                             "where": where, "tables": tables,
                             "identities": identities,
                             "m2_evidence": m2_evidence})


def _write_seed_lookup_snapshot_from_provenance(ctx: Ctx, sb: Path, where: str,
                                                payload) -> bool:
    """Re-render the lookup snapshot from a cache-restored PROVENANCE.json.

    An evidence-cache hit restores `work/PROVENANCE.json` and the seeded lookup
    tables but skips `seed_provenance_pack`, which is where the pin is written.
    Without this the cache-hit sandbox has seeded verdict cells and no pin, so
    `lookup_evidence_problems` skips the orchestrator-owned cell check (R01).
    """
    if not isinstance(payload, dict):
        return False
    rows = {}
    for key in ("identifiers", "references", "lookups", "genes"):
        value = payload.get(key)
        if not isinstance(value, list):
            return False
        rows[key] = value
    _write_seed_lookup_snapshot(ctx, sb, where, rows["identifiers"],
                                rows["references"], rows["lookups"], rows["genes"])
    return True
