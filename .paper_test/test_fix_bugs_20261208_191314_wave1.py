#!/usr/bin/env python3
"""Regression tests for the 2026-12-08 19:13:14 fix-bugs wave 1.

One `[ok ]`/`[FAIL]` line per check; every check asserts the POST-FIX
behaviour of one confirmed candidate from
debug_runs/20261208-191314/03_fix_bugs/fix_bugs_report.md.

Hermetic: temp dirs only, no network, no Word/Office.

Run: python3 .paper_test/test_fix_bugs_20261208_191314_wave1.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WS))

import paper_refine_pipeline as pp

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FAILS = []
TMPDIRS = []


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def check(name, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def load_state(root: Path, state: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "non-revised").mkdir(parents=True, exist_ok=True)


def load_quiet(root: Path):
    """Ctx.load(need_cfg=False) with the venue chatter silenced."""
    ctx = pp.Ctx(root)
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ctx.load(need_cfg=False)
    except SystemExit as exc:
        raise SystemExit(exc.code) from None
    return ctx


def system_exit_text(fn) -> tuple:
    """(exit code, stderr) for a call expected to die via `die()`."""
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            fn()
    except SystemExit as exc:
        return (exc.code, err.getvalue())
    return (None, err.getvalue())


class FakeCtx:
    """Just the attributes the redline/tracking helpers read."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.pristine = self.root / "non-revised"
        self.state = {}
        self.source_manifest = {}


# ---------------------------------------------------------------- F01
def test_f01_nonfinite_counters():
    print("\n== F01: non-finite session counters degrade ==")
    rec = {"stage_attempts": float("inf"), "attempts": float("inf"),
           "scoped_repairs": float("inf"), "continuation_sessions": float("inf"),
           "reverifications": float("inf")}
    check("F01 stage_attempts falls back to 0", pp.stage_attempts(rec) == 0)
    check("F01 stage_attempt_count falls back to 0", pp.stage_attempt_count(rec) == 0)
    check("F01 auxiliary_sessions falls back to 0", pp.auxiliary_sessions(rec) == 0)
    check("F01 auxiliary_session_summary is empty", pp.auxiliary_session_summary(rec) == "")
    check("F01 attempt_split_cell is '0'", pp.attempt_split_cell(rec) == "0",
          repr(pp.attempt_split_cell(rec)))
    bumped = dict(rec)
    check("F01 bump_stage_attempt replaces a non-finite value",
          pp.bump_stage_attempt(bumped) == 1 and bumped["stage_attempts"] == 1)
    bumped = dict(rec)
    check("F01 bump_scoped_repair replaces a non-finite value",
          pp.bump_scoped_repair(bumped) == 1 and bumped["scoped_repairs"] == 1)


# ---------------------------------------------------------------- F02 / F28
def test_f02_tracking_manifest_scalar_versions():
    print("\n== F02: a scalar tracking manifest versions member is stale ==")
    root = scratch("f02_")
    (root / "tracking").mkdir()
    (root / "tracking" / "manifest.json").write_text('{"versions": 5}', encoding="utf-8")
    try:
        # The helper reads the tracking DIRECTORY, not the pipeline root.
        got = pp.stored_tracking_entries(root / "tracking")
    except TypeError as exc:
        got = f"TypeError: {exc}"
    check("F02 stored_tracking_entries returns an empty registry", got == {}, str(got))


def test_f28_redline_index_scalar_versions():
    print("\n== F28: redline_index tolerates a scalar versions member ==")
    try:
        got = pp.redline_index({"versions": 5})
    except TypeError as exc:
        got = f"TypeError: {exc}"
    check("F28 redline_index returns {}", got == {}, str(got))


