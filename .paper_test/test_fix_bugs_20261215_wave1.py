#!/usr/bin/env python3
"""Fix-bugs wave 1 regressions for run 20261215-015538.

Each check pins one re-validated candidate from the verified findings folder.
Run:  python3 .paper_test/test_fix_bugs_20261215_wave1.py
"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
PROFILE_STUB = WS / ".paper_test" / "profile_build_stub.py"
GENERIC = WS / "venue_profiles" / "generic.json"
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb1215_pp", PIPELINE)


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1215_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER_")}
    env.setdefault("TMPDIR", str(scratch("fb1215env_")))
    env.update(extra)
    return env


def _cli(*args, env=None, timeout=300):
    return subprocess.run([sys.executable, str(PIPELINE), *args],
                          cwd=str(WS), capture_output=True, text=True,
                          timeout=timeout, env=env or _env())


def _source(tmp: Path):
    src = tmp / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "main.md").write_text(
        "# A study\n\n## Abstract\n\nWe study a journal-targeted manuscript.\n",
        encoding="utf-8")
    return src


def _infer_stub(path: Path, venue: str, journal: str, article_type: str):
    path.write_text(
        "import json, pathlib, sys\n"
        "sb = pathlib.Path.cwd()\n"
        "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
        "if 'AUDITOR' in prompt:\n"
        "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
        "    raise SystemExit(0)\n"
        "(sb / 'config').mkdir(exist_ok=True)\n"
        "(sb / 'config' / 'venue.json').write_text(json.dumps({\n"
        f"  'venue': {venue!r}, 'journal': {journal!r}, "
        f"'article_type': {article_type!r}, 'confidence': 'high',\n"
        "  'reason': 'stub answer'}))\n",
        encoding="utf-8")


def _setup(tmp: Path, stub: Path, *extra, env_extra=None):
    src = _source(tmp)
    env = _env(PAPER_INFER_AGENT_CMD=json.dumps([sys.executable, str(stub)]))
    if env_extra:
        env.update(env_extra)
    return _cli("setup", "--source", str(src), "--root", str(tmp / "root"),
                "--rounds", "1", "--judges", "1", *extra, env=env)


def _cfg(tmp: Path):
    return json.loads((tmp / "root" / "pipeline_config.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ F01/F05/F06/F31
def test_setup_inference_profiles():
    print("\n== F01/F05/F06/F31: setup inference profile/article-type resolution ==")
    # F05: a shipped-profile article type survives the inferred-journal remap.
    tmp = scratch("fb1215_f05_")
    stub = tmp / "infer.py"
    _infer_stub(stub, "generic", "Frontiers in Immunology", "review")
    proc = _setup(tmp, stub, "--profile-agent-cmd", json.dumps(["/bin/false"]))
    cfg = _cfg(tmp)
    check("F05 setup succeeds", proc.returncode == 0, (proc.stdout + proc.stderr)[-300:])
    check("F05 inferred journal selects the shipped profile",
          cfg.get("venue") == "frontiers-in-immunology", cfg.get("venue"))
    check("F05 valid inferred article type is kept",
          cfg.get("article_type") == "review"
          and cfg.get("article_type_source") == "auto-infer",
          (cfg.get("article_type"), cfg.get("article_type_source")))

    # F31: an unknown inferred article type is a failed inference, not a default.
    # In the three-stage flow the article type is selected by the second
    # config-fill against the venue's real types; an invalid answer is refused
    # and no root/default is accepted from it.
    tmp = scratch("fb1215_f31_")
    stub = tmp / "infer.py"
    _infer_stub(stub, "generic", "Journal of Nowhere", "made-up")
    proc = _setup(tmp, stub, "--auto-journal", "off")
    cfg = _cfg(tmp) if (tmp / "root" / "pipeline_config.json").is_file() else {}
    out = proc.stdout + proc.stderr
    check("F31 unknown inferred article type fails the article-type fill",
          proc.returncode != 0 and "article-type decision" in out and "made-up" in out
          and "not one of" in out and "No unaudited profile default" in out, out[-600:])
    check("F31 does not accept an article-type default from the failed fill",
          not cfg and not (tmp / "root" / "pipeline_config.json").is_file(), cfg)

    # F06: a malformed inferred journal is validated before any profile build.
    tmp = scratch("fb1215_f06_")
    stub = tmp / "infer.py"
    _infer_stub(stub, "generic", "Bad\nJournal", "article")
    proc = _setup(tmp, stub,
                  "--profile-agent-cmd", json.dumps([sys.executable, str(PROFILE_STUB),
                                                     str(GENERIC)]))
    out = proc.stdout + proc.stderr
    check("F06 malformed inferred journal is refused",
          proc.returncode != 0 and "journal name must be one line" in out, out[-400:])
    check("F06 no profile build was launched",
          "[setup] profile build:" not in out and "[add-venue]" not in out, out[-400:])
    check("F06 one validation diagnostic is emitted",
          out.count("ERROR: the journal name must be one line") == 1,
          out.count("ERROR: the journal name must be one line"))

    # F01: --force-rebuild-profile rebuilds a matched inferred profile.
    tmp = scratch("fb1215_f01_")
    template = json.loads(GENERIC.read_text(encoding="utf-8"))
    template.setdefault("article_types", []).append({"id": "review", "label": "Review"})
    tpl = tmp / "template.json"
    tpl.write_text(json.dumps(template), encoding="utf-8")
    stub = tmp / "infer.py"
    _infer_stub(stub, "generic", "Frontiers in Immunology", "review")
    proc = _setup(tmp, stub,
                  "--force-rebuild-profile",
                  "--profile-agent-cmd", json.dumps([sys.executable, str(PROFILE_STUB),
                                                     str(tpl)]))
    cfg = _cfg(tmp)
    out = proc.stdout + proc.stderr
    check("F01 forced rebuild succeeds", proc.returncode == 0, out[-400:])
    check("F01 matched inferred profile is rebuilt, not reused",
          cfg.get("venue") == "frontiers-in-immunology"
          and cfg.get("venue_source") == "setup-build"
          and (tmp / "root" / "venue_profiles" / "frontiers-in-immunology.json").is_file(),
          cfg)
    check("F01 rebuilt profile bytes are the authored ones",
          json.loads((tmp / "root" / "venue_profiles" /
                      "frontiers-in-immunology.json").read_text(encoding="utf-8")
                     ).get("label") == "Scientific Reports",
          (tmp / "root" / "venue_profiles" / "frontiers-in-immunology.json"))

    # F01: contradictory force-rebuild + no-build flags are refused on this path.
    tmp = scratch("fb1215_f01c_")
    stub = tmp / "infer.py"
    _infer_stub(stub, "generic", "Frontiers in Immunology", "review")
    proc = _setup(tmp, stub, "--force-rebuild-profile", "--no-build-profile",
                  "--profile-agent-cmd", json.dumps(["/bin/false"]))
    out = proc.stdout + proc.stderr
    check("F01 contradictory flags exit 2 on the inferred path",
          proc.returncode == 2 and "contradict each other" in out, out[-300:])


# ------------------------------------------------------------------ F07
def test_revision_token_urls():
    print("\n== F07: revision-token normalization preserves balanced-parenthesis URLs ==")
    script = _load("fb1215_rtok",
                   WS / "paper-skills" / "paper-revise" / "scripts" / "revision_token.py")
    raw = b"https://example.org/wiki/Foo_(x)/bar-0x0123456789ab"
    got_pipe = pp._normalize_version_refs(raw, [])
    got_script = script.content_token_free(raw, [])
    check("F07 pipeline keeps the URL and its token",
          got_pipe == raw, got_pipe)
    check("F07 script keeps the URL and its token",
          got_script == raw, got_script)
    trailing = b"See https://example.org/x) and https://e.org/a-0x0123456789ab."
    expected = b"See https://example.org/x) and https://e.org/a-0x0123456789ab."
    check("F07 unmatched closing parenthesis still ends the URL",
          pp._normalize_version_refs(trailing, []) == expected
          and script.content_token_free(trailing, []) == expected,
          (pp._normalize_version_refs(trailing, []),
           script.content_token_free(trailing, [])))


# ------------------------------------------------------------------ F10
def test_repair_repeated_token_alignment():
    print("\n== F10: pure-insertion quotes beside repeated tokens are accepted ==")
    fixtures = [("method.", "method improved method.", "improved method"),
                ("a.", "a b a.", "b a"),
                ("the result.", "the new the result.", "new the")]
    for i, (pre, post, quote) in enumerate(fixtures):
        d = scratch(f"fb1215_f10_{i}_")
        (d / "pre").mkdir()
        (d / "cur").mkdir()
        (d / "pre" / "doc.txt").write_text(pre, encoding="utf-8")
        (d / "cur" / "doc.txt").write_text(post, encoding="utf-8")
        check(f"F10 ledger quote covers fixture {i}",
              pp._repair_spans_cover(d / "pre", d / "cur", "doc.txt",
                                     [("", quote)]) is None,
              pp._repair_spans_cover(d / "pre", d / "cur", "doc.txt", [("", quote)]))
        check(f"F10 pure-row validator accepts fixture {i}",
              pp._repair_pure_rows_cover(d / "pre", d / "cur", "doc.txt",
                                         [("", quote, "")]) is None,
              pp._repair_pure_rows_cover(d / "pre", d / "cur", "doc.txt",
                                         [("", quote, "")]))
    d = scratch("fb1215_f10x_")
    (d / "pre").mkdir(); (d / "cur").mkdir()
    (d / "pre" / "doc.txt").write_text("method.", encoding="utf-8")
    (d / "cur" / "doc.txt").write_text("method improved method. EXTRA",
                                       encoding="utf-8")
    check("F10 extra inserted text is still refused",
          bool(pp._repair_spans_cover(d / "pre", d / "cur", "doc.txt",
                                      [("", "improved method")]))
          and bool(pp._repair_pure_rows_cover(d / "pre", d / "cur", "doc.txt",
                                              [("", "improved method", "")])))


# ------------------------------------------------------------------ F11
def test_retry_budget_attempt_counts():
    print("\n== F11: retry attempts count this failure, not the previous one ==")

    def run_session(name, policy, failures):
        tmp = scratch(f"fb1215_f11_{name}_")
        session = tmp / "writer"
        calls = []
        real = pp._execute_attempt_raw

        def fake(sb, rec, cmd, timeout, *a, **k):
            n = len(calls) + 1
            calls.append(n)
            if n <= failures:
                return {"rc": 1, "dur": 0.1, "error": "llm endpoint connection refused",
                        "log": None}
            return {"rc": 0, "dur": 0.1, "error": None, "log": None}

        pp._execute_attempt_raw = fake
        try:
            try:
                pp._write_session(
                    session,
                    {"id": "x", "round": 1,
                     "write_retry_policy": {"retries": policy[0],
                                            "harness_retries": policy[1],
                                            "retry_backoff": 0,
                                            "retry_backoff_max": 0}},
                    ["true"], 10, "prompt", "write-audit",
                    lambda s: None, lambda s, guard: ("ok", {}))
                error = ""
            except ValueError as exc:
                error = str(exc)
        finally:
            pp._execute_attempt_raw = real
        return calls, error, tmp / "writer"

    calls, error, _ = run_session("default", (2, 6), 99)
    check("F11 default harness failure yields 7 attempts",
          len(calls) == 7 and "exhausted 7 attempt(s)" in error,
          (len(calls), error[:160]))
    calls2, error2, session2 = run_session("explicit", (1, 1), 99)
    check("F11 explicit retries=1 yields 2 attempts",
          len(calls2) == 2 and "exhausted 2 attempt(s)" in error2,
          (len(calls2), error2[:160]))
    archived = sorted(p.name for p in session2.parent.iterdir()
                      if p.name.startswith("writer_try") and p.name.endswith("_failed"))
    check("F11 explicit retries=1 archives 2 failed attempts", len(archived) == 2, archived)


# ------------------------------------------------------------------ F12/F15
def test_unicode_digits():
    print("\n== F12/F15: Unicode superscript digits never crash int() readers ==")
    check("F12 nat_key accepts U+00B2", isinstance(pp.nat_key("²"), list))
    check("F12 _category2_count treats U+00B2 as non-category",
          pp._category2_count([{"category": "²"}]) == 0)
    check("F12 default_template_package_source skips U+00B2 round key",
          pp.default_template_package_source(
              SimpleNamespace(root=scratch("fb1215_f12r_"),
                              state={"rounds": {"²": {}, "1": {}}})) is None)
    # p07 scoped findings: category '²' is reported, not int()-crashed.
    sb = scratch("fb1215_f12p07_")
    (sb / "guided_review").mkdir(parents=True)
    (sb / "guided_review" / "findings.json").write_text(json.dumps({
        "findings": [{
            "id": "JF-001", "check": "JF", "concern": "C1", "severity": "minor",
            "category": "²", "status": "resolvable", "location": "p1",
            "evidence": "quote"}]}), encoding="utf-8")
    errs, _warns, _counts = pp.concerns_finding_list_problems(
        sb, {"concerns": [{"id": "C1", "disposition": "to-fix", "quote": "quote"}]})
    check("F12 scoped finding category U+00B2 is reported",
          any("must be 0" in str(e) for e in errs), errs)
    # p22 audit adds row with category '²'.
    p22_errs = pp.audit_artifact_problems({
        "dispositions": [], "counts": {},
        "adds": [{"id": "AU-1", "location": "p1", "evidence": "12345678",
                  "problem": "a sufficiently long problem description",
                  "severity": "Critical", "category": "²", "check": "M1"}]},
        [], base_dir=None)
    check("F12 audit-add category U+00B2 is reported",
          any("category must be an integer" in e for e in p22_errs), p22_errs)
    # p24 coverage examined '²'.
    p24_errs = pp._coverage_problems(
        [{"file": "feedback.txt", "examined": "²",
          "note": "checked the full feedback text carefully"}],
        ["feedback.txt"], "audit.json")
    check("F12 coverage examined U+00B2 is reported",
          any("positive integer" in e for e in p24_errs), p24_errs)
    # DOCX postcheck helpers with a U+00B2 size/grid value.
    docx = _load("fb1215_docx", WS / "paper_docx_format.py")
    check("F12 DOCX _run_sizes ignores U+00B2",
          docx._run_sizes('<w:r><w:rPr><w:sz w:val="²"/></w:rPr></w:r>') == [])
    check("F12 DOCX _cell_font_pt ignores U+00B2",
          isinstance(docx._cell_font_pt({}, '<w:r><w:rPr><w:sz w:val="²"/></w:rPr></w:r>'),
                     float))
    check("F12 DOCX _table_grid_widths ignores U+00B2",
          docx._table_grid_widths(
              '<w:tbl><w:tblGrid><w:gridCol w:w="²"/></w:tblGrid></w:tbl>') == [])
    # pairwise_scores U+00B2 round label.
    pws = _load("fb1215_pws", WS / "pairwise_scores.py")
    check("F15 pairwise sheet_tab accepts U+00B2 round label",
          isinstance(pws.sheet_tab("stem", "²", set()), str))
    check("F15 pairwise round sort key treats U+00B2 as text",
          pws._round_sort_key("²") == (1, "²"))
    check("F15 pairwise sorted rounds do not crash",
          sorted(["²", "1", "all"], key=pws._round_sort_key) == ["1", "all", "²"])


# ------------------------------------------------------------------ F16
def test_infer_agent_env_json():
    print("\n== F16: malformed inference-agent env is a usage error ==")
    old_inf = os.environ.get("PAPER_INFER_AGENT_CMD")
    old_agent = os.environ.get("PAPER_AGENT_CMD")
    try:
        os.environ["PAPER_INFER_AGENT_CMD"] = "not-json"
        os.environ.pop("PAPER_AGENT_CMD", None)
        code = None
        errbuf = io.StringIO()
        try:
            with redirect_stderr(errbuf):
                pp._inference_agent_cmd(SimpleNamespace(infer_agent_cmd=None))
        except SystemExit as exc:
            code = exc.code
        msg = errbuf.getvalue()
        check("F16 malformed PAPER_INFER_AGENT_CMD exits 2",
              code == 2 and "PAPER_INFER_AGENT_CMD must be a JSON argv list" in msg,
              (code, msg))
        os.environ["PAPER_INFER_AGENT_CMD"] = json.dumps(["my-agent", "--x"])
        got = pp._inference_agent_cmd(SimpleNamespace(infer_agent_cmd=None))
        check("F16 valid env argv is still used", got == ["my-agent", "--x"], got)
    finally:
        if old_inf is None:
            os.environ.pop("PAPER_INFER_AGENT_CMD", None)
        else:
            os.environ["PAPER_INFER_AGENT_CMD"] = old_inf
        if old_agent is None:
            os.environ.pop("PAPER_AGENT_CMD", None)
        else:
            os.environ["PAPER_AGENT_CMD"] = old_agent


# ------------------------------------------------------------------ F20
def test_directory_readme_contract():
    print("\n== F20: README-DIRECTORY-STRUCTURE.md contract is consistent ==")
    d = scratch("fb1215_f20_")
    text = pp.directory_structure_readme_text(d, "ctx")
    check("F20 generated text no longer calls itself never submitted",
          "This file is READ-ONLY and is never submitted" not in text
          and "directory manifest" in text.lower()
          and "not a submitted manuscript" in text.lower(), text[:400])
    problem = pp.add_submission_directory_readme(d)
    check("F20 publication still writes the required manifest",
          problem == "" and (d / pp.DIRECTORY_README_NAME).is_file(), problem)
    policy = (WS / "docs" / "agent-policy" / "coverage-and-delivery.md").read_text(
        encoding="utf-8")
    check("F20 delivery policy names the directory-manifest exception",
          "README-DIRECTORY-STRUCTURE.md" in policy
          and "required bookkeeping file" in policy, policy[-400:])


# ------------------------------------------------------------------ F22
def test_empty_guideline_directive():
    print("\n== F22: empty separated ignore/tolerate lines are malformed problems ==")
    parsed = pp.parse_paper_refine_guideline("ignore:\ntolerate:\n")
    check("F22 empty directives produce two line-numbered problems",
          len(parsed["problems"]) == 2
          and all("missing a target" in p for p in parsed["problems"])
          and parsed["directives"] == [], parsed)
    check("F22 normal directives still parse",
          len(pp.parse_paper_refine_guideline("ignore: F-002\n")["directives"]) == 1)
    check("F22 unseparated prose is still prose",
          pp.parse_paper_refine_guideline("ignore this paragraph\n")
          == {"directives": [], "problems": [], "settings": {}})


# ------------------------------------------------------------------ F24/F26
def test_author_tokens_and_gate():
    print("\n== F24/F26: author tokens are safe and the residual gate honours them ==")
    check("F24 quote/backslash tokens are rejected",
          pp.normalize_author_tokens(['A" B', "C\\D"]) == [],
          pp.normalize_author_tokens(['A" B', "C\\D"]))
    check("F24 valid tokens survive alongside invalid ones",
          pp.normalize_author_tokens(["TODO_AUTHOR", 'A" B']) == ["TODO_AUTHOR"])
    check("F24 rule cannot emit malformed quoted tokens",
          pp.author_placeholder_rule(['A" B', "C\\D"]) == "",
          pp.author_placeholder_rule(['A" B', "C\\D"]))

    d = scratch("fb1215_f26_")
    (d / "main.md").write_text("[AUTHOR-TO-COMPLETE: name]\n", encoding="utf-8")
    check("F26 hyphenated default marker is scanned in strict mode",
          pp.scan_placeholders_in_sources([(d, "", ())])["count"] == 1)
    check("F26 hyphenated marker normalizes to canonical",
          pp.normalize_handoff_markers("[AUTHOR-TO-COMPLETE: x]")
          == "[AUTHOR_TO_COMPLETE: x]")
    c = scratch("fb1215_f26c_")
    (c / "main.md").write_text("TODO_AUTHOR: fill\n", encoding="utf-8")
    check("F26 configured custom token is scanned",
          pp.scan_placeholders_in_sources(
              [(c, "", ())], author_tokens=["TODO_AUTHOR"])["count"] == 1)

    canonical = scratch("fb1215_f26g_")
    (canonical / "main.md").write_text("[AUTHOR_TO_COMPLETE: name]\n", encoding="utf-8")
    ctx = SimpleNamespace(cfg={"author_to_complete": "readme",
                               "author_tokens": ["AUTHOR_TO_COMPLETE"]},
                          state={}, root=canonical)
    errs, warns = [], []
    rep = pp.placeholder_residual_report(ctx, canonical, [(canonical, "", ())],
                                         "test", True, errs, warns)
    check("F26 tolerated canonical marker passes the residual gate",
          errs == [] and rep.get("residual_handoff_markers") == 0
          and rep.get("handoff_markers") == 1, (errs, rep))
    ctx_custom = SimpleNamespace(cfg={"author_to_complete": "readme",
                                      "author_tokens": ["TODO_AUTHOR"]},
                                 state={}, root=c)
    errs2, warns2 = [], []
    rep2 = pp.placeholder_residual_report(ctx_custom, c, [(c, "", ())],
                                          "test", True, errs2, warns2)
    check("F26 tolerated custom marker passes the residual gate",
          errs2 == [] and rep2.get("residual_handoff_markers") == 0
          and rep2.get("handoff_markers_tolerated") == 1, (errs2, rep2))
    ctx_strict = SimpleNamespace(cfg={"author_to_complete": "readme"}, state={}, root=canonical)
    errs3, warns3 = [], []
    pp.placeholder_residual_report(ctx_strict, canonical, [(canonical, "", ())],
                                   "test", True, errs3, warns3)
    check("F26 non-tolerated canonical marker still gates", bool(errs3), errs3)


# ------------------------------------------------------------------ F26 / R01
def test_tolerated_markers_do_not_gate_decide():
    print("\n== F26/R01: tolerated markers do not become decide residuals ==")
    base = scratch("fb1215_r01_")

    def _collect(doc: Path, cfg: dict, sb: Path = None):
        sb = sb or base
        ctx = SimpleNamespace(cfg=cfg, state={}, root=base)
        errs, warns = [], []
        rep = pp.placeholder_residual_report(ctx, sb, [(doc, "", ())], "test",
                                             True, errs, warns)
        ctx.state = {"runs": {"r1_a2_revise": {
            "id": "r1_a2_revise", "kind": "revise", "status": "done",
            "residual": rep}}}
        return rep, errs, pp.collect_residuals(ctx)

    doc = base / "tol"
    doc.mkdir()
    (doc / "main.md").write_text("[AUTHOR_TO_COMPLETE: name]\n", encoding="utf-8")
    tol_cfg = {"author_to_complete": "readme",
               "author_tokens": ["AUTHOR_TO_COMPLETE"]}
    rep, errs, res = _collect(doc, tol_cfg)
    check("R01 stage report keeps the tolerated marker diagnostic",
          errs == [] and rep.get("handoff_markers") == 1
          and rep.get("residual_handoff_markers") == 0, (errs, rep))
    check("R01 tolerated marker is not a collect_residuals gating item",
          res.get("gating") == [], res.get("gating"))
    _rep_strict, _errs_strict, res_strict = _collect(
        doc, {"author_to_complete": "readme"})
    check("R01 non-tolerated marker still gates in collect_residuals",
          any("hand-off marker(s)" in it and "searchable" not in it
              for it in (res_strict.get("gating") or []))
          and any("searchable hand-off marker(s)" in it
                  for it in (res_strict.get("gating") or [])),
          res_strict.get("gating"))

    ans = base / "ans"
    ans.mkdir()
    (ans / "main.md").write_text("[AUTHOR_TO_COMPLETE: DOI]\n", encoding="utf-8")
    (ans / "work").mkdir()
    (ans / "work" / "PLACEHOLDER_LOOKUP.md").write_text(
        "| kind | query | verdict |\n| --- | --- | --- |\n"
        "| doi | DOI | found |\n", encoding="utf-8")
    rep_a, errs_a, res_a = _collect(ans, tol_cfg, sb=ans)
    check("R01 tolerated answerable marker is not a collect_residuals gate",
          errs_a == [] and rep_a.get("answerable_placeholders") == 1
          and res_a.get("gating") == [], (errs_a, rep_a, res_a.get("gating")))
    _rep_as, _errs_as, res_as = _collect(ans, {"author_to_complete": "readme"}, sb=ans)
    check("R01 non-tolerated answerable marker still gates",
          any("lookup engine answered" in it
              for it in (res_as.get("gating") or [])), res_as.get("gating"))


# ------------------------------------------------------------------ F29
def test_proxy_error_encoding_header():
    print("\n== F29: prep proxy forwards Content-Encoding on error responses ==")
    router = _load("fb1215_router", WS / "paper_model_agent.py")
    payload = b'{"error":{"message":"rate limited"}}'
    gz = gzip.compress(payload)

    class Upstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(gz)))
            self.end_headers()
            self.wfile.write(gz)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base, err = router.start_prep_proxy(
            f"http://127.0.0.1:{srv.server_address[1]}/v1", {"temperature": 0.1})
        check("F29 proxy starts", bool(base) and not err, err)
        import urllib.parse
        _u = urllib.parse.urlsplit(base)
        conn = http.client.HTTPConnection(_u.hostname, _u.port, timeout=20)
        conn.request("POST", "/chat/completions",
                     body=json.dumps({"model": "m", "messages": []}),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        check("F29 status 429 is preserved", resp.status == 429, resp.status)
        check("F29 Content-Encoding: gzip is forwarded",
              (resp.getheader("Content-Encoding") or "").lower() == "gzip",
              resp.getheader("Content-Encoding"))
        check("F29 error body stays decodable",
              gzip.decompress(body) == payload, body[:80])
    finally:
        router.stop_prep_proxy()
        srv.shutdown()


# ------------------------------------------------------------------ F32
def test_submission_zip_symlinked_parent():
    print("\n== F32: write_submission_zip refuses a symlinked parent directory ==")
    base = scratch("fb1215_f32_")
    pkg = base / "pkg"
    outside = base / "outside"
    (pkg / "submission").mkdir(parents=True)
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRET", encoding="utf-8")
    os.symlink(outside, pkg / "submission_dir")
    # A submitted-looking path reached through a symlinked parent.
    os.symlink(outside, pkg / "submission2")
    # Replace the real submission dir with a symlink to outside.
    shutil.rmtree(pkg / "submission")
    os.symlink(outside, pkg / "submission")
    z = pkg / "out.zip"
    res = pp.write_submission_zip(pkg, z, ["submission/secret.txt"])
    check("F32 symlinked parent file is not archived",
          not res.get("ok") and not z.exists(), res)
    # A legitimate submitted file still archives.
    pkg2 = base / "pkg2"
    (pkg2 / "submission").mkdir(parents=True)
    (pkg2 / "submission" / "main.txt").write_text("ok", encoding="utf-8")
    z2 = pkg2 / "good.zip"
    res2 = pp.write_submission_zip(pkg2, z2, ["submission/main.txt"])
    check("F32 a real submitted file still archives",
          res2.get("ok") and zipfile.ZipFile(z2).namelist() == ["submission/main.txt"],
          res2)


# ------------------------------------------------------------------ F33
def test_default_venue_docs():
    print("\n== F33: legacy venue fallback is documented consistently ==")
    policy = (WS / "docs" / "agent-policy" / "evidence-and-selection.md").read_text(
        encoding="utf-8")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    check("F33 policy names the legacy-root exception",
          "legacy root" in policy and "backward-compatibility exception" in policy)
    check("F33 README names the legacy-root exception",
          "legacy root" in readme and "nature-biotechnology" in readme)
    check("F33 legacy runtime behaviour is unchanged",
          pp.venue_id_of({}) == pp.DEFAULT_VENUE == "nature-biotechnology",
          pp.venue_id_of({}))


# ------------------------------------------------------------------ F35
def test_non_latin_venue_ids():
    print("\n== F35: distinct non-Latin venue names get distinct ids ==")
    a = pp.venue_id_from_text("科学通报")
    b = pp.venue_id_from_text("自然杂志")
    check("F35 non-Latin ids are distinct and not the reserved fallback",
          a != b and a != "venue" and b != "venue", (a, b))
    check("F35 ids remain valid venue slugs",
          bool(pp.VENUE_ID_RE.match(a)) and bool(pp.VENUE_ID_RE.match(b)), (a, b))
    check("F35 empty/unusable still falls back to venue",
          pp.venue_id_from_text("") == "venue" and pp.venue_id_from_text("!!!") == "venue")


# ------------------------------------------------------------------ F36
def test_guideline_non_regular():
    print("\n== F36: loader and ensure both refuse a non-regular guideline ==")
    d = scratch("fb1215_f36_")
    (d / pp.README_AUTHOR_INSTRUCTION_NAME).mkdir()
    ctx = SimpleNamespace(pristine=d, state={})
    loaded = pp.load_paper_refine_guideline(ctx)
    check("F36 directory guideline is reported, not silently absent",
          loaded.get("found") is True and loaded.get("problems")
          and "not a regular file" in loaded["problems"][0], loaded)
    ensured = pp.ensure_paper_refine_guideline(ctx, create=True)
    check("F36 ensure still refuses the same path",
          ensured.get("action") == "refused", ensured)
    if hasattr(os, "mkfifo"):
        d2 = scratch("fb1215_f36f_")
        os.mkfifo(d2 / pp.README_AUTHOR_INSTRUCTION_NAME)
        loaded2 = pp.load_paper_refine_guideline(SimpleNamespace(pristine=d2, state={}))
        check("F36 FIFO guideline is reported, not silently absent",
              loaded2.get("found") is True and loaded2.get("problems")
              and "not a regular file" in loaded2["problems"][0], loaded2)


# ------------------------------------------------------------------ F37
def test_add_venue_symlink_staging():
    print("\n== F37: add-venue refuses a symlinked .add-venue staging root ==")
    base = scratch("fb1215_f37_")
    store = base / "store"
    outside = base / "outside"
    store.mkdir()
    outside.mkdir()
    os.symlink(outside, store / ".add-venue")
    proc = _cli("add-venue", "xjournal", "--profiles-dir", str(store),
                "--journal", "X Journal", "--agent", "manual")
    out = proc.stdout + proc.stderr
    check("F37 add-venue refuses the symlinked staging directory",
          proc.returncode != 0 and "refusing symlinked staging directory" in out,
          out[-400:])
    check("F37 nothing is written outside the store",
          list(outside.iterdir()) == [], list(outside.iterdir()))


# ------------------------------------------------------------------ F38
def test_skill_readers_byte_cap():
    print("\n== F38: skill readers enforce the plain-text byte cap ==")
    cw = _load("fb1215_cw",
               WS / "paper-skills" / "paper-review" / "scripts" / "count_words.py")
    ec = _load("fb1215_ec",
               WS / "paper-skills" / "paper-review" / "scripts" / "enumerate_conventions.py")
    base = scratch("fb1215_f38_")
    big = base / "big.txt"
    with open(big, "wb") as f:
        f.truncate(cw.MAX_PLAIN_BYTES + 1)
    try:
        cw._read_regular_text(big, "utf-8")
        raised = None
    except OSError as exc:
        raised = str(exc)
    check("F38 count_words refuses an over-budget regular file",
          raised is not None and "read budget" in raised, raised)
    try:
        ec._read_regular_text(big)
        raised2 = None
    except OSError as exc:
        raised2 = str(exc)
    check("F38 enumerate_conventions regular reader refuses an over-budget file",
          raised2 is not None and "read budget" in raised2, raised2)
    corpus = base / "corpus"
    corpus.mkdir()
    shutil.copy2(big, corpus / "big.md")
    (corpus / "small.md").write_text("hello world\n", encoding="utf-8")
    errbuf = io.StringIO()
    with redirect_stderr(errbuf):
        docs = ec.read_text_files(str(corpus))
    check("F38 enumerate_conventions skips the over-budget file with a warning",
          [name for name, _lines in docs] == ["small.md"]
          and "big.md" in errbuf.getvalue() and "budget" in errbuf.getvalue(),
          (docs, errbuf.getvalue()))


# ------------------------------------------------------------------ F39
def test_archive_decision_artifacts_legacy_zips():
    print("\n== F39: archive_decision_artifacts moves legacy corpus/submission zips ==")
    base = scratch("fb1215_f39_")
    root = base / "root"
    (root / "reports").mkdir(parents=True)
    for name in ("corpus_root.zip", "corpus_root-0x0123456789ab.zip",
                 "submission_root-0x0123456789ab.zip", "submission_root.zip",
                 "corpus.manual_steps.md", "corpus.manual_todo.csv",
                 "final-clean-version_root.zip"):
        (root / name).write_text("x", encoding="utf-8")
    (root / "corpus_notes").mkdir()
    ctx = SimpleNamespace(root=root, reports_dir=root / "reports")
    moved = pp.archive_decision_artifacts(ctx, "test")
    expected = {"corpus_root.zip", "corpus_root-0x0123456789ab.zip",
                "submission_root-0x0123456789ab.zip", "submission_root.zip",
                "corpus.manual_steps.md", "corpus.manual_todo.csv",
                "final-clean-version_root.zip"}
    check("F39 all legacy and tokenized decision archives are moved",
          expected <= set(moved), (moved, sorted(p.name for p in root.iterdir())))
    check("F39 unrelated operator corpus entry stays in place",
          (root / "corpus_notes").is_dir())


def main() -> int:
    tests = [
        test_setup_inference_profiles,
        test_revision_token_urls,
        test_repair_repeated_token_alignment,
        test_retry_budget_attempt_counts,
        test_unicode_digits,
        test_infer_agent_env_json,
        test_directory_readme_contract,
        test_empty_guideline_directive,
        test_author_tokens_and_gate,
        test_tolerated_markers_do_not_gate_decide,
        test_proxy_error_encoding_header,
        test_submission_zip_symlinked_parent,
        test_default_venue_docs,
        test_non_latin_venue_ids,
        test_guideline_non_regular,
        test_add_venue_symlink_staging,
        test_skill_readers_byte_cap,
        test_archive_decision_artifacts_legacy_zips,
    ]
    for t in tests:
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
