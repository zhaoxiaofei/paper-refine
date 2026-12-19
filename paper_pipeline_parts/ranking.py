"""Pure ranking and defect-census calculations for a recorded round."""


from __future__ import annotations


import itertools
import math
from functools import cmp_to_key


A1_ID = "a1"
# The pristine original is a field member (not a round arm); ranking.py is
# loaded before part 02 defines its alias, so the single definition lives here.
ORIGINAL_ID = "orig"
BASIS_TIERS = ("correctness", "preservation", "completeness", "consistency", "writing",
               "formatting")
VS_ORIGINAL_TOLERANCE = 0.0


# ---- the champion selection key (2026-10-01 calibrations) ------------------
# V2 NOTE (implemented): the live champion comparator is pairwise
# `compare_defect_profiles` -- for each pair, both totals >= k compares the
# ordered per-cell census up to max(kth(A), kth(B)); a prefix tie or a pair
# below k compares the full defect total; then median/mean/IQR/digest.  The
# adaptive-prefix key described below is retained for the legacy no-progress
# measure, historical diagnostics and frozen roots.
# `fatal -> critical -> major -> minor -> median -> mean -> IQR -> digest`,
# where the fatal -> ... -> minor stage is the ADAPTIVE DEFECT PREFIX below:
#   * the DEFECT PREFIX LEADS (fourth calibration): the number of defects the
#     panel attributed to a version is the most direct improvement signal, and
#     the panel median is coarse on a small integer scale;
#   * the median, the mean and the IQR are the panel statistics BELOW it;
#   * the defect counts come from the round's issue census and are compared
#     CELL BY CELL in canonical `severity_tier_category` order (the walk grows
#     the prefix until the cleanest ranked version carries
#     `tiebreak_defect_floor` defects or every cell is included): each cell is
#     its own lexicographic rung, so a fatal defect never ties a minor one.
#     The cells are counts, not rates -- every ranked version's opportunities
#     are the same in a complete panel, so the exposure normalization
#     (own/peer) is carried by the cell ORDER (peer before own);
#   * the counts are the mentions each judge sheet filed; the DEFAULT
#     `dedup_mode` "location" merges rows across sheets on the structured key
#     (check id + location line + excerpt), while the opt-in "off" mode counts
#     every sheet's mention separately;
#   * the median, then the mean, break a tie ONLY when the whole ordered census
#     is equal (the panel statistics are coarse on small integer scores);
#     IQR/digest stay below it as the deterministic fallbacks, and the
#     incumbent-retention rule (an exact median/mean/IQR tie keeps the base)
#     is unchanged.
# The adaptive defect-prefix tie-break (2026-10-01, fifth calibration):
#   * cells are ordered `severity_tier_category`: fatal, then critical, then
#     major, then minor, tier by tier in the scoring priority order, and within
#     a (severity, tier) cell `peer` before `own`. 48 cells -- the SAME four
#     severity rungs the census, the judge contract and the score model use, so
#     every artifact speaks one vocabulary (an earlier 36-cell variant merged
#     fatal+critical for the walk; it was reverted for consistency);
#   * walking that order, the counts are accumulated for every ranked version and
#     the walk STOPS at the first prefix where the version with the FEWEST
#     defects already carries `tiebreak_defect_floor` of them (default 10, a
#     CLI/config parameter), or when every cell is included;
#   * the version's ordered per-cell census at that prefix is the leading key
#     (fewer defects, and a worse severity earlier, is worse). The median is
#     consulted ONLY when the whole census is equal, then the mean, IQR and
#     digest.
# Rationale: a per-cell count is tiny and fluctuates; accumulating cells in the
# order the scoring semantics prioritises grows the evidence until the cleanest
# candidate has enough counts (or there is nothing left to add), and the single
# accumulated number is more reliable than the mean of small integer scores.
# [(group name, the census severities it sums)], in the tie-break's rung order.
# Every rung is ONE census severity: the lattice, the long-form census, the
# judge contract and the score model all use the same four rungs.
TIEBREAK_SEVERITY_GROUPS = (("fatal", ("fatal",)),
                            ("critical", ("critical",)),
                            ("major", ("major",)),
                            ("minor", ("minor",)))