# ---------------------------------------------------------------- F03
def test_f03_redlines_scalar_versions():
    print("\n== F03: a scalar redlines manifest versions member is stale ==")
    root = scratch("f03_")
    (root / "redlines").mkdir()
    (root / "redlines" / "manifest.json").write_text('{"versions": 5}', encoding="utf-8")
    ctx = FakeCtx(root)
    try:
        manifest = pp.run_redlines(ctx, rounds=[], versions=None, tool="none")
        ok = isinstance(manifest, dict) and manifest.get("versions") == []
        detail = json.dumps(manifest.get("versions") if isinstance(manifest, dict) else manifest)
    except TypeError as exc:
        ok, detail = False, f"TypeError: {exc}"
    check("F03 run_redlines drops the damaged member", ok, detail)


# ---------------------------------------------------------------- F04 / F05
def test_f04_pin_produced_by_run_not_a_string():
    print("\n== F04: a non-string pin produced_by_run is named damage ==")
    root = scratch("f04_")
    load_state(root, {"version": 3, "runs": {}, "rounds": {}, "log": [],
                      "pinned": [{"id": "r1_wstruct1", "round": 1,
                                  "produced_by_run": [1]}]})
    code, err = system_exit_text(
        lambda: pp.Ctx(root).load(need_cfg=False))
    check("F04 Ctx.load refuses the damaged pin", code == 1, f"exit={code}")
    check("F04 the message names produced_by_run", "produced_by_run" in err, err[-300:])
    # The consumer guard covers a non-string id from a path the loader does not
    # normalize (e.g. a round-embedded `pin` or a response's package_run_id).
    valid = scratch("f04b_")
    load_state(valid, {"version": 3, "runs": {}, "rounds": {}, "pinned": [], "log": []})
    ctx = load_quiet(valid)
    code, err = system_exit_text(lambda: ctx.run([1]))
    check("F04 Ctx.run refuses a non-string run id", code == 1, f"exit={code}")
    check("F04 Ctx.run names the damaged value", "not a string" in err, err[-300:])


def test_f05_upstream_run_id_not_a_string():
    print("\n== F05: a non-string upstream_run_id is named damage ==")
    root = scratch("f05_")
    load_state(root, {
        "version": 3, "rounds": {}, "pinned": [], "log": [],
        "runs": {"r1_a2_revise": {
            "id": "r1_a2_revise", "kind": "revision_repair", "round": 1,
            "sandbox": "runs/r1_a2_revise", "status": "pending",
            "upstream_run_id": [1]}}})
    code, err = system_exit_text(
        lambda: pp.Ctx(root).load(need_cfg=False))
    check("F05 Ctx.load refuses the damaged run", code == 1, f"exit={code}")
    check("F05 the message names upstream_run_id", "upstream_run_id" in err, err[-300:])
    valid = scratch("f05b_")
    load_state(valid, {"version": 3, "runs": {}, "rounds": {}, "pinned": [], "log": []})
    ctx = load_quiet(valid)
    code, err = system_exit_text(lambda: ctx.run([1]))
    check("F05 Ctx.run refuses a non-string run id", code == 1, f"exit={code}")


# ---------------------------------------------------------------- F07
def test_f07_mcp_error_content_scalar():
    print("\n== F07: a scalar isError content member is a failed backend ==")
    old = pp.mcp_stdio_tool_call
    pp.mcp_stdio_tool_call = lambda *a, **k: {
        "ok": True, "result": {"isError": True, "content": 5}}
    try:
        conv = pp.mcp_convert_docx_to_pdf({}, Path("x.docx"))
        cmp_ = pp.mcp_compare_docx({}, Path("a.docx"), Path("b.docx"), Path("o.docx"))
    except TypeError as exc:
        conv = cmp_ = f"TypeError: {exc}"
    finally:
        pp.mcp_stdio_tool_call = old
    check("F07 converter reports a failed backend",
          isinstance(conv, dict) and conv.get("ok") is False, str(conv))
    check("F07 comparer reports a failed backend",
          isinstance(cmp_, dict) and cmp_.get("ok") is False, str(cmp_))


