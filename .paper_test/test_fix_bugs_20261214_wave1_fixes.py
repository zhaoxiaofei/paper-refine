#!/usr/bin/env python3
"""Fix-bugs regressions for run 20261214-083111, wave 1.

Every check pins a re-validated candidate from
`02_verify_findings/verified_findings/`.  The suite is hermetic: temporary
roots only, no network and no agent sessions (the profile-build paths use a
fake Popen / the repository's stub).

Run:  python3 .paper_test/test_fix_bugs_20261214_wave1_fixes.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
STUB = WS / ".paper_test" / "profile_build_stub.py"
GENERIC = WS / "venue_profiles" / "generic.json"
FAILS = []
TMPDIRS = []


def _load():
    spec = importlib.util.spec_from_file_location("fb1214_fixes", PIPELINE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fb1214_fixes"] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load()


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str = "fb1214fx_") -> Path:
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def _env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER_")}
    # `setup` asks an inference agent for a journal it was not given. The
    # runner normally supplies PAPER_INFER_AGENT_CMD=/bin/false, but the loop
    # above clears inherited PAPER_* state, so without this a suite run from
    # the gate launches a REAL `dsh` session and blocks for the inference
    # timeout (the 20261214 gate hit the 300 s test cap this way). Keep the
    # same hermetic no-op agent the runner installs.
    env.setdefault("PAPER_INFER_AGENT_CMD", '["/bin/false"]')
    env.setdefault("TMPDIR", str(scratch("fb1214env_")))
    env.update(extra)
    return env


def _cli(*args, env=None, timeout=300):
    return subprocess.run([sys.executable, str(PIPELINE), *args],
                          cwd=str(WS), capture_output=True, text=True,
                          timeout=timeout, env=env or _env())


def _setup(tmp: Path, *extra, env=None):
    src = tmp / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "main.md").write_text("# A study\n\nSome manuscript text.\n", encoding="utf-8")
    return _cli("setup", "--source", str(src), "--root", str(tmp / "root"),
                "--rounds", "1", "--judges", "1", *extra, env=env)


def _cfg(tmp: Path) -> dict:
    return json.loads((tmp / "root" / "pipeline_config.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# F03 -- the profile-build argv carries the requested journal
# ---------------------------------------------------------------------------
class _ProfilePopen:
    instances = []

    def __init__(self, cmd, **kwargs):
        self.cmd = cmd
        self.returncode = 0
        self.__class__.instances.append(self)
        pd = Path(cmd[cmd.index("--profiles-dir") + 1])
        pd.mkdir(parents=True, exist_ok=True)
        data = json.loads(GENERIC.read_text(encoding="utf-8"))
        vid = str(cmd[cmd.index("add-venue") + 1])
        data.update({"id": vid, "label": "Built Label"})
        (pd / f"{vid}.json").write_text(json.dumps(data), encoding="utf-8")

    def communicate(self, timeout=None):
        return b"", b""


def test_f03_journal_reaches_add_venue() -> None:
    print("\n== F03: profile authoring receives --journal ==")
    _ProfilePopen.instances.clear()
    args = SimpleNamespace(profile_agent_cmd=json.dumps(["/bin/false"]),
                           infer_agent_cmd=None, profile_timeout=30)
    with mock.patch.object(pp.subprocess, "Popen", _ProfilePopen):
        res = pp.build_venue_profile("distinctive", "Distinctive Journal Name", args)
    cmd = _ProfilePopen.instances[-1].cmd
    check("F03 add-venue argv carries --journal",
          "--journal" in cmd and cmd[cmd.index("--journal") + 1] == "Distinctive Journal Name",
          cmd)
    shutil.rmtree(Path(res["store"]), ignore_errors=True)


# ---------------------------------------------------------------------------
# F06 -- a timed-out build kills the whole authoring process group
# ---------------------------------------------------------------------------
def test_f06_timeout_kills_group() -> None:
    print("\n== F06: timed-out profile build kills the process group ==")
    killed = []

    class _TimeoutProc:
        returncode = None

        def __init__(self, cmd, **kwargs):
            self.cmd = cmd
            self._first = True

        def communicate(self, timeout=None):
            if self._first:
                self._first = False
                raise subprocess.TimeoutExpired(cmd="add-venue", timeout=timeout)
            return b"", b""

    args = SimpleNamespace(profile_agent_cmd=json.dumps(["/bin/false"]),
                           infer_agent_cmd=None, profile_timeout=1)
    with mock.patch.object(pp.subprocess, "Popen", _TimeoutProc), \
            mock.patch.object(pp, "_kill_process_group", side_effect=lambda p: killed.append(p)):
        try:
            pp.build_venue_profile("x", "J", args)
        except SystemExit as exc:
            code = exc.code
        else:
            code = None
    check("F06 timeout exits 2", code == 2, code)
    check("F06 the whole process group was killed", len(killed) == 1, killed)


# ---------------------------------------------------------------------------
# F04 -- a pending build does not stamp generic Article as the operator choice
# ---------------------------------------------------------------------------
def test_f04_pending_provenance() -> None:
    print("\n== F04: pending-build article-type provenance ==")
    tmp = scratch()
    proc = _setup(tmp, "--venue", "totally-new-venue", "--article-type",
                  "brief-communication", "--no-build-profile")
    cfg = _cfg(tmp)
    check("F04 setup succeeds", proc.returncode == 0, (proc.stdout + proc.stderr)[-300:])
    check("F04 generic placeholder is still documented behaviour",
          cfg.get("article_type") == "article", cfg.get("article_type"))
    check("F04 provenance names the pending build, not the operator",
          cfg.get("article_type_source") == "pending-build", cfg.get("article_type_source"))
    check("F04 the requested type survives in venue_pending",
          (cfg.get("venue_pending") or {}).get("article_type") == "brief-communication",
          cfg.get("venue_pending"))


# ---------------------------------------------------------------------------
# F07 -- recorded provenance points at the INSTALLED profile
# ---------------------------------------------------------------------------
def test_f07_provenance_is_installed_path() -> None:
    print("\n== F07: authored-profile provenance points at the installed file ==")
    tmp = scratch()
    agent = json.dumps([sys.executable, str(STUB), str(GENERIC)])
    proc = _setup(tmp, "--venue", "scientific-reports", "--profile-agent-cmd", agent,
                  env=_env(GENERIC_PROFILE=str(GENERIC)))
    cfg = _cfg(tmp)
    origin = str((cfg.get("venue_profile") or {}).get("origin") or "")
    installed = tmp / "root" / "venue_profiles" / "scientific-reports.json"
    check("F07 setup builds the profile", proc.returncode == 0 and installed.is_file(),
          (proc.stdout + proc.stderr)[-400:])
    recorded = (origin[origin.rfind("(") + 1:origin.rfind(")")]
                if "(" in origin and origin.rstrip().endswith(")") else "")
    check("F07 provenance names the installed path",
          str(installed) in origin and Path(recorded).is_file(), origin)


# ---------------------------------------------------------------------------
# F11 -- the wave-1 test assertion is no longer vacuous
# ---------------------------------------------------------------------------
def test_f11_assertion_is_real() -> None:
    print("\n== F11: the placeholder named-gap assertion cannot be vacuous ==")
    text = (WS / ".paper_test" / "test_fix_bugs_20261214_wave1.py").read_text(encoding="utf-8")
    check("F11 the unconditional `or True` is gone",
          'any("placeholder" in g for g in pp.named_gaps(ctx)) or True' not in text)


# ---------------------------------------------------------------------------
# F13/F14 -- test-harness isolation defects
# ---------------------------------------------------------------------------
def test_f13_f14_harness() -> None:
    print("\n== F13/F14: harness isolation ==")
    comp = (WS / ".paper_test" / "test_component_manifest.py").read_text(encoding="utf-8")
    check("F13 no hardcoded /tmp root", 'TemporaryDirectory(dir="/tmp")' not in comp)
    check("F13 no forced TMPDIR=/tmp", 'TMPDIR="/tmp"' not in comp)
    wiring = (WS / ".paper_test" / "test_shared_suite_wiring.py").read_text(encoding="utf-8")
    check("F14 the wiring helper clears the documented escape hatch",
          "PAPER_SKIP_SHARED_TESTS" in wiring and "keep_skip" in wiring)


# ---------------------------------------------------------------------------
# F05 -- the documented case/punctuation-insensitive marker rule is emitted
# ---------------------------------------------------------------------------
def test_f05_author_matching() -> None:
    print("\n== F05: author-marker matching folds case/space/punctuation ==")
    rule = pp.author_placeholder_rule(list(pp.DEFAULT_AUTHOR_TOKENS))
    check("F05 the rule states case/punctuation-insensitive matching",
          "ignores case" in rule and "punctuation" in rule, rule)
    check("F05 only colliding spellings are grouped as the same marker",
          '("AUTHOR_TO_COMPLETE", "AUTHOR-TO-COMPLETE", "[AUTHOR TO COMPLETE" '
          'are the SAME marker)' in rule, rule)
    same_line = next((ln for ln in rule.splitlines() if "SAME marker" in ln), "")
    check("F05 distinct configured markers are not called the same marker",
          bool(same_line) and "not-yet-filled" not in same_line
          and "still_missing" not in same_line, same_line)
    variant = pp.author_placeholder_rule(["TODO_AUTHOR", "todo-author"])
    check("F05 a variant spelling is named in the same-marker clause",
          '("TODO_AUTHOR", "todo-author" are the SAME marker)' in variant, variant)
    check("F05 the folding helper folds a hyphen/space/case variant",
          pp.author_token_key("AUTHOR-TO-COMPLETE")
          == pp.author_token_key("author to complete")
          == pp.author_token_key("AUTHOR_TO_COMPLETE"))


# ---------------------------------------------------------------------------
# F15 -- public documentation matches the legacy NBT fallback
# ---------------------------------------------------------------------------
def test_f15_docs() -> None:
    print("\n== F15: documented no-venue fallback ==")
    doc = pp.__doc__ or ""
    check("F15 the false generic-root claim is gone",
          "a root with no decided venue falls back" not in doc)
    check("F15 the legacy fallback is named",
          "legacy root" in doc and "nature-biotechnology" in doc, doc[:120])


# ---------------------------------------------------------------------------
# F16 -- glob metacharacters in the root name
# ---------------------------------------------------------------------------
def test_f16_glob_metacharacters() -> None:
    print("\n== F16: glob metacharacters in a root name ==")
    base = scratch()
    root = base / "r[1]"
    (root / "corpus_r[1]-0x000000000001").mkdir(parents=True)
    (root / "corpus_r[1]-0x000000000002").mkdir()
    check("F16 the tokenized corpus is resolved",
          pp.final_clean_dirname(root) == "corpus_r[1]-0x000000000002",
          pp.final_clean_dirname(root))
    pp._archive_superseded_corpora(SimpleNamespace(root=root),
                                   "corpus_r[1]-0x000000000002")
    check("F16 the superseded corpus is archived",
          not (root / "corpus_r[1]-0x000000000001").exists())


# ---------------------------------------------------------------------------
# F17 -- sync-code preserves a root-only authored profile
# ---------------------------------------------------------------------------
def test_f17_root_only_profile_survives_sync() -> None:
    print("\n== F17: root-only venue profile survives sync ==")
    base = scratch()
    src = base / "src" / "venue_profiles"
    dst = base / "root" / "venue_profiles"
    src.mkdir(parents=True)
    dst.mkdir(parents=True)
    (src / "generic.json").write_text("{}", encoding="utf-8")
    (dst / "generic.json").write_text("{}", encoding="utf-8")
    (dst / "authored.json").write_text('{"id":"authored"}', encoding="utf-8")
    pp.copy_asset_dirs(base / "src", base / "root", names=("venue_profiles",))
    check("F17 the maintained profile is present", (dst / "generic.json").is_file())
    check("F17 the root-only authored profile is preserved",
          (dst / "authored.json").is_file(),
          sorted(p.name for p in dst.iterdir()))


# ---------------------------------------------------------------------------
# F18 -- the no-round decision record satisfies its own invariant checker
# ---------------------------------------------------------------------------
def test_f18_no_round_record_is_valid() -> None:
    print("\n== F18: no-round decision.json passes decision_record_problems ==")
    tmp = scratch()
    proc = _setup(tmp, "--venue", "generic")
    dec = _cli("decide", "--root", str(tmp / "root"))
    doc = json.loads((tmp / "root" / "reports" / "decision.json").read_text(encoding="utf-8"))
    problems = pp.decision_record_problems(doc)
    check("F18 setup/decide ran", proc.returncode == 0 and dec.returncode == 2,
          (dec.stdout + dec.stderr)[-300:])
    check("F18 no invariant problem", problems == [], problems)
    check("F18 the certification axis is BLOCKED/5",
          (doc.get("certification") or {}).get("integrity") == "blocked"
          and (doc.get("certification") or {}).get("exit_code") == 5,
          doc.get("certification"))


# ---------------------------------------------------------------------------
# F21 -- compaction records real before/after bytes
# ---------------------------------------------------------------------------
def test_f21_compaction_bytes() -> None:
    print("\n== F21: compaction records measured bytes ==")
    root = scratch() / "root"
    runs = root / "runs"
    for name in ("r1_a2_revise", "r1_a2r_repair"):
        d = runs / name / "base"
        d.mkdir(parents=True)
        (d / "payload.bin").write_bytes(b"x" * 4096)
    rep = pp.compact_runs(root, mode="hardlink")
    check("F21 one tree was relinked", rep.get("relinked") == 1, rep.get("relinked"))
    check("F21 bytes_before is measured", rep.get("bytes_before", 0) >= 8192,
          rep.get("bytes_before"))
    check("F21 bytes_after is measured after the safe copy pass (F02)",
          rep.get("bytes_after") == rep.get("bytes_before") == 8192
          and rep.get("errors") == [],
          (rep.get("bytes_before"), rep.get("bytes_after"), rep.get("errors")))


# ---------------------------------------------------------------------------
# F23 -- status only advertises a report that exists
# ---------------------------------------------------------------------------
def test_f23_status_report_path() -> None:
    print("\n== F23: status does not print a missing report ==")
    tmp = scratch()
    _setup(tmp, "--venue", "generic")
    before = _cli("status", "--root", str(tmp / "root"))
    out = before.stdout + before.stderr
    check("F23 a fresh root says decide has not run",
          "no decision report yet" in out and "runnable report:" not in out,
          out[-400:])
    report = tmp / "root" / "reports" / "DECISION_REPORT.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("# report\n", encoding="utf-8")
    after = _cli("status", "--root", str(tmp / "root"))
    check("F23 an existing report is advertised",
          "runnable report:" in (after.stdout + after.stderr),
          (after.stdout + after.stderr)[-300:])


# ---------------------------------------------------------------------------
# F27 -- the submission zip refuses traversal paths
# ---------------------------------------------------------------------------
def test_f27_submission_zip_traversal() -> None:
    print("\n== F27: submission zip refuses .. and absolute paths ==")
    base = scratch()
    pkg = base / "pkg"
    (pkg / "submission").mkdir(parents=True)
    (pkg / "submission" / "main.txt").write_text("ok", encoding="utf-8")
    (base / "outside").mkdir()
    (base / "outside" / "secret.txt").write_text("SECRET", encoding="utf-8")
    z = pkg / "evil.zip"
    res = pp.write_submission_zip(pkg, z, ["submission/../../outside/secret.txt"])
    check("F27 traversal is refused", not z.exists() and not res.get("ok"), res)
    good = pkg / "good.zip"
    res2 = pp.write_submission_zip(pkg, good, ["submission/main.txt"])
    check("F27 a real submitted file still archives",
          res2.get("ok") and zipfile.ZipFile(good).namelist() == ["submission/main.txt"],
          res2)


# ---------------------------------------------------------------------------
# F32 -- a list label_map does not abort the raw-score writer
# ---------------------------------------------------------------------------
def test_f32_list_label_map() -> None:
    print("\n== F32: a list label_map is tolerated ==")
    reports = scratch() / "reports"
    reports.mkdir()
    rec = {"id": "j1", "judge_index": 1, "target_id": "a2",
           "label_map": ["a2"],
           "scores": {"comparisons": [{"opponent_label": "a1", "score": 1}]}}
    ctx = SimpleNamespace(reports_dir=reports,
                          runs=lambda kind, round_no: [rec])
    pp.write_raw_scores(ctx, [{"round": 1}])
    text = (reports / "raw_scores.csv").read_text(encoding="utf-8")
    check("F32 the audit writer completed", "j1" in text and "a1" in text, text)


# ---------------------------------------------------------------------------
# F33 -- a manual pause is INFO, keeps exit 3 and does not trip --fail-tier
# ---------------------------------------------------------------------------
def test_f33_manual_pause_is_not_retry_exhaustion() -> None:
    print("\n== F33: a deliberate manual pause is recorded as a pause ==")
    tmp = scratch()
    _setup(tmp, "--venue", "generic")
    res = _cli("run", "--root", str(tmp / "root"), "--manual", "--no-wait",
               "--fail-tier", "warning", timeout=180)
    out = res.stdout + res.stderr
    check("F33 a manual pause exits 3", res.returncode == 3,
          out[-400:])
    check("F33 the pause is recorded as MANUAL_PAUSE",
          "TIER-INFO-MANUAL_PAUSE" in out, out[-400:])
    check("F33 no RETRY_EXHAUSTED is recorded", "RETRY_EXHAUSTED" not in out)
    run = json.loads((tmp / "root" / ".recovery" / "run.json").read_text(encoding="utf-8"))
    check("F33 the run is not marked failed", run.get("status") != "failed",
          run.get("status"))


# ---------------------------------------------------------------------------
# R02/F33 -- a journal-finalization manual pause is a pause, not retry exhaustion
# ---------------------------------------------------------------------------
def test_r02_journal_finalize_manual_pause() -> None:
    print("\n== R02/F33: a journal-finalization manual pause stays INFO and exit 3 ==")
    agent = json.dumps([sys.executable, str(WS / ".paper_test" / "stub_agent.py")])
    judge = json.dumps([sys.executable, str(WS / ".paper_test" / "stub_judge.py")])
    for mode in ("resubmit", "major"):
        tmp = scratch("fb1214r02_")
        try:
            src = tmp / "src"
            (src / "raw-data").mkdir(parents=True)
            fb = src / "human-review-feedback"
            (fb / "original_submission").mkdir(parents=True)
            (src / "submit-manuscript.txt").write_text(
                "Abstract\nWe used scRNA-seq to profile the cells.\n\n"
                "Introduction\nscRNA-seq was performed once and the claims follow.\n",
                encoding="utf-8")
            (fb / "reviewer.txt").write_text(
                "Reviewer 1:\n\n1. The sample size is too small and the claims are "
                "too strong for the evidence.\n", encoding="utf-8")
            (fb / "original_submission" / "submitted_manuscript.txt").write_text(
                "Abstract\nThe version the reviewers saw.\n", encoding="utf-8")
            root = tmp / "root"
            setup = _cli("setup", "--source", str(src), "--root", str(root),
                         "--rounds", "1", "--revises", "1", "--integrators", "0x0",
                         "--judges", "1", "--revision-mode", mode,
                         "--journal", "iScience", "--venue", "generic")
            check(f"R02 {mode}: setup succeeds", setup.returncode == 0,
                  (setup.stdout + setup.stderr)[-300:])
            round_run = _cli("run", "--root", str(root), "--only", "1",
                             "--agent-cmd", agent, "--judge-agent-cmd", judge,
                             "--timeout", "120", "--retries", "0", timeout=300)
            check(f"R02 {mode}: round 1 completes before finalization",
                  round_run.returncode == 0,
                  (round_run.stdout + round_run.stderr)[-400:])
            pause = _cli("run", "--root", str(root), "--manual", "--no-wait",
                         "--only", "response", "--fail-tier", "warning", timeout=180)
            out = pause.stdout + pause.stderr
            check(f"R02 {mode}: the finalization pause exits 3",
                  pause.returncode == 3, str(pause.returncode) + " " + out[-300:])
            check(f"R02 {mode}: the pause is recorded as MANUAL_PAUSE",
                  "TIER-INFO-MANUAL_PAUSE" in out, out[-400:])
            check(f"R02 {mode}: no RETRY_EXHAUSTED is recorded",
                  "RETRY_EXHAUSTED" not in out, out[-400:])
            run = json.loads((root / ".recovery" / "run.json").read_text(encoding="utf-8"))
            check(f"R02 {mode}: the run is not marked failed",
                  run.get("status") != "failed", run.get("status"))
        finally:
            pp.rmtree_force(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# F35 -- only real corpus artifacts are archived
# ---------------------------------------------------------------------------
def test_f35_corpus_prefix_filter() -> None:
    print("\n== F35: corpus* is not a blanket archive glob ==")
    root = scratch() / "root"
    (root / "reports").mkdir(parents=True)
    (root / "corpus_notes").mkdir()
    (root / "corpus_notes" / "note.md").write_text("operator note", encoding="utf-8")
    published = root / f"corpus_{root.name}-0x000000000001"
    published.mkdir()
    ctx = SimpleNamespace(root=root, reports_dir=root / "reports")
    moved = pp.archive_decision_artifacts(ctx, "test")
    check("F35 the unrelated corpus_notes is untouched", (root / "corpus_notes").is_dir())
    check("F35 the published corpus was archived", published.name in moved, moved)


# ---------------------------------------------------------------------------
# F37 -- the authored README row is installed
# ---------------------------------------------------------------------------
def test_f37_readme_row() -> None:
    print("\n== F37: the authored venue_profiles/README row is merged ==")
    base = scratch()
    store = base / "store"
    store.mkdir()
    (store / "x.json").write_text(json.dumps({"id": "x", "label": "X"}), encoding="utf-8")
    (store / "README.md").write_text(
        "# Venues\n\n## Shipped profiles\n\n| `x` | authored X |\n", encoding="utf-8")
    root = base / "root"
    (root / "venue_profiles").mkdir(parents=True)
    (root / "venue_profiles" / "README.md").write_text(
        "# Venues\n\n## Shipped profiles\n\n| `generic` | old |\n", encoding="utf-8")
    pp._install_built_venue_profile(root, {"id": "x", "store": store})
    readme = (root / "venue_profiles" / "README.md").read_text(encoding="utf-8")
    check("F37 the authored row is present", "`x`" in readme and "authored X" in readme, readme)
    check("F37 the shipped row still exists", "`generic`" in readme, readme)


# ---------------------------------------------------------------------------
# F38 -- credentials in the profile-build argv are redacted
# ---------------------------------------------------------------------------
def test_f38_redacted_console() -> None:
    print("\n== F38: profile-build console redacts credentials ==")
    args = SimpleNamespace(
        profile_agent_cmd=json.dumps(["/bin/false", "--api-key", "sk-SECRET-TOKEN-123"]),
        infer_agent_cmd=None, profile_timeout=30)
    buf = io.StringIO()
    with mock.patch.object(pp.subprocess, "Popen", _ProfilePopen):
        with redirect_stdout(buf):
            res = pp.build_venue_profile("redacted", "J", args)
    out = buf.getvalue()
    check("F38 the secret value is not printed", "sk-SECRET-TOKEN-123" not in out, out)
    check("F38 the split flag value is masked", "[REDACTED]" in out, out)
    check("F38 redact_argv masks a generic split flag",
          pp.redact_argv(["--token", "sk-X"]) == ["--token", "[REDACTED]"])
    shutil.rmtree(Path(res["store"]), ignore_errors=True)


# ---------------------------------------------------------------------------
# F39 -- a byte-identical hyperlink is copied verbatim
# ---------------------------------------------------------------------------
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _hyperlink_docx(path: Path, target: str) -> None:
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>'
           '<w:p><w:hyperlink r:id="rId1"><w:r><w:t>Visit example</w:t></w:r>'
           '</w:hyperlink></w:p></w:body></w:document>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">'
            f'<Relationship Id="rId1" Type="{R_NS}/hyperlink" Target="{target}" '
            'TargetMode="External"/></Relationships>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
          'package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.'
          'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                 'relationships">'
                 f'<Relationship Id="rId1" Type="{R_NS}/officeDocument" '
                 'Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", rels)


def test_f39_identical_hyperlink() -> None:
    print("\n== F39: a byte-identical hyperlink is not a paragraph change ==")
    base = scratch()
    src = base / "same.docx"
    out = base / "out.docx"
    _hyperlink_docx(src, "https://example.org")
    res = pp.builtin_tracked_changes(src, src, out)
    with zipfile.ZipFile(out) as z:
        body = z.read("word/document.xml").decode("utf-8")
    check("F39 no paragraph was inserted/deleted",
          res.get("paragraphs_inserted") == 0 and res.get("paragraphs_deleted") == 0, res)
    check("F39 no relationship id was remapped", "rIdP1" not in body, body)


# ---------------------------------------------------------------------------
# F40 -- a UTF-16 content-types Override is pruned
# ---------------------------------------------------------------------------
def test_f40_utf16_content_types() -> None:
    print("\n== F40: a UTF-16 Override for a dropped part is pruned ==")
    raw = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
           '<Override PartName="/docProps/thumbnail.jpeg" ContentType="image/jpeg"/>'
           '<Override PartName="/word/document.xml" ContentType="application/xml"/>'
           '</Types>').encode("utf-16")
    notes = []
    out = pp._prune_dropped_part_references(
        raw, "[Content_Types].xml", {"docprops/thumbnail.jpeg"}, notes)
    check("F40 the dangling Override is gone", b"thumbnail" not in out)
    check("F40 UTF-16 is preserved", out.startswith(b"\xff\xfe") and out.decode("utf-16"))
    check("F40 the removal is recorded", any("thumbnail" in n for n in notes), notes)


# ---------------------------------------------------------------------------
# F41 -- a live \else branch is kept
# ---------------------------------------------------------------------------
def test_f41_tex_else_branch() -> None:
    print("\n== F41: \\iffalse ... \\else ... \\fi keeps the live branch ==")
    text = (r"\iffalse DRAFT \else \documentclass{article}"
            r"\begin{document}LIVE\end{document} \fi")
    stripped = pp._strip_tex_if_false(text)
    check("F41 the live documentclass survives", "\\documentclass" in stripped, stripped)
    d = scratch()
    (d / "main.tex").write_text(text, encoding="utf-8")
    check("F41 the real LaTeX root is listed", pp.latex_root_documents(d) == ["main.tex"],
          pp.latex_root_documents(d))


# ---------------------------------------------------------------------------
# F42 -- a str redline payload is encoded, not raised
# ---------------------------------------------------------------------------
def test_f42_str_payload() -> None:
    print("\n== F42: a str redline payload is written as bytes ==")
    class _Engine:
        def __init__(self, *a):
            pass

        def run_redline(self, *a):
            return "<w:document/>", "", ""

    base = scratch()
    src = base / "b.docx"
    rev = base / "r.docx"
    out = base / "o.docx"
    src.write_bytes(b"x")
    rev.write_bytes(b"y")
    with mock.patch.dict(sys.modules, {"python_redlines": SimpleNamespace(DocxodusEngine=_Engine)}):
        res = pp._redlines_inproc(src, rev, out)
    check("F42 the in-process attempt succeeds", res.get("ok") is True, res)
    check("F42 the text payload was encoded", out.read_bytes() == b"<w:document/>",
          out.read_bytes() if out.exists() else "missing")


# ---------------------------------------------------------------------------
# F43 -- a1's tracking .tex is compiled too
# ---------------------------------------------------------------------------
def test_f43_a1_tracking_pdf() -> None:
    print("\n== F43: a1's tracking .tex gets a tracking PDF ==")
    root = scratch()
    rel = "tracking/r1_a1/original/main.tracking-original.tex"
    tex = root / rel
    tex.parent.mkdir(parents=True)
    tex.write_text(r"\documentclass{article}\begin{document}x\end{document}",
                   encoding="utf-8")
    row = {"ok": True, "tool": "latexdiff", "in_package": None, "out": rel,
           "ext": ".tex", "revised_rel": "main.tex", "baseline": "original"}
    calls = []

    def _fake_compile(pkg, rel_in_pkg, out_pdf, **kwargs):
        calls.append((pkg, rel_in_pkg, out_pdf))
        return {"ok": True, "pages": 1, "tool": "fake",
                "pdf_distill": {"ok": True}}

    with mock.patch.object(pp, "compile_latex_pdf", side_effect=_fake_compile):
        pp.compile_tracking_pdfs(SimpleNamespace(root=root),
                                 {"comparisons": [row]}, quiet=True)
    check("F43 the a1 tracking .tex was compiled", len(calls) == 1, calls)
    check("F43 the row records the PDF", row.get("pdf_ok") is True and row.get("pdf"),
          {k: row.get(k) for k in ("pdf", "pdf_ok", "pdf_in_package")})
    # R03: a stored PRE-FIX a1 row has in_package=None and no PDF outcome. The
    # freshness gate must report it stale so the fixed compiler backfills it.
    stored_root = scratch()
    base_doc = stored_root / "non-revised"
    rev_doc = stored_root / "runs" / "r1_a1" / "base"
    base_doc.mkdir(parents=True)
    rev_doc.mkdir(parents=True)
    (base_doc / "main.tex").write_text("same", encoding="utf-8")
    (rev_doc / "main.tex").write_text("same", encoding="utf-8")
    tex_rel = "tracking/r1_a1/original/main.tracking-original.tex"
    a1_tex = stored_root / tex_rel
    a1_tex.parent.mkdir(parents=True)
    a1_tex.write_text(r"\documentclass{article}\begin{document}x\end{document}",
                      encoding="utf-8")
    stored = {"comparisons": [{
        "ok": True, "tool": "latexdiff", "in_package": None,
        "out": tex_rel, "out_sha256": pp.sha256_file(a1_tex),
        "ext": ".tex", "revised_rel": "main.tex", "baseline": "original",
        "base_rel": "main.tex",
        "base_digest": pp.sha256_file(base_doc / "main.tex"),
        "cand_digest": pp.sha256_file(rev_doc / "main.tex")}],
        "skipped": []}
    ctx = SimpleNamespace(root=stored_root)
    baselines = [("original", [(base_doc, "", ())], "")]
    srcs = [(rev_doc, "", ())]
    check("R03 a stored a1 .tex row without a PDF outcome is stale",
          pp.tracking_entry_is_fresh(ctx, stored, baselines, srcs) is False)
    pdf_rel = "tracking/r1_a1/original/main.tracking-original.pdf"
    pdf = stored_root / pdf_rel
    pdf.write_bytes(b"%PDF-1.4\n")
    stored["comparisons"][0].update({
        "pdf_ok": True, "pdf": pdf_rel, "pdf_in_package": pdf_rel,
        "pdf_sha256": pp.sha256_file(pdf)})
    check("R03 a stored a1 row with a recorded valid PDF is fresh",
          pp.tracking_entry_is_fresh(ctx, stored, baselines, srcs) is True)


def main() -> int:
    tests = [
        test_f03_journal_reaches_add_venue,
        test_f04_pending_provenance,
        test_f06_timeout_kills_group,
        test_f07_provenance_is_installed_path,
        test_f11_assertion_is_real,
        test_f13_f14_harness,
        test_f05_author_matching,
        test_f15_docs,
        test_f16_glob_metacharacters,
        test_f17_root_only_profile_survives_sync,
        test_f18_no_round_record_is_valid,
        test_f21_compaction_bytes,
        test_f23_status_report_path,
        test_f27_submission_zip_traversal,
        test_f32_list_label_map,
        test_f33_manual_pause_is_not_retry_exhaustion,
        test_r02_journal_finalize_manual_pause,
        test_f35_corpus_prefix_filter,
        test_f37_readme_row,
        test_f38_redacted_console,
        test_f39_identical_hyperlink,
        test_f40_utf16_content_types,
        test_f41_tex_else_branch,
        test_f42_str_payload,
        test_f43_a1_tracking_pdf,
    ]
    for t in tests:
        try:
            t()
        except Exception as exc:  # noqa: BLE001
            check(f"{t.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
