#!/usr/bin/env python3
"""The reported ISSUE CENSUS: issues per version, tier and severity.

The operator's improvement metric over many rounds and many runs is "how many
issues of each tier does each version still carry, and who found them". The
judges' own ledger rows answer that (`introduced` rows name the target's
defects, `resolved` rows name the opponent's), so the census is pure CODE-side
counting of the sheets the panel already produced:

  * `own`  -- a version's own sessions (it was their sweep target);
  * `peer` -- the other versions' sessions (it was their comparison opponent);
  * raw: every judge-authored row counts as filed; there is no per-session or
    cross-sheet deduplication;
  * normalized by the sessions that could have mentioned the version, so the
    number is comparable across rounds, fields and runs.

This suite also pins the direction-flip diagnostic and the rule that the census
is REPORTED; the median-first ranking uses its raw weighted burden.

Run:  python3 .paper_test/test_issue_census.py
"""
from __future__ import annotations

import csv
import importlib.util
import itertools
import json
import sys
import tempfile
from pathlib import Path

from bundle_source_lib import bundle_tree, source_text
WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("paperp", WS / "paper_refine_pipeline.py")
np = importlib.util.module_from_spec(spec)
sys.modules["paperp"] = np
spec.loader.exec_module(np)

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


FIELD = ["orig", "r1_a2", "wstruct1"]


def row(tier, sev, ev, check_id):
    return {"check": check_id, "tier": tier, "severity": sev, "evidence": ev}


def comp(label, score, resolved=(), introduced=()):
    return {"opponent_label": label, "score": score, "basis": "none",
            "reason": "unit fixture", "resolved": list(resolved),
            "introduced": list(introduced),
            "checks": {c: "clean -- unit fixture" for c in np.JUDGE_COVERAGE_CHECKS}}


# One round-2 field of three versions (base pin r1_a2), one judge session each,
# with hand-written ledgers exercising every attribution rule:
#
#   A (target orig)   vs r1_a2: -2   vs wstruct1:  +2
#   B (target r1_a2)  vs orig:  +2   vs wstruct1:  +2
#   C (target wstruct1)     vs orig:  +2   vs r1_a2: 0
#
# so (orig, r1_a2) is a CONSISTENT pair (opposite own signs) and (orig, wstruct1) is a
# real direction flip (both sides claim to be better).
DEFECT_ORIG = row("correctness", "major", "abstract: n = 12 vs shipped table 13", "M4")
DEFECT_R1 = row("correctness", "minor", "Methods: unit written as uM, table uses uM/mL", "M8")
FMT_R1 = row("consistency", "minor", "Fig. 2 legend: units differ from panel labels", "M20")
SHEETS = {
    "sess_a": {"target": "orig", "label_map": {"v1": "r1_a2", "v2": "wstruct1"}, "comps": [
        comp("v1", -2, resolved=[FMT_R1], introduced=[DEFECT_ORIG]),
        # the SAME orig defect is repeated in this session's second comparison --
        # it must count once for orig, not once per opponent.
        comp("v2", 2, introduced=[DEFECT_ORIG,
                                  row("formatting", "minor", "the DOI line wraps oddly", "M20")])]},
    "sess_b": {"target": "r1_a2", "label_map": {"v1": "orig", "v2": "wstruct1"}, "comps": [
        comp("v1", 2, resolved=[DEFECT_ORIG], introduced=[DEFECT_R1]),
        comp("v2", 2, introduced=[DEFECT_R1,
                                  row("completeness", "critical", "Fig. 3 absent from the PDF", "M3")])]},
    "sess_c": {"target": "wstruct1", "label_map": {"v1": "orig", "v2": "r1_a2"}, "comps": [
        comp("v1", 2, resolved=[DEFECT_ORIG],
             introduced=[row("completeness", "minor", "panel C legend missing", "M3")]),
        comp("v2", 0, resolved=[FMT_R1], introduced=[
            row("completeness", "minor", "panel C legend missing", "M3")])]},
}


