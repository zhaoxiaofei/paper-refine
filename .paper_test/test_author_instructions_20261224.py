#!/usr/bin/env python3
"""XML author-instruction policy file.

Run:  python3 .paper_test/test_author_instructions_20261224.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
FAILS = []
TMPDIRS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("author_instructions_20261224", WS / "paper_refine_pipeline.py")


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def xml_doc(instructions=None, venue=None, overrides=None) -> str:
    bits = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<paper-refine-author-instruction version="1">',
            '  <!-- comments are documentation and must never become policy -->']
    if venue:
        bits.append(f'  <venue>{venue}</venue>')
    for action, target in overrides or []:
        bits.append(f'  <override action="{action}" target="{target}"/>')
    if instructions is not None:
        bits.append('  <instructions>')
        for item in instructions:
            bits.append(f'    <instruction id="{item["id"]}" scope="{item["scope"]}">')
            bits.append(f'      <text>{item["instruction"]}</text>')
            if item.get("rationale"):
                bits.append(f'      <rationale>{item["rationale"]}</rationale>')
            bits.append('    </instruction>')
        bits.append('  </instructions>')
    bits.append('</paper-refine-author-instruction>')
    return "\n".join(bits) + "\n"


def markdown_block(instructions) -> str:
    return ("<!-- paper-refine-author-instructions\n"
            + json.dumps({"version": 1, "instructions": instructions})
            + "\n-->\n")


def test_xml_parser() -> None:
    print("\n== XML author-instruction parser ==")
    text = xml_doc([
        {"id": "AI-001", "scope": "manuscript",
         "instruction": "Do not disclose the simulator artifact.",
         "rationale": "The authors accept the risk."}
    ], venue="nature-biotechnology", overrides=[("ignore", "X-903")])
    parsed = pp.parse_author_instruction_xml(text)
    check("a valid XML file parses", not parsed["problems"], parsed["problems"])
    check("settings, gate and instruction are read",
          parsed["settings"] == {"venue": "nature-biotechnology"}
          and parsed["directives"][0]["target"] == "X-903"
          and parsed["author_instructions"][0]["id"] == "AI-001", parsed)
    check("comments do not create policy",
          "documentation" in text and "AI-001" not in
          "".join(str(x) for x in parsed["problems"]))
    check("the XML template is XML with documentation comments",
          pp.README_AUTHOR_INSTRUCTION_TEMPLATE.lstrip().startswith("<?xml")
          and "<!--" in pp.README_AUTHOR_INSTRUCTION_TEMPLATE
          and "README-DIRECTORY-STRUCTURE.md" in pp.README_AUTHOR_INSTRUCTION_TEMPLATE)
    tmpl = pp.parse_paper_refine_guideline(pp.README_AUTHOR_INSTRUCTION_TEMPLATE)
    check("the XML template parses to no settings, directives or problems",
          tmpl == {"directives": [], "problems": [], "settings": {}}, tmpl)
    check("the XML template's comments create no instruction",
          pp.parse_author_instructions(pp.README_AUTHOR_INSTRUCTION_TEMPLATE)
          == {"instructions": [], "problems": []})
    check("the XML template says the instructions block is optional",
          "Use at most one <instructions>" in pp.README_AUTHOR_INSTRUCTION_TEMPLATE
          and "Use exactly one <instructions>" not in pp.README_AUTHOR_INSTRUCTION_TEMPLATE)
    root_only = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"/>')
    check("omitted setting elements are allowed and leave every field unset",
          root_only["problems"] == [] and root_only["settings"] == {}, root_only)
    partial = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><venue>generic</venue>'
        '</paper-refine-author-instruction>')
    check("a partial XML file supplies only its present setting",
          partial["problems"] == [] and partial["settings"] == {"venue": "generic"},
          partial)
    bad = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><bogus/></paper-refine-author-instruction>')
    check("an unknown XML element is refused",
          bad["author_instructions"] == [] and any("unknown element" in p for p in bad["problems"]))
    bad2 = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><instructions>'
        '<instruction id="AI-1" scope="all" extra="1"><text>x</text></instruction>'
        '</instructions></paper-refine-author-instruction>')
    check("an unknown instruction attribute is refused",
          bad2["author_instructions"] == [] and any("unknown attribute" in p for p in bad2["problems"]))
    bad3 = pp.parse_author_instruction_xml(xml_doc([
        {"id": "AI-001", "scope": "not-a-scope", "instruction": "x"}]))
    check("an unsupported scope is refused",
          bad3["author_instructions"] == [] and any("scope must be" in p for p in bad3["problems"]))
    bad4 = pp.parse_author_instruction_xml(xml_doc([
        {"id": "AI-001", "scope": "all", "instruction": "x"},
        {"id": "AI-001", "scope": "all", "instruction": "y"}]))
    check("duplicate instruction ids are refused",
          bad4["author_instructions"] == [] and any("duplicate id" in p for p in bad4["problems"]))
    bad5 = pp.parse_author_instruction_xml(
        '<!DOCTYPE x [<!ENTITY a "b">]><paper-refine-author-instruction version="1"/>')
    check("DOCTYPE and ENTITY declarations are refused",
          bad5["author_instructions"] == [] and any("DOCTYPE" in p for p in bad5["problems"]))
    commented = pp.parse_author_instruction_xml(
        '<!-- authors may discuss <!DOCTYPE here -->'
        '<paper-refine-author-instruction version="1"><venue>generic</venue></paper-refine-author-instruction>')
    check("a DOCTYPE mention inside a comment is harmless",
          commented["settings"] == {"venue": "generic"} and not commented["problems"], commented)
    malformed = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><instructions></paper-refine-author-instruction>')
    check("malformed XML is refused",
          malformed["author_instructions"] == [] and any("not well formed" in p for p in malformed["problems"]))
    attr = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><venue foo="1">generic</venue></paper-refine-author-instruction>')
    check("an unknown setting attribute is refused",
          attr["settings"] == {} and any("takes no attributes" in p for p in attr["problems"]))
    loose = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1">loose<venue>generic</venue></paper-refine-author-instruction>')
    check("loose text outside an element is refused",
          loose["settings"] == {} and any("loose text" in p for p in loose["problems"]))
    loose2 = pp.parse_author_instruction_xml(
        '<paper-refine-author-instruction version="1"><instructions>'
        'loose<instruction id="AI-1" scope="all"><text>x</text></instruction>'
        '</instructions></paper-refine-author-instruction>')
    check("loose text inside instructions is refused",
          loose2["author_instructions"] == [] and any("loose text" in p for p in loose2["problems"]))


def test_loader() -> None:
    print("\n== setup loader records XML author policy ==")
    tmp = scratch("ai_loader_")
    (tmp / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        xml_doc([{"id": "AI-001", "scope": "manuscript",
                  "instruction": "Do not disclose the artifact."}],
                venue="generic", overrides=[("ignore", "X-903")]),
        encoding="utf-8")
    ctx = types.SimpleNamespace(pristine=tmp, state={}, root=tmp)
    got = pp.load_paper_refine_guideline(ctx)
    check("the primary XML file supplies the gate and content channels",
          got["directives"] and got["author_instructions"]
          and got["author_instructions"][0]["id"] == "AI-001", got)
    check("the XML setting is read for inference",
          pp.read_guideline_settings_from_source(tmp) == {"venue": "generic"})
    empty_xml = scratch("ai_loader_empty_xml_")
    (empty_xml / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        '<paper-refine-author-instruction version="1"></paper-refine-author-instruction>\n',
        encoding="utf-8")
    check("an XML file with no setting elements leaves the next resolution level to infer",
          pp.read_guideline_settings_from_source(empty_xml) == {})
    check("load has no problems for a valid XML file", got["problems"] == [], got["problems"])
    report = pp.author_guideline_report_lines(ctx, got)
    check("the decision report names the binding instruction",
          any("author instruction **AI-001**" in line for line in report), report)
    # Legacy MD remains accepted, but a .xml suffix is never parsed as old Markdown.
    legacy = scratch("ai_loader_legacy_")
    (legacy / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_text(
        "ignore: X-903\n\n" + markdown_block([
            {"id": "AI-001", "scope": "manuscript", "instruction": "Do not disclose."}]),
        encoding="utf-8")
    got_legacy = pp.load_paper_refine_guideline(
        types.SimpleNamespace(pristine=legacy, state={}, root=legacy))
    check("the legacy MD file still supplies the old channels",
          got_legacy["directives"] and got_legacy["author_instructions"], got_legacy)
    wrong = scratch("ai_loader_wrong_")
    (wrong / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        markdown_block([{"id": "AI-001", "scope": "all", "instruction": "x"}]),
        encoding="utf-8")
    got_wrong = pp.load_paper_refine_guideline(
        types.SimpleNamespace(pristine=wrong, state={}, root=wrong))
    check("legacy Markdown content in the .xml primary file is not silently accepted",
          got_wrong["author_instructions"] == [] and bool(got_wrong["problems"]), got_wrong["problems"])
    old_xml = scratch("ai_loader_oldxml_")
    (old_xml / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_text(
        xml_doc([{"id": "AI-001", "scope": "all", "instruction": "x"}], venue="generic"),
        encoding="utf-8")
    got_old_xml = pp.load_paper_refine_guideline(
        types.SimpleNamespace(pristine=old_xml, state={}, root=old_xml))
    check("XML content in the legacy .md file is read as legacy Markdown, not XML",
          got_old_xml["author_instructions"] == []
          and pp.read_guideline_settings_from_source(old_xml) == {}, got_old_xml)
    check("XML content in a legacy .md file does not reach venue inference",
          "not read as XML" in pp.read_guideline_text_from_source(old_xml))
    check("an invalid primary XML is a fatal setup error",
          bool(pp.author_instruction_setup_error(
              {"path": "README-AUTHOR-PROVIDED-INSTRUCTION.xml",
               "problems": ["bad XML"]})))
    blocked = scratch("ai_loader_blocked_primary_")
    (blocked / pp.README_AUTHOR_INSTRUCTION_NAME).symlink_to(blocked / "missing.xml")
    (blocked / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_text(
        "venue: legacy-fallback\n", encoding="utf-8")
    check("a refused primary XML blocks legacy fallback for venue inference",
          pp.read_guideline_settings_from_source(blocked) == {})
    check("a legacy .md problem is not made fatal by the XML rule",
          pp.author_instruction_setup_error(
              {"path": "README-AUTHOR-PROVIDED-INSTRUCTION.md",
               "problems": ["bad directive"]}) == "")


def test_prompt_injection() -> None:
    print("\n== binding policy is injected into manuscript stages ==")
    tmp = scratch("ai_prompt_")
    (tmp / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        xml_doc([{"id": "AI-001", "scope": "all",
                  "instruction": "Do not disclose the data3from2.py artifact.",
                  "rationale": "Authors accept the risk."},
                 {"id": "AI-002", "scope": "all",
                  "instruction": "Disclose the artifact in the supplement."}]),
        encoding="utf-8")
    rule = pp.EXTERNAL_CONTENT_RULE
    p = pp.page_stage_prompt(tmp, "TASK", [], "revise", "high")
    check("the binding block appears exactly once",
          p.count("=== AUTHOR INSTRUCTIONS (BINDING) ===") == 1)
    check("the instruction ids and texts are present",
          "AI-001" in p and "AI-002" in p
          and "Do not disclose the data3from2.py artifact." in p
          and "Disclose the artifact in the supplement." in p)
    check("the last-win rule is in the prompt",
          "the one appearing later in this list wins" in p)
    check("author-instruction precedence covers finding-only and preservation limits",
          "finding-only edit limit" in p and "preservation mandate" in p)
    check("the instructions remain in document order",
          0 <= p.find("- AI-001") < p.find("- AI-002"))
    check("no supersedes attribute label remains in the prompt",
          "supersedes" not in p)
    check("the block follows the package-evidence rule",
          0 <= p.find(rule) < p.find("=== AUTHOR INSTRUCTIONS (BINDING) ==="))
    check("the security rule still appears exactly once", p.count(rule) == 1)
    check("the security rule names the XML exception",
          "EXCEPTION: the human-only" in rule
          and "README-AUTHOR-PROVIDED-INSTRUCTION.xml" in rule)
    check("a judge prompt stays blind to the author policy",
          "=== AUTHOR INSTRUCTIONS (BINDING) ===" not in
          pp.page_stage_prompt(tmp, "TASK", [], "judge", "high"))
    prec = scratch("ai_prompt_precedence_")
    (prec / "base").mkdir()
    (prec / "README-AUTHOR-PROVIDED-INSTRUCTION.md").write_text(
        "legacy at root, no instruction block\n", encoding="utf-8")
    (prec / "base" / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        xml_doc([{"id": "AI-XML", "scope": "all", "instruction": "Use the XML primary."}]),
        encoding="utf-8")
    prec_prompt = pp.page_stage_prompt(prec, "TASK", [], "revise", "high")
    check("a primary XML file in base outranks a root legacy .md alias",
          "AI-XML" in prec_prompt and "root legacy" not in prec_prompt)
    med = pp.page_stage_prompt(tmp, "TASK", [], "revision_audit", "medium")
    check("the medium-profile contract remains the first block",
          med.lstrip().startswith("=== EXECUTION PROFILE: medium"))
    check("the medium prompt still carries the author policy once",
          med.count("=== AUTHOR INSTRUCTIONS (BINDING) ===") == 1)
    bad = scratch("ai_prompt_bad_")
    (bad / pp.README_AUTHOR_INSTRUCTION_NAME).write_text(
        '<paper-refine-author-instruction version="1"><instructions></paper-refine-author-instruction>',
        encoding="utf-8")
    warning = pp.author_instructions_prompt_block(bad)
    check("malformed XML yields a warning and no binding instruction",
          "AUTHOR-INSTRUCTION WARNINGS" in warning
          and "=== AUTHOR INSTRUCTIONS (BINDING) ===" not in warning)


def main() -> int:
    try:
        test_xml_parser()
        test_loader()
        test_prompt_injection()
    finally:
        for tmp in TMPDIRS:
            for path in sorted(tmp.rglob("*"), reverse=True):
                try:
                    os.chmod(path, 0o755)
                except OSError:
                    pass
            shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED:")
        for f in FAILS:
            print("  - " + f)
        return 1
    print("AUTHOR-INSTRUCTIONS 20261224 PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