# ---------------------------------------------------------------- F09
def test_f09_control_characters_rejected():
    print("\n== F09: journal/feedback validators reject C0 controls ==")
    good = pp._validate_journal_name("Nature")
    check("F09 an ordinary journal name is unchanged", good == "Nature", repr(good))
    for label, fn, bad in (
            ("journal ESC", pp._validate_journal_name, "Nature\x1b[31mX"),
            ("journal NUL", pp._validate_journal_name, "Nature\x00X"),
            ("journal BEL", pp._validate_journal_name, "Nature\x07X"),
            ("feedback NUL", pp._validate_feedback_from, "A\x00"),
            ("feedback C1", pp._validate_feedback_from, "A\x85B")):
        code, _err = system_exit_text(lambda fn=fn, bad=bad: fn(bad))
        check(f"F09 {label} is refused", code == 2, f"exit={code}")


# ---------------------------------------------------------------- F14 / F15
def _sym_docx(xml: str) -> Path:
    p = scratch("docx_") / "sym.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="xml" ContentType="application/'
                   'xml"/></Types>')
        z.writestr("word/document.xml", xml)
    return p


SYM_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:document xmlns:w="{W[1:-1]}"><w:body><w:p>'
    "<w:r><w:t>ten</w:t></w:r><w:r><w:noBreakHyphen/></w:r>"
    '<w:r><w:t>year</w:t></w:r><w:r><w:sym w:font="Symbol" w:char="F0B1"/></w:r>'
    "<w:r><w:t> tail</w:t></w:r></w:p></w:body></w:document>")


def test_f14_visible_part_texts_sym():
    print("\n== F14: the visible-part reader renders w:sym like the word reader ==")
    path = _sym_docx(SYM_XML)
    visible = pp._visible_docx_part_texts(SYM_XML)
    words = pp._docx_paragraphs(path)
    check("F14 the visible-part reader keeps the symbol placeholder",
          visible == ["ten-year\ufffd tail"], repr(visible))
    check("F14 both readers agree on the same paragraph", visible == words,
          f"{visible!r} vs {words!r}")


def test_f15_table_row_text_sym_and_no_break_hyphen():
    print("\n== F15: the table-row reader renders w:sym/w:noBreakHyphen ==")
    para = ET.fromstring(SYM_XML).find(f"{W}body/{W}p")
    got = pp._docx_paragraph_text(para)
    check("F15 the table-row reader renders both glyphs",
          got == "ten-year\ufffd tail", repr(got))


# ---------------------------------------------------------------- F17-F20
def test_f17_backoff_large_attempt():
    print("\n== F17: backoff_delay does not overflow on a large attempt ==")
    import math
    try:
        capped = pp.backoff_delay(2, 100000, 5)
        uncapped = pp.backoff_delay(2, 100000)
    except OverflowError as exc:
        capped = uncapped = f"OverflowError: {exc}"
    check("F17 a huge capped attempt returns the cap", capped == 5.0, repr(capped))
    check("F17 a huge uncapped attempt stays finite",
          isinstance(uncapped, float) and math.isfinite(uncapped), repr(uncapped))
    check("F17 the finite exponential contract is unchanged",
          pp.backoff_delay(2, 3) == 8.0 and pp.backoff_delay(2, 3, 3) == 3.0)


def test_f18_resume_timeout_infinity():
    print("\n== F18: resume_timeout falls back on an Infinity budget ==")
    try:
        got = pp.resume_timeout(float("inf"))
    except OverflowError as exc:
        got = f"OverflowError: {exc}"
    check("F18 Infinity returns RESUME_TIMEOUT_MAX", got == pp.RESUME_TIMEOUT_MAX, repr(got))


def test_f19_failed_sandbox_nonfinite_attempt():
    print("\n== F19: failed_sandbox_dir falls back on a non-finite attempt ==")
    runs = scratch("f19_")
    try:
        got = pp.failed_sandbox_dir(types.SimpleNamespace(runs_dir=runs),
                                    {"id": "r1_wstruct1"}, attempt=float("inf"))
    except OverflowError as exc:
        got = f"OverflowError: {exc}"
    check("F19 the directory-count fallback is used",
          getattr(got, "name", None) == "r1_wstruct1_try1_failed", repr(got))


