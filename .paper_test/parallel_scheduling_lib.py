#!/usr/bin/env python3
"""Scheduling tests: every round step starts as soon as its inputs exist.

Run:  one of the `test_parallel_scheduling_*_*.py` parts.

The round is a DAG, not a pipeline of barriers:

    a1 (copy)
      +-- wstruct1..wstructM/wsent1..wsentM  rewrites   } start TOGETHER (both only need the base)
      +-- review             }
    review
      +-- a2..a{1+N} revisions   start the moment the review marker exists,
                                 WITHOUT waiting for the rewrites
    pool = {a1, wstruct1..wstructM/wsent1..wsentM, a2..a{1+N}}
      +-- i1..iK integrations    start only once the WHOLE pool is done
    field deduplicated
      +-- judge sessions         start once the field is complete

The stub agent records start/end timestamps per session (`stub_timed.py`), so
each claim is measured rather than assumed. `--jobs` still caps the number of
concurrent sessions.

`PAPER_WS` retargets the suite at another copy of the tree.
"""
from __future__ import annotations

import json
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
HERE = Path(__file__).resolve().parent
STUB = HERE / "stub_timed.py"
STUB_JUDGE = HERE / "stub_judge.py"
_spec = importlib.util.spec_from_file_location("paper_sched", WS / "paper_refine_pipeline.py")
nb = importlib.util.module_from_spec(_spec)
sys.modules["paper_sched"] = nb
_spec.loader.exec_module(nb)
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


def run_round(tmp: Path, *, rewrites: str, revises: str, jobs: int, sleeps: dict,
              retries: str = "0", extra_env: dict = None):
    source = tmp / "source"
    (source / "raw-data").mkdir(parents=True)
    (source / "manuscript-b.md").write_text("title\n", encoding="utf-8")
    (source / "raw-data" / "data.tsv").write_text("a\tb\n", encoding="utf-8")
    root = tmp / "root"
    log = tmp / "timing.log"
    subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                    "--source", str(source), "--root", str(root), "--rounds", "1",
                    "--judges", "2", "--rewrites", rewrites, "--revises", revises,
                   "--rewrite-audit", "off", "--integrate-audit", "off"],
                   capture_output=True, text=True, check=True)
    env = dict(os.environ)
    env["PAPER_TIMING_LOG"] = str(log)
    for key, value in sleeps.items():
        env[key] = str(value)
    env.update(extra_env or {})
    proc = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "run",
                           "--root", str(root), "--jobs", str(jobs),
                           "--agent-cmd", json.dumps([sys.executable, str(STUB)]),
                           # the judge wave runs through the same instrumented stub, so its
                           # sessions are measured too (the generic stub judge is enough here:
                           # this suite is about WHEN sessions start, not how they score)
                           "--judge-agent-cmd", json.dumps([sys.executable, str(STUB)]),
                           "--retries", str(retries),
                           # the tests measure SCHEDULING, not the backoff wait
                           "--retry-backoff", "0"],
                          capture_output=True, text=True, timeout=900, env=env)
    spans = {}
    for line in log.read_text(encoding="utf-8").splitlines() if log.is_file() else []:
        parts = line.split()
        if len(parts) != 3:
            continue
        event, name, ts = parts[0], parts[1], float(parts[2])
        span = spans.setdefault(name, {})
        # A retried session logs start/fail/start/end; keying one slot per event
        # made the retry's own start<end the only thing a check could see. Keep
        # the attempt boundaries so the retry can be compared with the failure.
        if event == "start":
            span.setdefault("start", ts)
            span["last_start"] = ts
        elif event == "fail":
            span.setdefault("first_fail", ts)
            span["end"] = ts
        else:
            span["end"] = ts
    return root, proc, spans


def overlap(a: dict, b: dict) -> bool:
    return bool(a) and bool(b) and (a["start"] < b["end"]) and (b["start"] < a["end"])


