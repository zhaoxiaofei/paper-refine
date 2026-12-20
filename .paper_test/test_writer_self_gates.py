#!/usr/bin/env python3
"""Writer-side pre-write grounding and post-write self-audit (AGENTS rule 1D).

Every LLM-WRITE prompt must carry both writer-side gates, independent of the
optional independent write audits:

  * pre-write: re-validate the finding/donor/repair list, or ground the work in
    the inputs when no such list is handed to the role (the finding part is
    explicitly NOT APPLICABLE there);
  * post-write: a scoped self-audit of the writer's own output before the
    completion marker, recorded in the final message.

Read/report-only sessions are not LLM-WRITE agents and must not grow the
post-write block just because they write a report.

Run:  python3 .paper_test/test_writer_self_gates.py
"""
from __future__ import annotations

import importlib.util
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
        "review", "review_split_a", "review_scoped", "cold_start_review", "audit",
        "judge", "revision_review", "repair_verify", "concern_audit", "response_audit",
    )
    for name in read_only:
        check(f"{name}: read/report-only session does not carry the writer self-audit",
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
                ctx, {"id": "r1_w1", "kind": "rewrite", "round": 1}, ["a problem"]),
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


def main():
    test_rendered_writers()
    test_direct_writers()
    test_role_map_and_policy()
    if FAILS:
        print(f"\nFAILED {len(FAILS)} check(s):")
        for f in FAILS:
            print("  -", f)
        return 1
    print("\nALL WRITER SELF-GATE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
