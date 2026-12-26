#!/usr/bin/env python3
"""Regression checks for the 2026-12-02 23:44:33 fix-bugs wave 1.

Each check pins one verified candidate from
`debug_runs/20261202-234433/02_verify_findings/verified_findings/`.  Every
candidate was re-validated against this tree before its patch; the checks below
are the minimal runtime proof that the defect is gone (or, for the coverage
candidates, that the previously unexecuted branch now runs).

Run:  python3 .paper_test/test_fix_bugs_20261202_234433_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []
TMPDIRS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb234433_pipeline", WS / "paper_refine_pipeline.py")
fmt = _load("fb234433_docx", WS / "paper_docx_format.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


class Ctx:
    def __init__(self, root=None, pristine=None, cfg=None, state=None):
        self.root = Path(root or scratch("fb234433_ctx_"))
        self.pristine = Path(pristine or self.root / "non-revised")
        self.cfg = dict(cfg or {})
        self.state = dict(state or {})
        self.saved = 0
        self.reports_dir = self.root / "reports"
        self.runs_dir = self.root / "runs"

    def sandbox_of(self, rec):
        return self.runs_dir / str((rec or {}).get("id") or "")

    def save_state(self):
        self.saved += 1


# ---------------------------------------------------------------------------
# F01-F06 -- raw-data migration, setup atomicity and read-only copies
# ---------------------------------------------------------------------------
def test_raw_data_fixes() -> None:
    print("\n== F01-F06: raw-data migration and read-only copy ==")
    base = scratch("fb234433_f01_")
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.txt").write_text("d\n", encoding="utf-8")
    (pr / "main.md").write_text("raw_data/f.txt\n", encoding="utf-8")
    # F10 (2026-12-03) supersedes the existing-root migration: the rename is
    # setup-only, and a root that still carries non-revised/raw_data/ is a hard
    # error. The setup-only primitive itself must keep working for `setup`.
    probs = pp.legacy_input_area_problems(base)
    check("F01 a root with non-revised/raw_data/ is a hard legacy-area error",
          any("non-revised/raw_data/" in p for p in probs), str(probs))
    info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr.resolve())))
    check("F01 the setup-only migration still renames and repoints",
          info.get("migrated") is True
          and (pr / "raw-data" / "f.txt").is_file()
          and "raw-data/f.txt" in (pr / "main.md").read_text(encoding="utf-8"),
          str(info))

    # F02: a both-spellings source is refused BEFORE the root is created.
    base = scratch("fb234433_f02_")
    src = base / "src"
    (src / "raw_data").mkdir(parents=True)
    (src / "raw-data").mkdir()
    (src / "main.md").write_text("x\n", encoding="utf-8")
    root = base / "root"
    r = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                        "--source", str(src), "--root", str(root), "--rounds", "1",
                        "--rewrites", "0", "--revises", "1", "--judges", "1"],
                       capture_output=True, text=True)
    check("F02 a refused both-spellings source leaves no partial root",
          r.returncode == 2 and not root.exists(), f"rc={r.returncode} exists={root.exists()}")

    # F03: bare dotfiles are text and `VAR=raw_data/...` is a local assignment.
    base = scratch("fb234433_f03_")
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.png").write_bytes(b"x")
    (pr / ".gitignore").write_text("raw_data/f.png\n", encoding="utf-8")
    (pr / ".env").write_text("DATA=raw_data/f.png\n", encoding="utf-8")
    info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr)))
    check("F03 .gitignore and .env are repointed, not reported as binary",
          "raw-data/f.png" in (pr / ".gitignore").read_text(encoding="utf-8")
          and "raw-data/f.png" in (pr / ".env").read_text(encoding="utf-8")
          and not info.get("binary_refs"), str(info))

    # F04: a hyphen-prefixed directory merely ending in raw_data is left alone.
    h, hits = pp._repoint_raw_data_text("my-raw_data/f.txt")
    h2, hits2 = pp._repoint_raw_data_text("../raw_data/f.txt")
    check("F04 a hyphen-prefixed path is not rewritten but ../raw_data is",
          h == "my-raw_data/f.txt" and hits == 0
          and h2 == "../raw-data/f.txt" and hits2 == 1, f"{h!r} {h2!r}")

    # F05: an unreadable binary is a named coverage gap. A root-owned gate can
    # still read a mode-0 file, so the fixture is meaningless as root: skip it
    # instead of reporting a false failure (F136).
    if os.geteuid() == 0:
        print("[skip] F05 permission fixture (the gate runs as root, which reads mode 0)")
    else:
        base = scratch("fb234433_f05_")
        pr = base / "non-revised"
        (pr / "raw_data").mkdir(parents=True)
        (pr / "raw_data" / "f.png").write_bytes(b"x")
        secret = pr / "notes.bin"
        secret.write_bytes(b"raw_data/f.png")
        os.chmod(secret, 0)
        info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr)))
        os.chmod(secret, 0o600)
        check("F05 an unreadable binary is reported in unreadable",
              "notes.bin" in (info.get("unreadable") or []), str(info))

    # F06: a failed copy2 restores the widened destination mode.
    d = scratch("fb234433_f06_")
    dst = d / "a.txt"
    dst.write_text("x", encoding="utf-8")
    os.chmod(dst, 0o444)
    try:
        pp._copy2_over_readonly(d / "missing.txt", dst)
    except OSError:
        pass
    mode = stat.S_IMODE(dst.stat().st_mode)
    check("F06 a failed copy restores the read-only destination mode",
          mode == 0o444, oct(mode))


# ---------------------------------------------------------------------------
# F08/F09/F11/F12/F13/F14/F16/F17 -- local defects
# ---------------------------------------------------------------------------
def test_local_bugs() -> None:
    print("\n== F08/F09/F11/F12/F13/F14/F16/F17 ==")
    # F08: a non-list concerns member is a schema error, never a TypeError.
    sb = scratch("fb234433_f08_")
    (sb / "concerns").mkdir()
    (sb / "concerns" / "JF_concerns.json").write_text(json.dumps({"concerns": 5}))
    errs, warns = [], []
    data = pp.journal_ledger_problems(None, sb, errs, warns)
    check("F08 a non-list concerns member returns {} and a schema error",
          data == {} and errs and "no 'concerns' rows" in errs[0], pprint(data, errs))

    # F09: a blanket N/A closure is boilerplate; a named row class is exempt.
    na_rows = [{"disposition": "N/A for this row"} for _ in range(46)]
    ref_rows = [{"disposition": f"OK — reference entry {i} is unchanged"} for i in range(46)]
    check("F09 blanket N/A is reported, a named reference row class is exempt",
          bool(pp.disposition_artifact_problems(na_rows))
          and pp.disposition_artifact_problems(ref_rows) == [],
          str(pp.disposition_artifact_problems(na_rows))[:160])

    # F11: an unreadable --root is a clean refusal, not a traceback. The fix
    # must cover every command that loads the root (status/run/decide), not only
    # setup (R03), and the loader itself must refuse cleanly for a direct caller.
    base = scratch("fb234433_f11_")
    src = base / "src"
    root = base / "root"
    src.mkdir()
    (src / "main.md").write_text("x\n", encoding="utf-8")
    root.mkdir()
    os.chmod(root, 0)
    try:
        r = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
                            "--source", str(src), "--root", str(root), "--rounds", "1",
                            "--rewrites", "0", "--revises", "1", "--judges", "1"],
                           capture_output=True, text=True)
        check("F11 an unreadable root is refused without a PermissionError traceback",
              r.returncode == 2 and "Traceback (most recent call last)" not in (r.stdout + r.stderr)
              and "cannot be read" in (r.stdout + r.stderr), f"rc={r.returncode}")
        # R03: the same stable refusal for the read-only and mutating commands.
        for _cmd in ("status", "run", "decide"):
            r = subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), _cmd,
                                "--root", str(root)], capture_output=True, text=True)
            check(f"F11 {_cmd} refuses an unreadable root without a traceback",
                  r.returncode == 2
                  and "Traceback (most recent call last)" not in (r.stdout + r.stderr)
                  and "cannot be read" in (r.stdout + r.stderr),
                  f"rc={r.returncode} {(r.stdout + r.stderr).strip()[-160:]}")
        # R03: Ctx.load is the shared entry every command uses; a direct caller
        # must get the same named refusal instead of a PermissionError.
        _ctx = pp.Ctx(root)
        try:
            _ctx.load(read_only=True)
            _direct = "no refusal"
        except SystemExit as exc:
            _direct = exc.code
        except Exception as exc:                                   # noqa: BLE001
            _direct = f"{type(exc).__name__}: {exc}"
        check("F11 Ctx.load refuses an unreadable root cleanly", _direct == 2, str(_direct))
    finally:
        os.chmod(root, 0o700)

    # F12: only the TOP-LEVEL journal_submission tree is excluded.
    root = scratch("fb234433_f12_")
    (root / "supp" / "journal_submission").mkdir(parents=True)
    (root / "supp" / "journal_submission" / "submit-x.pdf").write_text("x")
    (root / "journal_submission").mkdir()
    (root / "journal_submission" / "submit-old.pdf").write_text("x")
    (root / "submit-main.docx").write_text("x")
    got = pp.prefix_submission_set(root)
    check("F12 a nested supp/journal_submission submit file ships",
          "supp/journal_submission/submit-x.pdf" in got["files"]
          and not any("journal_submission/submit-old" in f for f in got["files"]),
          str(got["files"]))

    # F13/F14: the skill predicates agree and stay top-level-only.
    en = _load("fb234433_en", WS / "paper-skills/paper-review/scripts/evidence_names.py")
    cc = _load("fb234433_cc", WS / "paper-skills/paper-review/scripts/convert_corpus.py")
    never = re.compile(r"(?!x)x")
    check("F13 an absolute nested raw-data path is content",
          en.is_evidence("/abs/pkg/supp/raw-data/x.tsv", never, never) is False
          and en.is_evidence("/abs/pkg/raw-data/x.tsv", never, never) is True
          and en.is_evidence("base/raw-data/x.tsv", never, never) is True)
    # R01: nesting BELOW a content directory at ANY depth is content, and a
    # `base/` below a content directory is not the documented package-boundary
    # SUBMISSION_DIR. Only the direct `<pkg>/<evidence>/file` and
    # `<pkg>/<submission-dir>/<evidence>/file` forms stay evidence.
    check("F13 an absolute path nested deeper under a content dir is content",
          en.is_evidence("/abs/pkg/supp/figures/raw-data/x.tsv", never, never) is False
          and en.is_evidence("/abs/pkg/supp/base/raw-data/x.tsv", never, never) is False
          and en.is_evidence("/abs/pkg/supp/figures/human-review-feedback/a.md",
                             never, never) is False
          and en.is_evidence("/abs/pkg/base/raw-data/x.tsv", never, never) is True)
    check("F14 nested feedback directories are content in both implementations",
          en.is_evidence("supp/human-review-feedback/a.md", never, never) is False
          and en.is_evidence("supp/llm-review-feedback/a.md", never, never) is False
          and cc.evidence_area_of("supp/human-review-feedback/a.md") == "")

    # F16: the migration snapshots atime BEFORE reading the file.
    base = scratch("fb234433_f16_")
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    target = pr / "main.md"
    target.write_text("raw_data/f.txt\n", encoding="utf-8")
    (pr / "raw_data" / "f.txt").write_text("d\n", encoding="utf-8")
    original_atime = 1_000_000_000_000_000_000
    os.utime(target, ns=(original_atime, original_atime))
    real_read = Path.read_bytes

    def strict_read(self):
        # Simulate a strictatime mount: the read itself advances atime.
        os.utime(self, ns=(original_atime + 5_000_000_000, original_atime))
        return real_read(self)

    Path.read_bytes = strict_read
    try:
        pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr)))
    finally:
        Path.read_bytes = real_read
    got_atime = target.stat().st_atime_ns
    check("F16 the author's atime survives a strictatime read",
          got_atime == original_atime, str(got_atime))

    # F17: the generation-counter prose/branch is gone.
    readme = (WS / "README.md").read_text(encoding="utf-8")
    decide = (WS / "paper_pipeline_parts/p12_conflicts_decide.py").read_text(encoding="utf-8")
    check("F17 the generation counter is documented and wired into publication",
          "generation counter" in readme
          and "_increment_final_clean_counters(tmp)" in decide
          and "_renamed_n" in decide)


# ---------------------------------------------------------------------------
# F39/F54/F55 -- rollback, test runtime, stale comment
# ---------------------------------------------------------------------------
def test_chain_and_runtime() -> None:
    print("\n== F39/F54/F55 ==")
    sb = scratch("fb234433_f39_")
    pre = sb / "revised_prerepair"
    cur = sb / "revised"
    pre.mkdir()
    cur.mkdir()
    (pre / "main.md").write_text("audited\n", encoding="utf-8")
    (cur / "main.md").write_text("unplanned edit\n", encoding="utf-8")
    rec = {"id": "r1_revision_repair", "kind": "revision_repair",
           "revision_prerepair_digest": pp.manifest_digest(
               pp.hash_manifest(pre, follow_dir_links=True))}
    old_ledger = pp._revision_repair_ledger
    old_viol = pp._revised_repair_violations
    pp._revision_repair_ledger = lambda *a, **k: ("", {"confirmed": 1}, {"RP-1"})
    pp._revised_repair_violations = lambda *a, **k: {"revised/main.md": "unplanned"}
    try:
        result = pp.revision_repair_result(rec, sb, [{"id": "RP-1"}], {"rc": 0, "dur": 0.1})
    finally:
        pp._revision_repair_ledger = old_ledger
        pp._revised_repair_violations = old_viol
    check("F39 an unplanned repair is rolled back to the audited snapshot",
          result.get("rolled_back") is True
          and (cur / "main.md").read_text(encoding="utf-8") == "audited\n",
          str(result))

    # R02: the production materializer must freeze its baseline through the
    # guarded snapshot helper. A raw copytree follows a planted
    # `revised -> outside` root, and the now-live restore would then publish the
    # outside bytes. Exercise materialize_revision_repair itself, not a
    # hand-built snapshot.
    base = scratch("fb234433_r02_")
    outside = base / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside secret\n", encoding="utf-8")
    repair_sb = base / "runs" / "r1_a2r_repair"
    repair_sb.mkdir(parents=True)
    os.symlink(outside, repair_sb / pp.REVISED_DIR)

    class _RepairCtx:
        runs_dir = base / "runs"

        def register(self, *args, **kwargs):
            pass

        def save_state(self):
            pass

        def run(self, rid):
            return None

    old_chain = pp._chain_sandbox
    old_parent = pp._chain_parent_rec
    pp._chain_sandbox = lambda *a, **k: repair_sb
    pp._chain_parent_rec = lambda *a, **k: None
    try:
        try:
            pp.materialize_revision_repair(_RepairCtx(), 1, 1)
            _refused = "no refusal"
        except Exception as exc:                                   # noqa: BLE001
            _refused = f"{type(exc).__name__}: {exc}"
    finally:
        pp._chain_sandbox = old_chain
        pp._chain_parent_rec = old_parent
    check("R02 the production repair snapshot refuses a symlinked revised/",
          "symlink" in _refused
          and not (repair_sb / "revised_prerepair" / "secret.txt").exists(),
          _refused)

    tolerate = (WS / ".paper_test/test_tolerate_fail.py").read_text(encoding="utf-8")
    check("F54 the no-usable-trial suite disables the retry backoff",
          '"--retry-backoff", "0"' in tolerate)
    p18 = (WS / "paper_pipeline_parts/p18_helpers.py").read_text(encoding="utf-8")
    check("F55 the Popen helper comment names p23, not p06",
          "_render_popen_kwargs in p23" in p18 and "_render_popen_kwargs in p06" not in p18)


# ---------------------------------------------------------------------------
# F56-F64 -- the previously untested failure/cleanup branches
# ---------------------------------------------------------------------------
def test_coverage_branches() -> None:
    print("\n== F56-F64: failure/cleanup branches ==")
    # F56: repair-layout refuses the documented bad inputs and reaches the
    # verification re-scan on success (a stubbed repair).
    base = scratch("fb234433_f56_")
    src = base / "in.docx"
    src.write_bytes(b"PK\x03\x04")
    out = base / "out.docx"
    args = SimpleNamespace(policy=None, file=str(src), out=str(src), json=None)
    check("F56 repair-layout refuses --out == --file", fmt.cmd_repair_layout(args) == 2)
    args.file = str(base / "missing.docx")
    args.out = str(base / "out.docx")
    check("F56 repair-layout refuses a missing input", fmt.cmd_repair_layout(args) == 2)
    old_repair = fmt.repair_layout_package
    old_input = fmt._input_file_problem
    fmt.repair_layout_package = lambda *a, **k: {"ok": True, "changes": [], "remaining": []}
    fmt._input_file_problem = lambda *a, **k: ""
    try:
        args.out = str(out)
        check("F56 repair-layout reports the verified output on success",
              fmt.cmd_repair_layout(args) == 0)
    finally:
        fmt.repair_layout_package = old_repair
        fmt._input_file_problem = old_input

    # F57: PNG text chunks are removed; JPEG metadata is an omission sentinel.
    def png_chunk(kind, data):
        return (len(data).to_bytes(4, "big") + kind + data
                + b"\x00\x00\x00\x00")

    png = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", b"\x00" * 13)
           + png_chunk(b"tEXt", b"Author\x00Alice")
           + png_chunk(b"IEND", b""))
    cleaned, notes = pp._judge_image_bytes(png, ".png")
    check("F57 a PNG tEXt chunk is stripped",
          cleaned is not None and b"Author" not in cleaned and notes == [])
    exif_png = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", b"\x00" * 13)
                + png_chunk(b"eXIf", b"II*\x00") + png_chunk(b"IDAT", b"pixels"))
    ex_clean = pp._judge_image_bytes(exif_png, ".png")[0]
    check("F57 a PNG eXIf chunk is stripped while the image is preserved",
          ex_clean is not None and b"eXIf" not in ex_clean and b"pixels" in ex_clean
          and ex_clean.startswith(b"\x89PNG"))
    jpeg = b"\xff\xd8" + b"\xff\xe1\x00\x06EXIF" + b"\xff\xda\x00\x02" + b"\xff\xd9"
    jpg_clean = pp._judge_image_bytes(jpeg, ".jpg")[0]
    check("F57 a JPEG APP1/EXIF segment is stripped while scan data is preserved",
          jpg_clean is not None and b"EXIF" not in jpg_clean
          and jpg_clean.startswith(b"\xff\xd8"))

    # F58: every alias spelling is parsed and contradictory aliases are refused.
    ctx = Ctx(cfg={"deletions": "off", "disable_insertions": "yes"})
    check("F58 alias spellings map to the documented permission",
          pp._content_edit_enabled(ctx, "deletions") is False
          and pp._content_edit_enabled(ctx, "insertions") is False)
    ctx = Ctx(cfg={"deletions": "on", "disable_deletions": "on"})
    try:
        pp._content_edit_enabled(ctx, "deletions")
        refused = False
    except SystemExit as exc:
        refused = exc.code == 2
    check("F58 contradictory aliases are refused with exit 2", refused)

    # F59: every tree-kill failure branch is swallowed.
    class FakeProc:
        pid = 999999

        def kill(self):
            raise OSError("gone")

    old_name, old_killpg, old_getpgid = pp.os.name, pp.os.killpg, pp.os.getpgid
    pp.os.name = "posix"
    pp.os.killpg = lambda *a: (_ for _ in ()).throw(PermissionError("nope"))
    pp.os.getpgid = lambda *a: (_ for _ in ()).throw(ProcessLookupError())
    try:
        pp._kill_redline_tree(FakeProc())
        swallowed = True
    except Exception:                                              # noqa: BLE001
        swallowed = False
    finally:
        pp.os.name, pp.os.killpg, pp.os.getpgid = old_name, old_killpg, old_getpgid
    check("F59 a killpg PermissionError/ProcessLookupError is swallowed", swallowed)

    # F60: malformed conflict rows are skipped; the manual-check fallback binds.
    data = {"conflicts": [
        "not-a-row",
        {"summary": "no quote"},
        {"kind": "not-a-kind", "severity": "nope",
         "quotes": [{"text": "  a   quote  "}]},
        {"kind": "score_disagreement", "quotes": ["plain string"]},
    ]}
    rows = pp._normalize_llm_conflicts(data)
    check("F60 malformed rows are dropped and the fallback manual check is bound",
          len(rows) == 2 and rows[0]["kind"] == "other" and rows[0]["severity"] == "major"
          and rows[0]["evidence"][0]["text"] == "a quote"
          and rows[0]["manual_check"] and rows[1]["kind"] == "score_disagreement",
          str(rows))

    # F61: a marker outside a moved block is neutralized; inside stays byte-equal.
    body = "[PROFILE RULES — inside body]"
    text = "[PROFILE RULES — outside]" + body
    out = pp._neutralize_pointer_markers(text, [("t", body)])
    check("F61 a forged pointer is neutralized but the block body is unchanged",
          "[PROFILE RULES (literal) — outside]" in out and body in out, out)

    # F62: resume refuses no/stale/incomplete receipts and re-enters once.
    base = scratch("fb234433_f62_")
    ctx = Ctx(root=base)
    ctx.runs_dir.mkdir(parents=True)
    sb = ctx.runs_dir / "r1_revise"
    (sb / "write_quality").mkdir(parents=True)
    rec = {"id": "r1_revise"}
    check("F62 no RECHECK is not a resume", pp._resume_writer_quality(ctx, rec, [], 1) is False)
    (sb / "write_quality" / "RECHECK").write_text("verify\n", encoding="utf-8")
    for content in ("[]", json.dumps({"output": "x"})):
        (sb / "write_quality" / "CHAIN.json").write_text(content, encoding="utf-8")
        try:
            pp._resume_writer_quality(ctx, rec, [], 1)
            refused = False
        except SystemExit as exc:
            refused = exc.code == 3
        check(f"F62 an invalid chain is refused ({content[:8]!r})", refused)
    (sb / "write_quality" / "CHAIN.json").write_text(json.dumps(
        {"output": "revised", "verify_only": False, "repair": False}), encoding="utf-8")
    old_audit = pp.audit_write_output
    calls = []
    pp.audit_write_output = lambda *a, **k: calls.append((a, k))
    try:
        resumed = pp._resume_writer_quality(ctx, rec, ["agent"], 5)
    finally:
        pp.audit_write_output = old_audit
    check("F62 a valid chain resumes the audit exactly once",
          resumed is True and len(calls) == 1, f"calls={len(calls)}")

    # F63: policy off / no usable trial leaves the run strict; a chosen trial is
    # promoted and the stale marker on a fresh failure is cleared.
    base = scratch("fb234433_f63_")
    ctx = Ctx(root=base, cfg={"tolerate_fail": "off"})
    ctx.runs_dir.mkdir(parents=True)
    check("F63 policy off never promotes",
          pp.use_best_failed_trial(ctx, {"id": "r1", "status": "failed"}) is False)
    ctx.cfg["tolerate_fail"] = "on"
    rec = {"id": "r1", "status": "failed", "tolerated_fail": {"trial": "old"}}
    old_best = pp.best_failed_trial
    pp.best_failed_trial = lambda *a, **k: None
    try:
        check("F63 no usable trial returns False and clears the stale marker",
              pp.use_best_failed_trial(ctx, rec) is False and "tolerated_fail" not in rec)
        chosen = ctx.runs_dir / "r1_try1_failed"
        chosen.mkdir(parents=True)
        (chosen / "out.txt").write_text("x", encoding="utf-8")
        pp.best_failed_trial = lambda *a, **k: {
            "sandbox": str(chosen), "record": {"id": "r1"}, "outputs": 1,
            "fail_messages": 0}
        rec2 = {"id": "r1", "status": "failed", "kind": "judge", "attempts_log": []}
        promoted = pp.use_best_failed_trial(ctx, rec2)
    finally:
        pp.best_failed_trial = old_best
    check("F63 a usable failed trial is promoted to the active sandbox",
          promoted is True and rec2["status"] == "done"
          and (ctx.runs_dir / "r1" / "out.txt").is_file()
          and rec2.get("tolerated_fail"), str(rec2))

    # F64: every unreadable/oversized dispatch degrades to "", never raises.
    base = scratch("fb234433_f64_")
    zero = base / "zero.docx"
    zero.write_bytes(b"")
    huge = base / "huge.pdf"
    huge.write_bytes(b"%PDF" + b"x" * 201_000_000)
    non_utf8 = base / "source.tex"
    non_utf8.write_bytes(b"\xffraw_data/\n")
    tiny_pdf = base / "tiny.pdf"
    tiny_pdf.write_bytes(b"%PDF-1.4\n")
    old_which = pp.shutil.which
    pp.shutil.which = lambda name: None
    try:
        check("F64 a zero-byte DOCX, oversized PDF and missing pdftotext degrade to ''",
              pp._pkg_text_of_doc(zero) == "" and pp._pkg_text_of_doc(huge) == ""
              and pp._pkg_text_of_doc(tiny_pdf) == "")
    finally:
        pp.shutil.which = old_which
    check("F64 a non-UTF-8 text source is read with replacement, never raises",
          "raw_data" in pp._pkg_text_of_doc(non_utf8))


def pprint(*args):
    return " | ".join(str(a)[:200] for a in args)


def main() -> int:
    for fn in (test_raw_data_fixes, test_local_bugs, test_chain_and_runtime,
               test_coverage_branches):
        try:
            fn()
        except Exception as exc:                                   # noqa: BLE001
            check(f"{fn.__name__} completed", False, f"{type(exc).__name__}: {exc}")
    for p in TMPDIRS:
        shutil.rmtree(p, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAIL ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("OK: all fix-bugs wave-1 checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
