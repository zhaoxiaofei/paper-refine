"""Pure ranking and defect-census calculations for a recorded round."""


from __future__ import annotations


import itertools
import math


A1_ID = "a1"
# The pristine original is a field member (not a round arm); ranking.py is
# loaded before part 02 defines its alias, so the single definition lives here.
ORIGINAL_ID = "orig"
BASIS_TIERS = ("correctness", "preservation", "completeness", "consistency", "writing",
               "formatting")
VS_ORIGINAL_TOLERANCE = 0.0


# ---- the champion selection key (median-first, weighted raw defects) ------
# The key is
#   median desc -> mean desc -> severity burden -> IQR -> digest.
# The burden uses the RAW judge-authored defect counts (no cross-sheet, LLM or
# per-session deduplication):
#   burden = #critical + (1/4 + eps) * #major + (1/16 + eps) * #minor.
# The epsilon gives the higher severity strict priority when the plain weights
# would tie: one critical beats four majors, and one major beats four minors.
# It is encoded as an exact integer so platform float behavior cannot change
# the order.
BURDEN_EPS_DEN = 1_000_000
BURDEN_SCALE = 16 * BURDEN_EPS_DEN
BURDEN_CRITICAL = BURDEN_SCALE
BURDEN_MAJOR = 4 * BURDEN_EPS_DEN + 16
BURDEN_MINOR = BURDEN_EPS_DEN + 16

# The report matrices keep the three severity rungs in descending order.
TIEBREAK_SEVERITY_GROUPS = (("critical", ("critical",)),
                            ("major", ("major",)),
                            ("minor", ("minor",)))
SEVERITY_TIE_ORDER = tuple(name for name, _sev in TIEBREAK_SEVERITY_GROUPS)
TIEBREAK_SOURCES = ("peer", "own")


def tiebreak_cell_specs() -> list:
    """[(severity group, tier, source)] in the canonical `severity_tier_category` order."""
    return [(name, tier, src) for name, _sev in TIEBREAK_SEVERITY_GROUPS
            for tier in BASIS_TIERS for src in TIEBREAK_SOURCES]


def tiebreak_cell_names() -> list:
    return [f"{name}_{tier}_{src}" for name, tier, src in tiebreak_cell_specs()]


def tiebreak_group_severities(name) -> tuple:
    """The census severities one tie-break rung sums (itself for major/minor)."""
    for group_name, severities in TIEBREAK_SEVERITY_GROUPS:
        if group_name == str(name):
            return tuple(severities)
    return ()


def _census_row(vid, census) -> dict:
    """One version's census row out of a bare `{vid: row}` map."""
    return ((census or {}).get(str(vid)) or {})


def _census_row_measured(row) -> bool:
    """Whether `row` is a MEASURED census row, not an empty placeholder."""
    if not isinstance(row, dict):
        return False
    tiers = row.get("tiers")
    if not isinstance(tiers, dict):
        return False
    return all(isinstance(tiers.get(tier), dict) and tiers.get(tier)
               for tier in BASIS_TIERS)


