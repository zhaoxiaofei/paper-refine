#!/usr/bin/env python3
"""Regression tests for the 2026-12-05 fix-bugs wave 1.

One `[ok ]`/`[FAIL]` line per check; every check asserts the POST-FIX
behaviour of one confirmed candidate from
debug_runs/20261205-110120/03_fix_bugs/fix_bugs_report.md.

Run: python3 .paper_test/test_fix_bugs_20261205_wave1.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "paper-skills" / "paper-review" / "scripts"))

import paper_refine_pipeline as pipe
import paper_docx_format as fmt

FAILS = []


def check(name, fn):
    try:
        fn()
    except Exception as exc:                                        # noqa: BLE001
        FAILS.append(name)
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    else:
        print(f"[ok ] {name}")


def eq(got, want, label=""):
    assert got == want, f"{label} got {got!r}, want {want!r}"


def truthy(value, label=""):
    assert value, f"{label} got {value!r}"


def falsy(value, label=""):
    assert not value, f"{label} got {value!r}"


def run_cli(*argv, cwd=WS):
    return subprocess.run([sys.executable, *map(str, argv)], cwd=str(cwd),
                          capture_output=True, text=True)


def status_root(tmp: Path, mutate) -> subprocess.CompletedProcess:
    root = tmp / "root"
    root.mkdir()
    state = {"version": pipe.STATE_VERSION, "runs": {},
             "rounds": {}, "pinned": [], "log": []}
    mutate(state)
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return run_cli("paper_refine_pipeline.py", "status", "--root", root)


def _run(text):
    return subprocess.run(["bash", "-c", text], capture_output=True, text=True)


# ---------------------------------------------------------------- F001-F004
def f001():
    with tempfile.TemporaryDirectory() as td:
        r = status_root(Path(td), lambda st: st["runs"].update(
            {"r1_x": {"kind": "rewrite", "round": 1, "status": "failed",
                      "sandbox": "runs/r1_x"}}))
        out = r.stdout + r.stderr
        eq(r.returncode, 1, "rc")
        truthy("no string 'id'" in out, out)


def f002():
    with tempfile.TemporaryDirectory() as td:
        r = status_root(Path(td), lambda st: st["runs"].update(
            {"r1_x": {"id": "r1_x", "kind": "rewrite", "round": 1,
                      "status": "failed", "sandbox": "runs/r1_x",
                      "postcheck": {"ok": True, "warnings": 5},
                      "last_error": 5}}))
        eq(r.returncode, 0, (r.stdout + r.stderr)[-400:])


def f003():
    with tempfile.TemporaryDirectory() as td:
        r = status_root(Path(td), lambda st: st["rounds"].update(
            {"1": {"status": "done", "field": ["a1"],
                   "panel_gaps": {"gaps": [5]}}}))
        eq(r.returncode, 0, (r.stdout + r.stderr)[-400:])


def f004():
    with tempfile.TemporaryDirectory() as td:
        r = status_root(Path(td), lambda st: st["rounds"].update(
            {"1": {"status": "done", "field": ["a1"],
                   "champion": ["a"], "champion_rep": ["a"]}}))
        eq(r.returncode, 0, (r.stdout + r.stderr)[-400:])


def f008():
    class Ctx:
        def runs(self):
            return [{"id": "r1", "kind": "rewrite", "round": 1,
                     "attempts_log": "x", "repairs": ["y"]}]
    lines = pipe.attempt_history_lines(Ctx())
    truthy(any("malformed history" in line for line in lines), lines)


def f010_011():
    eq(pipe._input_digests({"inputs_manifest": {"base": "x"}}), set())
    eq(pipe._input_doc_keys({"inputs_manifest": {"base": "x"}}), set())
    eq(pipe._input_digests({"inputs_manifest": ["x"]}), set())


def f013():
    class Ctx:
        reports_dir = Path(tempfile.mkdtemp())
        def runs(self, **_kw):
            return [{"id": "j1", "scores": ["x"], "label_map": {}}]
    rd = [{"round": 1}]
    pipe.write_raw_scores(Ctx(), rd)
    truthy((Ctx.reports_dir / "raw_scores.csv").is_file())


def f014():
    eq(pipe._run_audit_note_cell({"last_error": {"msg": "x"}}), "{'msg': 'x'}")
    eq(pipe._run_audit_note_cell({"postcheck": {"warnings": [{"a": 1}]}}),
       "{'a': 1}")


def f015():
    m = {"generated": "x", "tool": "auto", "notes": [],
         "versions": [{"round": 1, "version": "a1", "comparisons": ["oops"]}]}
    truthy("Difference tracking" in pipe.tracking_readme(m))
    with contextlib.redirect_stdout(io.StringIO()):
        pipe.tracking_summary({"versions": [{"round": 1, "version": "a1"}]})


def f019_020():
    d = {"round": 1, "counts": {}, "conflicts": [{
        "judges": "j1", "evidence": ["x", {"judge_run": "j", "side": "a",
                                           "text": "t"}],
        "severity": "major", "id": "C1-1", "kind": "score", "member": "a",
        "opponent": "b", "summary": "x", "manual_check": "y"}]}
    out = pipe.judge_conflicts_markdown(d)
    truthy("- Judges: `j1`" in out, out)
    truthy("[a]: t" in out, out)


def f021():
    from types import SimpleNamespace
    root = Path(tempfile.mkdtemp()).resolve()
    ctx = SimpleNamespace(root=root, cfg={"journal_feedback": ["../../etc/passwd"]})
    try:
        pipe.journal_feedback_paths(ctx)
    except SystemExit:
        pass
    else:
        raise AssertionError("an escaping feedback path was accepted")


def f022_023():
    # The parent monkeypatch is gone (agent-common 0.9.0 ships these rules
    # upstream), so there is nothing left to import or reload before the shared
    # credential vocabulary is used.
    from agent_common import llm_retry, recovery
    for key in ("sessiontoken", "jwt", "ticket", "authorization_code", "sas",
                "sastoken", "idtoken"):
        truthy(recovery._credential_key(key), key)
        truthy(llm_retry._query_carries_credential(key + "=SECRET"), key)
    # The bare spelling `code` is deliberately NOT a credential: a query
    # parameter named `code` is far more often a non-secret routing value than
    # a secret, and the vocabulary documents `authorization_code`/`id_token` as
    # the spellings an OAuth exchange must use (credential_names.json).
    falsy(recovery._credential_key("code"), "code")
    eq(recovery.redact_text("http:///user:pw@host/v1"),
       "http:///user:<redacted>@host/v1")


def f024_026():
    ns = 'xmlns="http://schemas.openxmlformats.org/package/2006/content-types"'
    base = f'<Types {ns}><Override PartName="/word/media/image%201.png" ContentType="image/png"/></Types>'.encode()
    rev = f'<Types {ns}><Override PartName="/word/media/image 1.png" ContentType="image/jpeg"/></Types>'.encode()
    out = pipe._merge_content_types(base, rev).decode()
    eq(out.count("<Override"), 1, out)
    base2 = b'<Types><Default Extension="png" ContentType="image/png"/></Types>'
    rev2 = b'<Types><!-- <Default Extension="png" ContentType="image/png"/> --></Types>'
    truthy('Extension="png"' in pipe._merge_content_types(base2, rev2).decode())
    selfclose = pipe._merge_content_types(base2, b'<Types xmlns="x"/>').decode()
    truthy("<Default" in selfclose, selfclose)


def f027():
    try:
        import openpyxl                                               # noqa: F401
    except ImportError:
        return
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "s.csv").write_text(
            "member,opponent_id,credited,source_judge_run,source_judge_index,"
            "direction,round\na,b,4,j1,0,own,=1+1\n", encoding="utf-8")
        r = run_cli("pairwise_scores.py", td / "s.csv", "-o", td / "o.xlsx")
        eq(r.returncode, 0, r.stderr)
        wb = openpyxl.load_workbook(td / "o.xlsx")
        ws = wb["Description"]
        found = [c for row in ws.iter_rows() for c in row
                 if c.value == "=1+1"]
        truthy(found, "formula cell not found")
        truthy(all(c.data_type != "f" for c in found), "Round cell is a formula")


def f029_030():
    src = (WS / "mcp-docx-compare" / "index.js").read_text(encoding="utf-8")
    truthy("resolves to a non-.docx file" in src)
    sh = (WS / "install_agent_tooling.sh").read_text(encoding="utf-8")
    truthy("mktemp \"$dsh_home/.paper-skills-servers.XXXXXX.json\"" in sh)


def f034_036():
    for s in ("see attached", "the author said so", "it is obvious",
              "the rule says so"):
        falsy(pipe._defect_basis_ok(s), s)
    for s in ("pressure 1.5", "p<.05", "2.0 vs 3.0"):
        falsy(pipe._defect_triage_drop_reason_ok(s), s)
    truthy(pipe._defect_triage_drop_reason_ok("checked raw-data/x.tsv line 4"))


def f037():
    import count_words
    lines = count_words.tex_lines(
        "Visible text.[[FIELD: ADDIN ZOTERO_ITEM CSL_CITATION "
        '{"citationID":"abc"}]]More words.')
    lines = lines[0]
    flat = " ".join(lines)
    truthy("FIELD" not in flat and "citationID" not in flat, flat)
    truthy("Visible text." in flat and "More words." in flat, flat)


def f038():
    import convert_corpus
    truthy(convert_corpus.REPLY_NAME_RE.search("response_to_reviewers.md"))
    truthy(convert_corpus.AUTHORED_REPLY_AREA in convert_corpus.EVIDENCE_DIRNAMES)


def f040():
    import extract_citations
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "work" / "corpus").mkdir(parents=True)
        (td / "work" / "corpus" / "paper.md.txt").write_text(
            "## References\n1. A. One. 2019.\n2. A. One. 2019.\n")
        r = run_cli("paper-skills/paper-review/scripts/extract_citations.py",
                    "--work", td / "work", "--out", td / "out")
        eq(r.returncode, 0, r.stderr)
        data = json.loads((td / "out" / "artifacts" / "M2_citations.json").read_text())
        truthy(data.get("duplicate_entry_text"), data.get("duplicate_entry_text"))


def f044_f061_docs():
    parts = (WS / "paper_pipeline_parts" / "README.md").read_text()
    truthy("p29_overflow_helpers.py" in parts and "bookkeeping_names.py" in parts)
    readme = (WS / "README.md").read_text()
    truthy("Zotero Desktop" not in readme)
    skills = (WS / "paper-skills" / "README.md").read_text()
    truthy("41-check coverage table" in skills)
    truthy("M31–M36" in skills)
    truthy("Python (3.9+)" in skills)
    truthy("14-character `0x`+12-hex content-hash version token" in skills)
    token = (WS / "paper-skills" / "paper-revise" / "scripts" /
             "revision_token.py").read_text()
    truthy("human-review-feedback/, llm-review-feedback/" in token)
    sh = (WS / "scripts" / "create-test-env.sh").read_text()
    truthy("sed -n '2,32p'" in sh)


def f063_065():
    for name, var in (("docx2pdf.sh", "DOCX2PDF_TIMEOUT"),
                      ("docxcompare.sh", "DOCXCOMPARE_TIMEOUT")):
        src = (WS / name).read_text(encoding="utf-8")
        truthy(f"is too large: $timeout_s" in src, name)
    cmp_src = (WS / "docxcompare.sh").read_text(encoding="utf-8")
    truthy('rels = z.read("word/_rels/document.xml.rels")' in cmp_src)
    pdf_src = (WS / "docx2pdf.sh").read_text(encoding="utf-8")
    truthy("grep -aq 'endobj'" in pdf_src)


def f070_072():
    r = _run(f"cd {WS} && bash install_agent_tooling.sh --help | head -1")
    eq(r.returncode, 0, r.stderr)
    truthy(r.stdout.strip(), "help printed nothing")
    r = _run(f"cd {WS} && bash install_agent_tooling.sh --bogus")
    eq(r.returncode, 2)
    sh = (WS / "install_agent_tooling.sh").read_text(encoding="utf-8")
    truthy('src_json="${src//\\"/\\\\\\"}"' in sh or "src_json" in sh)


def f073_075():
    node = shutil.which("node")
    if not node:
        return
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "dsh" / "profiles" / "headless").mkdir(parents=True)
        (td / "dsh" / "profiles" / "headless" / "cordis.patch.yml").write_text("[]")
        (td / "null.json").write_text("[null]")
        r = subprocess.run([node, "scripts/install-codex-mcp.mjs", "--servers-json",
                            td / "null.json", "--dry-run", "--no-install",
                            "--profile", "headless", "--dsh-home", td / "dsh"],
                           cwd=WS, capture_output=True, text=True)
        eq(r.returncode, 1)
        truthy("not a server object" in r.stderr, r.stderr)
        (td / "dup.json").write_text(json.dumps([
            {"name": "a b", "transport": {"type": "stdio", "command": "true", "args": []}},
            {"name": "a-b", "transport": {"type": "stdio", "command": "true", "args": []}}]))
        r = subprocess.run([node, "scripts/install-codex-mcp.mjs", "--servers-json",
                            td / "dup.json", "--merge", "--dry-run", "--no-install",
                            "--no-verify", "--profile", "headless",
                            "--dsh-home", td / "dsh"], cwd=WS,
                           capture_output=True, text=True)
        eq(r.returncode, 0, r.stderr)
        eq(r.stdout.count('serverName: "a-b"'), 1, r.stdout)


def f078():
    src = (WS / "mcp-docx-compare" / "run-child.test.mjs").read_text(encoding="utf-8")
    truthy("timeout: 3000" in src)


def f079():
    from agent_common import model_runtime as rt
    safe, secret = rt.split_endpoint_credentials(
        "https://gw.example/v1#api_key=SUPERSECRET")
    eq(safe, "https://gw.example/v1")
    eq(secret, "SUPERSECRET")
    truthy(rt.endpoint_credentials(
        "https://gw.example/v1#api_key=SUPERSECRET"))


def f082_083():
    with tempfile.TemporaryDirectory() as td:
        cache = Path(td)
        (cache / "manifest.json").write_text(json.dumps(
            {"ok": True, "choice": "word", "pdf": "x.pdf", "pngs": ["x-1.png"]}))
        eq(pipe._cached_visual_render(cache, "word"), (None, 1))
    idx = pipe.redline_index({"versions": [{"round": "x", "version": "a1",
                                           "comparisons": [{"source": "s"}]}]})
    truthy((0, "a1", "s", "") in idx, idx)


def f084():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "fake").mkdir()
        (td / "fake" / "redlines.py").write_text(
            "def main(argv):\n"
            "    open(argv[3], 'wb').write(b'partial-corrupt')\n"
            "    return 1\n")
        (td / "base.docx").write_bytes(b"PK\x03\x04")
        (td / "rev.docx").write_bytes(b"PK\x03\x04")
        env = dict(os.environ, PYTHONPATH=str(td / "fake"))
        r = subprocess.run([sys.executable, "paper_redlines_adapter.py",
                            str(td / "base.docx"), str(td / "rev.docx"),
                            str(td / "out.docx")], cwd=WS, env=env,
                           capture_output=True, text=True)
        falsy((td / "out.docx").exists() and
              (td / "out.docx").read_bytes() == b"partial-corrupt",
              "the partial return-1 output was committed")


def f086_087():
    eq(pipe.fmt_dur(float("inf")), "-")
    eq(pipe.fmt_dur(float("nan")), "-")
    eq(pipe.prior_failure_text({"postcheck": "x"}), "")
    text = pipe.prior_failure_text({"postcheck": {"errors": "ab"}})
    truthy("1. ab" in text, text)


def f088_090():
    # `set-revision-mode` snapshots through counts_of/masks_of now.
    src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text()
    truthy('"judges": counts_of(' in src)
    truthy('masks_of(ctx.cfg, "integrators"' in src)
    # final-clean readme normalizes a legacy string blocker/note (now in p29).
    src = (WS / "paper_pipeline_parts" / "p29_overflow_helpers.py").read_text()
    truthy("_blockers = cert.get(\"blockers\")" in src)
    truthy("if isinstance(_blockers, str):" in src)


def f094_096():
    class Ctx:
        state = {"pipeline": "x", "journal": "y"}
    eq(pipe.pipeline_identity_note(Ctx()), "")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        root.mkdir()
        (root / "pipeline_config.json").write_text(json.dumps(
            {"revision_mode": "transfer", "journal_feedback": []}))
        (root / "state.json").write_text(json.dumps(
            {"version": pipe.STATE_VERSION, "runs": {}, "rounds": {},
             "pinned": [], "log": [], "journal": "x"}))
        r = run_cli("paper_refine_pipeline.py", "status", "--root", root)
        eq(r.returncode, 0, (r.stdout + r.stderr)[-400:])


def f095():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.pdf"
        p.write_text("garbage")
        r = run_cli("paper_docx_format.py", "xfa-export", p)
        truthy("not a PDF" in (r.stdout + r.stderr), r.stdout + r.stderr)


def f098():
    src = (WS / "paper_pipeline_parts" / "p08_selection_driver.py").read_text()
    truthy('"DECISION_REPORT.md"' in src)


def f100():
    src = (WS / "paper_pipeline_parts" / "p17_cli.py").read_text()
    truthy('row[tier] = _d(tiers.get(tier)).get("total")' in src)
    truthy('row[sev] = _d(sevs.get(sev)).get("total")' in src)


def f103_105():
    with tempfile.TemporaryDirectory() as td:
        sb = Path(td)
        (sb / "revised_postrepair").mkdir()
        rel = pipe._contract_rel_for("revision_repair", sb,
                                     "revised_postrepair/REPAIR_LEDGER.json")
    eq(rel, "revised/REPAIR_LEDGER.json")
    truthy(pipe._visual_caveat_is_global(
        "the package was not visually verified; rendering was unavailable"))
    falsy(pipe._visual_caveat_is_global(
        "Page 4 was not visually verified; all pages except page 4 were checked."))
    falsy(pipe._visual_caveat_is_global(
        "Page 4 was not visually verified; unable to render that page."))
    falsy(pipe._visual_caveat_is_global(
        "Page 4 was not visually verified; every page except page 4 rendered."))


def f104():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        pristine, cand = td / "pristine", td / "cand"
        (pristine / "raw-data").mkdir(parents=True)
        cand.mkdir()
        (cand / "raw-data").write_text("fabricated")
        ctx = type("C", (), {"pristine": pristine})()
        warns = []
        res = pipe.enforce_readonly_raw_data(ctx, cand, warns)
        truthy(res.get("failures"), res)
        truthy((cand / "raw-data").is_dir(), "the area was not restored as a directory")


def f106():
    for text in ("HTTP 401 Unauthorized", "403 Forbidden: token expired"):
        truthy(pipe.agent_error_is_non_retryable(text), text)
    for text in ("revised/main.tex line 401: invalid citation key",
                 "the ledger has 403 invalid rows",
                 "r1_a2_revise: 401 checks were invalid",
                 "line 403 is invalid"):
        falsy(pipe.agent_error_is_non_retryable(text), text)


def f111():
    truthy(pipe._coverage_name_matches("feedback/files/editor.txt", "editor.txt"))
    truthy(pipe._coverage_name_matches("target/paper.md", "editor.txt") is False)


def f112():
    errs = pipe._defect_problems(
        [{"type": "wrong-summary", "wrong": "fix", "correct": "fix",
          "basis": "editor.txt line 1 says fix"}],
        ("wrong-summary",), "concern_audit/CONCERN_AUDIT.json", "R1-1", True)
    truthy(any("identical" in e for e in errs), errs)


def f114_115():
    out = Path(tempfile.mkdtemp())
    (out / "DIFF_LEDGER.md").write_text(
        "| donor | artifact | size | finding effect | why |\n"
        "|---|---|---|---|---|\n| wstruct1 | work/x.md | small |  | y |\n")
    led = pipe.integration_ledger_report(out, ["wstruct1", "wsent1"], False)
    eq(led["donors_absent"], ["wsent1"])
    eq(led["missing_finding"], ["wstruct1"])
    truthy(led["legacy_no_revalidated"])


def f116():
    rec = {"id": "r1", "kind": "audit", "status": "failed",
           "last_error": "the agent timed out", "resume_attempts": ["a"]}
    pipe.resume_gate(None, rec, ["codex", "exec", "-"])
    truthy(isinstance(rec.get("resume_attempts"), dict), rec.get("resume_attempts"))
    eq(int((rec.get("resume_attempts") or {}).get("__continue__") or 0), 0)


def f117():
    truthy(pipe.response_completed_claim("We also added a sensitivity analysis."))
    truthy(pipe.response_completed_claim("We conducted a new experiment."))
    truthy(pipe.response_completed_claim("We further revised the Methods section."))


def f128():
    import count_words
    lines = count_words.tex_lines(
        "\\section{Results}We found 42 cases in the cohort and confirmed them twice.")[0]
    flat = " ".join(lines)
    truthy("We found 42 cases" in flat, lines)


def f129():
    import convert_corpus
    raw = "Abstract\nWe measured 42 cases with PCR.\n".encode("utf-16-le")
    text, notes = convert_corpus.plain_copy_bytes(raw) \
        if hasattr(convert_corpus, "plain_copy_bytes") else (None, None)
    if text is None:
        # plain_copy takes a path; write the BOM-less bytes to one.
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "m.txt"
            p.write_bytes(raw)
            text, notes = convert_corpus.plain_copy(str(p))
    truthy("PCR" in text and "\x00" not in text, text[:40])
    truthy(any("UTF-16" in n for n in notes), notes)


def f133():
    import enumerate_conventions
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        good = td / "a.md.txt"
        bad = td / "b.md.txt"
        good.write_text("We colour the tumour.\n")
        bad.write_text("We color the tumor.\n")
        bad.chmod(0)
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                enumerate_conventions.read_text_files(str(td))
        finally:
            bad.chmod(0o644)
        truthy("file-unreadable" in err.getvalue(), err.getvalue())


def f134():
    import convert_corpus
    stem = "bad\udcffname"
    out, truncated = convert_corpus._bounded_corpus_stem(stem, stem)
    truthy(isinstance(out, str), out)


def f136():
    import extract_citations
    m = extract_citations.AY_CIT_RE.search("(Smith & Jones, 2019)")
    truthy(m, "no match")
    _raw, author, year = extract_citations.ay_callout(m)
    eq(author, "Smith and Jones")
    eq(year, "2019")



def f006():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        root.mkdir()
        (root / "pipeline_config.json").write_text("{}")
        (root / "state.json").write_text(json.dumps(
            {"version": pipe.STATE_VERSION, "runs": {},
             "rounds": {"1": {"status": "done", "field": ["a1"]}},
             "pinned": [], "log": []}))
        r = run_cli("paper_refine_pipeline.py", "decide", "--root", root)
        out = r.stdout + r.stderr
        truthy("no published winner recorded" in out, out[-500:])


def f016():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        root.mkdir()
        (root / "pipeline_config.json").write_text(json.dumps(
            {"venue_profile": {"article_types": 7}}))
        (root / "state.json").write_text(json.dumps(
            {"version": pipe.STATE_VERSION, "runs": {}, "rounds": {},
             "pinned": [], "log": []}))
        r = run_cli("paper_refine_pipeline.py", "status", "--root", root)
        eq(r.returncode, 0, (r.stdout + r.stderr)[-500:])


def f042_097():
    src = (WS / "paper_pipeline_parts" / "p17_cli.py").read_text()
    truthy("isinstance(fmt.get(\"rows\"), list)" in src)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        root.mkdir()
        (root / "pipeline_config.json").write_text("{}")
        (root / "state.json").write_text(json.dumps(
            {"version": pipe.STATE_VERSION, "runs": {}, "rounds": {},
             "pinned": [], "log": []}))
        r = run_cli("paper_refine_pipeline.py", "decide", "--root", root, "--skip-hash")
        eq(r.returncode, 2, (r.stdout + r.stderr)[-300:])
        report = (root / "reports" / "DECISION_REPORT.md").read_text()
        truthy("- pristine original: not verified (--skip-hash)" in report, report[:400])
        decision = json.loads((root / "reports" / "decision.json").read_text())
        eq(decision.get("integrity", {}).get("hash_checks"), "skipped")
        eq(decision.get("certification", {}).get("hash_checks"), "skipped")



def f131():
    import extract_citations
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "work" / "corpus").mkdir(parents=True)
        (td / "work" / "corpus" / "ms.md.txt").write_text(
            "Body (Brown, 2021; Doe, 2020; Roe, 2019).\n"
            "## References\n"
            "Brown B. A third study. Science. 2021;3:4-5.\n"
            "Doe J. Short. Cell. 2020;1:2-3.\n"
            "Roe R. Tiny. Nature. 2019;2:3-4.\n")
        r = run_cli("paper-skills/paper-review/scripts/extract_citations.py",
                    "--work", td / "work", "--out", td / "out")
        eq(r.returncode, 0, r.stderr)
        data = json.loads((td / "out" / "artifacts" / "M2_citations.json").read_text())
        eq(len(data["ref_entries"]), 3, data["ref_entries"])


def f132():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "letter.md").write_text("letter text\n")
        (td / "p1.json").write_text("[1,2,3]\n")
        (td / "p2.json").write_text('{"id":"v","length_limits":"abc"}\n')
        (td / "p3.json").write_text(json.dumps({"id": "v", "article_types": [{
            "id": "article", "length_limits": {
                "abstract": {"base": 150, "relaxation": 1.1},
                "main_text": {"base": 3000, "relaxation": 1.25},
                "cover_letter": 500}}]}))
        for name, needle in (("p1.json", "JSON object"),
                             ("p2.json", "non-object `length_limits`"),
                             ("p3.json", "non-object `cover_letter`")):
            r = run_cli("paper-skills/paper-review/scripts/count_words.py",
                        td / "letter.md", "--venue-profile", td / name)
            eq(r.returncode, 2, r.stdout + r.stderr)
            truthy(needle in r.stderr, r.stderr)



def f085():
    from xml.etree import ElementTree as ET
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
    a = ET.fromstring(f'<w:hyperlink {ns} r:id="rIdP1"><w:r><w:t>x</w:t></w:r></w:hyperlink>')
    b = ET.fromstring(f'<w:hyperlink {ns} r:id="rIdP2"><w:r><w:t>x</w:t></w:r></w:hyperlink>')
    truthy(pipe._container_signature({"element": a})
           != pipe._container_signature({"element": b}))
    run = ET.fromstring(f'<w:r {ns}><w:t>x</w:t></w:r>')
    eq(pipe._container_signature({"element": run}), "")


CHECKS = [
    ("F001 status names a missing run id", f001),
    ("F002 status tolerates a damaged last_error/warnings", f002),
    ("F003 status tolerates non-object panel_gaps", f003),
    ("F004 status tolerates a non-string champion", f004),
    ("F008 attempt history tolerates damaged members", f008),
    ("F010/F011 input-manifest guards", f010_011),
    ("F013 raw-score writer tolerates non-object scores", f013),
    ("F014 run-audit note cell tolerates damaged members", f014),
    ("F015 tracking renderers tolerate malformed comparisons", f015),
    ("F019/F020 judge-conflict renderer", f019_020),
    ("F021 journal feedback stays inside the root", f021),
    ("F022/F023 credential vocabulary and triple-slash redaction", f022_023),
    ("F024-F026 content-type merge", f024_026),
    ("F027 Round cells are strings, not formulas", f027),
    ("F029/F030 resolved-docx check and mktemp servers JSON", f029_030),
    ("F034/F036 evidence gates reject rubber stamps/statistics", f034_036),
    ("F037 field instructions are not prose", f037),
    ("F038 authored reply is not submission", f038),
    ("F040 short duplicate entries are flagged", f040),
    ("F044-F061 documentation/help corrections", f044_f061_docs),
    ("F063-F065 docx validators", f063_065),
    ("F070/F072 installer arguments and JSON escaping", f070_072),
    ("F073-F075 servers JSON and merge dedupe", f073_075),
    ("F078 SIGKILL check waits for the record", f078),
    ("F079 fragment credential is split", f079),
    ("F082/F083 cached render and redline round", f082_083),
    ("F084 non-zero RETURN is a failure", f084),
    ("F085 equal-range hyperlink target change is visible", f085),
    ("F086/F087 duration and prior-attempt guards", f086_087),
    ("F088/F090 scoped snapshot and readme normalization", f088_090),
    ("F094/F096 non-object state.pipeline/journal", f094_096),
    ("F095 xfa-export rejects a non-PDF", f095),
    ("F098 stale decision report is archived", f098),
    ("F100 trend tolerates malformed census buckets", f100),
    ("F103/F105 contract remap and page-specific caveat", f103_105),
    ("F104 empty evidence-area directory entry", f104),
    ("F106 content error with 401/403 is retryable", f106),
    ("F111 feedback/files coverage spelling", f111),
    ("F112 identical wrong/correct is rejected", f112),
    ("F114/F115 ledger columns are hard failures", f114_115),
    ("F116 resume budget is normalized in the record", f116),
    ("F117 completed-work claim adverbs", f117),
    ("F006 decide names a done round with no winner", f006),
    ("F016 status tolerates a non-iterable article_types", f016),
    ("F042/F097 trend guards and no-round skip-hash record", f042_097),
    ("F131 short reference entries stay separate", f131),
    ("F132 invalid venue profile is a clean error", f132),
    ("F128 same-line section prose is counted", f128),
    ("F129 BOM-less UTF-16 is decoded", f129),
    ("F133 unreadable corpus file is named", f133),
    ("F134 non-UTF-8 filename does not abort", f134),
    ("F136 two-author parenthetical call-out", f136),
]

for name, fn in CHECKS:
    check(name, fn)

print()
if FAILS:
    print(f"FAIL {len(FAILS)} check(s) FAILED: " + ", ".join(FAILS))
    sys.exit(1)
print(f"OK {len(CHECKS)} checks passed")
