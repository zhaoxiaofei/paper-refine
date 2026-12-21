#!/usr/bin/env python3
"""Regression checks for the 2026-12-20 fix-bugs wave 1 candidates.

Covers the 29 verified findings: F02 F03 F04 F06 F07 F10 F11 F13 F14 F15 F16
F17 F18 F19 F20 F21 F23 F24 F25 F26 F27 F28 F29 F30 F31 F32 F34 F35 F37.

Run:  python3 .paper_test/test_fix_bugs_20261220_wave1.py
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
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
PIPELINE = WS / "paper_refine_pipeline.py"
PROFILE_STUB = WS / ".paper_test" / "profile_build_stub.py"
GENERIC = WS / "venue_profiles" / "generic.json"
sys.path.insert(0, str(WS / "agent-common"))
sys.path.insert(0, str(WS))

spec = importlib.util.spec_from_file_location("fb1220_pp", PIPELINE)
pp = importlib.util.module_from_spec(spec)
sys.modules["fb1220_pp"] = pp
spec.loader.exec_module(pp)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1220_"):
    p = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(p)
    return p


def write(path: Path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def table(rows):
    return ("| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n" + rows)


def pair(root: Path, pre, post):
    pre_dir, post_dir = root / "pre", root / "post"
    pre_dir.mkdir(parents=True, exist_ok=True)
    post_dir.mkdir(parents=True, exist_ok=True)
    for name, value in pre.items():
        write(pre_dir / name, value)
    for name, value in post.items():
        write(post_dir / name, value)
    return pre_dir, post_dir


def ledger_of(root: Path, rows):
    p = root / "LEDGER.json"
    write(p, json.dumps({"rows": rows}))
    return p


def plan_row(rid="R1", file="x.md", wrong="old", correct="new", **extra):
    row = {"id": rid, "file": file, "location": "p", "wrong": wrong,
           "correct": correct, "basis": "b", "edit": "e", "evidence": "ev"}
    row.update(extra)
    return row


def ledger_row(rid="R1", before="old", after="new", **extra):
    row = {"id": rid, "verdict": "confirmed",
           "reason": "re-ran grep: old text present at line 1", "before": before,
           "after": after}
    row.update(extra)
    return row


# ----------------------------------------------------------------- F02/F03/F04/F06/F14/F15/F16
def test_p25_p08_repair_checks():
    print("\n== F02/F03/F04/F06/F14/F15/F16: repair quote, span and plan checks ==")
    # F02: a minimal ledger quote describing the changed token is accepted.
    root = scratch("fb1220_f02_")
    pre, post = pair(root, {"x.md": "keep the old value here"},
                     {"x.md": "keep the new value here"})
    lp = ledger_of(root, [ledger_row(before="old", after="new")])
    row = plan_row(wrong="the old value", correct="the new value")
    try:
        pp._write_repair_check(pre, post, [row], lp)
        ok, err = True, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, str(exc)
    check("F02 minimal ledger quotes are accepted", ok, err)
    lp_bad = ledger_of(root, [ledger_row(before="totally unrelated", after="elsewhere")])
    try:
        pp._write_repair_check(pre, post, [row], lp_bad)
        bad_refused = False
    except ValueError:
        bad_refused = True
    check("F02 an unrelated ledger quote is still refused", bad_refused)

    # F03: replacement text already occurring earlier does not mis-pair spans.
    root = scratch("fb1220_f03_")
    pre, post = pair(root, {"x.md": "P89 alpha P90"}, {"x.md": "P89 alpha P89"})
    reason = pp._repair_spans_cover(pre, post, "x.md", [("P90", "P89")])
    check("F03 repeated after-text is paired through the diff", reason is None, str(reason))
    lp = ledger_of(root, [ledger_row(before="P90", after="P89")])
    try:
        pp._write_repair_check(pre, post, [plan_row(wrong="P90", correct="P89")], lp)
        ok, err = True, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, str(exc)
    check("F03 full repair check accepts the repeated-text edit", ok, err)

    # F04: a replacement row's insert is not blamed on a pure-insertion row.
    root = scratch("fb1220_f04_")
    pre, post = pair(root, {"x.md": "A B"}, {"x.md": "A X B Y"})
    pure = pp._repair_pure_rows_cover(
        pre, post, "x.md", [("A B", "A X B", "p1"), ("", "Y", "p2")])
    check("F04 mixed replacement+insertion plan is accepted", pure is None, str(pure))
    pre2, post2 = pair(scratch("fb1220_f04x_"), {"x.md": "A B"},
                       {"x.md": "A X B Y EXTRA"})
    pure2 = pp._repair_pure_rows_cover(
        pre2, post2, "x.md", [("A B", "A X B", "p1"), ("", "Y", "p2")])
    check("F04 extra text outside all plans is still refused", bool(pure2), str(pure2))

    # F06: a derived PDF rebuilt from a confirmed TeX row is allowed.
    root = scratch("fb1220_f06_")
    pre, post = pair(root, {"doc.tex": "old text", "doc.pdf": b"oldpdf"},
                     {"doc.tex": "new text", "doc.pdf": b"newpdf"})
    lp = ledger_of(root, [ledger_row(before="old", after="new")])
    try:
        pp._write_repair_check(pre, post, [plan_row(file="doc.tex")], lp)
        ok, err = True, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, str(exc)
    check("F06 a rebuilt derived PDF is allowed", ok, err)
    pre2, post2 = pair(scratch("fb1220_f06x_"), {"doc.tex": "old", "other.txt": "a"},
                       {"doc.tex": "new", "other.txt": "b"})
    lp2 = ledger_of(root.parent, [ledger_row(before="old", after="new")])
    try:
        pp._write_repair_check(pre2, post2, [plan_row(file="doc.tex")], lp2)
        refused = False
    except ValueError:
        refused = True
    check("F06 an unrelated changed file is still refused", refused)

    # F14: a token-only rename of a confirmed file is bookkeeping. The
    # destination must carry the package's content-derived token (F006).
    root = scratch("fb1220_f14_")
    probe = root / "probe" / "doc.md"; probe.parent.mkdir(parents=True)
    probe.write_text("new", encoding="utf-8")
    new_token = pp.revision_token_for_dir(probe.parent)["token"]
    pre, post = pair(root, {"doc-0xaaaaaaaaaaaa.md": "old"},
                     {f"doc-{new_token}.md": "new"})
    lp = ledger_of(root, [ledger_row(before="old", after="new")])
    try:
        pp._write_repair_check(
            pre, post, [plan_row(file="doc-0xaaaaaaaaaaaa.md")], lp)
        ok, err = True, ""
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, str(exc)
    check("F14 a token-only rename of a confirmed file is accepted", ok, err)

    # R03: an unplanned duplicate token-named copy is refused, not unchanged.
    root = scratch("fb1220_r03_dup_")
    pre, post = pair(root, {"x.md": "old", "doc.md": "same"},
                     {"x.md": "new", "doc.md": "same",
                      "doc-0xbbbbbbbbbbbb.md": "same"})
    lp = ledger_of(root, [ledger_row(before="old", after="new")])
    try:
        pp._write_repair_check(pre, post, [plan_row(file="x.md")], lp)
        dup_refused = False
    except ValueError:
        dup_refused = True
    check("R03 an unplanned duplicate token-named copy is refused", dup_refused)
    # R03: a stale surviving token copy beside the new token path is refused.
    root = scratch("fb1220_r03_stale_")
    pre, post = pair(root, {"x.md": "old", "doc-0xaaaaaaaaaaaa.md": "same"},
                     {"x.md": "new", "doc-0xaaaaaaaaaaaa.md": "same",
                      "doc-0xbbbbbbbbbbbb.md": "same"})
    lp = ledger_of(root, [ledger_row(before="old", after="new")])
    try:
        pp._write_repair_check(pre, post, [plan_row(file="x.md")], lp)
        stale_refused = False
    except ValueError:
        stale_refused = True
    check("R03 a stale surviving token copy is refused", stale_refused)

    # F15: a byte-identical non-style wrong==correct row is a no-op.
    root = scratch("fb1220_f15_")
    pre, post = pair(root, {"doc.docx": b"same"}, {"doc.docx": b"same"})
    lp = ledger_of(root, [ledger_row(before="same", after="same")])
    try:
        pp._write_repair_check(
            pre, post, [plan_row(file="doc.docx", wrong="same", correct="same")], lp)
        refused = False
    except ValueError as exc:
        refused = True
        err = str(exc)
    check("F15 a byte-identical non-style no-op row is refused",
          refused and "no-op" in str(err), str(err if refused else ""))

    # F16: style-only rows require equal plan quotes and bound ledger quotes.
    root = scratch("fb1220_f16_")
    pre, post = pair(root, {"doc.docx": b"same"}, {"doc.docx": b"diff"})
    lp = ledger_of(root, [ledger_row(before="unrelated", after="unrelated")])
    style_row = plan_row(file="doc.docx", wrong="visible", correct="different",
                         operation="style")
    try:
        pp._write_repair_check(pre, post, [style_row], lp)
        refused = False
    except ValueError as exc:
        refused = True
        err = str(exc)
    check("F16 mismatched style-only wrong/correct is refused",
          refused and "identical visible text" in str(err), str(err if refused else ""))
    style_same = plan_row(file="doc.docx", wrong="visible", correct="visible",
                          operation="style")
    try:
        pp._write_repair_check(pre, post, [style_same], lp)
        refused = False
    except ValueError as exc:
        refused = True
        err = str(exc)
    check("F16 a style-only row with unbound ledger quotes is refused",
          refused and "quotes do not describe" in str(err), str(err if refused else ""))


# ----------------------------------------------------------------- F13/F17
def test_p25_audit_recheck_and_counts():
    print("\n== F13/F17: re-audit sees accepted bytes; repairs counts applied rows ==")
    root = scratch("fb1220_f13_")
    sb = root / "writer"
    (sb / "response").mkdir(parents=True)
    write(sb / "PROMPT.md", "mandate")
    write(sb / "response" / "letter.md", "n = 10\n")
    rec = {"id": "author", "kind": "response",
           "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                  "retry_backoff_max": 0}}
    plan = [plan_row(file="letter.md", wrong="n = 10", correct="n = 20")]

    def fake_raw(session, rec_, cmd, timeout, *a, **k):
        if rec_["kind"] == "write-audit":
            write(session / "AUDIT.json", json.dumps({"rows": plan, "blocked": []}))
        elif rec_["kind"] == "write-repair":
            p = session / "artifact" / "letter.md"
            p.write_text(p.read_text().replace("n = 10", "n = 20"), encoding="utf-8")
            write(session / "LEDGER.json", json.dumps({"rows": [
                ledger_row(before="n = 10", after="n = 20")]}))
        elif rec_["kind"] == "write-verification":
            write(session / "AUDIT.json", json.dumps({"rows": [], "blocked": []}))
        return {"rc": 0, "dur": 0, "error": None}

    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_raw):
        result = pp.audit_write_output(sb, rec, ["stub"], 10, repair=True)
    check("F13 setup repair accepted", result.get("status") == "done", result.get("error"))
    check("F17 one confirmed row reports repairs=1",
          result.get("repairs") == 1, str(result.get("repairs")))
    check("F13 current artifact is n=20",
          (sb / "response" / "letter.md").read_text() == "n = 20\n")

    # Reset the audit selection and re-audit the accepted artifact: the auditor
    # must receive the CURRENT bytes, not write_quality/before/ (n = 10).
    seen = []

    def fake_recheck(session, rec_, cmd, timeout, *a, **k):
        seen.append((session / "artifact" / "letter.md").read_text())
        write(session / "AUDIT.json", json.dumps({"rows": [], "blocked": []}))
        return {"rc": 0, "dur": 0, "error": None}

    quality = sb / "write_quality"
    pp._reset_quality_selection(quality, "audit")
    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_recheck):
        pp.audit_write_output(sb, rec, ["stub"], 10, selected="audit")
    check("F13 selected audit receives the current accepted bytes",
          seen and seen[-1] == "n = 20\n", str(seen))

    # F17: a rejected plan row is not counted as a repair.
    root2 = scratch("fb1220_f17_")
    sb2 = root2 / "writer"
    (sb2 / "response").mkdir(parents=True)
    write(sb2 / "PROMPT.md", "mandate")
    write(sb2 / "response" / "letter.md", "n = 10\nm = 30\n")
    rec2 = {"id": "author2", "kind": "response",
            "write_retry_policy": {"retries": 0, "retry_backoff": 0,
                                   "retry_backoff_max": 0}}
    plan2 = [
        plan_row("RP-1", "letter.md", "n = 10", "n = 20"),
        plan_row("RP-2", "letter.md", "m = 30", "m = 40"),
    ]

    def fake_raw2(session, rec_, cmd, timeout, *a, **k):
        if rec_["kind"] == "write-audit":
            write(session / "AUDIT.json", json.dumps({"rows": plan2, "blocked": []}))
        elif rec_["kind"] == "write-repair":
            p = session / "artifact" / "letter.md"
            p.write_text(p.read_text().replace("n = 10", "n = 20"), encoding="utf-8")
            write(session / "LEDGER.json", json.dumps({"rows": [
                ledger_row("RP-1", "n = 10", "n = 20"),
                ledger_row("RP-2", verdict="rejected", before="", after="",
                           reason="re-read letter.md: m = 30 is supported by the source"),
            ]}))
        elif rec_["kind"] == "write-verification":
            write(session / "AUDIT.json", json.dumps({"rows": [], "blocked": []}))
        return {"rc": 0, "dur": 0, "error": None}

    with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_raw2):
        result2 = pp.audit_write_output(sb2, rec2, ["stub"], 10, repair=True)
    check("F17 a rejected row is not counted as repaired",
          result2.get("status") == "done" and result2.get("repairs") == 1,
          f"status={result2.get('status')} repairs={result2.get('repairs')} "
          f"err={result2.get('error')}")


# ----------------------------------------------------------------- F07/F10
def test_seed_pin_parity_and_disposition_skeletons():
    print("\n== F07/F10: preview pins match postcheck; templated dispositions are caught ==")
    base = scratch("fb1220_f07_")
    write(base / "main.md",
          "Abstract\n\nWe analysed 12 samples with BRCA1 and assayX.\n\n"
          "References\n\n[1] Smith et al. 2020. doi:10.1234/abc.\n")
    ctx = SimpleNamespace(root=base, cfg={"placeholder_lookup": "off",
                                          "venue": "generic"},
                          state={}, reports_dir=base / "reports")
    pins = pp.review_seeded_row_pins(ctx, base)
    ev = pp.code_side_evidence(ctx, base, "review")
    preview = pp._ev_seeded_pins(ev)
    check("F07 preview pin keys equal the review postcheck pins",
          set(preview) == set(pins), str(sorted(set(preview) ^ set(pins))))
    for _key in ("artifacts/M2_references.md", "artifacts/IDENTIFIERS.md",
                 "artifacts/GENE_LEDGER.md", "artifacts/M24_concepts.md",
                 "artifacts/GLOSSARY.md"):
        check(f"F07 preview includes {_key}", _key in preview, sorted(preview))

    # R01: the GENE_LEDGER pin carries the HGNC-resolved rows, not a count-0 pin.
    _r01_root = scratch("fb1220_r01_")
    _r01_base = _r01_root / "runs" / "r1_guided_review" / "base"
    write(_r01_base / "main.md", "We studied BRCA1 and TP53 expression.\n")
    _snap = _r01_root / "reports" / "seed_evidence" / "r1_guided_review.json"
    write(_snap, json.dumps({
        "version": 1,
        "tables": {"GENE_LEDGER.md": ["found: BRCA1", "found: TP53"]},
        "identities": {"GENE_LEDGER.md": [["main.md", "BRCA1"],
                                          ["main.md", "TP53"]]}}))
    _r01_ctx = SimpleNamespace(root=_r01_root,
                               cfg={"placeholder_lookup": "off", "venue": "generic"},
                               state={}, reports_dir=_r01_root / "reports")
    _r01_pins = pp.review_seeded_row_pins(_r01_ctx, _r01_base)
    _r01_gene = (_r01_pins.get("artifacts/GENE_LEDGER.md") or [{}])[0]
    check("R01 the GENE_LEDGER pin pins the resolved rows with identities",
          _r01_gene.get("count") == 2
          and _r01_gene.get("rows") == [["main.md", "brca1"],
                                        ["main.md", "tp53"]],
          str(_r01_gene))
    _r01_ev = pp.code_side_evidence(_r01_ctx, _r01_base, "review")
    _r01_ev["provenance"] = {"gene_identities": [["main.md", "BRCA1"],
                                                  ["main.md", "TP53"]]}
    _r01_preview = pp._ev_seeded_pins(_r01_ev).get("artifacts/GENE_LEDGER.md") or []
    check("R01 preview GENE_LEDGER pin matches the postcheck pin",
          _r01_preview == [_r01_gene], f"{_r01_preview} vs {[_r01_gene]}")
    _r01_blocks = pp._markdown_blocks_from_text(
        "| # | document | symbol | verification | context | disposition |\n"
        "|---|---|---|---|---|---|\n"
        "| 1 | main.md | BRCA1 | found: BRCA1 | ctx | OK |\n")
    _r01_problems = pp.seeded_identity_problems(_r01_blocks, [_r01_gene])
    check("R01 deleting a resolved GENE_LEDGER row is reported",
          bool(_r01_problems)
          and any("tp53" in p.lower() for p in _r01_problems),
          str(_r01_problems)[:240])
    _r01_unk_root = scratch("fb1220_r01_unknown_")
    _r01_unk_base = _r01_unk_root / "runs" / "r1_guided_review" / "base"
    write(_r01_unk_base / "main.md", "We studied BRCA1 expression.\n")
    _r01_unk_ctx = SimpleNamespace(root=_r01_unk_root,
                                   cfg={"placeholder_lookup": "off", "venue": "generic"},
                                   state={}, reports_dir=_r01_unk_root / "reports")
    _r01_unk = (pp.review_seeded_row_pins(_r01_unk_ctx, _r01_unk_base)
                .get("artifacts/GENE_LEDGER.md") or [{}])[0]
    check("R01 unresolved gene verdicts yield an UNKNOWN pin, not a clean count-0",
          bool(_r01_unk.get("error")), str(_r01_unk))

    # F10: M26-style rows differing only by ordinal words and file/line tokens.
    rows = ["| Check | Disposition |", "|---|---|"]
    ordinals = ["first", "second", "third", "fourth", "fifth", "sixth",
                "seventh", "eighth", "ninth", "tenth"]
    for i in range(30):
        word = ordinals[i % 10]
        rows.append(
            f"| R{i} | OK — US -ize/-ization spelling is the corpus majority and is "
            f"used consistently; no -ise variant occurs in the prose; this is occurrence "
            f"{word} of the occurrence ledger, 0x40084534e999.d line {i + 1} |")
    path = scratch("fb1220_f10_") / "M26.md"
    write(path, "\n".join(rows) + "\n")
    problems = pp._disposition_table_problems(path)
    check("F10 templated M26 rows produce a boilerplate problem",
          any("TEMPLATE" in p or "template" in p for p in problems), str(problems[:2]))


# ----------------------------------------------------------------- F11
def test_shipped_default_profile():
    print("\n== F11: the shipped default venue profile is present and complete ==")
    path = WS / "venue_profiles" / "nature-biotechnology.json"
    check("F11 nature-biotechnology.json is shipped", path.is_file(), str(path))
    prof = pp.load_venue_profile("nature-biotechnology") if path.is_file() else None
    check("F11 the default resolves to the shipped profile with 15 types",
          prof is not None and len(prof.article_type_ids()) == 15
          and "built-in" not in prof.describe_origin(),
          f"{None if prof is None else (len(prof.article_type_ids()), prof.describe_origin())}")
    if prof is not None:
        tables = prof.tables if isinstance(prof.tables, dict) else {}
        check("F11 the shipped profile carries its table rule",
              tables.get("placement") == "end", str(tables)[:160])


# ----------------------------------------------------------------- F18/F19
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


def test_mandate_and_profile_build_audit_flag():
    print("\n== F18/F19: article-type mandate; enabled add-venue audit reaches subprocess ==")
    mandate = pp._write_mandate("config-fill", {"config_fill_mode": "article-type"})
    check("F18 article-type mandate requires a real article_type",
          "MUST carry an `article_type`" in mandate
          and "without `article_type` is not a defect" not in mandate,
          mandate[:200])
    _ProfilePopen.instances.clear()
    args = SimpleNamespace(profile_agent_cmd=json.dumps(["/bin/false"]),
                           infer_agent_cmd=None, profile_timeout=30,
                           add_venue_audit="on")
    buf = io.StringIO()
    with mock.patch.object(pp.subprocess, "Popen", _ProfilePopen), \
            contextlib.redirect_stdout(buf):
        res = pp.build_venue_profile("demo-on", "J", args)
    cmd = _ProfilePopen.instances[-1].cmd
    check("F19 an enabled add-venue audit is forwarded to the build subprocess",
          "--add-venue-audit" in cmd
          and cmd[cmd.index("--add-venue-audit") + 1] == "on", str(cmd))
    shutil.rmtree(Path(res["store"]), ignore_errors=True)


# ----------------------------------------------------------------- F20/F21/F25/F26/F27/F28
def _env(tmp: Path, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER_")}
    env["PAPER_INFER_AGENT_CMD"] = '["/bin/false"]'
    env["TMPDIR"] = str(tmp)
    env.update(extra)
    return env


def _source(tmp: Path) -> Path:
    src = tmp / "src"
    src.mkdir(parents=True, exist_ok=True)
    write(src / "main.md",
          "# A study\n\n## Abstract\n\nWe study a journal-targeted manuscript.\n")
    return src


def _cli(*args, env, timeout=180):
    return subprocess.run([sys.executable, str(PIPELINE), *args],
                          cwd=str(WS), capture_output=True, text=True,
                          timeout=timeout, env=env)


def _infer_stub(path: Path, journal="Inferred Journal Name", markers=None):
    payload = {
        "venue": "generic", "journal": journal, "article_type": "article",
        "confidence": "high", "reason": "the manuscript names the journal",
        "documents": [{"path": "main.md", "role": "main_manuscript",
                       "submission": True, "evidence": "abstract and methods"}],
    }
    if markers is not None:
        payload["markers"] = markers
    path.write_text(
        "import json, pathlib, sys\n"
        "sb = pathlib.Path.cwd()\n"
        "prompt = (sb / 'PROMPT.md').read_text() if (sb / 'PROMPT.md').is_file() else ''\n"
        "if 'AUDITOR' in prompt:\n"
        "    (sb / 'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))\n"
        "    raise SystemExit(0)\n"
        "(sb / 'config').mkdir(exist_ok=True)\n"
        f"(sb / 'config' / 'venue.json').write_text(json.dumps({payload!r}))\n",
        encoding="utf-8")


def test_pending_setup_and_profile_build():
    print("\n== F20/F21/F25/F26/F27/F28: pending journal/docs, article-type, provenance, marker, cleanup ==")
    root = scratch("fb1220_f20_")
    tmp = root / "tmp"
    tmp.mkdir()
    stub = root / "infer.py"
    _infer_stub(stub, journal="Inferred Journal Name")
    src = _source(root)
    p = _cli("setup", "--source", str(src), "--root", str(root / "root"),
             "--rounds", "1", "--judges", "1", "--venue", "unknown-journal-xyz",
             "--no-build-profile", "--auto-journal", "off",
             "--infer-agent-cmd", json.dumps([sys.executable, str(stub)]),
             env=_env(tmp))
    cfg = json.loads((root / "root" / "pipeline_config.json").read_text()) if p.returncode == 0 else {}
    pending = cfg.get("venue_pending") or {}
    check("F20 pending setup keeps the inferred journal",
          p.returncode == 0 and cfg.get("journal") == "Inferred Journal Name"
          and pending.get("journal") == "Inferred Journal Name", str(pending))

    root2 = scratch("fb1220_f21_")
    tmp2 = root2 / "tmp"
    tmp2.mkdir()
    stub2 = root2 / "infer.py"
    _infer_stub(stub2, journal="Unknown Journal Name")
    src2 = _source(root2)
    p2 = _cli("setup", "--source", str(src2), "--root", str(root2 / "root"),
              "--rounds", "1", "--judges", "1", "--journal", "Unknown Journal Name",
              "--no-build-profile",
              "--infer-agent-cmd", json.dumps([sys.executable, str(stub2)]),
              env=_env(tmp2))
    cfg2 = json.loads((root2 / "root" / "pipeline_config.json").read_text()) if p2.returncode == 0 else {}
    check("F21 pending setup records the deferred document-role fill",
          p2.returncode == 0 and (cfg2.get("venue_pending") or {}).get("fill_documents") is True,
          str(cfg2.get("venue_pending")))

    agent = json.dumps([sys.executable, str(PROFILE_STUB), str(GENERIC)])

    # F25: explicit invalid article type at the deferred build fails closed.
    root3 = scratch("fb1220_f25_")
    tmp3 = root3 / "tmp"
    tmp3.mkdir()
    p3 = _cli("setup", "--source", str(_source(root3)), "--root", str(root3 / "root"),
              "--rounds", "1", "--judges", "1", "--venue", "badvenue",
              "--article-type", "nonexistent", "--no-build-profile", env=_env(tmp3))
    check("F25 pending setup succeeds", p3.returncode == 0, (p3.stdout + p3.stderr)[-200:])
    ctx = pp.Ctx(root3 / "root")
    ctx.load(allow_legacy_pristine=True)
    code = None
    try:
        pp._ensure_pending_venue_built(ctx, SimpleNamespace(
            profile_agent_cmd=agent, profile_timeout=60,
            infer_agent_cmd=None, infer_timeout=10))
    except SystemExit as exc:
        code = exc.code
    check("F25 an invalid explicit pending article type dies with code 2",
          code == 2 and bool((ctx.cfg or {}).get("venue_pending")), str(code))

    # F26: the pending snapshot provenance points at the installed profile.
    root4 = scratch("fb1220_f26_")
    tmp4 = root4 / "tmp"
    tmp4.mkdir()
    p4 = _cli("setup", "--source", str(_source(root4)), "--root", str(root4 / "root"),
              "--rounds", "1", "--judges", "1", "--venue", "newvenue",
              "--article-type", "article", "--no-build-profile", env=_env(tmp4))
    check("F26 pending setup succeeds", p4.returncode == 0, (p4.stdout + p4.stderr)[-200:])
    ctx4 = pp.Ctx(root4 / "root")
    ctx4.load(allow_legacy_pristine=True)
    pp._ensure_pending_venue_built(ctx4, SimpleNamespace(
        profile_agent_cmd=agent, profile_timeout=60,
        infer_agent_cmd=None, infer_timeout=10))
    installed = root4 / "root" / "venue_profiles" / "newvenue.json"
    origin = str((ctx4.cfg.get("venue_profile") or {}).get("origin") or "")
    check("F26 pending snapshot names the installed profile, not the deleted temp store",
          installed.is_file() and str(installed) in origin and "paper-profile-build" not in origin,
          origin)

    # F27: documented hyphenated marker spelling is classified as legacy.
    stub3 = scratch("fb1220_f27_") / "infer_docs.py"
    _infer_stub(stub3, journal="Doc Journal", markers=[
        {"path": "main.md", "spelling": "AUTHOR-TO-COMPLETE", "count": 1},
        {"path": "main.md", "spelling": "AUTHOR_TO_COMPLETE", "count": 1},
        {"path": "main.md", "spelling": "TODO", "count": 1},
    ])
    src3 = scratch("fb1220_f27src_")
    write(src3 / "main.md", "# A\n\nText with AUTHOR-TO-COMPLETE: value\n")
    res = pp.infer_venue_selection(
        str(src3), [sys.executable, str(stub3)], timeout=60,
        fixed_venue=pp.load_venue_profile("generic"), fixed_journal="Doc Journal",
        want_documents=True, auto_journal=False, want_article_type=False,
        documents_only=True, write_audit="off")
    kinds = [m.get("spelling_class") for m in (res.get("marker_variants") or [])]
    check("F27 hyphenated marker is legacy, canonical stays canonical",
          res.get("ok") and kinds == ["legacy", "canonical", "other"], str(kinds))

    # F28: a setup failure after a successful build removes the temp store.
    root5 = scratch("fb1220_f28_")
    tmp5 = root5 / "tmp"
    tmp5.mkdir()
    p5 = _cli("setup", "--source", str(_source(root5)), "--root", str(root5 / "root"),
              "--rounds", "1", "--judges", "1", "--venue", "brandnewvenue",
              "--article-type", "nonexistent", "--profile-agent-cmd", agent,
              env=_env(tmp5))
    leaked = [d.name for d in tmp5.iterdir() if d.name.startswith("paper-profile-build")]
    check("F28 a failed setup after the build leaks no temp profile store",
          p5.returncode == 2 and leaked == [], f"rc={p5.returncode} leaked={leaked}")


# ----------------------------------------------------------------- F23/F24
def test_add_venue_layout_and_manual_publish():
    print("\n== F23/F24: legacy-layout auto audit; manual+agent-cmd publication ==")
    # F23: automatic audit normalizes a legacy root-layout add-venue staging.
    def fake_audit(session, rec, cmd, timeout, *a, **k):
        write(session / "AUDIT.json", json.dumps({"rows": [], "blocked": []}))
        return {"rc": 0, "dur": 0, "error": None}

    root = scratch("fb1220_f23_")
    sb = root / "wedger"
    sb.mkdir()
    profile = json.loads(GENERIC.read_text(encoding="utf-8"))
    profile.update({"id": "wedger", "label": "Wedger"})
    write(sb / "wedger.json", json.dumps(profile))
    write(sb / "README.md", "row")
    # R02: the real staging carries the completion marker in the same root.
    write(sb / "_pipeline_done.json",
          json.dumps({"stage": "add-venue", "status": "complete", "error": None}))
    try:
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_audit):
            result = pp.audit_write_output(
                sb, {"id": "add-venue_wedger", "kind": "add-venue", "round": 0,
                     "write_audit": "on"}, ["stub"], 10)
        ok, err = result.get("status") == "done" and (sb / "store" / "wedger.json").is_file(), ""
    except Exception as exc:                                      # noqa: BLE001
        ok, err = False, f"{type(exc).__name__}: {exc}"
    check("F23 legacy add-venue staging audits and normalizes its store", ok, err)

    # R02: the legacy normalizer itself ignores the marker as a profile.
    root_h = scratch("fb1220_f23_helper_")
    sb_h = root_h / "wedger2"
    sb_h.mkdir()
    write(sb_h / "wedger2.json", json.dumps(dict(profile, id="wedger2")))
    write(sb_h / "_pipeline_done.json",
          json.dumps({"stage": "add-venue", "status": "complete", "error": None}))
    try:
        pp._quality_legacy_venue_artifact(sb_h)
        helper_ok = (sb_h / "store" / "wedger2.json").is_file()
        helper_err = ""
    except Exception as exc:                                      # noqa: BLE001
        helper_ok, helper_err = False, f"{type(exc).__name__}: {exc}"
    check("R02 the legacy normalizer ignores the completion marker as a profile",
          helper_ok, helper_err)

    # F24: manual add-venue publication accepts an explicit --agent-cmd auditor.
    root2 = scratch("fb1220_f24_")
    store = root2 / "profiles"
    sb2 = root2 / "sb"
    sb2.mkdir()
    write(sb2 / "store" / "manualvenue.json", json.dumps(
        dict(profile, id="manualvenue", label="Manual Venue")))
    args = SimpleNamespace(
        venue="manualvenue", profiles_dir=str(store), publish_only=True,
        from_sandbox=str(sb2), journal=None, article_type=None, no_download=True,
        agent="manual", agent_cmd=json.dumps(["/bin/true"]), timeout=30,
        root=None, retries=0, retry_backoff=0, retry_backoff_max=0,
        add_venue_audit="on", force_rebuild_profile=False)
    out = io.StringIO()
    code = 0
    try:
        with mock.patch.object(pp, "_execute_attempt_raw", side_effect=fake_audit), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            pp.cmd_add_venue(args)
    except SystemExit as exc:
        code = int(exc.code or 0)
    check("F24 manual add-venue publication with --agent-cmd succeeds",
          code == 0 and (store / "manualvenue.json").is_file(),
          f"code={code} out={out.getvalue()[-200:]}")


# ----------------------------------------------------------------- F29/F30/F31/F32
def test_manual_todo_reconciliation():
    print("\n== F29/F30/F31/F32: donor collisions, identity, table selection, dedup ==")
    A1, A2, A3 = pp.MANUAL_ACTIONS
    root = scratch("fb1220_f29_")
    pkg = root / "pkg"
    write(pkg / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-001 | minor | {A3} | Base item |\n"))
    d1, d2 = root / "d1", root / "d2"
    write(d1 / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A3} | Desc one |\n"))
    write(d2 / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A3} | Desc two |\n"))
    rep = pp.reconcile_donor_manual_collisions(
        pkg, {"a": d1, "b": d2}, [], mode="readme")
    check("F29 empty base still reconciles donor collisions",
          len(rep["collisions"]) == 1 and len(rep["added"]) == 2,
          f"collisions={rep['collisions']} added={rep['added']}")

    # F30: same id + same description but different author actions are distinct.
    pkg2 = root / "pkg2"
    write(pkg2 / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-001 | minor | {A3} | Base |\n"))
    e1, e2 = root / "e1", root / "e2"
    write(e1 / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A1} | Same desc |\n"))
    write(e2 / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A2} | Same desc |\n"))
    rep2 = pp.reconcile_donor_manual_collisions(
        pkg2, {"a": e1, "b": e2}, [{"id": "T-001"}], mode="readme")
    check("F30 different author actions on one description are distinct collisions",
          len(rep2["collisions"]) == 1 and len(rep2["added"]) == 2,
          f"collisions={rep2['collisions']} added={rep2['added']}")

    # F31: merge and replace target the FIRST classified table consistently.
    text = ("# T\n\n| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n"
            f"| T-001 | minor | {A3} | one |\n\n"
            "| TODO item ID | importance | author action | description |\n"
            "|---|---|---|---|\n"
            f"| T-002 | minor | {A3} | two |\n")
    newrow = {"id": "T-003", "importance": "minor", "action": A3,
              "description": "three"}
    merged = pp._merge_manual_todo_rows(text, [newrow])
    replaced = pp._replace_manual_todo_table(text, [newrow])
    check("F31 merge appends to the same (first) table replace rewrites",
          merged.find("T-003") < merged.find("T-002")
          and replaced.find("T-003") < replaced.find("T-002"),
          f"merged_pos={merged.find('T-003')}/{merged.find('T-002')}")

    # F32: same id/description with different actions survives per-file dedup.
    dd = root / "dd"
    write(dd / "README-AUTHOR-TO-COMPLETE.md",
          table(f"| T-052 | minor | {A1} | Same desc |\n"))
    write(dd / "MANUAL_STEPS.md",
          table(f"| T-052 | minor | {A2} | Same desc |\n"))
    rows = pp.manual_todo_rows_from_dir(dd, mode="readme")
    check("F32 manual_todo_rows_from_dir keeps distinct author actions",
          len(rows) == 2 and len({r.get("action") for r in rows}) == 2, str(rows))


# ----------------------------------------------------------------- F34/F35/F37
def test_docs_and_comments():
    print("\n== F34/F35/F37: README defaults, stage-map path, setup config comments ==")
    readme = (WS / "README.md").read_text(encoding="utf-8")
    check("F34 README no longer claims concern/response audits are on by default",
          "the concern audit/repair and the response audit/repair are enabled by default"
          not in readme
          and "| `response_audit` |" in readme
          and "**off by default**" in next(
              line for line in readme.splitlines() if line.startswith("| `response_audit` |")))
    parser = pp.build_parser()
    parsed = parser.parse_args(["setup", "--source", "x"])
    check("F34 parser keeps concern_audit/response_audit off by default",
          parsed.concern_audit == "off" and parsed.response_audit == "off",
          f"{parsed.concern_audit}/{parsed.response_audit}")

    stages = (WS / "docs/agent-stages.html").read_text(encoding="utf-8")
    check("F35 the stage map advertises the code's cold-start findings path",
          pp.COLD_START_FINDINGS_REL in stages
          and "`cold_start_review/findings.json`" not in stages,
          pp.COLD_START_FINDINGS_REL)

    p09 = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    check("F37 setup comments state the actual default-off audit policy",
          "the audit is ON by default" not in p09
          and "Each default is ON" not in p09
          and "Both are OFF by default" in p09)


def main() -> int:
    for test in (test_p25_p08_repair_checks,
                 test_p25_audit_recheck_and_counts,
                 test_seed_pin_parity_and_disposition_skeletons,
                 test_shipped_default_profile,
                 test_mandate_and_profile_build_audit_flag,
                 test_pending_setup_and_profile_build,
                 test_add_venue_layout_and_manual_publish,
                 test_manual_todo_reconciliation,
                 test_docs_and_comments):
        try:
            test()
        except Exception as exc:                                  # noqa: BLE001
            check(f"{test.__name__} raised", False, f"{type(exc).__name__}: {exc}")
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("ALL 2026-12-20 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
