#!/usr/bin/env python3
"""Regression tests for the 2026-12-06 fix-bugs wave 1.

One check per confirmed candidate from
debug_runs/20261206-005459/02_verify_findings/verified_findings. Each check
asserts the POST-FIX behaviour on the real CLI or the real function.

Run: python3 .paper_test/test_fix_bugs_20261206_005459_wave1.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parent
PY = sys.executable
sys.path.insert(0, str(WS))

import paper_refine_pipeline as pipe
import paper_docx_format as fmt

FAILS = []
RAN = []
TMPDIRS = []


def check(name, fn):
    RAN.append(name)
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


def run_cli(*argv, timeout=180):
    return subprocess.run([PY, *map(str, argv)], capture_output=True,
                          text=True, timeout=timeout)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def status_root(tmp: Path, mutate) -> subprocess.CompletedProcess:
    """A minimal registry for the read-only status paths."""
    root = tmp / "root"
    root.mkdir()
    state = {"version": pipe.STATE_VERSION, "runs": {}, "rounds": {},
             "pinned": [], "log": []}
    mutate(state)
    (root / "pipeline_config.json").write_text("{}", encoding="utf-8")
    (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return run_cli(WS / "paper_refine_pipeline.py", "status", "--root", root)


def make_source(tmp: Path) -> Path:
    src = tmp / "src"
    src.mkdir()
    (src / "manuscript.md").write_text(
        "Abstract\n\n" + ("word " * 100).strip() + "\n\nIntroduction\n\n"
        + ("text " * 200).strip() + "\n", encoding="utf-8")
    return src


def make_run_root(tmp: Path) -> Path:
    """A real 1-round root with a completed judge panel and a winner."""
    src = make_source(tmp)
    root = tmp / "base"
    setup = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", src,
                    "--root", root, "--rounds", "1", "--rewrites", "1",
                    "--revises", "0", "--judges", "1", "--integrators", "0")
    assert setup.returncode == 0, (setup.stdout, setup.stderr)
    run = run_cli(
        root / "paper_refine_pipeline.py", "run", "--root", root,
        "--agent-cmd", json.dumps([PY, str(HERE / "stub_agent.py")]),
        "--judge-agent-cmd", json.dumps([PY, str(HERE / "stub_judge.py")]),
        "--retries", "1", timeout=600)
    assert run.returncode == 0, (run.stdout, run.stderr)
    return root


def copy_root(base: Path, prefix: str, state_mut=None, config_mut=None) -> Path:
    tmp = scratch(prefix)
    root = tmp / "root"
    shutil.copytree(base, root, symlinks=True)
    if state_mut is not None:
        state = json.loads((root / "state.json").read_text(encoding="utf-8"))
        state_mut(state)
        (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
    if config_mut is not None:
        cfg = json.loads((root / "pipeline_config.json").read_text(encoding="utf-8"))
        config_mut(cfg)
        (root / "pipeline_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return root


def decide(root: Path):
    return run_cli(root / "paper_refine_pipeline.py", "decide", "--root", root,
                   "--skip-hash")


def main():
    base = make_run_root(scratch("fix1206_base_"))

    # ----------------------------------------------------------- F01-F03
    def f01():
        for kind in ([], {}, None):
            with tempfile.TemporaryDirectory() as td:
                r = status_root(Path(td), lambda st, k=kind: st["runs"].update(
                    {"r1_a1": {"id": "r1_a1", "kind": k, "round": 1,
                               "status": "failed", "sandbox": "runs/r1_a1"}}))
                out = r.stdout + r.stderr
                eq(r.returncode, 1, "rc")
                truthy("non-string 'kind'" in out, out[-300:])
                truthy("Traceback" not in out, out[-300:])

    def f02():
        for value in (5, {"modules": 5}, {"modules": "x"}):
            with tempfile.TemporaryDirectory() as td:
                r = status_root(Path(td),
                                lambda st, v=value: st.update(pipeline=v))
                out = r.stdout + r.stderr
                eq(r.returncode, 0, "rc")
                truthy("Traceback" not in out, out[-300:])
                truthy("damaged pipeline registry" in out, out[-300:])

    def f03():
        with tempfile.TemporaryDirectory() as td:
            r = status_root(Path(td), lambda st: st["rounds"].update(
                {"1": {"status": "done", "field": ["a1"], "winner_dir": 5}}))
            out = r.stdout + r.stderr
            eq(r.returncode, 0, "rc")
            truthy("non-string winner directory" in out, out[-300:])
            truthy("Traceback" not in out, out[-300:])

    # -------------------------------------------------------------- F04
    def f04():
        for key in ("tables", "figures"):
            tmp = scratch("fix1206_f04_")
            src = make_source(tmp)
            profile = json.loads(
                (WS / "venue_profiles" / "generic.json").read_text(encoding="utf-8"))
            profile[key] = {"special": 5}
            bad = tmp / "bad.json"
            bad.write_text(json.dumps(profile), encoding="utf-8")
            r = run_cli(WS / "paper_refine_pipeline.py", "setup", "--source", src,
                        "--root", tmp / "root", "--venue-profile", bad)
            out = r.stdout + r.stderr
            eq(r.returncode, 2, "rc")
            truthy(f"{key}.special must be a list" in out, out[-400:])
            truthy("Traceback" not in out, out[-400:])

    # ---------------------------------------------------------- F05, F23
    def f05():
        start = time.perf_counter()
        masked = fmt.spelling_nonprose_mask("a" * 50000)
        elapsed = time.perf_counter() - start
        eq(len(masked), 50000)
        truthy(elapsed < 1.0, f"50k token mask took {elapsed:.2f}s")
        # The e-mail arm must still match a normal address.
        truthy("@" not in fmt.spelling_nonprose_mask("user@example.org"))

    def f23():
        start = time.perf_counter()
        fmt._SCI_P_RE.search("1" * 20000)
        elapsed = time.perf_counter() - start
        truthy(elapsed < 1.0, f"20k digits took {elapsed:.2f}s")
        eq(fmt._parse_p("1.5e3"), 1500.0)
        eq(fmt._parse_p("2.5 x 10^4"), 25000.0)

    # -------------------------------------------------------- F06-F15
    def f06():
        root = copy_root(base, "fix1206_f06_",
                         state_mut=lambda st: st["rounds"]["1"].update(plan=5))
        r = decide(root)
        out = r.stdout + r.stderr
        truthy("recorded plan" in out and "not an object" in out, out[-400:])
        truthy("Traceback" not in out, out[-400:])

    def f07():
        root = copy_root(base, "fix1206_f07_",
                         state_mut=lambda st: st["rounds"]["1"].update(field=5))
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 2, "rc")
        truthy("non-list 'field'" in out, out[-400:])
        truthy("Traceback" not in out, out[-400:])

    def f08():
        for value, marker in (("x", "DAMAGED"), ([5], "malformed deduplication entry")):
            root = copy_root(base, "fix1206_f08_",
                             state_mut=lambda st, v=value: st["rounds"]["1"].update(
                                 field_dropped=v))
            r = decide(root)
            out = r.stdout + r.stderr
            eq(r.returncode, 0, "rc")
            truthy("Traceback" not in out, out[-400:])
            report = (root / "reports" / "DECISION_REPORT.md").read_text(encoding="utf-8")
            truthy(marker in report, report[-500:])

    def f09():
        for value in (5, {"ranking": 5}):
            root = copy_root(base, "fix1206_f09_",
                             state_mut=lambda st, v=value: st["rounds"]["1"].update(
                                 selection=v))
            r = decide(root)
            out = r.stdout + r.stderr
            eq(r.returncode, 0, "rc")
            truthy("Traceback" not in out, out[-400:])

    def f10():
        def mutate(st):
            rid = next(iter(st["runs"]))
            st["runs"][rid]["postcheck"] = 5
        root = copy_root(base, "fix1206_f10_", state_mut=mutate)
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 0, "rc")
        truthy("Traceback" not in out, out[-400:])

    def f11():
        class Ctx:
            state = {"runs": {"r1_guided_review": {
                "id": "r1_guided_review", "kind": "guided_review", "round": 1,
                "status": "done", "artifact_quality": 5}}, "rounds": {}}
            cfg = {}
        res = pipe.collect_residuals(Ctx())
        truthy(any("malformed" in item for item in res.get("gating") or []), res)

    def f12():
        root = copy_root(base, "fix1206_f12_",
                         state_mut=lambda st: st["rounds"]["1"].update(
                             tiebreak_inputs=5))
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 0, "rc")
        truthy("Traceback" not in out, out[-400:])

    def f13():
        root = copy_root(base, "fix1206_f13_",
                         config_mut=lambda cfg: cfg.update(format_policy="x"))
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 0, "rc")
        truthy("Traceback" not in out, out[-400:])
        # The nested blocks are the same unvalidated config field.
        ctx = pipe.Ctx(root)
        ctx.load()
        for value in ({"image_dpi": {"min_dpi": "x"}}, {"image_dpi": 5},
                      {"figure_text": "x"}, {"figure_text": {"min_pt": "x"}}):
            ctx.cfg["format_policy"] = value
            pipe.format_policy_of(ctx)

    def f14():
        root = copy_root(base, "fix1206_f14_",
                         config_mut=lambda cfg: cfg.update(article_type="x"))
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 2, "rc")
        truthy("unknown article type" in out, out[-500:])
        truthy("Traceback" not in out, out[-500:])

    def f15():
        root = copy_root(
            base, "fix1206_f15_",
            state_mut=lambda st: st.update(journal="x"),
            config_mut=lambda cfg: cfg.update(revision_mode="major"))
        r = decide(root)
        out = r.stdout + r.stderr
        eq(r.returncode, 0, "rc")
        truthy("Traceback" not in out, out[-400:])

    # -------------------------------------------------------------- F16
    def f16():
        eq(pipe.judge_conflicts_markdown(
            {"round": "x", "conflicts": [], "counts": {}}).splitlines()[0],
           "# Judge-conflict manual checks — round 0")
        eq(pipe.judge_conflicts_markdown(
            {"round": [1], "conflicts": [], "counts": {}}).splitlines()[0],
           "# Judge-conflict manual checks — round 0")
        eq(pipe.judge_conflicts_markdown(
            {"round": "2", "conflicts": [], "counts": {}}).splitlines()[0],
           "# Judge-conflict manual checks — round 2")

    # -------------------------------------------------------------- F17
    def f17():
        tmp = scratch("fix1206_f17_")
        class Ctx:
            reports_dir = tmp
            def runs(self, **_kw):
                return [{"id": "j1", "scores": {"comparisons": 5}, "label_map": {}}]
        out = pipe.write_raw_scores(Ctx(), [{"round": 1}])
        truthy(out.is_file(), out)
        eq(out.read_text(encoding="utf-8").strip().splitlines()[0],
           "round,judge_run,judge_index,target_id,opponent_label,opponent_id,score,"
           "basis,resolved,introduced,reason")

    # -------------------------------------------------------------- F20
    def f20():
        text = (WS / "install_dependencies.sh").read_text(encoding="utf-8")
        truthy("does NOT probe them" in text, "the header still promises a probe")
        truthy("It probes for them" not in text)
        r = subprocess.run(["bash", "-n", str(WS / "install_dependencies.sh")],
                           capture_output=True, text=True)
        eq(r.returncode, 0, r.stderr)

    # -------------------------------------------------------------- F22
    def f22():
        for bad in ({"image_dpi": {"min_dpi": "x"}}, {"image_dpi": 5},
                    {"empty_paragraph_slots": 5}, {"url_stlye": "x"},
                    {"tables": {"special": 5}}):
            tmp = scratch("fix1206_f22_")
            path = tmp / "policy.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            try:
                fmt.load_policy(path)
            except SystemExit as exc:
                eq(exc.code, 2, "exit code")
            else:                                                   # noqa: TRY300
                raise AssertionError(f"accepted a bad policy: {bad!r}")
        tmp = scratch("fix1206_f22_ok_")
        path = tmp / "policy.json"
        path.write_text(json.dumps({"image_dpi": {"min_dpi": 450},
                                    "url_style": "keep-links",
                                    "page_budget": {"front_page_keywords": True}}),
                        encoding="utf-8")
        pol = fmt.load_policy(path)
        eq(pol["min_image_dpi"], 450.0)
        eq(pol["url_style"], "keep-links")
        eq(pol["page_budget"], {"front_page_keywords": True})

    CHECKS = [
        ("F01 status names a non-string run kind", f01),
        ("F02 status tolerates a malformed state.pipeline", f02),
        ("F03 status reports a non-string winner_dir", f03),
        ("F04 setup refuses a scalar tables/figures.special", f04),
        ("F05 spelling mask is linear on a long token", f05),
        ("F06 decide names a non-object recorded plan", f06),
        ("F07 decide refuses a non-list round field", f07),
        ("F08 decide renders damaged field_dropped", f08),
        ("F09 decide tolerates a malformed selection", f09),
        ("F10 decide tolerates a scalar postcheck", f10),
        ("F11 collect_residuals gates malformed artifact_quality", f11),
        ("F12 decide tolerates a scalar tiebreak_inputs", f12),
        ("F13 decide tolerates a scalar/nested format_policy", f13),
        ("F14 decide refuses an unknown article type by name", f14),
        ("F15 decide tolerates a scalar journal", f15),
        ("F16 judge-conflict renderer tolerates a non-numeric round", f16),
        ("F17 raw-score writer tolerates scalar comparisons", f17),
        ("F20 install header matches the tools it probes", f20),
        ("F22 formatter --policy validates keys and types", f22),
        ("F23 scientific-notation regex is linear on a long token", f23),
    ]
    for name, fn in CHECKS:
        check(name, fn)


if __name__ == "__main__":
    try:
        main()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"FAIL {len(FAILS)} check(s) FAILED: " + ", ".join(FAILS))
        sys.exit(1)
    print(f"OK {len(RAN)} checks passed")