def make_ctx(tmp: Path):
    ctx = np.Ctx(tmp)
    ctx.cfg = {"rounds": 2, "judges": 1, "caption_limit": 0, "rewrites": [1, 1],
               "revises": [1, 1]}
    ctx.state = {"version": np.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [], "log": [],
                 "source_manifest": {"files": {}, "count": 0}, "original_digest": "d_orig",
                 "config": ctx.cfg}
    ctx.state["pinned"] = [{"id": "r1_a2", "round": 1, "digest": "d_pin", "source_id": "a2"}]
    ctx.state["runs"]["r2_a1"] = {"id": "r2_a1", "kind": "a1", "round": 2,
                                  "sandbox": "runs/r2_a1", "status": "done",
                                  "corpus_digest": "d_pin", "attempts": 1}
    for n, (sid, sheet) in enumerate(SHEETS.items(), start=1):
        tok = np.judge_target_token(2, sheet["target"])
        rid = np.rid_judge(2, tok, 1)
        ctx.state["runs"][rid] = {
            "id": rid, "kind": "judge", "round": 2, "status": "done",
            "target_id": sheet["target"], "judge_index": 1,
            "label_map": sheet["label_map"], "attempts": 1, "sandbox": f"runs/{rid}",
            "finished": f"2026-01-01T00:00:0{n}",
            "contract": np.JUDGE_CONTRACT_VERSION,
            "scores": {"run_id": rid, "target_id": sheet["target"], "judge_index": 1,
                       "comparisons": sheet["comps"]}}
    (tmp / "reports").mkdir(parents=True, exist_ok=True)
    return ctx


