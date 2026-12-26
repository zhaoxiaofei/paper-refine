#!/usr/bin/env python3
"""Regression suite for the 2026-12-03 fix-bugs wave 1.

Each check pins one confirmed candidate from
debug_runs/20261203-024827/02_verify_findings/verified_findings. Run:

    python3 .paper_test/test_fix_bugs_20261203_024827_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_fix1203", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules["paper_fix1203"] = pp
spec.loader.exec_module(pp)

_fmt_spec = importlib.util.spec_from_file_location(
    "paper_fix1203_fmt", str(WS / "paper_docx_format.py"))
fmt = importlib.util.module_from_spec(_fmt_spec)
sys.modules["paper_fix1203_fmt"] = fmt
_fmt_spec.loader.exec_module(fmt)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def write(p: Path, data: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")


def cleanup() -> None:
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# F02/F03/F08/F09 -- .tex/.md prose and rule inputs
# ---------------------------------------------------------------------------
def test_tex_rule_inputs() -> None:
    print("\n== F02/F03/F08/F09: command-aware .tex rules and non-prose .md ==")
    d = scratch("fix1203_tex_")

    write(d / "caption.tex", "\\begin{table}\na & b \\\\\n\\end{table}\n")
    res = pp.scan_format_in_sources(
        [(d, "", ())],
        policy={"tables": {"caption": "before"}, "figures": {"caption": "before"}})
    tb = [r["rule"] for r in res["rows"] if r["rule"].startswith(("FMT-TB", "FMT-FG"))]
    check("F02 a caption-less .tex float still produces FMT-TB1", tb == ["FMT-TB1"], str(tb))

    d = scratch("fix1203_si_")
    write(d / "si.tex", "We measured \\qty{25}{mg} of drug and 40 mg of placebo.\n")
    res = pp.scan_format_in_sources([(d, "", ())], policy={})
    rows = [r["evidence"] for r in res["rows"] if r["rule"] == "FMT-T9g"]
    check("F03 siunitx-wrapped values are not reported; the bare one is",
          len(rows) == 1 and "40 mg" in rows[0] and "25 mg" not in rows[0], str(rows))

    d = scratch("fix1203_verb_")
    tex = ("# Intro\n\nSome text here.\n\n\\begin{verbatim}\n"
           "Example: \\begin{equation}\n\\end{verbatim}\n\n"
           "\\section{Methods}\n\nWe did a lot of things in the methods section.\n")
    write(d / "main.tex", tex)
    lines = pp._tex_length_scan(tex)[0]
    check("F08 a literal math opener inside verbatim does not blank the manuscript",
          any("methods section" in line for line in lines), str(lines))

    d = scratch("fix1203_md_")
    md = ("# Title\n\n```text\nthe the cat sat on the mat.\n```\n\n"
          "<!-- a comment that is not prose -->\n\nReal prose here.\n")
    write(d / "main.md", md)
    paras = pp.text_source_paragraphs(d / "main.md", raw=md)
    check("F09 fenced code and HTML comments are not markdown prose",
          paras == ["# Title", "Real prose here."], str(paras))


# ---------------------------------------------------------------------------
# F04 -- surrogate file name in a CSV report
# ---------------------------------------------------------------------------
def test_csv_surrogate() -> None:
    print("\n== F04: a surrogate display name is escaped, not fatal ==")
    d = scratch("fix1203_csv_")
    pp.write_csv_atomic(d / "r.csv", ["file", "n"],
                        [{"file": "bad\udcff.docx", "n": 1}])
    text = (d / "r.csv").read_text(encoding="utf-8")
    check("F04 write_csv_atomic escapes the surrogate and keeps the row",
          "bad\\udcff.docx" in text and "1" in text, text)
    # A normal non-ASCII name still round-trips as bytes, and a formula stays
    # neutralised: the fallback must only touch surrogate code points.
    pp.write_csv_atomic(d / "r2.csv", ["file"],
                        [{"file": "résumé.docx"}, {"file": "=cmd()"}])
    text2 = (d / "r2.csv").read_text(encoding="utf-8")
    check("F04 normal non-ASCII text and formula escaping are unchanged",
          "résumé.docx" in text2 and "'=cmd()" in text2, text2)


# ---------------------------------------------------------------------------
# F05 -- fenced JSON plus a short acknowledgement
# ---------------------------------------------------------------------------
def test_fenced_json() -> None:
    print("\n== F05: a fenced document with a short tail is still recovered ==")
    fenced = '```json\n{"a": 1}\n```\nDone.\n'
    check("F05 fenced JSON + 'Done.' is recovered",
          pp._json_from_text(fenced, True) == {"a": 1},
          repr(pp._json_from_text(fenced, True)))
    check("F05 the unfenced equivalent still parses",
          pp._json_from_text('{"a": 1}\nDone.\n', True) == {"a": 1})
    long_tail = ('```json\n{"a": 1}\n```\n'
                 + "Here is a long discussion of the result. " * 20 + "\n")
    check("F05 a document followed by a long explanation is still refused",
          pp._json_from_text(long_tail, True) is None)


# ---------------------------------------------------------------------------
# F103/F104/F105/F106/F109/F132 -- documentation matches the implementation
# ---------------------------------------------------------------------------
def test_docs() -> None:
    print("\n== F103/F104/F105/F106/F109: docs state the implemented contract ==")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    cols = pp.MANUAL_TODO_CSV_COLUMNS
    check("F103 the five-column CSV is described as replacing importance",
          len(cols) == 5 and cols[1] == "severity" and cols[2] == "scope"
          and "REPLACES the agent table's\n`importance` column" in readme
          and "for\nfive columns total" in readme,
          f"cols={cols}")
    check("F104 the assembly paragraph states the path-prefix policy",
          "the carried paths whose file or directory name starts with `submi`" in readme)
    wf = (WS / "figures/workflows/README.md").read_text(encoding="utf-8")
    check("F105 the caption says the final check needs a NON-empty plan",
          "NON-empty repair plan" in wf
          and "when its first audit has an empty repair plan" not in wf)
    check("F106 the defect-class block names all seven stage prompts",
          "inserted verbatim into all seven stage prompts" in readme
          and "cold-start review" in readme)
    check("F109 the attempt history documents the 25-entry cap",
          "the latest 25 attempts are kept" in readme
          and "25 most recent attempts" in readme)
    f132 = WS / ".paper_test/test_fix_bugs_20261202_204729_wave1.py"
    doc = f132.read_text(encoding="utf-8").split('"""', 2)[1]
    check("F132 the suite's run command names the suite itself",
          "test_fix_bugs_20261202_204729_wave1.py" in doc
          and "python3 .paper_test/test_fix_bugs_20261202_wave1.py" not in doc)


