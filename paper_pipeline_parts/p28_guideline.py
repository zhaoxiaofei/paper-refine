# -*- coding: utf-8 -*-
# Part 28/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals.
#
# Manual overrides: `README-AUTHOR-PROVIDED-INSTRUCTION.xml` at the source package root.
from __future__ import annotations

import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
import xml.parsers.expat as _expat
from pathlib import Path


# README-AUTHOR-PROVIDED-INSTRUCTION.xml — author policy and overrides
#
# The source package root (the parent of `raw-data/`) may carry one special
# file, `README-AUTHOR-PROVIDED-INSTRUCTION.xml`, holding explicit manual-override
# instructions (for example "tolerate FMT-ST1", "ignore conflict-of-interest")
# and zero or one structured `<instructions>` XML block of binding content
# instructions. The legacy .md alias may instead carry the older HTML-comment
# JSON block. It is DATA, not manuscript prose and not a revised surface.
# The primary XML file is parsed with its declared schema; the legacy .md alias
# keeps the free-form Markdown `ignore:`/`tolerate:` parser. XML comments and
# Markdown prose are documentation. A gate override only DOWNGRADES a reported
# item -- it never changes the ranking key, a digest, a pin, or a read-only
# input. The XML instructions block is injected into manuscript stage prompts as
# the authors' binding content policy; judge prompts stay blind. Conflicting
# content instructions are resolved by document order (later wins).
#
# The file is READ-ONLY, like the raw-data evidence area: setup may create a
# default template when NO author instruction exists at all, but nothing ever
# rewrites an existing file. A changed/unrecorded/symlinked/oversized file is
# reported and refused; the bytes stay untouched. `PAPER-REFINE-GUIDELINE.md`
# is accepted as a read-only LEGACY alias at the package root or in raw-data/.
# ---------------------------------------------------------------------
README_AUTHOR_INSTRUCTION_NAME = "README-AUTHOR-PROVIDED-INSTRUCTION.xml"
#: Read-only legacy spellings, accepted only when the primary name is absent.
#: `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md` is what every package made
#: before 2026-12-13 carries; the other two predate it.
PAPER_REFINE_GUIDELINE_LEGACY_NAMES = (
    "README-AUTHOR-PROVIDED-INSTRUCTION.md",
    "README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md",
    "README-REVISION-GUIDELINE.md",
    "PAPER-REFINE-GUIDELINE.md")
PAPER_REFINE_GUIDELINE_MAX_BYTES = 256 * 1024
# Structured, binding author content policies.  The block is an HTML comment so
# its JSON never renders as manuscript text; the parser reads it only outside a
# Markdown fence.  Unknown fields and malformed blocks are refused, not guessed.
AUTHOR_INSTRUCTION_BLOCK_OPEN = "<!-- paper-refine-author-instructions"
AUTHOR_INSTRUCTION_BLOCK_CLOSE = "-->"
AUTHOR_INSTRUCTION_SCHEMA_VERSION = 1
AUTHOR_INSTRUCTION_SCOPES = ("manuscript", "supplementary", "cover_letter",
                             "submission", "all")
AUTHOR_INSTRUCTION_MAX_TOTAL_CHARS = 12000
AUTHOR_INSTRUCTION_MAX_TEXT_CHARS = 4000
AUTHOR_INSTRUCTION_MAX_RATIONALE_CHARS = 2000
# The generated template is XML with explanatory comments. XML comments are
# documentation, so the guidance cannot become an active setting or override;
# the author replaces the comments with the elements they want.
README_AUTHOR_INSTRUCTION_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<paper-refine-author-instruction version="1">
  <!--
    Author-provided instruction file for one paper-refine corpus.

    This file is READ-ONLY evidence and is never submitted. Keep it at the
    package root, beside raw-data/ and the submit-* files. The pipeline copies
    it to non-revised/ and records its digest at setup. A human operator may
    edit it before setup; no command rewrites it or adopts an edited copy.

    XML comments like this one are documentation. The parser ignores them.
    Add real elements after this comment closes. Do not delete the comment
    delimiters and turn this guidance into loose XML text.

    Optional submission decision:
      <venue>...</venue>
      <journal>...</journal>
      <article-type>...</article-type>
    Values here outrank an automated inference. Command line, environment and
    the carried paper-refine.config.json still take precedence.
    New authors should use README-AUTHOR-PROVIDED-INSTRUCTION.xml. The old
    README-AUTHOR-PROVIDED-INSTRUCTION.md spelling is a legacy alias.

    Optional gate overrides:
      <override action="ignore" target="X-903"/>
      <override action="tolerate" target="FMT-ST1"/>
    action is ignore or tolerate. target is a finding id, a check/rule code or
    one of: conflict-of-interest, anonymity, word-count, formatting, statistics.
    ignore removes the item from the gate; tolerate keeps it advisory.

    Optional binding content instructions:
      <instructions>
        <instruction id="AI-001" scope="all">
          <text>Write the instruction here.</text>
          <rationale>Optional reason.</rationale>
        </instruction>
      </instructions>
    scope is manuscript, supplementary, cover_letter, submission or all.
    id must be unique. If two instructions have overlapping scope and conflict,
    the later instruction in document order wins. Use at most one <instructions>
    block; omit it when there are no content instructions. The block is injected
    into review, revision, repair, integration,
    rewrite, audit and journal-response prompts; it is not injected into blinded
    judge prompts. It may direct what is disclosed or emphasized but cannot
    authorize fabrication, source-data changes, role changes, secret disclosure
    or a schema change. Every applied id is recorded.

    Do not use DOCTYPE or ENTITY declarations. Escape XML special characters
    in text: use &amp; for ampersand and &lt; for less-than. Malformed XML,
    unknown elements/attributes, duplicate ids and invalid scopes make setup
    fail; fix this file and rerun setup.

    See the generated README-DIRECTORY-STRUCTURE.md in non-revised/ for the read-only contract.
  -->
