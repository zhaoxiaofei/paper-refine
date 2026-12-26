#!/usr/bin/env python3
"""Regression checks for the 2026-12-21 iteration-02 verified-findings wave 1.

Covers the 40 candidates kept by both verification passes:
F02 F03 F04 F05 F06 F07 F08 F10 F11 F12 F14 F15-F26 F28 F29 F30 F31 F32
F33 F34 F35 F36 F37 F38 F39 F40 F41 F43 F44 F45.

Run:  python3 .paper_test/test_fix_bugs_20261221_iteration02_wave1.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
SCRIPTS = WS / "paper-skills" / "paper-review" / "scripts"
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fixbugs1221i2_pp", WS / "paper_refine_pipeline.py")
fmt = _load("fixbugs1221i2_fmt", WS / "paper_docx_format.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}"
          + (f"  -- {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1221i2_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def run_cli(script, *args, timeout=30, cwd=None):
    path = Path(script)
    if not path.is_absolute():
        path = SCRIPTS / script
    return subprocess.run([sys.executable, str(path), *map(str, args)],
                          capture_output=True, text=True, timeout=timeout,
                          cwd=str(cwd or WS))


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


def _plan_row(file, wrong, correct, rid="RP-1"):
    return {"id": rid, "file": file, "location": "line 1", "wrong": wrong,
            "correct": correct, "basis": "source", "edit": "replace",
            "evidence": "source records the value"}


class _WQFixture:
    def __init__(self, kind="rewrite", output="rewritten"):
        self.root = scratch("fb1221i2_wq_")
        self.sb = self.root / "writer"
        (self.sb / output).mkdir(parents=True)
        write(self.sb / "PROMPT.md", "mandate")
        self.kind = kind
        self.output = output
        self.rec = {"id": "author", "kind": kind, "round": 1,
                    "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                           "retry_backoff_max": 0}}
        self.calls = []
        self.plan = []
        self.initial_blocked = []
        self.repairs = {}
        self.extra_files = {}
        self.verification_rows = []
        self.verification_blocked = []

    def write_artifact(self, name, text):
        write(self.sb / self.output / name, text)

    def fake(self, sb, rec, cmd, timeout, *a, **k):
        self.calls.append(rec["kind"])
        if rec["kind"] == "write-audit":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.plan, "blocked": self.initial_blocked})
        elif rec["kind"] == "write-repair":
            for rel, (old, new) in self.repairs.items():
                p = sb / "artifact" / rel
                p.write_text(p.read_text(encoding="utf-8").replace(old, new),
                             encoding="utf-8")
            for rel, text in self.extra_files.items():
                write(sb / "artifact" / rel, text)
            pp.write_json_atomic(sb / "LEDGER.json", {"rows": [
                {"id": r["id"], "verdict": "confirmed",
                 "reason": "checked source line 1", "before": r["wrong"],
                 "after": r["correct"]} for r in self.plan]})
        elif rec["kind"] == "write-verification":
            pp.write_json_atomic(sb / "AUDIT.json",
                                 {"rows": self.verification_rows,
                                  "blocked": self.verification_blocked})
        return {"rc": 0, "dur": 0, "error": None}

    def run_audit(self):
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=self.fake):
            return pp.audit_write_output(self.sb, self.rec, ["stub"], 10, repair=True)


# ------------------------------------------------------------------ F02-F04, F07
def t_f02_f04_f07():
    print("\n== F02/F03/F04/F07: blocked author-work merge, repair count, schema ==")
    fx = _WQFixture()
    fx.write_artifact("letter.md", "n = 10\n")
    fx.plan = [_plan_row("letter.md", "n = 10", "n = 20")]
    fx.repairs = {"letter.md": ("n = 10", "n = 20")}
    fx.initial_blocked = [{"id": "B-INITIAL", "issue": "author decision"}]
    fx.verification_rows = [_plan_row("letter.md", "n = 20", "n = 30", "AUD-RESID")]
    result = fx.run_audit()
    adv = result.get("author_work_advisory") or []
    adv_ids = [r.get("id") for r in adv if isinstance(r, dict)]
    check("F02 initial audit blocked items survive a residual verification row as advisory",
          result.get("status") == "done"
          and result.get("withheld_candidate") is True
          and "B-INITIAL" in adv_ids and "AUD-RESID" in adv_ids
          and not result.get("blocked_author_work"),
          f"status={result.get('status')} ids={adv_ids}")
    check("F03 a withheld RESULT counts the confirmed repair rows",
          result.get("repairs") == 1, str(result.get("repairs")))

    fx2 = _WQFixture()
    fx2.write_artifact("letter.md", "n = 10\n")
    fx2.plan = [_plan_row("letter.md", "n = 10", "n = 20")]
    fx2.repairs = {"letter.md": ("n = 10", "n = 20")}
    fx2.initial_blocked = [{"id": "B-INITIAL", "issue": "author decision"}]
    fx2.verification_blocked = ["legacy string author note"]
    result2 = fx2.run_audit()
    wq_items = result2.get("blocked_author_work") or result2.get("author_work_advisory") or []
    item_ids = [r.get("id") for r in wq_items if isinstance(r, dict)]
    legacy = [r for r in wq_items if isinstance(r, dict)
              and r.get("issue") == "legacy string author note"]
    check("F02 initial blocked items survive verification-only blocked work",
          "B-INITIAL" in item_ids, str(item_ids))
    check("F04 verification string blocked entries are normalized to objects",
          bool(legacy) and bool(legacy[0].get("id"))
          and all(isinstance(r, dict) for r in wq_items),
          str(wq_items)[:240])

    d = scratch("fb1221i2_plan_bad_")
    write(d / "doc.md", "Body.\n")
    aud = write(d / "AUDIT.json", json.dumps({"rows": [], "blocked": [5]}))
    bad_blocked = False
    try:
        pp._write_plan(aud, d)
    except ValueError:
        bad_blocked = True
    check("F04 malformed blocked elements are rejected", bad_blocked)

    # F07: a completed non-advisory audit with only blocked items is blocked.
    fx3 = _WQFixture(kind="add-venue", output="store")
    fx3.write_artifact("letter.md", "n = 10\n")
    fx3.initial_blocked = [{"id": "B-1", "issue": "author must decide"}]
    try:
        result3 = fx3.run_audit()
    except Exception as exc:                                      # noqa: BLE001
        result3 = {"status": "raised", "error": f"{type(exc).__name__}: {exc}"}
    persisted = {}
    try:
        persisted = json.loads((fx3.sb / "write_quality" / "RESULT.json")
                               .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    check("F07 blocked-only non-advisory audit returns status=blocked",
          result3.get("status") == "blocked"
          and persisted.get("status") == "blocked"
          and "blocked author work" in str(result3.get("error") or ""),
          f"result={result3.get('status')} persisted={persisted.get('status')}")


# ------------------------------------------------------------------ F05, F08
def t_f05_f08():
    print("\n== F05/F08: work scratch edits and write-plan literal/nesting checks ==")
    root = scratch("fb1221i2_f05_")
    pre, after = root / "pre", root / "after"
    write(pre / "doc.md", "Old claim.\n")
    write(after / "doc.md", "New claim.\n")
    write(pre / "work" / "diffs" / "w2_cover_P04.md", "old view\n")
    write(after / "work" / "diffs" / "w2_cover_P04.md", "new view\n")
    row = _plan_row("doc.md", "Old claim.", "New claim.")
    ledger = write(root / "LEDGER.json", json.dumps({"rows": [{
        "id": "RP-1", "verdict": "confirmed",
        "reason": "doc.md:1 quotes Old claim. and replaces it with New claim.",
        "before": "Old claim.", "after": "New claim."}]}))
    ok = err = ""
    try:
        pp._write_repair_check(pre, after, [row], ledger)
        ok = True
    except Exception as exc:                                      # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
    check("F05 a changed work/ derived view is accepted by the write-repair check",
          ok, err)

    write(after / "unplanned.md", "new\n")
    rejected = False
    try:
        pp._write_repair_check(pre, after, [row], ledger)
    except ValueError:
        rejected = True
    check("F05 an unplanned manuscript edit is still rejected", rejected)

    d = scratch("fb1221i2_f08_")
    d.mkdir(exist_ok=True)
    write(d / "letter.md", "Result (old).\n")
    for label, wrong, correct in (
            ("descriptive", "this text is not in the file", "x"),
            ("nesting", "Result (old).", "Result (new (nested) text).")):
        aud = write(d / f"AUDIT-{label}.json", json.dumps({
            "rows": [_plan_row("letter.md", wrong, correct)]}))
        rejected = False
        try:
            pp._write_plan(aud, d)
        except ValueError:
            rejected = True
        check(f"F08 write plan rejects a {label} row", rejected)


# ------------------------------------------------------------------ F06, F10-F12
def t_f06_f10_f12():
    print("\n== F06/F10/F11/F12: champion blocked record and audit-policy parsers ==")
    root = scratch("fb1221i2_f06_")
    runs = root / "runs"

    class Ctx:
        def __init__(self):
            self.root = root
            self.runs_dir = runs
            self.cfg = {"champion_audit": "on"}
            self.state = {"runs": {}}

        def run(self, rid):
            return self.state["runs"].get(rid)

        def register(self, rid, kind, r, path, **kw):
            rec = {"id": rid, "kind": kind, "round": r, "status": "pending",
                   "sandbox": path}
            self.state["runs"][rid] = rec
            return rec

        def save_state(self):
            pass

    ctx = Ctx()
    calls = []

    def fake_audit(sb, rec, cmd, timeout, **kw):
        calls.append(1)
        sb.mkdir(parents=True, exist_ok=True)
        return {"status": "done", "withheld_candidate": True,
                "withheld_reason": "post-repair verification found unresolved defects",
                "author_work_advisory": [{"id": "B-CHAMP", "issue": "post-repair residual"}],
                "artifact_digest": "d", "audited_digest": "d"}

    def stage(c, r, pre, sb):
        sb.mkdir(parents=True, exist_ok=True)
        (sb / pp.CHAMPION_DIR).mkdir(exist_ok=True)

    raised_first = raised_second = False
    with mock.patch.object(pp, "_stage_champion_inputs", side_effect=stage), \
            mock.patch.object(pp, "recorded_version_digest", return_value="digest"), \
            mock.patch.object(pp, "audit_write_output", side_effect=fake_audit):
        try:
            rr1 = pp.champion_audit_chain(ctx, 1, "a2", cmd=["stub"], timeout=1,
                                          retries=0, retry_backoff=0, retry_backoff_max=0)
        except ValueError:
            raised_first = True
            rr1 = {}
        try:
            rr2 = pp.champion_audit_chain(ctx, 1, "a2", cmd=["stub"], timeout=1,
                                          retries=0, retry_backoff=0, retry_backoff_max=0)
        except ValueError:
            raised_second = True
            rr2 = {}
    rec = ctx.run("r1_champion_audit") or {}
    ids = [r.get("id") for r in rec.get("author_work_advisory") or []
           if isinstance(r, dict)]
    check("F06 a withheld champion repair keeps the pre-repair champion and advisory",
          not raised_first and not raised_second
          and rr1.get("post_champion") is None
          and rr2.get("post_champion") is None
          and "B-CHAMP" in ids
          and rec.get("status") == "done"
          and not rec.get("blocked_author_work"),
          f"raised={raised_first}/{raised_second} status={rec.get('status')} ids={ids}")
    check("F06 the withheld candidate is not re-audited endlessly",
          len(calls) == 1, f"calls={len(calls)}")

    check("F10 write_audit_policy defaults champion_audit on-with-both-judged when the key is absent",
          pp.write_audit_policy(None, {}, "champion_audit") == "on-with-both-judged",
          pp.write_audit_policy(None, {}, "champion_audit"))
    check("F11 champion_audit_of treats JSON false and 0 as off",
          pp.champion_audit_of(SimpleNamespace(cfg={"champion_audit": False})) == "off"
          and pp.champion_audit_of(SimpleNamespace(cfg={"champion_audit": 0})) == "off"
          and pp.champion_audit_of(SimpleNamespace(cfg={"champion_audit": "0"})) == "off"
          and pp.champion_audit_of(SimpleNamespace(cfg={})) == "on-with-both-judged")
    states = {False: False, 0: False, "0": False, "false": False,
              "no": False, "none": False, "off": False, None: True,
              "on": True, "true": True}
    got = {v: pp.revision_chain_enabled(SimpleNamespace(cfg={"revision_audit_chain": v}))
           for v in states}
    check("F12 revision_chain_enabled honours every off spelling and JSON false/0",
          got == states, str(got))


# ------------------------------------------------------------------ F14
def t_f14():
    print("\n== F14: a refused primary guideline stops legacy fallback ==")
    d = scratch("fb1221i2_gl_")
    d.mkdir(exist_ok=True)
    primary = d / "README-AUTHOR-PROVIDED-INSTRUCTION.xml"
    primary.symlink_to(d / "missing-target.xml")
    legacy = write(d / "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
                   "tolerate: F-001\n")
    ctx = SimpleNamespace(pristine=d, state={})
    loaded = pp.load_paper_refine_guideline(ctx)
    check("F14 a symlinked primary guideline does not fall back to a legacy alias",
          loaded.get("directives") == []
          and any("symlink" in p for p in loaded.get("problems") or []),
          str(loaded)[:240])
    pkg = d / "pkg"
    pkg.mkdir()
    rel = pp.publish_author_guideline(ctx, pkg)
    check("F14 publish_author_guideline does not publish the blocked legacy alias",
          rel == "" and not (pkg / legacy.name).exists(), str(rel))


# ------------------------------------------------------------------ F15-F19
def t_f15_f19():
    print("\n== F15-F19: report writes refuse a planted symlinked destination ==")
    cases = (
        ("F15", "extract_occurrences.py", ["--work", "{w}", "--out", "{w}", "--term", "hello"],
         "occurrences_hello.md"),
        ("F16", "enumerate_conventions.py", ["--work", "{w}", "--out", "{w}"],
         "STYLE_VARIANTS.md"),
        ("F17", "extract_numbers.py", ["--work", "{w}", "--out", "{w}"],
         "artifacts/M4_numbers.md"),
        ("F18", "extract_citations.py", ["--work", "{w}", "--out", "{w}"],
         "artifacts/M2_citations.md"),
        ("F19", "extract_acronyms.py", ["--work", "{w}", "--out", "{w}"],
         "artifacts/M1_acronyms.md"),
    )
    for fid, script, argv, report_rel in cases:
        root = scratch(f"fb1221i2_{fid}_")
        work = root / "work"
        write(work / "corpus" / "hello.txt",
              "Hello world. Text cites [1].\n\nReferences\n\n1. A title.\n")
        victim = root / "victim.txt"
        victim.write_text("VICTIM\n", encoding="utf-8")
        destination = work / report_rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(victim)
        args = [a.format(w=str(work)) for a in argv]
        proc = run_cli(script, *args)
        check(f"{fid} report write refuses a symlinked destination",
              proc.returncode == 2 and victim.read_text(encoding="utf-8") == "VICTIM\n",
              f"rc={proc.returncode} victim={victim.read_text(encoding='utf-8')[:40]!r} "
              f"err={(proc.stdout + proc.stderr)[-160:]}")


# ------------------------------------------------------------------ F20-F26
def t_f20_f26():
    print("\n== F20-F26: convert_corpus work/inventory symlinks and corpus symlinks ==")
    for name in ("inventory.md", "inventory.json"):
        root = scratch(f"fb1221i2_f20_{name.replace('.', '_')}_")
        sub = root / "sub"
        write(sub / "main.md", "Hello world.\n")
        work = root / "work"
        work.mkdir()
        victim = root / "victim.txt"
        victim.write_text("VICTIM\n", encoding="utf-8")
        (work / name).symlink_to(victim)
        proc = run_cli("convert_corpus.py", "--submission", sub, "--work", work)
        check(f"F20 convert_corpus refuses a symlinked {name}",
              proc.returncode == 2 and victim.read_text(encoding="utf-8") == "VICTIM\n",
              f"rc={proc.returncode} victim={victim.read_text(encoding='utf-8')[:30]!r}")

    root = scratch("fb1221i2_f21_")
    sub = root / "sub"
    write(sub / "main.md", "Hello world.\n")
    outside = root / "outside"
    outside.mkdir()
    worklink = root / "worklink"
    worklink.symlink_to(outside)
    proc = run_cli("convert_corpus.py", "--submission", sub, "--work", worklink)
    escaped = [n for n in ("corpus", "evidence", "inventory.md", "inventory.json")
               if (outside / n).exists()]
    check("F21 convert_corpus refuses a symlinked --work directory",
          proc.returncode == 2 and not escaped, f"rc={proc.returncode} escaped={escaped}")

    # F22 malformed inventory shapes fall back cleanly.
    for payload in ('["not-a-dict"]', '{"path": "x"}'):
        root = scratch("fb1221i2_f22_")
        work = root / "work"
        write(work / "corpus" / "main.txt",
              "Text cites [1].\n\nReferences\n\n1. A title.\n")
        write(work / "inventory.json", payload)
        out = root / "out"
        proc = run_cli("extract_citations.py", "--work", work, "--out", out)
        check(f"F22 malformed inventory {payload!r} falls back without a traceback",
              proc.returncode == 0 and "Traceback" not in (proc.stdout + proc.stderr)
              and (out / "artifacts" / "M2_citations.md").is_file(),
              f"rc={proc.returncode} err={(proc.stdout + proc.stderr)[-200:]}")

    symlink_cases = (
        ("F23", "extract_numbers.py", "TOKEN999 signal p=0.05", "TOKEN999"),
        ("F24", "extract_citations.py",
         "Text cites [1].\n\nReferences\n\n1. Outside reference title.\n", "Outside reference"),
        ("F25", "extract_acronyms.py", "OUTSIDEFILE DNA TOKEN999\n", "TOKEN999"),
        ("F26", "extract_occurrences.py", "hello OUTSIDE_TOKEN\n", "OUTSIDE_TOKEN"),
    )
    for fid, script, text, token in symlink_cases:
        root = scratch(f"fb1221i2_{fid}_")
        work = root / "work"
        work.mkdir()
        outside = root / "outside"
        write(outside / "outside.txt", text)
        (work / "corpus").symlink_to(outside)
        out = root / "out"
        args = ["--work", str(work), "--out", str(out)]
        if fid == "F26":
            args += ["--term", "hello"]
        proc = run_cli(script, *args)
        leaked = []
        if out.exists():
            for p in out.rglob("*"):
                if p.is_file() and token in p.read_text(encoding="utf-8", errors="replace"):
                    leaked.append(str(p))
        check(f"{fid} a symlinked work/corpus directory is refused",
              proc.returncode == 2 and not leaked,
              f"rc={proc.returncode} leaked={leaked}")


# ------------------------------------------------------------------ F28-F32
def _make_docx(path):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc = (f'<?xml version="1.0"?><w:document xmlns:w="{w}"><w:body>'
           '<w:p><w:r><w:t>Hello world sample text.</w:t></w:r></w:p>'
           '</w:body></w:document>')
    styles = (f'<?xml version="1.0"?><w:styles xmlns:w="{w}">'
              '<w:style w:type="paragraph" w:styleId="Normal">'
              '<w:name w:val="Normal"/></w:style></w:styles>')
    ct = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/'
          '2006/content-types"><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.'
          'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    path = Path(path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
    return path


def t_f28_f32():
    print("\n== F28-F32: formatter path/protection, reader budget, lookup, redlines ==")
    # F28 repair-layout cannot overwrite its own --policy via --out or --json.
    root = scratch("fb1221i2_f28_")
    docx = _make_docx(root / "clean.docx")
    policy = write(root / "policy.json", "{}\n")
    proc = run_cli(WS / "paper_docx_format.py", "repair-layout", docx,
                   "--out", policy, "--policy", policy)
    check("F28 repair-layout refuses --out equal to --policy",
          proc.returncode == 2 and policy.read_text(encoding="utf-8") == "{}\n",
          f"rc={proc.returncode} bytes={policy.read_bytes()[:12]!r}")
    policy2 = write(root / "policy2.json", '{"image_dpi": {"min_dpi": 300}}\n')
    proc = run_cli(WS / "paper_docx_format.py", "repair-layout", docx,
                   "--out", root / "out.docx", "--policy", policy2,
                   "--json", policy2)
    check("F28 repair-layout refuses --json equal to --policy",
          proc.returncode == 2 and policy2.read_text(encoding="utf-8").startswith("{"),
          f"rc={proc.returncode} bytes={policy2.read_bytes()[:12]!r}")

    # F29 policy reader enforces the byte budget before reading.
    sparse = root / "big-policy.json"
    with open(sparse, "wb") as fh:
        fh.truncate(64 * 1024 * 1024 + 1)
    raised = False
    try:
        fmt._read_regular_text(sparse)
    except OSError:
        raised = True
    check("F29 formatter policy reader rejects an over-budget file", raised)

    # F30 legacy class constructor SystemExit maps to documented exit 5.
    fake = root / "fakeredlines"
    write(fake / "redlines.py",
          "import sys\nclass DocxRedlines:\n"
          "    def __init__(self, *a):\n        raise SystemExit(9)\n")
    write(root / "base.docx", "base")
    write(root / "rev.docx", "revised")
    env = dict(os.environ, PYTHONPATH=str(fake))
    proc = subprocess.run([sys.executable, str(WS / "paper_redlines_adapter.py"),
                           "base.docx", "rev.docx", "out.docx"],
                          cwd=str(root), env=env, capture_output=True, text=True,
                          timeout=30)
    check("F30 adapter constructor SystemExit maps to documented exit 5 with a diagnostic",
          proc.returncode == 5 and "SystemExit" in proc.stderr,
          f"rc={proc.returncode} err={proc.stderr[-200:]!r}")

    # F31 non-object provider JSON does not crash lookup_preprint.
    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return self.body

    with mock.patch("urllib.request.urlopen", return_value=Resp(b"[]")):
        try:
            res = fmt.lookup_preprint("x", timeout=1)
            ok = isinstance(res, dict) and res.get("hits") == [] and bool(res.get("errors"))
            err = str(res)[:160]
        except Exception as exc:                                  # noqa: BLE001
            ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F31 lookup_preprint handles a JSON list provider body", ok, err)

    # F32 directory-input commands cannot write --json over a package file.
    pkg = root / "pkg"
    pkg.mkdir()
    readme = write(pkg / "README.md", "KEEP\n")
    report = fmt.validate_paths([pkg], json_out=readme)
    check("F32 validate_paths refuses --json inside a directory input",
          bool(report.get("json_error")) and readme.read_text(encoding="utf-8") == "KEEP\n",
          f"json_error={report.get('json_error')!r}")

    write(pkg / "fig.png", "not-a-real-image")
    args = SimpleNamespace(terms=None, from_docx=None, paths=[str(pkg)],
                           json=str(readme), strict=False)
    with mock.patch.object(fmt, "figure_label_rows", return_value=[]):
        rc = fmt.cmd_scan_figures(args)
    check("F32 scan-figures refuses --json inside a directory input",
          rc == 2 and readme.read_text(encoding="utf-8") == "KEEP\n", f"rc={rc}")

    args = SimpleNamespace(policy=None, paths=[str(pkg)], pdf=None,
                           json=str(readme), strict=False)
    with mock.patch.object(fmt, "scan_paths",
                           return_value={"files": [str(pkg / "a.docx")], "rows": [],
                                         "by_rule": {}}):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = fmt.cmd_scan(args)
    check("F32 scan refuses --json inside a directory input",
          rc == 2 and readme.read_text(encoding="utf-8") == "KEEP\n", f"rc={rc}")


# ------------------------------------------------------------------ F33-F41, F45
def t_f33_f41_f45():
    print("\n== F33-F41/F45: malformed state/report shapes degrade without crashing ==")
    # F33 revision_repair_record
    class RCtx:
        def __init__(self, verify_rec):
            self.verify_rec = verify_rec
            self.state = {"runs": {}}

        def run(self, rid):
            if rid == pp.rid_revision_audit(1, 0):
                return {"id": rid, "status": "done",
                        "revision_audit": {"status": "done", "rows": 0}}
            if rid == pp.rid_revision_repair(1, 0):
                return {"id": rid, "status": "done"}
            if rid == pp.rid_repair_verify(1, 0):
                return self.verify_rec
            return None

    rd = {"round": 1, "stored": {},
          "pin": {"produced_by_run": "r1_a1_revise"}}
    bad33 = []
    for verify_rec in ({"repair_verify": 5},
                       {"repair_verify": {"warnings": 5}},
                       {"repair_verify": {"warnings": "oops"}}):
        try:
            out = pp.revision_repair_record(RCtx(verify_rec), rd)
            if not isinstance(out, dict) or "o o p" in str(out):
                bad33.append((verify_rec, out))
        except Exception as exc:                                  # noqa: BLE001
            bad33.append((verify_rec, f"{type(exc).__name__}: {exc}"))
    check("F33 revision_repair_record tolerates malformed repair_verify state",
          not bad33, str(bad33))

    # F34 stopped_early scalar (runtime journal reader + guarded sibling sites)
    class SCtx:
        state = {"stopped_early": 5}

        def rounds_count(self):
            return 2

        def round_get(self, r):
            return {"status": "done"}

    try:
        ok34 = pp.journal_finalization_round(SCtx()) == 2
    except Exception as exc:                                      # noqa: BLE001
        ok34 = f"{type(exc).__name__}: {exc}"
    check("F34 journal_finalization_round tolerates a scalar stopped_early",
          ok34 is True, str(ok34))
    p12src = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text(
        encoding="utf-8")
    p08src = (WS / "paper_pipeline_parts" / "p08_selection_driver.py").read_text(
        encoding="utf-8")
    p25src = (WS / "paper_pipeline_parts" / "p25_write_quality.py").read_text(
        encoding="utf-8")
    check("F34 every stopped_early reader guards the dict shape",
          p12src.count('state_dict(ctx.state.get("stopped_early"))') >= 2
          and "isinstance(_stop_raw, dict)" in p08src
          and "isinstance(_stop_raw, dict)" in p25src)

    # F35 defect_triage command/record
    try:
        got = pp.resolve_defect_triage_cmd(SimpleNamespace(), None, False, recorded=5)
        rec = pp.defect_triage_record(["x"], "recorded", previous=5)
        ok35 = isinstance(got, tuple) and isinstance(rec, dict)
        err35 = str((got, rec))[:120]
    except Exception as exc:                                      # noqa: B001
        ok35, err35 = False, f"{type(exc).__name__}: {exc}"
    check("F35 defect-triage resolution/record tolerate scalar records", ok35, err35)

    # F36 scalar non_shippable_strip / held_internal_readme_notes guards
    class ChampCtx:
        def run(self, rid):
            return {"non_shippable_strip": 5, "held_internal_readme_notes": 5}

    hygiene = {"removed_bytecode_cache": [], "removed_word_owner_files": [],
               "removed_platform_junk": [], "held_internal_readme_notes": []}
    try:
        pp.publish_hygiene_from_champion(ChampCtx(), {"run": "r1"}, hygiene)
        ok36a = hygiene["held_internal_readme_notes"] == []
        err36a = str(hygiene)
    except Exception as exc:                                      # noqa: BLE001
        ok36a, err36a = False, f"{type(exc).__name__}: {exc}"
    check("F36 final-clean hygiene tolerates scalar strip/held-note fields",
          ok36a, err36a)
    rec36 = {"id": "r1", "held_internal_readme_notes": ["previous"]}
    warns36 = []
    try:
        with mock.patch.object(pp, "hold_internal_readme_notes",
                               side_effect=RuntimeError("boom")):
            pp.format_fix_hold_internal_readme_notes(
                rec36, scratch("fb36_pkg_"), scratch("fb36_reports_"), warns36)
        ok36b = rec36["held_internal_readme_notes"] == ["previous"] and bool(warns36)
        err36b = str(rec36)
    except Exception as exc:                                      # noqa: BLE001
        ok36b, err36b = False, f"{type(exc).__name__}: {exc}"
    check("F36 a failed held-note pass preserves the recorded history", ok36b, err36b)
    rec36b = {"id": "r1", "held_internal_readme_notes": 5}
    with mock.patch.object(pp, "hold_internal_readme_notes",
                           side_effect=RuntimeError("boom")):
        pp.format_fix_hold_internal_readme_notes(
            rec36b, scratch("fb36_pkg2_"), scratch("fb36_reports2_"), [])
    check("F36 a malformed scalar held-note field is not reset to []",
          rec36b["held_internal_readme_notes"] == 5, str(rec36b))

    # F37 scalar round stats in the decide re-derivation expression
    check("F37 the round stats reader guards non-dict stats",
          'state_dict(rrec.get("stats"))' in p12src)

    # F38 scalar summary loops in the stage postchecks
    p07src = (WS / "paper_pipeline_parts" / "p07_stage_quality_journal.py").read_text(
        encoding="utf-8")
    check("F38 all three summary loops guard a non-dict summary",
          p07src.count("isinstance(_summary_raw, dict)") >= 3)

    # F39 scalar agent in an existing judge-conflict report
    p20src = (WS / "paper_pipeline_parts" / "p20_judge_conflicts.py").read_text(
        encoding="utf-8")
    check("F39 judge-conflict cache reuse guards a non-dict agent report",
          "isinstance(_existing_agent, dict)" in p20src)

    # F40 recovery _started_at on malformed run.json
    run_json = write(scratch("fb1221i2_f40_") / "run.json", "[]")
    fake_recovery = SimpleNamespace(journal=SimpleNamespace(run_path=run_json))
    try:
        started = pp.PaperRecovery._started_at(fake_recovery)
        ok40 = started == ""
        err40 = repr(started)
    except Exception as exc:                                      # noqa: BLE001
        ok40, err40 = False, f"{type(exc).__name__}: {exc}"
    check("F40 recovery _started_at tolerates a non-object run.json", ok40, err40)

    # F41 tracking readers skip malformed non-dict version rows
    manifest = {"generated": "x", "tool": "t", "pipeline_root": ".",
                "versions": ["not-a-dict",
                             {"round": 1, "version": "a1", "comparisons": [],
                              "skipped": []}],
                "notes": []}
    try:
        text = pp.tracking_readme(manifest)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            pp.tracking_summary(manifest, rounds=[1])
        ok41 = isinstance(text, str) and "[track]" in buf.getvalue()
        err41 = buf.getvalue()[-120:]
    except Exception as exc:                                      # noqa: BLE001
        ok41, err41 = False, f"{type(exc).__name__}: {exc}"
    check("F41 tracking readers tolerate non-dict version rows", ok41, err41)

    # F45 scalar revision_audit in revision_chain_pending
    for value in (5, "oops"):
        rec = {"kind": "revise", "status": "done", "revision_audit": value}
        try:
            ok45 = pp.revision_chain_pending(rec) is True
        except Exception as exc:                                  # noqa: BLE001
            ok45 = False
        check(f"F45 revision_chain_pending tolerates scalar revision_audit ({value!r})",
              ok45)


# ------------------------------------------------------------------ F43, F44
def _run_client(sandbox, timeout=3.0, limit=5):
    root = sandbox.parent
    client = root / "client.py"
    if not client.exists():
        write(client, pp.SELFCHECK_CLIENT_SOURCE)
    try:
        return subprocess.run(
            [sys.executable, str(client), "--sandbox", str(sandbox),
             "--stage", "guided_review", "--run-id", "r1", "--round", "1",
             "--timeout", str(timeout)],
            capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return None


def t_f43_f44():
    print("\n== F43/F44: self-check client mailbox and result read safety ==")
    root = scratch("fb1221i2_f43a_")
    sb = root / "sb"
    (sb / "selfcheck").mkdir(parents=True)
    outside = root / "outside"
    outside.mkdir()
    (sb / "selfcheck" / ".mailbox").symlink_to(outside)
    proc = _run_client(sb, timeout=0.2, limit=5)
    check("F43 client refuses a symlinked mailbox directory",
          proc is not None and proc.returncode == 2
          and not (outside / "request.json").exists()
          and "error" in (proc.stdout + proc.stderr).lower(),
          "hung" if proc is None else
          f"rc={proc.returncode} outside={list(outside.iterdir())}")

    root = scratch("fb1221i2_f43b_")
    sb = root / "sb"
    box = sb / "selfcheck" / ".mailbox"
    box.mkdir(parents=True)
    victim = root / "victim.txt"
    victim.write_text("VICTIM\n", encoding="utf-8")
    request = box / "request.json"
    request.symlink_to(victim)
    proc = _run_client(sb, timeout=0.2, limit=5)
    check("F43 client refuses a symlinked request.json",
          proc is not None and proc.returncode == 2 and request.is_symlink()
          and victim.read_text(encoding="utf-8") == "VICTIM\n",
          "hung" if proc is None else
          f"rc={proc.returncode} islink={request.is_symlink()} "
          f"victim={victim.read_text(encoding='utf-8')[:20]!r}")

    root = scratch("fb1221i2_f44_")
    sb = root / "sb"
    box = sb / "selfcheck" / ".mailbox"
    box.mkdir(parents=True)
    outside = root / "outside"
    outside.mkdir()
    fifo = outside / "trap.fifo"
    if hasattr(os, "mkfifo"):
        os.mkfifo(fifo)
        (box / "result.json").symlink_to(fifo)
        proc = _run_client(sb, timeout=0.2, limit=5)
        check("F44 client timeout covers a symlinked/FIFO result.json",
              proc is not None and proc.returncode == 2,
              "blocked past timeout" if proc is None
              else f"rc={proc.returncode} err={(proc.stdout + proc.stderr)[-120:]}")
    else:
        print("[skip] F44 mkfifo unavailable")


def main() -> int:
    tests = (t_f02_f04_f07, t_f05_f08, t_f06_f10_f12, t_f14, t_f15_f19,
             t_f20_f26, t_f28_f32, t_f33_f41_f45, t_f43_f44)
    try:
        for fn in tests:
            try:
                fn()
            except Exception as exc:                              # noqa: BLE001
                check(f"{fn.__name__} raised", False,
                      f"{type(exc).__name__}: {exc}")
    finally:
        cleanup()
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED")
        for f in FAILS:
            print("  -", f)
        return 1
    print("\nALL 2026-12-21 ITERATION-02 VERIFIED-FINDINGS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
