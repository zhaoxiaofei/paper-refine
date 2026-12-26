#!/usr/bin/env python3
"""Fix-bugs wave regressions for run 20261215-201231-2524455.

Pins the two verified findings re-validated in 03_fix_bugs:
  F01  a sentence split that moves numeric values into the sibling sentence
       must not report those values as lost (a true deletion still does).
  F12  a multi-donor `donor` cell in DIFF_LEDGER.md names each donor; whole-cell
       membership falsely reported comma-separated donors absent (while `wstruct1`
       must still not match `wsent5`).

Run:  python3 .paper_test/test_fix_bugs_20261216_verified_findings.py
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb1216_verified_pp", WS / "paper_refine_pipeline.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1216_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def pkg(root: Path, name: str, text: str) -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "main.md").write_text(text, encoding="utf-8")
    return d


def test_f01_sentence_split_preserves_numbers() -> None:
    print("\n== F01: a sentence split that keeps the values is not a fact loss ==")
    root = scratch()
    base = pkg(root, "base",
               "The treatment group received 12 mg of drug A; the control group "
               "received 18 mg of drug B.\n")
    split = pkg(root, "split",
                "The treatment group received 12 mg of drug A. The control group "
                "received 18 mg of drug B.\n")
    got = pp.fact_preservation_problems(base, split, "revise")
    check("semicolon-to-period split with both values surviving passes", got == [],
          str(got))

    dropped = pkg(root, "dropped",
                  "The treatment group received 12 mg of drug A.\n")
    got = pp.fact_preservation_problems(base, dropped, "revise")
    check("a genuinely deleted value is still reported as lost",
          any("lost 18" in p for p in got), str(got))

    # A number restated in an UNRELATED sentence at the same paragraph must not
    # exempt the loss (the sentence-local number rule stays intact).
    base2 = pkg(root, "base2",
                "The treatment group received 12 mg of drug A; the control group "
                "received 18 mg of drug B. Samples were stored at 4 C.\n")
    unrelated = pkg(root, "unrelated",
                    "The treatment group received 12 mg of drug A. We stored 18 "
                    "samples at 4 C.\n")
    got = pp.fact_preservation_problems(base2, unrelated, "revise")
    check("an unrelated restatement does not exempt the lost value",
          any("lost 18" in p for p in got), str(got))


def test_f12_multi_donor_cells() -> None:
    print("\n== F12: multi-donor cells name each donor ==")
    root = scratch()
    out = root / "integrated"
    out.mkdir()
    (out / "DIFF_LEDGER.md").write_text(
        "| donor | artifact | size | verdict | finding effect | revalidated |\n"
        "|---|---|---|---|---|---|\n"
        "| a1, wsent1 | work/diffs/a.md | small | keep-self | preserves F-001 | confirmed |\n"
        "| wstruct2 (rejected claim) | work/diffs/b.md | small | keep-self | none | rejected |\n"
        "| a2; a2r | work/diffs/c.md | small | keep-self | none | confirmed |\n",
        encoding="utf-8")
    rep = pp.integration_ledger_report(out, ["a1", "wsent1", "wstruct2", "a2", "a2r"], False)
    check("comma/semicolon/annotated donor cells satisfy the presence gate",
          rep["donors_absent"] == [], str(rep["donors_absent"]))

    exact = root / "exact"
    exact.mkdir()
    (exact / "DIFF_LEDGER.md").write_text(
        "| donor | artifact | size | verdict | finding effect | revalidated |\n"
        "|---|---|---|---|---|---|\n"
        "| wsent5 | work/diffs/a.md | small | keep-self | preserves F-001 | confirmed |\n",
        encoding="utf-8")
    rep2 = pp.integration_ledger_report(exact, ["wstruct1", "wsent5"], False)
    check("a missing wstruct1 is still reported next to wsent5",
          rep2["donors_absent"] == ["wstruct1"], str(rep2["donors_absent"]))


def main() -> int:
    for t in (test_f01_sentence_split_preserves_numbers,
              test_f12_multi_donor_cells):
        try:
            t()
        except Exception as exc:                                    # noqa: BLE001
            check(f"{t.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