</paper-refine-author-instruction>
"""
_GUIDELINE_TARGET_ID_RE = re.compile(r"^[FX]-\d{3,}$", re.I)
# A single digit after the separator is a real rule code (`PKG-1`, `AUTH-1`,
# `SUB-0`, `REV-1`): the old `(?:[-_][A-Z0-9]+)*\d+` let the repeated group
# consume the only digit, so those targets were rejected as unknown while
# `PKG-18` matched. The optional separator before the final digit run carries
# that shape; finding ids stay case-insensitive like the ID pattern above.
_GUIDELINE_TARGET_CHECK_RE = re.compile(
    r"^[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)*[-_]?\d+[a-z]?$", re.I)
# Class aliases the guideline may name instead of one id/check. They are the
# classes the pipeline already reports; a class is matched against the item's
# rule/code/kind/detail text, never invented.
GUIDELINE_CLASS_ALIASES = {
    "conflict-of-interest": ("conflict of interest", "conflict-of-interest", "conflicted",
                             "competing interest", "coi"),
    "anonymity": ("anonymity", "anonymized", "anonymised", "blinding", "judge view"),
    "word-count": ("word count", "word-count", "fmt-m19", "over the cap", "over-limit"),
    "formatting": ("fmt-", "formatting"),
    "statistics": ("p-value", "p value", "statistic", "wilcoxon", "holm", "fmt-st1"),
}


def _guideline_candidate_paths(ctx) -> list:
    """Every accepted guideline path, primary spellings before legacy aliases.

    `README-AUTHOR-PROVIDED-INSTRUCTION.xml` is primary at the source package root
    or inside `raw-data/`; the legacy spellings are read-only aliases and are
    accepted only when the primary name is absent. A copy at the OPERATOR root
    is deliberately not read: the binding policy names only the source package
    root (the parent of `raw-data/`).
    """
    pristine = getattr(ctx, "pristine", None)
    if not pristine:
        return []
    base = Path(pristine)
    raw = base / RAW_DATA_DIR
    out = [base / README_AUTHOR_INSTRUCTION_NAME,
           raw / README_AUTHOR_INSTRUCTION_NAME]
    out += [base / name for name in PAPER_REFINE_GUIDELINE_LEGACY_NAMES]
    out += [raw / name for name in PAPER_REFINE_GUIDELINE_LEGACY_NAMES]
    # A copy at the OPERATOR root is deliberately not read: the binding policy
    # names only the source package root (the parent of `raw-data/`), so a file
    # beside `pipeline_config.json` must not suppress a reported item.
    return out


def _guideline_effective_candidate_paths(ctx) -> list:
    """Primary spellings only when any primary entry exists (even a symlink).

    The legacy spellings are accepted only when the primary name is absent: a
    present-but-refused primary (a symlink, FIFO or directory) must stop the
    scan instead of falling through to a legacy alias.
    """
    paths = _guideline_candidate_paths(ctx)
    if any(os.path.lexists(p) for p in paths[:2]):
        return paths[:2]
    return paths


def guideline_oversized_problem(ctx) -> str:
    """Named failure for an accepted guideline over the read budget, else "".

    The policy says a changed, added, deleted or OVERSIZED guideline is refused
    and fails pristine_integrity. Setup records the oversized file in the
    manifest (it is still a pristine byte), so the manifest comparison alone
    passed while every command silently read no overrides (F01).
    """
    for p in _guideline_effective_candidate_paths(ctx):
        try:
            if p.is_symlink() or not p.is_file():
                continue
            size = p.stat().st_size
        except OSError:
            continue
        if size > PAPER_REFINE_GUIDELINE_MAX_BYTES:
            try:
                rel = p.relative_to(ctx.pristine).as_posix()
            except (AttributeError, TypeError, ValueError):
                rel = p.name
            return (f"read-only guideline is oversized: {rel} is {size} bytes "
                    f"(limit {PAPER_REFINE_GUIDELINE_MAX_BYTES}); it was refused "
                    f"and not read")
    return ""


def _strip_guideline_markup(text: str) -> list:
    """(lineno, line) pairs with HTML comments and fenced blocks removed.

    A free-form Markdown document may document the syntax inside a fenced code
    block or an HTML comment. Those are EXAMPLES, never directives.
    """
    out = []
    fence = None
    in_comment = False
    for lineno, raw in enumerate(str(text or "").splitlines(), 1):
        line = raw
        if in_comment:
            # A comment opened OUTSIDE a fence may close here; an unclosed
            # comment INSIDE a fence is never scanned (fence state wins).
            end = line.find("-->")
            if end < 0:
                continue
            line = line[end + 3:]
            in_comment = False
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        m = re.match(r"^(```+|~~~+)", stripped)
        if m:
            fence = m.group(1)
            continue
        # Multi-line HTML comment state, plus inline `<!-- ... -->` spans,
        # only outside a fenced example. An unclosed comment inside a fence
        # used to blank the closing fence and swallow every later directive
        # (F36).
        while True:
            start = line.find("<!--")
            if start < 0:
                break
            end = line.find("-->", start + 4)
            if end < 0:
                line = line[:start]
                in_comment = True
                break
            line = line[:start] + line[end + 3:]
        stripped = line.strip()
        m = re.match(r"^(```+|~~~+)", stripped)
        if m:
            fence = m.group(1)[:3]
            continue
        out.append((lineno, line))
    return out


AUTHOR_INSTRUCTION_XML_ROOT = "paper-refine-author-instruction"


def looks_like_xml_guideline(text) -> bool:
    """Whether the bytes are the XML policy file rather than legacy Markdown.

    XML permits comments and processing instructions in the prolog before the
    root element; the old prefix test read a file beginning with a comment as
    Markdown and silently dropped every policy setting (F31).
    """
    stripped = str(text or "").lstrip("\ufeff \t\r\n")
    while stripped.startswith("<!--") or stripped.startswith("<?"):
        if stripped.startswith("<!--"):
            end = stripped.find("-->")
            step = 3
        else:
            end = stripped.find("?>")
            step = 2
        if end < 0:
            return False
        stripped = stripped[end + step:].lstrip("\ufeff \t\r\n")
    return stripped.startswith("<" + AUTHOR_INSTRUCTION_XML_ROOT)


def _guideline_target_kind(target: str):
    if _GUIDELINE_TARGET_ID_RE.match(target):
        return "finding", target.upper()
    if target.lower() in GUIDELINE_CLASS_ALIASES:
        return "class", target.lower()
    if _GUIDELINE_TARGET_CHECK_RE.match(target):
        return "check", target.upper()
    return "", target


def parse_author_instruction_xml(text: str) -> dict:
    """Parse the XML author-policy file.

    XML comments are documentation, never policy.  The root is
    `<paper-refine-author-instruction version="1">`; active children are
    `<venue>`, `<journal>`, `<article-type>`, `<override>` and zero or one
    `<instructions>` block; all children are optional.  The file is all-or-nothing:
    a malformed document, unknown element/attribute or invalid instruction refuses
    every setting, override and instruction in it.
    """
    raw = str(text or "")
    declaration_scan = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    declaration_scan = re.sub(r"<!\[CDATA\[.*?\]\]>", "", declaration_scan, flags=re.S).upper()
    if "<!DOCTYPE" in declaration_scan or "<!ENTITY" in declaration_scan:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": ["XML author instruction must not contain a DOCTYPE or ENTITY declaration"]}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": [f"XML author instruction is not well formed: {exc}"]}
    # ElementTree does not retain source line numbers; a parallel expat pass
    # records every start tag in document order so decisions and applied
    # override records point at the real XML line instead of line 0.
    _line_of = {}
    try:
        _starts = []
        _parser = _expat.ParserCreate()
        _parser.StartElementHandler = (
            lambda _name, _attrs: _starts.append((_name, _parser.CurrentLineNumber)))
        _parser.Parse(raw, True)
        for _elem, (_name, _line) in zip(root.iter(), _starts):
            if _elem.tag == _name:
                _line_of[id(_elem)] = _line
    except Exception:                                             # noqa: BLE001
        _line_of = {}
    if root.tag != AUTHOR_INSTRUCTION_XML_ROOT:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": [f"XML root must be <{AUTHOR_INSTRUCTION_XML_ROOT}>"]}
    unknown_root_attrs = sorted(set(root.attrib) - {"version"})
    if unknown_root_attrs:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": ["XML root has unknown attribute(s): " + ", ".join(unknown_root_attrs)]}
    if root.attrib.get("version") != "1":
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": ["XML author instruction requires version=\"1\" on its root"]}
    if (root.text or "").strip():
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": ["XML author instruction must not have loose text outside its elements"]}
    problems = []
    settings = {}
    directives = []
    instructions = []
    seen_settings = set()
    seen_instruction_block = False
    seen_ids = set()
    total_chars = 0
    for child in list(root):
        tag = child.tag
        if tag in ("venue", "journal", "article-type"):
            if tag in seen_settings:
                problems.append(f"XML element <{tag}> appears more than once")
                continue
            seen_settings.add(tag)
            if child.attrib:
                problems.append(f"XML element <{tag}> takes no attributes")
                continue
            value = (child.text or "").strip()
            if not value:
                problems.append(f"XML element <{tag}> must contain a value")
                continue
            if len(child):
                problems.append(f"XML element <{tag}> must contain text only")
                continue
            key = "article_type" if tag == "article-type" else tag
            settings[key] = value
            continue
        if tag == "override":
            extra = sorted(set(child.attrib) - {"action", "target"})
            if extra:
                problems.append("XML <override> has unknown attribute(s): " + ", ".join(extra))
                continue
            action = (child.attrib.get("action") or "").strip().lower()
            if action not in ("ignore", "tolerate"):
                problems.append("XML <override> action must be 'ignore' or 'tolerate'")
                continue
            target = (child.attrib.get("target") or "").strip()
            if not target:
                problems.append("XML <override> requires a target attribute")
                continue
            kind, target = _guideline_target_kind(target)
            if not kind:
                problems.append(
                    f"XML <override> target {target!r} is not a finding id, check/rule code or class")
                continue
            if (child.text or "").strip() or len(child):
                problems.append("XML <override> must be empty; put its action and target in attributes")
                continue
            directives.append({"action": action, "target": target, "target_kind": kind,
                               "reason": "", "line": _line_of.get(id(child), 1) or 1})
            continue
        if tag == "instructions":
            if seen_instruction_block:
                problems.append("XML <instructions> appears more than once")
                continue
            seen_instruction_block = True
            if child.attrib:
                problems.append("XML <instructions> takes no attributes")
                continue
            if (child.text or "").strip():
                problems.append("XML <instructions> must not have loose text before its first instruction")
                continue
            for item in list(child):
                if (item.tail or "").strip():
                    problems.append("XML <instructions> must not have loose text between instruction elements")
                if item.tag != "instruction":
                    problems.append(f"XML <instructions> contains unknown element <{item.tag}>")
                    continue
                extra = sorted(set(item.attrib) - {"id", "scope"})
                if extra:
                    problems.append("XML <instruction> has unknown attribute(s): " + ", ".join(extra))
                    continue
                ident = (item.attrib.get("id") or "").strip()
                if not re.match(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$", ident):
                    problems.append("XML <instruction> id must match ^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
                    continue
                if ident.lower() in seen_ids:
                    problems.append(f"XML <instruction> duplicate id {ident!r}")
                    continue
                scope = (item.attrib.get("scope") or "").strip()
                if scope not in AUTHOR_INSTRUCTION_SCOPES:
                    problems.append("XML <instruction> scope must be one of "
                                    + ", ".join(AUTHOR_INSTRUCTION_SCOPES))
                    continue
                if (item.text or "").strip():
                    problems.append("XML <instruction> must not have loose text before its first child element")
                    continue
                texts, rationales = [], []
                for part in list(item):
                    if (part.tail or "").strip():
                        problems.append("XML <instruction> must not have loose text between child elements")
                    if part.tag == "text":
                        if len(part) or part.attrib:
                            problems.append("XML <text> must contain plain text only")
                            continue
                        texts.append((part.text or "").strip())
                    elif part.tag == "rationale":
                        if len(part) or part.attrib:
                            problems.append("XML <rationale> must contain plain text only")
                            continue
                        rationales.append((part.text or "").strip())
                    else:
                        problems.append(f"XML <instruction> contains unknown element <{part.tag}>")
                if len(texts) != 1:
                    problems.append("XML <instruction> requires exactly one <text> element")
                    continue
                if len(rationales) > 1:
                    problems.append("XML <instruction> accepts at most one <rationale> element")
                    continue
                instruction = texts[0]
                rationale = rationales[0] if rationales else ""
                if not instruction:
                    problems.append("XML <text> must not be empty")
                    continue
                if len(instruction) > AUTHOR_INSTRUCTION_MAX_TEXT_CHARS:
                    problems.append(f"XML <text> is longer than {AUTHOR_INSTRUCTION_MAX_TEXT_CHARS} characters")
                    continue
                if len(rationale) > AUTHOR_INSTRUCTION_MAX_RATIONALE_CHARS:
                    problems.append(f"XML <rationale> is longer than {AUTHOR_INSTRUCTION_MAX_RATIONALE_CHARS} characters")
                    continue
                total_chars += len(instruction) + len(rationale)
                seen_ids.add(ident.lower())
                instructions.append({"id": ident, "scope": scope,
                                     "instruction": instruction, "rationale": rationale,
                                     "line": _line_of.get(id(item), 1) or 1})
            continue
        problems.append(f"XML author instruction contains unknown element <{tag}>")
    for child in list(root):
        if (child.tail or "").strip():
            problems.append(f"XML <{child.tag}> has loose text after it")
    if problems:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": problems}
    if total_chars > AUTHOR_INSTRUCTION_MAX_TOTAL_CHARS:
        return {"directives": [], "settings": {}, "author_instructions": [],
                "problems": [f"XML author instructions exceed the "
                             f"{AUTHOR_INSTRUCTION_MAX_TOTAL_CHARS}-character total limit"]}
    return {"directives": directives, "settings": settings,
            "author_instructions": instructions, "problems": []}


def parse_paper_refine_guideline(text: str, *, force_markdown: bool = False) -> dict:
    """Parse the XML policy or the legacy Markdown directive lines.

    The primary XML file is delegated to `parse_author_instruction_xml`. For
    the legacy Markdown alias, a directive is a line whose first meaningful token
    (after an optional bullet) is `ignore`/`tolerate` followed by `:` or `=`
    (or, for the previously accepted legacy form, by whitespace when the next
    token is a target). Headings, blockquotes and every other line are prose and
    are ignored, exactly as the binding policy states. An unknown target on a
    separated DIRECTIVE line is a recorded problem, never a silent no-op; an
    unseparated line whose next word is not a target is ordinary prose.
    """
    if not force_markdown and looks_like_xml_guideline(text):
        parsed = parse_author_instruction_xml(text)
        return {"directives": parsed["directives"], "problems": parsed["problems"],
                "settings": parsed["settings"]}
    directives, problems = [], []
    # Author decisions the LLM must not overrule: `journal:`, `venue:` and
    # `article-type:` are SETTINGS, not reported-item overrides. They are read
    # before any inference and win over it (2026-12-13).
    settings = {}
    for lineno, raw in _strip_guideline_markup(text):
        stripped = raw.strip()
        if not stripped:
            continue
        ms = re.match(
            r"^(?:[-*+]\s+)?(journal|venue|article[-_ ]?type)\s*[:=]\s*(.+?)\s*$",
            stripped, re.I)
        if ms:
            key = ms.group(1).lower().replace("_", "-").replace(" ", "-")
            key = "article_type" if key == "article-type" else key
            value = ms.group(2).strip().strip("`").strip()
            if value:
                settings[key] = value
                directives.append({"action": "set", "target": key,
                                   "target_kind": "setting", "reason": value,
                                   "line": lineno})
            continue
        m = re.match(
            r"^(?:[-*+]\s+)?(ignore|tolerate)"
            r"(?:\s*([:=])\s*(.*)|\s+(.+))$",
            stripped, re.I)
        if not m:
            # A title, a paragraph, a Notes section, a table: documentation.
            continue
        action = m.group(1).lower()
        separator = m.group(2)
        body = (m.group(3) if m.group(3) is not None
                else (m.group(4) or "")).strip()
        if not body:
            if separator is not None:
                # A separated directive with no target is a malformed directive,
                # never a silent no-op (F22).
                problems.append(
                    f"line {lineno}: {action} directive is missing a target; use a "
                    f"finding id (F-002), a check/rule code (FMT-ST1, PKG-18, M32) "
                    f"or a class ({', '.join(sorted(GUIDELINE_CLASS_ALIASES))})")
            continue
        # The target is the first token; the rest is the human reason.
        parts = body.split(None, 1)
        target = parts[0].strip().strip(",;`")
        reason = parts[1].strip() if len(parts) > 1 else ""
        kind = ""
        if _GUIDELINE_TARGET_ID_RE.match(target):
            kind, target = "finding", target.upper()
        elif target.lower() in GUIDELINE_CLASS_ALIASES:
            kind, target = "class", target.lower()
        elif _GUIDELINE_TARGET_CHECK_RE.match(target):
            kind, target = "check", target.upper()
        else:
            if separator is None:
                # The legacy no-separator form is accepted only for a
                # target-shaped token. "ignore this paragraph" is prose, not a
                # malformed directive, so it must not become a problem.
                continue
            problems.append(f"line {lineno}: unknown target {target!r}; use a finding id "
                            f"(F-002), a check/rule code (FMT-ST1, PKG-18, M32) or a "
                            f"class ({', '.join(sorted(GUIDELINE_CLASS_ALIASES))})")
            continue
        directives.append({"action": action, "target": target, "target_kind": kind,
                           "reason": reason, "line": lineno})
    return {"directives": directives, "problems": problems, "settings": settings}


def _guideline_unfenced_lines(text: str):
    """Yield (lineno, raw) for lines outside Markdown fences.

    The structured author-instruction example in the generated template lives
    inside a fenced block; this keeps it an example instead of a live policy.
    """
    fence = None
    for lineno, raw in enumerate(str(text or "").splitlines(), 1):
        stripped = raw.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        m = re.match(r"^(```+|~~~+)", stripped)
        if m:
            fence = m.group(1)[:3]
            continue
        yield lineno, raw


def _author_instruction_blocks(text: str):
    """Return (blocks, problems) for the structured instruction block.

    A block is one top-level HTML comment whose first line is exactly
    `<!-- paper-refine-author-instructions` and whose JSON ends at `-->`.
    Blank lines and fences inside the comment are not expected; the JSON itself
    is the payload.  This is deliberately separate from the old `ignore:` /
    `tolerate:` parser, which treats HTML comments as documentation.
    """
    blocks, problems = [], []
    current, start = None, 0
    for lineno, raw in _guideline_unfenced_lines(text):
        stripped = raw.strip()
        if current is None:
            if not stripped.startswith(AUTHOR_INSTRUCTION_BLOCK_OPEN):
                continue
            rest = stripped[len(AUTHOR_INSTRUCTION_BLOCK_OPEN):].strip()
            if AUTHOR_INSTRUCTION_BLOCK_CLOSE in rest:
                blocks.append((lineno, rest.split(AUTHOR_INSTRUCTION_BLOCK_CLOSE, 1)[0].strip()))
                continue
            current, start = ([rest] if rest else []), lineno
            continue
        if AUTHOR_INSTRUCTION_BLOCK_CLOSE in raw:
            before, after = raw.split(AUTHOR_INSTRUCTION_BLOCK_CLOSE, 1)
            current.append(before)
            blocks.append((start, "\n".join(current).strip()))
            current = None
            if after.strip():
                problems.append(
                    f"line {lineno}: unexpected text after the author-instruction "
                    f"block close; use one block and keep only whitespace after -->")
        else:
            current.append(raw)
    if current is not None:
        problems.append(
            f"line {start}: unterminated author-instruction block; add the closing -->")
    return blocks, problems


def _author_instruction_item_error(idx: int, message: str) -> str:
    return f"instructions[{idx}]: {message}"


def parse_author_instructions(text: str, *, force_markdown: bool = False) -> dict:
    """Parse the XML instructions or the legacy Markdown JSON block.

    XML is parsed by `parse_author_instruction_xml`. Legacy Markdown prose and
    fenced examples never create an instruction, and the HTML-comment JSON block
    is all-or-nothing: a malformed schema, unknown field or duplicate id refuses
    it, so a typo cannot silently drop one policy.
    """
    if not force_markdown and looks_like_xml_guideline(text):
        parsed = parse_author_instruction_xml(text)
        return {"instructions": parsed["author_instructions"],
                "problems": parsed["problems"]}
    blocks, problems = _author_instruction_blocks(text)
    if not blocks:
        return {"instructions": [], "problems": problems}
    if len(blocks) > 1:
        return {"instructions": [], "problems": problems + [
            "multiple author-instruction blocks found; use exactly one "
            "`<!-- paper-refine-author-instructions ... -->` block"]}
    start_line, body = blocks[0]
    try:
        data = json.loads(body)
    except (TypeError, ValueError) as exc:
        return {"instructions": [], "problems": problems + [
            f"line {start_line}: author-instruction block is not valid JSON: {exc}"]}
    if not isinstance(data, dict):
        return {"instructions": [], "problems": problems + [
            f"line {start_line}: the author-instruction block must be a JSON object"]}
    allowed_top = {"version", "instructions"}
    unknown_top = sorted(set(data) - allowed_top)
    if unknown_top:
        return {"instructions": [], "problems": problems + [
            f"line {start_line}: unknown field(s) in the author-instruction block: "
            + ", ".join(unknown_top)]}
    version = data.get("version")
    if isinstance(version, bool) or version != AUTHOR_INSTRUCTION_SCHEMA_VERSION:
        return {"instructions": [], "problems": problems + [
            f"line {start_line}: author-instruction block version must be "
            f"{AUTHOR_INSTRUCTION_SCHEMA_VERSION}"]}
    items = data.get("instructions")
    if not isinstance(items, list):
        return {"instructions": [], "problems": problems + [
            f"line {start_line}: `instructions` must be a JSON array"]}
    allowed_item = {"id", "scope", "instruction", "rationale"}
    out, seen = [], set()
    total_chars = 0
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            problems.append(_author_instruction_item_error(idx, "must be a JSON object"))
            continue
        missing = sorted({"id", "scope", "instruction"} - set(item))
        if missing:
            problems.append(_author_instruction_item_error(
                idx, "missing required field(s): " + ", ".join(missing)))
            continue
        unknown = sorted(set(item) - allowed_item)
        if unknown:
            problems.append(_author_instruction_item_error(
                idx, "unknown field(s): " + ", ".join(unknown)))
            continue
        ident = item.get("id")
        if not isinstance(ident, str) or not re.match(
                r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$", ident.strip()):
            problems.append(_author_instruction_item_error(
                idx, "id must match ^[A-Za-z][A-Za-z0-9_.:-]{0,63}$"))
            continue
        ident = ident.strip()
        if ident.lower() in seen:
            problems.append(_author_instruction_item_error(idx, f"duplicate id {ident!r}"))
            continue
        scope = item.get("scope")
        if scope not in AUTHOR_INSTRUCTION_SCOPES:
            problems.append(_author_instruction_item_error(
                idx, "scope must be one of " + ", ".join(AUTHOR_INSTRUCTION_SCOPES)))
            continue
        instruction = item.get("instruction")
        if not isinstance(instruction, str) or not instruction.strip():
            problems.append(_author_instruction_item_error(
                idx, "instruction must be a non-empty string"))
            continue
        instruction = instruction.strip()
        if len(instruction) > AUTHOR_INSTRUCTION_MAX_TEXT_CHARS:
            problems.append(_author_instruction_item_error(
                idx, f"instruction is longer than {AUTHOR_INSTRUCTION_MAX_TEXT_CHARS} characters"))
            continue
        rationale = item.get("rationale", "")
        if rationale is None:
            rationale = ""
        if not isinstance(rationale, str):
            problems.append(_author_instruction_item_error(
                idx, "rationale must be a string when present"))
            continue
        rationale = rationale.strip()
        if len(rationale) > AUTHOR_INSTRUCTION_MAX_RATIONALE_CHARS:
            problems.append(_author_instruction_item_error(
                idx, f"rationale is longer than {AUTHOR_INSTRUCTION_MAX_RATIONALE_CHARS} characters"))
            continue
        total_chars += len(instruction) + len(rationale)
        seen.add(ident.lower())
        out.append({"id": ident, "scope": scope, "instruction": instruction,
                    "rationale": rationale, "line": start_line})
    if problems:
        return {"instructions": [], "problems": problems}
    if total_chars > AUTHOR_INSTRUCTION_MAX_TOTAL_CHARS:
        return {"instructions": [], "problems": [
            f"line {start_line}: author instructions exceed the "
            f"{AUTHOR_INSTRUCTION_MAX_TOTAL_CHARS}-character total limit"]}
    return {"instructions": out, "problems": []}


def publish_author_guideline(ctx, package_dir) -> str:
    """Copy the pristine guideline into a published corpus so it TRAVELS.

    The guideline is bookkeeping for identity purposes (excluded from the
    corpus digest, the judged bytes and the submission), but the author's
    overrides and their venue/journal/article-type decision must reach the next
    run seeded from this corpus. The FIRST accepted spelling found in the
    pristine copy is copied at the same relative path and made read-only; the
    return value is that path ("" when the root carries no guideline).
    """
    pkg = Path(package_dir)
    pristine = Path(str(getattr(ctx, "pristine", "") or ""))
    if not str(pristine) or not pristine.is_dir() or not pkg.is_dir():
        return ""
    state = getattr(ctx, "state", None)
    man = state.get("source_manifest") if isinstance(state, dict) else None
    man_files = man.get("files") if isinstance(man, dict) else None
    for src in _guideline_effective_candidate_paths(ctx):
        try:
            if src.is_symlink() or not src.is_file():
                continue
            if src.stat().st_size > PAPER_REFINE_GUIDELINE_MAX_BYTES:
                continue
            rel = src.relative_to(pristine)
            data = read_regular_file(src,
                                     max_bytes=PAPER_REFINE_GUIDELINE_MAX_BYTES)
        except (OSError, ValueError):
            continue
        # The same setup-time integrity/size boundary the guidline readers
        # enforce: a guideline changed after setup is READ-ONLY evidence and
        # must not be copied into the next corpus.
        if isinstance(man_files, dict):
            try:
                _rel = _guideline_rel(ctx, src)
            except Exception:                                  # noqa: BLE001
                _rel = rel.as_posix()
            recorded = man_files.get(_rel) or man_files.get(src.name)
            if recorded is None or hashlib.sha256(data).hexdigest() != recorded:
                continue
        dst = pkg / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        # The guideline is also accepted inside `raw-data/`, and the published
        # corpus keeps its evidence areas READ-ONLY. Creating the atomic temp
        # file there needs the parent's write bit; the context manager adds it
        # for the write and restores it afterwards.
        with writable_parent_for_replace(dst):
            write_bytes_atomic(dst, data)
        os.chmod(dst, 0o444)
        return rel.as_posix()
    return ""


def _guideline_source_candidate_paths(source) -> list:
    base = Path(source)
    raw = base / RAW_DATA_DIR
    out = [base / README_AUTHOR_INSTRUCTION_NAME,
           raw / README_AUTHOR_INSTRUCTION_NAME]
    if any(os.path.lexists(p) for p in out):
        return out
    out += [base / name for name in PAPER_REFINE_GUIDELINE_LEGACY_NAMES]
    out += [raw / name for name in PAPER_REFINE_GUIDELINE_LEGACY_NAMES]
    return out


def author_instruction_setup_error(guideline: dict) -> str:
    """A fatal setup message for an invalid primary XML policy, else ""."""
    gl = guideline or {}
    path = str(gl.get("path") or "")
    if not path.lower().endswith(".xml"):
        return ""
    problems = list(gl.get("problems") or [])
    if not problems:
        return ""
    return "invalid XML author instruction: " + "; ".join(str(p) for p in problems)


def _guideline_source_effective_candidate_paths(source) -> list:
    """Primary XML paths when one exists; otherwise all legacy spellings.

    A present-but-refused primary (symlink, FIFO, directory) must stop the
    fallback to a legacy alias, exactly as the setup-time loader does.  The
    inference-time helper reads a SOURCE before `ctx.pristine` exists, so it
    cannot use `_guideline_effective_candidate_paths`.
    """
    paths = _guideline_source_candidate_paths(source)
    if any(os.path.lexists(p) for p in paths[:2]):
        return paths[:2]
    return paths


def guideline_source_label(source) -> str:
    """The actual accepted filename at SOURCE, for inference trace messages."""
    if not source:
        return README_AUTHOR_INSTRUCTION_NAME
    for p in _guideline_source_effective_candidate_paths(source):
        try:
            if p.is_symlink() or not p.is_file():
                continue
        except OSError:
            continue
        return p.name
    return README_AUTHOR_INSTRUCTION_NAME


def read_guideline_settings_from_source(source) -> dict:
    """`journal`/`venue`/`article-type` settings from a SOURCE package root.

    Setup reads them BEFORE the pristine copy exists (the venue is resolved
    before anything is created), so this walks the same candidate spellings the
    loader accepts: primary names first, then the read-only legacy aliases.
    """
    for p in _guideline_source_effective_candidate_paths(source):
        try:
            if p.is_symlink() or not p.is_file():
                continue
            text = read_text_bounded(p, limit=PAPER_REFINE_GUIDELINE_MAX_BYTES)
        except OSError:
            continue
        if text is None:
            continue
        if p.suffix.lower() == ".xml":
            return (parse_author_instruction_xml(text).get("settings") or {})
        return (parse_paper_refine_guideline(text, force_markdown=True).get("settings") or {})
    return {}


def _render_xml_guideline_for_inference(text: str) -> str:
    parsed = parse_author_instruction_xml(text)
    lines = []
    for key, label in (("venue", "venue"), ("journal", "journal"),
                       ("article_type", "article-type")):
        value = (parsed.get("settings") or {}).get(key)
        if value:
            lines.append(f"{label}: {value}")
    if parsed.get("problems"):
        lines.append("The XML author instruction has unresolved problem(s): "
                     + "; ".join(parsed["problems"]))
    if not lines:
        return "No venue, journal or article-type decision is recorded in the XML author instruction."
    return "\n".join(lines)


def read_guideline_text_from_source(source, limit: int = 4000) -> str:
    """The guideline's own decision text, for the inference prompt (bounded)."""
    for p in _guideline_source_effective_candidate_paths(source):
        try:
            if p.is_symlink() or not p.is_file():
                continue
            text = read_text_bounded(p, limit=PAPER_REFINE_GUIDELINE_MAX_BYTES)
        except OSError:
            continue
        if text:
            if p.suffix.lower() == ".xml":
                return _render_xml_guideline_for_inference(text)[:limit]
            if looks_like_xml_guideline(text):
                return ("This legacy Markdown file contains XML content; it is not read as XML. "
                        "Rename it to README-AUTHOR-PROVIDED-INSTRUCTION.xml and reformat it.")[:limit]
            return text[:limit]
    return ""


