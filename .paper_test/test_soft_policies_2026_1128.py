#!/usr/bin/env python3
"""The two later policies: repair-in-place and content-retention matching.

Run:  python3 .paper_test/test_soft_policies_2026_1128.py

`--prefer-repair-over-manual` is a GRANULARITY rule, not a stage switch: a
defect whose correct form is determinable is repaired in place in EVERY stage
that can defer it (revise, rewrite, integrate, revision audit, bounded
repair), and `manual-required` is reserved for a value only the author can
supply. `--match-rewrites-by-content-retention` is a POSTCHECK policy: a
delivered sentence in the same document and near its base sentence counts as
its in-place rewrite when it keeps every number of the base sentence and at
least half of its content tokens, even when the wording changed too much for
the similarity floor. It runs only under a restricted deletion policy
(`--enable-soft-deletions` or `--disable-deletions`); the permissive default
skips the check, so the flag is inert there.

This suite pins the defaults (repair ON, retention matching OFF), the prompt
section, the config round-trip through `setup`, the stage-record binding, the
scope of the retention flag, and the matcher on a faithful paraphrase and on
the 2026-11-28 canopy rewrite that dropped a real fact.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
FAILS: list[str] = []
TMPDIRS: list[Path] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load_pipeline():
    spec = importlib.util.spec_from_file_location("pp_soft", str(WS / "paper_refine_pipeline.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pp_soft"] = mod
    spec.loader.exec_module(mod)
    return mod


class Ctx:
    def __init__(self, cfg=None):
        self.cfg = cfg or {}


def unit(text: str, doc: str = "m.md", line: int = 1) -> dict:
    return {
        "document": doc,
        "line": line,
        "text": text,
        "norm": text.lower().strip(),
        "tokens": set(re.findall(r"[^\W_]+", text.lower())),
    }


def test_defaults(mod) -> None:
    print("\n== defaults: repair in place ON, content-retention matching OFF ==")
    check("repair-over-manual is the default", mod.prefer_repair_over_manual(Ctx()) is True)
    check("content-retention matching is not", mod.match_rewrites_by_content_retention(Ctx()) is False)
    check("the default block carries the repair rule",
          "REPAIR A DETERMINABLE DEFECT" in mod.content_edit_policy_block())
    check("a flagless setup writes no config key",
          mod.content_edit_policy_of(Ctx()) is None)
    check("the negation restores the historical deferral",
          (mod.set_prefer_repair_active(False),
           "REPAIR A DETERMINABLE" not in mod.content_edit_policy_block())[1])
    mod.set_prefer_repair_active(True)


def test_prompt(mod) -> None:
    print("\n== the prompt section reaches every stage through the shared block ==")
    block = mod.content_edit_policy_block(prefer_repair=True)
    check("the section header is present", "REPAIR A DETERMINABLE DEFECT IN PLACE" in block)
    check("it reserves the deferral for author-only values",
          "manual-required` ONLY for a value the author must supply" in block)
    check("it names every editing stage",
          all(stage in block for stage in ("revision", "rewrite", "integration",
                                           "bounded repair")))
    check("it excludes the audit, which does not edit",
          "revision-audit stage" in block and "does not edit" in block)
    both = mod.content_edit_policy_block(soft_deletions=True, prefer_repair=True)
    check("it composes with the soft deletion section",
          "SOFT DELETIONS ARE LIMITED TO REMOVABLE UNITS" in both
          and "REPAIR A DETERMINABLE DEFECT" in both)
    filled = mod.apply_content_edit_policy("A@@CONTENT_EDIT_POLICY@@B", prefer_repair=True)
    check("the filler substitutes the section", "REPAIR A DETERMINABLE" in filled)
    check("the per-stage templates carry the placeholder",
          mod.REVISE_DIRECTIVES.count("@@CONTENT_EDIT_POLICY@@") == 1
          and "@@CONTENT_EDIT_POLICY@@" in mod.REWRITE_DIRECTIVES
          and "@@CONTENT_EDIT_POLICY@@" in mod.REVISION_AUDIT_DIRECTIVES)
    check("the invocation flag drives the ctx-less builders",
          (mod.set_prefer_repair_active(True),
           "REPAIR A DETERMINABLE" in mod.content_edit_policy_block())[1])
    mod.set_prefer_repair_active(False)
    # The revision audit does not edit: its prompt states the policy the
    # revision was judged under, never an instruction to rewrite the package.
    audit_src = (WS / "paper_pipeline_parts" / "p03_prompts.py").read_text(encoding="utf-8")
    audit_body = audit_src[audit_src.index("def revision_audit_prompt("):
                           audit_src.index("def revision_repair_prompt(")]
    check("the audit builder suppresses the editing rule",
          "prefer_repair=False" in audit_body)
    check("the bounded-repair builder keeps it",
          "prefer_repair=False" not in audit_src[
              audit_src.index("def revision_repair_prompt("):])


def test_config(mod) -> None:
    print("\n== config and run override ==")
    on = Ctx({"prefer_repair_over_manual": "on", "match_rewrites_by_content_retention": "on"})
    check("explicit ON is read", mod.prefer_repair_over_manual(on) and mod.match_rewrites_by_content_retention(on))
    off = Ctx({"prefer_repair_over_manual": "off", "match_rewrites_by_content_retention": "off"})
    check("explicit OFF is read", not mod.prefer_repair_over_manual(off) and not mod.match_rewrites_by_content_retention(off))
    override = Ctx({"prefer_repair_over_manual": "on"})
    override._prefer_repair_override = False
    check("a run override wins over the root's config", mod.prefer_repair_over_manual(override) is False)
    retention_override = Ctx({"match_rewrites_by_content_retention": "on"})
    retention_override._match_retention_override = False
    check("the retention flag's run override wins",
          mod.match_rewrites_by_content_retention(retention_override) is False)
    # The postcheck must judge a stage by the policy its PROMPT stated, not by
    # a later invocation's config (the F71 binding rule). A soft-deletion
    # record is a policy dict, so a missing retention key means OFF -- that is the
    # benchmark's own setup, where getting this wrong disabled the flag.
    soft_rec = mod.content_edit_policy_record(Ctx(), True, True, False, True)
    check("a soft-deletion record does not imply retention matching",
          soft_rec is not None and "match_rewrites_by_content_retention" not in soft_rec)
    check("a soft-deletion record reads the flag OFF",
          mod.match_rewrites_by_content_retention_allowed(on, {"content_edit_policy": soft_rec}) is False)
    retention_rec = mod.content_edit_policy_record(
        Ctx(), True, True, False, True, retention_matching=True)
    check("the stage record carries the retention flag",
          retention_rec is not None and retention_rec.get("match_rewrites_by_content_retention") is True)
    check("the record binds the postcheck ON",
          mod.match_rewrites_by_content_retention_allowed(Ctx(), {"content_edit_policy": retention_rec}) is True)


def test_retention(mod) -> None:
    print("\n== the retention matcher ==")
    base = unit("The thinned plots averaged 32 cm against 26 cm in the controls.")
    faithful = unit("In the thinned plots the mean height was 32 cm, compared with "
                    "26 cm in the control plots.")
    check("a faithful paraphrase pairs",
          bool(mod._retention_rewrite_pairs([base], [faithful], set())))
    canopy = unit("The canopy was opened for the 14 hours of light that photosynthesis forbids.")
    lossy = unit("The canopy had been opened by the thinning.")
    check("the 2026-11-28 canopy rewrite does not pair (it drops the 14 hours)",
          mod._retention_rewrite_pairs([canopy], [lossy], set()) == [])
    drift = unit("The stand held 4180 seedlings after thinning.")
    original = unit("The stand held 418 seedlings after thinning.")
    check("a changed number does not pair",
          mod._retention_rewrite_pairs([original], [drift], set()) == [])
    other = unit(base["text"], doc="other.md")
    check("a candidate in another document does not pair",
          mod._retention_rewrite_pairs([base], [other], set()) == [])
    # A table row that gained or lost a CELL is a structural change, not a
    # rewrite: the similarity matcher rejects it and so must this pass.
    row = unit("A | 418 | 12.5")
    row["cells"] = ("A", "418", "12.5")
    wide = unit("A | 418 | 12.5 | extra")
    wide["cells"] = ("A", "418", "12.5", "extra")
    check("a row with a different cell count does not pair",
          mod._retention_rewrite_pairs([row], [wide], set()) == [])
    # A paragraph-sized neighbourhood: a surviving near-duplicate elsewhere in
    # the document must not mask a deleted one.
    far = unit(faithful["text"], line=40)
    check("a candidate far from the base line does not pair",
          mod._retention_rewrite_pairs([base], [far], set()) == [])
    check("a consumed candidate is not reused",
          mod._retention_rewrite_pairs([base, base], [faithful], {id(faithful)}) == [])


def test_scope(mod) -> None:
    print("\n== the retention flag only runs under a restricted deletion policy ==")
    tmp = scratch("retention-scope-")
    base = tmp / "base"
    cand = tmp / "cand"
    base.mkdir()
    cand.mkdir()
    (base / "m.md").write_text(
        "# Title\n\nThe stand held 418 seedlings after thinning. "
        "The soil was sampled twice.\n", encoding="utf-8")
    # The candidate drops the 418 sentence: a missing unit the gate can see.
    (cand / "m.md").write_text(
        "# Title\n\nThe soil was sampled twice.\n", encoding="utf-8")

    calls = []
    original = mod._retention_rewrite_pairs
    mod._retention_rewrite_pairs = lambda *a, **k: (calls.append(1), [])[1]
    try:
        def problems(*, soft, retention):
            return mod.content_edit_problems(
                Ctx(), base, cand, "revise",
                insertions_allowed=True, deletions_allowed=True,
                prefer_rewrite=False, soft_deletions=soft,
                content_retention_flag=retention)

        permissive = problems(soft=False, retention=True)
        check("permissive: the content-edit check is skipped", permissive == [])
        check("permissive: the matcher is never consulted", calls == [])
        soft_off = problems(soft=True, retention=False)
        check("soft deletions without the flag reports the dropped sentence",
              bool(soft_off) and calls == [])
        soft_on = problems(soft=True, retention=True)
        check("soft deletions with the flag consults the matcher", calls == [1])
        check("the flag does not blanket-approve a deletion", bool(soft_on))
    finally:
        mod._retention_rewrite_pairs = original


def test_setup_cli() -> None:
    print("\n== setup records the flags; a flagless setup writes neither key ==")
    tmp = scratch("soft-policies-")
    source = tmp / "source"
    source.mkdir(parents=True)
    (source / "manuscript-o.md").write_text(
        "# Title\n\nA stub manuscript for the soft-policy test.\n", encoding="utf-8")

    def run(args):
        return subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), *args],
            capture_output=True, text=True, timeout=600,
        )

    on_scaffold = tmp / "on"
    on = run(["setup", "--source", str(source), "--root", str(on_scaffold),
              "--prefer-repair-over-manual", "--match-rewrites-by-content-retention"])
    check("setup accepts both flags", on.returncode == 0, on.stderr[-300:])
    cfg = json.loads((on_scaffold / "pipeline_config.json").read_text(encoding="utf-8"))
    check("prefer_repair_over_manual is recorded", cfg.get("prefer_repair_over_manual") == "on")
    check("match_rewrites_by_content_retention is recorded", cfg.get("match_rewrites_by_content_retention") == "on")

    plain_scaffold = tmp / "plain"
    plain = run(["setup", "--source", str(source), "--root", str(plain_scaffold)])
    check("a flagless setup still succeeds", plain.returncode == 0, plain.stderr[-300:])
    plain_cfg = json.loads((plain_scaffold / "pipeline_config.json").read_text(encoding="utf-8"))
    check("no key is written by default",
          "prefer_repair_over_manual" not in plain_cfg
          and "match_rewrites_by_content_retention" not in plain_cfg)


def main() -> int:
    mod = load_pipeline()
    test_defaults(mod)
    test_prompt(mod)
    test_config(mod)
    test_retention(mod)
    test_scope(mod)
    test_setup_cli()
    for d in TMPDIRS:
        try:
            import shutil
            shutil.rmtree(d)
        except OSError:
            pass
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + ", ".join(FAILS))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