def _is_ranking_number(value) -> bool:
    """A real finite numeric panel statistic (not bool, not a numeric string)."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def issue_matrix_and_cumulative(census, versions) -> tuple:
    """(cell names, per-version counts per cell, per-version prefix sums).

    The matrix is a REPORT diagnostic over the raw census counts. The live
    ranking key does not read the cell order; it reads the raw severity totals
    through `severity_counts_from_census`.
    """
    specs = tiebreak_cell_specs()
    names = tiebreak_cell_names()
    matrix = {}
    for vid in versions:
        tiers = (_census_row(vid, census).get("tiers") or {})
        row = []
        for name, tier, src in specs:
            sevs = ((tiers.get(tier) or {}).get("severities") or {})
            row.append(sum(int((sevs.get(sev) or {}).get(src) or 0)
                           for sev in tiebreak_group_severities(name)))
        matrix[str(vid)] = row
    cumulative = {vid: list(itertools.accumulate(row)) for vid, row in matrix.items()}
    return names, matrix, cumulative


def severity_counts_from_census(vid, census):
    """Raw (non-deduped) `critical`/`major`/`minor` totals for one version.

    Returns None when the version has no measured census row: missing evidence
    is never fabricated as zero. Both `own` and `peer` rows count; no merging
    is performed here and the census builder must not merge them either.
    """
    row = _census_row(vid, census)
    if not _census_row_measured(row):
        return None
    tiers = row.get("tiers") or {}
    out = {"critical": 0, "major": 0, "minor": 0}
    for tier in BASIS_TIERS:
        sevs = ((tiers.get(tier) or {}).get("severities") or {})
        for sev in out:
            cell = sevs.get(sev) or {}
            out[sev] += int(cell.get("own") or 0) + int(cell.get("peer") or 0)
    return out


def burden_int_from_counts(counts):
    """Exact integer encoding of the weighted severity burden, or None."""
    if counts is None:
        return None
    return (BURDEN_CRITICAL * int(counts.get("critical") or 0)
            + BURDEN_MAJOR * int(counts.get("major") or 0)
            + BURDEN_MINOR * int(counts.get("minor") or 0))


def _issue_summary_from_census(vid, census) -> dict:
    """`champion_issue_summary` over a bare `{vid: row}` census map (no `agg`)."""
    tiers = (_census_row(vid, census).get("tiers") or {})
    out = {}
    for sev in ("critical", "major", "minor"):
        own = sum(int((((tiers.get(t) or {}).get("severities") or {})
                       .get(sev) or {}).get("own") or 0) for t in BASIS_TIERS)
        peer = sum(int((((tiers.get(t) or {}).get("severities") or {})
                        .get(sev) or {}).get("peer") or 0) for t in BASIS_TIERS)
        out[sev] = {"own": own, "peer": peer}
    return out


def _burden_key(row: dict) -> tuple:
    burden = row.get("burden")
    if burden is None:
        # Missing census evidence sorts after measured evidence at this rung.
        return (1, 0)
    return (0, int(burden))


def champion_sort_key(row: dict) -> tuple:
    """median desc -> mean desc -> raw burden -> IQR ascending -> digest."""
    med, mean, iqr = row.get("median"), row.get("mean"), row.get("iqr")
    med = med if _is_ranking_number(med) else None
    mean = mean if _is_ranking_number(mean) else None
    iqr = iqr if _is_ranking_number(iqr) else None
    return (-(med if med is not None else -99.0),
            -(mean if mean is not None else -99.0),
            _burden_key(row),
            (iqr if iqr is not None else 99.0),
            str(row.get("digest") or "~"))


def _median_key(row):
    med = row.get("median")
    return -(med if _is_ranking_number(med) else -99.0)


def _mean_key(row):
    mean = row.get("mean")
    return -(mean if _is_ranking_number(mean) else -99.0)


def _burden_sort_value(row):
    burden = row.get("burden")
    return (10 ** 30,) if burden is None else (int(burden),)


def _digest_key(row):
    return str(row.get("digest") or "~")


def _iqr_key(row):
    iqr = row.get("iqr")
    return (iqr if _is_ranking_number(iqr) else 99.0)


RANKING_DIMENSIONS = ("burden", "median", "mean")


def ranking_orders(rows: list) -> dict:
    """The three single-dimension orders of the SAME ranked rows (report only)."""
    out = {}
    for dim in RANKING_DIMENSIONS:
        if dim == "burden":
            key = lambda r: (_burden_sort_value(r), _median_key(r), _mean_key(r),
                             _iqr_key(r), _digest_key(r))
        elif dim == "median":
            key = lambda r: (_median_key(r), _mean_key(r), _burden_sort_value(r),
                             _iqr_key(r), _digest_key(r))
        else:
            key = lambda r: (_mean_key(r), _median_key(r), _burden_sort_value(r),
                             _iqr_key(r), _digest_key(r))
        out[dim] = [str(r.get("id")) for r in sorted(rows, key=key)]
    return out


def ranking_disagreements(rows: list) -> list:
    """Every pair of the three single-dimension orders that disagrees."""
    orders = ranking_orders(rows)
    warnings = []
    dims = list(RANKING_DIMENSIONS)
    for i, a in enumerate(dims):
        for b in dims[i + 1:]:
            if orders[a] == orders[b]:
                continue
            pos = next(k for k, (x, y) in enumerate(zip(orders[a], orders[b])) if x != y)
            warnings.append({
                "dimensions": [a, b],
                "orders": {a: list(orders[a]), b: list(orders[b])},
                "first_difference": pos,
                "note": ("the ranking by " + a.replace("_", " ") + " ("
                         + " > ".join(orders[a]) + ") and the ranking by "
                         + b.replace("_", " ") + " (" + " > ".join(orders[b])
                         + ") disagree at position " + str(pos + 1)
                         + "; the pre-registered key is unchanged -- read the "
                         "packages and the panel's sheets by hand before accepting "
                         "the champion"),
            })
    return warnings


def pair_relative_base_trace(trace, round_no) -> list:
    """Rewrite the base wording of a pair-relative ranking trace (F09)."""
    out = []
    for line in trace or ():
        line = str(line)
        line = line.replace(f"the round's base A1_{int(round_no)}",
                            "the pre-repair champion")
        line = line.replace("the round's base has no row",
                            "the pre-repair champion has no row")
        line = line.replace("the champion falls back to A1_r",
                            "the champion falls back to the pre-repair champion")
        out.append(line)
    return out


def derive_ranking(stats: dict, candidates: list, base_rep, census: dict,
                   round_no: int, representatives: dict = None) -> dict:
    """Rank the round's candidates from RECORDED inputs only (Rule 6's purity).

    New rounds use the median-first key documented at the top of this module.
    """
    trace = []
    _base_desc = f"the round's base A1_{round_no}"
    candidates = [str(c) for c in (candidates or [])]
    representatives = {str(k): str(v) for k, v in (representatives or {}).items() if v}
    missing = [c for c in candidates if c not in stats and c not in representatives]
    if missing:
        trace.append(f"candidate(s) {missing} are not field members this round (their content was "
                     f"deduplicated into another member, or the arm did not run) -> not eligible "
                     f"to win")
    contenders = [(c, c, False) for c in candidates if c in stats]
    for cid in candidates:
        if cid in stats:
            continue
        rep = representatives.get(cid)
        if rep is None:
            continue
        if rep not in stats:
            trace.append(f"candidate {cid!r} is content-identical to field member {rep!r}, which "
                         f"has NO stats row in this field -> not eligible to win")
            continue
        trace.append(f"candidate {cid!r} is content-identical to judged field member {rep!r} "
                     f"(same content, different file names), so only {rep!r}'s bytes were "
                     f"scored: {cid!r} is not eligible to win, and that content competes "
                     f"under {rep!r}")
        if rep != base_rep and all(c != rep for c, _rid, _b in contenders):
            _self_baseline = rep == ORIGINAL_ID
            if _self_baseline:
                trace.append(f"field member {rep!r} is the pristine original itself: it "
                             f"competes as the baseline (no self-comparison is possible), "
                             f"so the anti-regression gate does not apply to its own row")
            contenders.append((rep, rep, _self_baseline))
    if base_rep and base_rep not in stats:
        trace.append(f"{_base_desc} is content-identical to field member {base_rep!r}, "
                     f"but that member has NO stats row in this field; the base cannot compete "
                     f"and the selection falls back to the fresh arms only")
    elif base_rep:
        contenders.append((A1_ID, base_rep, True))
        trace.append(f"{_base_desc} is content-identical to field member "
                     f"{base_rep!r}; that member's row is the base's row and competes, so the "
                     f"round can never crown a version the panel ranks below the version it "
                     f"started from")
    else:
        trace.append(f"{_base_desc} has no row in this field (no digest match); the selection "
                     "falls back to the fresh arms only")
    eligible = []
    for cid, row_id, is_base in contenders:
        st = stats[row_id]
        label = f"{cid} [base row {row_id}]" if is_base else cid
        if not (st.get("n") or 0):
            trace.append(f"{label}: no usable directed scores -> not eligible to win")
            continue
        if not st.get("complete"):
            trace.append(f"{label}: PANEL INCOMPLETE ({st.get('n')} of {st.get('expected_n')} "
                         f"directed scores collected) -> ineligible: a partial panel must not "
                         f"decide a round")
            continue
        if not is_base and not st.get("vs_original_complete"):
            trace.append(f"{label}: ANTI-REGRESSION PANEL INCOMPLETE "
                         f"({st.get('vs_original_n')} of {st.get('vs_original_expected')} scores "
                         f"against the original) -> ineligible")
            continue
        if not is_base and not st.get("anti_regression_ok"):
            trace.append(f"{label}: anti-regression gate FAILED (the configured "
                         f"vs-original rule rejected this version; recorded value "
                         f"{st.get('vs_original')!r}) -> ineligible")
            continue
        if not str(st.get("digest") or "").strip():
            trace.append(f"{label}: no content digest recorded -> ineligible: identity is "
                         f"the content digest (Rule 5), and an undigested row would be "
                         f"ordered by its name/position")
            continue
        if st.get("caption_gate_ok") is False:
            trace.append(f"{label}: {st.get('caption_note')} -> reported only; caption length "
                         f"never affects eligibility")
        if st.get("author_placeholders"):
            trace.append(f"{label}: {st['author_placeholders']} pipeline hand-off placeholder(s) "
                         f"for the author -> reported only; a place-holder is a manual item, "
                         f"never a defect and never a score penalty")
        absent_stats = [k for k in ("n", "median", "mean", "iqr")
                        if k not in st or (st.get(k) is not None
                                           and not _is_ranking_number(st.get(k)))]
        if absent_stats:
            trace.append(f"{label}: complete row is missing panel statistic(s) "
                         f"{absent_stats} -> ineligible: a partial stats provider "
                         f"cannot be ranked")
            continue
        eligible.append((cid, row_id))
    if not eligible:
        trace.append(f"no eligible rows: the champion falls back to {_base_desc} (this round "
                     "made no demonstrable, non-regressing progress). If the cause was an incomplete "
                     "panel, re-run the judge stage (`retry --run <judge id>`) before trusting "
                     "this fallback -- an incomplete panel is not evidence of no progress.")
        return {"champion": A1_ID, "champion_rep": base_rep, "eligible": [], "ranking": [],
                "trace": trace, "ranking_warnings": [], "ranking_orders": {},
                "ranking_key": "median_mean_weighted_burden_v1"}
    rows = []
    for cid, row_id in eligible:
        st = stats[row_id]
        counts = severity_counts_from_census(row_id, census)
        rows.append({"id": cid, "rep": row_id,
                     "is_base": bool(cid == A1_ID and base_rep
                                     and row_id == base_rep),
                     "n": st["n"], "median": st["median"], "mean": st["mean"],
                     "iqr": st["iqr"], "vs_original": st.get("vs_original"),
                     "vs_base": st.get("vs_base"),
                     "digest": st.get("digest"),
                     "author_placeholders": st.get("author_placeholders"),
                     "issues": (_issue_summary_from_census(row_id, census)
                                if _census_row_measured(_census_row(row_id, census))
                                else None),
                     "severity_counts": counts,
                     "burden": burden_int_from_counts(counts),
                     "captions": st.get("caption_note")})
    for t in rows:
        if t["burden"] is None:
            trace.append(f"{t['id']}: NO measured census row -> defect burden is missing "
                         f"evidence, never a fabricated zero; it sorts after measured rows "
                         f"at the burden rung")
    rows.sort(key=champion_sort_key)
    champ_row = rows[0]
    _ranking_warnings = ranking_disagreements(rows)
    for _w in _ranking_warnings:
        trace.append("SEVERE WARNING (non-fatal): " + _w["note"])
    _panel_override = None
    if len(rows) >= 2:
        _lead, _second = rows[0], rows[1]
        _lm, _sm = _lead.get("median"), _second.get("median")
        if _lm is not None and _sm is not None and _lm < _sm:
            _panel_override = {
                "census_leader": _lead["id"], "census_leader_median": _lm,
                "panel_favoured": _second["id"], "panel_favoured_median": _sm,
                "note": ("the ranking key put "
                         f"{_lead['id']} first (median {_lm}), while {_second['id']} "
                         f"has the higher panel median ({_sm}); the difference is a "
                         "lower-key tie-break, not a score. Read both packages by hand "
                         "before accepting the champion.")}
            trace.append("DIAGNOSTIC (never a ranking input): " + _panel_override["note"])
    base_row = next((t for t in rows if t["is_base"]), None)
    base_stats = stats.get(base_rep) if base_rep else None
    if (base_row is None and base_stats is not None
            and champ_row["id"] != A1_ID):
        _base_counts = severity_counts_from_census(base_rep, census)
        base_row = {"id": A1_ID, "rep": base_rep, "is_base": True,
                    "median": base_stats.get("median"),
                    "mean": base_stats.get("mean"), "iqr": base_stats.get("iqr"),
                    "burden": burden_int_from_counts(_base_counts),
                    "severity_counts": _base_counts}
    if base_row is not None and champ_row is not base_row \
            and (champ_row["median"], champ_row["mean"], champ_row["iqr"],
                 champ_row.get("burden")) == \
            (base_row["median"], base_row["mean"], base_row["iqr"],
             base_row.get("burden")):
        trace.append(f"{champ_row['id']} and the base tie exactly on (median, mean, burden, IQR) "
                     f"-> the incumbent base is retained; a challenger must be measurably better")
        champ_row = base_row
    trace.append(
        "ranking key: median desc -> mean desc -> raw severity burden "
        "(#critical + (1/4+eps)*#major + (1/16+eps)*#minor) -> IQR -> digest. "
        "The burden is non-deduped; the content digest is the provenance-free tie-break "
        "(an arm's NAME never decides a tie). Missing census is missing evidence, never "
        "a zero. An exact (median, mean, burden, IQR) tie retains the incumbent base. "
        "vs_base is reported but NOT a ranking key; MANUAL_STEPS.md is reported but "
        "never ranked on"
    )
    return {"champion": champ_row["id"], "champion_rep": champ_row["rep"],
            "base_rep": base_rep, "eligible": [cid for cid, _row in eligible],
            "ranking": rows, "trace": trace,
            "ranking_warnings": _ranking_warnings,
            "ranking_orders": ranking_orders(rows),
            "census_overrides_panel": _panel_override,
            "ranking_key": "median_mean_weighted_burden_v1"}