def load_paper_refine_guideline(ctx) -> dict:
    """Read the author-provided instruction from the source root (never required).

    `README-AUTHOR-PROVIDED-INSTRUCTION.xml` is primary;
    `README-AUTHOR-PROVIDED-INSTRUCTION.md`,
    `README-AUTHOR-COMPLETED-REVISION-GUIDELINE.md`,
    `README-REVISION-GUIDELINE.md` and `PAPER-REFINE-GUIDELINE.md` are read-only
    legacy aliases at the package root or inside `raw-data/`.  The
    return value carries both the gate directives and the validated structured
    `author_instructions` block.
    """
    ignored = []
    for p in _guideline_effective_candidate_paths(ctx):
        try:
            if p.is_symlink():
                # A symlinked directive file is a recorded problem, not a silent
                # absence: the file is DATA and a link is not an accepted source
                # (an unreadable directive must never read as "no overrides").
                ignored.append(f"{p}: the guideline is a symlink; it was not read")
                continue
            if not p.is_file():
                if os.path.lexists(p):
                    # A FIFO/directory at a guideline path is refused like the
                    # symlink branch above, not silently treated as absent (F36).
                    ignored.append(f"{p}: the guideline is not a regular file; "
                                   f"it was not read")
                continue
            if p.stat().st_size > PAPER_REFINE_GUIDELINE_MAX_BYTES:
                return {"found": True, "path": str(p), "text": "", "directives": [],
                        "author_instructions": [],
                        "problems": ignored + [f"{p}: the guideline is larger than "
                                               f"{PAPER_REFINE_GUIDELINE_MAX_BYTES} "
                                               f"bytes; it was not read"]}
        except OSError as exc:
            return {"found": True, "path": str(p), "text": "", "directives": [],
                    "author_instructions": [],
                    "problems": ignored + [f"{p}: the guideline could not be read ({exc})"]}
        # A command that reported "NOT adopted" must not then apply the edited
        # bytes. `ensure_paper_refine_guideline` already refuses a changed or
        # added file; this loader is the other reader of the same evidence, so
        # it enforces the SAME setup-time digest before returning directives
        # (F02). Refusing here also keeps the applied-override record free of a
        # directive the command said it did not adopt.
        _state = getattr(ctx, "state", None)
        _man = _state.get("source_manifest") if isinstance(_state, dict) else None
        _man_files = _man.get("files") if isinstance(_man, dict) else None
        if isinstance(_man_files, dict):
            _rel = _guideline_rel(ctx, p)
            _recorded = _man_files.get(_rel) or _man_files.get(p.name)
            if _recorded is None:
                return {"found": True, "path": str(p), "text": "", "directives": [],
                        "author_instructions": [],
                        "problems": ignored + [
                            f"{_rel}: the guideline is not in the setup-time manifest; a "
                            f"read-only guideline may not be added after setup"]}
            try:
                _current = hashlib.sha256(read_regular_file(p)).hexdigest()
            except OSError:
                return {"found": True, "path": str(p), "text": "", "directives": [],
                        "author_instructions": [],
                        "problems": ignored + [
                            f"{p}: the guideline could not be read, so its integrity "
                            f"cannot be verified"]}
            if _current != _recorded:
                return {"found": True, "path": str(p), "text": "", "directives": [],
                        "author_instructions": [],
                        "problems": ignored + [
                            f"{_rel}: the guideline changed after setup; it is READ-ONLY "
                            f"evidence and the change was NOT adopted. Restore its "
                            f"original bytes (or start a fresh pipeline root)."]}
        text = read_text_bounded(p, limit=PAPER_REFINE_GUIDELINE_MAX_BYTES)
        if text is None:
            return {"found": True, "path": str(p), "text": "", "directives": [],
                    "author_instructions": [],
                    "problems": ignored + [f"{p}: the guideline could not be read "
                                           f"(permission, size or symlink refusal); it "
                                           f"was NOT treated as no overrides"]}
        if p.suffix.lower() == ".xml":
            parsed_xml = parse_author_instruction_xml(text)
            return {"found": True, "path": str(p), "text": text,
                    "directives": parsed_xml["directives"],
                    "author_instructions": parsed_xml["author_instructions"],
                    "problems": ignored + parsed_xml["problems"]}
        parsed = parse_paper_refine_guideline(text, force_markdown=True)
        author = parse_author_instructions(text, force_markdown=True)
        return {"found": True, "path": str(p), "text": text,
                "directives": parsed["directives"],
                "author_instructions": author["instructions"],
                "problems": ignored + parsed["problems"] + author["problems"]}
    if ignored:
        return {"found": True, "path": None, "text": "", "directives": [],
                "author_instructions": [], "problems": ignored}
    return {"found": False, "path": None, "text": "", "directives": [],
            "author_instructions": [], "problems": []}


