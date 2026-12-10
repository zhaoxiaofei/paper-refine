#!/usr/bin/env python3
"""Regression checks for the 2026-11-30 fix-bugs wave 2 (verified F006-F128).

One `[ok ]`/`[FAIL]` line per check, as `.paper_test/run_all.py` requires.
Run: python3 .paper_test/test_fix_bugs_20261130_wave2_fix.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fixbugs1130w2", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["fixbugs1130w2"] = pp
spec.loader.exec_module(pp)

FAILS: list[str] = []
TMP: list[Path] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str = "fixbugs1130w2_") -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMP.append(d)
    return d


def load(name: str, rel: str):
    s = importlib.util.spec_from_file_location(name, str(WS / rel))
    m = importlib.util.module_from_spec(s)
    sys.modules[name] = m
    s.loader.exec_module(m)
    return m


def make_docx(path: Path, body: str, extra_ns: str = "") -> Path:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<w:document xmlns:w="{ns}"{extra_ns}><w:body>{body}<w:sectPr/>'
           f'</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"/>')
        z.writestr("word/document.xml", xml)
    return path


def para(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


# ---------------------------------------------------------------- F030
def test_decision_report_keeps_notes() -> None:
    print("\n== F030: blockers no longer hide certification notes ==")
    dr = load("w2_dr", "paper_pipeline_parts/decision_report.py")
    common = dict(generated="now", root="/r", version="9", config_line="cfg",
                  venue_lines=[], clean_readme_name="final-clean-version.readme.md",
                  clean_dirname="final-clean-version_r",
                  integrity={"pristine_ok": True, "pristine_detail": "ok",
                             "pinned_errors": []},
                  pin_count=0, problems=[])
    lines = dr.header_lines(
        certification={"certified": False, "blockers": ["gate: x"],
                       "notes": ["named gap(s) recorded: guided review off"],
                       "clean_version": {}},
        verdict="NOT CERTIFIED", **common)
    line = next(ln for ln in lines if "Certification" in ln)
    check("F030 the blocker and the named gap are both rendered",
          "gate: x" in line and "named gap" in line, line)
    lines = dr.header_lines(
        certification={"certified": True, "blockers": [],
                       "notes": "only round 2 of 3 is complete"},
        verdict="CERTIFIED", **common)
    line = next(ln for ln in lines if "Certification" in ln)
    check("F030 a legacy string note is still joined as one note",
          "only round 2 of 3 is complete" in line and "o; n" not in line, line)


# ---------------------------------------------------------------- F036
def test_qwen_require_tools_env() -> None:
    print("\n== F036: PAPER_QWEN_REQUIRE_TOOLS is a documented hard preflight ==")
    qwen = load("w2_qwen", "paper_qwen_agent.py")
    saved = {k: os.environ.get(k) for k in
             ("PAPER_QWEN_REQUIRE_TOOLS", "PAPER_QWEN_CHECK_TOOLS")}
    try:
        os.environ["PAPER_QWEN_REQUIRE_TOOLS"] = "1"
        check("F036 config reads the documented env var",
              qwen.config()["require_tools"] is True)
        old_probe = qwen.probe_endpoint
        old_tools = qwen.check_tools
        old_codex = qwen.codex_argv
        old_run = qwen.subprocess.run
        old_stdin = sys.stdin
        try:
            qwen.probe_endpoint = lambda c, timeout=4.0: (True, [c["model"]], "")
            qwen.check_tools = lambda c, timeout=30.0: (False, "HTTP 400")
            qwen.codex_argv = lambda cfg, extra=None: ["/bin/true"]
            qwen.subprocess.run = lambda *a, **k: type("P", (), {"returncode": 0})()
            sys.stdin = io.StringIO("hello")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = qwen.main(["--harness", "codex", "--base-url",
                                "http://127.0.0.1:9/v1"])
            check("F036 the env var makes an unsupported-tools run exit 2",
                  rc == 2, f"rc={rc} {err.getvalue()[:160]}")
        finally:
            qwen.probe_endpoint = old_probe
            qwen.check_tools = old_tools
            qwen.codex_argv = old_codex
            qwen.subprocess.run = old_run
            sys.stdin = old_stdin
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------------------------------------------------------------- F071
def test_rewrite_prompt_has_no_repair_rule() -> None:
    print("\n== F071: REWRITE is not given the repair-in-place rule ==")
    d = scratch("f071_")
    old = pp.prefer_repair_active()
    try:
        pp.set_prefer_repair_active(True)
        rw = pp.rewrite_prompt(d, "r1_w1", 1)
        rv = pp.revise_prompt(d, "r1_a2", 1)
        check("F071 the rewrite prompt omits REPAIR A DETERMINABLE DEFECT",
              "REPAIR A DETERMINABLE DEFECT" not in rw)
        check("F071 the revision prompt still carries the rule",
              "REPAIR A DETERMINABLE DEFECT" in rv)
    finally:
        pp.set_prefer_repair_active(bool(old))


# ---------------------------------------------------------------- F074
def test_sectpr_change_titlepg() -> None:
    print("\n== F074: a sectPrChange's old titlePg does not block the FMT-S3 repair ==")
    fmt = load("w2_fmt", "paper_docx_format.py")
    d = scratch("f074_")
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sect = ('<w:sectPr><w:headerReference w:type="default" r:id="rId4"/>'
            '<w:sectPrChange w:id="9" w:author="x">'
            '<w:sectPr><w:titlePg/></w:sectPr></w:sectPrChange></w:sectPr>')
    pkg = make_docx(d / "sect.docx", para("Body text.") + sect,
                    extra_ns=f' xmlns:r="{r}"')
    rows = fmt.analyse_package(pkg, fmt.load_policy(None))["rows"]
    check("F074 the scan still reports FMT-S3",
          any(row.get("rule") == "FMT-S3" for row in rows),
          str([row.get("rule") for row in rows]))
    res = fmt.fix_package(pkg, d / "out.docx", fmt.load_policy(None))
    after = [row.get("rule") for row in
             fmt.analyse_package(d / "out.docx", fmt.load_policy(None))["rows"]]
    check("F074 the fixer adds the LIVE w:titlePg and passes its own re-scan",
          res.get("ok") is True and "FMT-S3" not in after,
          f"ok={res.get('ok')} err={res.get('error')} after={after}")


# ---------------------------------------------------------------- F078
def test_both_review_sources_off_provenance() -> None:
    print("\n== F078: both review sources off never claims a cold-start producer ==")
    tmp = scratch("f078_")
    src = tmp / "source"
    src.mkdir()
    (src / "manuscript-o.md").write_text("# Title\n\nBody.\n", encoding="utf-8")
    root = tmp / "root"
    proc = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup", "--source", str(src),
         "--root", str(root), "--rounds", "1", "--judges", "1", "--integrators", "0",
         "--rewrites", "1", "--no-guided-review", "--no-cold-start-review"],
        capture_output=True, text=True, timeout=180)
    cfg_path = root / "pipeline_config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
    gap = str(cfg.get("guided_review_gap") or "")
    check("F078 setup records the no-review gap, not the cold-start-only one",
          proc.returncode == 0 and "no review source ran" in gap
          and "cold-start review's independent, generic pass is the only" not in gap,
          f"rc={proc.returncode} gap={gap[:120]}")
    ctx = pp.Ctx(root)
    ctx.load()
    report = pp.build_decision_report(
        ctx, [], {"hash_checks": "verified", "pristine_ok": True,
                  "pristine_detail": "ok", "pinned_errors": []}, [],
        {"pin": {}, "stored": {}, "round": 1})
    check("F078 the decision report does not name the cold-start review as producer",
          "only review producer is the COLD-START" not in report
          and "no review source ran" in report,
          [ln for ln in report.splitlines() if "Review provenance" in ln][:1])


# ---------------------------------------------------------------- F080
def test_venue_digest_takes_root_lock() -> None:
    print("\n== F080: the venue digest refresh holds the root lock ==")
    root = scratch("f080_")
    (root / "venue_profiles").mkdir()
    (root / "venue_profiles" / "x.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps(
        {"version": 3, "pipeline": {"modules": {}}, "runs": {}, "rounds": {}}),
        encoding="utf-8")
    entered = []
    real_ctx = pp.Ctx

    class _LockingCtx:
        def __init__(self, *a, **k):
            self.inner = real_ctx(*a, **k)

        @contextlib.contextmanager
        def lock(self, what):
            entered.append(what)
            yield

    try:
        pp.Ctx = _LockingCtx
        changed = pp._refresh_venue_module_digest(root, root / "venue_profiles")
    finally:
        pp.Ctx = real_ctx
    st = json.loads((root / "state.json").read_text())
    check("F080 the state write runs under the root lock",
          changed is True and entered == ["venue-module-digest"],
          f"changed={changed} locks={entered}")
    check("F080 the venue_profiles digest is still recorded",
          "venue_profiles" in (st.get("pipeline", {}).get("modules") or {}))


# ---------------------------------------------------------------- F083
def test_retry_conform_selection() -> None:
    print("\n== F083: retry --runs conform selects the template-first record ==")
    old_plan = pp.round_run_plan

    class _Ctx:
        root = "."
        # retry_targets_for_selection now consults the journal finalization
        # record (F044); the real Ctx always carries `.state`.
        state = {}

        def rounds_count(self):
            return 1

        def round_rec(self, r):
            return {"status": "done"}

        def run(self, rid):
            if rid == pp.TEMPLATE_REWRITE_DIRNAME:
                return {"id": rid, "kind": "template-rewrite", "round": 0,
                        "status": "done"}
            return None

        def runs(self, **k):
            return []

    try:
        pp.round_run_plan = lambda ctx, r: []
        for sel in ("conform", "1:conform"):
            only = pp.parse_only_spec(sel)
            targets, notes = pp.retry_targets_for_selection(_Ctx(), only)
            ids = [t["id"] for t in targets]
            check(f"F083 --runs {sel} resets template_rewrite",
                  ids == [pp.TEMPLATE_REWRITE_DIRNAME]
                  and not any("plans no 'conform'" in n for n in notes),
                  f"ids={ids} notes={notes}")
    finally:
        pp.round_run_plan = old_plan


# ---------------------------------------------------------------- F087
def test_caption_dimensions_independent() -> None:
    print("\n== F087: caption_line and caption_space are independent rules ==")
    fmt = load("w2_fmt_cap", "paper_docx_format.py")
    for label, policy in (("caption_line only", {"caption_line": 240}),
                          ("caption_space only", {"caption_space": 200})):
        d = scratch("f087_")
        pkg = make_docx(d / "cap.docx", para("Figure 1. A caption here."))
        pol = d / "p.json"
        pol.write_text(json.dumps(policy), encoding="utf-8")
        res = fmt.fix_package(pkg, d / "out.docx", fmt.load_policy(str(pol)))
        with zipfile.ZipFile(d / "out.docx") as z:
            xml = z.read("word/document.xml").decode()
        check(f"F087 {label} is applied and the re-scan passes",
              res.get("ok") is True and "<w:spacing" in xml,
              f"ok={res.get('ok')} err={res.get('error')} changes={res.get('changes')}")


# ---------------------------------------------------------------- F099
def test_redline_view_contract() -> None:
    print("\n== F099: accept-all/reject-all reproduce both sides with marks present ==")
    rf = load("w2_redline", ".paper_test/test_redline_fidelity.py")
    d = scratch("f099_")
    cases = {
        "A": ('<w:p><w:r><w:t xml:space="preserve">hello</w:t></w:r>'
              '<w:r><w:br/></w:r></w:p>',
              '<w:p><w:r><w:br/></w:r></w:p>'),
        "B": ('<w:p><w:r><w:br/></w:r></w:p>',
              '<w:p><w:r><w:t xml:space="preserve">hello</w:t></w:r>'
              '<w:r><w:br/></w:r></w:p>'),
        "boundary": ('<w:p><w:r><w:t xml:space="preserve">beta</w:t></w:r>'
                     '<w:r><w:br/></w:r></w:p>',
                     '<w:p><w:r><w:t xml:space="preserve">beta</w:t></w:r>'
                     '<w:r><w:br/><w:t xml:space="preserve">beta beta</w:t></w:r></w:p>'),
    }
    ok = True
    detail = ""
    for label, (bpx, rpx) in cases.items():
        base = d / f"{label}_b.docx"
        rev = d / f"{label}_r.docx"
        out = d / f"{label}_o.docx"
        rf.make_docx(base, [bpx])
        rf.make_docx(rev, [rpx])
        rf.nb.builtin_tracked_changes(base, rev, out)
        _, accept, reject = rf.body_views(out)
        _, _, base_view = rf.body_views(base)
        _, rev_view, _ = rf.body_views(rev)
        if accept != rev_view or reject != base_view:
            ok = False
            detail += f" {label}: accept={accept} rev={rev_view} reject={reject} base={base_view}"
    check("F099 both views keep the live soft break/tab in all shapes", ok, detail)


# ---------------------------------------------------------------- F100
def test_convert_corpus_drops_deleted_text() -> None:
    print("\n== F100: w:t inside a tracked deletion is not corpus text ==")
    cc = load("w2_cc", "paper-skills/paper-review/scripts/convert_corpus.py")
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<w:document xmlns:w="{ns}"><w:body>'
           '<w:p><w:r><w:t>Visible sentence stays.</w:t></w:r>'
           '<w:del w:id="1"><w:r><w:t>secret deleted text</w:t></w:r></w:del></w:p>'
           '</w:body></w:document>')
    lines, notes = cc.docx_part_to_lines(xml)
    check("F100 the deleted sentence is absent from the converted corpus",
          lines == ["Visible sentence stays."], str(lines))
    check("F100 the deletion is still recorded as a note",
          any("tracked-deletion" in n for n in notes), str(notes))


# ---------------------------------------------------------------- F110
def test_render_output_bounded_while_running() -> None:
    print("\n== F110: a flooding renderer is killed at the cap, not after exit ==")
    cap = pp.MAX_TOOL_OUTPUT_BYTES
    pp.MAX_TOOL_OUTPUT_BYTES = 1024 * 1024
    try:
        t0 = time.time()
        raised = False
        try:
            pp._run_render_subprocess(
                [sys.executable, "-c", 'import sys; sys.stdout.write("x"*(40*1024*1024))'],
                timeout=60)
        except pp.ToolOutputOverBudget:
            raised = True
        elapsed = time.time() - t0
        check("F110 the over-budget renderer is refused", raised)
        check("F110 it is stopped well before the 60 s timeout", elapsed < 20,
              f"{elapsed:.2f}s")
        r = pp._run_render_subprocess(
            [sys.executable, "-c", 'print("hello render")'], timeout=30)
        check("F110 a normal render still returns its output",
              r.returncode == 0 and r.stdout.strip() == "hello render")
    finally:
        pp.MAX_TOOL_OUTPUT_BYTES = cap


# ---------------------------------------------------------------- F122
def test_prune_round_zero() -> None:
    print("\n== F122: prune reclaims the completed template-first sandbox ==")
    root = scratch("f122_")
    sb = root / "template_rewrite"
    sb.mkdir()
    (sb / "x.txt").write_text("hello", encoding="utf-8")
    (root / "runs").mkdir()

    class _Ctx:
        def __init__(self):
            self.root = root
            self.reports_dir = root / "reports"

        def rounds_count(self):
            return 1

        def runs(self):
            return [{"id": "template_rewrite", "kind": "template-rewrite",
                     "round": 0, "status": "done"}]

        def sandbox_of(self, rec):
            return sb

        @property
        def runs_dir(self):
            return root / "runs"

        def round_get(self, r):
            return {}

        def round_rec(self, r):
            return {"status": "pending"}

        def run(self, rid):
            return {"id": rid, "kind": "template-rewrite", "round": 0, "status": "done"}

        def save_state(self):
            pass

    class _Args:
        yes = False

    args = _Args()
    args.keep_latest = 0
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        pp._cmd_prune_locked(_Ctx(), args)
    text = out.getvalue()
    check("F122 --keep-latest 0 lists the round-0 template sandbox for pruning",
          "template_rewrite" in text and "not complete" not in text, text[:600])
    args.keep_latest = 1
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        pp._cmd_prune_locked(_Ctx(), args)
    check("F122 keeping a round keeps the template sandbox",
          "template_rewrite" not in out.getvalue().split("nothing to prune.")[0]
          or "nothing to prune" in out.getvalue(), out.getvalue()[:300])


# ---------------------------------------------------------------- F128
def test_pdftotext_output_bounded() -> None:
    print("\n== F128: convert_corpus bounds pdftotext output ==")
    cc = load("w2_cc_pdf", "paper-skills/paper-review/scripts/convert_corpus.py")
    d = scratch("f128_")
    bindir = d / "bin"
    bindir.mkdir()
    fake = bindir / "pdftotext"
    fake.write_text('#!/usr/bin/env python3\nimport sys\n'
                    'sys.stdout.write("x"*(40*1024*1024))\n')
    fake.chmod(0o755)
    old_path = os.environ.get("PATH", "")
    cap = cc.MAX_TOOL_OUTPUT_BYTES
    cc.MAX_TOOL_OUTPUT_BYTES = 1024 * 1024
    os.environ["PATH"] = str(bindir) + os.pathsep + old_path
    try:
        text, notes = cc.pdf_to_text(str(d / "x.pdf"))
    finally:
        os.environ["PATH"] = old_path
        cc.MAX_TOOL_OUTPUT_BYTES = cap
    check("F128 an over-budget pdftotext is reported as a conversion gap",
          text == "" and any("over-budget" in n for n in notes), str(notes))


# ---------------------------------------------------------------- F009
def test_mcp_cleanup_never_deletes_outside_file() -> None:
    print("\n== F009: MCP cleanup never deletes a pre-existing outside file ==")
    helpers = load("w2_mcp", ".paper_test/test_fix_bugs_20261125_F.py")
    tmp = helpers.scratch("f009_")
    try:
        area = helpers.mcp_area(tmp, "compare")
        allowed = tmp / "allowed"
        outside = tmp / "outside"
        (allowed / "out").mkdir(parents=True)
        outside.mkdir()
        victim = outside / "redline.docx"
        victim.write_text("PRE-EXISTING")
        args = tmp / "args.txt"
        fake = helpers.fake_script(
            tmp / "fake.sh",
            'out="$3"\nd="$(dirname -- "$out")"\n'
            'mv -- "$d" "$d-moved"\nln -s -- "$OUTSIDE" "$d"\n'
            'printf NEW > "$out"\nexit 0\n')
        orig = allowed / "a.docx"
        rev = allowed / "b.docx"
        orig.write_text("x")
        rev.write_text("y")
        out = allowed / "out" / "redline.docx"
        runner = helpers.harness_script(
            area, "compare", {"originalPath": str(orig), "revisedPath": str(rev),
                              "outputPath": str(out)})
        env = dict(os.environ, DOCXCOMPARE_SH=str(fake), ARGS_FILE=str(args),
                   OUTSIDE=str(outside), DOCX_MCP_ALLOWED_ROOTS=str(allowed))
        proc = helpers.run(["node", runner], cwd=area, env=env)
        res = {}
        with contextlib.suppress(Exception):
            res = json.loads(proc.stdout.strip().splitlines()[-1])
        # F028's fix gives the child a private, read-only-rooted staging path:
        # the fake script can no longer rename it, so the write lands in the
        # stage and is installed to the allowed output; a refusal is also
        # acceptable, but the outside file must be byte-identical either way.
        check("F009 the staging swap cannot overwrite the pre-existing outside file",
              proc.returncode == 0 and victim.read_text() == "PRE-EXISTING"
              and (res.get("isError") is True or out.read_text() == "NEW"),
              f"res={res} exists={victim.exists()} victim={victim.read_text()!r}")
    finally:
        helpers.cleanup()


# ---------------------------------------------------------------- F006
def test_credential_refusal_not_retried() -> None:
    print("\n== F006: a credential refusal spends no retry budget ==")
    base = scratch("f006_")
    src = base / "source"
    src.mkdir()
    (src / "manuscript-o.md").write_text("# Title\n\nBody.\n", encoding="utf-8")
    fail = base / "fail.sh"
    fail.write_text('#!/bin/sh\necho "llm-deepseek: MISSING_CREDENTIAL: no API key" >&2\n'
                    'exit 7\n')
    fail.chmod(0o755)
    root = base / "root"
    setup = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup", "--source", str(src),
         "--root", str(root), "--rounds", "1", "--judges", "1", "--integrators", "0",
         "--rewrites", "1", "--no-guided-review", "--no-cold-start-review"],
        capture_output=True, text=True, timeout=180)
    cmd = json.dumps(["/bin/sh", str(fail)])
    run = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "run", "--root", str(root),
         "--only", "1:rewrite", "--agent-cmd", cmd, "--retries", "2",
         "--retry-backoff", "0", "--timeout", "30"],
        capture_output=True, text=True, timeout=180)
    out = run.stdout + run.stderr
    check("F006 the stage fails without spending the retry budget",
          setup.returncode == 0 and run.returncode == 3
          and "0 of 3 attempt(s) spent" in out, out[-500:])
    check("F006 only one agent launch is made", "1 full launch(es)" in out, out[-400:])


def main() -> int:
    test_decision_report_keeps_notes()
    test_qwen_require_tools_env()
    test_rewrite_prompt_has_no_repair_rule()
    test_sectpr_change_titlepg()
    test_both_review_sources_off_provenance()
    test_venue_digest_takes_root_lock()
    test_retry_conform_selection()
    test_caption_dimensions_independent()
    test_redline_view_contract()
    test_convert_corpus_drops_deleted_text()
    test_render_output_bounded_while_running()
    test_prune_round_zero()
    test_pdftotext_output_bounded()
    test_mcp_cleanup_never_deletes_outside_file()
    test_credential_refusal_not_retried()
    for d in TMP:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
