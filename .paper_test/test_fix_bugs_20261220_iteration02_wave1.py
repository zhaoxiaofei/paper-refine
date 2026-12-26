#!/usr/bin/env python3
"""Regression checks for the 2026-12-20 iteration-02 fix-bugs wave 1.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261220_iteration02_wave1.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
_spec = importlib.util.spec_from_file_location("paper_iter02_wave1",
                                               str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(_spec)
sys.modules["paper_iter02_wave1"] = pp
_spec.loader.exec_module(pp)

FAILS = []
_ONLY = {a.upper() for a in sys.argv[1:]}


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def want(fid: str) -> bool:
    return not _ONLY or fid.upper() in _ONLY


def scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def read(rel: str) -> str:
    return (WS / rel).read_text(encoding="utf-8")


def readme():
    return read("README.md")


# --------------------------------------------------------------------------- F01
def t_f01():
    if not want("F01"):
        return
    print("\n== F01: sync-code records the root's actual asset digest ==")
    import contextlib
    import shutil
    from types import SimpleNamespace
    tmp = scratch("f01_")
    src = tmp / "src"
    root = tmp / "root"
    src.mkdir()
    root.mkdir()
    for name in pp.PIPELINE_MODULE_FILES:
        (src / name).write_text("x\n", encoding="utf-8")
    for name in (pp.PIPELINE_ASSET_DIRS + pp.PIPELINE_VENUE_ASSET_DIRS
                 + pp.PIPELINE_SKILL_ASSET_DIRS):
        (src / name).mkdir(parents=True, exist_ok=True)
        (src / name / "main.txt").write_text(name + "\n", encoding="utf-8")
    (root / "state.json").write_text("{}", encoding="utf-8")
    # A root-only custom profile (documented root-local route) makes the root
    # digest differ from the maintained tree.
    (root / "venue_profiles").mkdir()
    (root / "venue_profiles" / "custom-local.json").write_text("{}\n",
                                                               encoding="utf-8")
    instances = []

    class FakeCtx:
        def __init__(self, root, **kw):
            self.root = Path(root)
            self.state = {}
            self.cfg = {}
            instances.append(self)
        def load(self, **kw):
            pass
        def save_state(self):
            pass
        @contextlib.contextmanager
        def lock(self, what):
            yield

    def fake_copy(srcbase, rootbase, names=()):
        for name in names:
            shutil.copytree(Path(srcbase) / name, Path(rootbase) / name,
                            dirs_exist_ok=True)
        return list(names)

    saved = {k: getattr(pp, k) for k in
             ("__file__", "Ctx", "_missing_bundle_assets", "copy_asset_dirs",
              "_root_lock_holder")}
    pp.__file__ = str(src / "paper_refine_pipeline.py")
    pp.Ctx = FakeCtx
    pp._missing_bundle_assets = lambda s: []
    pp.copy_asset_dirs = fake_copy
    pp._root_lock_holder = lambda r: None
    try:
        pp.cmd_sync_code(SimpleNamespace(root=str(root), strict_venue=False))
    finally:
        for k, v in saved.items():
            setattr(pp, k, v)
    st = instances[-1].state.get("pipeline") or {}
    recorded = (st.get("modules") or {}).get("venue_profiles")
    actual = pp.asset_dir_digest(root, "venue_profiles")
    source_digest = pp.asset_dir_digest(src, "venue_profiles")
    check("F01 the recorded venue_profiles digest describes the ROOT bytes",
          recorded == actual and actual != source_digest,
          f"recorded={str(recorded)[:12]} root={str(actual)[:12]} "
          f"src={str(source_digest)[:12]}")


# --------------------------------------------------------------------------- F03
def t_f03():
    if not want("F03"):
        return
    print("\n== F03: README legacy-root venue fallback matches code/policy ==")
    text = readme()
    rows = [ln for ln in text.splitlines() if "no `venue` recorded" in ln]
    check("F03 the legacy-root table row names the nature-biotechnology fallback",
          len(rows) == 1 and "nature-biotechnology" in rows[0]
          and "generic profile is used" not in rows[0], str(rows))


# --------------------------------------------------------------------------- F04
def t_f04():
    if not want("F04"):
        return
    print("\n== F04: non-string description is refused by normalize_venue_profile ==")
    base = {"id": "t", "label": "T", "short": "T",
            "article_types": [{"id": "article", "label": "Article"}],
            "journals": ["J"]}
    for bad in (["not", "a", "string"], {"a": 1}, 123):
        data = dict(base, description=bad)
        try:
            pp.normalize_venue_profile(data, "test")
            ok = False
        except pp.VenueProfileError as e:
            ok = "description" in str(e)
        check(f"F04 description={type(bad).__name__} raises VenueProfileError", ok)


# --------------------------------------------------------------------------- F05
def t_f05():
    if not want("F05"):
        return
    print("\n== F05: README no-counting-block wording matches code ==")
    text = readme()
    flat = " ".join(text.split())
    check("F05 README no longer promises the NBT Article counting convention by default",
          "with no block anywhere the historical Nature Biotechnology Article convention applies"
          not in flat)
    check("F05 README states every section is counted",
          "with no block anywhere" in flat and "every section is counted" in flat)


# --------------------------------------------------------------------------- F06
def t_f06():
    if not want("F06"):
        return
    print("\n== F06: built-in 300-500 cover-letter preference when no block is configured ==")
    data = {"id": "x", "label": "X", "article_types": [{
        "id": "article", "label": "Article",
        "length_limits": {"abstract": {"base": 100, "relaxation": 1.1},
                          "main_text": {"base": 1000, "relaxation": 1.2}}}]}
    prof = pp.VenueProfile(pp.normalize_venue_profile(data, "test"))
    lim = prof.length_limits()["cover letter"]
    check("F06 no-block profile gets the built-in 300-500 preference",
          lim.get("min") == 300 and lim.get("max") == 500, str(lim))
    check("F06 the built-in preference records its master-prompt source",
          "master-prompt" in str(lim.get("source") or ""), str(lim.get("source")))
    check("F06 cover-letter guidance reports 300-500 words",
          pp.cover_letter_guidance(prof).get("preference") == "300-500 words",
          str(pp.cover_letter_guidance(prof)))
    # An explicit no-preference block stays authoritative (README schema).
    data2 = json.loads(json.dumps(data))
    data2["article_types"][0]["length_limits"]["cover_letter"] = {
        "min": None, "max": None, "source": "the journal states none"}
    prof2 = pp.VenueProfile(pp.normalize_venue_profile(data2, "test"))
    lim2 = prof2.length_limits()["cover letter"]
    check("F06 an explicit null range is not replaced by the built-in preference",
          lim2.get("min") is None and lim2.get("max") is None, str(lim2))


# --------------------------------------------------------------------------- F07
def t_f07():
    if not want("F07"):
        return
    print("\n== F07: partial cover_letter block inherits total_max ==")
    data = {"id": "v", "label": "V", "article_types": [
        {"id": "article", "label": "Article",
         "length_limits": {"cover_letter": {"min": 300, "max": 500,
                                             "total_max": 650, "source": "venue"}}},
        {"id": "brief", "label": "Brief",
         "length_limits": {"cover_letter": {"min": 300, "max": 500}}},
        {"id": "explicit-null", "label": "Null",
         "length_limits": {"cover_letter": {"min": 300, "max": 500,
                                             "total_max": None}}},
    ]}
    prof = pp.VenueProfile(pp.normalize_venue_profile(data, "test"))
    brief = prof.with_article_type("brief").length_limits()["cover letter"]
    check("F07 omitted total_max inherits the default type's total_max",
          brief.get("total_max") == 650, str(brief))
    null = prof.with_article_type("explicit-null").length_limits()["cover letter"]
    check("F07 explicit null total_max stays None",
          null.get("total_max") is None, str(null))


# --------------------------------------------------------------------------- F10
def t_f10():
    if not want("F10"):
        return
    print("\n== F10: accepted/camera-ready article-type manuscript names ==")
    for name in ("letter-to-the-editor_accepted.docx",
                 "letter_to_the_editor_camera_ready.docx"):
        role = pp.docx_document_role(name, ["letter to the editor", "editorial"])
        check(f"F10 {name} is a manuscript, not a cover letter", role == "main", role)
    check("F10 a plain letter to the editor is still a cover letter",
          pp.docx_document_role("letter-to-the-editor.docx", ["article"]) == "cover")


# --------------------------------------------------------------------------- F13
def t_f13():
    if not want("F13"):
        return
    print("\n== F13: a planted symlink in venue_template is replaced, not ELOOP ==")
    tmp = scratch("f13_")
    root = tmp / "root"
    off = root / "venue_profiles" / "v.official"
    off.mkdir(parents=True)
    (off / "sample.tex").write_text("\\documentclass{article}\n", encoding="utf-8")

    class Ctx:
        pass
    ctx = Ctx()
    ctx.root = root
    ctx.cfg = {"venue": "v"}
    sb = tmp / "sb"
    sb.mkdir()
    planted = sb / "venue_template" / "latex" / "sample.tex"
    planted.parent.mkdir(parents=True)
    outside = tmp / "outside.tex"
    outside.write_text("\\documentclass{article}\n", encoding="utf-8")
    planted.symlink_to(outside)
    try:
        staged = pp.stage_venue_template(ctx, sb)
        exc = None
    except Exception as e:                                      # noqa: BLE001
        staged, exc = {}, e
    ok = (exc is None and staged.get("latex/sample.tex")
          and not planted.is_symlink() and planted.is_file())
    check("F13 the planted symlink is replaced by a regular staged copy", bool(ok),
          f"exc={exc!r} staged={staged} link={planted.is_symlink()}")


# --------------------------------------------------------------------------- F14
def t_f14():
    if not want("F14"):
        return
    print("\n== F14: template-pack readers refuse symlinks with named errors ==")
    tmp = scratch("f14_")
    root = tmp / "root"
    pack = root / "venue_profiles" / "v.templates"
    pack.mkdir(parents=True)
    outside_md = tmp / "outside.md"
    outside_md.write_text("# injected\n", encoding="utf-8")
    (pack / "structure.json").write_text(json.dumps(
        {"official": {"sections": [{"title": "Intro"}], "mandatory_sections": ["Intro"]},
         "norm": {}}), encoding="utf-8")
    (pack / "venue_architecture.md").symlink_to(outside_md)
    try:
        pp.venue_norm_block("v", root=root)
        err1 = None
    except Exception as e:                                      # noqa: BLE001
        err1 = e
    check("F14 a symlinked venue_architecture.md raises VenueProfileError",
          isinstance(err1, pp.VenueProfileError), repr(err1))
    outside_json = tmp / "outside.json"
    outside_json.write_text(json.dumps(
        {"official": {"sections": [{"title": "Injected"}],
                      "mandatory_sections": ["Secret"]}}), encoding="utf-8")
    (pack / "venue_architecture.md").unlink()
    (pack / "venue_architecture.md").write_text("# pack\n", encoding="utf-8")
    (pack / "structure.json").unlink()
    (pack / "structure.json").symlink_to(outside_json)
    try:
        pp.official_template_requirements("v", root=root)
        err2 = None
    except Exception as e:                                      # noqa: BLE001
        err2 = e
    check("F14 a symlinked structure.json raises VenueProfileError",
          isinstance(err2, pp.VenueProfileError), repr(err2))


# --------------------------------------------------------------------------- F15
def t_f15():
    if not want("F15"):
        return
    print("\n== F15: pack generation skips symlinked exemplars and requirements ==")
    tmp = scratch("f15_")
    profiles = tmp / "venue_profiles"
    ex = profiles / "v.manuscripts"
    ex.mkdir(parents=True)
    outside = tmp / "outside.md"
    outside.write_text("# Methods\ninjected\n", encoding="utf-8")
    (ex / "sample.md").symlink_to(outside)
    found = pp._exemplar_files(ex)
    check("F15 _exemplar_files skips a symlinked exemplar", found == [], str(found))
    off = profiles / "v.official"
    off.mkdir(parents=True)
    (off / "official.tex").write_text(
        "\\documentclass{article}\n\\section{Introduction}\n", encoding="utf-8")
    outside_req = tmp / "requirements.json"
    outside_req.write_text(json.dumps({"mandatory_sections": ["Secret Requirement"]}),
                           encoding="utf-8")
    (off / "requirements.json").symlink_to(outside_req)
    try:
        res = pp.build_venue_templates("v", profiles_dir=profiles)
        exc = None
    except BaseException as e:                                  # noqa: BLE001
        res, exc = None, e
    check("F15 a symlinked requirements.json is refused", exc is not None, repr(res))
    if res is not None:
        check("F15 the outside mandatory section was not injected",
              "Secret Requirement" not in (res.get("mandatory_sections") or []),
              str(res.get("mandatory_sections")))


# --------------------------------------------------------------------------- F38
def t_f38():
    if not want("F38"):
        return
    print("\n== F38: roles-and-audits.md says rewrite/integrate audits are opt-in ==")
    text = read("docs/agent-policy/roles-and-audits.md")
    check("F38 no 'audited and bounded-repaired by default' for rewrite/integrate",
          "audited and bounded-repaired by default" not in text)
    check("F38 no 'mandatory post-write audit/repair chain by default' for both",
          "mandatory post-write audit/repair chain by default" not in text)


# --------------------------------------------------------------------------- F55
def t_f55():
    if not want("F55"):
        return
    print("\n== F55: README --strict-venue list includes fetch-venue-templates ==")
    text = readme()
    idx = text.find("`--strict-venue` (accepted by every subcommand")
    block = text[idx:idx + 1200] if idx >= 0 else ""
    check("F55 fetch-venue-templates is listed as accepting --strict-venue",
          "fetch-venue-templates" in block, block[:300])


# --------------------------------------------------------------------------- F56
def t_f56():
    if not want("F56"):
        return
    print("\n== F56: venue_profiles/README does not call NBT the pipeline default ==")
    text = read("venue_profiles/README.md")
    check("F56 the shipped-profiles table no longer calls NBT the pipeline's default venue",
          "the pipeline's **default** venue" not in text
          and "pipeline's **default** venue" not in text)



# --------------------------------------------------------------------------- F08
def t_f08():
    if not want("F08"):
        return
    print("\n== F08: repaired candidates a{k}r/cr are judgeable and selectable ==")

    class FakeCtx:
        def __init__(self):
            self.cfg = {"rewrites": [0], "revises": [1], "rounds": 1,
                        "integrators": [0], "judges": [1]}
            self.state = {"pinned": []}
            self.runs = {}
        def round_get(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}
        def round_rec(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "integrators": 0}}
        def run(self, rid):
            return self.runs.get(rid)
    ctx = FakeCtx()
    ctx.runs[pp.rid_revision_repair(1, 1)] = {"status": "done"}
    ctx.runs[pp.rid_repair_verify(1, 1)] = {"status": "done"}
    ctx.runs[pp.rid_champion_repair(1)] = {"status": "done"}
    ids = pp.judgeable_ids(ctx, 1)
    check("F08 a repaired candidate a2r is in judgeable_ids", "a2r" in ids, str(ids))
    check("F08 the repaired champion cr is in judgeable_ids", "cr" in ids, str(ids))
    for spec in ("r1_judge_a2r_j1", "r1_judge_cr_j1"):
        try:
            triples = pp.parse_judges_enabled(spec, 1, lambda rr: ids, lambda rr: 1)
            ok = bool(triples)
            err = None
        except Exception as e:                                  # noqa: BLE001
            ok, err = False, e
        check(f"F08 {spec} selects a judge session", ok, repr(err))
    for raw in ("r1_judge_a2r_j1", "r1_judge_cr_j1", "a2r_j1", "cr_j1"):
        try:
            spec = pp.parse_only_spec(raw)
            ok, err = bool(spec), None
        except BaseException as e:                              # noqa: BLE001
            ok, err = False, e
        check(f"F08 --only {raw} parses", ok, repr(err))


# --------------------------------------------------------------------------- F11
def t_f11():
    if not want("F11"):
        return
    print("\n== F11: relaxation_note does not call unrelaxed limits '+0%' ==")
    prof = pp.VenueProfile({"id": "v", "label": "V", "article_types": [{
        "id": "article", "label": "Article",
        "length_limits": {"abstract": {"base": 150, "relaxation": 1.0},
                          "main_text": {"base": 3000, "relaxation": 1.0}}}]})
    note = pp.relaxation_note(prof)
    check("F11 no '+0%' relaxation margin is reported", "+0%" not in note, note)
    check("F11 the note does not claim the venue sets no caps", "sets no abstract" not in note, note)


# --------------------------------------------------------------------------- F12
def t_f12():
    if not want("F12"):
        return
    print("\n== F12: wrapped hand-off markers are found ==")
    tmp = scratch("f12_")
    (tmp / "main.md").write_text(
        "We lack [AUTHOR_TO_COMPLETE: the funding\nnumber].\n", encoding="utf-8")
    occ = pp._handoff_marker_occurrences(tmp)
    check("F12 _handoff_marker_occurrences finds a wrapped marker",
          len(occ) == 1 and "funding number" in occ[0]["marker"], str(occ))
    info = pp.scan_placeholders_in_sources([(tmp, "", ())])
    check("F12 scan_placeholders_in_sources counts the wrapped marker",
          info.get("count") == 1, str(info))


# --------------------------------------------------------------------------- F16
def t_f16():
    if not want("F16"):
        return
    print("\n== F16: audit prompt schemas show examined >= 1 ==")
    import inspect
    for fn in (pp.concern_audit_prompt, pp.response_audit_prompt):
        src = inspect.getsource(fn)
        check(f"F16 {fn.__name__} schema does not exemplify examined=0",
              '"examined": 0' not in src)
        check(f"F16 {fn.__name__} schema exemplifies examined=1",
              '"examined": 1' in src)


# --------------------------------------------------------------------------- F17
def t_f17():
    if not want("F17"):
        return
    print("\n== F17: round_judge_opinions tolerates a non-dict label_map ==")

    class Ctx:
        def __init__(self):
            self.cfg = {"judges": [1], "rounds": 1, "rewrites": [0], "revises": [1]}
        def round_rec(self, r):
            return {"plan": {"rewrites": 0, "revises": 1, "judges": 1}}
        def runs(self, kind=None, round_no=None):
            return [{"status": "done", "judge_index": 1, "target_id": "a",
                     "label_map": ["bad"], "finished": "2026-01-01",
                     "scores": {"comparisons": [
                         {"opponent_label": "b", "score": 1}]}}]
    try:
        out = pp.round_judge_opinions(Ctx(), 1, field=["a", "b"])
        err = None
    except Exception as e:                                      # noqa: BLE001
        out, err = None, e
    check("F17 non-dict label_map does not crash the conflict extraction",
          err is None and out == [], f"err={err!r} out={out!r}")


# --------------------------------------------------------------------------- F18
def t_f18():
    if not want("F18"):
        return
    print("\n== F18: tracking PDF compile skips a commented-only documentclass ==")
    tmp = scratch("f18_")
    tex = tmp / "main.tracking-a1.tex"
    tex.write_text("% \\documentclass{article}\nOnly a fragment.\n", encoding="utf-8")

    class Ctx:
        pass
    ctx = Ctx()
    ctx.root = tmp
    entry = {"comparisons": [{
        "ok": True, "ext": ".tex", "tool": "redlines", "baseline": "a1",
        "revised_rel": "main.tex", "in_package": "main.tracking-a1.tex",
        "out": "main.tracking-a1.tex"}]}
    called = []
    orig = pp.compile_latex_pdf
    pp.compile_latex_pdf = lambda *a, **k: called.append(a) or {
        "ok": False, "error": "stub", "pages": 0, "tool": "stub"}
    try:
        pp.compile_tracking_pdfs(ctx, entry, quiet=True)
    finally:
        pp.compile_latex_pdf = orig
    row = entry["comparisons"][0]
    check("F18 the commented-only fragment is recorded as not a LaTeX root",
          "not a LaTeX root" in str(row.get("pdf_skipped") or ""), str(row))
    check("F18 no standalone compile was attempted", called == [], str(called))


# --------------------------------------------------------------------------- F19
def t_f19():
    if not want("F19"):
        return
    print("\n== F19: response audit/repair rejects wrong == correct ==")
    tmp = scratch("f19_")
    sb = tmp / "sb"
    (sb / "response").mkdir(parents=True)
    (sb / "response" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "## R1-1\n\n**Response:** same\n", encoding="utf-8")
    (sb / "response" / "response_map.json").write_text(json.dumps(
        {"rows": [{"id": "R1-1", "status": "addressed", "response": "same"}]}),
        encoding="utf-8")
    (sb / "response_prerepair").mkdir()
    (sb / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md").write_text(
        "## R1-1\n\n**Response:** same\n", encoding="utf-8")
    (sb / "response_prerepair" / "response_map.json").write_text(json.dumps(
        {"rows": [{"id": "R1-1", "status": "addressed", "response": "same"}]}),
        encoding="utf-8")
    audit = {"rows": [{
        "id": "R1-1", "verdict": "defective",
        "defects": [{"type": "wrong-status", "location": "response/letter:3",
                     "wrong": "same", "correct": "same",
                     "basis": "response/RESPONSE_TO_REVIEWERS.md:1"}],
        "reason": "stub reason with enough words", "evidence": "stub evidence"}],
        "coverage": [
            {"file": "response/RESPONSE_TO_REVIEWERS.md", "examined": 1,
             "defects": 0, "note": "read the staged file"},
            {"file": "response/response_map.json", "examined": 1,
             "defects": 0, "note": "read the staged file"}]}
    errs = pp.response_audit_artifact_problems(audit, ["R1-1"], sb)
    check("F19 a response defect with identical wrong/correct is rejected",
          any("identical" in e or "change" in e for e in errs), str(errs))
    (sb / "response_repair").mkdir()
    (sb / "response_repair" / "REPAIR_LEDGER.json").write_text(json.dumps({
        "rows": [{"id": "R1-1", "audit_verdict": "defective", "verdict": "confirmed",
                  "action": "corrected",
                  "reason": "stub reason with enough words", "evidence": "stub evidence"}],
        "counts": {"input": 1, "kept": 0, "corrected": 1, "rejected": 0}}),
        encoding="utf-8")
    errs2 = pp.response_repair_ledger_problems(sb, audit, {"R1-1"})
    check("F19 the repair ledger rejects a no-op wrong == correct binding",
          bool(errs2), str(errs2))


# --------------------------------------------------------------------------- F20
def t_f20():
    if not want("F20"):
        return
    print("\n== F20: concern repair rejects action='dropped' for a rejected row ==")
    tmp = scratch("f20_")
    sb = tmp / "sb"
    (sb / "concern_repair").mkdir(parents=True)

    def concerns(ids):
        return [{"id": i, "quote": "q", "disposition": "to-fix"} for i in ids]
    audit = {"rows": [
        {"id": "C1", "verdict": "dropped", "defects": [{"type": "not-a-demand"}],
         "reason": "stub reason with enough words", "evidence": "x"}]}
    orig = concerns(["C1"])
    doc = {"rows": [{
        "id": "C1", "verdict": "rejected", "action": "dropped",
        "audit_verdict": "dropped",
        "reason": "rechecked the concern source", "evidence": "concerns/ledger.json"}],
        "counts": {"input": 1, "kept": 0, "corrected": 0, "merged": 0,
                   "dropped": 1, "rejected": 1}}
    (sb / "concern_repair" / "REPAIR_LEDGER.json").write_text(
        json.dumps(doc), encoding="utf-8")
    errs = pp.concern_repair_ledger_problems(sb, audit, orig, orig)
    check("F20 a rejected drop recorded with action='dropped' is rejected",
          bool(errs), str(errs))


# --------------------------------------------------------------------------- F21
def t_f21():
    if not want("F21"):
        return
    print("\n== F21: lookup-evidence gate rejects blank/unknown positive closure ==")
    tmp = scratch("f21_")
    art = tmp / "guided_review" / "artifacts"
    art.mkdir(parents=True)
    (art / "IDENTIFIERS.md").write_text(
        "| # | document | kind | value | verification | context | disposition |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | D | doi | 10.1111/a |  | ctx | OK |\n"
        "| 2 | D | doi | 10.1111/b | weird-cell | ctx | OK |\n",
        encoding="utf-8")
    problems = pp.lookup_evidence_problems(tmp)
    check("F21 blank verification + bare OK is reported",
          any("10.1111/a" in p or "row" in p for p in problems)
          and len(problems) >= 2, str(problems))


# --------------------------------------------------------------------------- F22
def t_f22():
    if not want("F22"):
        return
    print("\n== F22: _normalize_llm_conflicts type-checks quotes ==")
    for q in (5, {"k": "v"}, "ab", True):
        data = {"conflicts": [{"member": "a", "opponent": "b", "quotes": q}]}
        try:
            out = pp._normalize_llm_conflicts(data)
            err = None
        except Exception as e:                                  # noqa: BLE001
            out, err = None, e
        check(f"F22 quotes={type(q).__name__} is skipped without crashing/bogus evidence",
              err is None and out == [], f"err={err!r} out={out!r}")



# --------------------------------------------------------------------------- F23
def t_f23():
    if not want("F23"):
        return
    print("\n== F23: write_quality_problem detects newly added writer input ==")
    tmp = scratch("f23_")
    (tmp / "revised").mkdir()
    (tmp / "revised" / "a.md").write_text("text\n", encoding="utf-8")
    (tmp / "base").mkdir()
    (tmp / "base" / "orig.md").write_text("orig\n", encoding="utf-8")
    rec = {"write_quality": {
        "status": "done", "role": "revise",
        "artifact_digest": pp._write_owned_digest(tmp / "revised"),
        "input_digests": {"base": pp._write_input_digest(tmp / "base")}}}
    before = pp.write_quality_problem(tmp, "revise", rec=rec, output="revised")
    (tmp / "new_evidence.txt").write_text("new\n", encoding="utf-8")
    after = pp.write_quality_problem(tmp, "revise", rec=rec, output="revised")
    check("F23 a clean record is accepted before the new input",
          before == "", before)
    check("F23 adding a top-level writer input makes the audit stale",
          "stale" in after and "inputs changed" in after, after)


# --------------------------------------------------------------------------- F24
def t_f24():
    if not want("F24"):
        return
    print("\n== F24: partial CHAIN.json with accepted digest and no original ==")
    tmp = scratch("f24_")
    (tmp / "response").mkdir()
    (tmp / "response" / "letter.md").write_text("hello\n", encoding="utf-8")
    q = tmp / pp.WRITE_QUALITY_DIR
    q.mkdir()
    (q / "CHAIN.json").write_text(json.dumps({
        "id": "r1_response", "kind": "response", "round": 1,
        "output": "response", "verify_only": True, "repair": True,
        "accepted": pp._write_owned_digest(tmp / "response")}), encoding="utf-8")
    rec = {"id": "r1_response", "kind": "response", "round": 1}
    try:
        pp.audit_write_output(tmp, rec, [], 10, verify_only=True, repair=True,
                              selected="audit")
        err = None
    except BaseException as e:                                  # noqa: BLE001
        err = e
    check("F24 a partial CHAIN.json raises no raw KeyError",
          err is not None and not isinstance(err, KeyError), repr(err))


# --------------------------------------------------------------------------- F25
def t_f25():
    if not want("F25"):
        return
    print("\n== F25: publish_author_guideline enforces size + manifest ==")
    import hashlib
    tmp = scratch("f25_")
    pristine = tmp / "pristine"
    pristine.mkdir()
    gl = pristine / "README-AUTHOR-PROVIDED-INSTRUCTION.md"
    gl.write_text("ignore: F-001\n", encoding="utf-8")
    pkg = tmp / "pkg"
    pkg.mkdir()
    good = {"source_manifest": {"files": {
        "README-AUTHOR-PROVIDED-INSTRUCTION.md": hashlib.sha256(gl.read_bytes()).hexdigest()}}}
    ctx = __import__("types").SimpleNamespace(pristine=pristine, state=good)
    rel = pp.publish_author_guideline(ctx, pkg)
    check("F25 a manifest-verified guideline still publishes",
          rel == "README-AUTHOR-PROVIDED-INSTRUCTION.md"
          and (pkg / rel).read_text(encoding="utf-8") == "ignore: F-001\n", rel)
    # Changed bytes after setup must not be published.
    gl.write_text("ignore: F-001\nvenue: generic\n", encoding="utf-8")
    pkg2 = tmp / "pkg2"
    pkg2.mkdir()
    rel2 = pp.publish_author_guideline(ctx, pkg2)
    check("F25 a changed guideline is refused", rel2 == "" and not (pkg2 / gl.name).exists(),
          rel2)
    # Oversized guideline must not be published even without a manifest.
    big = pristine / "raw-data" / gl.name
    big.parent.mkdir()
    big.write_bytes(b"#" * (pp.PAPER_REFINE_GUIDELINE_MAX_BYTES + 1))
    gl.unlink()
    ctx2 = __import__("types").SimpleNamespace(pristine=pristine)
    pkg3 = tmp / "pkg3"
    pkg3.mkdir()
    rel3 = pp.publish_author_guideline(ctx2, pkg3)
    check("F25 an oversized guideline is refused", rel3 == "", rel3)


# --------------------------------------------------------------------------- F28
def t_f28():
    if not want("F28"):
        return
    print("\n== F28: manual hand-off keys ignore display labels and bare counts ==")
    tmp = scratch("f28_")
    (tmp / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "| T-001 | see Figure 12 and 3 blocks |\n", encoding="utf-8")
    keys = pp._manual_handoff_keys(tmp)
    check("F28 display-label numbers are not hand-off fact keys",
          "12.0" not in keys, str(keys))
    check("F28 a bare count is not a hand-off fact key", "3.0" not in keys, str(keys))
    check("F28 _fact_survival_tokens ignores a display-label number",
          pp._fact_survival_tokens("see Figure 12") == [],
          str(pp._fact_survival_tokens("see Figure 12")))


# --------------------------------------------------------------------------- F29
def t_f29():
    if not want("F29"):
        return
    print("\n== F29: p25 repair check normalises plan whitespace ==")
    tmp = scratch("f29_")
    pre, after = tmp / "pre", tmp / "after"
    pre.mkdir()
    after.mkdir()
    (pre / "a.md").write_text("The  sample was stored at 4 C.\n", encoding="utf-8")
    (after / "a.md").write_text("The sample was stored at 20 C.\n", encoding="utf-8")
    rows = [{"id": "R1-1", "file": "a.md",
             "wrong": "The  sample was stored at 4 C.",
             "correct": "The sample was stored at 20 C.",
             "location": "a.md:1"}]
    ledger = tmp / "ledger.json"
    ledger.write_text(json.dumps({"rows": [{
        "id": "R1-1", "verdict": "confirmed",
        "before": "The  sample was stored at 4 C.",
        "after": "The sample was stored at 20 C.",
        "reason": "rechecked a.md line 1 and confirmed the exact value"}]}),
        encoding="utf-8")
    try:
        pp._write_repair_check(pre, after, rows, ledger)
        err = None
    except Exception as e:                                      # noqa: BLE001
        err = e
    check("F29 a valid repair with a double-space plan quote passes", err is None, repr(err))


# --------------------------------------------------------------------------- F30
def t_f30():
    if not want("F30"):
        return
    print("\n== F30: post-repair champion stats live in the separate post_repair record ==")
    # The decision report merges stored post-repair stats into its aggregate.
    tmp = scratch("f30_")
    # Build a synthetic round record and check the aggregation merge path.
    rrec = {"status": "done", "field": ["orig", "a1", "a2"],
            "stats": {"orig": {}, "a1": {}, "a2": {}},
            "post_repair": {"applied": True, "final_champion": "cr",
                            "pre_champion": "a2", "post_champion": "cr",
                            "aggregate": {"stats": {"a2": {"n": 1},
                                                    "cr": {"n": 1, "median": 0.5}}}}}
    merged = pp.merge_post_repair_agg({"field": ["orig", "a1", "a2"],
                                       "stats": {"orig": {}, "a1": {}, "a2": {}},
                                       "field_size": 3}, rrec)
    check("F30 the announced merge helper includes cr in the field",
          "cr" in (merged.get("field") or []), str(merged.get("field")))
    check("F30 the merge keeps cr's post-repair stats",
          (merged.get("stats") or {}).get("cr", {}).get("median") == 0.5,
          str(merged.get("stats", {}).get("cr")))
    # R02: drive_round must keep cr out of the main field/aggregate and member
    # table; the post_repair record carries it separately.
    from types import SimpleNamespace
    from unittest.mock import patch
    tmp2 = scratch("r02_")
    rrec2 = {"round": 1, "status": "pending"}
    ctx2 = SimpleNamespace(
        root=tmp2, state={}, cfg={}, save_state=lambda: None,
        round_rec=lambda r: rrec2, rounds_count=lambda: 1,
        run=lambda rid: {"corpus_digest": "d" * 64})
    fld = [{"id": "a1"}, {"id": "a2"}]
    agg2 = {"field": ["a1", "a2"],
            "stats": {"a1": {"complete": True}, "a2": {"complete": True}},
            "field_size": 2, "scores_per_version": 2, "diagnostics": {}}
    pre_sel2 = {"champion": "a2", "champion_rep": "a2", "ranking": [],
                "tiebreak": {}}
    post2 = {"used": True, "applied": True, "pre_champion": "a2",
             "post_champion": "cr", "final_champion": "cr",
             "aggregate": {"stats": {
                 "a2": {"complete": True, "n": 1, "median": -1.0},
                 "cr": {"complete": True, "n": 1, "median": 1.0,
                        "digest": "d" * 64}}}}
    cr_sel2 = dict(pre_sel2, champion="cr", champion_rep="cr",
                   post_repair=post2)
    captured = {}

    def _fake_finalize(_ctx, _r, f, _dropped, a, _sel, _pin):
        captured["field"] = list(f)
        captured["agg"] = a
        captured["sel"] = _sel
        rrec2["field"] = [e["id"] for e in f]
        rrec2["field_entries"] = list(f)
        rrec2["stats"] = a["stats"]
        return rrec2

    def _fake_table(_ctx, _r, f, a, _sel, _champ):
        captured["table_field"] = list(f)
        captured["table_agg"] = a
        return [["h"], ["cr"]]

    patches = [
        patch.object(pp, "champion_select_of", lambda c: "judge"),
        patch.object(pp, "journal_is_scoped", lambda c: False),
        patch.object(pp, "materialize_a1", lambda *a, **k: None),
        patch.object(pp, "revalidate_round_inputs", lambda *a, **k: None),
        patch.object(pp, "round_counts", lambda *a, **k: (1, 1)),
        patch.object(pp, "round_pool_ids", lambda *a, **k: ["a1", "a2"]),
        patch.object(pp, "round_integrators", lambda *a, **k: 0),
        patch.object(pp, "integrator_arms", lambda *a, **k: []),
        patch.object(pp, "run_round_runs", lambda *a, **k: (True, False)),
        patch.object(pp, "round_run_plan", lambda *a, **k: []),
        patch.object(pp, "round_produced_ids", lambda *a, **k: []),
        patch.object(pp, "round_judges", lambda *a, **k: 1),
        patch.object(pp, "pending_revision_chain_runs", lambda *a, **k: []),
        patch.object(pp, "build_field", lambda *a, **k: (fld, [])),
        patch.object(pp, "materialize_judges", lambda *a, **k: []),
        patch.object(pp, "run_phase", lambda *a, **k: (True, False)),
        patch.object(pp, "aggregate_round", lambda *a, **k: agg2),
        patch.object(pp, "write_round_raw_scores", lambda *a, **k: tmp2 / "raw.csv"),
        patch.object(pp, "write_round_issue_census", lambda *a, **k: tmp2 / "ic.json"),
        patch.object(pp, "write_round_issue_matrix", lambda *a, **k: tmp2 / "im.json"),
        patch.object(pp, "write_round_issue_cumulative", lambda *a, **k: tmp2 / "icm.json"),
        patch.object(pp, "write_round_dedup_audit", lambda *a, **k: tmp2 / "ida.json"),
        patch.object(pp, "write_round_defects", lambda *a, **k: tmp2 / "df.csv"),
        patch.object(pp, "write_round_defect_triage",
                     lambda *a, **k: {"used": False, "reason": "test"}),
        patch.object(pp, "resolve_round_audit_cmd", lambda *a, **k: ([], "stub")),
        patch.object(pp, "write_round_judge_conflicts",
                     lambda *a, **k: {"counts": {}}),
        patch.object(pp, "write_judge_conflicts_todo",
                     lambda *a, **k: tmp2 / "todo.md"),
        patch.object(pp, "select_champion", lambda *a, **k: pre_sel2),
        patch.object(pp, "run_champion_post_repair_chain",
                     lambda *a, **k: (True, cr_sel2, post2)),
        patch.object(pp, "recorded_version_digest", lambda *a, **k: "d" * 64),
        patch.object(pp, "pin_champion",
                     lambda *a, **k: {"id": "p", "digest": "d" * 64}),
        patch.object(pp, "publish_winner",
                     lambda *a, **k: {"directory": "round1_winner",
                                      "digest": "d" * 64}),
        patch.object(pp, "finalize_round", _fake_finalize),
        patch.object(pp, "round_member_table_rows", _fake_table),
        patch.object(pp, "round_tracking", lambda *a, **k: None),
        patch.object(pp, "round_redlines", lambda *a, **k: []),
    ]
    for p in patches:
        p.start()
    try:
        pp.drive_round(ctx2, 1, cmd=["true"], timeout=1, jobs=1, retries=0,
                       manual=False, nowait=False, poll=1, redline=False)
    finally:
        for p in reversed(patches):
            p.stop()
    check("R02 the finalized round field stays the pre-repair main field",
          not any(isinstance(e, dict) and e.get("id") == "cr"
                  for e in (captured.get("field") or [])),
          str(captured.get("field")))
    check("R02 the finalized round aggregate keeps cr out of the main field/stats",
          "cr" not in ((captured.get("agg") or {}).get("field") or [])
          and "cr" not in ((captured.get("agg") or {}).get("stats") or {})
          and (captured.get("agg") or {}).get("field_size") == 2,
          str(captured.get("agg")))
    check("R02 the member table receives the main field, not cr",
          not any(isinstance(e, dict) and e.get("id") == "cr"
                  for e in (captured.get("table_field") or []))
          and "cr" not in ((captured.get("table_agg") or {}).get("field") or []),
          f"{captured.get('table_field')} / {(captured.get('table_agg') or {}).get('field')}")
    check("R02 the cr champion lives in the separate post-repair record",
          (captured.get("sel") or {}).get("champion") == "cr"
          and ((captured.get("sel") or {}).get("post_repair") or {}).get(
              "final_champion") == "cr"
          and (((captured.get("sel") or {}).get("post_repair") or {}).get(
              "aggregate") or {}).get("stats", {}).get("cr", {}).get("median") == 1.0,
          str((captured.get("sel") or {}).get("post_repair")))


# --------------------------------------------------------------------------- F31
def t_f31():
    if not want("F31"):
        return
    print("\n== F31: a manual-required final status authorizes no scoped edit ==")
    tmp = scratch("f31_")
    sb = tmp / "sb"
    (sb / "base").mkdir(parents=True)
    rev = sb / "revised"
    rev.mkdir(parents=True)
    (sb / "base" / "main.md").write_text("old\n", encoding="utf-8")
    (rev / "main.md").write_text("new\n", encoding="utf-8")
    (rev / "revision_report.json").write_text(json.dumps({"rows": [{
        "id": "F-1", "verdict": "confirmed", "final_status": "manual-required",
        "file": "main.md"}]}), encoding="utf-8")
    errs = pp.scoped_scope_problems(None, sb, rev)
    check("F31 an edit citing only a manual-required row is rejected",
          bool(errs), str(errs))
    # A fixed final status still authorizes the edit.
    (rev / "revision_report.json").write_text(json.dumps({"rows": [{
        "id": "F-1", "verdict": "confirmed", "final_status": "fixed",
        "file": "main.md"}]}), encoding="utf-8")
    errs2 = pp.scoped_scope_problems(None, sb, rev)
    check("F31 a fixed final status still authorizes the edit", errs2 == [], str(errs2))
    # R01: status/disposition are documented verdict aliases and must still
    # authorize a confirmed row; an explicit non-edit final status still rejects.
    for label, row, want_errs in (
            ("status=confirmed",
             {"id": "F-1", "status": "confirmed", "file": "main.md"}, False),
            ("disposition=confirmed",
             {"id": "F-1", "disposition": "confirmed", "file": "main.md"}, False),
            ("verdict=confirmed + status=confirmed",
             {"id": "F-1", "verdict": "confirmed", "status": "confirmed",
              "file": "main.md"}, False),
            ("status=false-positive",
             {"id": "F-1", "status": "false-positive", "file": "main.md"}, True),
            ("disposition=manual-required",
             {"id": "F-1", "disposition": "manual-required", "file": "main.md"},
             True)):
        (rev / "revision_report.json").write_text(
            json.dumps({"rows": [row]}), encoding="utf-8")
        got = pp.scoped_scope_problems(None, sb, rev)
        check(f"R01 {label} {'rejects' if want_errs else 'authorizes'} the edit",
              bool(got) == want_errs, str(got))


# --------------------------------------------------------------------------- F32
def t_f32():
    if not want("F32"):
        return
    print("\n== F32: PDF XMP sanitizer resolves namespace prefix aliases ==")
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
           b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           b'<rdf:Description xmlns:d="http://purl.org/dc/elements/1.1/">'
           b'<d:creator>Alice Example</d:creator>'
           b'<d:description>Secret manuscript</d:description>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    pdf = (b"%PDF-1.4\n1 0 obj\n<< /Type /Metadata /Length " + str(len(xmp)).encode()
           + b" >>\nstream\n" + xmp + b"\nendstream\nendobj\n"
           b"trailer\n<< /Size 2 >>\n%%EOF\n")
    out, notes = pp._sanitize_pdf_bytes(pdf)
    check("F32 the alias-prefixed creator/description are blanked",
          out is not None and b"Alice" not in out and b"Secret" not in out,
          f"notes={notes}")


# --------------------------------------------------------------------------- F33
def t_f33():
    if not want("F33"):
        return
    print("\n== F33: SVG sanitizer strips default-namespace IPTC metadata ==")
    raw = (b'<svg xmlns="http://www.w3.org/2000/svg">'
           b'<g xmlns="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/">'
           b'<CreatorContactInfo><CiEmailWork>alice@example.org</CiEmailWork>'
           b'</CreatorContactInfo></g></svg>')
    out, notes = pp._sanitize_svg_bytes(raw)
    check("F33 the default-namespace IPTC email is stripped",
          out is not None and b"alice@example.org" not in out,
          f"out={out!r} notes={notes}")


# --------------------------------------------------------------------------- F34
def t_f34():
    if not want("F34"):
        return
    print("\n== F34: damaged origin pipeline registry does not crash staleness ==")
    from types import SimpleNamespace
    tmp = scratch("f34_")
    origin = tmp / "origin"
    origin.mkdir()
    (origin / "paper_refine_pipeline.py").write_text("# pipeline\n", encoding="utf-8")
    (origin / "state.json").write_text(json.dumps({"pipeline": "corrupt"}),
                                       encoding="utf-8")
    cur = tmp / "cur"
    cur.mkdir()
    ctx = SimpleNamespace(root=cur, state={"pipeline": {
        "path": str(origin / "paper_refine_pipeline.py")}}, cfg={})
    try:
        st = pp.root_pipeline_staleness(ctx)
        err = None
    except Exception as e:                                      # noqa: BLE001
        st, err = None, e
    check("F34 a scalar pipeline on the origin root is handled, not AttributeError",
          err is None and isinstance(st, dict), repr(err))


# --------------------------------------------------------------------------- F35
def t_f35():
    if not want("F35"):
        return
    print("\n== F35: data_table_texts records unreadable subdirectories ==")
    _, tmp = None, scratch("f35_")
    src = tmp / "src"
    locked = src / "raw-data" / "locked"
    locked.mkdir(parents=True)
    (src / "raw-data" / "visible.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (locked / "table.csv").write_text("a,b\n3,4\n", encoding="utf-8")
    os.chmod(locked, 0o000)
    cov = {}
    try:
        rows = pp.data_table_texts([(src, "", ())], coverage=cov)
    finally:
        os.chmod(locked, 0o755)
    gaps = list(cov.get("unreadable_dirs") or []) + list(cov.get("omitted") or [])
    check("F35 the unreadable directory is recorded in coverage",
          any("locked" in str(g).replace("raw-data/", "") for g in gaps), str(cov))
    check("F35 the inventory is not marked complete", bool(cov.get("truncated")), str(cov))


# --------------------------------------------------------------------------- F36
def t_f36():
    if not want("F36"):
        return
    print("\n== F36: collision-suffixed failed-trial archives are found ==")
    tmp = scratch("f36_")
    runs = tmp / "runs"
    arch = runs / "r1_a2_revise_try1_failed-2"
    (arch / "revised").mkdir(parents=True)
    (arch / "revised" / "a.md").write_text("attempt\n", encoding="utf-8")

    class Ctx:
        pass
    ctx = Ctx()
    ctx.runs_dir = runs
    found = pp._failed_trial_archive_dirs(ctx, "r1_a2_revise")
    check("F36 the collision-suffixed archive is matched",
          [p.name for p in found] == ["r1_a2_revise_try1_failed-2"],
          str([p.name for p in found]))


# --------------------------------------------------------------------------- F37
def t_f37():
    if not want("F37"):
        return
    print("\n== F37: setup-time guideline readers honour the byte limit ==")
    tmp = scratch("f37_")
    src = tmp / "src"
    src.mkdir()
    head = b"venue: generic\njournal: Big Journal\narticle-type: article\n"
    pad = b"#" * (pp.PAPER_REFINE_GUIDELINE_MAX_BYTES + 64 - len(head))
    (src / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_bytes(head + pad)
    settings = pp.read_guideline_settings_from_source(src)
    text = pp.read_guideline_text_from_source(src)
    check("F37 an oversized guideline contributes no settings", settings == {}, str(settings))
    check("F37 an oversized guideline contributes no prompt text", text == "", repr(text[:80]))


# --------------------------------------------------------------------------- F57
def t_f57():
    if not want("F57"):
        return
    print("\n== F57: a count joined by 'and' after a figure label stays a fact ==")
    import re as _re
    text = "see Figure 12 and 30 blocks"
    m = list(_re.finditer(r"\d+", text))[1]
    check("F57 30 after 'and' is not a display marker",
          not pp._fact_number_is_display_marker(text, m), m.group(0))
    keys = pp._fact_survival_keys([{"text": text}])
    check("F57 the 30 measurement key survives", "30.0" in keys, str(keys))
    # A genuine label list is still labels.
    check("F57 a real figure list is still labels",
          pp._fact_survival_keys([{"text": "Figs. 3 and 4"}]) == set(),
          str(pp._fact_survival_keys([{"text": "Figs. 3 and 4"}])))



# --------------------------------------------------------------------------- F39
def t_f39():
    if not want("F39"):
        return
    print("\n== F39: negative --compact-keep-latest is a usage error before work ==")
    from types import SimpleNamespace
    tmp = scratch("f39_")
    old_run, old_decide = pp.cmd_run, pp.cmd_decide
    ran = []
    pp.cmd_run = lambda args: ran.append("run") or True
    pp.cmd_decide = lambda args: ran.append("decide")
    args = SimpleNamespace(root=str(tmp), compact="prune-only",
                           compact_keep_latest=-1, only=None,
                           _ran_quality_selection=False)
    try:
        pp.cmd_run_decide(args)
        code = None
    except SystemExit as e:
        code = e.code
    finally:
        pp.cmd_run, pp.cmd_decide = old_run, old_decide
    check("F39 the invalid value exits 2 before run/decide runs",
          code == 2 and ran == [], f"code={code} ran={ran}")


# --------------------------------------------------------------------------- F40
def t_f40():
    if not want("F40"):
        return
    print("\n== F40: ctx-free FMT-CL1 row-survival gate reads sandbox policy ==")
    tmp = scratch("f40_")
    sb = tmp / "sb"
    (sb / "guided_review" / "artifacts").mkdir(parents=True)
    (sb / "base").mkdir()
    (sb / "format_policy.json").write_text(json.dumps({}), encoding="utf-8")
    orig = pp.scan_format_in_sources
    pp.scan_format_in_sources = lambda sources, policy=None: {
        "rows": [{"document": "cover.docx", "rule": "FMT-CL1"}]}
    try:
        res = pp.cover_letter_row_survival_problems(None, sb)
    finally:
        pp.scan_format_in_sources = orig
    check("F40 the missing M20 row is reported without a Ctx", bool(res), str(res))


# --------------------------------------------------------------------------- F41
def t_f41():
    if not want("F41"):
        return
    print("\n== F41: review-audit pre-flight runs the drop-locator/lookup gates ==")
    tmp = scratch("f41_")
    sb = tmp / "r1_audit"
    (sb / "guided_review").mkdir(parents=True)
    (sb / "base").mkdir()
    (sb / "audit").mkdir()
    (sb / "guided_review" / "findings.json").write_text(json.dumps({
        "findings": [{"id": "F-001", "location": "base/main.md", "category": 0,
                      "check": "M1", "severity": "Minor", "evidence": "e",
                      "explanation": "x"}]}), encoding="utf-8")
    (sb / "audit" / "audit.json").write_text(json.dumps({
        "round": 1, "adds": [],
        "dispositions": [{"id": "F-001", "verdict": "drop",
                          "reason": "the quoted text is absent from the base file",
                          "evidence": "base/missing.md:99"}],
        "coverage": []}), encoding="utf-8")
    (sb / "audit" / "AUDIT.md").write_text("# audit\n", encoding="utf-8")
    (sb / "_pipeline_done.json").write_text(json.dumps({
        "stage": "audit", "run_id": "r1_audit", "round": 1,
        "status": "complete"}), encoding="utf-8")
    try:
        ok, errs, warns = pp.sandbox_selfcheck(
            sb, "audit", run_id="r1_audit", r=1)
    except Exception as e:                                      # noqa: BLE001
        ok, errs, warns = False, [repr(e)], []
    check("F41 the fabricated drop locator is reported by pre-flight",
          any("drop's evidence must resolve" in str(e) for e in errs),
          str(errs)[:400])


# --------------------------------------------------------------------------- F42
def t_f42():
    if not want("F42"):
        return
    print("\n== F42: guided_review pre-flight runs lookup_evidence_problems ==")
    tmp = scratch("f42_")
    sb = tmp / "r1_guided_review"
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True)
    (sb / "base").mkdir()
    (art / "IDENTIFIERS.md").write_text(
        "| # | document | kind | value | verification | context | disposition |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | D | doi | 10.1111/a | not checked | ctx | OK |\n",
        encoding="utf-8")
    (sb / "guided_review" / "findings.json").write_text(
        json.dumps({"findings": []}), encoding="utf-8")
    (sb / "_pipeline_done.json").write_text(json.dumps({
        "stage": "guided_review", "run_id": "r1_guided_review", "round": 1,
        "status": "complete"}), encoding="utf-8")
    try:
        ok, errs, warns = pp.sandbox_selfcheck(
            sb, "guided_review", run_id="r1_guided_review", r=1)
    except Exception as e:                                      # noqa: BLE001
        ok, errs, warns = False, [repr(e)], []
    check("F42 the bare lookup closure is reported by pre-flight",
          any("closes as" in str(e) or "re-derivation" in str(e) for e in errs),
          str(errs)[:500])


# --------------------------------------------------------------------------- F43
def t_f43():
    if not want("F43"):
        return
    print("\n== F43: judge pre-flight validates target_id against the issued token ==")
    tmp = scratch("f43_")
    sb = tmp / "judge_tok_j1"
    sb.mkdir()
    (sb / "judge_review").mkdir()
    (sb / "judge_review" / "notes.md").write_text("checked\n", encoding="utf-8")
    (sb / "field").mkdir()
    (sb / "PROMPT.md").write_text(
        '=== scores.json ===\n{"run_id": "judge_tok_j1", '
        '"target_id": "ISSUED-TOKEN", "judge_index": 1}\n', encoding="utf-8")
    (sb / "scores.json").write_text(json.dumps({
        "run_id": "judge_tok_j1", "target_id": "WRONG-TOKEN",
        "judge_index": 1, "comparisons": []}), encoding="utf-8")
    (sb / "_pipeline_done.json").write_text(json.dumps({
        "stage": "judge", "run_id": "judge_tok_j1", "round": 1,
        "status": "complete"}), encoding="utf-8")
    try:
        ok, errs, warns = pp.sandbox_selfcheck(
            sb, "judge", run_id="judge_tok_j1", r=1)
    except Exception as e:                                      # noqa: BLE001
        ok, errs, warns = False, [repr(e)], []
    check("F43 a wrong target_id is rejected against the prompt token",
          any("target_id mismatch" in str(e) and "ISSUED-TOKEN" in str(e)
              for e in errs), str(errs)[:500])


# --------------------------------------------------------------------------- F44
def t_f44():
    if not want("F44"):
        return
    print("\n== F44: missing visual record is not advertised as repairable ==")
    prof = pp.REPAIR_PROFILES.get("guided_review") or {}
    check("F44 the guided_review profile no longer matches a missing visual record",
          not any("visual-inspection" in str(p) or "missing" in str(p)
                  for p in (prof.get("errors") or ())), str(prof.get("errors")))
    text = readme()
    check("F44 README's review row no longer promises a missing visual record repair",
          "a missing visual record |" not in text)


# --------------------------------------------------------------------------- F45
def t_f45():
    if not want("F45"):
        return
    print("\n== F45: figure/page-scoped quantified caveat is not global ==")
    check("F45 'All pages of Figure 1 not verified' is not global",
          pp._visual_caveat_is_global(
              "All pages of Figure 1 were not visually verified.") is False)
    check("F45 a true package-wide caveat stays global",
          pp._visual_caveat_is_global("All pages were not visually verified.") is True)


# --------------------------------------------------------------------------- F46
def t_f46():
    if not want("F46"):
        return
    print("\n== F46: discovery status cells read the status column only ==")
    cells = pp._discovery_status_cells({
        "probe": "P2-01", "status": "executed",
        "result": "pending confirmation from lab", "evidence": "checked file x"})
    check("F46 only the status column token is returned",
          [t for t, _ in cells] == ["executed"], str(cells))


# --------------------------------------------------------------------------- F47
def t_f47():
    if not want("F47"):
        return
    print("\n== F47: D3 requires a recognized probe disposition ==")
    tmp = scratch("f47_")
    r2 = tmp / "guided_review" / "round2"
    r2.mkdir(parents=True)
    gap = ("# D1\n\n| # | gap row | coverage |\n|---|---|---|\n"
           + "\n".join(f"| {i} | class {i} | "
                       + ("UNCOVERED" if i > 23 else "COVERED (M1)") + " |"
                       for i in range(1, 26)) + "\n")
    files = {
        "known_index.md": "# D0\n\nKNOWN-CLASSES: M1 ... M36, J1 ... J5\n",
        "gap_table.md": gap,
        "probes.md": ("# D2\n\n| probe id | gap row | status |\n|---|---|---|\n"
                      "| P2-001 | 24 | executed |\n| P2-002 | 25 | executed |\n"),
        "probe_results.md": ("# D3\n\n| probe id | disposition |\n|---|---|\n"
                             "| P2-001 | looked at the files and it seemed okay |\n"
                             "| P2-002 | executed - no anomalies - checked: base/x |\n"),
        "findings_extra.json": json.dumps({"findings": [], "coverage": []}),
        "findings_extra.md": "# D4\n",
        "new_sweeps.md": "# D5\n\nNo new sweep proposals: nothing recurred.\n",
        "round2_summary.md": ("# Summary\n\nGap rows: 25 (23 covered, 2 uncovered). "
                              "Probes: 2 executed (2 clean). X-findings: none. "
                              "Proposed sweeps: none.\nHonest limits: fixture only.\n"),
    }
    for name, text in files.items():
        (r2 / name).write_text(text, encoding="utf-8")
    errs, warns = pp.discovery_contract_problems(tmp)
    check("F47 a prose-only probe result row is rejected",
          any("P2-001" in e and "no recognized disposition" in e for e in errs),
          str(errs)[:500])


# --------------------------------------------------------------------------- F48
def t_f48():
    if not want("F48"):
        return
    print("\n== F48: revision ledger rows are validated even with empty frozen_ids ==")
    tmp = scratch("f48_")
    (tmp / "revision_report.json").write_text(json.dumps([{
        "id": "F-X", "verdict": "confirmed", "final_status": "bogus-status",
        "rationale": ""}]), encoding="utf-8")
    errs, warns = pp.revision_ledger_problems(tmp, [], 0)
    check("F48 invalid final status is reported on an all-clean review",
          any("invalid final status" in e for e in errs), str(errs))
    check("F48 missing explanation is reported on an all-clean review",
          any("without the required explanation" in e for e in errs), str(errs))


# --------------------------------------------------------------------------- F49
def t_f49():
    if not want("F49"):
        return
    print("\n== F49: audit coverage rejects an undercounted check ==")
    cov = [{"check": c, "disposition": "clean -- basis: artifact.md"}
           for c in pp.AUDIT_COVERAGE_CHECKS]
    for row in cov:
        if row["check"] == "M1":
            row["disposition"] = "1 findings"
    frozen = [{"id": f"F-{i}", "check": "M1"} for i in range(1, 6)]
    probs = pp.audit_coverage_problems({"dispositions": [], "coverage": cov}, frozen)
    check("F49 a count below the frozen findings is rejected",
          any("undercounts" in p for p in probs), str(probs)[:300])


# --------------------------------------------------------------------------- F50
def t_f50():
    if not want("F50"):
        return
    print("\n== F50: list_regular_names excludes symlinks ==")
    tmp = scratch("f50_")
    (tmp / "real.txt").write_text("real\n", encoding="utf-8")
    outside = scratch("f50_out") / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    (tmp / "link.txt").symlink_to(outside)
    names = pp.list_regular_names(tmp)
    check("F50 only the real regular file is listed",
          names == {"real.txt"}, str(names))


# --------------------------------------------------------------------------- F51
def t_f51():
    if not want("F51"):
        return
    print("\n== F51: raw_data_pairs does not rename single-letter-suffixed files ==")
    wantmap = {"raw-data/cohort_a.tsv": ("raw-data/cohort_a.tsv", "a" * 64)}
    gotmap = {"raw-data/cohort_b.tsv": ("raw-data/cohort_b.tsv", "b" * 64)}
    pairs, extras = pp.raw_data_pairs(wantmap, gotmap)
    check("F51 cohort_b is not paired as a rename of cohort_a",
          pairs == [("raw-data/cohort_a.tsv", "a" * 64, None, None)], str(pairs))
    check("F51 cohort_b stays an extra (dropped) entry",
          [e[0] for e in extras] == ["raw-data/cohort_b.tsv"], str(extras))
    # A genuine content-hash token rename still pairs.
    want2 = {"raw-data/dataset-0x4f3a9c1dead0.tsv":
             ("raw-data/dataset-0x4f3a9c1dead0.tsv", "c" * 64)}
    got2 = {"raw-data/dataset.tsv": ("raw-data/dataset.tsv", "c" * 64)}
    pairs2, extras2 = pp.raw_data_pairs(want2, got2)
    check("F51 a content-hash token rename still pairs",
          len(pairs2) == 1 and pairs2[0][2] == "raw-data/dataset.tsv", str(pairs2))


# --------------------------------------------------------------------------- F52
def t_f52():
    if not want("F52"):
        return
    print("\n== F52: decorated summary headings scope the summary section ==")
    md = ("prior P1: not reproducible in base/\n\n"
          "## Summary note (prior-audit dispositions)\n\nclean.\n")
    section = pp.findings_summary_note_text(md)
    check("F52 a marker outside the decorated summary section is excluded",
          "prior P1" not in section and "clean" in section, section)


# --------------------------------------------------------------------------- F53
def t_f53():
    if not want("F53"):
        return
    print("\n== F53: repair table guard tolerates blank lines between rows ==")
    md1 = ("| id | disposition |\n|---|---|\n| M1 | x |\n| M2 | y |\n")
    md2 = ("| id | disposition |\n|---|---|\n| M1 | x |\n\n| M2 | y |\n")
    check("F53 _repair_table_rows sees the same rows",
          pp._repair_table_rows(md1) == pp._repair_table_rows(md2),
          f"{pp._repair_table_rows(md1)} vs {pp._repair_table_rows(md2)}")
    check("F53 _repair_table_skeleton treats the blank as removable",
          pp._repair_table_skeleton(md1) == pp._repair_table_skeleton(md2),
          repr(pp._repair_table_skeleton(md2)))


# --------------------------------------------------------------------------- F54
def t_f54():
    if not want("F54"):
        return
    print("\n== F54: revision repair quote guard aligns plan rows and quotes ==")
    import inspect
    src = inspect.getsource(pp._revised_repair_violations)
    check("F54 the whole-file quote check does not zip separately filtered lists",
          "zip(described, quotes)" not in src)


def main():
    for fn in (t_f01, t_f03, t_f04, t_f05, t_f06, t_f07, t_f10, t_f13, t_f14,
               t_f15, t_f38, t_f55, t_f56,
               t_f08, t_f11, t_f12, t_f16, t_f17, t_f18, t_f19, t_f20,
               t_f21, t_f22,
               t_f23, t_f24, t_f25, t_f28, t_f29, t_f30, t_f31, t_f32,
               t_f33, t_f34, t_f35, t_f36, t_f37, t_f57,
               t_f39, t_f40, t_f41, t_f42, t_f43, t_f44, t_f45, t_f46,
               t_f47, t_f48, t_f49, t_f50, t_f51, t_f52, t_f53, t_f54):
        fn()
    print(f"\n{len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