def _sandbox_author_instruction_candidates(sandbox) -> list:
    """Likely locations of the author instruction in a stage sandbox."""
    try:
        root = Path(str(sandbox))
    except (TypeError, ValueError):
        return []
    names = [README_AUTHOR_INSTRUCTION_NAME, *PAPER_REFINE_GUIDELINE_LEGACY_NAMES]
    bases = [root, root / "base", root / "non-revised", root / "raw-data",
             root / "base" / "raw-data", root / "non-revised" / "raw-data",
             root / "source"]
    out = []
    for name in names:
        for base in bases:
            p = base / name
            if p not in out:
                out.append(p)
    return out


def read_author_instructions_from_sandbox(sandbox) -> dict:
    """Read the structured block for prompt injection.

    This is the prompt-side reader, not the setup-time integrity check: it skips
    links and unreadable/oversized files rather than following them, and it
    returns problems instead of inventing a policy.  The first readable file
    wins, matching the primary-before-legacy order used by `setup`.
    """
    candidates = _sandbox_author_instruction_candidates(sandbox)
    # Mirror `_guideline_effective_candidate_paths`: when any primary XML entry
    # exists, even as a symlink/FIFO/directory, the legacy Markdown aliases are
    # NOT authoritative. A refused primary must report its own problem instead
    # of silently falling through and injecting legacy instructions.
    _primary = [p for p in candidates if p.name == README_AUTHOR_INSTRUCTION_NAME]
    if any(os.path.lexists(p) for p in _primary):
        candidates = _primary
    for p in candidates:
        try:
            if p.is_symlink() or not p.is_file():
                if os.path.lexists(p):
                    return {"found": True, "path": str(p), "instructions": [],
                            "problems": [f"{p}: author instruction is a symlink or "
                                         f"not a regular file; it was not read"]}
                continue
            if p.stat().st_size > PAPER_REFINE_GUIDELINE_MAX_BYTES:
                return {"found": True, "path": str(p), "instructions": [],
                        "problems": [f"{p}: author instruction is larger than "
                                     f"{PAPER_REFINE_GUIDELINE_MAX_BYTES} bytes; it was not read"]}
            text = read_text_bounded(p, limit=PAPER_REFINE_GUIDELINE_MAX_BYTES)
        except OSError:
            continue
        if text is None:
            return {"found": True, "path": str(p), "instructions": [],
                    "problems": [f"{p}: author instruction could not be read"]}
        if p.suffix.lower() == ".xml":
            parsed = parse_author_instruction_xml(text)
            return {"found": True, "path": str(p),
                    "instructions": parsed["author_instructions"],
                    "problems": parsed["problems"]}
        parsed = parse_author_instructions(text, force_markdown=True)
        return {"found": True, "path": str(p),
                "instructions": parsed["instructions"],
                "problems": parsed["problems"]}
    return {"found": False, "path": None, "instructions": [], "problems": []}


