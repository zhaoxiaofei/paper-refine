#!/usr/bin/env python3
"""Writer-side pre-write grounding and post-write self-audit (AGENTS rule 1D).

Every LLM-WRITE prompt must carry both writer-side gates, independent of the
optional independent write audits:

  * pre-write: re-validate the finding/donor/repair list, or ground the work in
    the inputs when no such list is handed to the role (the finding part is
    explicitly NOT APPLICABLE there);
  * post-write: a scoped self-audit of the writer's own output before the
    completion marker, recorded in the final message.

READ-ONLY and DISPOSITION sessions are not LLM-WRITE agents and must not grow
the post-write block just because they write a report.

Run:  python3 .paper_test/test_writer_self_gates.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("paper_self_gates", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

if str(WS / ".paper_test") not in sys.path:
    sys.path.insert(0, str(WS / ".paper_test"))
import render_stage_prompts as render

FAILS = []

PRE = "=== PRE-WRITE SELF-VERIFICATION / GROUNDING ==="
POST = "=== POST-WRITE SELF-AUDIT ==="


def check(name, ok, detail=""):
    print(f"[{'ok ' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def flat(text):
    return " ".join(str(text).split())


def test_rendered_writers():
    texts = render.render(WS, "high")
    writers = (
        "revise", "rewrite", "integrate", "revision_repair", "feedback",
        "concerns", "response", "concern_repair", "response_draft", "response_repair",
    )
    for name in writers:
        text = texts[name]
        check(f"{name}: one pre-write gate", text.count(PRE) == 1,
              str(text.count(PRE)))
        check(f"{name}: one post-write self-audit", text.count(POST) == 1,
              str(text.count(POST)))
        check(f"{name}: the self-audit says it is advisory and not the independent audit",
              "it is advisory, it never certifies the output, and it never replaces the independent audit"
              in flat(text))
    finding_roles = ("revise", "integrate", "revision_repair", "concern_repair", "response_repair")
    for name in finding_roles:
        check(f"{name}: finding list must be re-validated before editing",
              "This writer consumes findings, donor items, or a repair plan." in texts[name])
    grounding_roles = ("rewrite", "feedback", "concerns", "response", "response_draft")
    for name in grounding_roles:
        check(f"{name}: finding re-verification is explicitly not applicable, grounding applies",
              "finding re-verification is NOT APPLICABLE here" in flat(texts[name])
              and "The applicable pre-write check is grounding" in flat(texts[name]))

    read_only = (
        "review", "review_split_a", "review_scoped", "cold_start_review", "judge",
        "revision_audit", "repair_verify", "response_audit",
    )
    for name in read_only:
        check(f"{name}: READ-ONLY session does not carry the writer self-audit",
              POST not in texts[name])
    disposition = ("audit", "concern_audit")
    for name in disposition:
        check(f"{name}: DISPOSITION session does not carry the writer self-audit",
              POST not in texts[name])


def test_direct_writers():
    tmp = Path(tempfile.mkdtemp(prefix="pr-writer-self-gates-"))
    try:
        src = tmp / "source"
        src.mkdir()
        (src / "manuscript.md").write_text("# t\n\ntext\n", encoding="utf-8")
        ctx = types.SimpleNamespace(cfg={}, root=tmp, pristine=tmp / "non-revised")
        prompts = {
            "template-rewrite": pp.apply_template_prompt(ctx, tmp / "out", src, {}),
            "add-venue": pp.add_venue_prompt("demo", tmp / "store", want_download=False),
            "scoped-repair": pp.repair_prompt(
                ctx, {"id": "r1_wstruct1", "kind": "rewrite", "round": 1}, ["a problem"]),
        }
        for name, text in prompts.items():
            check(f"{name}: one pre-write gate", text.count(PRE) == 1,
                  str(text.count(PRE)))
            check(f"{name}: one post-write self-audit", text.count(POST) == 1,
                  str(text.count(POST)))
            check(f"{name}: grounding block (no finding list)",
                  "finding re-verification is NOT APPLICABLE here" in flat(text))

        # The config-fill prompt is built inside the setup inference worker; run
        # one mode with the agent stubbed and inspect the prompt it was handed.
        captured = {}

        def fake_execute(sb, rec, cmd, timeout, *args, **kwargs):
            captured["prompt"] = (Path(sb) / "PROMPT.md").read_text(encoding="utf-8")
            (Path(sb) / "config").mkdir(exist_ok=True)
            (Path(sb) / "config" / "venue.json").write_text(
                '{"venue":"generic","journal":"","confidence":"medium","reason":"test"}',
                encoding="utf-8")
            return {"rc": 0, "error": None}

        old = pp._execute_attempt_in
        pp._execute_attempt_in = fake_execute
        try:
            result = pp.infer_venue_selection(
                src, ["stub"], timeout=10, write_audit="off",
                want_article_type=False, want_documents=False, auto_journal=False)
        finally:
            pp._execute_attempt_in = old
        check("config-fill: the stubbed inference completes", not result.get("error"),
              str(result.get("error")))
        text = captured.get("prompt", "")
        check("config-fill: one pre-write gate", text.count(PRE) == 1,
              str(text.count(PRE)))
        check("config-fill: one post-write self-audit", text.count(POST) == 1,
              str(text.count(POST)))
        check("config-fill: grounding block (no finding list)",
              "finding re-verification is NOT APPLICABLE here" in flat(text))
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_role_map_and_policy():
    required = (
        "revise", "revision_repair", "rewrite", "integrate", "feedback", "concerns",
        "response", "response_draft", "concern_repair", "response_repair",
        "template-rewrite", "add-venue", "config-fill", "scoped-repair", "write-repair",
    )
    check("the writer self-check role map covers every required role",
          all(k in pp.WRITE_SELF_CHECK_ROLES for k in required),
          str([k for k in required if k not in pp.WRITE_SELF_CHECK_ROLES]))
    check("the three writer aliases resolve",
          pp.WRITE_SELF_CHECK_ROLES["conform"] is pp.WRITE_SELF_CHECK_ROLES["template-rewrite"]
          and pp.WRITE_SELF_CHECK_ROLES["venue_infer"] is pp.WRITE_SELF_CHECK_ROLES["config-fill"]
          and pp.WRITE_SELF_CHECK_ROLES["champion_repair"] is pp.WRITE_SELF_CHECK_ROLES["write-repair"])
    check("the helper returns both gates",
          pp.write_self_check_block("revise").count(PRE) == 1
          and pp.write_self_check_block("revise").count(POST) == 1)
    policy = (WS / "docs/agent-policy/roles-and-audits.md").read_text(encoding="utf-8")
    check("rule 1D is in the binding role policy",
          "## Rule 1D." in policy
          and "Every LLM-WRITE session verifies its own inputs" in flat(policy)
          and "does not turn the writer-side gate off" in flat(policy))
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    check("the agent guide carries the writer-side invariant",
          "Every LLM-WRITE session also performs" in agents
          and "these writer-side gates stay on for every write role" in flat(agents))


def test_stage_map_and_audit_flags():
    parser = pp.build_parser()
    help_out = io.StringIO()
    exited = None
    try:
        with contextlib.redirect_stdout(help_out):
            parser.parse_args(["setup", "--help"])
    except SystemExit as exc:
        exited = exc.code
    help_text = help_out.getvalue()
    check("setup --help exits cleanly", exited == 0, str(exited))
    canonical = (
        "--config-fill-audit", "--conform-audit",
        "--concerns-audit", "--revision-audit",
        "--champion-audit", "--add-venue-audit", "--response-audit",
        "--response-draft-audit", "--feedback-audit", "--rewrite-audit",
        "--integrate-audit",
    )
    for flag in canonical:
        check(f"setup help advertises canonical audit flag {flag}", flag in help_text)
    for flag in ("--config-audit", "--template-audit", "--response-writer-audit",
                 "--response-self-audit", "--concern-audit", "--audit",
                 "--review-audit"):
        check(f"legacy audit flag {flag} is not advertised", flag not in help_text)
    for argv, dest in (
        (["--config-fill-audit", "on"], "config_audit"),
        (["--conform-audit", "on"], "template_audit"),
        (["--concerns-audit", "on"], "concern_audit"),
    ):
        parsed = parser.parse_args(["setup", "--source", "x", *argv])
        check(f"{argv[0]} sets {dest}", getattr(parsed, dest) == "on",
              f"{getattr(parsed, dest)!r}")

    stage_map = (WS / "docs/agent-stages.html").read_text(encoding="utf-8")
    check("the stage map uses the revision audit name",
          "Revision audit" in stage_map and "revision_audit/REPAIR_PLAN.json" in stage_map
          and "revision_review" not in stage_map)
    for flag in canonical:
        check(f"the stage map shows canonical audit flag {flag}", flag in stage_map)
    for flag in ("--config-audit", "--template-audit", "--response-writer-audit",
                 "--concern-audit", "--audit", "--review-audit"):
        check(f"the stage map does not advertise legacy flag {flag}", flag not in stage_map)
    default_cells = re.findall(
        r'<td([^>]*)>([^<]*default on[^<]*)</td>', stage_map)
    check("the stage map no longer labels its writers WRITE-ONLY",
          "WRITE-ONLY" not in stage_map)
    check("the stage map has default-on gate cells",
          len(default_cells) >= 3, str(len(default_cells)))
    check("every default-on gate cell is highlighted",
          all("gate-on" in attrs for attrs, _text in default_cells),
          str([(attrs, text) for attrs, text in default_cells
               if "gate-on" not in attrs][:3]))
    check("the stage map defines the DISPOSITION class and labels filtering with it",
          'pill disp">DISPOSITION' in stage_map
          and 'Review-finding filtering</strong></td><td><span class="pill disp">DISPOSITION' in stage_map
          and "authority class" in stage_map.lower())
    check("the stage map makes the champion and revision audits the both-judged defaults",
          "champion audit and the revision audit are the two stages whose default is" in stage_map
          and "--all-audit on|off|on-with-both-judged|auto" in stage_map)
    check("the stage map shows feedback before the rewrite/guided review wave",
          "FEEDBACK<small>non-scoped; when present</small>" in stage_map
          and "COLD-START REVIEW<small>reads the bare base</small>" in stage_map
          and "REWRITE ×M<small>candidate branch" in stage_map)
    check("the stage map records the scoped and auto-promotion skips",
          "no judge panel, no integration arm and no champion audit" in stage_map
          and "--champion-select revise|integrate" in stage_map)
    check("the stage map records the post-repair judge default and response verification",
          "--post-repair-judge" in stage_map
          and "only after an accepted repair" in stage_map
          and "verify-only write-quality audit" in stage_map)
    agents = (WS / "AGENTS.md").read_text(encoding="utf-8")
    check("AGENTS.md makes an out-of-sync stage map a bug",
          "Any inconsistency between that page and code behavior is a bug" in agents)

    texts = render.render(WS, "high")
    check("the revision audit prompt names the auditor and the audit directory",
          "REVISION AUDITOR" in texts["revision_audit"]
          and "REVISION REVIEWER" not in texts["revision_audit"]
          and "revision_audit/" in texts["revision_audit"]
          and "revision_review/" not in texts["revision_audit"])
    tmp = Path(tempfile.mkdtemp(prefix="pr-revision-audit-dir-"))
    try:
        (tmp / "revision_audit").mkdir()
        (tmp / "revision_review").mkdir()
        check("the canonical revision_audit directory is the only accepted one",
              pp.revision_audit_dir(tmp).name == "revision_audit"
              and pp.is_revision_audit_kind("revision_audit")
              and not pp.is_revision_audit_kind("revision_review"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_rendered_writers()
    test_direct_writers()
    test_role_map_and_policy()
    test_stage_map_and_audit_flags()
    if FAILS:
        print(f"\nFAILED {len(FAILS)} check(s):")
        for f in FAILS:
            print("  -", f)
        return 1
    print("\nALL WRITER SELF-GATE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
