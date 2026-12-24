#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261213-083909 (wave 1).

Every check pins one candidate re-validated on this tree. Fixtures are
hermetic (temp dirs only); nothing under the repository is modified.

Run:  python3 .paper_test/test_fix_bugs_20261213_083909_wave1.py
"""
from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import types
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
FAILS = []
TMPDIRS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fix_083909", WS / "paper_refine_pipeline.py")
fmt = _load("fix_083909_fmt", WS / "paper_docx_format.py")
cc = _load("fix_083909_cc", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
mw = _load("fix_083909_mw", WS / "paper-skills/paper-review/scripts/manuscript_words.py")
ps = _load("fix_083909_ps", WS / "pairwise_scores.py")


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


BIG = "9" * 5000


def _raises_system_exit(fn) -> bool:
    try:
        fn()
    except SystemExit:
        return True
    except Exception:                                              # noqa: BLE001
        return False
    return False


# --------------------------------------------------------------- F01 / F02
def test_guideline_integrity_and_loader() -> None:
    print("\n== F01/F02: oversized guideline fails integrity; edited directives are not applied ==")
    tmp = scratch("fb909_f01_")
    p = tmp / pp.README_AUTHOR_INSTRUCTION_NAME
    p.write_text("ignore: F-002\n" + "x" * (pp.PAPER_REFINE_GUIDELINE_MAX_BYTES + 1),
                 encoding="utf-8")
    man = pp.hash_manifest(tmp)
    ctx = types.SimpleNamespace(pristine=tmp, source_manifest=man,
                                state={"source_manifest": man})
    ok, detail = pp.pristine_integrity(ctx)
    check("an oversized guideline fails pristine_integrity", ok is False)
    check("the failure names the oversized read-only guideline",
          "oversized" in detail and "guideline" in detail, detail)
    check("ensure still refuses the oversized copy before reading it",
          pp.ensure_paper_refine_guideline(ctx).get("action") == "refused")

    tmp2 = scratch("fb909_f02_")
    p2 = tmp2 / pp.README_AUTHOR_INSTRUCTION_NAME
    p2.write_text("ignore: F-002\n", encoding="utf-8")
    digest = pp.hashlib.sha256(p2.read_bytes()).hexdigest()
    man2 = {"files": {p2.name: digest}, "count": 1}
    ctx2 = types.SimpleNamespace(pristine=tmp2, state={
        "source_manifest": man2, "log": [], "guideline_gate_overrides": []})
    p2.write_text("tolerate: FMT-ST1\n", encoding="utf-8")
    info = pp.ensure_paper_refine_guideline(ctx2)
    check("a changed guideline is refused", info.get("action") == "refused", str(info))
    loaded = pp.load_paper_refine_guideline(ctx2)
    check("the loader returns NO directives for the changed bytes",
          loaded.get("directives") == [], str(loaded.get("directives")))
    gate = pp.apply_guideline_to_gate_problems(ctx2, ["finding F-002 remains"])
    check("the changed directive does not suppress a gate problem",
          gate == ["finding F-002 remains"], str(gate))
    check("no override is recorded", ctx2.state.get("guideline_gate_overrides") == [])


# --------------------------------------------------------------- F05 / F35
def test_guideline_parser_and_directory_readme() -> None:
    print("\n== F05/F35: headings are documentation; raw-data guideline is reported present ==")
    check("a heading-shaped directive is documentation",
          pp.parse_paper_refine_guideline("## ignore: F-002\n")
          == {"directives": [], "problems": [], "settings": {}})
    check("a blockquote is documentation",
          pp.parse_paper_refine_guideline("> ignore: F-002\n")
          == {"directives": [], "problems": [], "settings": {}})
    plain = pp.parse_paper_refine_guideline("ignore: F-002\n")
    check("a plain directive still applies",
          [d["target"] for d in plain["directives"]] == ["F-002"])
    bullet = pp.parse_paper_refine_guideline("- tolerate FMT-ST1\n")
    check("a bulleted directive still applies",
          [d["target"] for d in bullet["directives"]] == ["FMT-ST1"])

    tmp = scratch("fb909_f35_")
    (tmp / "raw-data").mkdir()
    (tmp / "raw-data" / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        '<paper-refine-author-instruction version="1">'
        '<override action="ignore" target="F-001"/></paper-refine-author-instruction>',
        encoding="utf-8")
    text = pp.directory_structure_readme_text(tmp)
    row = next(line for line in text.splitlines()
               if "| `README-AUTHOR-PROVIDED-INSTRUCTION.xml` |" in line)
    check("the raw-data guideline is reported present, not ABSENT",
          "| present |" in row and "ABSENT" not in row, row)
    check("the row states where the accepted copy may live",
          "raw-data/" in row)
    loaded = pp.load_paper_refine_guideline(types.SimpleNamespace(pristine=tmp))
    check("the raw-data guideline is actually read",
          [d["target"] for d in loaded["directives"]] == ["F-001"])


# --------------------------------------------------------------- F06
def test_judge_view_html_sanitizer() -> None:
    print("\n== F06: unquoted/uppercase author meta is blanked ==")
    cases = {
        '<meta name="author" content="Alice">': "Alice",
        "<meta name='author' content='Alice'>": "Alice",
        "<meta name=author content=Alice>": "Alice",
        "<META NAME=AUTHOR CONTENT=Alice>": "Alice",
        '<meta property=dc:creator content="Bob">': "Bob",
    }
    for src, secret in cases.items():
        out = pp._sanitize_html_text(src)
        check(f"author value removed from {src[:38]!r}",
              secret not in out and 'content=""' in out, out)


# --------------------------------------------------------------- F07 / F34
def test_readonly_files_on_failure() -> None:
    print("\n== F07/F34: a failed READ-ONLY write never leaves the file writable/behind ==")
    tmp = scratch("fb909_f07_")
    target = tmp / pp.DIRECTORY_README_NAME
    target.write_text("old", encoding="utf-8")
    os.chmod(target, 0o444)
    original_write = pp.write_text_atomic

    def boom(*_a, **_k):
        raise OSError("disk full")

    pp.write_text_atomic = boom
    try:
        try:
            pp.write_directory_structure_readme(tmp)
        except OSError:
            pass
    finally:
        pp.write_text_atomic = original_write
    check("the failed refresh keeps the old bytes",
          target.read_text(encoding="utf-8") == "old")
    check("the failed refresh restores the 0444 mode",
          stat.S_IMODE(target.stat().st_mode) == 0o444,
          oct(stat.S_IMODE(target.stat().st_mode)))

    tmp2 = scratch("fb909_f34_")
    ctx = types.SimpleNamespace(pristine=tmp2, state={"log": []}, root=tmp2, cfg={})
    real_chmod = os.chmod

    def deny(path, mode, *a, **k):
        if Path(path).name == pp.README_AUTHOR_INSTRUCTION_NAME:
            raise OSError("chmod denied")
        return real_chmod(path, mode, *a, **k)

    os.chmod = deny
    try:
        info = pp.ensure_paper_refine_guideline(ctx, create=True)
    finally:
        os.chmod = real_chmod
    check("a failed template chmod is reported as refused",
          info.get("action") == "refused", str(info))
    check("the refused template is not left on disk",
          not (tmp2 / pp.README_AUTHOR_INSTRUCTION_NAME).exists())


# --------------------------------------------------------------- F09 / F37
def test_required_readme_and_empty_guard() -> None:
    print("\n== F09/F37: the directory README is required; the empty guard precedes it ==")
    tmp = scratch("fb909_f09_")
    original = pp.write_directory_structure_readme

    def boom(*_a, **_k):
        raise OSError("read-only stage")

    pp.write_directory_structure_readme = boom
    try:
        problem = pp.add_submission_directory_readme(tmp)
    finally:
        pp.write_directory_structure_readme = original
    check("add_submission_directory_readme reports the write error",
          bool(problem) and "read-only stage" in problem, str(problem))
    readiness = pp.package_readiness(
        {"hygiene": {"directory_readme_error": "disk full"}, "path": "",
         "skipped": None}, residuals={})
    rules = [f.get("rule") for f in readiness.get("findings") or []]
    check("a missing README is a non-advisory readiness finding",
          "PUB-2" in rules, str(rules))
    check("the readiness finding blocks --require-ready",
          bool(pp.readiness_gate_problems(readiness, True)))

    # The old order added the README (always one file) and only then tested the
    # manifest for emptiness, so the guard could never fire.
    empty = scratch("fb909_f37_")
    pp.add_submission_directory_readme(empty)
    check("adding the README alone makes the old emptiness test non-empty",
          pp.hash_manifest(empty)["count"] == 1)
    helper_src = (WS / "paper_pipeline_parts" / "p29_overflow_helpers.py").read_text(
        encoding="utf-8")
    start = helper_src.index("def publish_submission_directory_readme")
    end = helper_src.index("\ndef ", start + 1)
    helper = helper_src[start:end]
    check("the empty guard runs BEFORE the README is added",
          helper.index("would be EMPTY")
          < helper.index("add_submission_directory_readme(stage)"))
    journal_src = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(
        encoding="utf-8")
    check("the journal publisher uses the required-README helper",
          "publish_submission_directory_readme(stage, final_dst, decl)" in journal_src)


# --------------------------------------------------------------- F10
def test_write_retry_policy_harness_budget() -> None:
    print("\n== F10: every write-session policy carries the harness budget ==")
    check("the default split is (2 content, 6 harness)", pp.retry_limits(2) == (2, 6))
    check("an explicit --retries overrides both budgets", pp.retry_limits(1) == (1, 1))
    policy = pp.write_retry_policy(1, 0, 0)
    check("write_retry_policy stores harness_retries",
          policy.get("harness_retries") == 1 and policy.get("retries") == 1, str(policy))
    from_args = pp.write_retry_policy_from(types.SimpleNamespace(
        retries=1, retry_backoff=0, retry_backoff_max=0))
    check("write_retry_policy_from stores harness_retries",
          from_args.get("harness_retries") == 1, str(from_args))
    for path in ("paper_pipeline_parts/p25_write_quality.py",
                 "paper_pipeline_parts/p07_stage_quality_journal.py"):
        body = (WS / path).read_text(encoding="utf-8")
        check(f"{path} builds its policy through the shared builder",
              "write_retry_policy" in body)


# --------------------------------------------------------------- F12 / F26
def test_shipped_help_text() -> None:
    print("\n== F12/F26: shipped help describes the real submi/harness rules ==")
    env = dict(os.environ)
    top = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "--help"],
                         cwd=str(WS), capture_output=True, text=True, env=env)
    help_text = top.stdout + top.stderr
    check("top-level help names the case-insensitive submi prefix",
          "starting with `submi` (case-insensitively)" in help_text)
    check("top-level help no longer claims a bare `submit` prefix",
          "starting with `submit`" not in help_text)
    run_help = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "run", "--help"],
        cwd=str(WS), capture_output=True, text=True, env=env)
    run_text = run_help.stdout + run_help.stderr
    check("--retries help names the content budget", "CONTENT failure" in run_text)
    check("--retries help names the harness budget",
          "harness/LLM-transport" in run_text and "6 retries" in run_text)
    csv_text = (WS / "TODO-ITEMS-TO-BE-MANUALLY-COMPLETED-BY-AUTHORS.csv").read_text(
        encoding="utf-8")
    check("the author checklist uses the submi rule",
          "names start with submi" in csv_text and "only submi* files" in csv_text)


# --------------------------------------------------------------- F16
def test_unreadable_guarded_area() -> None:
    print("\n== F16: an unreadable guarded file is a sentinel, not PermissionError ==")
    tmp = scratch("fb909_f16_")
    guarded = tmp / "guided_review"
    guarded.mkdir()
    victim = guarded / "x.md"
    victim.write_text("x", encoding="utf-8")
    os.chmod(victim, 0)
    try:
        snapshot = pp.revision_audit_readonly_snapshot(tmp)
    finally:
        os.chmod(victim, 0o644)
    check("the snapshot returns instead of raising", isinstance(snapshot, dict))
    check("the unreadable guarded area is represented",
          snapshot.get("guided_review") is not None, str(snapshot))


# --------------------------------------------------------------- F18
def test_bounded_pool_counts() -> None:
    print("\n== F18: a huge --rewrites/--revises is refused before list materialization ==")
    check("a huge --rewrites value is a named usage error",
          _raises_system_exit(lambda: pp.parse_round_counts(["10000000"], 1, "--rewrites")))
    check("a huge --revises value is a named usage error",
          _raises_system_exit(lambda: pp.parse_round_counts(["10000000"], 1, "--revises")))
    check("normal counts are unchanged",
          pp.parse_round_counts(["2,1"], 2, "--rewrites") == [2, 1])
    check("a non-pool count (--judges) is not capped by the mask rule",
          pp.parse_round_counts(["100"], 1, "--judges") == [100])
    # Setup is the allocation site: it must measure 1+M+N arithmetically and
    # never build the pool to discover it is too wide. The parser's 1000 usage
    # bound is only an early refusal; 32..1000 still reaches this guard.
    p09 = (WS / "paper_pipeline_parts/p09_setup.py").read_text(encoding="utf-8")
    check("setup's pool check is arithmetic, not len(round_pool_ids(...))",
          "_members = 1 + int(m) + int(n)" in p09
          and "if len(round_pool_ids(m, n)) > INTEGRATOR_BITS" not in p09)
    # F18's parser bound must not reject the documented `1_000` literal that
    # the earlier F119 regression pins; setup still refuses the 1000 count as
    # wider than the 32-bit mask, but only after parsing it.
    check("the documented 1_000 literal still parses (F119 compatibility)",
          pp.parse_round_counts(["1_000"], 2, "--rewrites") == [1000, 1000])


# --------------------------------------------------------------- F19
def test_latex_code_is_not_prose() -> None:
    print("\n== F19: \\code{...} bodies are verbatim, not spelling prose ==")
    source = r"We call \code{tumour} and \code{colour} here."
    prose = mw.strip_latex(source)
    check("the shared skill stripper removes \\code bodies",
          "tumour" not in prose and "colour" not in prose, prose)
    pipeline_prose = pp._strip_latex(source)
    check("the pipeline reader uses the same rule",
          "tumour" not in pipeline_prose and "colour" not in pipeline_prose,
          pipeline_prose)


# --------------------------------------------------------------- F22
def test_bounded_int_unicode() -> None:
    print("\n== F22: bounded_int rejects characters int() cannot parse ==")
    for token in ("\u00b2", "\u2461"):
        check(f"bounded_int({token!r}) is None", pp.bounded_int(token) is None)
        check(f"fmt._bounded_int({token!r}) is None", fmt._bounded_int(token) is None)
    check("a real decimal still parses", pp.bounded_int("12") == 12)
    check("a too-long digit run is still None", pp.bounded_int(BIG) is None)


# --------------------------------------------------------------- F24
def test_restored_round_indices() -> None:
    print("\n== F24: a string scoped_mode_restore.round_indices is damaged, not split ==")
    check("a JSON string is refused",
          _raises_system_exit(lambda: pp._restored_round_indices("12")))
    check("a valid list still normalizes", pp._restored_round_indices([1, 2]) == [1, 2])
    check("a single integer still normalizes", pp._restored_round_indices(2) == [2])


# --------------------------------------------------------------- F31
def test_bounded_run_id() -> None:
    print("\n== F31: a huge run-id group is malformed, not a ValueError ==")
    ctx = types.SimpleNamespace(state={"runs": {}, "pinned": []},
                                run=lambda _rid: None)
    rd = {"pin": {"produced_by_run": "r" + BIG + "_a2_revise"}, "stored": {}}
    try:
        out = pp.revision_repair_record(ctx, rd)
    except Exception as exc:                                      # noqa: BLE001
        check("a huge run id does not abort report generation", False,
              f"{type(exc).__name__}: {exc}")
    else:
        check("a huge run id is treated as a malformed record", out == {}, str(out))


# --------------------------------------------------------------- F32
def test_xlsx_bounded_ints() -> None:
    print("\n== F32: one corrupt XLSX index/row does not lose the workbook ==")
    check("a huge shared-string index is a dangling marker, not a crash",
          cc._xlsx_cell_value('t="s"', "<v>" + BIG + "</v>", []).startswith(
              "[dangling shared-string index:"))
    tmp = scratch("fb909_f32_")
    book = tmp / "book.xlsx"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("xl/workbook.xml",
                   '<workbook><sheets><sheet name="S1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '</Relationships>')
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet><sheetData><row r="' + BIG + '">'
                   '<c r="A1" t="s"><v>' + BIG + '</v></c>'
                   '<c r="B1" t="inlineStr"><is><t>hello</t></is></c>'
                   '</row></sheetData></worksheet>')
    text, notes = cc.xlsx_to_text(str(book))
    joined = "\n".join(notes)
    check("the workbook is not reported xlsx-unreadable",
          "xlsx-unreadable" not in joined, joined)
    check("the readable sheet still renders", "sheet: S1" in text, text[:200])
    check("the readable cell still renders", "hello" in text, text[:200])


# --------------------------------------------------------------- F33
def test_version_sort_key_bounded() -> None:
    print("\n== F33: a forged long version digit run is text, not a crash ==")
    try:
        key = ps.version_sort_key("v" + BIG)
    except Exception as exc:                                      # noqa: BLE001
        check("version_sort_key does not abort on a long digit run", False,
              f"{type(exc).__name__}: {exc}")
    else:
        check("version_sort_key treats the long run as text",
              key[0] == 1 and isinstance(key[1][1][1], str), str(key)[:120])
    ordered = sorted(["v1", "v" + BIG, "v2"], key=ps.version_sort_key)
    check("sorting still totally orders the labels",
          ordered[0] == "v1" and ordered[1] == "v2", str([x[:12] for x in ordered]))


def main() -> int:
    for fn in (test_guideline_integrity_and_loader,
               test_guideline_parser_and_directory_readme,
               test_judge_view_html_sanitizer,
               test_readonly_files_on_failure,
               test_required_readme_and_empty_guard,
               test_write_retry_policy_harness_budget,
               test_shipped_help_text,
               test_unreadable_guarded_area,
               test_bounded_pool_counts,
               test_latex_code_is_not_prose,
               test_bounded_int_unicode,
               test_restored_round_indices,
               test_bounded_run_id,
               test_xlsx_bounded_ints,
               test_version_sort_key_bounded):
        fn()
    print()
    if FAILS:
        print(f"FIX-BUGS 20261213-083909 WAVE 1 FAILED ({len(FAILS)} check(s))")
        for name in FAILS:
            print(f"  FAILED: {name}")
        return 1
    print("FIX-BUGS 20261213-083909 WAVE 1 PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