def submitted_spans(root: Path, ids) -> dict:
    """{id: {"start", "end"}} from the pipeline's OWN submission stamps.

    `last_attempt_started` is written by the parent process immediately before
    `subprocess.Popen`, so it dates when the SCHEDULER submitted the session --
    the stub log's own `start` additionally carries the child's boot time, which
    grows by seconds (26 s measured) when `run_all.py -j 32` hammers a 20-core
    box. The parallelism assertions below accept either signal, so a loaded box
    cannot turn a launched-together wave into "not parallel"; a real barrier
    still fails BOTH (the submission of the second session then happens after
    the first one FINISHED). Missing or unparsable stamps are simply absent.
    """
    try:
        state = json.loads((Path(root) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for sid in ids:
        rec = (state.get("runs") or {}).get(sid) or {}
        first = rec.get("last_attempt_started") or rec.get("started")
        last = rec.get("finished")
        if not first or not last:
            continue
        try:
            out[sid] = {"start": datetime.fromisoformat(str(first)).timestamp(),
                        "end": datetime.fromisoformat(str(last)).timestamp()}
        except ValueError:
            continue
    return out


def max_concurrency(spans: dict) -> int:
    events = []
    for span in spans.values():
        if "start" in span and "end" in span:
            events.append((span["start"], 1))
            events.append((span["end"], -1))
    events.sort(key=lambda e: (e[0], -e[1]))      # a start before an end at the same instant
    cur = best = 0
    for _ts, delta in events:
        cur += delta
        best = max(best, cur)
    return best


def test_dag_scheduling():
    print("== the round's steps run as soon as their inputs exist ==")
    tmp = scratch("paper_sched_")
    # 2026-09-22: the revise now waits for review + AUDIT, so the rewrite arms are
    # given more headroom: the case must still show "no barrier on the rewrites",
    # not measure how fast this machine can postcheck an extra session.
    # The windows the assertions depend on must survive a LOADED box: with
    # `.paper_test/run_all.py` running 16 suites at once (the operator's `-j 16`),
    # a 0.3 s session could start after its sibling had already finished (overlap
    # assertion) or the revise's own chain (review + audit + two postchecks) could
    # outlast a 3 s rewrite -- both failed for the machine's load, not for a
    # scheduling barrier. The slow rewrites are therefore 60 s (a 24-way run on
    # a 20-core box can delay the review's own boot past 20 s; the review still
    # starts as soon as its dependency exists, but the wall-clock windows must
    # be wider than that scheduling noise) and the phases whose PARALLELISM is
    # asserted are 1.5 s / 1.0 s, so the suite measures the graph, not the CPU.
    sleeps = {"PAPER_TIMING_SLEEP_W": 60.0,    # rewrites: the slowest production arm
              "PAPER_TIMING_SLEEP_R": 0.6,     # review: finishes long before them
              "PAPER_TIMING_SLEEP_AU": 0.4,    # auditor: between the review and the revise
              "PAPER_TIMING_SLEEP_V": 0.5,     # revise
              "PAPER_TIMING_SLEEP_I": 3.0,     # integrations (parallelism is asserted)
              "PAPER_TIMING_SLEEP_J": 1.5}     # judges (parallelism is asserted)
    root, proc, spans = run_round(tmp, rewrites="2", revises="1", jobs=8, sleeps=sleeps)
    out = proc.stdout + proc.stderr
    check("the round completes", proc.returncode == 0, out[-300:])
    names = sorted(spans)
    check("every expected session was instrumented",
          set(names) >= {"r1_wstruct1", "r1_wsent1", "r1_guided_review", "r1_review_finding_filtering", "r1_a2_revise",
                         "r1_i1", "r1_i2", "r1_i3", "r1_i4"}
          and sum(1 for n in names if ("_judge_" in n or n.startswith("judge_"))) == 16,
          str(names[:6]) + f" ... {len(names)} total")
    wstruct1, wsent1, rev = spans["r1_wstruct1"], spans["r1_wsent1"], spans["r1_guided_review"]
    # Either signal counts: the stub's own span, or the scheduler's submission
    # stamps (which do not include the child's boot latency).
    submitted = submitted_spans(root, set(spans))
    check("the two rewrites run in parallel with each other",
          overlap(wstruct1, wsent1) or overlap(submitted.get("r1_wstruct1", {}), submitted.get("r1_wsent1", {})),
          f"wstruct1 {wstruct1['start']:.2f}-{wstruct1['end']:.2f} wsent1 {wsent1['start']:.2f}-{wsent1['end']:.2f}"
          f" submitted {submitted.get('r1_wstruct1', {}).get('start')}-"
          f"{submitted.get('r1_wstruct1', {}).get('end')} / "
          f"{submitted.get('r1_wsent1', {}).get('start')}-{submitted.get('r1_wsent1', {}).get('end')}")
    # The INVARIANT is structural (the deps below); the wall-clock comparisons
    # stay one-sided and generous so a loaded box cannot turn a scheduling bug
    # into a false alarm -- a barrier would put the review AFTER the last
    # rewrite, which even a slow machine cannot hide inside an 8 s sleep.
    check("the REVIEW starts while the rewrites are still running (no stage barrier)",
          rev["start"] < max(wstruct1["end"], wsent1["end"]),
          f"review {rev['start']:.2f}-{rev['end']:.2f} "
          f"rewrite ends {wstruct1['end']:.2f}/{wsent1['end']:.2f}")
    check("the review finishes BEFORE the slow rewrites (so a revise can start early)",
          rev["end"] < max(wstruct1["end"], wsent1["end"]) - 0.3,
          f"review end {rev['end']:.2f} vs rewrite ends {wstruct1['end']:.2f}/{wsent1['end']:.2f}")
    a2 = spans["r1_a2_revise"]
    # 2026-09-22: the auditor sits between the review and the revisers (default
    # `--review-finding-filtering on`), so the revise starts after the AUDIT -- still without waiting
    # for the slow rewrites, which is what this case is about. The auditor's own
    # session is part of the wave and is asserted to run in parallel.
    aud = spans.get("r1_review_finding_filtering")
    check("the auditor runs between the review and the revise",
          aud is not None and aud["start"] >= rev["end"] - 0.05
          and a2["start"] >= aud["end"] - 0.05,
          f"review end {rev['end']:.2f} audit {aud and (aud['start'], aud['end'])} "
          f"revise {a2['start']:.2f}")
    # Wall-clock overlap between the revise and the rewrites is NOT an invariant:
    # review + audit + two postchecks can outlast the rewrites on a loaded box.
    # The DAG is the invariant, so it is checked structurally below; the timings
    # are printed for the operator.
    print(f"[info] revise start {a2['start']:.2f} vs rewrite ends "
          f"{wstruct1['end']:.2f}/{wsent1['end']:.2f} (wall-clock overlap is expected on an idle box; "
          f"the dependency graph below is the invariant)")
    check("the revise does not start before the review ends",
          a2["start"] >= rev["end"] - 0.05,
          f"revise {a2['start']:.2f} review end {rev['end']:.2f}")
    pool_end = max(wstruct1["end"], wsent1["end"], a2["end"])
    integrations = {n: s for n, s in spans.items() if re.search(r"_i\d+$", n)}
    check("EVERY integration starts only after the WHOLE pool is done",
          all(s["start"] >= pool_end - 0.05 for s in integrations.values()),
          f"pool end {pool_end:.2f}, earliest integration "
          f"{min(s['start'] for s in integrations.values()):.2f}")
    check("the integrations run in parallel with each other",
          max_concurrency(integrations) >= 2
          or max_concurrency({k: v for k, v in submitted.items() if k in integrations}) >= 2,
          f"max concurrency {max_concurrency(integrations)} over "
          f"{len(integrations)} integration(s); submitted "
          f"{max_concurrency({k: v for k, v in submitted.items() if k in integrations})}")
    judge_map = {n: s for n, s in spans.items() if ("_judge_" in n or n.startswith("judge_"))}
    judge_spans = list(judge_map.values())
    integ_end = max(s["end"] for s in integrations.values())
    check("the judge wave starts only after the last integration",
          min(s["start"] for s in judge_spans) >= integ_end - 0.05,
          f"integrations end {integ_end:.2f}, first judge "
          f"{min(s['start'] for s in judge_spans):.2f}")
    check("judge sessions run in parallel with each other",
          max_concurrency(judge_map) >= 2
          or max_concurrency({k: v for k, v in submitted.items() if k in judge_map}) >= 2,
          f"max concurrency {max_concurrency(judge_map)} over {len(judge_map)} judge(s); "
          f"submitted {max_concurrency({k: v for k, v in submitted.items() if k in judge_map})}")
    # The structural invariant behind every timing check above: the dependency
    # graph has NO stage barrier -- review and revise depend on the base/review
    # only, and integrations wait for the whole pool.
    ctx = nb.Ctx(root)
    ctx.load()
    plan = {e["id"]: e for e in nb.round_run_plan(ctx, 1)}
    check("the DAG has no barrier on the rewrites (guided-review/revise deps exclude wstruct1/wsent1)",
          all(w not in plan["r1_guided_review"]["deps"] for w in ("r1_wstruct1", "r1_wsent1"))
          and all(w not in plan["r1_a2_revise"]["deps"] for w in ("r1_wstruct1", "r1_wsent1"))
          and "r1_guided_review" in plan["r1_a2_revise"]["deps"],
          str({k: plan[k]["deps"] for k in ("r1_guided_review", "r1_a2_revise")}))
    check("the integrations depend on the WHOLE pool",
          all(set(plan[f"r1_i{k}"]["deps"]) >= {"r1_wstruct1", "r1_wsent1", "r1_a2_revise"}
              for k in (1, 2, 3, 4) if f"r1_i{k}" in plan),
          str({k: v["deps"] for k, v in plan.items() if re.search(r"_i\d+$", k)}))
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("the round is decided normally",
          state["rounds"]["1"]["status"] == "done"
          and state["rounds"]["1"]["field"] == ["orig", "wstruct1", "wsent1", "a2", "i1", "i2", "i3", "i4"],
          str(state["rounds"]["1"].get("field")))
    check("the printed plan names the parallel schedule",
          "Sessions start as soon as their inputs exist" in out, out[-200:])


def test_jobs_cap_is_respected():
    print()
    print("== --jobs still caps concurrent sessions ==")
    tmp = scratch("paper_sched1_")
    sleeps = {"PAPER_TIMING_SLEEP": 0.25}
    root, proc, spans = run_round(tmp, rewrites="2", revises="1", jobs=1, sleeps=sleeps)
    check("the serialised round still completes", proc.returncode == 0,
          (proc.stdout + proc.stderr)[-200:])
    check("with --jobs 1 no two sessions overlap", max_concurrency(spans) == 1,
          f"max concurrency {max_concurrency(spans)} over {len(spans)} sessions")
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    check("with --jobs 1 the dependency order is still respected",
          state["rounds"]["1"]["status"] == "done")


def test_dependency_order_is_never_violated():
    print()
    print("== dependencies hold even when the pool is large ==")
    tmp = scratch("paper_sched2_")
    sleeps = {"PAPER_TIMING_SLEEP_W": 0.4, "PAPER_TIMING_SLEEP_R": 0.2,
              "PAPER_TIMING_SLEEP_V": 0.2, "PAPER_TIMING_SLEEP_I": 0.2,
              "PAPER_TIMING_SLEEP_J": 0.1}
    root, proc, spans = run_round(tmp, rewrites="2", revises="2", jobs=12, sleeps=sleeps)
    out = proc.stdout + proc.stderr
    check("the M=2/N=2 round completes", proc.returncode == 0, out[-200:])
    pool = ["r1_wstruct1", "r1_wsent1", "r1_a2_revise", "r1_a3_revise"]
    integrations = {n: s for n, s in spans.items() if re.search(r"_i\d+$", n)}
    check("all K = 1+M+N = 5 integrations ran", len(integrations) == 5, str(sorted(integrations)))
    pool_end = max(spans[n]["end"] for n in pool)
    check("no integration started while a pool member was still running",
          all(s["start"] >= pool_end - 0.05 for s in integrations.values()),
          f"pool end {pool_end:.2f} vs first integration "
          f"{min(s['start'] for s in integrations.values()):.2f}")
    judges = [s for n, s in spans.items() if ("_judge_" in n or n.startswith("judge_"))]
    integ_end = max(s["end"] for s in integrations.values())
    check("no judge started while an integration was still running",
          min(s["start"] for s in judges) >= integ_end - 0.05,
          f"integrations end {integ_end:.2f} vs first judge {min(s['start'] for s in judges):.2f}")
    # field = orig + (wstruct1, wsent1, a2, a3) + (i1..i5) = 10 members, 2 judges each
    check("all ten field members were judged (2 judges each)",
          len(judges) == 20, str(len(judges)))


def test_retry_policy_survives_the_scheduler():
    print()
    print("== a failed session is still retried with a rebuilt sandbox ==")
    tmp = scratch("paper_sched3_")
    sleeps = {"PAPER_TIMING_SLEEP": 0.2}
    root, proc, spans = run_round(tmp, rewrites="1", revises="1", jobs=4, sleeps=sleeps,
                                  retries="1",
                                  extra_env={"PAPER_TIMING_FAIL_ONCE": "r1_a2_revise"})
    out = proc.stdout + proc.stderr
    check("the round completes although one session failed once", proc.returncode == 0,
          out[-300:])
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    rec = state["runs"]["r1_a2_revise"]
    check("the failed session was retried (>= 2 attempts) and ended done",
          rec["status"] == "done" and rec["attempts"] >= 2,
          f"status={rec['status']} attempts={rec['attempts']}")
    check("the retry started AFTER the first attempt failed",
          spans.get("r1_a2_revise", {}).get("last_start", 0)
          >= spans.get("r1_a2_revise", {}).get("first_fail", float("inf")),
          str(spans.get("r1_a2_revise")))
    check("the round still produced a champion",
          state["rounds"]["1"]["status"] == "done" and
          state["rounds"]["1"].get("champion") is not None,
          str(state["rounds"]["1"].get("champion")))


def test_permanent_failure_keeps_the_round_undecided():
    print()
    print("== a permanently failed session keeps the round undecided ==")
    tmp = scratch("paper_sched4_")
    sleeps = {"PAPER_TIMING_SLEEP": 0.1}
    root, proc, spans = run_round(tmp, rewrites="1", revises="1", jobs=4, sleeps=sleeps,
                                  retries="1",
                                  extra_env={"PAPER_TIMING_ALWAYS_FAIL": "r1_a2_revise"})
    out = proc.stdout + proc.stderr
    check("`run` exits non-zero when a session cannot finish", proc.returncode != 0,
          str(proc.returncode))
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    rec = state["runs"]["r1_a2_revise"]
    # `attempts` is the identity counter (it includes the bounded sandbox
    # continuations, F04); the RETRY BUDGET is the full-launch counter.
    check("the failing session tried the whole retry budget",
          rec["status"] == "failed" and rec.get("stage_attempts") == 2
          and 0 <= int(rec.get("continuation_sessions") or 0) <= 2,
          f"status={rec['status']} attempts={rec.get('attempts')} "
          f"stage_attempts={rec.get('stage_attempts')} "
          f"continuations={rec.get('continuation_sessions')}")
    check("the round is NOT decided on a shrunk pool",
          state["rounds"]["1"]["status"] != "done"
          and not state["rounds"]["1"].get("champion"), str(state["rounds"]["1"].get("champion")))
    check("no pin/winner was published from the incomplete round",
          not (root / "pinned" / "r1_a2").exists()
          and not (root / "round1_winner").exists())
    check("the integration runs dependent on the failed session never started",
          all(not re.search(r"_i\d+$", name) for name in spans),
          str(sorted(spans)))


def test_broken_marker_is_a_failed_attempt():
    print()
    print("== a marker that fails its postcheck is retried, never spun on ==")
    tmp = scratch("paper_sched5_")
    sleeps = {"PAPER_TIMING_SLEEP": 0.1}
    start = time.time()
    root, proc, spans = run_round(tmp, rewrites="1", revises="1", jobs=4, sleeps=sleeps,
                                  retries="1",
                                  extra_env={"PAPER_TIMING_BAD_MARKER": "r1_wstruct1"})
    elapsed = time.time() - start
    out = proc.stdout + proc.stderr
    check("the run terminates instead of spinning on the broken marker", elapsed < 240,
          f"{elapsed:.1f}s")
    check("`run` reports the round as incomplete", proc.returncode != 0, str(proc.returncode))
    state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    rec = state["runs"]["r1_wstruct1"]
    check("the broken marker was treated as a FAILED ATTEMPT (whole retry budget used)",
          rec["status"] == "failed" and rec.get("stage_attempts") == 2,
          f"status={rec['status']} attempts={rec.get('attempts')} "
          f"stage_attempts={rec.get('stage_attempts')}")
    checks = sum(1 for line in out.splitlines() if "stage mismatch" in line)
    check("the postcheck error is the stage mismatch the stub wrote",
          checks > 0 and "stage mismatch" in out, out[-200:])
    check("the downstream integration runs never started from the broken package",
          all(not re.search(r"_i\d+$", name) for name in spans), str(sorted(spans)))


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
