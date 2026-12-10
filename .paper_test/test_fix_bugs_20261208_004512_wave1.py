#!/usr/bin/env python3
"""Regression checks for fix-bugs run 20261208-004512, wave 1.

One check per re-validated candidate. Hermetic: scratch roots under
tempfile.mkdtemp(); no network and no agent runs. Run directly or through
.paper_test/run_all.py.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import paper_refine_pipeline as pp          # noqa: E402

FAILS = []

# A minimal one-page PDF: pdfinfo reports `Pages: 1`, and the body carries the
# object structure every real PDF has. Used by the render containment checks.
_MIN_PDF = b"""%PDF-1.4
1 0 obj
<< /Type /Catalog /Pages 2 0 R >>
endobj
2 0 obj
<< /Type /Pages /Kids [3 0 R] /Count 1 >>
endobj
3 0 obj
<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>
endobj
xref
0 4
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
trailer
<< /Size 4 /Root 1 0 R >>
startxref
190
%%EOF
"""


def check(label, cond, detail=""):
    if cond:
        print(f"[ok ] {label}" + (f"  -- {detail}" if detail else ""))
    else:
        print(f"[FAIL] {label}" + (f"  -- {detail}" if detail else ""))
        FAILS.append(label)


def tmpdir(tag):
    return Path(tempfile.mkdtemp(prefix=f"fb1208w1_{tag}_"))


def run_cli(*argv, cwd=ROOT, timeout=180):
    return subprocess.run([sys.executable, str(ROOT / "paper_refine_pipeline.py"),
                           *map(str, argv)], cwd=str(cwd),
                          capture_output=True, text=True, timeout=timeout)


def make_root(tmp: Path) -> Path:
    src = tmp / "src"
    src.mkdir(parents=True)
    (src / "ms.md").write_text(
        "Abstract\n\nword word\n\nIntroduction\n\ntext text\n\nMethods\n\nx\n")
    root = tmp / "root"
    proc = run_cli("setup", "--source", src, "--root", root, "--rounds", "1",
                   "--judges", "1", "--rewrites", "1", "--revises", "0",
                   "--format-fix", "off", "--zotero", "off")
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-600:]
    return root


def _render_ctx(root: Path):
    class _Ctx:
        def __init__(self, base):
            self.root = base
            self.runs_dir = base / "runs"
            self.runs_dir.mkdir(parents=True, exist_ok=True)

        def sandbox_of(self, rec):
            return (self.root / "runs" / str(rec.get("id"))).resolve()

        def log(self, *a, **k):
            pass

        def save_state(self):
            pass

    return _Ctx(root)


def test_f03_f04_f15_attempt_record():
    rec = {"attempts_done": 1, "postcheck": ["x"], "attempts_log": []}
    entry = pp.record_attempt(types.SimpleNamespace(), rec, True)
    check("F03 a list postcheck no longer aborts record_attempt",
          entry.get("checked_at") is None and rec["attempts_log"][-1] is entry,
          str(entry.get("checked_at")))
    rec2 = {"attempts_done": 1, "postcheck": {}, "attempts_log": "oops"}
    entry2 = pp.record_attempt(types.SimpleNamespace(), rec2, False)
    check("F04 a scalar attempts_log is replaced by a list holding the entry",
          isinstance(rec2["attempts_log"], list)
          and rec2["attempts_log"][-1] is entry2, str(rec2["attempts_log"])[:120])
    check("F15 Infinity attempts_done degrades to attempt 1",
          pp.attempt_number({"attempts_done": float("inf")}) == 1
          and pp.next_attempt_number({"attempts_done": float("inf")}) == 1)
    check("F15 an ordinary attempts_done is unchanged",
          pp.attempt_number({"attempts_done": 4}) == 4
          and pp.next_attempt_number({"attempts_done": 4}) == 5)


def test_f05_move_failed_sandbox():
    for value, label in (("oops", "non-empty"), ("", "empty")):
        tmp = tmpdir("f05")
        try:
            ctx = _render_ctx(tmp)
            rec = {"id": "R1", "attempts_done": 1, "attempts_log": value}
            sb = ctx.runs_dir / "R1"
            sb.mkdir()
            dest = pp.move_failed_sandbox(ctx, rec)
            check(f"F05 a {label} scalar attempts_log is archived, not a crash",
                  dest.is_dir() and isinstance(rec["attempts_log"], list)
                  and any(isinstance(e, dict) and e.get("attempt") == 1
                          for e in rec["attempts_log"]),
                  str(rec["attempts_log"])[:160])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def test_f06_finish_repair_session():
    tmp = tmpdir("f06")
    try:
        ctx = _render_ctx(tmp)
        sb = tmp / "sb"
        sb.mkdir()
        rec = {"id": "R1", "attempts_done": 0, "status": "failed",
               "repairs": "oops"}
        flight = {"repair": "x", "problems": [], "guard": {},
                  "log": str(tmp / "log.txt")}
        record = pp.finish_repair_session(
            ctx, rec, flight, {"error": "boom", "rc": 1, "dur": 1.0})
        check("F06 a scalar repairs field is replaced by a list",
              isinstance(rec["repairs"], list) and record in rec["repairs"]
              and rec["artifact_repair"]["status"] == "failed",
              str(rec.get("repairs"))[:160])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_f07_caption_limit():
    try:
        pp.caption_limit_of(types.SimpleNamespace(
            cfg={"caption_limit": float("inf"),
                 "caption_limit_source": "operator"}))
        code = None
    except SystemExit as exc:
        code = exc.code
    check("F07 an Infinity caption_limit becomes the documented config error",
          code == 2, str(code))
    check("F07 an ordinary caption_limit still parses",
          pp.caption_limit_of(types.SimpleNamespace(
              cfg={"caption_limit": 12,
                   "caption_limit_source": "operator"})) == 12)


def test_f08_f09_f10_f12_f16_root_manifests():
    tmp = tmpdir("root")
    try:
        root = make_root(tmp)
        cfg_path = root / "pipeline_config.json"

        # F08: a stored redline round of Infinity is stale, not fatal.
        (root / "redlines").mkdir(exist_ok=True)
        (root / "redlines" / "manifest.json").write_text(
            '{"versions":[{"round":Infinity,"version":"a1","comparisons":[]}]}')
        proc = run_cli("redline", "--root", root, "--round", "1", "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F08 redline drops an Infinity stored round instead of aborting",
              "OverflowError" not in out and "Traceback" not in out,
              out[-300:])

        # F09: the read-only tracking summary ignores the malformed row.
        (root / "tracking").mkdir(exist_ok=True)
        (root / "tracking" / "manifest.json").write_text(json.dumps({
            "pipeline_root": str(root),
            "versions": [{"round": float("inf"), "version": "a1",
                          "comparisons": []}]}))
        proc = run_cli("track", "--root", root, "--round", "1", "--no-pdf",
                       "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F09 track --no-pdf ignores an Infinity tracking round",
              "OverflowError" not in out and "Traceback" not in out
              and "[track]" in out, out[-300:])

        # F10: the PDF summary also degrades instead of raising.
        (root / "pdfs").mkdir(exist_ok=True)
        (root / "pdfs" / "manifest.json").write_text(json.dumps({
            "pipeline_root": str(root),
            "sets": [{"round": float("inf"), "documents": []}]}))
        proc = run_cli("track", "--root", root, "--round", "1", "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F10 track ignores an Infinity stored PDF set round",
              "OverflowError" not in out and "Traceback" not in out
              and "[pdf]" in out, out[-300:])

        # F12: the scoped-mode snapshot may not crash on an Infinity round count.
        cfg = json.loads(cfg_path.read_text())
        cfg["rounds"] = float("inf")
        cfg_path.write_text(json.dumps(cfg, indent=2))
        proc = run_cli("set-revision-mode", "major", "--root", root, "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F12 set-revision-mode no longer overflows on an Infinity rounds value",
              "OverflowError" not in out and "Traceback" not in out, out[-300:])

        # F16: a scalar placeholder_files value is ONE pattern, never characters.
        cfg = json.loads(cfg_path.read_text())
        cfg["rounds"] = 1
        cfg["placeholder_files"] = "raw-data/*"
        cfg_path.write_text(json.dumps(cfg, indent=2))
        (root / "raw-data").mkdir(exist_ok=True)
        (root / "raw-data" / "a.txt").write_text("a\n")
        (root / "raw-data" / "b.txt").write_text("b\n")
        (root / "ms.md").write_text("text\n")
        proc = run_cli("set-placeholder-file", "--root", root, "--show",
                       "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F16 a scalar placeholder_files value stays one pattern",
              "declared pattern(s): raw-data/*" in out, out[-400:])
        check("F16 a scalar placeholder_files value does not ignore every file",
              "  - ms.md:" not in out, out[-400:])

        # F07 second site: set-venue reports the malformed caption limit.
        cfg = json.loads(cfg_path.read_text())
        cfg["caption_limit"] = float("inf")
        cfg["caption_limit_source"] = "operator"
        cfg_path.write_text(json.dumps(cfg, indent=2))
        proc = run_cli("set-venue", "generic", "--root", root, "--skip-hash")
        out = proc.stdout + proc.stderr
        check("F07 set-venue refuses an Infinity caption_limit without a traceback",
              proc.returncode == 2 and "not numeric" in out
              and "OverflowError" not in out, out[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_f11_stop_threshold():
    check("F11 an Infinity stop_after_no_progress means off",
          pp.config_stop_after_no_progress(
              {"stop_after_no_progress": float("inf")}) == 0)
    check("F11 an ordinary stop_after_no_progress is preserved",
          pp.config_stop_after_no_progress({"stop_after_no_progress": 2}) == 2)


def _make_render_stub(folder: Path) -> Path:
    stub = folder / "fakeword.py"
    stub.write_text("#!" + sys.executable + "\n"
                    "import sys\n"
                    "open(sys.argv[1].rsplit('.', 1)[0] + '.pdf', 'wb')"
                    ".write(" + repr(_MIN_PDF) + ")\n")
    stub.chmod(0o755)
    return stub


def test_f17_f18_f19_render_containment():
    tmp = tmpdir("render")
    try:
        stub = _make_render_stub(tmp)
        docx = tmp / "paper.docx"
        docx.write_bytes(b"PK\x03\x04fake")

        # Positive control: an ordinary output directory still succeeds.
        normal = tmp / "normal"
        res = pp.render_docx_visual(docx, normal, renderer=("word", str(stub)),
                                    page_images=False)
        check("F17/F18 a normal output directory still renders",
              res.get("ok") is True and (normal / "paper.pdf").is_file(), str(res))

        # F19: out_dir occupied by a regular file is a named failure.
        occupied = tmp / "occupied"
        occupied.write_text("x")
        res = pp.render_docx_visual(docx, occupied, renderer=("word", str(stub)),
                                    page_images=False)
        check("F19 a regular file at out_dir returns ok=False, not FileExistsError",
              res.get("ok") is False and "directory" in str(res.get("error")).lower(),
              str(res))

        # F17: out_dir is a link to a directory outside the requested path.
        outside = tmp / "outside"
        outside.mkdir()
        link = tmp / "linked-out"
        link.symlink_to(outside, target_is_directory=True)
        res = pp.render_docx_visual(docx, link, renderer=("word", str(stub)),
                                    page_images=False)
        check("F17 a symlinked out_dir is refused and nothing is written through it",
              res.get("ok") is False and "symlink" in str(res.get("error")).lower()
              and not (outside / "paper.pdf").exists(), str(res))

        # F18: a symlinked final PDF path is refused, not followed.
        out = tmp / "out18"
        out.mkdir()
        target = tmp / "target18"
        target.mkdir()
        (out / "paper.pdf").symlink_to(target, target_is_directory=True)
        res = pp.render_docx_visual(docx, out, renderer=("word", str(stub)),
                                    page_images=False)
        check("F18 a symlinked final PDF is refused and nothing is moved into it",
              res.get("ok") is False and "symlink" in str(res.get("error")).lower()
              and not (target / "paper.pdf").exists(), str(res))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_r01_seed_template_cache_containment():
    """R01: the REAL caller must validate the cache path before using it."""
    tmp = tmpdir("r01")
    try:
        tpl = tmp / "template.docx"
        tpl.write_bytes(b"PK\x03\x04template")
        digest = hashlib.sha256(tpl.read_bytes()).hexdigest()
        root = tmp / "root"
        root.mkdir()
        sb = tmp / "sb"
        sb.mkdir()
        ctx = types.SimpleNamespace(root=root)
        # A Ctx registers the run root as the trusted write anchor.
        pp.register_write_anchor(root)
        real_templates = pp.venue_word_templates
        real_choices = pp.visual_renderer_choices
        pp.venue_word_templates = lambda _ctx: {"main": tpl}
        pp.visual_renderer_choices = lambda: []
        try:
            cache = root / ".visual_cache" / digest[:2] / digest
            cache.parent.mkdir(parents=True)

            # (a) a regular file at the digest cache path
            cache.write_text("stale")
            man = pp.seed_template_visuals(ctx, sb)
            docs = man.get("documents") or []
            check("R01 a regular file at the digest cache path is a clean skip",
                  len(docs) == 1 and docs[0].get("ok") is False
                  and "not a directory" in str(docs[0].get("error")).lower()
                  and not (cache / "manifest.json").exists(),
                  str(man)[:300])

            # (b) a symlinked cache to an outside directory with a stale PDF
            cache.unlink()
            outside = tmp / "outside"
            outside.mkdir()
            victim = outside / "victim.pdf"
            victim.write_text("outside bytes")
            cache.symlink_to(outside, target_is_directory=True)
            man = pp.seed_template_visuals(ctx, sb)
            docs = man.get("documents") or []
            check("R01 a symlinked cache is refused before glob/unlink touches it",
                  victim.exists()
                  and len(docs) == 1 and docs[0].get("ok") is False
                  and "symlink" in str(docs[0].get("error")).lower()
                  and not (outside / "manifest.json").exists(),
                  str(man)[:300])
        finally:
            pp.venue_word_templates = real_templates
            pp.visual_renderer_choices = real_choices
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_r02_symlinked_ancestor_render_containment():
    """R02: a symlinked ANCESTOR must not redirect the render outside."""
    tmp = tmpdir("r02")
    try:
        stub = _make_render_stub(tmp)
        docx = tmp / "paper.docx"
        docx.write_bytes(b"PK\x03\x04fake")
        outside = tmp / "outside"
        outside.mkdir()
        parent = tmp / "root"
        parent.mkdir()
        (parent / "cache").symlink_to(outside, target_is_directory=True)
        out_dir = parent / "cache" / "render"   # final component absent
        res = pp.render_docx_visual(docx, out_dir, renderer=("word", str(stub)),
                                    page_images=False)
        check("R02 a symlinked ancestor is refused and nothing is written outside",
              res.get("ok") is False and "symlink" in str(res.get("error")).lower()
              and not (outside / "render").exists(), str(res))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_f26_artifact_write_failure():
    tmp = tmpdir("f26")
    try:
        pkg = tmp / "pkg"
        pkg.mkdir()
        (pkg / "main.md").write_text(
            "The analysis was produced by code/analysis.py and is available.\n")
        artifacts = tmp / "artifacts-is-a-file"
        artifacts.write_text("x")
        warns = []
        report = pp.strip_dangling_references_in_dir(
            pkg, ["code"], "main", warns=warns, artifacts_dir=artifacts,
            artifact_name="PKG2_main.json")
        text = " ".join(warns) + " " + " ".join(report.get("warnings") or [])
        check("F26 a failed PKG-2 artifact write is reported, not swallowed",
              report["removed"] == 1
              and "could not be written" in text.lower(), text[-300:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_f30_backoff():
    check("F30 an Infinity base yields no wait",
          pp.backoff_delay(float("inf"), 1) == 0.0,
          str(pp.backoff_delay(float("inf"), 1)))
    slept = []
    old_sleep = pp.time.sleep
    pp.time.sleep = lambda seconds: slept.append(float(seconds))
    try:
        pp.wait_backoff(float("inf"), 5, "retry", ["r"], None)
    finally:
        pp.time.sleep = old_sleep
    check("F30 an Infinity wait is clamped to the finite cap, never raises",
          len(slept) == 1 and 0 < slept[0] <= 5, str(slept))
    check("F30 the finite exponential contract is unchanged",
          pp.backoff_delay(2, 3) == 8.0 and pp.backoff_delay(2, 3, 3) == 3.0,
          str(pp.backoff_delay(2, 3)))


def main():
    for function in (
            test_f03_f04_f15_attempt_record,
            test_f05_move_failed_sandbox,
            test_f06_finish_repair_session,
            test_f07_caption_limit,
            test_f08_f09_f10_f12_f16_root_manifests,
            test_f11_stop_threshold,
            test_f17_f18_f19_render_containment,
            test_r01_seed_template_cache_containment,
            test_r02_symlinked_ancestor_render_containment,
            test_f26_artifact_write_failure,
            test_f30_backoff):
        try:
            function()
        except Exception as exc:                                  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{function.__name__} raised", False,
                  f"{type(exc).__name__}: {exc}")
    if FAILS:
        print(f"FAIL {len(FAILS)} check(s) failed")
        return 1
    print("OK all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
