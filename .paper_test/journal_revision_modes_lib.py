#!/usr/bin/env python3
"""The four journal revision modes, end to end (offline stub agents).

Run:  one of the `test_journal_revision_modes_*_*.py` parts.

    option 1  transfer   revise for a NEW journal; NO response letter; rewrites allowed
    option 2  resubmit   new submission to the SAME journal; response letter REQUIRED
    option 3  major      major revision; response letter REQUIRED; concern-scoped edits only
    option 4  minor      as 3, minor revision

The modes read the editors'/reviewers' feedback (here
`raw-data/iScience_feedback_from_reviewers_and_editors.txt`), enumerate it into a
concern ledger, and -- for modes 2-4 -- write the point-by-point response letter
and assemble `journal_submission/` WITHOUT the raw-data evidence area.

The last section pins the most important compatibility rule: with no
`--revision-mode` (the default) the historical workflow is unchanged -- the
round plan has no journal stages, the review prompt carries no journal block,
and the config records no mode (which means "continue").
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
STUB = WS / ".paper_test" / "stub_agent.py"
STUB_JUDGE = WS / ".paper_test" / "stub_judge.py"
spec = importlib.util.spec_from_file_location("paper_jr", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_jr"] = nb
spec.loader.exec_module(nb)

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


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def run_cli(*argv, timeout=600):
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *map(str, argv)],
                          capture_output=True, text=True, timeout=timeout)


def build_source(root: Path, with_code: bool = False) -> Path:
    src = root / "src"
    (src / "raw-data").mkdir(parents=True)
    (src / "human-review-feedback").mkdir(parents=True)
    if with_code:
        # The analysis-code area: revision content like the documents, but not
        # part of the submission unless the root ships it (see
        # publish_journal_submission).
        (src / "code").mkdir(parents=True)
        (src / "code" / "analysis.py").write_text("print('analysis')\n", encoding="utf-8")
    (src / "submit-manuscript.txt").write_text(
        "Abstract\nWe used scRNA-seq to profile the cells.\n\n"
        "Introduction\nscRNA-seq was performed once and the claims follow.\n", encoding="utf-8")
    # The real editors'/reviewers' comments live in their own area now; the file
    # name is deliberately NOT English, to pin the area-based detection.
    (src / "human-review-feedback" / "审稿意见.txt").write_text(
        "Reviewer 1:\n\n"
        "1. The sample size is too small and the claims are too strong for the evidence.\n\n"
        "2. The methods do not describe the sequencing depth or the number of cells profiled.\n",
        encoding="utf-8")
    # ... and a previous response is context, never a concern source.
    (src / "human-review-feedback" / "response_to_reviewers.txt").write_text(
        "Dear editor, in the previous round we promised new experiments.\n", encoding="utf-8")
    # ... and the manuscript version those reviewers actually saw is EVIDENCE,
    # never the current submission and never a feedback document.
    (src / "human-review-feedback" / "original_submission").mkdir()
    (src / "human-review-feedback" / "original_submission" / "submitted_manuscript.txt").write_text(
        "Abstract\nThe version the reviewers saw; the current corpus has moved on.\n",
        encoding="utf-8")
    return src


def setup_and_run(tmp: Path, mode: str, *, rewrites: int = 0, judges: int = 1,
                  target: str = "iScience", source_journal: str = "iScience",
                  with_code: bool = False, extra_source_files: dict = None) -> Path:
    src = build_source(tmp, with_code=with_code)
    for rel, text in (extra_source_files or {}).items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    root = tmp / "root"
    _profile_stub = [sys.executable, str(WS / ".paper_test" / "profile_build_stub.py"),
                     str(WS / "venue_profiles" / "generic.json")]
    _saved_profile_env = os.environ.get("PAPER_PROFILE_AGENT_CMD")
    os.environ["PAPER_PROFILE_AGENT_CMD"] = json.dumps(_profile_stub)
    try:
        r = run_cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--rewrites", str(rewrites), "--revises", "1",
                "--integrators", "0x0", "--judges", str(judges),
                "--revision-mode", mode,
                "--journal-feedback-from", source_journal, "--journal", target,
                    "--concerns-audit", "on", "--response-audit", "on")
    finally:
        if _saved_profile_env is None:
            os.environ.pop("PAPER_PROFILE_AGENT_CMD", None)
        else:
            os.environ["PAPER_PROFILE_AGENT_CMD"] = _saved_profile_env
    if r.returncode != 0:
        raise RuntimeError(f"setup failed: {r.stdout[-500:]}{r.stderr[-500:]}")
    argv = ["run", "--root", str(root),
            "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
            "--judge-agent-cmd", json.dumps([sys.executable, str(STUB_JUDGE)]),
            "--timeout", "300", "--retries", "0"]
    r = run_cli(*argv)
    if r.returncode != 0:
        raise RuntimeError(f"run failed: {r.stdout[-1500:]}{r.stderr[-800:]}")
    return root


def submission_files(root: Path) -> list:
    d = root / "journal_submission"
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()) \
        if d.is_dir() else []


def test_response_postcheck_verifies_its_input_manifest():
    """The response stage must byte-verify the package copy its letter cites.

    `postcheck_response` was the only content postcheck that did not call
    `input_mismatches()`, so a letter session could rewrite
    `runs/<r>_response/target/` -- the copy the letter's change/new-data
    citations are checked against -- and the attempt still passed (ok=True,
    the run marked done), while the shipped `journal_submission/` described a
    package that was never verified.
    """
    print()
    print("== J11: the response postcheck verifies its recorded input manifest ==")
    tmp = scratch("paper_jr_respinput_")
    root = setup_and_run(tmp, "resubmit")
    ctx = nb.Ctx(root)
    ctx.load()
    rec = ctx.run("r1_response")
    ok, errs, _w, _x = nb.postcheck_response(ctx, rec)
    check("J11 the pristine response attempt passes", ok, str(errs)[:200])
    victim = ctx.sandbox_of(rec) / "target" / "submit-manuscript.txt"
    check("J11 the response sandbox carries the staged target/", victim.is_file(), str(victim))
    victim.write_text("TAMPERED BY THE LETTER SESSION\n", encoding="utf-8")
    check("J11 input_mismatches names the rewritten target/",
          any("target/ was modified" in e for e in nb.input_mismatches(ctx, rec)),
          str(nb.input_mismatches(ctx, rec)))
    ok2, errs2, _wsent1, _x2 = nb.postcheck_response(ctx, rec)
    check("J11 the tampered response attempt fails", not ok2 and errs2, str(errs2)[:200])


def test_integrator_reset_reaches_the_response_letter():
    """A retried integration run must also reset the response letter.

    `revalidate_round_inputs` declared the letter a dependent of every
    integration run (the letter describes the package those runs produced), but
    the judge-dependency loop then OVERWROTE each integration run's dependent
    list, so a stale letter stayed `done` after its package was rebuilt. Same
    bug the pool-member loop documents one branch below.
    """
    print()
    print("== J10: an integrator reset resets the response letter ==")
    tmp = scratch("paper_jr_integ_")
    src = build_source(tmp)
    root = tmp / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root),
                "--rounds", "1", "--rewrites", "1", "--revises", "1",
                "--integrators", "0x1", "--judges", "1",
                "--revision-mode", "resubmit", "--journal", "iScience")
    check("J10 setup succeeds", r.returncode == 0, r.stderr[-200:])
    r = run_cli("run", "--root", str(root),
                "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
                "--judge-agent-cmd", json.dumps([sys.executable, str(STUB_JUDGE)]),
                "--timeout", "300", "--retries", "0")
    check("J10 the round completes with an integration arm", r.returncode == 0,
          r.stdout[-300:])
    ctx = nb.Ctx(root)
    ctx.load()
    i1 = ctx.sandbox_of(ctx.run("r1_i1"))
    donor = sorted(p.name for p in (i1 / "others").iterdir() if p.name != "a1")[0]
    target = i1 / "others" / donor / "submit-manuscript.txt"
    target.write_text(target.read_text(encoding="utf-8") + "\nTAMPER\n", encoding="utf-8")
    reset = nb.revalidate_round_inputs(ctx, 1)
    check("J10 the tampered integrator resets",
          "r1_i1" in reset and ctx.run("r1_i1")["status"] == "stale", str(reset))
    check("J10 the response letter resets with it",
          "r1_response" in reset and ctx.run("r1_response")["status"] == "stale", str(reset))


def test_scoped_prune_keeps_a_published_winner():
    """`prune --yes` must never delete a completed round's published winner.

    In a scoped mode the round record pointed INSIDE the revision sandbox, so
    prune removed it and the next `run` died in pinned_integrity; the scoped
    winner is now published under --root like every other round, and the small
    journal-stage sandboxes the submission is rebuilt from are preserved.
    """
    print()
    print("== J12: prune keeps the scoped round's published winner ==")
    tmp = scratch("paper_jr_prune_")
    src = build_source(tmp)
    root = tmp / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root),
                "--revision-mode", "major", "--journal", "iScience")
    check("J12 setup succeeds", r.returncode == 0, r.stderr[-200:])
    r = run_cli("run", "--root", str(root),
                "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
                "--judge-agent-cmd", json.dumps([sys.executable, str(STUB_JUDGE)]),
                "--timeout", "300", "--retries", "0")
    check("J12 the scoped round completes", r.returncode == 0, r.stdout[-300:])
    rec = json.loads((root / "state.json").read_text(encoding="utf-8"))["rounds"]["1"]
    check("J12 the winner is published under --root",
          rec.get("winner_dir") == "round1_winner"
          and (root / "round1_winner").is_dir()
          and (root / "round1_winner" / "submit-manuscript.txt").is_file(),
          str(rec.get("winner_dir")))
    r = run_cli("prune", "--root", str(root), "--yes", "--keep-latest", "0")
    check("J12 prune completes", r.returncode == 0, r.stdout[-200:])
    check("J12 the published winner survives the prune",
          (root / "round1_winner" / "submit-manuscript.txt").is_file())
    r = run_cli("run", "--root", str(root),
                "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
                "--timeout", "300", "--retries", "0")
    check("J12 a completed root still runs after the prune",
          r.returncode == 0 and (root / "runs" / "r1_a2_revise").is_dir(),
          (r.stdout + r.stderr)[-300:])


def test_leaving_a_scoped_mode_restores_the_default_plan():
    """`set-revision-mode continue` must restore the historical plan.

    Switching to major/minor rewrote rounds/rewrites/revises/integrators and
    audit=off; switching back only recorded the mode, leaving a root on the
    scoped plan whose `journal_is_scoped` was already false -- neither the
    documented default workflow nor a scoped revision.
    """
    print()
    print("== J13: leaving a scoped mode restores the default plan ==")
    tmp = scratch("paper_jr_restore_")
    src = build_source(tmp)
    root = tmp / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root), "--rounds", "3")
    check("J13 setup succeeds", r.returncode == 0, r.stderr[-200:])
    r = run_cli("set-revision-mode", "major", "--root", str(root))
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J13 major normalises the plan",
          r.returncode == 0 and cfg["rounds"] == 1 and list(cfg["rewrites"]) == [0]
          and cfg["audit"] == "off", json.dumps({k: cfg.get(k) for k in
                                                 ("rounds", "rewrites", "audit")}))
    r = run_cli("set-revision-mode", "continue", "--root", str(root))
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J13 continue restores the historical plan",
          r.returncode == 0 and cfg["revision_mode"] == "continue"
          and cfg["rounds"] == 3 and list(cfg["rewrites"]) != [0]
          and cfg["audit"] != "off",
          json.dumps({k: cfg.get(k) for k in ("revision_mode", "rounds", "rewrites", "audit")}))


def test_review_split_keeps_journal_stages_fresh():
    """`--review-split` must not drop the journal stages from the order.

    The split branch REPLACED the freshness order instead of inserting review
    session B, so a stale feedback/concerns/response sandbox was never
    revalidated in a split run, and the letter stayed `done`.
    """
    print()
    print("== J11: --review-split keeps the journal stages in the freshness order ==")
    tmp = scratch("paper_jr_split_")
    src = build_source(tmp)
    root = tmp / "root"
    _profile_stub = [sys.executable, str(WS / ".paper_test" / "profile_build_stub.py"),
                     str(WS / "venue_profiles" / "generic.json")]
    _saved_profile_env = os.environ.get("PAPER_PROFILE_AGENT_CMD")
    os.environ["PAPER_PROFILE_AGENT_CMD"] = json.dumps(_profile_stub)
    try:
        r = run_cli("setup", "--source", str(src), "--root", str(root),
                    "--rounds", "1", "--rewrites", "1", "--revises", "1",
                    "--integrators", "0x0", "--judges", "1",
                    "--revision-mode", "resubmit", "--journal", "iScience",
                    "--review-split", "phases")
    finally:
        if _saved_profile_env is None:
            os.environ.pop("PAPER_PROFILE_AGENT_CMD", None)
        else:
            os.environ["PAPER_PROFILE_AGENT_CMD"] = _saved_profile_env
    check("J11 setup succeeds", r.returncode == 0, r.stderr[-200:])
    ctx = nb.Ctx(root)
    ctx.load()
    check("J11 the split is recorded", nb.review_split_of(ctx) == "phases",
          str(nb.review_split_of(ctx)))
    # A1 is the real base; make it done so the journal stages have a current
    # upstream to be compared against.
    nb.materialize_a1(ctx, 1)
    a1 = ctx.run(nb.rid_a1(1))
    a1["status"] = "done"
    a1_sb = ctx.sandbox_of(a1)

    # Synthetic done sandboxes for the stages the check reads.
    def done(rid: str, dirs: list) -> Path:
        sb = ctx.root / "runs" / rid
        for d in dirs:
            (sb / d).mkdir(parents=True, exist_ok=True)
            (sb / d / "a.txt").write_text("content", encoding="utf-8")
        ctx.state.setdefault("runs", {})[rid] = {
            "id": rid, "kind": rid.split("_", 1)[1], "round": 1, "status": "done",
            "sandbox": f"runs/{rid}", "attempts": 1, "created": nb.utcnow()}
        return sb
    fb = done("r1_feedback", ["concerns"])
    shutil.copytree(a1_sb / "base", fb / "base")
    resp = done("r1_response", ["concerns"])
    done("r1_guided_review", ["base"])
    done("r1_guided_review_b", ["review"])
    done("r1_wstruct1", ["base"])
    (resp / "concerns" / "a.txt").write_text("content", encoding="utf-8")
    ctx.save_state()
    # Drift ONLY the feedback's base: its own freshness check compares it with
    # a1's current base, and the response letter must follow it.
    (a1_sb / "base" / "extra.md").write_text("changed upstream\n", encoding="utf-8")
    ctx2 = nb.Ctx(root)
    ctx2.load()
    check("J11 the drifted feedback sandbox starts done",
          ctx2.run("r1_feedback")["status"] == "done", str(ctx2.run("r1_feedback")))
    reset = nb.revalidate_round_inputs(ctx2, 1)
    check("J11 a split round still revalidates the feedback sandbox",
          "r1_feedback" in reset and ctx2.run("r1_feedback")["status"] == "stale", str(reset))
    check("J11 the response letter resets with the drifted feedback",
          "r1_response" in reset and ctx2.run("r1_response")["status"] == "stale", str(reset))


def test_init_manual_conform_stage_reentry():
    """C01: a MANUAL init conform session can be finished and recorded.

    `run --manual` stages the session and stops with the instruction to
    fill `out/`; the operator's re-run must CHECK the filled session and record
    it as round 1's working original -- never rebuild the sandbox with
    force=True, which deleted the hand-filled `out/` and left the run looping
    forever. The check command the banner names (`conform --agent manual`) must
    resolve the session's own staged `source/` on a root with no final package,
    a `--source` session must never be adopted as the ROOT's stage, and
    `--force` must not re-stage from inside the sandbox it deletes.
    """
    def make_docx(path: Path, text: str) -> None:
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml",
                       '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.'
                       'org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>' + text +
                       '</w:t></w:r></w:p></w:body></w:document>')
            z.writestr("word/styles.xml",
                       '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                       '2006/main"/>')

    def setup_init_root(base: Path, text: str) -> Path:
        src = base / "src"
        (src / "raw-data").mkdir(parents=True)
        (src / "submit-manuscript.txt").write_text("Abstract\n" + text + "\n", encoding="utf-8")
        make_docx(src / "submit-mainText.docx", text)
        root = base / "root"
        r = run_cli("setup", "--source", str(src), "--root", str(root), "--rounds", "1",
                    "--rewrites", "0", "--revises", "1", "--judges", "1", "--venue", "generic",
                    "--journal", "Journal of Tests", "--revision-mode", "init",
                    "--conform-audit", "on")
        check("C01 init setup succeeds", r.returncode == 0, (r.stdout + r.stderr)[-200:])
        return root

    tmp = scratch("paper_jr_manual_")
    root = setup_init_root(tmp / "a", "The root submission introduction")
    sb = root / "template_rewrite"
    r1 = run_cli("run", "--root", str(root), "--only", "conform", "--manual",
                 "--retries", "0")
    check("C01 the manual conform stage stages the session and stops with instructions",
          r1.returncode != 0 and (sb / "PROMPT.md").is_file() and (sb / "out").is_dir()
          and "before any other stage" in (r1.stdout + r1.stderr),
          (r1.stdout + r1.stderr)[-200:])
    marker = sb / "out" / "OPERATOR_WORK.txt"
    marker.write_text("hand-filled, still incomplete\n", encoding="utf-8")
    r2 = run_cli("run", "--root", str(root), "--only", "conform", "--manual",
                 "--retries", "0")
    check("C01 re-entering an UNFILLED manual session checks it and keeps the operator's work",
          r2.returncode != 0 and marker.is_file()
          and (sb / "source" / "submit-mainText.docx").is_file()
          and not (json.loads((root / "state.json").read_text(encoding="utf-8"))
                   .get("template_stage")),
          (r2.stdout + r2.stderr)[-200:])
    # The operator fills out/: carry the staged source into it and record the
    # ledger the postcheck requires.
    shutil.copy(sb / "source" / "submit-mainText.docx", sb / "out" / "submit-mainText.docx")
    (sb / "out" / "REPLACEMENT_LEDGER.md").write_text("# ledger: no parity exceptions\n",
                                                      encoding="utf-8")
    blocked = run_cli("run", "--root", str(root), "--only", "conform", "--manual",
                      "--retries", "0")
    check("C01 manual output cannot bypass its mandatory independent audit",
          blocked.returncode != 0 and "independent" in (blocked.stdout + blocked.stderr))
    # `--agent-cmd` supplies the independent auditor for the session the
    # operator filled by hand: the existing sandbox is checked, never rebuilt.
    r3 = run_cli("run", "--root", str(root), "--only", "conform", "--manual",
                 "--agent-cmd", json.dumps([sys.executable, str(STUB)]), "--retries", "0")
    st = (json.loads((root / "state.json").read_text(encoding="utf-8"))
          .get("template_stage") or {})
    check("C01 the filled manual session is checked, recorded; round 1 starts from out/",
          r3.returncode == 3 and st.get("dir") == "template_rewrite/out"
          and marker.is_file() and "PASSED" in (r3.stdout + r3.stderr),
          (r3.stdout + r3.stderr)[-260:])
    r4 = run_cli("conform", "--root", str(root), "--agent", "manual")
    check("C01 `conform --agent manual` (the banner's check) works without a final package",
          r4.returncode == 0 and "passed the code-side postcheck" in (r4.stdout + r4.stderr),
          (r4.stdout + r4.stderr)[-200:])

    root2 = setup_init_root(tmp / "b", "A second root submission")
    foreign = tmp / "b" / "foreign"
    foreign.mkdir()
    make_docx(foreign / "foreignManuscript.docx", "A completely different manuscript")
    r5 = run_cli("conform", "--root", str(root2), "--source", str(foreign), "--agent", "manual")
    out2 = root2 / "template_rewrite" / "out"
    shutil.copy(foreign / "foreignManuscript.docx", out2 / "foreignManuscript.docx")
    (out2 / "REPLACEMENT_LEDGER.md").write_text("# ledger: no parity exceptions\n",
                                                encoding="utf-8")
    check("C01 a `--source` session stages from that package", r5.returncode == 0,
          (r5.stdout + r5.stderr)[-200:])
    r6 = run_cli("conform", "--root", str(root2), "--agent", "manual",
                 "--agent-cmd", json.dumps([sys.executable, str(STUB)]))
    check("C01 a `--source` package is never adopted as the ROOT's template stage",
          r6.returncode == 0
          and "passed the code-side postcheck" in (r6.stdout + r6.stderr)
          and not (json.loads((root2 / "state.json").read_text(encoding="utf-8"))
                   .get("template_stage"))
          and "NOT recorded" in (r6.stdout + r6.stderr),
          (r6.stdout + r6.stderr)[-260:])
    r7 = run_cli("conform", "--root", str(root2), "--agent", "manual", "--force")
    staged = root2 / "template_rewrite" / "source"
    check("C01 --force re-stages from the root's input, never an emptied source/",
          r7.returncode == 0 and (staged / "submit-mainText.docx").is_file(),
          str(sorted(p.relative_to(staged).as_posix()
                     for p in staged.rglob("*") if p.is_file())))


def test_j1_narrative():
    print("== J1: option 3 (major revision) -- scoped edits + response + package ==")
    tmp = scratch("paper_jr_major_")
    root = setup_and_run(tmp, "major")
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J1 setup normalises the scoped plan",
          cfg["revision_mode"] == "major" and cfg["rounds"] == 1
          and list(cfg["rewrites"]) == [0] and list(cfg["revises"]) == [1]
          and list(cfg["integrators"]) == [0], json.dumps(
              {k: cfg.get(k) for k in ("rounds", "rewrites", "revises", "integrators")}))
    rec = json.loads((root / "state.json").read_text(encoding="utf-8"))["rounds"]["1"]
    check("J1 the scoped round closed with the revision as champion",
          rec.get("status") == "done" and rec.get("champion") == "a2"
          and rec.get("scoped") is True, str(rec)[:300])
    files = submission_files(root)
    check("J1 the submission carries the manuscript and the response letter",
          "submit-manuscript.txt" in files and "RESPONSE_TO_REVIEWERS.md" in files
          and "response_map.json" in files, str(files))
    check("J1 the submission excludes the raw-data evidence area",
          not any(f.startswith(("raw-data/", "raw-data/", "human-review-feedback/",
                                "llm-review-feedback/"))
                  for f in files))
    check("J1 the submission excludes pipeline bookkeeping",
          not any(f in ("CHANGELOG.md", "REVISION_REPORT.md", "revision_report.json",
                        "DIFF_LEDGER.md", "MANUAL_STEPS.md", "VISUAL_CHECK.md") for f in files),
          str(files))
    # The winner directory now carries the difference-tracking auxiliaries (the
    # scoped mode publishes its winner under --root, and the submission is built
    # FROM that directory), so the submission must still drop the whole family.
    check("J1 the submission excludes the difference-tracking auxiliaries",
          not any(nb._is_aux_doc(f.rsplit("/", 1)[-1]) for f in files), str(files))
    sub_manifest = json.loads((root / "journal_submission.json").read_text(encoding="utf-8"))
    check("J1 the package manifest records the mode and the absence of raw-data",
          sub_manifest["mode"] == "major" and sub_manifest["raw_data_included"] is False
          and sub_manifest["option"] == 3)
    sd = root / "runs" / "r1_concerns"
    ledger = json.loads((sd / "concerns" / "JF_concerns.json").read_text(encoding="utf-8"))
    check("J1 the concern ledger enumerates every reviewer point",
          len(ledger["concerns"]) >= 2, str(len(ledger["concerns"])))
    findings = json.loads((sd / "guided_review" / "findings.json").read_text(encoding="utf-8"))
    check("J1 every concern is a JF finding and nothing else",
          findings["findings"] and all(f.get("check") == "JF" and f.get("concern")
                                        for f in findings["findings"]))
    rd = json.loads((root / "runs" / "r1_response" / "response" / "response_map.json")
                    .read_text(encoding="utf-8"))
    check("J1 the response map covers every concern exactly once",
          sorted(x["id"] for x in rd["rows"])
          == sorted(c["id"] for c in ledger["concerns"]))
    r = run_cli("decide", "--root", str(root))
    check("J1 decide reports the scoped revision instead of failing",
          r.returncode == 0 and "no judge panel" in r.stdout, r.stdout[-200:])
    r = run_cli("status", "--root", str(root))
    check("J1 status names the revision mode", "revision mode: major" in r.stdout)
    r = run_cli("run", "--root", str(root), "--only", "1",
                "--agent-cmd", json.dumps([sys.executable, str(STUB)]))
    # 2026-10-02: `--only` now selects the journal chain's stages; a completed
    # root is a successful no-op and the submission package stays as published
    # (a partial invocation never assembles it -- see test_journal_only.py).
    check("J1 --only is accepted in a journal mode and leaves a finished root alone",
          r.returncode == 0 and "does not apply to revision mode" not in (r.stdout + r.stderr)
          and "already complete" in (r.stdout + r.stderr)
          and (root / "journal_submission").is_dir(),
          (r.stdout + r.stderr)[-200:])
    # J8: the response statuses are tied to the concern ledger.
    ctx1 = nb.Ctx(root)
    ctx1.load()
    rec1 = ctx1.run("r1_response")
    map_path = ctx1.sandbox_of(rec1) / "response" / "response_map.json"
    original_map = map_path.read_text(encoding="utf-8")
    bad = json.loads(original_map)
    bad["rows"][0]["status"] = "already-addressed"
    bad["rows"][0]["changes"] = []
    map_path.write_text(json.dumps(bad), encoding="utf-8")
    _ok, errs1, _w, _ = nb.postcheck_response(ctx1, rec1)
    check("J8 'already-addressed' is refused when the ledger says to-fix",
          any("only valid when the concern ledger" in e for e in errs1), str(errs1)[:200])
    map_path.write_text(original_map, encoding="utf-8")
    # J9: marked-up copies ship BESIDE the clean documents, never over them.
    red = root / "redlines" / "r1_a2" / "from-original"
    red.mkdir(parents=True, exist_ok=True)
    (red / "submit-manuscript.txt").write_text("marked copy", encoding="utf-8")
    target1, label1 = nb.journal_final_target(ctx1)
    nb.publish_journal_submission(ctx1, target1, label1,
                                  response_dir=ctx1.sandbox_of(ctx1.run("r1_response")))
    sub = root / "journal_submission"
    check("J9 the marked copy ships under tracked_changes/",
          (sub / "tracked_changes" / "submit-manuscript.txt").is_file())
    check("J9 the clean document is not overwritten by the marked copy",
          (sub / "submit-manuscript.txt").read_text(encoding="utf-8") != "marked copy")
    check("J9 the manifest names the marked copies",
          json.loads((root / "journal_submission.json").read_text(encoding="utf-8"))
          ["marked_changes"] == ["tracked_changes/submit-manuscript.txt"])

    print()


def test_j2_narrative():
    print("== J2: option 4 (minor revision) ==")
    tmp = scratch("paper_jr_minor_")
    root = setup_and_run(tmp, "minor")
    files = submission_files(root)
    check("J2 the minor revision assembles the same shape of submission",
          "submit-manuscript.txt" in files and "RESPONSE_TO_REVIEWERS.md" in files
          and not any(f.startswith("raw-data/") for f in files), str(files))
    check("J2 the mode is recorded",
          json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
          ["revision_mode"] == "minor")

    print()


def test_j3_narrative():
    print("== J3: option 1 (transfer) -- rewrites allowed, NO response letter ==")
    tmp = scratch("paper_jr_transfer_")
    root = setup_and_run(tmp, "transfer", rewrites=1, target="Frontiers in Immunology")
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J3 the transfer keeps the rewrite arms", list(cfg["rewrites"]) == [1])
    files = submission_files(root)
    check("J3 the submission carries NO response letter",
          "RESPONSE_TO_REVIEWERS.md" not in files and "response_map.json" not in files,
          str(files))
    check("J3 the submission still excludes raw-data",
          not any(f.startswith("raw-data/") for f in files))
    wsb = root / "runs" / "r1_wstruct1"
    prompt = (wsb / "PROMPT.md").read_text(encoding="utf-8")
    check("J3 the rewrite prompt carries the concern block",
          "the rewrite answers the concerns" in prompt
          and (wsb / "concerns" / "JF_concerns.json").is_file()
          and "original_submission" in prompt
          and (wsb / "feedback" / "original_submission" / "submitted_manuscript.txt").is_file())
    rp = (root / "runs" / "r1_guided_review" / "PROMPT.md").read_text(encoding="utf-8")
    check("J3 the review prompt carries the reconciliation block",
          "JOURNAL FEEDBACK RECONCILIATION" in rp and "original_submission" in rp)
    check("J3 the reviewer-visible manuscript is staged with the letter, not as one",
          (root / "runs" / "r1_feedback" / "feedback" / "original_submission"
           / "submitted_manuscript.txt").is_file()
          and not (root / "runs" / "r1_feedback" / "feedback" / "files"
                   / "original_submission").exists())
    check("J3 the transfer wrote no response run", not (root / "runs" / "r1_response").exists())

    print()


def test_j4_narrative():
    print("== J4: option 2 (resubmit) -- response letter required ==")
    tmp = scratch("paper_jr_resubmit_")
    root = setup_and_run(tmp, "resubmit")
    files = submission_files(root)
    check("J4 the resubmit carries the response letter",
          "RESPONSE_TO_REVIEWERS.md" in files and "response_map.json" in files, str(files))
    recon = json.loads((root / "runs" / "r1_guided_review" / "guided_review" / "concerns_reconciled.json")
                       .read_text(encoding="utf-8"))["rows"]
    ledger = json.loads((root / "runs" / "r1_feedback" / "concerns" / "JF_concerns.json")
                        .read_text(encoding="utf-8"))["concerns"]
    check("J4 the review reconciled every concern of the letter",
          sorted(x["id"] for x in recon) == sorted(c["id"] for c in ledger))
    check("J4 the letter covers every concern",
          sorted(x["id"] for x in json.loads(
              (root / "journal_submission" / "response_map.json").read_text(encoding="utf-8")
          )["rows"]) == sorted(c["id"] for c in ledger))

    print()


def test_j5_narrative():
    print("== J5: the scoped scope guard ==")
    tmp = scratch("paper_jr_scope_")
    sb = tmp / "runs" / "r1_a2_revise"
    (sb / "base").mkdir(parents=True)
    (sb / "revised").mkdir(parents=True)
    (sb / "base" / "submit-manuscript.txt").write_text("original text\n", encoding="utf-8")
    (sb / "revised" / "submit-manuscript.txt").write_text("revised text\n", encoding="utf-8")
    (sb / "revised" / "revision_report.json").write_text(
        json.dumps([{"id": "C1", "verdict": "confirmed", "final_status": "fixed", "files": ["submit-manuscript.txt"]}]),
        encoding="utf-8")
    errs = nb.scoped_scope_problems(None, sb, sb / "revised")
    check("J5 a named change passes the scope guard", not errs, str(errs))
    (sb / "revised" / "revision_report.json").write_text("[]\n", encoding="utf-8")
    errs = nb.scoped_scope_problems(None, sb, sb / "revised")
    check("J5 an unnamed change fails the scope guard", bool(errs), str(errs))
    (sb / "revised" / "other.txt").write_text("new file\n", encoding="utf-8")
    errs = nb.scoped_scope_problems(None, sb, sb / "revised")
    check("J5 an added file fails the scope guard",
          any("added" in e for e in errs), str(errs))
    # A version-token rename is the same document, not add + delete.
    (sb / "revised" / "other.txt").unlink()
    (sb / "revised" / "submit-manuscript.txt").unlink()
    (sb / "revised" / "submit-manuscript-0x9b2c7e4abcde.txt").write_text("revised text\n", encoding="utf-8")
    (sb / "revised" / "revision_report.json").write_text(
        json.dumps([{"id": "C1", "files": ["submit-manuscript-0x9b2c7e4abcde.txt"]}]), encoding="utf-8")
    errs = nb.scoped_scope_problems(None, sb, sb / "revised")
    check("J5 a version-token rename is not add+delete and passes when named",
          not errs, str(errs))

    print()


def test_j6_narrative():
    print("== J6: the default workflow is unchanged (mode none) ==")
    tmp = scratch("paper_jr_none_")
    src = build_source(tmp)
    root = tmp / "root"
    r = run_cli("setup", "--source", str(src), "--root", str(root), "--rounds", "1")
    check("J6 setup without a mode succeeds", r.returncode == 0, r.stderr[-200:])
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    # The key is OMITTED for a default root: a mode-continue pipeline_config.json
    # stays byte-identical to the historical one (`journal_mode_of` reads a
    # missing key as "continue"), which is the strongest form of "unchanged".
    check("J6 the default root does not record a journal mode",
          "revision_mode" not in cfg, json.dumps(sorted(cfg)))
    ctx = nb.Ctx(root)
    ctx.load()
    kinds = {e["kind"] for e in nb.round_run_plan(ctx, 1)}
    check("J6 the round plan has no journal stages",
          not (kinds & {"feedback", "concerns", "response"}), str(sorted(kinds)))
    check("J6 journal_mode_of reports continue", nb.journal_mode_of(ctx) == "continue")
    r = run_cli("set-revision-mode", "--root", str(root))
    check("J6 set-revision-mode --show prints the current mode",
          r.returncode == 0 and "mode: continue" in r.stdout, r.stdout[-200:])
    # The old `none` spelling is GONE (no backward compatibility): it must be
    # rejected, not silently normalized to `continue`.
    legacy = dict(cfg)
    legacy["revision_mode"] = "none"
    (root / "pipeline_config.json").write_text(json.dumps(legacy), encoding="utf-8")
    ctx_legacy = nb.Ctx(root)
    ctx_legacy.load()
    try:
        nb.journal_mode_of(ctx_legacy)
        rejected = False
    except SystemExit as e:
        rejected = e.code not in (None, 0)
    check("J6 a config recording the removed 'none' spelling is rejected", rejected)
    (root / "pipeline_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    r = run_cli("set-revision-mode", "none", "--root", str(root))
    check("J6 set-revision-mode none is rejected",
          r.returncode != 0 and "needs one of" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-200:])
    r = run_cli("set-revision-mode", "major", "--root", str(root))
    check("J6 switching the default root to a journal mode succeeds",
          r.returncode == 0, (r.stdout + r.stderr)[-200:])
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J6 the switch records and normalises the mode",
          cfg.get("revision_mode") == "major" and list(cfg.get("rewrites") or []) == [0]
          and list(cfg.get("revises") or []) == [1]
          and list(cfg.get("integrators") or []) == [0] and cfg.get("audit") == "off",
          json.dumps({k: cfg.get(k) for k in ("revision_mode", "rewrites", "revises",
                                              "integrators", "audit")}))
    ctx_switched = nb.Ctx(root)
    ctx_switched.load()
    kinds = {e["kind"] for e in nb.round_run_plan(ctx_switched, 1)}
    check("J6 the switched root plans the scoped journal stages",
          {"concerns", "revise", "response"} <= kinds
          and "guided_review" not in kinds and "rewrite" not in kinds, str(sorted(kinds)))
    # `continue` is the default; the removed `none` spelling is refused by setup.
    tmp2 = scratch("paper_jr_continue_")
    root2 = tmp2 / "root"
    r = run_cli("setup", "--source", str(build_source(tmp2)), "--root", str(root2),
                "--rounds", "1", "--revision-mode", "continue")
    check("J6 setup --revision-mode continue is the default and writes no mode key",
          r.returncode == 0
          and "revision_mode" not in json.loads(
              (root2 / "pipeline_config.json").read_text(encoding="utf-8")),
          r.stderr[-200:])
    tmp3 = scratch("paper_jr_none_alias_")
    root3 = tmp3 / "root"
    r = run_cli("setup", "--source", str(build_source(tmp3)), "--root", str(root3),
                "--rounds", "1", "--revision-mode", "none")
    check("J6 setup --revision-mode none is rejected",
          r.returncode != 0 and "must be one of" in (r.stdout + r.stderr),
          (r.stdout + r.stderr)[-200:])

    print()


def test_j6b_narrative():
    print("== J6b: init -- conform first (guidelines/convention when no template), no feedback ==")
    tmp = scratch("paper_jr_init_")
    src = tmp / "src"
    (src / "raw-data").mkdir(parents=True)
    (src / "submit-manuscript.txt").write_text(
        "Abstract\nWe used scRNA-seq to profile the cells.\n\n"
        "Introduction\nscRNA-seq was performed once and the claims follow.\n", encoding="utf-8")
    with zipfile.ZipFile(src / "submit-mainText.docx", "w") as z:
        z.writestr("word/document.xml",
                   '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                   'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Introduction</w:t></w:r>'
                   '</w:p></w:body></w:document>')
        z.writestr("word/styles.xml",
                   '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                   '2006/main"/>')
    root = tmp / "root"
    # NO human-review-feedback area at all: init must not need a decision letter
    r = run_cli("setup", "--source", str(src), "--root", str(root), "--rounds", "1",
                "--rewrites", "0", "--revises", "1", "--judges", "1", "--venue", "generic",
                "--journal", "Journal of Tests", "--revision-mode", "init")
    check("J6b init setup succeeds without any feedback file", r.returncode == 0,
          (r.stdout + r.stderr)[-300:])
    cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
    check("J6b init records the mode but no feedback keys",
          cfg.get("revision_mode") == "init"
          and not [k for k in cfg if k.startswith("journal_feedback")], json.dumps(sorted(cfg)))
    ctx = nb.Ctx(root)
    ctx.load()
    check("J6b init is not a feedback/response/scoped mode",
          nb.journal_mode_of(ctx) == "init" and not nb.journal_has_feedback(ctx)
          and not nb.journal_needs_response(ctx) and not nb.journal_is_scoped(ctx))
    kinds = {e["kind"] for e in nb.round_run_plan(ctx, 1)}
    check("J6b init plans NO journal stages",
          not (kinds & {"feedback", "concerns", "response"}), str(sorted(kinds)))
    check("J6b init adds no journal block to the revise prompt",
          nb.journal_revise_block(ctx) == "")
    # The conform stage runs BEFORE round 1, with no .official directory: it
    # falls back to the journal's guidelines and then academic convention.
    r = run_cli("run", "--root", str(root), "--manual", "--retries", "0")
    out = r.stdout + r.stderr
    prompt_path = root / "template_rewrite" / "PROMPT.md"
    check("J6b init conforms before round 1 via the guidelines/convention fallback",
          r.returncode != 0 and "conforming to the journal's own author guidelines" in out
          and prompt_path.is_file() and not (root / "runs" / "r1_a1").exists(), out[-300:])
    prompt = prompt_path.read_text(encoding="utf-8")
    check("J6b the fallback prompt names the authority chain and requires the ledger",
          "NO applicable official Word template" in prompt and "academic convention" in prompt
          and "REPLACEMENT_LEDGER.md" in prompt and "JF_concerns" not in prompt
          and "COPY each template FILE" not in prompt, prompt[:200])
    # The init revise sandbox must get the historical prompt, never the journal one.
    ctx = nb.Ctx(root)
    ctx.load()
    ctx.cfg["audit"] = "off"; ctx.cfg["review_finding_filtering"] = "off"
    nb.materialize_a1(ctx, 1)
    nb.materialize_review(ctx, 1)
    rev = ctx.run(nb.rid_guided_review(1))
    (ctx.sandbox_of(rev) / nb.GUIDED_REVIEW_DIR).mkdir(parents=True, exist_ok=True)
    (ctx.sandbox_of(rev) / "guided_review" / "findings.json").write_text('{"findings": []}\n',
                                                                  encoding="utf-8")
    rev["status"] = "done"
    ctx.save_state()
    nb.materialize_revise(ctx, 1, "a2")
    rsb = ctx.sandbox_of(ctx.run(nb.rid_for_fresh(1, "a2")))
    revise_prompt = (rsb / "PROMPT.md").read_text(encoding="utf-8")
    check("J6b the init revise prompt carries no journal-feedback block",
          "JOURNAL REVISION MODE" not in revise_prompt
          and "JF_concerns" not in revise_prompt
          and not (rsb / "concerns").exists(), revise_prompt[:200])

    print()


def test_j7_narrative():
    print("== J7: feedback auto-detection and explicit paths ==")
    tmp = scratch("paper_jr_detect_")
    src = tmp / "src"
    (src / "raw-data").mkdir(parents=True)
    (src / "human-review-feedback").mkdir(parents=True)
    (src / "human-review-feedback" / "审稿意见.txt").write_text(
        "Reviewer 1:\n\nThe claims are too strong for the evidence.\n", encoding="utf-8")
    (src / "human-review-feedback" / "response_to_reviewers.txt").write_text(
        "Dear editor, we previously promised more experiments.\n", encoding="utf-8")
    # Legacy shape: a feedback-named file under raw-data still works when the
    # dedicated area is absent or empty.
    (src / "raw-data" / "iScience_feedback_from_reviewers_and_editors.txt").write_text(
        "Reviewer 1:\n\nThe claims are too strong for the evidence.\n", encoding="utf-8")
    (src / "cover_letter_to_editor.docx").write_text("stub cover letter", encoding="utf-8")
    (src / "response_to_reviewers.docx").write_text("stub reply", encoding="utf-8")
    ctx2 = nb.Ctx(tmp / "root")
    ctx2.pristine = src
    ctx2.cfg = {"revision_mode": "major", "journal_feedback": []}
    hits = [label for _p, label in nb.journal_feedback_files(ctx2)]
    check("J7 the dedicated area wins, any file name, and needs no heuristic",
          hits == ["human-review-feedback/审稿意见.txt"], str(hits))
    prev = [label for _p, label in nb.journal_previous_responses(ctx2)]
    check("J7 a previous response is context, never the letter",
          prev == ["human-review-feedback/response_to_reviewers.txt"], str(prev))
    # With no dedicated area, the legacy raw-data name heuristic still applies.
    legacy = tmp / "legacy"
    (legacy / "raw-data").mkdir(parents=True)
    (legacy / "raw-data" / "reviewer_comments.txt").write_text("Reviewer 2:\n\nToo strong.\n",
                                                               encoding="utf-8")
    ctx2.pristine = legacy
    hits = [label for _p, label in nb.journal_feedback_files(ctx2)]
    check("J7 the legacy raw-data location still works",
          hits == ["raw-data/reviewer_comments.txt"], str(hits))
    ctx2.cfg = {"revision_mode": "major", "journal_feedback": [str(tmp / "missing.txt")]}
    refused = False
    try:
        nb.journal_feedback_files(ctx2)
    except SystemExit:
        refused = True
    check("J7 an explicit missing feedback path is refused", refused)


def run_parts(funcs, banner: str) -> int:
    """Run this part's sections in THIS process (the suite is split so GNU
    parallel can schedule the independent sections concurrently; every part
    imports this lib with its own subset)."""
    try:
        for fn in funcs:
            fn()
    except Exception as e:                                      # noqa: BLE001
        check("the part's sections completed", False, f"{type(e).__name__}: {e}")
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print(banner)
    return 0