def author_instructions_prompt_block(sandbox) -> str:
    """The binding author-policy block injected into manuscript stage prompts.

    The block is deliberately explicit about its own precedence: the author's
    structured content decisions control the manuscript stages, while the
    ordinary package text remains evidence.  It never overrides safety or
    provenance limits.  A malformed block is surfaced as a warning, not acted on.
    """
    info = read_author_instructions_from_sandbox(sandbox)
    instructions = info.get("instructions") or []
    problems = info.get("problems") or []
    if not instructions and not problems:
        return ""
    lines = []
    if instructions:
        lines.extend([
            "=== AUTHOR INSTRUCTIONS (BINDING) ===",
            "",
            "Source: " + str(info.get("path") or README_AUTHOR_INSTRUCTION_NAME),
            "",
            "The following are the authors' own structured content instructions. Apply them to "
            "this session. Where one conflicts with a finding, reviewer comment, general "
            "recommendation or any other instruction in this session -- including a finding-only "
            "edit limit or a preservation mandate -- the author instruction controls, except that "
            "it cannot authorize fabrication, alteration of source data, a change of role or "
            "scope, exposure of secrets, or a change to the output schema. If two author "
            "instructions have "
            "overlapping scope and conflict, the one appearing later in this list wins. "
            "Do not treat compliance with an instruction as a defect. Record the winning "
            "instruction id in your report when two instructions conflict.",
            "",
        ])
        for item in instructions:
            lines.append(f"- {item.get('id')} [{item.get('scope')}]: "
                         f"{item.get('instruction')}")
            if item.get("rationale"):
                lines.append(f"  Rationale: {item.get('rationale')}")
        lines.append("")
    if problems:
        lines.extend([
            "=== AUTHOR-INSTRUCTION WARNINGS (NOT APPLIED) ===",
            "",
            "The structured author-instruction block was refused; no instruction from it is "
            "binding. Report this to the operator rather than guessing at the author's intent.",
            "",
        ])
        lines.extend(f"- {p}" for p in problems)
        lines.append("")
    return "\n".join(lines)


def author_guideline_report_lines(ctx, guideline: dict) -> list:
    """Decision-report lines for the author policy file."""
    gl = guideline or {}
    if not gl.get("found"):
        return []
    lines = ["## 4b. Manual overrides (`README-AUTHOR-PROVIDED-INSTRUCTION.xml`)", ""]
    lines.append(f"The operator/author file `{gl.get('path')}` was read as DATA. A "
                 f"`tolerate` target is still reported but no longer gates; an `ignore` "
                 f"target is removed from the gated findings. The ranking key, the pin "
                 f"and every read-only input are unchanged. Binding content instructions "
                 f"are applied to the review/revision stages and recorded here, not in "
                 f"the gate.")
    lines.append("")
    for d in gl.get("directives") or ():
        lines.append(f"- `{d['action']}` **{d['target']}** ({d['target_kind']})")
    for ai in gl.get("author_instructions") or ():
        lines.append(f"- author instruction **{ai.get('id')}** "
                     f"({ai.get('scope')}): {ai.get('instruction')}")
    for problem in gl.get("problems") or ():
        lines.append(f"- IGNORED DIRECTIVE: {problem}")
    for applied in ((getattr(ctx, "state", {}) or {}).get(
            "guideline_gate_overrides") or []):
        lines.append(f"- APPLIED: `{applied.get('action')}` {applied.get('target')} -- "
                     f"{str(applied.get('item') or '')[:200]}")
    lines.append("")
    return lines


def inject_author_instruction_block(prompt: str, block: str) -> str:
    """Put a binding author-policy block immediately after the security rule."""
    if not block:
        return prompt
    rule = ensure_external_content_rule("")
    if rule and rule in prompt:
        return prompt.replace(rule, rule + "\n" + block, 1)
    return block + prompt