# Convenience: the flat rung order (fatal, critical, major, minor) -- the walk
# order, also used for the report table's severity columns.
SEVERITY_TIE_ORDER = tuple(name for name, _sev in TIEBREAK_SEVERITY_GROUPS)
TIEBREAK_SOURCES = ("peer", "own")
# Historical name: the defect prefix now LEADS the ranking (it is not a
# tie-break any more); this constant still governs how far the walk accumulates
# before it stops, and the `--tiebreak-defect-floor` CLI/config name is kept for
# compatibility with existing roots.
DEFAULT_TIEBREAK_DEFECT_FLOOR = 10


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
    """Whether `row` is a MEASURED census row, not an empty placeholder.

    `issue_matrix_and_cumulative` turns any row lacking `tiers` into an
    all-zero row, and a PRESENT but empty row (`{}` / `tiers: {}`) was then
    ranked as a defect-free version: it led a version with recorded fatal
    defects and could win (F030). A census row written by the census builder
    carries every `BASIS_TIERS` bucket, so a row missing one is a placeholder,
    not evidence of zero defects; the caller treats it like an absent key and
    leaves the ordered census missing (+inf), never a fabricated zero.
    """
    if not isinstance(row, dict):
        return False
    tiers = row.get("tiers")
    if not isinstance(tiers, dict):
        return False
    return all(isinstance(tiers.get(tier), dict) and tiers.get(tier)
               for tier in BASIS_TIERS)


