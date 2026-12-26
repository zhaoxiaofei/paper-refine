#!/usr/bin/env python3
"""Cross-agent consistency: ONE rule set for the reviewer, auditor, rewriter,
reviser, integrator and (blind) comparison session; and the new defaults.

Run:  python3 .paper_test/test_agent_consistency_2026_0922.py

The operator found the sessions applying different rules -- an integration
session invited to IGNORE a "cosmetic-only difference" that the comparison
sessions SCORE as a counted minor row, adopted checks that only some sessions
knew about, an auditor with no disposition bar. The cure is mechanical: one text
in one place, injected verbatim into every prompt, plus this suite, which fails
if any prompt loses a block or grows a private rule. The ONLY allowed asymmetry
is the comparison session's blindness to provenance (which session produced
which package, when, in what order).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bundle_source_lib import bundle_tree, source_text
WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


nb = _load("paper_consistency", WS / "paper_refine_pipeline.py")
stub_agent = _load("paper_consistency_stub", WS / ".paper_test" / "stub_agent.py")
stub_judge = _load("paper_consistency_judge", WS / ".paper_test" / "stub_judge.py")
FAILS = []
TMPDIRS = []

PROVENANCE_WORDS = {
    r"\bround\b": "round", r"\barm\b": "arm", r"\brewrite\b": "rewrite",
    r"\brevised\b": "revised", r"\brevision\b": "revision",
    r"\bintegration\b": "integration", r"\bmerge\b": "merge",
    r"\bchampion\b": "champion", r"\b(?:a1|a2|wstruct1|i1)\b": "arm id",
    r"\br\d+_judge": "round-prefixed run id", r"CHANGELOG": "bookkeeping name",
    r"MANUAL_STEPS": "bookkeeping name", r"REVISION_REPORT": "bookkeeping name",
    r"DIFF_LEDGER": "bookkeeping name", r"AUTHOR TO COMPLETE": "marker token",
}


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def cli(*argv, timeout=900):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *argv],
                          capture_output=True, text=True, timeout=timeout)


def prompts() -> dict:
    P = Path("/tmp/x")
    return {
        "review": nb.review_prompt(P, "r1_guided_review", 1),
        "audit": nb.audit_prompt(P, "r1_audit", 1),
        "rewrite": nb.rewrite_prompt(P, "r1_wstruct1", 1, index=1, total=2),
        "revise": nb.revise_prompt(P, "r1_a2_revise", 1),
        "integrate": nb.integrate_prompt(P, "r1_i1", 1, self_id="a1", other_ids=["wstruct1"]),
        "judge": nb.judge_prompt(P, "judge_tok_j1", 1, "tok", 1, 1, ["v1"]),
    }


# ---------------------------------------------------------------------------
# 1. one rule set in every prompt
# ---------------------------------------------------------------------------


def test_shared_blocks_everywhere():
    print()
    print("== the same decision rules and the same adopted checks in every session ==")
    P = prompts()
    shared = nb.shared_blocks()
    for role, text in P.items():
        check(f"{role}: carries the shared rules + adopted checks verbatim",
              text.count(shared) == 1,
              f"occurrences={text.count(shared)}")
        check(f"{role}: no unresolved token", not re.search(r"@@[A-Z_]+@@", text))
    rules = {role: text[text.index("=== THE SHARED DECISION RULES"):
                       text.index("=== THE ADOPTED CHECKS")]
             for role, text in P.items()}
    check("the rule text is byte-identical across all six sessions",
          len(set(rules.values())) == 1, str({k: len(v) for k, v in rules.items()}))
    for key in ("D1. ONE vocabulary", "D2. FOUR dispositions", "D3. NOTHING NAMEABLE",
                "D4. ONE bar", "D5. ONE manual list", "D6. ONE reading", "D7. ONE exception",
                "D8. A FACT IS NOT A REMOVAL SURFACE", "D9. AN E-MAIL ADDRESS IS A CONTACT FACT",
                "D10. AN OPAQUE IDENTIFIER OR EXTERNALLY-ASSIGNED FACT"):
        check(f"the shared rules carry {key!r}",
              all(key in t for t in P.values()))


def test_role_applicable_blocks():
    print()
    print("== a rule applicable to one session is applicable to every session it can affect ==")
    P = prompts()
    # These blocks are provenance-free and apply to every session that reads a
    # package: the checklist, the evidence reading, the vocabulary, the bars, the
    # standing exemptions, the auxiliary/derived-output rules and the validator.
    universal = {
        "CONCLUSION/VOCABULARY": "DEFECT CLASSES — ONE VOCABULARY",
        "STANDING EXEMPTIONS": "Standing exemptions",
        "HAND-OFF AUXILIARIES": "PIPELINE AUXILIARY FILES",
        "DERIVED OUTPUTS": "DERIVED BUILD OUTPUTS",
        "VISUAL INSPECTION": "VISUAL INSPECTION",
        "DOCX CLI": "OPTIONAL TOOLING",
        "ZOTERO ROUTE": "ZOTERO REFERENCE TOOLING",
        "VALIDATION": "VALIDATION AFTER EDITING",
        "CAPTION RULE": "FIGURE-LEGEND LENGTH",
        "LENGTH RULE": "ABSTRACT / MAIN-TEXT LENGTH",
        "ADOPTED CHECKS": "=== THE ADOPTED CHECKS",
    }
    for label, needle in universal.items():
        missing = [role for role, text in P.items() if needle not in text]
        check(f"{label} is in all six sessions", not missing, f"missing in {missing}")
    # The hand-off rule has exactly one documented variant: the comparison
    # session's provenance-neutral wording. The default mode is `readme`, so a
    # document carries no marker and the item lives in the package README.
    check("the hand-off README rule is in the five non-comparison sessions",
          all("PIPELINE HAND-OFF ITEMS" in P[r]
              and "README-AUTHOR-TO-COMPLETE.md" in P[r]
              and "PIPELINE HAND-OFF PLACEHOLDERS" not in P[r]
              for r in ("review", "audit", "rewrite", "revise", "integrate")))
    check("the comparison session carries the neutral placeholder rule instead",
          "PLACEHOLDER TEXT IN A PACKAGE" in P["judge"]
          and "PIPELINE HAND-OFF PLACEHOLDERS" not in P["judge"])
    # Role-specific rules stay role-specific, and the ones that look universal
    # are named here so a future drift has to argue with this list.
    check("the language pass is in the three package-producing sessions",
          all("LANGUAGE PASS" in P[r] for r in ("rewrite", "revise", "integrate"))
          and all("LANGUAGE PASS" not in P[r] for r in ("review", "audit")))
    check("the difference ledger is in the integration session only",
          "INTEGRATION DIFFERENCE LEDGER" in P["integrate"]
          and all("INTEGRATION DIFFERENCE LEDGER" not in P[r]
                  for r in ("review", "audit", "rewrite", "revise")))
    check("the comparison session maps its rubric onto the same eleven checks",
          "Q1-Q11 correspond one-to-one to the" in P["judge"])
    check("the two validation variants differ only by the bookkeeping name",
          nb.validation_block("judge").replace("your own review note", "")
          == nb.VALIDATION_RULE.replace("MANUAL_STEPS.md", ""))


def test_cosmetic_rule_is_one_rule():
    print()
    print("== a nameable difference is never 'cosmetic' -- for anyone ==")
    P = prompts()
    rule = nb.DEFECT_CLASS_RULE_TEMPLATE
    check("the shared vocabulary says a nameable difference is never cosmetic",
          "A difference that\n    cannot be named in this vocabulary is COSMETIC" in rule
          or "cannot be named in this vocabulary is COSMETIC" in rule.replace("\n", " "))
    check("it says formatting/writing rows are counted, never cosmetic",
          "formatting` and `writing` included" in rule)
    check("the integration session's difference classes no longer say 'IGNORE'",
          "-> IGNORE" not in P["integrate"] and "cosmetic-only difference" not in P["integrate"])
    check("the integration rule tells the session what a drop requires",
          "not nameable" in P["integrate"] and "Dropping a NAMEABLE difference" in P["integrate"])
    check("the comparison session scores formatting/writing rows on the same three rungs",
          "graded on the same three rungs as every other class" in P["judge"]
          and "counted at its own class and rung" in P["judge"])
    check("both sessions read the same cosmetic sentence from the shared rules",
          P["judge"].count("cannot be named in this vocabulary is COSMETIC") == 1
          and P["integrate"].count("cannot be named in this vocabulary is COSMETIC") == 1)


def test_check_id_coverage():
    print()
    print("== every session disposes the same check ids ==")
    P = prompts()
    for cid in ("M21", "M22", "M23", "M24"):
        check(f"{cid} is named in every session's prompt",
              all(cid in t for t in P.values()),
              str([r for r, t in P.items() if cid not in t]))
    expected = tuple(nb.JUDGE_COVERAGE_CHECKS)
    check("the pipeline's judge coverage list carries M1-M24 + J1-J4",
          all(f"M{i}" in expected for i in range(1, 25))
          and all(f"J{i}" in expected for i in range(1, 5)),
          str(len(expected)))
    check("the two judge stubs dispose exactly the pipeline's check ids (same set)",
          set(stub_judge.JUDGE_CHECK_IDS) == set(expected)
          and set(stub_agent.JUDGE_CHECK_IDS) == set(expected),
          f"{len(stub_judge.JUDGE_CHECK_IDS)} vs {len(expected)}")
    # The review postcheck requires M18-M24 coverage, so the SKILL the reviewer
    # actually reads must list the same ids: a coverage table built from the
    # skill's own list (M1-M17, J1-J4, M18-M20) fails the run with "coverage
    # table is missing check id(s) ['M21', 'M22', 'M23', 'M24']". This check is
    # the runtime proof of the contract (the old one was `... or True`, which
    # could never fail).
    tmp = scratch("paper_cov_")
    sb = tmp / "r1_guided_review"
    (sb / "base").mkdir(parents=True)
    skill_ids = ([f"M{i}" for i in range(1, 18)] + ["M18", "M19", "M20"]
                 + [f"J{i}" for i in range(1, 5)])
    fj = {"submission_dir": "base",
          "coverage": [{"check": c, "disposition": "clean -- basis: artifacts/check.md"} for c in skill_ids]}
    errs, warns = [], []
    nb.check_review_contract(None, sb, fj, errs, warns)
    check("the review postcheck really requires M21-M24",
          any(all(c in e for c in ("M21", "M22", "M23", "M24")) for e in errs),
          str(errs)[:160])
    # The rewrite-parity artifacts and the architecture table are part of the
    # same contract: a review that never enumerated them fails even when the
    # coverage rows are present.
    sb2 = tmp / "r2_guided_review"
    (sb2 / "base").mkdir(parents=True)
    art2 = sb2 / "guided_review" / "artifacts"
    art2.mkdir(parents=True)
    (art2 / "M1_acronyms.md").write_text("| row |\n|---|\n", encoding="utf-8")
    full_ids = ([f"M{i}" for i in range(1, 18)] + ["M18", "M19", "M20"]
                + ["M21", "M22", "M23", "M24", "M25", "M26", "M27", "M28", "M29", "M30", "M31", "M32", "M33", "M34", "M35", "M36"]
                + [f"J{i}" for i in range(1, 6)])
    fj2 = {"submission_dir": "base",
           "coverage": [{"check": c, "disposition": "clean -- basis: artifacts/check.md"} for c in full_ids]}
    errs3 = []
    nb.check_review_contract(None, sb2, fj2, errs3, [])
    check("the review postcheck requires the M25-M29 artifacts",
          any("M25_artwork_parity.md" in e for e in errs3), str(errs3)[:160])
    check("the review postcheck requires the M30 source-hierarchy artifact",
          any("M30_hierarchy_reconciliation.md" in e for e in errs3), str(errs3)[:160])
    check("the review postcheck requires a disposed ARCHITECTURE.md",
          any("ARCHITECTURE.md" in e for e in errs3), str(errs3)[:160])
    # SPLIT REVIEW: session A owns the M25-M29 artifacts, session B owns the J5
    # architecture table; neither session may be failed for the other's scope.
    def split_errors(mode, name, parity_artifacts, arch):
        sbx = tmp / name
        (sbx / "base").mkdir(parents=True, exist_ok=True)
        art = sbx / "guided_review" / "artifacts"
        art.mkdir(parents=True, exist_ok=True)
        (art / "M1_acronyms.md").write_text("| row |\n|---|\n", encoding="utf-8")
        if parity_artifacts:
            for fname in ("M25_artwork_parity.md", "M26_conventions.md",
                          "M27_evidence_coverage.md", "M28_symmetry.md",
                          "M29_caption_schema.md", "M30_hierarchy_reconciliation.md",
                  "M31_artwork_legend.md", "M32_statistics.md", "M33_availability.md",
                  "M34_source_data_coverage.md", "M35_disclosures.md",
                  "M36_zotero_parity.md"):
                (art / fname).write_text("| row | disposition |\n|---|---|\n| x | OK — tested: the row is inside its bar |\n",
                                         encoding="utf-8")
        if arch:
            (sbx / "guided_review" / "ARCHITECTURE.md").write_text(
                "| document | section | paragraphs | current structure | reader cost | "
                "proposed reorganization | class | severity | disposition |\n"
                "|---|---|---|---|---|---|---|---|---|\n"
                "| ms | all | 1 | x | none | none | writing | Minor | OK — the order serves the reader |\n",
                encoding="utf-8")
        fjx = {"submission_dir": "base",
               "coverage": [{"check": c, "disposition": "clean -- basis: artifacts/check.md"} for c in full_ids]}
        errsx = []
        nb.check_review_contract(type("C", (), {"cfg": {"review_split": mode}})(),
                                 sbx, fjx, errsx, [])
        return errsx

    errs_a = split_errors("phases", "r1_guided_review", True, False)
    check("split review (phases) A: no missing-M25-M29-artifact error (A owns them)",
          not any("M25_artwork_parity" in e for e in errs_a), str(errs_a)[:160])
    check("split review (phases) A: no missing-ARCHITECTURE error (B owns it)",
          not any("ARCHITECTURE.md" in e for e in errs_a), str(errs_a)[:160])
    errs_b = split_errors("phases", "r1_guided_review_b", False, True)
    check("split review (phases) B: no missing-M25-M29-artifact error (A owns them)",
          not any("M25_artwork_parity" in e for e in errs_b), str(errs_b)[:160])
    check("split review (phases) B: no missing-ARCHITECTURE error (B owns it)",
          not any("ARCHITECTURE.md" in e for e in errs_b), str(errs_b)[:160])
    errs_x = split_errors("aspects", "r1_guided_review", False, False)
    check("split review (aspects) A: no missing-artifact error for either family",
          not any("M25_artwork_parity" in e or "ARCHITECTURE.md" in e for e in errs_x),
          str(errs_x)[:160])
    errs_y = split_errors("aspects", "r1_guided_review_b", True, True)
    check("split review (aspects) B: no missing-artifact error for either family",
          not any("M25_artwork_parity" in e or "ARCHITECTURE.md" in e for e in errs_y),
          str(errs_y)[:160])
    errs_a_bad = split_errors("phases", "r2_guided_review", False, False)
    check("split review (phases) A: a missing M25-M29 artifact still FAILS",
          any("M25_artwork_parity" in e for e in errs_a_bad), str(errs_a_bad)[:160])
    errs_b_bad = split_errors("phases", "r2_guided_review_b", False, False)
    check("split review (phases) B: a missing ARCHITECTURE.md still FAILS",
          any("ARCHITECTURE.md" in e for e in errs_b_bad), str(errs_b_bad)[:160])
    skill = (WS / "paper-skills" / "paper-review" / "SKILL.md").read_text(encoding="utf-8")
    sweeps = (WS / "paper-skills" / "paper-review" / "references" / "sweeps.md").read_text(
        encoding="utf-8")
    flat_skill = " ".join(skill.split())
    cov_at = flat_skill.find("5. Coverage table")
    cov_end = flat_skill.find("6. Summary note", cov_at)
    coverage_line = (flat_skill[cov_at:cov_end if cov_end != -1 else cov_at + 800]
                     if cov_at != -1 else "")
    acc_at = flat_skill.find("coverage table lists every")
    acc_end = flat_skill.find("2. Every sweep", acc_at)
    acceptance_line = (flat_skill[acc_at:acc_end if acc_end != -1 else acc_at + 800]
                       if acc_at != -1 else "")
    format_line = next((l for l in sweeps.splitlines() if l.startswith("check:")), "")
    check("SKILL.md's coverage table lists the adopted M21-M24",
          "M21–M24" in coverage_line or all(c in coverage_line
                                            for c in ("M21", "M22", "M23", "M24")),
          coverage_line[:160])
    check("SKILL.md's acceptance list no longer calls M21+ 'once adopted'",
          ("M21–M24" in acceptance_line
           or all(c in acceptance_line for c in ("M21", "M22", "M23", "M24")))
          and "once proposals are adopted" not in acceptance_line, acceptance_line[:160])
    check("sweeps.md's FINDING FORMAT admits M21-M36 finding ids",
          "M1–M36" in format_line and "M1–M29" not in format_line
          and "M1–M24|J1–J4" not in format_line
          and "M1–M20|J1–J4" not in format_line,
          format_line[:160])
    src = source_text(WS / "paper_refine_pipeline.py", encoding="utf-8")
    check("the review postcheck's required-coverage list names M21-M24",
          'wanted += ["M21", "M22", "M23", "M24"]' in src)
    # The rewrite-parity checks exist on the review -> audit -> revise path
    # (the classes a from-scratch rewrite fixes as it goes); the judge's frozen
    # coverage map deliberately stays at M1-M24 + J1-J4.
    for cid in ("M25", "M26", "M27", "M28", "M29", "M30", "M31", "M32", "M33", "M34", "M35", "M36", "J5"):
        check(f"{cid} is named in the guided-review/audit/revise prompts",
              all(cid in P[s] for s in ("review", "audit", "revise")),
              str([s for s in ("review", "audit", "revise") if cid not in P[s]]))
    check("the judge's frozen coverage map is unchanged (M1-M24 + J1-J4)",
          all(f"M{i}" in expected for i in range(1, 25))
          and "M25" not in expected and "M30" not in expected and "J5" not in expected)
    check("the review postcheck's required-coverage list names M25-M29 + J5",
          'wanted += ["M25", "M26", "M27", "M28", "M29", "J5"]' in src)
    # F080: observe the CONTRACT, not a source substring. `wanted += ["M30"]`
    # could stay in the file while a later filter/dead branch dropped the id;
    # calling the function the postcheck and the prompt share is the check.
    required_ids = nb.required_review_check_ids()
    check("the review postcheck's required-coverage list names M30",
          "M30" in required_ids, str(required_ids)[:200])
    check("the review postcheck requires the rewrite-parity and M30 artifacts",
          "M25_artwork_parity.md" in src and "ARCHITECTURE.md" in src
          and "M29_caption_schema.md" in src
          and "M30_hierarchy_reconciliation.md" in src)


def test_judge_tier_and_sweep_scope():
    """The comparison session's own directives must carry its own contract.

    Contract v3 requires a disposition for every frozen check id M1-M17,
    M18-M24, J1-J4, and the graded basis has six tiers -- but the directive's
    task-1 sentence stopped the frozen set at M1-M17 (+M18-M20) "ONLY", and its
    PRIORITY ORDER listed five tiers (no `writing`, the tier the WRITING RUBRIC
    in the same prompt scores). A judge that obeys the sentence cannot honestly
    fill the M21-M24 dispositions, and one that obeys the priority order has no
    place for the writing rows.
    """
    print()
    print("== the judge's scope sentence and priority order match its own contract ==")
    jp = prompts()["judge"]
    jl = jp.splitlines()
    start = next((i for i, l in enumerate(jl) if "FROZEN SWEEP SET" in l), None)
    # The sentence wraps across lines, and the ids may be written as a range
    # ("M18-M24"), exactly like the skill's own "M1-M17".
    frozen = " ".join(jl[start:start + 4]) if start is not None else ""
    check("the frozen-set sentence names the adopted M21-M24",
          "M18-M24" in frozen or "M21-M24" in frozen
          or all(f"M{i}" in frozen for i in range(21, 25)), frozen[:200])
    priority = next((l for l in jp.splitlines() if "correctness  >" in l), "")
    positions = [priority.find(t) for t in nb.BASIS_TIERS]
    check("the priority order lists every graded-basis tier, in order",
          all(p >= 0 for p in positions) and positions == sorted(positions),
          f"{priority.strip()[:120]} vs BASIS_TIERS={nb.BASIS_TIERS}")
    check("the prior-round sweep rule names the adopted M18-M24 too",
          all(c in nb.PRIOR_ROUND_RULE for c in ("M18", "M24")),
          nb.PRIOR_ROUND_RULE[:160])


def test_judge_blind_exception():
    print()
    print("== the one allowed asymmetry: the comparison session knows no provenance ==")
    P = prompts()
    hits = {label: re.findall(pat, P["judge"], re.I)
            for pat, label in PROVENANCE_WORDS.items()}
    hits = {k: v for k, v in hits.items() if v}
    check("the comparison session's prompt is free of provenance vocabulary",
          not hits, str(list(hits))[:200])
    check("it states the blinding rule", "BLINDING RULE" in P["judge"])
    check("every other session DOES get the provenance it needs to act",
          all(("round" in P[r].lower()) or (r == "revise") for r in ("review", "audit")))
    check("the judge's check ids are provenance-free ids only",
          all(re.fullmatch(r"M\d+|J\d+", c) for c in nb.JUDGE_COVERAGE_CHECKS))


# ---------------------------------------------------------------------------
# 2. the new defaults
# ---------------------------------------------------------------------------


def test_defaults_and_flags():
    print()
    print("== the safer policy is the default; the `--non-…` flags restore the old one ==")
    check("DEFAULT_AUDIT is on", nb.DEFAULT_AUDIT == "on")
    check("DEFAULT_PLACEHOLDER_LOOKUP is online", nb.DEFAULT_PLACEHOLDER_LOOKUP == "online")
    check("DEFAULT_STRICT_ARTIFACTS is True", nb.DEFAULT_STRICT_ARTIFACTS is True)
    check("DEFAULT_RESIDUAL_GATE is True", nb.DEFAULT_RESIDUAL_GATE is True)
    setup_help = cli("setup", "--help").stdout
    for flag in ("--no-review-finding-filtering", "--no-placeholder-lookup", "--strict-artifacts"):
        check(f"setup documents {flag}", flag in setup_help)
    check("setup no longer documents the removed --non-strict-artifacts",
          "--non-strict-artifacts" not in setup_help)
    decide_help = cli("decide", "--help").stdout
    check("decide documents --non-residual-gate", "--non-residual-gate" in decide_help)
    tmp = scratch("paper_consistency_cfg_")
    src = tmp / "src"
    src.mkdir()
    (src / "manuscript.md").write_text("Abstract\n\nwords here.\n", encoding="utf-8")
    r = cli("setup", "--source", str(src), "--root", str(tmp / "root"), "--rounds", "1",
            "--judges", "1", "--rewrites", "0", "--revises", "1")
    check("setup succeeds with defaults", r.returncode == 0, (r.stderr or r.stdout)[-200:])
    cfg = json.loads((tmp / "root" / "pipeline_config.json").read_text(encoding="utf-8"))
    check("a fresh root records the new defaults",
          cfg.get("audit") == "on" and cfg.get("placeholder_lookup") == "online"
          and cfg.get("artifact_policy") == "on",
          json.dumps({k: cfg.get(k) for k in ("audit", "placeholder_lookup",
                                              "artifact_policy")}))
    ctx = type("C", (), {"cfg": cfg})()
    check("audit_enabled/strict_dispositions read those defaults",
          nb.audit_enabled(ctx) is True and nb.strict_dispositions(ctx) is True)
    # The `--no-…` flags must actually switch the policy off.
    r2 = cli("setup", "--source", str(src), "--root", str(tmp / "root2"), "--rounds", "1",
             "--judges", "1", "--rewrites", "0", "--revises", "1",
             "--no-review-finding-filtering", "--no-placeholder-lookup", "--strict-artifacts", "off")
    cfg2 = json.loads((tmp / "root2" / "pipeline_config.json").read_text(encoding="utf-8"))
    ctx2 = type("C", (), {"cfg": cfg2})()
    check("the --no-... flags restore the advisory, two-step plan",
          cfg2.get("audit") == "off" and cfg2.get("placeholder_lookup") == "off"
          and cfg2.get("artifact_policy") == "off"
          and nb.audit_enabled(ctx2) is False and nb.strict_dispositions(ctx2) is False,
          json.dumps({k: cfg2.get(k) for k in ("audit", "placeholder_lookup",
                                               "artifact_policy")}))
    check("the resolve-aware flags parse in one invocation",
          r2.returncode == 0, (r2.stderr or r2.stdout)[-200:])


def test_residual_gating_split():
    print()
    print("== the gate carries what the pipeline can decide; advisory stays advisory ==")
    state = {"runs": {
        "r1_a2_revise": {"id": "r1_a2_revise", "kind": "revise", "status": "done",
                         "residual": {"answerable_placeholders": 1,
                                      "unsourced_numbers_in_abstract_legends": 2}},
        "r1_guided_review": {"id": "r1_guided_review", "kind": "guided_review", "status": "done",
                      "artifact_quality": {"artifacts/M20_formatting.md": ["boilerplate"]}},
        "r1_i1": {"id": "r1_i1", "kind": "integrate", "status": "done",
                  "diff_ledger": {"rows": 3, "undoes": ["wstruct1: undoes F-002"],
                                  "missing_artifact": ["wsent1"]}},
    }}
    ctx = type("C", (), {"state": state})()
    res = nb.collect_residuals(ctx)
    gating = " | ".join(res["gating"])
    advisory = " | ".join(res["advisory"])
    check("an answered marker in a delivered package is GATING",
          "searchable hand-off marker" in gating)
    check("a boilerplate decision artifact is GATING", "decision artifact" in gating)
    check("an integration row that would undo a resolved finding is GATING",
          "UNDO a resolved finding" in gating)
    check("an unsourced abstract/legend number is ADVISORY only",
          "not proved by any shipped data table" in advisory
          and "not proved by any shipped data table" not in gating)


def test_detection_repair_separation():
    print()
    print("== detection and repair are separate; consumers re-verify before editing ==")
    roles = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    for phrase in ("Rule 1A", "Rule 1B", "finding-generating", "finding-consuming",
                   "caller-supplied candidate source", "independently re-verifies"):
        check(f"the session role policy carries {phrase!r}", phrase in roles)
    P = prompts()
    probe = nb.cold_start_review_prompt(Path("/tmp/x"), "r1_cold_start_review", 1)
    repair = nb.revision_repair_prompt(Path("/tmp/x"), "r1_repair", 1, 1)
    check("the integrator consumes a caller-supplied candidate source and re-verifies it",
          "RE-VERIFY EVERY INPUT ITEM BEFORE PORTING" in P["integrate"]
          and "caller-supplied candidate source" in P["integrate"]
          and "revalidated (confirmed / rejected)" in P["integrate"]
          and "do not generate a new finding" in P["integrate"]
          and "third reading" in P["integrate"])
    check("the reviser independently re-validates every finding",
          "BEFORE YOU APPLY EACH FINDING" in P["revise"]
          and "revalidated: confirmed" in P["revise"]
          and "revalidated: rejected" in P["revise"])
    check("the bounded repair independently re-validates every planned row",
          "RE-VALIDATE EVERY PLANNED REPAIR" in repair
          and "Apply only `confirmed` rows" in repair)
    check("the review and probe remain identification-only",
          "identification only" in P["review"] and "identification only" in probe)
    check("the audit writes dispositions and no new finding",
          "THIS AUDIT ADDS NO FINDINGS" in P["audit"]
          and "UNRESOLVED.md" in P["audit"])
    rev_audit = nb.revision_audit_prompt(Path("/tmp/x"), "r1_revision_audit", 1)
    check("the revision audit writes only its repair plan, never a package",
          "Write only under `revision_audit/`" in rev_audit
          and "REPAIR_PLAN.json" in rev_audit
          and "Never touch `base/`, `revised/`" in rev_audit)
    check("the judge reads a read-only target and does not apply findings",
          "READ-ONLY" in P["judge"] and "revalidated: confirmed" not in P["judge"])
    check("the rewrite does not apply a finding list",
          "revalidated: confirmed" not in P["rewrite"])
    check("the in-role language pass gates factual-error repairs too",
          all("FACTUAL-ERROR REPAIR IS ALSO GATED" in P[r]
              for r in ("rewrite", "revise", "integrate"))
          and "NOT edited in this pass" in P["revise"])
    flat_revise = " ".join(P["revise"].split())
    check("the language pass gates its substantive L2/L3/L5/L6 steps",
          all("SUBSTANTIVE STEPS: L2, L3, L5 and L6 are gated" in " ".join(P[r].split())
              for r in ("rewrite", "revise", "integrate"))
          and "DO NOT EDIT it in this pass" in flat_revise)


def test_authority_classes():
    print()
    print("== the three session authority classes are explicit and disposition is not a writer ==")
    guide = (WS / "AGENTS.md").read_text(encoding="utf-8")
    roles = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    stages = (WS / "docs/agent-stages.html").read_text(encoding="utf-8")
    flat_roles = " ".join(roles.split())
    for phrase in ("LLM-WRITE", "READ-ONLY", "DISPOSITION", "three session authority classes",
                   "class is not a second role"):
        check(f"the role policy defines {phrase!r}", phrase in flat_roles)
    check("AGENTS.md names all three authority classes",
          "three authority classes" in guide
          and "`LLM-WRITE`" in guide and "`READ-ONLY`" in guide
          and "`DISPOSITION`" in guide)
    check("Rule 1A assigns the writer class to finding-consuming writers",
          "A finding-consuming writer is a write session acting on findings." in roles)
    check("the old binary disposition wording is gone",
          "disposition-only session is read-only" not in roles
          and "finding-consuming session is a write session" not in roles)
    check("Rule 1D applies only to LLM-WRITE",
          "It applies only to `LLM-WRITE`" in flat_roles
          and "a `DISPOSITION` session is target-read-only" in flat_roles)
    check("REVIEW FINDING FILTERING and CONCERN AUDIT are DISPOSITION",
          "REVIEW FINDING FILTERING" in roles and "**DISPOSITION.**" in roles
          and "CONCERN AUDIT is **DISPOSITION**" in roles)
    check("the stage map shows both disposition stages",
          'Review-finding filtering</strong></td><td><span class="pill disp">DISPOSITION' in stages
          and 'Concern audit</strong></td><td><span class="pill disp">DISPOSITION' in stages)
    check("the stage map uses LLM-WRITE as the writer class label",
          'pill write">LLM-WRITE' in stages and "WRITE-ONLY" not in stages)


def main() -> int:
    try:
        test_shared_blocks_everywhere()
        test_role_applicable_blocks()
        test_cosmetic_rule_is_one_rule()
        test_check_id_coverage()
        test_judge_tier_and_sweep_scope()
        test_judge_blind_exception()
        test_defaults_and_flags()
        test_residual_gating_split()
        test_detection_repair_separation()
        test_authority_classes()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAILED {len(FAILS)} check(s):")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("all cross-agent consistency checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