def _guideline_rel(ctx, path: Path) -> str:
    try:
        return path.relative_to(ctx.pristine).as_posix()
    except (AttributeError, TypeError, ValueError):
        return path.name


def _enforce_guideline_readonly(path: Path) -> str:
    """Clear every write bit on an existing guideline; "" on success."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o222:
            os.chmod(path, mode & ~0o222)
        return ""
    except OSError as exc:
        return f"{path}: its read-only mode could not be set ({exc})"


def ensure_paper_refine_guideline(ctx, *, create: bool = False) -> dict:
    """Verify (and, at setup only, create once) the read-only guideline.

    The file is READ-ONLY evidence, like `raw-data/`. This helper therefore

    * never rewrites an existing file -- a changed byte string is a read-only
      boundary violation, refused with its old bytes intact;
    * at run/decide time never adopts a file that setup did not record (an
      added file is an integrity violation, not an override); `setup` itself is
      building the baseline, so it accepts the operator's existing bytes and the
      manifest hash that follows records them;
    * never replaces a symlink or a non-regular entry;
    * refuses a file over `PAPER_REFINE_GUIDELINE_MAX_BYTES` BEFORE reading it;
    * clears write bits on every accepted branch, so the promised 0444 cannot
      silently stay 0666.

    `create=True` is used by `setup` ONLY, and only when no guideline (new or
    legacy, root or raw-data) exists. `run`/`decide` pass the default: they
    verify, they never create or edit. Returned `action` is one of `created`,
    `present`, `absent` or `refused`.
    """
    pristine = getattr(ctx, "pristine", None)
    if not pristine:
        return {"action": "refused", "path": None,
                "problem": "no pristine root on the context"}
    candidates = _guideline_effective_candidate_paths(ctx)
    existing = next((p for p in candidates if p.is_symlink() or p.exists()), None)
    if existing is None:
        if not create:
            return {"action": "absent", "path": None, "problem": None}
        path = Path(pristine) / README_AUTHOR_INSTRUCTION_NAME
        try:
            write_text_atomic(path, README_AUTHOR_INSTRUCTION_TEMPLATE)
            os.chmod(path, 0o444)
        except OSError as exc:
            # A refused creation must not leave the template behind: the caller
            # reports "refused", so a later command would otherwise see the
            # very override file the helper said it did not adopt (F34).
            try:
                path.unlink()
            except OSError:
                pass
            return {"action": "refused", "path": str(path),
                    "problem": f"{path}: the guideline template could not be created ({exc})"}
        _note_guideline_action(ctx, "created", path)
        return {"action": "created", "path": str(path), "problem": None}
    if existing.is_symlink():
        return {"action": "refused", "path": str(existing),
                "problem": (f"{existing}: the guideline is a symlink; it was not read "
                            f"and was not replaced")}
    if not existing.is_file():
        return {"action": "refused", "path": str(existing),
                "problem": (f"{existing}: the guideline is not a regular file; it was "
                            f"not read and was not replaced")}
    try:
        size = existing.stat().st_size
    except OSError as exc:
        return {"action": "refused", "path": str(existing),
                "problem": f"{existing}: the guideline could not be read ({exc})"}
    if size > PAPER_REFINE_GUIDELINE_MAX_BYTES:
        return {"action": "refused", "path": str(existing),
                "problem": (f"{existing}: the guideline is larger than "
                            f"{PAPER_REFINE_GUIDELINE_MAX_BYTES} bytes; it was not read")}
    rel = _guideline_rel(ctx, existing)
    state = getattr(ctx, "state", None)
    man = state.get("source_manifest") if isinstance(state, dict) else None
    man_files = man.get("files") if isinstance(man, dict) else None
    recorded = None
    if isinstance(man_files, dict):
        recorded = man_files.get(rel) or man_files.get(existing.name)
    if recorded is None:
        if not create:
            # An unrecorded file is not an operator override: it was added after
            # the read-only baseline. Adopting it at run/decide time would let
            # any writer create a findings-suppression channel, so it is refused.
            return {"action": "refused", "path": str(existing),
                    "problem": (f"{rel}: the guideline is not in the setup-time "
                                f"manifest; a read-only guideline may not be added "
                                f"after setup")}
        # setup is BUILDING the baseline: accept the operator's bytes unchanged
        # and let the manifest hash that follows record them.
        mode_problem = _enforce_guideline_readonly(existing)
        if mode_problem:
            return {"action": "refused", "path": str(existing), "problem": mode_problem}
        return {"action": "present", "path": str(existing), "problem": None}
    try:
        current = hashlib.sha256(read_regular_file(existing)).hexdigest()
    except OSError:
        return {"action": "refused", "path": str(existing),
                "problem": (f"{existing}: the guideline could not be read, so its "
                            f"integrity cannot be verified")}
    if current != recorded:
        return {"action": "refused", "path": str(existing),
                "problem": (f"{rel}: the guideline changed after setup; it is READ-ONLY "
                            f"evidence and the change was NOT adopted. Restore its "
                            f"original bytes (or start a fresh pipeline root).")}
    mode_problem = _enforce_guideline_readonly(existing)
    if mode_problem:
        return {"action": "refused", "path": str(existing), "problem": mode_problem}
    return {"action": "present", "path": str(existing), "problem": None}


def _note_guideline_action(ctx, action: str, path: Path) -> None:
    """Record a setup-time creation in the root's own log (never a corpus)."""
    state = getattr(ctx, "state", None)
    if not isinstance(state, dict):
        return
    detail = f"{action} {README_AUTHOR_INSTRUCTION_NAME} at the pristine root"
    # `Ctx.log` trims the log to a bounded history; a direct append would grow it
    # without limit. Unit callers pass a plain namespace, so fall back to it.
    log_method = getattr(ctx, "log", None)
    if callable(log_method):
        log_method(f"guideline-{action}", detail=detail)
        return
    log = state.setdefault("log", [])
    if isinstance(log, list):
        log.append({"ts": utcnow(), "event": f"guideline-{action}", "run_id": None,
                    "detail": detail})


def ensure_guideline_for_command(ctx, command: str) -> dict:
    """Verify the read-only guideline before a writing command; never edit it."""
    info = ensure_paper_refine_guideline(ctx, create=False)
    problem = info.get("problem")
    if problem:
        print(f"[{command}] WARNING: {problem}")
    elif info.get("action") == "absent":
        print(f"[{command}] manual overrides:        "
              f"{README_AUTHOR_INSTRUCTION_NAME} is absent (no overrides)")
    return info


def guideline_matches(target: str, kind: str, *texts) -> bool:
    """Does one override target name this item?"""
    target = str(target or "").strip()
    if not target:
        return False
    hay = "\n".join(str(t or "") for t in texts).lower()
    if kind in ("finding", "check"):
        # An exact token, so `M3` does not match `M32`.
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(target.lower())
                         + r"(?![A-Za-z0-9])", hay) is not None
    if kind == "class":
        needles = GUIDELINE_CLASS_ALIASES.get(target, (target,))
        for n in needles:
            # Short single-word aliases (`coi`, `holm`) are ordinary substrings
            # of other words: `coincide` contains `coi` and `Stockholm` contains
            # `holm`, so an unrelated finding was silently overridden. Match
            # those with token boundaries; phrases and prefixes (`fmt-`) keep
            # their deliberate substring semantics.
            if re.fullmatch(r"[a-z]{1,4}", str(n or "")):
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(n)
                             + r"(?![A-Za-z0-9])", hay):
                    return True
            elif n in hay:
                return True
        return False
    return False


def _first_guideline_match(directives, *texts) -> dict:
    """The first directive in an already-loaded list that names these texts."""
    for d in directives or ():
        if guideline_matches(d["target"], d["target_kind"], *texts):
            return d
    return {}


def _record_applied_guideline(ctx, applied) -> None:
    """Record an applied directive on the root state (decision.json/report)."""
    state = getattr(ctx, "state", None)
    if not isinstance(state, dict) or not applied:
        return
    bucket = state_container(state, "guideline_gate_overrides", list)
    # The document is part of the applied finding's identity (F60): one
    # directive can suppress the same rule on two different documents, and the
    # old key stored only the first.
    seen = {(str(a.get("item") or a.get("rule") or ""), str(a.get("target")),
             a.get("line"), str(a.get("document") or "")) for a in bucket}
    for a in applied:
        key = (str(a.get("item") or a.get("rule") or ""), str(a.get("target")),
               a.get("line"), str(a.get("document") or ""))
        if key not in seen:
            bucket.append(a)
            seen.add(key)


def apply_guideline_to_residuals(ctx, residuals: dict) -> dict:
    """Downgrade/remove gated residuals the guideline overrides.

    `tolerate` moves the item to the advisory list (still printed); `ignore`
    removes it from both. The applied directive is recorded under
    `residuals["guideline_overrides"]`, so the decision says exactly which
    instruction suppressed which item.
    """
    if not isinstance(residuals, dict):
        return residuals
    directives = load_paper_refine_guideline(ctx).get("directives") or []
    if not directives:
        return residuals
    kept_gating, kept_advisory, applied, ignored = [], [], [], set()
    for item in residuals.get("gating") or []:
        d = _first_guideline_match(directives, item)
        if d:
            applied.append({"item": str(item)[:300], "action": d["action"],
                            "target": d["target"], "line": d["line"]})
            if d["action"] == "tolerate":
                kept_advisory.append(item)
            else:
                ignored.add(item)
            continue
        kept_gating.append(item)
    for item in residuals.get("advisory") or []:
        d = _first_guideline_match(directives, item)
        if d:
            applied.append({"item": str(item)[:300], "action": d["action"],
                            "target": d["target"], "line": d["line"]})
            if d["action"] == "ignore":
                ignored.add(item)
                continue
        kept_advisory.append(item)
    residuals["gating"] = kept_gating
    residuals["advisory"] = kept_advisory
    residuals["items"] = [x for x in (residuals.get("items") or []) if x not in ignored]
    residuals["count"] = len(residuals["items"])
    residuals["gating_count"] = len(kept_gating)
    residuals["advisory_count"] = len(kept_advisory)
    if applied:
        residuals["guideline_overrides"] = applied
        _record_applied_guideline(ctx, applied)
    return residuals