def test_census_attribution():
    print("== the census: own/peer attribution, raw rows, tier x severity ==")
    tmp = Path(tempfile.mkdtemp(prefix="paper_census_"))
    ctx = make_ctx(tmp)
    agg = np.aggregate_round(ctx, 2, FIELD)
    census = agg.get("issue_census") or {}
    check("the aggregate carries an issue census for every field member",
          set(census) == set(FIELD), str(sorted(census)))
    check("each version's census is normalized by the sessions that could mention it",
          all(c.get("sessions_expected") == 3 for c in census.values()),
          str({v: c.get("sessions_expected") for v, c in census.items()}))
    orig, r1, wstruct1 = census["orig"], census["r1_a2"], census["wstruct1"]
    check("orig: the repeated correctness/major row counts twice in its own session",
          orig["tiers"]["correctness"]["severities"]["major"]["own"] == 2
          and orig["tiers"]["correctness"]["severities"]["major"]["peer"] == 2,
          str(orig["tiers"]["correctness"]["severities"]["major"]))
    check("orig: the formatting/minor row is attributed to him by his own session",
          orig["tiers"]["formatting"]["severities"]["minor"]["total"] == 1
          and orig["tiers"]["formatting"]["severities"]["minor"]["own"] == 1,
          str(orig["tiers"]["formatting"]))
    check("r1_a2: own minor + critical, peer minor -- no leakage between versions or tiers",
          all(r1["tiers"]["correctness"]["severities"]["minor"].get(k) == v
              for k, v in (("own", 2), ("peer", 0), ("total", 2), ("per_session", 0.6667)))
          and r1["tiers"]["completeness"]["severities"]["critical"]["total"] == 1
          and r1["tiers"]["consistency"]["severities"]["minor"]["peer"] == 2
          and r1["tiers"]["completeness"]["severities"]["minor"]["total"] == 0,
          str(r1["tiers"]))
    cm = orig["tiers"]["correctness"]["severities"]["major"]
    check("every session's mention counts as a reported mention (NO dedup)",
          (cm["own"], cm["peer"], cm["total"]) == (2, 2, 4),
          str(cm))
    check("the rates divide the reported counts by the OPPORTUNITIES (own 2 comparisons, peer 2)",
          (orig["own_opps"], orig["peer_opps"]) == (2, 2)
          and abs(cm["own_rate"] - 1.0) < 1e-9 and abs(cm["peer_rate"] - 1.0) < 1e-9,
          f"opps={orig['own_opps']}/{orig['peer_opps']} rates={cm['own_rate']}/{cm['peer_rate']}")
    # The selection's adaptive defect-prefix tie-break: the cells are the
    # canonical severity_tier_category order and the prefix sums are accumulated
    # per version.
    names, matrix, cumulative = np.issue_matrix_and_cumulative(census, FIELD)
    check("the matrix cells are severity_tier_category (critical first, minor last, peer/own)",
          names[:4] == ["critical_correctness_peer", "critical_correctness_own",
                        "critical_preservation_peer", "critical_preservation_own"]
          and names[12:14] == ["major_correctness_peer", "major_correctness_own"]
          and names[-1] == "minor_formatting_own"
          and len(names) == len(np.TIEBREAK_SEVERITY_GROUPS) * len(np.BASIS_TIERS) * 2 == 36,
          str(names[:4] + names[-2:]))
    check("the cumulative matrix is the prefix sum of the non-cumulative matrix",
          all(list(itertools.accumulate(matrix[v])) == list(cumulative[v]) for v in FIELD)
          and cumulative["orig"][-1] == orig["total"],
          f"orig last={cumulative['orig'][-1]} total={orig['total']}")
    check("the critical and major cells read their OWN census counts (no merging)",
          matrix["orig"][0] == orig["tiers"]["correctness"]["severities"]["critical"]["peer"]
          and matrix["orig"][1] == orig["tiers"]["correctness"]["severities"]["critical"]["own"]
          and matrix["orig"][12] == orig["tiers"]["correctness"]["severities"]["major"]["peer"]
          and matrix["orig"][13] == orig["tiers"]["correctness"]["severities"]["major"]["own"],
          f"{matrix['orig'][:2]}+{matrix['orig'][12:14]}")
    check("wstruct1: the same row repeated across one session's comparisons counts twice",
          wstruct1["total"] == 2 and wstruct1["tiers"]["completeness"]["severities"]["minor"]["own"] == 2
          and wstruct1["own"] == 2 and wstruct1["peer"] == 0, str(wstruct1))
    check("the severity totals sum the tiers and the rate divides by the expected sessions",
          orig["severities"]["major"]["total"] == 4
          and orig["severities"]["minor"]["total"] == 1
          and orig["total"] == 5 and orig["per_session"] == round(5 / 3, 4)
          and orig["own"] == 3 and orig["peer"] == 2
          and orig["own_sessions"] == 1 and orig["peer_sessions"] == 2,
          f"sev={orig['severities']} total={orig['total']} rate={orig['per_session']}")
    check("a malformed ledger row is ignored, never counted",
          np.build_issue_census(
              [("s", "orig", "wstruct1", {"score": 0, "resolved": [
                  {"tier": "nonsense", "severity": "major", "evidence": "x"}],
                  "introduced": []})], FIELD)["orig"]["total"] == 0)
    return tmp, ctx, agg


