#!/usr/bin/env python3
"""2026-12-14 revision wave 3: the config fill is a WRITE agent, so its output
is independently audited, bounded-repaired and re-verified before it is used.

Run:  python3 .paper_test/test_fix_bugs_20261214_wave3.py

AGENTS.md rule 1B/1C: detection and repair are separate, a writer's output is
audited by an independent session, a repair applies only the audit's confirmed
rows, and a final verification re-checks the repaired bytes. The session that
fills `config/venue.json` decides WHICH FILE the whole run measures, so an
unchecked answer is the most consequential unaudited write in the pipeline.

The sessions are stubbed here: the test proves the CHAIN IS WIRED and that a
refused audit fails the fill, not that an LLM can classify a manuscript.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_rev1214w3", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_rev1214w3"] = nb
spec.loader.exec_module(nb)

FAILS = []
CLEANUP = []


def check(name, cond, detail=""):
    if cond:
        print(f"[ok ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}  {detail}")


def _package():
    root = Path(tempfile.mkdtemp(prefix="paper-cfgfill-"))
    CLEANUP.append(root)
    (root / "upload").mkdir()
    (root / "upload" / "main.docx").write_bytes(b"manuscript")
    (root / "upload" / "cover.docx").write_bytes(b"letter")
    (root / "upload" / "Main-0xabc123456789.docx").write_bytes(b"manuscript")
    return root


PAYLOAD = {
    "venue": "generic", "journal": "Scientific Reports", "article_type": "article",
    "confidence": "high", "reason": "the manuscript names the journal",
    "documents": [
        {"path": "upload/main.docx", "role": "main_manuscript", "submission": True,
         "evidence": "abstract, methods and references"},
        {"path": "upload/cover.docx", "role": "cover_letter", "submission": True,
         "evidence": "salutation and signature"},
    ],
    "markers": [
        {"path": "upload/main.docx", "spelling": "AUTHOR TO COMPLETE", "count": 3},
        {"path": "upload/cover.docx", "spelling": "AUTHOR_TO_COMPLETE", "count": 1},
        {"path": "upload/cover.docx", "spelling": "TODO", "count": 2},
    ],
}


def _install_stubs(payload=None, audit=None):
    """A writer that writes config/venue.json, and the audit hook."""
    state = {"audited": [], "writer_ran": 0}

    def _writer(sb, rec, cmd, timeout, prompt_name=None, log_name=None, **kw):
        state["writer_ran"] += 1
        (Path(sb) / "config").mkdir(exist_ok=True)
        if payload is not None:
            (Path(sb) / "config" / "venue.json").write_text(json.dumps(payload))
        return {"rc": 0, "error": None, "dur": 0.0}

    def _audit(sb, rec, cmd, timeout, output_rel=None, **kw):
        state["audited"].append({"sb": str(sb), "kind": rec.get("kind"),
                                 "output_rel": output_rel})
        if audit is not None:
            return audit(sb, rec, cmd, timeout, output_rel=output_rel, **kw)
        return {"status": "done", "repairs": 0}

    nb._execute_attempt_in = _writer
    nb.audit_write_output = _audit
    return state


def test_config_fill_is_registered_as_a_write_artifact():
    print("\n== the fill is a registered write artifact with its own mandate ==")
    check("the artifact path is the config directory",
          nb.WRITE_ARTIFACTS.get("config-fill") == "config", nb.WRITE_ARTIFACTS)
    mandate = nb._write_mandate("config-fill")
    check("the mandate names the role evidence",
          "role" in mandate and "venue" in mandate, mandate[:120])
    check("the mandate forbids inventing a venue requirement",
          "never invent" in mandate.lower(), mandate[:200])


def test_the_fill_runs_through_the_audit_chain():
    print("\n== the writer's config is audited before it is used ==")
    pkg = _package()
    state = _install_stubs(PAYLOAD)
    try:
        res = nb.infer_venue_selection(str(pkg), ["true"], timeout=5,
                                       want_documents=True)
    finally:
        pass
    check("the writer ran once", state["writer_ran"] == 1, state["writer_ran"])
    check("the audit chain ran exactly once", len(state["audited"]) == 1, state["audited"])
    if state["audited"]:
        a = state["audited"][0]
        check("it audits the config artifact", a["output_rel"] == "config", a)
        check("it is charged to the config-fill kind", a["kind"] == "config-fill", a)
    check("the fill succeeds", res.get("ok") is True, res.get("error"))
    check("the venue is parsed from the AUDITED file", res.get("venue") == "generic", res)
    check("the roles are carried", len(res.get("documents") or []) == 2, res.get("documents"))
    kinds = [m.get("spelling_class") for m in (res.get("marker_variants") or [])]
    check("the marker spellings are classified in the canonical vocabulary",
          kinds == ["legacy", "canonical", "other"], kinds)
    if res.get("sandbox"):
        CLEANUP.append(Path(res["sandbox"]))


def test_a_refused_audit_fails_the_fill():
    print("\n== a refused audit is a FAILED fill, never a silent fallback ==")
    pkg = _package()

    def _refuse(sb, rec, cmd, timeout, output_rel=None, **kw):
        raise ValueError("mandatory independent write audit failed: "
                         "venue 'invented-journal' is not installed")

    state = _install_stubs(PAYLOAD, audit=_refuse)
    res = nb.infer_venue_selection(str(pkg), ["true"], timeout=5)
    check("the writer still ran", state["writer_ran"] == 1)
    check("the fill fails", res.get("ok") is not True, res)
    check("the error names the audit",
          "mandatory independent audit" in str(res.get("error") or ""), res.get("error"))
    if res.get("sandbox"):
        CLEANUP.append(Path(res["sandbox"]))


def test_no_config_means_no_audit_session():
    print("\n== a writer that produced nothing is refused before an audit is spent ==")
    pkg = _package()
    state = _install_stubs(payload=None)   # the writer writes no config
    res = nb.infer_venue_selection(str(pkg), ["true"], timeout=5)
    check("the fill fails", res.get("ok") is not True, res)
    check("the message says the file is missing",
          "wrote no config/venue.json" in str(res.get("error") or ""), res.get("error"))
    check("no audit session was spent on an empty artifact", not state["audited"], state)
    if res.get("sandbox"):
        CLEANUP.append(Path(res["sandbox"]))


def test_a_refused_role_map_is_dropped_not_installed():
    print("\n== an invalid role map is refused by the parser, not installed ==")
    pkg = _package()
    bad = dict(PAYLOAD, documents=[{"path": "upload/main.docx", "role": "not-a-role"}])
    _install_stubs(bad)
    res = nb.infer_venue_selection(str(pkg), ["true"], timeout=5, want_documents=True)
    check("the fill still succeeds for the venue", res.get("ok") is True, res.get("error"))
    check("no role map is returned", not res.get("documents"), res.get("documents"))
    check("the refused map is reported",
          bool(res.get("documents_problems")), res.get("documents_problems"))
    if res.get("sandbox"):
        CLEANUP.append(Path(res["sandbox"]))


def test_the_roles_only_fill_is_opt_in():
    print("\n== a session for the roles ALONE is opt-in ==")

    class Args:
        infer_documents = None
    f = nb.documents_fill_required
    check("everything decided + no roles -> no unattended agent call",
          f(Args(), "generic", "J", "article", False) is False)
    check("declared roles -> no call", f(Args(), "generic", "J", "article", True) is False)
    check("a selection field missing -> the session runs and takes the roles",
          f(Args(), "", "J", "article", False) is True)
    check("--infer-documents forces it", f(type("A", (), {"infer_documents": True})(),
                                            "generic", "J", "article", False) is True)

    import os
    os.environ["PAPER_INFER_DOCUMENTS"] = "1"
    try:
        check("PAPER_INFER_DOCUMENTS=1 forces it",
              f(Args(), "generic", "J", "article", False) is True)
    finally:
        del os.environ["PAPER_INFER_DOCUMENTS"]


def main():
    try:
        test_config_fill_is_registered_as_a_write_artifact()
        test_the_fill_runs_through_the_audit_chain()
        test_a_refused_audit_fails_the_fill()
        test_no_config_means_no_audit_session()
        test_a_refused_role_map_is_dropped_not_installed()
        test_the_roles_only_fill_is_opt_in()
    finally:
        for d in CLEANUP:
            try:
                nb.rmtree_force(Path(d), ignore_errors=True)
            except Exception:
                shutil.rmtree(d, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {FAILS}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