def apply_guideline_to_readiness(ctx, readiness: dict) -> dict:
    """Apply the guideline to package readiness findings.

    `tolerate` makes a finding ADVISORY (reported, never gated); `ignore`
    removes it from the findings list (and therefore from the gate) while the
    applied directive is recorded. The `--require-ready` gate is unchanged:
    it still blocks on every remaining non-advisory finding.
    """
    if not isinstance(readiness, dict):
        return readiness
    directives = load_paper_refine_guideline(ctx).get("directives") or []
    if not directives:
        return readiness
    kept, applied = [], []
    for f in readiness.get("findings") or []:
        # A REV-1/REV-2 readiness row carries the finding id in `item` and the
        # rule/status in `check`/`status`; the matcher used to pass only
        # rule/detail/document, so `ignore: F-002` never named its own row.
        d = _first_guideline_match(directives, f.get("rule"), f.get("detail"),
                                   f.get("document"), f.get("item"), f.get("check"),
                                   f.get("status"))
        if d:
            applied.append({"rule": f.get("rule"), "document": f.get("document"),
                            "action": d["action"], "target": d["target"],
                            "line": d["line"]})
            if d["action"] == "tolerate":
                f = dict(f)
                f["advisory"] = True
                f["guideline_override"] = d["target"]
                kept.append(f)
            continue
        kept.append(f)
    readiness["findings"] = kept
    if applied:
        blocking = [f for f in kept if not f.get("advisory")]
        readiness["guideline_overrides"] = applied
        readiness["blocking_findings"] = len(blocking)
        readiness["advisory_findings"] = len(kept) - len(blocking)
        # The count was computed BEFORE the override; an ignored evidence-only
        # row otherwise stayed in `evidence_only_findings` beside a findings
        # list that no longer contains it.
        readiness["evidence_only_findings"] = mark_evidence_only_advisory(kept)
        # The verdict was computed BEFORE the override: a tolerated finding is
        # advisory now, so `submission_ready` must be recomputed or the status
        # readme keeps saying NOT READY while every blocker is tolerated.
        readiness["submission_ready"] = not blocking
        _record_applied_guideline(ctx, applied)
    return readiness


def apply_guideline_to_gate_problems(ctx, problems: list) -> list:
    """Remove gate blockers the guideline tolerates/ignores; record the override.

    Blocker strings are the pipeline's own prose; matching a target against
    their text is the same rule the readiness findings use. `tolerate` and
    `ignore` both stop the item from gating: the matched item is REMOVED from
    the returned list and recorded on `state["guideline_gate_overrides"]` (which
    decision.json reports). The returned list never carries a marker -- any
    non-empty list is a blocker to `decide_certification`.
    """
    if not isinstance(problems, list):
        return problems
    directives = load_paper_refine_guideline(ctx).get("directives") or []
    if not directives:
        return problems
    kept, applied = [], []
    for p in problems:
        d = _first_guideline_match(directives, p)
        if d:
            applied.append({"item": str(p)[:300], "action": d["action"],
                            "target": d["target"], "line": d["line"]})
            continue
        kept.append(p)
    if applied:
        # NEVER append a marker to `problems`: the caller passes the returned
        # list to `decide_certification`, and ANY non-empty list is a blocker.
        # A tolerated/ignored item must stop gating; record the suppression on
        # the root state (decision.json reports it) instead of re-gating it.
        state = getattr(ctx, "state", None)
        if isinstance(state, dict):
            bucket = state_container(state, "guideline_gate_overrides", list)
            seen = {(str(a.get("item")), str(a.get("target")), a.get("line"))
                    for a in bucket}
            for a in applied:
                key = (str(a.get("item")), str(a.get("target")), a.get("line"))
                if key not in seen:
                    bucket.append(a)
                    seen.add(key)
    return kept

def readiness_gate_problems(readiness: dict, require_ready: bool) -> list:
    """The `--require-ready` gate: package findings as decision blockers."""
    if not require_ready or (readiness or {}).get("submission_ready"):
        return []
    findings = (readiness or {}).get("findings") or []
    # Only non-advisory findings gate; naming an advisory ("reported, never
    # gated") rule as the refusal reason, and counting it in the total, made
    # the message describe a different decision than the one computed.
    blocking = [f for f in findings if not f.get("advisory")]
    if not blocking:
        return []
    return [f"{len(blocking)} package-level finding(s) in the published package "
            f"(--require-ready): "
            + "; ".join(f"{f.get('rule')} on {f.get('document') or '(package)'}"
                        for f in blocking[:4])]



def champion_producing_run(ctx: Ctx, final: dict) -> dict:
    """The run record that produced the champion (its ledger is the source).

    Resolved from the pin, which records `produced_by_run` when the champion is
    a fresh arm (a rewrites/revise/integrate run). A champion that IS the round
    base or the pristine original has no producing run: its open items are the
    ones its own frozen review filed, which `collect_residuals` already carries.
    """
    stored = (final or {}).get("stored") or {}
    pin = (final or {}).get("pin") or {}
    rec = find_pin(ctx, stored.get("pin_id")) or pin or {}
    rid = rec.get("produced_by_run") if isinstance(rec, dict) else None
    run = (ctx.state.get("runs") or {}).get(rid) if rid else None
    return run or {}



def _open_item_rows(value) -> list:
    """Row dicts from ANY revision-ledger shape the contract accepts.

    A bare list of rows, rows under a synonym key (`coverage`, `rows`,
    `findings`, `ledger`, ...) and a mapping keyed by finding id are all legal;
    `revision_ledger_problems()` accepts them, so this reader must too.
    """
    rows = []

    row_keys = ("id", "check", "verdict", "final_status", "status")

    def looks_like_row(v: dict) -> bool:
        # A mapping keyed by finding id plus a top-level metadata key
        # ({"status": "complete", "F-001": {...}}) carries row-key names but is
        # a MAPPING: treating it as one row consumed the ledger and all F-* rows
        # disappeared. An explicit id/check always makes it a row; otherwise a
        # row key is trusted only when no value is itself a per-id row dict.
        if "id" in v or "check" in v:
            return True
        if any(isinstance(item, dict) and str(key) not in row_keys
               for key, item in v.items()):
            return False
        return any(k in v for k in row_keys)

    def take(v) -> None:
        if isinstance(v, list):
            rows.extend(r for r in v if isinstance(r, dict))
        elif isinstance(v, dict):
            if looks_like_row(v):
                rows.append(v)
            else:
                for key, item in v.items():
                    if isinstance(item, dict):
                        row = dict(item)
                        row.setdefault("id", key)
                        rows.append(row)

    if isinstance(value, list):
        take(value)
    elif isinstance(value, dict):
        # ONE row container is the ledger: `coverage` is the status table and
        # `findings` is metadata for the same ids. Merging both made the
        # metadata rows overwrite the status rows (every item then looked
        # un-statused), so stop at the first container that yields rows.
        for key in ("coverage", "rows", "findings", "ledger", "coverage_table",
                    "items", "results"):
            if key in value:
                take(value[key])
                if rows:
                    break
        if not rows:
            take(value)
    return [r for r in rows if str(r.get("id") or "").strip()]


# ---- the legacy README-declaration scan fallback -------------------------
def _declared_manuscript_documents(files) -> list:
    """Package files that can actually be the submitted manuscript.

    The declaration's plausibility used to be "at least one declared file has a
    manuscript suffix", and `.txt` is one: `Only logs/*.txt will be submitted`
    was honoured while the real `main.docx` was carried-but-not-submitted and
    then unlinked from the journal submission (F144). A file counts only when
    its role is `main` (not cover/supplementary), it is not bookkeeping/aux/
    README/evidence, and it is either a strong document format or a `.md`/`.txt`
    outside a log/scratch bucket.
    """
    out = []
    for rel in files:
        p = Path(str(rel))
        ext = p.suffix.lower()
        if ext not in MANUSCRIPT_DOC_EXTS:
            continue
        # A document explicitly declared submission:false is not part of the
        # submitted set; it cannot make a README declaration plausible.
        try:
            _decl = declared_document_role(p.name)
        except NameError:
            _decl = ()
        if _decl and _decl[1] is False:
            continue
        if package_document_role(p.name) != "main":
            continue
        if (is_non_manuscript_rel(str(rel)) or is_bookkeeping_name(p.name)
                or _is_aux_doc(p.name) or is_non_shippable_name(p.name)
                or _DECLARED_FIGURE_NAME_RE.search(p.name)):
            continue
        if ext in _STRONG_MANUSCRIPT_DOC_EXTS:
            out.append(str(rel))
        elif not _NON_DOCUMENT_DIR_RE.search(str(rel).replace("\\", "/")):
            out.append(str(rel))
    return out