def test_census_is_reported_never_ranked(tmp, ctx, agg):
    print()
    print("== the census never moves a score, a median or a champion ==")
    # Strip every ledger row: the scores are identical, so every statistic and
    # the selection must be identical too.
    for rec in ctx.state["runs"].values():
        if rec.get("kind") == "judge":
            for c in rec["scores"]["comparisons"]:
                c["resolved"], c["introduced"] = [], []
    agg2 = np.aggregate_round(ctx, 2, FIELD)
    same = all(agg["stats"][v].get("median") == agg2["stats"][v].get("median")
               and agg["stats"][v].get("mean") == agg2["stats"][v].get("mean")
               for v in FIELD)
    check("stripping the ledger changes no median/mean (it is reported, not ranked)", same,
          str({v: (agg["stats"][v].get("median"), agg2["stats"][v].get("median"))
               for v in FIELD}))
    check("the stripped panel's census is empty (the counts came from the rows)",
          all((agg2["issue_census"][v] or {}).get("total") == 0 for v in FIELD),
          str({v: agg2["issue_census"][v]["total"] for v in FIELD}))
    model = np.score_model_doc()
    check("the score model documents the median-first raw weighted burden",
          model.get("ranking_key") == "median_mean_weighted_burden_v1"
          and any("median" in str(x).lower() for x in (model.get("tiebreaks") or []))
          and any("burden" in str(x).lower() for x in (model.get("tiebreaks") or [])))
    check("the self-reported counts are reported but no longer ranked",
          any("critical_remaining" in str(x)
              for x in (model.get("reported_but_not_ranked") or []))
          and any("writing_remaining" in str(x)
                  for x in (model.get("reported_but_not_ranked") or []))
          and not any("critical_remaining" in str(x) for x in (model.get("tiebreaks") or [])))