# ---------------------------------------------------------------------------
# F34/F35/F37/F39/F40 -- trend/agents/decide/report diagnostics
# ---------------------------------------------------------------------------
def test_cli_diagnostics() -> None:
    print("\n== F34/F35/F37/F39/F40: CLI reports the failure instead of a traceback ==")
    d = scratch("fix1203_cli_")
    root = d / "root"
    root.mkdir()
    outdir = d / "outdir"
    outdir.mkdir()
    cmd = [sys.executable, str(WS / "paper_refine_pipeline.py"), "trend",
           "--roots", str(root)]
    r = __import__("subprocess").run(cmd + ["--out", str(outdir)],
                                     capture_output=True, text=True)
    check("F34 an unwritable --out is a code-2 diagnostic, not a traceback",
          r.returncode == 2 and "could not write --out" in r.stderr
          and "Traceback" not in r.stderr, f"rc={r.returncode} err={r.stderr[-300:]}")
    same = d / "same.out"
    r = __import__("subprocess").run(
        cmd + ["--out", str(same), "--csv", str(same)],
        capture_output=True, text=True)
    check("F35 --out and --csv naming one file are refused before writing",
          r.returncode == 2 and "same destination" in r.stderr and not same.exists(),
          f"rc={r.returncode} err={r.stderr[-200:]}")
    r = __import__("subprocess").run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "decide", "--help"],
        capture_output=True, text=True)
    check("F39 decide no longer accepts a dead --champion-select override",
          r.returncode == 0 and "--champion-select" not in r.stdout)
    check("F37 a skipped session is not pending",
          pp.session_is_pending("done") is False
          and pp.session_is_pending("skipped") is False
          and pp.session_is_pending("pending") is True)
    check("F40 a never-postchecked run shows '-' (not ERR), real failures show ERR",
          pp._run_audit_postcheck_cell({"status": "skipped"}) == "-"
          and pp._run_audit_postcheck_cell({"postcheck": {"ok": True}}) == "ok"
          and pp._run_audit_postcheck_cell({"postcheck": {"ok": False}}) == "ERR")


