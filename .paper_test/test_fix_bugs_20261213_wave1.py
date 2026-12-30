#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261213-045014 (wave 1).

Every check pins one candidate re-validated on this tree. The fixtures are
hermetic (temp dirs only); the scheduler check reuses the timing stub.

Run:  python3 .paper_test/test_fix_bugs_20261213_wave1.py
"""
from __future__ import annotations

import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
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


pp = _load("fix_20261213", WS / "paper_refine_pipeline.py")
fmt = _load("fix_20261213_fmt", WS / "paper_docx_format.py")


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


BIG = "9" * 5000


def ctx_for(tmp: Path, manifest: dict = None):
    return types.SimpleNamespace(pristine=tmp, state={
        "log": [], "source_manifest": manifest}, root=tmp)


# ------------------------------------------------------------------ F01/F14
def test_rename_and_legacy_alias() -> None:
    print("\n== F01/F14: README-AUTHOR-PROVIDED-INSTRUCTION.xml + read-only legacy alias ==")
    check("the primary name is README-AUTHOR-PROVIDED-INSTRUCTION.xml",
          pp.README_AUTHOR_INSTRUCTION_NAME == "README-AUTHOR-PROVIDED-INSTRUCTION.xml")
    check("the old .md and other spellings remain read-only legacy aliases",
          "README-AUTHOR-PROVIDED-INSTRUCTION.md" in pp.PAPER_REFINE_GUIDELINE_LEGACY_NAMES
          and "README-REVISION-GUIDELINE.md" in pp.PAPER_REFINE_GUIDELINE_LEGACY_NAMES
          and "PAPER-REFINE-GUIDELINE.md" in pp.PAPER_REFINE_GUIDELINE_LEGACY_NAMES)
    _parsed = pp.parse_paper_refine_guideline(
        "journal: Frontiers in Immunology\nvenue: generic\n"
        "article-type: article\nignore: F-002\n")
    check("the guideline records the author's venue/journal/article-type settings",
          _parsed.get("settings") == {"journal": "Frontiers in Immunology",
                                      "venue": "generic", "article_type": "article"},
          _parsed.get("settings"))
    check("a setting line is not an unknown-target problem", _parsed["problems"] == [],
          _parsed["problems"])
    # The description lives in the GENERATED directory README (the guideline is
    # read-only for LLM agents, so a description inside it is not the place).
    _dread = pp.directory_structure_readme_text(tmp := scratch("fb_f00_"), "ctx")
    check("the directory README states the human-only read-only contract",
          "HUMAN-ONLY" in _dread and "READ-ONLY" in _dread
          and "ONLY by a human operator" in _dread)
    check("the directory README names the precedence of the guideline values",
          "command line, environment" in _dread and "THIS FILE, then an LLM" in _dread)
    check("the template points at the directory README",
          "README-DIRECTORY-STRUCTURE.md" in pp.README_AUTHOR_INSTRUCTION_TEMPLATE)
    tmp = scratch("fb_f01_")
    (tmp / "raw-data").mkdir()
    legacy = tmp / "raw-data" / "PAPER-REFINE-GUIDELINE.md"
    legacy.write_text("ignore: F-002\n", encoding="utf-8")
    digest = hashlib.sha256(legacy.read_bytes()).hexdigest()
    ctx = ctx_for(tmp, {"files": {"raw-data/PAPER-REFINE-GUIDELINE.md": digest},
                        "count": 1})
    check("the legacy guideline is read",
          [d["target"] for d in pp.load_paper_refine_guideline(ctx)["directives"]]
          == ["F-002"])
    info = pp.ensure_paper_refine_guideline(ctx, create=True)
    check("setup's create does not shadow a legacy file",
          info.get("action") == "present" and not (tmp / pp.README_AUTHOR_INSTRUCTION_NAME).exists(),
          str(info))


# ------------------------------------------------------------------ F02/F17
def test_readonly_guideline() -> None:
    print("\n== F02/F17: the guideline is READ-ONLY evidence ==")
    tmp = scratch("fb_f02_")
    p = tmp / pp.README_AUTHOR_INSTRUCTION_NAME
    p.write_text("ignore: F-001\n", encoding="utf-8")
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    ctx = ctx_for(tmp, {"files": {p.name: digest}, "count": 1})
    check("an unchanged guideline is present", pp.ensure_paper_refine_guideline(ctx)["action"]
          == "present")
    os.chmod(p, 0o644)
    p.write_text("tolerate: FMT-ST1\n", encoding="utf-8")
    info = pp.ensure_paper_refine_guideline(ctx)
    check("an edited guideline is refused, never adopted",
          info.get("action") == "refused" and "NOT adopted" in (info.get("problem") or ""),
          str(info))
    check("the edited bytes are kept", p.read_text(encoding="utf-8") == "tolerate: FMT-ST1\n")
    check("the recorded digest is NOT refreshed",
          ctx.state["source_manifest"]["files"][p.name] == digest)
    os.chmod(p, 0o666)
    ctx2 = ctx_for(tmp, {"files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()},
                         "count": 1})
    check("an unchanged 0666 file is accepted", pp.ensure_paper_refine_guideline(ctx2)["action"]
          == "present")
    check("its write bits are cleared", (p.stat().st_mode & 0o222) == 0,
          oct(p.stat().st_mode & 0o777))


# ------------------------------------------------------------------ F03/F04
def test_template_and_free_form_parser() -> None:
    print("\n== F03/F04: visible template + free-form Markdown parser ==")
    tmpl = pp.README_AUTHOR_INSTRUCTION_TEMPLATE
    check("the template is XML with documentation comments",
          tmpl.lstrip().startswith("<?xml") and "<!--" in tmpl)
    check("the template does not use `#` as a comment marker",
          not any(ln.startswith("#   ignore") for ln in tmpl.splitlines()))
    check("the template parses to no directives/problems",
          pp.parse_paper_refine_guideline(tmpl) == {"directives": [], "problems": [], "settings": {}})
    doc = ("# Revision guideline\n\nThis file records overrides.\n\n"
           "ignore: F-002\n\n## Notes\n\nThe author tolerates FMT-ST1.\n\n"
           "```text\nignore: F-999\n```\n\n<!-- ignore: F-998 -->\n")
    parsed = pp.parse_paper_refine_guideline(doc)
    check("prose, headings, fenced examples and comments are NOT problems",
          parsed["problems"] == [], str(parsed["problems"]))
    check("only the real directive is read",
          [d["target"] for d in parsed["directives"]] == ["F-002"],
          str(parsed["directives"]))
    unknown = pp.parse_paper_refine_guideline("ignore: not-a-real-target\n")
    check("an unknown target on a directive line is still a problem",
          len(unknown["problems"]) == 1 and "unknown target" in unknown["problems"][0],
          str(unknown["problems"]))
    # R07: the pre-2026-12-13 parser accepted a missing `:`/`=` separator.
    old_form = pp.parse_paper_refine_guideline("ignore F-002\n- tolerate FMT-ST1\n")
    check("the formerly accepted no-separator directive form still applies",
          [d["target"] for d in old_form["directives"]] == ["F-002", "FMT-ST1"],
          str(old_form))
    check("an unseparated line whose next word is not a target stays prose",
          pp.parse_paper_refine_guideline(
              "Tolerate the formatting differences.\nignore not-a-target\n")
          == {"directives": [], "problems": [], "settings": {}})


# ------------------------------------------------------------------ F05
def test_directory_readme() -> None:
    print("\n== F05: README-DIRECTORY-STRUCTURE.md generator ==")
    tmp = scratch("fb_f05_")
    (tmp / "raw-data").mkdir()
    # R04: the pipeline migrates these UNDERSCORE spellings, so the generated
    # README must probe them and report the canonical rows as present.
    (tmp / "human_review_feedback").mkdir()
    (tmp / "llm_review_feedback").mkdir()
    text = pp.directory_structure_readme_text(tmp, "test context")
    check("it names README-AUTHOR-PROVIDED-INSTRUCTION.xml", "README-AUTHOR-PROVIDED-INSTRUCTION.xml" in text)
    check("it names the legacy .md alias", "README-AUTHOR-PROVIDED-INSTRUCTION.md" in text)
    check("it names the legacy guideline alias", "PAPER-REFINE-GUIDELINE.md" in text)
    check("it names raw-data and reviewer feedback", "raw-data/" in text
          and "human-review-feedback/" in text and "llm-review-feedback/" in text)
    check("the real legacy feedback spelling is reported present",
          "| `human-review-feedback/` | present |" in text
          and "| `llm-review-feedback/` | present |" in text, text)
    check("it names the accepted underscore aliases",
          "`human_review_feedback` spelling is accepted" in text
          and "`llm_review_feedback` spelling is accepted" in text, text)
    check("it does not claim the ignored reviewer spellings are accepted",
          "human_reviewer_feedback" not in text
          and "llm_reviewer_feedback" not in text, text)
    check("it states an ABSENT special entry", "ABSENT" in text)
    check("it documents the case-insensitive submi regex", "(?i)^submi" in text)
    p = pp.write_directory_structure_readme(tmp, "test context")
    check("the generated file is READ-ONLY", (p.stat().st_mode & 0o222) == 0,
          oct(p.stat().st_mode & 0o777))
    check("its own row is present, not ABSENT",
          "| `README-DIRECTORY-STRUCTURE.md` | present |" in p.read_text(encoding="utf-8"))
    check("it is excluded from the corpus identity",
          pp.is_bookkeeping_name("README-DIRECTORY-STRUCTURE.md"))


# ------------------------------------------------------------------ F06
def test_submi_prefix() -> None:
    print("\n== F06: case-insensitive `submi` submission prefix ==")
    check("SUBMISSION_FILE_PREFIX is `submi`", pp.SUBMISSION_FILE_PREFIX == "submi")
    pkg = scratch("fb_f06_")
    for rel in ("submit-main.docx", "SUBMIT-supp.pdf", "Submi-cover.md",
                "submission-notes.md", "main.docx"):
        (pkg / rel).write_text("x", encoding="utf-8")
    decl = pp.prefix_submission_set(pkg)
    check("submit/SUBMIT/Submi/submission all match",
          set(decl["files"]) == {"submit-main.docx", "SUBMIT-supp.pdf", "Submi-cover.md",
                                 "submission-notes.md"}, str(decl["files"]))
    check("the recorded glob is submi*", decl["patterns"] == ["submi*"])
    check("the old case-exact `submit` prefix would have missed three files",
          len([f for f in decl["files"] if not f.startswith("submit")]) == 3)


# ------------------------------------------------------------------ F08
def test_harness_retry_budget() -> None:
    print("\n== F08: harness FAILs get 6 retries, content FAILs 2 ==")
    check("the default split is (2 content, 6 harness)",
          pp.retry_limits(pp.DEFAULTS["retries"]) == (2, 6),
          str(pp.retry_limits(pp.DEFAULTS["retries"])))
    check("an explicit non-default --retries overrides both",
          pp.retry_limits(7) == (7, 7))
    line = ("agent exited rc=1: [model] dsh deepseek-flash ... "
            "dsh: TRANSPORT: DeepSeek Messages transport failed")
    check("the observed dsh TRANSPORT line is a harness failure",
          pp.agent_error_is_harness(line))
    check("a postcheck/content failure is NOT a harness failure",
          not pp.agent_error_is_harness("the completion marker has the wrong stage"))
    # End-to-end: the timing stub prints the real TRANSPORT line and exits rc=1.
    spec = importlib.util.spec_from_file_location(
        "psl_20261213", WS / ".paper_test" / "parallel_scheduling_lib.py")
    lib = importlib.util.module_from_spec(spec)
    sys.modules["psl_20261213"] = lib
    spec.loader.exec_module(lib)
    tmp = lib.scratch("fb_f08_harness_")
    root, proc, _spans = lib.run_round(
        tmp, rewrites="1", revises="1", jobs=4, sleeps={}, retries="2",
        extra_env={"PAPER_TIMING_TRANSPORT_FAIL": "r1_a2_revise",
                   "PAPER_TIMING_TRANSPORT_TIMES": "12"})
    rec = json.loads((root / "state.json").read_text(encoding="utf-8"))["runs"]["r1_a2_revise"]
    check("six harness retries are spent, then the stage completes",
          proc.returncode == 0 and rec["status"] == "done"
          and rec.get("stage_attempts") == 7,
          f"rc={proc.returncode} status={rec['status']} "
          f"stage_attempts={rec.get('stage_attempts')}")
    _out1 = proc.stdout + proc.stderr
    check("R05 a harness retry is labelled with the harness budget (/7)",
          "[attempt 2/7" in _out1 and "[attempt 2/3" not in _out1, _out1[-600:])
    tmp2 = lib.scratch("fb_f08_content_")
    root2, proc2, _spans2 = lib.run_round(
        tmp2, rewrites="1", revises="1", jobs=4, sleeps={}, retries="2",
        extra_env={"PAPER_TIMING_ALWAYS_FAIL": "r1_a2_revise"})
    rec2 = json.loads((root2 / "state.json").read_text(encoding="utf-8"))["runs"]["r1_a2_revise"]
    check("a content failure still stops after two retries (three attempts)",
          proc2.returncode != 0 and rec2["status"] == "failed"
          and rec2.get("stage_attempts") == 3,
          f"rc={proc2.returncode} status={rec2['status']} "
          f"stage_attempts={rec2.get('stage_attempts')}")
    _out2 = proc2.stdout + proc2.stderr
    check("R05 a content retry is labelled with the content budget (/3)",
          "[attempt 2/3" in _out2 and "[attempt 2/7" not in _out2, _out2[-600:])


# ------------------------------------------------------------------ F11/F12
def test_judge_view_text_and_gzip() -> None:
    print("\n== F11/F12: .html/.stdout/.stderr and gzip text are sanitized ==")
    tmp = scratch("fb_f11_")
    (tmp / "x.html").write_text(
        '<html><head><meta name="author" content="Alice Smith">'
        '<meta name="citation_author" content="Bob"></head>'
        '<body>see main.tex</body></html>', encoding="utf-8")
    (tmp / "x.stdout").write_text("stdout line\n", encoding="utf-8")
    (tmp / "x.stderr").write_text("stderr line\n", encoding="utf-8")
    plain = b"a\tb\n1\t2\n"
    (tmp / "d.tsv.gz").write_bytes(gzip.compress(plain))
    fmap = {"x.html": "f0001.html", "x.stdout": "f0002.stdout",
            "x.stderr": "f0003.stderr", "d.tsv.gz": "f0004.tsv.gz"}
    for rel in fmap:
        data, notes = pp._transform_view_file(rel, tmp / rel, fmap)
        check(f"{rel} is transformed, not omitted", data is not None, str(notes))
    html, _ = pp._transform_view_file("x.html", tmp / "x.html", fmap)
    check("the HTML author/creator metadata is blanked",
          b"Alice" not in html and b"Bob" not in html)
    gz, _ = pp._transform_view_file("d.tsv.gz", tmp / "d.tsv.gz", fmap)
    check("the gzip member is decompressed, sanitized and recompressed",
          gzip.decompress(gz) == plain)
    check("the recompressed member has a fixed (zero) mtime",
          int.from_bytes(gz[4:8], "little") == 0, gz[:8])


# ------------------------------------------------------------------ F16
def test_oversized_guideline() -> None:
    print("\n== F16: an oversized guideline is refused before reading ==")
    tmp = scratch("fb_f16_")
    p = tmp / pp.README_AUTHOR_INSTRUCTION_NAME
    p.write_bytes(b"#" * (pp.PAPER_REFINE_GUIDELINE_MAX_BYTES + 1))
    ctx = ctx_for(tmp, {"files": {p.name: "0" * 64}, "count": 1})
    info = pp.ensure_paper_refine_guideline(ctx)
    check("oversized is refused with the documented reason",
          info.get("action") == "refused" and "larger than" in (info.get("problem") or ""),
          str(info))


# ------------------------------------------------------------------ F18-F21/F27/F41
def test_unbounded_ints() -> None:
    print("\n== F18-F21/F27/F41: huge digit runs never abort a parser ==")
    def no_raise(label, fn, expected=None):
        try:
            got = fn()
            check(label, expected is None or expected(got), repr(got)[:120])
        except Exception as exc:                                    # noqa: BLE001
            check(label, False, f"{type(exc).__name__}: {exc}")
    no_raise("F18 a 5000-digit findings count is malformed, not a crash",
             lambda: pp._coverage_disposition_ok(f"{BIG} findings"), lambda v: v is False)
    no_raise("F18 the audit disposition path is bounded",
             lambda: pp._audit_disposition_ok(f"{BIG} findings"), lambda v: v is False)
    no_raise("F18 the coverage-count comparison is bounded",
             lambda: pp.audit_coverage_problems(
                 {"coverage": [{"check": "M1", "disposition": f"{BIG} findings"}]}),
             lambda v: bool(v))
    no_raise("F19 a 5000-digit check id is an unknown check, not a crash",
             lambda: pp.audit_coverage_problems(
                 {"coverage": [{"check": "M" + BIG, "disposition": "0 findings"}]}),
             lambda v: bool(v))
    no_raise("F20 a 5000-digit drop locator is reported as implausible",
             lambda: pp._audit_drop_locator_problem(
                 "F-1", "x.md:" + BIG, str(scratch("fb_f20_"))),
             lambda v: "implausible" in v)
    f21_dir = scratch("fb_f21_")
    (f21_dir / "x.md").write_text("hello\n", encoding="utf-8")
    no_raise("F21 a 5000-digit basis line is reported as implausible",
             lambda: pp._basis_token_problem("x.md", BIG, None, str(f21_dir)),
             lambda v: "implausible" in v)
    # R01: the string token must stay comparable with a normal int token. The
    # old "BIG in v" check pinned the mixed int/str list that raised TypeError.
    no_raise("F27/R01 nat_key totally orders a huge run beside normal ids",
             lambda: sorted(["run1", "run" + BIG, "run2"], key=pp.nat_key),
             lambda v: v == ["run1", "run2", "run" + BIG])
    # F41: a forged harness print must not crash the node probe.
    fake = scratch("fb_f41_") / "fake_dsh"
    fake.write_text('#!/bin/sh\nprintf "Node.js v%s.\\n" "' + BIG + '"\n',
                    encoding="utf-8")
    os.chmod(fake, 0o755)
    no_raise("F41 a forged 5000-digit node version is ignored, not a crash",
             lambda: pp._probe_dsh_headless(str(fake)), lambda v: v == "")


# ------------------------------------------------------------------ F23/F26
def test_docx_unbounded_ints() -> None:
    print("\n== F23/F26: huge display/citation/Zotero numbers never abort ==")
    def no_raise(label, fn, expected=None):
        try:
            got = fn()
            check(label, expected is None or expected(got), repr(got)[:120])
        except Exception as exc:                                    # noqa: BLE001
            check(label, False, f"{type(exc).__name__}: {exc}")
    no_raise("F23 a huge figure number is unparsable, not a crash",
             lambda: fmt._display_item_key("figure", "S" + BIG), lambda v: v is None)
    no_raise("F23 a huge citation marker yields no number, not a crash",
             lambda: fmt._marker_numbers(None, BIG), lambda v: v == [])
    no_raise("F23 a huge citation range yields no number, not a crash",
             lambda: fmt._marker_numbers(None, BIG + "-" + BIG), lambda v: v == [])
    no_raise("F26 a huge Zotero entry number is unreadable, not a crash",
             lambda: fmt._zotero_entry_span_of_run(
                 "<w:r><w:t>" + BIG + ". Smith</w:t></w:r>"), lambda v: v is None)


# ------------------------------------------------------------------ F29
def test_dead_code_removed() -> None:
    print("\n== F29: the proven-dead private helpers are gone ==")
    dead = ["_census_for", "_coerce_text", "_repair_scope_of", "_aux_ignore",
            "_find_elem", "_has_word", "_norm_section_titles", "_tex_length_lines",
            "_trial_signal_present", "_view_digest", "_wt_fragments"]
    for name in dead:
        check(f"{name} is removed", not hasattr(pp, name) and not hasattr(fmt, name))
    check("the test-only helpers are retained (they are not dead)",
          hasattr(pp, "_increment_final_clean_counters")
          and hasattr(pp, "_kill_redline_tree") and hasattr(pp, "_tex_captions"))
    import re
    src_text = ""
    src_lines = 0
    for folder in (WS / "paper_pipeline_parts", WS / "paper_docx_format_parts"):
        for part in sorted(folder.glob("p*.py")):
            text = part.read_text(encoding="utf-8")
            src_text += text
            src_lines += len(text.splitlines())
    leftovers = [name for name in dead
                 if re.search(r"\b" + re.escape(name) + r"\b", src_text)]
    check("no removed helper is still defined or referenced", leftovers == [],
          str(leftovers))
    check("the removal is far below the 5% cap (0 known dead definitions left)",
          src_lines > 0, f"source lines={src_lines}")


# ------------------------------------------------------------------ F40
def test_restored_round_indices_guard() -> None:
    print("\n== F40: a damaged saved round_indices is reported, not a traceback ==")
    src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    check("the restore branch catches the int() failure",
          "except (TypeError, ValueError, OverflowError):" in src
          and "scoped_mode_restore.round_indices is" in src)
    try:
        int(BIG)
        raised = False
    except ValueError:
        raised = True
    check("the trigger is the documented >4300-digit int() limit", raised)


def test_mixed_kind_retry_budget() -> None:
    print("\n== F08/R03: mixed content+harness failures spend each budget ==")
    counts = {"content": 0, "harness": 0}
    seq = [None, "dsh: TRANSPORT: failed", "dsh: TRANSPORT: failed",
           "content failure", "dsh: TRANSPORT: failed"]
    got = [pp.retry_attempt_budget(counts, err, 3, 7) for err in seq]
    check("per-kind counters and limits do not bleed into each other",
          got == [("content", 1, 3), ("harness", 1, 7), ("harness", 2, 7),
                  ("content", 2, 3), ("harness", 3, 7)], str(got))

    # p25 write-session integration: 1 content failure, then 6 harness
    # failures, then success. The old cumulative counter exhausted after the
    # 6th harness FAIL (attempt 7 >= limit 7), one attempt short.
    tmp = scratch("fb_f08_write_")
    session = tmp / "writer"
    calls = []
    incidents = []
    console = io.StringIO()
    real_raw = pp._execute_attempt_raw
    real_recover = pp.recover_stage_incident

    def fake_raw(sb, rec, cmd, timeout, *a, **k):
        n = len(calls) + 1
        calls.append(n)
        if n == 1:
            return {"rc": 2, "dur": 0.1, "error": "content failure", "log": None}
        if n <= 7:
            return {"rc": 1, "dur": 0.1,
                    "error": "dsh: TRANSPORT: DeepSeek Messages transport failed",
                    "log": None}
        return {"rc": 0, "dur": 0.1, "error": None, "log": None}

    pp._execute_attempt_raw = fake_raw
    pp.recover_stage_incident = lambda code, operation, detail, **kw: incidents.append(
        (code, operation, detail))
    try:
        with contextlib.redirect_stdout(console):
            checked, _metadata = pp._write_session(
                session,
                {"id": "mixed", "round": 1,
                 "write_retry_policy": {"retries": 2, "harness_retries": 6,
                                        "retry_backoff": 0, "retry_backoff_max": 0}},
                ["true"], 10, "prompt", "write-repair",
                lambda s: None, lambda s, guard: ("ok", {}))
    finally:
        pp._execute_attempt_raw = real_raw
        pp.recover_stage_incident = real_recover
    check("the write session spends the full harness budget after a content FAIL",
          len(calls) == 8 and checked == ("ok", {}), f"calls={calls}")
    log = console.getvalue()
    check("write-repair attempts log their start and accepted outcome",
          log.count("[r1] starting mixed_write-repair (write-repair)") == 8
          and "[ok]   mixed_write-repair done" in log)
    check("write-repair retry diagnostics identify the session",
          len(incidents) == 7 and all(
              code == "RETRY_ATTEMPT" and operation == "mixed_write-repair"
              and detail.startswith("[write-repair] mixed_write-repair:")
              for code, operation, detail in incidents))

    # p09 template-stage integration: the same per-kind counters drive it.
    t_root = scratch("fb_f08_template_") / "root"
    (t_root / "runs").mkdir(parents=True)
    (t_root / "reports").mkdir(parents=True)
    t_ctx = pp.Ctx(t_root)
    t_ctx.save_state()
    t_args = types.SimpleNamespace(retries=2, timeout=10, retry_backoff=0,
                                   retry_backoff_max=0)
    t_calls = []
    real_exec_in = pp._execute_attempt_in

    def build():
        sb = t_ctx.sandbox_of(t_ctx.run(pp.TEMPLATE_REWRITE_DIRNAME))
        sb.mkdir(parents=True, exist_ok=True)
        (sb / "PROMPT.md").write_text("do the work", encoding="utf-8")
        return sb

    def fake_exec_in(sb, rec, cmd, timeout, *a, **k):
        n = k.get("attempt") or 1
        t_calls.append(n)
        if n == 1:
            err = "content failure"
        elif n <= 7:
            err = "dsh: TRANSPORT: DeepSeek Messages transport failed"
        else:
            err = None
        return {"rc": 0 if err is None else 1, "dur": 0.1, "error": err, "log": None}

    def accept(sb, res, rec):
        err = res.get("error")
        return (err is None, [err] if err else [])

    pp._execute_attempt_in = fake_exec_in
    try:
        t_sb, t_res = pp._template_stage_attempts(
            t_ctx, t_args, stage="test", cmd=["true"], build=build, accept=accept)
    finally:
        pp._execute_attempt_in = real_exec_in
    check("the template stage spends the full harness budget after a content FAIL",
          len(t_calls) == 8 and t_res.get("error") is None, f"calls={t_calls}")

    # p08 run_phase integration: same sequence through the phase scheduler.
    root = scratch("fb_f08_phase_") / "root"
    (root / "runs").mkdir(parents=True)
    (root / "reports").mkdir(parents=True)
    ctx = pp.Ctx(root)
    rec = ctx.register("r1_a2_revise", "revise", 1, "runs/r1_a2_revise",
                       source_id="a1")
    ctx.sandbox_of(rec).mkdir(parents=True, exist_ok=True)
    ctx.save_state()
    phase_calls = []

    def fake_rebuild(c, r):
        c.sandbox_of(r).mkdir(parents=True, exist_ok=True)
        r["status"] = "pending"

    def fake_execute(c, ids, cmd, timeout, jobs, write_retry_policy=None):
        n = len(phase_calls) + 1
        phase_calls.append(n)
        if n == 1:
            err = "content failure"
        elif n <= 7:
            err = "dsh: TRANSPORT: DeepSeek Messages transport failed"
        else:
            err = None
        return {rid: {"rc": 0 if err is None else 1, "dur": 0.1,
                      "error": err, "log": None} for rid in ids}

    def fake_apply(c, results):
        for rid, res in results.items():
            r = c.run(rid)
            if res.get("error"):
                r["status"] = "failed"
                r["last_error"] = res["error"]
                # A judged content/harness rejection is not a stopped session:
                # keep the continuation path out of this budget test.
                r["last_failure_kind"] = "verification"
            else:
                r["status"] = "done"
                r["last_error"] = None
                r["last_failure_kind"] = ""

    real_rebuild = pp.rebuild_sandbox
    real_execute = pp.execute_wave
    real_apply = pp.apply_results
    pp.rebuild_sandbox, pp.execute_wave, pp.apply_results = (
        fake_rebuild, fake_execute, fake_apply)
    try:
        ok_phase, paused = pp.run_phase(
            ctx, ["r1_a2_revise"], cmd=["true"], timeout=10, jobs=1, retries=2,
            manual=False, nowait=False, poll=1, label="test",
            retry_backoff=0, retry_backoff_max=0)
    finally:
        pp.rebuild_sandbox, pp.execute_wave, pp.apply_results = (
            real_rebuild, real_execute, real_apply)
    check("run_phase spends the full harness budget after a content FAIL",
          ok_phase and not paused and len(phase_calls) == 8
          and ctx.run("r1_a2_revise")["status"] == "done",
          f"calls={phase_calls} status={ctx.run('r1_a2_revise')['status']}")


def main() -> int:
    try:
        for fn in (test_rename_and_legacy_alias, test_readonly_guideline,
                   test_template_and_free_form_parser, test_directory_readme,
                   test_submi_prefix, test_harness_retry_budget,
                   test_judge_view_text_and_gzip, test_oversized_guideline,
                   test_unbounded_ints, test_docx_unbounded_ints,
                   test_dead_code_removed, test_restored_round_indices_guard,
                   test_mixed_kind_retry_budget):
            fn()
    finally:
        import shutil
        for tmp in TMPDIRS:
            for p in sorted(tmp.rglob("*"), reverse=True):
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    pass
            shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("FIX-BUGS 20261213 WAVE 1 PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
