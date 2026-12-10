#!/usr/bin/env python3
"""Regression tests for the 2026-12-06 fix-bugs wave (candidates F01-F54).

Every check is the repro for one candidate kept by the verify-findings pass:
it failed (or raised) on the pre-fix tree and passes now. Run:

    python3 .paper_test/test_fix_bugs_20261206_160146.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import zipfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS = []


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(WS / rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load("fixbugs_20261206_pp", "paper_refine_pipeline.py")
fmt = load("fixbugs_20261206_fmt", "paper_docx_format.py")


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def docx(path: Path, document_xml: str) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="xml" '
                   'ContentType="application/xml"/></Types>')
        z.writestr("word/document.xml", document_xml)
    return path


def run_cli(*args: str, cwd: Path = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
                          cwd=str(cwd or WS), capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def run_fmt(*args: str, cwd: Path = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(WS / "paper_docx_format.py"), *args],
                          cwd=str(cwd or WS), capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def corrupt_docx_deflate(path: Path) -> bytes:
    """Corrupt ONLY word/document.xml's compressed payload, keeping the zip index."""
    raw = (b'<?xml version="1.0"?><w:document xmlns:w="x"><w:body><w:p><w:r><w:t>'
           + b"hello world " * 200 + b"</w:t></w:r></w:p></w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", raw)
    data = bytearray(buf.getvalue())
    name = b"word/document.xml"
    pos = data.find(b"PK\x03\x04", 0)
    while pos >= 0:
        nlen = struct.unpack_from("<H", data, pos + 26)[0]
        elen = struct.unpack_from("<H", data, pos + 28)[0]
        if bytes(data[pos + 30:pos + 30 + nlen]) == name:
            csize = struct.unpack_from("<I", data, pos + 18)[0]
            start = pos + 30 + nlen + elen
            for i in range(start + 10, start + min(csize, 40)):
                data[i] ^= 0xFF
            break
        pos = data.find(b"PK\x03\x04", pos + 4)
    return bytes(data)


# ------------------------------------------------------------------ F01
def test_f01_redaction() -> None:
    print("== F01: triple-slash authorities and URL fragments ==")
    check("triple-slash userinfo masked",
          pp.redact_secrets("http:///u:p@h/v1") == "http:///[REDACTED]@h/v1",
          pp.redact_secrets("http:///u:p@h/v1"))
    check("fragment credential masked",
          pp.redact_secrets("https://gw/v1#api_key=SECRET")
          == "https://gw/v1#api_key=[REDACTED]")
    check("normal userinfo/query still masked",
          pp.redact_secrets("https://u:p@h/v1?token=X")
          == "https://[REDACTED]@h/v1?token=[REDACTED]")


# ------------------------------------------------------------------ F02
def test_f02_prune_malformed_attempts_log() -> None:
    print("== F02: prune saves state after deleting with a malformed attempts_log ==")
    root = scratch("f02_")
    try:
        (root / "runs").mkdir()
        (root / "reports").mkdir()
        sb = root / "runs" / "r1_a2"
        sb.mkdir()
        (sb / "x.txt").write_text("x")
        rec = {"id": "r1", "round": 1, "kind": "integrate", "status": "done",
               "attempts_log": ["oops"], "write_quality": "damaged"}

        class Ctx:
            def __init__(self):
                self.root = root
                self.state = {"runs": {"r1": rec}}
                self.runs_dir = root / "runs"
                self.reports_dir = root / "reports"
                self.saved = False

            def rounds_count(self):
                return 1

            def round_rec(self, r):
                return {"status": "done", "pin": {}}

            def round_get(self, r):
                return {"status": "done", "pin": {}}

            def run(self, rid):
                return self.state["runs"].get(rid)

            def runs(self):
                return list(self.state["runs"].values())

            def sandbox_of(self, r):
                return root / "runs" / (str(r.get("id")) + "_a2")

            def log(self, *a, **k):
                pass

            def save_state(self):
                self.saved = True

        ctx = Ctx()
        pp._cmd_prune_locked(ctx, types.SimpleNamespace(keep_latest=0, yes=True))
        check("no AttributeError and state saved", ctx.saved and not sb.exists())
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ F03
def test_f03_all_decimal_token() -> None:
    print("== F03: a plain 7-digit suffix is identity; the 0x token is not ==")
    check("identity keeps 1234567", pp._repair_identity_rel("main-1234567.docx")
          == "main-1234567.docx")
    check("family keeps 1234567", pp._repair_stem_family("SI-Table-1234567.xlsx")
          == "SI-Table-1234567")
    check("token move refuses a plain number",
          pp._repair_token_move_ok("main-a.docx", "main-1234567.docx", "") is False)
    check("the new token still folds", pp._repair_identity_rel("main-0x8b75803a1b2c.docx")
          == "main.docx")
    check("an all-digit 0x token is still a token",
          pp._repair_identity_rel("main-0x123456789012.docx") == "main.docx")
    check("an old 7-hex ending is ordinary filename text",
          pp._repair_identity_rel("main-8b75803.docx") == "main-8b75803.docx")