def test_defect_list_file(tmp, ctx, agg):
    """`reports/round<r>_defects.csv`: the census's long form, one row per defect.

    The file must answer "WHICH defects" beside the census's "how many": every
    mention carries the version it is attributed to, its source (own/peer), the
    comparison's target and opponent, the frozen check id, the defect class
    (tier) and severity, and the sheet's own evidence sentence. `counted=yes`
    rows must add up to the census, so the two files can never drift apart.
    """
    print()
    print("== the defect list: every defect the panel filed, with its meta ==")
    p = np.write_round_defects(ctx, 2, agg)
    with open(p, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check("the file exists in reports/ with the documented columns",
          p == ctx.reports_dir / "round2_defects.csv"
          and list(rows[0]) == list(np.DEFECT_LIST_FIELDS), str(list(rows[0])))
    counted = {}
    for r in rows:
        if r["counted"] == "yes":
            counted[r["version"]] = counted.get(r["version"], 0) + 1
    census = agg["issue_census"]
    check("the counted rows add up to the census, version by version",
          counted == {v: census[v]["total"] for v in FIELD}, str(counted))
    check("every row names a session's judge index, a check id and a class",
          all(r["judge_index"] == "1" and r["check"] and r["tier"] in np.BASIS_TIERS
              and r["severity"] in np.SEVERITIES for r in rows),
          str(rows[0]))
    check("a resolved row belongs to the comparison's OPPONENT (peer source)",
          all(r["version"] == r["peer_version"] and r["source"] == "peer"
              for r in rows if r["side"] == "resolved"))
    check("an introduced row belongs to the comparison's TARGET (own source)",
          all(r["version"] == r["target_version"] and r["source"] == "own"
              for r in rows if r["side"] == "introduced"))
    repeated = [r for r in rows if r["evidence"] == DEFECT_ORIG["evidence"]
                and r["version"] == "orig"]
    sess_of = {np.rid_judge(2, np.judge_target_token(2, sheet["target"]), 1): name
               for name, sheet in SHEETS.items()}
    check("the defect the panel filed appears in all four comparisons (no dedup)",
          len(repeated) == 4
          and sorted(sess_of.get(r["session"]) for r in repeated)
          == sorted(["sess_a", "sess_a", "sess_b", "sess_c"]),
          str([(r["session"], r["source"]) for r in repeated]))
    check("the ordering follows the field (version), then severity (critical first)",
          [r["version"] for r in rows] == sorted([r["version"] for r in rows],
                                                 key=FIELD.index)
          and rows[0]["severity"] == "major" and rows[-1]["severity"] == "minor",
          str([(r["version"], r["severity"]) for r in rows]))
    check("the defect ids are stable, zero-padded and unique",
          [r["defect_id"] for r in rows] == [f"r2-D{i:04d}" for i in range(1, len(rows) + 1)])
    # No deduplication: the same evidence from two sessions is two rows, both
    # counted, and both add to the raw census.
    ev = ("line 42: the treated group showed a higher median than the control "
          "group in every cohort")
    obs = [("sess_1", "orig", "p1", comp("v1", 0, introduced=[row(
                "correctness", "major", ev, "M4")])),
           ("sess_2", "orig", "p2", comp("v1", 0, introduced=[row(
                "correctness", "major", ev, "M4")]))]
    led = np.build_issue_ledger_rows(obs, ["orig"])
    cens = np.build_issue_census(obs, ["orig"])["orig"]
    check("both mentions are kept and counted",
          len(led) == 2 and all(r["counted"] == "yes" for r in led)
          and cens["total"] == 2, str([(r["session"], r["counted"]) for r in led]))
    check("the defect list's counted rows add up to the raw census",
          sum(1 for r in led if r["counted"] == "yes") == cens["total"],
          f"{sum(1 for r in led if r['counted'] == 'yes')} vs {cens['total']}")


def test_direction_flips(tmp):
    print()
    print("== panel quality: a flip is BOTH sides claiming to be better ==")
    ctx = make_ctx(Path(tempfile.mkdtemp(prefix="paper_census_flip_")))
    agg = np.aggregate_round(ctx, 2, FIELD)
    flips = agg["diagnostics"]["panel_quality"]["direction_flips"]
    check("the consistent pair (orig vs r1_a2) is NOT reported as a flip",
          not any(x.startswith("orig vs r1_a2") for x in flips), str(flips))
    check("the pair where both sides claim to be better IS reported",
          len(flips) == 1 and flips[0].startswith("orig vs wstruct1"), str(flips))
    report_gloss = "the two sides' judges disagree about who is better"
    src = source_text(WS / "paper_refine_pipeline.py", encoding="utf-8")
    check("the report's gloss for the list matches the fixed condition",
          report_gloss in " ".join(src.split()))


def test_member_table_columns(tmp, ctx, agg):
    """The run's member table: key-ordered columns and no '-' where the round has records."""
    print()
    print("== the run's member table: selection-key column order, every evidence cell filled ==")
    # The archived reviews: round 2 reviewed THIS round's base (the pin r1_a2),
    # round 1 reviewed the pristine original -- whose writing findings are all
    # still open, because the original itself is never revised.
    for rnd, cats in ((2, [2, "2", 2, 1]), (1, [2, "2"])):
        archive = ctx.reports_dir / f"round{rnd}_review"
        archive.mkdir(parents=True, exist_ok=True)
        (archive / "findings.json").write_text(
            json.dumps({"findings": [{"id": f"F-{i:03d}", "category": c, "severity": "Major"}
                                     for i, c in enumerate(cats, start=1)]}), encoding="utf-8")
    # A fresh arm the ranking did not admit still has its own marker to report.
    ctx.state["runs"]["r2_wstruct1"] = {"id": "r2_wstruct1", "kind": "rewrite", "round": 2,
                                  "status": "done", "sandbox": "runs/r2_wstruct1", "attempts": 1,
                                  "summary": {"writing_remaining": 4, "critical_remaining": 0,
                                              "manual_items": 1}}
    field = [{"id": v} for v in FIELD]
    sel = {"champion": "r1_a2", "champion_rep": "r1_a2", "base_rep": "orig",
           "ranking": [
               {"id": "a1", "rep": "r1_a2", "is_base": True, "burden": 7,
                "writing_remaining": float("inf"),
                "issues": np.champion_issue_summary("r1_a2", agg)}]}
    rows = np.round_member_table_rows(ctx, 2, field, agg, sel, "r1_a2")
    head, body = rows[0], rows[1:]
    check("the columns read in the champion-selection key order",
          head == ["member", "burden", "median", "mean", "IQR", "digest", "n/expected",
                   "vs_orig", "vs_base", "severity totals crit/maj/min", "writing*",
                   "hand-off", "note"], str(head))
    by = {r[0]: dict(zip(head, r)) for r in body}
    check("every member has a row", set(by) == set(FIELD), str(sorted(by)))
    census_sev = np.champion_issue_summary("orig", agg)
    orig = by["orig"]
    check("the unranked original shows its own raw burden and severities, not '-'",
          orig["burden"] == str(np.burden_int_from_counts(
              np.severity_counts_from_census("orig", agg["issue_census"]))) != "-"
          and orig["severity totals crit/maj/min"] ==
          "/".join(str(int((census_sev[sev] or {}).get("own") or 0)
                        + int((census_sev[sev] or {}).get("peer") or 0))
                   for sev in ("critical", "major", "minor")), str(orig))
    check("the original's writing cell is the review OF THE ORIGINAL (round 1), all open",
          orig["writing*"] == "2", orig["writing*"])
    check("the base's member row carries the base ranking entry and THIS round's review count",
          by["r1_a2"]["burden"] == "7" and by["r1_a2"]["writing*"] == "3",
          str(by["r1_a2"]))
    check("an arm the ranking did not admit still reports its own marker count",
          by["wstruct1"]["writing*"] == "4" and by["wstruct1"]["burden"] != "-", str(by["wstruct1"]))
    sel2 = dict(sel, ranking=[r for r in sel["ranking"] if r["id"] != "a1"])
    orig2 = {r[0]: dict(zip(head, r))
             for r in np.round_member_table_rows(ctx, 2, field, agg, sel2, "r1_a2")[1:]}["orig"]
    check("a member absent from the ranking falls back to the raw census burden",
          orig2["burden"] == str(np.burden_int_from_counts(
              np.severity_counts_from_census("orig", agg["issue_census"]))),
          f"{orig2['burden']} vs {np.burden_int_from_counts(np.severity_counts_from_census('orig', agg['issue_census']))}")
    check("no evidence cell is a bare '-' for a member the round has records for",
          all(by[v]["burden"] != "-" and by[v]["severity totals crit/maj/min"] != "-"
              and by[v]["writing*"] != "-" for v in FIELD), str(by))
    single = np.round_member_table_rows(
        ctx, 2, [{"id": "orig"}], agg, sel, "orig", single_candidate=True)
    srow = dict(zip(single[0], single[1]))
    judged = ("burden", "median", "mean", "IQR", "n/expected", "vs_orig", "vs_base",
              "severity totals crit/maj/min")
    check("a single-candidate member table reports N/A for every judging cell",
          all(srow[col] == "N/A" for col in judged)
          and srow["digest"] != "N/A"
          and "NOT JUDGED" in srow["note"], str(srow))


def test_census_file_and_table(tmp, ctx, agg):
    print()
    print("== the census file and the report table ==")
    p = np.write_round_issue_census(ctx, 2, agg)
    check("reports/round2_issue_census.csv is written", p.is_file(), str(p))
    with open(p, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    check("ONE row per (version, tier, severity), with the run name on each",
          len(rows) == len(FIELD) * len(np.BASIS_TIERS) * len(np.SEVERITIES)
          and all(r["run"] == ctx.root.name for r in rows), str(len(rows)))
    by = {(r["version"], r["tier"], r["severity"]): r for r in rows}
    r = by[("orig", "correctness", "major")]
    check("the correctness/major row carries the raw counts and the exposure rates",
          (r["own"], r["peer"], r["total"]) == ("2", "2", "4")
          and abs(float(r["per_session"]) - 1.3333) < 1e-6
          and (r["own_sessions"], r["peer_sessions"], r["sessions_expected"]) == ("1", "2", "3")
          and abs(float(r["own_rate"]) - 1.0) < 1e-9
          and abs(float(r["peer_rate"]) - 1.0) < 1e-9
          and (r["own_opps"], r["peer_opps"]) == ("2", "2"),
          str(r))
    r2 = by[("r1_a2", "completeness", "critical")]
    check("a critical defect appears in its own tier and its own severity",
          (r2["own"], r2["total"], r2["severity"]) == ("1", "1", "critical"), str(r2))
    head = list(np.ISSUE_CENSUS_TABLE_HEAD)
    table = np.issue_census_table(agg)
    check("the report table has one row per member and the same numbers",
          len(table) == len(FIELD) and [x[0] for x in table] == FIELD, str(table))
    orow = dict(zip(head, table[0]))
    check("the table's tier and severity columns read the raw census",
          orow["correctness"] == "4" and orow["formatting"] == "1"
          and orow["major"] == "4" and orow["minor"] == "1"
          and orow["critical"] == "0" and orow["own/peer"] == "3/2",
          str(orow))
    # fileA (the non-cumulative severity_tier_category matrix) and its prefix-sum
    # sibling, stored beside the census file.
    p_m = np.write_round_issue_matrix(ctx, 2, agg)
    p_c = np.write_round_issue_cumulative(ctx, 2, agg)
    check("the matrix and cumulative files sit beside the census file",
          p_m.is_file() and p_c.is_file()
          and p_m.parent == p.parent == p_c.parent, f"{p_m} {p_c}")
    with open(p_m, newline="", encoding="utf-8") as f:
        mrows = list(csv.DictReader(f))
    with open(p_c, newline="", encoding="utf-8") as f:
        crows = list(csv.DictReader(f))
    mhead, chead = list(mrows[0]), list(crows[0])
    cells = np.tiebreak_cell_names()
    check("both files have the same version rows and the same severity_tier_category columns",
          mhead == chead == ["run", "round", "version"] + cells
          and [r["version"] for r in mrows] == FIELD
          and [r["version"] for r in crows] == FIELD,
          str(mhead[:5]))
    by_v = {r["version"]: r for r in mrows}
    cy_v = {r["version"]: r for r in crows}
    check("the cumulative file is the prefix sum of the matrix file",
          all(list(itertools.accumulate(int(by_v[v][c]) for c in cells))
             == [int(cy_v[v][c]) for c in cells] for v in FIELD),
          str({v: cy_v[v][cells[-1]] for v in FIELD}))


def test_raw_census_no_dedup(tmp):
    print()
    print("== the raw census: no per-session or cross-sheet dedup ==")
    ev = ("line 42: the treated group showed a higher median than the control "
          "group in every cohort")
    rows = [("sess_1", "orig", "peer_1", comp("v1", 0, introduced=[row(
        "correctness", "major", ev, "M4")])),
            ("sess_2", "orig", "peer_2", comp("v1", 0, introduced=[row(
                "correctness", "major", ev, "M4")]))]
    raw = np.build_issue_census(rows, ["orig"])["orig"]
    check("both sheets' rows are two mentions",
          raw["total"] == 2 and raw["merged"] == 0
          and raw["tiers"]["correctness"]["severities"]["major"]["own"] == 2,
          str(raw["total"]))
    check("the retired location mode is ignored, not a merge switch",
          np.build_issue_census(rows, ["orig"], dedup="location")["orig"]["total"] == 2
          and np.dedup_mode_of(None) == "off"
          and np.dedup_mode_of(type("C", (), {"cfg": {"dedup_mode": "location"}})()) == "off",
          str(np.build_issue_census(rows, ["orig"], dedup="location")["orig"]["total"]))
    check("the ledger rows are all counted and carry no merge target",
          all(r["counted"] == "yes" and not r["merged_into"]
              for r in np.build_issue_ledger_rows(rows, ["orig"])))


def test_census_from_filtered_rows_repeated_row():
    print()
    print("== the triageTP census keeps a row repeated across one session's comparisons ==")
    ev = ("line 42: the treated group showed a higher median than the control "
          "group in every cohort")
    obs = [("sess_1", "orig", "peer_1", comp("v1", 0, introduced=[row(
                "correctness", "major", ev, "M4")])),
           ("sess_1", "orig", "peer_2", comp("v2", 0, introduced=[row(
                "correctness", "major", ev, "M4")]))]
    raw = np.build_issue_census(obs, ["orig"])["orig"]
    led = np.build_issue_ledger_rows(obs, ["orig"])
    tpl = np.build_issue_census(obs, ["orig"])
    filtered = np.census_from_filtered_rows(tpl, led)
    check("the raw census counts both mentions in one session",
          raw["total"] == 2, str(raw["total"]))
    check("census_from_filtered_rows preserves the raw count for the repeated row",
          filtered["orig"]["total"] == raw["total"] == 2
          and filtered["orig"]["tiers"]["correctness"]["severities"]["major"]["own"] == 2,
          str(filtered["orig"].get("total")))


def test_severity_lattice_and_three_rungs(tmp):
    print()
    print("== the lattice has three rungs; critical and major stay apart ==")
    crit_row = row("correctness", "critical", "line 90: the conclusion contradicts the "
                   "reported table values everywhere", "M1")
    major_row = row("correctness", "major", "line 12: the reported sample size differs", "M1")
    cen = np.build_issue_census(
        [("s1", "v1", "v2", comp("v2", 0, introduced=[crit_row, major_row]))],
        ["v1", "v2"])
    sev = cen["v1"]["tiers"]["correctness"]["severities"]
    check("the long-form census keeps critical and major apart",
          sev["critical"]["own"] == 1 and sev["major"]["own"] == 1,
          f"{sev['critical']['own']}/{sev['major']['own']}")
    names, matrix, cumulative = np.issue_matrix_and_cumulative(cen, ["v1", "v2"])
    check("the lattice keeps the critical and major rows in their own cells",
          matrix["v1"][1] == 1 and matrix["v1"][13] == 1 and matrix["v1"][0] == 0
          and cumulative["v1"][1] == 1 and cumulative["v1"][13] == 2,
          f"cells={matrix['v1'][:2]}+{matrix['v1'][12:14]}")
    check("the lattice is 36 cells, critical first and minor last",
          len(names) == 36 and names[0] == "critical_correctness_peer"
          and names[12] == "major_correctness_peer"
          and np.TIEBREAK_SEVERITY_GROUPS[:2] == (("critical", ("critical",)),
                                                  ("major", ("major",))),
          str(names[:2] + names[12:14]))


def test_retired_dedup_cli(tmp):
    print()
    print("== the retired dedup CLI is refused ==")
    import json
    import shutil
    import subprocess
    root = tmp / "root"
    src = tmp / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "manuscript.md").write_text("Abstract\n\nwords here.\n", encoding="utf-8")
    cli = [sys.executable, str(WS / "paper_refine_pipeline.py")]
    r = subprocess.run(cli + ["setup", "--source", str(src), "--root", str(root),
                              "--rounds", "1", "--judges", "1", "--rewrites", "0",
                              "--revises", "1", "--dedup-mode", "location"],
                       capture_output=True, text=True)
    check("setup --dedup-mode is refused", r.returncode != 0,
          (r.stderr or r.stdout)[-200:])
    r = subprocess.run(cli + ["set-dedup-mode", "location", "--root", str(root)],
                       capture_output=True, text=True)
    check("set-dedup-mode is refused", r.returncode != 0,
          (r.stderr or r.stdout)[-200:])
    shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    tmp, ctx, agg = test_census_attribution()
    test_census_is_reported_never_ranked(tmp, ctx, agg)
    test_direction_flips(tmp)
    test_member_table_columns(tmp, ctx, agg)
    test_census_file_and_table(tmp, ctx, agg)
    test_defect_list_file(tmp, ctx, agg)
    test_raw_census_no_dedup(tmp)
    test_census_from_filtered_rows_repeated_row()
    test_severity_lattice_and_three_rungs(tmp)
    test_retired_dedup_cli(tmp)
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL ISSUE-CENSUS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
