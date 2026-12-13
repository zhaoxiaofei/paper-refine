#!/usr/bin/env python3
"""Regression checks for the 2026-11-29 deletion-audit vocabulary fix.

A run rejected correct `DELETED_PARAGRAPHS.md` rows because the postcheck knew
only `survives`/`duplicate` and numbered `Table`/`Figure`/`paragraph`
locations. The seed and the revision-audit prompt describe the disposition as
prose -- a duplicate/artifact/obsolete paragraph, or one whose every fact
survives at a NAMED location -- and the sessions write the normal retention
verbs (`keeps`, `retains`, `reprints`, `records`, ...) and `P<n>` pointers.
Each attempt then failed on the next first row as a fresh defect.

Run:  python3 .paper_test/test_fix_bugs_20261129_wave2.py
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pp_wave1129b", ROOT / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["pp_wave1129b"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


# ---------------------------------------------------------------------------
# The two dispositions the run reported, verbatim.
# ---------------------------------------------------------------------------
REPORTED = (
    "OK — obsolete venue line: the revised cover letter's addressee is now "
    "'Nature Biotechnology' (P5), so no fact is lost by dropping 'Frontiers in "
    "Immunology'.",
    "OK — cover letter paragraph 10 retains six studies, 30 datasets, 16 antigen "
    "groups, six class-I allotypes, 12 methods, mean ROC-AUC 0.75–0.80 and "
    "p < 0.025; the false no-antigen-in-common clause is corrected to three "
    "parental antigens with two sharing SIINFEKL (F-002)",
)


def test_reported_dispositions():
    print("\n== W2-1: the reported false rejections are valid dispositions ==")
    for text in REPORTED:
        check(f"accepted: {text[:70]!r}", pp._deletion_disposition_ok(text))


def test_seeded_vocabulary():
    print("\n== W2-2: the seed's prose vocabulary and location forms ==")
    good = (
        # retention/presence synonyms the sessions use
        "OK — revised Methods P32 reprints the 17-residue WT1 118–134 window",
        "OK — Methods P34 records Tangri, He and Drost (31, 19, 33)",
        "OK — Methods P62 matches the 14,134,717 pooled peptides",
        "OK — Methods P69 names neoheterocliticAggregate.py",
        "OK — Methods P74 carries the six studies",
        "OK — Results P83 reproduces the 14 anchor datasets",
        "OK — Results P87 preserves the four Drost datasets",
        "OK — Discussion P97 sets out the educated-versus-naive reading",
        "OK — Results P101 supplies the parent-normalization argument",
        "OK — Limitations P131 repeats D17-D19",
        "OK — Limitations P133 lists the antigen-to-antigen variability",
        "OK — Author Contributions P171 retains every role and every author",
        "OK — revised SI Figure S3 legend (P6) keeps the twelve methods",
        "OK — revised Table S3 caption P12 now reads Mean (SD) of each metric",
        "OK — the DOI 10.1093/bib/bbab458 is unchanged in the Table 1 UVC row",
        # named locations in the package / front matter
        "OK — survives verbatim in revised front matter",
        "OK — the venue line is obsolete in the revised cover letter",
        "OK — the paragraph is an obsolete template artifact with no facts",
        # a negated basis does not hide a different, un-negated basis
        "OK — the paragraph is not obsolete, but an artifact",
        "OK — not superseded; it is an artifact",
        # a positive clause can override a denial about the same content
        "OK — no values were moved, but Methods reports them",
        # documented bases and the exact seed shapes
        "OK — duplicate; no fact lost",
        "OK — merged into Results paragraph 3; all values survive",
        "manual-required",
        "fact removed — RP-12",
    )
    for text in good:
        check(f"accepted: {text[:70]!r}", pp._deletion_disposition_ok(text))


def test_false_bases_still_refused():
    print("\n== W2-3: bare bases and denials are still refused ==")
    bad = (
        "OK — x",
        "OK — survives",
        "OK — line 3",
        "OK — obsolete",
        "OK — artifact",
        "OK — this reason has four words",
        "OK — x methods",
        "OK — no results",
        "OK — no fact is lost",
        # a negated presence/retention verb is not a retention claim
        "OK — no values are listed in Methods",
        "OK — nothing was reported in Results",
        "OK — nothing was recorded in Methods",
        "OK — none of the values were kept in Results",
        "OK — the values were not retained in Results",
        "OK — the caption no longer reads Mean (SD) in P12",
        "OK — no report of the values in Methods",
        "OK — no reports of the values in Methods",
        "OK — no restatement of the values in Methods",
        "OK — the value does not stay in Methods",
        "OK — no survival of the values in Methods",
        # lowercase `p` starts a statistical `p 0.05`, not a paragraph pointer
        "OK — p 0.05 is unchanged",
        "OK — no fact is lost with reference to the revision",
        "OK — not moved to Methods",
        "OK — failed to merge into Results",
    )
    for text in bad:
        check(f"refused: {text[:70]!r}", not pp._deletion_disposition_ok(text))


def test_full_deletion_table():
    print("\n== W2-4: the full table check accepts the reported rows ==")
    sb = scratch("w2_del_table_") / "sb"
    (sb / "revision_review").mkdir(parents=True)
    header = ("| # | document | line | paragraph | disposition |\n"
              "|---|---|---|---|---|\n")
    paragraphs = ["Frontiers in Immunology",
                  "From six studies we curated 30 datasets spanning 16 antigen groups."]
    occurrences = [
        {"document": "neohetero-16-1-coverLetter.docx", "line": 6,
         "paragraph": paragraphs[0]},
        {"document": "neohetero-16-1-coverLetter.docx", "line": 10,
         "paragraph": paragraphs[1]},
    ]
    rows = "".join(
        f"| {pp._deletion_audit_ref(i, occ)} | {occ['document']} | {occ['line']} | "
        f"{occ['paragraph']} | {disp} |\n"
        for i, (occ, disp) in enumerate(zip(occurrences, REPORTED)))
    (sb / "revision_review" / "DELETED_PARAGRAPHS.md").write_text(
        header + rows, encoding="utf-8")
    probs = pp.deletion_audit_problems(
        sb, expected_rows=2, expected_paragraphs=paragraphs,
        expected_occurrences=occurrences)
    check("no vocabulary problem for the reported dispositions",
          not probs, probs)


def main() -> int:
    test_reported_dispositions()
    test_seeded_vocabulary()
    test_false_bases_still_refused()
    test_full_deletion_table()
    for d in TMPDIRS:
        try:
            import shutil
            shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    if FAILS:
        print(f"\n{len(FAILS)} FAILED")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
