#!/usr/bin/env python3
"""Attempt history + evidence retention — red on the pre-fix tree.

The reported gap: the 2026-09-22 root's `r1_guided_review` failed TWICE, for different
reasons, and the run record (and therefore `status`, the run table in
DECISION_REPORT.md and the console) described only the second failure. Attempt
1's three problems existed only because they had been copied into attempt 2's
PROMPT.md, and attempt 1's artifacts were destroyed by the retry that followed
them. The rule this suite guards: EVERY attempt keeps its diagnostics, its
artifacts and its transcript, and the pipeline says where they are.

  A. numbering   attempts are numbered monotonically across `retry`
                 (`attempts_done`), so an archive/log name never collides with a
                 different attempt's.
  B. records     every postcheck AND every process-level failure appends an entry
                 (errors, warnings, artifact quality, marker summary, timing,
                 source) to the run record; the same attempt re-postchecked
                 replaces its entry instead of duplicating it; the log is capped.
  C. archive     a failed attempt's sandbox is preserved before the rebuild
                 (deliverables linked, input corpora and `work/corpus` skipped,
                 transcript moved to runs/_logs/ and referenced), and the copies
                 survive the sandbox's removal.
  D. surfacing   `attempt_history_lines` (used by `status` and the decision
                 report) names every failed attempt with its first problem and
                 where its evidence is; the console prints all of an attempt's
                 problems, one per line, instead of one truncated line.
  E. messages    a repeated boilerplate disposition is quoted in full and names
                 the rows it is about (the operator's only handle on the defect).
  F. prune       a pruned round's attempt archives go with its sandboxes, and the
                 attempt records stay readable in state.json.

Run:  python3 .paper_test/test_attempt_history.py
`PAPER_WS` retargets the suite at a baseline (pre-fix -> red) tree.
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
import time
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_hist", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_hist"] = nb
spec.loader.exec_module(nb)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build_root(tmp: Path) -> nb.Ctx:
    """A round-1 root whose base is a copy of its pristine original (a1 done)."""
    source = tmp / "source"
    write(source / "manuscript-b.md", "title\n")
    write(source / "refs-b.bib", "refs\n")
    root = tmp / "root"
    (root / "runs").mkdir(parents=True)
    (root / "reports").mkdir()
    shutil.copytree(source, root / "non-revised")
    pristine = root / "non-revised"
    ctx = nb.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 1, "rewrites": [1], "revises": [1], "audit": "off",
               "review_split": "off", "placeholder_lookup": "off", "caption_limit": 0,
               "format_policy": {}, "zotero": "off", "vs_original_rule": "median"}
    ctx.state = {"version": nb.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [], "log": [],
                 "source_manifest": nb.hash_manifest(pristine),
                 "original_digest": nb.corpus_tree_digest(pristine),
                 "original_content_fingerprint":
                     nb.corpus_content_set_fingerprint([(pristine, "", ())]),
                 "judge_salt": "attemptsalt", "config": ctx.cfg, "source": str(source)}
    a1 = nb.rid_a1(1)
    shutil.copytree(pristine, root / "runs" / a1 / "base")
    rec = ctx.register(a1, "a1", 1, f"runs/{a1}", source_id=nb.ORIGINAL_ID)
    rec["status"] = "done"
    # `status`/`retry` load the root through Ctx.load(), which needs the config.
    nb.write_json_atomic(ctx.cfg_path, ctx.cfg)
    ctx.save_state()
    return ctx


BOILERPLATE = "OK — summary written from the paragraph's own claim"


def write_failed_review(sb: Path, rec: dict, *, rows: int = 30, with_coverage: bool = False):
    """A review deliverable that cannot pass: no coverage table, boilerplate rows."""
    art = sb / nb.GUIDED_REVIEW_DIR / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"| {i} | cnb-12-2-mainText.docx | Methods | {i} | 5 | summary {i} | "
                     f"{BOILERPLATE} |" for i in range(rows))
    write(art / "OUTLINE.md",
          "# OUTLINE\n\n| # | document | heading | paragraph | words | summary | disposition |\n"
          "|---|---|---|---|---|---|---|\n" + body + "\n")
    write(sb / nb.MARKER_FILE, json.dumps({"stage": "guided_review", "run_id": rec["id"], "round": 1,
                                           "status": "complete",
                                           "summary": {"findings_total": 0}}))
    fj = {"submission_dir": "./base", "findings": []}
    if with_coverage:
        fj["coverage"] = []
    write(sb / nb.GUIDED_REVIEW_DIR / "findings.json", json.dumps(fj))


print("== A. attempt numbering is monotone across retry ==")
rec_a = {"attempts": 0, "attempts_done": 0}
check("A1 the first attempt is number 1", nb.bump_attempt(rec_a) == 1 and
      nb.attempt_number(rec_a) == 1, f"{rec_a}")
nb.bump_attempt(rec_a)
check("A2 the second attempt is number 2", nb.attempt_number(rec_a) == 2)
nb.reset_run_record(rec_a)
check("A3 retry clears `attempts` but not the monotone total",
      rec_a["attempts"] == 0 and nb.attempt_number(rec_a) == 2)
check("A4 the next attempt continues the series",
      nb.bump_attempt(rec_a) == 3 and nb.attempt_number(rec_a) == 3)

print()
print("== B. every attempt is recorded (postcheck, process, caps) ==")
ctx = build_root(scratch("paper_hist_b_"))
rec = nb.materialize_review(ctx, 1)
sb = ctx.sandbox_of(rec)
write_failed_review(sb, rec)
nb.bump_attempt(rec)
ok1 = nb.postcheck(ctx, rec)
check("B1 the failed attempt is appended with its errors and artifact quality",
      not ok1 and len(rec["attempts_log"]) == 1
      and rec["attempts_log"][0]["ok"] is False
      and len(rec["attempts_log"][0]["errors"]) >= 3
      and rec["attempts_log"][0]["status"] == "failed",
      str(rec["attempts_log"][0]["errors"])[:120])
check("B2 a fresh attempt claims no kept path yet (it is set when the sandbox is kept)",
      rec["attempts_log"][0]["archive"] is None
      and rec["attempts_log"][0]["sandbox_moved_to"] is None
      and nb.sandbox_attempts(rec) == [1],
      f"archive={rec['attempts_log'][0]['archive']!r} live={nb.sandbox_attempts(rec)}")
before = len(rec["attempts_log"])
nb.postcheck(ctx, rec)                       # same attempt, re-postchecked
check("B3 a re-postcheck of the SAME attempt replaces its entry",
      len(rec["attempts_log"]) == before, f"{len(rec['attempts_log'])} entries")
proc = {"id": "r1_wstruct1", "kind": "rewrite", "round": 1, "status": "pending", "attempts": 0,
        "sandbox": "runs/r1_wstruct1", "last_duration": None, "postcheck": None}
ctx.state["runs"]["r1_wstruct1"] = proc
nb.bump_attempt(proc)
nb.record_attempt(ctx, proc, False, ["agent exited rc=1"], [], source="process")
check("B4 a process-level failure is recorded like a postcheck failure",
      proc["attempts_log"][0]["source"] == "process"
      and proc["attempts_log"][0]["errors"] == ["agent exited rc=1"])
for _ in range(nb.ATTEMPTS_LOG_LIMIT + 5):
    nb.bump_attempt(proc)
    nb.record_attempt(ctx, proc, False, ["boom"], [])
check("B5 the history is capped so a retry loop cannot grow state.json without bound",
      len(proc["attempts_log"]) == nb.ATTEMPTS_LOG_LIMIT
      and proc["attempts_log"][-1]["attempt"] > nb.ATTEMPTS_LOG_LIMIT,
      f"{len(proc['attempts_log'])} entries, last attempt "
      f"{proc['attempts_log'][-1]['attempt']}")
# EVERY message of an attempt is kept (no count cap -- that is how attempt 1's two
# other problems disappeared on the 2026-09-22 root); the only guard left is a
# total-size cap, and it says exactly how many messages it left out.
many = [f"m{i}" for i in range(2000)]
kept = nb._attempt_messages(many)
check("B6 every message is kept, however many an attempt produced",
      len(kept) == len(many) and kept[0] == "m0" and kept[-1] == "m1999",
      f"{len(kept)} of {len(many)}")
huge = ["x" * nb.ATTEMPT_MESSAGE_LIMIT for _ in range(
    nb.ATTEMPT_LIST_BYTES_LIMIT // nb.ATTEMPT_MESSAGE_LIMIT + 5)]
capped = nb._attempt_messages(huge)
check("B7 a pathological total size is cut, and the note says how much was left out",
      len(capped) < len(huge) and "NOT copied into" in capped[-1],
      f"{len(capped)} of {len(huge)}")

print()
print("== C. a failed attempt's sandbox is kept as <run>_try<N>_failed ==")
write(sb / "_agent.log", "attempt 1 transcript\n")
failed_attempt = nb.attempt_number(rec)
nb.rebuild_sandbox(ctx, rec)
arch = nb.failed_sandbox_dir(ctx, rec, 1)
kept_outline = arch / nb.GUIDED_REVIEW_DIR / "artifacts" / "OUTLINE.md"
check("C1 the WHOLE sandbox is kept under runs/<run>_try1_failed (deliverables included)",
      arch.is_dir() and arch.name == f"{rec['id']}_try1_failed"
      and kept_outline.is_file() and BOILERPLATE in kept_outline.read_text(encoding="utf-8"),
      f"{arch.name}: {sorted(p.name for p in arch.iterdir())[:8] if arch.is_dir() else '-'}")
check("C2 the kept sandbox is the whole attempt (inputs and transcript survive)",
      (arch / "base").is_dir() and (arch / "non-revised").is_dir()
      and (arch / "_agent.log").read_text(encoding="utf-8").startswith("attempt 1 transcript"),
      str(sorted(p.name for p in arch.iterdir()))[:160])
check("C3 the record names the kept sandbox and the live sandbox holds no attempts",
      rec["attempts_log"][0]["sandbox_moved_to"] == f"runs/{arch.name}"
      and nb.sandbox_attempts(rec) == [],
      str(rec["attempts_log"][0].get("sandbox_moved_to")))
record = json.loads((arch / "record.json").read_text(encoding="utf-8"))
check("C4 the kept sandbox is self-describing (record.json carries the attempt's record)",
      record["attempt"] == 1 and record["ok"] is False and record["run_id"] == rec["id"]
      and record["errors"] and record["attempts_in_sandbox"] == [1],
      str(sorted(record))[:140])
rebuilt = ctx.sandbox_of(rec) / nb.GUIDED_REVIEW_DIR / "artifacts" / "OUTLINE.md"
check("C6 the sandbox itself was rebuilt fresh (no marker, no stale deliverable)",
      not (ctx.sandbox_of(rec) / nb.MARKER_FILE).exists()
      and (not rebuilt.is_file() or BOILERPLATE not in rebuilt.read_text(encoding="utf-8")))
check("C7 the preserved copy is independent of the sandbox it came from",
      kept_outline.read_text(encoding="utf-8").count(BOILERPLATE) == 30)

print()
print("== D. the history is surfaced (status, report, console) ==")
lines = "\n".join(nb.attempt_history_lines(ctx))
check("D1 the history names the run, the attempt and its first problem",
      f"{rec['id']} (guided_review, round 1): 1 attempt(s), 1 failed" in lines
      and "attempt 1" in lines and "problem(s)" in lines, lines[:160])
check("D2 the history points at the kept sandbox and the transcript it carries",
      f"kept: runs/{rec['id']}_try1_failed/" in lines
      and f"transcript: runs/{rec['id']}_try1_failed/_agent.log" in lines,
      lines[-200:])
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    nb.print_failure(rec["id"], rec["attempts_log"][0]["errors"])
out = buf.getvalue()
check("D3 the console prints every problem, one per line (no 140-character cut)",
      all(e in out for e in rec["attempts_log"][0]["errors"])
      and out.count("\n        - ") == len(rec["attempts_log"][0]["errors"]),
      out[:160])
status_buf = io.StringIO()
ctx.save_state()          # `status` re-loads the root from disk
with contextlib.redirect_stdout(status_buf), contextlib.redirect_stderr(status_buf):
    try:
        nb.cmd_status(type("A", (), {"root": str(ctx.root)})())
    except SystemExit as e:
        print(f"[debug] cmd_status exited {e}")
check("D4 `status` shows the attempt history",
      "ATTEMPT HISTORY" in status_buf.getvalue()
      and f"{rec['id']} (guided_review, round 1)" in status_buf.getvalue(),
      status_buf.getvalue()[-500:])

print()
print("== E. the failure message names the rows it is about ==")
rows = [{"document": "cnb-12-2-mainText.docx", "heading": "Methods", "paragraph": str(i),
         "summary": f"s{i}", "disposition": BOILERPLATE} for i in range(30)]
probs = nb.disposition_artifact_problems(rows)
msg = next((p for p in probs if "repeat the SAME sentence" in p), "")
check("E1 the repeated sentence is quoted in full, not cut at 70 characters",
      BOILERPLATE.lower() in msg and "(truncated)" not in msg, msg[:200])
check("E2 the message names the rows",
      "rows: cnb-12-2-mainText.docx / Methods / para 0" in msg and "and 26 more" in msg,
      msg[-160:])
outline_rows = [{"document": "d.docx", "heading": "h", "paragraph": str(i), "summary": "",
                 "disposition": f"v{i}"} for i in range(30)]
omsg = " ".join(nb.outline_artifact_problems(outline_rows))
check("E3 the empty-summary message names rows too",
      "OUTLINE rows carry no summary" in omsg and "d.docx / h / para 0" in omsg, omsg[:200])

print()
print("== F. prune reclaims the archives, the records stay ==")
ctx2 = build_root(scratch("paper_hist_f_"))
ctx2.cfg["rounds"] = 1
rec2 = nb.materialize_review(ctx2, 1)
nb.bump_attempt(rec2)
write_failed_review(ctx2.sandbox_of(rec2), rec2)
nb.postcheck(ctx2, rec2)
nb.rebuild_sandbox(ctx2, rec2)
ctx2.round_rec(1).update({"status": "done"})
ctx2.save_state()
arch2 = nb.failed_sandbox_dir(ctx2, rec2, 1)
check("F1 the kept failed sandbox exists before prune",
      arch2.is_dir() and arch2.name == f"{rec2['id']}_try1_failed", arch2.name)
args = type("A", (), {"keep_latest": 0, "yes": True})()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    nb._cmd_prune_locked(ctx2, args)
check("F2 prune removes the kept failed sandbox of the pruned round", not arch2.is_dir(),
      buf.getvalue()[:160])
check("F3 the attempt record survives in state.json and says the kept sandbox is gone",
      rec2["attempts_log"][0].get("archive_pruned") is True
      and "archive pruned" in "\n".join(nb.attempt_history_lines(ctx2)))

print()
print("== G. the transcript's header names the attempt and its true start time ==")
ctx3 = build_root(scratch("paper_hist_g_"))
rec3 = nb.materialize_review(ctx3, 1)
nb.bump_attempt(rec3)
nb.record_attempt(ctx3, rec3, False, ["boom"], [])       # attempt 1 is on the books
before = nb.utcnow()
res = nb._execute_attempt_in(ctx3.sandbox_of(rec3), rec3, ["true"], 60)
log = (ctx3.sandbox_of(rec3) / "_agent.log").read_text(encoding="utf-8")
after = nb.utcnow()
header = next((ln for ln in log.splitlines() if ln.startswith("===== attempt")), "")
check("G1 the header numbers the attempt the way the history does",
      header.startswith("===== attempt 2 start "), header)
check("G2 the header carries the START time, not the time the agent returned",
      before <= header.split("start ")[1].rstrip(" =") <= after
      and f"dur={res['dur']:.1f}s" in log, f"{header} | before={before} after={after}")
rec3["last_duration"] = round(res["dur"], 1)
nb.bump_attempt(rec3)
nb.record_attempt(ctx3, rec3, True, [], [])
check("G3 the history's attempt carries that same start time and duration",
      rec3["attempts_log"][1]["started"] == header.split("start ")[1].rstrip(" =")
      and rec3["attempts_log"][1]["duration"] == round(res["dur"], 1),
      f"{rec3['attempts_log'][1]['started']} vs {header}")

print()
print("== H. the invocation log (reports/<cmd>-<stamp>.log) ==")
root_h = scratch("paper_hist_h_")
log_path = nb.start_run_log("run", root_h, ["paper_refine_pipeline.py", "run", "--root", str(root_h)])
check("H1 start_run_log opens reports/<cmd>-<stamp>.log with a header",
      log_path.is_file() and log_path.parent.name == "reports"
      and "paper_refine_pipeline run" in log_path.read_text(encoding="utf-8")
      and "--root" in log_path.read_text(encoding="utf-8"), str(log_path))
_stdout, _stderr = sys.stdout, sys.stderr
nb.install_run_log(log_path)
print("hello from the run log")
sys.stdout, sys.stderr = _stdout, _stderr
check("H2 the installed tee mirrors both console streams into the file",
      "hello from the run log" in log_path.read_text(encoding="utf-8"))
ctx_h = build_root(scratch("paper_hist_h2_"))
nb.CURRENT_RUN_LOG = log_path
ctx_h.save_state()
saved = json.loads(ctx_h.state_path.read_text(encoding="utf-8"))
nb.CURRENT_RUN_LOG = None
check("H3 a saved root records the invocation's log under `run_logs`",
      (saved.get("run_logs") or []) and str(saved["run_logs"][-1]).endswith(log_path.name),
      str(saved.get("run_logs")))
inner = nb.start_run_log("retry", ctx_h.root, ["paper_refine_pipeline.py", "retry"])
nb.CURRENT_RUN_LOG = inner
ctx_h.save_state()
saved = json.loads(ctx_h.state_path.read_text(encoding="utf-8"))
nb.CURRENT_RUN_LOG = None
check("H4 a log inside the root is recorded as a root-relative path",
      saved["run_logs"][-1] == f"reports/{inner.name}",
      f"{saved['run_logs'][-1]!r} vs {f'reports/{inner.name}'!r}")
# print_raw (`--json`) must reach the tee exactly ONCE. main() stamps FIRST and
# installs the tee inside the stamper, so `sys.stdout` is the TimestampedStream
# and `print_raw`'s underlying stream IS the RunLogStream -- the raw write already
# lands in the file. Mirroring into the stamper's delegated `_fh` as well wrote
# every `--json` line to the log twice.
_stdout, _stderr = sys.stdout, sys.stderr
json_log = nb.start_run_log("run", root_h, ["paper_refine_pipeline.py", "run", "--json"])
nb.install_timestamped_streams()
nb.install_run_log(json_log)
nb.print_raw('{"probe": "print_raw"}')
sys.stdout.flush()
sys.stdout, sys.stderr = _stdout, _stderr
n_json = json_log.read_text(encoding="utf-8").count('{"probe": "print_raw"}')
check("H5 a --json line reaches the invocation log exactly once", n_json == 1, f"n={n_json}")

print()
print("== I. the retry prompt is told EVERY failure of the previous attempt ==")
many_errors = [f"decision artifact artifacts/T{i}.md: {i} of {i} row(s) have an EMPTY "
               f"disposition cell (every seeded row must be disposed or reconciled)"
               for i in range(1, 7)]
rec_i = {"id": "r1_guided_review", "kind": "guided_review", "round": 1, "attempts": 1, "attempts_done": 1,
         "postcheck": {"ok": False, "errors": many_errors[:1], "warnings": ["wstruct1", "wsent1"]},
         "attempts_log": [{"attempt": 1, "ok": False, "n_errors": len(many_errors),
                           "n_warnings": 2, "errors": many_errors, "warnings": ["wstruct1", "wsent1"],
                           "sandbox_moved_to": "runs/r1_guided_review_try1_failed"}]}
nb.CURRENT_RUN_LOG = None
text = nb.prior_failure_text(rec_i)
check("I1 EVERY error of the previous attempt reaches the next session (no 4/1200-char cut)",
      all(e in text for e in many_errors) and "fix ALL of them" in text,
      text[:160])
check("I2 the attempt's warnings and its kept sandbox are named too",
      "wstruct1" in text and "wsent1" in text and "runs/r1_guided_review_try1_failed" in text)
check("I3 the block is built from the complete attempts_log entry, not `last_error`",
      nb.prior_failure_text({"attempts": 1, "last_error": "x" * 4000,
                             "attempts_log": rec_i["attempts_log"]}) == text)
check("I4 a first attempt still gets the FIRST-ATTEMPT block",
      nb.prior_failure_block({}).startswith("=== FIRST ATTEMPT ==="))

print()
print("== J. which pipeline is running is recorded and checked ==")
root_j2 = scratch("paper_hist_j_")
src_j = root_j2 / "source"
write(src_j / "manuscript-b.md", "title\n")
subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup", "--source", str(src_j),
                "--root", str(root_j2 / "root"), "--rounds", "1", "--judges", "1",
                "--rewrites", "1", "--revises", "0"], capture_output=True, check=True)
state_j = json.loads((root_j2 / "root" / "state.json").read_text(encoding="utf-8"))
ident = state_j.get("pipeline") or {}
own = nb.pipeline_identity()
check("J1 setup records the running script's path, version and digest",
      bool(ident.get("sha256")) and ident["sha256"] == own["sha256"]
      and Path(ident["path"]).name == Path(own["path"]).name, str(ident)[:140])
ctx_j = nb.Ctx(root_j2 / "root")
ctx_j.state = state_j
check("J2 the recorded copy prints no note", nb.pipeline_identity_note(ctx_j) == "")
state_j2 = dict(state_j, pipeline=dict(ident, sha256="0" * 64, path="/somewhere/else.py"))
ctx_j.state = state_j2
note = nb.pipeline_identity_note(ctx_j)
check("J3 a patched / different copy says so, naming both digests",
      "NOT the copy recorded at setup" in note and "0" * 16 in note and "/somewhere/else.py" in note,
      note[:160])

print()
print("== K. an archive-name collision records the path it actually used ==")
ctx_k = build_root(scratch("paper_hist_k_"))
rec_k = nb.materialize_review(ctx_k, 1)
nb.bump_attempt(rec_k)
# only one `_try*_failed` dir exists, so the next archive name is `_try2_failed`;
# pre-create it to force unique_path() to rename the archive
(ctx_k.runs_dir / f"{rec_k['id']}_try2_failed").mkdir()
dest_k = nb.move_failed_sandbox(ctx_k, rec_k)
record_k = json.loads((dest_k / "record.json").read_text(encoding="utf-8"))
check("K1 a collided archive name is renamed AND record.json names the renamed path",
      dest_k.name.endswith("-2") and record_k["moved_to"] == f"runs/{dest_k.name}",
      f"{dest_k.name} / {record_k['moved_to']}")

print()
print("== L. run-log stamping, locale-safe prompts, and timeout cleanup ==")

# L1: the per-invocation log must carry the stamped lines the console shows.
root_l = root_j2 / "root"
proc_l = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "prune",
                         "--root", str(root_l), "--keep-latest", "1"],
                        capture_output=True, text=True)
console_lines = [ln for ln in proc_l.stdout.splitlines() if "[prune] root: " in ln]
logfiles = sorted((root_l / "reports").glob("prune-*.log"))
log_lines = [ln for ln in logfiles[0].read_text(encoding="utf-8").splitlines()
             if "[prune] root: " in ln] if logfiles else []
check("L1 the run log carries the same stamped line the console printed",
      bool(console_lines) and log_lines and log_lines[0] == console_lines[0],
      f"rc={proc_l.returncode} console={console_lines[:1]} log={log_lines[:1]} "
      f"stderr={(proc_l.stderr or '')[-160:]!r} logs={[p.name for p in logfiles]}")

# L2: an agent prompt must not depend on the operator's locale encoding.
child_l2 = scratch("paper_hist_l2_") / "child.py"
write(child_l2, (
    "import importlib.util, json, sys, tempfile\n"
    "from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('pp2', sys.argv[1])\n"
    "pp = importlib.util.module_from_spec(spec); sys.modules['pp2'] = pp\n"
    "spec.loader.exec_module(pp)\n"
    "sb = Path(tempfile.mkdtemp())\n"
    "(sb / 'PROMPT.md').write_text('an em dash \u2014 and a \u4e2d\u6587 name\\n',"
    " encoding='utf-8')\n"
    "out = sb / 'got.txt'\n"
    "cmd = [sys.executable, '-c', \"import sys; open(sys.argv[1],'wb')"
    ".write(sys.stdin.buffer.read())\", str(out)]\n"
    "res = pp._execute_attempt_in(sb, {'id': 'r1_l2'}, cmd, 60)\n"
    "print(json.dumps({'rc': res['rc'], 'error': res['error'],\n"
    "                  'got': out.read_text(encoding='utf-8') if out.exists() else None}))\n"))
env_l2 = dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0")
proc_l2 = subprocess.run([sys.executable, str(child_l2), str(WS / "paper_refine_pipeline.py")],
                         capture_output=True, text=True, env=env_l2)
try:
    payload_l2 = json.loads(proc_l2.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    payload_l2 = {}
check("L2 a non-ASCII prompt is delivered under a non-UTF-8 locale",
      payload_l2.get("rc") == 0 and payload_l2.get("error") is None
      and str(payload_l2.get("got") or "").startswith("an em dash"),
      json.dumps(payload_l2, ensure_ascii=False)[:180] + (proc_l2.stderr or "")[-120:])

# L3: a timed-out session must take its whole process group with it.
tmp_l3 = scratch("paper_hist_l3_")
sb_l3 = tmp_l3 / "sb"
sb_l3.mkdir()
write(sb_l3 / "PROMPT.md", "hi\n")
pidfile_l3 = sb_l3 / "grandchild.pid"
write(sb_l3 / "child.sh",
      "#!/bin/sh\nsleep 987654 & echo $! > \"%s\"\nsleep 987654\n" % pidfile_l3)
res_l3 = nb._execute_attempt_in(sb_l3, {"id": "r1_l3"}, ["/bin/sh", str(sb_l3 / "child.sh")], 1)


def _proc_running(pid: int):
    """True while `pid` is more than a zombie (Linux /proc; falls back to kill)."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").split(") ", 1)[1].split()[0]
        return state not in ("Z", "X")
    except (OSError, IndexError):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


grandchild = int(pidfile_l3.read_text(encoding="utf-8").strip()) if pidfile_l3.is_file() else 0
deadline = time.time() + 5
while grandchild and time.time() < deadline and _proc_running(grandchild):
    time.sleep(0.1)
leaked = bool(grandchild) and _proc_running(grandchild)
if leaked:                                        # never leak the probe process
    try:
        os.kill(grandchild, 9)
    except OSError:
        pass
check("L3 a timed-out agent session leaves no descendant behind",
      (res_l3.get("error") or "").startswith("TIMEOUT") and grandchild and not leaked,
      f"error={res_l3.get('error')!r} grandchild={grandchild} leaked={leaked}")

for d in TMPDIRS:
    shutil.rmtree(d, ignore_errors=True)

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL ATTEMPT-HISTORY CHECKS PASSED")