# ------------------------------------------------------------------ F04
def test_f04_venue_overflow() -> None:
    print("== F04: huge JSON number is a profile problem, not OverflowError ==")
    base = json.loads((WS / "venue_profiles" / "nature-biotechnology.json").read_text())
    for key, block in (("image_dpi", {"min_dpi": 10 ** 400}),
                       ("figure_text", {"min_pt": 10 ** 400})):
        d = json.loads(json.dumps(base))
        d[key] = block
        try:
            pp.VenueProfile(d)
            check(f"{key} raises VenueProfileError", False, "no exception")
        except pp.VenueProfileError as e:
            check(f"{key} raises VenueProfileError", "finite number" in str(e), str(e)[:80])
        except OverflowError as e:
            check(f"{key} raises VenueProfileError", False, f"OverflowError: {e}")


# ------------------------------------------------------------------ F05
def test_f05_format_policy_overflow() -> None:
    print("== F05: huge format-policy number does not abort format_policy_of ==")
    ctx = types.SimpleNamespace(cfg={"format_policy": {"image_dpi": {"min_dpi": 10 ** 400}}})
    try:
        pol = pp.format_policy_of(ctx)
        check("format_policy_of survives", pol.get("min_image_dpi") in (None, 0),
              str(pol.get("min_image_dpi")))
    except OverflowError as e:
        check("format_policy_of survives", False, f"OverflowError: {e}")


