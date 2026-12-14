#!/usr/bin/env python3
"""2026-12-14 revision wave 2: the DECLARED document-role map.

Run:  python3 .paper_test/test_fix_bugs_20261214_wave2.py

The 2026-12-13 sci-reports run classified its MAIN MANUSCRIPT as the journal's
decision letter because the file is `Pronunciation_Feedback_Research_Article.docx`
and the heuristic is a word match on `feedback`/`referee`/`reviewer`. The file
was then dropped from every written-surface scan (length, captions, formatting,
numbers, placeholders) and from the template document set, while the log said
`coverage 1007/1007` -- 2 of 3 documents measured, the manuscript among the
missing.

A role the run DECLARES now outranks the name heuristics. Declaring it is the
whole fix; no word list can be trusted to tell an author's "Feedback" paper from
an editor's letter, and a word list tuned on this package would be memorising
the answer.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_rev1214w2", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_rev1214w2"] = nb
spec.loader.exec_module(nb)

FAILS = []
MAIN = "upload/submission-data/Pronunciation_Feedback_Research_Article-0xbc2bce07f9ab.docx"


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def _install(items):
    nb.configure_document_roles(None)
    return nb.configure_document_roles(items)


def test_undeclared_behaviour_is_unchanged():
    print("\n== the heuristic still runs when nothing is declared ==")
    nb.configure_document_roles(None)
    check("the Feedback-named manuscript is still misclassified without a map",
          nb.is_non_manuscript_rel(MAIN) is True)
    check("a normal manuscript name is prose", nb.is_non_manuscript_rel(
        "upload/submission-data/Paper-0x1.docx") is False)
    check("the answer document is still excluded", nb.is_non_manuscript_rel(
        "reviewer_feedback.docx") is True)
    check("the cover letter is still prose", nb.is_non_manuscript_rel(
        "cover_letter.docx") is False)


def test_declared_role_outranks_the_name():
    print("\n== a declared role outranks the name heuristic ==")
    rep = _install([{"path": MAIN, "role": "main_manuscript"}])
    check("the map installs", rep["installed"] and not rep["problems"], rep)
    check("the declared manuscript is prose", nb.is_non_manuscript_rel(MAIN) is False)
    check("the declaration holds after a later token generation",
          nb.is_non_manuscript_rel(
              "upload/submission-data/Pronunciation_Feedback_Research_Article-0x9999aa88bb77.docx")
          is False)
    check("an undeclared document still uses the heuristic",
          nb.is_non_manuscript_rel("reviewer_feedback.docx") is True)


def test_area_rules_outrank_the_declaration():
    print("\n== an evidence area stays evidence whatever the config says ==")
    _install([{"path": "raw-data/PRF-R04_Supporting_Files.zip", "role": "main_manuscript"}])
    check("raw-data/ is still not manuscript prose",
          nb.is_non_manuscript_rel("raw-data/PRF-R04_Supporting_Files.zip") is True)
    check("human-review-feedback/ is still not manuscript prose",
          nb.is_non_manuscript_rel(
              "human-review-feedback/original_submission/main.docx") is True)
    _install([{"path": "human-review-feedback/original_submission/main.docx",
               "role": "main_manuscript"}])
    check("a declared evidence path is refused by the area rule",
          nb.is_non_manuscript_rel(
              "human-review-feedback/original_submission/main.docx") is True)


def test_non_prose_roles_are_excluded():
    print("\n== a declared non-prose attachment is excluded from the prose scans ==")
    _install([{"path": "upload/submission-data/Response_to_Reviewers-0x1.docx",
               "role": "response_to_reviewers"}])
    check("the declared reply is not manuscript prose",
          nb.is_non_manuscript_rel("upload/submission-data/Response_to_Reviewers-0x2.docx")
          is True)


def test_validation_refuses_a_broken_map():
    print("\n== a broken map installs NOTHING (it never half-applies) ==")
    nb.configure_document_roles(None)
    rep = nb.configure_document_roles([{"path": MAIN, "role": "manuscript"}])
    check("an unknown role is refused", not rep["installed"] and rep["problems"], rep)
    check("nothing was installed, so the heuristic still runs",
          nb.is_non_manuscript_rel(MAIN) is True)
    check("the accepted vocabulary is named in the problem",
          any("main_manuscript" in p for p in rep["problems"]), rep["problems"])

    rep = nb.configure_document_roles([{"path": "", "role": "main_manuscript"}])
    check("a missing path is refused", not rep["installed"] and rep["problems"], rep)

    rep = nb.configure_document_roles([{"path": "/etc/passwd", "role": "main_manuscript"}])
    check("an absolute path is refused", not rep["installed"] and rep["problems"], rep)
    rep = nb.configure_document_roles([{"path": "../outside/main.docx",
                                        "role": "main_manuscript"}])
    check("a traversing path is refused", not rep["installed"] and rep["problems"], rep)
    rep = nb.configure_document_roles([{"path": "PRF-R04_Supporting_Files.zip",
                                        "role": "archive", "submission": False}])
    check("an archive can be declared without pretending to be a document",
          rep["installed"] and not rep["problems"], rep)

    rep = nb.configure_document_roles([
        {"path": MAIN, "role": "main_manuscript"},
        {"path": MAIN, "role": "supplementary_information"}])
    check("two roles for one document are refused",
          not rep["installed"] and rep["problems"], rep)

    rep = nb.configure_document_roles([
        {"path": "upload/a/main.docx", "role": "main_manuscript"},
        {"path": "upload/b/main.docx", "role": "main_manuscript"}])
    check("two paths that fold to one document key are refused",
          not rep["installed"] and rep["problems"], rep)

    rep = nb.configure_document_roles("nonsense")
    check("a non-list value is refused", not rep["installed"] and rep["problems"], rep)


def test_canonical_object_is_accepted():
    print("\n== the canonical config object is accepted ==")
    rep = _install({"manifest_version": 1, "source": "operator",
                    "items": [{"path": MAIN, "role": "main_manuscript",
                               "submission": True}]})
    check("an object with items installs", rep["installed"] and rep["count"] == 1, rep)
    check("the manifest_version wrapper is not treated as an item",
          nb.is_non_manuscript_rel(MAIN) is False)


def test_gate_refuses_run_and_allows_read_only():
    print("\n== the gate stops run/decide on a broken map ==")
    nb.configure_document_roles(None)
    rep = nb.configure_document_roles([{"path": MAIN, "role": "bogus"}])

    class Ctx:
        document_roles = rep
    try:
        nb.refuse_broken_document_roles(Ctx(), "run")
        raised = False
    except SystemExit:
        raised = True
    check("run dies on a broken map", raised)
    check("the problems are reported", nb.document_role_problems(Ctx()))

    class Good:
        document_roles = {"installed": True, "count": 1, "problems": []}
    nb.refuse_broken_document_roles(Good(), "run")
    check("a valid map passes the gate", True)


def test_vocabulary_is_closed_and_documented():
    print("\n== the role vocabulary is closed ==")
    vocab = nb.document_role_vocabulary()
    check("the main roles are present",
          {"main_manuscript", "cover_letter", "supplementary_information"} <= set(vocab),
          vocab)
    check("prose and non-prose roles are both modelled",
          nb.DOCUMENT_ROLE_PROSE["main_manuscript"] is True
          and nb.DOCUMENT_ROLE_PROSE["figure"] is False)


def test_cli_env_and_carried_precedence():
    print("\n== the role map follows CLI -> ENV -> carried config ==")
    import os

    class A:
        document = None
    carried = {"documents": {"items": [{"path": "b/main.docx", "role": "main_manuscript"}]}}
    check("nothing anywhere -> empty", nb.resolve_document_items(A(), {}) == ([], ""))

    check("the carried config is used when nothing higher sets a value",
          nb.resolve_document_items(A(), carried)[1] == "corpus-config")

    os.environ["PAPER_DOCUMENTS"] = '[{"path": "a/main.docx", "role": "main_manuscript"}]'
    try:
        items, source = nb.resolve_document_items(A(), carried)
        check("the environment outranks the carried config", source == "env", source)
        check("the environment value is parsed", items[0]["path"] == "a/main.docx", items)
    finally:
        del os.environ["PAPER_DOCUMENTS"]

    class B:
        document = ["main_manuscript=c/main.docx"]
    items, source = nb.resolve_document_items(B(), carried)
    check("the command line outranks everything", source == "operator" and
          items[0]["path"] == "c/main.docx", (items, source))

    class C:
        document = ["nonsense"]
    try:
        nb.resolve_document_items(C(), carried)
        raised = False
    except SystemExit:
        raised = True
    check("a malformed --document dies instead of being ignored", raised)


def test_declared_paths_are_token_free():
    print("\n== the config records token-free names ==")
    folded = nb.document_path_without_token(
        "upload/submission-data/Main-0xabc123456789.docx")
    check("the token is removed from the file name",
          folded == "upload/submission-data/Main.docx", folded)
    check("a plain path is unchanged",
          nb.document_path_without_token("upload/cover.docx") == "upload/cover.docx")

    rep = _install([{"path": "upload/submission-data/Main-0xabc123456789.docx",
                     "role": "main_manuscript"}])
    check("a token-carrying declaration installs", rep["installed"], rep)
    check("it still matches a LATER token generation",
          nb.is_non_manuscript_rel(
              "upload/submission-data/Main-0xdef987654321.docx") is False)


def test_candidates_list_the_package_documents():
    print("\n== the role session sees the package's documents ==")
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="paper-docrat-"))
    try:
        (root / "upload").mkdir()
        (root / "upload" / "main.docx").write_bytes(b"x" * 10)
        (root / "upload" / "cover.docx").write_bytes(b"x" * 5)
        (root / "notes.txt").write_text("hi")
        (root / "CHANGELOG.md").write_text("bookkeeping")
        (root / ".hidden").mkdir()
        (root / ".hidden" / "x.docx").write_bytes(b"x")
        (root / "figure.png").write_bytes(b"x")
        got = [rel for rel, _size in nb.document_candidates(root)]
        check("document files are listed", "upload/main.docx" in got, got)
        check("bookkeeping is not", "CHANGELOG.md" not in got, got)
        check("hidden directories are not", not any(r.startswith(".hidden") for r in got), got)
        check("a non-document suffix is not", "figure.png" not in got, got)
        check("the size is reported", dict(nb.document_candidates(root))["upload/main.docx"] == 10)
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)


def main():
    try:
        test_undeclared_behaviour_is_unchanged()
        test_declared_role_outranks_the_name()
        test_area_rules_outrank_the_declaration()
        test_non_prose_roles_are_excluded()
        test_validation_refuses_a_broken_map()
        test_canonical_object_is_accepted()
        test_gate_refuses_run_and_allows_read_only()
        test_vocabulary_is_closed_and_documented()
        test_cli_env_and_carried_precedence()
        test_declared_paths_are_token_free()
        test_candidates_list_the_package_documents()
    finally:
        nb.configure_document_roles(None)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