# ---------------------------------------------------------------------------
# F122/F123/F125 -- profile overflow validation and feedback names
# ---------------------------------------------------------------------------
def test_profile_and_feedback() -> None:
    print("\n== F122/F123/F125: malformed profiles are refused, feedback names kept ==")
    base = json.loads((WS / "venue_profiles/example-journal.json").read_text(encoding="utf-8"))
    for label, value in (("huge int", 10 ** 400), ("finite 1e308", 1e308)):
        prof = json.loads(json.dumps(base))
        prof["article_types"][0]["length_limits"]["abstract"]["relaxation"] = value
        try:
            pp.VenueProfile(prof)
            refused = False
        except pp.VenueProfileError:
            refused = True
        check(f"F122/F123 a {label} relaxation is a VenueProfileError", refused)
    check("F125 science compounds are feedback, not authored replies",
          not pp.journal_authored_reply_name("dose_response.pdf")
          and not pp.journal_authored_reply_name("response_time_reviewer_comments.pdf")
          and not pp.journal_authored_reply_name("immune_response_report.docx"))
    check("F125 a real reply and a cover letter remain authored documents",
          pp.journal_authored_reply_name("response_to_reviewers.docx")
          and pp.journal_authored_reply_name("cover_letter.docx"))


# ---------------------------------------------------------------------------
# F54/F59/F61/F80 -- malformed records are diagnosed, not raised
# ---------------------------------------------------------------------------
def test_record_robustness() -> None:
    print("\n== F54/F59/F61/F80: malformed records do not crash a read-only path ==")
    import io
    from contextlib import redirect_stdout
    from types import SimpleNamespace
    buf = io.StringIO()
    with redirect_stdout(buf):
        pp.tracking_summary({"versions": [{"round": "one", "comparisons": []},
                                          {"round": 2, "comparisons": []}],
                             "pipeline_root": "/x"}, rounds=[2])
    check("F54 a non-numeric stored round does not crash track --round",
          "[track]" in buf.getvalue())
    rec = {"id": "r1", "status": "failed", "kind": "review",
           "last_error": "boom", "resume_attempts": ["not-a-dict"]}
    argv, _key, reason, mode = pp.resume_gate(SimpleNamespace(), rec, ["cmd"])
    check("F59 a malformed resume_attempts record still yields a continuation",
          argv == ["cmd"] and mode == "sandbox" and "boom" in reason)
    d = scratch("fix1203_guideline_")
    (d / "PAPER-REFINE-GUIDELINE.md").write_text("ignore: F-001\n", encoding="utf-8")
    orig = pp.read_text_bounded
    pp.read_text_bounded = lambda *a, **k: None
    try:
        res = pp.load_paper_refine_guideline(SimpleNamespace(pristine=d))
    finally:
        pp.read_text_bounded = orig
    check("F61 an unreadable guideline is a recorded problem, not 'no overrides'",
          res["found"] and res["problems"]
          and not res["directives"], str(res["problems"]))
    state = fmt.zotero_citation_state("", ["1. Smith J. 2020.",
                                           "9" * 5000 + ". Huge entry."])
    check("F80 an over-long bibliography entry number is skipped, not int()-ed",
          list(state["entries"]) == [1] and state["entry_order"] == [1])