def _is_ranking_number(value) -> bool:
    """A real finite numeric panel statistic (not bool, not a numeric string).

    `NaN`/`±Infinity` are JSON numbers but not rankings: `-inf` sorts first and
    `NaN` makes every comparison false (the champion became input-order
    dependent), so they are unusable evidence like any missing statistic.
    """
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def issue_matrix_and_cumulative(census, versions) -> tuple:
    """(cell names, per-version counts per cell, per-version prefix sums).

    The counts are the census's EFFECTIVE defect counts (per source): the merged
    counts in the default `dedup_mode` "location", the raw mentions with the
    opt-in "off". The two files this feeds and the selection read the same
    numbers.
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


def tiebreak_prefix_cells(cumulative: dict, versions, floor: int) -> int:
    """How many leading cells the tie-break uses (0 for an empty prefix).

    The first prefix at which the version with the FEWEST defects reaches the
    floor wins; if no prefix reaches it, every cell is used. A floor <= 0 is
    reached by the EMPTY prefix, so no census cell leads (Rule 6).
    """
    if not cumulative or not versions:
        return 0
    if floor <= 0:
        return 0
    n_cells = len(next(iter(cumulative.values())))
    for i in range(n_cells):
        if min(int(cumulative[str(v)][i]) for v in versions) >= floor:
            return i + 1
    return n_cells


def _issue_summary_from_census(vid, census) -> dict:
    """`champion_issue_summary` over a bare `{vid: row}` census map (no `agg`)."""
    tiers = (_census_row(vid, census).get("tiers") or {})
    out = {}
    for sev in ("critical", "fatal", "major", "minor"):
        own = sum(int((((tiers.get(t) or {}).get("severities") or {})
                       .get(sev) or {}).get("own") or 0) for t in BASIS_TIERS)
        peer = sum(int((((tiers.get(t) or {}).get("severities") or {})
                        .get(sev) or {}).get("peer") or 0) for t in BASIS_TIERS)
        out[sev] = {"own": own, "peer": peer}
    return out


def champion_sort_key(row: dict) -> tuple:
    """Legacy adaptive-prefix key -> median -> mean -> IQR -> digest.

    The legacy adaptive-prefix census leads this key. The live champion ranking
    is `compare_defect_profiles` (v2 pairwise defects@k); this function remains
    for the historical roots, the no-progress measure and tests that pin the
    legacy contract.
    The adaptive-prefix census LEADS the key: the per-cell counts, ordered
    fatal, critical, major, minor, then by tier, preserve the severity and
    tier of every defect. The cumulative count alone would tie a fatal defect
    with a minor one; the census does not. The panel's median/mean/IQR and the
    digest are the tie-breaks below it. A difference in the leading term is not
    a tie.
    """
    census = row.get("defect_prefix_census")
    if census is None:
        # A missing ordered census is MISSING EVIDENCE, never a one-total
        # substitute: collapsing fatal..minor to a total ties one fatal defect
        # with one minor and lets the digest decide (Rule 6 forbids it; F184).
        census = (10 ** 9,)
    med, mean, iqr = row.get("median"), row.get("mean"), row.get("iqr")
    # Fail closed for a non-finite/typed statistic: the sort key is also called
    # directly by tests and legacy callers, not only through the eligibility
    # filter above.
    med = med if _is_ranking_number(med) else None
    mean = mean if _is_ranking_number(mean) else None
    iqr = iqr if _is_ranking_number(iqr) else None
    return (tuple(int(x) for x in census)
            + (-(med if med is not None else -99.0),)
            + (-(mean if mean is not None else -99.0),
               (iqr if iqr is not None else 99.0),
               str(row.get("digest") or "~")))


def _ranking_tiebreak_key(row: dict) -> tuple:
    """The panel/digest tail shared by the ranking keys (ascending = better)."""
    med = row.get("median")
    mean = row.get("mean")
    iqr = row.get("iqr")
    med = med if _is_ranking_number(med) else None
    mean = mean if _is_ranking_number(mean) else None
    iqr = iqr if _is_ranking_number(iqr) else None
    return (-(med if med is not None else -99.0),
            -(mean if mean is not None else -99.0),
            (iqr if iqr is not None else 99.0),
            str(row.get("digest") or "~"))


def _compare_ranking_tiebreak(a: dict, b: dict) -> int:
    ka = _ranking_tiebreak_key(a)
    kb = _ranking_tiebreak_key(b)
    return -1 if ka < kb else (1 if ka > kb else 0)


def kth_defect_cell(cells, k: int):
    """The 1-based canonical cell where a version accumulates its k-th defect.

    None when ``k <= 0`` or the version carries fewer than k defects.
    """
    if k is None or k <= 0 or not cells:
        return None
    total = 0
    for index, count in enumerate(cells, 1):
        total += int(count)
        if total >= k:
            return index
    return None


def compare_defect_profiles(a: dict, b: dict, k: int = 10) -> int:
    """Pairwise ``defects@k`` comparator: -1 if a is better, +1 if b is, 0 tie.

    Each row must carry ``defect_cells`` (the 48-cell canonical vector) and
    ``defect_total`` (its sum).  Missing census evidence is worse than measured
    evidence, as in the legacy key.  With k <= 0 the defect layer is disabled
    and the panel tie-breakers decide, preserving the old floor-0 behaviour.
    """
    cells_a = a.get("defect_cells")
    cells_b = b.get("defect_cells")
    total_a = a.get("defect_total")
    total_b = b.get("defect_total")
    if cells_a is None or total_a is None:
        if cells_b is None or total_b is None:
            return _compare_ranking_tiebreak(a, b)
        return 1
    if cells_b is None or total_b is None:
        return -1
    if k <= 0:
        return _compare_ranking_tiebreak(a, b)
    total_a = int(total_a)
    total_b = int(total_b)
    if total_a >= k and total_b >= k:
        cell_a = kth_defect_cell(cells_a, k)
        cell_b = kth_defect_cell(cells_b, k)
        if cell_a is None or cell_b is None:
            # Defensive: a measured total at/above k must have a k-th cell.
            return _compare_ranking_tiebreak(a, b)
        prefix = max(cell_a, cell_b)
        prefix_a = tuple(int(x) for x in cells_a[:prefix])
        prefix_b = tuple(int(x) for x in cells_b[:prefix])
        if prefix_a != prefix_b:
            return -1 if prefix_a < prefix_b else 1
        if total_a != total_b:
            return -1 if total_a < total_b else 1
    else:
        if total_a != total_b:
            return -1 if total_a < total_b else 1
    return _compare_ranking_tiebreak(a, b)


RANKING_DIMENSIONS = ("defect_count", "median", "mean")


def _defect_sort_value(row):
    """The defect-support order for the single-dimension diagnostic.

    The v2 comparator's leading evidence is the ordered prefix, but that is
    pair-specific; for the standalone "defect count" diagnostic the full total
    is the meaningful scalar.  Rows built by legacy callers without
    ``defect_total`` keep their old adaptive-prefix total.
    """
    total = row.get("defect_total")
    if total is None:
        total = row.get("defect_prefix_total")
    if total is None:
        return (10 ** 9,)
    return (int(total),)


def _median_key(row):
    med = row.get("median")
    return -(med if med is not None else -99.0)


def _mean_key(row):
    mean = row.get("mean")
    return -(mean if mean is not None else -99.0)


def _digest_key(row):
    return str(row.get("digest") or "~")


def _iqr_key(row):
    iqr = row.get("iqr")
    return (iqr if iqr is not None else 99.0)


def ranking_orders(rows: list) -> dict:
    """The three single-dimension orders of the SAME ranked rows.

    `defect_count` orders by the full defect total (then median/mean/IQR/
    digest), `median` by the panel median and `mean` by the panel mean. Every
    order is total and deterministic (a missing statistic sorts as the worst
    value), so two orders can be compared directly. These orders are REPORTING/
    DIAGNOSTIC only; the v2 champion key is `compare_defect_profiles`.
    """
    out = {}
    for dim in RANKING_DIMENSIONS:
        if dim == "defect_count":
            key = lambda r: (_defect_sort_value(r), _median_key(r), _mean_key(r),
                             _iqr_key(r), _digest_key(r))
        elif dim == "median":
            key = lambda r: (_median_key(r), _mean_key(r), _defect_sort_value(r),
                             _iqr_key(r), _digest_key(r))
        else:
            key = lambda r: (_mean_key(r), _median_key(r), _defect_sort_value(r),
                             _iqr_key(r), _digest_key(r))
        out[dim] = [str(r.get("id")) for r in sorted(rows, key=key)]
    return out


def ranking_disagreements(rows: list) -> list:
    """Every pair of the three single-dimension orders that disagrees.

    The task is a REPORT, never a gate: a census-led winner beside a
    panel-median-led winner is the signature the operator must read by hand
    (the 2026-12-01 a2/a2r round). Returning the orders and the first differing
    position makes the warning auditable. One version cannot disagree with
    itself, so fewer than two ranked rows yields no warning.
    """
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


def derive_ranking(stats: dict, candidates: list, base_rep, census: dict,
                   floor: int, round_no: int, representatives: dict = None) -> dict:
    """Rank the round's candidates from RECORDED inputs only (Rule 6's purity).

    Every input is plain data: the panel's per-version statistics (`stats`), the
    round's fresh-arm ids (`candidates`), the field member whose content IS the
    round's base (`base_rep`), the panel's issue census (`census`) and the defect
    floor the round was decided with (`floor`). This function reads no `ctx`, no
    live config and no file, so re-deriving a past round reproduces its champion
    from the recorded inputs: a later config edit cannot move a past pin (F18
    and F19 were exactly that class of bug).

    Eligibility: a complete panel is required for every row, and a FRESH arm
    must additionally clear the anti-regression gate against the pristine
    original. The base row itself is the incumbent status quo -- the gate exists
    to stop a NEW regression, and the no-progress fallback crowns the base even
    when nothing clears the gate, so the base is judged on its panel alone.

    The returned `ranking` rows carry the core columns only. `select_champion`
    adds the REPORTED-only tiebreak inputs (critical_remaining /
    writing_remaining / manual_steps), which never rank.
    """
    trace = []
    candidates = [str(c) for c in (candidates or [])]
    representatives = {str(k): str(v) for k, v in (representatives or {}).items() if v}
    missing = [c for c in candidates if c not in stats and c not in representatives]
    if missing:
        trace.append(f"candidate(s) {missing} are not field members this round (their content was "
                     f"deduplicated into another member, or the arm did not run) -> not eligible "
                     f"to win")
    # (id to crown, id of the row that carries its stats, is_base)
    contenders = [(c, c, False) for c in candidates if c in stats]
    # A candidate that deduplicated away is still represented in the field by
    # the member it merged into. Under rule 5 that representative -- not the
    # dropped candidate -- is what competes (its bytes are the judged bytes), so
    # the block below only RECORDS why the candidate itself is ineligible.
    for cid in candidates:
        if cid in stats:
            continue
        rep = representatives.get(cid)
        if rep is None:
            continue
        # Rule 5: a candidate's identity is its CONTENT DIGEST, and a version that
        # was not judged cannot win. A deduplicated candidate has no panel row of
        # its own, so its bytes were never scored; the judged bytes are the
        # REPRESENTATIVE's, and those compete under the representative's own id.
        # Crowning the dropped id and then pinning its own corpus published
        # never-judged bytes under a judged row.
        if rep not in stats:
            trace.append(f"candidate {cid!r} is content-identical to field member {rep!r}, which "
                         f"has NO stats row in this field -> not eligible to win")
            continue
        trace.append(f"candidate {cid!r} is content-identical to judged field member {rep!r} "
                     f"(same content, different file names), so only {rep!r}'s bytes were "
                     f"scored: {cid!r} is not eligible to win, and that content competes "
                     f"under {rep!r}")
        # And it must actually COMPETE under `rep`: the trace said so, but the
        # representative was never appended unless it was itself a candidate or
        # the base, so a deduplicated candidate whose rep is a pin/original
        # could never win.
        if rep != base_rep and all(c != rep for c, _rid, _b in contenders):
            # A representative that IS the pristine original has no directed
            # score against itself, so the fresh-arm anti-regression gate can
            # never be complete for it (F29). Its bytes ARE the baseline: treat
            # the row as base-like (the gate is exempt) instead of appending it
            # and then making it ineligible with an impossible self-comparison.
            _self_baseline = rep == ORIGINAL_ID
            if _self_baseline:
                trace.append(f"field member {rep!r} is the pristine original itself: it "
                             f"competes as the baseline (no self-comparison is possible), "
                             f"so the anti-regression gate does not apply to its own row")
            contenders.append((rep, rep, _self_baseline))
    if base_rep and base_rep not in stats:
        # The round's base member has no panel row (a trimmed/legacy state): it
        # cannot compete, and subscripting it would abort the whole decision.
        trace.append(f"the round's base is content-identical to field member {base_rep!r}, "
                     f"but that member has NO stats row in this field; the base cannot compete "
                     f"and the selection falls back to the fresh arms only")
    elif base_rep:
        contenders.append((A1_ID, base_rep, True))
        trace.append(f"the round's base A1_{round_no} is content-identical to field member "
                     f"{base_rep!r}; that member's row is the base's row and competes, so the "
                     f"round can never crown a version the panel ranks below the version it "
                     f"started from")
    else:
        trace.append("the round's base has no row in this field (no digest match); the selection "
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
            # An ABSENT/None flag is not a complete anti-regression panel: only
            # a recorded pass (True) may clear the gate (Rule 6).
            trace.append(f"{label}: ANTI-REGRESSION PANEL INCOMPLETE "
                         f"({st.get('vs_original_n')} of {st.get('vs_original_expected')} scores "
                         f"against the original) -> ineligible")
            continue
        if not is_base and not st.get("anti_regression_ok"):
            # The recorded stats say the configured rule rejected the version;
            # they do not say WHICH rule (median or sign). Printing "median < 0"
            # for a sign-rule failure was wrong evidence.
            trace.append(f"{label}: anti-regression gate FAILED (the configured "
                         f"vs-original rule rejected this version; recorded value "
                         f"{st.get('vs_original')!r}) -> ineligible")
            continue
        if not str(st.get("digest") or "").strip():
            # Rule 5: a candidate's identity is its content digest. A row with
            # no recorded digest cannot be told from another except by its arm's
            # name/input order, so it is ineligible rather than silently ranked
            # by that order.
            trace.append(f"{label}: no content digest recorded -> ineligible: identity is "
                         f"the content digest (Rule 5), and an undigested row would be "
                         f"ordered by its name/position")
            continue
        if st.get("caption_gate_ok") is False:
            # Advisory only: reported, never a gate. This is the master prompt's
            # treatment of its cover-letter word rule, applied to captions.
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
            # A complete/eligible-looking row from a legacy or partial stats
            # provider used to raise KeyError while the rows were built, which
            # aborted the whole pure core (F091). A row that cannot supply the
            # ranking statistics is ineligible, with a trace, not a crash.
            trace.append(f"{label}: complete row is missing panel statistic(s) "
                         f"{absent_stats} -> ineligible: a legacy/partial stats provider "
                         f"cannot be ranked")
            continue
        eligible.append((cid, row_id))
    if not eligible:
        trace.append("no eligible rows: the champion falls back to A1_r (this round made no "
                     "demonstrable, non-regressing progress). If the cause was an incomplete "
                     "panel, re-run the judge stage (`retry --run <judge id>`) before trusting "
                     "this fallback -- an incomplete panel is not evidence of no progress.")
        # Return the same tie-break block the ranked path returns. Without it
        # finalize_round fell back to the CURRENT config floor while claiming to
        # freeze the floor the ranking used, and the member table rendered '-'
        # for every defects@K cell (F212).
        return {"champion": A1_ID, "champion_rep": base_rep, "eligible": [], "ranking": [],
                "trace": trace, "ranking_warnings": [], "ranking_orders": {},
                "tiebreak": {"floor": floor, "cells_used": 0, "cell_order": [],
                             "cells_total": len(tiebreak_cell_names())}}
    rows = []
    for cid, row_id in eligible:
        st = stats[row_id]
        rows.append({"id": cid, "rep": row_id, "is_base": bool(cid == A1_ID and base_rep),
                     "n": st["n"], "median": st["median"], "mean": st["mean"],
                     "iqr": st["iqr"], "vs_original": st.get("vs_original"),
                     "vs_base": st.get("vs_base"),
                     "digest": st.get("digest"),
                     "author_placeholders": st.get("author_placeholders"),
                     "issues": (_issue_summary_from_census(row_id, census)
                                if _census_row_measured(_census_row(row_id, census))
                                else None),
                     "captions": st.get("caption_note")})
    # The adaptive prefix is retained for the reported defects@K diagnostic and
    # for the legacy champion_sort_key/no-progress measure.  The v2 champion
    # comparator is pairwise (compare_defect_profiles): each row carries its full
    # 48-cell vector and total, and each pair uses max(kth(A), kth(B)) as the
    # prefix when both totals reach floor.
    rep_ids = sorted({str(t["rep"]) for t in rows})
    # A version absent from the census has NO measured defect row: substituting
    # an all-zero row made it the cleanest candidate and let it outrank a version
    # the panel recorded a fatal defect against (F090). Keep such a version out
    # of the floor walk and leave its ordered census ABSENT, so
    # champion_sort_key's missing-evidence sentinel (+inf, never zero) applies.
    known_reps = [rid for rid in rep_ids if _census_row_measured(_census_row(rid, census))]
    cell_names, _matrix, cumulative = issue_matrix_and_cumulative(census, known_reps)
    prefix_cells = tiebreak_prefix_cells(cumulative, known_reps, floor)
    for t in rows:
        if not _census_row_measured(_census_row(t["rep"], census)):
            t["defect_prefix_total"] = None
            t["defect_prefix_census"] = None
            t["defect_cells"] = None
            t["defect_total"] = None
            t["tiebreak_prefix_cells"] = prefix_cells
            trace.append(f"{t['id']}: NO census row for this version -> its ordered defect "
                         f"census is missing evidence (+inf), never a fabricated zero; it cannot "
                         f"lead the ranking")
            continue
        t["defect_prefix_total"] = (cumulative[str(t["rep"])][prefix_cells - 1]
                                    if prefix_cells else 0)
        # The leading key is the ordered census at the same prefix, not just
        # its length: the per-cell counts preserve the defect's tier/severity.
        cells = tuple(int(x) for x in (_matrix.get(str(t["rep"])) or []))
        t["defect_cells"] = cells
        t["defect_total"] = int(sum(cells))
        t["defect_prefix_census"] = cells[:prefix_cells]
        t["tiebreak_prefix_cells"] = prefix_cells
    # V2 ranking key, in order:
    #   ordered defect-cell prefix (pair-specific K, when both totals >= floor)
    #   -> full defect total -> -median -> -mean -> IQR -> digest.
    # Missing census is missing evidence; the per-cell counts come from the
    # judges' own census, never from self-reports. The incumbent-retention rule
    # below is a panel-statistic override on an exact (median, mean, IQR) tie.
    # vs_base and MANUAL_STEPS.md are reported, never ranked on.
    rows.sort(key=cmp_to_key(lambda a, b: compare_defect_profiles(a, b, floor)))
    champ_row = rows[0]
    # Three single-dimension rankings (defect count, median, mean) are reported
    # beside the pre-registered key. A pair that disagrees is a SEVERE WARNING,
    # never a ranking input and never a fatal error: the operator must read the
    # packages by hand (the 2026-12-01 a2/a2r round is the canonical case, where
    # a single omitted judge row put the pre-repair arm first on defects while
    # the panel's median preferred the repaired arm).
    _ranking_warnings = ranking_disagreements(rows)
    for _w in _ranking_warnings:
        trace.append("SEVERE WARNING (non-fatal): " + _w["note"])
    # DIAGNOSTIC, never a ranking input: when the defect census puts a version
    # first whose panel MEDIAN is below the runner-up's, the lead came from the
    # mention counts, not from the judges' scores. That is the signature of a
    # single session's omitted (or extra) row -- the 2026-12-01 a2/a2r round,
    # where the two packages differ by one word and a2's own judge did not file
    # the row a2r's own judge did. The key stays exactly as pre-registered; the
    # report tells the operator to read the two packages by hand.
    _panel_override = None
    if len(rows) >= 2:
        _lead, _second = rows[0], rows[1]
        _lm, _sm = _lead.get("median"), _second.get("median")
        if _lm is not None and _sm is not None and _lm < _sm:
            _panel_override = {
                "census_leader": _lead["id"], "census_leader_median": _lm,
                "panel_favoured": _second["id"], "panel_favoured_median": _sm,
                "note": ("the ordered defect census leads the key and put "
                         f"{_lead['id']} first (median {_lm}), while {_second['id']} "
                         f"has the higher panel median ({_sm}); the difference is a "
                         "mention count, not a score. Read both packages by hand "
                         "before accepting the champion.")}
            trace.append("DIAGNOSTIC (never a ranking input): " + _panel_override["note"])
    base_row = next((t for t in rows if t["is_base"]), None)
    # The incumbent's identity and statistics are a property of "the field has
    # an incumbent", not of the incumbent being eligible. A base with an
    # incomplete panel is filtered out of `rows`, and the old lookup then
    # silently skipped retention (F185). Compare against its recorded stats
    # directly.
    # Rule 6 makes retention a property of "the field has an incumbent": the
    # incumbent is EXEMPT from the eligibility gate, so an incomplete base panel
    # does not disable retention. This is the F185 invariant; F004's
    # `complete` guard reversed it and was withdrawn.
    base_stats = stats.get(base_rep) if base_rep else None
    if (base_row is None and base_stats is not None
            and champ_row["id"] != A1_ID):
        base_row = {"id": A1_ID, "rep": base_rep, "is_base": True,
                    "median": base_stats.get("median"),
                    "mean": base_stats.get("mean"), "iqr": base_stats.get("iqr")}
    if base_row is not None and champ_row is not base_row \
            and (champ_row["median"], champ_row["mean"], champ_row["iqr"]) == \
            (base_row["median"], base_row["mean"], base_row["iqr"]):
        # An exact statistical tie is not evidence of improvement: the incumbent
        # is retained rather than replaced by a version the panel cannot
        # distinguish from it (never reward a version merely for being different).
        # This is strictly a panel-statistic rule (median/mean/IQR) and it
        # OVERRIDES the v2 defect comparator on purpose: a challenger with a
        # lower defect count but an identical (median, mean, IQR) does not retire
        # the incumbent -- a better defect count separates CHALLENGERS, it does
        # not retire an incumbent the panel cannot distinguish from them.
        trace.append(f"{champ_row['id']} and the base tie exactly on (median, mean, IQR) -> "
                     f"the incumbent base is retained; a challenger must be measurably better")
        champ_row = base_row
    trace.append(
        "ranking key: pairwise defect comparator (v2): for a pair A,B, when both "
        f"defect totals are >= {floor}, compare the ordered per-cell defect census "
        "over the severity_tier_category cells up to max(kth_defect_cell(A), "
        "kth_defect_cell(B)) (each cell a separate lexicographic rung, fewer first); if that "
        "prefix ties, compare the full defect totals; for pairs below the threshold, "
        "compare the full defect totals; then -median, -mean, IQR, digest. The "
        "content digest is the provenance-free tie-break (an arm's NAME never "
        "decides a tie). Missing census is missing evidence, never a zero. "
        "An exact (median, mean, IQR) tie is applied as retention BEFORE the "
        "comparator and digest, so a different defect count separates challengers "
        "but does not retire a base the panel cannot distinguish from them. "
        "vs_base is reported but NOT a ranking key: its 2*judges directed scores "
        "are few enough that one outlier session flips the sign statistic, so the "
        "decision stays on the field-wide list. MANUAL_STEPS.md is reported but "
        "never ranked on; missing counts sentinel = +inf"
    )
    return {"champion": champ_row["id"], "champion_rep": champ_row["rep"],
            "base_rep": base_rep, "eligible": [cid for cid, _row in eligible],
            "ranking": rows, "trace": trace,
            "ranking_warnings": _ranking_warnings,
            "ranking_orders": ranking_orders(rows),
            "census_overrides_panel": _panel_override,
            "tiebreak": {"floor": floor, "cells_used": prefix_cells,
                         "cell_order": cell_names[:prefix_cells],
                         "cells_total": len(cell_names),
                         "comparator": "pairwise_defects_at_k",
                         "defect_k": floor}}