def test_f20_symlinked_empty_destination():
    print("\n== F20: a symlinked empty destination is not a match ==")
    base = scratch("f20_")
    src, target = base / "src", base / "target"
    src.mkdir()
    target.mkdir()
    dst = base / "dst"
    try:
        os.symlink(target, dst)
    except (OSError, NotImplementedError) as exc:
        print(f"[skip] F20 symlinks unavailable: {exc}")
        return
    want = pp.expected_copy_files(src)
    check("F20 an empty symlinked destination does not match",
          pp.dir_matches(dst, want) is False)
    rebuilt = pp.ensure_copy(src, dst)
    check("F20 ensure_copy replaces the link with a real directory",
          rebuilt is True and dst.is_dir() and not dst.is_symlink())


# ---------------------------------------------------------------- F27-F30
def test_f27_caption_limit_boolean_and_float():
    print("\n== F27: caption_limit rejects bool and non-integral floats ==")
    ctx = lambda raw: types.SimpleNamespace(
        cfg={"caption_limit": raw, "caption_limit_source": "operator"})
    for raw in (True, 1.5):
        code, err = system_exit_text(lambda raw=raw: pp.caption_limit_of(ctx(raw)))
        check(f"F27 caption_limit={raw!r} is refused", code == 2, f"exit={code} {err[-200:]}")
    check("F27 an ordinary integer still works", pp.caption_limit_of(ctx(3)) == 3)
    check("F27 an integral float still works", pp.caption_limit_of(ctx(2.0)) == 2)


def test_f29_pdf_summary_scalar_sets():
    print("\n== F29: pdf_summary tolerates a scalar sets member ==")
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            pp.pdf_summary({"sets": 5})
        ok, detail = True, out.getvalue()
    except TypeError as exc:
        ok, detail = False, f"TypeError: {exc}"
    check("F29 the summary degrades instead of raising", ok, detail[-200:])


def test_f30_winner_dir_escape():
    print("\n== F30: an escaping winner_dir is not read ==")
    base = scratch("f30_")
    root, outside = base / "root", base / "outside"
    outside.mkdir()
    (outside / "raw-data").mkdir()
    (outside / "raw-data" / "secret.tsv").write_text("secret", encoding="utf-8")
    for idx, winner in enumerate((str(outside), "../outside")):
        root_i = base / f"root{idx}"
        load_state(root_i, {
            "version": 3, "runs": {}, "pinned": [], "log": [],
            "rounds": {"1": {"round": 1, "status": "done", "winner_dir": winner}}})
        ctx = load_quiet(root_i)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = pp.raw_data_advisories(ctx)
        text = " ".join(got)
        check(f"F30 winner_dir {winner!r} is not read",
              "secret.tsv" not in text, text[-300:])
        check(f"F30 winner_dir {winner!r} is reported as escaping",
              "escapes --root" in text, text[-300:])


def main() -> int:
    for test in (
            test_f01_nonfinite_counters,
            test_f02_tracking_manifest_scalar_versions,
            test_f03_redlines_scalar_versions,
            test_f04_pin_produced_by_run_not_a_string,
            test_f05_upstream_run_id_not_a_string,
            test_f07_mcp_error_content_scalar,
            test_f09_control_characters_rejected,
            test_f14_visible_part_texts_sym,
            test_f15_table_row_text_sym_and_no_break_hyphen,
            test_f17_backoff_large_attempt,
            test_f18_resume_timeout_infinity,
            test_f19_failed_sandbox_nonfinite_attempt,
            test_f20_symlinked_empty_destination,
            test_f27_caption_limit_boolean_and_float,
            test_f28_redline_index_scalar_versions,
            test_f29_pdf_summary_scalar_sets,
            test_f30_winner_dir_escape):
        try:
            test()
        except BaseException as exc:                        # noqa: BLE001
            check(f"{test.__name__} did not raise", False,
                  f"{type(exc).__name__}: {exc}")
    print()
    cleanup()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL 2026-12-08 19:13:14 FIX-BUGS WAVE-1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