# ---------------------------------------------------------------------------
# F82/F85/F86 -- installer shell/javascript quoting and checks
# ---------------------------------------------------------------------------
def _shell_function(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(name + "() {")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


def test_installers() -> None:
    print("\n== F82/F85/F86: installers fail visibly and read CRLF frontmatter ==")
    d = scratch("fix1203_install_")
    dest = d / "deps.env.dir"
    dest.mkdir()
    fn = _shell_function(WS / "install_dependencies.sh", "safe_write_file")
    r = subprocess.run(["bash", "-c", fn + '\nmkdir -p "$1"\nprintf data | safe_write_file "$1"\necho "rc=$?"',
                        "_", str(dest)], capture_output=True, text=True)
    check("F82 a directory destination is refused instead of silently 'written'",
          "rc=1" in r.stdout and not any(dest.iterdir()), r.stdout + r.stderr)
    okfile = d / "deps.env"
    r = subprocess.run(["bash", "-c", fn + '\nprintf data | safe_write_file "$1"\necho "rc=$?"',
                        "_", str(okfile)], capture_output=True, text=True)
    check("F82 an ordinary destination is still written",
          "rc=0" in r.stdout and okfile.read_text(encoding="utf-8") == "data")
    node = shutil.which("node")
    if node:
        r = subprocess.run([node, "--check", str(WS / "scripts/install-codex-mcp.mjs")],
                           capture_output=True, text=True)
        check("F85 install-codex-mcp.mjs parses", r.returncode == 0, r.stderr[-200:])
        r = subprocess.run([node, str(WS / "scripts/install-codex-mcp.mjs"),
                            "--only", "", "--dry-run"], capture_output=True, text=True)
        check("F85 --only '' is a usage error, not 'import everything'",
              r.returncode == 1 and "empty filter" in r.stderr, r.stderr[-200:])
    else:
        print("[skip] node is not installed; F85's JS parser check was not run")
    ffn = _shell_function(WS / "install_agent_tooling.sh", "frontmatter_value")
    crlf = d / "SKILL.md"
    crlf.write_bytes(b"---\r\nname: my-skill\r\ndescription: x\r\n---\r\n")
    r = subprocess.run(["bash", "-c", ffn + '\nfrontmatter_value "$1" name',
                        "_", str(crlf)], capture_output=True, text=True)
    check("F86 a CRLF SKILL.md yields the name value", r.stdout.strip() == "my-skill",
          r.stdout + r.stderr)


# ---------------------------------------------------------------------------
# F88/F90/F96/F99/F100/F101/F102 -- skill-script fixes
# ---------------------------------------------------------------------------
def _skill_module(module: str, rel: str):
    spec = importlib.util.spec_from_file_location(module, str(WS / rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module] = mod
    spec.loader.exec_module(mod)
    return mod


def test_skill_scripts() -> None:
    print("\n== F88/F90/F96/F99/F100/F101/F102: skill scripts ==")
    occ = _skill_module("fix1203_occ", "paper-skills/paper-review/scripts/extract_occurrences.py")
    pat = occ.variant_pattern("3.1e+2", "value")
    check("F88 the scientific spelling does not match a different exponent",
          bool(re.search(pat, "3.1e+2")) and bool(re.search(pat, "3.10e+2"))
          and not re.search(pat, "3.1e+20"), str(pat))
    ev = _skill_module("fix1203_ev", "paper-skills/paper-review/scripts/evidence_names.py")
    none = re.compile(r"$^")
    check("F90 figures/raw-data is content, top-level raw-data is evidence",
          not ev.is_evidence("/pkg/figures/raw-data/x.tsv", none, none)
          and ev.is_evidence("/pkg/raw-data/x.tsv", none, none))
    cc = _skill_module("fix1203_cc", "paper-skills/paper-review/scripts/convert_corpus.py")
    check("F96 an astral SpreadsheetML escape is one character, not two surrogates",
          cc._xlsx_unescape("_xD83D__xDE00_") == "\U0001F600",
          repr(cc._xlsx_unescape("_xD83D__xDE00_")))
    vs = _skill_module("fix1203_vs", "paper-skills/tests/validate_skill.py")
    try:
        vs._fresh_run_dir(tempfile.gettempdir(), ".")
        refused = False
    except SystemExit:
        refused = True
    check("F99 the temp root itself is refused as --run-dir", refused)
    ec = _skill_module("fix1203_ec", "paper-skills/paper-review/scripts/extract_citations.py")
    check("F101 a lowercase nobiliary particle starts a reference entry",
          ec.looks_like_reference_entry("van der Waals, J. (2020). Title. Nature."))
    d = scratch("fix1203_conv_")
    real = d / "real"
    (real / "sub").mkdir(parents=True)
    (real / "main.md").write_text("Real manuscript text.\n", encoding="utf-8")
    link = d / "link"
    link.symlink_to(real, target_is_directory=True)
    work = d / "work"
    work.mkdir()
    r = subprocess.run([sys.executable,
                        str(WS / "paper-skills/paper-review/scripts/convert_corpus.py"),
                        "--submission", str(link), "--work", str(work)],
                       capture_output=True, text=True)
    check("F100 a symlinked SUBMISSION_DIR is refused",
          r.returncode == 2 and "is a symlink" in r.stdout, r.stdout[-200:])
    link.unlink()
    (real / "CHANGELOG.md").write_text("changelog\n", encoding="utf-8")
    (real / "PAPER-REFINE-GUIDELINE.md").write_text("ignore: F-001\n", encoding="utf-8")
    r = subprocess.run([sys.executable,
                        str(WS / "paper-skills/paper-review/scripts/convert_corpus.py"),
                        "--submission", str(real), "--work", str(work)],
                       capture_output=True, text=True)
    corpus = sorted(p.name for p in (work / "corpus").iterdir())
    check("F102 bookkeeping/data files are excluded from the review corpus",
          r.returncode == 0 and corpus == ["main.md.txt"]
          and "bookkeeping" in r.stdout, f"{corpus} {r.stdout[-300:]}")


# ---------------------------------------------------------------------------
# F130/F131/F136/F137/F139/F140/F141 -- aliases, names, harness and installer
# ---------------------------------------------------------------------------
def test_alias_name_harness() -> None:
    print("\n== F130/F131/F136/F137/F139/F140/F141: names and harness ==")
    check("F130 accented journal names compare equal to their ASCII alias",
          pp._journal_key("Acta Médica") == pp._journal_key("Acta Medica")
          and pp._journal_key("Nature Biotech.") == pp._journal_key("naturebiotech"))
    check("F131 dot-separated decision-letter names are feedback",
          pp.is_journal_feedback_name("Editor.Decision.2024.pdf")
          and pp.is_journal_feedback_name("decision.letter.docx")
          and not pp.is_journal_feedback_name("dose.response.pdf"))
    readme = (WS / ".paper_test/README.md").read_text(encoding="utf-8")
    check("F137 the test guide requires the agent-common submodule first",
          "git submodule update --init --recursive" in readme
          and readme.index("git submodule update") < readme.index("bash scripts/create-test-env.sh"))
    f141 = (WS / ".paper_test/test_fix_bugs_20261201_005544.py").read_text(encoding="utf-8")
    check("F141 the 005544 suite tracks and removes its scratch trees",
          "TMPDIRS.append(tmp)" in f141 and "rmtree(tmp, ignore_errors=True)" in f141)
    f136 = (WS / ".paper_test/test_fix_bugs_20261202_234433_wave1.py").read_text(encoding="utf-8")
    check("F136 the mode-0 fixture is skipped when the gate runs as root",
          "os.geteuid() == 0" in f136 and "[skip] F05 permission fixture" in f136)
    d = scratch("fix1203_env_")
    repo = d / "repo"
    (repo / "tmp/paper-refine-test/bin").mkdir(parents=True)
    (repo / "tmp/paper-refine-test/bin/python").write_text("", encoding="utf-8")
    os.chmod(repo / "tmp/paper-refine-test/bin/python", 0o755)
    fn = _shell_function(WS / "install_dependencies.sh", "test_env_activation")
    r = subprocess.run(["bash", "-c",
                        fn + '\nconda() { return 1; }\n'
                        'REPO_ROOT="$1"; ENV_NAME="paper-refine-test"; test_env_activation',
                        "_", str(repo)], capture_output=True, text=True)
    check("F139 the summary names the prefix fallback environment",
          r.stdout.strip() == f"conda activate {repo}/tmp/paper-refine-test", r.stdout)
    # F140: a PATH without `timeout` must warn, not silently drop the cap.
    binp = d / "bin"
    binp.mkdir()
    for tool in ("dirname", "date", "mkdir"):
        src = shutil.which(tool)
        if src:
            (binp / tool).symlink_to(src)
    suite_ws = d / "ws"
    (suite_ws / ".paper_test").mkdir(parents=True)
    (suite_ws / ".paper_test/hello.py").write_text('print("[ok ] hello")\n',
                                                   encoding="utf-8")
    rundir = d / "run"
    env = dict(os.environ)
    env.update({"PATH": str(binp), "PAPER_TEST_WS": str(suite_ws),
                "PAPER_TEST_RUNDIR": str(rundir),
                "PAPER_TEST_PYTHON": sys.executable,
                "PAPER_TEST_TIMEOUT": "30"})
    r = subprocess.run(["/bin/sh", str(WS / ".paper_test/run_one.sh"), "hello.py"],
                       capture_output=True, text=True, env=env)
    check("F140 a missing `timeout` is reported instead of silently uncapped",
          r.returncode == 0 and "cap is NOT enforced" in r.stderr
          and "[ok ] hello" in (rundir / "hello.py.log").read_text(encoding="utf-8"),
          r.stderr + (rundir / "hello.py.log").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# F41/F43/F45/F51/F52/F64/F65/F69/F70/F71/F72/F73/F75/F77/F79/F83/F84/F87
# F92/F95/F97/F98/F142 -- diagnostics and reader robustness
# ---------------------------------------------------------------------------
def test_remaining_batch() -> None:
    print("\n== F41-F142: diagnostics, readers and token parity ==")
    d = scratch("fix1203_batch_")
    # F41
    pkg = d / "pkg"
    pkg.mkdir()
    (pkg / "a.txt").write_text("x", encoding="utf-8")
    notdir = d / "notdir"
    notdir.write_text("x", encoding="utf-8")
    res = pp.write_final_clean_zip(pkg, notdir / "x.zip")
    check("F41 an archive reservation failure is a recorded false result",
          res.get("ok") is False and "could not write the package archive" in res.get("error", ""),
          str(res))
    # F51
    bad = d / "bad.docx"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml",
                   '<?xml version="1.0" encoding="UTF-32"?><w:document/>')
    ok, detail = pp.docx_is_readable(bad)
    check("F51 an unsupported XML encoding returns (False, detail)",
          ok is False and detail, detail)
    # F52
    argv = pp._argv_from_template(
        ["tool", "{base}", "{revised}", "{out}"],
        Path("/x/manuscript-{out}.docx"),
        Path("/x/r-{base}.docx"), Path("/x/o.docx"))
    check("F52 a brace in a file name is not substituted twice",
          argv[1].endswith("manuscript-{out}.docx")
          and argv[2].endswith("r-{base}.docx"), str(argv))
    # F64
    check("F64 codex resume strips -s/--sandbox",
          pp.resume_argv_for(["codex", "exec", "-s", "workspace-write", "-"], "sid")
          == ["codex", "exec", "resume", "sid", "-"])
    # F65
    class _C:
        root = d / "confroot"
        reports_dir = root / "reports"
        def rounds_count(self):
            return 1
        def round_get(self, r):
            return {}
    c = _C()
    c.reports_dir.mkdir(parents=True)
    (c.reports_dir / "round1_judge_conflicts.json").write_text(
        json.dumps({"counts": "x", "conflicts": []}), encoding="utf-8")
    try:
        todo = pp.write_judge_conflicts_todo(c)
        f65 = todo.is_file()
    except Exception as exc:                                        # noqa: BLE001
        f65 = False
    check("F65 a truthy non-object counts block does not crash the TODO compiler", f65)
    # F69/F70
    exe = d / "fake-render.sh"
    exe.write_text(
        '#!/bin/sh\nout=""; last="";\nwhile [ $# -gt 0 ]; do\n'
        '  case "$1" in --outdir) out="$2"; shift 2;; *) last="$1"; shift;; esac\n'
        'done\nbase=$(basename "$last" .docx)\n'
        'printf "%%PDF-1.4\\n1 0 obj\\n<<>>\\nendobj\\n%%%%EOF\\n" > "$out/$base.pdf"\n',
        encoding="utf-8")
    os.chmod(exe, 0o755)
    docx = d / "paper.docx"
    docx.write_bytes(b"PK\x03\x04dummy")
    orig_pages = pp._pdf_page_count
    pp._pdf_page_count = lambda p: 0
    try:
        r69 = pp.render_docx_visual(docx, d / "r69", renderer=("lo", str(exe)),
                                    page_images=False)
    finally:
        pp._pdf_page_count = orig_pages
    check("F69 a zero-page PDF is a failed render",
          r69.get("ok") is False and "0 pages" in r69.get("error", ""), str(r69))
    orig_which = pp.shutil.which
    pp._pdf_page_count = lambda p: 1
    pp.shutil.which = lambda n: "/bin/false" if n == "pdftoppm" else orig_which(n)
    try:
        r70 = pp.render_docx_visual(docx, d / "r70", renderer=("lo", str(exe)),
                                    page_images=True)
    finally:
        pp.shutil.which = orig_which
        pp._pdf_page_count = orig_pages
    check("F70 a failing pdftoppm pass carries a warning",
          r70.get("ok") is True and any("pdftoppm" in w for w in r70.get("warnings") or []),
          str(r70.get("warnings")))
    # F71/F72/F73
    for rel, fn in ((pp.CONCERN_REPAIR_LEDGER_REL, "concern"),
                    (pp.RESPONSE_REPAIR_LEDGER_REL, "response")):
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"rows": 5}), encoding="utf-8")
    e71 = pp.concern_repair_ledger_problems(d, {}, [], [])
    e72 = pp.response_repair_ledger_problems(d, {}, set())
    check("F71/F72 a non-list repair `rows` member is a schema error",
          e71 and e72 and "must be a list" in e71[0] and "must be a list" in e72[0],
          f"{e71} {e72}")
    p = d / "response_map.json"
    p.write_text(json.dumps({"rows": 5, "x": 1}), encoding="utf-8")
    check("F73 a non-list response_map rows member does not crash",
          pp._response_map_doc(p) == ({"x": 1}, {}))
    # F79
    huge = b"<< /Type /ObjStm /N 1 /First " + b"9" * 5000 + b" >>\nstream\nx\nendstream\nendobj"
    try:
        bodies = fmt._pdf_object_bodies(huge)
        f79 = bodies == {}
    except Exception:                                               # noqa: BLE001
        f79 = False
    check("F79 a huge /First token is skipped, not int()-ed into a crash", f79)
    # F83 (skip as root: mode-0/read-only dirs do not block root)
    if os.geteuid() != 0:
        ro = d / "ro"
        ro.mkdir()
        os.chmod(ro, 0o555)
        try:
            err = fmt._write_report(ro / "x.json", {"a": 1})
        finally:
            os.chmod(ro, 0o755)
        check("F83 an unwritable --json path is a returned error", bool(err), str(err))
    else:
        print("[skip] F83 permission fixture (the gate runs as root)")
    # F84
    node = shutil.which("node")
    if node:
        real = d / "real"
        real.mkdir()
        (real / "a.docx").write_text("x", encoding="utf-8")
        link = d / "link"
        link.symlink_to(real, target_is_directory=True)
        r = subprocess.run(
            [node, "--input-type=module", "-e",
             "import {pdfKey} from './mcp-docx-converter/in-flight.mjs';"
             f"console.log(pdfKey('{link}/a.docx'));"
             f"console.log(pdfKey('{real}/a.docx'));"],
            cwd=str(WS), capture_output=True, text=True)
        lines = [ln for ln in r.stdout.splitlines() if ln]
        check("F84 two spellings of one destination share the in-flight key",
              len(lines) == 2 and lines[0] == lines[1], r.stdout + r.stderr[-200:])
    else:
        print("[skip] node is not installed; F84's key check was not run")
    # F87
    rt = _skill_module("fix1203_rt",
                       "paper-skills/paper-revise/scripts/revision_token.py")
    pkg2 = d / "pkg2"
    pkg2.mkdir()
    (pkg2 / "a.md").write_text("payload\n", encoding="utf-8")
    (pkg2 / "PAPER-REFINE-GUIDELINE.md").write_text("ignore: F-001\n", encoding="utf-8")
    check("F87 the skill and pipeline revision tokens agree with a guideline file",
          rt.revision_token(pkg2)["token"] == pp.revision_token_for_dir(pkg2)["token"])
    # F92/F98
    cw = _skill_module("fix1203_cw", "paper-skills/paper-review/scripts/count_words.py")
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    xml = (f"<w:document {w}><w:body>"
           "<w:p><w:r><w:t>visible words here</w:t></w:r></w:p>"
           "<w:p><w:del><w:r><w:t>deleted words here</w:t></w:r></w:del></w:p>"
           "<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden words here</w:t></w:r></w:p>"
           "</w:body></w:document>")
    docx2 = d / "count.docx"
    with zipfile.ZipFile(docx2, "w") as z:
        z.writestr("word/document.xml", xml)
    text = cw.docx_paragraph_text(docx2)
    check("F92/F98 tracked-deletion and hidden text are not counted",
          "visible" in text and "deleted" not in text and "hidden" not in text, text)
    # F95
    cc = _skill_module("fix1203_cc2", "paper-skills/paper-review/scripts/convert_corpus.py")
    badz = d / "badmember.docx"
    with zipfile.ZipFile(badz, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                   'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>hi</w:t>'
                   '</w:r></w:p></w:body></w:document>')
    import struct
    b = bytearray(badz.read_bytes())
    sig = b.find(b"PK\x03\x04")
    nlen = struct.unpack_from("<H", b, sig + 26)[0]
    elen = struct.unpack_from("<H", b, sig + 28)[0]
    b[sig + 30 + nlen + elen + 2] ^= 0xFF
    badz.write_bytes(bytes(b))
    try:
        entry = cc.convert_one(str(badz), "badmember.docx")
        f95 = entry["status"] == "failed" and entry["text"] == ""
    except Exception:                                               # noqa: BLE001
        f95 = False
    check("F95 a corrupt DOCX member is a recorded failed conversion", f95)
    # F97
    work = d / "citework"
    (work / "corpus").mkdir(parents=True)
    entry_text = ("Smith, J. (2020). A study of the thing. Journal of Things 1, 1-10.")
    (work / "corpus/refs.txt").write_text(
        "References\n\n" + entry_text + "\n\n" + entry_text + "\n", encoding="utf-8")
    r = subprocess.run([sys.executable,
                        str(WS / "paper-skills/paper-review/scripts/extract_citations.py"),
                        "--work", str(work)], capture_output=True, text=True)
    art = d / "artifacts/M2_citations.json"
    dup = json.loads(art.read_text(encoding="utf-8")).get("duplicate_entry_text") if art.is_file() else {}
    check("F97 duplicate unnumbered author-year entries are reported",
          r.returncode == 0 and bool(dup), str(dup))
    # F142
    sb = d / "wq"
    (sb / "write_quality").mkdir(parents=True)
    (sb / "write_quality/RECHECK").write_text("verify\n", encoding="utf-8")
    (sb / "write_quality/CHAIN.json").write_text("{not json", encoding="utf-8")
    class _Ctx:
        def sandbox_of(self, rec):
            return sb
    try:
        pp._resume_writer_quality(_Ctx(), {"id": "wstruct1"}, [], 10)
        f142 = False
    except SystemExit as exc:
        f142 = exc.code == 3
    except Exception:                                               # noqa: BLE001
        f142 = False
    check("F142 a malformed CHAIN.json is the documented code-3 refusal", f142)