def legacy_declared_submission_set(root: Path) -> dict:
    """LEGACY scan fallback: the submitted-file set the package README declares.

    Used ONLY for a pre-migration package that carries no `submi*` path. The
    submission ASSEMBLY never calls this reader: `prefix_submission_set` is the
    submission rule, and it refuses an empty set. This fallback keeps the old
    README-declaration scan behavior so a legacy root stays readable.

    Returns {"declared": bool, "patterns": [...], "files": [rel paths],
    "carried_not_submitted": [rel paths], "ignored_reason": str|None,
    "readme": rel path|None}. `files` are package-relative paths matching the
    declared extglob patterns; everything else the package carries is NOT part
    of the submission (the operator's rule), which is what the submission-surface
    scans then use.
    """
    root = Path(root)
    out = {"declared": False, "patterns": [], "files": [], "carried_not_submitted": [],
           "ignored_reason": None, "readme": None}
    if not root.is_dir():
        return out
    # EVERY readme is a candidate, and every declaration contributes. A later
    # `README_SUBMISSION.md` must be able to add a pattern the general README
    # does not mention.
    readmes = []
    try:
        candidates = sorted(p for p in root.iterdir()
                            if p.is_file() and is_non_submitted_readme_name(p.name)
                            and not is_author_to_complete_readme_name(p.name))
    except OSError:
        return out

    def declaration_patterns(text: str) -> list:
        """Globs attached to a "will be submitted" statement.

        Earlier code took every backtick glob in the first matching README, so
        an unrelated example (`fig-*.png`, `*.log`) changed the submitted set.
        Walk the sentence that carries the declaration and the immediately
        following pattern lines; stop at the next prose line. The glob may sit
        before OR after the hint (`Only `ms-*.docx` will be submitted` and
        `The following will be submitted: `ms-*.docx`` are both declarations).
        """
        def globs_in(fragment: str) -> list:
            out = [
                token.strip()
                for token_match in re.finditer(r"`([^`\n]{2,200})`", fragment)
                for token in (token_match.group(1),)
                # A `[0-9]` class is a valid glob too; the token prefilter
                # omitted brackets so the declaration was rejected (F25).
                if ("*" in token or "?" in token or "@(" in token or "[" in token)
                and _extglob_to_regex(token.strip()) is not None
            ]
            # A fenced block carries BARE glob lines (`ms-*.docx`), and a
            # bullet may put its description after the glob. Accept the first
            # whitespace-delimited token when it is a valid glob.
            bare = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", str(fragment or "")).strip()
            tok = bare.split()[0].strip(",;") if bare.split() else ""
            if tok and "`" not in tok \
                    and ("*" in tok or "?" in tok or "@(" in tok or "[" in tok) \
                    and _extglob_to_regex(tok) is not None and tok not in out:
                out.append(tok)
            return out

        found = []
        for match in SUBMISSION_DECLARATION_HINT_RE.finditer(text):
            line_start = text.rfind("\n", 0, match.start()) + 1
            lines = text[line_start:].splitlines()[:24]
            if not lines:
                continue
            first = lines[0]
            local_start = match.start() - line_start
            # A pattern's own dot (`ms-*.docx`) is inside backticks and is not
            # the end of the declaration sentence.
            in_quote = [False] * len(first)
            quoted = False
            for pos, char in enumerate(first):
                in_quote[pos] = quoted
                if char == "`":
                    quoted = not quoted
            sent_start = max(
                [pos for pos in range(local_start)
                 if not in_quote[pos] and first[pos] in ".!?"] or [-1]) + 1
            sent_end_candidates = [
                pos for pos in range(local_start, len(first))
                if not in_quote[pos] and first[pos] in ".!?"
            ]
            sent_end = min(sent_end_candidates) if sent_end_candidates else len(first)
            found.extend(globs_in(first[sent_start:sent_end]))
            # The patterns may sit in a code block / next paragraph after a short
            # lead-in ("... will be submitted to the venue/journal:"). Allow a
            # bounded lead-in before the first glob, then stop at the first prose
            # line AFTER a glob (an unrelated example must not widen the set).
            # Per-HINT state: a glob found by an EARLIER declaration must not
            # make this hint start as if it already had one, or its following
            # lines are absorbed until an unrelated example glob (F223).
            sent_globs = globs_in(first[sent_start:sent_end])
            seen_glob = bool(sent_globs)
            lead = 0
            for raw in lines[1:]:
                line = raw.strip()
                if line.startswith("```") or line.startswith("~~~"):
                    continue
                # A bullet whose glob comes FIRST and whose description follows
                # is a pattern line, not the unrelated-example prose the guard
                # below is meant to stop (F127).
                _glob_first = bool(re.match(r"^\s*(?:[-*+]|\d+[.)])\s*`", raw))
                # A BARE glob line (a fenced block) is a pattern even though it
                # has no backticks; the prose guard only rejects a prose line
                # that merely CONTAINS a backticked example.
                _bare_glob = "`" not in line and bool(globs_in(line))
                # A leading code span makes a pattern row only when the span IS
                # the line: a prose sentence can BEGIN with a backticked example
                # ("`fig-*.png` is unrelated") and must still hit the prose
                # guard below (F20 round 2).
                _outside = re.sub(r"`[^`]*`", "", line).strip()
                _pattern_line = (_glob_first or _bare_glob
                                 or (line.startswith("`") and not _outside))
                if not _pattern_line:
                    # A prose sentence carrying an inline example glob
                    # ("Unrelated examples: `fig-*.png`") is not a pattern block
                    # of this declaration: stop before absorbing it (F223).
                    # This guard must ALSO run after the first declaration glob:
                    # an earlier `not seen_glob` gate let the first glob open the
                    # set and every later prose example widen it (F20).
                    _prose_only = _outside
                    if _prose_only and not line.endswith(":") \
                            and re.search(r"[A-Za-z]{3,}", _prose_only):
                        break
                globs = globs_in(line)
                if globs:
                    seen_glob = True
                    found.extend(globs)
                    continue
                if not line or re.fullmatch(r"(?:or|and)[.:]?", line, re.I):
                    continue
                if not seen_glob and lead < 3 and (
                        line.endswith(":") or line.endswith(".") or line.endswith("/")):
                    lead += 1
                    continue
                if not seen_glob and lead < 3 and not ("`" in line):
                    lead += 1
                    continue
                break
        return found

    patterns = []
    hint_readmes = []
    untrusted_readmes = []
    for p in candidates:
        if not _declaration_readme_from_author(root, p):
            # A README created or changed by the session under review cannot
            # narrow the submitted set (F23). The declaration is ignored; every
            # carried file counts as submitted, which fails SAFE for the
            # content/format gates.
            untrusted_readmes.append(p.relative_to(root).as_posix())
            continue
        candidate_text = read_text_bounded(p)
        if candidate_text is None:
            continue
        if SUBMISSION_DECLARATION_HINT_RE.search(candidate_text):
            hint_readmes.append(p)
        found = declaration_patterns(candidate_text)
        if found:
            if p not in readmes:
                readmes.append(p)
            for token in found:
                if token not in patterns:
                    patterns.append(token)
    if untrusted_readmes:
        out["untrusted_readmes"] = untrusted_readmes
    if not readmes:
        if hint_readmes:
            out["readme"] = hint_readmes[0].relative_to(root).as_posix()
            out["readmes"] = [p.relative_to(root).as_posix() for p in hint_readmes]
            out["ignored_reason"] = (
                f"{out['readme']} names a submission rule but carries no parseable pattern")
        elif untrusted_readmes:
            out["ignored_reason"] = (
                f"the submission declaration in {untrusted_readmes[0]} was ignored: the file "
                f"is not the author's byte-identical copy (it was created or changed by the "
                f"session), so it cannot narrow the submitted set")
        return out
    out["readme"] = readmes[0].relative_to(root).as_posix()
    out["readmes"] = [p.relative_to(root).as_posix() for p in readmes]
    if not patterns:
        out["ignored_reason"] = (f"{out['readme']} names a submission rule but carries no "
                                 f"parseable pattern")
        return out
    res = [_extglob_to_regex(p) for p in patterns]
    carried, declared = [], []
    for q in sorted(root.rglob("*")):
        # A FILE symlink is not package content: rglob does not follow directory
        # links, but it does return a symlinked file, whose outside target would
        # then be reported as a submitted document the package does not carry.
        if not q.is_file() or q.is_symlink():
            continue
        rel = q.relative_to(root).as_posix()
        # Match the RELATIVE path only. `*` is translated to `[^/]*`, so a
        # basename fallback re-widened the declared set to a same-named file in
        # any directory (drafts/ms-old.docx, raw-data/old.docx).
        if any(rx.match(rel) for rx in res):
            declared.append(rel)
        else:
            carried.append(rel)
    if not declared:
        out["ignored_reason"] = (f"the declared pattern(s) {patterns} match no file in the "
                                 f"package")
        out["patterns"] = patterns
        return out
    if not any(Path(f).suffix.lower() in MANUSCRIPT_DOC_EXTS for f in declared):
        out["ignored_reason"] = (f"the declared pattern(s) {patterns} match no manuscript "
                                 f"document ({len(declared)} file(s) matched)")
        out["patterns"] = patterns
        return out
    # Plausibility is not the SUFFIX alone: the declared set must still name a
    # manuscript the package actually carries. A declaration whose only match
    # is `logs/*.txt` would exclude `main.docx` and make the assembly unlink it
    # (F144), so it is ignored instead (every carried file then counts as
    # submitted, the fail-safe direction).
    manuscript_docs = _declared_manuscript_documents(declared + carried)
    strong_docs = [r for r in manuscript_docs
                   if Path(r).suffix.lower() in _STRONG_MANUSCRIPT_DOC_EXTS]
    candidates = strong_docs or manuscript_docs
    declared_set = set(declared)
    if not any(r in declared_set for r in candidates):
        out["ignored_reason"] = (
            f"the declared pattern(s) {patterns} exclude every manuscript document the "
            f"package carries ({len(candidates)} candidate(s)); a declaration that drops "
            f"the manuscript is not applied")
        out["patterns"] = patterns
        return out
    out.update(declared=True, patterns=patterns, files=declared,
               carried_not_submitted=carried)
    return out