# ------------------------------------------------------------------ F06
def test_f06_policy_validation() -> None:
    print("== F06: the standalone formatter rejects an out-of-range number ==")
    d = scratch("f06_")
    try:
        (d / "in").mkdir()
        (d / "in" / "a.txt").write_text("x")
        (d / "pol.json").write_text(json.dumps({"image_dpi": {"min_dpi": 10 ** 400}}))
        r = run_fmt("scan", str(d / "in"), "--policy", str(d / "pol.json"))
        check("invalid policy exits 2, no traceback",
              r.returncode == 2 and "invalid override" in (r.stdout + r.stderr)
              and "Traceback" not in (r.stderr), r.stderr[-160:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F07
def test_f07_huge_exponent() -> None:
    print("== F07: a >4300-digit exponent fails the row, not the scan ==")
    cell = r"2.2\times10^{" + "9" * 5000 + "}"
    try:
        check("scientific_cell_value returns None", pp.scientific_cell_value(cell) is None)
        check("parse_p_cell returns None", pp.parse_p_cell("p < " + cell) is None)
    except ValueError as e:
        check("huge exponent does not raise ValueError", False, str(e)[:90])


# ------------------------------------------------------------------ F08
def test_f08_publish_dangling_tmp() -> None:
    print("== F08: publish_final_clean removes a dangling .tmp symlink ==")
    root = scratch("f08_")
    try:
        win = root / "round1_winner"
        win.mkdir()
        (win / "main.docx").write_bytes(b"data")
        (root / "reports").mkdir()
        fc = pp.final_clean_dirname(root)
        os.symlink("/nonexistent-target-xyz", root / (fc + ".tmp"))

        class Ctx:
            root_ = root
            reports_dir = root / "reports"
            cfg = {}

            def run(self, rid):
                return None

        Ctx.root = root
        res = pp.publish_final_clean(Ctx(), {"stored": {"winner_dir": str(win)},
                                            "pin": {}}, False)
        check("publication completes", not res.get("skipped") and res.get("action") == "created",
              str(res.get("skipped")))
        check("dangling tmp removed", not (root / (fc + ".tmp")).is_symlink())
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ F09
def test_f09_collect_residuals_shapes() -> None:
    print("== F09: malformed residual/diff_ledger/cold_start_review members ==")

    class Ctx:
        cfg = {}

        def __init__(self, rec):
            self.state = {"runs": {"r1": rec}}

        def run(self, rid):
            return self.state["runs"].get(rid)

        def round_get(self, r):
            return None

        def rounds_count(self):
            return 1

    for kind, key in (("revise", "residual"), ("integrate", "diff_ledger"),
                      ("cold_start_review", "cold_start_review")):
        rec = {"id": "r1", "kind": kind, "round": 1, "status": "done", key: "oops"}
        try:
            out = pp.collect_residuals(Ctx(rec))
            check(f"{key} scalar does not crash", isinstance(out, dict))
        except AttributeError as e:
            check(f"{key} scalar does not crash", False, str(e))


# ------------------------------------------------------------------ F10
def test_f10_repair_verify_shape() -> None:
    print("== F10: non-object repair_verify member ==")

    class Ctx:
        def runs(self):
            return [{"kind": "repair_verify", "round": 1,
                     "repair_verify": ["oops"]}]

    try:
        check("no AttributeError", pp.revision_verify_warnings(Ctx(), 1) == [])
    except AttributeError as e:
        check("no AttributeError", False, str(e))


# ------------------------------------------------------------------ F11
def test_f11_redline_manifest_shapes() -> None:
    print("== F11: malformed stored redline rows ==")
    man = {"generated": "x", "tool": "auto", "notes": [],
           "versions": [{"round": 1, "version": "w1",
                         "comparisons": [None, {"ok": True}], "skipped": [None]}]}
    try:
        text = pp.redline_readme(man)
        check("redline_readme survives", "w1" in text)
    except (AttributeError, KeyError, TypeError) as e:
        check("redline_readme survives", False, f"{type(e).__name__}: {e}")
    man2 = {"generated": "x", "tool": "auto", "notes": [],
            "versions": [{"round": 1, "version": "w1", "comparisons": [{"ok": True}]}]}
    try:
        check("missing skipped key tolerated", "w1" in pp.redline_readme(man2))
    except KeyError as e:
        check("missing skipped key tolerated", False, str(e))


# ------------------------------------------------------------------ F12
def test_f12_multibyte_document() -> None:
    print("== F12: a multi-byte-encoded word/document.xml does not raise ==")
    d = scratch("f12_")
    try:
        p = docx(d / "utf32.docx",
                 '<?xml version="1.0" encoding="UTF-32"?>'
                 '<w:document xmlns:w="x"><w:body/></w:document>')
        check("docx_is_readable reports False", pp.docx_is_readable(p)[0] is False)
        try:
            check("markup weight degrades", pp.redline_markup_weight(p) == {"ins": 0, "del": 0})
            check("paragraph texts returns None", pp._docx_body_paragraph_texts(p) is None)
        except ValueError as e:
            check("redline helpers do not raise ValueError", False, str(e))
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F13
def test_f13_tracking_scalar_members() -> None:
    print("== F13: a stored tracking row with scalar comparisons/skipped ==")
    root = scratch("f13_")
    try:
        (root / "tracking").mkdir()
        (root / "tracking" / "manifest.json").write_text(json.dumps({
            "generated": "x", "pipeline_root": str(root), "tool": "auto",
            "token_scheme": "x", "notes": [],
            "versions": [{"round": 1, "version": "w1",
                          "comparisons": [{"ok": True}], "skipped": "oops"}]}))

        class Ctx:
            cfg = {}
            root_ = root

            def rounds_count(self):
                return 1

            def round_rec(self, r):
                return {"status": "done"}

            def round_get(self, r):
                return {"status": "done"}

            def run(self, rid):
                return None

            def runs(self, **k):
                return []

            def log(self, *a, **k):
                pass

        Ctx.root = root
        out = pp.run_difference_tracking(Ctx(), rounds=[1], versions=["w1"],
                                         tool="auto", quiet=True)
        check("the scalar skipped member is normalized",
              any(v.get("version") == "w1" and isinstance(v.get("skipped"), list)
                  for v in out.get("versions", [])))
    except (TypeError, AttributeError) as e:
        check("the scalar skipped member is normalized", False,
              f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ F14
def test_f14_conflict_numbers() -> None:
    print("== F14: hyphenated identifiers and display references are not numbers ==")
    cases = {"miR-21 and miR-22": set(), "Table 2.1": set(), "COVID-19": set(),
             "IL-6 vs IL-8": set(), "Section 2.1.3": set(),
             "-12": {-12}, "x\u221212": {-12}, "10-12": {10, 12},
             "p = 0.021": {0.021}, "5% vs 8%": {5, 8}}
    for text, want in cases.items():
        got = pp._conflict_numbers(text)
        check(f"{text!r} -> {want}", got == want, str(got))


# ------------------------------------------------------------------ F15
def test_f15_resume_postcheck_shape() -> None:
    print("== F15: non-object recorded postcheck ==")
    try:
        out = pp.resume_unfinished_reason(None, {"status": "failed", "kind": "revise",
                                                 "postcheck": "damaged"})
        check("no AttributeError", out == "", repr(out))
    except AttributeError as e:
        check("no AttributeError", False, str(e))


# ------------------------------------------------------------------ F16/F17/F41
def test_f16_f17_f41_non_iterable_rows() -> None:
    print("== F16/F17/F41: non-iterable per-row members ==")
    sb = scratch("f16_")
    try:
        aud = {"rows": [{"id": "R1-1", "verdict": "defective", "reason": "x because y",
                         "evidence": "line 3", "defects": 5}]}
        try:
            out = pp.concern_audit_artifact_problems(aud, ["R1-1"], sb)
            check("concern audit defects=5 does not raise", isinstance(out, list))
        except TypeError as e:
            check("concern audit defects=5 does not raise", False, str(e))
        d = sb / "response"
        d.mkdir()
        (d / "RESPONSE_TO_REVIEWERS.md").write_text("")
        (d / "response_map.json").write_text(json.dumps({
            "rows": [{"id": "R1-1", "status": "planned", "response": "x", "changes": 5}]}))
        try:
            out = pp.response_local_problems(sb)
            check("response changes=5 does not raise", isinstance(out, list))
        except TypeError as e:
            check("response changes=5 does not raise", False, str(e))
        (d / "response_map.json").write_text(json.dumps({"rows": 5}))

        class Ctx:
            def sandbox_of(self, rec):
                return sb

            def run(self, rid):
                return None

            def round_rec(self, r):
                return {}

        old = pp._journal_concern_source
        pp._journal_concern_source = lambda ctx, r: sb
        try:
            res = pp.postcheck_response_draft(
                Ctx(), {"kind": "response_draft", "id": "r1", "round": 1})
            check("response_map rows=5 does not raise", isinstance(res, tuple))
        except TypeError as e:
            check("response_map rows=5 does not raise", False, str(e))
        finally:
            pp._journal_concern_source = old
    finally:
        shutil.rmtree(sb, ignore_errors=True)


# ------------------------------------------------------------------ F18/F19
def test_f18_f19_unreadable_directories() -> None:
    print("== F18/F19: an unreadable subdirectory is a gap, never a clean result ==")
    root = scratch("f18_")
    hidden = root / "hidden"
    try:
        (root / "visible.txt").write_text("v")
        hidden.mkdir()
        (hidden / "secret.txt").write_text("The round 1 winner was chosen by the judge wave.")
        os.chmod(hidden, 0)
        try:
            pp._write_manifest(root)
            check("write manifest refuses a partial inventory", False, "no exception")
        except ValueError as e:
            check("write manifest refuses a partial inventory",
                  "unreadable directory" in str(e), str(e)[:80])
        rows = pp.internal_artifact_rows(root)
        check("internal artifact scan records the gap",
              any(r.get("gap") and r.get("file") == "hidden" for r in rows), str(rows)[:120])
    finally:
        os.chmod(hidden, 0o755)
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ F20
def test_f20_declared_submission_set() -> None:
    print("== F20: prose example globs do not widen the declared set ==")
    d = scratch("f20_")
    try:
        (d / "README.md").write_text(
            "Only `ms-*.docx` will be submitted.\n\n"
            "Unrelated examples include `fig-*.png` and `data-*.csv`.\n")
        for name in ("ms-1.docx", "fig-1.png", "data-1.csv"):
            (d / name).write_text("x")
        out = pp.declared_submission_set(d)
        check("only the declaration glob is kept",
              out["patterns"] == ["ms-*.docx"], str(out["patterns"]))
        check("only ms-1.docx is declared", out["files"] == ["ms-1.docx"], str(out["files"]))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # A prose sentence that BEGINS with a backticked example is still prose; a
    # leading backtick must not make every such line a pattern row (F20 r2).
    d = scratch("f20_leading_")
    try:
        (d / "README.md").write_text(
            "Only `ms-*.docx` will be submitted.\n\n"
            "`fig-*.png` is an unrelated example and never submitted.\n")
        for name in ("ms-1.docx", "fig-1.png"):
            (d / name).write_text("x")
        out = pp.declared_submission_set(d)
        check("a leading backticked prose example does not widen the patterns",
              out["patterns"] == ["ms-*.docx"], str(out["patterns"]))
        check("a leading backticked prose example does not widen the files",
              out["files"] == ["ms-1.docx"], str(out["files"]))
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F21
def test_f21_corrupt_deflate() -> None:
    print("== F21: a corrupt deflate stream does not escape as zlib.error ==")
    d = scratch("f21_")
    try:
        bad = d / "bad.docx"
        bad.write_bytes(corrupt_docx_deflate(bad))
        try:
            msg = pp._ooxml_word_readability(bad.read_bytes())
            check("readability returns a message", "not a readable OOXML zip" in msg, msg[:80])
        except Exception as e:                                     # noqa: BLE001
            check("readability returns a message", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F22
def test_f22_todo_markdown_roundtrip() -> None:
    print("== F22: a backslash-pipe value round-trips through its own table ==")
    action = "CONFIRM/REJECT correction made by LLMs"
    rows = [{"TODO item ID": "T-001", "importance": "major",
             "author_action": action, "description": r"LaTeX a\|b and \\alpha"}]
    doc = pp.manual_todo_markdown_table(rows)
    parsed, problems = pp.manual_todo_rows_from_text(doc)
    check("row parses", len(parsed) == 1 and not problems, str(problems)[:120])
    check("description is byte-identical",
          parsed and parsed[0].get("description") == r"LaTeX a\|b and \\alpha",
          repr(parsed[0].get("description")) if parsed else "no row")


# ------------------------------------------------------------------ F23
def test_f23_revision_audit_chain_restore() -> None:
    print("== F23: leaving a scoped mode restores revision_audit_chain: off ==")
    root = scratch("f23_")
    try:
        (root / "pipeline_config.json").write_text(json.dumps({
            "revision_mode": "continue", "revision_audit_chain": "off"}))
        (root / "state.json").write_text(json.dumps({"runs": {}, "rounds": {},
                                                     "pinned": []}))
        for mode in ("major", "continue"):
            r = run_cli("set-revision-mode", "--root", str(root), mode, "--force")
            check(f"set-revision-mode {mode} exits 0", r.returncode == 0,
                  (r.stdout + r.stderr)[-160:])
        cfg = json.loads((root / "pipeline_config.json").read_text())
        check("operator opt-out is restored",
              cfg.get("revision_audit_chain") == "off",
              str(cfg.get("revision_audit_chain")))
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------ F24
def test_f24_padded_audit_verdict() -> None:
    print("== F24: a padded audit verdict matches the repair record ==")
    sb = scratch("f24_")
    try:
        (sb / "concern_repair").mkdir()
        (sb / "concern_repair" / "REPAIR_LEDGER.json").write_text(json.dumps({
            "rows": [{"id": "R1-1", "verdict": "confirmed", "action": "corrected",
                      "reason": "checked the audit evidence", "evidence": "x",
                      "audit_verdict": "defective"}],
            "counts": {"input": 1, "confirmed": 1, "corrected": 1, "merged": 0,
                       "dropped": 0, "rejected": 0, "kept": 0}}))
        errs = pp.concern_repair_ledger_problems(
            sb, {"rows": [{"id": "R1-1", "verdict": "defective "}]},
            [{"id": "R1-1", "text": "a"}], [{"id": "R1-1", "text": "b"}])
        check("no audit_verdict mismatch",
              not any("audit_verdict" in e for e in errs), str(errs)[:160])
    finally:
        shutil.rmtree(sb, ignore_errors=True)


# ------------------------------------------------------------------ F25
def test_f25_unreadable_feedback_dir() -> None:
    print("== F25: an unreadable feedback/files/ is a named gap ==")
    sb = scratch("f25_")
    d = sb / "feedback" / "files"
    try:
        d.mkdir(parents=True)
        (sb / "concerns").mkdir()
        (sb / "concerns" / "JF_concerns.json").write_text(
            json.dumps({"concerns": [{"id": "R1-1"}]}))
        os.chmod(d, 0)
        errs = []
        try:
            pp.journal_ledger_problems(None, sb, errs, [])
            check("no PermissionError",
                  any("could not be listed" in e for e in errs), str(errs)[:160])
        except PermissionError as e:
            check("no PermissionError", False, str(e))
    finally:
        os.chmod(d, 0o755)
        shutil.rmtree(sb, ignore_errors=True)


# ------------------------------------------------------------------ F26
def test_f26_conform_only_plan() -> None:
    print("== F26: agents --only conform lists the one-shot stage ==")

    class Ctx:
        root = "/tmp/x"
        cfg = {"revision_mode": "transfer"}
        state = {}

        def rounds_count(self):
            return 3

        def round_rec(self, r):
            return {"status": "pending"}

        def round_get(self, r):
            return {"status": "pending"}

        def run(self, rid):
            return None

        def runs(self, **k):
            return []

    only = pp.parse_only_spec("conform")
    rows = pp.agent_session_plan(Ctx(), only)
    check("one producing session is listed",
          sum(len(r["producing"]) for r in rows) == 1, str(rows)[:160])
    check("it is the template-first stage",
          rows and rows[0]["producing"][0]["id"] == pp.TEMPLATE_REWRITE_DIRNAME)


# ------------------------------------------------------------------ F27
def test_f27_historical_rule() -> None:
    print("== F27: a legacy decision replays under the historical default ==")
    text = (WS / "paper_pipeline_parts" / "p12_conflicts_decide.py").read_text()
    check("decide passes the recorded rule or the historical default",
          "rule=_recorded_rule or VS_ORIGINAL_RULE" in text
          and pp.VS_ORIGINAL_RULE == "median", pp.VS_ORIGINAL_RULE)


# ------------------------------------------------------------------ F28
def test_f28_readme_directory() -> None:
    print("== F28: a directory named README.md is refused, not IsADirectoryError ==")
    d = scratch("f28_")
    try:
        (d / "README.md").mkdir()
        try:
            out = pp._merge_readme_row(None, d / "README.md", "generic", {})
            check("returns a refusal", "refused" in str(out), str(out)[:80])
        except IsADirectoryError as e:
            check("returns a refusal", False, str(e))
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F29
def test_f29_surrogate_run_log() -> None:
    print("== F29: a root path with undecodable bytes does not break the run log ==")
    base = tempfile.mkdtemp(prefix="f29_")
    bad = os.path.join(os.fsencode(base), b"root-\xff")
    os.mkdir(bad)
    try:
        try:
            path = pp.start_run_log("status", Path(os.fsdecode(bad)), ["x"])
            check("log written", path is not None and path.is_file())
        except UnicodeEncodeError as e:
            check("log written", False, str(e))
    finally:
        shutil.rmtree(os.fsdecode(os.fsencode(base)), ignore_errors=True)


# ------------------------------------------------------------------ F30/F31/F32
def test_f30_f31_f32_non_object_members() -> None:
    print("== F30/F31/F32: non-object report/plan members ==")
    try:
        text = pp.judge_conflicts_markdown({"coverage": "x"})
        check("coverage scalar renders", isinstance(text, str) and bool(text))
    except AttributeError as e:
        check("coverage scalar renders", False, str(e))
    dr = pp._load_pipeline_module("paper_pipeline_parts/decision_report.py")
    try:
        lines = dr.header_lines(
            generated="g", root="r", version="v", config_line="c", venue_lines=[],
            certification={"clean_version": "x"}, verdict="CERTIFIED",
            clean_readme_name="R.md", clean_dirname="final-clean",
            integrity={"pristine_ok": True, "pristine_detail": "d", "pinned_errors": []},
            pin_count=0, problems=[])
        check("clean_version scalar renders", isinstance(lines, list) and bool(lines))
    except AttributeError as e:
        check("clean_version scalar renders", False, str(e))

    class Ctx:
        reports_dir = Path("/tmp/nonexistent_f32")

        def rounds_count(self):
            return 1

        def round_rec(self, r):
            return {"status": "done", "field": ["A"], "plan": "damaged"}

    try:
        pp.backfill_round_raw_scores(Ctx())
        check("damaged plan does not raise AttributeError", True)
    except AttributeError as e:
        check("damaged plan does not raise AttributeError", False, str(e))


# ------------------------------------------------------------------ F38
def test_f38_attempt_number() -> None:
    print("== F38: a pre-bumped template-first attempt logs its real number ==")
    sb = scratch("f38_")
    try:
        (sb / "PROMPT.md").write_text("do it")
        rec = {"id": "r1_a2", "kind": "revise", "attempts_done": 1, "round": 1}
        res = pp._execute_attempt_raw(sb, rec, ["true"], 10, attempt=1)
        log = (sb / "_agent.log").read_text()
        check("attempt 1 is logged as attempt 1", res.get("rc") == 0 and "attempt 1 start" in log,
              log[:60].replace("\n", "|"))
    finally:
        shutil.rmtree(sb, ignore_errors=True)


# ------------------------------------------------------------------ F44
def test_f44_quoted_field_tag() -> None:
    print("== F44: a quoted `>` does not desynchronize fldSimple spans ==")
    xml = ('<w:document xmlns:w="x"><w:body><w:p><w:fldSimple w:instr="OUTER FIELD">'
           '<w:r><w:t xml:space="preserve">A </w:t></w:r>'
           '<w:fldSimple w:instr="INNER a-&gt;b"/><w:r><w:br/></w:r>'
           '<w:r><w:t>B</w:t></w:r></w:fldSimple></w:p></w:body></w:document>')
    spans = fmt._field_result_spans(xml)
    pos = xml.find("A ")
    check("the outer field result is protected", fmt.in_field_result(spans, pos, pos + 1),
          str(spans))
    d = scratch("f44_")
    try:
        src = docx(d / "nested.docx", xml)
        out = d / "out.docx"
        r = run_fmt("fix", str(src), "--out", str(out))
        body = ""
        if out.exists():
            with zipfile.ZipFile(out) as z:
                body = z.read("word/document.xml").decode()
        check("fix does not rewrite the live field text",
              r.returncode == 0 and 'xml:space="preserve">A </w:t>' in body,
              (r.stdout + r.stderr)[-120:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ F46
def test_f46_fix_creates_out_parent() -> None:
    print("== F46: fix creates a missing --out parent ==")
    d = scratch("f46_")
    try:
        src = docx(d / "in.docx",
                   '<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>text</w:t>'
                   '</w:r></w:p></w:body></w:document>')
        out = d / "missing" / "out.docx"
        r = run_fmt("fix", str(src), "--out", str(out))
        check("fix exits 0 and writes the output",
              r.returncode == 0 and out.is_file(), (r.stdout + r.stderr)[-160:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ docs F33-F35, F47, F48, F50, F51, F53, F54
def test_doc_contracts() -> None:
    print("== F33/F34/F35/F47/F48/F50/F51/F53/F54: documentation matches the code ==")
    texts = {
        "p28": (WS / "paper_pipeline_parts" / "p28_guideline.py").read_text(),
        "p13": (WS / "paper_pipeline_parts" / "p13_redlines.py").read_text(),
        "p00": (WS / "paper_pipeline_parts" / "p00_prelude.py").read_text(),
        "p17": (WS / "paper_pipeline_parts" / "p17_cli.py").read_text(),
        "readme": (WS / "README.md").read_text(),
        "parts_readme": (WS / "paper_pipeline_parts" / "README.md").read_text(),
        "venue_readme": (WS / "venue_profiles" / "README.md").read_text(),
        "skills_readme": (WS / "paper-skills" / "README.md").read_text(),
    }
    check("F33 docstring no longer promises a marker",
          "returned list never carries a marker" in texts["p28"])
    check("F34 manifest says the comparison is skipped",
          "used non-revised" not in texts["p13"]
          and "comparison was SKIPPED" in texts["p13"])
    check("F35 cites a real probe", "paper_docx_format.py --help" in texts["p00"]
          and "paper_docx_format.py --version" not in texts["p00"])
    check("F47 says at most 10,000", "every file is at most 10,000 lines" in texts["readme"]
          and "every file is under 10,000 lines" not in texts["parts_readme"])
    check("F48 help names the rewrite-arm exception",
          "ONLY when the schedule also has no " in texts["p17"]
          and "rewrite arm" in texts["p17"])
    check("F50 names --yes", "`prune --keep-latest N --yes`" in texts["readme"])
    check("F51 names p01_venues.py", "paper_pipeline_parts/p01_venues.py" in texts["venue_readme"])
    check("F53 lists companion scripts and tests",
          "evidence_names" in texts["skills_readme"]
          and "manuscript_words" in texts["skills_readme"]
          and "tests/" in texts["skills_readme"])
    check("F54 lists the four extra runtime files",
          all(name in texts["readme"] for name in
              ("paper_dsh_runtime.py", "paper_agent_runtime_patch.py",
               "docx2pdf.sh", "docxcompare.sh")))


def main() -> int:
    tests = (
        test_f01_redaction, test_f02_prune_malformed_attempts_log,
        test_f03_all_decimal_token, test_f04_venue_overflow,
        test_f05_format_policy_overflow, test_f06_policy_validation,
        test_f07_huge_exponent, test_f08_publish_dangling_tmp,
        test_f09_collect_residuals_shapes, test_f10_repair_verify_shape,
        test_f11_redline_manifest_shapes, test_f12_multibyte_document,
        test_f13_tracking_scalar_members, test_f14_conflict_numbers,
        test_f15_resume_postcheck_shape, test_f16_f17_f41_non_iterable_rows,
        test_f18_f19_unreadable_directories, test_f20_declared_submission_set,
        test_f21_corrupt_deflate, test_f22_todo_markdown_roundtrip,
        test_f23_revision_audit_chain_restore, test_f24_padded_audit_verdict,
        test_f25_unreadable_feedback_dir, test_f26_conform_only_plan,
        test_f27_historical_rule, test_f28_readme_directory, test_f29_surrogate_run_log,
        test_f30_f31_f32_non_object_members, test_f38_attempt_number,
        test_f44_quoted_field_tag, test_f46_fix_creates_out_parent,
        test_doc_contracts,
    )
    for fn in tests:
        try:
            fn()
        except Exception as e:                                      # noqa: BLE001
            check(f"{fn.__name__} completed", False, f"{type(e).__name__}: {e}")
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL FIX-BUGS REGRESSION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