def test_repair_fixes_2026_1203() -> None:
    """Regressions for the repair_fixes round (R04-R07 of the review ledger)."""
    print("\n== repair_fixes R04-R07: static review findings ==")
    # R04: layout/package dimensions are not FMT-T9g quantities.
    tex = (r"\includegraphics[width=10cm]{fig.png} "
           r"\usepackage[margin=2cm]{geometry} "
           r"\setlength{\parindent}{2cm}\vspace{2cm} "
           r"We measured 40 mg of drug in 5 mL.")
    rows = fmt.latex_number_rows(tex)
    evidence = rows[0]["evidence"] if rows else ""
    check("R04 layout dimensions are masked, prose quantities are kept",
          bool(rows) and "2 quantity" in evidence and "40 mg" in evidence
          and "10cm" not in evidence and "2cm" not in evidence, evidence)
    # R05: only an explicit all/every/whole caveat, or an author hand-off,
    # cancels the render-evidence requirement.
    check("R05 a page-specific manuscript caveat is not global",
          pp._visual_caveat_is_global(
              "The manuscript page 4 was not visually verified.") is False)
    check("R05 an all-pages caveat is still global",
          pp._visual_caveat_is_global("All pages were not visually verified.") is True)
    check("R05 an author hand-off is still global",
          pp._visual_caveat_is_global(
              "Pages were not visually verified; the rendering is handed to the author.")
          is True)
    # R06: the top-level usage matches the parser for `decide`.
    help_run = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "--help"],
                              cwd=str(WS), capture_output=True, text=True, timeout=120)
    usage = help_run.stdout
    decide_block = usage.split("  decide  --root", 1)[-1].split("\n  ", 1)[0]
    check("R06 the decide usage no longer advertises --champion-select",
          help_run.returncode == 0 and "decide  --root" in usage
          and "--champion-select" not in decide_block, decide_block[:300])
    # R07: a regular `raw-data` blocking `raw_data/` is refused BEFORE the root
    # is created (no partial root).
    d = scratch("repair_r07_")
    src = d / "src"
    (src / "raw_data").mkdir(parents=True)
    (src / "raw_data" / "fig.png").write_bytes(b"x")
    (src / "raw-data").write_text("ordinary submission file\n", encoding="utf-8")
    (src / "main.md").write_text("# Title\n\nWe measured 40 mg.\n", encoding="utf-8")
    root = d / "root"
    setup_run = subprocess.run(
        [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
         "--root", str(root), "--source", str(src), "--rounds", "1", "--judges", "1"],
        cwd=str(WS), capture_output=True, text=True, timeout=180)
    check("R07 a blocking raw-data file is refused with code 2",
          setup_run.returncode == 2, setup_run.stderr[-300:])
    check("R07 ... and no partial root is left behind", not root.exists(),
          repr(sorted(p.name for p in root.rglob('*'))[:6]) if root.exists() else "")


def main() -> int:
    try:
        test_tex_rule_inputs()
        test_csv_surrogate()
        test_fenced_json()
        test_docs()
        test_cli_diagnostics()
        test_profile_and_feedback()
        test_record_robustness()
        test_installers()
        test_skill_scripts()
        test_alias_name_harness()
        test_remaining_batch()
        test_repair_fixes_2026_1203()
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} check(s) failed: {FAILS}")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
